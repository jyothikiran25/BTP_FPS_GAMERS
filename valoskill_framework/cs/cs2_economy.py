"""
cs2_economy.py - replication of Xenopoulos, Coelho & Silva (2021), "Optimal Team Economic
Decisions in Counter-Strike" (arXiv:2109.12990) on professional CS2.

Data: sneakyzero/cs2-pro-round-economy (CC-BY-4.0): round economy and freeze-time
inventory from 1,988 pro CS2 maps (demoparser2), downloaded to ../cs_data/cs2_economy/.

Method (as in the paper)
  1. One row per team per round with the game state at the start of the round:
     own/opponent score and difference, side, team equipment carried in (round-start
     equipment value), team money before buying, and both teams' buy types.
  2. Buy types from the paper's Table 1 (team totals, $):
         Eco            equipment 0-3k,  spend 0-2k
         Low Buy        equipment 0-3k,  spend 2k-7.5k
         Half Buy       equipment 0-3k,  spend 7.5k-20k
         Hero Low Buy   equipment 3k-20k, spend 0-7.5k
         Hero Half Buy  equipment 3k-20k, spend 7.5k-17k
         Full Buy       equipment + spend >= 20k
  3. Game-level win probability P(team wins the map | round-start state, buy types),
     logistic regression (scores only) as baseline vs XGBoost; train on earlier maps,
     test on later maps (by date), log-loss.
  4. Optimal buy = the buy type with the highest predicted map-win probability among the
     buy types the team could afford (carried equipment fixes "hero" vs normal; money
     limits how much can be spent).
  5. Optimal Spending Error per team: OSE_T = mean over the team's rounds of
     (P(actual buy) - P(optimal buy))^2.
CS2 uses MR12: pistol rounds 1 and 13.

Usage: python cs2_economy.py [../cs_data/cs2_economy] [output_cs2_economy]
"""
import os
import sys

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss, roc_auc_score

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
E = "utf-8-sig"
SRC = sys.argv[1] if len(sys.argv) > 1 else "../cs_data/cs2_economy"
OUT = sys.argv[2] if len(sys.argv) > 2 else "output_cs2_economy"
os.makedirs(OUT, exist_ok=True)

BUYS = ["Eco", "Low Buy", "Half Buy", "Hero Low Buy", "Hero Half Buy", "Full Buy"]
SPEND_RANGE = {"Eco": (0, 2000), "Low Buy": (2000, 7500), "Half Buy": (7500, 20000),
               "Hero Low Buy": (0, 7500), "Hero Half Buy": (7500, 17000)}
PISTOL = (1, 13)
MIN_TEAM_ROUNDS = 100          # teams with fewer rounds are not ranked by OSE


def buy_type(eq, spend):
    if eq + spend >= 20000:
        return "Full Buy"
    if eq <= 3000:
        return "Eco" if spend < 2000 else "Low Buy" if spend < 7500 else "Half Buy"
    return "Hero Low Buy" if spend < 7500 else "Hero Half Buy"


def feasible(eq, money):
    """Buy types a team could choose: carried equipment fixes hero/non-hero; money caps spend."""
    out = []
    for b in BUYS:
        if b == "Full Buy":
            ok = eq + money >= 20000
        else:
            lo, hi = SPEND_RANGE[b]
            hero = b.startswith("Hero")
            ok = (eq > 3000) == hero and money >= lo and (eq + lo < 20000)
        if ok:
            out.append(b)
    return out


# ------------------------------------------------------------------ data
maps = pd.read_parquet(f"{SRC}/full_maps.parquet")
maps = maps[maps["analysis_eligible_v1"] & maps["structural_qc_pass"]]
rounds = pd.read_parquet(f"{SRC}/full_rounds.parquet")
team = pd.read_parquet(f"{SRC}/full_team_round_economy.parquet")
team = team[team["map_uid"].isin(maps["map_uid"])]
rounds = rounds[rounds["map_uid"].isin(maps["map_uid"])]

t = team.merge(rounds[["map_uid", "round_num", "winner_side"]], on=["map_uid", "round_num"], how="left")
t["money"] = t["team_balance"] + t["team_spend"]                  # cash before buying
t["eq"] = t["team_round_start_equip_value"]                       # equipment carried in
t["buy"] = [buy_type(e, s) for e, s in zip(t["eq"], t["team_spend"])]
t["won_round"] = (t["side"] == t["winner_side"]).astype(int)
t = t.sort_values(["map_uid", "round_num", "side"])
# score before the round, per roster
t["score"] = t.groupby(["map_uid", "roster_uid"])["won_round"].cumsum() - t["won_round"]
opp = t[["map_uid", "round_num", "side", "roster_uid", "score", "eq", "money", "buy"]].copy()
opp["side"] = opp["side"].map({"t": "ct", "ct": "t"})
t = t.merge(opp.add_prefix("opp_").rename(columns={"opp_map_uid": "map_uid", "opp_round_num": "round_num",
                                                    "opp_side": "side"}),
            on=["map_uid", "round_num", "side"], how="inner")
t = t.merge(maps[["map_uid", "match_date", "map_winner_roster_uid"]], on="map_uid")
t["won_map"] = (t["roster_uid"] == t["map_winner_roster_uid"]).astype(int)
t["score_diff"] = t["score"] - t["opp_score"]
t["is_t"] = (t["side"] == "t").astype(int)
t["team"] = t["team_name_resolved"].fillna("roster " + t["roster_uid"].str[:6])
t["match_date"] = pd.to_datetime(t["match_date"], utc=True)
print(f"{t['map_uid'].nunique()} maps, {t['round_num'].size // 2:,} rounds, {len(t):,} team-rounds")

# ------------------------------------------------------------------ model
NUM = ["score", "opp_score", "score_diff", "is_t", "eq", "money", "opp_eq", "opp_money"]


def design(d, buy=None):
    X = d[NUM].astype(float).copy()
    b = d["buy"] if buy is None else pd.Series(buy, index=d.index)
    for name in BUYS:
        X["buy_" + name] = (b == name).astype(float)
        X["opp_buy_" + name] = (d["opp_buy"] == name).astype(float)
    for m in sorted(t["map_name"].unique()):
        X["map_" + m] = (d["map_name"] == m).astype(float)
    return X


cut = t["match_date"].quantile(0.75)                     # train on the earliest 75% of maps, test on the rest
train, test = t[t["match_date"] <= cut], t[t["match_date"] > cut]
base = LogisticRegression(max_iter=2000).fit(train[["score", "opp_score", "score_diff"]], train["won_map"])
from xgboost import XGBClassifier  # noqa: E402
model = XGBClassifier(n_estimators=400, learning_rate=0.05, max_depth=4, subsample=0.8, eval_metric="logloss")
model.fit(design(train), train["won_map"])
p_base = base.predict_proba(test[["score", "opp_score", "score_diff"]])[:, 1]
p_xgb = model.predict_proba(design(test))[:, 1]
res = pd.DataFrame({"model": ["Logistic regression (scores only)", "XGBoost (scores + economy + buys + map)"],
                    "log_loss": [log_loss(test["won_map"], p_base), log_loss(test["won_map"], p_xgb)],
                    "AUC": [roc_auc_score(test["won_map"], p_base), roc_auc_score(test["won_map"], p_xgb)]})
print(f"\nTrain {train['map_uid'].nunique()} maps / test {test['map_uid'].nunique()} maps (split by date)")
print(res.round(3).to_string(index=False))

# ------------------------------------------------------------------ counterfactual buys (on the test maps)
ev = test.copy()
probs = {b: model.predict_proba(design(ev, b))[:, 1] for b in BUYS}
ev["p_actual"] = p_xgb
opt_b, opt_p = [], []
for i, (eq, money) in enumerate(zip(ev["eq"], ev["money"])):
    options = feasible(eq, money) or [ev["buy"].iat[i]]
    best = max(options, key=lambda b: probs[b][i])
    opt_b.append(best)
    opt_p.append(probs[best][i])
ev["optimal_buy"], ev["p_optimal"] = opt_b, opt_p
ev["p_lost"] = ev["p_optimal"] - ev["p_actual"]

conf = pd.crosstab(ev["optimal_buy"], ev["buy"], rownames=["optimal"], colnames=["actual"]).reindex(
    index=BUYS, columns=BUYS, fill_value=0)
print("\n=== Optimal (rows) vs actual (columns) buy type, test maps ===")
for side in ("ct", "t"):
    s = ev[ev["side"] == side]
    print(f"\n{side.upper()}:\n" + pd.crosstab(s["optimal_buy"], s["buy"]).reindex(index=BUYS, columns=BUYS,
                                                                                      fill_value=0).to_string())
lost = ev[ev["buy"] != ev["optimal_buy"]].groupby("buy")["p_lost"].agg(["size", "mean"])
lost["mean"] = (lost["mean"] * 100).round(2)
print("\nAverage map-win % lost when the actual buy was not optimal:\n" + lost.rename(
    columns={"size": "rounds", "mean": "lost_%"}).to_string())

# second round after losing the pistol round
r2 = ev[ev["round_num"].isin([p + 1 for p in PISTOL]) & (ev["score"] - ev["opp_score"] < 0)]
r2 = r2[r2["buy"].isin(["Eco", "Low Buy", "Half Buy"])]
tab = pd.DataFrame({"actual_%": r2.groupby("side")["buy"].value_counts(normalize=True) * 100,
                    "optimal_%": r2.groupby("side")["optimal_buy"].value_counts(normalize=True) * 100}).fillna(0)
print("\n=== Round after a lost pistol round: actual vs optimal buy (%) ===\n" + tab.round(1).to_string())

# OSE per team
ose = ev.groupby("team").agg(rounds=("p_lost", "size"), OSE=("p_lost", lambda x: np.mean(x ** 2)),
                             round_win_rate=("won_round", "mean"), map_win_rate=("won_map", "mean"))
ose_ct = ev[ev["side"] == "ct"].groupby("team")["p_lost"].apply(lambda x: np.mean(x ** 2))
ose_t = ev[ev["side"] == "t"].groupby("team")["p_lost"].apply(lambda x: np.mean(x ** 2))
ose["CT_OSE"], ose["T_OSE"] = ose_ct, ose_t
ranked = ose[ose["rounds"] >= MIN_TEAM_ROUNDS].sort_values("OSE")
r = np.corrcoef(ranked["OSE"], ranked["round_win_rate"])[0, 1] if len(ranked) > 2 else np.nan
print(f"\n=== OSE, teams with >= {MIN_TEAM_ROUNDS} test rounds ({len(ranked)} teams) ===")
print("Top 5:\n" + ranked.head(5).round(5).to_string())
print("Bottom 5:\n" + ranked.tail(5).round(5).to_string())
print(f"Correlation OSE vs round win rate: r = {r:.2f}")

# ------------------------------------------------------------------ save
ev.drop(columns=[c for c in ev if c.startswith("opp_roster")], errors="ignore").to_csv(
    f"{OUT}/cs2_round_buy_decisions.csv", index=False, encoding=E)
conf.to_csv(f"{OUT}/cs2_optimal_vs_actual.csv", encoding=E)
ose.sort_values("OSE").to_csv(f"{OUT}/cs2_team_ose.csv", encoding=E)
tab.to_csv(f"{OUT}/cs2_second_round_decisions.csv", encoding=E)
res.to_csv(f"{OUT}/cs2_win_model_results.csv", index=False, encoding=E)
t.groupby(["side", "buy"])["won_round"].agg(["size", "mean"]).rename(
    columns={"size": "rounds", "mean": "round_win_rate"}).to_csv(f"{OUT}/cs2_buy_type_win_rates.csv", encoding=E)
print(f"\nSaved to {OUT}/: cs2_round_buy_decisions, cs2_optimal_vs_actual, cs2_team_ose, "
      "cs2_second_round_decisions, cs2_win_model_results, cs2_buy_type_win_rates")
print("\nRound win rate by buy type (all maps):")
print(t.groupby("buy")["won_round"].agg(rounds="size", win_rate="mean").reindex(BUYS).round(3).to_string())
