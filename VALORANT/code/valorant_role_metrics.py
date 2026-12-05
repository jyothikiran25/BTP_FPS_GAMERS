"""
Role-aware VALORANT player metrics from Riot match-v1 JSON.

One row per player per round, with general stats, per-player economy, and the
metrics that matter for each role:

  DUELIST     first kill / first death, FK-FD, entry success (FK on attack and
              the team planted), whether a first death was traded
  INITIATOR   involvement in the round's first kill: own FK, utility assist
              (assisted with 0 damage to the victim -> recon/flash set it up),
              damage assist, first death
  CONTROLLER  survival, post-plant survival and kills, deaths traded, KAST
  SENTINEL    (defense rounds) anchor zone, zone held (no plant there),
              kills/deaths inside the zone, retake kills after a plant on
              their site, anchor survival

Every row also has: kills, deaths, assists, trades, KAST, damage, spent, loadout
value, spike plant/defuse, utility assists (incl. post-plant), clutch situation
(1vX) and clutch kills, plant site/time, and ability data where Riot provides it.

A second file, kills.csv, has one row per kill with the game state just before
it (players alive per side, team loadouts, spike planted, both players'
loadouts). valoskill.py uses it for eco-adjusted kills and Round Swing.

Optional: --model trains one logistic regression per role predicting round win
from that role's features (PandaSkill idea). The coefficients show which
metrics matter for each role, learned from data instead of hand-set weights.

Limits (state these in the thesis):
  * Damage events have no timestamps, so first-kill involvement stands in for
    "first contact".
  * Positions only exist at kill moments (playerLocations), so a Sentinel's
    anchor zone is estimated from those snapshots.
  * Side assignment: attackers are taken from the planter when there is a plant,
    otherwise Red attacks in the first half. The script prints how often that
    rule agrees with the planter, so you can verify it on your data.

Usage:
  pip install pandas requests scikit-learn
  python valorant_role_metrics.py match1.json match2.json ... [--model]
Outputs: role_rounds.csv, kills.csv, and a per-player summary for each role.
"""
import json
import math
import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # player names can be Korean/Japanese/...
from collections import Counter

import pandas as pd
import requests

TRADE_WINDOW_MS = 5000
WATCH_DEG = 30           # a teammate 'watches' the killer if facing them within 30 deg
ISOLATED_UNITS = 1500    # victim's nearest living teammate further than this (~15 m) = isolated death
MID_ROUND_MS = 50000      # "survived to mid-round" = alive 50 s into the round
SITES = {"A", "B", "C"}


# --------------------------------------------------------------------------- #
# Reference data: agent roles and map callouts (valorant-api.com)
# --------------------------------------------------------------------------- #
# Used only when valorant-api.com cannot be reached (e.g. blocked by a network
# filter) and there is no reference.json cache yet. Agents released later will
# show up as role "?" - the script prints them so you can add them here.
FALLBACK_ROLES = {
    "Duelist":    ["Jett", "Phoenix", "Reyna", "Raze", "Yoru", "Neon", "Iso", "Waylay"],
    "Initiator":  ["Sova", "Breach", "Skye", "KAY/O", "Fade", "Gekko", "Tejo"],
    "Controller": ["Brimstone", "Viper", "Omen", "Astra", "Harbor", "Clove"],
    "Sentinel":   ["Killjoy", "Cypher", "Sage", "Chamber", "Deadlock", "Vyse", "Veto"],
    # newer agents (e.g. Miks) come from reference.json
}
REFERENCE_CACHE = "reference.json"


ARCHIVE = "https://web.archive.org/web/2026id_/"   # Internet Archive copy (if valorant-api.com is blocked)


def _download_reference(prefix=""):
    agents = requests.get(prefix + "https://valorant-api.com/v1/agents?isPlayableCharacter=true",
                          timeout=60).json()["data"]
    roles = {a["uuid"].lower(): (a["displayName"], a["role"]["displayName"]) for a in agents}
    # also accept agent NAMES (HenrikDev data gives "Jett", not a uuid)
    roles.update({a["displayName"].lower(): (a["displayName"], a["role"]["displayName"]) for a in agents})

    maps = requests.get(prefix + "https://valorant-api.com/v1/maps", timeout=60).json()["data"]
    callouts = {}
    for m in maps:
        pts = [(c["location"]["x"], c["location"]["y"], c["superRegionName"])
               for c in (m.get("callouts") or [])]
        if pts:
            callouts[m["mapUrl"]] = pts
            callouts[m["displayName"]] = pts      # HenrikDev data gives the map name
    return roles, callouts


def load_reference():
    """Agent roles + map callouts: cached file, else download (and cache), else built-in roles."""
    import os
    if os.path.exists(REFERENCE_CACHE):
        with open(REFERENCE_CACHE) as f:
            ref = json.load(f)
        print(f"Reference data from {REFERENCE_CACHE}")
        return ({k: tuple(v) for k, v in ref["roles"].items()},
                {k: [tuple(p) for p in v] for k, v in ref["callouts"].items()})
    err = None
    for prefix, src in [("", "valorant-api.com"), (ARCHIVE, "the Internet Archive copy of valorant-api.com")]:
        try:
            roles, callouts = _download_reference(prefix)
            with open(REFERENCE_CACHE, "w") as f:
                json.dump({"roles": roles, "callouts": callouts, "source": src}, f)
            print(f"Reference data downloaded from {src} (cached in {REFERENCE_CACHE})")
            return roles, callouts
        except (requests.RequestException, ValueError, KeyError) as e:
            err = e
    print(f"WARNING: valorant-api.com unreachable ({type(err).__name__}); using built-in agent "
          "roles and NO map callouts -> Sentinel zone checks use the alive/kill fallback.\n"
          f"  Fix: run once on another network to create {REFERENCE_CACHE}.")
    return ({a.lower(): (a, role) for role, names in FALLBACK_ROLES.items() for a in names}, {})


def region_of(loc, pts):
    """Nearest callout's super-region (A / B / C / Mid / Attacker Side ...)."""
    if not loc or not pts:
        return None
    x, y = loc["x"], loc["y"]
    return min(pts, key=lambda p: (p[0] - x) ** 2 + (p[1] - y) ** 2)[2]


# --------------------------------------------------------------------------- #
# Per-match processing
# --------------------------------------------------------------------------- #
def attacking_team(rnd, planter_team, total_rounds):
    if planter_team:
        return planter_team, True
    n = rnd["roundNum"]
    if n < 12:
        return "Red", False
    if n < 24:
        return "Blue", False
    return ("Red" if n % 2 == 0 else "Blue"), False  # overtime alternates


def analyse_match(match, roles, callouts, side_check, kill_rows=None, assist_rows=None):
    info = match["matchInfo"]
    map_pts = callouts.get(info.get("mapId"))
    players = {p["puuid"]: p for p in match["players"]}
    team_of = {pid: p["teamId"] for pid, p in players.items()}
    rows = []
    score = Counter()                            # rounds won so far, per team

    for rnd in sorted(match["roundResults"], key=lambda r: r["roundNum"]):
        kills, dmg, stats = [], {}, {}
        for ps in rnd["playerStats"]:
            stats[ps["puuid"]] = ps
            kills.extend(ps.get("kills", []))
            dmg[ps["puuid"]] = {d["receiver"]: d["damage"] for d in ps.get("damage", [])}
        kills.sort(key=lambda k: k["timeSinceRoundStartMillis"])

        planter = rnd.get("bombPlanter")
        plant_t = rnd.get("plantRoundTime") if planter else None
        plant_site = rnd.get("plantSite") if planter else None
        atk, known = attacking_team(rnd, team_of.get(planter), len(match["roundResults"]))
        if known:  # verify the half/overtime rule against real plants
            rule, _ = attacking_team(rnd, None, len(match["roundResults"]))
            side_check.append(rule == atk)

        first = kills[0] if kills else None
        dead_at = {k["victim"]: k["timeSinceRoundStartMillis"] for k in kills}

        # ---- walk the kills in order: game state before each kill, clutches
        loadout = {pid: (ps.get("economy") or {}).get("loadoutValue") or 0 for pid, ps in stats.items()}
        dfn = next((t for t in set(team_of.values()) if t != atk), None)
        alive = {t: {pid for pid in stats if team_of.get(pid) == t} for t in (atk, dfn)}
        team_load = {t: sum(loadout[p] for p in alive[t]) for t in (atk, dfn)}
        clutch = {}                                  # pid -> (start_ms, enemies_alive)
        seen_dead = set()
        rounds_won = {t: score[t] for t in (atk, dfn)}   # score before this round
        def _within(k, k2):                          # k2 happens 0-5 s after k
            return 0 <= k2["timeSinceRoundStartMillis"] - k["timeSinceRoundStartMillis"] <= TRADE_WINDOW_MS
        def _player_info(pid_):
            pl_ = players.get(pid_) or {}
            return roles.get((pl_.get("characterId") or "").lower(), (pl_.get("characterId"), "?"))
        for kill_no, k in enumerate(kills):
            t_ms, killer, victim = k["timeSinceRoundStartMillis"], k["killer"], k["victim"]
            # positions and facing directions at the moment of the kill (aim / awareness)
            locs = {pl["puuid"]: pl for pl in k.get("playerLocations", [])}
            kl, vl = locs.get(killer) or {}, locs.get(victim) or {}
            kloc, vloc = kl.get("location"), k.get("victimLocation") or vl.get("location")
            bearing_kv = (math.atan2(vloc["y"] - kloc["y"], vloc["x"] - kloc["x"])
                          if kloc and vloc else None)          # direction killer -> victim
            # revives (Sage resurrect, Clove ult): a player who already died but kills
            # or dies again was alive again just before this kill -> put them back
            for pid_ in (killer, victim):
                t_ = team_of.get(pid_)
                if t_ in alive and pid_ in stats and pid_ in seen_dead and pid_ not in alive[t_]:
                    alive[t_].add(pid_)
            seen_dead.add(victim)
            if kill_rows is not None and victim in team_of:
                kill_id = f'{info["matchId"]}_{rnd["roundNum"]}_{kill_no}'
                k_agent, k_role = _player_info(killer)
                v_agent, v_role = _player_info(victim)
                k_eco = (stats.get(killer) or {}).get("economy") or {}
                v_eco = (stats.get(victim) or {}).get("economy") or {}
                fin = k.get("finishingDamage") or {}
                enemy_kill = team_of.get(killer) != team_of.get(victim)
                # contextual flags (outcome-dependent ones are report-only, never model inputs)
                is_trade = enemy_kill and any(           # avenges a teammate killed by this victim <= 5 s ago
                    k2["killer"] == victim and team_of.get(k2["victim"]) == team_of.get(killer) and _within(k2, k)
                    for k2 in kills)
                # team blind spot: was any living teammate of the victim facing the killer?
                # ("facing" not "seeing": there is no wall data). Riot lists only players
                # still alive at the kill, so these are the victim's living teammates.
                mates = [pl for pid_, pl in locs.items() if pid_ != victim
                         and team_of.get(pid_) == team_of.get(victim) and pl.get("location")]
                watchers, mate_dist = [], []
                for pl in mates:
                    ml = pl["location"]
                    if kloc and pl.get("viewRadians") is not None:
                        to_killer = math.atan2(kloc["y"] - ml["y"], kloc["x"] - ml["x"])
                        gap = abs((pl["viewRadians"] - to_killer + math.pi) % (2 * math.pi) - math.pi)
                        if math.degrees(gap) <= WATCH_DEG:
                            watchers.append(pl["puuid"])
                    if vloc:
                        mate_dist.append(math.dist((ml["x"], ml["y"]), (vloc["x"], vloc["y"])))
                got_traded = enemy_kill and any(         # this killer then dies to the victim's team <= 5 s later
                    k2["victim"] == killer and team_of.get(k2["killer"]) == team_of.get(victim) and _within(k, k2)
                    for k2 in kills)
                for a_ in k.get("assistants", []):
                    if assist_rows is not None:
                        a_agent, a_role = _player_info(a_)
                        d_ = dmg.get(a_, {}).get(victim, 0)
                        assist_rows.append({
                            "kill_id": kill_id, "match_id": info["matchId"], "map": info.get("mapId"),
                            "round": rnd["roundNum"], "t_ms": t_ms, "assistant": a_,
                            "assistant_team": team_of.get(a_), "assistant_agent": a_agent,
                            "assistant_role": a_role,
                            "assistant_side": "attack" if team_of.get(a_) == atk else "defense",
                            "assist_type": "utility" if d_ == 0 else "damage",   # 0 damage -> flash/recon/stun set it up
                            "damage_to_victim": d_, "killer": killer, "victim": victim,
                            "n_assistants": len(k.get("assistants", [])),
                            "first_kill_of_round": int(kill_no == 0),
                            "alive_atk": len(alive[atk]), "alive_def": len(alive[dfn]),
                            "planted_before": int(plant_t is not None and t_ms > plant_t),
                            "assistant_loadout": loadout.get(a_, 0),
                        })
                kill_rows.append({
                    "kill_id": kill_id, "kill_no": kill_no, "first_kill_of_round": int(kill_no == 0),
                    "friendly": int(not enemy_kill),
                    "weapon": fin.get("damageItem"), "secondary_fire": fin.get("isSecondaryFireMode"),
                    "killer_agent": k_agent, "killer_role": k_role,
                    "victim_agent": v_agent, "victim_role": v_role,
                    "killer_side": "attack" if team_of.get(killer) == atk else "defense",
                    "killer_gun": k_eco.get("weapon"), "victim_gun": v_eco.get("weapon"),
                    "victim_armor": v_eco.get("armor"),
                    "atk_score": rounds_won[atk], "def_score": rounds_won[dfn],
                    "killer_x": (kloc or {}).get("x"), "killer_y": (kloc or {}).get("y"),
                    "victim_x": (vloc or {}).get("x"), "victim_y": (vloc or {}).get("y"),
                    "distance": (math.dist((kloc["x"], kloc["y"]), (vloc["x"], vloc["y"]))
                                 if kloc and vloc else None),          # game units (~100 per metre)
                    "killer_region": region_of(kloc, map_pts), "victim_region": region_of(vloc, map_pts),
                    "is_trade": int(is_trade), "got_traded": int(got_traded),
                    # blind spot / isolation (blank when the victim had no living teammate or data)
                    "victim_mates": "|".join(pl["puuid"] for pl in mates),
                    "watchers": "|".join(watchers), "n_watchers": len(watchers) if mates and kloc else None,
                    "unwatched_angle": (int(not watchers) if enemy_kill and mates and kloc else None),
                    "nearest_mate_dist": min(mate_dist) if mate_dist else None,
                    "isolated_death": (int(min(mate_dist) > ISOLATED_UNITS) if enemy_kill and mate_dist else None),
                    "plant_site": plant_site, "round_end": rnd.get("roundResult"),
                    "match_id": info["matchId"], "map": info.get("mapId"), "round": rnd["roundNum"],
                    "t_ms": t_ms, "killer": killer, "victim": victim,
                    "killer_team": team_of.get(killer), "victim_team": team_of.get(victim),
                    "assistants": "|".join(k.get("assistants", [])),
                    "killer_loadout": loadout.get(killer, 0), "victim_loadout": loadout.get(victim, 0),
                    "atk_team": atk, "alive_atk": len(alive[atk]), "alive_def": len(alive[dfn]),
                    "atk_loadout": team_load[atk], "def_loadout": team_load[dfn],
                    "planted_before": int(plant_t is not None and t_ms > plant_t),
                    "winner": rnd["winningTeam"],
                    "bearing_kv": bearing_kv,
                    "killer_view": kl.get("viewRadians"), "victim_view": vl.get("viewRadians"),
                })
            vt = team_of.get(victim)
            if vt in alive:
                alive[vt].discard(victim)
                enemy = atk if vt == dfn else dfn
                if len(alive[vt]) == 1 and alive[enemy]:
                    last = next(iter(alive[vt]))
                    clutch.setdefault(last, (t_ms, len(alive[enemy])))

        # trades: X's death is traded if X's killer dies to X's teammate within window
        traded = set()
        for k in kills:
            for k2 in kills:
                if (k2["victim"] == k["killer"]
                        and 0 <= k2["timeSinceRoundStartMillis"] - k["timeSinceRoundStartMillis"] <= TRADE_WINDOW_MS
                        and team_of.get(k2["killer"]) == team_of.get(k["victim"])):
                    traded.add(k["victim"])

        for pid, ps in stats.items():
            p = players[pid]
            agent, role = roles.get(p["characterId"].lower(), (p["characterId"], "?"))
            team = p["teamId"]
            side = "attack" if team == atk else "defense"
            # enemy kills only: self-kills (own Raze satchel, fall damage...) and team kills are not kills
            my_kills = [k for k in kills if k["killer"] == pid and team_of.get(k["victim"]) != team]
            died = pid in dead_at
            assists = sum(pid in k.get("assistants", []) for k in kills)
            trades = sum(1 for k in my_kills
                         if any(k2["killer"] == k["victim"]
                                and team_of.get(k2["victim"]) == team
                                and 0 <= k["timeSinceRoundStartMillis"] - k2["timeSinceRoundStartMillis"] <= TRADE_WINDOW_MS
                                for k2 in kills))
            eco = ps.get("economy") or {}

            row = {
                "match_id": info["matchId"], "map": info.get("mapId"), "round": rnd["roundNum"],
                "game_start": info.get("gameStartMillis"),
                "player": (f'{p["gameName"]}#{p["tagLine"]}' if p.get("gameName") and p.get("tagLine")
                           else p.get("gameName", pid)),        # Riot ID; puuid is the real key
                "team": team, "agent": agent, "role": role,
                "side": side, "won": int(rnd["winningTeam"] == team),
                "spent": eco.get("spent"), "loadout_value": eco.get("loadoutValue"),
                "kills": len(my_kills), "deaths": int(died), "assists": assists, "trades": trades,
                "survived": int(not died), "death_traded": int(pid in traded),
            }
            row["kast"] = int(bool(row["kills"] or assists or not died or pid in traded))

            # ---- first-kill involvement (all roles; key for Duelist/Initiator)
            fk = fd = util_a = dmg_a = 0
            if first:
                v = first["victim"]
                if v == pid:                    # checked first: a self-kill is a first death, not a first kill
                    fd = 1
                elif first["killer"] == pid and team_of.get(v) != team:
                    fk = 1
                elif pid in first.get("assistants", []):
                    if dmg[pid].get(v, 0) == 0:
                        util_a = 1
                    else:
                        dmg_a = 1
            row.update(first_kill=fk, first_death=fd,
                       fk_util_assist=util_a, fk_dmg_assist=dmg_a)
            row["entry_success"] = int(fk and side == "attack" and plant_site is not None)
            row["fd_traded"] = int(fd and pid in traded)

            # ---- combat: damage dealt to enemies this round, and where the shots landed
            row["damage"] = sum(v for r, v in dmg[pid].items() if team_of.get(r) != team)
            enemy_hits = [d for d in ps.get("damage", []) if team_of.get(d["receiver"]) != team]
            row["headshots"] = sum(d.get("headshots", 0) for d in enemy_hits)
            row["bodyshots"] = sum(d.get("bodyshots", 0) for d in enemy_hits)
            row["legshots"] = sum(d.get("legshots", 0) for d in enemy_hits)

            # ---- team objective: personal spike actions
            row["planted_spike"] = int(planter == pid)
            row["defused_spike"] = int(rnd.get("bombDefuser") == pid)

            # ---- team support: utility assists on ANY kill (assisted, 0 damage to victim)
            row["util_assists"] = sum(1 for k in kills
                                      if pid in k.get("assistants", [])
                                      and dmg[pid].get(k["victim"], 0) == 0)

            # ---- team objective: utility assists after the plant (defend / retake)
            row["postplant_util_assists"] = sum(
                1 for k in kills
                if plant_t is not None and k["timeSinceRoundStartMillis"] > plant_t
                and pid in k.get("assistants", []) and dmg[pid].get(k["victim"], 0) == 0)

            # ---- clutch (last alive on the team vs >=1 enemy)
            c = clutch.get(pid)
            row["clutch_vs"] = c[1] if c else 0                   # 0 = no clutch this round
            row["clutch_kills"] = sum(k["timeSinceRoundStartMillis"] > c[0] for k in my_kills) if c else 0

            # ---- spike timing (for Sentinel delay) and ability data
            row["plant_site"] = plant_site
            row["plant_time_ms"] = plant_t
            ab = ps.get("ability") or {}
            ult = ab.get("ultimateEffects", ab.get("ultimateCasts"))
            row["ult_used"] = (int(bool(ult)) if ult is not None else None)
            casts = (p.get("stats") or {}).get("abilityCasts") or {}
            row["match_util_casts"] = (sum(v or 0 for kk, v in casts.items() if kk != "ultimateCasts")
                                       if casts else None)
            row["puuid"] = pid

            # ---- context known at the start of the round (for contextual assessment)
            opp = next((t for t in team_load if t != team), None)
            row["own_score"], row["opp_score"] = score[team], score[opp]
            row["own_team_loadout"] = team_load.get(team, 0)
            row["opp_team_loadout"] = team_load.get(opp, 0)

            # ---- extra context used by the objective (task) checks
            row["planted"] = int(plant_site is not None)
            row["kills_before_plant"] = sum(plant_t is None or k["timeSinceRoundStartMillis"] <= plant_t
                                            for k in my_kills)
            row["alive_mid_round"] = int(not died or dead_at[pid] > MID_ROUND_MS)

            # ---- post-plant (Controller focus, useful for all)
            if plant_t is not None:
                row["postplant_kills"] = sum(k["timeSinceRoundStartMillis"] > plant_t for k in my_kills)
                row["alive_at_plant"] = int(not died or dead_at[pid] > plant_t)
            else:
                row["postplant_kills"] = 0
                row["alive_at_plant"] = None

            # ---- Sentinel zone control (defense rounds only)
            row.update(anchor=None, zone_held=None, zone_kills=None,
                       zone_deaths=None, retake_kills=None)
            if side == "defense" and map_pts:
                snaps = []
                for k in kills:
                    if plant_t is not None and k["timeSinceRoundStartMillis"] > plant_t:
                        break
                    for pl in k.get("playerLocations", []):
                        if pl["puuid"] == pid:
                            snaps.append(region_of(pl["location"], map_pts))
                snaps = [s for s in snaps if s in SITES]
                if snaps:
                    anchor = Counter(snaps).most_common(1)[0][0]
                    row["anchor"] = anchor
                    row["zone_held"] = int(plant_site != anchor)
                    row["zone_kills"] = sum(region_of(k.get("victimLocation"), map_pts) == anchor
                                            for k in my_kills)
                    my_death = next((k for k in kills if k["victim"] == pid), None)
                    row["zone_deaths"] = int(bool(my_death) and
                                             region_of(my_death.get("victimLocation"), map_pts) == anchor)
                    row["retake_kills"] = (row["postplant_kills"] if plant_site == anchor else 0)
            rows.append(row)
        score[rnd["winningTeam"]] += 1          # score before the next round
    return rows


# --------------------------------------------------------------------------- #
# Summaries and per-role models
# --------------------------------------------------------------------------- #
GENERAL = ["kills", "deaths", "assists", "trades", "kast"]
ROLE_FEATURES = {
    "Duelist":    GENERAL + ["first_kill", "first_death", "entry_success", "fd_traded"],
    "Initiator":  GENERAL + ["first_kill", "first_death", "fk_util_assist", "fk_dmg_assist"],
    "Controller": GENERAL + ["survived", "death_traded", "postplant_kills", "alive_at_plant"],
    "Sentinel":   GENERAL + ["zone_held", "zone_kills", "zone_deaths", "retake_kills", "survived"],
}


def summarise(df):
    for role, feats in ROLE_FEATURES.items():
        part = df[df["role"] == role]
        if role == "Sentinel":
            part = part[part["side"] == "defense"]
        if part.empty:
            continue
        g = part.groupby("player")
        out = g[feats].mean()
        out.insert(0, "rounds", g.size())
        out["win_rate"] = g["won"].mean()
        out["avg_spent"] = g["spent"].mean()
        if role in ("Duelist", "Initiator"):
            out["fk_minus_fd"] = out["first_kill"] - out["first_death"]
        print(f"\n===== {role.upper()} (per-round averages) =====")
        print(out.sort_values("win_rate", ascending=False).round(3).to_string())


def role_models(df):
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    for role, feats in ROLE_FEATURES.items():
        part = df[df["role"] == role]
        if role == "Sentinel":
            part = part[part["side"] == "defense"]
        part = part.dropna(subset=feats)
        if len(part) < 50 or part["won"].nunique() < 2:
            print(f"\n{role}: not enough rounds for a model ({len(part)})")
            continue
        model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
        model.fit(part[feats].astype(float), part["won"])
        w = pd.Series(model[-1].coef_[0], index=feats).sort_values(ascending=False)
        print(f"\n===== {role.upper()}: learned weights for round win ({len(part)} rounds) =====")
        print(w.round(3).to_string())


if __name__ == "__main__":
    import glob
    import os
    files = []
    for a in sys.argv[1:]:                 # accepts files, folders, or wildcards (also on Windows)
        if a.startswith("--"):
            continue
        if os.path.isdir(a):
            files += sorted(glob.glob(os.path.join(a, "*.json")))
        else:
            files += sorted(glob.glob(a)) or [a]
    print(f"Reading {len(files)} match files")
    roles, callouts = load_reference()
    rows, side_check, kill_rows, assist_rows = [], [], [], []
    for path in files:
        with open(path) as f:
            rows += analyse_match(json.load(f), roles, callouts, side_check, kill_rows, assist_rows)
    df = pd.DataFrame(rows)
    unknown = sorted(df.loc[df["role"] == "?", "agent"].unique()) if not df.empty else []
    if unknown:
        print(f"WARNING: no role for agents {unknown} - add them to FALLBACK_ROLES; their rounds are ignored")
    df.to_csv("role_rounds.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(kill_rows).to_csv("kills.csv", index=False, encoding="utf-8-sig")   # used for eco-adjusted kills & round swing
    pd.DataFrame(assist_rows).to_csv("assists.csv", index=False, encoding="utf-8-sig")  # one row per assist, with kill context
    print(f"Wrote role_rounds.csv ({len(df)} rows), kills.csv ({len(kill_rows)}), assists.csv ({len(assist_rows)})")
    if side_check:
        print(f"Side rule agrees with planter in {sum(side_check)}/{len(side_check)} planted rounds")
    summarise(df)
    if "--model" in sys.argv:
        role_models(df)
