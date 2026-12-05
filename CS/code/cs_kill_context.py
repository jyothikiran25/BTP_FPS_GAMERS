"""
cs_kill_context.py - everything about the moment of each kill, from CS demo data.

One row per kill (same kill_id as cs_kills.csv / cs_kills_scored.csv, so they join).
Reads ESTA-format match files: ESTA CS:GO demos, or CS2 demos converted by cs2_to_esta.py.

  * CS2: exact snapshot of all 10 players one tick before the kill (from the demo), plus
         who could actually SEE whom (approximate_spotted_by) and map callout names.
  * CS:GO (ESTA): the 2 Hz frame at or before the kill (at most 0.5 s earlier); no callout
         names and no line-of-sight data (ESTA's spotters field is too sparse).

Column groups (k_ = killer, v_ = victim)
  round      : time since freeze end, time left, bomb planted / time since plant / site, score,
               side, round number, pistol round, both buy types
  player     : hp, armor, helmet, defuse kit, active weapon, ammo, scoped, crouching, walking,
               in the air, moving speed, blinded, place (CS2), height, equipment value, cash,
               grenades left, has bomb, defusing
  geometry   : distance, height difference, killer aim error (crosshair on victim), victim facing
               error (was the victim looking at the killer?), each in the other's field of view
  radar      : (CS2) the game's approximate "spotted on radar" flags for killer and victim. They
               update only periodically, so they are NOT exact line of sight
  NOTE hp    : CS2 = 1 tick before the final shot; CS:GO = up to 0.5 s before (ESTA's 2 Hz
               frames), so most of the fight's damage is not yet included - do not compare directly
  fight      : time to kill, who shot first, killer/victim shots in the last 3 s, damage each
               dealt to the other, how many enemies hit the victim in the last 5 s (crossfire),
               victim already damaged by someone else
  team       : alive players, total team HP, team equipment, grenades left, nearest teammate of
               killer and of victim, teammates within 1,000 units, victim's teammates facing /
               seeing the killer
  utility    : smokes and molotovs active, killer / victim inside a smoke or molotov
  result     : round won by the killer's team, killer traded within 5 s (report only)

Usage: python cs_kill_context.py <folder with .json.xz> <out_dir> [--workers 3]
Output: <out_dir>/cs_kill_context.csv
"""
import argparse
import glob
import json
import lzma
import math
import os
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cs_extract import _ids_as_text  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
FOV_DEG = 45                 # "in field of view" = within 45 deg of where the player looks
SUPPORT_UNITS = 1000         # teammates within this distance count as close support
SMOKE_RADIUS, FIRE_RADIUS = 144, 120
ROUND_TIME_S, BOMB_TIMER_S = 115, 40
WATCH_DEG = 30


def gap_deg(view_deg, x0, y0, x1, y1):
    if None in (view_deg, x0, y0, x1, y1):
        return None
    to = math.degrees(math.atan2(y1 - y0, x1 - x0))
    return abs((view_deg - to + 180) % 360 - 180)


def esta_player(p):
    """ESTA frame player -> common fields."""
    inv = p.get("inventory") or []
    ammo = next((w.get("ammoInMagazine") for w in inv if w.get("weaponName") == p.get("activeWeapon")), None)
    return {"steamID": p["steamID"], "side": p["side"], "alive": p.get("isAlive"), "x": p.get("x"),
            "y": p.get("y"), "z": p.get("z"), "yaw": p.get("viewX"), "pitch": p.get("viewY"),
            "hp": p.get("hp"), "armor": p.get("armor"), "helmet": p.get("hasHelmet"),
            "defuser": p.get("hasDefuse"), "weapon": p.get("activeWeapon"), "ammo": ammo,
            "scoped": p.get("isScoped"), "ducking": p.get("isDucking"), "walking": p.get("isWalking"),
            "airborne": p.get("isAirborne"), "flash": 1.0 if p.get("isBlinded") else 0.0, "place": None,
            "defusing": p.get("isDefusing"), "bomb_zone": p.get("isInBombZone"),
            "equip": p.get("equipmentValue"), "cash": p.get("cash"), "shots_fired": None,
            "speed": math.hypot(p.get("velocityX") or 0, p.get("velocityY") or 0),
            "spotted_by": None, "utility": p.get("totalUtility"), "has_bomb": p.get("hasBomb")}


def analyse(path):
    d = _ids_as_text(json.load(lzma.open(path)))
    mid, tr = os.path.basename(path).split(".")[0], d.get("tickRate") or 128
    rows = []
    rounds = [r for r in d["gameRounds"] or [] if not r.get("isWarmup") and r.get("frames")]
    for r in rounds:
        fe = r.get("freezeTimeEndTick") or r["startTick"]
        sec = lambda tick: (tick - fe) / tr
        rn = r["roundNum"] - 1
        plant = next((b for b in r.get("bombEvents") or [] if b["bombAction"] == "plant"), None)
        frames = r["frames"]
        ftick = np.array([f["tick"] for f in frames])
        kills = sorted([k for k in r.get("kills") or [] if k.get("victimSteamID")], key=lambda k: k["tick"])
        dmg = sorted(r.get("damages") or [], key=lambda x: x["tick"])
        fires = r.get("weaponFires") or []
        smokes = r.get("smokeSpans")
        mollies = r.get("molotovSpans")
        for kn, k in enumerate(kills):
            a, v, t = k.get("attackerSteamID"), k["victimSteamID"], k["tick"]
            smk, fir = [], []
            if k.get("context"):                                  # CS2: exact pre-kill snapshot
                snap = {p["steamID"]: p for p in k["context"]["players"]}
                source = "exact"
            else:                                                 # ESTA: frame at or before the kill
                i = int(np.searchsorted(ftick, t, side="right")) - 1
                fr = frames[max(i, 0)]
                snap = {p["steamID"]: esta_player(p) for s in ("t", "ct") for p in (fr[s].get("players") or [])}
                source = f"frame {(t - fr['tick']) / tr:.2f}s earlier"
                smk = [{"x": s_.get("x"), "y": s_.get("y")} for s_ in fr.get("smokes") or []]
                fir = [{"x": f_.get("x"), "y": f_.get("y")} for f_ in fr.get("fires") or []]
            K, V = snap.get(a, {}), snap.get(v, {})
            kside, vside = K.get("side") or k.get("attackerSide"), V.get("side") or k.get("victimSide")
            alive = {s: [p for p in snap.values() if p["side"] == s and p.get("alive")] for s in ("T", "CT")}
            kx, ky = k.get("attackerX") or K.get("x"), k.get("attackerY") or K.get("y")
            vx, vy = k.get("victimX") or V.get("x"), k.get("victimY") or V.get("y")
            # utility active at the kill
            if smokes is not None:
                smk = [s_ for s_ in smokes if s_["start"] <= t <= s_["end"]]
                fir = [f_ for f_ in mollies if f_["start"] <= t <= f_["end"]]
            near = lambda lst, x, y, rad: (int(any(u["x"] is not None and math.dist((x, y), (u["x"], u["y"])) <= rad
                                                   for u in lst)) if x is not None else None)
            # fight history from damage and shot events
            fd_k = next((x["tick"] for x in dmg if x["attackerSteamID"] == a and x["victimSteamID"] == v), None)
            fd_v = next((x["tick"] for x in dmg if x["attackerSteamID"] == v and x["victimSteamID"] == a), None)
            hit_v = [x for x in dmg if x["victimSteamID"] == v and x["tick"] <= t and x.get("attackerSteamID")]
            recent = [x for x in hit_v if sec(t) - sec(x["tick"]) <= 5]
            mates = lambda side, me: [p for p in alive.get(side, []) if p["steamID"] != me]
            dists = lambda side, me, x, y: [math.dist((x, y), (p["x"], p["y"])) for p in mates(side, me)
                                            if x is not None and p.get("x") is not None]
            kd, vd = dists(kside, a, kx, ky), dists(vside, v, vx, vy)
            v_mates = mates(vside, v)
            row = {
                "kill_id": f"{mid}_{rn}_{kn}", "match_id": mid, "map": d.get("mapName"), "round": rn,
                "tick": t, "snapshot": source,
                # round
                "t_since_freeze_end_s": round(sec(t), 2),
                "bomb_planted": int(plant is not None and plant["tick"] <= t),
                "t_since_plant_s": round(sec(t) - sec(plant["tick"]), 2) if plant and plant["tick"] <= t else None,
                "time_left_s": round((BOMB_TIMER_S - (sec(t) - sec(plant["tick"]))) if plant and plant["tick"] <= t
                                     else ROUND_TIME_S - sec(t), 2),
                "bomb_site": plant.get("bombSite") if plant and plant["tick"] <= t else None,
                "killer_side": kside, "t_score": r.get("tScore"), "ct_score": r.get("ctScore"),
                "t_buy": r.get("tBuyType"), "ct_buy": r.get("ctBuyType"),
                # geometry
                "distance": k.get("distance") if k.get("distance") is not None else
                (math.dist((kx, ky), (vx, vy)) if None not in (kx, ky, vx, vy) else None),
                "height_diff": (K["z"] - V["z"]) if K.get("z") is not None and V.get("z") is not None else None,
                "killer_aim_error_deg": gap_deg(k.get("attackerViewX") if k.get("attackerViewX") is not None
                                                else K.get("yaw"), kx, ky, vx, vy),
                "victim_facing_error_deg": gap_deg(k.get("victimViewX") if k.get("victimViewX") is not None
                                                   else V.get("yaw"), vx, vy, kx, ky),
                # fight
                "time_to_kill_s": round(sec(t) - sec(fd_k), 3) if fd_k is not None else None,
                "killer_shot_first": (int(fd_k <= fd_v) if fd_k is not None and fd_v is not None
                                      else 1 if fd_k is not None else None),
                "killer_shots_last_3s": sum(1 for f in fires if f["playerSteamID"] == a and 0 <= sec(t) - sec(f["tick"]) <= 3),
                "victim_shots_last_3s": sum(1 for f in fires if f["playerSteamID"] == v and 0 <= sec(t) - sec(f["tick"]) <= 3),
                "killer_damage_to_victim": sum(x["hpDamageTaken"] for x in hit_v if x["attackerSteamID"] == a),
                "victim_damage_to_killer": sum(x["hpDamageTaken"] for x in dmg if x["attackerSteamID"] == v
                                               and x["victimSteamID"] == a and x["tick"] <= t),
                "enemies_hit_victim_5s": len({x["attackerSteamID"] for x in recent}),
                "victim_damaged_by_others": int(any(x["attackerSteamID"] != a for x in hit_v)),
                # team
                "killer_team_alive": len(alive.get(kside, [])), "victim_team_alive": len(alive.get(vside, [])),
                "killer_team_hp": sum(p.get("hp") or 0 for p in alive.get(kside, [])),
                "victim_team_hp": sum(p.get("hp") or 0 for p in alive.get(vside, [])),
                "killer_team_equip": sum(p.get("equip") or 0 for p in alive.get(kside, [])),
                "victim_team_equip": sum(p.get("equip") or 0 for p in alive.get(vside, [])),
                "killer_team_utility": sum(p.get("utility") or 0 for p in alive.get(kside, [])),
                "victim_team_utility": sum(p.get("utility") or 0 for p in alive.get(vside, [])),
                "killer_nearest_mate": min(kd) if kd else None, "victim_nearest_mate": min(vd) if vd else None,
                "killer_mates_within_1000": sum(x <= SUPPORT_UNITS for x in kd),
                "victim_mates_within_1000": sum(x <= SUPPORT_UNITS for x in vd),
                "victim_mates_facing_killer": sum(1 for p in v_mates if (gap_deg(p.get("yaw"), p.get("x"), p.get("y"), kx, ky)
                                                                       or 999) <= WATCH_DEG),
                # utility
                "smokes_active": len(smk), "molotovs_active": len(fir),
                "killer_in_smoke": near(smk, kx, ky, SMOKE_RADIUS), "victim_in_smoke": near(smk, vx, vy, SMOKE_RADIUS),
                "killer_in_molotov": near(fir, kx, ky, FIRE_RADIUS), "victim_in_molotov": near(fir, vx, vy, FIRE_RADIUS),
                # kill flags from the event
                "weapon": k.get("weapon"), "headshot": int(bool(k.get("isHeadshot"))),
                "wallbang": int(bool(k.get("isWallbang"))), "thru_smoke": int(bool(k.get("thruSmoke"))),
                "no_scope": int(bool(k.get("noScope"))),
                # result (report only)
                "killer_team_won_round": int(r.get("winningSide") == kside),
                "killer_traded_5s": int(any(k2.get("victimSteamID") == a and 0 < sec(k2["tick"]) - sec(t) <= 5
                                            for k2 in kills)),
            }
            row["killer_in_victim_fov"] = (int(row["victim_facing_error_deg"] <= FOV_DEG)
                                           if row["victim_facing_error_deg"] is not None else None)
            row["victim_in_killer_fov"] = (int(row["killer_aim_error_deg"] <= FOV_DEG)
                                           if row["killer_aim_error_deg"] is not None else None)
            for pre, P in (("k_", K), ("v_", V)):
                for f in ("hp", "armor", "helmet", "defuser", "weapon", "ammo", "scoped", "ducking", "walking",
                          "airborne", "speed", "flash", "place", "z", "pitch", "equip", "cash", "utility",
                          "has_bomb", "defusing", "bomb_zone", "shots_fired"):
                    val = P.get(f)
                    row[pre + f] = int(val) if isinstance(val, bool) else val
                row[pre + "blinded"] = int((P.get("flash") or 0) > 0) if P else None
            # radar spotting (CS2 only): approximate_spotted_by = the game's approximate radar "spotted" flag,
            # updated periodically - NOT exact line of sight (the killer is flagged in only ~55% of kills)
            if K.get("spotted_by") is not None and V.get("spotted_by") is not None:
                row["radar_killer_spotted_by_victim"] = int(v in K["spotted_by"])
                row["radar_victim_spotted_by_killer"] = int(a in V["spotted_by"])
                row["radar_enemies_spotting_killer"] = sum(1 for s_ in K["spotted_by"] if snap.get(s_, {}).get("side") == vside)
                row["radar_enemies_spotting_victim"] = sum(1 for s_ in V["spotted_by"] if snap.get(s_, {}).get("side") == kside)
                row["radar_victim_mates_spotting_killer"] = sum(1 for s_ in K["spotted_by"] if s_ != v
                                                        and snap.get(s_, {}).get("side") == vside)
            rows.append(row)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("out")
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args()
    files = sorted(glob.glob(os.path.join(a.folder, "**", "*.json.xz"), recursive=True))
    os.makedirs(a.out, exist_ok=True)
    print(f"{len(files)} matches")
    rows = []
    with ProcessPoolExecutor(a.workers) as ex:
        for n, r in enumerate(ex.map(analyse, files, chunksize=4), 1):
            rows += r
            if n % 100 == 0:
                print(f"  {n}/{len(files)}", flush=True)
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(a.out, "cs_kill_context.csv"), index=False, encoding="utf-8-sig")
    print(f"Wrote cs_kill_context.csv: {len(df)} kills x {df.shape[1]} columns")
    print("Filled share of key columns:")
    for c in ["k_hp", "v_hp", "k_weapon", "k_speed", "k_place", "killer_aim_error_deg", "victim_facing_error_deg",
              "radar_killer_spotted_by_victim", "time_to_kill_s", "smokes_active", "killer_in_smoke"]:
        if c in df:
            print(f"  {c:28s} {df[c].notna().mean():.0%}")


if __name__ == "__main__":
    main()
