"""
CS-Skill PARAMETERS — descriptive parameter framework for CS:GO (ESTA pro demos).

No composite score, no rating, no verdicts, no rankings: only parameters, each defined in
PARAMETER_DICTIONARY.md, at round, kill, assist, match, map, side, role and context level.

Input : cs/output/ from cs_extract.py (cs_rounds.csv, cs_kills.csv, cs_assists.csv, cs_roles.csv)
        + cs/output/cs_kill_context.csv (view angles) + cs_data/esta/{lan,online} (LAN / online flag)
Output: cs/output_params/
Run   : python cs_params.py [--in output] [--out output_params] [--esta ../cs_data/esta] [--sample N]
"""
import argparse, os, sys, time
import numpy as np, pandas as pd

AIM_DUEL_DEG, BLINDSIDE_DEG = 45.0, 90.0       # victim facing the killer within 45° = aim duel; > 90° = blindside
PISTOL_ROUNDS = {0, 15}                          # round index from 0 (MR15: rounds 1 and 16)
REG_ROUNDS = 30                                  # overtime from round index 30 (round 31)
MATCH_POINT = 15
CLOSE = 12
BUY_MAP = {"Full Eco": "eco", "Semi Eco": "eco", "Semi Buy": "force", "Full Buy": "full"}
BUY_LEVEL = {"eco": 0, "force": 1, "full": 2}

def log(*a):
    print(*a, flush=True); LOG.write(" ".join(map(str, a)) + "\n"); LOG.flush()

# ---------------------------------------------------------------- load
def load(a):
    r = pd.read_csv(os.path.join(a.inp, "cs_rounds.csv"), dtype={"puuid": str, "steam_id": str}, low_memory=False)
    drop = [c for c in ["agent", "ult_used", "match_util_casts", "fk_dmg_assist_dummy"] if c in r]
    r = r.drop(columns=drop)
    k = pd.read_csv(os.path.join(a.inp, "cs_kills.csv"), dtype={"killer": str, "victim": str, "flash_assist_by": str}, low_memory=False)
    s = pd.read_csv(os.path.join(a.inp, "cs_assists.csv"), dtype={"assistant": str}, low_memory=False)
    ro = pd.read_csv(os.path.join(a.inp, "cs_roles.csv"), dtype={"puuid": str})
    kc_path = os.path.join(a.inp, "cs_kill_context.csv")
    if os.path.exists(kc_path):
        kc = pd.read_csv(kc_path, usecols=["kill_id", "victim_facing_error_deg", "killer_aim_error_deg",
                                           "killer_damage_to_victim", "victim_damage_to_killer", "k_hp", "k_speed", "k_place", "v_place"])
        k = k.merge(kc, on="kill_id", how="left")
    else:
        log("WARNING: cs_kill_context.csv missing - aim-duel parameters will be empty")
        for c in ["victim_facing_error_deg", "killer_aim_error_deg"]: k[c] = np.nan
    if a.sample:
        keep = r.match_id.drop_duplicates().head(a.sample)
        r, k, s, ro = (d[d.match_id.isin(keep)] for d in (r, k, s, ro))
    # LAN / online from ESTA folder names (file name = match_id)
    venue = {}
    for v in ("lan", "online"):
        d = os.path.join(a.esta, v)
        if os.path.isdir(d):
            for f in os.listdir(d): venue[f.split(".")[0]] = v.upper() if v == "lan" else "online"
    r["venue"] = r.match_id.map(venue).fillna("unknown")
    return r, k, s, ro

# ---------------------------------------------------------------- kill-derived per player-round
def kill_params(k):
    e = k[(k.friendly == 0) & (k.killer.notna()) & (k.killer != k.victim)].copy()
    e["aim_duel"] = e.victim_facing_error_deg <= AIM_DUEL_DEG
    e["blindside"] = e.victim_facing_error_deg > BLINDSIDE_DEG
    e["is_awp"] = e.weapon.eq("AWP")
    key = ["match_id", "round"]
    # killer side
    for cls, col in [("Rifle", "rifle_kills"), ("Pistols", "pistol_kills"), ("SMG", "smg_kills"), ("Heavy", "heavy_kills"), ("Grenade", "grenade_kills")]:
        e[col] = (e.weapon_class == cls).astype(int)
    e["other_kills"] = (~e.weapon_class.isin(["Rifle", "Pistols", "SMG", "Heavy", "Grenade"])).astype(int)
    e["victim_shot_first"] = (e.shot_first == 0).astype(int)
    for c in ["aim_duel", "blindside", "is_awp"]: e[c] = e[c].astype(int)
    e["has_view"] = e.victim_facing_error_deg.notna().astype(int)
    e["has_shot_info"] = e.shot_first.notna().astype(int); e["has_ttk"] = e.time_to_kill_s.notna().astype(int)
    e["sf"] = e.shot_first.fillna(0); e["ttk"] = e.time_to_kill_s.fillna(0); e["aim_err"] = e.killer_aim_error_deg.fillna(0)
    g = e.assign(puuid=e.killer).groupby(key + ["puuid"])
    K = g.agg(hs_kills=("headshot", "sum"), rifle_kills=("rifle_kills", "sum"), pistol_kills=("pistol_kills", "sum"),
              smg_kills=("smg_kills", "sum"), heavy_kills=("heavy_kills", "sum"), grenade_kills=("grenade_kills", "sum"),
              other_kills=("other_kills", "sum"), awp_kills=("is_awp", "sum"), noscope_kills=("no_scope", "sum"),
              kills_while_blind=("killer_blinded", "sum"), kills_shot_first=("sf", "sum"), kills_with_shot_info=("has_shot_info", "sum"),
              ttk_sum_s=("ttk", "sum"), ttk_n=("has_ttk", "sum"), kill_distance_sum=("distance", "sum"),
              aim_duels_won=("aim_duel", "sum"), blindside_kills=("blindside", "sum"), kills_with_view=("has_view", "sum"),
              aim_error_sum_deg=("aim_err", "sum"))
    # victim side
    gv = e.assign(puuid=e.victim).groupby(key + ["puuid"])
    V = gv.agg(deaths_while_blind=("victim_blinded", "sum"), deaths_hs=("headshot", "sum"), aim_duels_lost=("aim_duel", "sum"),
               caught_off_guard_deaths=("blindside", "sum"), deaths_with_view=("has_view", "sum"),
               deaths_victim_shot_first=("victim_shot_first", "sum"), isolated_deaths=("isolated_death", "sum"),
               unwatched_deaths=("unwatched_angle", "sum"), awp_deaths=("is_awp", "sum"))
    # flash assists (flasher of the victim before the kill)
    fa = e[e.flash_assist_by.notna()].assign(puuid=lambda d: d.flash_assist_by).groupby(key + ["puuid"]).size().rename("flash_assists")
    return K.join(V, how="outer").join(fa, how="outer").fillna(0).reset_index()

def assist_params(s):
    s = s.assign(puuid=s.assistant)
    t = s.pivot_table(index=["match_id", "round", "puuid"], columns="assist_type", values="kill_id", aggfunc="count", fill_value=0)
    t.columns = [f"{c}_assists" for c in t.columns]
    return t.reset_index()

# ---------------------------------------------------------------- context
def add_context(r):
    r = r.sort_values(["match_id", "team", "round"])
    tr = r.drop_duplicates(["match_id", "team", "round"])[["match_id", "team", "round", "won"]].copy()
    streak = []
    for _, g in tr.groupby(["match_id", "team"], sort=False):
        n, out = 0, []
        for w in g.won.values:
            out.append(n); n = 0 if w == 1 else n + 1
        streak += out
    tr["loss_streak"] = streak
    r = r.merge(tr[["match_id", "team", "round", "loss_streak"]], on=["match_id", "team", "round"], how="left")
    r["round_no"] = r["round"] + 1
    r["pistol_round"] = r["round"].isin(PISTOL_ROUNDS).astype(int)
    r["overtime"] = (r["round"] >= REG_ROUNDS).astype(int)
    reg = r.overtime == 0
    r["own_match_point"] = (reg & (r.own_score == MATCH_POINT)).astype(int)
    r["opp_match_point"] = (reg & (r.opp_score == MATCH_POINT)).astype(int)
    r["close_score"] = ((r.own_score >= CLOSE) & (r.opp_score >= CLOSE)).astype(int)
    r["pressure_round"] = ((r.overtime == 1) | (r.own_match_point == 1) | (r.opp_match_point == 1) | (r.close_score == 1)).astype(int)
    r["elimination_round"] = ((r.opp_match_point == 1) | (r.overtime == 1)).astype(int)
    r["own_buy"] = np.where(r.pistol_round == 1, "pistol", r.own_buy_hltv.map(BUY_MAP))
    r["opp_buy"] = np.where(r.pistol_round == 1, "pistol", r.opp_buy_hltv.map(BUY_MAP))
    lo, le = r.own_buy.map(BUY_LEVEL), r.opp_buy.map(BUY_LEVEL)
    r["buy_matchup"] = np.select([r.pistol_round == 1, lo > le, lo < le, lo == le],
                                 ["pistol", "advantage", "disadvantage", "even"], default="unknown")
    r["equipment_gap"] = r.own_team_loadout - r.opp_team_loadout
    r["score_diff"] = r.own_score - r.opp_score
    r["half"] = np.select([r["round"] < 15, r["round"] < REG_ROUNDS], ["first", "second"], default="overtime")
    return r

# ---------------------------------------------------------------- per-round parameters
def build_rounds(r, k, s):
    kp, ap = kill_params(k), assist_params(s)
    r = r.merge(kp, on=["match_id", "round", "puuid"], how="left").merge(ap, on=["match_id", "round", "puuid"], how="left")
    for c in list(kp.columns[3:]) + list(ap.columns[3:]):
        r[c] = r[c].fillna(0)
    r = add_context(r)
    r["kills_2k_plus"] = (r.kills >= 2).astype(int)
    r["kills_3k_plus"] = (r.kills >= 3).astype(int)
    r["kills_4k_plus"] = (r.kills >= 4).astype(int)
    r["ace"] = (r.kills >= 5).astype(int)
    r["opening_duel"] = ((r.first_kill == 1) | (r.first_death == 1)).astype(int)
    r["clutch_round"] = (r.clutch_vs > 0).astype(int)
    r["clutch_won"] = ((r.clutch_vs > 0) & (r.won == 1)).astype(int)          # report-only (uses the result)
    r["clutch_1v1"] = (r.clutch_vs == 1).astype(int)
    r["clutch_1v2"] = (r.clutch_vs == 2).astype(int)
    r["clutch_1v3plus"] = (r.clutch_vs >= 3).astype(int)
    r["grenades_thrown"] = r[["flashes_thrown", "smokes_thrown", "molotovs_thrown", "he_thrown"]].sum(axis=1)
    r["cash_left"] = r.cash_start                               # cash_start in cs_extract = cash at freeze end (after buying)
    r["cash_before_buy"] = r.cash_start + r.spent
    r["money_unspent"] = r.cash_start
    r["weapon_saved"] = ((r.won == 0) & (r.survived == 1)).astype(int)        # report-only
    r["value_saved"] = np.where(r.weapon_saved == 1, r.loadout_value, 0)
    r["team_equip_share"] = np.where(r.own_team_loadout > 0, r.loadout_value / r.own_team_loadout, np.nan)
    latest = r.sort_values("game_start").groupby("puuid").player.last()
    r["player"] = r.puuid.map(latest)
    return r

# ---------------------------------------------------------------- aggregation
COUNTS = ["won", "kills", "deaths", "assists", "damage", "trades", "survived", "death_traded", "kast",
          "first_kill", "first_death", "opening_duel", "fk_util_assist", "fk_dmg_assist", "entry_success", "fd_traded",
          "headshots", "bodyshots", "legshots", "hs_kills", "deaths_hs",
          "kills_2k_plus", "kills_3k_plus", "kills_4k_plus", "ace",
          "rifle_kills", "awp_kills", "pistol_kills", "smg_kills", "heavy_kills", "grenade_kills", "other_kills",
          "noscope_kills", "wallbang_kills", "smoke_kills", "kills_on_blinded", "kills_while_blind", "deaths_while_blind",
          "shots", "gun_hits", "strafe_hits", "kills_shot_first", "kills_with_shot_info", "deaths_victim_shot_first",
          "ttk_sum_s", "ttk_n", "kill_distance_sum", "aim_error_sum_deg",
          "aim_duels_won", "aim_duels_lost", "blindside_kills", "caught_off_guard_deaths", "kills_with_view", "deaths_with_view",
          "isolated_deaths", "unwatched_deaths", "awp_deaths",
          "utility_damage", "flashes_thrown", "smokes_thrown", "molotovs_thrown", "he_thrown", "grenades_thrown",
          "enemies_flashed", "enemy_flash_seconds", "teammates_flashed", "flash_assists", "util_assists", "postplant_util_assists",
          "planted_spike", "defused_spike", "kills_before_plant", "alive_mid_round", "postplant_kills",
          "zone_kills", "zone_deaths", "retake_kills",
          "clutch_round", "clutch_won", "clutch_kills", "clutch_1v1", "clutch_1v2", "clutch_1v3plus",
          "cash_before_buy", "cash_left", "spent", "loadout_value", "money_unspent", "weapon_saved", "value_saved", "had_awp"]
MEANS = ["mean_mate_dist", "own_team_loadout", "opp_team_loadout", "equipment_gap", "team_equip_share"]
CONDITIONAL = {"alive_at_plant": "planted", "zone_held": "anchor_known"}

def ratios(o):
    d = lambda a, b: np.where(o[b] > 0, 100 * o[a] / o[b].where(o[b] > 0), np.nan)
    rp = o["rounds"]
    o["win_%"] = 100 * o.won / rp
    o["kills_per_round"] = o.kills / rp; o["deaths_per_round"] = o.deaths / rp; o["assists_per_round"] = o.assists / rp
    o["adr"] = o.damage / rp
    o["kd_diff"] = o.kills - o.deaths
    o["kast_%"] = 100 * o.kast / rp; o["survival_%"] = 100 * o.survived / rp
    o["hs_kill_%"] = d("hs_kills", "kills")
    o["hs_hit_%"] = np.where((o.headshots + o.bodyshots + o.legshots) > 0, 100 * o.headshots / (o.headshots + o.bodyshots + o.legshots), np.nan)
    o["accuracy_%"] = d("gun_hits", "shots"); o["moving_hit_%"] = d("strafe_hits", "gun_hits")
    o["opening_duel_rate_%"] = 100 * o.opening_duel / rp; o["opening_duel_win_%"] = d("first_kill", "opening_duel")
    o["shot_first_%"] = d("kills_shot_first", "kills_with_shot_info")
    o["mean_ttk_s"] = np.where(o.ttk_n > 0, o.ttk_sum_s / o.ttk_n.where(o.ttk_n > 0), np.nan)
    o["mean_kill_distance"] = np.where(o.kills > 0, o.kill_distance_sum / o.kills.where(o.kills > 0), np.nan)
    o["mean_aim_error_deg"] = np.where(o.kills_with_view > 0, o.aim_error_sum_deg / o.kills_with_view.where(o.kills_with_view > 0), np.nan)
    o["aim_duel_win_%"] = np.where((o.aim_duels_won + o.aim_duels_lost) > 0, 100 * o.aim_duels_won / (o.aim_duels_won + o.aim_duels_lost), np.nan)
    o["blindside_kill_%"] = d("blindside_kills", "kills_with_view"); o["caught_off_guard_%"] = d("caught_off_guard_deaths", "deaths_with_view")
    o["isolated_death_%"] = d("isolated_deaths", "deaths"); o["traded_death_%"] = d("death_traded", "deaths")
    o["trade_kill_%"] = d("trades", "kills")
    o["2k_plus_rate_%"] = 100 * o.kills_2k_plus / rp; o["3k_plus_rate_%"] = 100 * o.kills_3k_plus / rp
    o["awp_kill_share_%"] = d("awp_kills", "kills")
    o["utility_damage_per_round"] = o.utility_damage / rp; o["grenades_per_round"] = o.grenades_thrown / rp
    o["enemies_flashed_per_round"] = o.enemies_flashed / rp; o["flash_seconds_per_round"] = o.enemy_flash_seconds / rp
    o["teammates_flashed_per_round"] = o.teammates_flashed / rp
    o["clutch_win_%"] = d("clutch_won", "clutch_round")
    o["mean_spent"] = o.spent / rp; o["mean_loadout"] = o.loadout_value / rp; o["mean_cash_before_buy"] = o.cash_before_buy / rp; o["mean_cash_left"] = o.cash_left / rp
    o["mean_unspent"] = o.money_unspent / rp
    o["spent_share_%"] = np.where(o.cash_before_buy > 0, 100 * o.spent / o.cash_before_buy.where(o.cash_before_buy > 0), np.nan)
    o["save_rate_%"] = np.where((rp - o.won) > 0, 100 * o.weapon_saved / (rp - o.won), np.nan)
    o["damage_per_1000_spent"] = np.where(o.spent > 0, 1000 * o.damage / o.spent.where(o.spent > 0), np.nan)
    o["kills_per_1000_spent"] = np.where(o.spent > 0, 1000 * o.kills / o.spent.where(o.spent > 0), np.nan)
    o["awp_round_%"] = 100 * o.had_awp / rp
    return o

def aggregate(r, by):
    need = list(dict.fromkeys(by + ["match_id", "planted", "alive_at_plant", "zone_held"] + COUNTS + MEANS))
    x = r[need].copy()
    x["anchor_known"] = x.zone_held.notna().astype(int)
    x["alive_at_plant"] = x.alive_at_plant.fillna(0); x["zone_held_f"] = x.zone_held.fillna(0)
    g = x.groupby(by, dropna=False)
    o = g[COUNTS].sum()
    o.insert(0, "rounds", g.size()); o.insert(1, "matches", g.match_id.nunique())
    o = o.join(g[MEANS].mean().add_prefix("mean_"))
    o["planted_rounds"] = g.planted.sum(); o["alive_at_plant_%"] = np.where(o.planted_rounds > 0, 100 * g.alive_at_plant.sum() / o.planted_rounds.where(o.planted_rounds > 0), np.nan)
    o["anchor_rounds"] = g.anchor_known.sum(); o["zone_held_%"] = np.where(o.anchor_rounds > 0, 100 * g.zone_held_f.sum() / o.anchor_rounds.where(o.anchor_rounds > 0), np.nan)
    return ratios(o).reset_index()

DESC_PARAMS = ["kills", "deaths", "assists", "damage", "kast", "survived", "first_kill", "first_death", "trades",
               "hs_kills", "utility_damage", "grenades_thrown", "enemies_flashed", "enemy_flash_seconds", "flash_assists",
               "shots", "gun_hits", "mean_mate_dist", "spent", "loadout_value", "cash_before_buy", "money_unspent",
               "kills_before_plant", "postplant_kills", "planted_spike", "defused_spike", "won"]

def descriptives(r, by):
    rows = []
    for key, g in r.groupby(by):
        key = key if isinstance(key, tuple) else (key,)
        for p in DESC_PARAMS:
            v = g[p].dropna()
            rows.append(dict(zip(by, key), parameter=p, rounds=len(g), n=len(v), mean=v.mean(), std=v.std(), median=v.median(),
                             p10=v.quantile(.1), p25=v.quantile(.25), p75=v.quantile(.75), p90=v.quantile(.9), min=v.min(), max=v.max()))
    return pd.DataFrame(rows)

# ---------------------------------------------------------------- role validation (numpy k-means + ARI)
def kmeans(X, k, seed=0, it=100):
    rng = np.random.default_rng(seed); best = None
    for rep in range(10):
        C = X[rng.choice(len(X), k, replace=False)]
        for _ in range(it):
            lab = ((X[:, None] - C[None]) ** 2).sum(-1).argmin(1)
            newC = np.array([X[lab == j].mean(0) if (lab == j).any() else C[j] for j in range(k)])
            if np.allclose(newC, C): break
            C = newC
        inertia = ((X - C[lab]) ** 2).sum()
        if best is None or inertia < best[0]: best = (inertia, lab)
    return best[1]

def ari(a, b):
    from math import comb
    ct = pd.crosstab(a, b).values
    sc = sum(comb(int(n), 2) for n in ct.ravel())
    sa = sum(comb(int(n), 2) for n in ct.sum(1)); sb = sum(comb(int(n), 2) for n in ct.sum(0))
    e = sa * sb / comb(int(ct.sum()), 2); m = (sa + sb) / 2
    return (sc - e) / (m - e) if m != e else np.nan

def role_validation(ro):
    ro = ro.copy(); ro["opening_rate"] = ro.openings / ro.rounds
    out, desc = [], []
    for side, feats in [("T", ["awp_share", "opening_rate", "mean_mate_dist", "utility_per_round"]),
                        ("CT", ["awp_share", "anchor_share", "mean_mate_dist", "utility_per_round"])]:
        d = ro[ro.side == side].dropna(subset=feats)
        X = d[feats].values.astype(float); X = (X - X.mean(0)) / X.std(0)
        lab = kmeans(X, d.role.nunique())
        ct = pd.crosstab(d.role.values, lab)
        purity = ct.max(1).sum() / ct.values.sum()
        out.append({"side": side, "player_match_sides": len(d), "roles": d.role.nunique(), "features": "|".join(feats),
                    "adjusted_rand_index": round(ari(d.role.values, lab), 3), "cluster_purity": round(purity, 3)})
        desc.append(d.groupby("role")[feats + ["rounds"]].agg(["mean", "std"]).round(3).assign(side=side))
        log(f"  role validation {side}: ARI={out[-1]['adjusted_rand_index']}, purity={out[-1]['cluster_purity']}")
    dd = pd.concat(desc); dd.columns = ["_".join(c) if isinstance(c, tuple) and c[1] else c[0] for c in dd.columns]
    return pd.DataFrame(out), dd.reset_index()

# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", default="output"); ap.add_argument("--out", default="output_params")
    ap.add_argument("--esta", default=os.path.join("..", "cs_data", "esta")); ap.add_argument("--sample", type=int, default=0)
    ap.add_argument("--stage", default="all", choices=["all", "rounds", "agg", "context", "desc"],
                    help="run everything, or one stage (rounds -> agg -> context -> desc) on low-RAM machines")
    a = ap.parse_args(); os.makedirs(a.out, exist_ok=True)
    global LOG; LOG = open(os.path.join(a.out, f"cs_params_{a.stage}.log"), "w", encoding="utf-8")
    t0 = time.time(); out = lambda f: os.path.join(a.out, f)
    if a.stage in ("all", "rounds"):
        r, k, s, ro = load(a)
        log(f"Loaded {r.match_id.nunique()} matches, {r['map'].nunique()} maps, {r.groupby(['match_id','round']).ngroups} rounds, "
            f"{r.puuid.nunique()} players, {len(r)} player-rounds, {len(k)} kills, {len(s)} assists, "
            f"{int(r[['flashes_thrown','smokes_thrown','molotovs_thrown','he_thrown']].sum().sum())} grenades")
        log("Venue (matches):", r.drop_duplicates('match_id').venue.value_counts().to_dict())
        R = build_rounds(r, k, s); del r
        R.to_csv(out("cs_player_rounds.csv"), index=False); log(f"cs_player_rounds.csv {R.shape}")
        k.to_csv(out("cs_kills.csv"), index=False); s.to_csv(out("cs_assists.csv"), index=False)
        gcols = ["match_id", "map", "round", "round_no", "venue", "puuid", "player", "team", "side", "role", "flashes_thrown",
                 "smokes_thrown", "molotovs_thrown", "he_thrown", "grenades_thrown", "utility_damage", "enemies_flashed",
                 "enemy_flash_seconds", "teammates_flashed", "flash_assists", "util_assists"]
        R[gcols].to_csv(out("cs_grenades.csv"), index=False); log("kills / assists / grenades written")
        if a.stage == "rounds": log(f"Done in {time.time()-t0:.0f}s"); return
    else:
        R = pd.read_csv(out("cs_player_rounds.csv"), dtype={"puuid": str}, low_memory=False)
    P = ["puuid", "player"]
    if a.stage in ("all", "agg"):
        aggregate(R, P + ["match_id", "map", "venue", "team"]).to_csv(out("cs_player_match.csv"), index=False)
        aggregate(R, P + ["map"]).to_csv(out("cs_player_by_map.csv"), index=False)
        aggregate(R, P + ["side"]).to_csv(out("cs_player_by_side.csv"), index=False)
        aggregate(R, P + ["role", "side"]).to_csv(out("cs_player_by_role.csv"), index=False)
        aggregate(R, P).to_csv(out("cs_player_overall.csv"), index=False)
        aggregate(R, ["role", "side"]).to_csv(out("cs_role_totals.csv"), index=False)
        aggregate(R, ["own_buy", "opp_buy", "side"]).to_csv(out("cs_buy_matchup_totals.csv"), index=False)
        log("player / role / buy aggregates written")
    if a.stage in ("all", "context"):
        R["loss_streak_bin"] = pd.cut(R.loss_streak, [-1, 0, 1, 2, 99], labels=["0", "1", "2", "3+"]).astype(str)
        R["equipment_gap_bin"] = pd.cut(R.equipment_gap, [-1e9, -10000, -3000, 3000, 10000, 1e9],
                                        labels=["<-10k", "-10k..-3k", "-3k..3k", "3k..10k", ">10k"]).astype(str)
        ctx = []
        for c in ["buy_matchup", "own_buy", "pressure_round", "elimination_round", "loss_streak_bin", "pistol_round",
                  "overtime", "half", "venue", "equipment_gap_bin"]:
            t = aggregate(R, P + [c]).rename(columns={c: "context_value"}); t.insert(2, "context", c); ctx.append(t)
        pd.concat(ctx).to_csv(out("cs_player_by_context.csv"), index=False); log("context aggregates written")
    if a.stage in ("all", "desc"):
        descriptives(R, ["role", "side"]).to_csv(out("cs_role_descriptives.csv"), index=False)
        descriptives(R, ["own_buy", "side"]).to_csv(out("cs_buytype_descriptives.csv"), index=False)
        ro = pd.read_csv(os.path.join(a.inp, "cs_roles.csv"), dtype={"puuid": str})
        v, dd = role_validation(ro)
        v.to_csv(out("cs_role_validation.csv"), index=False); dd.to_csv(out("cs_role_behaviour.csv"), index=False)
        log("descriptives and role validation written")
    log(f"Done in {time.time()-t0:.0f}s")

if __name__ == "__main__":
    main()
