@echo off
cd /d "%~dp0"
where node >nul 2>nul || (echo Node.js is missing. Install it from nodejs.org, then run this again. & pause & exit /b 1)
node setup.mjs
echo.
pause
