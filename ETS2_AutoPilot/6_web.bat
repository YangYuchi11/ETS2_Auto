@echo off
cd /d "%~dp0"
echo === WEB UI (recommended) ===
echo === Opens http://127.0.0.1:8765/ in your browser ===
echo === Keep your hands on the wheel. Single player only. ===
python webui.py
if errorlevel 9009 py -3 webui.py
pause