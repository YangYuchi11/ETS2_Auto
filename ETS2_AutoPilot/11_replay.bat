@echo off
chcp 65001 >nul
cd /d "%~dp0"
if "%~1"=="" (
  echo 用法:把记录文件拖到本 bat 上,或
  echo   11_replay.bat records\run-20261223-180000.jsonl
  echo.
  echo 没录过?先跑:py -3 sim.py --record demo.jsonl
  echo 或开车时:  py -3 webui.py --record
  echo.
  if exist demo.jsonl (
    echo 发现 demo.jsonl,直接回放它。
    py -3 replay.py demo.jsonl --controller mppi
  )
  pause
  exit /b
)
py -3 replay.py "%~1" --controller mppi
echo.
echo 换参数再试:py -3 replay.py "%~1" --set speed.a_lat_max_mps2=2.0
echo 闭环对比:  py -3 replay.py "%~1" --mode closedloop --controller both
pause