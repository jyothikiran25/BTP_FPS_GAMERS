"""
CS2 PARAMETERS — descriptive parameter framework on 1,988 professional CS2 maps (1,620 players).
No composite score, rating, verdict or ranking: only parameters (see CS2_PARAMETER_DICTIONARY.md).

Sources (CC-BY-4.0, no demo files needed):
  cs_data/hltv_cs2_meta/*.parquet                 blanchon/cs2_dataset_demo metadata: every kill (weapon, hit group,
                                                   headshot, distance, wallbang, through smoke, no-scope, attacker blind,
                                                   damage), every round, rosters
  cs_data/cs2_economy/full_player_round_economy.parquet   sneakyzero/cs2-pro-round-economy: money, spend, armor,
                                                   helmet, kit and freeze-time inventory of every player every round
  cs/output_hltv/hltv_rounds.csv                   player x round base table from cs_hltv_maps.py (trades, clutches,
                                                   first kills, plant, role labels AWPer / Entry / Rifler)
Not in this data (needs the raw .dem files): positions, view angles, shots fired, damage events, reaction time,
fire rate, utility thrown/damage, flash duration.

Run from cs/:  python cs2_params.py --stage build | agg | context | players | all  [--out output_cs2_params]
"""
import argparse, glob, json, os, re, time
from collections import defaultdict
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
META = os.path.join(HERE, "..", "cs_data", "hltv_cs2_meta")
ECON = os.path.join(HERE, "..", "cs_data", "cs2_economy", "full_player_round_economy.parquet")
BASE = os.path.join(HERE, "output_hltv", "hltv_rounds.csv")
TRADE_S = 5.0
PISTOL = {0, 12}; REG = 24; MATCH_POINT = 12; CLOSE = 10           # MR12
BUY_MAP = {"Full Eco": "eco", "Semi Eco": "eco", "Semi Buy": "force", "Full Buy": "full"}
BUY_LEVEL = {"eco": 0, "force": 1, "full": 2}

# ---- weapon names: kill-feed names (ak47) and inventory display names (AK-47) -> weapon, class
KILL_W = {"ak47": "AK-47", "m4a1": "M4A4", "m4a1_silencer": "M4A1-S", "m4a1_silencer_off": "M4A1-S", "awp": "AWP",
    "galilar": "Galil AR", "famas": "FAMAS", "aug": "AUG", "sg556": "SG 553", "ssg08": "SSG 08", "scar20": "SCAR-20",
    "g3sg1": "G3SG1", "glock": "Glock-18", "usp_silencer": "USP-S", "usp_silencer_off": "USP-S", "hkp2000": "P2000",
    "p250": "P250", "fiveseven": "Five-SeveN", "tec9": "Tec-9", "cz75a": "CZ75-Auto", "deagle": "Desert Eagle",
    "revolver": "R8 Revolver", "elite": "Dual Berettas", "mp9": "MP9", "mac10": "MAC-10", "mp7": "MP7", "mp5sd": "MP5-SD",
    "ump45": "UMP-45", "p90": "P90", "bizon": "PP-Bizon", "nova": "Nova", "xm1014": "XM1014", "mag7": "MAG-7",
    "sawedoff": "Sawed-Off", "m249": "M249", "negev": "Negev", "hegrenade": "HE Grenade", "inferno": "Molotov/Incendiary",
    "molotov": "Molotov/Incendiary", "incgrenade": "Molotov/Incendiary", "flashbang": "Flashbang", "smokegrenade": "Smoke Grenade",
    "decoy": "Decoy", "taser": "Zeus x27", "planted_c4": "C4", "world": "World"}
CLASS = {**{w: "Rifle" for w in ["AK-47", "M4A4", "M4A1-S", "Galil AR", "FAMAS", "AUG", "SG 553"]},
    **{w: "Sniper" for w in ["AWP", "SSG 08", "SCAR-20", "G3SG1"]},
    **{w: "Pistol" for w in ["Glock-18", "USP-S", "P2000", "P250", "Five-SeveN", "Tec-9", "CZ75-Auto", "Desert Eagle",
                             "R8 Revolver", "Dual Berettas"]},
    **{w: "SMG" for w in ["MP9", "MAC-10", "MP7", "MP5-SD", "UMP-45", "P90", "PP-Bizon"]},
    **{w: "Heavy" for w in ["Nova", "XM1014", "MAG-7", "Sawed-Off", "M249", "Negev"]},
    **{w: "Grenade" for w in ["HE Grenade", "Molotov/Incendiary", "Flashbang", "Smoke Grenade", "Decoy"]},
    "Zeus x27": "Zeus", "Knife": "Knife", "C4": "C4", "World": "World"}
INV = {"High Explosive Grenade": "HE Grenade", "HE Grenade": "HE Grenade", "Molotov": "Molotov/Incendiary",
       "Incendiary Grenade": "Molotov/Incendiary", "Flashbang": "Flashbang", "Smoke Grenade": "Smoke Grenade",
       "Decoy Grenade": "Decoy", "C4 Explosive": "C4", "Zeus x27": "Zeus x27", "M4A1-S": "M4A1-S", "M4A4": "M4A4",
       "SG 556": "SG 553", "SG 553": "SG 553", "USP-S": "USP-S", "R8 Revolver": "R8 Revolver"}
def kill_weapon(w):
    w = str(w).lower()
    if "knife" in w or w == "bayonet": return "Knife"
    return KILL_W.get(w, w)
def inv_weapon(w):
    if "Knife" in w or "Bayonet" in w or "Karambit" in w or "Daggers" in w: return "Knife"
    if w in INV: return INV[w]
    for v in CLASS:
        if w.replace(" ", "").lower() == v.replace(" ", "").lower(): return v
    return w
wclass = lambda w: CLASS.get(w, "Other")

def fix_id(x, roster):
    if x is None or (isinstance(x, float) and np.isnan(x)): return None
    best = min(roster, key=lambda s: abs(s - float(x)), default=None)
    return best if best is not None and abs(best - float(x)) < 64 else None

def log(*a):
    print(*a, flush=True); LOG.write(" ".join(map(str, a)) + "\n"); LOG.flush()

# ---------------------------------------------------------------- build kills with all fields
def build_kills():
    rows = []
    for f in sorted(glob.glob(os.path.join(META, "*.parquet"))):
        meta = pd.read_parquet(f, columns=["match_id", "map_index", "map_name", "event", "stars", "match_date",
                                           "match", "teams", "rounds", "kills"])
        for m in meta.itertuples():
            uid = f"{m.match_id}-{m.map_index}"
            tr = (m.match or {}).get("tick_rate") or 64
            roster = {int(p["steamid"]) for t in m.teams for p in t["players"]}
            rinfo = {int(r["round_num"]): r for r in m.rounds}
            byr = defaultdict(list)
            for k in m.kills:
                a, v = fix_id(k["attacker_steamid"], roster), fix_id(k["victim_steamid"], roster)
                if v is None: continue
                byr[int(k["round_num"])].append({**k, "a": a, "v": v, "ast": fix_id(k["assister_steamid"], roster)})
            for rn, ks in byr.items():
                r = rinfo.get(rn); fe = r["freeze_end"] if r else 0
                plant = r.get("bomb_plant") if r else None
                plant = plant if plant is not None and not (isinstance(plant, float) and np.isnan(plant)) else None
                for kn, k in enumerate(sorted(ks, key=lambda k: k["tick"])):
                    w = kill_weapon(k["weapon"])
                    rows.append({"kill_id": f"{uid}_{rn - 1}_{kn}", "event": m.event, "stars": m.stars,
                                 "t_s": (k["tick"] - fe) / tr, "t_since_plant_s": (k["tick"] - plant) / tr if plant and k["tick"] > plant else np.nan,
                                 "weapon_name": w, "weapon_class": wclass(w), "hitgroup": k.get("hitgroup"),
                                 "dmg_health": k.get("dmg_health"), "noscope": int(bool(k.get("noscope"))),
                                 "thru_smoke": int(bool(k.get("thrusmoke"))), "wallbang": int((k.get("penetrated") or 0) > 0),
                                 "penetrated": k.get("penetrated"), "attacker_blind": int(bool(k.get("attackerblind"))),
                                 "killer_name": k.get("attacker_name"), "victim_name": k.get("victim_name"),
                                 "assister": f"S{k['ast']}" if k["ast"] else ""})
    return pd.DataFrame(rows)

# ---------------------------------------------------------------- inventory per player-round
def build_inventory():
    e = pd.read_parquet(ECON, columns=["map_uid", "round_num", "steamid", "balance", "start_balance", "cash_spent_this_round",
                                       "armor_value", "has_helmet", "has_defuser", "round_start_equip_value",
                                       "current_equip_value", "inventory_json"])
    e["match_id"] = e.map_uid; e["round"] = e.round_num - 1; e["puuid"] = "S" + e.steamid.astype(str)
    prim, sec, util = [], [], defaultdict(list)
    UT = ["Flashbang", "Smoke Grenade", "HE Grenade", "Molotov/Incendiary", "Decoy"]
    for js in e.inventory_json.values:
        try: items = [inv_weapon(x) for x in json.loads(js)]
        except Exception: items = []
        p = next((x for x in items if wclass(x) in ("Rifle", "Sniper", "SMG", "Heavy")), "none")
        s = next((x for x in items if wclass(x) == "Pistol"), "none")
        prim.append(p); sec.append(s)
        for u in UT: util[u].append(items.count(u))
        util["Zeus"].append(int("Zeus x27" in items)); util["C4"].append(int("C4" in items))
    e["primary_weapon"] = prim; e["primary_class"] = [wclass(x) if x != "none" else "none" for x in prim]
    e["secondary_weapon"] = sec
    for u, c in [("Flashbang", "inv_flash"), ("Smoke Grenade", "inv_smoke"), ("HE Grenade", "inv_he"),
                 ("Molotov/Incendiary", "inv_molotov"), ("Decoy", "inv_decoy"), ("Zeus", "inv_zeus"), ("C4", "carried_bomb")]:
        e[c] = util[u]
    e["inv_grenades"] = e[["inv_flash", "inv_smoke", "inv_he", "inv_molotov", "inv_decoy"]].sum(axis=1)
    e["has_armor"] = (e.armor_value > 0).astype(int); e["has_helmet"] = e.has_helmet.astype(float).fillna(0).astype(int)
    e["has_defuser"] = e.has_defuser.astype(float).fillna(0).astype(int)
    return e.drop(columns=["map_uid", "round_num", "steamid", "inventory_json"]).rename(columns={
        "balance": "cash_left", "start_balance": "cash_before_buy", "cash_spent_this_round": "spent_econ",
        "round_start_equip_value": "equip_carried_in", "current_equip_value": "equip_freeze_end"})

# ---------------------------------------------------------------- per player-round parameters
def add_context(r):
    r = r.sort_values(["match_id", "team", "round"])
    tr = r.drop_duplicates(["match_id", "team", "round"])[["match_id", "team", "round", "won"]].copy()
    st = []
    for _, g in tr.groupby(["match_id", "team"], sort=False):
        n = 0
        for w in g.won.values: st.append(n); n = 0 if w == 1 else n + 1
    tr["loss_streak"] = st
    r = r.merge(tr.drop(columns="won"), on=["match_id", "team", "round"], how="left")
    r["round_no"] = r["round"] + 1
    r["pistol_round"] = r["round"].isin(PISTOL).astype(int); r["overtime"] = (r["round"] >= REG).astype(int)
    reg = r.overtime == 0
    r["own_match_point"] = (reg & (r.own_score == MATCH_POINT)).astype(int); r["opp_match_point"] = (reg & (r.opp_score == MATCH_POINT)).astype(int)
    r["close_score"] = ((r.own_score >= CLOSE) & (r.opp_score >= CLOSE)).astype(int)
    r["pressure_round"] = ((r.overtime + r.own_match_point + r.opp_match_point + r.close_score) > 0).astype(int)
    r["elimination_round"] = ((r.opp_match_point == 1) | (r.overtime == 1)).astype(int)
    r["own_buy"] = np.where(r.pistol_round == 1, "pistol", r.own_buy_hltv.map(BUY_MAP))
    r["opp_buy"] = np.where(r.pistol_round == 1, "pistol", r.opp_buy_hltv.map(BUY_MAP))
    lo, le = r.own_buy.map(BUY_LEVEL), r.opp_buy.map(BUY_LEVEL)
    r["buy_matchup"] = np.select([r.pistol_round == 1, lo > le, lo < le, lo == le], ["pistol", "advantage", "disadvantage", "even"], "unknown")
    r["equipment_gap"] = r.own_team_loadout - r.opp_team_loadout; r["score_diff"] = r.own_score - r.opp_score
    r["half"] = np.select([r["round"] < 12, r["round"] < REG], ["first", "second"], "overtime")
    r["tier"] = np.where(r.stars >= 1, "starred", "unstarred")
    return r

def kill_features(K):
    """Per kill: killer/victim situation, trade flags, buckets (one row per kill)."""
    K = K.sort_values(["match_id", "round", "t_ms"]).copy()
    K["enemy"] = (K.friendly == 0) & (K.killer != "")
    atk = K.killer_team == K.atk_team
    K["killer_side"] = np.where(atk, "attack", "defense")
    K["killer_alive"] = np.where(atk, K.alive_atk, K.alive_def); K["victim_alive"] = np.where(atk, K.alive_def, K.alive_atk)
    K["situation"] = K.killer_alive.astype(str) + "v" + K.victim_alive.astype(str)
    K["first_kill_of_round"] = (K.groupby(["match_id", "round"]).cumcount() == 0).astype(int)
    K["t_bucket"] = pd.cut(K.t_s, [-1, 20, 40, 60, 80, 1e9], labels=["0-20s", "20-40s", "40-60s", "60-80s", "80s+"]).astype(str)
    K["dist_bucket"] = pd.cut(K.distance, [-1, 5, 10, 20, 30, 1e9], labels=["<5", "5-10", "10-20", "20-30", "30+"]).astype(str)
    K["killer_won_round"] = (K.winner == K.killer_team).astype(int)
    # trades: killer of this kill died to the victim's team within 5 s; this kill avenged a teammate
    t_ms = TRADE_S * 1000
    got, trade = np.zeros(len(K), int), np.zeros(len(K), int)
    for _, g in K[K.enemy].groupby(["match_id", "round"]):
        idx, kl, vc, tm, kt, vt = g.index.values, g.killer.values, g.victim.values, g.t_ms.values, g.killer_team.values, g.victim_team.values
        for i in range(len(g)):
            for j in range(i + 1, len(g)):
                if tm[j] - tm[i] > t_ms: break
                if vc[j] == kl[i] and kt[j] == vt[i]: got[K.index.get_loc(idx[i])] = 1
            for j in range(i - 1, -1, -1):
                if tm[i] - tm[j] > t_ms: break
                if kl[j] == vc[i] and vt[j] == kt[i]: trade[K.index.get_loc(idx[i])] = 1; break
    K["got_traded"] = got; K["is_trade"] = trade
    return K

def per_round_from_kills(K):
    e = K[K.enemy].copy()
    for c in ["Rifle", "Sniper", "Pistol", "SMG", "Heavy", "Grenade", "Knife", "Zeus"]:
        e[f"k_{c.lower()}"] = (e.weapon_class == c).astype(int)
    e["k_awp"] = (e.weapon_name == "AWP").astype(int)
    hg = e.hitgroup.fillna("unknown").str.lower()
    e["k_head"] = (hg == "head").astype(int); e["k_chest_stomach"] = hg.isin(["chest", "stomach", "neck"]).astype(int)
    e["k_limb"] = hg.str.contains("arm|leg").astype(int)
    e["k_long"] = (e.distance >= 20).astype(int); e["k_close"] = (e.distance < 5).astype(int)
    e["k_outnumbered"] = (e.killer_alive < e.victim_alive).astype(int); e["k_postplant"] = e.planted_before
    e["k_dist"] = e.distance; e["k_t"] = e.t_s
    key = ["match_id", "round"]
    g = e.assign(puuid=e.killer).groupby(key + ["puuid"])
    A = g.agg(hs_kills=("headshot", "sum"), rifle_kills=("k_rifle", "sum"), sniper_kills=("k_sniper", "sum"), awp_kills=("k_awp", "sum"),
              pistol_kills=("k_pistol", "sum"), smg_kills=("k_smg", "sum"), heavy_kills=("k_heavy", "sum"), grenade_kills=("k_grenade", "sum"),
              knife_kills=("k_knife", "sum"), zeus_kills=("k_zeus", "sum"), wallbang_kills=("wallbang", "sum"), smoke_kills=("thru_smoke", "sum"),
              noscope_kills=("noscope", "sum"), blind_kills=("attacker_blind", "sum"), head_hit_kills=("k_head", "sum"),
              body_hit_kills=("k_chest_stomach", "sum"), limb_hit_kills=("k_limb", "sum"), long_range_kills=("k_long", "sum"),
              close_range_kills=("k_close", "sum"), outnumbered_kills=("k_outnumbered", "sum"), trade_kills=("is_trade", "sum"),
              kills_then_traded=("got_traded", "sum"), kill_distance_sum=("k_dist", "sum"), kill_time_sum_s=("k_t", "sum"),
              first_kill_time_s=("k_t", "min"))
    gv = e.assign(puuid=e.victim).groupby(key + ["puuid"])
    B = gv.agg(deaths_hs=("headshot", "sum"), deaths_to_awp=("k_awp", "sum"), deaths_to_rifle=("k_rifle", "sum"),
               deaths_to_pistol=("k_pistol", "sum"), deaths_to_smg=("k_smg", "sum"), deaths_to_grenade=("k_grenade", "sum"),
               deaths_to_wallbang=("wallbang", "sum"), deaths_thru_smoke=("thru_smoke", "sum"), deaths_to_blind_killer=("attacker_blind", "sum"),
               deaths_long_range=("k_long", "sum"), deaths_close_range=("k_close", "sum"), deaths_postplant=("k_postplant", "sum"),
               deaths_traded_k=("got_traded", "sum"), death_distance_sum=("k_dist", "sum"), death_time_s=("k_t", "min"))
    return A.join(B, how="outer").reset_index()

COUNT_EXTRA = ["hs_kills", "rifle_kills", "sniper_kills", "awp_kills", "pistol_kills", "smg_kills", "heavy_kills", "grenade_kills",
    "knife_kills", "zeus_kills", "wallbang_kills", "smoke_kills", "noscope_kills", "blind_kills", "head_hit_kills", "body_hit_kills",
    "limb_hit_kills", "long_range_kills", "close_range_kills", "outnumbered_kills", "trade_kills", "kills_then_traded",
    "kill_distance_sum", "kill_time_sum_s", "deaths_hs", "deaths_to_awp", "deaths_to_rifle", "deaths_to_pistol", "deaths_to_smg",
    "deaths_to_grenade", "deaths_to_wallbang", "deaths_thru_smoke", "deaths_to_blind_killer", "deaths_long_range",
    "deaths_close_range", "deaths_postplant", "death_distance_sum"]

def build(a):
    log("reading base rounds, kills, inventory ...")
    R = pd.read_csv(BASE, dtype={"puuid": str, "steam_id": str}, low_memory=False)
    R = R.drop(columns=[c for c in ["damage", "bodyshots", "legshots", "util_assists", "postplant_util_assists", "anchor",
                                    "match_util_casts", "ult_used", "agent", "steam_id"] if c in R])
    K0 = pd.read_csv(os.path.join(HERE, "output_hltv", "hltv_kills.csv"), dtype={"killer": str, "victim": str}, low_memory=False)
    K0 = K0.drop(columns=["bearing_kv", "killer_view", "victim_view"]); K0["killer"] = K0.killer.fillna("")
    X = build_kills(); K = K0.merge(X, on="kill_id", how="left")
    log(f"kills: {len(K)} ({K.weapon_name.notna().mean():.1%} matched to full kill fields)")
    K = kill_features(K)
    inv = build_inventory()
    R = R.merge(inv, on=["match_id", "round", "puuid"], how="left")
    log(f"inventory matched for {R.primary_weapon.notna().mean():.1%} of player-rounds")
    pk = per_round_from_kills(K)
    R = R.merge(pk, on=["match_id", "round", "puuid"], how="left")
    for c in COUNT_EXTRA: R[c] = R[c].fillna(0)
    R = add_context(R)
    R["kast"] = ((R.kills > 0) | (R.assists > 0) | (R.survived == 1) | (R.death_traded == 1)).astype(int)
    R["opening_duel"] = ((R.first_kill == 1) | (R.first_death == 1)).astype(int)
    for n, c in [(2, "kills_2k_plus"), (3, "kills_3k_plus"), (4, "kills_4k_plus"), (5, "ace")]: R[c] = (R.kills >= n).astype(int)
    R["clutch_round"] = (R.clutch_vs > 0).astype(int); R["clutch_won"] = ((R.clutch_vs > 0) & (R.won == 1)).astype(int)
    R["clutch_1v1"] = (R.clutch_vs == 1).astype(int); R["clutch_1v2"] = (R.clutch_vs == 2).astype(int); R["clutch_1v3plus"] = (R.clutch_vs >= 3).astype(int)
    R["weapon_saved"] = ((R.won == 0) & (R.survived == 1)).astype(int); R["value_saved"] = np.where(R.weapon_saved == 1, R.loadout_value, 0)
    R["has_primary"] = (R.primary_weapon.fillna("none") != "none").astype(int)
    R["bought_primary"] = ((R.has_primary == 1) & (R.spent > 0)).astype(int)
    latest = R.sort_values("game_start").groupby("puuid").player.last(); R["player"] = R.puuid.map(latest)
    R.to_csv(os.path.join(a.out, "cs2_player_rounds.csv"), index=False)
    K.to_csv(os.path.join(a.out, "cs2_kills.csv"), index=False)
    log(f"cs2_player_rounds.csv {R.shape}; {R.match_id.nunique()} maps, {R.groupby(['match_id','round']).ngroups} rounds, "
        f"{R.puuid.nunique()} players, {R.event.nunique()} events; cs2_kills.csv {K.shape}")

# ---------------------------------------------------------------- aggregation
COUNTS = ["won", "kills", "deaths", "assists", "trades", "survived", "death_traded", "kast", "first_kill", "first_death", "opening_duel",
    "fd_traded", "headshots", "kills_2k_plus", "kills_3k_plus", "kills_4k_plus", "ace", "clutch_round", "clutch_won", "clutch_kills",
    "clutch_1v1", "clutch_1v2", "clutch_1v3plus", "planted_spike", "defused_spike", "kills_before_plant", "postplant_kills",
    "alive_mid_round", "spent", "loadout_value", "cash_before_buy", "cash_left", "weapon_saved", "value_saved", "had_awp",
    "has_primary", "bought_primary", "has_armor", "has_helmet", "has_defuser", "inv_flash", "inv_smoke", "inv_he", "inv_molotov",
    "inv_decoy", "inv_zeus", "inv_grenades", "carried_bomb"] + COUNT_EXTRA
def aggregate(R, by):
    need = list(dict.fromkeys(by + ["match_id", "planted", "alive_at_plant"] + COUNTS + ["own_team_loadout", "opp_team_loadout", "equipment_gap"]))
    x = R[need].copy(); x["alive_at_plant"] = x.alive_at_plant.fillna(0)
    g = x.groupby(by, dropna=False); o = g[COUNTS].sum()
    o.insert(0, "rounds", g.size()); o.insert(1, "matches", g.match_id.nunique())
    o = o.join(g[["own_team_loadout", "opp_team_loadout", "equipment_gap"]].mean().add_prefix("mean_"))
    o["planted_rounds"] = g.planted.sum(); ap_ = g.alive_at_plant.sum()
    rp = o.rounds; pct = lambda a, b: 100 * a / b.where(b > 0)
    o["alive_at_plant_%"] = pct(ap_, o.planted_rounds)
    o["win_%"] = pct(o.won, rp); o["kills_per_round"] = o.kills / rp; o["deaths_per_round"] = o.deaths / rp; o["assists_per_round"] = o.assists / rp
    o["kd_diff"] = o.kills - o.deaths; o["kast_%"] = pct(o.kast, rp); o["survival_%"] = pct(o.survived, rp)
    o["hs_kill_%"] = pct(o.hs_kills, o.kills); o["opening_duel_rate_%"] = pct(o.opening_duel, rp); o["opening_duel_win_%"] = pct(o.first_kill, o.opening_duel)
    o["trade_kill_%"] = pct(o.trade_kills, o.kills); o["traded_death_%"] = pct(o.death_traded, o.deaths); o["kills_then_traded_%"] = pct(o.kills_then_traded, o.kills)
    o["2k_plus_rate_%"] = pct(o.kills_2k_plus, rp); o["3k_plus_rate_%"] = pct(o.kills_3k_plus, rp); o["clutch_win_%"] = pct(o.clutch_won, o.clutch_round)
    for c in ["rifle", "sniper", "awp", "pistol", "smg", "heavy", "grenade", "knife"]: o[f"{c}_kill_share_%"] = pct(o[f"{c}_kills"], o.kills)
    for c in ["wallbang", "smoke", "noscope", "blind", "long_range", "close_range", "outnumbered"]: o[f"{c}_kill_%"] = pct(o[f"{c}_kills"], o.kills)
    o["head_hit_kill_%"] = pct(o.head_hit_kills, o.kills); o["body_hit_kill_%"] = pct(o.body_hit_kills, o.kills); o["limb_hit_kill_%"] = pct(o.limb_hit_kills, o.kills)
    o["mean_kill_distance"] = o.kill_distance_sum / o.kills.where(o.kills > 0); o["mean_kill_time_s"] = o.kill_time_sum_s / o.kills.where(o.kills > 0)
    o["mean_death_distance"] = o.death_distance_sum / o.deaths.where(o.deaths > 0)
    for c in ["hs", "to_awp", "to_rifle", "to_pistol", "to_smg", "to_grenade", "to_wallbang", "thru_smoke", "to_blind_killer", "long_range", "close_range", "postplant"]:
        o[f"deaths_{c}_%"] = pct(o[f"deaths_{c}"], o.deaths)
    o["mean_spent"] = o.spent / rp; o["mean_loadout"] = o.loadout_value / rp; o["mean_cash_before_buy"] = o.cash_before_buy / rp
    o["mean_cash_left"] = o.cash_left / rp; o["spent_share_%"] = pct(o.spent, o.cash_before_buy)
    o["save_rate_%"] = pct(o.weapon_saved, rp - o.won); o["kills_per_1000_spent"] = 1000 * o.kills / o.spent.where(o.spent > 0)
    o["awp_round_%"] = pct(o.had_awp, rp); o["primary_round_%"] = pct(o.has_primary, rp); o["helmet_round_%"] = pct(o.has_helmet, rp)
    o["armor_round_%"] = pct(o.has_armor, rp); o["kit_round_%"] = pct(o.has_defuser, rp); o["grenades_carried_per_round"] = o.inv_grenades / rp
    for c in ["flash", "smoke", "he", "molotov", "decoy"]: o[f"{c}_carried_per_round"] = o[f"inv_{c}"] / rp
    return o.reset_index()

def weapon_tables(R, K, out):
    e = K[K.enemy]
    kw = e.groupby(["killer", "weapon_name", "weapon_class"]).agg(kills=("kill_id", "size"), hs_kills=("headshot", "sum"),
        wallbang_kills=("wallbang", "sum"), smoke_kills=("thru_smoke", "sum"), noscope_kills=("noscope", "sum"),
        opening_kills=("first_kill_of_round", "sum"), mean_distance=("distance", "mean"), mean_kill_time_s=("t_s", "mean"),
        trade_kills=("is_trade", "sum"), kills_then_traded=("got_traded", "sum")).reset_index().rename(columns={"killer": "puuid"})
    dw = e.groupby(["victim", "weapon_name"]).agg(deaths_to=("kill_id", "size"), deaths_to_hs=("headshot", "sum")).reset_index().rename(columns={"victim": "puuid"})
    cw = R.groupby(["puuid", "primary_weapon"]).agg(rounds_carried=("round", "size"), kills_in_those_rounds=("kills", "sum"),
        won_rounds=("won", "sum")).reset_index().rename(columns={"primary_weapon": "weapon_name"})
    W = cw.merge(kw, on=["puuid", "weapon_name"], how="outer").merge(dw, on=["puuid", "weapon_name"], how="outer")
    W["weapon_class"] = W.weapon_name.map(wclass)
    for c in ["rounds_carried", "kills_in_those_rounds", "won_rounds", "kills", "hs_kills", "wallbang_kills", "smoke_kills", "noscope_kills",
              "opening_kills", "trade_kills", "kills_then_traded", "deaths_to", "deaths_to_hs"]: W[c] = W[c].fillna(0)
    W["hs_kill_%"] = 100 * W.hs_kills / W.kills.where(W.kills > 0)
    W["kills_per_round_carried"] = W.kills / W.rounds_carried.where(W.rounds_carried > 0)
    tot = R.groupby("puuid").size(); W["carry_share_%"] = 100 * W.rounds_carried / W.puuid.map(tot)
    W["player"] = W.puuid.map(R.groupby("puuid").player.last())
    W.to_csv(os.path.join(out, "cs2_player_weapons.csv"), index=False)
    # how a player kills / dies: situation, time, distance, hit group
    e = e.assign(situation_victim=e.victim_alive.astype(str) + "v" + e.killer_alive.astype(str))
    rows = []
    for col in ["situation", "t_bucket", "dist_bucket", "hitgroup", "weapon_class"]:
        k = e.groupby(["killer", col]).size().rename("kills").reset_index().rename(columns={"killer": "puuid", col: "value"})
        dcol = "situation_victim" if col == "situation" else col
        d = e.groupby(["victim", dcol]).size().rename("deaths").reset_index().rename(columns={"victim": "puuid", dcol: "value"})
        t = k.merge(d, on=["puuid", "value"], how="outer").fillna({"kills": 0, "deaths": 0}); t.insert(1, "dimension", col); rows.append(t)
    H = pd.concat(rows); H["player"] = H.puuid.map(R.groupby("puuid").player.last())
    H.to_csv(os.path.join(out, "cs2_player_kill_patterns.csv"), index=False)

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default=os.path.join(HERE, "output_cs2_params"))
    ap.add_argument("--stage", default="all", choices=["all", "build", "agg", "context", "players"])
    a = ap.parse_args(); os.makedirs(a.out, exist_ok=True)
    global LOG; LOG = open(os.path.join(a.out, f"cs2_params_{a.stage}.log"), "w", encoding="utf-8"); t0 = time.time()
    if a.stage in ("all", "build"): build(a)
    if a.stage in ("all", "agg", "context"):
        R = pd.read_csv(os.path.join(a.out, "cs2_player_rounds.csv"), dtype={"puuid": str}, low_memory=False); P = ["puuid", "player"]
        if a.stage in ("all", "agg"):
            aggregate(R, P).to_csv(os.path.join(a.out, "cs2_player_overall.csv"), index=False)
            aggregate(R, P + ["match_id", "map", "event", "team"]).to_csv(os.path.join(a.out, "cs2_player_match.csv"), index=False)
            aggregate(R, P + ["map"]).to_csv(os.path.join(a.out, "cs2_player_by_map.csv"), index=False)
            aggregate(R, P + ["side"]).to_csv(os.path.join(a.out, "cs2_player_by_side.csv"), index=False)
            aggregate(R, P + ["role", "side"]).to_csv(os.path.join(a.out, "cs2_player_by_role.csv"), index=False)
            aggregate(R, ["role", "side"]).to_csv(os.path.join(a.out, "cs2_role_totals.csv"), index=False)
            aggregate(R, ["own_buy", "opp_buy", "side"]).to_csv(os.path.join(a.out, "cs2_buy_matchup_totals.csv"), index=False)
            K = pd.read_csv(os.path.join(a.out, "cs2_kills.csv"), dtype={"killer": str, "victim": str}, low_memory=False)
            K["killer"] = K.killer.fillna(""); weapon_tables(R, K, a.out); log("player, weapon and kill-pattern tables written")
        if a.stage in ("all", "context"):
            R["loss_streak_bin"] = pd.cut(R.loss_streak, [-1, 0, 1, 2, 99], labels=["0", "1", "2", "3+"]).astype(str)
            R["equipment_gap_bin"] = pd.cut(R.equipment_gap, [-1e9, -10000, -3000, 3000, 10000, 1e9], labels=["<-10k", "-10k..-3k", "-3k..3k", "3k..10k", ">10k"]).astype(str)
            ctx = []
            for c in ["buy_matchup", "own_buy", "pressure_round", "elimination_round", "loss_streak_bin", "pistol_round", "overtime", "half", "tier", "equipment_gap_bin", "primary_class"]:
                t = aggregate(R, P + [c]).rename(columns={c: "context_value"}); t.insert(2, "context", c); ctx.append(t)
            pd.concat(ctx).to_csv(os.path.join(a.out, "cs2_player_by_context.csv"), index=False); log("context table written")
    log(f"Done in {time.time()-t0:.0f}s")

if __name__ == "__main__":
    main()
