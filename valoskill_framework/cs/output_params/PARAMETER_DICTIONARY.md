# CS-Skill parameter dictionary

Every parameter produced by `cs/cs_params.py`. **No parameter is a composite score, rating or verdict.**
Source = the ESTA / awpy demo field, or the column from `cs_extract.py`, that the parameter is computed from.
Times are seconds since freeze-time end (recomputed from ticks). Trade window = 5 s. Rounds are indexed from 0
(`round`) and from 1 (`round_no`). MR15: pistol rounds 1 and 16, match point 15, overtime from round 31.

Tags: **[R]** report-only — depends on the round result. **[C]** context, known at the start of the round.

## 1. Identity and round info (level: player × round, `cs_player_rounds.csv`)
| Parameter | Definition | Unit | Source |
|---|---|---|---|
| match_id, series_id | ESTA demo ID (= file name) and series ID | id | demo `matchID` |
| map, venue | Map; LAN or online (from ESTA folder) | text | demo `mapName`, folder |
| round, round_no | Round index from 0 / round number from 1 | # | `rounds[].roundNum` |
| game_start | Match date | ms epoch | demo metadata |
| puuid / steam_id | SteamID64 as text with `S` prefix (column named puuid for shared code) | id | `steamID` |
| player | Latest name used by that SteamID | text | `name` |
| team, side | Team name; attack (T) or defense (CT) | text | `tTeam`/`ctTeam` |
| role | Descriptive behaviour label for that player × match × side (AWPer, Entry, Lurker, Support / AWPer, Anchor, Rotator). Not a judgement | label | cs_extract rules |
| won **[R]** | Player's team won the round | 0/1 | `winningSide` |

## 2. Combat
| Parameter | Definition | Unit | Source |
|---|---|---|---|
| kills, deaths, assists | Enemy kills (team kills and suicides excluded), died, damage assists | # | `kills[]` |
| damage | Damage dealt to enemies | HP | `damages[]` |
| headshots / bodyshots / legshots | Hits on enemies by hit group | # | `damages[].hitGroup` |
| hs_kills, deaths_hs | Kills by headshot / deaths to a headshot | # | `kills[].isHeadshot` |
| trades | Kills on an enemy who killed a teammate ≤ 5 s earlier | # | kills timing |
| death_traded | Player's killer died to a teammate ≤ 5 s later | 0/1 | kills timing |
| survived, kast | Alive at round end; kill or assist or survived or traded | 0/1 | kills |
| first_kill, first_death, opening_duel | Made / suffered the round's first kill; took part in it | 0/1 | first kill |
| fk_util_assist, fk_dmg_assist | Flash-assisted / damage-assisted the first kill | 0/1 | first kill |
| entry_success | First kill on attack and the team planted | 0/1 | kills + bomb |
| fd_traded | First death that was traded | 0/1 | kills timing |
| kills_2k_plus … ace | Round with ≥ 2 / ≥ 3 / ≥ 4 / 5 kills | 0/1 | kills |
| rifle/awp/pistol/smg/heavy/grenade/other_kills | Kills by weapon class (AWP counted separately as well) | # | `weaponClass`, `weapon` |
| noscope_kills, wallbang_kills, smoke_kills | Kills without scope / through a wall / through smoke | # | `isNoScope`, `isWallbang`, `thruSmoke` |
| kills_on_blinded, kills_while_blind | Victim was flashed / killer was flashed | # | `victimBlinded`, `attackerBlinded` |
| deaths_while_blind | Died while flashed | # | `victimBlinded` |
| clutch_vs | Last alive vs N enemies (1vN), 0 = no clutch | # | alive counts |
| clutch_kills | Kills during the clutch | # | kills |
| clutch_round, clutch_1v1/1v2/1v3plus | Clutch situation and its size | 0/1 | clutch_vs |
| clutch_won **[R]** | Clutch round that the team won | 0/1 | clutch_vs + won |

## 3. Aim and duels (CS-only)
| Parameter | Definition | Unit | Source |
|---|---|---|---|
| shots, gun_hits | Bullets fired; bullet hits on enemies | # | `weaponFires[]`, `damages[]` |
| strafe_hits | Hits while the shooter was strafing | # | `damages[].attackerStrafe` |
| kills_shot_first / kills_with_shot_info | Killer damaged the victim before the victim damaged the killer / kills where this is known | # | damage timing |
| deaths_victim_shot_first | Deaths where the player had damaged the killer first | # | damage timing |
| ttk_sum_s, ttk_n | Sum and count of time from first damage to the kill | s, # | damage timing |
| kill_distance_sum | Sum of killer–victim distances | units | positions |
| aim_error_sum_deg | Sum of the angle between the killer's view and the direction to the victim | ° | `attackerViewX` |
| aim_duels_won / aim_duels_lost | Kills / deaths where the victim was facing the killer within 45° | # | `victimViewX` |
| blindside_kills / caught_off_guard_deaths | Kills / deaths where the victim was looking > 90° away from the killer | # | `victimViewX` |
| kills_with_view, deaths_with_view | Kills / deaths with view data (denominators) | # | view fields |
| awp_deaths | Deaths to an AWP | # | `weapon` |

## 4. Utility
| Parameter | Definition | Unit | Source |
|---|---|---|---|
| flashes/smokes/molotovs/he_thrown, grenades_thrown | Grenades thrown by type and in total (molotov includes incendiary; decoys not counted) | # | `grenades[]` |
| utility_damage | Damage from HE and molotov/incendiary | HP | `damages[]` |
| enemies_flashed, enemy_flash_seconds | Enemies blinded and total blind time on enemies | #, s | `flashes[]` |
| teammates_flashed | Teammates blinded by the player | # | `flashes[]` |
| flash_assists | Enemy kills where the victim had been flashed by this player | # | `kills[].flashThrowerSteamID` |
| util_assists, postplant_util_assists | Flash assists (all / after the plant), from cs_extract | # | kills |
| utility_assists / damage_assists | Assists by type in `cs_assists.csv` | # | assists |

## 5. Objective and spatial
| Parameter | Definition | Unit | Source |
|---|---|---|---|
| planted_spike, defused_spike | Player planted / defused the bomb (name kept from the VALORANT code) | 0/1 | `bombEvents[]` |
| planted, plant_site, plant_time_ms | Bomb planted this round; site; time | 0/1, A/B, ms | `bombEvents[]` |
| alive_at_plant | Alive when the bomb was planted (blank if no plant) | 0/1 | kills + bomb |
| alive_mid_round | Alive 40 s into the round | 0/1 | kills |
| kills_before_plant, postplant_kills | Kills before / after the plant | # | kills + bomb |
| mean_mate_dist | Mean distance to the nearest teammate over 2 Hz frames | units | `frames[]` |
| anchor | CT site the player held (within 700 units of the plant spot 15–35 s in) | A/B | frames |
| zone_held | Anchor's site was not planted on | 0/1 | anchor + bomb |
| zone_kills, zone_deaths, retake_kills | Anchor's kills / deaths before the plant; post-plant kills on own site | # | anchor + kills |
| isolated_deaths | Deaths where the nearest living teammate was > 1,000 units (~19 m) away | # | positions |
| unwatched_deaths | Deaths from an angle no teammate was watching | # | view + positions |

## 6. Economy
| Parameter | Definition | Unit | Source |
|---|---|---|---|
| cash_start / cash_left, money_unspent | Cash held at freeze end, after buying (= money not spent this round) | $ | `frames[].cash` at freeze end |
| spent | Money spent in the buy phase | $ | `spent` |
| cash_before_buy | cash_left + spent: money available before buying | $ | — |
| loadout_value | Equipment value held | $ | `equipmentValueFreezeTimeEnd` |
| had_awp | Held an AWP at freeze end | 0/1 | inventory |
| own_team_loadout, opp_team_loadout | Team equipment values | $ | team equipment |
| team_equip_share | loadout_value ÷ own team equipment | ratio | — |
| own_buy_hltv, opp_buy_hltv | ESTA / HLTV buy label (Full Eco, Semi Eco, Semi Buy, Full Buy) | label | `buyType` |
| weapon_saved **[R]**, value_saved **[R]** | Lost the round but survived; equipment value kept | 0/1, $ | won + survived |

## 7. Context [C] (start of round)
| Parameter | Definition |
|---|---|
| own_score, opp_score, score_diff | Score before the round |
| pistol_round | Rounds 1 and 16 |
| overtime, half | Round 31+; first / second / overtime |
| own_match_point, opp_match_point | Team on 15 in regulation |
| close_score | Both teams ≥ 12 |
| pressure_round | Overtime, either team on match point, or close score |
| elimination_round | Enemy on match point, or overtime |
| own_buy, opp_buy | eco (Full/Semi Eco) · force (Semi Buy) · full (Full Buy) · pistol |
| buy_matchup | advantage / even / disadvantage (own buy level vs enemy) · pistol |
| equipment_gap | own_team_loadout − opp_team_loadout ($) |
| loss_streak | Rounds the team lost in a row just before this one |

## 8. Aggregate parameters (player × match / map / side / role / context, role and buy totals)
Every count above is summed, and `rounds` and `matches` give the sample size. Means of `mean_mate_dist`,
team loadouts, `equipment_gap` and `team_equip_share` carry the prefix `mean_`. Derived rates:

| Parameter | Formula |
|---|---|
| win_% **[R]** | 100 · won ÷ rounds |
| kills/deaths/assists_per_round, adr, kd_diff | per-round means; damage ÷ rounds; kills − deaths |
| kast_%, survival_% | 100 · kast ÷ rounds; 100 · survived ÷ rounds |
| hs_kill_%, hs_hit_% | hs_kills ÷ kills; headshots ÷ all hits |
| accuracy_%, moving_hit_% | gun_hits ÷ shots; strafe_hits ÷ gun_hits |
| opening_duel_rate_%, opening_duel_win_% | opening_duel ÷ rounds; first_kill ÷ opening_duel |
| shot_first_%, mean_ttk_s, mean_kill_distance, mean_aim_error_deg | from the sums and counts above |
| aim_duel_win_%, blindside_kill_%, caught_off_guard_% | won ÷ (won + lost); blindside ÷ kills_with_view; caught ÷ deaths_with_view |
| isolated_death_%, traded_death_%, trade_kill_% | ÷ deaths, ÷ deaths, ÷ kills |
| 2k_plus_rate_%, 3k_plus_rate_% | multi-kill rounds ÷ rounds |
| awp_kill_share_%, awp_round_% | awp_kills ÷ kills; had_awp ÷ rounds |
| utility_damage_per_round, grenades_per_round, enemies_flashed_per_round, flash_seconds_per_round, teammates_flashed_per_round | per-round means |
| clutch_win_% **[R]** | clutch_won ÷ clutch_round |
| mean_spent, mean_loadout, mean_cash_before_buy, mean_cash_left, mean_unspent | per-round means ($) |
| spent_share_% | 100 · spent ÷ cash_before_buy |
| save_rate_% **[R]** | weapon_saved ÷ rounds lost |
| damage_per_1000_spent, kills_per_1000_spent | 1000 · damage (kills) ÷ spent — a plain ratio, not a model |
| planted_rounds, alive_at_plant_% | planted rounds; alive_at_plant ÷ planted rounds |
| anchor_rounds, zone_held_% | rounds with an anchor site; zone_held ÷ anchor rounds |

`cs_role_descriptives.csv` and `cs_buytype_descriptives.csv`: for each role × side (or buy × side) and each
per-round parameter, n, mean, std, median, p10, p25, p75, p90, min and max.

## 9. Role-label validation (`cs_role_validation.csv`, `cs_role_behaviour.csv`)
k-means (numpy, 10 restarts, standardised features, k = number of rule roles) on player × match × side behaviour:
T = awp_share, opening_rate, mean_mate_dist, utility_per_round; CT = awp_share, anchor_share, mean_mate_dist,
utility_per_round. Reports the adjusted Rand index and cluster purity against the rule labels, and the
mean / std of each behaviour feature per label.
