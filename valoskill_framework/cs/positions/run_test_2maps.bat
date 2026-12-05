@echo off
cd /d "%~dp0"
echo Test run: 2 maps, recordings kept for checking
python cs2_positions.py --out "C:/Users/P JYOTHIKIRAN/Desktop/valoskill_cs2_positions" --limit 2 --keep-demos
echo.
echo FINISHED - you can close this window
pause
