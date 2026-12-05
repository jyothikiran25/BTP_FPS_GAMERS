"""
cs2_positions.py - FULL POSITIONAL DATA for the 1,620 CS2 pro players (1,988 HLTV maps).

For every map it downloads the demo from Hugging Face (blanchon/cs2_dataset_demo, CC-BY-4.0), parses it
with demoparser2, saves compact Parquet tables, and DELETES the .dem (about 470 MB each), so disk use stays
small. Resumable: maps already done are skipped; stop it any time (Ctrl+C) and run it again.

Per map  ->  <OUT>/maps/<match_id>-<map_index>/
  positions.parquet   every player every 1/HZ s through every round (freeze end -> round end):
                      x y z, yaw pitch, speed, hp, armor, helmet, kit, alive, active weapon, ammo, scoped,
                      ducking, walking, airborne, flashed, map place, in bomb zone, defusing, cash, equipment
  shots.parquet       every bullet fired (weapon_fire): shooter, weapon, position, view angles, speed, scoped
  hurts.parquet       every damage event: attacker, victim, weapon, damage, armor damage, hit group, positions
  deaths.parquet      every kill with attacker / victim / assister positions and flags
  grenades.parquet    HE / flash / smoke / molotov / decoy detonations: thrower, x y z
  blinds.parquet      who flashed whom and for how long
  bomb.parquet        plants, defuses, explosions with position
  kill_context.parquet  every kill: killer and victim position, distance, height difference, killer aim error,
                      victim facing / blindsided, speeds, HP, weapons held, scoped / ducking / flashed, team alive,
                      nearest teammate, teammates within 1,000 units, who could see whom, equipment
  shots.parquet       (also) hit / head hit / damage / victim matched to every bullet, burst number, bullet
                      number in the spray, first bullet, moving
  duels.parquet       one row per kill: REACTION TIME (victim continuously visible to the killer -> killer's
                      first shot), time to kill, shots in the duel, FIRE RATE (shots per second), was the
                      killer visible to the victim first
  info.json           map, teams, tick rate, rounds, players

Install (Windows, Python 3.10+):   pip install demoparser2 pandas pyarrow requests
Run (from this folder):            python cs2_positions.py --out D:/valoskill_cs2/positions
Options:  --hz 4          position sample rate (1-64; default 4 per second)
          --limit 50      only the next 50 maps (maps are ordered so new players are covered first)
          --keep-demos    keep the .dem files (needs ~935 GB for all maps)
          --test FILE.dem parse one local demo, no download
Then:     python cs2_positions_players.py --out D:/valoskill_cs2/positions   (per-player files)
"""
import argparse, glob, json, math, os, shutil, sys, threading, time, traceback, queue
from collections import defaultdict
import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
META = os.path.join(HERE, "..", "..", "cs_data", "hltv_cs2_meta")
REPO = "blanchon/cs2_dataset_demo"
POS_FIELDS = ["X", "Y", "Z", "yaw", "pitch", "velocity_X", "velocity_Y", "velocity_Z", "health", "armor_value",
              "has_helmet", "has_defuser", "is_alive", "team_num", "active_weapon_name", "active_weapon_ammo",
              "is_scoped", "ducking", "is_walking", "is_airborne", "flash_duration", "last_place_name",
              "in_bomb_zone", "is_defusing", "balance", "current_equip_value", "shots_fired"]
CTX_FIELDS = ["X", "Y", "Z", "yaw", "pitch", "velocity_X", "velocity_Y", "is_alive", "team_num", "health",
              "armor_value", "has_helmet", "active_weapon_name", "active_weapon_ammo", "is_scoped", "ducking",
              "is_walking", "is_airborne", "flash_duration", "last_place_name", "current_equip_value",
              "approximate_spotted_by"]
EYE = 64.0                   # eye height above origin (standing), used for 3-D aim angles
MOVING = 110.0               # units/s
BURST_GAP_S = 0.4            # a new spray/burst starts after this pause
GUNS = {"ak47", "m4a1", "m4a1_silencer", "m4a1_silencer_off", "awp", "galilar", "famas", "aug", "sg556", "ssg08", "scar20",
        "g3sg1", "glock", "usp_silencer", "usp_silencer_off", "hkp2000", "p250", "fiveseven", "tec9", "cz75a", "deagle",
        "revolver", "elite", "mp9", "mac10", "mp7", "mp5sd", "ump45", "p90", "bizon", "nova", "xm1014", "mag7", "sawedoff",
        "m249", "negev"}
wname = lambda w: str(w or "").replace("weapon_", "").lower()

def view_error(px, py, pz, yaw, pitch, tx, ty, tz):
    """Angle (deg) between a player's view direction and the direction to a target (3-D, eye height)."""
    y, p_ = np.radians(yaw.astype(float)), np.radians(pitch.astype(float))
    v = np.stack([np.cos(p_) * np.cos(y), np.cos(p_) * np.sin(y), -np.sin(p_)], 1)
    d = np.stack([tx - px, ty - py, tz - pz], 1).astype(float)
    d /= np.linalg.norm(d, axis=1, keepdims=True) + 1e-9
    return np.degrees(np.arccos(np.clip((v * d).sum(1), -1, 1)))

VERSION = 2                  # maps parsed with an older version are processed again
DUEL_WINDOW_S = 3.0          # look back this far before each kill for visibility and shots
VIS_GAP_S = 0.25             # the game's "spotted" flag flickers: gaps up to this long do not break visibility
FLICK_DEG = 10.0             # crosshair further than this from the victim = not yet on target
GRENADE_EVENTS = {"hegrenade_detonate": "HE", "flashbang_detonate": "Flash", "smokegrenade_detonate": "Smoke",
                  "inferno_startburn": "Molotov", "decoy_started": "Decoy"}

def sid(x):
    if x is None or (isinstance(x, float) and math.isnan(x)): return None
    try: return f"S{int(x)}"
    except (TypeError, ValueError): return None

def ev(p, name, **kw):
    try: x = p.parse_event(name, **kw)
    except Exception: return pd.DataFrame(columns=["tick"])
    return x if isinstance(x, pd.DataFrame) else pd.DataFrame(columns=["tick"])

def safe_fields(p, fields, ticks):
    """parse_ticks with all fields; if one is unknown in this demo version, drop it and retry."""
    fs = list(fields)
    while fs:
        try: return p.parse_ticks(fs, ticks=ticks)
        except Exception as e:
            bad = [f for f in fs if f in str(e)]
            if not bad: raise
            print(f"    field not available, skipped: {bad}", flush=True); fs = [f for f in fs if f not in bad]
    return pd.DataFrame()

def round_of(tick, rounds):
    for r in rounds:
        if r["freeze_end"] <= tick <= r["end"]: return r["round"]
    return None

def add_round(df, rounds, tr):
    if df.empty: return df
    df = df.drop(columns=[c for c in ("round", "t_s") if c in df.columns])
    fe = np.array([r["freeze_end"] for r in rounds]); en = np.array([r["end"] for r in rounds]); rn = np.array([r["round"] for r in rounds])
    t = df["tick"].values.astype(np.int64)
    i = np.searchsorted(fe, t, side="right") - 1
    ok = (i >= 0) & (t <= en[np.clip(i, 0, None)])
    df = df[ok].copy(); i = i[ok]
    df.insert(0, "round", rn[i]); df.insert(2, "t_s", (df["tick"].values - fe[i]) / tr)
    return df

def parse_map(dem, row, out_dir, hz):
    from demoparser2 import DemoParser
    p = DemoParser(dem)
    tr = int(((row.get("match") or {}).get("tick_rate")) or 64)
    # the HLTV metadata says 128, but CS2 demos are 64-tick: freeze time 20 s = 1,280 ticks at 64 tick (checked on 410 maps)
    fz = [int(r["freeze_end"]) - int(r["start"]) for r in row["rounds"] if int(r["start"]) > 0]
    if tr == 128 and fz and float(np.median(fz)) <= 1400: tr = 64
    rounds = [{"round": int(r["round_num"]) - 1, "freeze_end": int(r["freeze_end"]), "end": int(r["end"]),
               "winner": r.get("winner"), "reason": r.get("reason")} for r in row["rounds"]]
    rounds = sorted(rounds, key=lambda r: r["freeze_end"])
    step = max(1, round(tr / hz))
    # ---- positions through every round
    ticks = sorted({t for r in rounds for t in range(r["freeze_end"], r["end"] + 1, step)})
    pos = safe_fields(p, POS_FIELDS, ticks)
    pos = pos[pos["team_num"].isin([2, 3])].copy()
    pos["steamid"] = pos["steamid"].map(sid); pos["side"] = np.where(pos["team_num"] == 2, "T", "CT")
    pos = pos.drop(columns=[c for c in ["team_num", "velocity_X", "velocity_Y", "velocity_Z"] if c in pos])
    pos = add_round(pos, rounds, tr).sort_values(["steamid", "tick"])
    # the parser's velocity is measured between the ticks it was asked for, so compute speed ourselves
    g_ = pos.groupby(["steamid", "round"])
    dt = g_.tick.diff() / tr
    pos["speed"] = (np.hypot(g_.X.diff(), g_.Y.diff()) / dt).where(dt > 0)
    pos.loc[pos.speed > 400, "speed"] = np.nan          # respawn / teleport jumps
    pos = pos.sort_values(["round", "tick", "steamid"])
    for c in pos.columns:
        if pos[c].dtype == float and c not in ("X", "Y", "Z", "yaw", "pitch", "t_s", "speed", "flash_duration"):
            pos[c] = pd.to_numeric(pos[c], downcast="integer") if pos[c].notna().all() else pos[c].astype("float32")
    for c in ("X", "Y", "Z", "yaw", "pitch", "speed", "flash_duration", "velocity_X", "velocity_Y", "velocity_Z"):
        if c in pos: pos[c] = pos[c].astype("float32")
    pos.to_parquet(os.path.join(out_dir, "positions.parquet"), index=False, compression="zstd")
    # ---- events
    PL = ["X", "Y", "Z", "yaw", "pitch", "velocity_X", "velocity_Y", "is_scoped", "ducking", "is_walking"]
    fires = ev(p, "weapon_fire", player=PL)
    hurts = ev(p, "player_hurt", player=["X", "Y", "Z"])
    if len(hurts):
        hurts["attacker"] = hurts["attacker_steamid"].map(sid); hurts["victim"] = hurts["user_steamid"].map(sid)
        hurts["weapon_name"] = hurts["weapon"].map(wname)
        hurts = add_round(hurts, rounds, tr)
    if len(fires):
        fires["steamid"] = fires["user_steamid"].map(sid); fires["weapon_name"] = fires["weapon"].map(wname)
        fires = fires[fires.weapon_name.isin(GUNS)].sort_values(["steamid", "tick"]).reset_index(drop=True)
        vx, vy = (fires.get("user_velocity_X"), fires.get("user_velocity_Y"))
        fires["speed"] = np.hypot(vx.astype(float), vy.astype(float)) if vx is not None and vy is not None else np.nan
        fires["moving"] = (fires.speed > MOVING).astype(int)
        gap = fires.groupby("steamid").tick.diff() / tr
        new = gap.isna() | (gap > BURST_GAP_S) | (fires.weapon_name != fires.groupby("steamid").weapon_name.shift())
        fires["burst_id"] = new.cumsum(); fires["shot_in_burst"] = fires.groupby("burst_id").cumcount() + 1
        fires["first_bullet"] = (fires.shot_in_burst == 1).astype(int)
        # match each bullet hit (player_hurt by a gun) to the same shooter's latest shot at or just before that tick
        fires["hit"] = 0; fires["head_hit"] = 0; fires["damage"] = 0.0; fires["hit_victim"] = None
        if len(hurts):
            hb = hurts[hurts.weapon_name.isin(GUNS) & (hurts.attacker != hurts.victim)]
            shot_ticks = {s_: g.tick.values for s_, g in fires.groupby("steamid")}
            shot_index = {s_: g.index.values for s_, g in fires.groupby("steamid")}
            for a_, t_, dmg, hg, vic in zip(hb.attacker, hb.tick, hb.dmg_health, hb.get("hitgroup", pd.Series([None] * len(hb))), hb.victim):
                ts = shot_ticks.get(a_)
                if ts is None: continue
                j = np.searchsorted(ts, t_, side="right") - 1
                if j >= 0 and t_ - ts[j] <= 2:
                    ix = shot_index[a_][j]
                    fires.at[ix, "hit"] = 1; fires.at[ix, "damage"] += float(dmg or 0); fires.at[ix, "hit_victim"] = vic
                    if str(hg).lower() == "head": fires.at[ix, "head_hit"] = 1
        fires = add_round(fires, rounds, tr); fires.to_parquet(os.path.join(out_dir, "shots.parquet"), index=False, compression="zstd")
    if len(hurts): hurts.to_parquet(os.path.join(out_dir, "hurts.parquet"), index=False, compression="zstd")
    deaths = ev(p, "player_death", player=["X", "Y", "Z", "yaw", "pitch"])
    if len(deaths):
        for a, b in [("attacker_steamid", "attacker"), ("user_steamid", "victim"), ("assister_steamid", "assister")]:
            if a in deaths: deaths[b] = deaths[a].map(sid)
        deaths = add_round(deaths, rounds, tr); deaths.to_parquet(os.path.join(out_dir, "deaths.parquet"), index=False, compression="zstd")
    # ---- kill context: where everybody was, relative to killer and victim, one tick before each kill
    if len(deaths) and "attacker" in deaths:
        kd = deaths[deaths.attacker.notna() & (deaths.attacker != deaths.victim)].copy()
        gap = max(2, tr // 8)
        cx = safe_fields(p, [f for f in CTX_FIELDS if not f.startswith("velocity")],
                         sorted({int(t) - 1 for t in kd.tick} | {int(t) - 1 - gap for t in kd.tick})) if len(kd) else pd.DataFrame()
        if len(cx):
            cx["steamid"] = cx["steamid"].map(sid); cx = cx[cx.team_num.isin([2, 3])]
            snap = {t: g.set_index("steamid") for t, g in cx.groupby("tick")}
            def speed_of(s_, t_):
                a_, b_ = snap.get(t_ - 1), snap.get(t_ - 1 - gap)
                if a_ is None or b_ is None or s_ not in a_.index or s_ not in b_.index: return np.nan
                v_ = float(np.hypot(a_.loc[s_].X - b_.loc[s_].X, a_.loc[s_].Y - b_.loc[s_].Y)) * tr / gap
                return v_ if v_ <= 400 else np.nan
            rows = []
            for k in kd.itertuples():
                g = snap.get(int(k.tick) - 1)
                if g is None or k.attacker not in g.index or k.victim not in g.index: continue
                A, V = g.loc[k.attacker], g.loc[k.victim]
                al = g[g.is_alive.astype(bool)]
                ka = al[(al.team_num == A.team_num) & (al.index != k.attacker)]; ke = al[(al.team_num != A.team_num)]
                va = al[(al.team_num == V.team_num) & (al.index != k.victim)]
                dist = lambda P, Q: float(np.hypot(P.X - Q.X, P.Y - Q.Y))
                d2 = lambda P, G: np.hypot(G.X.values - P.X, G.Y.values - P.Y) if len(G) else np.array([])
                kam, vam = d2(A, ka), d2(V, va)
                sp = lambda P: speed_of(P.name, int(k.tick))
                ae = view_error(np.array([A.X]), np.array([A.Y]), np.array([A.Z + EYE]), np.array([A.yaw]), np.array([A.pitch]),
                                np.array([V.X]), np.array([V.Y]), np.array([V.Z + EYE]))[0]
                ve = view_error(np.array([V.X]), np.array([V.Y]), np.array([V.Z + EYE]), np.array([V.yaw]), np.array([V.pitch]),
                                np.array([A.X]), np.array([A.Y]), np.array([A.Z + EYE]))[0]
                sb = lambda P: {sid(x) for x in (P.approximate_spotted_by if P.approximate_spotted_by is not None else [])}
                rows.append({"tick": int(k.tick), "killer": k.attacker, "victim": k.victim, "weapon_name": wname(k.weapon),
                             "headshot": int(bool(getattr(k, "headshot", False))), "wallbang": int((getattr(k, "penetrated", 0) or 0) > 0),
                             "thru_smoke": int(bool(getattr(k, "thrusmoke", False))), "noscope": int(bool(getattr(k, "noscope", False))),
                             "killer_side": "T" if A.team_num == 2 else "CT",
                             "killer_x": A.X, "killer_y": A.Y, "killer_z": A.Z, "victim_x": V.X, "victim_y": V.Y, "victim_z": V.Z,
                             "killer_place": A.last_place_name, "victim_place": V.last_place_name,
                             "distance": dist(A, V), "height_diff": float(A.Z - V.Z),
                             "killer_aim_error_deg": ae, "victim_facing_error_deg": ve,
                             "victim_was_facing_killer": int(ve <= 45), "victim_blindsided": int(ve > 90),
                             "killer_speed": sp(A), "victim_speed": sp(V), "killer_moving": (int(sp(A) > MOVING) if not np.isnan(sp(A)) else None),
                             "killer_hp": A.health, "victim_hp": V.health, "killer_armor": A.armor_value, "victim_armor": V.armor_value,
                             "killer_weapon_held": wname(A.active_weapon_name), "victim_weapon_held": wname(V.active_weapon_name),
                             "killer_scoped": int(bool(A.is_scoped)), "killer_ducking": int(bool(A.ducking)), "killer_airborne": int(bool(A.is_airborne)),
                             "killer_flashed": int((A.flash_duration or 0) > 0), "victim_flashed": int((V.flash_duration or 0) > 0),
                             "killer_team_alive": len(ka) + 1, "victim_team_alive": len(va) + 1,
                             "killer_nearest_mate": float(kam.min()) if len(kam) else np.nan, "victim_nearest_mate": float(vam.min()) if len(vam) else np.nan,
                             "killer_mates_within_1000": int((kam < 1000).sum()), "victim_mates_within_1000": int((vam < 1000).sum()),
                             "enemies_seeing_killer": len(sb(A) & set(ke.index)), "teammates_seeing_victim_killer": len(sb(A) & set(va.index)),
                             "killer_seen_by_victim": int(k.victim in sb(A)), "victim_seen_by_killer": int(k.attacker in sb(V)),
                             "killer_equip": A.current_equip_value, "victim_equip": V.current_equip_value})
            if rows:
                add_round(pd.DataFrame(rows), rounds, tr).to_parquet(os.path.join(out_dir, "kill_context.parquet"), index=False, compression="zstd")
    g = []
    for e, kind in GRENADE_EVENTS.items():
        x = ev(p, e)
        if len(x):
            x = x.assign(grenade=kind, thrower=x["user_steamid"].map(sid) if "user_steamid" in x else None); g.append(x)
    if g: add_round(pd.concat(g, ignore_index=True), rounds, tr).to_parquet(os.path.join(out_dir, "grenades.parquet"), index=False, compression="zstd")
    bl = ev(p, "player_blind")
    if len(bl):
        bl["victim"] = bl["user_steamid"].map(sid); bl["thrower"] = bl["attacker_steamid"].map(sid)
        add_round(bl, rounds, tr).to_parquet(os.path.join(out_dir, "blinds.parquet"), index=False, compression="zstd")
    b = [ev(p, e, player=["X", "Y", "Z"]).assign(event=e) for e in ("bomb_planted", "bomb_defused", "bomb_exploded")]
    b = [x for x in b if len(x) > 0]
    if b:
        b = pd.concat(b, ignore_index=True)
        if "user_steamid" in b: b["steamid"] = b["user_steamid"].map(sid)
        add_round(b, rounds, tr).to_parquet(os.path.join(out_dir, "bomb.parquet"), index=False, compression="zstd")
    # ---- duels: reaction time, crosshair placement, flick and fire rate for every kill
    duels = []
    if len(deaths) and "attacker" in deaths:
        win = int(DUEL_WINDOW_S * tr); tol = int(VIS_GAP_S * tr)
        kt = [(int(t), a, v) for t, a, v in zip(deaths["tick"], deaths["attacker"], deaths["victim"]) if a and v and a != v]
        wt = sorted({t for k, _, _ in kt for t in range(max(0, k - win), k + 1)})
        vis = safe_fields(p, ["X", "Y", "Z", "yaw", "pitch", "approximate_spotted_by"], wt) if wt else pd.DataFrame()
        seen = defaultdict(dict); st = defaultdict(dict)
        if len(vis):
            for t, s_, sb, x, y, z, yw, pt in zip(vis["tick"], vis["steamid"], vis["approximate_spotted_by"], vis["X"], vis["Y"], vis["Z"], vis["yaw"], vis["pitch"]):
                s_ = sid(s_); seen[s_][int(t)] = {sid(q) for q in (sb if sb is not None else [])}; st[s_][int(t)] = (x, y, z, yw, pt)
        shots_by = defaultdict(list)
        if len(fires):
            for t, s_ in zip(fires["tick"], fires["steamid"]): shots_by[s_].append(int(t))
            for s_ in shots_by: shots_by[s_].sort()
        def streak_start(who, target_map, k):
            """Start of the visibility stretch ending at the kill; flicker gaps up to VIS_GAP_S do not break it."""
            t0, gap_, t = None, 0, k
            while t >= k - win:
                if who in target_map.get(t, ()):
                    t0, gap_ = t, 0
                else:
                    gap_ += 1
                    if gap_ > tol: break
                t -= 1
            return t0
        def err(a_, v_, t):
            A, V = st[a_].get(t), st[v_].get(t)
            if A is None or V is None: return np.nan
            return float(view_error(np.array([A[0]]), np.array([A[1]]), np.array([A[2] + EYE]), np.array([A[3]]), np.array([A[4]]),
                                    np.array([V[0]]), np.array([V[1]]), np.array([V[2] + EYE]))[0])
        for k, a, v in kt:
            t0 = streak_start(a, seen.get(v, {}), k)
            u0 = streak_start(v, seen.get(a, {}), k)
            lo = t0 if t0 is not None else k - win
            a_shots = [x for x in shots_by.get(a, []) if lo <= x <= k]
            first = a_shots[0] if a_shots else None
            e_spot = err(a, v, t0) if t0 is not None else np.nan
            e_shot = err(a, v, first) if first is not None else np.nan
            flick = np.nan
            if first is not None:
                for t in range(first, max(0, first - win) - 1, -1):
                    e_ = err(a, v, t)
                    if not np.isnan(e_) and e_ > FLICK_DEG: flick = (first - t) / tr; break
            n = len(a_shots)
            # victim's shots aimed at the killer (crosshair within 10 deg of the killer)
            v_shots = [x for x in shots_by.get(v, []) if k - win <= x <= k and err(v, a, x) <= FLICK_DEG]
            victim_shot_first = int(bool(v_shots) and (first is None or v_shots[0] < first))
            retal = (first - v_shots[0]) / tr if (v_shots and first is not None and v_shots[0] < first) else None
            duels.append({"tick": k, "killer": a, "victim": v,
                          "visible_from_tick": t0, "visible_for_s": (k - t0) / tr if t0 is not None else None,
                          "first_shot_tick": first,
                          "reaction_spotted_s": (first - t0) / tr if (first is not None and t0 is not None and first >= t0) else None,
                          "crosshair_error_at_spot_deg": e_spot, "crosshair_error_at_first_shot_deg": e_shot,
                          "flick_time_s": flick, "target_acquisition_s": flick,
                          "victim_shot_first": victim_shot_first, "retaliation_s": retal,
                          "time_to_kill_s": (k - first) / tr if first is not None else None,
                          "shots_in_duel": n,
                          "fire_rate_per_s": (n - 1) / ((a_shots[-1] - first) / tr) if n >= 2 and a_shots[-1] > first else None,
                          "victim_saw_killer_first": (int(u0 < t0) if (u0 is not None and t0 is not None) else None),
                          "visibility_capped": int(t0 is not None and t0 <= k - win + tol)})
    if duels:
        add_round(pd.DataFrame(duels), rounds, tr).to_parquet(os.path.join(out_dir, "duels.parquet"), index=False, compression="zstd")
    players = sorted(pos.drop_duplicates("steamid")[["steamid", "name", "side"]].itertuples(index=False)) if "name" in pos else []
    info = {"map_uid": row["map_uid"], "map": row["map_name"], "event": row["event"], "teams": [row["team1"], row["team2"]],
            "date": str(row["match_date"]), "tick_rate": tr, "hz": hz, "rounds": len(rounds),
            "players": [{"steamid": s, "name": n} for s, n, _ in players], "position_rows": len(pos),
            "shots": len(fires), "kills": len(deaths), "duels": len(duels), "version": VERSION}
    json.dump(info, open(os.path.join(out_dir, "info.json"), "w"), indent=1)
    return info

# ---------------------------------------------------------------- download
def download(row, tmp, max_attempts=40):
    """Resumable download: when the connection drops, continue from the bytes already saved (HTTP Range)."""
    import requests
    path = os.path.join(tmp, f"{row['map_uid']}.dem"); part = path + ".part"; total = int(row["demo_bytes"])
    if os.path.exists(path) and os.path.getsize(path) == total: return path
    url = f"https://huggingface.co/datasets/{REPO}/resolve/main/{row['file_name']}"
    print(f"  downloading {row['map_uid']} ({total / 2**20:.0f} MB) ...", flush=True)
    t0, last, fails = time.time(), 0, 0
    while fails < max_attempts:
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if have >= total: break
        try:
            hdr = {"Range": f"bytes={have}-"} if have else {}
            with requests.get(url, stream=True, timeout=(30, 60), headers=hdr) as r:
                if r.status_code == 416: break
                r.raise_for_status()
                if have and r.status_code != 206:      # server ignored the range: start again
                    have = 0; open(part, "wb").close()
                with open(part, "ab" if have else "wb") as fh:
                    for chunk in r.iter_content(1 * 2**20):
                        fh.write(chunk); have += len(chunk)
                        if time.time() - last > 10:
                            last = time.time()
                            print(f"    {row['map_uid']}: {have / 2**20:.0f}/{total / 2**20:.0f} MB "
                                  f"({have / 2**20 / max(last - t0, 1e-6):.1f} MB/s)", flush=True)
        except Exception as e:
            fails += 1
            print(f"    connection dropped at {have / 2**20:.0f} MB ({type(e).__name__}), resuming ({fails}/{max_attempts})", flush=True)
            time.sleep(min(5 * fails, 60))
    if os.path.exists(part) and os.path.getsize(part) == total:
        os.replace(part, path); return path
    print(f"  {row['map_uid']}: gave up after {max_attempts} drops (kept {os.path.getsize(part) / 2**20 if os.path.exists(part) else 0:.0f} MB, will resume next run)", flush=True)
    return None

def order_for_coverage(meta):
    """Pass 1 takes every map that has a player not seen yet, pass 2 a player seen once, and so on (newest first),
    so the first maps downloaded cover all 1,620 players, then give each player more maps."""
    rows = sorted(meta.to_dict("records"), key=lambda r: str(r["match_date"]), reverse=True)
    roster = [[int(p["steamid"]) for t in r["teams"] for p in t["players"]] for r in rows]
    seen, out, used = defaultdict(int), [], set()
    for level in range(1, 6):
        for i, r in enumerate(rows):
            if i not in used and any(seen[s] < level for s in roster[i]):
                used.add(i); out.append(r)
                for s in roster[i]: seen[s] += 1
    out += [r for i, r in enumerate(rows) if i not in used]
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="D:/valoskill_cs2/positions"); ap.add_argument("--hz", type=float, default=4)
    ap.add_argument("--limit", type=int, default=0); ap.add_argument("--keep-demos", action="store_true")
    ap.add_argument("--test"); ap.add_argument("--meta", default=META)
    ap.add_argument("--maps-file", help="JSON list of map ids (e.g. target_maps.json): process only these, in this order")
    a = ap.parse_args()
    maps_dir = os.path.join(a.out, "maps"); tmp = os.path.join(a.out, "_tmp_demos")
    os.makedirs(maps_dir, exist_ok=True); os.makedirs(tmp, exist_ok=True)
    meta = pd.concat(pd.read_parquet(f, columns=["file_name", "match_id", "map_index", "map_name", "event", "team1", "team2",
                                                 "match_date", "demo_bytes", "match", "rounds", "teams"])
                     for f in glob.glob(os.path.join(a.meta, "*.parquet")))
    meta["map_uid"] = meta["match_id"].astype(str) + "-" + meta["map_index"].astype(str)
    if a.test:
        row = meta.iloc[0].to_dict(); base = os.path.basename(a.test)
        hit = meta[meta["map_uid"] == base[:-4]]
        if hit.empty: hit = meta[meta["file_name"].str.endswith(base.split("__")[-1])]
        if len(hit): row = hit.iloc[0].to_dict()
        d = os.path.join(maps_dir, "_test_" + row["map_uid"]); os.makedirs(d, exist_ok=True)
        print(json.dumps(parse_map(a.test, row, d, a.hz), indent=1)[:2000]); return
    done = {os.path.basename(os.path.dirname(f)) for f in glob.glob(os.path.join(maps_dir, "*", "info.json"))
            if json.load(open(f)).get("version", 1) >= VERSION}
    if a.maps_file:
        want = json.load(open(a.maps_file)); by = {r["map_uid"]: r for r in meta.to_dict("records")}
        todo = [by[u] for u in want if u in by and u not in done]
    else:
        todo = [r for r in order_for_coverage(meta) if r["map_uid"] not in done]
    if a.limit: todo = todo[:a.limit]
    free = shutil.disk_usage(a.out).free / 2**30
    print(f"{len(done)} maps done, {len(todo)} to do ({sum(r['demo_bytes'] for r in todo) / 2**30:.0f} GB to download), "
          f"{free:.0f} GB free on {a.out}", flush=True)
    if free < 5: print("Less than 5 GB free - stopping."); return
    q = queue.Queue(maxsize=2)                      # download the next demo while the current one is parsed
    def producer():
        for r in todo:
            q.put((r, download(r, tmp)))
        q.put(None)
    threading.Thread(target=producer, daemon=True).start()
    t0, n = time.time(), 0
    log = open(os.path.join(a.out, "positions_log.csv"), "a", encoding="utf-8")
    while True:
        item = q.get()
        if item is None: break
        r, dem = item; n += 1
        if dem is None:
            print(f"[{n}/{len(todo)}] {r['map_uid']}: download failed, will retry next run", flush=True); continue
        d = os.path.join(maps_dir, r["map_uid"]); os.makedirs(d, exist_ok=True)
        try:
            s = time.time(); info = parse_map(dem, r, d, a.hz)
            print(f"[{n}/{len(todo)}] {r['map_uid']} {r['map_name']} {r['team1']} vs {r['team2']}: {info['rounds']} rounds, "
                  f"{info['position_rows']:,} positions, {info['shots']:,} shots, {info['duels']} duels ({time.time() - s:.0f}s)", flush=True)
            log.write(f"{r['map_uid']},ok,{info['position_rows']},{info['shots']},{info['duels']}\n"); log.flush()
        except Exception as e:
            print(f"[{n}/{len(todo)}] {r['map_uid']}: parse error {e}", flush=True); traceback.print_exc()
            log.write(f"{r['map_uid']},error,{type(e).__name__}\n"); log.flush()
        finally:
            if not a.keep_demos and os.path.exists(dem): os.remove(dem)
        el = time.time() - t0; print(f"    elapsed {el / 3600:.1f} h, about {el / n * (len(todo) - n) / 3600:.1f} h left", flush=True)

if __name__ == "__main__":
    main()
