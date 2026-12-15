"""Builds docs/data/*.json for the website from the repo CSVs.
usage: python cross_game/build_site_data.py   (needs pandas, numpy)
"""
import json, os, math
import pandas as pd, numpy as np
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # repo root
OUT = f"{R}/docs/data"; os.makedirs(OUT, exist_ok=True)
GAMES = {"valorant": f"{R}/VALORANT/economic_skill", "csgo": f"{R}/CS/CSGO/economic_skill", "cs2": f"{R}/CS/CS2/economic_skill"}
def r(x, n=3):
    try:
        if x is None or (isinstance(x, float) and math.isnan(x)): return None
    except Exception: pass
    if isinstance(x, (np.floating, float)): return round(float(x), n)
    if isinstance(x, (np.integer,)): return int(x)
    if isinstance(x, (np.bool_,)): return bool(x)
    return x
summary = {}
for g, d in GAMES.items():
    pp = pd.read_csv(f"{d}/player_economic_parameters.csv")
    sk = pd.read_csv(f"{d}/player_skill_last50.csv")
    tl = pd.read_csv(f"{d}/player_skill_timeline_last50.csv")
    thr = pd.read_csv(f"{d}/role_economic_thresholds.csv")
    sthr = pd.read_csv(f"{d}/role_skill_thresholds.csv")
    bt = pd.read_csv(f"{d}/role_buytype_economy.csv")
    imp = json.load(open(f"{d}/{g}_impact_model.json")); eco = json.load(open(f"{d}/{g}_econ_model.json"))
    pp = pp[pp.rounds >= 100].copy()
    m = pp.merge(sk[["puuid","matches_in_window","skill_avg","skill_sd","skill_ci_low","skill_ci_high","skill_peak","skill_low",
                     "form_change","ewma_latest","trend","trend_slope_per_match","trend_change_over_window","trend_p_value","trend_q_fdr",
                     "change_point_found","change_point_q_fdr","skill_level","first_match_date","last_match_date","performance_skill_avg","economic_skill_avg"]],
                 on="puuid", how="left")
    m = m.sort_values("ee_shrunk", ascending=False).reset_index(drop=True)
    players = []
    anon = (g == "valorant")   # ranked (non-pro) players: do not publish Riot IDs
    for i, p in m.iterrows():
        players.append({"i": i, "n": (f"Player V-{i+1:04d}" if anon else p.player), "t": ("" if anon else (r(p.team) if isinstance(p.team, str) else "")), "r": p.main_role, "igl": int(p.igl),
            "rd": int(p.rounds), "m": int(p.matches), "w": r(p.win_pct, 1), "sp": r(p.mean_spend, 0),
            "fb": r(p.full_buy_pct, 1), "eb": r(p.eco_pct, 1), "fo": r(p.force_pct, 1),
            "rir": r(p.rir_per_round, 2), "exp": r(p.expected_rir_per_round, 2), "ee": r(p.ee_per_round, 2), "es": r(p.ee_shrunk, 3),
            "lo": r(p.ee_ci_low, 2), "hi": r(p.ee_ci_high, 2), "eef": r(p.ee_full_buy, 2), "eee": r(p.ee_eco, 2), "eeo": r(p.ee_force, 2),
            "ipk": r(p.impact_per_1000_spent, 2), "out": r(p.economic_output_total, 1), "tier": p.economic_tier, "sig": p.significance,
            "pct": r(p.economic_percentile_in_role, 0),
            "sw": r(p.matches_in_window), "sa": r(p.skill_avg, 1), "ssd": r(p.skill_sd, 1), "sl": r(p.skill_ci_low, 1), "sh": r(p.skill_ci_high, 1),
            "pk": r(p.skill_peak, 1), "lw": r(p.skill_low, 1), "fc": r(p.form_change, 1), "ew": r(p.ewma_latest, 1),
            "tr": p.trend if isinstance(p.trend, str) else None, "tc": r(p.trend_change_over_window, 1), "tp": r(p.trend_p_value, 3), "tq": r(p.trend_q_fdr, 3),
            "cp": bool(p.change_point_found) if not pd.isna(p.change_point_found) else False, "cq": r(p.change_point_q_fdr, 3),
            "lvl": p.skill_level if isinstance(p.skill_level, str) else None, "d0": r(p.first_match_date), "d1": r(p.last_match_date),
            "ps": r(p.performance_skill_avg, 1), "es2": r(p.economic_skill_avg, 1)})
    ids = dict(zip(m.puuid, m.index))
    tl = tl[tl.puuid.isin(ids)].sort_values(["puuid", "window_match_no"])
    timelines = {}
    for pid, d2 in tl.groupby("puuid"):
        timelines[str(ids[pid])] = {"d": [str(x) for x in d2.date], "mp": [str(x) for x in d2["map"]],
            "s": [r(x, 1) for x in d2.skill_index], "ro": [r(x, 1) for x in d2.rolling10_skill], "ew": [r(x, 1) for x in d2.ewma_skill],
            "k": [int(x) for x in d2.kills], "de": [int(x) for x in d2.deaths], "ee": [r(x, 2) for x in d2.ee_per_round]}
    data = {"game": g, "players": players,
            "thresholds": [{k: r(v) for k, v in row.items()} for row in thr.to_dict("records")],
            "skill_thresholds": [{k: r(v) for k, v in row.items()} for row in sthr.to_dict("records")],
            "buytype": [{k: r(v) for k, v in row.items()} for row in bt.to_dict("records")],
            "impact_model": imp, "econ_model": eco,
            "counts": {"players_all": int(len(sk)), "players_100": int(len(pp)), "full50": int(sk.full_50_window.sum()),
                       "trend": sk[sk.matches_in_window >= 20].trend.value_counts().to_dict(),
                       "cp_uncorrected": int(sk[sk.matches_in_window >= 20].change_point_found.sum()),
                       "cp_fdr": int(sk.change_point_confirmed_fdr.sum()), "n20": int((sk.matches_in_window >= 20).sum()),
                       "tiers": pp.economic_tier.value_counts().to_dict(), "sig": pp.significance.value_counts().to_dict(),
                       "roles": pp.main_role.value_counts().to_dict(), "player_rounds": eco["player_rounds"]}}
    json.dump(data, open(f"{OUT}/{g}.json", "w"), separators=(",", ":"))
    json.dump(timelines, open(f"{OUT}/{g}_timelines.json", "w"), separators=(",", ":"))
    summary[g] = data["counts"]
    print(g, len(players), "players;", os.path.getsize(f"{OUT}/{g}.json")//1024, "KB +", os.path.getsize(f"{OUT}/{g}_timelines.json")//1024, "KB timelines")
# cross game + wpa + role signatures
cg = pd.read_csv(f"{R}/cross_game/cross_game_comparison.csv")
tr = pd.read_csv(f"{R}/cross_game/cross_game_transfer_r2.csv")
w = pd.read_csv(f"{R}/CS/CS2/economic_skill/wpa_vs_outcome_impact_players.csv")
wj = json.load(open(f"{R}/CS/CS2/economic_skill/cs2_wpa_comparison.json"))
med = pd.read_csv(f"{R}/CS/CS2/demo_positions/role_parameters/role_parameter_medians_100plus.csv")
mr = pd.read_csv(f"{R}/CS/CS2/demo_positions/role_parameters/model_report.csv").to_dict("records")
cross = {"comparison": [{k: r(v) for k, v in row.items()} for row in cg.to_dict("records")],
         "transfer": [{k: r(v, 4) for k, v in row.items()} for row in tr.to_dict("records")],
         "wpa": {"summary": wj, "players": [[x.player, x.main_role, r(x.ee_outcome_per_round, 3), r(x.ee_wpa_per_round, 3), x.tier_event_wpa, x.tier_outcome_rir] for x in w.itertuples()]},
         "wp_model": [{k: r(v, 4) for k, v in row.items()} for row in mr],
         "role_medians": {"columns": list(med.columns), "rows": [[r(v, 3) for v in row] for row in med.itertuples(index=False)]}}
json.dump(cross, open(f"{OUT}/cross.json", "w"), separators=(",", ":"))
print("cross", os.path.getsize(f"{OUT}/cross.json")//1024, "KB"); print(list(med.columns)[:60])
