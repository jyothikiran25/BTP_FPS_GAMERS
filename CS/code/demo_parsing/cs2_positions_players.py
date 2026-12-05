"""
cs2_positions_players.py - turn the per-map output of cs2_positions.py into PER-PLAYER positional data.

Reads <OUT>/maps/*/ and writes <OUT>/players/<name>_<last 8 of SteamID>/ (same folder names as
cs/output_cs2_params/players/):
  positions/<map>.parquet  the player's position track in every round of that map (x y z, view, speed, hp,
                           weapon, place, flashed ...) + distance to the nearest alive teammate and enemy
  shots/<map>.parquet      every bullet the player fired
  duels.csv                every kill / death of the player with reaction time, time to kill, fire rate
  places.csv               time spent in each map place per map and side (seconds, alive only)
  weapon_efficiency.csv    per weapon: shots, hits, accuracy %, head-hit %, damage per shot / hit, first-bullet
                           accuracy, moving vs standing accuracy, spray length, kills, shots per kill, HS kill %,
                           mean kill distance, aim error, reaction time, time to kill, fire rate, deaths to that gun
  kill_context.csv         every kill and death of the player with relative positions of everybody
  relative_position_summary.csv  as killer and as victim: distance, height advantage, aim error, facing /
                           blindsided, teammates nearby, isolated, who saw whom first, moving, flashed
  round_objectives.csv     every round: clutch (1vN, kills, won), assists, trades, KAST, opening duel, multi-kills,
                           plant / defuse, alive at plant, kills before / after plant, role, buy, money, weapon
  movement_summary.csv     per map and side: alive time, mean speed, % time moving / walking / ducking /
                           scoped / airborne, mean distance to teammates and enemies, shots, hits, damage
And for everybody: <OUT>/all_players_movement.csv, all_players_duels_summary.csv, all_players_places.csv
Descriptive only - no score or verdict.
Run: python cs2_positions_players.py --out D:/valoskill_cs2/positions
"""
import argparse, glob, os, re
from collections import defaultdict
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, "..", "output_cs2_params", "players", "players_index.csv")
MOVING = 110.0                       # units/s: faster than this = moving (not accurate-shooting speed)
safe = lambda s: re.sub(r'[\\/:*?"<>|\s]+', "_", str(s)).strip("_")[:40] or "player"

def nearest(pos):
    """Distance from every alive player to the nearest alive teammate and enemy at the same tick (vectorised)."""
    pos = pos.reset_index(drop=True)
    md_all = np.full(len(pos), np.nan); ed_all = np.full(len(pos), np.nan)
    alive = pos.is_alive.astype(bool).to_numpy()
    ix = np.where(alive)[0]
    t = pos.tick.to_numpy()[ix]; x = pos.X.to_numpy(float)[ix]; y = pos.Y.to_numpy(float)[ix]; sd = pos.side.to_numpy()[ix]
    order = np.argsort(t, kind="stable"); ix, t, x, y, sd = ix[order], t[order], x[order], y[order], sd[order]
    cuts = np.flatnonzero(np.diff(t)) + 1
    for lo, hi in zip(np.r_[0, cuts], np.r_[cuts, len(t)]):
        xx, yy, ss = x[lo:hi], y[lo:hi], sd[lo:hi]
        d = np.hypot(xx[:, None] - xx[None, :], yy[:, None] - yy[None, :]); np.fill_diagonal(d, np.inf)
        same = ss[:, None] == ss[None, :]
        md = np.where(same, d, np.inf).min(1); ed = np.where(~same, d, np.inf).min(1)
        md_all[ix[lo:hi]] = np.where(np.isfinite(md), md, np.nan); ed_all[ix[lo:hi]] = np.where(np.isfinite(ed), ed, np.nan)
    pos["mate_dist"] = md_all; pos["enemy_dist"] = ed_all
    return pos

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default="D:/valoskill_cs2/positions")
    ap.add_argument("--stage", default="all", choices=["all", "files"], help="files = only write the per-player files")
    ap.add_argument("--budget", type=float, default=0, help="stop after this many seconds (results so far are cached); 0 = no limit")
    a = ap.parse_args(); import pickle, time as _time; t_start = _time.time()
    folder_of = {}
    if os.path.exists(INDEX):
        ix = pd.read_csv(INDEX, dtype={"puuid": str}); folder_of = dict(zip(ix.puuid, ix.folder))
    base = os.path.join(a.out, "players"); os.makedirs(base, exist_ok=True)
    mv_all, du_all, pl_all, sh_all, kc_all = [], [], [], [], []
    maps = sorted(glob.glob(os.path.join(a.out, "maps", "*", "info.json")))
    print(f"{len(maps)} parsed maps")
    if a.stage == "files":                     # only (re)write the per-player files from the all_*.csv tables
        rd = lambda n_: pd.read_csv(os.path.join(a.out, n_), dtype={"puuid": str, "killer": str, "victim": str}, low_memory=False)
        MV, PL, DU, KC = rd("all_players_movement.csv"), rd("all_players_places.csv"), rd("all_duels.csv"), rd("all_kill_context.csv")
        WE = rd("all_players_weapon_efficiency.csv").rename(columns={"puuid": "steamid"})
        if write_player_files(a, base, folder_of, maps, MV, PL, DU, WE, KC, t_start): attach_round_objectives(a, base, folder_of, maps)
        return
    LISTS = ("mv_all", "du_all", "pl_all", "sh_all", "kc_all"); new_maps = 0
    for n, info in enumerate(maps, 1):
        d = os.path.dirname(info); uid = os.path.basename(d)
        if uid.startswith("_test_"): continue
        f = lambda x: os.path.join(d, x)
        if not os.path.exists(f("positions.parquet")): continue
        cdir = f("_player_cache"); done_flag = os.path.join(cdir, "done.txt")
        if (os.path.exists(done_flag) and os.path.getmtime(done_flag) >= os.path.getmtime(f("positions.parquet"))
                and open(done_flag).read().strip() == "v2"):
            for k_, lst in zip(LISTS, (mv_all, du_all, pl_all, sh_all, kc_all)):
                fp = os.path.join(cdir, f"{k_}.parquet")
                if os.path.exists(fp):
                    df_ = pd.read_parquet(fp)
                    if k_ == "mv_all": lst += df_.to_dict("records")
                    elif len(df_): lst.append(df_)
            continue
        if a.budget and _time.time() - t_start > a.budget:
            left = sum(1 for x in maps[n - 1:] if not os.path.exists(os.path.join(os.path.dirname(x), "_player_cache", "done.txt")) or open(os.path.join(os.path.dirname(x), "_player_cache", "done.txt")).read().strip() != "v2")
            print(f"time budget reached: {new_maps} maps processed this run, about {left} left - run again to continue"); return
        before = {k: len(v) for k, v in zip(LISTS, (mv_all, du_all, pl_all, sh_all, kc_all))}
        pos = nearest(pd.read_parquet(f("positions.parquet")))
        shots = pd.read_parquet(f("shots.parquet")) if os.path.exists(f("shots.parquet")) else pd.DataFrame(columns=["steamid"])
        hurts = pd.read_parquet(f("hurts.parquet")) if os.path.exists(f("hurts.parquet")) else pd.DataFrame(columns=["attacker"])
        duels = pd.read_parquet(f("duels.parquet")) if os.path.exists(f("duels.parquet")) else pd.DataFrame(columns=["killer", "victim"])
        step = pos.groupby(["round", "steamid"]).t_s.diff().median() if len(pos) else 0.25
        step = float(step) if step and not np.isnan(step) else 0.25
        names = pos.groupby("steamid").name.last() if "name" in pos else pd.Series(dtype=str)
        for s, g in pos.groupby("steamid"):
            fo = folder_of.get(s) or f"{safe(names.get(s, s))}_{s[-8:]}"
            pdir = os.path.join(base, fo); os.makedirs(os.path.join(pdir, "positions"), exist_ok=True)
            g.to_parquet(os.path.join(pdir, "positions", f"{uid}.parquet"), index=False, compression="zstd")
            sh = shots[shots.steamid == s]
            if len(sh): os.makedirs(os.path.join(pdir, "shots"), exist_ok=True); sh.to_parquet(os.path.join(pdir, "shots", f"{uid}.parquet"), index=False, compression="zstd")
            al = g[g.is_alive.astype(bool)]
            hits = hurts[(hurts.attacker == s) & (hurts.get("victim", pd.Series(dtype=str)) != s)] if len(hurts) else hurts
            for side, gs in al.groupby("side"):
                sp = gs.speed if "speed" in gs else pd.Series(dtype=float)
                row = {"puuid": s, "player": names.get(s, s), "map_uid": uid, "side": side, "rounds": gs["round"].nunique(),
                       "alive_s": len(gs) * step, "mean_speed": sp.mean(), "moving_%": 100 * (sp > MOVING).mean(),
                       "walking_%": 100 * gs.is_walking.astype(float).mean() if "is_walking" in gs else np.nan,
                       "ducking_%": 100 * gs.ducking.astype(float).mean() if "ducking" in gs else np.nan,
                       "scoped_%": 100 * gs.is_scoped.astype(float).mean() if "is_scoped" in gs else np.nan,
                       "airborne_%": 100 * gs.is_airborne.astype(float).mean() if "is_airborne" in gs else np.nan,
                       "flashed_%": 100 * (gs.flash_duration > 0).mean() if "flash_duration" in gs else np.nan,
                       "mean_mate_dist": gs.mate_dist.mean(), "mean_enemy_dist": gs.enemy_dist.mean(),
                       "isolated_%": 100 * (gs.mate_dist > 1000).mean()}
                mv_all.append(row)
            if "last_place_name" in al:
                pl = al.groupby(["side", "last_place_name"]).size().mul(step).rename("seconds").reset_index()
                pl.insert(0, "map_uid", uid); pl.insert(0, "puuid", s); pl_all.append(pl)
        # shots, hits, damage per player (map level)
        if len(shots):
            sh = shots.groupby("steamid").size().rename("shots")
            nh = hurts.groupby("attacker").size().rename("hits") if len(hurts) else pd.Series(dtype=int)
            dm = hurts.groupby("attacker").dmg_health.sum().rename("damage") if len(hurts) and "dmg_health" in hurts else pd.Series(dtype=float)
            hh = hurts[hurts.get("hitgroup", pd.Series(dtype=str)).astype(str).str.lower().eq("head")].groupby("attacker").size().rename("head_hits") if len(hurts) and "hitgroup" in hurts else pd.Series(dtype=int)
            t = pd.concat([sh, nh, dm, hh], axis=1).fillna(0); t.index.name = "puuid"; t = t.reset_index(); t["map_uid"] = uid
            for r in t.itertuples():
                for m in mv_all[::-1]:
                    if m["map_uid"] != uid: break
                    if m["puuid"] == r.puuid: m.update({"map_shots": r.shots, "map_hits": r.hits, "map_damage": r.damage, "map_head_hits": r.head_hits}); break
        if len(duels):
            dd = duels.assign(map_uid=uid); du_all.append(dd)
        if len(shots) and "hit" in shots:
            x = shots.assign(standing_shot=1 - shots.moving, moving_hit=shots.hit * shots.moving, standing_hit=shots.hit * (1 - shots.moving),
                             first_hit=shots.hit * shots.first_bullet)
            sh_all.append(x.groupby(["steamid", "weapon_name"]).agg(shots=("tick", "size"), hits=("hit", "sum"), head_hits=("head_hit", "sum"),
                damage=("damage", "sum"), first_bullets=("first_bullet", "sum"), first_bullet_hits=("first_hit", "sum"),
                moving_shots=("moving", "sum"), moving_hits=("moving_hit", "sum"), standing_shots=("standing_shot", "sum"),
                standing_hits=("standing_hit", "sum"), bursts=("burst_id", "nunique"), max_spray=("shot_in_burst", "max")).reset_index())
        if os.path.exists(f("kill_context.parquet")):
            kc = pd.read_parquet(f("kill_context.parquet")).assign(map_uid=uid)
            if len(duels): kc = kc.merge(duels[["tick", "killer", "victim", "reaction_spotted_s", "target_acquisition_s", "retaliation_s", "victim_shot_first", "time_to_kill_s", "shots_in_duel", "fire_rate_per_s",
                                                "visibility_capped", "victim_saw_killer_first", "crosshair_error_at_spot_deg", "crosshair_error_at_first_shot_deg",
                                                "flick_time_s"]].drop_duplicates(["tick", "killer", "victim"]), on=["tick", "killer", "victim"], how="left")
            kc_all.append(kc)
        cur = dict(zip(LISTS, (mv_all, du_all, pl_all, sh_all, kc_all)))
        os.makedirs(cdir, exist_ok=True)
        for k_ in LISTS:
            part_ = cur[k_][before[k_]:]
            df_ = pd.DataFrame(part_) if k_ == "mv_all" else (pd.concat(part_, ignore_index=True) if part_ else pd.DataFrame())
            if len(df_):
                for c_ in df_.columns:
                    if df_[c_].dtype == object:
                        num_ = pd.to_numeric(df_[c_], errors="coerce")
                        df_[c_] = num_ if num_.notna().sum() == df_[c_].notna().sum() else df_[c_].astype(str).where(df_[c_].notna(), None)
                df_.to_parquet(os.path.join(cdir, f"{k_}.parquet"), index=False)
        open(done_flag, "w").write("v2"); new_maps += 1
        if n % 25 == 0: print(f"  {n}/{len(maps)} maps", flush=True)
    MV = pd.DataFrame(mv_all); MV.to_csv(os.path.join(a.out, "all_players_movement.csv"), index=False)
    PL = pd.concat(pl_all) if pl_all else pd.DataFrame(); PL.to_csv(os.path.join(a.out, "all_players_places.csv"), index=False)
    DU = pd.concat(du_all) if du_all else pd.DataFrame(columns=["killer", "victim"])
    DU.to_csv(os.path.join(a.out, "all_duels.csv"), index=False)
    ok = DU
    summ = ok.groupby("killer").agg(duels_won=("tick", "size"), median_reaction_spotted_s=("reaction_spotted_s", "median"),
                                    median_target_acquisition_s=("target_acquisition_s", "median"), median_retaliation_s=("retaliation_s", "median"),
                                    median_crosshair_error_at_spot_deg=("crosshair_error_at_spot_deg", "median"), median_flick_time_s=("flick_time_s", "median"),
median_time_to_kill_s=("time_to_kill_s", "median"),
                                    mean_shots_in_duel=("shots_in_duel", "mean"), median_fire_rate_per_s=("fire_rate_per_s", "median"),
                                    saw_first_share=("victim_saw_killer_first", lambda x: 1 - x.mean())).reset_index().rename(columns={"killer": "puuid"}) if len(ok) else pd.DataFrame()
    if len(summ):
        lost = DU.groupby("victim").size().rename("duels_lost"); summ = summ.merge(lost, left_on="puuid", right_index=True, how="left")
        summ.to_csv(os.path.join(a.out, "all_players_duels_summary.csv"), index=False)
    # weapon efficiency (all maps)
    SH = pd.concat(sh_all).groupby(["steamid", "weapon_name"]).sum().reset_index() if sh_all else pd.DataFrame(columns=["steamid", "weapon_name"])
    KC = pd.concat(kc_all, ignore_index=True) if kc_all else pd.DataFrame(columns=["killer", "victim", "weapon_name"])
    if len(KC):
        KC["reaction_ok"] = np.where(KC.get("visibility_capped", 0) == 0, KC.get("reaction_spotted_s"), np.nan)
        kw = KC.groupby(["killer", "weapon_name"]).agg(kills=("tick", "size"), hs_kills=("headshot", "sum"), wallbang_kills=("wallbang", "sum"),
            smoke_kills=("thru_smoke", "sum"), noscope_kills=("noscope", "sum"), mean_kill_distance=("distance", "mean"),
            median_aim_error_deg=("killer_aim_error_deg", "median"), moving_kills=("killer_moving", "sum"),
            median_reaction_spotted_s=("reaction_ok", "median"), median_time_to_kill_s=("time_to_kill_s", "median"),
            median_target_acquisition_s=("target_acquisition_s", "median"), median_retaliation_s=("retaliation_s", "median"),
            median_crosshair_error_at_first_shot_deg=("crosshair_error_at_first_shot_deg", "median"),
            median_crosshair_error_at_spot_deg=("crosshair_error_at_spot_deg", "median"), median_flick_time_s=("flick_time_s", "median"),
            mean_shots_per_duel=("shots_in_duel", "mean"), median_fire_rate_per_s=("fire_rate_per_s", "median")).reset_index().rename(columns={"killer": "steamid"})
        dw = KC.groupby(["victim", "weapon_name"]).agg(deaths_to=("tick", "size"), deaths_to_hs=("headshot", "sum")).reset_index().rename(columns={"victim": "steamid"})
    else:
        kw = dw = pd.DataFrame(columns=["steamid", "weapon_name"])
    WE = SH.merge(kw, on=["steamid", "weapon_name"], how="outer").merge(dw, on=["steamid", "weapon_name"], how="outer")
    if len(WE):
        pc = lambda a_, b_: 100 * WE[a_] / WE[b_].where(WE[b_] > 0)
        WE["accuracy_%"] = pc("hits", "shots"); WE["head_hit_%"] = pc("head_hits", "hits"); WE["first_bullet_accuracy_%"] = pc("first_bullet_hits", "first_bullets")
        WE["moving_accuracy_%"] = pc("moving_hits", "moving_shots"); WE["standing_accuracy_%"] = pc("standing_hits", "standing_shots")
        WE["moving_shot_%"] = pc("moving_shots", "shots"); WE["hs_kill_%"] = pc("hs_kills", "kills")
        WE["damage_per_shot"] = WE.damage / WE.shots.where(WE.shots > 0); WE["damage_per_hit"] = WE.damage / WE.hits.where(WE.hits > 0)
        WE["shots_per_kill"] = WE.shots / WE.kills.where(WE.kills > 0); WE["mean_spray_length"] = WE.shots / WE.bursts.where(WE.bursts > 0)
        WE["kill_death_with_gun"] = WE.kills.fillna(0) - WE.deaths_to.fillna(0)
        WE.rename(columns={"steamid": "puuid"}).to_csv(os.path.join(a.out, "all_players_weapon_efficiency.csv"), index=False)
    KC.to_csv(os.path.join(a.out, "all_kill_context.csv"), index=False)
    if not write_player_files(a, base, folder_of, maps, MV, PL, DU, WE, KC, t_start): return
    attach_round_objectives(a, base, folder_of, maps)
    print(f"Done: {MV.puuid.nunique() if len(MV) else 0} players in {base}")

def rel_summary(g, as_):
    r = {"as": as_, "n": len(g)}
    if not len(g): return r
    sgn = 1 if as_ == "killer" else -1
    r.update({"mean_distance": g.distance.mean(), "median_distance": g.distance.median(),
              "height_advantage_%": 100 * (sgn * g.height_diff > 32).mean(), "height_disadvantage_%": 100 * (sgn * g.height_diff < -32).mean(),
              "median_killer_aim_error_deg": g.killer_aim_error_deg.median(),
              "victim_facing_killer_%": 100 * g.victim_was_facing_killer.mean(), "victim_blindsided_%": 100 * g.victim_blindsided.mean(),
              "own_mates_within_1000_mean": (g.killer_mates_within_1000 if as_ == "killer" else g.victim_mates_within_1000).mean(),
              "own_nearest_mate_median": (g.killer_nearest_mate if as_ == "killer" else g.victim_nearest_mate).median(),
              "own_isolated_%": 100 * ((g.killer_nearest_mate if as_ == "killer" else g.victim_nearest_mate) > 1000).mean(),
              "own_team_outnumbered_%": 100 * ((g.killer_team_alive < g.victim_team_alive) if as_ == "killer" else (g.victim_team_alive < g.killer_team_alive)).mean(),
              "killer_moving_%": 100 * g.killer_moving.mean(), "killer_scoped_%": 100 * g.killer_scoped.mean(),
              "killer_flashed_%": 100 * g.killer_flashed.mean(), "victim_flashed_%": 100 * g.victim_flashed.mean(),
              "mean_killer_hp": g.killer_hp.mean(), "wallbang_%": 100 * g.wallbang.mean(), "thru_smoke_%": 100 * g.thru_smoke.mean()})
    if "target_acquisition_s" in g:
        r["median_target_acquisition_s"] = g.target_acquisition_s.median(); r["median_retaliation_s"] = g.retaliation_s.median()
        r["median_crosshair_error_at_first_shot_deg"] = g.crosshair_error_at_first_shot_deg.median()
        r["opponent_shot_first_%"] = 100 * g.victim_shot_first.mean() if as_ == "killer" else 100 * (1 - g.victim_shot_first.mean())
    if "reaction_ok" in g: r["median_reaction_spotted_s"] = g.reaction_ok.median(); r["median_time_to_kill_s"] = g.time_to_kill_s.median()
    if "crosshair_error_at_spot_deg" in g:
        r["median_crosshair_error_at_spot_deg"] = g.crosshair_error_at_spot_deg.median(); r["median_flick_time_s"] = g.flick_time_s.median()
    if "victim_saw_killer_first" in g: r["victim_saw_killer_first_%"] = 100 * g.victim_saw_killer_first.mean()
    return r

def write_player_files(a, base, folder_of, maps, MV, PL, DU, WE, KC, t_start):
    """Per-player csv files; resumable with --budget (players already written for this data version are skipped)."""
    import time as _time
    kcp = os.path.join(a.out, "all_kill_context.csv")
    ver = str(int(os.path.getmtime(kcp))) if os.path.exists(kcp) else "0"
    PLg = dict(tuple(PL.groupby("puuid"))) if len(PL) else {}
    WEg = dict(tuple(WE.groupby("steamid"))) if len(WE) else {}
    DUk = dict(tuple(DU.groupby("killer"))) if len(DU) else {}; DUv = dict(tuple(DU.groupby("victim"))) if len(DU) else {}
    KCk = dict(tuple(KC.groupby("killer"))) if len(KC) else {}; KCv = dict(tuple(KC.groupby("victim"))) if len(KC) else {}
    E = lambda df: df.iloc[0:0]
    rel_rows, written = [], 0
    for s, g in MV.groupby("puuid"):
        fo = folder_of.get(s) or f"{safe(g.player.iloc[-1])}_{s[-8:]}"; pdir = os.path.join(base, fo); os.makedirs(pdir, exist_ok=True)
        flag = os.path.join(pdir, "_files_version.txt")
        kk, kv = KCk.get(s, E(KC)), KCv.get(s, E(KC))
        rs = [dict(puuid=s, player=g.player.iloc[-1], **rel_summary(kk, "killer")), dict(puuid=s, player=g.player.iloc[-1], **rel_summary(kv, "victim"))]
        rel_rows += rs
        if os.path.exists(flag) and open(flag).read().strip() == ver: continue
        if a.budget and _time.time() - t_start > a.budget:
            print(f"time budget reached while writing player files ({written} written this run) - run again with --stage files"); return False
        g.to_csv(os.path.join(pdir, "movement_summary.csv"), index=False)
        if len(PL): PLg.get(s, E(PL)).to_csv(os.path.join(pdir, "places.csv"), index=False)
        if len(DU): pd.concat([DUk.get(s, E(DU)).assign(role="kill"), DUv.get(s, E(DU)).assign(role="death")]).to_csv(os.path.join(pdir, "duels.csv"), index=False)
        if len(WE): WEg.get(s, E(WE)).sort_values("shots", ascending=False).rename(columns={"steamid": "puuid"}).to_csv(os.path.join(pdir, "weapon_efficiency.csv"), index=False)
        if len(KC): pd.concat([kk.assign(role="kill"), kv.assign(role="death")]).to_csv(os.path.join(pdir, "kill_context.csv"), index=False)
        pd.DataFrame(rs).to_csv(os.path.join(pdir, "relative_position_summary.csv"), index=False)
        open(flag, "w").write(ver); written += 1
    if rel_rows: pd.DataFrame(rel_rows).to_csv(os.path.join(a.out, "all_players_relative_position.csv"), index=False)
    print(f"player files: {written} written this run")
    return True

def attach_round_objectives(a, base, folder_of, maps):
    # clutches, assists and objectives per round (from cs2_params.py), for the maps parsed here
    src = os.path.join(HERE, "..", "output_cs2_params", "cs2_player_rounds.csv")
    if os.path.exists(src):
        keep = ["match_id", "map", "round", "puuid", "player", "team", "side", "role", "won", "kills", "deaths", "assists",
                "trades", "death_traded", "kast", "first_kill", "first_death", "opening_duel", "fd_traded", "kills_2k_plus",
                "kills_3k_plus", "kills_4k_plus", "ace", "clutch_vs", "clutch_round", "clutch_kills", "clutch_won", "clutch_1v1",
                "clutch_1v2", "clutch_1v3plus", "planted", "plant_site", "planted_spike", "defused_spike", "alive_at_plant",
                "kills_before_plant", "postplant_kills", "alive_mid_round", "survived", "weapon_saved", "spent", "loadout_value",
                "primary_weapon", "own_buy", "opp_buy", "buy_matchup", "pressure_round", "elimination_round", "loss_streak",
                "own_score", "opp_score"]
        parsed = {os.path.basename(os.path.dirname(x)) for x in maps}
        parts = []
        for ch in pd.read_csv(src, dtype={"puuid": str, "match_id": str}, usecols=lambda c: c in keep, chunksize=200000, low_memory=False):
            parts.append(ch[ch.match_id.isin(parsed)])
        RO = pd.concat(parts) if parts else pd.DataFrame()
        if len(RO):
            # who planted / defused: the summary data does not say, the demos do (bomb.parquet)
            bombs = []
            for x in maps:
                bp = os.path.join(os.path.dirname(x), "bomb.parquet")
                if os.path.exists(bp):
                    b = pd.read_parquet(bp); b["match_id"] = os.path.basename(os.path.dirname(x)); bombs.append(b)
            if bombs:
                B = pd.concat(bombs)
                for ev_, col in [("bomb_planted", "planted_spike"), ("bomb_defused", "defused_spike")]:
                    k_ = set(zip(B[B.event == ev_].match_id, B[B.event == ev_]["round"], B[B.event == ev_].steamid))
                    RO[col] = [int((m, r, p_) in k_) for m, r, p_ in zip(RO.match_id, RO["round"], RO.puuid)]
            RO.to_csv(os.path.join(a.out, "all_players_round_objectives.csv"), index=False)
            for s_, g in RO.groupby("puuid"):
                fo = folder_of.get(s_) or f"{safe(g.player.iloc[-1])}_{s_[-8:]}"; pdir = os.path.join(base, fo)
                if os.path.isdir(pdir): g.sort_values(["match_id", "round"]).to_csv(os.path.join(pdir, "round_objectives.csv"), index=False)
            print(f"round objectives (clutch, assists, plants, defuses ...) attached for {RO.puuid.nunique()} players")

if __name__ == "__main__":
    main()
