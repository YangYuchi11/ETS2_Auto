@echo off
cd /d "%~dp0"
echo === Environment check (game should be running) ===
python check_env.py
if errorlevel 9009 py -3 check_env.py
echo.
pause