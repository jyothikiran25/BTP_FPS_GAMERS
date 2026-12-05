"""Download a sample of professional CS2 demos from Hugging Face (cs2povarchive/cs2-demos,
Apache-2.0) to drive D:, spread round-robin across events and series. Split demos
("-p1", "-p2" = parts of one map) are skipped because they hold incomplete matches.
Re-run to resume.   Usage: python download_cs2.py [N=60] [D:/valoskill_cs2/demos]
"""
import collections
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import requests

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
REPO = "cs2povarchive/cs2-demos"
N = int(sys.argv[1]) if len(sys.argv) > 1 else 60
OUT = sys.argv[2] if len(sys.argv) > 2 else "D:/valoskill_cs2/demos"
os.makedirs(OUT, exist_ok=True)

info = requests.get(f"https://huggingface.co/api/datasets/{REPO}", params={"blobs": "true"}, timeout=60).json()
dem = [f for f in info["siblings"] if f["rfilename"].endswith(".dem") and not re.search(r"-p\d+\.dem$", f["rfilename"])]
by_event = collections.defaultdict(list)
for f in dem:
    by_event[f["rfilename"].split("/")[0]].append(f)
pick, i = [], 0
while len(pick) < N and any(i < len(v) for v in by_event.values()):
    for v in by_event.values():
        if i < len(v) and len(pick) < N:
            pick.append(v[i])
    i += 1
json.dump([[f["rfilename"], f["size"]] for f in pick], open(os.path.join(OUT, "..", "picked.json"), "w"), indent=1)
print(f"{len(pick)} demos, {sum(f['size'] for f in pick) / 2**30:.1f} GB -> {OUT}", flush=True)


def fetch(f):
    name = f["rfilename"].split("/", 1)[1].replace("/", "__")
    path = os.path.join(OUT, name)
    if os.path.exists(path) and os.path.getsize(path) == f["size"]:
        return True
    url = f"https://huggingface.co/datasets/{REPO}/resolve/main/{f['rfilename']}"
    for attempt in range(4):
        try:
            with requests.get(url, stream=True, timeout=300) as r:
                r.raise_for_status()
                with open(path + ".part", "wb") as fh:
                    for chunk in r.iter_content(8 * 2**20):
                        fh.write(chunk)
            if os.path.getsize(path + ".part") == f["size"]:
                os.replace(path + ".part", path)
                return True
            print(f"  size mismatch {name}, retrying", flush=True)
        except (requests.RequestException, OSError) as e:
            print(f"  retry {attempt + 1} {name}: {type(e).__name__}", flush=True)
            time.sleep(15 * (attempt + 1))
    return False


ok = 0
with ThreadPoolExecutor(3) as ex:
    for n, res in enumerate(ex.map(fetch, pick), 1):
        ok += res
        print(f"  {n}/{len(pick)} done ({ok} ok)", flush=True)
print(f"Finished: {ok} of {len(pick)} demos", flush=True)
