"""
cs_extract.py - CS:GO version of valorant_role_metrics.py.

Reads ESTA demos (parsed CS:GO pro matches, .json.xz; Xenopoulos et al.) and writes
the same tables as the VALORANT extractor, so valoskill's scoring code can be reused:

  cs_rounds.csv   one row per player per round (same column names as role_rounds.csv
                  where the idea is the same; "puuid" holds the player's SteamID64)
  cs_kills.csv    one row per kill with game state, both players' view directions,
                  team blind spot, isolation, time-to-kill, who shot first
  cs_assists.csv  one row per assist (damage assist or flash assist)
  cs_roles.csv    one row per player x match x side: behaviour features and the
                  rule-based role (AWPer, Entry, Lurker, Support / AWPer, Anchor, Rotator)

What CS demos add over VALORANT match data
  * the victim's view direction at the kill   -> aim duels, caught off guard
  * damage events with timestamps             -> who shot first, time to kill, first contact
  * positions + views of everyone at 2 Hz     -> roles, isolation, rotations, team blind spots
  * every flash, grenade and shot             -> utility value, accuracy, shooting on the move
  * wallbang / through-smoke / blind flags    -> kill difficulty

Usage:  python cs_extract.py ../cs_data/esta [--workers 6] [--limit N]
"""
import argparse
import glob
import json
import lzma
import math
import os
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

TRADE_WINDOW_S = 5.0
MID_ROUND_S = 40.0          # "alive mid-round" (CS rounds are ~1:55 after freeze time)
WATCH_DEG = 30              # a teammate watches the killer if facing them within 30 deg
ISOLATED_UNITS = 1000       # nearest living teammate further than this (~19 m) = isolated
EARLY_WINDOW_S = (15.0, 35.0)   # CT setup window (after leaving spawn) used to place players on a site
ANCHOR_RADIUS = 700         # within ~13 m of where bombs are planted on a site = holding that site
SITES = ("A", "B")

# role rules (per player x match x side); constants are part of the method
AWPER_MIN_SHARE = 0.4       # team's main AWP holder, with the AWP at freeze end in >= 40% of the match's rounds
ENTRY_MIN_SHARE = 0.25      # involved in >= 25% of the team's opening duels on T
LURK_FACTOR = 1.25          # mean distance to nearest teammate >= 1.25x the team median
ANCHOR_MIN_SHARE = 0.5      # on one bombsite early in >= 50% of CT rounds


def _rad(deg):
    return math.radians(deg) if deg is not None else None


def _angle_gap_deg(view_deg, x0, y0, x1, y1):
    """Angle between a view direction (yaw, degrees) and the direction from (x0,y0) to (x1,y1)."""
    to = math.degrees(math.atan2(y1 - y0, x1 - x0))
    return abs((view_deg - to + 180) % 360 - 180)


def _players(frame):
    for side in ("t", "ct"):
        for p in (frame.get(side) or {}).get("players") or []:
            yield p


def site_centres(files):
    """Bombsite centres per map from where bombs were planted (used to place CT anchors)."""
    pts = defaultdict(list)
    for f in files:
        d = json.load(lzma.open(f))
        for r in d["gameRounds"] or []:
            for b in r.get("bombEvents") or []:
                if b["bombAction"] == "plant" and b.get("bombSite") in SITES:
                    pts[(d["mapName"], b["bombSite"])].append((b["playerX"], b["playerY"]))
    return {k: tuple(np.mean(v, axis=0)) for k, v in pts.items() if len(v) >= 3}


def _ids_as_text(o):
    """SteamID64s are 17-digit numbers; Excel and float columns round them. Store as 'S7656...'."""
    if isinstance(o, dict):
        for k, v in o.items():
            if k.lower().endswith("steamid") and v is not None and not isinstance(v, str):
                o[k] = f"S{v}"
            elif isinstance(v, (dict, list)):
                _ids_as_text(v)
    elif isinstance(o, list):
        for v in o:
            _ids_as_text(v)
    return o


def analyse_match(path, centres):
    d = _ids_as_text(json.load(lzma.open(path)))
    # one ID per map: ESTA's matchId is HLTV's *series* ID, shared by the maps of a BO3
    mid, mapname = os.path.basename(path).split(".")[0], d["mapName"]
    series = d.get("matchId")
    date = d.get("matchDate")
    rows, kill_rows, assist_rows, side_feats = [], [], [], defaultdict(lambda: defaultdict(list))
    rounds = [r for r in d["gameRounds"] or [] if not r.get("isWarmup") and r.get("frames")]
    tick_rate = d.get("tickRate") or 128
    for ri, r in enumerate(rounds):
        # ESTA's "seconds" restarts at the bomb plant; use one clock for everything:
        # seconds since the end of freeze time, from game ticks
        fe = r.get("freezeTimeEndTick") or r["startTick"]
        for key in ("kills", "damages", "flashes", "weaponFires", "bombEvents", "frames"):
            for e in r.get(key) or []:
                e["seconds"] = (e["tick"] - fe) / tick_rate
        frames = r["frames"]
        f0 = frames[0]
        info = {}                                    # steamID -> name, team, side
        for fr in frames[:3]:
            for p in _players(fr):
                info.setdefault(p["steamID"], (p["name"], p["team"], p["side"]))
        if len({v[2] for v in info.values()}) < 2:
            continue
        team_of = {s: v[1] for s, v in info.items()}
        side_of = {s: v[2] for s, v in info.items()}
        t_team, ct_team = r["tTeam"], r["ctTeam"]
        winner_team = r["winningTeam"]
        rn = r["roundNum"] - 1                       # 0-based like the VALORANT data

        # ---- economy per player (freeze-time end value; spend = max over frames)
        loadout, spent, cash0, awp = {}, defaultdict(int), {}, {}
        for p in _players(f0):
            loadout[p["steamID"]] = p.get("equipmentValueFreezetimeEnd") or p.get("equipmentValue") or 0
            cash0[p["steamID"]] = p.get("cash")
            awp[p["steamID"]] = any(w["weaponName"] == "AWP" for w in p.get("inventory") or [])
        for fr in frames:
            for p in _players(fr):
                spent[p["steamID"]] = max(spent[p["steamID"]], p.get("cashSpendThisRound") or 0)

        # ---- positions over the round (roles, isolation, anchors)
        mate_dist, early_site, alive_frames = defaultdict(list), defaultdict(list), Counter()
        for fr in frames:
            alive = [p for p in _players(fr) if p.get("isAlive")]
            for p in alive:
                alive_frames[p["steamID"]] += 1
                mates = [q for q in alive if q["side"] == p["side"] and q["steamID"] != p["steamID"]]
                if mates:
                    mate_dist[p["steamID"]].append(min(math.dist((p["x"], p["y"]), (q["x"], q["y"]))
                                                       for q in mates))
                if p["side"] == "CT" and EARLY_WINDOW_S[0] <= fr["seconds"] <= EARLY_WINDOW_S[1]:
                    best = min(SITES, key=lambda s: math.dist((p["x"], p["y"]), centres.get((mapname, s),
                                                                                          (1e9, 1e9))))
                    if (mapname, best) in centres and math.dist((p["x"], p["y"]), centres[(mapname, best)]) < ANCHOR_RADIUS:
                        early_site[p["steamID"]].append(best)
                    else:
                        early_site[p["steamID"]].append(None)

        # ---- bomb
        plant = next((b for b in r.get("bombEvents") or [] if b["bombAction"] == "plant"), None)
        defuse = next((b for b in r.get("bombEvents") or [] if b["bombAction"] == "defuse"), None)
        plant_s = plant["seconds"] if plant else None
        plant_site = plant.get("bombSite") if plant else None
        planter = plant["playerSteamID"] if plant else None

        # ---- damage: first damage tick per attacker->victim, hits by body part, utility damage
        first_dmg = {}
        hits = defaultdict(Counter)
        util_dmg, dmg_total, strafe_hits, gun_hits = Counter(), Counter(), Counter(), Counter()
        for x in sorted(r.get("damages") or [], key=lambda x: x["tick"]):
            a, v = x["attackerSteamID"], x["victimSteamID"]
            if a is None or x.get("isFriendlyFire") or side_of.get(a) == side_of.get(v):
                continue
            first_dmg.setdefault((a, v), x["seconds"])
            dmg_total[a] += x.get("hpDamageTaken") or 0
            if x.get("weaponClass") == "Grenade":
                util_dmg[a] += x.get("hpDamageTaken") or 0
            else:
                g = x.get("hitGroup") or ""
                hits[a]["head" if g == "Head" else "leg" if "Leg" in g else "body"] += 1
                gun_hits[a] += 1
                strafe_hits[a] += bool(x.get("attackerStrafe"))
        shots = Counter(w["playerSteamID"] for w in r.get("weaponFires") or []
                        if w.get("weaponClass") not in ("Grenade", "Equipment"))

        # ---- utility
        nades = defaultdict(Counter)
        for g in r.get("grenades") or []:
            nades[g["throwerSteamID"]][g["grenadeType"]] += 1
        enemies_flashed, flash_secs, team_flashed = Counter(), Counter(), Counter()
        for fl in r.get("flashes") or []:
            a, v = fl["attackerSteamID"], fl["playerSteamID"]
            # only the 10 players count (demos also report flashes on observers / coaches)
            if a == v or v not in side_of or a not in side_of or (fl.get("flashDuration") or 0) < 0.5:
                continue
            if side_of.get(a) != side_of.get(v):
                enemies_flashed[a] += 1
                flash_secs[a] += fl["flashDuration"]
            else:
                team_flashed[a] += 1

        # ---- kills in order: state, trades, clutches, blind spots
        kills = sorted([k for k in r.get("kills") or [] if k.get("victimSteamID")], key=lambda k: k["tick"])
        alive = {"T": {s for s in info if side_of[s] == "T"}, "CT": {s for s in info if side_of[s] == "CT"}}
        team_load = {sd: sum(loadout.get(s, 0) for s in alive[sd]) for sd in alive}
        dead_at, clutch = {}, {}
        frame_ticks = np.array([fr["tick"] for fr in frames])
        enemy = lambda k: k.get("attackerSteamID") and side_of.get(k["attackerSteamID"]) != side_of.get(k["victimSteamID"])
        for kn, k in enumerate(kills):
            a, v = k.get("attackerSteamID"), k["victimSteamID"]
            vs, ek = side_of.get(v), enemy(k)
            # nearest 2 Hz frame for teammates' positions and views
            fr = frames[int(np.abs(frame_ticks - k["tick"]).argmin())]
            mates = [p for p in _players(fr) if p.get("isAlive") and p["side"] == vs and p["steamID"] != v]
            watchers = [p["steamID"] for p in mates if k.get("attackerX") is not None and
                        _angle_gap_deg(p["viewX"], p["x"], p["y"],
                                       k["attackerX"], k["attackerY"]) <= WATCH_DEG]
            near = min((math.dist((p["x"], p["y"]), (k["victimX"], k["victimY"])) for p in mates), default=None)
            fd_a, fd_v = first_dmg.get((a, v)), first_dmg.get((v, a))
            kill_id = f"{mid}_{rn}_{kn}"
            kill_rows.append({
                "kill_id": kill_id, "match_id": mid, "map": mapname, "round": rn, "kill_no": kn,
                "first_kill_of_round": int(kn == 0), "friendly": int(not ek),
                "t_ms": k["seconds"] * 1000, "killer": a or "", "victim": v,
                "killer_name": k.get("attackerName"), "victim_name": k.get("victimName"),
                "killer_team": team_of.get(a), "victim_team": team_of.get(v),
                "killer_side": side_of.get(a), "assistants": str(k["assisterSteamID"]) if k.get("assisterSteamID") else "",
                "weapon": k.get("weapon"), "weapon_class": k.get("weaponClass"),
                "headshot": int(bool(k.get("isHeadshot"))), "wallbang": int(bool(k.get("isWallbang"))),
                "thru_smoke": int(bool(k.get("thruSmoke"))), "no_scope": int(bool(k.get("noScope"))),
                "victim_blinded": int(bool(k.get("victimBlinded"))), "killer_blinded": int(bool(k.get("attackerBlinded"))),
                "flash_assist_by": k.get("flashThrowerSteamID") or "",
                "killer_loadout": loadout.get(a, 0), "victim_loadout": loadout.get(v, 0),
                "atk_team": t_team, "alive_atk": len(alive["T"]), "alive_def": len(alive["CT"]),
                "atk_loadout": team_load["T"], "def_loadout": team_load["CT"],
                "planted_before": int(plant_s is not None and k["seconds"] > plant_s),
                "winner": winner_team, "distance": k.get("distance"),
                "killer_x": k.get("attackerX"), "killer_y": k.get("attackerY"),
                "victim_x": k.get("victimX"), "victim_y": k.get("victimY"),
                "bearing_kv": (math.atan2(k["victimY"] - k["attackerY"], k["victimX"] - k["attackerX"])
                               if k.get("attackerX") is not None else None),
                "killer_view": _rad(k.get("attackerViewX")), "victim_view": _rad(k.get("victimViewX")),
                "is_trade": int(bool(k.get("isTrade"))),
                "time_to_kill_s": (k["seconds"] - fd_a) if fd_a is not None else None,
                "shot_first": (int(fd_a <= fd_v) if fd_a is not None and fd_v is not None
                               else 1 if fd_a is not None else None),
                "victim_mates": "|".join(str(p["steamID"]) for p in mates),
                "watchers": "|".join(str(s) for s in watchers),
                "n_watchers": len(watchers) if mates else None,
                "unwatched_angle": int(not watchers) if ek and mates and k.get("attackerX") is not None else None,
                "nearest_mate_dist": near,
                "isolated_death": int(near > ISOLATED_UNITS) if ek and near is not None else None,
                "plant_site": plant_site, "round_end": r.get("roundEndReason"),
            })
            if k.get("assisterSteamID") and ek:
                assist_rows.append({"kill_id": kill_id, "match_id": mid, "map": mapname, "round": rn,
                                    "t_ms": k["seconds"] * 1000, "assistant": k["assisterSteamID"],
                                    "assistant_team": team_of.get(k["assisterSteamID"]),
                                    "assist_type": "damage", "killer": a, "victim": v})
            if k.get("flashThrowerSteamID") and ek and k["flashThrowerSteamID"] != a:
                assist_rows.append({"kill_id": kill_id, "match_id": mid, "map": mapname, "round": rn,
                                    "t_ms": k["seconds"] * 1000, "assistant": k["flashThrowerSteamID"],
                                    "assistant_team": team_of.get(k["flashThrowerSteamID"]),
                                    "assist_type": "utility", "killer": a, "victim": v})
            dead_at[v] = k["seconds"]
            if vs in alive:
                alive[vs].discard(v)
                other = "CT" if vs == "T" else "T"
                if len(alive[vs]) == 1 and alive[other]:
                    clutch.setdefault(next(iter(alive[vs])), (k["seconds"], len(alive[other])))

        first = next((k for k in kills if enemy(k) or k.get("isSuicide")), kills[0] if kills else None)
        traded = {k["victimSteamID"] for k in kills
                  if any(k2["victimSteamID"] == k.get("attackerSteamID") and
                         0 <= k2["seconds"] - k["seconds"] <= TRADE_WINDOW_S and
                         side_of.get(k2.get("attackerSteamID")) == side_of.get(k["victimSteamID"]) for k2 in kills)}

        # ---- one row per player
        score = {t_team: r["tScore"], ct_team: r["ctScore"]}
        for s, (name, team, side) in info.items():
            my_kills = [k for k in kills if k.get("attackerSteamID") == s and enemy(k)]
            died = s in dead_at
            assists = sum(1 for k in kills if k.get("assisterSteamID") == s and enemy(k))
            flash_assists = sum(1 for k in kills if k.get("flashThrowerSteamID") == s and enemy(k)
                                and k.get("attackerSteamID") != s)
            trades = sum(1 for k in my_kills if any(
                k2["attackerSteamID"] == k["victimSteamID"] and side_of.get(k2["victimSteamID"]) == side
                and 0 <= k["seconds"] - k2["seconds"] <= TRADE_WINDOW_S for k2 in kills if k2.get("attackerSteamID")))
            fk = fd = util_a = dmg_a = 0
            if first:
                if first["victimSteamID"] == s:
                    fd = 1
                elif first.get("attackerSteamID") == s and enemy(first):
                    fk = 1
                elif first.get("flashThrowerSteamID") == s:
                    util_a = 1
                elif first.get("assisterSteamID") == s:
                    dmg_a = 1
            c = clutch.get(s)
            atk = side == "T"
            row = {
                "match_id": mid, "series_id": series, "map": mapname, "round": rn, "game_start": date,
                "player": name, "team": team, "agent": "", "role": None,
                "side": "attack" if atk else "defense", "won": int(winner_team == team),
                "spent": spent.get(s, 0), "loadout_value": loadout.get(s, 0), "cash_start": cash0.get(s),
                "kills": len(my_kills), "deaths": int(died), "assists": assists, "trades": trades,
                "survived": int(not died), "death_traded": int(s in traded),
                "kast": int(bool(my_kills or assists or not died or s in traded)),
                "first_kill": fk, "first_death": fd, "fk_util_assist": util_a, "fk_dmg_assist": dmg_a,
                "entry_success": int(fk and atk and plant_site is not None),
                "fd_traded": int(fd and s in traded),
                "damage": dmg_total.get(s, 0),
                "headshots": hits[s]["head"], "bodyshots": hits[s]["body"], "legshots": hits[s]["leg"],
                "planted_spike": int(planter == s), "defused_spike": int(bool(defuse) and defuse["playerSteamID"] == s),
                "util_assists": flash_assists,
                "postplant_util_assists": sum(1 for k in kills if k.get("flashThrowerSteamID") == s and enemy(k)
                                              and plant_s is not None and k["seconds"] > plant_s),
                "clutch_vs": c[1] if c else 0,
                "clutch_kills": sum(k["seconds"] > c[0] for k in my_kills) if c else 0,
                "plant_site": plant_site, "plant_time_ms": plant_s * 1000 if plant_s is not None else None,
                "ult_used": None, "match_util_casts": None, "puuid": s, "steam_id": s,
                "own_score": score.get(team, 0), "opp_score": score.get(ct_team if team == t_team else t_team, 0),
                "own_team_loadout": team_load["T" if atk else "CT"],
                "opp_team_loadout": team_load["CT" if atk else "T"],
                "own_buy_hltv": r["tBuyType" if atk else "ctBuyType"],
                "opp_buy_hltv": r["ctBuyType" if atk else "tBuyType"],
                "planted": int(plant_site is not None),
                "kills_before_plant": sum(plant_s is None or k["seconds"] <= plant_s for k in my_kills),
                "alive_mid_round": int(not died or dead_at[s] > MID_ROUND_S),
                "postplant_kills": sum(plant_s is not None and k["seconds"] > plant_s for k in my_kills),
                "alive_at_plant": (int(not died or dead_at[s] > plant_s) if plant_s is not None else None),
                # CS-only, per round
                "had_awp": int(awp.get(s, False)),
                "shots": shots.get(s, 0), "gun_hits": gun_hits.get(s, 0), "strafe_hits": strafe_hits.get(s, 0),
                "utility_damage": util_dmg.get(s, 0),
                "flashes_thrown": nades[s]["Flashbang"], "smokes_thrown": nades[s]["Smoke Grenade"],
                "molotovs_thrown": nades[s]["Molotov"] + nades[s]["Incendiary Grenade"],
                "he_thrown": nades[s]["HE Grenade"],
                "enemies_flashed": enemies_flashed.get(s, 0), "enemy_flash_seconds": flash_secs.get(s, 0.0),
                "teammates_flashed": team_flashed.get(s, 0),
                "wallbang_kills": sum(k.get("isWallbang", False) for k in my_kills),
                "smoke_kills": sum(k.get("thruSmoke", False) for k in my_kills),
                "kills_on_blinded": sum(k.get("victimBlinded", False) for k in my_kills),
                "mean_mate_dist": float(np.mean(mate_dist[s])) if mate_dist[s] else None,
            }
            # Sentinel-style zone for CT anchors: site the player stood on early in the round
            sites = [x for x in early_site.get(s, []) if x]
            anchor = Counter(sites).most_common(1)[0][0] if side == "CT" and sites and \
                len(sites) >= 0.5 * max(len(early_site[s]), 1) else None
            row.update(anchor=anchor,
                       zone_held=(int(plant_site != anchor) if anchor else None),
                       zone_kills=(sum(1 for k in my_kills if plant_s is None or k["seconds"] <= plant_s)
                                   if anchor else None),
                       zone_deaths=(int(died and (plant_s is None or dead_at[s] <= plant_s)) if anchor else None),
                       retake_kills=(row["postplant_kills"] if anchor and plant_site == anchor else 0 if anchor else None))
            rows.append(row)
            sf = side_feats[(s, side)]
            sf["awp"].append(row["had_awp"])
            sf["opening"].append(fk or fd)
            sf["mate_dist"].append(row["mean_mate_dist"])
            sf["anchor"].append(anchor is not None)
            sf["util"].append(row["flashes_thrown"] + row["smokes_thrown"] + row["molotovs_thrown"] + row["he_thrown"])
            sf["team"].append(team)
            sf["name"].append(name)
    # ---- role features per player x side for this match
    feats = []
    for (s, side), f in side_feats.items():
        md = [x for x in f["mate_dist"] if x is not None]
        feats.append({"match_id": mid, "map": mapname, "puuid": s, "player": f["name"][-1],
                      "team": Counter(f["team"]).most_common(1)[0][0], "side": side, "rounds": len(f["awp"]),
                      "awp_share": float(np.mean(f["awp"])), "openings": int(np.sum(f["opening"])),
                      "mean_mate_dist": float(np.mean(md)) if md else np.nan,
                      "anchor_share": float(np.mean(f["anchor"])), "utility_per_round": float(np.mean(f["util"]))})
    return rows, kill_rows, assist_rows, feats


def assign_roles(feats):
    """Rule-based roles per player x match x side (constants at the top of this file)."""
    f = pd.DataFrame(feats)
    f["role"] = None
    # AWPer: decided per match over both sides (the same player AWPs on T and CT)
    f["awp_rounds"] = f["awp_share"] * f["rounds"]
    m = f.groupby(["match_id", "team", "puuid"])[["awp_rounds", "rounds"]].sum()
    m["share"] = m["awp_rounds"] / m["rounds"]
    top = m.loc[m.groupby(level=["match_id", "team"])["share"].idxmax()]
    awpers = set(top[top["share"] >= AWPER_MIN_SHARE].index)
    f["match_awp_share"] = [m.loc[(a, b, c), "share"] for a, b, c in zip(f["match_id"], f["team"], f["puuid"])]
    f = f.drop(columns="awp_rounds")
    for (_, _, side), g in f.groupby(["match_id", "team", "side"]):
        idx = g.index
        awper = next((i for i in idx if (f.loc[i, "match_id"], f.loc[i, "team"], f.loc[i, "puuid"]) in awpers), None)
        if awper is not None:
            f.loc[awper, "role"] = "AWPer"
        rest = [i for i in idx if i != awper]
        if side == "T":
            team_open = max(g["openings"].sum(), 1)
            entry = max(rest, key=lambda i: f.loc[i, "openings"])
            if f.loc[entry, "openings"] / team_open >= ENTRY_MIN_SHARE:
                f.loc[entry, "role"] = "Entry"
                rest.remove(entry)
            med = np.nanmedian(g["mean_mate_dist"])
            lurk = max(rest, key=lambda i: np.nan_to_num(f.loc[i, "mean_mate_dist"]))
            if f.loc[lurk, "mean_mate_dist"] >= LURK_FACTOR * med:
                f.loc[lurk, "role"] = "Lurker"
                rest.remove(lurk)
            f.loc[rest, "role"] = "Support"
        else:
            for i in rest:
                f.loc[i, "role"] = "Anchor" if f.loc[i, "anchor_share"] >= ANCHOR_MIN_SHARE else "Rotator"
    return f


def _work(args):
    path, centres = args
    try:
        return analyse_match(path, centres)
    except Exception as e:                       # one broken demo must not stop the run
        print(f"  FAILED {os.path.basename(path)}: {type(e).__name__}: {e}", flush=True)
        return [], [], [], []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", help="folder with ESTA .json.xz files (searched recursively)")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", default="output")
    a = ap.parse_args()
    files = sorted(glob.glob(os.path.join(a.folder, "**", "*.json.xz"), recursive=True))
    if a.limit:
        files = files[:a.limit]
    os.makedirs(a.out, exist_ok=True)
    print(f"Reading {len(files)} CS:GO demos with {a.workers} workers")
    centres = site_centres(files[:min(len(files), 300)])
    print(f"Bombsite centres for {len({m for m, _ in centres})} maps")
    rows, kills, assists, feats = [], [], [], []
    with ProcessPoolExecutor(a.workers) as ex:
        for n, (r, k, s, f) in enumerate(ex.map(_work, [(p, centres) for p in files], chunksize=4), 1):
            rows += r; kills += k; assists += s; feats += f
            if n % 100 == 0:
                print(f"  {n}/{len(files)}", flush=True)
    roles = assign_roles(feats)
    df = pd.DataFrame(rows).merge(roles[["match_id", "puuid", "side", "role"]].assign(
        side=lambda x: x["side"].map({"T": "attack", "CT": "defense"})).rename(columns={"role": "role_rule"}),
        on=["match_id", "puuid", "side"], how="left")
    df["role"] = df.pop("role_rule")
    df.to_csv(f"{a.out}/cs_rounds.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(kills).to_csv(f"{a.out}/cs_kills.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(assists).to_csv(f"{a.out}/cs_assists.csv", index=False, encoding="utf-8-sig")
    roles.to_csv(f"{a.out}/cs_roles.csv", index=False, encoding="utf-8-sig")
    print(f"Wrote cs_rounds.csv ({len(df)} rows, {df['match_id'].nunique()} matches), "
          f"cs_kills.csv ({len(kills)}), cs_assists.csv ({len(assists)}), cs_roles.csv ({len(roles)})")
    print("Roles (player x match x side):", roles.groupby(["side", "role"]).size().to_dict())


if __name__ == "__main__":
    main()
