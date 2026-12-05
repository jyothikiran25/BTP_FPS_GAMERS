# BTP — Role-aware economic performance and skill dynamics in FPS games

**Games covered:** VALORANT, CS:GO and CS2.

**Author:** P Jyothikiran (S20240020318), ECE, IIIT Sri City

**Research question:** is a player worth the money spent on them? Each player's round-winning impact is compared with what their money, role and situation predict. The analysis also tracks how each player's skill changes over their last 50 matches.

## Repository layout

```
valoskill_framework/              VALORANT framework (ValoSkill) + all CS:GO / CS2 code
  henrik_collect.py               VALORANT data collection (Henrik API; key read from env var HENRIK_API_KEY)
  valoskill.py                    ValoSkill: PScore (XGBoost per role), TCS, E*/EE/TE, CAP, Round Swing
  valorant_role_metrics.py        role metrics (Duelist / Initiator / Controller / Sentinel)
  player_profile.py               per-player profiles and reports
  research_report/                report generator + charts
  papers/                         reference papers list + download script
  cs_data/                        download scripts for ESTA (CS:GO), HLTV/CS2 data and demos
  cs/
    cs_params.py, cs_player_data.py       CS:GO parameter framework (ESTA, 1,558 maps, 394 players)
    cs2_params.py, cs2_player_data.py     CS2 parameter framework (HLTV, 1,988 maps, 1,620 players)
    positions/                            CS2 demo parsing: positions, shots, duels, reaction time,
                                          tick-rate fix, role classification, role parameters, WPA model
    econ_skill.py                         economic performance + 50-match skill dynamics (all 3 games)
    output_params/, output_cs2_params/    parameter tables (summary CSVs)
    output_econ_skill/                    economic parameters, thresholds, skill CSVs, plots, eval slides
valoskill_cs2_positions/          results from 410 parsed CS2 demos
  all_*.csv                       combined per-player duels, movement, places, relative position,
                                  objectives, weapon efficiency
  roles/                          role dataset: player_roles.csv, profiles, validation, IGL list
  role_parameters/                per-role parameters, event-level win probability, model report
```

## Main results
- **Roles:** Entry Fragger, AWPer, Support, Lurker and Anchor, plus an IGL flag. They are classified from positions, relative positions, weapons, fire rate and kill context. Validation against k-means clusters gives ARI 0.68 (CT) and 0.24 (T).
- **Round Impact Rating:** learned weights in win-% points. In CS:GO a kill is +13.1, a death −15.4, a plant +13.7 and a defuse +29.1.
- **Economic Efficiency** = actual impact − ML-expected impact for the same money and context. Economy explains only about 8% of per-round impact.
- **Role-wise thresholds:** Good / Average / Low tiers, set at the role's 75th and 25th percentiles.
- **Skill dynamics over the last 50 matches:** after FDR correction, pro skill is statistically stable.
- **Validation:** agrees with event-level Win Probability Added (r = 0.72 on 267 CS2 demo players). A single economy model transfers across games: a CS:GO-trained model reaches 99% of CS2's own accuracy.

Details: `valoskill_framework/cs/output_econ_skill/README_econ_skill.md` and the slides in the same folder.

## Data
Large CSVs (for example `rounds_scored.csv`, 943k rows) are included as `*_parts/` folders of about 45 MB each. Run `python merge_parts.py` to rebuild the originals. Raw downloads (~9 GB) and per-map/per-player trees are not included; see [`DATA.md`](DATA.md).
