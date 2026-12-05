"""Rebuild the original large CSVs from their *_parts folders.

Every part keeps the header row, so each part can also be opened on its own.

usage:
    python merge_parts.py                 # rebuild every <name>.csv from <name>_parts/
    python merge_parts.py rounds_scored   # rebuild only files whose name contains this text

Read without merging (pandas):
    import pandas as pd, glob
    df = pd.concat(pd.read_csv(p) for p in sorted(glob.glob("valoskill_framework/rounds_scored_parts/*.csv")))
"""
import glob
import os
import sys

root = os.path.dirname(os.path.abspath(__file__))
filt = sys.argv[1] if len(sys.argv) > 1 else ""
for d in sorted(glob.glob(os.path.join(root, "**", "*_parts"), recursive=True)):
    stem = os.path.basename(d)[:-len("_parts")]
    if filt not in stem:
        continue
    parts = sorted(glob.glob(os.path.join(d, f"{stem}_part*.csv")))
    out_path = os.path.join(os.path.dirname(d), f"{stem}.csv")
    with open(out_path, "wb") as out:
        for i, p in enumerate(parts):
            with open(p, "rb") as f:
                header = f.readline()
                if i == 0:
                    out.write(header)
                while True:
                    chunk = f.read(1 << 24)
                    if not chunk:
                        break
                    out.write(chunk)
    print(f"{out_path}  <- {len(parts)} parts")
