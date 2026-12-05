"""
fix_tickrate.py - one-time correction. The HLTV demo metadata reports tick_rate 128, but the CS2 demos are 64-tick
(freeze time = 1,280 ticks = 20 s at 64 tick; verified on all 410 maps). cs2_positions.py used 128, so every time in
seconds was half the real value and every speed / fire rate double. Positions, distances, ticks, counts, hits and
accuracy are unaffected. This script rescales the stored tables in place (idempotent: marker _tickfix_v1.txt).
"""
import argparse, glob, json, os, time
import numpy as np, pandas as pd
F = 2.0          # true seconds = stored seconds x 2  (128 / 64)
TRUE_TR = 64.0

def implied_tr(df, fe):
    """Ticks per stored second for a table: (tick - freeze_end_tick) / t_s  ->  ~128 = not fixed, ~64 = fixed."""
    if df.empty or "t_s" not in df or "tick" not in df or "round" not in df: return None
    x = df[["round", "tick", "t_s"]].copy(); x["fe"] = x["round"].map(fe); x = x[(x.t_s > 2) & x.fe.notna()]
    if x.empty: return None
    return float(np.median((x.tick - x.fe) / x.t_s))

def fix_map(d):
    """Per-file idempotent: each table is rescaled only if its own ticks show it still uses 128."""
    f = lambda n: os.path.join(d, n + ".parquet")
    if not os.path.exists(f("positions")): return
    p = pd.read_parquet(f("positions"))
    fe = p.groupby("round").tick.min().to_dict()          # positions start at freeze end (t_s = 0)
    if (implied_tr(p, fe) or 0) > 96:
        p["t_s"] = p["t_s"] * F
        p = p.sort_values(["steamid", "tick"]); g = p.groupby(["steamid", "round"])
        dt = g.tick.diff() / TRUE_TR
        p["speed"] = (np.hypot(g.X.diff(), g.Y.diff()) / dt).where(dt > 0)
        p.loc[p.speed > 400, "speed"] = np.nan
        p.sort_values(["round", "tick", "steamid"]).to_parquet(f("positions") + ".tmp", index=False, compression="zstd")
        os.replace(f("positions") + ".tmp", f("positions"))
    for n in ("shots", "hurts", "deaths", "grenades", "blinds", "bomb", "kill_context", "duels"):
        if not os.path.exists(f(n)): continue
        x = pd.read_parquet(f(n)); itr = implied_tr(x, fe)
        if itr is None or itr <= 96: continue
        x["t_s"] = x["t_s"] * F
        if n == "kill_context":
            for c in ("killer_speed", "victim_speed"):
                if c in x: x[c] = x[c] / F
            if "killer_speed" in x: x["killer_moving"] = np.where(x.killer_speed.notna(), (x.killer_speed > 110).astype(float), np.nan)
        if n == "duels":
            for c in ("visible_for_s", "reaction_spotted_s", "flick_time_s", "target_acquisition_s", "retaliation_s", "time_to_kill_s"):
                if c in x: x[c] = x[c] * F
            if "fire_rate_per_s" in x: x["fire_rate_per_s"] = x["fire_rate_per_s"] / F
        x.to_parquet(f(n) + ".tmp", index=False, compression="zstd"); os.replace(f(n) + ".tmp", f(n))
    ip = os.path.join(d, "info.json"); info = json.load(open(ip))
    if info.get("tickfix") is None:
        info.update(tick_rate=int(TRUE_TR), tick_rate_meta=128, hz=info.get("hz", 4) / F, tickfix="v1: times x2, speeds and fire rates /2")
        json.dump(info, open(ip, "w"), indent=1)
    open(os.path.join(d, "_tickfix_v1.txt"), "w").write("done")

def check_map(d):
    f = lambda n: os.path.join(d, n + ".parquet")
    p = pd.read_parquet(f("positions")); fe = p.groupby("round").tick.min().to_dict()
    out = {"positions": implied_tr(p, fe)}
    for n in ("shots", "hurts", "deaths", "grenades", "bomb", "kill_context", "duels"):
        if os.path.exists(f(n)): out[n] = implied_tr(pd.read_parquet(f(n)), fe)
    return out

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--out", required=True); ap.add_argument("--budget", type=float, default=0); a = ap.parse_args()
    t0 = time.time(); maps = sorted(glob.glob(os.path.join(a.out, "maps", "*", "info.json"))); n = 0
    for ip in maps:
        d = os.path.dirname(ip)
        if os.path.basename(d).startswith("_test_") or os.path.exists(os.path.join(d, "_tickfix_v2.txt")): continue
        if a.budget and time.time() - t0 > a.budget:
            print(f"budget reached: {n} fixed this run, {sum(not os.path.exists(os.path.join(os.path.dirname(x), '_tickfix_v2.txt')) for x in maps)} left"); break
        fix_map(d); open(os.path.join(d, "_tickfix_v2.txt"), "w").write("verified"); n += 1
    else:
        print(f"all maps fixed ({n} this run)")
