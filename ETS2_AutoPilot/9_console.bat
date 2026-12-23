@echo off
cd /d "%~dp0"
echo === Console mode (no UI): F8 toggle, F9 quit ===
python autopilot.py
if errorlevel 9009 py -3 autopilot.py
pause