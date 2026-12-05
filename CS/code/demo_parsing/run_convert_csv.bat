@echo off
cd /d "%~dp0"
echo Converting all positional data to CSV (resumable)
python convert_to_csv.py --out "C:/Users/P JYOTHIKIRAN/Desktop/valoskill_cs2_positions"
echo.
echo FINISHED - you can close this window
pause
