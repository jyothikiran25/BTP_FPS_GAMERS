"""
cs_hltv_maps.py - the role-aware economic framework on 1,988 professional CS2 maps from HLTV,
without demo files.

Sources (both CC-BY-4.0, same 1,988 maps, joined on HLTV match id + map number):
  * blanchon/cs2_dataset_demo metadata - HLTV match info, every kill, every round, and per-player
    map stats with an HLTV-style rating (computed by the dataset author from the demos;
    not HLTV's official number)
  * sneakyzero/cs2-pro-round-economy - every player's money, spend, equipment and freeze-time
    inventory in every round

Without positions, utility or damage events, this is a reduced version of csskill:
  * roles   : AWPer (team's main AWP holder, AWP at freeze end in >= 40% of the map's rounds),
              Entry (T: >= 25% of the team's opening duels, most on the team), Rifler (everyone else)
  * tasks   : AWPer T  opening pick or kill before plant | survived or traded
              AWPer CT kill before plant | no untraded death before plant
              Entry T  won or traded the opening duel | team planted
              Rifler T kill or assist | alive at plant (or survived) or post-plant kill
              Rifler CT kill or assist | alive 40 s into the round or death traded
  * PScore  : same method (one monotonic XGBoost per role) on kills, eco-adjusted kills, assists,
              deaths, clutch kills, the two task checks, alive at plant, post-plant kills,
              trades and traded deaths
  * economy, context (MR12) and individual assessment as in csskill
  * validation: PScore vs the HLTV-style rating of the same player on the same map

Usage: python cs_hltv_maps.py [out_dir=output_hltv]
"""
import glob
import json
import math
import os
import sys
from collections import Counter, defaultdict

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
import csskill as cs  # noqa: E402
import valoskill as v  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
E = "utf-8-sig"
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "output_hltv")
META = os.path.join(HERE, "..", "cs_data", "hltv_cs2_meta")
ECON = os.path.join(HERE, "..", "cs_data", "cs2_economy")
TRADE_S, MID_ROUND_S = 5.0, 40.0
AWPER_MIN, ENTRY_MIN = 0.4, 0.25
HLTV_ROLES = ["AWPer", "Entry", "Rifler"]


def fix_id(x, roster):
    """Repair SteamIDs that were stored as floats (last digits rounded) using the map roster."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    if isinstance(x, (int, np.integer)) and int(x) in roster:
        return int(x)
    best = min(roster, key=lambda s: abs(s - float(x)), default=None)
    return best if best is not None and abs(best - float(x)) < 64 else None


def build():
    meta = pd.concat(pd.read_parquet(f) for f in glob.glob(os.path.join(META, "*.parquet")))
    meta["map_uid"] = meta["match_id"].astype(str) + "-" + meta["map_index"].astype(str)
    econ = pd.read_parquet(os.path.join(ECON, "full_player_round_economy.parquet"),
                           columns=["map_uid", "round_num", "steamid", "player_name", "side", "team_name_resolved",
                                    "roster_uid", "current_equip_value", "cash_spent_this_round", "start_balance",
                                    "inventory_json"])
    econ["steamid"] = econ["steamid"].astype("int64")
    econ["had_awp"] = econ["inventory_json"].str.contains('"weapon_awp"|"awp"|AWP', case=False, regex=True).astype(int)
    econ = econ.drop(columns="inventory_json")
    eco_by_map = {k: g for k, g in econ.groupby("map_uid")}
    rows, kill_rows, stats = [], [], []
    for m in meta.itertuples():
        eg = eco_by_map.get(m.map_uid)
        if eg is None:
            continue
        tr = (m.match or {}).get("tick_rate") or 64
        roster = {int(p["steamid"]) for t in m.teams for p in t["players"]}
        name_of = {int(p["steamid"]): p["name"] for t in m.teams for p in t["players"]}
        for p in m.players:                       # HLTV-style map stats (side "all")
            if p["side"] == "all":
                stats.append({"match_id": m.map_uid, "puuid": f"S{int(p['steamid'])}", "player": p["name"],
                              "hltv_rating": p["rating"], "hltv_impact": p["impact"], "hltv_adr": p["adr"],
                              "hltv_kast": p["kast"], "hltv_kills": p["kills"], "hltv_deaths": p["deaths"],
                              "rounds": p["n_rounds"]})
        kills = defaultdict(list)
        for k in m.kills:
            a, vic = fix_id(k["attacker_steamid"], roster), fix_id(k["victim_steamid"], roster)
            if vic is None:
                continue
            kills[int(k["round_num"])].append({**k, "a": a, "v": vic, "ast": fix_id(k["assister_steamid"], roster)})
        score = Counter()
        for r in sorted(m.rounds, key=lambda r: r["round_num"]):
            rn = int(r["round_num"])
            pr = eg[eg["round_num"] == rn]
            if len(pr) != 10:
                continue
            side_of = {int(s): sd.upper() for s, sd in zip(pr["steamid"], pr["side"])}
            team_of = {int(s): (t if isinstance(t, str) else f"roster {ru[:6]}")
                       for s, t, ru in zip(pr["steamid"], pr["team_name_resolved"], pr["roster_uid"])}
            if set(side_of.values()) != {"T", "CT"}:
                continue
            t_team = next(team_of[s] for s in side_of if side_of[s] == "T")
            ct_team = next(team_of[s] for s in side_of if side_of[s] == "CT")
            winner_side = str(r["winner"]).upper()
            fe = r["freeze_end"]
            plant = r["bomb_plant"] if r["bomb_plant"] is not None and not np.isnan(r["bomb_plant"]) else None
            sec = lambda tick: (tick - fe) / tr
            load = dict(zip(pr["steamid"].astype(int), pr["current_equip_value"]))
            spent = dict(zip(pr["steamid"].astype(int), pr["cash_spent_this_round"]))
            awp = dict(zip(pr["steamid"].astype(int), pr["had_awp"]))
            team_load = {sd: sum(load[s] for s in side_of if side_of[s] == sd) for sd in ("T", "CT")}
            ks = sorted(kills.get(rn, []), key=lambda k: k["tick"])
            alive = {sd: {s for s in side_of if side_of[s] == sd} for sd in ("T", "CT")}
            enemy = lambda k: k["a"] is not None and side_of.get(k["a"]) != side_of.get(k["v"])
            dead_at, clutch = {}, {}
            for kn, k in enumerate(ks):
                vs = side_of.get(k["v"])
                kill_rows.append({"kill_id": f"{m.map_uid}_{rn - 1}_{kn}", "match_id": m.map_uid, "map": m.map_name,
                                  "round": rn - 1, "t_ms": sec(k["tick"]) * 1000,
                                  "killer": f"S{k['a']}" if k["a"] else "", "victim": f"S{k['v']}",
                                  "killer_team": team_of.get(k["a"]), "victim_team": team_of.get(k["v"]),
                                  "assistants": f"S{k['ast']}" if k["ast"] else "", "weapon": k["weapon"],
                                  "headshot": int(bool(k["headshot"])), "friendly": int(not enemy(k)),
                                  "killer_loadout": load.get(k["a"], 0), "victim_loadout": load.get(k["v"], 0),
                                  "atk_team": t_team, "alive_atk": len(alive["T"]), "alive_def": len(alive["CT"]),
                                  "atk_loadout": team_load["T"], "def_loadout": team_load["CT"],
                                  "planted_before": int(plant is not None and k["tick"] > plant),
                                  "winner": t_team if winner_side == "T" else ct_team, "distance": k["distance"],
                                  "bearing_kv": None, "killer_view": None, "victim_view": None})
                dead_at[k["v"]] = sec(k["tick"])
                if vs in alive:
                    alive[vs].discard(k["v"])
                    other = "CT" if vs == "T" else "T"
                    if len(alive[vs]) == 1 and alive[other]:
                        clutch.setdefault(next(iter(alive[vs])), (sec(k["tick"]), len(alive[other])))
            first = next((k for k in ks if enemy(k)), None)
            traded = {k["v"] for k in ks if any(k2["v"] == k["a"] and 0 <= sec(k2["tick"]) - sec(k["tick"]) <= TRADE_S
                                               and side_of.get(k2["a"]) == side_of.get(k["v"]) for k2 in ks)}
            plant_s = sec(plant) if plant is not None else None
            for s, side in side_of.items():
                my = [k for k in ks if k["a"] == s and enemy(k)]
                died = s in dead_at
                c = clutch.get(s)
                atk = side == "T"
                team = team_of[s]
                opp = ct_team if atk else t_team
                rows.append({
                    "match_id": m.map_uid, "series_id": m.match_id, "map": m.map_name, "round": rn - 1,
                    "game_start": int(m.match_date.timestamp() * 1000), "event": m.event, "stars": m.stars,
                    "player": name_of.get(s), "team": team, "side": "attack" if atk else "defense",
                    "won": int(side == winner_side), "spent": spent.get(s, 0), "loadout_value": load.get(s, 0),
                    "kills": len(my), "deaths": int(died),
                    "assists": sum(1 for k in ks if k["ast"] == s and enemy(k)),
                    "trades": sum(1 for k in my if any(k2["a"] == k["v"] and side_of.get(k2["v"]) == side and
                                                       0 <= sec(k["tick"]) - sec(k2["tick"]) <= TRADE_S for k2 in ks)),
                    "survived": int(not died), "death_traded": int(s in traded),
                    "first_kill": int(bool(first) and first["a"] == s),
                    "first_death": int(bool(first) and first["v"] == s),
                    "fd_traded": int(bool(first) and first["v"] == s and s in traded),
                    "headshots": sum(int(bool(k["headshot"])) for k in my),
                    "clutch_vs": c[1] if c else 0,
                    "clutch_kills": sum(sec(k["tick"]) > c[0] for k in my) if c else 0,
                    "planted": int(plant is not None), "plant_site": r["bomb_site"] if plant is not None else None,
                    "kills_before_plant": sum(plant is None or k["tick"] <= plant for k in my),
                    "postplant_kills": sum(plant is not None and k["tick"] > plant for k in my),
                    "alive_at_plant": (int(not died or dead_at[s] > plant_s) if plant is not None else None),
                    "alive_mid_round": int(not died or dead_at[s] > MID_ROUND_S),
                    "had_awp": int(awp.get(s, 0)), "puuid": f"S{s}", "steam_id": f"S{s}",
                    "own_score": score[team], "opp_score": score[opp],
                    "own_team_loadout": team_load["T" if atk else "CT"],
                    "opp_team_loadout": team_load["CT" if atk else "T"],
                    "own_buy_hltv": hltv_buy(team_load["T" if atk else "CT"]),
                    "opp_buy_hltv": hltv_buy(team_load["CT" if atk else "T"]),
                    # fields the shared code expects but this source cannot provide
                    "damage": np.nan, "bodyshots": 0, "legshots": 0, "planted_spike": 0, "defused_spike": 0,
                    "util_assists": 0, "postplant_util_assists": 0, "plant_time_ms": None, "anchor": None,
                    "match_util_casts": None, "ult_used": None, "agent": "", "role": None})
            score[t_team if winner_side == "T" else ct_team] += 1
    return pd.DataFrame(rows), pd.DataFrame(kill_rows), pd.DataFrame(stats)


def hltv_buy(team_value):
    return ("Full Eco" if team_value < 5000 else "Semi Eco" if team_value < 10000
            else "Semi Buy" if team_value < 20000 else "Full Buy")


def assign_roles(df):
    """AWPer per map (both sides), Entry per map on T, everyone else Rifler."""
    m = df.groupby(["match_id", "team", "puuid"])["had_awp"].mean().rename("awp_share").reset_index()
    top = m.loc[m.groupby(["match_id", "team"])["awp_share"].idxmax()]
    awpers = set(map(tuple, top[top["awp_share"] >= AWPER_MIN][["match_id", "puuid"]].values))
    t = df[df["side"] == "attack"].groupby(["match_id", "team", "puuid"])
    op = (t["first_kill"].sum() + t["first_death"].sum()).rename("openings").reset_index()
    op = op[[(a, b) not in awpers for a, b in zip(op["match_id"], op["puuid"])]]
    op["share"] = (op["openings"] / op.groupby(["match_id", "team"])["openings"].transform("sum").replace(0, np.nan)).fillna(0)
    e = op.loc[op.groupby(["match_id", "team"])["share"].idxmax()]
    entries = set(map(tuple, e[e["share"] >= ENTRY_MIN][["match_id", "puuid"]].values))
    key = list(zip(df["match_id"], df["puuid"]))
    df["role"] = np.where([k in awpers for k in key], "AWPer",
                          np.where([(k in entries) and s == "attack" for k, s in zip(key, df["side"])], "Entry", "Rifler"))
    return df, m


def objective_checks(df):
    df = df.copy()
    b = lambda c: df[c].fillna(0).astype(bool)
    atk, r = df["side"] == "attack", df["role"]
    alive_plant = df["alive_at_plant"].fillna(0).astype(bool)
    c1, c2 = pd.Series(False, index=df.index), pd.Series(False, index=df.index)
    m = (r == "AWPer") & atk
    c1[m] = (b("first_kill") | (df["kills_before_plant"] > 0))[m]; c2[m] = (b("survived") | b("death_traded"))[m]
    m = (r == "AWPer") & ~atk
    c1[m] = (df["kills_before_plant"] > 0)[m]
    c2[m] = ~((b("deaths") & ~alive_plant) & ~b("death_traded"))[m]
    m = r == "Entry"
    c1[m] = (b("first_kill") | b("fd_traded"))[m]; c2[m] = b("planted")[m]
    m = (r == "Rifler") & atk
    c1[m] = ((df["kills"] + df["assists"]) > 0)[m]
    c2[m] = ((b("planted") & alive_plant) | (~b("planted") & b("survived")) | (df["postplant_kills"] > 0))[m]
    m = (r == "Rifler") & ~atk
    c1[m] = ((df["kills"] + df["assists"]) > 0)[m]; c2[m] = (b("alive_mid_round") | b("death_traded"))[m]
    df["obj_1"], df["obj_2"] = c1.astype(int), c2.astype(int)
    df["TCS"] = (df["obj_1"] + df["obj_2"]) / 2
    df["task_done"] = (df["TCS"] == 1).astype(int)
    return df


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    df, kills, stats = build()
    df, awp_share = assign_roles(df)
    print(f"{df['match_id'].nunique()} maps, {len(df) // 10:,} rounds, {df['puuid'].nunique()} players, "
          f"{len(kills):,} kills")
    print("Roles (player-rounds):", df["role"].value_counts().to_dict())
    df.to_csv(f"{OUT}/hltv_rounds.csv", index=False, encoding=E)
    kills.to_csv(f"{OUT}/hltv_kills.csv", index=False, encoding=E)
    stats.to_csv(f"{OUT}/hltv_player_map_stats.csv", index=False, encoding=E)

    # same scoring as csskill, with the features this source has
    v.ROLES, v.loadout_class, v.buy_type = HLTV_ROLES, cs.cs_loadout_class, cs.cs_buy_type
    v.GROUPS = {"combat": ["kills", "eco_kills", "assists", "deaths", "clutch_kills"],
                "role_objective": ["obj_1", "obj_2"],
                "team_objective": ["present_at_plant", "spike_fight_kills"],
                "team_support": ["support_trades", "support_traded_death"]}
    v.FEATURES = [f for g in v.GROUPS.values() for f in g]
    v.MONOTONE = [-1 if f == "deaths" else 1 for f in v.FEATURES]
    cs.PISTOL_ROUNDS, cs.MATCH_POINT, cs.OT_START, cs.CLOSE = (0, 12), 12, 24, 10
    kills.to_csv(f"{OUT}/_kills_tmp.csv", index=False, encoding=E)
    df, wp_auc, k_scored = v.add_kill_level(df, f"{OUT}/_kills_tmp.csv")
    os.remove(f"{OUT}/_kills_tmp.csv")
    df = objective_checks(df)
    df = v.team_features(df)
    df, auc, importance = v.performance_scores(df)
    df, thresholds = v.economy(df)
    df = v.contextual_assessment(cs.cs_context_features(df))
    report = v.player_report(df, v.skill_ratings(df), v.mvp_analysis(df, k_scored))
    assess = v.individual_assessment(df)

    # external validation: PScore vs HLTV-style rating, same player and map
    pm = df.groupby(["match_id", "puuid"])["PScore"].mean().reset_index().merge(stats, on=["match_id", "puuid"])
    r_rating = pm[["PScore", "hltv_rating"]].corr().iloc[0, 1]
    r_impact = pm[["PScore", "hltv_impact"]].corr().iloc[0, 1]
    pl = pm.groupby("puuid").agg(maps=("match_id", "size"), PScore=("PScore", "mean"), rating=("hltv_rating", "mean"))
    pl = pl[pl["maps"] >= 10]
    r_player = pl[["PScore", "rating"]].corr().iloc[0, 1]
    print("\n=== Task validity ===\n" + v.task_validity(df).to_string())
    print("\n=== PScore model AUC ===", {k: round(a, 3) for k, a in auc.items()},
          f"| round win-probability AUC {wp_auc:.3f}")
    print(f"\n=== External validation vs HLTV-style rating ===\n  per player-map: r = {r_rating:.2f} "
          f"(impact r = {r_impact:.2f}, {len(pm):,} player-maps)\n  per player (>= 10 maps): r = {r_player:.2f} "
          f"({len(pl)} players)")
    print("\n=== Individual assessment ===\n" + pd.crosstab(assess["role"], assess["verdict"]).to_string())

    df.to_csv(f"{OUT}/hltv_rounds_scored.csv", index=False, encoding=E)
    k_scored.to_csv(f"{OUT}/hltv_kills_scored.csv", index=False, encoding=E)
    report.to_csv(f"{OUT}/hltv_player_report.csv", index=False, encoding=E)
    assess.to_csv(f"{OUT}/hltv_player_assessment.csv", index=False, encoding=E)
    importance.to_csv(f"{OUT}/hltv_role_weights.csv", index_label="feature", encoding=E)
    pm.to_csv(f"{OUT}/hltv_pscore_vs_rating.csv", index=False, encoding=E)
    awp_share.to_csv(f"{OUT}/hltv_roles_awp_share.csv", index=False, encoding=E)
    for by in ["side", "map"]:
        v.breakdown(df, by).to_csv(f"{OUT}/hltv_report_by_{by}.csv", index=False, encoding=E)
    v.context_breakdown(df).to_csv(f"{OUT}/hltv_report_by_context.csv", index=False, encoding=E)
    print(f"\nSaved to {OUT}/")
