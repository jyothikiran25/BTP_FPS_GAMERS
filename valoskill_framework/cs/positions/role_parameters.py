"""
role_parameters.py - role-specific and general performance parameters for every CS2 player in the positional data
set, with a round win-probability model (Round Impact = Win Probability Added, Xenopoulos et al. 2020) and an
economic-efficiency model (impact vs. expected impact for the money spent).

Stage 1 (per map, cached, resumable): python role_parameters.py --out <dir> --stage extract --budget 140
Stage 2 (models + tables):           python role_parameters.py --out <dir> --stage model
Outputs in <dir>/role_parameters/ (see PARAMETERS.md written there).
"""
import argparse, glob, json, os, time
from collections import defaultdict
import numpy as np, pandas as pd

V = "p2"
SITE_R, ISO_R, LONG_R, LATE_S, FLASH_SUPPORT_S, FLASH_SUPPORT_R, ROT_SPEED = 700.0, 1000.0, 1500.0, 70.0, 3.0, 1000.0, 150.0
UTIL = {"hegrenade", "inferno", "molotov", "incgrenade"}

def rdp(d, n):
    f = os.path.join(d, n + ".parquet")
    return pd.read_parquet(f) if os.path.exists(f) else pd.DataFrame()

def extract_map(d, uid, ro):
    pos, hurts, deaths, kc = rdp(d, "positions"), rdp(d, "hurts"), rdp(d, "deaths"), rdp(d, "kill_context")
    shots, gr, bl, bomb = rdp(d, "shots"), rdp(d, "grenades"), rdp(d, "blinds"), rdp(d, "bomb")
    info = json.load(open(os.path.join(d, "info.json")))
    if pos.empty or ro is None or ro.empty: return None
    pos = pos[pos.side.isin(["T", "CT"])].sort_values(["tick", "steamid"]).reset_index(drop=True)
    tr = float(info.get("tick_rate") or 64); mapname = info.get("map")
    side_of = {(r, s): sd for r, s, sd in pos.drop_duplicates(["round", "steamid"])[["round", "steamid", "side"]].itertuples(index=False)}
    roundsets = pos.groupby("round").steamid.apply(set).to_dict()
    # round info from round objectives
    ro = ro.assign(sd=ro.side.map({"attack": "T", "defense": "CT"}))
    rinfo = {}
    for r, g in ro.groupby("round"):
        w = g[g.won == 1].sd
        tl = g[g.sd == "T"]; cl = g[g.sd == "CT"]
        rinfo[r] = dict(ct_won=int(len(w) and w.iat[0] == "CT"),
                        t_equip=float(tl.loadout_value.sum()) if len(tl) else np.nan, ct_equip=float(cl.loadout_value.sum()) if len(cl) else np.nan,
                        t_buy=tl.own_buy.iat[0] if len(tl) else None, ct_buy=cl.own_buy.iat[0] if len(cl) else None,
                        t_team=tl.team.iat[0] if len(tl) else None, ct_team=cl.team.iat[0] if len(cl) else None)
    pl = pos.last_place_name.astype(str)
    cen = {c: (pos.X[pl == f"Bombsite{c}"].median(), pos.Y[pl == f"Bombsite{c}"].median()) for c in "AB" if (pl == f"Bombsite{c}").sum() > 20}
    def site_of(x, y):
        best, bd = None, np.inf
        for c, (cx, cy) in cen.items():
            dd = np.hypot(x - cx, y - cy)
            if dd < bd: best, bd = c, dd
        return best, bd
    al = pos[pos.is_alive.astype(bool)].copy()
    if cen:
        dd = pd.DataFrame({c: np.hypot(al.X - cx, al.Y - cy) for c, (cx, cy) in cen.items()})
        al["site"] = dd.idxmin(axis=1); al["site_dist"] = dd.min(axis=1)
    else:
        al["site"] = None; al["site_dist"] = np.inf
    al["on_site"] = al.site_dist <= SITE_R
    # nearest teammate distance (alive)
    al = al.sort_values("tick")
    md = np.full(len(al), np.nan); xs, ys, sds, ts = al.X.to_numpy(float), al.Y.to_numpy(float), al.side.to_numpy(), al.tick.to_numpy()
    cuts = np.flatnonzero(np.diff(ts)) + 1
    for lo, hi in zip(np.r_[0, cuts], np.r_[cuts, len(ts)]):
        x, y, s = xs[lo:hi], ys[lo:hi], sds[lo:hi]
        dm = np.hypot(x[:, None] - x[None, :], y[:, None] - y[None, :]); np.fill_diagonal(dm, np.inf)
        m = np.where(s[:, None] == s[None, :], dm, np.inf).min(1); md[lo:hi] = np.where(np.isfinite(m), m, np.nan)
    al["mate_dist"] = md
    step = float(np.median(np.diff(np.unique(pos.tick)))) / tr if pos.tick.nunique() > 1 else 0.25
    awp_rounds = set(map(tuple, al[al.active_weapon_name.astype(str).str.upper().str.contains("AWP")][["round", "steamid"]].drop_duplicates().to_numpy()))

    A = defaultdict(lambda: defaultdict(float))     # (steamid, side) -> metric sums
    def add(s, sd, k, v=1.0):
        if s is not None and sd is not None: A[(s, sd)][k] += v
    for (r, s), sd in side_of.items(): add(s, sd, "rounds")
    for (r, s) in awp_rounds: add(s, side_of.get((r, s)), "awp_rounds")
    # ---- engagements (damage between enemies)
    if len(hurts):
        # cap each hit at the victim's remaining HP (no overkill), like ADR on HLTV
        hurts = hurts.sort_values("tick").copy()
        prev = hurts.groupby(["round", "victim"]).health.shift().fillna(100)
        hurts["dmg_health"] = (prev - hurts.health).clip(lower=0)
        h = hurts[(hurts.attacker.notna()) & (hurts.attacker != hurts.victim)].copy()
        h["asd"] = [side_of.get((r, a)) for r, a in zip(h["round"], h.attacker)]; h["vsd"] = [side_of.get((r, v)) for r, v in zip(h["round"], h.victim)]
        h = h[h.asd.notna() & h.vsd.notna() & (h.asd != h.vsd)].sort_values("tick")
        h["util"] = h.weapon_name.isin(UTIL)
        for (a, sd), g in h.groupby(["attacker", "asd"]):
            add(a, sd, "damage", g.dmg_health.sum()); add(a, sd, "util_damage", g[g.util].dmg_health.sum())
            add(a, sd, "awp_damage", g[g.weapon_name == "awp"].dmg_health.sum())
        for r, g in h.groupby("round"):
            f = g.iloc[0]
            for s, sd in [(f.attacker, f.asd), (f.victim, f.vsd)]: add(s, sd, "first_engagement")
            ft = g[g.asd == "T"].head(1)
            if len(ft): add(ft.attacker.iat[0], "T", "entry_attempt")
            seen = set()
            for a, v, asd, vsd, t in zip(g.attacker, g.victim, g.asd, g.vsd, g.t_s):
                for s, sd in [(a, asd), (v, vsd)]:
                    if s not in seen: seen.add(s); add(s, sd, "first_engage_time_sum", t); add(s, sd, "first_engage_n")
            if r in rinfo and bomb is not None and len(bomb):
                pr = bomb[(bomb["round"] == r) & (bomb.event == "bomb_planted")]
                if len(pr):
                    pt = int(pr.tick.iat[0])
                    for s in set(g[g.tick > pt].attacker) | set(g[g.tick > pt].victim):
                        if side_of.get((r, s)) == "CT": add(s, "CT", "retake_involved")
    else:
        h = pd.DataFrame(columns=["round", "tick", "attacker", "victim", "util", "weapon_name", "dmg_health"])
    # ---- bombsite entry (first T alive within SITE_R of a site) and anchor site per round
    if cen:
        tsite = al[(al.side == "T") & al.on_site].sort_values("tick").drop_duplicates("round")
        for r, s in zip(tsite["round"], tsite.steamid): add(s, "T", "bombsite_entry")
        ct = al[(al.side == "CT")]
        anc = ct[(ct.t_s >= 15) & (ct.t_s <= 35) & ct.on_site].groupby(["round", "steamid"]).site.agg(lambda x: x.mode().iat[0])
        early = ct[ct.t_s <= 40].groupby(["round", "steamid"]).on_site.mean()
        anchor_site = anc.to_dict()
        for (r, s), v in early.items(): add(s, "CT", "occupancy_sum", v); add(s, "CT", "occupancy_n")
    else:
        anchor_site = {}
    plants = {}
    if len(bomb):
        for r, g in bomb.groupby("round"):
            p = g[g.event == "bomb_planted"]
            if len(p):
                st, _ = site_of(float(p.user_X.iat[0]), float(p.user_Y.iat[0])) if cen else (None, None)
                plants[r] = dict(tick=int(p.tick.iat[0]), t_s=float(p.t_s.iat[0]), site=st, planter=p.steamid.iat[0])
    for (r, s), st in anchor_site.items():
        add(s, "CT", "anchor_rounds")
        pr = plants.get(r)
        add(s, "CT", "site_held", int(not (pr and pr["site"] == st)))
        # site hold time: alive seconds on own site before plant (or round end)
        g = al[(al["round"] == r) & (al.steamid == s) & (al.site == st) & al.on_site]
        if pr: g = g[g.tick < pr["tick"]]
        add(s, "CT", "site_hold_s", len(g) * step)
        if pr and pr["site"] == st: add(s, "CT", "push_delay_rounds"); add(s, "CT", "push_plant_t_sum", pr["t_s"])
    for r, pr in plants.items():
        for s in roundsets.get(r, ()):
            if side_of.get((r, s)) == "CT": add(s, "CT", "ct_plant_rounds")
        if pr["planter"]: add(pr["planter"], "T", "plants")
    # ---- lurker / movement
    al["late"] = al.t_s >= LATE_S
    pn = al.last_place_name.astype(str)
    al["contested"] = ~(pn.str.contains("Spawn") | al.on_site)
    for (s, sd), g in al.groupby(["steamid", "side"]):
        add(s, sd, "alive_s", len(g) * step); add(s, sd, "mate_dist_sum", g.mate_dist.sum(skipna=True)); add(s, sd, "mate_dist_n", g.mate_dist.notna().sum())
        add(s, sd, "away_s", (g.mate_dist > ISO_R).sum() * step); add(s, sd, "contested_s", g.contested.sum() * step)
        lr = g[g.late]["round"].nunique(); add(s, sd, "alive_late_rounds", lr)
    for r, g in al.groupby("round"):
        if g.t_s.max() >= LATE_S:
            for s in roundsets.get(r, ()): add(s, side_of.get((r, s)), "rounds_reaching_late")
    # ---- kills (deaths table + kill context)
    if len(deaths):
        dth = deaths[deaths.victim.notna()].sort_values("tick").copy()
        dth["vsd"] = [side_of.get((r, v)) for r, v in zip(dth["round"], dth.victim)]; dth["asd"] = [side_of.get((r, a)) for r, a in zip(dth["round"], dth.attacker)]
        enemy = dth[dth.attacker.notna() & (dth.attacker != dth.victim) & (dth.asd != dth.vsd) & dth.asd.notna()].copy()
        enemy["weapon_name"] = enemy.weapon.astype(str).str.replace("weapon_", "").str.lower()
        first = enemy.drop_duplicates("round")
        for a, asd, v, vsd, w, r, t in zip(first.attacker, first.asd, first.victim, first.vsd, first.weapon_name, first["round"], first.tick):
            add(a, asd, "opening_kills"); add(v, vsd, "opening_deaths")
            if w == "awp": add(a, asd, "awp_opening_kills"); add(a, asd, "awp_opening_won")
            if (r, v) in awp_rounds: add(v, vsd, "awp_opening_lost")
        for (a, sd), g in enemy.groupby(["attacker", "asd"]):
            add(a, sd, "kills", len(g)); add(a, sd, "hs_kills", g.headshot.astype(bool).sum()); add(a, sd, "awp_kills", (g.weapon_name == "awp").sum())
            add(a, sd, "late_kills", (g.t_s >= LATE_S).sum())
        for (v, sd), g in dth[dth.vsd.notna()].groupby(["victim", "vsd"]): add(v, sd, "deaths", len(g))
        fa = enemy[enemy.assistedflash.astype(bool) & enemy.assister.notna()]
        for r, s in zip(fa["round"], fa.assister): add(s, side_of.get((r, s)), "flash_assists")
        # utility-damage assists: victim damaged earlier in the round by this player's grenade, killed by a teammate
        if len(h):
            uh = h[h.util]
            for r, v, a, t, asd in zip(enemy["round"], enemy.victim, enemy.attacker, enemy.tick, enemy.asd):
                u = uh[(uh["round"] == r) & (uh.victim == v) & (uh.tick <= t) & (uh.attacker != a)]
                for s in set(u.attacker): add(s, asd, "util_damage_assists")
        # multi-kill rounds
        mk = enemy.groupby(["round", "attacker", "asd"]).size()
        for (r, a, sd), n in mk.items():
            if n >= 2: add(a, sd, "multikill_rounds")
            if n >= 3: add(a, sd, "kills3_rounds")
    else:
        enemy = pd.DataFrame()
    if len(kc):
        k = kc.copy(); k["sd"] = [side_of.get((r, s)) for r, s in zip(k["round"], k.killer)]; k["vsd"] = [side_of.get((r, s)) for r, s in zip(k["round"], k.victim)]
        k = k[k.sd.notna() & k.vsd.notna() & (k.sd != k.vsd)]
        for (a, sd), g in k.groupby(["killer", "sd"]):
            add(a, sd, "long_kills", (g.distance >= LONG_R).sum()); add(a, sd, "flank_kills", (g.victim_blindsided == 1).sum())
            add(a, sd, "solo_kills", (g.killer_mates_within_1000 == 0).sum())
            add(a, sd, "isolated_victim_kills", (g.victim_mates_within_1000 == 0).sum())
            notsite = np.ones(len(g), bool)
            if cen:
                for c, (cx, cy) in cen.items(): notsite &= np.hypot(g.victim_x - cx, g.victim_y - cy) > SITE_R
            add(a, sd, "rotation_kills", ((g.victim_speed > ROT_SPEED) & notsite).sum())
        for (v, sd), g in k.groupby(["victim", "vsd"]): add(v, sd, "solo_deaths", (g.victim_mates_within_1000 == 0).sum())
    # ---- shots (AWP accuracy, general accuracy)
    if len(shots) and "hit" in shots:
        shots["sd"] = [side_of.get((r, s)) for r, s in zip(shots["round"], shots.steamid)]
        for (s, sd), g in shots.groupby(["steamid", "sd"]):
            add(s, sd, "shots", len(g)); add(s, sd, "hits", g.hit.sum())
            aw = g[g.weapon_name == "awp"]; add(s, sd, "awp_shots", len(aw)); add(s, sd, "awp_hits", aw.hit.sum())
    # ---- grenades, flash support, blinds
    if len(gr):
        gr = gr[gr.thrower.notna()].copy(); gr["sd"] = [side_of.get((r, s)) for r, s in zip(gr["round"], gr.thrower)]
        for (s, sd), g in gr.groupby(["thrower", "sd"]):
            for kind, c in [("Flash", "flashes"), ("Smoke", "smokes"), ("Molotov", "molotovs"), ("HE", "hes")]: add(s, sd, c, (g.grenade == kind).sum())
            add(s, sd, "grenades", len(g))
        if len(kc):
            fl = gr[gr.grenade == "Flash"]
            for r, s, sd, t, x, y in zip(fl["round"], fl.thrower, fl.sd, fl.tick, fl.x, fl.y):
                kk = kc[(kc["round"] == r) & (kc.tick > t) & (kc.tick <= t + FLASH_SUPPORT_S * tr) & (kc.killer != s)]
                kk = kk[[side_of.get((r, q)) == sd for q in kk.killer]]
                if len(kk) and (np.hypot(kk.victim_x - x, kk.victim_y - y) <= FLASH_SUPPORT_R).any(): add(s, sd, "flash_support")
    if len(bl) and "thrower" in bl:
        bl["tsd"] = [side_of.get((r, s)) for r, s in zip(bl["round"], bl.thrower)]; bl["vsd"] = [side_of.get((r, s)) for r, s in zip(bl["round"], bl.victim)]
        for (s, sd), g in bl[bl.tsd.notna()].groupby(["thrower", "tsd"]):
            add(s, sd, "blind_map", 1); add(s, sd, "enemy_flash_s", g[g.vsd != sd].blind_duration.sum()); add(s, sd, "team_flash_s", g[(g.vsd == sd) & (g.victim != s)].blind_duration.sum())
    # ---- round objectives (trades, clutch, survival, economy)
    for (s, sd), g in ro.groupby(["puuid", "sd"]):
        for c in ["assists", "trades", "death_traded", "survived", "clutch_round", "clutch_won", "weapon_saved", "kast", "won"]:
            if c in g: add(s, sd, c, g[c].sum())
        add(s, sd, "spent", g.spent.sum()); add(s, sd, "value_saved", (g.loadout_value * g.weapon_saved).sum())
        add(s, sd, "awp_survived", sum(sv for r, sv in zip(g["round"], g.survived) if (r, s) in awp_rounds))
        add(s, sd, "ro_rounds", len(g))
    P = pd.DataFrame([{"steamid": s, "side": sd, **dict(v)} for (s, sd), v in A.items()])
    P.insert(0, "map_uid", uid); P["map"] = mapname
    team_of = ro.groupby("puuid").team.agg(lambda x: x.mode().iat[0]).to_dict()
    P["team"] = P.steamid.map(team_of); P["name"] = P.steamid.map(pos.groupby("steamid").name.last())
    # ---- game-state events for the win-probability model
    pos_t = np.unique(pos.tick.to_numpy()); groups = {t: g for t, g in pos.groupby("tick")}
    ev = []
    dl = deaths.sort_values("tick") if len(deaths) else pd.DataFrame(columns=["round", "tick", "victim", "attacker", "assister", "assistedflash"])
    for r, members in roundsets.items():
        ri = rinfo.get(r)
        if ri is None: continue
        rp = pos[pos["round"] == r]
        if rp.empty: continue
        t0 = int(rp.tick.min()); dead = set()
        pr = plants.get(r)
        rd = dl[dl["round"] == r]
        evs = [("start", t0, None, None, None, False)]
        evs += [("kill", int(t), a, v, (asr if bool(af) or asr else None), bool(af)) for t, a, v, asr, af in zip(rd.tick, rd.attacker, rd.victim, rd.assister, rd.assistedflash)]
        if pr: evs.append(("plant", pr["tick"], pr["planter"], None, None, False))
        bd = bomb[(bomb["round"] == r) & (bomb.event == "bomb_defused")] if len(bomb) else pd.DataFrame()
        if len(bd): evs.append(("defuse", int(bd.tick.iat[0]), bd.steamid.iat[0], None, None, False))
        evs.sort(key=lambda e: (e[1], 0 if e[0] == "plant" else 1))
        planted_tick = None
        for kind, t, actor, victim, assister, af in evs:
            i = np.searchsorted(pos_t, t, side="right") - 1
            g = groups.get(pos_t[max(i, 0)])
            alive = {sd: [s for s in members if side_of.get((r, s)) == sd and s not in dead] for sd in ("T", "CT")}
            hp = {sd: 0.0 for sd in ("T", "CT")}; eq = {sd: 0.0 for sd in ("T", "CT")}
            if g is not None:
                for s, hpp, eqq in zip(g.steamid, g.health, g.current_equip_value):
                    sd = side_of.get((r, s))
                    if sd and s not in dead: hp[sd] += float(hpp or 0); eq[sd] += float(eqq or 0)
            st = dict(map_uid=uid, map=mapname, round=r, kind=kind, tick=t, t_s=(t - t0) / tr, t_alive=len(alive["T"]), ct_alive=len(alive["CT"]),
                      t_hp=hp["T"], ct_hp=hp["CT"], t_equip=eq["T"], ct_equip=eq["CT"], planted=int(planted_tick is not None and kind != "plant"),
                      t_since_plant=(t - planted_tick) / tr if planted_tick is not None else -1, start_t_equip=ri["t_equip"], start_ct_equip=ri["ct_equip"],
                      y_ct=ri["ct_won"], actor=actor, victim=victim, assister=assister, flash_assist=int(af),
                      actor_side=side_of.get((r, actor)), victim_side=side_of.get((r, victim)), victim_hp=np.nan,
                      t_team=ri["t_team"], ct_team=ri["ct_team"], t_buy=ri["t_buy"], ct_buy=ri["ct_buy"])
            if kind == "kill" and victim is not None and g is not None:
                vv = g[g.steamid == victim]; st["victim_hp"] = float(vv.health.iat[0]) if len(vv) else 0.0
            ev.append(st)
            if kind == "kill" and victim is not None: dead.add(victim)
            if kind == "plant": planted_tick = t
    E = pd.DataFrame(ev)
    # team-level (IGL) per team x side on this map
    T = []
    for (team, sd), g in ro.groupby(["team", "sd"]):
        rr = g.drop_duplicates("round")
        tm = P[(P.team == team) & (P.side == sd)]
        T.append(dict(map_uid=uid, map=mapname, team=team, side=sd, rounds=len(rr), wins=rr.won.sum(),
                      eco_rounds=(rr.own_buy == "eco").sum(), eco_wins=rr[rr.own_buy == "eco"].won.sum(),
                      force_rounds=(rr.own_buy == "force").sum(), force_wins=rr[rr.own_buy == "force"].won.sum(),
                      full_rounds=(rr.own_buy == "full").sum(), full_wins=rr[rr.own_buy == "full"].won.sum(),
                      team_spent=g.spent.sum(), team_deaths=g.deaths.sum(), team_deaths_traded=g.death_traded.sum(),
                      team_util_damage=tm.get("util_damage", pd.Series(dtype=float)).sum(), team_flash_assists=tm.get("flash_assists", pd.Series(dtype=float)).sum(),
                      team_grenades=tm.get("grenades", pd.Series(dtype=float)).sum(),
                      plant_rounds=sum(1 for r in rr["round"] if r in plants) if sd == "T" else np.nan,
                      plant_wins=sum(w for r, w in zip(rr["round"], rr.won) if r in plants) if sd == "T" else np.nan,
                      lost_opening_rounds=0, lost_opening_wins=0))
        if len(enemy):
            for r, w in zip(rr["round"], rr.won):
                fr = enemy[enemy["round"] == r].head(1)
                if len(fr) and fr.vsd.iat[0] == sd: T[-1]["lost_opening_rounds"] += 1; T[-1]["lost_opening_wins"] += w
    return P, E, pd.DataFrame(T)

def stage_extract(a):
    RO = {k: g for k, g in pd.read_csv(os.path.join(a.out, "all_players_round_objectives.csv"), dtype={"puuid": str, "match_id": str}, low_memory=False).groupby("match_id")}
    maps = sorted(d for d in glob.glob(os.path.join(a.out, "maps", "*")) if os.path.exists(os.path.join(d, "positions.parquet")))
    t0, n = time.time(), 0
    for d in maps:
        uid = os.path.basename(d); cd = os.path.join(d, f"_params_{V}")
        if os.path.exists(os.path.join(cd, "done.txt")): continue
        if a.budget and time.time() - t0 > a.budget:
            print(f"time budget reached: {n} maps this run, {sum(not os.path.exists(os.path.join(x, f'_params_{V}', 'done.txt')) for x in maps)} left"); return
        res = extract_map(d, uid, RO.get(uid))
        os.makedirs(cd, exist_ok=True)
        if res is not None:
            for name, df in zip(("player", "events", "team"), res):
                for c in df.columns:
                    if df[c].dtype == object: df[c] = df[c].astype(str).where(df[c].notna(), None)
                df.to_parquet(os.path.join(cd, name + ".parquet"), index=False)
        open(os.path.join(cd, "done.txt"), "w").write(V); n += 1
    print(f"extract complete ({n} maps this run)")

# ================================================================ stage 2: models and parameter tables
FEATS = ["t_s", "t_alive", "ct_alive", "t_hp", "ct_hp", "t_equip", "ct_equip", "planted", "t_since_plant", "map_code"]

def ece(y, p, bins=10):
    b = np.minimum((p * bins).astype(int), bins - 1); e = 0.0
    for k in range(bins):
        m = b == k
        if m.any(): e += m.mean() * abs(y[m].mean() - p[m].mean())
    return e

def post_state(E):
    """State right after each event (kill: victim removed; plant: bomb planted). Terminal states get fixed P."""
    S = E.copy()
    k = S.kind == "kill"; vt = k & (S.victim_side == "T"); vc = k & (S.victim_side == "CT")
    S.loc[vt, "t_hp"] = (S.t_hp - S.victim_hp.fillna(0)).clip(lower=0); S.loc[vc, "ct_hp"] = (S.ct_hp - S.victim_hp.fillna(0)).clip(lower=0)
    S.loc[vt, "t_equip"] = S.t_equip * (S.t_alive - 1) / S.t_alive.clip(lower=1); S.loc[vc, "ct_equip"] = S.ct_equip * (S.ct_alive - 1) / S.ct_alive.clip(lower=1)
    S.loc[vt, "t_alive"] = S.t_alive - 1; S.loc[vc, "ct_alive"] = S.ct_alive - 1
    p = S.kind == "plant"; S.loc[p, "planted"] = 1; S.loc[p, "t_since_plant"] = 0
    return S

def stage_model(a):
    from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import GroupKFold
    from sklearn.metrics import roc_auc_score, log_loss, brier_score_loss
    od = os.path.join(a.out, "role_parameters"); os.makedirs(od, exist_ok=True)
    rd = lambda n: pd.concat([pd.read_parquet(f) for f in glob.glob(os.path.join(a.out, "maps", "*", f"_params_{V}", n + ".parquet"))], ignore_index=True)
    P, E, T = rd("player"), rd("events"), rd("team")
    for c in ["t_s", "t_alive", "ct_alive", "t_hp", "ct_hp", "t_equip", "ct_equip", "planted", "t_since_plant", "victim_hp", "y_ct", "round", "tick", "flash_assist"]:
        E[c] = pd.to_numeric(E[c], errors="coerce")
    E["map_code"] = E["map"].astype("category").cat.codes
    E = E.sort_values(["map_uid", "round", "tick"]).reset_index(drop=True)
    S = post_state(E); S["map_code"] = E.map_code
    y = E.y_ct.to_numpy(); groups = E.map_uid.to_numpy()
    p_pre = np.zeros(len(E)); p_post = np.zeros(len(E)); p_lr = np.zeros(len(E))
    for tr_i, te_i in GroupKFold(5).split(E, y, groups):
        m = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_depth=None, max_leaf_nodes=31, random_state=0,
                                           categorical_features=[FEATS.index("map_code")])
        m.fit(E.loc[tr_i, FEATS], y[tr_i])
        p_pre[te_i] = m.predict_proba(E.loc[te_i, FEATS])[:, 1]; p_post[te_i] = m.predict_proba(S.loc[te_i, FEATS])[:, 1]
        lr = LogisticRegression(max_iter=2000).fit(E.loc[tr_i, ["t_alive", "ct_alive", "t_equip", "ct_equip", "planted"]], y[tr_i])
        p_lr[te_i] = lr.predict_proba(E.loc[te_i, ["t_alive", "ct_alive", "t_equip", "ct_equip", "planted"]])[:, 1]
    # terminal states
    post_plant_wipe = E[(E.kind == "kill") & (S.t_alive == 0) & (E.planted == 1)].y_ct.mean()
    p_post = np.where(S.ct_alive <= 0, 0.0, p_post)
    p_post = np.where((S.t_alive <= 0) & (S.planted == 0), 1.0, p_post)
    p_post = np.where((S.t_alive <= 0) & (S.planted == 1), post_plant_wipe if not np.isnan(post_plant_wipe) else 0.9, p_post)
    p_post = np.where(E.kind == "defuse", 1.0, p_post)
    E["p_ct_before"] = p_pre; E["p_ct_after"] = p_post
    rep = []
    for name, p in [("gradient boosting (HistGB)", p_pre), ("logistic regression baseline", p_lr)]:
        rep.append(dict(model=name, states=len(E), maps=E.map_uid.nunique(), auc=roc_auc_score(y, p), log_loss=log_loss(y, np.clip(p, 1e-6, 1 - 1e-6)),
                        brier=brier_score_loss(y, p), ece_10bins=ece(y, p), validation="5-fold GroupKFold by map (out-of-fold)"))
    st = E.kind == "start"
    rep.append(dict(model="gradient boosting, round-start states only", states=int(st.sum()), maps=E.map_uid.nunique(), auc=roc_auc_score(y[st], p_pre[st]),
                    log_loss=log_loss(y[st], np.clip(p_pre[st], 1e-6, 1 - 1e-6)), brier=brier_score_loss(y[st], p_pre[st]), ece_10bins=ece(y[st], p_pre[st]), validation="same folds"))
    pd.DataFrame(rep).to_csv(os.path.join(od, "model_report.csv"), index=False)
    # ---- Win Probability Added credits (killer 70 % / 100 % unassisted, assister 30 %, victim -100 %, planter, defuser)
    d_ct = E.p_ct_after - E.p_ct_before
    cred = []
    for i, r in E.iterrows():
        if r.kind == "start": continue
        side = r.actor_side
        if side not in ("T", "CT"): continue
        gain = d_ct[i] if side == "CT" else -d_ct[i]
        base = dict(map_uid=r.map_uid, round=r["round"], kind=r.kind, tick=r.tick)
        if r.kind == "kill":
            if r.victim_side == side: continue        # team kill / suicide
            asst = r.assister if isinstance(r.assister, str) and r.assister not in ("None", "") else None
            cred.append({**base, "steamid": r.actor, "side": side, "wpa": gain * (0.7 if asst else 1.0)})
            if asst: cred.append({**base, "steamid": asst, "side": side, "wpa": gain * 0.3})
            if isinstance(r.victim, str): cred.append({**base, "steamid": r.victim, "side": r.victim_side, "wpa": -gain})
        elif isinstance(r.actor, str):
            cred.append({**base, "steamid": r.actor, "side": side, "wpa": gain})
    C = pd.DataFrame(cred)
    E.to_csv(os.path.join(od, "win_probability_events.csv"), index=False)
    # ---- player x round impact + economic efficiency model
    RO = pd.read_csv(os.path.join(a.out, "all_players_round_objectives.csv"), dtype={"puuid": str, "match_id": str}, low_memory=False)
    RO["side"] = RO.side.map({"attack": "T", "defense": "CT"})
    imp = C.groupby(["map_uid", "round", "steamid"]).wpa.sum().rename("impact").reset_index()
    R = RO.merge(imp, left_on=["match_id", "round", "puuid"], right_on=["map_uid", "round", "steamid"], how="left")
    R["impact"] = R.impact.fillna(0)
    X = pd.get_dummies(R[["spent", "loadout_value", "own_buy", "opp_buy", "side"]].fillna({"own_buy": "na", "opp_buy": "na"}), columns=["own_buy", "opp_buy", "side"], dtype=float)
    R["impact_expected"] = 0.0
    for tr_i, te_i in GroupKFold(5).split(X, R.impact, R.match_id):
        mdl = HistGradientBoostingRegressor(max_iter=200, learning_rate=0.05, random_state=0).fit(X.iloc[tr_i], R.impact.iloc[tr_i])
        R.loc[R.index[te_i], "impact_expected"] = mdl.predict(X.iloc[te_i])
    R["econ_efficiency"] = R.impact - R.impact_expected
    R.to_csv(os.path.join(od, "player_round_impact.csv"), index=False)
    ri = R.groupby(["puuid", "side"]).agg(impact_sum=("impact", "sum"), ee_sum=("econ_efficiency", "sum"), ro_n=("impact", "size")).reset_index()
    # ---- map-level plant-time baseline for push delay
    plant_base = E[E.kind == "plant"].groupby("map").t_s.mean()
    P["map_plant_mean"] = P["map"].map(plant_base)
    P["push_delay_sum"] = P.push_plant_t_sum.fillna(0) - P.push_delay_rounds.fillna(0) * P.map_plant_mean
    P["blind_rounds"] = np.where(P.blind_map.fillna(0) > 0, P.rounds, 0)
    num = [c for c in P.columns if c not in ("map_uid", "map", "steamid", "side", "team", "name", "map_plant_mean")]
    for c in num: P[c] = pd.to_numeric(P[c], errors="coerce").fillna(0)
    names = P.groupby("steamid").name.last(); teams = P.groupby("steamid").team.agg(lambda s: s.mode().iat[0] if s.notna().any() else None)
    def params(g):
        s = g[num].sum(); r = max(s.rounds, 1); k = max(s.kills, 1); x = {}
        div = lambda a_, b_: a_ / b_ if b_ else np.nan
        # general
        x.update(rounds=s.rounds, maps=g.map_uid.nunique(), KPR=div(s.kills, r), DPR=div(s.deaths, r), APR=div(s.assists, r), ADR=div(s.damage, r),
                 KD=div(s.kills, s.deaths), headshot_pct=100 * div(s.hs_kills, s.kills), survival_pct=100 * div(s.survived, s.ro_rounds),
                 trade_kill_pct=100 * div(s.trades, s.kills), clutch_success_pct=100 * div(s.clutch_won, s.clutch_round), clutch_rounds=s.clutch_round,
                 multikill_rate_pct=100 * div(s.multikill_rounds, r), kast_pct=100 * div(s.kast, s.ro_rounds), accuracy_pct=100 * div(s.hits, s.shots))
        # entry
        x.update(entry_first_engagement_pct=100 * div(s.first_engagement, r), entry_opening_kill_pct=100 * div(s.opening_kills, r),
                 entry_first_death_pct=100 * div(s.opening_deaths, r), entry_opening_duel_success_pct=100 * div(s.opening_kills, s.opening_kills + s.opening_deaths),
                 entry_attempt_pct=100 * div(s.entry_attempt, r), entry_bombsite_entry_pct=100 * div(s.bombsite_entry, r),
                 entry_time_to_first_engagement_s=div(s.first_engage_time_sum, s.first_engage_n))
        # awp
        x.update(awp_usage_pct=100 * div(s.awp_rounds, r), awp_kill_pct=100 * div(s.awp_kills, s.kills), awp_kpr=div(s.awp_kills, r),
                 awp_accuracy_pct=100 * div(s.awp_hits, s.awp_shots), awp_opening_kills=s.awp_opening_kills, awp_adr=div(s.awp_damage, r),
                 awp_opening_duel_success_pct=100 * div(s.awp_opening_won, s.awp_opening_won + s.awp_opening_lost),
                 awp_survival_pct=100 * div(s.awp_survived, s.awp_rounds), long_range_kill_pct=100 * div(s.long_kills, s.kills))
        # support
        x.update(sup_flash_assists=s.flash_assists, sup_flash_assists_per_round=div(s.flash_assists, r), sup_flashes_per_round=div(s.flashes, r),
                 sup_enemy_flash_s_per_round=div(s.enemy_flash_s, s.blind_rounds), sup_util_damage_per_round=div(s.util_damage, r),
                 sup_smokes_per_round=div(s.smokes, r), sup_molotovs_per_round=div(s.molotovs, r), sup_hes_per_round=div(s.hes, r),
                 sup_utility_assist_rate=div(s.flash_assists + s.util_damage_assists, r),
                 sup_utility_effectiveness=div(s.util_damage + 30 * (s.flash_assists + s.util_damage_assists), s.grenades),
                 sup_teammate_flash_support_pct=100 * div(s.flash_support, s.flashes), sup_team_flash_s_per_round=div(s.team_flash_s, s.blind_rounds))
        # lurker
        x.update(lurk_avg_dist_teammates=div(s.mate_dist_sum, s.mate_dist_n), lurk_time_away_pct=100 * div(s.away_s, s.alive_s),
                 lurk_flank_kill_pct=100 * div(s.flank_kills, s.kills), lurk_backstab_per_round=div(s.flank_kills, r),
                 lurk_rotation_interceptions_per_round=div(s.rotation_kills, r), lurk_late_round_kill_pct=100 * div(s.late_kills, s.kills),
                 lurk_late_round_survival_pct=100 * div(s.alive_late_rounds, s.rounds_reaching_late),
                 lurk_solo_engagements_per_round=div(s.solo_kills + s.solo_deaths, r), lurk_map_control_s_per_round=div(s.contested_s, r),
                 lurk_rotation_exploitation_pct=100 * div(s.isolated_victim_kills, s.kills))
        # anchor (meaningful on CT)
        x.update(anchor_site_hold_s=div(s.site_hold_s, s.anchor_rounds), anchor_site_occupancy_pct=100 * div(s.occupancy_sum, s.occupancy_n),
                 anchor_rounds=s.anchor_rounds, anchor_push_delay_s=div(s.push_delay_sum, s.push_delay_rounds),
                 anchor_defensive_utility_per_round=div(s.grenades, r), anchor_hold_success_pct=100 * div(s.site_held, s.anchor_rounds),
                 anchor_retake_participation_pct=100 * div(s.retake_involved, s.ct_plant_rounds))
        # economy (raw)
        x.update(spent=s.spent, value_saved=s.value_saved, kills_per_1000=1000 * div(s.kills, s.spent), damage_per_1000=1000 * div(s.damage, s.spent),
                 cost_per_kill=div(s.spent, s.kills))
        return pd.Series(x)
    out_side = P.groupby(["steamid", "side"]).apply(params).reset_index()
    out_all = P.groupby("steamid").apply(params).reset_index()
    # anchor values only from CT, entry/lurker from T, defensive kills from CT
    ct = out_side[out_side.side == "CT"].set_index("steamid"); t = out_side[out_side.side == "T"].set_index("steamid")
    out_all = out_all.set_index("steamid")
    for c in [c for c in out_all.columns if c.startswith("anchor_")]: out_all[c] = ct[c]
    for c in ["entry_attempt_pct", "entry_bombsite_entry_pct"]: out_all[c] = t[c]
    out_all["anchor_defensive_kpr"] = ct.KPR; out_all["anchor_defensive_adr"] = ct.ADR; out_all["anchor_multikill_rate_pct"] = ct.multikill_rate_pct
    out_all["anchor_first_contact_ct_pct"] = ct.entry_first_engagement_pct
    # impact & economic efficiency
    ri_all = ri.groupby("puuid")[["impact_sum", "ee_sum", "ro_n"]].sum()
    out_all["round_impact_pp"] = 100 * ri_all.impact_sum / ri_all.ro_n
    out_all["econ_efficiency_pp"] = 100 * ri_all.ee_sum / ri_all.ro_n
    out_all["impact_per_1000_spent_pp"] = 100 * 1000 * ri_all.impact_sum / out_all.spent.replace(0, np.nan)
    ri_s = ri.set_index(["puuid", "side"])
    out_side["round_impact_pp"] = [100 * ri_s.impact_sum.get((s, sd), np.nan) / ri_s.ro_n.get((s, sd), np.nan) for s, sd in zip(out_side.steamid, out_side.side)]
    out_side["econ_efficiency_pp"] = [100 * ri_s.ee_sum.get((s, sd), np.nan) / ri_s.ro_n.get((s, sd), np.nan) for s, sd in zip(out_side.steamid, out_side.side)]
    elig = out_all.rounds >= 100
    out_all["round_impact_percentile_100plus"] = np.where(elig, out_all.round_impact_pp.where(elig).rank(pct=True) * 100, np.nan)
    out_all["econ_efficiency_percentile_100plus"] = np.where(elig, out_all.econ_efficiency_pp.where(elig).rank(pct=True) * 100, np.nan)
    # ---- team / IGL parameters
    for c in [c for c in T.columns if c not in ("map_uid", "map", "team", "side")]: T[c] = pd.to_numeric(T[c], errors="coerce")
    st = E[E.kind == "start"].copy()
    rows = []
    for _, r in st.iterrows():
        for sd, team in (("CT", r.ct_team), ("T", r.t_team)):
            p = r.p_ct_before if sd == "CT" else 1 - r.p_ct_before; w = r.y_ct if sd == "CT" else 1 - r.y_ct
            rows.append(dict(team=team, side=sd, map_uid=r.map_uid, p_start=p, won=w))
    SE = pd.DataFrame(rows)
    tg = T.groupby("team").sum(numeric_only=True)
    TT = pd.DataFrame({"maps": T.groupby("team").map_uid.nunique(), "rounds": tg.rounds,
                       "igl_team_round_win_pct": 100 * tg.wins / tg.rounds,
                       "igl_tactical_timeouts": np.nan,
                       "igl_team_utility_efficiency": (tg.team_util_damage + 30 * tg.team_flash_assists) / tg.team_grenades.replace(0, np.nan),
                       "igl_rounds_won_per_100k_spent": 1e5 * tg.wins / tg.team_spent.replace(0, np.nan),
                       "igl_force_buy_success_pct": 100 * tg.force_wins / tg.force_rounds.replace(0, np.nan),
                       "igl_eco_round_success_pct": 100 * tg.eco_wins / tg.eco_rounds.replace(0, np.nan),
                       "igl_full_buy_success_pct": 100 * tg.full_wins / tg.full_rounds.replace(0, np.nan),
                       "igl_execute_success_pct": 100 * tg.plant_wins / tg.plant_rounds.replace(0, np.nan),
                       "igl_plant_rate_pct": 100 * tg.plant_rounds / T[T.side == "T"].groupby("team").rounds.sum().replace(0, np.nan),
                       "igl_midround_adaptability_pct": 100 * tg.lost_opening_wins / tg.lost_opening_rounds.replace(0, np.nan),
                       "igl_team_trade_efficiency_pct": 100 * tg.team_deaths_traded / tg.team_deaths.replace(0, np.nan)})
    se = SE.groupby("team").agg(won=("won", "sum"), exp=("p_start", "sum"), n=("won", "size"))
    TT["igl_strategic_wins_above_expected_per_24"] = 24 * (se.won - se.exp) / se.n
    team_ee = R.groupby("team").agg(ee=("econ_efficiency", "sum"), n=("round", "size"))
    TT["igl_economic_management_ee_pp"] = 100 * team_ee.ee / team_ee.n * 5
    TT.reset_index().rename(columns={"index": "team"}).to_csv(os.path.join(od, "team_igl_parameters.csv"), index=False)
    # ---- attach roles, team and IGL parameters to players
    roles = pd.read_csv(os.path.join(a.out, "roles", "player_roles.csv"), dtype={"puuid": str}).set_index("puuid") if os.path.exists(os.path.join(a.out, "roles", "player_roles.csv")) else pd.DataFrame()
    out_all.insert(0, "player", names); out_all.insert(1, "team", teams)
    if len(roles):
        for c in ["main_role", "T_role_mix", "CT_role_mix", "igl"]: out_all[c] = roles[c].reindex(out_all.index)
    tcols = [c for c in TT.columns if c.startswith("igl_")]
    out_all = out_all.join(TT[tcols], on="team")
    out_all.index.name = "puuid"
    out_all = out_all.sort_values("rounds", ascending=False)
    out_all.to_csv(os.path.join(od, "player_parameters.csv"))
    out_side.insert(1, "player", out_side.steamid.map(names)); out_side.to_csv(os.path.join(od, "player_side_parameters.csv"), index=False)
    # role summary (players with >= 100 rounds)
    if "main_role" in out_all:
        q = out_all[out_all.rounds >= 100].copy(); q["role"] = q.main_role.astype(str).str.replace(" + IGL", "", regex=False)
        q.groupby("role").median(numeric_only=True).T.to_csv(os.path.join(od, "role_parameter_medians_100plus.csv"))
    print(pd.DataFrame(rep).round(4).to_string()); print(f"players: {len(out_all)}, 100+ rounds: {int((out_all.rounds >= 100).sum())}")

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default="C:/Users/P JYOTHIKIRAN/Desktop/valoskill_cs2_positions")
    ap.add_argument("--stage", choices=["extract", "model"], default="extract"); ap.add_argument("--budget", type=float, default=0); a = ap.parse_args()
    stage_extract(a) if a.stage == "extract" else stage_model(a)
