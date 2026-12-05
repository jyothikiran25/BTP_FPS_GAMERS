"""
convert_to_csv.py - write every Parquet table of the positional data set as CSV.

  maps/<map>/<table>.parquet       -> maps/<map>/<table>.csv          (same folder, Parquet kept)
  players/<p>/positions/*.parquet  -> players/<p>/positions.csv       (all maps in one file, column map_uid)
  players/<p>/shots/*.parquet      -> players/<p>/shots.csv
Resumable: a CSV newer than its source is skipped. Run: python convert_to_csv.py --out <folder>
"""
import argparse, glob, os, sys, time
import pandas as pd

def newer(dst, srcs):
    return os.path.exists(dst) and all(os.path.getmtime(dst) >= os.path.getmtime(s) for s in srcs)

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default="C:/Users/P JYOTHIKIRAN/Desktop/valoskill_cs2_positions")
    a = ap.parse_args(); t0 = time.time()
    files = [f for f in glob.glob(os.path.join(a.out, "maps", "*", "*.parquet")) if "_player_cache" not in f]
    print(f"{len(files)} map tables", flush=True); n = 0
    for i, f in enumerate(files, 1):
        dst = f[:-8] + ".csv"
        if not newer(dst, [f]):
            pd.read_parquet(f).to_csv(dst + ".tmp", index=False); os.replace(dst + ".tmp", dst); n += 1
        if i % 300 == 0: print(f"  maps: {i}/{len(files)} ({time.time() - t0:.0f}s)", flush=True)
    print(f"map tables written: {n}", flush=True)
    players = sorted(glob.glob(os.path.join(a.out, "players", "*", "")))
    print(f"{len(players)} players", flush=True); n = 0
    for i, p in enumerate(players, 1):
        for sub in ("positions", "shots"):
            src = sorted(glob.glob(os.path.join(p, sub, "*.parquet")))
            if not src: continue
            dst = os.path.join(p, sub + ".csv")
            if newer(dst, src): continue
            df = pd.concat([pd.read_parquet(s).assign(map_uid=os.path.basename(s)[:-8]) for s in src], ignore_index=True)
            cols = ["map_uid"] + [c for c in df.columns if c != "map_uid"]
            df[cols].to_csv(dst + ".tmp", index=False); os.replace(dst + ".tmp", dst); n += 1
        if i % 100 == 0: print(f"  players: {i}/{len(players)} ({time.time() - t0:.0f}s)", flush=True)
    print(f"player files written: {n}. Done in {(time.time() - t0) / 60:.1f} min", flush=True)

if __name__ == "__main__":
    main()
