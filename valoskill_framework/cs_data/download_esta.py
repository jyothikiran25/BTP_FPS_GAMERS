"""Download the ESTA dataset (1,558 parsed CS:GO pro demos, CC-BY-SA 4.0) from GitHub.
Xenopoulos et al., "ESTA: An Esports Trajectory and Action Dataset" (github.com/pnxenopoulos/esta).
Re-run to resume: files already downloaded are skipped.
"""
import os
import sys
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from concurrent.futures import ThreadPoolExecutor


def fetch(job):
    url, path = job
    for attempt in range(4):
        try:
            r = requests.get(url, timeout=180, headers={"User-Agent": "Mozilla/5.0"})
            r.raise_for_status()
            with open(path + ".part", "wb") as f:
                f.write(r.content)
            os.replace(path + ".part", path)
            return True
        except (requests.RequestException, OSError) as e:
            print(f"  retry {attempt + 1} {os.path.basename(path)}: {type(e).__name__}", flush=True)
            time.sleep(10 * (attempt + 1))
    return False


for sub in ("lan", "online"):
    out = os.path.join(HERE, "esta", sub)
    os.makedirs(out, exist_ok=True)
    urls = [u.strip() for u in open(os.path.join(HERE, f"urls_{sub}.txt")) if u.strip()]
    jobs = [(u, os.path.join(out, u.rsplit("/", 1)[1])) for u in urls]
    todo = [j for j in jobs if not (os.path.exists(j[1]) and os.path.getsize(j[1]) > 0)]
    print(f"{sub}: {len(jobs) - len(todo)} already here, downloading {len(todo)} (6 at a time)", flush=True)
    ok = 0
    with ThreadPoolExecutor(6) as ex:
        for n, res in enumerate(ex.map(fetch, todo), 1):
            ok += res
            if n % 50 == 0:
                print(f"  {sub}: {n}/{len(todo)}", flush=True)
    print(f"{sub}: {ok} downloaded, {len(todo) - ok} failed", flush=True)
