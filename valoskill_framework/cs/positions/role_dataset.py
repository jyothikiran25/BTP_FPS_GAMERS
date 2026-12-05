"""
role_dataset.py - classify CS2 pro players into roles from behaviour (positions, relative positions, weapons,
utility, opening duels, trades, contextual kills, fire rate, loadout) and build a role dataset.

Roles (per player x map x side, then per player):
  T side : AWPer, Entry Fragger, Lurker, Support
  CT side: AWPer, Anchor, Support
  IGL    : not observable in match data (strategy calls are voice comms). Filled only from an optional list
           igl_list.csv (column: player) placed in the output folder.

Rule labels (thresholds as in cs_extract.py / ESTA work, CS2-role literature):
  AWPer   team's main AWP holder, AWP in hand in >= 40 % of rounds (one per team side)
  Entry   (T) most opening duels on the team and >= 25 % of the team's openings  -> creates space
  Lurker  (T) largest mean distance to nearest teammate in the first 60 s, >= 1.25 x team median
  Anchor  (CT) in a bomb zone >= 50 % of the time 15-35 s into the round
  Support everyone else (utility, trades, refrags)
Validation: k-means on standardised behaviour features per side; silhouette, adjusted Rand index and
purity against the rule labels (as in Zhou 2025, Valorant role clustering; CS2 role-classification work).

Run (resumable): python role_dataset.py --out <valoskill_cs2_positions> [--budget 140]
Outputs (in <out>/roles/): role_features_player_map_side.csv, player_roles.csv, role_profiles.csv,
role_validation.csv, ROLE_DATASET_README.md
"""
import argparse, glob, os, time
import numpy as np, pandas as pd

VERSION = "r2"
AWP_MIN, ENTRY_MIN, LURK_FACTOR, ANCHOR_MIN = 0.40, 0.25, 1.25, 0.50
EARLY_S, ANCHOR_T = 60.0, (15.0, 35.0)
SUPPORT_SPLIT = 0.25         # support_score >= this (z units) = utility support; below = flex rifler
SITE_R = 700.0               # units from a bombsite centre = "on site" (as cs_extract ANCHOR_RADIUS)
SIDE = {"T": "attack", "CT": "defense"}

def nearest(pos):
    pos = pos.reset_index(drop=True); md = np.full(len(pos), np.nan); ed = np.full(len(pos), np.nan)
    ix = np.where(pos.is_alive.astype(bool).to_numpy())[0]
    t = pos.tick.to_numpy()[ix]; x = pos.X.to_numpy(float)[ix]; y = pos.Y.to_numpy(float)[ix]; sd = pos.side.to_numpy()[ix]
    o = np.argsort(t, kind="stable"); ix, t, x, y, sd = ix[o], t[o], x[o], y[o], sd[o]
    cuts = np.flatnonzero(np.diff(t)) + 1
    for lo, hi in zip(np.r_[0, cuts], np.r_[cuts, len(t)]):
        xx, yy, ss = x[lo:hi], y[lo:hi], sd[lo:hi]
        d = np.hypot(xx[:, None] - xx[None, :], yy[:, None] - yy[None, :]); np.fill_diagonal(d, np.inf)
        same = ss[:, None] == ss[None, :]
        a = np.where(same, d, np.inf).min(1); b = np.where(~same, d, np.inf).min(1)
        md[ix[lo:hi]] = np.where(np.isfinite(a), a, np.nan); ed[ix[lo:hi]] = np.where(np.isfinite(b), b, np.nan)
    pos["mate_dist"] = md; pos["enemy_dist"] = ed
    return pos

def map_features(d, uid, RO):
    rd = lambda n: pd.read_parquet(os.path.join(d, n + ".parquet")) if os.path.exists(os.path.join(d, n + ".parquet")) else pd.DataFrame()
    pos = rd("positions")
    if pos.empty: return pd.DataFrame()
    pos = nearest(pos[pos.side.isin(["T", "CT"])])
    al = pos[pos.is_alive.astype(bool)].copy()
    al["awp"] = al.active_weapon_name.astype(str).str.upper().str.contains("AWP")
    # bombsite centres from this map's own samples in the "BombsiteA"/"BombsiteB" places; site presence = within SITE_R
    pl = pos.last_place_name.astype(str)
    cen = {c: (pos.X[pl == f"Bombsite{c}"].median(), pos.Y[pl == f"Bombsite{c}"].median()) for c in "AB" if (pl == f"Bombsite{c}").sum() > 20}
    dist = {c: np.hypot(al.X - cx, al.Y - cy) for c, (cx, cy) in cen.items()}
    if dist:
        dd = pd.DataFrame(dist); near = dd.idxmin(axis=1); al["site_dist"] = dd.min(axis=1)
        al["site"] = np.where(al.site_dist <= SITE_R, near, None); al["on_site"] = al.site_dist <= SITE_R
    else:
        al["site"] = None; al["on_site"] = False; al["site_dist"] = np.nan
    early = al[al.t_s <= EARLY_S]
    # closest-to-enemy: per round, which player of each side had the smallest mean enemy distance 5-40 s in
    w = al[(al.t_s >= 5) & (al.t_s <= 40)].groupby(["round", "side", "steamid"]).enemy_dist.mean().reset_index()
    w["front"] = w.groupby(["round", "side"]).enemy_dist.rank(method="min") == 1
    front = w.groupby(["steamid", "side"]).front.mean()
    anc = al[(al.t_s >= ANCHOR_T[0]) & (al.t_s <= ANCHOR_T[1])]
    g = al.groupby(["steamid", "side"]); ge = early.groupby(["steamid", "side"]); ga = anc.groupby(["steamid", "side"])
    F = pd.DataFrame({
        "pos_rounds": g["round"].nunique(),
        "awp_round_share": al[al.awp].groupby(["steamid", "side"])["round"].nunique() / g["round"].nunique(),
        "scoped_pct": 100 * g.is_scoped.mean() if "is_scoped" in al else np.nan,
        "mean_mate_dist_early": ge.mate_dist.mean(), "mean_enemy_dist_early": ge.enemy_dist.mean(),
        "isolated_pct_early": 100 * ge.mate_dist.apply(lambda s: (s > 1000).mean()),
        "front_line_share": front,
        "bombzone_pct_15_35s": 100 * ga.on_site.mean(),
        "median_site_dist_15_35s": ga.site_dist.median(),
        "mean_speed": g.speed.mean(), "moving_pct": 100 * g.speed.apply(lambda s: (s > 110).mean()),
        "alive_time_per_round_s": g.size() / g["round"].nunique() * al.groupby("round").t_s.apply(lambda s: np.median(np.diff(np.unique(s))) if s.nunique() > 1 else 0.25).median(),
    })
    st = anc.dropna(subset=["site"]).groupby(["steamid", "side", "round"]).site.agg(lambda s: s.mode().iat[0]).reset_index()
    if len(st):
        F["main_site"] = st.groupby(["steamid", "side"]).site.agg(lambda s: s.mode().iat[0])
        F["site_consistency_pct"] = 100 * st.groupby(["steamid", "side"]).site.agg(lambda s: (s == s.mode().iat[0]).mean())
    F["name"] = pos.groupby("steamid").name.last().reindex(F.index.get_level_values(0)).values
    side_of = pos.drop_duplicates(["round", "steamid"]).set_index(["round", "steamid"]).side
    # utility thrown
    gr = rd("grenades")
    if len(gr):
        gr = gr[gr.thrower.notna()].copy(); gr["side"] = [side_of.get((r, s)) for r, s in zip(gr["round"], gr.thrower)]
        for k, c in [("Flash", "flashes"), ("Smoke", "smokes"), ("Molotov", "molotovs"), ("HE", "hes")]:
            F[c + "_per_round"] = gr[gr.grenade == k].groupby(["thrower", "side"]).size().rename_axis(["steamid", "side"]) / F.pos_rounds
        F["utility_per_round"] = gr.groupby(["thrower", "side"]).size().rename_axis(["steamid", "side"]) / F.pos_rounds
    # shots
    sh = rd("shots")
    if len(sh) and "hit" in sh:
        sh["side"] = [side_of.get((r, s)) for r, s in zip(sh["round"], sh.steamid)]
        gs = sh.groupby(["steamid", "side"])
        F["shots_per_round"] = gs.size() / F.pos_rounds; F["accuracy_pct"] = 100 * gs.hit.mean()
        F["first_bullet_acc_pct"] = 100 * sh[sh.first_bullet == 1].groupby(["steamid", "side"]).hit.mean()
        F["moving_shot_pct"] = 100 * gs.moving.mean()
        F["head_hit_pct"] = 100 * sh[sh.hit == 1].groupby(["steamid", "side"]).head_hit.mean()
    # duels
    du = rd("duels")
    if len(du):
        du["side"] = [side_of.get((r, s)) for r, s in zip(du["round"], du.killer)]
        gd = du.groupby(["killer", "side"])
        for c, n in [("fire_rate_per_s", "fire_rate"), ("target_acquisition_s", "target_acquisition_s"), ("retaliation_s", "retaliation_s"),
                     ("time_to_kill_s", "time_to_kill_s"), ("crosshair_error_at_first_shot_deg", "crosshair_error_deg")]:
            if c in du: F["median_" + n] = gd[c].median().rename_axis(["steamid", "side"])
    # kill context (contextual kills, weapons, deaths)
    kc = rd("kill_context")
    if len(kc):
        kc["side"] = [side_of.get((r, s)) for r, s in zip(kc["round"], kc.killer)]
        kc["vside"] = [side_of.get((r, s)) for r, s in zip(kc["round"], kc.victim)]
        k = kc.assign(outnum=kc.killer_team_alive < kc.victim_team_alive, iso=kc.killer_mates_within_1000 == 0,
                      awpk=kc.weapon_name.astype(str).str.contains("awp"), longk=kc.distance >= 1500,
                      flashk=kc.victim_flashed == 1).groupby(["killer", "side"])
        K = pd.DataFrame({"kills": k.size(), "outnumbered_kill_pct": 100 * k.outnum.mean(), "blindside_kill_pct": 100 * k.victim_blindsided.mean(),
                          "isolated_kill_pct": 100 * k.iso.mean(), "awp_kill_share_pct": 100 * k.awpk.mean(), "long_range_kill_pct": 100 * k.longk.mean(),
                          "kill_on_flashed_pct": 100 * k.flashk.mean(), "mean_kill_distance": k.distance.mean(),
                          "best_weapon": k.weapon_name.agg(lambda s: s.mode().iat[0])}).rename_axis(["steamid", "side"])
        v = kc.groupby(["victim", "vside"])
        V = pd.DataFrame({"deaths_isolated_pct": 100 * v.victim_mates_within_1000.apply(lambda x: (x == 0).mean()),
                          "deaths_blindsided_pct": 100 * v.victim_blindsided.mean()}).rename_axis(["steamid", "side"])
        F = F.join(K).join(V)
    # round objectives (opening duels, trades, assists, clutch, plant, economy)
    ro = RO.get(uid)
    if ro is not None and len(ro):
        ro = ro.assign(side=ro.side.map({"attack": "T", "defense": "CT"}))
        gr_ = ro.groupby(["puuid", "side"])
        O = pd.DataFrame({"rounds": gr_.size(), "team": gr_.team.agg(lambda s: s.mode().iat[0]),
                          "kills_per_round": gr_.kills.mean(), "deaths_per_round": gr_.deaths.mean(), "assists_per_round": gr_.assists.mean(),
                          "kast_pct": 100 * gr_.kast.mean(), "opening_duels": gr_.opening_duel.sum(), "opening_rate_pct": 100 * gr_.opening_duel.mean(),
                          "opening_win_pct": 100 * gr_.first_kill.sum() / gr_.opening_duel.sum().replace(0, np.nan),
                          "trade_kills_per_round": gr_.trades.mean(), "traded_death_pct": 100 * gr_.death_traded.sum() / gr_.deaths.sum().replace(0, np.nan),
                          "clutch_rounds": gr_.clutch_round.sum(), "plants": gr_.planted_spike.sum(), "defuses": gr_.defused_spike.sum(),
                          "kills_before_plant_per_round": gr_.kills_before_plant.mean(), "postplant_kills_per_round": gr_.postplant_kills.mean(),
                          "mean_spent": gr_.spent.mean(), "mean_loadout": gr_.loadout_value.mean(),
                          "main_primary": gr_.primary_weapon.agg(lambda s: s[s != "none"].mode().iat[0] if (s != "none").any() else "none"),
                          "won_pct": 100 * gr_.won.mean()}).rename_axis(["steamid", "side"])
        F = F.join(O, how="outer")
    F = F.reset_index(); F.insert(0, "map_uid", uid)
    return F

def label_roles(D):
    D = D.copy(); D["role_rule"] = None
    for (m, team, side), g in D.groupby(["map_uid", "team", "side"]):
        idx = list(g.index)
        aw = g.awp_round_share.fillna(0)
        awper = aw.idxmax() if len(aw) and aw.max() >= AWP_MIN else None
        if awper is not None: D.loc[awper, "role_rule"] = "AWPer"
        rest = [i for i in idx if i != awper]
        if side == "T" and rest:
            op = D.loc[rest, "opening_duels"].fillna(0); tot = D.loc[idx, "opening_duels"].fillna(0).sum()
            e = op.idxmax()
            if tot > 0 and op.max() / tot >= ENTRY_MIN: D.loc[e, "role_rule"] = "Entry Fragger"; rest = [i for i in rest if i != e]
            if rest:
                md = D.loc[rest, "mean_mate_dist_early"]; med = D.loc[idx, "mean_mate_dist_early"].median()
                if md.notna().any() and md.max() >= LURK_FACTOR * med: l = md.idxmax(); D.loc[l, "role_rule"] = "Lurker"; rest = [i for i in rest if i != l]
        if side == "CT":
            for i in rest:
                if (D.loc[i, "bombzone_pct_15_35s"] or 0) >= 100 * ANCHOR_MIN: D.loc[i, "role_rule"] = "Anchor"
        for i in rest:
            if D.loc[i, "role_rule"] is None: D.loc[i, "role_rule"] = "Support"
    return D

VAL_FEATS = {"T": ["awp_round_share", "opening_rate_pct", "front_line_share", "mean_mate_dist_early", "isolated_pct_early", "utility_per_round", "trade_kills_per_round"],
             "CT": ["awp_round_share", "bombzone_pct_15_35s", "site_consistency_pct", "mean_mate_dist_early", "utility_per_round", "opening_rate_pct"]}

def validate(D):
    from sklearn.cluster import KMeans; from sklearn.metrics import silhouette_score, adjusted_rand_score
    rows = []
    for side, feats in VAL_FEATS.items():
        g = D[(D.side == side) & D.role_rule.notna()].copy()
        for f in feats: g[f] = g[f].fillna(g[f].median())
        X = g[feats].to_numpy(float); X = (X - X.mean(0)) / (X.std(0) + 1e-9); k = g.role_rule.nunique()
        lab = KMeans(k, n_init=10, random_state=0).fit_predict(X)
        ct = pd.crosstab(g.role_rule, lab)
        sil = {kk: silhouette_score(X, KMeans(kk, n_init=10, random_state=0).fit_predict(X), sample_size=min(5000, len(X)), random_state=0) for kk in range(2, 8)}
        rows.append({"side": side, "player_map_sides": len(g), "rule_roles": k, "features": "|".join(feats),
                     "adjusted_rand_index": round(adjusted_rand_score(g.role_rule, lab), 3), "cluster_purity": round(ct.max(1).sum() / ct.values.sum(), 3),
                     "best_k_by_silhouette": max(sil, key=sil.get), "silhouette_at_rule_k": round(sil.get(k, np.nan), 3),
                     "silhouette_by_k": "; ".join(f"{a}:{b:.3f}" for a, b in sil.items())})
    return pd.DataFrame(rows)

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default="C:/Users/P JYOTHIKIRAN/Desktop/valoskill_cs2_positions")
    ap.add_argument("--budget", type=float, default=0); a = ap.parse_args(); t0 = time.time()
    od = os.path.join(a.out, "roles"); os.makedirs(od, exist_ok=True)
    RO = {k: g for k, g in pd.read_csv(os.path.join(a.out, "all_players_round_objectives.csv"), dtype={"puuid": str, "match_id": str}, low_memory=False).groupby("match_id")}
    maps = sorted(d for d in glob.glob(os.path.join(a.out, "maps", "*")) if os.path.exists(os.path.join(d, "positions.parquet")))
    parts, new = [], 0
    for d in maps:
        uid = os.path.basename(d); cache = os.path.join(d, f"_role_features_{VERSION}.parquet")
        if os.path.exists(cache): parts.append(pd.read_parquet(cache)); continue
        if a.budget and time.time() - t0 > a.budget:
            print(f"time budget reached: {new} maps this run, {sum(not os.path.exists(os.path.join(x, f'_role_features_{VERSION}.parquet')) for x in maps)} left - run again"); return
        F = map_features(d, uid, RO)
        for c in F.columns:
            if F[c].dtype == object: F[c] = F[c].astype(str).where(F[c].notna(), None)
        F.to_parquet(cache, index=False); parts.append(F); new += 1
    D = pd.concat(parts, ignore_index=True)
    D = D[D.pos_rounds.fillna(0) >= 5].copy()
    for c in ["awp_round_share", "utility_per_round", "flashes_per_round", "smokes_per_round", "molotovs_per_round", "hes_per_round",
              "opening_duels", "opening_rate_pct", "trade_kills_per_round"]:
        if c in D: D[c] = D[c].fillna(0)
    D = label_roles(D)
    # support score: utility thrown (flashes weighted), trade kills, assists, refrags - z-scored within side
    SUP = {"flashes_per_round": 1.5, "utility_per_round": 1.0, "trade_kills_per_round": 1.0, "assists_per_round": 1.0, "traded_death_pct": 0.5}
    z = pd.DataFrame(index=D.index)
    for c, w in SUP.items():
        v = D[c].astype(float)
        z[c] = w * ((v - D.groupby("side")[c].transform("mean")) / D.groupby("side")[c].transform("std")).fillna(0)
    D["support_score"] = z.sum(axis=1) / sum(SUP.values())
    D["role_detail"] = np.where(D.role_rule != "Support", D.role_rule,
                                np.where(D.support_score >= SUPPORT_SPLIT, "Support (utility)", "Support (flex rifler)"))
    igl = os.path.join(od, "igl_list.csv")
    names = set(pd.read_csv(igl).player.str.lower()) if os.path.exists(igl) else set()
    D["igl"] = D.name.astype(str).str.strip().str.lower().isin(names).astype(int)
    D.to_csv(os.path.join(od, "role_features_player_map_side.csv"), index=False)
    # player level
    num = [c for c in D.columns if D[c].dtype != object and c not in ("igl",)]
    rows = []
    for s, g in D.groupby("steamid"):
        r = {"puuid": s, "player": g.name.dropna().iloc[-1] if g.name.notna().any() else s, "maps": g.map_uid.nunique(),
             "rounds": int(g.rounds.fillna(0).sum()), "igl": int(g.igl.max())}
        for side in ("T", "CT"):
            gs = g[g.side == side]; vc = gs.role_rule.value_counts(normalize=True)
            r[f"{side}_main_role"] = vc.index[0] if len(vc) else None; r[f"{side}_role_share_pct"] = round(100 * vc.iloc[0], 1) if len(vc) else None
            r[f"{side}_role_mix"] = "; ".join(f"{k} {100 * v:.0f}%" for k, v in vc.items())
        sv = g[g.role_rule == "Support"].role_detail.value_counts(normalize=True)
        r["support_detail"] = sv.index[0] if len(sv) else None
        allv = g.role_rule.value_counts(normalize=True)
        r["main_role"] = "AWPer" if allv.get("AWPer", 0) >= 0.5 else (r["T_main_role"] if r["T_main_role"] not in (None, "Support") else
                          (r["CT_main_role"] if r["CT_main_role"] not in (None, "Support") else "Support"))
        if r["main_role"] == "Support" and r["support_detail"]: r["main_role"] = r["support_detail"]
        if r["igl"]: r["main_role"] = r["main_role"] + " + IGL"
        wts = g.rounds.fillna(g.pos_rounds).clip(lower=1)
        for c in num:
            if c in ("rounds", "pos_rounds", "opening_duels", "clutch_rounds", "plants", "defuses", "kills"): r[c] = g[c].sum()
            else:
                v = g[c]; m = v.notna(); r[c] = np.average(v[m], weights=wts[m]) if m.any() else np.nan
        r["best_weapon"] = g.best_weapon.dropna().mode().iat[0] if g.best_weapon.notna().any() else None
        r["main_primary"] = g.main_primary.dropna().mode().iat[0] if g.main_primary.notna().any() else None
        rows.append(r)
    P = pd.DataFrame(rows).sort_values("rounds", ascending=False)
    P.to_csv(os.path.join(od, "player_roles.csv"), index=False)
    prof = D.groupby(["side", "role_detail"])[[c for c in num if c not in ("pos_rounds",)]].median().round(3)
    prof.insert(0, "n_player_map_sides", D.groupby(["side", "role_detail"]).size()); prof.to_csv(os.path.join(od, "role_profiles.csv"))
    V = validate(D); V.to_csv(os.path.join(od, "role_validation.csv"), index=False)
    print(f"{len(D)} player-map-sides, {P.puuid.nunique()} players"); print(D.groupby(["side", "role_rule"]).size().to_string()); print(V.drop(columns=["features", "silhouette_by_k"]).to_string())

if __name__ == "__main__":
    main()
