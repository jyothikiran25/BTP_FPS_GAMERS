# CS-Skill — the ValoSkill framework applied to CS:GO

The same role-aware method as ValoSkill (PScore per role, role tasks, economy, context /
CAP, OpenSkill rating, individual assessment), applied to professional CS:GO demos. It
also adds the measurements that VALORANT match data cannot provide.

## Data

**ESTA** — Xenopoulos, Coelho, Silva et al., *ESTA: An Esports Trajectory and Action
Dataset* (github.com/pnxenopoulos/esta, CC-BY-SA 4.0). It has 1,558 parsed CS:GO pro demos
(680 LAN, 878 online, 2021–2022), with events (kills, damages, grenades, flashes, shots,
bomb) and 2 Hz frames (positions, velocities, view angles, HP, inventory, money) for all
10 players. This is the same research group as *Optimal Team Economic Decisions in
Counter-Strike* (2021).

## Run

```
python ../cs_data/download_esta.py            # once: downloads the demos (3.9 GB, resumable)
python cs_extract.py ../cs_data/esta --workers 3 --out output
python csskill.py output
cd output && python ../../player_profile.py --all --rounds cs_rounds_scored.csv \
    --kills cs_kills_scored.csv --assists cs_assists_scored.csv --assessment cs_player_assessment.csv
```

Players are identified by SteamID64, stored as text with an `S` prefix (17-digit
numbers get rounded by Excel). The column is called `puuid` so the shared code works,
and `steam_id` holds the same value.

## Roles (rule-based, per player × match × side)

| Side | Role | Rule (constants in `cs_extract.py`) |
|---|---|---|
| Both | **AWPer** | The team's main AWP holder in the match, with the AWP at freeze end in ≥ 40% of rounds |
| T | **Entry** | Most opening duels (first kill or first death) on the team, ≥ 25% of the team's openings |
| T | **Lurker** | Largest mean distance to the nearest teammate, ≥ 1.25 × the team median |
| T | **Support** | Every other T player |
| CT | **Anchor** | Within 700 units of a bombsite's plant spot 15–35 s into the round in ≥ 50% of rounds |
| CT | **Rotator** | Every other CT player |

**Validation:** k-means on the same behaviour features (AWP share, opening rate, distance to
teammates, site time, utility). The adjusted Rand index and cluster purity against the rule
roles are printed and saved in `cs_role_validation.csv`.

## Role tasks (2 per role and side → TCS)

| Role | Side | obj_1 | obj_2 |
|---|---|---|---|
| AWPer | T | Opening pick or kill before plant | Survived or traded |
| AWPer | CT | Kill before plant | No untraded death before plant |
| Entry | T | Won or traded the opening duel | Team planted |
| Lurker | T | Kill or assist | Alive at plant (or survived) or post-plant kill |
| Support | T | Effective utility: flash assist, ≥ 2 enemies flashed or ≥ 25 utility damage | Traded, was traded or survived |
| Anchor | CT | Site held (no plant on their site) | Kill on site before plant or retake kill |
| Rotator | CT | Kill or assist | Alive mid-round (40 s) or death traded |

## CS-specific settings

* MR15: pistol rounds 1 and 16, match point at 15, overtime from round 31; "close" game = both ≥ 12.
* Buy types: HLTV labels (Full Eco / Semi Eco → eco, Semi Buy → force, Full Buy → full).
* Loadout classes for eco-adjusted kills: eco < $1,500, light < $3,500, rifle < $5,500, AWP ≥ $5,500.
* Timing: ESTA's `seconds` field restarts at the bomb plant, so every time is recomputed from
  ticks as seconds since freeze-time end.

## What CS adds that VALORANT data cannot give

| Metric | Why VALORANT can't | Column(s) |
|---|---|---|
| Aim duels won/lost, caught-off-guard deaths | Victim's view direction not recorded | `aim_duels_won`, `aim_duel_win_%`, `caught_off_guard_%` |
| Who shot first, time to kill | Damage events have no timestamps | `shot_first_%`, `median_time_to_kill_s` (per kill: `shot_first`, `time_to_kill_s`) |
| Accuracy, shooting while moving | No shot events | `accuracy_%`, `moving_shot_%` |
| Utility value | Ability kills are only "Ability"; no casts per round | `utility_damage_per_round`, `enemies_flashed_per_round`, `enemy_flash_seconds_per_round`, `teammates_flashed`, `flash_assists`, `utility_thrown_per_round` |
| Kill difficulty | Not recorded | `wallbang_kills`, `smoke_kills`, `kills_on_blinded_%`, per kill `headshot`, `wallbang`, `thru_smoke`, `victim_blinded`, `killer_blinded` |
| Roles from behaviour | Roles come from the agent | `cs_roles.csv` (positions at 2 Hz) |
| Continuous positions | Positions only at kills | `mean_mate_dist`, anchors from 2 Hz frames |

Team blind spots, isolated deaths and watch coverage are computed in both games (in CS
from the 2 Hz frame nearest to the kill).

## Kill context (`cs_kill_context.csv`, about 100 columns per kill)

`python cs_kill_context.py <folder of .json.xz> <out_dir>` — joins `cs_kills_scored.csv` on `kill_id`.
For CS2 it uses an exact snapshot of all 10 players **1 tick before the kill** (stored by
`cs2_to_esta.py`). For CS:GO it uses the ESTA frame **at or before** the kill (≤ 0.5 s earlier).

| Group | Columns (k_ = killer, v_ = victim) |
|---|---|
| Round | time since freeze end, time left, bomb planted, time since plant, site, score, side, buy types |
| Each player | hp, armor, helmet, kit, weapon, ammo, scoped, crouching, walking, airborne, speed, blinded, z, pitch, equipment, cash, grenades left, has bomb, defusing, in bomb zone, **place (CS2 callout)**, shots fired (CS2) |
| Geometry | distance, height difference, killer crosshair error, victim facing error, each in the other's 45° field of view |
| Fight | time to kill, who shot first, shots in the last 3 s, damage each way, enemies hitting the victim in the last 5 s, victim already damaged by others |
| Team | alive, total HP, equipment, grenades left, nearest teammate, teammates within 1,000 units, victim's teammates facing the killer |
| Utility | smokes / molotovs active, killer or victim inside one |
| Radar (CS2) | the game's approximate "spotted" flags — periodic, **not exact line of sight** |
| Result (report only) | killer's team won the round, killer traded within 5 s |

HP is not comparable between the games: CS2 is the HP 1 tick before the final shot; CS:GO is up to
0.5 s earlier, before most of the fight's damage.

## Limitations

* Pro matches from 2021–22 only (CS:GO, not CS2); one region mix and one era.
* Frames are 2 Hz, so team positions at a kill come from the nearest frame (≤ 0.25 s away).
* Roles are inferred, not declared; in-game leader (IGL) is not detectable.
* "Facing" is not "seeing" (no wall geometry is used; ESTA's `spotters` field is too sparse).
