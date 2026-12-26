# ETS2 AutoPilot — 跟着导航路线自动开(含红绿灯与跟车)

一个**自包含**的欧卡2 自动驾驶包。算法全在游戏外部跑,**只用 Python 标准库,零 pip 安装**。
拷到游戏机上,按下面 6 步做完即可用。

- 目标游戏:**Euro Truck Simulator 2,Steam 正版,1.62**
- 平台:**Windows 64 位**(用了 Windows 命名共享内存与全局热键)
- 生成日期:2026-12-23

> **⚠️ 先读这段**:本包的数学与决策逻辑经过 **283 项离线自检全部通过**,但**没有在真实游戏里端到端跑过**。
> 上车前务必按第 4–6 步走(自检 → 标定 → 只读观察),第一次实跑请选空旷场地、低速、短途,手放方向盘上。
> **只在单机用。** 多数 VTC / 排行榜禁止自动驾驶。

**上位机是网页界面**(`webui.py`,标准库 `http.server`,页面全内联、离线可用):
实时数据、俯视图、限速来源、参数在线修改、启用/停用、急停、日志。手机/平板也能开。

**想先看长什么样?** 不用装任何东西,双击 **`4_web_demo.bat`**(演示数据),或直接看预览图:

| 网页版(推荐) | 窄屏 / 手机 | 桌面版(备用) |
| --- | --- | --- |
| ![网页版](docs/界面预览-网页版.png) | ![窄屏](docs/界面预览-网页版窄屏.png) | ![桌面版](docs/界面预览-桌面版.png) |

完整部署按下面 0→6 步走一遍,之后日常只用 **`6_web.bat`**。

---

## 它能做什么,不能做什么

| 环节 | 谁负责 |
| --- | --- |
| 接任务、挂接货物 | **你** |
| 公司院内出库、开到公共道路 | **你**(游戏 GPS/路线在院内不可用) |
| 干线循迹:跟导航转弯、保持在路径上 | 本包 ✅ |
| 红绿灯、道闸 | 本包 ✅(保守策略,见下方限制) |
| 前车跟车距离、紧急制动 | 本包 ✅ |
| 弯道限速、游戏限速 | 本包 ✅ |
| 渡口 / 火车 | **你** |
| 到终点进院 + 倒车入库交货 | **你**(距终点 60m 自动降速并提示接管) |
| 高速左侧条件超车(默认关闭,见 `overtake`) | 本包 ✅(可选) |
| 挂车限速/间距自动收紧、折角告警 | 本包 ✅(自动识别) |
| 转向灯、倒车入库、右超车 | 不做 |

---

## 文件清单

| 文件 | 作用 |
| --- | --- |
| `README.md` | 本文件 |
| **`webui.py`** | **网页版上位机(推荐入口)**。标准库 http.server,页面全内联 |
| `gui.py` | 桌面版上位机(tkinter,备用,不需要浏览器) |
| `config.json` | **所有可调参数**。界面里可在线改并写回,不用改代码 |
| `runtime.py` | 后台运行时:控制循环跑在线程里,三个入口共用 |
| `autopilot.py` | 控制台入口(无界面)。`--dry` = 只读观察不发指令 |
| `ets2io.py` | I/O 层:TruckTel HTTP + 共享内存读取 + 坐标数学 |
| `control.py` | 控制层:纯跟踪、曲率限速、红绿灯、跟车、融合、**异常刹停**(纯函数) |
| **`mppi.py`** | **MPPI 采样式最优控制器**(运动学/动力学自行车模型),配置切换,默认不启用 |
| **`sim.py`** | **闭环仿真台**:不开游戏就能对比/调参两种控制器 |
| **`recorder.py`** | **行车记录**:每拍输入+决策落 JSONL,路线去重,超限自动滚动 |
| **`replay.py`** | **回放**:拿真实记录离线重跑控制器,换参数/换控制器看差异 |
| `selftest.py` | **离线自检 283 项**,不需要游戏/插件/地图 |
| `check_env.py` | 环境自检:定位游戏、查两个插件、端口、共享内存、地图 |
| `calibrate.py` | 转向量程/符号标定;`--watch` 只读观测坐标是否对齐 |
| `make_map_nodes.py` | 把地图解析结果转成 `map_nodes.json`(**含必需的轴交换**) |
| `make_map_lanes.py` | 从 parser 输出生成 `map_lanes.json`(每条路右车道中心偏移)与 `map_lanes_meta.json`(每方向车道数,超车判定用) |
| `fetch_deps.py` | 下载/安装 TruckTel 插件 |
| `map_nodes.json` | 地图节点表,**需要你自己生成**(第 3 步) |
| `map_lanes.json` | 道路车道偏移表(已随包生成;换地图后重跑 `make_map_lanes.py`) |
| `map_lanes_meta.json` | 道路车道数表(当前由偏移反推生成;重新跑 `make_map_lanes.py` 后为精确值) |
| `map_turns.json` | 路口/内部 prefab 的真实车道导向线(来自地图 navCurves,65,845 对节点) |
| `map_roads.json` | 弯曲道路中心线样条(来自节点位置+朝向的 Hermite 曲线,46,638 条) |
| `vendor/trucktel/` | TruckTel 压缩包下载目录 |
| `docs/` | 数据来源核实、第三方素材许可、界面预览图、ETS2LA Runbook、开源生态清单 |

### 双击入口

| 文件 | 作用 |
| --- | --- |
| `1_selftest.bat` | 离线自检(不需要游戏) |
| `2_check_env.bat` | 环境自检(游戏要在跑) |
| `3_calibrate.bat` | 转向标定 |
| `4_web_demo.bat` | **网页界面 + 演示数据**,装依赖前先看长什么样 |
| `5_web_dry.bat` | 网页界面 + 只读(不发指令) |
| **`6_web.bat`** | **网页界面,正式使用** |
| `7_web_lan.bat` | 网页界面对局域网开放(手机/平板可开) |
| `8_gui.bat` | 桌面版 tkinter 界面(备用) |
| `9_console.bat` | 纯控制台 |
| `10_sim.bat` | **闭环仿真**:不开游戏对比纯跟踪 / MPPI |
| `11_replay.bat` | **回放记录**(把 jsonl 拖到它上面) |
| `12_web_record.bat` | 网页上位机 **+ 行车记录** |

---

## 第 0 步:前置检查

1. 游戏是 **Steam 正版 1.62**。盗版/演示版会被 ETS2LA 的 SDK 拒绝加载(官方明说不修)。
2. 装 **Python 3.8+**(3.12 实测可用)。安装时勾 "Add to PATH"。命令行 `python --version` 能出版本。
3. **完全退出游戏**(装插件时要关)。
4. 清理 `文档/Euro Truck Simulator 2/mod`,只留正在用的 mod。
5. 如果装过 **SPAD.neXt**,先关掉——它会抢占同一块遥测共享内存。

---

## 第 1 步:装 TruckTel(提供遥测读取 + 控制输入)

```bat
python fetch_deps.py --install
```

它会下载官方 `trucktel.zip`(v0.1.2,2,856,671 字节)并解压进游戏 `bin\win_x64\plugins\`。

> **国内直连 GitHub release 常失败**(下载走 objects.githubusercontent.com)。失败时:
> - 用浏览器/下载工具手动下 `https://github.com/jvanstraten/TruckTel/releases/latest` 的 `trucktel.zip`,
>   放到 `vendor\trucktel\trucktel.zip`,再跑 `python fetch_deps.py --install`
> - 或 `python fetch_deps.py --url <你能访问的镜像地址> --install`

**然后必须手动打开输入子系统**:

1. 启动游戏一次。TruckTel 会弹出 landing page,**上面显示端口号**;没装 app 时它会生成默认 app 和 `config.yaml`。
2. 编辑 `<游戏>\bin\win_x64\plugins\trucktel\<app名>\config.yaml`,加上:

```yaml
input:
  float:
    steering: My steering axis
    aforward: My throttle axis
    abackward: My brake axis
```

3. 把 landing page 上的端口填进本包 `config.json` 的 `trucktel.base`。
4. 重启游戏(或游戏控制台 `sdk reinit`)。

**注意**:TruckTel 默认**完全关闭**输入子系统。而且**只声明你真正要用的通道**——注册输入本身会改变游戏行为(官方例子:一旦绑定 `engineelect`,E 键就只启动发动机不再启动电路)。

---

## 第 2 步:装 ETS2LA 插件(提供路线 / 红绿灯 / 车流)

需要游戏 `plugins` 目录里出现 ETS2LA 的 SDK 文件:**`ets2la_plugin.dll`**(主插件)、
`scs-telemetry.dll`、`scs_sdk_controller.dll`,以及一个无扩展名的版本标记文件 `ets2la_1.62`
(ETS2LA 的 `InstallSDK` 是原样拷贝 `Assets\SDKs\<版本>\Windows\` 下的全部文件;
`check_env.py` 同时接受 `ets2la_plugin.dll` 和旧命名 `ets2la_1.*.dll`)。
它来自 [ETS2LA/plugin](https://github.com/ETS2LA/plugin)(MIT),**该仓库没有独立 release**,两条路:

**路 A(省事,推荐)**:装一次 ETS2LA,让它把插件装进游戏。

1. 中国镜像下载(官方,免费):
   `https://cnb.cool/ETS2LA-CN/Euro-Truck-Simulator-2-Lane-Assist/-/releases/latest`
   选 `ETS2LA-win-release.msi`。**这是免费开源项目,任何收费代装都是违规。**
2. 版本要求:1.62 需 ETS2LA ≥ `2026.11.5257`。
3. 走完它的引导,在 **设置 → SDK** 里点安装。它会把
   `<ETS2LA安装目录>\Assets\SDKs\<游戏版本>\Windows\` 下的文件拷进游戏 `plugins`。
4. **之后不必运行 ETS2LA 主程序**,DLL 自己就会写共享内存。
   ⚠️ 如果 ETS2LA 主程序在跑并接管了转向/速度,会和本包打架——本包会检测到并警告。

**路 B(不装 ETS2LA)**:自己编译 `ETS2LA/plugin`(CMake + MSVC,仓库自带 `vendor/scs_sdk`),把产物 DLL 放进 `plugins`。

> ⚠️ 这个插件靠**内存特征码扫描**定位引擎结构,**游戏版本绑定极强**。1.62 上对不对得上必须实测(`check_env.py` 会告诉你)。游戏更新后可能失效。

---

## 第 3 步:生成地图数据 `map_nodes.json`

路线数据只给 **节点 uid**,不给坐标。必须有一份 uid→坐标表才能循迹。

**路 A(不用编译)**:用 [truckermudgeon/maps](https://github.com/truckermudgeon/maps) 的 parser 一次性导出。

```bat
:: 需要 Node + npm + node-gyp(会编原生 addon),只做一次
git clone --recurse-submodules https://github.com/truckermudgeon/maps.git
cd maps
npm install
npm run build -w packages/clis/parser
npx parser -i "D:\steam\steamapps\common\Euro Truck Simulator 2" -o out
```

几分钟,支持所有官方地图 DLC,**不支持第三方地图 mod**。产出 `out\europe-nodes.json`。然后:

```bat
python make_map_nodes.py <maps>\out\europe-nodes.json
python make_map_lanes.py <maps>\out
```

`make_map_lanes.py` 生成 `map_lanes.json`(每条路右车道中心相对节点中线的偏移,分隔路/
多车道靠它避开中央隔离带);包内已有一份,换地图/装新 DLC 后重新生成即可。

**★ 这一步有个会静默搞错一切的坑,本包已处理**:parser 导出节点时做了**轴交换**——
源码 `sector-parser.ts` 的 `toNode()` 是 `x=pos[0]/256, y=pos[2]/256, z=pos[1]/256`,
即 parser 的 `y` 是游戏的 Z(水平)、`z` 是游戏的 Y(高度)。而 TruckTel 的
`truck.world.placement` 是游戏系(X 东 / Y 上 / Z 南)。`make_map_nodes.py` 会换回来:
`world = [n.x, n.z, n.y]`。**别自己手写转换,直接用这个脚本。**

**路 B(最少总依赖,要编译)**:fork `ETS2LA/plugin`,在路线导出里把 `node->coords` 一起写出来
(`node_item_t` 第一个字段就是 `int3_t coords`),这样连地图文件都不用解析。然后:

```bat
python make_map_nodes.py my_dump.json --raw-fixed
```

`--raw-fixed` = 除以 256 且不做轴交换。**定点系数 256 来自 parser 源码,内存里的 int3 是否同编码需实测**:
车停某节点上,用 `calibrate.py --watch` 对比车位置与节点坐标。

---

## 第 4 步:自检

```bat
python selftest.py       :: 离线,283 项。不需要游戏。必须 ALL PASS
python check_env.py      :: 需要游戏在跑。会逐项告诉你缺什么
```

`check_env.py` 会检查:游戏路径、两个插件 DLL、TruckTel 端口与三根轴、四块共享内存、
地图节点数、**路线 uid 能否对上地图**(这项最能暴露轴序/尺度错误)。

---

## 第 5 步:标定转向(不能省)

SCS **没有文档**说明语义转向轴的量程和正负号。必须实测:

```bat
python calibrate.py
```

车停稳,它会发一串转向指令并读回 `truck.input.steering` / `truck.effective.steering`。判读:

- 读回值远小于发送值 → 放大 `config.json` 的 `steering.scale`
- 方向盘转的方向与预期相反 → 把 `steering.sign` 取反

再验证坐标是否对齐:

```bat
python calibrate.py --watch
```

**正常时**:最近路线点的 `lon` 是小正数或接近 0,`lat` 在 ±3m 内。
**如果 lat 动辄几百米** → `map_nodes.json` 的轴序或尺度错了,回第 3 步。

游戏内还要改两项设置(官方要求,否则转向幅度对不上):
**转向灵敏度 = 1.0**、**转向非线性 = 0.0**。

> **2026-12-23 在 ETS2 1.62.4.2 上实测补充(重要)**:
> - TruckTel 的语义 `steering` 轴在这个游戏版本上是**数字量**:发送值绝对值超过约 0.01
>   就被量化成 `±1`(游戏满舵方向),再按固定速率缓入;`input.steering` 只会是 0 / ±1,
>   并不是比例转向,纯跟踪的比例转向指令会被它变成"左右满舵"。
> - 因此 `config.json` 新增了 `input.steering_backend`,默认改为 **`ets2la_plugin`**:
>   转向改走 ETS2LA 插件已导出的 `Local\ETS2LAPluginInput`(26 字节 `<f?df?d`,
>   0.2s 时间戳超时,结构对照 ETS2LA/plugin `core.hpp:InputMemData`),实测是**比例量**
>   (`0.1→0.100 0.25→0.25 0.5→0.500 1.0→1.000`,正=左转,与 `effective.steering` 同号)。
>   油门/刹车仍走 TruckTel(实测刹车轴比例正确);此时游戏内灵敏度/非线性两项被旁路,
>   `steering.sign=-1 / scale=1.0` 保持不变即可。
> - 仍想用 TruckTel 转向:把 `input.steering_backend` 改回 `"trucktel"` 并按上面两项设置
>   标定(`steering.sign` 实测需改为 `+1.0` 才是右转负/左转正)。
> - `calibrate.py` 会自动按配置的后端测试:`ets2la_plugin` 下每档保持 1.7s(插件有 1.5s
>   缓入),`effective.steering` 与发送值一致即正常。
> - `make_map_nodes.py` 已修正:parser 输出的 uid 是**十六进制字符串**(BigInt 的 `toJSON`),
>   旧代码误按 base36 解析;`check_env.py` 的 ETS2LA 插件检测已接受 `ets2la_plugin.dll`。
> - **路线进近对齐(2026-12-23 实车定位发现)**:ETS2LA 插件导出的路线项是从**下一个节点**
>   开始的,车往往还在"上一节点→首节点"这段路上(实测离首节点 43m),车本身就在路上,
>   但旧逻辑拿"到最近节点距离"当偏离量 → 误报"偏离路线 43.1m,安全停车",俯视图蓝线也
>   悬在车前方。`control.align_route_to_ego()` 现在会在满足"在首段反向延长线后方、横向
>   ≤`route.approach_lateral_m`(6m)、朝向夹角 dot≥`route.approach_heading_dot`(0.7)、
>   距离≤`route.approach_max_m`(250m)"时,把车当前位置作为虚拟首点接到路线头,俯视图
>   蓝线从车开始;真偏航/朝向相反仍然走 failsafe。
> - **车道偏移(2026-12-23 定位发现)**:地图节点是**道路中线**,而车应该开在**右车道中心**
>   (实测车中心在节点线右侧约 2.0~2.5m),旧逻辑直接跟节点线 → 车会往路中间/中线压,
>   俯视图蓝线也偏在车左侧。`control.lane_shift()` 先把路线整体向右平移
>   `route.lane_offset_m`(默认 2.0;英国/日本等靠左行驶设负值如 -2.0)再交给纯跟踪和
>   俯视图。当前实测:偏离 2.6m → **0.6m**,转向 0.15 → 0.05。
> - **待机状态灯**:`6_web` 正式模式启动后是"待机(未启用)",旧代码待机时不读遥测,导致顶部
>   TruckTel 灯显示断开、像"连不上"。`runtime._run()` 待机时也每秒探测一次 TruckTel,
>   现在待机时五个灯全绿,点「启用控制」/F8 即开始行驶。
> - **稀疏路线节点导致中途误刹(2026-12-23 实车首跑发现)**:实跑约 180m 后停在路口,
>   原因是路线节点 p3→p4 相隔 95m,车走到两节点中间时离最近节点 31.8m > `off_route_m`(25)
>   → failsafe"偏离路线 31.8m,安全停车"。旧 `nearest_index()` 只算到**节点**的距离。
>   另外 ETS2LA 的路线列表在行驶中不会逐节点缩短(直到路线长度变化才重写),所以已过的
>   节点仍在列表里。`control.project_on_route()` 现在把车投影到**折线段**上求偏离和
>   插值剩余距离,前视/曲率从投影点起算;实测同一位置偏离 31.8m → **0.6m**,不再误停。
> - **分隔路中央隔离带导致撞绿化带(2026-12-23 实车发现)**:路口右转驶入
>   `City 2 lanes 1m offset`(双向各 2 车道 + 1m 中央隔离带)时,路线节点线是**路中央隔离带**,
>   统一右移 2m 仍落在绿化带上(实测车停在离路线 1.1m 处就是绿化带里);该路慢车道中心
>   实际在中线右侧 **7.25m**。`make_map_lanes.py` 从 parser 的道路/roadLooks 数据(车道数、
>   offset,车道宽 4.5m,对照 `linestring.ts:214`)生成 `map_lanes.json`;
>   `ets2io.route_points(..., lanes=...)` 现在**按每段道路**把折线斜接平移到本方向慢车道
>   中心,路口内部段(查不到)用 `route.lane_offset_m` 兜底。
> - **到终点不停车**:旧逻辑距终点 60m 内只把目标速度压到 `arrive_speed_mps`(8m/s≈29km/h),
>   过终点后仍以 29km/h 往前开。现在改为 `min(arrive_speed_mps, √(2·arrive_decel_mps2·剩余))`,
>   随剩余距离平滑降到 0,剩余 0 时目标 0、回正转向并保持制动。
> - **路口首节点偏移到隔离带另一侧(2026-12-23 第二次实车事故)**:返程沿分隔路向西行驶时,
>   路线首节点 p0 恰好是路口中心/中央隔离带上的节点,首段(p0→p1)穿过路口没有道路数据,
>   兜底 2m 沿 p0→p1 方向摆点把它放到了行车道的左内侧,车向左偏着去够它,在路口右前角
>   蹭上路缘/灯杆。`ets2io.route_points(..., adj=, ego=)` 现在会在"首段无道路数据"时,
>   从 `map_lanes.json` 的节点邻接表里找与车头方向一致、离车最近的那条**驶入道路**,用它的
>   车道偏移摆正首点(该处为右偏 7.25m),而不是用统一的 2m 兜底。
> - **城市路口 50km/h 切内弯压路缘(2026-12-23 第三次实车事故)**:路线 p2→p3 的转角在
>   稀疏长路段上(25m + 88m),旧弯道限速用相邻三点外接圆估曲率,把 33° 路口弯算成
>   R≈100m → 允许 57km/h,实际不减速;50km/h 时纯跟踪前视 16m,在路口切内弯,右轮
>   压上右侧人行道/绿篱。新增 `control.curve_speed_limit()`:转角 ≥15° 的急转点再与保守
>   半径 `R_cap=max(8, 450/θ°)` 取小,并按刹车距离 `sqrt(v_c²+2·a_brake·d)` 提前降速;
>   临近急转点同时把前视距离缩短到 `max(3, 0.35·d+2)m` 减少切弯。例:45° 弯 50km/h 接近
>   时 20m 前压到 37km/h,到弯点压到 18km/h。
> - **路线"提前右转"撞右侧路缘 = 直线弦切弯(2026-12-23 第四次实车发现,用户直觉正确)**:
>   ETS2LA 的路线共享内存只有节点 uid(数量少、间距 25~95m),两点之间是直线弦:
>   - 路口内没有道路数据 → 弦直接从安全岛/人行道上切过去;
>   - 弯曲道路两节点间是弧线 → 弦落在弯道内侧,车沿弦走就提前右转压右侧人行道。
>   单靠插件拿不到更多点,于是用 maps parser 的地图数据重建**真导航轨迹**:
>   `map_turns.json`(prefab `navCurves` 车道曲线,65,845 对有序节点)、
>   `map_roads.json`(道路样条 `toSplinePoints`,46,638 条弯道);
>   `ets2io.route_points(..., turns=, curves=)` 把每段替换成稠密点(当前路线 9 点 →
>   66 点),道路段再按 `map_lanes` 偏移到右车道,路口段直接用车道路径(本身已是车道中心)。
>   实测同一车辆位置偏离 7.0m → 2.2m,路线顺着真实弯道走,不再提前切右边。
> - **两个 6_web 实例同时控制打架(2026-12-23 第五次事故的真凶)**:Windows 的
>   `HTTPServer.allow_reuse_address` 允许第二个实例也绑 8765,结果旧进程(22:38 启动,旧代码)
>   和新进程(22:49 启动,当时还没载入稠密轨迹)都在每拍写转向/油门,互相覆盖指令,车被开歪
>   压右路缘。`webui.py` 现在启动前探测端口,已被占用就打印提示并退出,不再允许双实例;
>   重启前请确保任务管理器里没有残留的 `python.exe webui.py`。
> - **启用后车不动 = 稠密点数超过 search_near 导致后段投影丢失(2026-12-23)**:路线换成稠密
>   轨迹后 9 个节点 → 66 个点,而 `project_on_route()` 原来只搜前 `search_near=60` 个点;
>   车开到第 60 个点之后就搜不到自己 → 误报"偏离路线 38m,安全停车"→ 原地不动。
>   现在改为全量投影;并且车已越过终点但在 `arrive_m`(60m)范围内时按"终点停稳"处理,
>   不再误报偏离(超出 60m 才 failsafe)。
> - **车头朝向反了仍打满方向给油,原地乱转(2026-12-23)**:路线本身没问题(横向偏离 0.74m),
>   但车被手动调头后车头与路线方向夹角 82°(接近垂直/反向),纯跟踪的目标在侧后方,
>   于是打满方向 + 0.5 油门原地乱开;同时游戏还弹了"驻车制动已启用"。现在 `plan()` 增加
>   朝向校验:`route.heading_tol_deg`(默认 60°),超过就 failsafe 刹停并提示
>   "车头朝向与路线夹角 xx°(方向反了?),安全停车,请接管调头",不再给油/打方向。
> - **关闭后手动没反应(2026-12-23)**:两个原因叠加——(1) 游戏窗口不在前台时,SCS 的 SDK
>   输入设备处于未激活状态,最后写入的 `truck.input.brake=0.25` 会一直卡住(把游戏窗口切回
>   前台后实测立刻恢复);(2) failsafe 停车时旧代码仍每拍写 `ETS2LAPluginInput` 的转向覆盖
>   (steer=0),把方向盘锁住。现在 failsafe(含朝向反了/偏离)会 `pin.release()` 释放插件
>   覆盖,司机可立刻手动打方向;另新增 `13_reset_inputs.bat` / `reset_inputs.py` 一键归零
>   TruckTel 三轴并释放插件覆盖,`runtime.build()` 启动时也会自动归零残留输入。
> - **路线缓存过期导致"明明朝目标却被判方向反了 178°"(2026-12-24 定位)**:
>   ETS2LA 插件 `get_navigation_data()` 只在 `physical_route_items.size != last_route_length_`
>   时才重写 `Local\ETS2LARoute`。中途改了导航/任务但路线项数恰好仍为 9 时,共享内存里还是
>   上一条旧路线(游戏地图上是 1km 外的另一目的地,缓存路线却是 150m 外的东北方向)→
>   朝向校验算出 178° 反了。现在 `plan()` 用游戏自己的 `truck.navigation.distance` 与缓存
>   路线剩余距离对比:差 > `route.stale_route_m`(80m)且 >30% 时提示
>   `导航路线缓存过期(游戏剩余Xm,缓存路线Ym),请重启游戏刷新插件路线再试`
>   并刹停。改过导航后**完全退出游戏重进**即可让插件重新写一次路线。
> - **节点衔接处短反向连接段导致朝向误判(2026-12-24)**:道路偏移段终点与路口导向线起点
>   相差 2~3m 时会形成一个方向略反的短连接点;朝向校验拿"紧邻下一个点"做切线,算出
>   160° 又误报"方向反了"。现在 `route_points()` 对 <6m 的段间衔接点做吸附对齐,
>   朝向校验改为取前方约 6m 的路线切线;自检 182 项全过。
> - **6m 切线跨折点时漏加前段位移(2026-12-24)**:切线循环里 `tx,tz` 只取了最后一段
>   截取的部分(如 1m 右转方向),忘了加上前面 5m 直行的位移,在“5m 直行 + 急转”处
>   又把 15° 算成 66° 误判方向反了。已改为 `目标点 - 投影点` 的总位移;自检 182 项全过。
> - **多车道单行路衔接 13m 错位折返开进护栏(2026-12-24)**:路口导向线终点在普通车道,
>   而下一段是 3 车道单行路(lanesRight=3 → 右车道偏移 11.25m),两段衔接点错位约 13m,
>   6m 吸附阈值没兜住,留下一段朝护栏方向的小折返,车顺着开进护栏卡住。阈值放宽到
>   30m(覆盖 3~4 车道单行/宽隔离带的最大偏移差),吸附后路线在该路口平滑通过;自检 182 项。
> - **`truck.navigation.speed.limit` 为 -1 时把车停死(2026-12-25)**:游戏在无导航限速数据时
>   返回 `-1.0`(实测 1.62),旧代码 `nav or INF` 把 `-1.0` 当真值,`v_target = max(-1, 0) = 0`
>   → 高速上目标速度变 0 原地卡住。现在 `<=0` 一律按无限速处理;自检 276 项。
> - **带挂车 88° 小弯翻车(2026-12-25 实车发现)**:`ger7` 路口有一个 88° 急转(R≈13~15m),
>   进弯速度 26km/h 时侧向加速度 0.37g,22t 挂车直接侧翻。原因三处叠加:
>   1. 旧 `curve_speed_limit()` 用相邻密集点外接圆估曲率,样条短段(3~7m)噪声会把 R 估小/估大,
>      且急弯(转角<15° 的顶点)没有安全余量;
>   2. 纵向刹车是纯 P 控制 `kp=0.1, brake_gain=2`,进弯前降不到目标速度;
>   3. 带挂车 `a_lat_scale=0.65` 让高速缓弯(300~500m)限速过保守(79~103km/h)。
>   修复:`curve_speed_limit()` 改为前后各取 `curve_tangent_win_m`(8m)弦长做外接圆;新增
>   急弯判定 `r_eff < curve_sharp_r_m`(30m)时再乘安全余量 `curve_sharp_a_scale`(0.45)且
>   刹车距离按 `curve_sharp_brake_scale`(0.55)折算(实测进弯速度从 25.8 → 19.5km/h,
>   侧向加速度 0.21g);`speed.brake_gain` 2.0→3.0;`trailer.a_lat_scale` 0.65→0.8
>   (高速 R=300/400/500m 限速 79/92/103 → 88/102/114km/h,缓弯不再过度保守)。
>   新增 `speed.curve_tangent_win_m` / `curve_sharp_r_m` / `curve_sharp_a_scale` /
>   `curve_sharp_brake_scale` 参数与校验。
> - **高速跟车探测偏晚 + 车道偏移遗漏 5 车道单行路(2026-12-26)**:
>   1. 车体系矩形(lon/lat)在弯道/出口匝道上会把弯过去之后的前车判成"旁车道",
>      79km/h 接近事故车流时第一次探到时间距只剩 28m,线性跟车仍给 45km/h,紧急制动
>      也没停住。新增 `control.follow_speed_limit_route()`:把前车(含挂车)投影到参考
>      路线 `pts[i:]` 上按弧长/横向距离判定,并加刹车距离硬上限
>      `v <= sqrt(v_lead² + 2·a_brake·(gap - emergency_gap))`(`follow.a_brake_mps2=2.5`);
>      超车变道阶段仍只用带 `lane_offset` 的车体系探测,避免把原车道慢车误判。
>   2. `calibrate_lanes.py` 的簇最小样本数 8 让冷门 look 永远得不到实测校正:
>      5 车道单行路 `ger28`/`un05` 只有 6/3 个端点样本,一直沿用 `(5-0.5)*4.5=20.25m`,
>      实测最右可通行车道在 +6.75m,车顺着偏出 13m 压到路边。样本数 <8 时改为退回
>      `fallback_n=2`,重跑标定后 `ger28`→6.733m、`un05`→2.251m,另修正
>      balt7/balt22/blke41/ibe8/look24/fr1/balt35/ger23b 等 30 余个 look;自检 276 项。
> - **园区安全道闸自动停住(2026-12-26 实车观察)**:出口/入口安全道闸 `type=2 state=1`
>   被 `light_speed_limit()` 判成"道闸未开 6m"停车等待——这是预期行为,需人工按
>   Enter 完成安全检查后道闸才抬杆;不属 bug,已在排障记录中备注。
> - **燃油耗尽原地停住(2026-12-26 实车观察)**:长途行驶后 `truck.fuel.amount=0`,
>   仪表提示"燃油已耗尽",`truck.engine.enabled=False`——此时上位机仍显示"目标79km/h |
>   硬上限"并继续给油,但发动机已熄火不会动。这不是控制逻辑 bug,需人工呼叫道路救援
>   (紧急加油)或进维修站加油;webui 已加"燃油/续航/发动机熄火"行与顶部横幅提示。
> - **低油量自动找加油站(2026-12-26 改为"只找任务路线前方顺路加油站")**:新增 `refuel.py` +
>   `make_gas_stations.py`(从 `europe-pois.json` 的 `gas_ico` 提取 1592 个加油站 -> `map_gas.json`)。
>   `config.json` 新增 `refuel` 段:`fuel_fraction=0.2` 或 `range_km=120` 触发;
>   **只在当前任务路线还没走的部分**(`route_pts[j:]`)找离路线横向 ≤ `route_lat_m`(40m)、
>   沿路线前方 ≤ `max_cost_m`(20km) 的最近加油站,用"任务路线从车到加油站那一段 + 加油站 POI"
>   当参考路线顺路开过去,不绕路不掉头;到终点都没有就按原路线继续并记日志。
>   最初版本是在道路图上做 Dijkstra 找"最近可达加油站",实测会掉头去反方向 2km 外的加油站,
>   在窄路掉头时和旁边车撞了,所以改成现在这种沿任务路线顺路找。
>   油量恢复(refuel.refueled,与 should_refuel 对偶的迟滞判断)后自动退出回到原导航。
>   webui 参数面板新增「加油」组:**低油量自动找加油站(开/关开关)**、加油顺路横向上限(m)、
>   加油最远距离(km);不想自动找就关掉开关。自检 276 项全过。
> - **运输效率提速(2026-12-26)**:用户反馈"运输效率有点低,在保证不翻车不撞车前提下加速快点"。
>   调整 `config.json` 速度段:`cap_mps` 22.0→**24.5**(79→88.2 km/h)、`max_throttle` 0.5→**0.8**、
>   `kp` 0.1→**0.15**、`curve_brake_mps2` 2.0→**2.5**;急弯安全参数保持
>   `curve_sharp_a_scale=0.45 / curve_sharp_brake_scale=0.55` 不变。离线仿真:88° 急弯
>   入弯 19.5 kph(与提速前一致,不翻车),直路 0→70 km/h 加速时间 46.3s→29.4s。
>   同时修了"游戏导航已到终点(navdist≈0)但缓存路线还剩几十米"被误报为"导航路线缓存过期"
>   的问题(到达目的地时不再误判)。自检 276 项全过。
> - **高速汇入口/出口被带偏进匝道(2026-12-26)**:用户反馈"一直在最右车道,高速右边有汇入口时
>   会开到汇入口车道,再回到左车道"。原因是 `map_lanes.json` 对 `exit one lane` 模板
>   (ger17 hw2 exit one lane / ger18 hw3 exit one lane / balt8 hw5 exit one lane /
>   template19/20/43/44)按"最右物理车道"校正;实测主路 prefab turn 接在它左边一条车道
>   (ger17: -2.25 接 ger13 主路、+2.25 接 ger2 出口匝道;ger18: +2.25 接 ger16 主路、
>   +6.75 接 ger2 匝道),所以最右车道其实是出口/汇入车道。`calibrate_lanes.py` 现在对
>   名称含 `exit one lane` 且车道数 ≥3 的 look 取右侧主行车道(= 最右 - 4.5m):
>   ger17/template19/template43 → -2.25,ger18/template20/template44 → 2.25,
>   balt8 → 2.24,重新生成 `map_lanes.json`。
> - **汇入/驶出段路线左右摆(2026-12-26)**:用户反馈"一直走最左车道的问题还有 / 这种情况
>   他会往右走一下"。复核实车轨迹:汇入/驶出段(如 fr hw2 exit one lane)的 `map_lanes`
>   存的是主行车道偏移(-2.25),而相邻 prefab 导向线走的是汇入/出口车道(+2.25);原
>   `route_points` 整段按主行车道平移,路段起点/终点与导向线差 4.5m,靠"段间错位吸附"
>   硬接,车先被拽进主车道、到下一路口又拐回汇入车道(汇入口看就是"往右走一下")。
>   现在 `ets2io.route_points` 把路段起/终点偏移分别接到相邻导向线端点的实际横向位置
>   (0.6~10m 视为同一组车道),沿路段 smoothstep 平滑过渡;带样条的路段用逐顶点法线
>   平移(`_shift_by_vals`),不再用会跑飞的斜接交点。自检新增 4 条(汇入/驶出/直行/
>   样条无折返),共 280 项全过。
> - **小 S 弯缺曲线导致车晃 2m(2026-12-26)**:后台盯车发现 23:41 一次偏离 2.1m。该段
>   template15(122m)在 `map_roads.json` 里没有曲线:原曲线只按“length 明显大于弦长”
>   筛,小 S 弯起终点偏角抵消被漏掉,路线退化成直线弦(与真实路面差 1.8m、两端各 ~10°
>   折角)。新增 `make_map_roads.py`:对缺曲线的道路段用节点位置+rotation 做 Hermite
>   样条(与原 46638 条同公式,误差<0.01m),筛“端切线偏角≤40°、横向偏差≥0.25m、
>   非隐身/人行道 look”,补了 3579 条(46638→50217)。自检新增 1 条,共 281 项全过。
> - **顶住障碍物保护(2026-12-26)**:A4 施工路段右侧围挡/挖掘机不在遥测与交通共享内存里,
>   车顶上去后控制器仍按 88 km/h 目标一直给油(油门 0.8 顶了约 1.5 分钟)。`runtime._run`
>   新增卡住保护(`config.json` 的 `stuck` 段):目标 >3 m/s、油门 >0.15、没刹车但车速 <0.4 m/s
>   持续 3s(且不是红灯/道闸/跟车/终点/安全停车),自动停控归零并提示手动倒车或 F1 拖吊。
>   自检新增 2 条,共 283 项全过。
> - **高速限速可上浮 10%(2026-12-26 用户要求)**:`control.plan` 对游戏导航限速
>   ≥ `speed.limit_scale_min_mps`(默认 19 m/s ≈68km/h)的按 `speed.limit_scale`
>   (默认 1.1)上浮:80 km/h → 88 km/h,仍受 `speed.cap_mps`(24.5)与弯道曲率限速约束;
>   市区 50/60 km/h 不上浮。webui 速度组新增「高速限速系数」;自检 276 项全过。
> - **换车一键标定(2026-12-26)**:新增 `truckcal.py` + webui「换车一键标定(轴距/转向)」按钮
>   (`POST /api/calibrate`)。从 TruckTel 遥测 `truck.wheel.position` 的前后轴 z 差推导
>   `steering.wheelbase_m`(实测当前 Actros 为 3.502m),从 `truck.wheel.steering`(圈数,±0.25=±90°)
>   与 `truck.effective.steering` 的比值推导 `steering.max_steer_rad`。
>   **两个参数必须成对更新**:纯跟踪转向增益是 `wheelbase_m / max_steer_rad` 的比值,
>   只改轴距不改转角会缩小增益导致弯道推头(实测只把 4.0 改成 3.502 后隧道 R≈300m 弯道向外偏 5m 撞墙)。
>   现在只有两者都采到样本才写回 config;只测到轴距时不改并提示"行驶中打一下方向再点标定"。
>   写回后热重载;界面上直接显示更新了哪些参数。自检 276 项全过。
> - **路线自重叠(园区回环)原地绕圈(2026-12-26)**:`control.plan(..., prev_j=)` 按上一拍投影段号
>   在 `[prev_j-2, prev_j+project_window]` 进度窗口内投影,窗口内偏离仍 > `off_route_m` 才回退
>   全量搜索;`runtime.Runner._route_j` 跨拍保存。解决园区路线首段回环时车反复绕圈。
>   自检 276 项全过。
> - **上位机俯视图不显示路线 / 车辆不在中心(2026-12-25)**:`runtime._view()` 只取 `pts[:200]`
>   且 `lon<=120` 才收点,车开过 200 个稠密点后(长途路线 1295 点)路线视图为空;
>   另外画布固定 `cy = H-34` 把车钉在底部。现在 `_view()` 取全部点并保留一个超出视界的点
>   让折线画到画布边缘;`webui.py` 俯视图改为 `cy = H/2`(车在正中),刻度从 -60m 到 140m
>   双向标注。

---

## 第 6 步:试跑(网页界面)

```bat
4_web_demo.bat    :: 演示数据,不需要游戏。先看界面长什么样
5_web_dry.bat     :: 只读:显示所有决策但不发任何指令。先这样跟车开一段
6_web.bat         :: 正式使用,自动打开 http://127.0.0.1:8765/
```

或用命令行:

```bat
python webui.py --demo
python webui.py --dry
python webui.py
python webui.py --host 0.0.0.0    :: 手机/平板可访问(注意安全)
python webui.py --port 9000 --no-browser
python gui.py                     :: 桌面版 tkinter,不用浏览器
python autopilot.py --dry         :: 纯控制台
```

**操作顺序**:

1. 接任务、挂好货物
2. **手动开出公司院,上公共道路**
3. 确认游戏内 GPS **有导航路线**
4. 点界面上的 **「启用控制」**(或按 **F8**)
5. 手放方向盘上,随时接管(**F8 / 界面按钮 / 急停**;打方向能否抢回控制取决于 `takeover.enabled`,见「安全加固」第 4 条)
6. **距终点 60m 会自动降速并提示接管**,进院倒车交货由你完成

关闭、退出、Ctrl+C 停服务、异常时都会把三根轴归零。连续 5 次读不到遥测会自动关闭。

---

## 上位机界面说明

主界面是 **网页版**(`webui.py`),用标准库 `http.server`,**HTML/CSS/JS 全部内联在 py 文件里**——
不连 CDN、不装前端工具链、断网也能用。默认只监听 `127.0.0.1:8765`。

![网页版界面](docs/界面预览-网页版.png)

**布局**(卡车仪表盘风格,深色):

- **左 · 仪表**:240° 弧形速度表(绿→青→琥珀渐变,琥珀刻针标出**目标车速**),
  下面油门 / 刹车 / 转向三条实时条(转向是**双向**的,中线为零),再往下是限速来源徽章、明细、日志。
- **中 · 俯视图**:蓝线=导航路线(带辉光),**本车画成卡车俯视图**(驾驶室 + 前照灯),
  交通车/挂车画成车厢矩形,**红绿灯画成三灯灯箱**(只点亮当前那盏),道闸画成栏杆(开启会抬起),
  青色半透明带=**跟车横向走廊**,琥珀虚线=**跟车视距**,每 20m 一条距离刻度。
- **右 · 参数**:按 速度 / 循迹 / 转向 / 跟车 / 红绿灯 分组,每组带图标。
- **顶部**:卡车 logo + 五个带图标的状态灯(TruckTel / 路线 / 红绿灯 / 车流 / 地图)+ 模式徽章。
- **底部**:启用控制(电源图标)/ 急停(手掌图标)。

图标用 **Tabler Icons(MIT)**,**内联成 SVG sprite**,不连 CDN、不加载外部字体,断网可用;
许可与改动说明见 `docs/第三方素材许可.md`。俯视图里的卡车/灯箱/栏杆是自绘 Canvas 图元。

**几个最有用的地方**:

- **「限速来源」徽章**:直接告诉你此刻是谁在压速度——`硬上限` / `弯道` / `游戏限速` / `红灯 32m` / `跟车 间距23.0m` / `终点接近`。**车不动时先看这里**。
- **俯视图**:一眼看出坐标对不对。蓝线应该从本车前方顺着路延伸;**如果蓝线横着飞出去或偏在几十米外,就是 `map_nodes.json` 轴序/尺度错了**(回第 3 步)。
- **参数在线改**:填完点「应用参数」立刻生效并写回 `config.json`,不用重启。只允许改白名单内的参数。
- **急停按钮**:立即关闭控制并把转向/油门/刹车全部归零。
- **只读模式**(`--dry`):界面照常显示所有决策与俯视图,但**一条指令都不发**。第一次务必先用它。
- **演示模式**(`--demo`):假数据,不需要游戏和插件,装东西之前就能看界面。

**手机 / 平板**:界面是响应式的,窄屏自动变单列(俯视图排最前)。

**屏幕小 / 浏览器放大了看不到按钮?** 宽屏(≥1181px)且窗口够高(≥600px)时,整页锁在一屏内:
画布和日志自动收缩,参数列表在卡片内滚动,**「应用参数」「启用控制」「急停」始终可见**,不用滚页去找。
窗口更窄或更矮时退回正常的整页滚动。另外浏览器缩放用 **Ctrl+0** 可以一键回到 100%。

**超宽屏**:页面**铺满整个窗口宽度**(没有居中留白),三列按 1 : 2.7 : 1 分配;
≥2000px 时字号、图标、间距整体放大一档,俯视图里的车/红绿灯/刻度也跟着比例尺放大,不会显得空荡。

![窄屏](docs/界面预览-网页版窄屏.png)

用 `7_web_lan.bat`(即 `--host 0.0.0.0`)对局域网开放,然后在手机浏览器开 `http://<电脑IP>:8765/`。
⚠️ **同网任何设备都能控制你的游戏**,自行确认网络安全。

**桌面版备用**(`gui.py`,tkinter):不需要浏览器,功能等价,观感朴素一些。

![桌面版](docs/界面预览-桌面版.png)

界面开着时 **F8/F9 热键依然有效**(不需要窗口在前台)。

> 验证情况:网页版做过宽屏/窄屏实际渲染截图(上面三张图就是实拍),API 端点实测通过;
> 桌面版做过构建+渲染冒烟测试(`python gui.py --smoke`);
> 运行时的启停/归零/只读/热重载行为有 11 项自动化用例覆盖。

---

## 参数调优(`config.json`)

| 参数 | 默认 | 什么时候改 |
| --- | --- | --- |
| `steering.scale` / `sign` | 1.0 / -1.0 | **必须标定**,见第 5 步 |
| `route.lookahead_min_m` / `_k_s` | 6.0 / 0.7 | 画龙就加大;切弯太狠就减小 |
| `steering.wheelbase_m` / `max_steer_rad` | 4.0 / 0.6 | 换车型 |
| `speed.a_lat_max_mps2` | 2.5 | 带挂车时会自动按 `trailer.a_lat_scale`(默认 0.8)再压低;想更保守就调小 |
| `speed.curve_lookahead_m` / `curve_brake_mps2` | 120 / 2.5 | 弯道提前减速的视距与刹车减速度(越小越保守) |
| `speed.curve_tangent_win_m` | 8.0 | 估算曲率时前后弦长,平滑短段样条噪声 |
| `speed.curve_sharp_r_m` | 30.0 | 半径小于此值按急弯处理,再乘安全余量 |
| `speed.curve_sharp_a_scale` / `curve_sharp_brake_scale` | 0.45 / 0.55 | 急弯横向加速度缩放 / 刹车距离折算(越小进弯越慢) |
| `speed.brake_gain` | 3.0 | 纵向 P 刹车增益,越大降速越快 |
| `speed.kp` | 0.15 | 纵向 P 增益,越大加速/减速响应越快 |
| `speed.cap_mps` | 24.5(88.2km/h) | 硬上限(2026-12-26 由 22.0 提速到 24.5,弯道仍按曲率限速) |
| `speed.max_throttle` | 0.8 | 起步太猛就调小(2026-12-26 由 0.5 提到 0.8 加速更快) |
| `speed.limit_scale` / `limit_scale_min_mps` | 1.1 / 19.0 | 游戏限速上浮系数(仅对 ≥19m/s≈68km/h 的高速限速生效,80→88km/h;市区 50/60 不上浮),结果仍受 `cap_mps` 约束 |
| `route.off_route_m` | 25.0 | 超出即交还控制(现在比的是到路线横向距离) |
| `route.lane_offset_m` | 2.0 | 路口/未知路段兜底偏移(右行);各条路按 `map_lanes.json` 自动偏移 |
| `route.arrive_decel_mps2` | 1.5 | 终点前匀减速曲线的减速度,越小人越晚开始刹、越柔和 |
| `route.approach_max_m` / `_lateral_m` / `_heading_dot` | 250 / 6 / 0.7 | 车在首节点后方的进近段时接上虚拟首点的判定门限 |
| `route.arrive_m` / `arrive_speed_mps` | 60 / 8 | 终点接管提示时机 |
| `traffic_light.horizon_m` / `lateral_m` | 60 / 6 | 误停太多就收窄 |
| `traffic_light.stop_margin_m` | 6.0 | 停车线前留多少米 |
| `traffic_light.facing_filter` | **false** | 见下方限制,验证后再开 |
| `follow.time_headway_s` / `min_gap_m` | 1.6 / 8.0 | 跟车太近/太远 |
| `follow.lane_half_width_m` | 2.2 | 误把旁车道车当前车就调小 |
| `follow.emergency_gap_m` | 4.0 | 紧急制动阈值 |
| `hotkeys.toggle_vk` / `quit_vk` | 119 / 120 | F8 / F9,查 Windows 虚拟键码 |

---

## 排错

| 现象 | 处理 |
| --- | --- |
| `连不上 TruckTel` | 游戏在跑?插件装了?`config.json` 端口对?浏览器开 `/api/rest/input/list` 试 |
| `这些轴没注册成 float` | 第 1 步的 `config.yaml` 没写 `input.float`,或没重启游戏 |
| `读不到 Local\ETS2LARoute` | ETS2LA 插件没装或版本不匹配,回第 2 步 |
| `路线点不足` | 游戏里没设导航;或 `map_nodes.json` 覆盖不到当前区域(地图 DLC/mod) |
| `偏离路线 xxx m,交还控制` | 轴序/尺度错了(第 3 步),或你真的开出了路线 |
| 方向盘乱打 | 第 5 步没标定;或游戏内灵敏度/非线性没改 |
| 一直不动 | 没按 F8;游戏暂停中;红灯/前车把它限速到 0(看 `--dry` 输出的约束项) |
| 老是无故停车 | 红绿灯保守策略误判,收窄 `traffic_light.lateral_m` / `horizon_m` |
| 弯道翻车 | 调小 `speed.a_lat_max_mps2` |
| 提示 ETS2LA 正在接管 | 关掉 ETS2LA 主程序,只留 DLL |
| 游戏更新后全失效 | 插件特征码版本绑定,等插件更新或换路 B 自己编译 |

---

## 已知限制(务必知道)

1. **红绿灯判定是保守启发式**:只看"前方 + 横向走廊内 + 非绿灯"就减速停车,**没有判断这盏灯是否管你这条车道**。
   所以复杂路口可能**误停**(安全但烦)。`traffic_light.facing_filter` 默认关闭;
   等你用 `--watch` 确认了灯朝向语义,再打开它来减少误停。**宁可误停,不闯红灯。**
2. **默认不做避障、变道、超车**。跟车只处理同向同车道前车;高速左侧超车需显式打开 `overtake.enabled`,仅覆盖同向≥2车道、无灯/急弯/终点的高速段,详见下文「本车挂车与高速超车」。
3. **院内 / 渡口 / 路口内**游戏 GPS 与路线可能不可用,这些场景必须人工。
4. **未端到端实测**。所有数据来源与结构已对照源码核实(见 `docs/数据来源与核实.md`),
   但真实路面行为需要你验证。
5. **版本绑定**:ETS2LA 插件靠内存特征码,游戏大更新后可能失效。
6. **只在单机用**。联机注入有封号风险,多数 VTC/排行榜禁止自动驾驶。

---

## 感知能力边界(它"看得见"什么)

本包**没有摄像头/雷达感知**,而是直接读游戏内部对象状态(ETS2LA 插件导出到共享内存)。
好处是没有遮挡、没有误检、没有天气影响;代价是**只能看见插件导出的那些字段**。

| 目标 | 数据来源 | 拿到的字段 | 现在用来干什么 |
| --- | --- | --- | --- |
| 周围车辆(≤40) | `Local\ETS2LATraffic` | 全局中心坐标、朝向四元数、宽/高/长、速度、加速度、id | 挑同向同车道最近前车 → 时距跟车 + 紧急制动 |
| 前车挂车(每车≤3) | 同上,紧跟车头的 3 个槽 | 中心坐标、朝向、宽/高/长 | **算净间距时取最靠后那一节的后保险杠** |
| 红绿灯 / 道闸(≤40) | `Local\ETS2LASemaphore` | 全局坐标、朝向、类型、状态、剩余秒数 | 前方走廊内非绿灯 → 减速停车;道闸未开 → 停车 |
| 导航路线(≤6000 点) | `Local\ETS2LARoute` | uid + 距终点 + 时间 | 配 `map_nodes.json` 还原几何 → 纯跟踪 |
| 本车 | TruckTel 遥测 | 位姿、速度、实际转向、导航限速、剩余距离 | 反馈与限速 |
| 接管检测 | `Local\ETS2LAPluginStatus` | 转向/加速度被玩家接管 | 提示与冲突告警 |

**明确没有做的感知**(想二开就从这里挑):

- **停放车辆**:插件另有 `Local\ETS2LAParkedVehicles` 块,本包**没读**。路边停车、施工占道看不见。
- **车道归属**:车用固定横向走廊 `follow.lane_half_width_m`(默认 ±2.2m)近似,不是真车道拓扑。
  弯道内侧/外侧、变道中的车会误判(漏检或误检)。灯同理,没有"这盏灯管哪条车道"。
- **对向车 / 横穿车**:`same_dir_dot` 过滤后**直接忽略**。所以**无保护左转、路口横穿完全没有保护**。
- **切入预测 / TTC**:只用瞬时距离与瞬时速度做 P 控制,`accel` 字段读了但没用;不做 cut-in 预判、不算碰撞时间。
- **侧后方**:只看的 `lon > 0`,后方与侧方车不参与决策 → **不具备安全变道的前提**。
- **横向包络**:车用中心点 ± 半宽近似,没做旋转矩形相交,挂车折头(jackknife)时可能漏检。
- **40 辆 / 40 盏上限**:插件按距本车远近排序后截断,远处的东西本来就不在块里。
- **行人 / 自行车**:游戏本体几乎没有,插件也不导出。

> 一句话:**它是"同车道跟车 + 走廊内红灯停车"级别的感知,不是城市 NOA。**

---

## 安全加固(2026-12-23 修的四条)

| # | 原来的问题 | 现在 |
| --- | --- | --- |
| 1 | 丢路线 / 偏离过大 / 拿不到位姿时返回**转向0 油门0 刹车0**,高速上等于空挡滑行 | `control.failsafe()` **刹停**:速度 >0.5m/s 用 `speed.fail_brake`(默认 0.6),停稳后 `hold_brake`。只有"游戏已暂停"才三轴全零 |
| 2 | 控制线程没有 try/except,任何异常都会**静默死掉**,而界面还显示"控制中" | `runtime._loop()` 包了兜底:异常 → 写日志(含 traceback)→ 三轴归零 → 关闭控制 → `alive=False` |
| 3 | 参数只做 `float()`,`0` / 负数 / `inf` / `nan` 全收,还会热加载进控制律 | `ets2io.PARAM_LIMITS` + `check_param()`,两个界面共用;非法值被拒并写进日志,输入框回滚;启动时 `config_problems()` 体检,坏配置**拒绝启动** |
| 4 | README 写"直接打方向即可接管",但**代码里没有任何人类接管检测** | 新增 `takeover` 段:读 `truck.input.steering/throttle/brake`,超阈值自动断开。**默认关闭**,原因见下 |

**关于第 4 条,必须说清楚**:我核实过插件源码 `core.cpp:300`,`PluginStatus` 里那两个 bool 是
`was_overriding_steering / was_overriding_acceleration`,含义是 **ETS2LA 主程序在覆盖输入**,
**不是人在操作**。所以它只能用来报"两个程序打架",不能用来判断接管。

人的操作只能看遥测输入轴。但 **TruckTel 覆盖输入之后,`truck.input.*` 是否还反映人的操作,我无法在没有游戏的机器上确认**。
所以:

1. 上车先跑 `python calibrate.py --watch`,最后一栏会显示 `人输入 转向x 油门x 刹车x`;
2. **手动打方向、踩油门刹车**,看这三个值动不动;
3. 动 → 把 `config.json` 的 `takeover.enabled` 改成 `true`;
4. 恒为 0 或显示"无此键" → **保持关闭**,接管仍然只能靠 F8 / 界面按钮 / 急停。

在确认之前,**不要指望打方向能抢回控制**。

---

## MPPI 控制器(可选,默认不启用)

`mppi.py` 实现了 MPPI(Model Predictive Path Integral):每拍采样 K 条控制序列,
用车辆模型 rollout,按代价 softmax 加权平均,取第一个控制量下发。
相对纯跟踪,它天然处理**转向速率限制、加减速限制、停车线、前车间距**这些约束。

**切换**:`config.json` → `controller.mode` 改成 `"mppi"`。网页顶部的控制器徽章会显示 `MPPI xx ms`。
建议同时把 `loop.tick_hz` 提到 20。

### 两种车辆模型

| `mppi.model` | 需要的参数 | 状态 |
| --- | --- | --- |
| `kinematic`(默认) | 只要**轴距** `steering.wheelbase_m` | 可测量,推荐 |
| `dynamic` | 质量、横摆惯量、前后轴距、**前后轮侧偏刚度** | **ETS2 不公开这些参数,必须实车标定**。config 里的默认值只是量级合理的占位,没标定就用它可能比运动学更差 |

想用动力学模型,正确顺序是:先录一段真实数据(转向输入 + 横摆/侧向响应),辨识出 `cf/cr/iz`,再切 `dynamic`。

### 实测对比(`sim.py` 闭环仿真,20Hz,15m/s,24s)

| 工况 | 纯跟踪 RMS | MPPI RMS | 纯跟踪 maxΔ转向 | MPPI maxΔ转向 |
| --- | --- | --- | --- | --- |
| 直行(0.8m 初始偏置) | **0.289 m** | 0.369 m | 0.004 | 0.242 |
| R=80m 右弯 | **0.290 m** | 0.376 m | 0.007 | 0.240 |
| R=40m 右弯 | **0.315 m** | 0.373 m | 0.014 | 0.222 |

**结论要说实话:在平顺弯道上,纯跟踪目前仍然更准更稳,所以默认还是它。**
MPPI 的价值不在这里,而在约束吃紧的场景(停车线、前车、极限曲率、低速大转角、以后要做的倒车入库)。
它现在是一个**可用的、经过闭环验证的第二控制器**,不是"升级替换"。

MPPI 单拍耗时:48 样本 3ms / 192 样本 12ms / 256 样本 16ms(默认 192,20Hz 有充足余量)。

### 调 MPPI 时踩过的三个坑(已解决,记在这里免得你重踩)

1. **每步独立白噪声探不出多步动作**。表现为**弯道稳态外偏 2.7m**——转向平均值恰好等于理论需求,
   但车就是回不到线上,因为"先反打一秒再回正"这种相关动作几乎采样不到。
   改成 AR(1) 时间相关噪声(`noise_rho`,默认 0.9)后偏差从 2.8m 降到 0.4m。
2. **数值 softmax 的温度没法选**。代价差远小于温度 → 权重近似均匀 → nominal 随机游走;
   远大于温度 → 只取单一样本 → 剧烈抖动。用 `(均值−最小值)` 归一也不行:
   所有 rollout 都很糟时 spread 同样巨大,又退回均匀。
3. **饱和陷阱**(上一条的后果,靠回放才抓到):nominal 游走到 ±1 后所有 rollout 都是灾难,
   再也出不来,表现为**直路上打满方向**。最终改成**按排名给权重**——
   `w ∝ exp(-rank / (lambda·0.1·K))`,与代价量级完全无关,选择压力恒定,饱和后能恢复。
   `lambda` 现在的含义是"精英比例 ≈ lambda×10%"。

### 闭环仿真台 `sim.py`

```bat
10_sim.bat                                  :: 三种工况 × 两种控制器
py -3 sim.py --controller mppi --radius 40 --seconds 24
py -3 sim.py --samples 256 --noise 0.6 --rho 0.9 --smooth 0.5
py -3 sim.py --model dynamic                :: 实验用
```

plant 是带 0.15s 执行器滞后的运动学自行车,0.02s 积分;**每拍只喂"剩余路线"**,和插件行为一致。

> ⚠️ plant 与 MPPI 内部模型同族,所以仿真结果是**乐观上界**。真实轮胎、挂车铰接、坡度都不在里面。
> 用它排除明显错误的参数,**不要用它下"能上路"的结论**。

---

## 录制与回放(调参不用再开游戏)

改一个参数就要开游戏跑一趟,是最大的时间黑洞。录制回放就是为了解决它。

### 录

```bat
12_web_record.bat                 :: 网页上位机 + 记录
py -3 webui.py --record           :: 同上
py -3 autopilot.py --record       :: 控制台 + 记录
py -3 sim.py --record demo.jsonl  :: 没游戏也能先录一段仿真的试试
```

也可以把 `config.json` 的 `record.enabled` 改成 `true` 常开。
文件落在 `records\run-<日期时间>.jsonl`,界面顶部会亮红色 **● REC** 徽章。

每拍记录:车辆状态、路线几何、红绿灯、交通车(含挂车)、当时下的指令。
**路线去重**(几何没变就只写 `null`,回放时沿用上一条)——这是体积关键,
否则几百个点每拍全写会涨到几百 MB/小时。超过 `record.max_mb`(默认 64)自动滚动到 `.1.jsonl`、`.2.jsonl`,不覆盖旧数据。

### 放

```bat
11_replay.bat records\run-xxx.jsonl          :: 把文件拖到 bat 上也行
py -3 replay.py run.jsonl --list             :: 只看概况(时长/车速/限速来源分布)
py -3 replay.py run.jsonl --controller mppi  :: 换控制器,看它会怎么开
py -3 replay.py run.jsonl --set speed.a_lat_max_mps2=2.0 --set route.lookahead_min_m=8
py -3 replay.py run.jsonl --mode closedloop --controller both
py -3 replay.py run.jsonl --use-recorded-config   :: 用录制当时的参数而不是现在的
```

`--set` 走的是和控制面板同一套校验,非法值直接拒绝。

### 两种模式,含义完全不同,别混

| 模式 | 做什么 | 回答什么 | **不**回答什么 |
| --- | --- | --- | --- |
| `decisions`(默认) | 把**记录里的真实车辆状态**逐拍喂给控制器,和当时实际下的指令比 | "换了参数/控制器,决策会差多少" | 开得好不好——车不会因为你换控制器而改变轨迹,这是**开环** |
| `closedloop` | 取记录里的**真实路线几何**当参考路径,用 `sim.py` 的车辆模型跑闭环 | 跟踪精度对比 | 车辆响应是仿真模型,不是实车 |

回放还会**按位置跳变自动分段**,并在接缝处重置有状态的控制器(MPPI),
否则多段工况拼在一个文件里时,差异统计全是"瞬移"造成的噪声。

### 这套工具立刻抓到了一个真 bug

第一次拿记录回放 MPPI,发现它在**直路上偶尔打满方向**(转向 -1.0,而当时纯跟踪是 0.0)。
查下来是:数值 softmax 在"所有 rollout 都很糟"时权重退化成近似均匀,
nominal 控制序列随机游走到饱和,再也出不来。改成**按排名给权重**(与代价量级完全无关)后,
同一段记录的转向差异从 平均 0.70 / 最大 1.00 降到 **平均 0.065 / 最大 0.254**。
已加 30 秒长跑直路的回归用例(`selftest.py` H 段)。

**没有回放,这个 bug 只能靠在游戏里撞一次护栏才能发现。**

---

## 本车挂车与高速超车(2026-12-24 新增)

### 本车挂车(自动识别,无需开关)

以前只处理了**别人**车的挂车(跟车取后保险杠)。现在用 TruckTel 的
`trailer.<0-9>.connected` / `trailer.<0-9>.world.placement`,挂上拖车后控制层自动:

- **弯道降速**:`trailer.a_lat_scale`(默认 0.8)压横向加速度上限,过弯目标速度更低;
- **最高车速**:`trailer.cap_scale` 缩放 `speed.cap_mps`;
- **跟车加距**:最小/紧急间距 `+ trailer.follow_gap_add_m`(默认 6m),视距同步拉远;
- **折角告警**:牵引车与第一节挂车折角 > `trailer.max_hitch_deg`(默认 60°)时限速再 ×0.6,tag 标"折角 xx°!";
- **运动学挂车路径检查**(`trailer.path_check`,默认开):沿前方 `path_horizon_m`(60m)按单轴铰接模型
  (轴距 = `length_m - front_overhang_m - rear_overhang_m`,鞍座在车尾 `hitch_behind_m` 处)
  推演挂车轴与车尾轨迹,把车厢后两角与 `±lane_half_m` 比较;弯道里挂车切内圈越界时,
  把牵引车参考线向弯道外侧平滑让线(最多 `path_shift_max_m` 1.5m,增益 `path_gain`,
  变化率限幅 `path_max_slope`),并提前到挂车滞后之前;tag 显示"让线 x.xm(挂车越界 x.xm)";
- 网页状态区显示"挂车 / 折角",俯视图车后画挂车。

限制:挂车长度/质量 TruckTel 不给,所以不改循迹几何、不做挂车铰接动力学控制;倒车入库仍需人工。
`trailer.enabled=false` 可关闭全部挂车处理。

### 高速条件超车(默认关闭)

`config.json` 里把 `overtake.enabled` 设为 `true` 后用。状态机
`idle → change_left → passing → returning → idle`,只做保守的**左侧超车**:

- **何时触发(全部满足)**:本方向≥`min_lanes` 条车道、前方 `check_ahead_m` 内不减少
  (车道数见 `map_lanes_meta.json`);车速和可用限速≥`min_speed_mps`;本车道有慢前车
  (间距≤`trigger_gap_m` 且慢≥`trigger_speed_diff_mps`);左车道 `[-clear_behind_m, clear_ahead_m]`
  内无车、`fast_back_m` 内无快车逼近;前方无红灯/道闸/急弯、未接近终点。
- **变道**:`lane_change_path()` 把右车道路径按 S 曲线平滑平移到左车道中心
  (`lane_width_m` 默认 4.5m,过渡 `lane_change_len_m` 默认 60m),不改全局路线。
- **超越/回位**:左道加速(`speed_boost_mps`),跟车走廊随目标车道移动;右道后方
  `clear_behind_m` 与前向 `return_ahead_m` 内无车才回,否则留左道;`max_pass_s` 超时强制回;
  回完冷却 `cooldown_s`。
- **安全**:一旦开始变道就完成变道;`overtake_why` 记录未触发原因;适用于右行高速。

**车道数数据**:`map_lanes_meta.json` 当前是从 `map_lanes.json` 偏移反推生成的(偏保守);
重新跑 `make_map_lanes.py` 会从 roadLooks 写出精确车道数并覆盖它。

### 新增配置段

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `trailer.enabled` | true | 自动挂车处理总开关 |
| `trailer.a_lat_scale` / `cap_scale` | 0.8 / 1.0 | 带挂车横向 g 缩放 / 最高车速缩放 |
| `trailer.follow_gap_add_m` | 6.0 | 带挂车跟车最小间距加量 |
| `trailer.max_hitch_deg` | 60.0 | 折角告警阈值(°) |
| `trailer.path_check` | true | 运动学挂车路径检查(弯道越界→向外让线) |
| `trailer.length_m` / `front_overhang_m` / `rear_overhang_m` | 13.6 / 1.6 / 2.5 | 挂车总长与前后悬(轴距=总长-前后悬) |
| `trailer.hitch_behind_m` / `body_half_width_m` / `lane_half_m` | 3.2 / 1.25 / 2.25 | 鞍座距牵引车尾、车厢半宽、车道半宽 |
| `trailer.path_horizon_m` / `path_step_m` | 60 / 1.0 | 前推距离与采样步长 |
| `trailer.path_gain` / `path_shift_max_m` / `path_max_slope` | 0.8 / 1.5 / 0.03 | 让线增益 / 最大让线 / 让线变化率限幅 |
| `overtake.enabled` | **false** | 高速超车开关 |
| `overtake.lane_width_m` / `lane_change_len_m` | 4.5 / 60 | 车道宽 / 变道过渡长度 |
| `overtake.min_lanes` / `min_speed_mps` | 2 / 18 | 最少车道数 / 高速速度门槛(m/s,约 65km/h) |
| `overtake.trigger_gap_m` / `trigger_speed_diff_mps` | 35 / 2.0 | 触发距离 / 前车至少慢多少 |
| `overtake.clear_behind_m` / `clear_ahead_m` / `fast_back_m` | 25 / 45 / 60 | 目标车道净距窗口 / 后方快车探测 |
| `overtake.speed_boost_mps` / `max_pass_s` / `cooldown_s` | 2.5 / 30 / 8 | 加速量 / 最长超车时间 / 回位冷却 |

---

## 想改算法从哪下手

| 想改什么 | 改哪 |
| --- | --- |
| 转向控制律(换 MPC / LQR / 加预瞄) | `control.py` 的 `pure_pursuit()`,或 `mppi.py` |
| MPPI 代价函数 / 车辆模型 | `mppi.py` 的 `_rollout()`;权重在 `config.json` 的 `mppi` 段 |
| 不开游戏调参 | `sim.py`(闭环仿真台)`10_sim.bat`;有真实记录用 `replay.py` `11_replay.bat` |
| 记录哪些字段 / 体积 | `recorder.py` 的 `KEYS` 与 `frame()` |
| 速度规划 / 跟车策略 | `control.py` 的 `follow_speed_limit()`、`plan()` |
| 红绿灯逻辑(车道归属、读秒预判) | `control.py` 的 `light_speed_limit()` |
| 数据来源 / 加新共享内存 | `ets2io.py` |
| 循环频率、启停逻辑、快照字段 | `runtime.py` |
| 网页界面布局、加图表/控件 | `webui.py`(`PAGE` 内联 HTML/CSS/JS;`PARAM_META` 定义可调参数白名单) |
| 桌面界面布局 | `gui.py` |
| 参数 | `config.json`,或在网页界面里直接改 |

改完**先跑 `python selftest.py`**(283 项,覆盖坐标系约定、左右弯符号、曲率、红绿灯、跟车(**含挂车几何**)、融合、
异常刹停、参数校验、线程故障兜底、玩家接管、**MPPI 闭环仿真与饱和回归**、**录制回放往返**,
异常工况,以及运行时的只读/启停/归零/热重载行为),再跑 `python gui.py --smoke` 验证桌面界面能构建、
`python webui.py --demo --no-browser` 打开网页确认渲染正常。
新增逻辑请顺手在 `selftest.py` 里加一条用例。

---

## 资料

- `docs/数据来源与核实.md` — 每个结构体/字段/事件名的**出处与核实方法**,便于日后复核
- `docs/第三方素材许可.md` — 界面图标(Tabler Icons,MIT)的来源、改动与许可证全文
- `docs/ETS2LA-上手Runbook.md` — 如果你想改用 ETS2LA 整套(它有更强的地图/导航能力)
- `docs/ETS2-开源项目清单.md` — 整个欧卡2 开源生态、许可证速查、避坑名单
