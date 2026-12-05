# CS2 parameter dictionary (1,988 pro maps · 1,620 players)

Produced by `cs/cs2_params.py` from HLTV-sourced CS2 data (blanchon/cs2_dataset_demo metadata +
sneakyzero/cs2-pro-round-economy, both CC-BY-4.0). **Parameters only: no score, rating, verdict or ranking.**
MR12: pistol rounds 1 and 13, match point 12, overtime from round 25, "close" = both teams ≥ 10.
Trade window 5 s. Times are seconds since freeze-time end. **[R]** = uses the round result.
Distance is in the unit given by the dataset's parser (not the same unit as ESTA's game units).

## Player × round (`cs2_player_rounds.csv`, 134 columns)
| Group | Parameters |
|---|---|
| Identity | match_id (HLTV match-map), series_id, map, event, stars (HLTV star rating of the match), tier (starred/unstarred), game_start, puuid (SteamID, `S` prefix), player (latest name), team, side, role label (AWPer / Entry / Rifler) |
| Result **[R]** | won, survived, weapon_saved, value_saved, clutch_won |
| Combat | kills, deaths, assists, trades, death_traded, kast, first_kill, first_death, opening_duel, fd_traded, headshots, hs_kills, kills_2k_plus … ace, clutch_vs, clutch_kills, clutch_round, clutch_1v1 / 1v2 / 1v3plus |
| Weapon used for kills | rifle / sniper / awp / pistol / smg / heavy / grenade / knife / zeus _kills |
| How the player kills | head_hit_kills, body_hit_kills, limb_hit_kills (hit group of the final hit), wallbang_kills, smoke_kills (through smoke), noscope_kills, blind_kills (killer was flashed), long_range_kills (distance ≥ 20), close_range_kills (< 5), outnumbered_kills (killer's team had fewer alive), trade_kills (avenged a teammate ≤ 5 s), kills_then_traded (killer died to the victim's team ≤ 5 s later), kill_distance_sum, kill_time_sum_s, first_kill_time_s |
| How the player dies | deaths_hs, deaths_to_awp / rifle / pistol / smg / grenade, deaths_to_wallbang, deaths_thru_smoke, deaths_to_blind_killer, deaths_long_range, deaths_close_range, deaths_postplant, deaths_traded_k, death_distance_sum, death_time_s |
| Objective | planted, plant_site, planted_spike (planted the bomb), defused_spike, alive_at_plant, kills_before_plant, postplant_kills, alive_mid_round (40 s) |
| Loadout chosen (freeze-time inventory) | primary_weapon, primary_class, secondary_weapon, has_primary, bought_primary, had_awp, has_armor, armor_value, has_helmet, has_defuser, inv_flash, inv_smoke, inv_he, inv_molotov, inv_decoy, inv_grenades, inv_zeus, carried_bomb |
| Money | cash_before_buy, spent, spent_econ, cash_left, loadout_value, equip_carried_in (equipment carried from the last round), equip_freeze_end, own/opp_team_loadout |
| Context (start of round) | own_score, opp_score, score_diff, round_no, half, pistol_round, overtime, own/opp_match_point, close_score, pressure_round, elimination_round, own_buy / opp_buy (eco / force / full / pistol, from HLTV buy labels), buy_matchup, equipment_gap, loss_streak |

## Kill table (`cs2_kills.csv`, one row per kill)
kill_id, match_id, map, round, event, stars, t_s, t_since_plant_s, t_bucket, killer / victim (SteamID and name),
teams, killer_side, weapon (feed name), weapon_name, weapon_class, headshot, hitgroup, dmg_health, wallbang,
penetrated (number of surfaces), thru_smoke, noscope, attacker_blind, distance, dist_bucket, assister,
killer_loadout, victim_loadout, team loadouts, alive_atk / alive_def, killer_alive / victim_alive, situation
(killer team alive v victim team alive, before the kill), first_kill_of_round, planted_before, is_trade,
got_traded, killer_won_round **[R]**, friendly.

## Aggregates
Every player table sums the counts above and adds `rounds` and `matches`. Rates:
win_% **[R]**, kills/deaths/assists_per_round, kd_diff, kast_%, survival_%, hs_kill_%, head/body/limb_hit_kill_%,
opening_duel_rate_%, opening_duel_win_%, trade_kill_%, traded_death_%, kills_then_traded_%, 2k/3k_plus_rate_%,
clutch_win_% **[R]**, <weapon>_kill_share_% (share of kills by class), wallbang / smoke / noscope / blind /
long_range / close_range / outnumbered _kill_%, mean_kill_distance, mean_kill_time_s, mean_death_distance,
deaths_<type>_% (share of deaths), mean_spent, mean_loadout, mean_cash_before_buy, mean_cash_left, spent_share_%
(spent ÷ cash before buy), save_rate_% **[R]**, kills_per_1000_spent, awp_round_%, primary_round_%, armor_round_%,
helmet_round_%, kit_round_%, grenades_carried_per_round and per type, alive_at_plant_%.

| File | One row = |
|---|---|
| cs2_player_overall / _match / _by_map / _by_side / _by_role.csv | player · player × map played · map · side · role × side |
| cs2_player_by_context.csv | player × context value (buy matchup, own buy, pressure, elimination, loss streak, pistol, overtime, half, tier, equipment gap, primary weapon class) |
| cs2_player_weapons.csv | player × weapon: rounds carried, carry share %, kills, HS kills, wallbang / smoke / no-scope / opening kills, mean kill distance and time, trades, deaths to that weapon |
| cs2_player_kill_patterns.csv | player × dimension × value: kills and deaths by situation (from the player's own side for both), time bucket, distance bucket, hit group, weapon class |
| cs2_role_totals.csv, cs2_buy_matchup_totals.csv | role × side; own buy × enemy buy × side |
| players/<name>_<id>/ | one folder per player (see README_cs2_params.md) |

## Not available in this data
Positions, view angles, shots fired, accuracy, fire rate, reaction time, damage events (ADR), utility
thrown / damage / flash duration, and who shot first. These need the raw `.dem` files parsed tick by tick.
