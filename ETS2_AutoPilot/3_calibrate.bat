@echo off
cd /d "%~dp0"
echo === Steering calibration (truck must be stationary) ===
python calibrate.py
if errorlevel 9009 py -3 calibrate.py
echo.
echo --- To watch coordinates instead: python calibrate.py --watch ---
pause