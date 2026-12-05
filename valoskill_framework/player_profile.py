"""
player_profile.py - pull ONE player's complete data out of a large scored dataset.

Run the full framework on the whole dataset first (the role and context models
need everyone's rounds to learn what "normal" is), then:

  python player_profile.py --riot "Name#TAG"
  python player_profile.py --puuid <puuid> [--puuid <second account>]

A player is identified by their PUUID (Riot's permanent account ID). A Riot ID
is only used to look the PUUID up, because names can change and can repeat.
Several --puuid values merge accounts that belong to the same person.

  python player_profile.py --all [--min-rounds 100]     one folder per player

Inputs : rounds_scored.csv, kills_scored.csv, assists_scored.csv, player_assessment.csv
         (all from valoskill.py; the last three are optional)
Output : folder player_<name>/ (or players/<name>_<puuid8>/ with --all) with
           rounds.csv    every round of the player, all metrics + context
           matches.csv   one row per match
           context.csv   performance in each situation (buy, pressure, streak, side, map, agent)
           kills.csv     every kill and death involving the player (with context and swing)
           assists.csv   every assist by the player (utility / damage, context, swing share)
           assessment.csv  verdict, shrunk score, CI, strengths / weaknesses per role
           summary.txt   sample-size check, assessment and 95% confidence intervals
         --all also writes players/index.csv (one line per player).
"""
import argparse
import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # player names can be Korean/Japanese/...
import os
import re

import numpy as np
import pandas as pd

MIN_ROUNDS = 200       # below this, individual results are flagged as unreliable
N_BOOT = 1000          # bootstrap resamples (over matches) for confidence intervals
RNG = np.random.default_rng(0)


def find_puuids(df, riot_id=None, puuids=None):
    if puuids:
        missing = [p for p in puuids if p not in set(df["puuid"])]
        if missing:
            raise SystemExit(f"PUUID not in dataset: {missing}")
        return list(puuids)
    hits = df[df["player"].str.lower() == riot_id.lower()]
    if hits.empty:                                  # allow "Name" without tag
        hits = df[df["player"].str.lower().str.split("#").str[0] == riot_id.lower()]
    ids = hits["puuid"].unique().tolist()
    if not ids:
        raise SystemExit(f"No player called '{riot_id}' in the dataset")
    if len(ids) > 1:
        names = hits.drop_duplicates("puuid")[["puuid", "player"]].to_string(index=False)
        raise SystemExit(f"'{riot_id}' matches several accounts - pick with --puuid:\n{names}")
    return ids


def boot_ci(rounds, col):
    """95% CI of the player's mean, resampling whole matches (rounds in a match are not independent)."""
    per_match = [g[col].dropna().values for _, g in rounds.groupby("match_id")]
    per_match = [m for m in per_match if len(m)]
    if len(per_match) < 3:
        return (np.nan, np.nan)
    means = []
    for _ in range(N_BOOT):
        pick = RNG.integers(0, len(per_match), len(per_match))
        means.append(np.concatenate([per_match[i] for i in pick]).mean())
    return tuple(np.percentile(means, [2.5, 97.5]))


def match_table(r):
    most = lambda s: s.mode().iat[0] if not s.mode().empty else ""     # CS has no agents
    agg = {"map": ("map", "first"), "agent": ("agent", most),
           "role": ("role", most), "rounds": ("round", "size"),
           "rounds_won": ("won", "sum"), "kills": ("kills", "sum"), "deaths": ("deaths", "sum"),
           "PScore": ("PScore", "mean"), "TCS": ("TCS", "mean"), "spent": ("spent", "sum")}
    for c in ["CAP", "credits_wasted", "credits_saved", "round_swing"]:
        if c in r:
            agg[c] = (c, "sum" if c.startswith("credits") else "mean")
    t = r.groupby("match_id").agg(**agg).round(3)
    if "game_start" in r and r["game_start"].notna().any():
        t["game_start"] = pd.to_datetime(r.groupby("match_id")["game_start"].first(), unit="ms")
        t = t.sort_values("game_start")
    return t.reset_index()


def context_table(r):
    d = r.copy()
    parts = []
    if "pressure" in d:
        d["pressure_round"] = d["pressure"].map({1: "pressure", 0: "normal"})
    if "loss_streak" in d:
        d["loss_streak_bucket"] = pd.cut(d["loss_streak"], [-1, 0, 1, 99],
                                         labels=["0", "1", "2+"]).astype(str)
    for ctx in ["buy_matchup", "own_buy", "opp_buy", "pressure_round", "loss_streak_bucket",
                "side", "map", "agent", "econ_class"]:
        if ctx not in d:
            continue
        agg = dict(rounds=("PScore", "size"), PScore=("PScore", "mean"),
                   task_done_rate=("task_done", "mean"), win_rate=("won", "mean"),
                   avg_spent=("spent", "mean"))
        if "CAP" in d:
            agg["CAP"] = ("CAP", "mean")
        t = d.groupby(ctx).agg(**agg).reset_index().rename(columns={ctx: "value"})
        t.insert(0, "context", ctx)
        parts.append(t)
    return pd.concat(parts).round(3)


def build_profile(df, ids, out, kills=None, assists=None, assess=None):
    """Write one player's folder and return the summary text."""
    r = df[df["puuid"].isin(ids)].copy()
    name = r.sort_values(["game_start", "round"] if "game_start" in r else ["match_id", "round"])["player"].iloc[-1]
    os.makedirs(out, exist_ok=True)
    r.to_csv(f"{out}/rounds.csv", index=False, encoding="utf-8-sig")
    match_table(r).to_csv(f"{out}/matches.csv", index=False, encoding="utf-8-sig")
    ctx = context_table(r)
    ctx.to_csv(f"{out}/context.csv", index=False, encoding="utf-8-sig")
    files = ["rounds.csv", "matches.csv", "context.csv"]
    if kills is not None:
        k = kills[kills["killer"].isin(ids) | kills["victim"].isin(ids)].copy()
        k.insert(0, "event", np.where(k["killer"].isin(ids), "kill", "death"))
        k.to_csv(f"{out}/kills.csv", index=False, encoding="utf-8-sig")
        files.append("kills.csv")
    if assists is not None:
        assists[assists["assistant"].isin(ids)].to_csv(f"{out}/assists.csv", index=False, encoding="utf-8-sig")
        files.append("assists.csv")
    if assess is not None:
        mine = assess[assess["puuid"].isin(ids)]
        mine.to_csv(f"{out}/assessment.csv", index=False, encoding="utf-8-sig")
        files.append("assessment.csv")

    lines = [f"Player: {name}   accounts: {len(ids)}   matches: {r['match_id'].nunique()}   rounds: {len(r)}",
             f"PUUID: {', '.join(ids)}", "",
             f"Rounds per role (individual results need >= {MIN_ROUNDS}):"]
    for role, n in r["role"].value_counts().items():
        flag = "ok" if n >= MIN_ROUNDS else "TOO FEW - treat as indicative only"
        lines.append(f"  {role:10s} {n:5d}  {flag}")
    if assess is not None and not mine.empty:
        lines += ["", "Assessment (shrunk PScore, verdict, profile):",
                  mine[["role", "rounds", "status", "PScore", "CI_low", "CI_high", "percentile_in_role",
                        "verdict", "strengths", "weaknesses"]].round(1).to_string(index=False)]
    rows = []
    for role, rr in r.groupby("role"):
        role_all = df[df["role"] == role]
        for col in ["PScore", "TCS", "CAP", "EE"]:
            if col not in rr:
                continue
            lo, hi = boot_ci(rr, col)
            rows.append({"role": role, "metric": col, "player": rr[col].mean(),
                         "CI_low": lo, "CI_high": hi, "role_avg": role_all[col].mean(),
                         "rounds": rr[col].notna().sum()})
    lines += ["", "Player vs role average (95% CI over matches):", pd.DataFrame(rows).round(2).to_string(index=False)]
    if "CAP" in ctx:
        show = ctx[ctx["context"].isin(["buy_matchup", "pressure_round", "loss_streak_bucket"])]
        lines += ["", "Context (CAP = above/below what the situation usually gives):",
                  show[["context", "value", "rounds", "PScore", "CAP", "task_done_rate", "win_rate"]]
                  .to_string(index=False)]
    lines += ["", f"Files: {', '.join(files)}"]
    text = "\n".join(lines)
    with open(f"{out}/summary.txt", "w", encoding="utf-8") as f:
        f.write(text + "\n")
    return name, text


def _read(path):
    return pd.read_csv(path, low_memory=False, encoding="utf-8-sig") if os.path.exists(path) else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--riot", help='Riot ID, e.g. "Name#TAG"')
    ap.add_argument("--puuid", action="append", help="PUUID (repeat to merge accounts)")
    ap.add_argument("--all", action="store_true", help="one folder per player under players/")
    ap.add_argument("--min-rounds", type=int, default=100,
                    help="with --all: only players with at least this many rounds (default 100)")
    ap.add_argument("--rounds", default="rounds_scored.csv")
    ap.add_argument("--kills", default="kills_scored.csv")
    ap.add_argument("--assists", default="assists_scored.csv")
    ap.add_argument("--assessment", default="player_assessment.csv")
    a = ap.parse_args()
    if not (a.riot or a.puuid or a.all):
        ap.error("give --riot, --puuid or --all")

    df = pd.read_csv(a.rounds, low_memory=False, encoding="utf-8-sig")
    kills = _read(a.kills) if os.path.exists(a.kills) else _read("kills.csv")
    assists, assess = _read(a.assists), _read(a.assessment)

    if not a.all:
        ids = find_puuids(df, a.riot, a.puuid)
        name = df[df["puuid"].isin(ids)]["player"].iloc[-1]
        out = "player_" + re.sub(r"[^\w-]+", "_", name)
        print(build_profile(df, ids, out, kills, assists, assess)[1])
        print(f"\nSaved to {out}/")
        return

    counts = df.groupby("puuid").size()
    keep = counts[counts >= a.min_rounds].index
    print(f"Building folders for {len(keep)} of {len(counts)} players (>= {a.min_rounds} rounds)")
    index = []
    for i, pid in enumerate(keep, 1):
        name = df.loc[df["puuid"] == pid, "player"].iloc[-1]
        # VALORANT PUUIDs differ at the start; SteamIDs (S7656119...) only at the end
        tag = pid[-8:] if str(pid).startswith("S7656") else pid[:8]
        out = os.path.join("players", re.sub(r"[^\w-]+", "_", name).strip("_")[:40] + "_" + tag)
        build_profile(df, [pid], out, kills, assists, assess)
        r = df[df["puuid"] == pid]
        row = {"player": name, "puuid": pid, "folder": out, "rounds": len(r),
               "matches": r["match_id"].nunique(), "main_role": r["role"].mode().iat[0],
               "PScore": r["PScore"].mean(), "win_rate": r["won"].mean()}
        if assess is not None:
            m = assess[(assess["puuid"] == pid) & (assess["role"] == row["main_role"])]
            if not m.empty:
                row.update(verdict=m["verdict"].iat[0], status=m["status"].iat[0],
                           strengths=m["strengths"].iat[0], weaknesses=m["weaknesses"].iat[0])
        index.append(row)
        if i % 25 == 0:
            print(f"  {i}/{len(keep)}")
    pd.DataFrame(index).sort_values("rounds", ascending=False).round(3).to_csv("players/index.csv", index=False, encoding="utf-8-sig")
    print(f"Done: players/<name>_<puuid8>/ x {len(keep)}, list in players/index.csv")


if __name__ == "__main__":
    main()
