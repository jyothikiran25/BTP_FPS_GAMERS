# CS2 parameters — 1,620 professional players

Descriptive parameter framework (no score, rating or verdict) on **1,988 CS2 pro maps**
(860 series, 70 events, Mar–Apr 2026 patch era), built **without downloading demos**.

| Item | Count |
|---|---|
| Maps / rounds / player-rounds | 1,988 / 42,009 / 420,090 |
| Players (SteamID) | 1,620 (1,239 with ≥ 100 rounds, 875 with ≥ 200; median 218) |
| Kills | 286,633 |
| Main role label | Rifler 1,427 · AWPer 182 · Entry 11 |
| Main primary weapon | AK-47 1,212 · AWP 300 · M4A1-S 86 · M4A4 18 |

## Run (from `cs/`)
```
python cs_hltv_maps.py                 # once: base player-round table (output_hltv/hltv_rounds.csv)
python cs2_params.py --stage build     # kills with all fields + inventory + context  (~2 min)
python cs2_params.py --stage agg       # player / weapon / kill-pattern tables
python cs2_params.py --stage context   # player x context
python cs2_player_data.py              # one folder per player (re-run until all are built)
python cs2_player_data.py --name donk  # one player
```

## Player folders (`output_cs2_params/players/<name>_<last 8 of SteamID>/`)
`players_index.csv` lists all 1,620 players with rounds, matches, main team, main role label and main weapon.

| File | Contents |
|---|---|
| summary.md | Teams, dates, maps, events, role labels; key parameters overall / T / CT; per role label vs role median (reference); weapon table; kills and deaths by situation, distance, time in round and hit group |
| weapons.csv | Every weapon: rounds carried, kills, HS %, wallbangs, through smoke, distance, deaths to it |
| kill_patterns.csv | Kills and deaths by situation (e.g. 2v3), distance, time, hit group, weapon class |
| kills.csv / deaths.csv / assists.csv | Every kill, death and assist with full context |
| rounds.csv | Every round (134 parameters incl. loadout and inventory) |
| matches.csv, by_map / by_side / by_role / by_context.csv | Splits |

Definitions: `output_cs2_params/CS2_PARAMETER_DICTIONARY.md`.

## Limitation: reaction time and fire rate
This data has no tick-level shots, positions or view angles, so reaction time, fire rate, accuracy,
crosshair placement and utility usage cannot be measured. They need the raw demos
(blanchon/cs2_dataset_demo, about 470 MB per map, 935 GB for all 1,988 maps) parsed with demoparser2.
The 394-player CS:GO set in `output_params/` (ESTA) has shots, accuracy, who shot first, time to kill and
victim view direction.
