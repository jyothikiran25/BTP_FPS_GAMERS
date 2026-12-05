# ValoSkill — role-based player assessment for VALORANT

A PandaSkill-style framework (De Bois et al., 2025) adapted to VALORANT, with a
combat + objective score per role and an economic layer.

## Files

| File | What it does |
|---|---|
| `valorant_role_metrics.py` | Reads Riot match-v1 JSON files and builds `role_rounds.csv` (one row per player per round) and `kills.csv` (one row per kill with the game state before it) |
| `valoskill.py` | The framework: objective checks → per-role PScore → rating → economy report |
| `henrik_collect.py` | Downloads a player's matches from the HenrikDev API and converts them to Riot's match format |
| `player_profile.py` | Pulls ONE player's complete data (all rounds, context, matches, kills) out of the scored dataset |

## Run

```
pip install pandas numpy scikit-learn scipy openskill xgboost requests

# 1. download data (free key: https://api.henrikdev.xyz/dashboard/)
export HENRIK_API_KEY="HDEV-xxxx"          # Windows PowerShell: $env:HENRIK_API_KEY="HDEV-xxxx"
python henrik_collect.py --riot "Name#TAG" --region ap --matches 30

# 2. extract and score
python valorant_role_metrics.py data/riot
python valoskill.py role_rounds.csv kills.csv
```

Then, for one player (run the framework on the WHOLE dataset first):

```
python player_profile.py --riot "Name#TAG"
python player_profile.py --puuid <puuid> --puuid <second account>
```

Players are identified by **PUUID** (Riot's permanent account ID); a Riot ID is
only used to look it up, because names can change and repeat. If a player renamed,
the framework shows their latest name everywhere. The profile folder holds
`rounds.csv`, `matches.csv`, `context.csv`, `kills.csv`, and the printout gives a
sample-size check (≥ 200 rounds per role) and 95% bootstrap confidence intervals
(resampling whole matches) against the role average.

Outputs: `rounds_scored.csv`, `player_report.csv`, `role_weights.csv`,
`report_by_side.csv`, `report_by_agent.csv`, `report_by_map.csv`, `report_by_context.csv`.

Contextual event datasets (report-only, never model inputs):

| File | One row per | Context |
|---|---|---|
| `kills_scored.csv` | kill (`kill_id` = match_round_killNo) | weapon (or "Ability"), both players' agent/role/gun/armor, situation (e.g. 4v3), buy types, score, spike, positions, callout region, distance, trade / got traded, first kill, win prob before/after, Round Swing, eco weight, exit / important kill |
| `assists_scored.csv` | assist | assist type (utility = 0 damage to the victim, damage), assistant agent/role/side, situation, linked kill's swing and the assist's share (30% split between assistants) |

`kills.csv` / `assists.csv` from the extractor hold the same events before the
win-probability model is applied. `python henrik_collect.py --reconvert` rebuilds
`data/riot/` from the cached raw files without calling the API.

## Score structure

```
PScore (0–100, percentile within role)
├── Combat          kills, eco-adjusted kills, assists, deaths, damage, clutch kills
└── Objective
    ├── Role objective   2 checks per role and side (below)
    ├── Team objective   planted/defused spike, alive at plant, post-plant/retake kills and utility
    └── Team support     trades, utility assists, deaths that got traded
```

**Eco-adjusted kills** (idea from HLTV Rating 3.0): each kill is weighted by how
likely the killer's loadout class (eco / light / rifle / operator) was to win
that duel, learned from the data. Even duel = 1.0; a rifle killing an eco ≈ 0.5;
an eco killing a rifle ≈ 1.5.

## Report-only metrics

These depend on the round result, so they are not model inputs (that would leak
the answer); they are reported next to the score.

| Metric | Meaning |
|---|---|
| Round Swing % | Avg change in the team's round-win probability from the player's kills, assists and deaths (Xenopoulos et al., 2020). A round win-probability model is trained on alive counts, team loadouts, spike and time. Killer 70%, assisters 30%, victim −100% |
| Exit kill % | Share of kills made when the team was already almost certain to lose (win prob < 10%) |
| 2K+ / 3K+ rate | Multi-kill rounds |
| Clutches, clutch win % | Rounds as last player alive vs ≥1 enemy, and how many were won |
| FK conversion % | Team win rate after the player's opening kill (Duelist entry value) |
| Save rate %, credits saved | Lost rounds where the player survived and kept their gun |
| PScore std | Consistency (lower = steadier) |
| Sentinel delay (s) | How much later the enemy planted on the Sentinel's site vs that site's average |
| Utility assists per cast | Utility efficiency (uses Riot's match-level ability casts) |
| Win % with / without ult | Ultimate impact (only if Riot provides per-round ability data) |

### Aim & awareness, clutches, important kills, opponent MVP

| Metric | Meaning |
|---|---|
| Headshot % | Headshots ÷ all hits on enemies (Riot damage events) |
| Aim duels won / lost, aim duel win % | Kills/deaths where the victim was **facing** the killer (within 45°), i.e. a real aim fight |
| Blindside kills | Kills on enemies looking more than 90° away (positioning/timing rather than aim) |
| Caught-off-guard deaths, % | Deaths while looking more than 90° away from the killer (awareness / crosshair placement) |
| Clutch 1v1 / 1v2 / 1v3+ and win % | Clutch attempts and win rate by situation |
| Important kills, % | Kills that added ≥ 15 percentage points of round-win chance (from Round Swing) |
| Times team MVP | Matches where the player had the highest average PScore on their team |
| Kills on / deaths to opponent MVP, MVP duel diff | How the player did against the other team's best player that match |

**Facing directions:** Riot records each player's `viewRadians` at every kill, but
not its zero direction. The framework calibrates it from the data (killers are
almost always looking at their victim) and prints the calibration check; if fewer
than half of killers line up within 30°, the aim-duel metrics are skipped.
Crosshair placement and reaction time *between* kills are not in Riot's data.

Breakdowns by **side**, **agent** and **map** are saved as separate CSVs.

## Contextual assessment

The same stats mean different things in different situations, so each round's
PScore is compared with what that **situation** normally produces for the role.

**Context used** (all known at the start of the round, so nothing leaks the result):

| Context | Definition |
|---|---|
| Buy type | Team loadout ÷ 5 per player: eco < 1000, force < 3000, full ≥ 3000; rounds 1 and 13 = pistol |
| Buy matchup | Own buy vs enemy buy → advantage / even / disadvantage / pistol |
| Pressure round | Overtime, either team on match point, or both teams on ≥ 9 rounds |
| Elimination round | Enemy on match point, or overtime |
| Loss streak | Rounds the team lost in a row just before this one |
| Also | Side, score, loadout gap |

**Method:** per role, a gradient-boosted regressor predicts the PScore (and TCS)
from context only, out-of-fold by match.
**CAP (Context-Adjusted Performance) = PScore − expected PScore for that context.**
CAP > 0 means the player did better than the situation usually allows.

| Report column | Meaning |
|---|---|
| CAP / CAP_task | Overall context-adjusted performance / task completion |
| CAP_buy_disadvantage / even / advantage, CAP_pistol | CAP by buy matchup (strong on disadvantage = makes the most of little money) |
| CAP_pressure, CAP_normal, pressure_delta | Pressure performance; positive delta = rises in big rounds |
| CAP_after_2+_losses | Resilience after a losing streak |

`report_by_context.csv` has every player × context value (rounds, PScore, CAP,
task completion, win rate).

## Role objectives

| Role | Job | Attack checks | Defense checks |
|---|---|---|---|
| Duelist | Create space | Won or traded the opening duel; team planted | Kill before plant; no untraded first death |
| Initiator | Find enemies for the team | Involved in first kill (kill, utility or damage assist); no untraded first death | Same |
| Controller | Control space, stay alive | Team planted; alive at plant or traded | Alive mid-round or traded; kill or assist |
| Sentinel | Hold site, watch flank | Not first death; alive at plant or post-plant kill | Zone held; zone or retake kill |

Task Completion Score (TCS) = checks done ÷ 2 → 0, 0.5 or 1.

## Pipeline

1. **Objective checks** → TCS per player per round.
2. **PScore** — one XGBoost model per role predicts round win from all features
   (monotonic: deaths can only lower it), 5-fold by match, then PandaSkill's
   percentile mapper → 0–100. Each score is split into combat, role objective,
   team objective and support impact (TreeSHAP).
3. **Rating** — OpenSkill free-for-all, all 10 players ranked by PScore each round;
   rating = μ − 3σ.
4. **Economy**
   - E* = spend level where PScore stops rising (segmented regression)
   - Cost per task = credits spent ÷ tasks fully completed (and vs role average)
   - Efficiency matrix: perfect use / justified / saved / wasted / expected loss, credits wasted
     (an expensive failed round where the player kept their gun counts as "saved", not "wasted")
   - EE = PScore − expected PScore for that spend; TE = TCS − expected TCS
5. **Validation** — win % when the task is done vs failed per role and side
   (a check with no uplift should be redefined), and AUC of each role model.

## Notes

- Zone metrics (Sentinel defense) need position data from Riot's API;
  without it the framework falls back to "alive mid-round" and "kill before plant".
- Damage has no timestamps in Riot data, so first-kill involvement stands in for first contact.
- Side is taken from the planter; otherwise Red attacks first half. The extractor
  prints how often that rule matches real plants.
- Riot's per-round ability data is often empty; ultimate impact is skipped when it is.
- Not measurable from match data (state as limitations): in-game leadership,
  info that did not lead to a kill, communication and positioning quality.

## Credit

Adapted from PandaSkill (MIT licence): https://github.com/PandaScore/PandaSkill
— De Bois et al., "PandaSkill – Player Performance and Skill Rating in Esports:
Application to League of Legends", arXiv:2501.10049.
