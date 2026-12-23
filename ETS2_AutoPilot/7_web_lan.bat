@echo off
cd /d "%~dp0"
echo === WEB UI on LAN (phone / tablet can open it) ===
echo === WARNING: anyone on your network can control the game ===
python webui.py --host 0.0.0.0
if errorlevel 9009 py -3 webui.py --host 0.0.0.0
pause