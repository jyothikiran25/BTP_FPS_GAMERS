"""Charts and headline numbers for the research report and portfolio site (from the real outputs)."""
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FW = os.path.dirname(HERE)
OUT = os.path.join(HERE, "charts")
os.makedirs(OUT, exist_ok=True)
E = "utf-8-sig"
INK, MUTED, ACC, ACC2, GRID = "#1d2433", "#6b7385", "#d4475a", "#2f6fb0", "#e3e6ec"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "axes.edgecolor": MUTED, "axes.labelcolor": INK,
                     "xtick.color": INK, "ytick.color": INK, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True})
S = {}


def save(fig, name):
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, name), dpi=200)
    plt.close(fig)


# 1. VALORANT data size, PScore by loadout, blind spots, swing by situation
r = pd.read_csv(os.path.join(FW, "rounds_scored.csv"), encoding=E, low_memory=False,
                usecols=["match_id", "puuid", "role", "won", "loadout_value", "PScore"])
S["val_matches"], S["val_rounds"], S["val_players"] = int(r.match_id.nunique()), len(r), int(r.puuid.nunique())
bins = [-1, 1000, 2000, 3000, 4000, 10000]
lab = ["< 1k", "1–2k", "2–3k", "3–4k", "4k +"]
r["lb"] = pd.cut(r.loadout_value, bins, labels=lab)
g = r.groupby("lb", observed=True).agg(p=("PScore", "mean"), w=("won", "mean"))
S["val_loadout"] = {k: [round(a, 1), round(b * 100, 1)] for k, a, b in zip(g.index.astype(str), g.p, g.w)}
fig, ax = plt.subplots(figsize=(6.4, 3.3))
ax.bar(lab, g.p, color=[ACC if x == "1–2k" else ACC2 for x in lab], width=0.6)
for i, (p, w) in enumerate(zip(g.p, g.w)):
    ax.text(i, p + 0.3, f"{p:.1f}\nwin {w:.0%}", ha="center", va="bottom", fontsize=8.5, color=INK)
ax.set_ylim(35, 57); ax.set_ylabel("Mean PScore"); ax.set_xlabel("Player loadout value (credits)")
ax.set_title("VALORANT: performance by loadout value (force buys are worst)", loc="left", fontsize=10.5, color=INK)
save(fig, "val_loadout.png")
del r

k = pd.read_csv(os.path.join(FW, "kills_scored.csv"), encoding=E, low_memory=False,
                usecols=["friendly", "situation", "swing", "unwatched_angle", "isolated_death", "killer_won_round",
                         "weapon"])
k = k[k.friendly == 0]
S["val_kills"] = len(k)
sit = ["5v5", "4v4", "3v3", "2v2", "1v1", "4v5", "3v4", "2v3", "1v2"]
sw = k.groupby("situation").swing.mean().reindex(sit) * 100
S["val_swing"] = {a: round(b, 1) for a, b in sw.items()}
fig, ax = plt.subplots(figsize=(6.4, 3.1))
ax.bar(sit, sw, color=ACC2, width=0.6)
for i, v in enumerate(sw):
    ax.text(i, v + 0.6, f"{v:.0f}%", ha="center", fontsize=8.5, color=INK)
ax.set_ylabel("Win chance added per kill (%)"); ax.set_xlabel("Players alive (killer team v enemy) before the kill")
ax.set_title("VALORANT: Round Swing grows as fewer players remain", loc="left", fontsize=10.5, color=INK)
save(fig, "val_swing.png")
S["val_unwatched"] = round(k.unwatched_angle.mean() * 100, 1)
S["val_isolated"] = round(k.isolated_death.mean() * 100, 1)
S["val_unwatched_win"] = round(k[k.unwatched_angle == 1].killer_won_round.mean() * 100, 1)
S["val_watched_win"] = round(k[k.unwatched_angle == 0].killer_won_round.mean() * 100, 1)
del k

a = pd.read_csv(os.path.join(FW, "player_assessment.csv"), encoding=E)
S["val_verdicts"] = a.verdict.value_counts().to_dict()
S["val_status"] = a.status.value_counts().to_dict()

# 2. Task validity (VALORANT + CS:GO), numbers from the framework logs
val = {"Controller A": 57.4, "Controller D": 45.5, "Duelist A": 35.9, "Duelist D": 29.8, "Initiator A": 22.0,
       "Initiator D": 19.2, "Sentinel A": 55.1, "Sentinel D": 41.2}
csg = {"AWPer T": 47.8, "AWPer CT": 41.9, "Entry T": 43.2, "Lurker T": 52.4, "Support T": 27.4, "Anchor CT": 36.0,
       "Rotator CT": 31.5}
fig, axs = plt.subplots(1, 2, figsize=(7.6, 3.3))
for ax, d, t, c in [(axs[0], val, "VALORANT (4,455 matches)", ACC), (axs[1], csg, "CS:GO pro (1,558 maps)", ACC2)]:
    ax.barh(list(d)[::-1], list(d.values())[::-1], color=c, height=0.6)
    for i, v in enumerate(list(d.values())[::-1]):
        ax.text(v + 0.8, i, f"+{v:.0f}", va="center", fontsize=8, color=INK)
    ax.set_title(t, loc="left", fontsize=10, color=INK); ax.set_xlim(0, 66)
    ax.set_xlabel("Win-rate uplift when task done (pts)")

fig.suptitle("Task validity: every role task raises the round win rate", x=0.02, ha="left", fontsize=10.5, color=INK)
save(fig, "task_validity.png")

# 3. External validation vs HLTV-style rating (1,988 CS2 maps)
pm = pd.read_csv(os.path.join(FW, "cs", "output_hltv", "hltv_pscore_vs_rating.csv"), encoding=E)
S["hltv_r_map"] = round(pm[["PScore", "hltv_rating"]].corr().iloc[0, 1], 2)
pl = pm.groupby("puuid").agg(maps=("match_id", "size"), PScore=("PScore", "mean"), rating=("hltv_rating", "mean"))
pl = pl[pl.maps >= 10]
S["hltv_r_player"], S["hltv_players"] = round(pl[["PScore", "rating"]].corr().iloc[0, 1], 2), len(pl)
fig, ax = plt.subplots(figsize=(5.2, 3.7))
ax.scatter(pl.rating, pl.PScore, s=9, alpha=0.45, color=ACC2, edgecolors="none")
m, b = np.polyfit(pl.rating, pl.PScore, 1)
xs = np.linspace(pl.rating.min(), pl.rating.max(), 50)
ax.plot(xs, m * xs + b, color=ACC, lw=2)
ax.set_xlabel("HLTV-style rating (player mean)"); ax.set_ylabel("PScore (player mean)")
ax.set_title(f"CS2: PScore vs HLTV-style rating, r = {S['hltv_r_player']} ({len(pl)} players)", loc="left",
             fontsize=10, color=INK)
save(fig, "hltv_validation.png")

# 4. CS2 economy replication
bw = pd.read_csv(os.path.join(FW, "cs", "output_cs2_economy", "cs2_buy_type_win_rates.csv"), encoding=E)
order = ["Eco", "Low Buy", "Half Buy", "Hero Low Buy", "Hero Half Buy", "Full Buy"]
tot = bw.groupby("buy").apply(lambda x: np.average(x.round_win_rate, weights=x.rounds), include_groups=False).reindex(order)
S["cs2_buy_win"] = {kk: round(vv * 100, 1) for kk, vv in tot.items()}
sr = pd.read_csv(os.path.join(FW, "cs", "output_cs2_economy", "cs2_second_round_decisions.csv"), encoding=E)
sr.columns = ["side", "buy", "actual", "optimal"]
S["cs2_second_round"] = sr.round(1).to_dict(orient="records")
fig, axs = plt.subplots(1, 2, figsize=(7.6, 3.2))
axs[0].bar([o.replace(" Buy", "").replace("Hero ", "Hero\n") for o in order], tot * 100, color=[ACC2] * 5 + [ACC], width=0.6)
for i, v in enumerate(tot * 100):
    axs[0].text(i, v + 1, f"{v:.0f}%", ha="center", fontsize=8, color=INK)
axs[0].set_ylabel("Round win rate"); axs[0].set_title("Round win rate by buy type", loc="left", fontsize=10)
axs[0].tick_params(axis="x", labelsize=8)
t = sr[sr.side == "t"].set_index("buy").reindex(["Eco", "Low Buy", "Half Buy"])
x = np.arange(3)
axs[1].bar(x - 0.18, t.actual, 0.36, color=MUTED, label="Teams actually")
axs[1].bar(x + 0.18, t.optimal, 0.36, color=ACC, label="Model optimum")
axs[1].set_xticks(x, ["Eco", "Low", "Half buy"]); axs[1].set_ylabel("% of rounds")
axs[1].set_title("T side after losing the pistol round", loc="left", fontsize=10); axs[1].legend(fontsize=8, frameon=False)
fig.suptitle("CS2 pro economy (1,977 maps): replication of Xenopoulos et al. 2021", x=0.02, ha="left",
             fontsize=10.5, color=INK)
save(fig, "cs2_economy.png")

# 5. CS:GO roles behave as expected
rv = pd.read_csv(os.path.join(FW, "cs", "output", "cs_role_validation.csv"), encoding=E)
S["csgo_roles"] = rv.round(2).to_dict(orient="records")

json.dump(S, open(os.path.join(HERE, "stats.json"), "w", encoding="utf-8"), indent=1, default=str)
print(json.dumps(S, indent=1, default=str)[:3000])
