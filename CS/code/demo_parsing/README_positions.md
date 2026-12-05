# Full positional data — 1,620 CS2 pro players

Positions of every player through every round, plus every shot, hit, grenade and flash, and per-kill
reaction time and fire rate. Built from the raw HLTV demos (blanchon/cs2_dataset_demo, CC-BY-4.0).
These steps run on **your Windows PC** (the demos are on Hugging Face, about 470 MB per map).

## 1. Install (once)
```
pip install demoparser2 pandas pyarrow requests
```

## 2. Test on one demo first (if you have one, e.g. from D:\valoskill_cs2\demos)
```
cd C:\Users\P JYOTHIKIRAN\Desktop\valorant_economy\valoskill_framework\cs\positions
python cs2_positions.py --out D:/valoskill_cs2/positions --test "D:/valoskill_cs2/demos/<some>.dem"
```
It prints the counts (rounds, positions, shots, duels). If a field is missing in a demo version it says
"field not available, skipped" and carries on.

## 3. Collect (resumable — Ctrl+C any time, run again to continue)
```
python cs2_positions.py --out D:/valoskill_cs2/positions --limit 400     # every player covered at least once
python cs2_positions.py --out D:/valoskill_cs2/positions                 # everything (1,988 maps)
```
Each demo is downloaded, parsed and **deleted**, so only ~1 GB of temporary space is used.
Maps are ordered so that every player is covered first, then each player gets more maps:

| Maps | Download | Players covered | Players with ≥ 3 maps |
|---|---|---|---|
| 100 | ~46 GB | 612 | 88 |
| 200 | ~91 GB | 1,076 | 268 |
| 400 | ~176 GB | all (1,660 in rosters) | 629 |
| 600 | ~260 GB | all | 1,097 |
| 1,988 | ~871 GB | all | 1,477 |

Rough time: 1–3 min per map (download + parse), so 400 maps is about half a day to a day.
Output on disk: about 5 MB per map at 4 positions per second (~10 GB for all maps). Use `--hz 8` or
`--hz 16` for finer tracks (bigger files).

## 4. Per-player files
```
python cs2_positions_players.py --out D:/valoskill_cs2/positions
```
`D:/valoskill_cs2/positions/players/<name>_<id>/` (same folder names as `output_cs2_params/players/`):

| File | Contents |
|---|---|
| positions/<map>.parquet | Track of the player in every round: tick, time, x y z, yaw, pitch, speed, hp, armor, weapon, ammo, scoped, ducking, walking, airborne, flashed, map place, bomb zone, defusing, cash, equipment, distance to nearest alive teammate and enemy |
| shots/<map>.parquet | Every bullet fired, with position, view angles, speed, scoped, crouching |
| duels.csv | Every kill and death: reaction time, time to kill, shots in the duel, fire rate, who saw whom first |
| places.csv | Seconds alive in each map place, per map and side |
| weapon_efficiency.csv | Per gun: shots, hits, accuracy %, head-hit %, damage per shot / per hit, first-bullet accuracy, moving vs standing accuracy, mean spray length, kills, shots per kill, HS kill %, wallbang / smoke / no-scope kills, mean kill distance, aim error, reaction time, time to kill, fire rate, deaths to that gun, kills − deaths with it |
| kill_context.csv | Every kill and death: killer and victim x y z and map place, distance, height difference, killer aim error, was the victim facing the killer / blindsided, speeds, HP, armor, weapon in hand, scoped / ducking / airborne / flashed, team alive counts, nearest teammate of each, teammates within 1,000 units, who could see whom, equipment |
| relative_position_summary.csv | As killer and as victim: mean distance, % with height advantage / disadvantage, aim error, % victim facing / blindsided, teammates nearby, % isolated, % outnumbered, % moving / scoped / flashed, reaction and time to kill, % where the victim saw the killer first |
| movement_summary.csv | Per map and side: alive time, mean speed, % moving / walking / ducking / scoped / airborne / flashed, mean distance to teammates and enemies, % isolated, shots, hits, damage, head hits |

All players together: `all_players_weapon_efficiency.csv`, `all_players_relative_position.csv`, `all_kill_context.csv`,
`all_players_movement.csv`, `all_players_duels_summary.csv`, `all_players_places.csv`, `all_duels.csv`.

## Definitions
* **Target acquisition time** (`target_acquisition_s`, main reaction measure) = time from the last moment the
  killer's crosshair was more than 10° away from the victim to the killer's first shot (view angles every tick).
* **Retaliation time** (`retaliation_s`) = when the victim shot first at the killer (victim's crosshair within 10°
  of the killer), time until the killer's first shot back. Closest measure to human reaction time.
* **Crosshair error at first shot** = angle between the killer's aim and the victim at the first shot (crosshair placement).
* **reaction_spotted_s** uses the game's "spotted" flag, which often switches on only just before the kill (checked on
  real demos), so it is available for about half of kills and underestimates reaction. Prefer the measures above.
* **Fire rate** = (shots in the duel − 1) ÷ time from first to last shot (shots per second).
* **Time to kill** = kill tick − first shot tick.
* **Accuracy** = bullets that hit an enemy ÷ bullets fired (a hit is a gun `player_hurt` by the shooter at the
  same tick as, or up to 2 ticks after, the shot). **First-bullet accuracy** uses only the first bullet of each
  burst (a new burst starts after a 0.4 s pause or a weapon change).
* **Aim error** = 3-D angle between the killer's view and the line to the victim's head height, one tick before the kill.
* **Height advantage** = killer more than 32 units above the victim.
* **Moving** = horizontal speed > 110 units/s. **Isolated** = nearest alive teammate > 1,000 units.
* Positions are game units (the same as CS2 `X`/`Y`/`Z`); time is seconds since freeze-time end.

## Checked on a real demo (2393405-1, 19 rounds)
Median retaliation 0.20 s, target acquisition 0.37 s, crosshair error at first shot 1.8°, time to kill 0.14 s,
fire rate ~20 shots/s while spraying, AK accuracy 14–17 %, M4A1-S 17–21 %, speeds 0–250 units/s.

## Easy run
Double-click `run_400maps.bat` (collects 400 maps, then builds the per-player files). Close the window to stop;
double-click again to continue.
