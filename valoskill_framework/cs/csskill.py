"""
csskill.py - the ValoSkill framework applied to CS:GO (ESTA demos).

Same method as valoskill.py (and imported from it), with CS-specific parts:
  * roles      : rule-based per player x match x side (cs_extract.py), validated by clustering
  * role tasks : two checks per role and side (CS_OBJECTIVES below)
  * context    : MR15 (pistol rounds 1 and 16, match point 15, overtime from round 31),
                 HLTV buy types
  * loadout classes for the eco weight use CS prices
  * CS-only report metrics that VALORANT match data cannot give: aim duels and
    caught-off-guard deaths (victim's view), who shot first, time to kill, accuracy,
    shooting on the move, utility damage, flashes, flash assists, wallbang / smoke kills

Input : output/cs_rounds.csv, output/cs_kills.csv, output/cs_assists.csv, output/cs_roles.csv
Usage : python csskill.py [output]
Output (in the same folder): cs_rounds_scored.csv, cs_kills_scored.csv, cs_assists_scored.csv,
        cs_player_report.csv, cs_player_assessment.csv, cs_role_weights.csv,
        cs_report_by_side/agent/map/context.csv, cs_role_validation.csv
"""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import valoskill as v  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
E = "utf-8-sig"

CS_ROLES = ["AWPer", "Entry", "Lurker", "Support", "Anchor", "Rotator"]
PISTOL_ROUNDS = (0, 15)          # 0-based: rounds 1 and 16 (MR15)
MATCH_POINT, OT_START = 15, 30
CLOSE = 12                       # "close game" = both teams on >= 12 rounds (MR15)
SUPPORT_MIN_FLASHED, SUPPORT_MIN_UTIL_DAMAGE = 2, 25

# =========================================================================
# Role tasks: two checks per role and side (1 = done)
# =========================================================================
CS_OBJECTIVES = {
    ("AWPer", "attack"):   ("opening_pick_or_kill_before_plant", "survived_or_traded"),
    ("AWPer", "defense"):  ("kill_before_plant", "no_untraded_death_before_plant"),
    ("Entry", "attack"):   ("won_or_traded_opening", "team_planted"),
    ("Lurker", "attack"):  ("kill_or_assist", "alive_at_plant_or_postplant_kill"),
    ("Support", "attack"): ("effective_utility", "traded_or_was_traded_or_survived"),
    ("Anchor", "defense"): ("zone_held", "zone_or_retake_kill"),
    ("Rotator", "defense"): ("kill_or_assist", "alive_mid_round_or_traded"),
}


def cs_objective_checks(df):
    df = df.copy()
    b = lambda c: df[c].fillna(0).astype(bool)
    atk = df["side"] == "attack"
    r = df["role"]
    untraded_fd = b("first_death") & ~b("fd_traded")
    alive_plant = df["alive_at_plant"].fillna(0).astype(bool)
    died_before_plant = b("deaths") & (b("survived") == False) & ~alive_plant  # noqa: E712
    c1 = pd.Series(False, index=df.index)
    c2 = pd.Series(False, index=df.index)

    m = (r == "AWPer") & atk
    c1[m] = (b("first_kill") | (df["kills_before_plant"] > 0))[m]
    c2[m] = (b("survived") | b("death_traded"))[m]
    m = (r == "AWPer") & ~atk
    c1[m] = (df["kills_before_plant"] > 0)[m]
    c2[m] = ~(died_before_plant & ~b("death_traded"))[m]
    m = r == "Entry"
    c1[m] = (b("first_kill") | b("fd_traded"))[m]
    c2[m] = b("planted")[m]
    m = r == "Lurker"
    c1[m] = ((df["kills"] + df["assists"]) > 0)[m]
    c2[m] = ((b("planted") & alive_plant) | (~b("planted") & b("survived")) | (df["postplant_kills"] > 0))[m]
    m = r == "Support"        # effective utility: flash assist, >= 2 enemies flashed or >= 25 utility damage
    c1[m] = ((df["util_assists"] > 0) | (df["enemies_flashed"] >= SUPPORT_MIN_FLASHED)
             | (df["utility_damage"] >= SUPPORT_MIN_UTIL_DAMAGE))[m]
    c2[m] = ((df["trades"] > 0) | b("death_traded") | b("survived"))[m]
    m = (r == "Anchor") & df["zone_held"].notna()
    c1[m] = b("zone_held")[m]
    c2[m] = ((df["zone_kills"].fillna(0) > 0) | (df["retake_kills"].fillna(0) > 0))[m]
    m = (r == "Anchor") & df["zone_held"].isna()       # anchor without a site this round -> rotator checks
    c1[m] = ((df["kills"] + df["assists"]) > 0)[m]
    c2[m] = (b("alive_mid_round") | b("death_traded"))[m]
    m = r == "Rotator"
    c1[m] = ((df["kills"] + df["assists"]) > 0)[m]
    c2[m] = (b("alive_mid_round") | b("death_traded"))[m]
    df["obj_1"], df["obj_2"] = c1.astype(int), c2.astype(int)
    df["TCS"] = (df["obj_1"] + df["obj_2"]) / 2
    df["task_done"] = (df["TCS"] == 1).astype(int)
    return df


# =========================================================================
# CS prices and context (patched into valoskill's shared functions)
# =========================================================================
def cs_loadout_class(val):
    val = np.asarray(val, float)
    return np.select([val < 1500, val < 3500, val < 5500], ["eco", "light", "rifle"], default="awp")


def cs_buy_type(team_loadout):
    """HLTV buy types by team value: < $5k full eco, < $10k semi eco, < $20k semi buy, else full buy."""
    per = np.asarray(team_loadout, float) / 5
    return np.select([per < 2000, per < 4000], ["eco", "force"], default="full")


def cs_context_features(df):
    df = df.copy()
    pistol = df["round"].isin(PISTOL_ROUNDS)
    hltv = {"Full Eco": "eco", "Semi Eco": "eco", "Semi Buy": "force", "Full Buy": "full"}
    df["own_buy"] = np.where(pistol, "pistol", df["own_buy_hltv"].map(hltv).fillna("force"))
    df["opp_buy"] = np.where(pistol, "pistol", df["opp_buy_hltv"].map(hltv).fillna("force"))
    own_r, opp_r = df["own_buy"].map(v.BUY_RANK), df["opp_buy"].map(v.BUY_RANK)
    df["buy_matchup"] = np.select([pistol, own_r < opp_r, own_r > opp_r],
                                  ["pistol", "disadvantage", "advantage"], default="even")
    ot = df["round"] >= OT_START
    own_mp = (df["own_score"] == MATCH_POINT) & ~ot
    opp_mp = (df["opp_score"] == MATCH_POINT) & ~ot
    close = df[["own_score", "opp_score"]].min(axis=1) >= CLOSE
    df["pressure"] = (ot | own_mp | opp_mp | close).astype(int)
    df["elimination_round"] = (opp_mp | ot).astype(int)
    tr = (df[["match_id", "team", "round", "won"]].drop_duplicates().sort_values(["match_id", "team", "round"]))
    streaks = []
    for _, g in tr.groupby(["match_id", "team"]):
        s = 0
        for won in g["won"]:
            streaks.append(s)
            s = 0 if won else s + 1
    tr["loss_streak"] = streaks
    df = df.merge(tr[["match_id", "team", "round", "loss_streak"]], on=["match_id", "team", "round"], how="left")
    df["loadout_gap"] = df["own_team_loadout"] - df["opp_team_loadout"]
    return df


# =========================================================================
# CS-only report metrics
# =========================================================================
def cs_extra_metrics(df, kills):
    d = df.dropna(subset=["PScore"])
    g = d.groupby(["player", "role"])
    rounds = g.size()
    out = pd.DataFrame({
        "ADR": g["damage"].mean(),
        "accuracy_%": g["gun_hits"].sum() / g["shots"].sum().replace(0, np.nan) * 100,
        "moving_shot_%": g["strafe_hits"].sum() / g["gun_hits"].sum().replace(0, np.nan) * 100,
        "utility_damage_per_round": g["utility_damage"].mean(),
        "utility_thrown_per_round": (g["flashes_thrown"].sum() + g["smokes_thrown"].sum()
                                     + g["molotovs_thrown"].sum() + g["he_thrown"].sum()) / rounds,
        "enemies_flashed_per_round": g["enemies_flashed"].mean(),
        "enemy_flash_seconds_per_round": g["enemy_flash_seconds"].mean(),
        "teammates_flashed": g["teammates_flashed"].sum(),
        "flash_assists": g["util_assists"].sum(),
        "wallbang_kills": g["wallbang_kills"].sum(),
        "smoke_kills": g["smoke_kills"].sum(),
        "kills_on_blinded_%": g["kills_on_blinded"].sum() / g["kills"].sum().replace(0, np.nan) * 100,
        "awp_round_%": g["had_awp"].mean() * 100,
        "opening_duel_win_%": g["first_kill"].sum() / (g["first_kill"].sum() + g["first_death"].sum())
                               .replace(0, np.nan) * 100,
        "KAST_%": g["kast"].mean() * 100,
    })
    if kills is not None:
        k = kills[kills["friendly"] == 0].copy()
        name = dict(zip(d["puuid"], d["player"]))
        role_of = d.drop_duplicates(["match_id", "round", "puuid"]).set_index(["match_id", "round", "puuid"])["role"]
        k["role"] = [role_of.get((m, r, p)) for m, r, p in zip(k["match_id"], k["round"], k["killer"])]
        k["player"] = k["killer"].map(name)
        kg = k.dropna(subset=["role"]).groupby(["player", "role"])
        out["median_time_to_kill_s"] = kg["time_to_kill_s"].median()
        out["shot_first_%"] = kg["shot_first"].mean() * 100
        out["headshot_kill_%"] = kg["headshot"].mean() * 100
    return out


def role_validation(roles_path):
    """Do data-driven clusters agree with the rule-based roles? (per side)"""
    from sklearn.cluster import KMeans
    from sklearn.metrics import adjusted_rand_score
    from sklearn.preprocessing import StandardScaler
    r = pd.read_csv(roles_path, encoding=E)
    r["opening_rate"] = r["openings"] / r["rounds"]
    feats = {"T": ["awp_share", "opening_rate", "mean_mate_dist", "utility_per_round"],
             "CT": ["awp_share", "anchor_share", "mean_mate_dist", "utility_per_round"]}
    tables, lines = [], []
    for side, cols in feats.items():
        s = r[(r["side"] == side) & r["role"].notna()].dropna(subset=cols)
        k = s["role"].nunique()
        lab = KMeans(n_clusters=k, n_init=10, random_state=0).fit_predict(StandardScaler().fit_transform(s[cols]))
        ari = adjusted_rand_score(s["role"], lab)
        ct = pd.crosstab(s["role"], lab, rownames=["rule_role"], colnames=["cluster"])
        purity = ct.max(axis=0).sum() / ct.values.sum()
        lines.append(f"  {side}: {len(s)} player-matches, {k} clusters, adjusted Rand index {ari:.2f}, "
                     f"cluster purity {purity:.0%}")
        means = s.groupby("role")[cols].mean().round(2)
        means.insert(0, "side", side)
        tables.append(means)
        print(f"\n  {side} side: rule role vs cluster\n" + ct.to_string())
    return lines, pd.concat(tables)


def save_cs_kills(kills, df, out):
    k = kills.copy()
    name = dict(zip(df["puuid"], df["player"]))
    k["killer_name"], k["victim_name"] = k["killer"].map(name).fillna(k["killer_name"]), k["victim"].map(name)
    pistol = k["round"].isin(PISTOL_ROUNDS)
    k["atk_buy"] = np.where(pistol, "pistol", cs_buy_type(k["atk_loadout"]))
    k["def_buy"] = np.where(pistol, "pistol", cs_buy_type(k["def_loadout"]))
    killer_atk = k["killer_team"] == k["atk_team"]
    k["killer_alive"] = np.where(killer_atk, k["alive_atk"], k["alive_def"])
    k["victim_alive"] = np.where(killer_atk, k["alive_def"], k["alive_atk"])
    k["situation"] = k["killer_alive"].astype(int).astype(str) + "v" + k["victim_alive"].astype(int).astype(str)
    k["killer_win_prob_before"] = np.where(killer_atk, k["p_before"], 1 - k["p_before"])
    k["killer_win_prob_after"] = np.where(killer_atk, k["p_after"], 1 - k["p_after"])
    k["killer_class"], k["victim_class"] = k.pop("kc"), k.pop("vc")
    k["killer_won_round"] = (k["winner"] == k["killer_team"]).astype(int)
    k = k.drop(columns=["alive_diff", "atk_won"], errors="ignore")
    k.to_csv(f"{out}/cs_kills_scored.csv", index=False, encoding=E)
    a = pd.read_csv(f"{out}/cs_assists.csv", encoding=E)
    a = a.merge(k[["kill_id", "swing", "situation", "weapon", "atk_buy", "def_buy", "killer_won_round"]],
                on="kill_id", how="left")
    n = a.groupby("kill_id")["assistant"].transform("size")
    a["assist_swing"] = a["swing"] * 0.3 / n
    a["assistant_name"] = a["assistant"].map(name)
    a.to_csv(f"{out}/cs_assists_scored.csv", index=False, encoding=E)
    print(f"Saved cs_kills_scored.csv ({len(k)}) and cs_assists_scored.csv ({len(a)})")


# =========================================================================
if __name__ == "__main__":
    pd.set_option("display.width", 220)
    args = [x for x in sys.argv[1:] if not x.startswith("--")]
    out = args[0] if args else "output"
    if "--mr12" in sys.argv:          # CS2: 24-round regulation
        PISTOL_ROUNDS, MATCH_POINT, OT_START, CLOSE = (0, 12), 12, 24, 10
        print("CS2 rules: MR12 (pistol rounds 1 and 13, match point 12, overtime from round 25)")
    # use the shared ValoSkill code with CS roles, prices and contexts
    v.ROLES, v.OBJECTIVE_NAMES = CS_ROLES, CS_OBJECTIVES
    v.loadout_class, v.buy_type = cs_loadout_class, cs_buy_type

    df = pd.read_csv(f"{out}/cs_rounds.csv", encoding=E, low_memory=False)
    df = df[df["role"].isin(CS_ROLES)]
    latest = df.sort_values(["game_start", "round"]).groupby("puuid")["player"].last()
    df["player"] = df["puuid"].map(latest)

    df, wp_auc, kills = v.add_kill_level(df, f"{out}/cs_kills.csv")
    if kills is not None:
        save_cs_kills(kills, df, out)
    df = cs_objective_checks(df)
    df = v.team_features(df)
    df, auc, importance = v.performance_scores(df)
    df, thresholds = v.economy(df)
    df = v.contextual_assessment(cs_context_features(df))
    ratings = v.skill_ratings(df)
    report = v.player_report(df, ratings, v.mvp_analysis(df, kills))
    report = report.merge(cs_extra_metrics(df, kills).reset_index(), on=["player", "role"], how="left")
    assess = v.individual_assessment(df)

    print("\n=== Role tasks (obj_1, obj_2) ===")
    for k_, val in CS_OBJECTIVES.items():
        print(f"  {k_[0]:8s} {k_[1]:7s}: {val[0]}, {val[1]}")
    print("\n=== Task validity: win % when the role task is done vs failed ===")
    print(v.task_validity(df).to_string())
    print("\n=== Feature importance per role ===")
    print(importance.round(3).to_string())
    group_of = {f: g for g, fs in v.GROUPS.items() for f in fs}
    share = importance.groupby(group_of).sum()
    print("\n=== Share of each group in the score, per role (%) ===")
    print((share / share.sum() * 100).round(1).to_string())
    print("\n=== Economic threshold E* per role (credits = $) ===")
    for r_, val in thresholds.items():
        print(f"  {r_:8s} {val:.0f}")
    print("\n=== Role validation: rule-based roles vs k-means clusters ===")
    lines, role_means = role_validation(f"{out}/cs_roles.csv")
    print("\n".join(lines))
    print("\n  Average behaviour per rule role:\n" + role_means.to_string())
    print("\n=== Individual assessment ===")
    print(pd.crosstab(assess["role"], assess["verdict"]).to_string())
    print("\n=== Validation ===")
    for r_, a_ in auc.items():
        print(f"  PScore model AUC   {r_:8s} {a_:.3f}")
    if wp_auc is not None:
        print(f"  Round win-probability model AUC (for Round Swing): {wp_auc:.3f}")

    df.to_csv(f"{out}/cs_rounds_scored.csv", index=False, encoding=E)
    report.to_csv(f"{out}/cs_player_report.csv", index=False, encoding=E)
    assess.to_csv(f"{out}/cs_player_assessment.csv", index=False, encoding=E)
    importance.to_csv(f"{out}/cs_role_weights.csv", index_label="feature", encoding=E)
    role_means.to_csv(f"{out}/cs_role_validation.csv", encoding=E)
    for by in ["side", "map"]:
        v.breakdown(df, by).to_csv(f"{out}/cs_report_by_{by}.csv", index=False, encoding=E)
    v.context_breakdown(df).to_csv(f"{out}/cs_report_by_context.csv", index=False, encoding=E)
    print(f"\nSaved to {out}/: cs_rounds_scored, cs_kills_scored, cs_assists_scored, cs_player_report, "
          "cs_player_assessment, cs_role_weights, cs_role_validation, cs_report_by_side/map/context")
