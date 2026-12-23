# 欧卡2 (ETS2 / ATS) 开源项目清单与二次开发指南

> **采集日期**：2026-12-23
> **采集方法**：GitHub Search API 三路查询（`ets2`、`"euro truck"`、`topic:ets2`，各按 star 降序取 40）去重得 76 个仓库，再对关键仓库逐个调 Repos API 核对 **许可证 / 最后提交时间 / fork 血缘 / 是否归档**，并读了核心仓库的 README。另有少量条目来自网页搜索，已在文中标注「未核对」。
> **适用游戏**：Euro Truck Simulator 2 与 American Truck Simulator（绝大多数项目两者通吃，下文简称 ETS2/ATS）。
> **注意**：star 数、提交日期是采集当日快照，会过期；刷新方法见 [附录 B](#附录-b如何刷新这份清单)。
> **配套文件**：[ETS2LA-上手Runbook.md](ETS2LA-上手Runbook.md) —— 自动驾驶搭建的分阶段执行手册（任何 AI 可直接照着带用户完成）。

---

## 目录

- [0. 一句话结论](#0-一句话结论)
- [1. 生态全景：五层结构](#1-生态全景五层结构)
- [2. 三条推荐二开路线（含上手命令）](#2-三条推荐二开路线含上手命令)
- [3. 分类清单](#3-分类清单)
  - [3.1 遥测插件（游戏侧 DLL，数据源头）](#31-遥测插件游戏侧-dll数据源头)
  - [3.2 客户端库（读共享内存，各语言）](#32-客户端库读共享内存各语言)
  - [3.3 仪表盘 / 车机 / 导航 / 电台](#33-仪表盘--车机--导航--电台)
  - [3.4 自动驾驶 / ADAS](#34-自动驾驶--adas)
  - [3.5 存档编辑与解密](#35-存档编辑与解密)
  - [3.6 地图 / 资源 / Mod 工具链](#36-地图--资源--mod-工具链)
  - [3.7 车队平台 (VTC) / 运单 / 统计](#37-车队平台-vtc--运单--统计)
  - [3.8 联机与专用服务器](#38-联机与专用服务器)
  - [3.9 游戏内插件框架 / 画面 / 沉浸感](#39-游戏内插件框架--画面--沉浸感)
  - [3.10 外设 / 硬件 / 社交](#310-外设--硬件--社交)
  - [3.11 中文作者项目](#311-中文作者项目)
  - [3.12 官方与组织仓库全家桶](#312-官方与组织仓库全家桶)
- [4. 许可证速查：能不能闭源商用](#4-许可证速查能不能闭源商用)
- [5. 版本兼容与已知坑](#5-版本兼容与已知坑)
- [6. ⚠️ 避坑名单：SEO / 挂马仓库](#6-️-避坑名单seo--挂马仓库)
- [7. 非仓库资源（文档 / 社区）](#7-非仓库资源文档--社区)
- [附录 A：本次搜索原始排名（76 条）](#附录-a本次搜索原始排名76-条)
- [附录 B：如何刷新这份清单](#附录-b如何刷新这份清单)
- [附录 C：待核实 / 未核对条目](#附录-c待核实--未核对条目)

---

## 0. 一句话结论

欧卡2 的开源生态**成熟且分层清晰，二次开发几乎不用从零写**。数据层（遥测 SDK 插件）、展示层（仪表盘/导航）、工具层（存档/地图/Mod）、平台层（车队/联机）都有可直接 fork 的成熟实现。

**真正需要小心的不是"有没有代码"，而是三件事**：许可证传染性、游戏版本耦合、以及搜索结果里混着的一批挂马仓库。

---

## 1. 生态全景：五层结构

```text
┌─────────────────────────────────────────────────────────────┐
│ 第5层  平台/服务端                                            │
│   OpenHaul(车队平台) · Convoy专用服务器 · TrucksBook统计API      │
├─────────────────────────────────────────────────────────────┤
│ 第4层  应用/前端                                              │
│   仪表盘皮肤 · TruckNav导航 · 手机副屏 · 电台 · 自动驾驶算法      │
├─────────────────────────────────────────────────────────────┤
│ 第3层  传输层（二选一）                                        │
│   A. 共享内存(Memory Mapped File) → 各语言客户端库              │
│   B. 插件内直接托管 REST/WebSocket（TruckTel）→ 前端直连         │
├─────────────────────────────────────────────────────────────┤
│ 第2层  游戏侧插件 DLL  ← 放进 bin/win_x64/plugins/             │
│   scs-sdk-plugin 系 · TruckTel · ETS2LA 系(帧/深度/输入)        │
├─────────────────────────────────────────────────────────────┤
│ 第1层  SCS 官方 Telemetry SDK（官方下发，非 GitHub 开源）        │
│   modding.scssoft.com                                        │
└─────────────────────────────────────────────────────────────┘

旁路（不依赖运行时遥测，直接读写游戏文件）：
   .scs  archives ──► HashFs / Extractor / scs-extract
   .sii  存档/配置 ──► SII_Decrypt / DecryptTruck / TruckLib.Sii
   .mbd  地图     ──► TruckLib / ts-map / truckermudgeon-maps
   .pmx  模型     ──► ConverterPIX / SCS BlenderTools
```

**选层建议**：只做界面 → 从第 3/4 层切入；做算法 → 需要第 2 层的帧/深度/输入插件；做工具 → 直接走旁路，完全不用启动游戏。

---

## 2. 三条推荐二开路线（含上手命令）

### 路线 A：仪表盘 / 手机副屏 / 车机 / 导航

**推荐底座：[jvanstraten/TruckTel](https://github.com/jvanstraten/TruckTel)**（11★ · C++ · **MIT** · 2026-05）

为什么是它（作者 README 自带的横向对比，已核对）：

| 能力 | TruckTel | Funbit/ets2-telemetry-server | scs-sdk-plugin |
| --- | --- | --- | --- |
| 遥测 API | ✅ | ⚠️ 很旧 | ✅ |
| **输入 API（向游戏发送操作）** | ✅ | ❌ | ❌ |
| Windows / Linux / macOS | ✅ / ✅ / ❌ | ✅ / ❌ / ❌ | ✅ / ✅ / ✅ |
| 数据经共享内存 | ❌ | ✅ | ✅ |
| **数据经 WebSocket/HTTP** | ✅ | ⚠️ 需外部程序 | ❌ |
| **插件内自带 Web 服务器** | ✅ | ⚠️ 需外部程序 | ❌ |

- 插件直接从游戏里托管 REST + WebSocket，**你的 SPA/手机页面可以完全由游戏本体提供**，用户只需解压一个 zip，不用装额外服务端。
- 支持**语义化输入**（如直接发 `engine` 切换引擎，而不是模拟按键 E），不受用户键位设置影响，甚至支持游戏键位设置里没有的三档点火开关。
- 自带 landing page（列出已安装 app、生成手机扫码二维码）+ mDNS（`trucktel.local`）。
- 现成参考前端：[Rares-Muntean/TruckNav-Sim](https://github.com/Rares-Muntean/TruckNav-Sim)（242★）就是跑在 TruckTel 上的。
- 开发文档：仓库内 `doc/app.md`（Building apps for TruckTel）、`doc/troubleshooting.md`。

**备选**：经典架构 [Funbit/ets2-telemetry-server](https://github.com/Funbit/ets2-telemetry-server)（755★ GPL-3.0，**2022-08 起停更**）——代码结构清晰适合学习，但要自己升级 SDK 版本。
**纯换皮需求**：[JAGFx/ets2-dashboard-skin](https://github.com/JAGFx/ets2-dashboard-skin)（68★ Vue **MIT**）最省事。

> ⚠️ **重要澄清**：[TruckSim-GPS/trucksim-gps-server](https://github.com/TruckSim-GPS/trucksim-gps-server)（32★ GPL-3.0，2026-12 仍在提交）虽然**血缘上是 Funbit 仓库的 fork**，但已被改造成 TruckSim GPS 手机 App 的**专用伴侣端**：固定端口 31377、带云端配对/中继（`api.trucksimgps.com`）、安装器形态、会读取 Steam 昵称/附近 TruckersMP 玩家/游戏文件与进程。**不要把它当通用仪表盘服务器来 fork**。它的插件 [trucksim-gps-plugin](https://github.com/TruckSim-GPS/trucksim-gps-plugin)（MIT，RenCloud 插件的活跃 fork）倒是可以单独拿来用。

### 路线 B：自动驾驶 / ADAS / 车道保持

**推荐底座：[ETS2LA/ETS2LA](https://github.com/ETS2LA/ETS2LA)**（820★ · C#/.NET 10 + Bun 前端 · GPL-3.0 · 2026-12-15）

- 插件化架构，**官方示例插件 [ETS2LA/example-plugin](https://github.com/ETS2LA/example-plugin) 是 MIT**——你可以只写自己的插件、不碰 GPL 主干。
- 别处很难找的能力：[capture](https://github.com/ETS2LA/capture)（全分辨率原始帧共享内存）、[depth](https://github.com/ETS2LA/depth)（线性深度图）、[controller](https://github.com/ETS2LA/controller)（输入注入）、[telemetry](https://github.com/ETS2LA/telemetry)。
- 地图/AI 导航数据来自 [TruckLib](https://github.com/sk-zk/TruckLib) 与其 fork [ETS2LA/data](https://github.com/ETS2LA/data)（导出 prefab AI 导航数据）。
- 文档：<https://docs.ets2la.com> · 官网 <https://ets2la.com> · 插件目录 [ETS2LA/plugins](https://github.com/ETS2LA/plugins)

**上手（README 原文核对）**：
```bash
# 前置：.NET 10 SDK + Bun
git clone https://github.com/ETS2LA/ETS2LA.git
cd ETS2LA
dotnet restore
dotnet tool restore
# VSCode 打开解决方案后按 F5（仓库自带 Win/Linux tasks，建议装 C# Dev Kit）
```

### 路线 C：存档编辑 / 地图 / Mod 工具

**推荐组合**：
- 解密：[CoffeSiberian/DecryptTruck](https://github.com/CoffeSiberian/DecryptTruck)（Rust · **MIT**，可嵌闭源产品）
- 结构解析：[sk-zk/TruckLib](https://github.com/sk-zk/TruckLib)（C# · GPL-2.0，含 `.sii`/`.mat`/HashFs/模型子库）
- UI 参考：[CoffeSiberian/truck-tools](https://github.com/CoffeSiberian/truck-tools)（388★ Tauri+TS）或 [xLieferant/Save-Edit-Tool](https://github.com/xLieferant/Save-Edit-Tool)（Rust · MIT）

```bash
dotnet add package TruckLib
```
```csharp
using System.Numerics;
using TruckLib.ScsMap;

var map = new Map();
Model.Add(map, new Vector3(10, 0, 10), "dlc_no_471", "brick", "default");
map.Save(@"<ETS2 folder>\mod\user_map\map", "example");
```

### 路线 D（补充）：车队 / VTC 商业平台

**[NekoSuneProjects/OpenHaul](https://github.com/NekoSuneProjects/OpenHaul)**（1★ 但功能最全 · TypeScript · **MIT** · 2026-12-21）
Next.js + Fastify + PostgreSQL + Redis + Docker，Steam OpenID 登录、VTC 招募/角色/财务台账、MapLibre 实时地图（可选真实 SCS 道路 PMTiles 叠加）、Discord Bot、公开 API、自带基于**官方 SDK 1.15** 编译的遥测插件 + 命名管道桥接。star 少 = 社区小、需自己兜底，但 **MIT + 功能完整**，做商业系统最合适的骨架。

```bash
git clone https://github.com/NekoSuneProjects/OpenHaul.git
cd OpenHaul
cp .env.example .env
docker compose up -d --build
# 打开 http://localhost:3000  （站点 / 与 API /api/... 同源）
```

---

## 3. 分类清单

> 表格列：★ = 采集日 star 数；「许可」为 GitHub 识别到的 SPDX，`未识别` = 仓库无标准 LICENSE（法律上默认保留全部权利）；日期 = 最后 push。

### 3.1 遥测插件（游戏侧 DLL，数据源头）

| 项目 | ★ | 语言 | 许可 | 最后提交 | 二开价值 |
| --- | --- | --- | --- | --- | --- |
| [RenCloud/scs-sdk-plugin](https://github.com/RenCloud/scs-sdk-plugin) | 287 | C++/C# | MIT | 2023-09-21 | **事实标准**。共享内存输出全量遥测，附 `SCSSdkClient` C# 客户端；nlhans 的 fork。主干已旧 |
| [truckermudgeon/scs-sdk-plugin](https://github.com/truckermudgeon/scs-sdk-plugin) | 23 | C++ | MIT | 2025-12-19 | RenCloud 的 fork，TruckTel 作者以其 v1.12.1 为参考版本 |
| [TruckSim-GPS/trucksim-gps-plugin](https://github.com/TruckSim-GPS/trucksim-gps-plugin) | 1 | C++ | MIT | 2026-12-09 | RenCloud 的**最新活跃 fork**，跟版本首选 |
| [nlhans/ets2-sdk-plugin](https://github.com/nlhans/ets2-sdk-plugin) | 224 | C | MIT | 2021-08-21 | 鼻祖，代码最短，**读懂共享内存结构就看它** |
| [jvanstraten/TruckTel](https://github.com/jvanstraten/TruckTel) | 11 | C++ | MIT | 2026-05-10 | 插件内托管 REST/WS + **输入 API** + 跨平台，见路线 A |
| [ETS2LA/telemetry](https://github.com/ETS2LA/telemetry) | 2 | C++ | GPL-3.0 | 2026-12-07 | 官方 SDK 遥测转共享内存 |
| [ETS2LA/capture](https://github.com/ETS2LA/capture) | 0 | C++ | GPL-3.0 | 2026-12-07 | **全分辨率画面帧**共享内存，视觉算法必需 |
| [ETS2LA/depth](https://github.com/ETS2LA/depth) | 0 | C++ | GPL-3.0 | 2026-12-07 | **线性深度图**共享内存 |
| [ETS2LA/controller](https://github.com/ETS2LA/controller) | 10 | Python | GPL-3.0 | 2026-12-07 | 共享内存接收输入并注入游戏 |
| [ETS2LA/plugin](https://github.com/ETS2LA/plugin) | 3 | C++ | MIT | 2026-11-12 | ETS2LA 游戏侧通信总插件 |
| [brunodmt/ets_ros2](https://github.com/brunodmt/ets_ros2) | 28 | C++ | Apache-2.0 | 2019-06-09 | 遥测转 **ROS2** 话题，控制/机器人算法验证 |
| [thomasa88/pyets2_telemetry](https://github.com/thomasa88/pyets2_telemetry) | 11 | C++ | GPL-3.0 | 2019-10-17 | Python 插件支持 |
| [Lihis/scs-sdk](https://github.com/Lihis/scs-sdk) | 3 | C | 自定义 | 2026-11-28 | 官方 SDK 的 **CMake 化**版本，省掉手工配 VS 工程 |
| [dariowouters/ts-fmod-plugin](https://github.com/dariowouters/ts-fmod-plugin) | 84 | C++ | MIT | 2026-11-10 | 用遥测驱动 FMOD 音效 Mod |
| [dariowouters/ts-extra-utilities](https://github.com/dariowouters/ts-extra-utilities) | 20 | C++ | MIT | 2025-01-18 | 实验性额外功能插件，插件写法参考 |

**插件安装位置（RenCloud README 原文）**：把 DLL 放进 `<游戏安装目录>/bin/win_x64/plugins/`，`plugins` 目录默认不存在需自建。启动游戏时会弹「SDK 已激活」提示，每次需点确定。
**共享内存版本号（Rev）**：Rev 10 与 Rev 9 **不兼容**，插件侧与客户端侧必须同 Rev，升级时两边一起换。

### 3.2 客户端库（读共享内存，各语言）

| 项目 | ★ | 语言 | 许可 | 最后提交 | 说明 |
| --- | --- | --- | --- | --- | --- |
| [kniffen/TruckSim-Telemetry](https://github.com/kniffen/TruckSim-Telemetry) | 110 | TypeScript | MIT | 2026-10-29 | **Node 生态首选**，npm 包 `trucksim-telemetry`，带事件模型 |
| [kniffen/TruckSim-Telemetry-Demo](https://github.com/kniffen/TruckSim-Telemetry-Demo) | 24 | TypeScript | 未识别 | 2026-09-30 | 上面那个的 Web Demo，起步模板 |
| [NightFeather0615/scs-sdk-telemetry](https://github.com/NightFeather0615/scs-sdk-telemetry) | 2 | Rust | MPL-2.0 | 2025-02-25 | Rust wrapper（crates.io 同名） |
| [Dreagonmon/truck_telemetry](https://github.com/Dreagonmon/truck_telemetry) | 7 | Python | MIT | 2023-08-21 | Python 读 scs-sdk-plugin |
| [Madricas/ets2-python-telemetry](https://github.com/Madricas/ets2-python-telemetry) | 5 | Python | MIT | 2022-01-15 | Python 读 nlhans 插件 |
| [figonzal1/TruckSim-Telemetry-Kotlin](https://github.com/figonzal1/TruckSim-Telemetry-Kotlin) | 2 | Kotlin | MIT | 2023-07-04 | Kotlin/Android 客户端库 |
| [dichternebel/scs-telemetry-json-service](https://github.com/dichternebel/scs-telemetry-json-service) | 6 | C# | GPL-3.0 | 2024-01-06 | 遥测转 JSON 服务 |
| `SCSSdkClient`（含在 RenCloud 仓库内） | — | C# | MIT | — | 官方 C# 客户端，字段文档齐全 |
| [gpadilha/scs-sdk-csharp-plugin](https://github.com/gpadilha/scs-sdk-csharp-plugin) | 未核对 | C# | 未核对 | 未核对 | 纯 C# 实现的 SDK 插件（网页搜索所得） |

### 3.3 仪表盘 / 车机 / 导航 / 电台

| 项目 | ★ | 语言 | 许可 | 最后提交 | 二开价值 |
| --- | --- | --- | --- | --- | --- |
| [Funbit/ets2-telemetry-server](https://github.com/Funbit/ets2-telemetry-server) | 755 | C# | GPL-3.0 | 2022-08-31 | 经典 Web 服务器 + 手机仪表盘，**停更**，架构学习价值高 |
| [mike-koch/ets2-mobile-route-advisor](https://github.com/mike-koch/ets2-mobile-route-advisor) | 163 | JS | MIT | 2026-05-04 | 手机版 Route Advisor，纯前端；作者也维护 Funbit fork（50★） |
| [Rares-Muntean/TruckNav-Sim](https://github.com/Rares-Muntean/TruckNav-Sim) | 242 | TS | GPL-3.0 | 2026-12-11 | **实时 GPS 路径规划**，桌面/安卓/浏览器三端，跑在 TruckTel 上 |
| [JAGFx/ets2-dashboard-skin](https://github.com/JAGFx/ets2-dashboard-skin) | 68 | Vue | MIT | 2026-02-17 | 皮肤化仪表盘，换皮/加表盘最省事，MIT 无传染 |
| [Koenvh1/ets2-local-radio](https://github.com/Koenvh1/ets2-local-radio) | 306 | JS | MPL-2.0 | 2026-12-22 | 按游戏内地理位置切**真实当地电台**，MPL 文件级传染，商用友好 |
| [Nethercap/truck-companion](https://github.com/Nethercap/truck-companion) | 34 | Python | **AGPL-3.0** | 2026-12-22 | 手机/平板 GPS + 仪表盘，做成 SaaS 也要开源 |
| [TruckSim-GPS/trucksim-gps-server](https://github.com/TruckSim-GPS/trucksim-gps-server) | 32 | C# | GPL-3.0 | 2026-12-17 | Funbit fork 但已产品化（端口 31377 + 云中继），见路线 A 澄清 |
| [enes-less/WestPlay](https://github.com/enes-less/WestPlay) | 302 | — | 自定义 | 2026-12-08 | CarPlay 风格车机 Mod，参考思路可以，抄代码先问作者 |
| [Ku3rb1s/CabPlay](https://github.com/Ku3rb1s/CabPlay) | 49 | — | 未识别 | 2026-12-12 | 车机屏：车道级导航 + Spotify + 电台 + 运单 |
| [Ku3rb1s/BeyondCab](https://github.com/Ku3rb1s/BeyondCab) | 47 | — | 未识别 | 2026-12-19 | **下车步行**、手动挂接、签货运单据、加油 |
| [alexChurkin/TruckRemoteControl](https://github.com/alexChurkin/TruckRemoteControl) | 15 | Kotlin | Apache-2.0 | 2026-10-11 | 安卓遥控 App |
| [thomasa88/pyets2_telemetry_server](https://github.com/thomasa88/pyets2_telemetry_server) | 20 | CSS/Py | 自定义 | 2019-07-25 | Linux 下的 Web 仪表盘 |
| [Marcin648/e90-dashboard-ets2](https://github.com/Marcin648/e90-dashboard-ets2) | 35 | Python | GPL-3.0 | 2023-08-27 | 宝马 E90 仪表风格 |
| [skyhisi/ets2_dashboard](https://github.com/skyhisi/ets2_dashboard) | 61 | C++ | 自定义 | 2014-02-01 | **Arduino** 实体仪表，硬件玩家考古 |
| [RobPz/ets2-psp-dashboard](https://github.com/RobPz/ets2-psp-dashboard) | 16 | C++ | MIT | 2018-11-09 | 跑在 **PSP** 上的仪表盘，纯玩具但很有趣 |
| [N95JPL/SCS-Telemetry-Server](https://github.com/N95JPL/SCS-Telemetry-Server) | 未核对 | C# | 未核对 | 未核对 | Web + **串口输出**，做硬件仪表 |
| [LaxZ/Radioliste_ETS2-ATS](https://github.com/LaxZ/Radioliste_ETS2-ATS) | 21 | — | 未识别 | 2026-11-05 | 德语区电台清单（数据资源） |
| [GeoMaciolek/ETS2-Tools](https://github.com/GeoMaciolek/ETS2-Tools) | 未核对 | Shell | 未核对 | 未核对 | Linux 电台导入等 bash 脚本集 |

### 3.4 自动驾驶 / ADAS

| 项目 | ★ | 语言 | 许可 | 最后提交 | 二开价值 |
| --- | --- | --- | --- | --- | --- |
| [ETS2LA/ETS2LA](https://github.com/ETS2LA/ETS2LA) | 820 | C#+TS | GPL-3.0 | 2026-12-15 | **首选**，插件化 + 官方 MIT 示例插件 + 完整文档站 |
| [marsauto/europilot](https://github.com/marsauto/europilot) | 1514 | Jupyter | MIT | 2020-10-25 | star 最高的端到端 PilotNet，**已停更**，当教材读 |
| [bethesirius/ChosunTruck](https://github.com/bethesirius/ChosunTruck) | 744 | Python | 未识别 | 2018-06-13 | 传统 CV（车道线+前车），无 license 不可商用 |
| [aleju/self-driving-truck](https://github.com/aleju/self-driving-truck) | 412 | Python | MIT | 2017-07-11 | 强化学习经典实现 |
| [Lyric0620/ETSAuto](https://github.com/Lyric0620/ETSAuto) | 184 | Python | MIT | 2024-03-12 | **车道居中 LCC + 自动变道**，工程完整度较高 |
| [BrunoTh/ETS2Autopilot](https://github.com/BrunoTh/ETS2Autopilot) | 92 | Python | MIT | 2020-11-06 | TensorFlow 方案，作者自标 OBSOLETE |
| [xmy0916/EuroTruckSelfDriver](https://github.com/xmy0916/EuroTruckSelfDriver) | 90 | Python | 未识别 | 2021-03-08 | **PaddlePaddle** 实现，中文注释 |
| [umutkcbs/hope-autonomous-driving](https://github.com/umutkcbs/hope-autonomous-driving) | 46 | Python | MIT | 2023-07-02 | 仿真训练迁移到真车的项目 |
| [Hexus-One/ets2_autopilot2](https://github.com/Hexus-One/ets2_autopilot2) | 42 | Python | GPL-3.0 | 2024-06-07 | 靠 HUD 导航反推前方道路，思路独特 |
| [luuukske/MonoCruise](https://github.com/luuukske/MonoCruise) | 24 | Python | MIT | 2026-12-19 | **自适应巡航 ACC** + 便利性功能，在维护 |
| [yyysheng/ETS2mods](https://github.com/yyysheng/ETS2mods) | 14 | C++ | 未识别 | 2026-12-15 | **倒车姿态与轨迹辅助**，已适配 1.60 |
| [vjekoslavdiklic/lane_europilot](https://github.com/vjekoslavdiklic/lane_europilot) | 未核对 | Python | 未核对 | 未核对 | europilot + 车道检测模型扩展 |
| [lotdcotw/ets2ap](https://github.com/lotdcotw/ets2ap) | 未核对 | Python | 未核对 | 未核对 | Autobahn Autopilot，有配套 Medium 文章 |
| [vojtamolda/autodrome](https://github.com/vojtamolda/autodrome) | 未核对 | Python | 未核对 | 未核对 | 通用 **OpenAI Gym** 自动驾驶环境框架（非欧卡专用，可对接） |

### 3.5 存档编辑与解密

| 项目 | ★ | 语言 | 许可 | 最后提交 | 二开价值 |
| --- | --- | --- | --- | --- | --- |
| [CoffeSiberian/truck-tools](https://github.com/CoffeSiberian/truck-tools) | 388 | TS/Tauri | GPL-3.0 | 2026-06-27 | 桌面存档编辑器，UI 现代，**二开体验最好** |
| [CoffeSiberian/DecryptTruck](https://github.com/CoffeSiberian/DecryptTruck) | 26 | Rust | **MIT** | 2026-02-01 | 纯解密库，**可直接嵌进闭源商业产品** |
| [TheLazyTomcat/SII_Decrypt](https://github.com/TheLazyTomcat/SII_Decrypt) | 81 | Pascal | MPL-2.0 | 2023-05-29 | 解密算法**权威参考**，作者标记 DISCONTINUED |
| [xLieferant/Save-Edit-Tool](https://github.com/xLieferant/Save-Edit-Tool) | 40 | Rust | MIT | 2026-12-12 | 新一代编辑器，在维护，德语/英语双语 |
| [leonlarsson/truck-save-editor](https://github.com/leonlarsson/truck-save-editor) | 25 | Rust | MIT | 2026-12-09 | 同类，代码较新 |
| [RayRay5/ets2_savegame_editor](https://github.com/RayRay5/ets2_savegame_editor) | 28 | C# | GPL-3.0 | 2020-12-30 | 老牌 C# 编辑器 |
| [ets666/ets666-tool](https://github.com/ets666/ets666-tool) | 59 | JS | GPL-3.0 | 2026-07-26 | 存档编辑 + **联机同步任务** |
| [DaviMedrade/ETS2Sync-Helper-4](https://github.com/DaviMedrade/ETS2Sync-Helper-4) | 54 | C++ | 自定义 | 2022-02-17 | 同步任务助手 v4+ |
| [M1sterchamp/RigWorks-Studio](https://github.com/M1sterchamp/RigWorks-Studio) | 25 | — | 未识别 | 2026-12-13 | 用存档代码搭建/渲染/导出卡车 |
| [Gonzalox/full-profile-ets2-ats](https://github.com/Gonzalox/full-profile-ets2-ats) | 19 | — | GPL-3.0 | 2026-09-15 | 全解锁存档（数据，非代码） |

**存档链路常识**：`game.sii` 是加密的 → 先解密（SII_Decrypt / DecryptTruck / TruckLib.Sii）→ 文本 SII 格式解析 → 改字段 → 重新写回。TruckLib.Sii 支持**加密与 3nK 编码**，但**不支持二进制 SII**。

### 3.6 地图 / 资源 / Mod 工具链

| 项目 | ★ | 语言 | 许可 | 最后提交 | 二开价值 |
| --- | --- | --- | --- | --- | --- |
| [sk-zk/TruckLib](https://github.com/sk-zk/TruckLib) | 53 | C# | GPL-2.0 | 2026-11-25 | **不用官方编辑器就能读写 .mbd 地图**；支持地图格式 **907（游戏 1.59–1.62）** |
| [sk-zk/TruckLib.Sii](https://github.com/sk-zk/TruckLib.Sii) | — | C# | GPL-2.0 | — | `.sii` / `.mat` 解析（含加密、3nK） |
| [sk-zk/TruckLib.HashFs](https://github.com/sk-zk/TruckLib.HashFs) | — | C# | GPL-2.0 | — | `.scs`（HashFS）归档读取 |
| [sk-zk/TruckLib.Models](https://github.com/sk-zk/TruckLib.Models) | — | C# | GPL-2.0 | — | `.pm*` 模型 / `.ppd` prefab / `.tobj` |
| [sk-zk/Extractor](https://github.com/sk-zk/Extractor) | 126 | C# | GPL-2.0 | 2026-11-27 | 跨平台 `.scs` 解包 |
| [mwl4/ConverterPIX](https://github.com/mwl4/ConverterPIX) | 90 | C++ | LGPL-3.0 | 2026-12-14 | `.pmx` ↔ `.pix` 转换，**Blender 管线必经** |
| [SCSSoftware/BlenderTools](https://github.com/SCSSoftware/BlenderTools) | 207 | Python | GPL-2.0 | 2023-10-25 | **SCS 官方**开源 Blender 插件 |
| [dariowouters/ts-map](https://github.com/dariowouters/ts-map) | 129 | C# | MIT | 2026-11-10 | 地图渲染器，ETS2LA 的数据来源之一 |
| [truckermudgeon/maps](https://github.com/truckermudgeon/maps) | 103 | TS | GPL-3.0 | 2026-11-26 | **网页地图**，做导航底图直接用（ETS2LA 有 fork） |
| [Carsmaniac/paintjob-packer](https://github.com/Carsmaniac/paintjob-packer) | 70 | Python | MIT | 2026-12-22 | 涂装 Mod 打包，轻量好改 |
| [Switch-Bros/easy-scsmodmanager](https://github.com/Switch-Bros/easy-scsmodmanager) | 60 | Python | GPL-3.0 | 2026-08-17 | 跨平台 Mod / profile 管理器 |
| [AmirMahdaviAM/SCSHub](https://github.com/AmirMahdaviAM/SCSHub) | 28 | Python | GPL-3.0 | 2024-08-30 | Mod 工具集合 |
| [MatthijsdeGoede/TOBJEditor](https://github.com/MatthijsdeGoede/TOBJEditor) | 17 | C# | 未识别 | 2021-07-16 | `.tobj` 纹理对象批量编辑 |
| [50k-Customs/50k-addons](https://github.com/50k-Customs/50k-addons) | 31 | — | GPL-3.0 | 2021-08-21 | 知名卡车配件 Mod 包（资源，可学结构） |
| [Ekey/ETS2.SCS.Tool](https://github.com/Ekey/ETS2.SCS.Tool) | 未核对 | — | 未核对 | 未核对 | `.scs` 归档提取/编辑 |
| [Luzifer/scs-extract](https://github.com/Luzifer/scs-extract) | 未核对 | Go | 未核对 | 未核对 | Linux/macOS CLI 解包 |
| [dprietob/scs-map-mod-packer](https://github.com/dprietob/scs-map-mod-packer) | 未核对 | — | 未核对 | 未核对 | 地图 Mod 打包 |
| [JohnKNess/ETS2_Mods_Examples](https://github.com/JohnKNess/ETS2_Mods_Examples) | 未核对 | — | 未核对 | 未核对 | `manifest.sii` 等 Mod 结构示例 |
| [WerewolfCustoms/ModsStudio2IssueBoard](https://github.com/WerewolfCustoms/ModsStudio2IssueBoard) | 15 | — | 未识别 | 2024-12-26 | ⚠️ 只是 **Mods Studio 2 的 issue 板**，工具本体并未开源 |

### 3.7 车队平台 (VTC) / 运单 / 统计

| 项目 | ★ | 语言 | 许可 | 最后提交 | 二开价值 |
| --- | --- | --- | --- | --- | --- |
| [NekoSuneProjects/OpenHaul](https://github.com/NekoSuneProjects/OpenHaul) | 1 | TS | **MIT** | 2026-12-21 | 功能最全的自托管车队平台，见路线 D |
| [GitPolyakoff/TrucksBook-Stats-Parser](https://github.com/GitPolyakoff/TrucksBook-Stats-Parser) | 16 | PHP | MIT | 2026-12-19 | 非官方 TrucksBook 统计 API + 动态横幅生成 |
| [Lihis/ets2-job-logger](https://github.com/Lihis/ets2-job-logger) | 26 | C++ | GPL-2.0 | 2026-02-05 | 运单记录器（wxWidgets + WebSocket） |
| [dmarmelo/ets2-ats-job-sync](https://github.com/dmarmelo/ets2-ats-job-sync) | 未核对 | — | 未核对 | 未核对 | 好友间同步同一批运单 |
| [onurbalcii/OpenTacho](https://github.com/onurbalcii/OpenTacho) | 未核对 | — | 未核对 | 未核对 | 读取实时时钟/车速/卡车/运单数据 |

> 说明：搜过多轮，**没有**成熟的 Laravel 系开源 VTC 面板；TrucksBook / VTC.World / Trucky 本体均闭源。要自建平台，OpenHaul 是目前唯一功能完整的 MIT 骨架。

### 3.8 联机与专用服务器

| 项目 | ★ | 语言 | 许可 | 最后提交 | 二开价值 |
| --- | --- | --- | --- | --- | --- |
| [LsHallo/ets2-dedicated-convoy-server](https://github.com/LsHallo/ets2-dedicated-convoy-server) | 81 | Python | Apache-2.0 | 2026-12-05 | **官方 Convoy 专用服务器** Docker 化，最实用的联机二开点 |
| [truckersmp-cli/truckersmp-cli](https://github.com/truckersmp-cli/truckersmp-cli) | 248 | Python | MIT | 2026-08-23 | Linux/Wine 启动 TruckersMP |
| [TruckersMP/GameClientSDK](https://github.com/TruckersMP/GameClientSDK) | 21 | C++ | MIT | 2026-08-28 | **TruckersMP 官方**客户端 SDK（联机本体闭源） |
| [MRBlueGame95/ETS2MP](https://github.com/MRBlueGame95/ETS2MP) | 24 | C | 未识别 | 2013-05-01 | 早年联机 Mod 源码，仅考古价值 |
| [Shakes63/palisade](https://github.com/Shakes63/palisade) | 24 | TS | MIT | 2026-12-17 | 22 种游戏专服的 Docker 控制面板（含 ETS2，非欧卡专用） |

### 3.9 游戏内插件框架 / 画面 / 沉浸感

| 项目 | ★ | 语言 | 许可 | 最后提交 | 二开价值 |
| --- | --- | --- | --- | --- | --- |
| [TrackAndTruckDevs/SPF-Framework](https://github.com/TrackAndTruckDevs/SPF-Framework) | 45 | C/C++ | **Apache-2.0** | 2026-12-20 | 现代插件框架，**做闭源商业插件最合适** |
| [Hary309/hry-core](https://github.com/Hary309/hry-core) | 23 | C++ | MIT | 2024-09-12 | 轻量插件框架 |
| [Hary309/hry-sic](https://github.com/Hary309/hry-sic) | 52 | C++ | MIT | 2024-10-30 | 摄像机 Mod（基于上面框架，完整范例） |
| [Baldywaldy09/PrismTextureStreamer](https://github.com/Baldywaldy09/PrismTextureStreamer) | 75 | C++ | 未识别 | 2026-08-01 | **把 Windows 应用画面投到驾驶室屏幕纹理上**——车机类功能的核心技术 |
| [JRDevo/ETS2-ATS-DLAA-DLSS-Injection-Mod](https://github.com/JRDevo/ETS2-ATS-DLAA-DLSS-Injection-Mod) | 87 | C++ | 自定义 | 2026-12-10 | DLSS/DLAA 注入，平面与 VR |
| [aefly/motioncab](https://github.com/aefly/motioncab) | 31 | C | GPL-3.0 | 2026-12-23 | 动态头部晃动（采集当天还在提交） |
| [Rhaiderr/ets2-truck-dirt](https://github.com/Rhaiderr/ets2-truck-dirt) | 20 | C++ | GPL-3.0 | 2026-12-13 | 车身/挂车/货物动态积灰泥，可洗车 |

### 3.10 外设 / 硬件 / 社交

| 项目 | ★ | 语言 | 许可 | 最后提交 | 说明 |
| --- | --- | --- | --- | --- | --- |
| [pre-martin/StreamDeckSimHubPlugin](https://github.com/pre-martin/StreamDeckSimHubPlugin) | 127 | C# | LGPL-3.0 | 2026-10-19 | Stream Deck 与 SimHub 状态同步 |
| [sjdawson/TruckSimulatorPlugin](https://github.com/sjdawson/TruckSimulatorPlugin) | 33 | C# | 未识别 | 2026-11-07 | SimHub 卡车游戏增强插件 |
| [LikeARealG/ETS2_PS5_DualSense](https://github.com/LikeARealG/ETS2_PS5_DualSense) | 73 | — | 自定义 | 2026-11-18 | PS5 手柄自适应扳机/灯效 |
| [Tarasa24/SCS_RPC2](https://github.com/Tarasa24/SCS_RPC2) | 22 | — | MIT | 2025-03-19 | Discord Rich Presence |
| [kuramochia/ToraCon-Helper](https://github.com/kuramochia/ToraCon-Helper) | 未核对 | — | 未核对 | 未核对 | HORI 力反馈卡车控制器辅助 App |
| [AndreyZarembo/ets2-g29-ffb-macos](https://github.com/AndreyZarembo/ets2-g29-ffb-macos) | 6 | C | 自定义 | 2026-07-23 | macOS 原生版 G29 力反馈 |
| [SnipsMine/ETS2-Autosplitter](https://github.com/SnipsMine/ETS2-Autosplitter) | 未核对 | — | 未核对 | 未核对 | 速通计时自动分段 |

### 3.11 中文作者项目

| 项目 | ★ | 语言 | 许可 | 最后提交 | 说明 |
| --- | --- | --- | --- | --- | --- |
| [hu19940121/ouka2-app](https://github.com/hu19940121/ouka2-app) | 62 | Python/Tauri | **未识别** | 2026-07-15 | **900+ 中文电台**一键写入 `live_streams.sii`，Win/macOS |
| [xmy0916/EuroTruckSelfDriver](https://github.com/xmy0916/EuroTruckSelfDriver) | 90 | Python | 未识别 | 2021-03-08 | PaddlePaddle 无人驾驶，中文注释 |
| [ets666/ets666-tool](https://github.com/ets666/ets666-tool) | 59 | JS | GPL-3.0 | 2026-07-26 | 存档编辑 + 任务同步 |
| [yyysheng/ETS2mods](https://github.com/yyysheng/ETS2mods) | 14 | C++ | 未识别 | 2026-12-15 | 倒车姿态/轨迹辅助，适配 1.60 |

> 中文项目里 license 缺失比例很高。**"没有 LICENSE" ≠ 可以随便用**：法律上默认保留全部权利，商用前必须联系作者授权，或只借鉴思路自己重写。

### 3.12 官方与组织仓库全家桶

**[SCSSoftware](https://github.com/SCSSoftware)（SCS 官方，全部仅 3 个仓库）**

| 仓库 | ★ | 语言 | 许可 | 最后提交 |
| --- | --- | --- | --- | --- |
| [BlenderTools](https://github.com/SCSSoftware/BlenderTools) | 207 | Python | GPL-2.0 | 2023-10-25 |
| [phpbb-dark-subsilver2-theme](https://github.com/SCSSoftware/phpbb-dark-subsilver2-theme) | 7 | CSS | GPL-2.0 | 2020-02-18 |
| [scs-game-log-highlighter](https://github.com/SCSSoftware/scs-game-log-highlighter) | 3 | — | GPL-3.0 | 2020-08-21 |

> **官方 Telemetry SDK 本体不在 GitHub**，从 <https://modding.scssoft.com> 下发（当前社区插件已用到 **SDK 1.15**）。Blender 转换工具链 ConverterPIX 由社区维护。

**[ETS2LA](https://github.com/ETS2LA)（21 个仓库，做插件生态最完整的组织）**

| 仓库 | ★ | 语言 | 许可 | 最后提交 | 用途 |
| --- | --- | --- | --- | --- | --- |
| ETS2LA | 820 | C#/HTML | GPL-3.0 | 2026-12-15 | 主程序 |
| installer | 61 | NSIS | GPL-3.0 | 2026-07-08 | 安装器 |
| controller | 10 | Python | GPL-3.0 | 2026-12-07 | 输入注入插件 |
| plugin | 3 | C++ | **MIT** | 2026-11-12 | 游戏侧通信 |
| frontend | 3 | TS | GPL-3.0 | 2026-05-29 | 前端 |
| maps | 3 | TS | GPL-3.0 | 2026-05-09 | truckermudgeon/maps 的 fork |
| data | 3 | C# | **MIT** | 2025-01-02 | ts-map fork，导出 prefab AI 导航数据 |
| telemetry | 2 | C++ | GPL-3.0 | 2026-12-07 | 遥测插件 |
| visualization | 2 | TS | 未识别 | 2026-11-09 | 可视化 |
| website / documentation | 1/0 | TS | 未识别 | 2026-12 | 文档站 |
| **plugins** | 1 | — | GPL-3.0 | 2026-02-09 | **第三方插件目录（提交你的插件到这里）** |
| cloud | 1 | Python | GPL-3.0 | 2026-01-11 | 后端服务 |
| translations | 1 | — | GPL-3.0 | 2025-07-06 | 多语言（Weblate） |
| lite | 0 | C++ | GPL-3.0 | 2026-12-12 | 精简版 |
| capture / depth | 0 | C++ | GPL-3.0 | 2026-12-07 | 画面帧 / 深度图 |
| **example-plugin** | 0 | C# | **MIT** | 2026-10-29 | **二开起点：官方示例插件** |
| official-plugins | 0 | C# | MIT | 2026-11-09 | 官方插件（闭源部分除外） |
| data-collection-plugin | 0 | C# | MIT | 2026-07-19 | 驾驶行为数据采集（训练 ML） |

**[TruckSim-GPS](https://github.com/TruckSim-GPS)**：`trucksim-gps-server`（Funbit fork，GPL-3.0）+ `trucksim-gps-plugin`（RenCloud fork，MIT）。
**[dariowouters](https://github.com/dariowouters)**：`ts-map`(MIT) + `ts-fmod-plugin`(MIT) + `ts-extra-utilities`(MIT)，一个人撑起地图与插件三件套。
**[sk-zk](https://github.com/sk-zk)**：`TruckLib` 全家 + `Extractor` + [map-docs wiki](https://github.com/sk-zk/map-docs/wiki)（地图格式版本对照表）。

---

## 4. 许可证速查：能不能闭源商用

| 许可 | 代表项目 | 闭源商用 | 义务 |
| --- | --- | --- | --- |
| **MIT** | scs-sdk-plugin 系、TruckTel、DecryptTruck、ets2-dashboard-skin、TruckSim-Telemetry、OpenHaul、ts-map、Save-Edit-Tool、ETS2LA/example-plugin | ✅ 可以 | 保留版权与许可声明 |
| **Apache-2.0** | SPF-Framework、ets2-dedicated-convoy-server、ets_ros2、TruckRemoteControl | ✅ 可以 | 保留声明 + 标注修改 + 专利条款 |
| **MPL-2.0** | ets2-local-radio、SII_Decrypt、scs-sdk-telemetry(Rust) | ✅ 可以 | **被修改的文件**须以 MPL 公开，其余可闭源 |
| **LGPL-3.0** | ConverterPIX、StreamDeckSimHubPlugin | ⚠️ 有条件 | 动态链接 + 允许用户替换该库 |
| **GPL-2.0** | TruckLib 全家、Extractor、SCS BlenderTools、ets2-job-logger | ❌ 分发即需开源 | 整个衍生作品同许可开源 |
| **GPL-3.0** | ETS2LA 主干、Funbit 系、truck-tools、TruckNav-Sim、truck-companion 之外多数应用 | ❌ 分发即需开源 | 同上 + 反 Tivo 化 / 专利条款 |
| **AGPL-3.0** | Nethercap/truck-companion | ❌ 连 SaaS 都要开源 | 通过网络提供服务也触发开源义务 |
| **未识别 / 无 LICENSE** | ChosunTruck、ouka2-app、PrismTextureStreamer、WestPlay、CabPlay、ETS2mods… | ❌ 默认不可 | 保留全部权利，需单独取得授权 |

**实操建议**
1. 想闭源商用 → 只走 MIT/Apache 那条线：**TruckTel 或 scs-sdk-plugin（数据）+ 自写前端 + DecryptTruck（存档）+ SPF-Framework（游戏内插件）+ OpenHaul（平台）**。
2. 用了 GPL 库但想闭源 → 把 GPL 部分做成**独立进程**，通过 HTTP/共享内存通信（进程隔离通常被视为独立作品，但边界问题建议自行评估法律风险）。
3. **插件 ≠ 主干**：ETS2LA 主干 GPL-3.0，但 `example-plugin`/`plugin`/`data` 是 MIT——按插件 API 写自己的插件，许可以更宽松（仍以各仓库 LICENSE 与 CONTRIBUTING 为准）。
4. fork 之前先看 `LICENSE` 与 `CONTRIBUTING.md`，README 里的口头承诺不等于授权。

---

## 5. 版本兼容与已知坑

1. **遥测结构体版本耦合是最大坑**。游戏大版本更新会改 SDK 结构体偏移，旧插件读到垃圾数据甚至崩游戏。
   - `Funbit/ets2-telemetry-server` 停在 **2022-08**；`RenCloud/scs-sdk-plugin` 停在 **2023-09**；`nlhans` 停在 **2021-08**。
   - 要跟版本就用活跃 fork：`TruckSim-GPS/trucksim-gps-plugin`(2026-12)、`truckermudgeon/scs-sdk-plugin`(2025-12)、`TruckTel`(2026-05)、`ETS2LA/*`(2026-12)。
   - 共享内存 **Rev 号必须两侧一致**（Rev 9 ≠ Rev 10）。
2. **地图格式版本**：TruckLib 明确支持 **907（游戏 1.59–1.62）**；作者自称「永久 alpha」，会有 breaking change。prefab 相关功能、bounding box、camera path 控制点、locator 都有已知限制（详见其 README「Known issues」）。
3. **TruckLib 不支持二进制 SII**，也不支持外部地图数据（季节活动地图集成机制）。
4. **平台限制**：共享内存方案基本 Windows-only（macOS 见 scs-sdk-plugin / TruckTel 的 issue）；Linux 走 TruckTel 或 scs-sdk-plugin + Wine/原生。
5. **联机红线**：TruckersMP 本体闭源且有反作弊，改客户端/注入会封号。要联机功能就用官方 `GameClientSDK` 或官方 Convoy 专服。**存档修改只在单机/自己的存档上做**。
6. **Mods Studio 2 并未开源**，GitHub 上只有 issue 板，别误当底座。
7. **star 高 ≠ 能直接用**：europilot(1514★)、ChosunTruck(744★) 都是 2018–2020 的项目，依赖老版本 Python/OpenCV，跑起来要先修环境。
8. **1★ 也可能很香**：OpenHaul 只有 1★ 但功能完整度远超同类，别只按 star 筛。

---

## 6. ⚠️ 避坑名单：SEO / 挂马仓库

采集时发现一批**高度可疑**仓库，特征高度一致：标题塞「2026 / 无限金币 / 修改器 / Trainer / Pro Tuning Suite / Full Setup Guide」、语言标注 HTML、无 LICENSE、owner 名像机器人（`-bot`、`-commits`、随机数字）、几天内新建却有几十上百 star（刷量）。这是典型的**搜索引流 + 恶意载荷**套路。

| 仓库 | 采集日★ | 可疑点 |
| --- | --- | --- |
| `Galetrastronghold/Euro-Truck-Simulator-2-TR` | 99 | "ETS2 Hack 2026 / 无限金钱 trainer" |
| `VertexDyerCut/Euro-Truck-2-Money-XP-Mod` | 67 | "无限金钱 / 满级 XP / 无损伤" |
| `godwindasc7-bot/Trucker-Tuning-Companion` | 68 | "Win11 性能指南 + Trainer Hub"，owner 带 `-bot` |
| `Satyam0e/Euro-Truck-2-Route-Forge` | 55 | "Pro Tuning Suite 2026 Full Setup Guide" |
| `quanpvhfx76399-commits/ets2-simforge-controls` | 55 | "Trainer Pro Tools 2026"，owner 带 `-commits` |
| `Fieldaucabin/Euro-Truck-Simulator-2-Full` | 16 | "ETS2 for Windows 11/10"（盗版分发话术） |

**处置原则**：不下载它们的 Release，不运行任何 exe/脚本，不 star 不 fork。需要"改钱/改等级"就用正规开源存档编辑器（truck-tools / Save-Edit-Tool）自己改单机存档。

> 命名提醒：本项目目录名 `ETS2_Pro` 与这批垃圾仓库的命名风格撞车，日后搜索/引用时注意别误抓。

---

## 7. 非仓库资源（文档 / 社区）

| 资源 | 链接 | 用途 |
| --- | --- | --- |
| SCS 官方 Modding Wiki | <https://modding.scssoft.com> | SDK 下发、官方格式文档 |
| 官方遥测 SDK 文档页 | <https://modding.scssoft.com/wiki/Documentation/Engine/SDK/Telemetry> | 字段与接口权威定义 |
| SCS 官方论坛 Blender Tools 主贴 | <https://forum.scssoft.com/viewtopic.php?t=176424> | 工具链答疑（300+ 页） |
| SCS 论坛 Web 仪表盘贴 | <https://forum.scssoft.com/viewtopic.php?t=284246> | 仪表盘生态讨论 |
| ETS2LA 开发者文档 | <https://docs.ets2la.com> | 插件开发入门 |
| ETS2LA 官网 / FAQ | <https://ets2la.com> | 安装与排错 |
| RenCloud 插件字段文档 | <https://rencloud.github.io/scs-sdk-plugin/docs/> | 共享内存字段逐项说明 |
| TruckLib API 文档 | <https://sk-zk.github.io/trucklib/master/> | C# API 参考 |
| 地图格式版本对照 | <https://github.com/sk-zk/map-docs/wiki/Map-format-version> | 游戏版本 ↔ 地图格式号 |
| TruckSim GPS 连接排错 | <https://trucksimgps.com/connect-help> | 手机连不上时看 |
| 欧卡工具站（中文） | <https://ets2.cn> | 中文工具/资源下载 |
| npm `trucksim-telemetry` | <https://www.npmjs.com/package/trucksim-telemetry> | Node 客户端库 |
| crates.io `scs-sdk-telemetry` | <https://crates.io/crates/scs-sdk-telemetry> | Rust 客户端库 |

---

## 附录 A：本次搜索原始排名（76 条）

> 三路查询去重后按 star 降序，**原始英文描述**保留以便日后比对。⚠️ = 见第 6 节避坑名单。
> 注：`RenCloud/scs-sdk-plugin`(287★) 等定向补充仓库不在这 76 条内，已收录于正文分类表。

| # | 仓库 | ★ | 语言 | 许可 | 最后提交 | 原始描述 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | marsauto/europilot | 1514 | Jupyter | MIT | 2020-10-25 | A toolkit for controlling Euro Truck Simulator 2 with the end-to-end driving model |
| 2 | ETS2LA/ETS2LA | 820 | HTML | GPL-3.0 | 2026-12-15 | Plugin based interface program for ETS2/ATS. |
| 3 | Funbit/ets2-telemetry-server | 755 | C# | GPL-3.0 | 2022-08-31 | ETS2/ATS Telemetry Web Server + Mobile Dashboard |
| 4 | bethesirius/ChosunTruck | 744 | Python | 未识别 | 2018-06-13 | Euro Truck Simulator 2 autonomous driving solution |
| 5 | aleju/self-driving-truck | 412 | Python | MIT | 2017-07-11 | Self-Driving Truck in ETS2, trained via Reinforcement Learning |
| 6 | CoffeSiberian/truck-tools | 388 | TypeScript | GPL-3.0 | 2026-06-27 | Edit your saves game in ETS2 and ATS with this simple Desktop App |
| 7 | Koenvh1/ets2-local-radio | 306 | JavaScript | MPL-2.0 | 2026-12-22 | Radio from wherever you are in ETS2/ATS |
| 8 | enes-less/WestPlay | 302 | — | 自定义 | 2026-12-08 | The Best CarPlay Mod for ETS2 & ATS. |
| 9 | truckersmp-cli/truckersmp-cli | 248 | Python | MIT | 2026-08-23 | A simple launcher for truckersMP to be used with wine |
| 10 | Rares-Muntean/TruckNav-Sim | 242 | TypeScript | GPL-3.0 | 2026-12-11 | Real-time GPS navigation & routing for ETS2 and ATS |
| 11 | nlhans/ets2-sdk-plugin | 224 | C | MIT | 2021-08-21 | ETS2 & ATS SDK plug-in. Telemetry data shared via SharedMemory |
| 12 | Lyric0620/ETSAuto | 184 | Python | MIT | 2024-03-12 | Advanced driver Assistance System applied in ETS2 |
| 13 | mike-koch/ets2-mobile-route-advisor | 163 | JavaScript | MIT | 2026-05-04 | ETS2 / ATS's Route Advisor, for mobile devices |
| 14 | dariowouters/ts-map | 129 | C# | MIT | 2026-11-10 | ATS/ETS2 map renderer |
| 15 | pre-martin/StreamDeckSimHubPlugin | 127 | C# | LGPL-3.0 | 2026-10-19 | Keep your Stream Deck buttons in sync with SimHub |
| 16 | sk-zk/Extractor | 126 | C# | GPL-2.0 | 2026-11-27 | cross-platform .scs extractor |
| 17 | truckermudgeon/maps | 103 | TypeScript | GPL-3.0 | 2026-11-26 | Web-based maps for ATS and ETS2 |
| 18 | ⚠️ Galetrastronghold/Euro-Truck-Simulator-2-TR | 99 | C++ | GPL-3.0 | 2026-11-18 | ETS2 Hack 2026 — free trainer, Unlimited Money… |
| 19 | BrunoTh/ETS2Autopilot | 92 | Python | MIT | 2020-11-06 | Autopilot for ETS2 using TensorFlow (OBSOLETE) |
| 20 | xmy0916/EuroTruckSelfDriver | 90 | Python | 未识别 | 2021-03-08 | 使用 paddlepaddle 框架在欧卡2实现无人驾驶 |
| 21 | mwl4/ConverterPIX | 90 | C++ | LGPL-3.0 | 2026-12-14 | Convert game binary formats (.pmx) to middle formats (.pix) |
| 22 | JRDevo/ETS2-ATS-DLAA-DLSS-Injection-Mod | 87 | C++ | 自定义 | 2026-12-10 | NVIDIA DLAA and DLSS upscaling for ETS2 and ATS, flat and VR |
| 23 | dariowouters/ts-fmod-plugin | 84 | C++ | MIT | 2026-11-10 | Telemetry plugin for ATS/ETS2 to use FMOD sound mods |
| 24 | LsHallo/ets2-dedicated-convoy-server | 81 | Python | Apache-2.0 | 2026-12-05 | Docker container for ETS2/ATS multiplayer dedicated server |
| 25 | TheLazyTomcat/SII_Decrypt | 81 | Pascal | MPL-2.0 | 2023-05-29 | [DISCONTINUED] Decrypt SII files used as saves by SCS games |
| 26 | Baldywaldy09/PrismTextureStreamer | 75 | C++ | 未识别 | 2026-08-01 | Stream a windows application onto a Prism3D UI screen texture |
| 27 | LikeARealG/ETS2_PS5_DualSense | 73 | — | 自定义 | 2026-11-18 | Give the PS5 controller some life inside ETS2 |
| 28 | Carsmaniac/paintjob-packer | 70 | Python | MIT | 2026-12-22 | Lightweight mod making tool for ETS2 and ATS |
| 29 | ⚠️ godwindasc7-bot/Trucker-Tuning-Companion | 68 | HTML | 未识别 | 2026-12-23 | Best ETS2 Windows 11 Performance Guide and Trainer Hub 2026 |
| 30 | JAGFx/ets2-dashboard-skin | 68 | Vue | MIT | 2026-02-17 | Packaged application in VueJs to run on a Windows computer |
| 31 | ⚠️ VertexDyerCut/Euro-Truck-2-Money-XP-Mod | 67 | — | 未识别 | 2026-12-22 | Save editor and trainer with unlimited money, max XP, no damage |
| 32 | hu19940121/ouka2-app | 62 | Python | 未识别 | 2026-07-15 | 中文电台工具：900+ 电台一键写入 live_streams.sii，Tauri 桌面应用 |
| 33 | skyhisi/ets2_dashboard | 61 | C++ | 自定义 | 2014-02-01 | Euro Truck Simulator 2 Arduino Dashboard Code |
| 34 | Switch-Bros/easy-scsmodmanager | 60 | Python | GPL-3.0 | 2026-08-17 | Cross-platform mod and profile manager for ETS2 and ATS |
| 35 | ets666/ets666-tool | 59 | JavaScript | GPL-3.0 | 2026-07-26 | Editing save files and syncing jobs on ETS2 |
| 36 | ⚠️ Satyam0e/Euro-Truck-2-Route-Forge | 55 | HTML | 未识别 | 2026-12-23 | ETS2 Pro Tuning Suite 2026 Full Setup Guide |
| 37 | ⚠️ quanpvhfx76399-commits/ets2-simforge-controls | 55 | HTML | 未识别 | 2026-12-23 | ETS2 Truck Simulator Trainer Pro Tools 2026 |
| 38 | DaviMedrade/ETS2Sync-Helper-4 | 54 | C++ | 自定义 | 2022-02-17 | ETS2Sync Helper v4.0+ |
| 39 | sk-zk/TruckLib | 53 | C# | GPL-2.0 | 2026-11-25 | create & modify ETS2 / ATS maps |
| 40 | Hary309/hry-sic | 52 | C++ | MIT | 2024-10-30 | Camera mod for ETS2 and ATS |
| 41 | Ku3rb1s/CabPlay | 49 | — | 未识别 | 2026-12-12 | CarPlay-style screen: navigation, Spotify, radio, job info |
| 42 | Ku3rb1s/BeyondCab | 47 | — | 未识别 | 2026-12-19 | Step out of the cab: walk on foot, couple by hand, sign papers |
| 43 | umutkcbs/hope-autonomous-driving | 46 | Python | MIT | 2023-07-02 | Autonomous Driving for ETS2 Running on Real World |
| 44 | TrackAndTruckDevs/SPF-Framework | 45 | C | Apache-2.0 | 2026-12-20 | An advanced C++ framework for ETS2 and ATS |
| 45 | Hexus-One/ets2_autopilot2 | 42 | Python | GPL-3.0 | 2024-06-07 | A project to automate driving in ETS2 |
| 46 | xLieferant/Save-Edit-Tool | 40 | Rust | MIT | 2026-12-12 | Modern savegame editor for Euro Truck Simulator 2 |
| 47 | Marcin648/e90-dashboard-ets2 | 35 | Python | GPL-3.0 | 2023-08-27 | （无描述） |
| 48 | Nethercap/truck-companion | 34 | Python | AGPL-3.0 | 2026-12-22 | Free GPS and live dashboard for ETS2/ATS on phone or tablet |
| 49 | sjdawson/TruckSimulatorPlugin | 33 | C# | 未识别 | 2026-11-07 | A plugin for SimHub adding truck simulator features |
| 50 | 50k-Customs/50k-addons | 31 | — | GPL-3.0 | 2021-08-21 | Legendary mod pack with truck hookup addons |
| 51 | aefly/motioncab | 31 | C | GPL-3.0 | 2026-12-23 | Dynamic Head-Motion for ETS2/ATS |
| 52 | brunodmt/ets_ros2 | 28 | C++ | Apache-2.0 | 2019-06-09 | SDK plug-in publishing telemetry via ROS |
| 53 | RayRay5/ets2_savegame_editor | 28 | C# | GPL-3.0 | 2020-12-30 | （无描述） |
| 54 | AmirMahdaviAM/SCSHub | 28 | Python | GPL-3.0 | 2024-08-30 | SCS games modding tools in one place |
| 55 | CoffeSiberian/DecryptTruck | 26 | Rust | MIT | 2026-02-01 | Fast library to decrypt game saves on ETS2 and ATS |
| 56 | Lihis/ets2-job-logger | 26 | C++ | GPL-2.0 | 2026-02-05 | ETS2 Job Logger |
| 57 | M1sterchamp/RigWorks-Studio | 25 | — | 未识别 | 2026-12-13 | Building, save-editing, rendering and exporting trucks |
| 58 | leonlarsson/truck-save-editor | 25 | Rust | MIT | 2026-12-09 | A fast, safe and good-looking save editor for ETS2 and ATS |
| 59 | MRBlueGame95/ETS2MP | 24 | C | 未识别 | 2013-05-01 | Old code of Euro Truck Simulator 2 Multiplayer |
| 60 | luuukske/MonoCruise | 24 | Python | MIT | 2026-12-19 | A better Adaptive Cruise Control for ETS2 |
| 61 | Shakes63/palisade | 24 | TypeScript | MIT | 2026-12-17 | Self-hosted Docker control panel for 22 game servers |
| 62 | Hary309/hry-core | 23 | C++ | MIT | 2024-09-12 | Small framework for creating plugins for ETS2 and ATS |
| 63 | Tarasa24/SCS_RPC2 | 22 | — | MIT | 2025-03-19 | Discord Rich Presence plugin for ETS2 and ATS |
| 64 | LaxZ/Radioliste_ETS2-ATS | 21 | — | 未识别 | 2026-11-05 | Eine neue Radio Liste für ETS2 und ATS |
| 65 | TruckersMP/GameClientSDK | 21 | C++ | MIT | 2026-08-28 | TruckersMP Game Client SDK |
| 66 | thomasa88/pyets2_telemetry_server | 20 | CSS | 自定义 | 2019-07-25 | Web dashboard for ETS2 in Linux |
| 67 | Rhaiderr/ets2-truck-dirt | 20 | C++ | GPL-3.0 | 2026-12-13 | Dynamic dust, mud and road grime for ETS2 and ATS |
| 68 | dariowouters/ts-extra-utilities | 20 | C++ | MIT | 2025-01-18 | Plugin adding experimental extra functionality |
| 69 | Gonzalox/full-profile-ets2-ats | 19 | — | GPL-3.0 | 2026-09-15 | Premade savegame with all trucks/garages purchased |
| 70 | MatthijsdeGoede/TOBJEditor | 17 | C# | 未识别 | 2021-07-16 | Batch edit and create TOBJ (Texture Object) files |
| 71 | ⚠️ Fieldaucabin/Euro-Truck-Simulator-2-Full | 16 | — | 自定义 | 2026-11-21 | euro truck simulator 2 windows — for Windows 11 and 10 |
| 72 | RobPz/ets2-psp-dashboard | 16 | C++ | MIT | 2018-11-09 | Virtual dashboard for ETS2 running on the PlayStation Portable |
| 73 | GitPolyakoff/TrucksBook-Stats-Parser | 16 | PHP | MIT | 2026-12-19 | Unofficial TrucksBook API with dynamic profile banner generator |
| 74 | alexChurkin/TruckRemoteControl | 15 | Kotlin | Apache-2.0 | 2026-10-11 | Unofficial Android remote control app for ETS2/ATS |
| 75 | WerewolfCustoms/ModsStudio2IssueBoard | 15 | — | 未识别 | 2024-12-26 | Task board and bug tracker for Mods Studio 2 project |
| 76 | yyysheng/ETS2mods | 14 | C++ | 未识别 | 2026-12-15 | Reverse posture and trajectory assistant for ETS2 1.60 |

---

## 附录 B：如何刷新这份清单

**直接用浏览器/curl 打这几个 URL**（未认证 GitHub Search API 限 10 次/分钟、Core API 60 次/小时，按 IP 计）：

```
https://api.github.com/search/repositories?q=ets2&sort=stars&order=desc&per_page=40
https://api.github.com/search/repositories?q=%22euro+truck%22&sort=stars&order=desc&per_page=40
https://api.github.com/search/repositories?q=topic:ets2&sort=stars&order=desc&per_page=40
https://api.github.com/search/repositories?q=truckersmp&sort=stars&order=desc&per_page=40
https://api.github.com/search/repositories?q=%22american+truck+simulator%22&sort=stars&order=desc&per_page=40
```

**单仓库核对 / 查 fork 血缘 / 查组织全家桶**：
```
https://api.github.com/repos/<owner>/<repo>            # license, pushed_at, archived, parent(fork 来源)
https://api.github.com/repos/<owner>/<repo>/forks?sort=stargazers&per_page=25
https://api.github.com/orgs/<org>/repos?per_page=60
https://api.github.com/repos/<owner>/<repo>/readme     # 返回 base64，比 raw.githubusercontent 稳
```

**批量刷新脚本**（保存为 `refresh.py`，`py -3 -I refresh.py`）：

```python
import json, urllib.request, urllib.parse, time, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

QUERIES = ["ets2", '"euro truck"', "topic:ets2", "truckersmp", '"american truck simulator"']
seen = {}
for q in QUERIES:
    url = ("https://api.github.com/search/repositories?q="
           + urllib.parse.quote(q) + "&sort=stars&order=desc&per_page=40")
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": "ets2-catalog-refresh"})
    try:
        d = json.load(urllib.request.urlopen(req, timeout=30))
    except Exception as e:
        print("FAIL", q, e); continue
    for r in d.get("items", []):
        seen[r["full_name"]] = r
    time.sleep(7)          # 避开 search 限流

for r in sorted(seen.values(), key=lambda x: -x["stargazers_count"]):
    lic = (r.get("license") or {}).get("spdx_id") or "未识别"
    print("%-46s %5d %-12s %-12s %s %s" % (
        r["full_name"], r["stargazers_count"], (r.get("language") or "-")[:12],
        lic[:12], r["pushed_at"][:10], "ARCHIVED" if r.get("archived") else ""))
```

> 有 GitHub token 的话加 `Authorization: Bearer <token>` 头，限额提到 5000 次/小时。
> 判断「是否值得二开」的三个硬指标：`pushed_at`（近半年内有提交）、`license.spdx_id`（非 null）、`archived`（false）。

---

## 附录 C：待核实 / 未核对条目

以下条目来自网页搜索，**尚未逐个调 API 核对 star/许可/维护状态**，用前请自行确认：

- `gpadilha/scs-sdk-csharp-plugin` — 纯 C# SDK 插件
- `N95JPL/SCS-Telemetry-Server` — Web + 串口遥测服务器
- `vjekoslavdiklic/lane_europilot`、`lotdcotw/ets2ap`、`vojtamolda/autodrome` — 自动驾驶
- `Ekey/ETS2.SCS.Tool`、`Luzifer/scs-extract`、`dprietob/scs-map-mod-packer`、`JohnKNess/ETS2_Mods_Examples` — 资源工具
- `dmarmelo/ets2-ats-job-sync`、`onurbalcii/OpenTacho` — 运单/数据
- `kuramochia/ToraCon-Helper`、`SnipsMine/ETS2-Autosplitter`、`GeoMaciolek/ETS2-Tools` — 外设/脚本
- `TheDutchLegacy`（用户，非组织）— 搜索里出现过其 SCS-SDK-Plugin 相关引用，实际仓库列表只有 `mks-scripts` 与 `maps` fork，**不是可靠的维护源**

**另外这些方向确认「不存在成熟开源实现」**（多轮搜索无果，别再浪费时间找）：
- Laravel/PHP 系的完整 VTC 管理面板
- TruckersMP 服务端本体（闭源，只有官方 GameClientSDK）
- Mods Studio 2 工具本体（GitHub 上只有 issue 板）

---

*本文档由 Claude Code 基于 GitHub API 实测数据整理，采集日 2026-12-23。所有 star/日期为快照，许可证以各仓库 LICENSE 文件为准。*
