"""
henrik_collect.py - download a player's VALORANT matches from the HenrikDev API
and convert them into the Riot match-v1 format that valorant_role_metrics.py reads.

Every match contains all 10 players, so 30 matches of one player give about
6,600 player-rounds for the role models.

Setup
  1. Get a free key: https://api.henrikdev.xyz/dashboard/  ->  API Keys -> Generate
  2. pip install requests
  3. Windows (PowerShell):  $env:HENRIK_API_KEY="HDEV-xxxx"
     Linux / macOS:         export HENRIK_API_KEY="HDEV-xxxx"

Usage
  python henrik_collect.py --riot "Name#TAG" --region ap --matches 30
  python henrik_collect.py --puuid <puuid> --region ap --matches 50 --mode competitive

  region: ap (Asia-Pacific, incl. India), eu, na, kr, latam, br

Output (folder data/ by default)
  data/raw/<match_id>.json     the HenrikDev response, cached (never downloaded twice)
  data/riot/<match_id>.json    converted to Riot match-v1 shape
  data/target.json             who the target player is (puuid, Riot ID)

Then run the framework:
  python valorant_role_metrics.py data/riot/*.json
  python valoskill.py role_rounds.csv kills.csv
  python player_profile.py --puuid <puuid from data/target.json>

HenrikDev is an unofficial API built on Riot's data; mention this in the thesis.
"""
import argparse
import json
import os
import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # player names can be Korean/Japanese/...
import time
import urllib.parse

import requests

BASE = "https://api.henrikdev.xyz"
DELAY_S = 2.5            # pause between calls (stay under the rate limit)


# --------------------------------------------------------------------------- #
# HTTP with rate-limit handling
# --------------------------------------------------------------------------- #
def get(path, key, params=None, tries=5):
    url = BASE + path
    for attempt in range(tries):
        try:
            r = requests.get(url, headers={"Authorization": key}, params=params, timeout=60)
        except requests.RequestException as e:   # dropped connection / timeout: wait and retry
            print(f"  network error ({type(e).__name__}) - retrying in {10 * (attempt + 1)}s")
            time.sleep(10 * (attempt + 1))
            continue
        if r.status_code == 429:
            wait = int(r.headers.get("Retry-After", 30))
            print(f"  rate limited - waiting {wait}s")
            time.sleep(wait + 1)
            continue
        if r.status_code >= 500:
            time.sleep(5 * (attempt + 1))
            continue
        if r.status_code != 200:
            raise RuntimeError(f"{r.status_code} for {url}: {r.text[:300]}")
        time.sleep(DELAY_S)
        return r.json()
    raise RuntimeError(f"giving up on {url}")


def q(s):
    return urllib.parse.quote(s, safe="")


# --------------------------------------------------------------------------- #
# Find the player and their match IDs
# --------------------------------------------------------------------------- #
def resolve_puuid(riot_id, key):
    name, tag = riot_id.rsplit("#", 1)
    d = get(f"/valorant/v1/account/{q(name)}/{q(tag)}", key)["data"]
    return d["puuid"], f'{d.get("name", name)}#{d.get("tag", tag)}'


def leaderboard_players(region, n, key, skip=0):
    """Public (non-anonymised, non-banned) players from the ranked leaderboard -
    a seed for people without their own Riot ID, and a high-skill sample."""
    # the API ignores start_index (always starts at rank 1), so fetch down to the
    # wanted depth and slice here. AP ranks: Radiant 1-500, Immortal 3 501-2867,
    # Immortal 2 2868-6635, Immortal 1 6636-15000 (thresholds change each act)
    d = get(f"/valorant/v3/leaderboard/{region}/pc", key,
            {"size": skip + max(5 * n, 50)})["data"]
    out = []
    for p in (d.get("players") or [])[skip:]:
        if p.get("is_anonymized") or p.get("is_banned") or not p.get("puuid"):
            continue
        out.append((p["puuid"], f'{p.get("name")}#{p.get("tag")}'))
        if len(out) == n:
            break
    return out


def find_key():
    """API key from: $HENRIK_API_KEY, the Windows *user* variable of the same name
    (set with setx - visible even to programs started before it was set), or
    a one-line file henrik_key.txt next to this script."""
    k = os.environ.get("HENRIK_API_KEY")
    if not k and sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as reg:
                k = winreg.QueryValueEx(reg, "HENRIK_API_KEY")[0]
        except OSError:
            pass
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "henrik_key.txt")
    if not k and os.path.exists(path):
        k = open(path).read().strip()
    return k


def match_id_of(item):
    """Stored-match and v3 items name the id differently - accept both."""
    for path in (("meta", "id"), ("metadata", "matchid"), ("metadata", "match_id"), ("match_id",)):
        cur = item
        for p in path:
            cur = cur.get(p) if isinstance(cur, dict) else None
        if cur:
            return cur
    return None


def collect_match_ids(puuid, region, mode, want, key):
    ids = []
    # 1) most recent matches (v3 returns them with full details already)
    recent = get(f"/valorant/v3/by-puuid/matches/{region}/{q(puuid)}", key,
                 {"size": 10, "filter": mode, "mode": mode}).get("data") or []
    full = {}
    for m in recent:
        mid = match_id_of(m)
        if mid and mid not in ids:
            ids.append(mid)
            full[mid] = m
    # 2) older matches from the stored-match history, page by page
    page = 1
    while len(ids) < want:
        data = get(f"/valorant/v1/by-puuid/stored-matches/{region}/{q(puuid)}", key,
                   {"mode": mode, "page": page, "size": 25}).get("data") or []
        new = [match_id_of(m) for m in data
               if (m.get("meta") or {}).get("mode", mode).lower() == mode.lower()]   # ranked only
        new = [m for m in new if m and m not in ids]
        if not data or not new:
            break
        ids.extend(new)
        page += 1
    return ids[:want], full


# --------------------------------------------------------------------------- #
# HenrikDev v3 match  ->  Riot match-v1 shape (what valorant_role_metrics.py reads)
# --------------------------------------------------------------------------- #
def _loc(l):
    return {"x": l["x"], "y": l["y"]} if l else None


def to_riot(h):
    md = h["metadata"]
    start = md.get("game_start") or 0
    start_ms = start * 1000 if start and start < 10**12 else start
    players = []
    for p in (h.get("players") or {}).get("all_players", []):
        ac = p.get("ability_casts") or {}
        players.append({
            "puuid": p["puuid"], "gameName": p.get("name"), "tagLine": p.get("tag"),
            "teamId": p.get("team"),
            "characterId": (p.get("character") or "").lower(),   # agent NAME, mapped by the extractor
            "stats": {"abilityCasts": {
                "grenadeCasts": ac.get("c_cast"), "ability1Casts": ac.get("q_cast"),
                "ability2Casts": ac.get("e_cast") or ac.get("e_casts"),
                "ultimateCasts": ac.get("x_cast")}},
        })
    rounds = []
    for i, r in enumerate(h.get("rounds") or []):
        pe, de = r.get("plant_events") or {}, r.get("defuse_events") or {}
        stats = []
        for ps in r.get("player_stats") or []:
            kills = [{
                "timeSinceRoundStartMillis": k.get("kill_time_in_round"),
                "killer": k.get("killer_puuid"), "victim": k.get("victim_puuid"),
                "assistants": [a["assistant_puuid"] for a in k.get("assistants") or []],
                "victimLocation": _loc(k.get("victim_death_location")),
                # Riot match-v1 field; HenrikDev gives the weapon/ability NAME instead of a uuid
                "finishingDamage": {"damageItem": k.get("damage_weapon_name") or k.get("damage_weapon_id") or "Ability",
                                    "isSecondaryFireMode": k.get("secondary_fire_mode")},
                "playerLocations": [{"puuid": pl["player_puuid"], "location": _loc(pl.get("location")),
                                     "viewRadians": pl.get("view_radians")}
                                    for pl in k.get("player_locations_on_kill") or []],
            } for k in ps.get("kill_events") or []]
            eco = ps.get("economy") or {}
            rac = ps.get("ability_casts") or {}
            stats.append({
                "puuid": ps["player_puuid"],
                "kills": kills,
                "damage": [{"receiver": d["receiver_puuid"], "damage": d.get("damage", 0),
                            "headshots": d.get("headshots", 0), "bodyshots": d.get("bodyshots", 0),
                            "legshots": d.get("legshots", 0)} for d in ps.get("damage_events") or []],
                "economy": {"loadoutValue": eco.get("loadout_value"), "spent": eco.get("spent"),
                            "remaining": eco.get("remaining"),
                            "weapon": (eco.get("weapon") or {}).get("name"),     # main gun this round
                            "armor": (eco.get("armor") or {}).get("name")},
                # per-round casts are named x_casts (v2/v3 data) - usually null; accept both spellings
                "ability": ({"ultimateCasts": rac.get("x_casts", rac.get("x_cast"))}
                            if rac.get("x_casts", rac.get("x_cast")) is not None else {}),
            })
        rounds.append({
            "roundNum": i,
            "winningTeam": r.get("winning_team"),
            "roundResult": r.get("end_type"),
            "bombPlanter": (pe.get("planted_by") or {}).get("puuid"),
            "plantRoundTime": pe.get("plant_time_in_round"),
            "plantSite": pe.get("plant_site"),
            "bombDefuser": (de.get("defused_by") or {}).get("puuid"),
            "defuseRoundTime": de.get("defuse_time_in_round"),
            "playerStats": stats,
        })
    return {
        "matchInfo": {"matchId": md.get("matchid"), "mapId": md.get("map"),
                      "gameStartMillis": start_ms, "queueId": md.get("queue") or md.get("mode"),
                      "region": md.get("region")},
        "players": players,
        "roundResults": rounds,
    }


# --------------------------------------------------------------------------- #
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--riot", help='Riot ID "Name#TAG"')
    ap.add_argument("--puuid")
    ap.add_argument("--region", default="ap")
    ap.add_argument("--matches", type=int, default=30)
    ap.add_argument("--mode", default="competitive")
    ap.add_argument("--out", default="data")
    ap.add_argument("--leaderboard", type=int, metavar="N",
                    help="no Riot ID? seed from N public players on the region's ranked "
                         "leaderboard; --matches is then per player")
    ap.add_argument("--puuid-file",
                    help="CSV with a 'puuid' column (e.g. players/index.csv): go deeper for these players; "
                         "--matches is then per player")
    ap.add_argument("--skip", type=int, default=0,
                    help="with --leaderboard: start N places down the leaderboard")
    ap.add_argument("--reconvert", action="store_true",
                    help="rebuild data/riot/ from the cached data/raw/ files (no API calls)")
    ap.add_argument("--key", default=find_key())
    a = ap.parse_args()
    if a.reconvert:
        import glob
        os.makedirs(f"{a.out}/riot", exist_ok=True)
        files = sorted(glob.glob(f"{a.out}/raw/*.json"))
        for path in files:
            with open(path, encoding="utf-8") as f:
                riot = to_riot(json.load(f))
            if riot["roundResults"]:
                with open(f"{a.out}/riot/{os.path.basename(path)}", "w") as f:
                    json.dump(riot, f)
        print(f"Reconverted {len(files)} matches into {a.out}/riot/")
        return
    if not a.key:
        sys.exit("No API key: set HENRIK_API_KEY, put it in henrik_key.txt, or pass --key")
    if not (a.riot or a.puuid or a.leaderboard or a.puuid_file):
        sys.exit("Give --riot \"Name#TAG\", --puuid, --puuid-file or --leaderboard N")

    os.makedirs(f"{a.out}/raw", exist_ok=True)
    os.makedirs(f"{a.out}/riot", exist_ok=True)

    if a.puuid_file:
        import csv
        with open(a.puuid_file, encoding="utf-8-sig") as f:
            seeds = [(r["puuid"], r.get("player") or r["puuid"]) for r in csv.DictReader(f)]
    elif a.leaderboard:
        seeds = leaderboard_players(a.region, a.leaderboard, a.key, a.skip)
        if not seeds:
            sys.exit("No public players found on the leaderboard")
    elif a.puuid:
        seeds = [(a.puuid, a.riot or a.puuid)]
    else:
        seeds = [resolve_puuid(a.riot, a.key)]
    puuid, riot_id = seeds[0]
    for p, r in seeds:
        print(f"Player: {r}  puuid: {p}")
    json.dump({"puuid": puuid, "riot_id": riot_id, "region": a.region, "mode": a.mode,
               "seeds": [{"puuid": p, "riot_id": r} for p, r in seeds]},
              open(f"{a.out}/target.json", "w"), indent=2)

    ids, full = [], {}
    for p, r in seeds:
        try:
            got, f = collect_match_ids(p, a.region, a.mode, a.matches, a.key)
        except RuntimeError as e:               # one private/broken account should not stop the run
            print(f"  {r}: could not list matches ({e})")
            continue
        new = [m for m in got if m not in ids]
        ids += new
        for mid, m in f.items():                 # save full matches now instead of keeping them in memory
            if not os.path.exists(f"{a.out}/raw/{mid}.json"):
                json.dump(m, open(f"{a.out}/raw/{mid}.json", "w"))
        print(f"  {r}: {len(got)} matches, {len(new)} new")
    print(f"Found {len(ids)} {a.mode} matches")

    ok = 0
    for n, mid in enumerate(ids, 1):
        raw_path = f"{a.out}/raw/{mid}.json"
        try:
            if os.path.exists(raw_path):
                h = json.load(open(raw_path))
            else:
                h = full.get(mid) or get(f"/valorant/v2/match/{mid}", a.key)["data"]
                json.dump(h, open(raw_path, "w"))
            riot = to_riot(h)
            if not riot["roundResults"]:
                print(f"  [{n}/{len(ids)}] {mid}: no round data - skipped")
                continue
            json.dump(riot, open(f"{a.out}/riot/{mid}.json", "w"))
            ok += 1
            print(f"  [{n}/{len(ids)}] {mid}: {riot['matchInfo']['mapId']}, "
                  f"{len(riot['roundResults'])} rounds")
        except Exception as e:                       # one bad match should not stop the run
            print(f"  [{n}/{len(ids)}] {mid}: FAILED ({e})")

    print(f"\nDone: {ok} matches in {a.out}/riot/")
    print(f"Next:\n  python valorant_role_metrics.py {a.out}/riot/*.json"
          f"\n  python valoskill.py role_rounds.csv kills.csv"
          f"\n  python player_profile.py --puuid {puuid}")


if __name__ == "__main__":
    main()
