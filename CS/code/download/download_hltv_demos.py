"""Download CS2 pro demos scraped from HLTV (blanchon/cs2_dataset_demo, CC-BY-4.0) to drive D:.

Selection: maps of the teams that play most often in HLTV-starred matches, so the same
players collect many rounds (needed for individual verdicts). Already-downloaded demos and
the 60 cs2povarchive demos are not repeated. Re-run to resume.
Usage: python download_hltv_demos.py [N=60] [D:/valoskill_cs2/demos]
"""
import glob
import os
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import requests

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
REPO = "blanchon/cs2_dataset_demo"
HERE = os.path.dirname(os.path.abspath(__file__))
N = int(sys.argv[1]) if len(sys.argv) > 1 else 60
OUT = sys.argv[2] if len(sys.argv) > 2 else "D:/valoskill_cs2/demos"
os.makedirs(OUT, exist_ok=True)

meta = pd.concat(pd.read_parquet(f, columns=["file_name", "match_id", "event", "team1", "team2", "stars",
                                              "map_name", "match_date", "demo_bytes"])
                 for f in glob.glob(os.path.join(HERE, "hltv_cs2_meta", "*.parquet")))
have = {os.path.basename(p).split("-")[0] for p in glob.glob(os.path.join(OUT, "*.dem"))}
meta = meta[~meta["match_id"].astype(str).isin(have)]
starred = meta[meta["stars"] >= 1]
teams = Counter(list(starred["team1"]) + list(starred["team2"]))
top = [t for t, _ in teams.most_common(8)]
print("Teams chosen (most maps in starred matches):", top, flush=True)
pick = starred[starred["team1"].isin(top) | starred["team2"].isin(top)].sort_values("match_date").tail(N)
print(f"{len(pick)} demos, {pick['demo_bytes'].sum() / 2**30:.1f} GB -> {OUT}", flush=True)
pick.to_csv(os.path.join(HERE, "hltv_demos_picked.csv"), index=False)


def fetch(row):
    name = f"{row.match_id}-hltv__{os.path.basename(row.file_name)}"
    path = os.path.join(OUT, name)
    if os.path.exists(path) and os.path.getsize(path) == row.demo_bytes:
        return True
    url = f"https://huggingface.co/datasets/{REPO}/resolve/main/{row.file_name}"
    for attempt in range(4):
        try:
            with requests.get(url, stream=True, timeout=300) as r:
                r.raise_for_status()
                with open(path + ".part", "wb") as fh:
                    for chunk in r.iter_content(8 * 2**20):
                        fh.write(chunk)
            if os.path.getsize(path + ".part") == row.demo_bytes:
                os.replace(path + ".part", path)
                return True
        except (requests.RequestException, OSError) as e:
            print(f"  retry {attempt + 1} {name}: {type(e).__name__}", flush=True)
            time.sleep(15 * (attempt + 1))
    return False


ok = 0
with ThreadPoolExecutor(3) as ex:
    for n, res in enumerate(ex.map(fetch, pick.itertuples()), 1):
        ok += res
        print(f"  {n}/{len(pick)} done ({ok} ok)", flush=True)
print(f"Finished: {ok} of {len(pick)} demos", flush=True)
