@echo off
cd /d "%~dp0"
echo Collecting 400 maps (resumable - close this window to stop, run again to continue)
python cs2_positions.py --out "C:/Users/P JYOTHIKIRAN/Desktop/valoskill_cs2_positions" --limit 400
python cs2_positions_players.py --out "C:/Users/P JYOTHIKIRAN/Desktop/valoskill_cs2_positions"
echo.
echo FINISHED - you can close this window
pause
