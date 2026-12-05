"""
ValoSkill - a PandaSkill-style framework for VALORANT that measures
  (1) COMBAT          - kills, assists, deaths, damage
  (2) OBJECTIVE
      a. role objective  - the agent role's own task (2 checks per role/side)
      b. team objective  - the side's goal: planting/defusing the spike,
                           being alive at the plant, post-plant/retake kills
      c. team support    - trades, utility assists, deaths that got traded
  (3) ECONOMY         - how efficiently the credits spent turned into (1)+(2)
  (4) CONTEXT         - performance vs what the situation normally allows
                        (buy matchup, pistol, pressure rounds, loss streaks)

Adapted from PandaSkill (De Bois et al., 2025, MIT licence):
  https://github.com/PandaScore/PandaSkill
Kept from PandaSkill: one model per role predicting the win, monotonic
constraints, min-max scaling, out-of-fold training, percentile mapping to a
0-100 PScore, and a free-for-all OpenSkill rating.
Added: role objective checks, combat/objective split of the score, and the
economic layer (E*, cost per task, efficiency matrix, task efficiency).

Also (from CS research): eco-adjusted kills (HLTV Rating 3.0 idea), Round Swing /
win probability added (Xenopoulos et al., 2020), exit kills, clutches, weapon
saves, man-advantage conversion, Sentinel delay, utility efficiency, ultimate
impact, consistency, and side / agent / map breakdowns.

Input : role_rounds.csv and kills.csv from valorant_role_metrics.py
Usage : pip install pandas numpy scikit-learn scipy openskill xgboost
        python valoskill.py role_rounds.csv [kills.csv]
Output: rounds_scored.csv, player_report.csv, role_weights.csv,
        report_by_side.csv, report_by_agent.csv, report_by_map.csv
"""
import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # player names can be Korean/Japanese/...

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import GroupKFold
from sklearn.preprocessing import MinMaxScaler

ROLES = ["Duelist", "Initiator", "Controller", "Sentinel"]
N_FOLDS = 5
XGB_PARAMS = dict(n_estimators=300, learning_rate=0.05, max_depth=3)
# PandaSkill used n_estimators=2000, learning_rate=0.01 on 37k games.
# Increase towards that once you have thousands of rounds per role.


# =========================================================================
# 1. OBJECTIVE: each role's task, as two checks per round (1 = done)
# =========================================================================
OBJECTIVE_NAMES = {   # what obj_1 / obj_2 mean for each role and side
    ("Duelist", "attack"):     ("won_or_traded_opening", "team_planted"),
    ("Duelist", "defense"):    ("kill_before_plant", "no_untraded_first_death"),
    ("Initiator", "attack"):   ("involved_in_first_kill", "no_untraded_first_death"),
    ("Initiator", "defense"):  ("involved_in_first_kill", "no_untraded_first_death"),
    ("Controller", "attack"):  ("team_planted", "alive_at_plant_or_traded"),
    ("Controller", "defense"): ("alive_mid_round_or_traded", "kill_or_assist"),
    ("Sentinel", "attack"):    ("not_first_death", "alive_at_plant_or_postplant_kill"),
    ("Sentinel", "defense"):   ("zone_held", "zone_or_retake_kill"),
}


def objective_checks(df):
    df = df.copy()
    b = lambda c: df[c].fillna(0).astype(bool)
    atk = df["side"] == "attack"
    untraded_fd = b("first_death") & ~b("fd_traded")
    fk_involved = b("first_kill") | b("fk_util_assist") | b("fk_dmg_assist")
    alive_plant = df["alive_at_plant"].fillna(0).astype(bool)
    has_zone = df["zone_held"].notna()

    c1 = pd.Series(False, index=df.index)
    c2 = pd.Series(False, index=df.index)
    r = df["role"]

    m = (r == "Duelist") & atk
    c1[m] = (b("first_kill") | b("fd_traded"))[m];          c2[m] = b("planted")[m]
    m = (r == "Duelist") & ~atk
    c1[m] = (df["kills_before_plant"] > 0)[m];               c2[m] = ~untraded_fd[m]
    m = r == "Initiator"
    c1[m] = fk_involved[m];                                  c2[m] = ~untraded_fd[m]
    m = (r == "Controller") & atk
    c1[m] = b("planted")[m];                                 c2[m] = (alive_plant | b("death_traded"))[m]
    m = (r == "Controller") & ~atk
    c1[m] = (b("alive_mid_round") | b("death_traded"))[m];   c2[m] = ((df["kills"] + df["assists"]) > 0)[m]
    m = (r == "Sentinel") & atk
    c1[m] = ~b("first_death")[m]
    c2[m] = ((b("planted") & alive_plant) | (~b("planted") & b("survived"))
             | (df["postplant_kills"] > 0))[m]
    m = (r == "Sentinel") & ~atk & has_zone
    c1[m] = b("zone_held")[m]
    c2[m] = ((df["zone_kills"].fillna(0) > 0) | (df["retake_kills"].fillna(0) > 0))[m]
    m = (r == "Sentinel") & ~atk & ~has_zone      # no position data -> fallback
    c1[m] = b("alive_mid_round")[m];                         c2[m] = (df["kills_before_plant"] > 0)[m]

    df["obj_1"], df["obj_2"] = c1.astype(int), c2.astype(int)
    df["TCS"] = (df["obj_1"] + df["obj_2"]) / 2          # Task Completion Score 0 / 0.5 / 1
    df["task_done"] = (df["TCS"] == 1).astype(int)
    return df


# =========================================================================
# 1b. KILL-LEVEL: eco-adjusted kills, Round Swing, exit kills  (kills.csv)
#     Eco weight idea from HLTV Rating 3.0; Round Swing / win-probability-added
#     from Xenopoulos et al. (2020) "Valuing Player Actions in CS:GO".
# =========================================================================
def loadout_class(v):
    v = np.asarray(v, float)
    return np.select([v < 1000, v < 2900, v < 4700], ["eco", "light", "rifle"], default="operator")


STATE = ["alive_atk", "alive_def", "alive_diff", "atk_loadout", "def_loadout", "planted_before", "t_ms"]


def kill_level(kills):
    k = kills.copy()
    # --- eco weight: how likely was the killer's loadout class to win this duel?
    k["kc"], k["vc"] = loadout_class(k["killer_loadout"]), loadout_class(k["victim_loadout"])
    wins = k.groupby(["kc", "vc"]).size()
    def p_win(a, b):   # smoothed share of a-vs-b duels won by a
        return (wins.get((a, b), 0) + 1) / (wins.get((a, b), 0) + wins.get((b, a), 0) + 2)
    k["duel_p"] = [p_win(a, b) for a, b in zip(k["kc"], k["vc"])]
    k["eco_w"] = np.clip(2 * (1 - k["duel_p"]), 0.25, 2.0)   # even duel = 1.0, beating an eco ~0.5

    # --- round win-probability model on the state before / after each kill
    k["alive_diff"] = k["alive_atk"] - k["alive_def"]
    k["atk_won"] = (k["winner"] == k["atk_team"]).astype(int)
    after = k.copy()
    victim_atk = k["victim_team"] == k["atk_team"]
    after.loc[victim_atk, "alive_atk"] -= 1
    after.loc[~victim_atk, "alive_def"] -= 1
    after["alive_diff"] = after["alive_atk"] - after["alive_def"]

    from sklearn.ensemble import HistGradientBoostingClassifier
    k["p_before"], k["p_after"] = np.nan, np.nan
    n_folds = min(N_FOLDS, k["match_id"].nunique())
    for tr, te in GroupKFold(n_splits=n_folds).split(k, groups=k["match_id"]):
        wp = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05)
        wp.fit(k.iloc[tr][STATE], k.iloc[tr]["atk_won"])
        k.iloc[te, k.columns.get_loc("p_before")] = wp.predict_proba(k.iloc[te][STATE])[:, 1]
        k.iloc[te, k.columns.get_loc("p_after")] = wp.predict_proba(after.iloc[te][STATE])[:, 1]
    # A team wiped out is never a training state (rows are "just before a kill"),
    # so the model cannot score it. Set it directly: defenders wiped -> attackers win;
    # attackers wiped before a plant -> defenders win; attackers wiped after a plant
    # -> defenders still have to defuse, so use the observed rate for that situation.
    def_wiped, atk_wiped = after["alive_def"] <= 0, after["alive_atk"] <= 0
    post = atk_wiped & (k["planted_before"] == 1)
    atk_wins_post = k.loc[post, "atk_won"].mean() if post.any() else 0.0
    k.loc[def_wiped, "p_after"] = 1.0
    k.loc[atk_wiped & (k["planted_before"] == 0), "p_after"] = 0.0
    k.loc[post, "p_after"] = atk_wins_post
    print(f"Team-wipe kills set directly: {def_wiped.sum() + atk_wiped.sum()} "
          f"(attackers win {atk_wins_post:.0%} after being wiped post-plant)")

    killer_atk = k["killer_team"] == k["atk_team"]
    pb = np.where(killer_atk, k["p_before"], 1 - k["p_before"])     # killer team's win prob
    pa = np.where(killer_atk, k["p_after"], 1 - k["p_after"])
    k["swing"] = pa - pb
    k["exit_kill"] = ((k["winner"] != k["killer_team"]) & (pb < 0.10)).astype(int)
    wp_auc = roc_auc_score(k["atk_won"], k["p_before"])

    # --- important kills: kills that moved the round-win chance a lot
    k["important_kill"] = (k["swing"] >= IMPORTANT_SWING).astype(int)
    k.loc[k["killer_team"] == k["victim_team"], ["exit_kill", "important_kill"]] = 0

    # --- aim / awareness from facing directions at the kill moment
    k = facing_analysis(k)

    # --- credit per player: killer 70% (100% if unassisted), assisters share 30%, victim -swing
    KILLER_COLS = ["eco_w", "exit_kill", "important_kill", "aim_duel", "blindside"]
    recs = []
    for r in k.itertuples():
        assists = [a for a in str(r.assistants).split("|") if a and a != "nan"]
        share = 0.7 if assists else 1.0
        key = (r.match_id, r.round)
        if r.killer_team == r.victim_team:
            # self-kill / team kill: nobody earns credit; the victim loses what their
            # team lost (swing is already from that team's view here, so it is negative)
            recs.append((*key, r.victim, r.swing, 0, 0, 0, 0, 0, 0, 0))
            continue
        recs.append((*key, r.killer, r.swing * share, *(getattr(r, c) for c in KILLER_COLS), 0, 0))
        for a in assists:
            recs.append((*key, a, r.swing * 0.3 / len(assists), 0, 0, 0, 0, 0, 0, 0))
        recs.append((*key, r.victim, -r.swing, 0, 0, 0, 0, 0, r.aim_duel, r.blindside))
    cols = ["round_swing", "eco_kills", "exit_kills", "important_kills",
            "aim_duels_won", "blindside_kills", "aim_duels_lost", "caught_off_guard"]
    per = (pd.DataFrame(recs, columns=["match_id", "round", "puuid"] + cols)
             .groupby(["match_id", "round", "puuid"], as_index=False)[cols].sum())
    return per, wp_auc, k


IMPORTANT_SWING = 0.15     # a kill that adds >= 15 percentage points of round-win chance
AIM_DUEL_DEG = 45          # victim was facing the killer within 45 deg -> a real aim duel
BLINDSIDE_DEG = 90         # victim was facing more than 90 deg away -> caught off guard


def _wrap(a):
    return (a + np.pi) % (2 * np.pi) - np.pi


def facing_analysis(k):
    """Was the victim facing the killer when they died?

    Riot gives each player's viewRadians at the kill moment. Its zero direction
    is not documented, so it is calibrated from the data: killers are almost
    always looking at their victim, so the average gap between the killer's view
    and the killer->victim direction is the offset. The same offset is then
    applied to the victim's view.
    """
    k = k.copy()
    k["aim_duel"], k["blindside"] = 0, 0
    if not {"bearing_kv", "killer_view", "victim_view"} <= set(k.columns):
        print("Facing data not available - aim duel metrics skipped")
        return k
    # calibration needs only the killer's view (enemy kills only)
    cal = k[["bearing_kv", "killer_view"]].notna().all(axis=1) & (k["killer_team"] != k["victim_team"])
    if cal.sum() < 50:
        print("Facing data not available - aim duel metrics skipped")
        return k
    gap = _wrap(k.loc[cal, "killer_view"] - k.loc[cal, "bearing_kv"])
    offset = np.arctan2(np.sin(gap).mean(), np.cos(gap).mean())
    killer_err = np.degrees(np.abs(_wrap(gap - offset)))
    share_ok = (killer_err < 30).mean()
    print(f"View calibration: offset {np.degrees(offset):.0f} deg, "
          f"{share_ok:.0%} of killers face their victim within 30 deg ({cal.sum()} kills)")
    if share_ok < 0.5:
        print("  -> facing data looks unreliable; aim duel metrics skipped")
        return k
    ok = cal & k["victim_view"].notna()
    if ok.sum() < 50:
        # Riot's playerLocations at a kill list only players still alive, so the
        # victim's own view direction is missing in real data
        print(f"  -> victim view direction recorded for only {ok.sum()} kills; "
              "aim duel / caught-off-guard metrics skipped")
        return k
    bearing_vk = k.loc[ok, "bearing_kv"] + np.pi             # direction victim -> killer
    victim_err = np.degrees(np.abs(_wrap(k.loc[ok, "victim_view"] - offset - bearing_vk)))
    k.loc[ok, "victim_facing_err_deg"] = victim_err
    k.loc[ok, "aim_duel"] = (victim_err <= AIM_DUEL_DEG).astype(int)
    k.loc[ok, "blindside"] = (victim_err > BLINDSIDE_DEG).astype(int)
    return k


def add_kill_level(df, kills_path):
    try:
        kills = pd.read_csv(kills_path, encoding="utf-8-sig")
    except (FileNotFoundError, pd.errors.EmptyDataError):
        kills = None
    cols = ["round_swing", "eco_kills", "exit_kills", "important_kills",
            "aim_duels_won", "blindside_kills", "aim_duels_lost", "caught_off_guard"]
    if kills is None or kills.empty or "puuid" not in df:
        print("kills.csv not found - eco_kills = kills, no Round Swing")
        for c in cols:
            df[c] = 0
        df["eco_kills"], df["round_swing"] = df["kills"], np.nan
        return df, None, None
    per, wp_auc, kills = kill_level(kills)
    df = df.merge(per, on=["match_id", "round", "puuid"], how="left")
    df[cols] = df[cols].fillna(0)
    if "unwatched_angle" in kills:
        bs = blindspot_per_round(kills)
        df = df.merge(bs, on=["match_id", "round", "puuid"], how="left")
        df[BLINDSPOT_COLS] = df[BLINDSPOT_COLS].fillna(0)
    return df, wp_auc, kills


BLINDSPOT_COLS = ["blindspot_kills", "blindspot_deaths", "isolated_deaths",
                  "watch_events", "watch_chances"]


def blindspot_per_round(kills):
    """Report-only team-awareness counts per player and round (from kill moments):
    blindspot kill  = my kill from an angle no living enemy was facing (within WATCH_DEG)
    blindspot death = I died from an angle none of my living teammates was facing
    isolated death  = my nearest living teammate was further than ISOLATED_UNITS
    watch events / chances = a teammate died while I was alive / and I was facing the killer"""
    k = kills[kills["killer_team"] != kills["victim_team"]]
    recs = []
    for r in k.itertuples():
        key = (r.match_id, r.round)
        if r.unwatched_angle == 1:
            recs.append((*key, r.killer, 1, 0, 0, 0, 0))
            recs.append((*key, r.victim, 0, 1, 0, 0, 0))
        if r.isolated_death == 1:
            recs.append((*key, r.victim, 0, 0, 1, 0, 0))
        watchers = set(str(r.watchers).split("|")) if isinstance(r.watchers, str) else set()
        if isinstance(r.victim_mates, str):
            for m in r.victim_mates.split("|"):
                recs.append((*key, m, 0, 0, 0, int(m in watchers), 1))
    return (pd.DataFrame(recs, columns=["match_id", "round", "puuid"] + BLINDSPOT_COLS)
              .groupby(["match_id", "round", "puuid"], as_index=False).sum())


def save_contextual_kills(kills, df, assists_path="assists.csv"):
    """Save every kill and assist with its context and computed value
    (kills_scored.csv, assists_scored.csv). Report-only: nothing here feeds the models."""
    k = kills.copy()
    name = dict(zip(df["puuid"], df["player"]))
    k["killer_name"], k["victim_name"] = k["killer"].map(name), k["victim"].map(name)
    k["atk_buy"], k["def_buy"] = buy_type(k["atk_loadout"]), buy_type(k["def_loadout"])
    pistol = k["round"].isin([0, 12])
    k.loc[pistol, ["atk_buy", "def_buy"]] = "pistol"
    killer_atk = k["killer_team"] == k["atk_team"]
    k["killer_alive"] = np.where(killer_atk, k["alive_atk"], k["alive_def"])
    k["victim_alive"] = np.where(killer_atk, k["alive_def"], k["alive_atk"])
    k["situation"] = k["killer_alive"].astype(int).astype(str) + "v" + k["victim_alive"].astype(int).astype(str)
    k["killer_win_prob_before"] = np.where(killer_atk, k["p_before"], 1 - k["p_before"])
    k["killer_win_prob_after"] = np.where(killer_atk, k["p_after"], 1 - k["p_after"])
    k["killer_class"], k["victim_class"] = k.pop("kc"), k.pop("vc")
    k["killer_won_round"] = (k["winner"] == k["killer_team"]).astype(int)
    k = k.drop(columns=["alive_diff", "atk_won", "aim_duel", "blindside"], errors="ignore")
    k.to_csv("kills_scored.csv", index=False, encoding="utf-8-sig")

    try:
        a = pd.read_csv(assists_path, encoding="utf-8-sig")
    except (FileNotFoundError, pd.errors.EmptyDataError):
        print(f"Saved kills_scored.csv ({len(k)} kills); no {assists_path} - re-run the extractor for assists")
        return
    a = a.merge(k[["kill_id", "swing", "situation", "weapon", "atk_buy", "def_buy",
                   "killer_win_prob_before", "is_trade", "killer_won_round"]], on="kill_id", how="left")
    a["assist_swing"] = a["swing"] * 0.3 / a["n_assistants"]          # same split as Round Swing
    a["assistant_name"] = a["assistant"].map(name)
    a.to_csv("assists_scored.csv", index=False, encoding="utf-8-sig")
    print(f"Saved kills_scored.csv ({len(k)} kills) and assists_scored.csv ({len(a)} assists)")


def mvp_analysis(df, kills):
    """Each team's match MVP (highest average PScore in that match), and how
    every player did against the OPPONENT team's MVP."""
    if kills is None or "puuid" not in df:
        return None
    m = (df.dropna(subset=["PScore"]).groupby(["match_id", "team", "puuid", "player"])["PScore"]
           .mean().reset_index())
    mvp = m.loc[m.groupby(["match_id", "team"])["PScore"].idxmax()]
    mvp_of = {(r.match_id, r.team): r.puuid for r in mvp.itertuples()}
    name = dict(zip(df["puuid"], df["player"]))

    k = kills.copy()
    k["victim_is_opp_mvp"] = [mvp_of.get((mi, vt)) == v for mi, vt, v in
                              zip(k["match_id"], k["victim_team"], k["victim"])]
    k["killer_is_opp_mvp"] = [mvp_of.get((mi, kt)) == kl for mi, kt, kl in
                              zip(k["match_id"], k["killer_team"], k["killer"])]
    kills_on = k[k["victim_is_opp_mvp"]].groupby("killer").size()
    deaths_to = k[k["killer_is_opp_mvp"]].groupby("victim").size()
    out = pd.DataFrame({"kills_on_opp_mvp": kills_on, "deaths_to_opp_mvp": deaths_to}).fillna(0)
    out["mvp_duel_diff"] = out["kills_on_opp_mvp"] - out["deaths_to_opp_mvp"]
    out["times_team_mvp"] = mvp["puuid"].value_counts()
    out = out.fillna(0)
    out.index = out.index.map(lambda p: name.get(p, p))
    out.index.name = "player"
    return out.groupby(level=0).sum()


def team_features(df):
    """Team objective and team support, measured per player."""
    df = df.copy()
    atk = df["side"] == "attack"
    alive_plant = df["alive_at_plant"].fillna(0).astype(bool) & df["planted"].astype(bool)
    # TEAM OBJECTIVE - the side's goal: plant & defend the spike / stop or defuse it
    df["spike_action"] = df["planted_spike"] + df["defused_spike"]   # planted or defused it yourself
    df["present_at_plant"] = alive_plant.astype(int)                 # alive to protect / retake
    df["spike_fight_kills"] = df["postplant_kills"].fillna(0)        # atk: defend spike, def: retake
    df["spike_fight_util"] = df["postplant_util_assists"].fillna(0)  # utility after the plant
    # TEAM SUPPORT - helping teammates rather than own stats
    df["support_trades"] = df["trades"]                              # avenged a teammate
    df["support_util"] = df["util_assists"]                          # utility set up a teammate's kill
    df["support_traded_death"] = df["death_traded"]                  # died in a useful exchange
    return df


# =========================================================================
# 2. PScore: per-role win model on COMBAT + OBJECTIVE features (PandaSkill)
# =========================================================================
GROUPS = {
    "combat":         ["kills", "eco_kills", "assists", "deaths", "damage", "clutch_kills"],
    "role_objective": ["obj_1", "obj_2"],
    "team_objective": ["spike_action", "present_at_plant", "spike_fight_kills", "spike_fight_util"],
    "team_support":   ["support_trades", "support_util", "support_traded_death"],
}
# Not model inputs, because they depend on the round result (would leak the
# answer): Round Swing, exit kills, clutches won, weapon saves, FK conversion.
# They are reported alongside the score instead.
FEATURES = [f for g in GROUPS.values() for f in g]
MONOTONE = [-1 if f == "deaths" else 1 for f in FEATURES]   # only deaths can lower P


class PercentileMapper:
    """Exactly PandaSkill's mapper: rank a probability against the training ones."""
    def train(self, probs):
        self.ref = np.asarray(probs)
        return self

    def map(self, probs):
        return np.array([stats.percentileofscore(self.ref, p) for p in probs])


def _make_model():
    try:
        from xgboost import XGBClassifier
        return XGBClassifier(**XGB_PARAMS, monotone_constraints=tuple(MONOTONE),
                             eval_metric="logloss"), "xgboost"
    except ImportError:
        from sklearn.linear_model import LogisticRegression
        return LogisticRegression(max_iter=1000), "logistic"


def _contributions(model, kind, X_scaled, X_ref):
    """Per-feature contribution to the win log-odds (TreeSHAP for XGBoost)."""
    if kind == "xgboost":
        import xgboost as xgb
        return model.get_booster().predict(xgb.DMatrix(X_scaled), pred_contribs=True)[:, :-1]
    return model.coef_[0] * (X_scaled - X_ref.mean(axis=0))


def performance_scores(df):
    df = df.copy()
    for c in ["P_win", "PScore"] + [g + "_impact" for g in GROUPS]:
        df[c] = np.nan
    auc, importance = {}, {}
    kind = None
    for role in ROLES:
        part = df[df["role"] == role]
        n_folds = min(N_FOLDS, part["match_id"].nunique())
        if len(part) < 50 or n_folds < 2 or part["won"].nunique() < 2:
            print(f"[{role}] skipped: {len(part)} rounds")
            continue
        X, y = part[FEATURES].astype(float).values, part["won"].values
        imps = []
        for tr, te in GroupKFold(n_splits=n_folds).split(X, y, part["match_id"]):
            scaler = MinMaxScaler().fit(X[tr])
            Xtr, Xte = scaler.transform(X[tr]), scaler.transform(X[te])
            model, kind = _make_model()
            model.fit(Xtr, y[tr])
            mapper = PercentileMapper().train(model.predict_proba(Xtr)[:, 1])
            p = model.predict_proba(Xte)[:, 1]
            contrib = _contributions(model, kind, Xte, Xtr)
            idx = part.index[te]
            df.loc[idx, "P_win"] = p
            df.loc[idx, "PScore"] = mapper.map(p)
            start = 0
            for g, feats in GROUPS.items():
                df.loc[idx, g + "_impact"] = contrib[:, start:start + len(feats)].sum(axis=1)
                start += len(feats)
            imps.append(np.abs(contrib).mean(axis=0))
        auc[role] = roc_auc_score(y, df.loc[part.index, "P_win"])
        importance[role] = pd.Series(np.mean(imps, axis=0), index=FEATURES)
    print(f"Model: {kind}")
    return df, auc, pd.DataFrame(importance)


# =========================================================================
# 3. Skill rating: free-for-all OpenSkill ranked by PScore (PandaSkill)
# =========================================================================
def skill_ratings(df):
    try:
        from openskill.models import PlackettLuce
    except ImportError:
        print("openskill not installed - skipping ratings")
        return None
    model, ratings = PlackettLuce(), {}
    for _, rnd in df.dropna(subset=["PScore"]).sort_values(["match_id", "round"]) \
                    .groupby(["match_id", "round"], sort=False):
        players = rnd["player"].tolist()
        teams = [[ratings.get(p, model.rating(name=p))] for p in players]
        for p, (r,) in zip(players, model.rate(teams, scores=rnd["PScore"].tolist())):
            ratings[p] = r
    return pd.DataFrame([(p, r.mu, r.sigma, r.mu - 3 * r.sigma) for p, r in ratings.items()],
                        columns=["player", "mu", "sigma", "rating"])


# =========================================================================
# 4. ECONOMY: money spent vs output (combat + objective)
# =========================================================================
def hinge_fit(s, y):
    """Segmented regression y = a + b1*s + b2*max(0, s-bp); returns bp and coefs."""
    s, y = np.asarray(s, float), np.asarray(y, float)
    best = None
    for bp in np.unique(np.quantile(s, np.linspace(0.1, 0.9, 33))):
        X = np.column_stack([np.ones_like(s), s, np.maximum(0, s - bp)])
        coef, *_ = np.linalg.lstsq(X, y, rcond=None)
        sse = ((X @ coef - y) ** 2).sum()
        if best is None or sse < best[0]:
            best = (sse, bp, coef)
    return best[1], best[2]


def hinge_predict(s, bp, coef):
    s = np.asarray(s, float)
    return coef[0] + coef[1] * s + coef[2] * np.maximum(0, s - bp)


def economy(df):
    df = df.copy()
    df["E_star"] = np.nan
    df["P_expected"] = np.nan
    df["TCS_expected"] = np.nan
    thresholds = {}
    for role in ROLES:
        m = (df["role"] == role) & df["PScore"].notna() & df["spent"].notna()
        if m.sum() < 30:
            continue
        s = df.loc[m, "spent"]
        bp, coef = hinge_fit(s, df.loc[m, "PScore"])           # E*: where spending stops helping
        df.loc[m, "E_star"] = bp
        df.loc[m, "P_expected"] = hinge_predict(s, bp, coef)
        bp_t, coef_t = hinge_fit(s, df.loc[m, "TCS"])
        df.loc[m, "TCS_expected"] = hinge_predict(s, bp_t, coef_t)
        thresholds[role] = bp

    # PScore efficiency and task efficiency: output above what that spend normally buys
    df["EE"] = df["PScore"] - df["P_expected"]
    df["TE"] = df["TCS"] - df["TCS_expected"]

    # weapon save: lost the round but survived -> kept the gun for next round
    df["weapon_saved"] = ((df["won"] == 0) & (df["survived"] == 1)).astype(int)
    df["credits_saved"] = np.where(df["weapon_saved"] == 1, df["loadout_value"].fillna(0), 0)

    # efficiency matrix (a failed but saved expensive round is not wasted money)
    high = df["spent"] >= df["E_star"]
    done = df["task_done"] == 1
    saved = df["weapon_saved"] == 1
    df["econ_class"] = np.select(
        [~high & done, high & done, high & ~done & saved, high & ~done, ~high & ~done],
        ["perfect_use", "justified", "saved", "wasted", "expected_loss"], default="unknown")
    df["credits_wasted"] = np.where(df["econ_class"] == "wasted", df["spent"], 0)
    return df, thresholds


# =========================================================================
# 4b. CONTEXT: judge performance against what the situation normally allows
#     Only context known at the START of the round is used (buy types, score,
#     side, loss streak), so the adjustment never sees the round result.
# =========================================================================
BUY_RANK = {"eco": 0, "force": 1, "full": 2}


def buy_type(team_loadout):
    per_player = np.asarray(team_loadout, float) / 5
    return np.select([per_player < 1000, per_player < 3000], ["eco", "force"], default="full")


def context_features(df):
    df = df.copy()
    pistol = df["round"].isin([0, 12])
    df["own_buy"] = np.where(pistol, "pistol", buy_type(df["own_team_loadout"]))
    df["opp_buy"] = np.where(pistol, "pistol", buy_type(df["opp_team_loadout"]))
    own_r, opp_r = df["own_buy"].map(BUY_RANK), df["opp_buy"].map(BUY_RANK)
    df["buy_matchup"] = np.select(
        [pistol, own_r < opp_r, own_r > opp_r], ["pistol", "disadvantage", "advantage"], default="even")

    # pressure: overtime, either side on match point, or a close late game
    ot = df["round"] >= 24
    own_mp = (df["own_score"] == 12) & ~ot
    opp_mp = (df["opp_score"] == 12) & ~ot                          # elimination round for this team
    close = (df[["own_score", "opp_score"]].min(axis=1) >= 9)
    df["pressure"] = (ot | own_mp | opp_mp | close).astype(int)
    df["elimination_round"] = (opp_mp | ot).astype(int)

    # rounds lost in a row just before this round (resilience)
    team_rounds = (df[["match_id", "team", "round", "won"]].drop_duplicates()
                     .sort_values(["match_id", "team", "round"]))
    streaks = []
    for _, g in team_rounds.groupby(["match_id", "team"]):
        s = 0
        for won in g["won"]:
            streaks.append(s)
            s = 0 if won else s + 1
    team_rounds["loss_streak"] = streaks
    df = df.merge(team_rounds[["match_id", "team", "round", "loss_streak"]],
                  on=["match_id", "team", "round"], how="left")
    df["loadout_gap"] = df["own_team_loadout"] - df["opp_team_loadout"]
    return df


CONTEXT_COLS = ["own_buy", "opp_buy", "buy_matchup", "side"]
CONTEXT_NUM = ["loadout_gap", "pressure", "elimination_round", "loss_streak", "own_score", "opp_score"]


def contextual_assessment(df):
    """Expected PScore / TCS given only the context -> Context-Adjusted Performance (CAP)."""
    from sklearn.ensemble import HistGradientBoostingRegressor
    df = df.copy()
    for c in ["P_ctx_expected", "TCS_ctx_expected"]:
        df[c] = np.nan
    X_all = pd.get_dummies(df[CONTEXT_COLS].astype(str)).join(df[CONTEXT_NUM].fillna(0)).astype(float)
    for role in ROLES:
        m = (df["role"] == role) & df["PScore"].notna()
        part = df[m]
        n_folds = min(N_FOLDS, part["match_id"].nunique())
        if len(part) < 50 or n_folds < 2:
            continue
        X = X_all.loc[part.index].values
        for target, out in [("PScore", "P_ctx_expected"), ("TCS", "TCS_ctx_expected")]:
            y = part[target].values
            for tr, te in GroupKFold(n_splits=n_folds).split(X, y, part["match_id"]):
                reg = HistGradientBoostingRegressor(max_iter=150, learning_rate=0.05, max_depth=3)
                reg.fit(X[tr], y[tr])
                df.loc[part.index[te], out] = reg.predict(X[te])
    df["CAP"] = df["PScore"] - df["P_ctx_expected"]          # + = better than the situation usually allows
    df["CAP_task"] = df["TCS"] - df["TCS_ctx_expected"]
    return df


def context_summary(df):
    """Per player: CAP overall and in specific situations."""
    d = df.dropna(subset=["CAP"])
    g = d.groupby(["player", "role"])
    def cap_where(mask):
        return d[mask].groupby(["player", "role"])["CAP"].mean()
    out = pd.DataFrame({
        "CAP": g["CAP"].mean(),
        "CAP_task": g["CAP_task"].mean(),
        "CAP_buy_disadvantage": cap_where(d["buy_matchup"] == "disadvantage"),
        "CAP_buy_even": cap_where(d["buy_matchup"] == "even"),
        "CAP_buy_advantage": cap_where(d["buy_matchup"] == "advantage"),
        "CAP_pistol": cap_where(d["buy_matchup"] == "pistol"),
        "CAP_pressure": cap_where(d["pressure"] == 1),
        "CAP_normal": cap_where(d["pressure"] == 0),
        "CAP_after_2+_losses": cap_where(d["loss_streak"] >= 2),
    })
    out["pressure_delta"] = out["CAP_pressure"] - out["CAP_normal"]   # + = rises under pressure
    return out


def context_breakdown(df):
    """Long table: every player x context type x context value."""
    d = df.dropna(subset=["CAP"]).copy()
    d["pressure_round"] = d["pressure"].map({1: "pressure", 0: "normal"})
    d["loss_streak_bucket"] = pd.cut(d["loss_streak"], [-1, 0, 1, 99], labels=["0", "1", "2+"]).astype(str)
    parts = []
    for ctx in ["buy_matchup", "own_buy", "pressure_round", "loss_streak_bucket", "side", "map"]:
        t = (d.groupby(["player", "role", ctx])
               .agg(rounds=("CAP", "size"), PScore=("PScore", "mean"), CAP=("CAP", "mean"),
                    task_done_rate=("task_done", "mean"), win_rate=("won", "mean"))
               .reset_index().rename(columns={ctx: "context_value"}))
        t.insert(2, "context", ctx)
        parts.append(t)
    return pd.concat(parts).round(3)


# =========================================================================
# 5. Player report + validation
# =========================================================================
def player_report(df, ratings, mvp=None):
    g = df.dropna(subset=["PScore"]).groupby(["player", "role"])
    rep = g.agg(rounds=("PScore", "size"),
                PScore=("PScore", "mean"),
                combat_impact=("combat_impact", "mean"),
                role_obj_impact=("role_objective_impact", "mean"),
                team_obj_impact=("team_objective_impact", "mean"),
                support_impact=("team_support_impact", "mean"),
                damage=("damage", "mean"),
                TCS=("TCS", "mean"),
                task_done_rate=("task_done", "mean"),
                total_spent=("spent", "sum"),
                tasks_done=("task_done", "sum"),
                EE=("EE", "mean"),
                TE=("TE", "mean"),
                credits_wasted=("credits_wasted", "sum"),
                win_rate=("won", "mean"))
    rep["cost_per_task"] = rep["total_spent"] / rep["tasks_done"].replace(0, np.nan)
    cls = pd.crosstab([df["player"], df["role"]], df["econ_class"], normalize="index")
    for c in ["perfect_use", "justified", "saved", "wasted", "expected_loss"]:
        rep["%" + c] = cls.get(c, 0) * 100
    rep = rep.join(extra_metrics(df))
    if "CAP" in df:
        rep = rep.join(context_summary(df))
    rep = rep.reset_index()
    if mvp is not None:
        rep = rep.merge(mvp.reset_index(), on="player", how="left")
    if ratings is not None:
        rep = rep.merge(ratings, on="player", how="left")
    # relative cost: 1.0 = role average, < 1 = cheaper than average per completed task
    role_cpt = df.groupby("role").apply(
        lambda x: x["spent"].sum() / max(x["task_done"].sum(), 1), include_groups=False)
    rep["cost_per_task_vs_role"] = rep["cost_per_task"] / rep["role"].map(role_cpt)
    return rep.sort_values(["role", "PScore"], ascending=[True, False])


def extra_metrics(df):
    """Report-only metrics (outcome-dependent or descriptive), per player and role."""
    d = df.dropna(subset=["PScore"]).copy()
    d["k2"], d["k3"] = (d["kills"] >= 2).astype(int), (d["kills"] >= 3).astype(int)
    d["lost"] = 1 - d["won"]
    d["in_clutch"] = (d["clutch_vs"] > 0).astype(int)
    d["clutch_won"] = d["in_clutch"] * d["won"]
    g = d.groupby(["player", "role"])
    out = pd.DataFrame({
        # combat context
        "round_swing_%": g["round_swing"].mean() * 100,           # avg win-prob added per round
        "exit_kill_%": g["exit_kills"].sum() / g["kills"].sum().replace(0, np.nan) * 100,
        "eco_kills_per_round": g["eco_kills"].mean(),
        "2k+_rate": g["k2"].mean(), "3k+_rate": g["k3"].mean(),
        # clutches (1vX)
        "clutches": g["in_clutch"].sum(),
        "clutch_win_%": g["clutch_won"].sum() / g["in_clutch"].sum().replace(0, np.nan) * 100,
        # Duelist: team win rate after this player's opening kill (man-advantage conversion)
        "fk_conversion_%": d[d["first_kill"] == 1].groupby(["player", "role"])["won"].mean() * 100,
        # economy: weapon saves in lost rounds
        "save_rate_%": g["weapon_saved"].sum() / g["lost"].sum().replace(0, np.nan) * 100,
        "credits_saved": g["credits_saved"].sum(),
        # consistency: lower spread = steadier player
        "PScore_std": g["PScore"].std(),
        # important kills: kills that added >= IMPORTANT_SWING round-win chance
        "important_kills": g["important_kills"].sum(),
        "important_kill_%": g["important_kills"].sum() / g["kills"].sum().replace(0, np.nan) * 100,
    })
    # aim: headshot rate and aim duels (victim was facing the killer)
    if "headshots" in d:
        hits = g["headshots"].sum() + g["bodyshots"].sum() + g["legshots"].sum()
        out["headshot_%"] = g["headshots"].sum() / hits.replace(0, np.nan) * 100
    if d["aim_duels_won"].sum() + d["aim_duels_lost"].sum() > 0:
        won, lost = g["aim_duels_won"].sum(), g["aim_duels_lost"].sum()
        out["aim_duels_won"], out["aim_duels_lost"] = won, lost
        out["aim_duel_win_%"] = won / (won + lost).replace(0, np.nan) * 100
        out["blindside_kills"] = g["blindside_kills"].sum()
        out["caught_off_guard_deaths"] = g["caught_off_guard"].sum()
        out["caught_off_guard_%"] = g["caught_off_guard"].sum() / g["deaths"].sum().replace(0, np.nan) * 100
    # team blind spots and isolation (from all living players' view directions at kill moments)
    if "blindspot_kills" in d:
        out["blindspot_kills"] = g["blindspot_kills"].sum()
        out["blindspot_kill_%"] = g["blindspot_kills"].sum() / g["kills"].sum().replace(0, np.nan) * 100
        out["blindspot_deaths"] = g["blindspot_deaths"].sum()
        out["blindspot_death_%"] = g["blindspot_deaths"].sum() / g["deaths"].sum().replace(0, np.nan) * 100
        out["isolated_death_%"] = g["isolated_deaths"].sum() / g["deaths"].sum().replace(0, np.nan) * 100
        out["watch_coverage_%"] = g["watch_events"].sum() / g["watch_chances"].sum().replace(0, np.nan) * 100
    # clutches by situation: 1v1, 1v2, 1v3+
    for label, cond in [("1v1", d["clutch_vs"] == 1), ("1v2", d["clutch_vs"] == 2),
                        ("1v3+", d["clutch_vs"] >= 3)]:
        c = d[cond].groupby(["player", "role"])["won"]
        out[f"clutch_{label}"] = c.size()
        out[f"clutch_{label}_win_%"] = c.mean() * 100
    # Sentinel delay: how much later the enemy planted on this player's anchor site
    if d["plant_time_ms"].notna().any() and "anchor" in d:
        site_avg = d.dropna(subset=["plant_time_ms"]).groupby(["map", "plant_site"])["plant_time_ms"].mean()
        s = d[(d["role"] == "Sentinel") & (d["anchor"] == d["plant_site"])].copy()
        if not s.empty:
            s["delay_s"] = (s["plant_time_ms"] - [site_avg.get((m, p), np.nan)
                                                  for m, p in zip(s["map"], s["plant_site"])]) / 1000
            out["sentinel_delay_s"] = s.groupby(["player", "role"])["delay_s"].mean()
    # utility efficiency: utility assists per ability cast (match-level casts from Riot)
    if d["match_util_casts"].notna().any():
        casts = d.drop_duplicates(["match_id", "player"]).groupby(["player", "role"])["match_util_casts"].sum()
        out["util_assists_per_cast"] = g["util_assists"].sum() / casts.replace(0, np.nan)
    # ultimate impact: win rate in rounds the ult was used vs not
    if d["ult_used"].notna().any():
        u = d.dropna(subset=["ult_used"]).groupby(["player", "role", "ult_used"])["won"].mean().unstack()
        if 1 in u:
            out["win%_with_ult"] = u[1] * 100
        if 0 in u:
            out["win%_without_ult"] = u[0] * 100
    return out


# =========================================================================
# 5b. INDIVIDUAL ASSESSMENT: sample-size rule, shrinkage, bootstrap CIs, verdict
# =========================================================================
MIN_ROUNDS = 200        # per role: below this a verdict is not given
INDICATIVE_ROUNDS = 100 # 100-199 rounds: verdict given but marked indicative
N_BOOT = 500            # bootstrap resamples (whole matches) for confidence intervals
DIMENSIONS = {          # what each part of the profile is measured by (per round)
    "combat": "combat_impact",
    "role_task": "role_objective_impact",
    "team_play": ["team_objective_impact", "team_support_impact"],
    "economy": "EE",
    "situation": "CAP",
}


def _shrink(means, n, x, groups):
    """Empirical-Bayes shrinkage toward the role mean (James-Stein style):
    shrunk = mu + B * (mean - mu),  B = tau^2 / (tau^2 + sigma^2 / n).
    Few rounds -> B near 0 (pulled to the average); many rounds -> B near 1."""
    mu = x.mean()
    sigma2 = x.groupby(groups).var().mean()                     # round-to-round noise
    tau2 = max(means.var() - (sigma2 / n).mean(), 1e-9)         # real spread between players
    b = tau2 / (tau2 + sigma2 / n)
    return mu + b * (means - mu), b


def _boot_ci(d, col, rng):
    """95% CI of a player's mean, resampling whole matches (rounds in a match are linked)."""
    g = d.groupby("match_id")[col].agg(["sum", "count"])
    if len(g) < 3:
        return np.nan, np.nan
    pick = rng.integers(0, len(g), (N_BOOT, len(g)))
    s, c = g["sum"].values[pick].sum(1), g["count"].values[pick].sum(1)
    return tuple(np.percentile(s / c, [2.5, 97.5]))


def individual_assessment(df):
    """One row per player x role: sample status, shrunk scores, CI and verdict,
    plus a profile of strengths/weaknesses on five dimensions."""
    rng = np.random.default_rng(0)
    d = df.dropna(subset=["PScore"]).copy()
    d["team_play"] = d["team_objective_impact"] + d["team_support_impact"]
    dims = {k: (v if isinstance(v, str) else "team_play") for k, v in DIMENSIONS.items()}
    out = []
    for role, part in d.groupby("role"):
        g = part.groupby("puuid")
        res = pd.DataFrame({"player": g["player"].last(), "role": role, "rounds": g.size(),
                            "matches": g["match_id"].nunique(), "PScore_raw": g["PScore"].mean()})
        res["PScore"], res["shrink_weight"] = _shrink(res["PScore_raw"], res["rounds"],
                                                      part["PScore"], part["puuid"])
        role_mean = part["PScore"].mean()
        # profile: shrunk value of each dimension as a z-score within the role
        for name, col in dims.items():
            x = part[col].dropna()
            if x.empty:
                continue
            m = x.groupby(part.loc[x.index, "puuid"]).mean()
            sh, _ = _shrink(m, res.loc[m.index, "rounds"], x, part.loc[x.index, "puuid"])
            res[name + "_z"] = (sh - sh.mean()) / (sh.std() or 1)
        # sample status and verdict (CI only for players with enough rounds to matter)
        res["status"] = np.select([res["rounds"] >= MIN_ROUNDS, res["rounds"] >= INDICATIVE_ROUNDS],
                                  ["reliable", "indicative"], default="insufficient")
        lo, hi = [], []
        for pid, st in res["status"].items():
            ci = _boot_ci(part[part["puuid"] == pid], "PScore", rng) if st != "insufficient" else (np.nan, np.nan)
            lo.append(ci[0]); hi.append(ci[1])
        res["CI_low"], res["CI_high"], res["role_mean"] = lo, hi, role_mean
        res["verdict"] = np.select(
            [res["status"] == "insufficient", res["CI_low"] > role_mean, res["CI_high"] < role_mean],
            ["not enough data", "above role average", "below role average"], default="around role average")
        out.append(res)
    a = pd.concat(out)
    zcols = [c for c in a if c.endswith("_z")]
    def profile(r, sign):
        picked = [c[:-2].replace("_", " ") for c in zcols if sign * r[c] >= 0.5]
        return ", ".join(picked) if picked else "-"
    a["strengths"] = a.apply(profile, axis=1, sign=1)
    a["weaknesses"] = a.apply(profile, axis=1, sign=-1)
    a["percentile_in_role"] = a.groupby("role")["PScore"].rank(pct=True) * 100   # on shrunk PScore
    # too few rounds: keep the raw and shrunk scores, but no profile, ranking or labels
    few = a["status"] == "insufficient"
    a.loc[few, zcols + ["percentile_in_role"]] = np.nan
    a.loc[few, ["strengths", "weaknesses"]] = "too few rounds"
    return a.reset_index().sort_values(["role", "PScore"], ascending=[True, False])


def breakdown(df, by):
    """PScore, task completion and win rate split by side / agent / map."""
    return (df.dropna(subset=["PScore"])
              .groupby(["player", "role", by])
              .agg(rounds=("PScore", "size"), PScore=("PScore", "mean"),
                   task_done_rate=("task_done", "mean"), win_rate=("won", "mean"))
              .round(3).reset_index())


def task_validity(df):
    """A task definition is useful only if completing it raises the round-win rate."""
    t = df.groupby(["role", "side", "task_done"])["won"].mean().unstack()
    t.columns = ["win%_task_failed", "win%_task_done"]
    t["uplift"] = t["win%_task_done"] - t["win%_task_failed"]
    return (t * 100).round(1)


# =========================================================================
if __name__ == "__main__":
    pd.set_option("display.width", 200)
    df = pd.read_csv(sys.argv[1] if len(sys.argv) > 1 else "role_rounds.csv", encoding="utf-8-sig",
                     low_memory=False)
    df = df[df["role"].isin(ROLES)]
    # one identity per account: if a player changed their name, use their latest
    # name everywhere (puuid is Riot's permanent account ID)
    if "puuid" in df:
        order = ["game_start", "round"] if "game_start" in df else ["match_id", "round"]
        latest = df.sort_values(order).groupby("puuid")["player"].last()
        df["player"] = df["puuid"].map(latest)

    kills_path = sys.argv[2] if len(sys.argv) > 2 else "kills.csv"
    df, wp_auc, kills = add_kill_level(df, kills_path)
    if kills is not None:
        save_contextual_kills(kills, df)
    df = objective_checks(df)
    df = team_features(df)
    df, auc, importance = performance_scores(df)
    df, thresholds = economy(df)
    if {"own_team_loadout", "own_score"} <= set(df.columns):
        df = contextual_assessment(context_features(df))
    else:
        print("No context columns - re-run valorant_role_metrics.py to enable contextual assessment")
    ratings = skill_ratings(df)
    report = player_report(df, ratings, mvp_analysis(df, kills))

    print("\n=== Objective definitions (obj_1, obj_2) ===")
    for k, v in OBJECTIVE_NAMES.items():
        print(f"  {k[0]:10s} {k[1]:7s}: {v[0]}, {v[1]}")

    print("\n=== Task validity: win % when the role task is done vs failed ===")
    print(task_validity(df).to_string())

    print("\n=== Feature importance per role (mean |contribution| to win log-odds) ===")
    print(importance.round(3).to_string())
    importance.to_csv("role_weights.csv", index_label="feature", encoding="utf-8-sig")
    group_of = {f: g for g, fs in GROUPS.items() for f in fs}
    share = importance.groupby(group_of).sum()
    print("\n=== Share of each group in the score, per role (%) ===")
    print((share / share.sum() * 100).round(1).to_string())

    print("\n=== Economic threshold E* per role (credits) ===")
    for r, v in thresholds.items():
        print(f"  {r:10s} {v:.0f}")

    sections = {
        "Score": ["player", "role", "rounds", "PScore", "PScore_std", "rating",
                  "combat_impact", "role_obj_impact", "team_obj_impact", "support_impact"],
        "Combat context": ["player", "role", "round_swing_%", "eco_kills_per_round", "exit_kill_%",
                           "2k+_rate", "3k+_rate", "clutches", "clutch_win_%", "fk_conversion_%"],
        "Aim & awareness": ["player", "role", "headshot_%", "aim_duels_won", "aim_duels_lost",
                            "aim_duel_win_%", "blindside_kills", "caught_off_guard_deaths",
                            "caught_off_guard_%", "blindspot_kill_%", "blindspot_death_%",
                            "isolated_death_%", "watch_coverage_%"],
        "Clutch & important kills": ["player", "role", "clutch_1v1", "clutch_1v1_win_%",
                                     "clutch_1v2", "clutch_1v2_win_%", "clutch_1v3+",
                                     "clutch_1v3+_win_%", "important_kills", "important_kill_%"],
        "Opponent MVP": ["player", "role", "times_team_mvp", "kills_on_opp_mvp",
                         "deaths_to_opp_mvp", "mvp_duel_diff"],
        "Role extras": ["player", "role", "sentinel_delay_s", "util_assists_per_cast",
                        "win%_with_ult", "win%_without_ult"],
        "Context (CAP = PScore points above what the situation usually gives)":
                   ["player", "role", "CAP", "CAP_task", "CAP_buy_disadvantage", "CAP_buy_even",
                    "CAP_buy_advantage", "CAP_pistol", "CAP_pressure", "CAP_normal",
                    "pressure_delta", "CAP_after_2+_losses"],
        "Economy": ["player", "role", "task_done_rate", "cost_per_task", "cost_per_task_vs_role",
                    "%perfect_use", "%justified", "%saved", "%wasted", "credits_wasted",
                    "save_rate_%", "credits_saved", "EE", "TE"],
    }
    for title, cols in sections.items():
        cols = [c for c in cols if c in report]
        if len(cols) > 2:
            print(f"\n=== Player report: {title} ===")
            print(report[cols].round(2).to_string(index=False))

    print("\n=== Validation ===")
    for r, a in auc.items():
        print(f"  PScore model AUC   {r:10s} {a:.3f}")
    if wp_auc is not None:
        print(f"  Round win-probability model AUC (for Round Swing): {wp_auc:.3f}")

    df.to_csv("rounds_scored.csv", index=False, encoding="utf-8-sig")
    report.to_csv("player_report.csv", index=False, encoding="utf-8-sig")

    assess = individual_assessment(df)
    assess.to_csv("player_assessment.csv", index=False, encoding="utf-8-sig")
    print(f"\n=== Individual assessment (MIN_ROUNDS={MIN_ROUNDS}, shrinkage, {N_BOOT} match bootstraps) ===")
    print(pd.crosstab(assess["role"], assess["verdict"]).to_string())
    show = assess[assess["status"] != "insufficient"]
    if not show.empty:
        print(show[["player", "role", "rounds", "status", "PScore_raw", "PScore", "CI_low", "CI_high",
                    "verdict", "strengths", "weaknesses"]].round(1).to_string(index=False))
    for by in ["side", "agent", "map"]:
        breakdown(df, by).to_csv(f"report_by_{by}.csv", index=False, encoding="utf-8-sig")
    if "CAP" in df:
        context_breakdown(df).to_csv("report_by_context.csv", index=False, encoding="utf-8-sig")
    print("\nSaved: rounds_scored.csv, player_report.csv, role_weights.csv, "
          "report_by_side.csv, report_by_agent.csv, report_by_map.csv, report_by_context.csv")
