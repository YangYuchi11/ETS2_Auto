@echo off
cd /d "%~dp0"
echo === WEB UI, READ-ONLY: shows decisions, sends NO input ===
python webui.py --dry
if errorlevel 9009 py -3 webui.py --dry
pause