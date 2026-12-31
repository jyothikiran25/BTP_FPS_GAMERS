# BTP — Role-aware economic performance and skill dynamics in FPS games

**Games covered:** VALORANT, CS:GO and CS2.

**Author:** P Jyothikiran (S20240020318), ECE, IIIT Sri City

**Research question:** is a player worth the money spent on them? Each player's round-winning impact is compared with what their money, role and situation predict. The analysis also tracks how each player's skill changes over their last 50 matches.

## Website
Interactive analysis site: **https://jyothikiran25.github.io/BTP_FPS_GAMERS/**. It is a static page in `docs/`. Data is rebuilt with `python cross_game/build_site_data.py`.

Economy coach: **https://jyothikiran25.github.io/BTP_FPS_GAMERS/coach.html**. It diagnoses a player's economy against their role (or your own match counts) with fixed rules, then gpt-oss-120b, an open-weight model on Cloudflare Workers AI, writes the tips and answers follow-up questions. The backend is in `coach-worker/` (see its README to deploy).

## Repository layout

```
VALORANT/                         VALORANT (ValoSkill)
  code/                           henrik_collect.py (data; key from env var HENRIK_API_KEY), valoskill.py
                                  (PScore, TCS, E*/EE/TE, CAP, Round Swing), valorant_role_metrics.py, player_profile.py
  data/                           kills, kills_scored, assists, assists_scored, role_rounds, rounds_scored (as *_parts/)
  results/                        player_report, player_assessment, report_by_agent/map/side/context, role_weights
  economic_skill/                 economic tiers, role thresholds, 50-match skill CSVs, model reports, plots
  docs/                           ValoSkill_Framework_Parameters.pdf

CS/                               Counter-Strike
  code/                           cs_params.py (CS:GO), cs2_params.py (CS2), player-data scripts, extract/helpers
    demo_parsing/                 CS2 demos: positions, shots, duels, reaction time, tick-rate fix,
                                  role_dataset.py, role_parameters.py (+ .bat launchers)
    download/                     ESTA, HLTV and CS2 download scripts
  CSGO/
    parameters/                   ESTA CS:GO parameter tables (1,558 maps, 394 players) + PARAMETER_DICTIONARY.md
    economic_skill/               economic tiers, role thresholds, 50-match skill CSVs, model reports, plots
  CS2/
    parameters/                   HLTV CS2 parameter tables (1,988 maps, 1,620 players) + CS2_PARAMETER_DICTIONARY.md
    economy/                      team buy decisions, optimal-spending comparison
    demo_positions/               410 parsed demos: all_*.csv player files, roles/, role_parameters/ (WPA model)
    economic_skill/               economic tiers, thresholds, skill CSVs, WPA validation, plots

cross_game/                       econ_skill.py (one pipeline for all 3 games), cross-game comparison and
                                  transfer test, README_econ_skill.md (method + results)
presentation/                     evaluation deck (10 slides + backup)
research_report/                  report PDF, charts, generator scripts
papers/                           reference papers list
merge_parts.py                    rebuild large CSVs from their *_parts/ folders
```

## Main results
- **Roles:** Entry Fragger, AWPer, Support, Lurker and Anchor, plus an IGL flag. They are classified from positions, relative positions, weapons, fire rate and kill context. Validation against k-means clusters gives ARI 0.68 (CT) and 0.24 (T).
- **Round Impact Rating:** learned weights in win-% points. In CS:GO a kill is +13.1, a death −15.4, a plant +13.7 and a defuse +29.1.
- **Economic Efficiency** = actual impact − ML-expected impact for the same money and context. Economy explains only about 8% of per-round impact.
- **Role-wise thresholds:** Good / Average / Low tiers, set at the role's 75th and 25th percentiles.
- **Skill dynamics over the last 50 matches:** after FDR correction, pro skill is statistically stable.
- **Validation:** agrees with event-level Win Probability Added (r = 0.72 on 267 CS2 demo players). A single economy model transfers across games: a CS:GO-trained model reaches 99% of CS2's own accuracy.

Details: `cross_game/README_econ_skill.md` and `presentation/`.

## Data
Large CSVs (for example `rounds_scored.csv`, 943k rows) are included as `*_parts/` folders of about 45 MB each. Run `python merge_parts.py` to rebuild the originals. Raw downloads (~9 GB) and per-map/per-player trees are not included; see [`DATA.md`](DATA.md).
