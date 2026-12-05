@echo off
cd /d "%~dp0"
echo Collecting 15 targeted maps so that 200+ players reach 100+ rounds
python cs2_positions.py --out "C:/Users/P JYOTHIKIRAN/Desktop/valoskill_cs2_positions" --maps-file target_maps.json
python cs2_positions_players.py --out "C:/Users/P JYOTHIKIRAN/Desktop/valoskill_cs2_positions"
echo.
echo FINISHED - you can close this window
pause
