"""
Individual player data for CS-Skill parameters (descriptive only — no score, rating or verdict).

Builds one folder per player from cs/output_params/:
  output_params/players/<name>_<last8 of SteamID>/
    summary.md        key parameters per side and role, with the role median for reference
    overall.csv       all parameters, all rounds
    rounds.csv        every round the player played (134 parameters)
    matches.csv       player x match
    by_map.csv, by_side.csv, by_role.csv, by_context.csv
    kills.csv         every kill the player made (weapon, view angles, distance, situation ...)
    deaths.csv        every time the player died
    assists.csv       every assist
Run (from cs/):
  python cs_player_data.py                      # all players
  python cs_player_data.py --name s1mple        # players whose name contains "s1mple"
  python cs_player_data.py --steam 76561198034202275
"""
import argparse, os, re
import pandas as pd

KEY = ["rounds", "matches", "win_%", "kills_per_round", "deaths_per_round", "assists_per_round", "adr", "kast_%",
       "survival_%", "hs_kill_%", "accuracy_%", "moving_hit_%", "opening_duel_rate_%", "opening_duel_win_%",
       "shot_first_%", "mean_ttk_s", "aim_duel_win_%", "caught_off_guard_%", "trade_kill_%", "traded_death_%",
       "isolated_death_%", "2k_plus_rate_%", "3k_plus_rate_%", "clutch_round", "clutch_win_%", "awp_kill_share_%",
       "utility_damage_per_round", "grenades_per_round", "enemies_flashed_per_round", "flash_seconds_per_round",
       "teammates_flashed_per_round", "flash_assists", "alive_at_plant_%", "zone_held_%", "mean_spent",
       "mean_loadout", "mean_cash_before_buy", "mean_unspent", "spent_share_%", "save_rate_%", "damage_per_1000_spent", "kills_per_1000_spent",
       "mean_mean_mate_dist"]

def safe(s):
    return re.sub(r'[\\/:*?"<>|\s]+', "_", str(s)).strip("_")[:40] or "player"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="output_params"); ap.add_argument("--name"); ap.add_argument("--steam"); ap.add_argument("--redo", action="store_true", help="rebuild folders that already exist")
    a = ap.parse_args(); d = lambda f: os.path.join(a.dir, f)
    ov = pd.read_csv(d("cs_player_overall.csv"), dtype={"puuid": str})
    sel = ov
    if a.name: sel = ov[ov.player.str.contains(a.name, case=False, na=False)]
    if a.steam: sel = ov[ov.puuid.str.lstrip("S") == a.steam.lstrip("S")]
    if sel.empty: print("No player matched."); return
    base = os.path.join(a.dir, "players")
    src_t = os.path.getmtime(d("cs_player_overall.csv"))
    def done(r):   # folder exists and was built after the current parameter tables
        f = os.path.join(base, f"{safe(r.player)}_{r.puuid[-8:]}", "summary.md")
        return os.path.exists(f) and os.path.getmtime(f) > src_t
    todo = sel if a.redo or a.name or a.steam else sel[~sel.apply(done, axis=1)]
    print(f"{len(sel) - len(todo)} already built, {len(todo)} to build")
    ids = set(todo.puuid)
    print(f"Building data for {len(ids)} player(s)")
    R = pd.read_csv(d("cs_player_rounds.csv"), dtype={"puuid": str}, low_memory=False); R = R[R.puuid.isin(ids)]
    K = pd.read_csv(d("cs_kills.csv"), dtype={"killer": str, "victim": str, "flash_assist_by": str}, low_memory=False)
    K = K[K.killer.isin(ids) | K.victim.isin(ids)]
    A = pd.read_csv(d("cs_assists.csv"), dtype={"assistant": str}); A = A[A.assistant.isin(ids)]
    tabs = {n: pd.read_csv(d(f), dtype={"puuid": str}) for n, f in
            [("matches", "cs_player_match.csv"), ("by_map", "cs_player_by_map.csv"), ("by_side", "cs_player_by_side.csv"),
             ("by_role", "cs_player_by_role.csv"), ("by_context", "cs_player_by_context.csv")]}
    tabs = {n: t[t.puuid.isin(ids)] for n, t in tabs.items()}
    role_tot = pd.read_csv(d("cs_player_by_role.csv"))
    role_tot = role_tot[role_tot.rounds >= 100].groupby(["role", "side"])[[c for c in KEY if c in role_tot]].median()
    os.makedirs(base, exist_ok=True)
    index = []
    Rg = dict(tuple(R.groupby("puuid"))); Kk = dict(tuple(K.groupby("killer"))); Kv = dict(tuple(K[K.friendly == 0].groupby("victim")))
    Ag = dict(tuple(A.groupby("assistant"))); Tg = {n: dict(tuple(t.groupby("puuid"))) for n, t in tabs.items()}
    empty = lambda df: df.iloc[0:0]
    for _, p in todo.iterrows():
        pid, name = p.puuid, p.player
        folder = os.path.join(base, f"{safe(name)}_{pid[-8:]}"); os.makedirs(folder, exist_ok=True)
        r = Rg.get(pid, empty(R)).sort_values(["game_start", "match_id", "round"])
        r.to_csv(os.path.join(folder, "rounds.csv"), index=False)
        Kk.get(pid, empty(K)).to_csv(os.path.join(folder, "kills.csv"), index=False)
        Kv.get(pid, empty(K)).to_csv(os.path.join(folder, "deaths.csv"), index=False)
        Ag.get(pid, empty(A)).to_csv(os.path.join(folder, "assists.csv"), index=False)
        sel[sel.puuid == pid].to_csv(os.path.join(folder, "overall.csv"), index=False)
        for n, t in tabs.items():
            Tg[n].get(pid, empty(t)).to_csv(os.path.join(folder, f"{n}.csv"), index=False)
        # summary
        br = Tg["by_role"].get(pid, empty(tabs["by_role"]))
        bs = Tg["by_side"].get(pid, empty(tabs["by_side"])).set_index("side")
        teams = ", ".join(r.team.value_counts().index[:4])
        dates = pd.to_datetime(r.game_start, unit="ms")
        L = [f"# {name}", "",
             f"SteamID: `{pid}` · teams: {teams} · {p.matches} matches · {p.rounds} rounds · "
             f"{dates.min():%d %b %Y} – {dates.max():%d %b %Y}",
             f"Maps: " + ", ".join(f"{m} ({n})" for m, n in r.drop_duplicates('match_id')['map'].value_counts().items()),
             f"Venue: " + ", ".join(f"{v} {n}" for v, n in r.drop_duplicates('match_id').venue.value_counts().items()), "",
             "Descriptive parameters only — no score or verdict. `role median` = median of all players with ≥ 100 rounds "
             "in that role and side, shown for reference.", "",
             "## Role labels played", "", "| Role | Side | Rounds | Matches |", "|---|---|---|---|"]
        L += [f"| {x.role} | {x.side} | {x.rounds} | {x.matches} |" for x in br.sort_values("rounds", ascending=False).itertuples()]
        L += ["", "## Overall and by side", "", "| Parameter | Overall | Attack (T) | Defense (CT) |", "|---|---|---|---|"]
        f = lambda v: "" if pd.isna(v) else (f"{v:.0f}" if isinstance(v, float) and float(v).is_integer() else f"{v:.2f}" if isinstance(v, float) else str(v))
        for c in KEY:
            if c in p:
                L.append(f"| {c} | {f(p[c])} | {f(bs[c].get('attack')) if 'attack' in bs.index else ''} | "
                         f"{f(bs[c].get('defense')) if 'defense' in bs.index else ''} |")
        for x in br.sort_values("rounds", ascending=False).itertuples():
            if x.rounds < 30: continue
            med = role_tot.loc[(x.role, x.side)] if (x.role, x.side) in role_tot.index else None
            L += ["", f"## As {x.role} ({x.side}) — {x.rounds} rounds", "", "| Parameter | Player | Role median |", "|---|---|---|"]
            row = br[(br.role == x.role) & (br.side == x.side)].iloc[0]
            for c in KEY:
                if c in row and c not in ("rounds", "matches"):
                    L.append(f"| {c} | {f(row[c])} | {f(med[c]) if med is not None and c in med else ''} |")
        L += ["", "Files: rounds.csv, matches.csv, by_map.csv, by_side.csv, by_role.csv, by_context.csv, "
              "kills.csv, deaths.csv, assists.csv, overall.csv. Definitions: ../../PARAMETER_DICTIONARY.md"]
        open(os.path.join(folder, "summary.md"), "w", encoding="utf-8").write("\n".join(L))
        index.append({"player": name, "puuid": pid, "folder": os.path.basename(folder), "rounds": p.rounds, "matches": p.matches,
                      "main_team": r.team.mode().iat[0] if len(r) else "",
                      "main_role": br.sort_values("rounds").role.iat[-1] if len(br) else ""})
    path = os.path.join(base, "players_index.csv")
    ix = pd.DataFrame(index)
    if os.path.exists(path):
        old = pd.read_csv(path, dtype={"puuid": str}); ix = pd.concat([old[~old.puuid.isin(ix.puuid)], ix]) if len(ix) else old
    if len(ix): ix.sort_values("player", key=lambda s: s.str.lower()).to_csv(path, index=False)
    print(f"Done: {len(index)} folder(s) in {base}")

if __name__ == "__main__":
    main()
