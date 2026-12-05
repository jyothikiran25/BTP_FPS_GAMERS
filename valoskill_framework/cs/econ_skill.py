"""
econ_skill.py - role-aware economic performance + 50-match skill dynamics
for CS:GO (ESTA) and CS2 (HLTV) round tables.

Stages (each fits in a short run; outputs cached as parquet):
  prep   : load rounds, map roles, build features              -> _cache/<g>_rounds.parquet
  impact : team-level win model -> learned impact weights,
           Round Impact Rating (RIR) per player-round           -> _cache/<g>_rir.parquet
  econ   : ML model of expected RIR given economy (OOF, GroupKFold by match),
           Economic Efficiency EE = RIR - E[RIR]                -> _cache/<g>_econ.parquet
  agg    : player-match table, player economic parameters,
           role thresholds, 50-match skill dynamics            -> CSVs
  plots  : graphs                                               -> plots/

usage: python3 econ_skill.py --game csgo|cs2 --stage prep|impact|econ|agg|plots --out DIR
"""
import argparse, json, os, sys
import numpy as np
import pandas as pd

BASE = os.path.expanduser("~/mnt/valoskill_framework/cs")
SRC = {
    "csgo": f"{BASE}/output_params/cs_player_rounds.csv",
    "cs2": f"{BASE}/output_cs2_params/cs2_player_rounds.csv",
    "valorant": os.path.expanduser("~/mnt/valoskill_framework/rounds_scored.csv"),
}
POS_ROLES = os.path.expanduser("~/mnt/valoskill_cs2_positions/roles/player_roles.csv")
IGL_LIST = os.path.expanduser("~/mnt/valoskill_cs2_positions/roles/igl_list.csv")

ROLE_MAP_CSGO = {"Entry": "Entry Fragger", "AWPer": "AWPer", "Support": "Support",
                 "Rotator": "Support", "Lurker": "Lurker", "Anchor": "Anchor"}
ROLE_MAP_HLTV = {"Entry": "Entry Fragger", "AWPer": "AWPer", "Rifler": "Support"}

# performance features used by the impact model (per player-round)
# (damage and clutch kills were tested but are collinear with kills -> unstable signs)
PERF = ["kills", "deaths", "assists", "first_kill", "first_death", "trades",
        "death_traded", "planted_spike", "defused_spike"]
PERF_CSGO_EXTRA = ["util_assists"]


def perf_for(g):
    return PERF + (PERF_CSGO_EXTRA if g in ("csgo", "valorant") else [])

# economy/context features for the expected-impact model
ECON_NUM = ["spent", "loadout_value", "cash_before_buy", "own_team_loadout",
            "opp_team_loadout", "equipment_gap", "had_awp", "pistol_round",
            "round_no", "score_diff", "loss_streak"]
ECON_CAT = ["own_buy", "opp_buy", "side", "role_round"]

MIN_ROUNDS_PLAYER = 100   # for thresholds
WINDOW = 50               # last N matches for skill dynamics


def cache(out, g, name):
    d = os.path.join(out, "_cache"); os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{g}_{name}.parquet")


# ------------------------------------------------------------------ prep
def stage_prep(g, out):
    perf = perf_for(g)
    base = ["match_id", "series_id", "map", "round", "game_start", "player", "puuid",
            "team", "role", "side", "won", "kast", "survived", "clutch_won", "clutch_vs",
            "event" if g == "cs2" else "venue"]
    need = set(base + ECON_NUM + ["own_buy", "opp_buy", "kills", "deaths", "assists",
                                   "first_kill", "first_death", "trades", "death_traded",
                                   "clutch_kills", "planted_spike", "defused_spike"])
    if g == "csgo":
        need |= {"damage", "util_assists"}
    if g == "valorant":
        need |= {"util_assists", "loadout_gap", "own_score", "opp_score"}
    hdr = pd.read_csv(SRC[g], nrows=0).columns
    use = [c for c in need if c in hdr]
    r = pd.read_csv(SRC[g], usecols=use, low_memory=False)
    if "event" in r: r = r.rename(columns={"event": "venue"})
    if g == "valorant":
        r = r.rename(columns={"loadout_gap": "equipment_gap"})
        r["cash_before_buy"] = r["loadout_value"]          # not in VALORANT table; proxy
        r["had_awp"] = 0
        r["pistol_round"] = r["round"].isin([0, 12]).astype(int)
        r["round_no"] = r["round"] + 1
        r["score_diff"] = r["own_score"] - r["opp_score"]
        r["venue"] = "VALORANT competitive (Henrik API)"
        r["series_id"] = r["match_id"]; r["map"] = r.get("map", "")
        r["clutch_won"] = 0
        r["role_round"] = r["role"]
    for c in ["series_id", "map", "clutch_won", "venue"]:
        if c not in r: r[c] = ""
    if g == "csgo":
        r["damage_100"] = r["damage"].clip(upper=500) / 100.0
        r["role_round"] = r["role"].map(ROLE_MAP_CSGO).fillna("Support")
    elif g == "cs2":
        r["role_round"] = r["role"].map(ROLE_MAP_HLTV).fillna("Support")
    for c in ECON_NUM + perf:
        r[c] = pd.to_numeric(r[c], errors="coerce").fillna(0.0)
    r["won"] = pd.to_numeric(r["won"], errors="coerce").fillna(0).astype(int)
    r["match_id"] = r["match_id"].astype(str)

    # ---- player main role
    if g == "csgo":
        # share of each per-round role, then lift over population base rate.
        # AWPer if AWP role in >=40% of rounds; else the specialist role
        # (Entry/Lurker/Anchor) with the largest z-score of share (>=0.75 SD above
        # the player population mean); else Support.
        sh = pd.crosstab(r["puuid"], r["role"], normalize="index")
        mu, sd = sh.mean(), sh.std()
        def pick(row):
            if row.get("AWPer", 0) >= 0.40: return "AWPer"
            z = {k: (row.get(k, 0) - mu[k]) / sd[k] for k in ["Entry", "Lurker", "Anchor"]}
            k = max(z, key=z.get)
            return ROLE_MAP_CSGO[k] if z[k] >= 0.75 else "Support"
        main = sh.apply(pick, axis=1).rename("main_role")
        r = r.merge(main, left_on="puuid", right_index=True, how="left")
        r["role_source"] = "per-round positional classifier, player role by share z-score (CS:GO)"
        r["igl"] = 0
    elif g == "valorant":
        main = (r.groupby("puuid")["role_round"]
                .agg(lambda s: s.value_counts().idxmax()).rename("main_role"))
        r = r.merge(main, on="puuid", how="left")
        r["role_source"] = "agent role (most-played)"
        r["igl"] = 0
    else:
        main = (r.groupby("puuid")["role_round"]
                .agg(lambda s: s.value_counts().idxmax()).rename("main_role_hltv"))
        r = r.merge(main, on="puuid", how="left")
        pr = pd.read_csv(POS_ROLES, usecols=["puuid", "main_role", "igl"])
        pr["main_role_pos"] = (pr["main_role"].str.replace(r" \(.*\)", "", regex=True)
                               .str.replace(" + IGL", "", regex=False).str.strip())
        r = r.merge(pr[["puuid", "main_role_pos", "igl"]], on="puuid", how="left")
        r["main_role"] = r["main_role_pos"].fillna(r["main_role_hltv"])
        r["role_source"] = np.where(r["main_role_pos"].notna(),
                                    "positional demo classifier", "HLTV metadata role")
        r["igl"] = r["igl"].fillna(0).astype(int)
        r = r.drop(columns=["main_role_pos", "main_role_hltv"])
    r.to_parquet(cache(out, g, "rounds"), index=False)
    print(g, "rounds", len(r), "players", r.puuid.nunique(), "matches", r.match_id.nunique())
    print(r.drop_duplicates("puuid").main_role.value_counts().to_string())


# ------------------------------------------------------------------ impact
def stage_impact(g, out):
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import GroupKFold
    from sklearn.metrics import roc_auc_score, log_loss, brier_score_loss
    r = pd.read_parquet(cache(out, g, "rounds"))
    perf = perf_for(g)
    # team-round table: sum of player features, plus controls
    t = (r.groupby(["match_id", "round", "team"])
         .agg(**{f: (f, "sum") for f in perf},
              won=("won", "max"), side=("side", "first"),
              own_team_loadout=("own_team_loadout", "first"),
              opp_team_loadout=("opp_team_loadout", "first"))
         .reset_index())
    t["gap_k"] = (t["own_team_loadout"] - t["opp_team_loadout"]) / 1000.0
    t["is_t"] = t["side"].astype(str).str.lower().isin(["attack", "t", "terrorist"]).astype(int)
    X = t[perf + ["gap_k", "is_t"]].values
    mu, sd = X.mean(0), X.std(0) + 1e-9
    Xs = (X - mu) / sd
    y = t["won"].values
    groups = t["match_id"].values
    oof = np.zeros(len(t))
    for tr, te in GroupKFold(5).split(Xs, y, groups):
        m = LogisticRegression(C=1.0, max_iter=500).fit(Xs[tr], y[tr])
        oof[te] = m.predict_proba(Xs[te])[:, 1]
    # Impact weights: linear probability model (OLS on team sums). Each
    # coefficient = average change in round-win probability per unit of the
    # action, so weights are directly in win-probability units (bounded,
    # interpretable), unlike logit weights which explode near elimination.
    from sklearn.linear_model import LinearRegression
    lpm = LinearRegression().fit(X, y)
    w = dict(zip(perf + ["gap_k", "is_t"], lpm.coef_))
    oofl = np.zeros(len(t))
    for tr, te in GroupKFold(5).split(X, y, groups):
        oofl[te] = LinearRegression().fit(X[tr], y[tr]).predict(X[te])
    rep = {"game": g, "team_rounds": int(len(t)),
           "logit_auc_oof": float(roc_auc_score(y, oof)),
           "logit_logloss_oof": float(log_loss(y, oof)),
           "logit_brier_oof": float(brier_score_loss(y, oof)),
           "lpm_auc_oof": float(roc_auc_score(y, oofl)),
           "lpm_r2": float(lpm.score(X, y)),
           "weights_win_prob_points_per_unit": {k: float(100 * v) for k, v in w.items()}}
    # baseline: economy only
    Xb = t[["gap_k", "is_t"]].values
    oofb = np.zeros(len(t))
    for tr, te in GroupKFold(5).split(Xb, y, groups):
        mb = LogisticRegression(max_iter=500).fit(Xb[tr], y[tr])
        oofb[te] = mb.predict_proba(Xb[te])[:, 1]
    rep["auc_oof_economy_only"] = float(roc_auc_score(y, oofb))
    # Round Impact Rating = sum of player's actions x LPM weights, in win-% points
    raw = sum(w[f] * r[f].values for f in perf) * 100.0
    r["rir_raw"] = raw
    r["rir"] = raw - raw.mean()   # 0 = average player-round
    r[["match_id", "round", "puuid", "rir"]].to_parquet(cache(out, g, "rir"), index=False)
    json.dump(rep, open(os.path.join(out, f"{g}_impact_model.json"), "w"), indent=2)
    print(json.dumps(rep, indent=1))


# ------------------------------------------------------------------ econ
def stage_econ(g, out):
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.model_selection import GroupKFold
    from sklearn.metrics import r2_score, mean_absolute_error
    r = pd.read_parquet(cache(out, g, "rounds"))
    ri = pd.read_parquet(cache(out, g, "rir"))
    r = r.merge(ri, on=["match_id", "round", "puuid"], how="left")
    X = r[ECON_NUM].copy()
    for c in ECON_CAT:
        X[c] = r[c].astype("category").cat.codes
    cat_mask = [False] * len(ECON_NUM) + [True] * len(ECON_CAT)
    y = r["rir"].values
    groups = r["match_id"].values
    oof = np.zeros(len(r))
    for k, (tr, te) in enumerate(GroupKFold(5).split(X, y, groups)):
        m = HistGradientBoostingRegressor(max_iter=200, learning_rate=0.08, max_leaf_nodes=31,
                                          min_samples_leaf=200, categorical_features=cat_mask,
                                          random_state=k)
        m.fit(X.iloc[tr], y[tr]); oof[te] = m.predict(X.iloc[te])
    r["rir_expected"] = oof
    r["ee"] = r["rir"] - r["rir_expected"]
    # linear baseline: spend only
    from sklearn.linear_model import LinearRegression
    oofl = np.zeros(len(r))
    for tr, te in GroupKFold(5).split(X, y, groups):
        lm = LinearRegression().fit(r[["spent", "loadout_value"]].values[tr], y[tr])
        oofl[te] = lm.predict(r[["spent", "loadout_value"]].values[te])
    rep = {"game": g, "player_rounds": int(len(r)),
           "model": "HistGradientBoostingRegressor, 5-fold GroupKFold by match (out-of-fold)",
           "r2_oof": float(r2_score(y, oof)), "mae_oof": float(mean_absolute_error(y, oof)),
           "r2_oof_linear_spend_only": float(r2_score(y, oofl))}
    json.dump(rep, open(os.path.join(out, f"{g}_econ_model.json"), "w"), indent=2)
    keep = ["match_id", "series_id", "map", "round", "game_start", "venue", "player", "puuid",
            "team", "side", "won", "kast", "main_role", "role_round", "role_source", "igl",
            "spent", "loadout_value", "cash_before_buy", "own_buy", "opp_buy", "equipment_gap",
            "kills", "deaths", "assists", "rir", "rir_expected", "ee"]
    r[[c for c in keep if c in r]].to_parquet(cache(out, g, "econ"), index=False)
    print(json.dumps(rep, indent=1))


# ------------------------------------------------------------------ change point
def change_point(s, min_seg=8, n_perm=500, seed=0):
    """Single mean-shift change point (max Welch t over all splits),
    significance by permutation of the max statistic. Returns (k, t, p,
    mean_before, mean_after) with k = number of matches before the change."""
    s = np.asarray(s, float); n = len(s)
    if n < 2 * min_seg + 4:
        return (np.nan,) * 5
    def maxt(M):
        M = np.atleast_2d(M)
        c1 = np.cumsum(M, 1); c2 = np.cumsum(M ** 2, 1)
        k = np.arange(min_seg, n - min_seg + 1)
        s1, q1 = c1[:, k - 1], c2[:, k - 1]
        s2, q2 = c1[:, -1:] - s1, c2[:, -1:] - q1
        n1, n2 = k, n - k
        m1, m2 = s1 / n1, s2 / n2
        v1 = np.maximum(q1 / n1 - m1 ** 2, 1e-9) * n1 / (n1 - 1)
        v2 = np.maximum(q2 / n2 - m2 ** 2, 1e-9) * n2 / (n2 - 1)
        t = np.abs(m1 - m2) / np.sqrt(v1 / n1 + v2 / n2)
        return t.max(1), k[t.argmax(1)]
    t0, k0 = maxt(s)
    rng = np.random.default_rng(seed)
    P = np.array([rng.permutation(s) for _ in range(n_perm)])
    tp, _ = maxt(P)
    p = (1 + (tp >= t0[0]).sum()) / (n_perm + 1)
    k = int(k0[0])
    return k, float(t0[0]), float(p), float(s[:k].mean()), float(s[k:].mean())


# ------------------------------------------------------------------ agg
def zrole(df, col, role="main_role"):
    m = df.groupby(role)[col].transform("mean")
    s = df.groupby(role)[col].transform("std").replace(0, np.nan)
    return ((df[col] - m) / s).fillna(0)


def stage_agg(g, out):
    from scipy import stats
    r = pd.read_parquet(cache(out, g, "econ"))
    r["buy_full"] = (r["own_buy"] == "full").astype(int)
    r["buy_eco"] = (r["own_buy"] == "eco").astype(int)
    r["buy_force"] = (r["own_buy"] == "force").astype(int)
    r["ee_full"] = np.where(r.buy_full == 1, r.ee, np.nan)
    r["ee_eco"] = np.where(r.buy_eco == 1, r.ee, np.nan)
    r["ee_force"] = np.where(r.buy_force == 1, r.ee, np.nan)
    r["kast"] = pd.to_numeric(r["kast"], errors="coerce")

    # ---------- player-match table
    pm = (r.groupby(["puuid", "match_id"])
          .agg(player=("player", "last"), team=("team", "last"), map=("map", "first"),
               venue=("venue", "first"), game_start=("game_start", "first"),
               main_role=("main_role", "first"), igl=("igl", "max"),
               rounds=("round", "size"), won_rounds=("won", "sum"),
               kills=("kills", "sum"), deaths=("deaths", "sum"), assists=("assists", "sum"),
               kast_pct=("kast", "mean"),
               spent=("spent", "sum"), mean_spend=("spent", "mean"),
               mean_loadout=("loadout_value", "mean"),
               rir_total=("rir", "sum"), rir_per_round=("rir", "mean"),
               expected_rir_per_round=("rir_expected", "mean"),
               ee_total=("ee", "sum"), ee_per_round=("ee", "mean"),
               ee_full_buy=("ee_full", "mean"), ee_eco=("ee_eco", "mean"),
               ee_force=("ee_force", "mean"))
          .reset_index())
    pm["kast_pct"] *= 100
    pm["impact_per_1000"] = pm["rir_total"] / (pm["spent"] / 1000).replace(0, np.nan)
    # skill indices (100 = role average match, 15 = 1 SD), computed within role
    pm["performance_skill"] = 100 + 15 * zrole(pm, "rir_per_round")
    pm["economic_skill"] = 100 + 15 * zrole(pm, "ee_per_round")
    pm["skill_index"] = (pm["performance_skill"] + pm["economic_skill"]) / 2
    pm = pm.sort_values(["puuid", "game_start", "match_id"])
    pm["match_no"] = pm.groupby("puuid").cumcount() + 1
    pm["matches_total"] = pm.groupby("puuid")["match_id"].transform("size")

    # ---------- player economic parameters (all matches)
    agg = dict(player=("player", "last"), team=("team", "last"), main_role=("main_role", "first"),
               igl=("igl", "max"), role_source=("role_source", "first"),
               rounds=("round", "size"), matches=("match_id", "nunique"),
               win_pct=("won", "mean"), mean_spend=("spent", "mean"),
               mean_loadout=("loadout_value", "mean"), mean_cash_before_buy=("cash_before_buy", "mean"),
               full_buy_pct=("buy_full", "mean"), eco_pct=("buy_eco", "mean"),
               force_pct=("buy_force", "mean"),
               rir_per_round=("rir", "mean"), expected_rir_per_round=("rir_expected", "mean"),
               ee_per_round=("ee", "mean"), ee_sd=("ee", "std"),
               ee_full_buy=("ee_full", "mean"), ee_eco=("ee_eco", "mean"),
               ee_force=("ee_force", "mean"),
               total_spent=("spent", "sum"), total_rir=("rir", "sum"))
    pp = r.groupby("puuid").agg(**agg).reset_index()
    pp["win_pct"] *= 100
    for c in ["full_buy_pct", "eco_pct", "force_pct"]: pp[c] *= 100
    pp["impact_per_1000_spent"] = pp["total_rir"] / (pp["total_spent"] / 1000).replace(0, np.nan)
    pp["economic_output_total"] = r.groupby("puuid")["ee"].sum().values  # win-% points above expected
    pp["ee_se"] = pp["ee_sd"] / np.sqrt(pp["rounds"])
    pp["ee_ci_low"] = pp["ee_per_round"] - 1.96 * pp["ee_se"]
    pp["ee_ci_high"] = pp["ee_per_round"] + 1.96 * pp["ee_se"]
    # empirical-Bayes shrinkage of EE toward 0 (role-free)
    big = pp[pp.rounds >= MIN_ROUNDS_PLAYER]
    var_obs = big["ee_per_round"].var()
    noise = (big["ee_se"] ** 2).mean()
    tau2 = max(var_obs - noise, 1e-6)
    pp["ee_shrunk"] = pp["ee_per_round"] * tau2 / (tau2 + pp["ee_se"] ** 2)
    pp["reliability"] = tau2 / (tau2 + pp["ee_se"] ** 2)

    # ---------- role thresholds (players with >=100 rounds)
    thr = (pp[pp.rounds >= MIN_ROUNDS_PLAYER].groupby("main_role")["ee_shrunk"]
           .agg(players="size", p25=lambda s: s.quantile(.25), median="median",
                p75=lambda s: s.quantile(.75), mean="mean", sd="std").reset_index())
    pp = pp.merge(thr[["main_role", "p25", "p75"]], on="main_role", how="left")
    pp["economic_tier"] = np.select([pp.ee_shrunk >= pp.p75, pp.ee_shrunk <= pp.p25],
                                    ["Good", "Low"], "Average")
    pp.loc[pp.rounds < MIN_ROUNDS_PLAYER, "economic_tier"] = "Insufficient (<100 rounds)"
    pp["significance"] = np.select([pp.ee_ci_low > 0, pp.ee_ci_high < 0],
                                   ["above expected (95% CI)", "below expected (95% CI)"],
                                   "not distinguishable")
    pp = pp.rename(columns={"p25": "role_low_threshold", "p75": "role_good_threshold"})
    pp["economic_percentile_in_role"] = (pp[pp.rounds >= MIN_ROUNDS_PLAYER]
                                         .groupby("main_role")["ee_shrunk"].rank(pct=True) * 100)

    # buy-type x role thresholds table (economic context)
    bt = (r.groupby(["main_role", "own_buy"])
          .agg(rounds=("ee", "size"), mean_rir=("rir", "mean"), mean_expected=("rir_expected", "mean"),
               mean_spend=("spent", "mean"), win_pct=("won", "mean")).reset_index())
    bt["win_pct"] *= 100

    # ---------- 50-match skill dynamics
    rows = []
    tl = []
    for pid, d in pm.groupby("puuid"):
        d = d.sort_values(["game_start", "match_id"]).tail(WINDOW).copy()
        n = len(d)
        d["window_match_no"] = np.arange(1, n + 1)
        s = d["skill_index"].values
        d["rolling10_skill"] = pd.Series(s).rolling(10, min_periods=3).mean().values
        d["ewma_skill"] = pd.Series(s).ewm(alpha=0.2).mean().values
        d["cumulative_avg_skill"] = pd.Series(s).expanding().mean().values
        d["skill_change_vs_prev"] = pd.Series(s).diff().values
        tl.append(d)
        if n >= 5:
            lr = stats.linregress(np.arange(n), s)
            slope, p = lr.slope, lr.pvalue
            tau, ptau = stats.kendalltau(np.arange(n), s)
        else:
            slope = p = tau = ptau = np.nan
        cp_k, cp_t, cp_p, cp_m1, cp_m2 = change_point(s)
        cp_sig = bool(cp_p < 0.05) if not np.isnan(cp_p) else False
        cp_date = (pd.to_datetime(d.game_start.iloc[int(cp_k)], unit="ms").date()
                   if cp_sig else None)
        d["after_change_point"] = ((d.window_match_no > cp_k).astype(int)
                                   if cp_sig else 0)
        k = min(10, max(1, n // 3))
        first, last = s[:k].mean(), s[-k:].mean()
        trend = "Insufficient (<5 matches)" if n < 5 else (
            "Improving" if (p < 0.05 and slope > 0) else
            "Declining" if (p < 0.05 and slope < 0) else "Stable")
        rows.append(dict(
            puuid=pid, player=d.player.iloc[-1], team=d.team.iloc[-1], main_role=d.main_role.iloc[0],
            igl=int(d.igl.max()), matches_in_window=n, matches_total=int(d.matches_total.iloc[0]),
            full_50_window=n >= WINDOW, rounds_in_window=int(d.rounds.sum()),
            first_match_date=pd.to_datetime(d.game_start.iloc[0], unit="ms").date(),
            last_match_date=pd.to_datetime(d.game_start.iloc[-1], unit="ms").date(),
            skill_avg=s.mean(), skill_sd=s.std(ddof=1) if n > 1 else np.nan,
            skill_ci_low=s.mean() - 1.96 * (s.std(ddof=1) / np.sqrt(n)) if n > 1 else np.nan,
            skill_ci_high=s.mean() + 1.96 * (s.std(ddof=1) / np.sqrt(n)) if n > 1 else np.nan,
            performance_skill_avg=d.performance_skill.mean(), economic_skill_avg=d.economic_skill.mean(),
            rir_per_round_avg=d.rir_total.sum() / d.rounds.sum(),
            ee_per_round_avg=d.ee_total.sum() / d.rounds.sum(),
            skill_peak=s.max(), skill_low=s.min(),
            first_k_avg=first, last_k_avg=last, k_used=k, form_change=last - first,
            last10_vs_window=s[-min(10, n):].mean() - s.mean(),
            ewma_latest=d.ewma_skill.iloc[-1],
            trend_slope_per_match=slope, trend_change_over_window=slope * (n - 1) if n >= 5 else np.nan,
            trend_p_value=p, kendall_tau=tau, kendall_p=ptau, trend=trend,
            consistency_cv_pct=100 * s.std(ddof=1) / s.mean() if n > 1 else np.nan,
            change_point_found=cp_sig,
            change_point_after_match=(int(cp_k) if cp_sig else np.nan),
            change_point_date=cp_date,
            skill_before_change=(cp_m1 if cp_sig else np.nan),
            skill_after_change=(cp_m2 if cp_sig else np.nan),
            change_point_shift=((cp_m2 - cp_m1) if cp_sig else np.nan),
            change_point_p=cp_p,
            pct_matches_above_100=100 * (s > 100).mean()))
    sk = pd.DataFrame(rows)
    # Benjamini-Hochberg FDR across players for change points and trends
    def bh(p):
        p = pd.Series(p); m = p.notna(); q = pd.Series(np.nan, index=p.index)
        pv = p[m].sort_values(); n_ = len(pv)
        if n_:
            adj = (pv * n_ / np.arange(1, n_ + 1))[::-1].cummin()[::-1].clip(upper=1)
            q[adj.index] = adj
        return q
    os.makedirs(os.path.join(out, g), exist_ok=True)
    sk["change_point_q_fdr"] = bh(sk["change_point_p"])
    sk["trend_q_fdr"] = bh(sk["trend_p_value"])
    sk["change_point_confirmed_fdr"] = sk["change_point_q_fdr"] < 0.10
    sk = sk.merge(pp[["puuid", "economic_tier", "ee_shrunk", "role_good_threshold",
                      "role_low_threshold"]], on="puuid", how="left")
    # skill-level thresholds: P25 / P75 of window-average skill within role,
    # computed on players with >=20 matches in their window
    q = (sk[sk.matches_in_window >= 20].groupby("main_role")["skill_avg"]
         .quantile([.25, .75]).unstack().rename(columns={.25: "skill_low_threshold",
                                                         .75: "skill_good_threshold"}))
    sk = sk.merge(q, left_on="main_role", right_index=True, how="left")
    sk["skill_level"] = np.select([sk.skill_avg >= sk.skill_good_threshold,
                                   sk.skill_avg <= sk.skill_low_threshold], ["Good", "Low"], "Average")
    sk.loc[sk.matches_in_window < 20, "skill_level"] += " (provisional, <20 matches)"
    q.reset_index().round(2).to_csv(os.path.join(out, g, "role_skill_thresholds.csv"), index=False)
    timeline = pd.concat(tl)

    od = os.path.join(out, g); os.makedirs(od, exist_ok=True)
    rnd = lambda df: df.round(4)
    rnd(pm).to_csv(f"{od}/player_match_economic.csv", index=False)
    rnd(pp.sort_values(["main_role", "ee_shrunk"], ascending=[True, False])).to_csv(
        f"{od}/player_economic_parameters.csv", index=False)
    rnd(thr).to_csv(f"{od}/role_economic_thresholds.csv", index=False)
    rnd(bt).to_csv(f"{od}/role_buytype_economy.csv", index=False)
    rnd(sk.sort_values("skill_avg", ascending=False)).to_csv(f"{od}/player_skill_last50.csv", index=False)
    keepcols = ["puuid", "player", "team", "main_role", "window_match_no", "match_id", "map",
                "venue", "game_start", "rounds", "kills", "deaths", "assists", "mean_spend",
                "rir_per_round", "expected_rir_per_round", "ee_per_round", "impact_per_1000",
                "performance_skill", "economic_skill", "skill_index", "rolling10_skill",
                "ewma_skill", "cumulative_avg_skill", "skill_change_vs_prev", "after_change_point"]
    timeline["date"] = pd.to_datetime(timeline.game_start, unit="ms").dt.date
    rnd(timeline[keepcols[:8] + ["date"] + keepcols[8:]]).to_csv(
        f"{od}/player_skill_timeline_last50.csv", index=False)
    print(g, "player-matches", len(pm), "players", len(pp))
    print(thr.round(3).to_string())
    print(pp[pp.rounds >= MIN_ROUNDS_PLAYER].economic_tier.value_counts())
    print(sk.trend.value_counts()); print("full 50 window:", int(sk.full_50_window.sum()))
    f = sk[sk.matches_in_window >= 20]
    print("change points (20+ matches):", int(f.change_point_found.sum()), "of", len(f),
          "| up:", int((f.change_point_shift > 0).sum()), "down:", int((f.change_point_shift < 0).sum()),
          "| survive FDR q<0.10:", int(f.change_point_confirmed_fdr.sum()),
          "| trends surviving FDR:", int((f.trend_q_fdr < 0.10).sum()))
    print("skill-EE corr", np.corrcoef(pm.skill_index, pm.ee_per_round)[0, 1])


# ------------------------------------------------------------------ plots
def stage_plots(g, out):
    import matplotlib; matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    od = os.path.join(out, g); pdir = os.path.join(out, "plots"); os.makedirs(pdir, exist_ok=True)
    pp = pd.read_csv(f"{od}/player_economic_parameters.csv")
    thr = pd.read_csv(f"{od}/role_economic_thresholds.csv")
    sk = pd.read_csv(f"{od}/player_skill_last50.csv")
    tl = pd.read_csv(f"{od}/player_skill_timeline_last50.csv")
    title = {"csgo": "CS:GO", "cs2": "CS2", "valorant": "VALORANT"}[g]
    C = {"Good": "#1b9e77", "Average": "#9e9e9e", "Low": "#d95f02"}
    plt.rcParams.update({"font.size": 11, "axes.spines.top": False, "axes.spines.right": False})

    # 1. role threshold strip plot
    big = pp[pp.rounds >= MIN_ROUNDS_PLAYER]
    roles = list(thr.sort_values("median", ascending=False).main_role)
    fig, ax = plt.subplots(figsize=(11, 6))
    rng = np.random.default_rng(0)
    for i, ro in enumerate(roles):
        d = big[big.main_role == ro]
        x = i + rng.uniform(-0.28, 0.28, len(d))
        ax.scatter(x, d.ee_shrunk, s=18, c=[C[t] for t in d.economic_tier], alpha=.8, lw=0)
        t = thr[thr.main_role == ro].iloc[0]
        ax.hlines([t.p75], i - .4, i + .4, color=C["Good"], lw=2.5)
        ax.hlines([t.p25], i - .4, i + .4, color=C["Low"], lw=2.5)
        ax.text(i + .42, t.p75, f"{t.p75:+.2f}", va="center", fontsize=9, color=C["Good"])
        ax.text(i + .42, t.p25, f"{t.p25:+.2f}", va="center", fontsize=9, color=C["Low"])
    ax.axhline(0, color="k", lw=.8, ls=":")
    ax.set_xticks(range(len(roles)))
    ax.set_xticklabels([f"{r}\n(n={int((big.main_role == r).sum())})" for r in roles])
    ax.set_ylabel("Economic Efficiency (win-% points per round\nabove expected for spend)")
    ax.set_title(f"{title}: role-wise economic performance thresholds (players with 100+ rounds)")
    for k in ["Good", "Average", "Low"]:
        ax.scatter([], [], c=C[k], label=k)
    ax.legend(title="Tier", frameon=False, loc="upper right")
    fig.tight_layout(); fig.savefig(f"{pdir}/{g}_role_thresholds.png", dpi=160); plt.close(fig)

    # 2. round-level: impact by spend bracket, split by player economic tier
    r = pd.read_parquet(cache(out, g, "econ"), columns=["puuid", "spent", "rir", "rir_expected"])
    r = r.merge(pp[["puuid", "economic_tier"]], on="puuid")
    r = r[r.economic_tier.isin(["Good", "Average", "Low"])]
    bins = [0, 500, 1000, 1500, 2000, 2500, 3000, 3500, 4000, 4500, 5000, 6000, 20000]
    labels = ["<500", "500-1k", "1-1.5k", "1.5-2k", "2-2.5k", "2.5-3k", "3-3.5k", "3.5-4k",
              "4-4.5k", "4.5-5k", "5-6k", "6k+"]
    r["bracket"] = pd.cut(r.spent, bins, labels=labels, right=False)
    fig, ax = plt.subplots(figsize=(11, 6))
    x = np.arange(len(labels))
    e = r.groupby("bracket", observed=False).rir_expected.mean().reindex(labels)
    ax.plot(x, e.values, color="k", lw=2.5, label="expected impact for that spend (ML)")
    for t in ["Good", "Average", "Low"]:
        m = r[r.economic_tier == t].groupby("bracket", observed=False).rir.mean().reindex(labels)
        ax.plot(x, m.values, "o-", color=C[t], lw=1.8, label=f"actual — {t} players")
    ax.set_xticks(x); ax.set_xticklabels(labels, rotation=0, fontsize=9)
    ax.set_xlabel("money spent in the round ($)")
    ax.set_ylabel("Round Impact Rating (win-% points)")
    ax.axhline(0, color="k", lw=.5, ls=":")
    ax.set_title(f"{title}: impact per round at each spend level — gap to black line = economic efficiency")
    ax.legend(frameon=False)
    fig.tight_layout(); fig.savefig(f"{pdir}/{g}_spend_vs_impact.png", dpi=160); plt.close(fig)

    # 3. skill dynamics for 6 players with the longest windows (top/bottom trend)
    full = sk[sk.matches_in_window >= min(WINDOW, sk.matches_in_window.max())]
    if len(full) < 6:
        full = sk.sort_values("matches_in_window", ascending=False).head(30)
    pick = pd.concat([full.sort_values("trend_slope_per_match", ascending=False).head(2),
                      full.sort_values("skill_avg", ascending=False).head(2),
                      full.sort_values("trend_slope_per_match").head(2)]).drop_duplicates("puuid").head(6)
    fig, axes = plt.subplots(2, 3, figsize=(14, 7), sharey=True)
    for ax, (_, p) in zip(axes.ravel(), pick.iterrows()):
        d = tl[tl.puuid == p.puuid]
        ax.plot(d.window_match_no, d.skill_index, "o", ms=3, color="#bbbbbb")
        ax.plot(d.window_match_no, d.rolling10_skill, color="#1f77b4", lw=2, label="10-match rolling")
        ax.plot(d.window_match_no, d.ewma_skill, color="#ff7f0e", lw=1.5, label="EWMA")
        x = d.window_match_no.values
        ax.plot(x, p.skill_avg + p.trend_slope_per_match * (x - x.mean()), "k--", lw=1)
        ax.axhline(p.skill_avg, color="#1f77b4", ls=":", lw=1)
        ax.axhline(100, color="k", lw=.5)
        ax.set_title(f"{p.player} ({p.main_role})\navg {p.skill_avg:.1f} · {p.trend} "
                     f"({p.trend_change_over_window:+.1f} over {int(p.matches_in_window)})", fontsize=10)
    axes[0, 0].legend(frameon=False, fontsize=8)
    for ax in axes[1]: ax.set_xlabel("match in last-50 window")
    for ax in axes[:, 0]: ax.set_ylabel("Skill Index (100 = role avg)")
    fig.suptitle(f"{title}: skill dynamics over each player's last {WINDOW} matches", y=1.0)
    fig.tight_layout(); fig.savefig(f"{pdir}/{g}_skill_dynamics.png", dpi=160, bbox_inches="tight"); plt.close(fig)

    # 4. trend summary bars
    fig, ax = plt.subplots(figsize=(8, 4.5))
    s = sk[sk.matches_in_window >= 20]
    ct = pd.crosstab(s.main_role, s.trend)
    ct = ct[[c for c in ["Improving", "Stable", "Declining"] if c in ct]]
    ct.plot.barh(stacked=True, ax=ax, color={"Improving": "#1b9e77", "Stable": "#bdbdbd", "Declining": "#d95f02"})
    ax.set_xlabel("players (20+ matches in window)"); ax.set_ylabel("")
    ax.set_title(f"{title}: skill trend over last {WINDOW} matches\n(linear trend p<0.05, before FDR correction; after FDR almost all are Stable)", fontsize=11)
    ax.legend(frameon=False, loc="lower right")
    fig.tight_layout(); fig.savefig(f"{pdir}/{g}_trend_by_role.png", dpi=160); plt.close(fig)
    print("plots written", os.listdir(pdir))


# ------------------------------------------------------------------ wpa (CS2 demo players)
WPA_FILE = os.path.expanduser("~/mnt/valoskill_cs2_positions/role_parameters/player_round_impact.csv")


def stage_wpa(g, out):
    """Compare the outcome-based Round Impact Rating with event-level Win
    Probability Added (from 410 parsed CS2 demos, tick-level state model),
    and build WPA-based economic tiers for the demo players."""
    assert g == "cs2", "event-level WPA exists only for the CS2 demos"
    from scipy import stats
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    w = pd.read_csv(WPA_FILE, usecols=["match_id", "round", "puuid", "won", "spent", "impact",
                                       "impact_expected", "econ_efficiency"])
    w["match_id"] = w["match_id"].astype(str)
    for c in ["impact", "impact_expected", "econ_efficiency"]:
        w[c] = pd.to_numeric(w[c], errors="coerce") * 100   # -> win-% points
    e = pd.read_parquet(cache(out, g, "econ"))
    m = w.merge(e[["match_id", "round", "puuid", "player", "main_role", "rir", "ee"]],
                on=["match_id", "round", "puuid"], how="inner")
    rep = {"demo_player_rounds_matched": int(len(m)), "demo_player_rounds_total": int(len(w))}
    rep["round_level_pearson_rir_vs_wpa"] = float(m[["rir", "impact"]].corr().iloc[0, 1])
    rep["round_level_spearman_rir_vs_wpa"] = float(stats.spearmanr(m.rir, m.impact)[0])
    # outcome leakage check: how much each measure differs between won and lost rounds
    for c, name in [("rir", "outcome_rir"), ("impact", "event_wpa")]:
        rep[f"{name}_mean_won_rounds"] = float(m.loc[m.won == 1, c].mean())
        rep[f"{name}_mean_lost_rounds"] = float(m.loc[m.won == 0, c].mean())
    p = (m.groupby("puuid").agg(player=("player", "last"), main_role=("main_role", "first"),
                                demo_rounds=("round", "size"), rir_per_round=("rir", "mean"),
                                ee_outcome_per_round=("ee", "mean"), wpa_per_round=("impact", "mean"),
                                wpa_expected_per_round=("impact_expected", "mean"),
                                ee_wpa_per_round=("econ_efficiency", "mean"),
                                ee_wpa_sd=("econ_efficiency", "std")).reset_index())
    big = p[p.demo_rounds >= MIN_ROUNDS_PLAYER].copy()
    rep["players_100plus_demo_rounds"] = int(len(big))
    rep["player_level_pearson_impact"] = float(big[["rir_per_round", "wpa_per_round"]].corr().iloc[0, 1])
    rep["player_level_pearson_ee"] = float(big[["ee_outcome_per_round", "ee_wpa_per_round"]].corr().iloc[0, 1])
    rep["player_level_spearman_ee"] = float(stats.spearmanr(big.ee_outcome_per_round, big.ee_wpa_per_round)[0])
    def tier(df, col):
        q = df.groupby("main_role")[col].transform
        return np.select([df[col] >= q(lambda s: s.quantile(.75)),
                          df[col] <= q(lambda s: s.quantile(.25))], ["Good", "Low"], "Average")
    big["tier_outcome_rir"] = tier(big, "ee_outcome_per_round")
    big["tier_event_wpa"] = tier(big, "ee_wpa_per_round")
    from sklearn.metrics import cohen_kappa_score
    rep["tier_agreement_pct"] = float(100 * (big.tier_outcome_rir == big.tier_event_wpa).mean())
    rep["tier_cohen_kappa"] = float(cohen_kappa_score(big.tier_outcome_rir, big.tier_event_wpa))
    rep["opposite_tiers_pct"] = float(100 * (((big.tier_outcome_rir == "Good") & (big.tier_event_wpa == "Low")) |
                                             ((big.tier_outcome_rir == "Low") & (big.tier_event_wpa == "Good"))).mean())
    od = os.path.join(out, g); os.makedirs(od, exist_ok=True)
    big.round(4).sort_values("ee_wpa_per_round", ascending=False).to_csv(
        f"{od}/wpa_vs_outcome_impact_players.csv", index=False)
    json.dump(rep, open(os.path.join(out, "cs2_wpa_comparison.json"), "w"), indent=2)
    pdir = os.path.join(out, "plots"); os.makedirs(pdir, exist_ok=True)
    fig, ax = plt.subplots(figsize=(7.5, 6))
    col = {"Good": "#1b9e77", "Average": "#9e9e9e", "Low": "#d95f02"}
    ax.scatter(big.ee_outcome_per_round, big.ee_wpa_per_round, s=22, lw=0, alpha=.85,
               c=[col[t] for t in big.tier_event_wpa])
    ax.axhline(0, color="k", lw=.5); ax.axvline(0, color="k", lw=.5)
    ax.set_xlabel("Economic Efficiency — outcome-based RIR (win-% pts/round)")
    ax.set_ylabel("Economic Efficiency — event-level WPA (win-% pts/round)")
    ax.set_title(f"CS2 demo players (n={len(big)}): r = {rep['player_level_pearson_ee']:.2f}, "
                 f"tier agreement {rep['tier_agreement_pct']:.0f}%", fontsize=11)
    for k in col: ax.scatter([], [], c=col[k], label=f"{k} (WPA tier)")
    ax.legend(frameon=False, fontsize=9)
    plt.rcParams.update({"axes.spines.top": False})
    fig.tight_layout(); fig.savefig(f"{pdir}/cs2_wpa_vs_outcome.png", dpi=160); plt.close(fig)
    print(json.dumps(rep, indent=1))


# ------------------------------------------------------------------ transfer
def stage_transfer(g, out):
    """Cross-game check: train the expected-impact model on one game and test
    on another. Money is put on a common scale (spend / that game's median
    full-buy loadout) so dollars and credits are comparable."""
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.metrics import r2_score
    games = ["csgo", "cs2", "valorant"]
    feats = ["spent_n", "loadout_n", "own_team_n", "opp_team_n", "gap_n", "pistol_round",
             "round_no", "score_diff", "loss_streak", "buy_c", "opp_buy_c", "is_attack"]
    D = {}
    for gg in games:
        r = pd.read_parquet(cache(out, gg, "rounds"))
        ri = pd.read_parquet(cache(out, gg, "rir"))
        r = r.merge(ri, on=["match_id", "round", "puuid"])
        fb = r.loc[r.own_buy == "full", "loadout_value"].median()
        r["spent_n"] = r.spent / fb; r["loadout_n"] = r.loadout_value / fb
        r["own_team_n"] = r.own_team_loadout / (5 * fb); r["opp_team_n"] = r.opp_team_loadout / (5 * fb)
        r["gap_n"] = r.equipment_gap / (5 * fb)
        r["buy_c"] = r.own_buy.map({"eco": 0, "force": 1, "full": 2, "pistol": 3}).fillna(1)
        r["opp_buy_c"] = r.opp_buy.map({"eco": 0, "force": 1, "full": 2, "pistol": 3}).fillna(1)
        r["is_attack"] = r.side.astype(str).str.lower().isin(["attack", "t"]).astype(int)
        r = r.sample(min(len(r), 300000), random_state=0)
        D[gg] = r
    rows = []
    for tr in games + ["pooled"]:
        if tr == "pooled":
            Xtr = pd.concat([D[x][feats] for x in games]); ytr = pd.concat([D[x]["rir"] for x in games])
        else:
            Xtr, ytr = D[tr][feats], D[tr]["rir"]
        half = {x: D[x].match_id.isin(D[x].match_id.drop_duplicates().sample(frac=.5, random_state=1)) for x in games}
        m = HistGradientBoostingRegressor(max_iter=200, learning_rate=0.08, min_samples_leaf=200,
                                          categorical_features=[f in ("buy_c", "opp_buy_c") for f in feats],
                                          random_state=0)
        if tr != "pooled":
            m.fit(Xtr[half[tr]], ytr[half[tr]])
        else:
            msk = pd.concat([half[x] for x in games])
            m.fit(Xtr[msk.values], ytr[msk.values])
        for te in games:
            hold = ~half[te]   # held-out matches of the test game
            rows.append({"train": tr, "test": te,
                         "r2": r2_score(D[te].rir[hold], m.predict(D[te][feats][hold]))})
    t = pd.DataFrame(rows).pivot(index="train", columns="test", values="r2").round(4)
    t.to_csv(os.path.join(out, "cross_game_transfer_r2.csv"))
    # side-by-side comparison of the three games
    comp = []
    for gg in games:
        im = json.load(open(os.path.join(out, f"{gg}_impact_model.json")))
        ec = json.load(open(os.path.join(out, f"{gg}_econ_model.json")))
        th = pd.read_csv(os.path.join(out, gg, "role_economic_thresholds.csv"))
        sk = pd.read_csv(os.path.join(out, gg, "player_skill_last50.csv"))
        wv = im["weights_win_prob_points_per_unit"]
        comp.append({"game": gg, "player_rounds": ec["player_rounds"], "players": len(sk),
                     "players_full_50": int(sk.full_50_window.sum()),
                     "impact_auc_oof": round(im["lpm_auc_oof"], 4),
                     "economy_only_auc": round(im["auc_oof_economy_only"], 4),
                     "expected_impact_r2": round(ec["r2_oof"], 4),
                     "w_kill": round(wv["kills"], 2), "w_death": round(wv["deaths"], 2),
                     "w_opening_kill_net": round(wv["kills"] + wv["first_kill"], 2),
                     "w_plant": round(wv["planted_spike"], 2), "w_defuse": round(wv["defused_spike"], 2),
                     "good_threshold_range": f"{th.p75.min():+.2f} to {th.p75.max():+.2f}",
                     "low_threshold_range": f"{th.p25.min():+.2f} to {th.p25.max():+.2f}",
                     "change_points_fdr": int(sk.get("change_point_confirmed_fdr", pd.Series(dtype=bool)).sum())})
    pd.DataFrame(comp).to_csv(os.path.join(out, "cross_game_comparison.csv"), index=False)
    print(t.to_string()); print(pd.DataFrame(comp).T.to_string())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--game", required=True, choices=["csgo", "cs2", "valorant"])
    ap.add_argument("--stage", required=True)
    ap.add_argument("--out", default=f"{BASE}/output_econ_skill")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    {"prep": stage_prep, "impact": stage_impact, "econ": stage_econ,
     "agg": stage_agg, "plots": stage_plots, "wpa": stage_wpa,
     "transfer": stage_transfer}[a.stage](a.game, a.out)
