@echo off
cd /d "%~dp0"
echo === WEB UI, DEMO DATA (no game needed) ===
echo === Preview the interface before installing anything ===
python webui.py --demo
if errorlevel 9009 py -3 webui.py --demo
pause