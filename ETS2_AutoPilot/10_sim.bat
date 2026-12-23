@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 闭环仿真:不开游戏,对比纯跟踪与 MPPI 的循迹表现
echo.
py -3 sim.py --hz 20
echo.
echo 单独试 MPPI:  py -3 sim.py --controller mppi --radius 40 --seconds 24
echo 换动力学模型:  py -3 sim.py --model dynamic   (参数未标定,仅供实验)
pause