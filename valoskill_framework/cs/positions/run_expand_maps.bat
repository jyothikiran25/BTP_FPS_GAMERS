@echo off
cd /d "%~dp0"
set OUT=C:/Users/P JYOTHIKIRAN/Desktop/valoskill_cs2_positions
echo ============================================================
echo  CS2 expansion: 647 more demos (every unparsed map of the 109
echo  players who have 30+ maps in the HLTV metadata).
echo  Disk: about 6 GB of parsed output (demos are deleted after
echo  parsing). It resumes if you close it and run it again.
echo ============================================================
python cs2_positions.py --out "%OUT%" --maps-file target_maps_expand.json
python fix_tickrate.py --out "%OUT%"
python cs2_positions_players.py --out "%OUT%"
python convert_to_csv.py --out "%OUT%"
python role_dataset.py --out "%OUT%"
python role_parameters.py --out "%OUT%" --stage extract
python role_parameters.py --out "%OUT%" --stage model
echo.
echo FINISHED - tell Claude "expansion done" so it re-runs the economic/WPA analysis
pause
