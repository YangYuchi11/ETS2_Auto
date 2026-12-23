@echo off
cd /d "%~dp0"
echo === Offline selftest (no game needed) ===
python selftest.py
if errorlevel 9009 py -3 selftest.py
echo.
pause