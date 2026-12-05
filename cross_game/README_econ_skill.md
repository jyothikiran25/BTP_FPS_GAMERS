# Economic performance + 50-match skill dynamics (VALORANT, CS:GO and CS2)

Script: `cross_game/econ_skill.py`. In this repository the outputs live in `VALORANT/economic_skill/`, `CS/CSGO/economic_skill/` and `CS/CS2/economic_skill/` (the `csgo/`, `cs2/`, `valorant/` folders below). Cross-game files are in `cross_game/`.
Slides: `presentation/CS_Economic_Performance_Eval.pptx` (10 slides, follows the evaluation email format).

## How to re-run
Run each stage in order, once per game (`csgo`, `cs2`). Each stage finishes in under 3 minutes.
```
python econ_skill.py --game csgo --stage prep     # load rounds, assign roles
python econ_skill.py --game csgo --stage impact   # round-impact model
python econ_skill.py --game csgo --stage econ     # expected-impact ML model, EE
python econ_skill.py --game csgo --stage agg      # all CSVs
python econ_skill.py --game csgo --stage plots    # graphs
python econ_skill.py --game cs2 --stage wpa       # compare with event-level WPA (CS2 demos)
python econ_skill.py --game csgo --stage transfer # cross-game test (needs all 3 games prepped)
```
`--game` is one of `csgo`, `cs2`, `valorant`. VALORANT reads `valoskill_framework/rounds_scored.csv`.

## Method
1. **Role** (`main_role`):
   - **CS:GO:** per-round positional role. AWPer if the player has the AWP role in ≥40% of rounds. Otherwise Entry, Lurker or Anchor if that role's share is ≥0.75 SD above the player average. Everyone else is Support (Rotator is merged into Support).
   - **CS2:** the positional demo classifier (`roles/player_roles.csv`, 268 players), with HLTV role as the fallback. `igl` = 1 for known IGLs.
2. **Round Impact Rating (RIR)** = the player's actions × learned weights, in win-% points.
   - The weights come from a linear probability model of team round wins on team action totals.
   - CS:GO: kill +13.1, death −15.4, plant +13.7, defuse +29.1, opening kill +18.0 net.
   - Centred so that 0 = an average player-round.
3. **Expected RIR** = HistGradientBoosting prediction from economy and context. Inputs: spend, loadout, cash, own/opp team loadout, equipment gap, buy types, side, role, pistol round, round number, score, loss streak.
   - Predictions are out-of-fold, using 5-fold GroupKFold by match.
4. **Economic Efficiency (EE)** = RIR − expected RIR, per round.
   - At player level it is shrunk toward 0 by sample size (empirical Bayes): `ee_shrunk`.
5. **Economic tier** (players with 100+ rounds):
   - Good if `ee_shrunk` ≥ the role's 75th percentile.
   - Low if `ee_shrunk` ≤ the role's 25th percentile.
   - Average otherwise.
   - `significance` gives the 95% CI test against 0.
6. **Skill Index** per match = mean of performance skill and economic skill.
   - Performance skill = 100 + 15·z(RIR per round), z taken within the role.
   - Economic skill = 100 + 15·z(EE per round), z taken within the role.
7. **Skill dynamics** use each player's last 50 matches by date. They include:
   - average, SD and 95% CI
   - 10-match rolling average and EWMA (α = 0.2)
   - linear trend slope and p-value, plus Kendall τ
   - first-10 vs last-10 form
   - trend label: Improving or Declining if p < 0.05, else Stable
   - `skill_level`: Good, Average or Low against the role's P75/P25. Players with <20 matches are marked provisional.

8. **Change points** (players with 20+ matches in their window). The test finds the single split that most changes the player's average skill (minimum 8 matches each side). Significance comes from 500 random reshuffles of the matches. A Benjamini–Hochberg FDR correction is then applied across players (`change_point_q_fdr`, `trend_q_fdr`).

## Files (in `csgo/`, `cs2/`, `valorant/`)
| file | one row per | key columns |
|---|---|---|
| `player_economic_parameters.csv` | player | main_role, igl, rounds, mean_spend, full/eco/force %, rir_per_round, expected_rir_per_round, ee_per_round, ee_full_buy/eco/force, impact_per_1000_spent, economic_output_total, ee_shrunk, CI, economic_tier, significance, role thresholds, percentile in role |
| `player_match_economic.csv` | player × match | rounds, K/D/A, KAST, spend, RIR, expected, EE (overall and by buy type), impact_per_1000, performance_skill, economic_skill, skill_index, match_no |
| `player_skill_last50.csv` | player | skill_avg, CI, peak, low, trend slope, p-value, change over window, form_change, EWMA latest, consistency, trend, skill_level, economic_tier |
| `player_skill_timeline_last50.csv` | player × match (last 50) | skill_index, rolling10, EWMA, cumulative avg, change vs previous match |
| `role_economic_thresholds.csv` | role | P25 (Low line), median, P75 (Good line) |
| `role_skill_thresholds.csv` | role | skill Low/Good lines |
| `role_buytype_economy.csv` | role × buy type | mean impact, expected impact, spend, win % |

Model reports: `*_impact_model.json` and `*_econ_model.json`. Graphs are in `plots/`.

New files:
- `cs2/wpa_vs_outcome_impact_players.csv` and `cs2_wpa_comparison.json`: the event-level WPA check.
- `cross_game_transfer_r2.csv`: the train-on-one-game, test-on-another table.
- `cross_game_comparison.csv`: the three games side by side.

## Key numbers
| | CS:GO | CS2 |
|---|---|---|
| maps | 1,558 | 1,988 |
| players | 394 | 1,620 |
| player-rounds | 410,740 | 420,090 |
| impact model AUC (out-of-fold) | 0.996 | 0.993 |
| economy-only AUC | 0.726 | 0.715 |
| expected-impact R² | 0.077 | 0.081 |
| linear spend-only R² | 0.031 | 0.031 |
| players with a full 50-match window | 95 | 5 |

- **VALORANT:** 4,455 matches, 12,462 players, 943,210 player-rounds.
  - Impact model AUC 0.999; economy-only AUC 0.651; expected-impact R² 0.034.
  - 30 players have a full 50-match window.
  - Thresholds: Good from +0.40 to +0.58, Low about −0.47.
- **CS:GO trends over full windows:** 90 stable, 4 declining, 1 improving (p<0.05, uncorrected).

### Completed in the follow-up
- **Change points (after FDR correction):** 0 of 174 CS:GO, 297 CS2 and 311 VALORANT players have a significant change point. Only 1 linear trend survives (CS:GO). Uncorrected, about 5% of players are flagged, which is what chance alone gives. Conclusion: pro skill over 50 matches is stable, and visible form swings are mostly match-to-match noise.
- **Event-level WPA check:** 267 CS2 demo players, from the 410 parsed demos and the state-level win-probability model with AUC 0.868.
  - Economic efficiency correlates r = 0.72 between methods (Spearman 0.70); impact itself correlates r = 0.74.
  - Tier agreement is 65% (Cohen's κ 0.45); only 1.1% of players are Good on one method and Low on the other.
  - The outcome-based rating separates won from lost rounds by 15.7 points, against 11.8 for WPA, so it overstates that gap by about 33%. Use WPA tiers where demos exist.
- **Cross-game transfer** (R² on held-out matches; money scaled by each game's median full-buy loadout):
  - Testing on CS2: its own model gets 0.0764, a CS:GO-trained model 0.0761, a VALORANT-trained model 0.0726, and a pooled model 0.0773.
  - One shared economy model therefore works across all three games.
- **CS2 expansion launcher:** `cs/positions/run_expand_maps.bat` with `target_maps_expand.json`.
  - It parses 647 maps (about 6 GB): every unparsed map of the 109 players with 30+ HLTV maps.
  - Afterwards, 109 players have 30+ parsed maps and 134 have 20+.
  - It then rebuilds the player files, roles and role parameters. Tell Claude when it has finished so the economic and WPA stages can be re-run.
  - The HLTV metadata itself has only 5 players with 50+ maps, so a full 50-match CS2 window needs a second match source.
- Top CS:GO skill averages: sh1ro 108.3, b1t 107.9, ropz 107.7, s1mple 107.5, NiKo 107.1.

## Limitations / handoff
- **Round outcome in the weights.** The impact weights are learned from the round outcome. The WPA check above measures this bias at about 33% for the gap between won and lost rounds. Event-level WPA exists only for the CS2 demos; CS:GO and VALORANT would need demo or timeline parsing.
- **No plants or defuses in CS2 HLTV rounds.** The CS2 HLTV round table has plant/defuse = 0, so CS2 impact weights exclude them. The CS2 weights for opening kill and opening death are also unstable.
- **Few CS2 50-match players.** Only 5 CS2 players reach 50 matches, even in the metadata. Use CS:GO (95 players) and VALORANT (30) for full 50-match analysis.
- **Missing VALORANT columns.** VALORANT has no cash-before-buy, so loadout value is used as a stand-in; there is no AWP flag. The Henrik data is competitive matches, not pro matches.
- **Two skill scores track each other.** Performance and economic skill correlate at 0.99, because expected impact varies much less than actual impact. Treat the Skill Index as role-normalised, economy-adjusted impact.
- **Slide 4 needs your input.** "Since the previous review" lists the CS work; edit it to match what you actually showed last time.
