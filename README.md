# ETS2_Pro — 欧卡2 自动驾驶脚本工作区

主程序在 [`ETS2_AutoPilot/`](ETS2_AutoPilot/) 目录,完整说明见 [ETS2_AutoPilot/README.md](ETS2_AutoPilot/README.md)。

## 目录结构

| 路径 | 说明 |
| --- | --- |
| `ETS2_AutoPilot/` | **自包含自动驾驶包**(纯 Python 标准库);双击 `6_web.bat` 启动网页上位机,`1_selftest.bat` 跑离线自检 |
| `ETS2_AutoPilot/map_nodes.json` | 地图节点 uid→坐标(197,582 个节点) |
| `ETS2_AutoPilot/map_lanes.json` | 道路右车道相对中线偏移(74,824 条道路) |
| `ETS2_AutoPilot/map_turns.json` | 路口/内部 prefab 真实车道导向线(65,845 对节点) |
| `ETS2_AutoPilot/map_roads.json` | 弯曲道路中心线样条(46,638 条) |
| `ETS2-开源项目清单.md` / `ETS2LA-上手Runbook.md` | 资料文档(同份也在 `ETS2_AutoPilot/docs/`) |
| `minimal_control.py` / `route_follower.py` | 早期原型脚本 |
| `_downloads/` | 地图解析器源码与中间产物(约 900MB,**已 gitignore**) |
| `_tools/` | 本地便携工具(MinGit,**已 gitignore**) |

## 快速开始(游戏机上)

1. 装好 TruckTel 与 ETS2LA 1.62 SDK 插件(细节见 `ETS2_AutoPilot/README.md` 第 1–2 步)。
2. `python selftest.py` → 251 项全部通过;`python check_env.py` 检查环境和插件。
3. 建立导航路线后,双击 `6_web.bat`(只开一个实例),浏览器打开 `http://127.0.0.1:8765/`,点「启用控制」或按 **F8**。
4. 游戏窗口必须保持在前台(TruckTel 的油门/刹车输入只在游戏前台时生效);手放方向盘,异常按 **F8 / 急停**。

## 当前实现要点

- 路线来自游戏 GPS 导航(ETS2LA 插件共享内存),用地图数据还原成稠密真实轨迹(路口导向曲线 + 弯道样条 + 车道偏移)。
- 转向控制:**纯跟踪(Pure Pursuit)**;可选 MPPI 未启用。
- 速度规划:取 硬上限 / 弯道与急转限速 / 游戏导航限速 / 红绿灯与道闸 / 跟车 / 终点减速 的最小值。
- 安全保护:偏离、朝向反了、路线缓存过期、空挡、游戏暂停等都会刹停或提示接管;车停稳后释放转向覆盖并可一键 `13_reset_inputs.bat` 归零输入。
