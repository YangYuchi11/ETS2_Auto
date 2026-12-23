@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 网页上位机 + 行车记录(记录写到 records\,停车后用 11_replay.bat 回放)
py -3 webui.py --record
pause