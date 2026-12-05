# CS-Skill parameters — descriptive parameter framework for CS:GO

The parameter-only version of the ValoSkill method for Counter-Strike. It computes and saves **every
parameter** at every data level. There is **no PScore, no rating, no verdict, no ranking and no weighting**:
interpretation is left to the analyst. Definitions are in `output_params/PARAMETER_DICTIONARY.md`.

## Data
ESTA (Xenopoulos & Silva 2022, github.com/pnxenopoulos/esta, CC-BY-SA 4.0): 1,558 pro CS:GO demos
(680 LAN, 878 online, 2021–22), parsed with awpy (events + 2 Hz frames), about 4.0 GB in `../cs_data/esta/`.

| Item | Count |
|---|---|
| Matches (maps played) | 1,558 · 8 maps |
| Rounds | 41,074 |
| Player-rounds | 410,740 |
| Players (SteamID) | 394 (291 with ≥ 200 rounds; median 442 rounds) |
| Kills / assists | 269,980 / 77,278 |
| Grenades thrown | 854,903 |

## Run (from `cs/`)
```
python ../cs_data/download_esta.py                       # once
python cs_extract.py ../cs_data/esta --workers 3 --out output
python cs_params.py                                      # all stages
# low-RAM machine: run the stages one by one
python cs_params.py --stage rounds
python cs_params.py --stage agg
python cs_params.py --stage context
python cs_params.py --stage desc
python cs_params.py --sample 20 --out output_params_test # quick test on 20 demos
```

## Outputs (`output_params/`)
| File | One row = |
|---|---|
| cs_player_rounds.csv | player × round (134 parameters) |
| cs_kills.csv | kill (with view angles, damage exchange, HP, speed, place) |
| cs_assists.csv | assist (damage / utility) |
| cs_grenades.csv | player × round utility usage |
| cs_player_match.csv | player × match |
| cs_player_overall.csv | player (all rounds) |
| cs_player_by_map / _by_side / _by_role.csv | player × map / side / role label × side |
| cs_player_by_context.csv | player × context value (buy matchup, own buy, pressure, elimination, loss streak, pistol, overtime, half, venue, equipment gap) |
| cs_role_totals.csv, cs_buy_matchup_totals.csv | role × side, own buy × enemy buy × side |
| cs_role_descriptives.csv, cs_buytype_descriptives.csv | mean / std / median / percentiles per parameter |
| cs_role_validation.csv, cs_role_behaviour.csv | role-label check (k-means ARI, purity) and behaviour per label |
| PARAMETER_DICTIONARY.md | every parameter: definition, unit, level, source field |

Every aggregate has `rounds` and `matches`, so sample size is always visible. Parameters marked [R] in the
dictionary use the round result.

## Role labels (descriptive only)
| Label | Side | Player × match × sides | Rounds |
|---|---|---|---|
| AWPer | T / CT | 2,064 / 2,064 | 27,198 / 28,313 |
| Entry | T | 3,020 | 39,878 |
| Lurker | T | 1,772 | 23,063 |
| Support | T | 8,724 | 115,231 |
| Anchor | CT | 6,684 | 87,285 |
| Rotator | CT | 6,832 | 89,772 |

k-means agreement with the rule labels: T side ARI 0.244 (purity 0.635), CT side ARI 0.401 (purity 0.766).
The T roles overlap a lot in behaviour (Support / Lurker / Entry); state this as a limitation.

## Parameters: CS vs VALORANT
| Parameter group | CS (ESTA) | VALORANT (Riot via HenrikDev) |
|---|---|---|
| Kills, deaths, assists, damage, KAST, trades, first kills, multi-kills, clutches | ✓ | ✓ |
| Headshot % | ✓ | ✓ |
| Weapon class of kills | ✓ | ✓ (abilities only as "Ability") |
| Shots fired, accuracy, moving hits | ✓ | ✗ (no shot events) |
| Who shot first, time to kill | ✓ | ✗ (damage has no timestamps) |
| Aim duels, caught off guard (victim view) | ✓ | ✗ (victim view not recorded) |
| Wallbang, smoke, blinded, no-scope kills | ✓ | ✗ |
| Utility thrown by type, utility damage, flash time, team flashes | ✓ | ✗ (only match-level casts) |
| Positions | 2 Hz frames | only at kill moments |
| Role | from behaviour (label) | from agent class |
| Bomb / spike plant, defuse, post-plant | ✓ | ✓ |
| Money: cash, spent, loadout, team buy type | ✓ (HLTV buy labels) | ✓ (spent, loadout) |
| Context (score, pistol, match point, overtime, loss streak, buy matchup) | ✓ MR15 | ✓ MR12 |

## Individual player data (`output_params/players/`)
`python cs_player_data.py` builds one folder per player (394), named `<name>_<last 8 digits of SteamID>`.
`players_index.csv` lists every player with folder, rounds, matches, main team and main role label.

| File | Contents |
|---|---|
| summary.md | Teams, dates, maps, venue, role labels played; key parameters overall / attack / defense; per role label (≥ 30 rounds) the player's value next to the role median (players with ≥ 100 rounds), for reference only |
| overall.csv | All aggregate parameters over all rounds |
| rounds.csv | Every round played (134 parameters) |
| matches.csv | Player × match |
| by_map / by_side / by_role / by_context.csv | Splits by map, side, role label × side, and context value |
| kills.csv / deaths.csv / assists.csv | Every kill made, every death, every assist, with full kill context |

One player only: `python cs_player_data.py --name s1mple` or `--steam 76561198034202275`.
Folders rebuild automatically when the parameter tables are newer.

Note on money: in `cs_extract.py`, `cash_start` is the cash at freeze-time end, i.e. after buying.
So `money_unspent = cash_left = cash_start` and `cash_before_buy = cash_start + spent`.
