@echo off
cd /d "%~dp0"
echo Rebuilding per-player files and CSVs after the tick-rate fix (resumable)
python cs2_positions_players.py --out "C:/Users/P JYOTHIKIRAN/Desktop/valoskill_cs2_positions"
python convert_to_csv.py --out "C:/Users/P JYOTHIKIRAN/Desktop/valoskill_cs2_positions"
echo.
echo FINISHED - you can close this window
pause
