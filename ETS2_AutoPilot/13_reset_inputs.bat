@echo off
cd /d "%~dp0"
echo === Reset TruckTel / ETS2LA plugin inputs to zero ===
python reset_inputs.py
if errorlevel 9009 py -3 reset_inputs.py
pause