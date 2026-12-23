@echo off
cd /d "%~dp0"
echo === Desktop GUI (tkinter fallback, no browser needed) ===
python gui.py
if errorlevel 9009 py -3 gui.py
pause