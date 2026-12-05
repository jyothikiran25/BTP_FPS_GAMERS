"""
cs2_to_esta.py - convert professional CS2 demos (.dem) into the ESTA match format, so
cs_extract.py and csskill.py run on CS2 exactly as on CS:GO.

Parser: demoparser2 (the same parser used for sneakyzero/cs2-pro-round-economy).
Output: one <demo>.json.xz per demo with gameRounds -> kills, damages, flashes, grenades,
        weaponFires, bombEvents and 2 Hz frames (positions, view yaw, inventory, money).

CS2 differences handled here
  * 64 tick; MR12 (pistol rounds 1 and 13) - pass --mr12 to csskill.py
  * bombsite labels: the bomb_planted event gives an entity index, not A/B, so plant spots
    are clustered per map (2 clusters) and called A/B by x position. The names are
    consistent within a map but may be swapped relative to the in-game callouts.
  * flash assists: player_death.assistedflash marks the assister as the flash thrower
  * "moving shot" = attacker speed > 110 units/s when the damage happened (ESTA used a
    strafe flag instead, so CS:GO and CS2 values are not directly comparable)
  * HLTV-style buy types from the team's freeze-end equipment value
    (< $5k full eco, < $10k semi eco, < $20k semi buy, else full buy)

Usage: python cs2_to_esta.py D:/valoskill_cs2/demos D:/valoskill_cs2/esta_like [--workers 3]
"""
import argparse
import glob
import json
import lzma
import math
import os
import re
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
TICK = 64
FRAME_STEP = TICK // 2           # 2 Hz frames, like ESTA
TRADE_S = 5.0
MOVING_SPEED = 110.0

GRENADES = {"hegrenade": "HE Grenade", "flashbang": "Flashbang", "smokegrenade": "Smoke Grenade",
            "molotov": "Molotov", "incgrenade": "Incendiary Grenade", "decoy": "Decoy Grenade"}
PISTOLS = {"glock", "usp_silencer", "hkp2000", "p250", "fiveseven", "tec9", "cz75a", "deagle", "revolver", "elite"}
SMGS = {"mac10", "mp9", "mp7", "mp5sd", "ump45", "p90", "bizon"}
HEAVY = {"nova", "xm1014", "sawedoff", "mag7", "m249", "negev"}
HITGROUP = {"head": "Head", "neck": "Neck", "chest": "Chest", "stomach": "Stomach", "left_arm": "LeftArm",
            "right_arm": "RightArm", "left_leg": "LeftLeg", "right_leg": "RightLeg", "generic": "Generic"}
PLAYER_FIELDS = ["X", "Y", "yaw", "is_alive", "team_num", "current_equip_value", "balance",
                 "cash_spent_this_round", "inventory", "team_clan_name"]
# full snapshot of all 10 players one tick before every kill (kill context)
CTX_FIELDS = ["X", "Y", "Z", "yaw", "pitch", "is_alive", "team_num", "health", "armor_value", "has_helmet",
              "has_defuser", "active_weapon_name", "active_weapon_ammo", "is_scoped", "ducking", "is_walking",
              "is_airborne", "flash_duration", "last_place_name", "is_defusing", "in_bomb_zone",
              "current_equip_value", "balance", "shots_fired", "approximate_spotted_by", "inventory"]
SPEED_GAP = 8                    # ticks between the two snapshots used for movement speed


def wclass(w):
    w = str(w or "").replace("weapon_", "")
    if w in GRENADES or w == "inferno":
        return "Grenade"
    if w.startswith(("knife", "bayonet")) or w in ("taser", "c4"):
        return "Equipment"
    if w in PISTOLS:
        return "Pistols"
    if w in SMGS:
        return "SMG"
    if w in HEAVY:
        return "Heavy"
    return "Rifle"


def sid(x):
    """SteamID64 as 'S7656...'. Never pass it through float: 17 digits do not fit (they get rounded)."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    s = str(x).strip()
    if s.endswith(".0"):
        s = s[:-2]
    return None if s in ("", "0", "nan", "None") else f"S{s}"


def _f(x):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else float(x)


def ev(p, name, **kw):
    """parse_event returns [] (not a DataFrame) when the event never happens in a demo."""
    x = p.parse_event(name, **kw)
    return x if isinstance(x, pd.DataFrame) else pd.DataFrame(columns=["tick"])


def blinds_from_flashbangs(p):
    """Some demos (e.g. IEM Cologne 2026) have no player_blind events. Rebuild them: read every
    player's flash_duration just before and just after each flashbang detonation; a player who
    becomes blinded (>= 0.5 s) at that moment was flashed by that thrower."""
    det = ev(p, "flashbang_detonate")
    if det.empty:
        return pd.DataFrame(columns=["tick", "attacker_steamid", "user_steamid", "blind_duration"])
    before = sorted({int(t) - 1 for t in det["tick"]})
    after = sorted({int(t) + 2 for t in det["tick"]})
    fd = p.parse_ticks(["flash_duration"], ticks=before + after)
    fd = {(int(t), str(s)): v for t, s, v in zip(fd["tick"], fd["steamid"], fd["flash_duration"])}
    rows = []
    for t, thrower in zip(det["tick"], det["user_steamid"]):
        t = int(t)
        for (tt, s), v in [(k, v) for k, v in fd.items() if k[0] == t + 2]:
            prev = fd.get((t - 1, s), 0.0) or 0.0
            if (v or 0) >= 0.5 and v > prev + 0.3:
                rows.append({"tick": t, "attacker_steamid": thrower, "user_steamid": s, "blind_duration": float(v)})
    return pd.DataFrame(rows, columns=["tick", "attacker_steamid", "user_steamid", "blind_duration"])


def utility_spans(p, start_event, end_event):
    """Active smokes / molotovs: [{start, end, x, y}] matched by grenade entity id."""
    st, en = ev(p, start_event), ev(p, end_event)
    if st.empty:
        return []
    ends = defaultdict(list)
    for e, t in zip(en.get("entityid", []), en.get("tick", [])):
        ends[e].append(int(t))
    out = []
    for e, t, x, y in zip(st["entityid"], st["tick"], st["x"], st["y"]):
        later = [u for u in ends.get(e, []) if u >= t]
        out.append({"start": int(t), "end": min(later) if later else int(t) + 20 * TICK, "x": _f(x), "y": _f(y)})
    return out


def kill_snapshot(ctx_by_tick, tick):
    """All 10 players one tick before the kill (plus speed from SPEED_GAP ticks earlier)."""
    now, before = ctx_by_tick.get(tick - 1), ctx_by_tick.get(tick - 1 - SPEED_GAP)
    if now is None:
        return None
    prev = {} if before is None else {str(r.steamid): (r.X, r.Y) for r in before.itertuples()}
    players = []
    for r in now.itertuples():
        if r.team_num not in (2, 3):
            continue
        px = prev.get(str(r.steamid))
        speed = (math.hypot(r.X - px[0], r.Y - px[1]) * TICK / SPEED_GAP) if px else None
        inv = list(r.inventory or [])
        players.append({
            "steamID": sid(r.steamid), "side": "T" if r.team_num == 2 else "CT", "alive": bool(r.is_alive),
            "x": _f(r.X), "y": _f(r.Y), "z": _f(r.Z), "yaw": _f(r.yaw), "pitch": _f(r.pitch),
            "hp": int(r.health or 0), "armor": int(r.armor_value or 0), "helmet": bool(r.has_helmet),
            "defuser": bool(r.has_defuser), "weapon": r.active_weapon_name,
            "ammo": _f(r.active_weapon_ammo), "scoped": bool(r.is_scoped), "ducking": bool(r.ducking),
            "walking": bool(r.is_walking), "airborne": bool(r.is_airborne),
            "flash": _f(r.flash_duration), "place": r.last_place_name or None,
            "defusing": bool(r.is_defusing), "bomb_zone": bool(r.in_bomb_zone),
            "equip": int(r.current_equip_value or 0), "cash": int(r.balance or 0),
            "shots_fired": int(r.shots_fired or 0), "speed": speed,
            "spotted_by": [sid(x) for x in (r.approximate_spotted_by or [])],
            "utility": sum(1 for w in inv if any(g in str(w) for g in ("Grenade", "Flashbang", "Molotov", "Decoy"))),
            "has_bomb": any("C4" in str(w) for w in inv)})
    return {"players": players}


def plant_spots(path):
    from demoparser2 import DemoParser
    p = DemoParser(path)
    mapname = p.parse_header()["map_name"]
    bp = ev(p, "bomb_planted", player=["X", "Y"])
    return mapname, list(zip(bp["user_X"], bp["user_Y"])) if len(bp) else []


def convert(job):
    path, out, centres = job
    from demoparser2 import DemoParser
    name = os.path.basename(path)[:-4]
    dst = os.path.join(out, name + ".json.xz")
    if os.path.exists(dst):
        return name, "exists"
    try:
        p = DemoParser(path)
        mapname = p.parse_header()["map_name"]
        other = ["is_warmup_period"]
        fe = ev(p, "round_freeze_end", other=other)
        re_ = ev(p, "round_end", other=other)
        bnm = ev(p, "begin_new_match")
        if bnm.empty:                              # some demos lack it: use the match-start announcement
            bnm = ev(p, "round_announce_match_start")
        start = int(bnm["tick"].max()) if len(bnm) else 0
        fe = sorted(int(t) for t, w in zip(fe["tick"], fe["is_warmup_period"]) if not w and t >= start)
        ends = re_[(~re_["is_warmup_period"].astype(bool)) & (re_["tick"] >= start)].sort_values("tick")
        rounds_meta, prev_end = [], start
        for t_end, winner, reason in zip(ends["tick"], ends["winner"], ends["reason"]):
            fz = [t for t in fe if prev_end <= t < t_end]
            if not fz:
                prev_end = t_end
                continue
            rounds_meta.append((prev_end, fz[-1], int(t_end), str(winner).upper(), str(reason)))
            prev_end = t_end
        if not rounds_meta:
            return name, "no rounds"

        deaths = ev(p, "player_death", player=["X", "Y", "yaw"])
        hurts = ev(p, "player_hurt", player=["X", "Y", "velocity_X", "velocity_Y"])
        blinds = ev(p, "player_blind")
        if blinds.empty:
            blinds = blinds_from_flashbangs(p)
        fires = ev(p, "weapon_fire")
        planted = ev(p, "bomb_planted", player=["X", "Y"])
        defused = ev(p, "bomb_defused", player=["X", "Y"])
        # exact pre-kill snapshots (tick - 1) and a second one SPEED_GAP ticks earlier for speed
        kill_ticks = sorted({int(t) for t in deaths["tick"]}) if len(deaths) else []
        ctx = p.parse_ticks(CTX_FIELDS, ticks=sorted({t - 1 for t in kill_ticks} |
                                                     {t - 1 - SPEED_GAP for t in kill_ticks})) if kill_ticks else None
        ctx_by_tick = {t: g for t, g in ctx.groupby("tick")} if ctx is not None and len(ctx) else {}
        smokes = utility_spans(p, "smokegrenade_detonate", "smokegrenade_expired")
        molotovs = utility_spans(p, "inferno_startburn", "inferno_expire")
        frame_ticks = sorted({t for _, fz, end, _, _ in rounds_meta for t in range(fz, end + 1, FRAME_STEP)})
        ticks = p.parse_ticks(PLAYER_FIELDS, ticks=frame_ticks)
        ticks = ticks[ticks["team_num"].isin([2, 3])]
        by_tick = {t: g for t, g in ticks.groupby("tick")}

        blind_spans = defaultdict(list)            # victim -> [(start, end)]
        for _, b in blinds.iterrows():
            if (b["blind_duration"] or 0) >= 0.5:
                blind_spans[sid(b["user_steamid"])].append((b["tick"], b["tick"] + b["blind_duration"] * TICK))
        blinded = lambda s, t: any(a <= t <= e for a, e in blind_spans.get(s, []))

        rounds, score = [], defaultdict(int)
        for n, (rstart, fz, end, winner, reason) in enumerate(rounds_meta, 1):
            g0 = by_tick.get(min((t for t in frame_ticks if t >= fz), default=fz))
            if g0 is None or len(g0) < 10:
                continue
            side_of = {sid(r.steamid): ("T" if r.team_num == 2 else "CT") for r in g0.itertuples()}
            team_of = {sid(r.steamid): (r.team_clan_name or ("T" if r.team_num == 2 else "CT")) for r in g0.itertuples()}
            t_team = next((team_of[s] for s in side_of if side_of[s] == "T"), "T")
            ct_team = next((team_of[s] for s in side_of if side_of[s] == "CT"), "CT")
            inr = lambda df: df[(df["tick"] >= fz) & (df["tick"] <= end)]
            teq = {sd: sum(r.current_equip_value for r in g0.itertuples() if side_of[sid(r.steamid)] == sd)
                   for sd in ("T", "CT")}
            hltv = lambda v: "Full Eco" if v < 5000 else "Semi Eco" if v < 10000 else "Semi Buy" if v < 20000 else "Full Buy"

            frames = []
            for t in range(fz, end + 1, FRAME_STEP):
                g = by_tick.get(t)
                if g is None:
                    continue
                fr = {"tick": int(t), "t": {"players": []}, "ct": {"players": []}}
                for r in g.itertuples():
                    s = sid(r.steamid)
                    pl = {"steamID": s, "name": r.name, "team": team_of.get(s, r.team_clan_name),
                          "side": "T" if r.team_num == 2 else "CT", "x": _f(r.X), "y": _f(r.Y),
                          "viewX": _f(r.yaw) % 360 if _f(r.yaw) is not None else None,
                          "isAlive": bool(r.is_alive), "equipmentValue": int(r.current_equip_value or 0),
                          "equipmentValueFreezetimeEnd": int(r.current_equip_value or 0),
                          "cash": int(r.balance or 0), "cashSpendThisRound": int(r.cash_spent_this_round or 0),
                          "inventory": [{"weaponName": w} for w in (r.inventory or [])]}
                    fr["t" if r.team_num == 2 else "ct"]["players"].append(pl)
                frames.append(fr)

            kills = []
            for k in inr(deaths).itertuples():
                a, v, ast = sid(k.attacker_steamid), sid(k.user_steamid), sid(k.assister_steamid)
                flash = bool(k.assistedflash)
                kills.append({
                    "tick": int(k.tick), "attackerSteamID": a, "attackerName": k.attacker_name,
                    "victimSteamID": v, "victimName": k.user_name,
                    "attackerX": _f(k.attacker_X), "attackerY": _f(k.attacker_Y),
                    "victimX": _f(k.user_X), "victimY": _f(k.user_Y),
                    "attackerViewX": _f(k.attacker_yaw) % 360 if _f(k.attacker_yaw) is not None else None,
                    "victimViewX": _f(k.user_yaw) % 360 if _f(k.user_yaw) is not None else None,
                    "assisterSteamID": None if flash else ast, "flashThrowerSteamID": ast if flash else None,
                    "isHeadshot": bool(k.headshot), "isWallbang": (k.penetrated or 0) > 0,
                    "thruSmoke": bool(k.thrusmoke), "noScope": bool(k.noscope),
                    "attackerBlinded": bool(k.attackerblind), "victimBlinded": blinded(v, k.tick),
                    "isSuicide": a is None or a == v, "weapon": k.weapon, "weaponClass": wclass(k.weapon),
                    "distance": _f(k.distance), "context": kill_snapshot(ctx_by_tick, int(k.tick))})
            for k in kills:                       # trade = avenges a teammate killed by this victim <= 5 s ago
                k["isTrade"] = any(k2["attackerSteamID"] == k["victimSteamID"] and k2["tick"] < k["tick"]
                                   and side_of.get(k2["victimSteamID"]) == side_of.get(k["attackerSteamID"])
                                   and (k["tick"] - k2["tick"]) / TICK <= TRADE_S for k2 in kills)
            damages = []
            for h in inr(hurts).itertuples():
                a, v = sid(h.attacker_steamid), sid(h.user_steamid)
                if a is None:
                    continue
                speed = math.hypot(_f(h.attacker_velocity_X) or 0, _f(h.attacker_velocity_Y) or 0)
                damages.append({"tick": int(h.tick), "attackerSteamID": a, "victimSteamID": v,
                                "isFriendlyFire": side_of.get(a) == side_of.get(v),
                                "hpDamageTaken": int(h.dmg_health or 0), "weaponClass": wclass(h.weapon),
                                "hitGroup": HITGROUP.get(str(h.hitgroup), "Generic"),
                                "attackerStrafe": speed > MOVING_SPEED})
            wf = inr(fires)
            weapon_fires = [{"tick": int(w.tick), "playerSteamID": sid(w.user_steamid), "weaponClass": wclass(w.weapon)}
                            for w in wf.itertuples()]
            grenades = [{"throwTick": int(w.tick), "throwerSteamID": sid(w.user_steamid),
                         "grenadeType": GRENADES[str(w.weapon).replace("weapon_", "")]}
                        for w in wf.itertuples() if str(w.weapon).replace("weapon_", "") in GRENADES]
            flashes = [{"tick": int(b.tick), "attackerSteamID": sid(b.attacker_steamid),
                        "playerSteamID": sid(b.user_steamid), "flashDuration": float(b.blind_duration or 0)}
                       for b in inr(blinds).itertuples()]
            bomb = []
            for b in inr(planted).itertuples():
                site = None
                if (mapname, "A") in centres:
                    site = min(("A", "B"), key=lambda s: math.dist((b.user_X, b.user_Y), centres[(mapname, s)]))
                bomb.append({"tick": int(b.tick), "bombAction": "plant", "playerSteamID": sid(b.user_steamid),
                             "playerX": _f(b.user_X), "playerY": _f(b.user_Y), "bombSite": site})
            for b in inr(defused).itertuples():
                bomb.append({"tick": int(b.tick), "bombAction": "defuse", "playerSteamID": sid(b.user_steamid),
                             "playerX": _f(b.user_X), "playerY": _f(b.user_Y), "bombSite": None})
            win_team = t_team if winner == "T" else ct_team
            rounds.append({"roundNum": n, "isWarmup": False, "startTick": int(rstart), "freezeTimeEndTick": int(fz),
                           "endTick": int(end), "tScore": score[t_team], "ctScore": score[ct_team],
                           "tTeam": t_team, "ctTeam": ct_team, "winningSide": winner, "winningTeam": win_team,
                           "roundEndReason": reason, "tBuyType": hltv(teq["T"]), "ctBuyType": hltv(teq["CT"]),
                           "kills": kills, "damages": damages, "grenades": grenades, "flashes": flashes,
                           "weaponFires": weapon_fires, "bombEvents": bomb, "frames": frames,
                           "smokeSpans": [x for x in smokes if x["end"] >= fz and x["start"] <= end],
                           "molotovSpans": [x for x in molotovs if x["end"] >= fz and x["start"] <= end]})
            score[win_team] += 1
        m = re.match(r"(\d+)-", name)
        doc = {"matchId": int(m.group(1)) if m else None, "demoId": name, "mapName": mapname, "tickRate": TICK,
               "matchDate": None, "source": "cs2povarchive/cs2-demos (Apache-2.0), parsed with demoparser2",
               "gameRounds": rounds}
        with lzma.open(dst + ".part", "wt", encoding="utf-8") as f:
            json.dump(doc, f)
        os.replace(dst + ".part", dst)
        return name, f"{len(rounds)} rounds"
    except Exception as e:                     # one broken demo must not stop the run
        return name, f"FAILED {type(e).__name__}: {e}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("demos")
    ap.add_argument("out")
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    files = sorted(glob.glob(os.path.join(a.demos, "*.dem")))
    print(f"{len(files)} demos")
    # pass 1: plant spots per map -> two site centres per map (A = smaller x)
    spots = defaultdict(list)
    with ProcessPoolExecutor(a.workers) as ex:
        for mapname, pts in ex.map(plant_spots, files):
            spots[mapname] += pts
    from sklearn.cluster import KMeans
    centres = {}
    for mapname, pts in spots.items():
        if len(pts) >= 6:
            c = KMeans(2, n_init=10, random_state=0).fit(np.array(pts)).cluster_centers_
            c = sorted(map(tuple, c))
            centres[(mapname, "A")], centres[(mapname, "B")] = c[0], c[1]
    print(f"Bombsite clusters for {len(centres) // 2} maps")
    with ProcessPoolExecutor(a.workers) as ex:
        for n, (name, status) in enumerate(ex.map(convert, [(f, a.out, centres) for f in files]), 1):
            print(f"  [{n}/{len(files)}] {name}: {status}", flush=True)


if __name__ == "__main__":
    main()
