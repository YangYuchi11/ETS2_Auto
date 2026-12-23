# ETS2LA 自动驾驶搭建 Runbook

> **本文件用途**:任何 AI 助手拿到这份文件,都能按阶段一步步带用户完成「欧卡2 接货挂接后,在公共道路上自动跟导航行驶」的搭建,并在搭建完成后交接二次开发。
> **目标游戏**:Euro Truck Simulator 2(Steam 正版),版本 **1.62**
> **底座**:ETS2LA `v2026.12.5322`(2026-12-09)
> **本文生成日期**:2026-12-23
> **事实来源**:ETS2LA 主仓库源码 + 官方 FAQ / release notes + 简体中文语言包,逐项核实(见 [附录 A](#附录-a事实来源与复核方法))。**未在真实游戏上端到端实跑过**,见 [附录 B](#附录-b未验证与易过期项)。
> **配套文件**:[ETS2-开源项目清单.md](ETS2-开源项目清单.md)(整个欧卡2 开源生态与许可证速查)

---

## 目录

- [§0 给 AI 的执行协议(必读,先读这节)](#0-给-ai-的执行协议必读先读这节)
- [§1 事实卡:不可违背的约束](#1-事实卡不可违背的约束)
- [§2 阶段 A:环境体检](#2-阶段-a环境体检)
- [§3 阶段 B:下载与安装](#3-阶段-b下载与安装)
- [§4 阶段 C:首次启动 12 步引导](#4-阶段-c首次启动-12-步引导)
- [§5 阶段 D:游戏内设置](#5-阶段-d游戏内设置)
- [§6 阶段 E:等地图数据解析完成](#6-阶段-e等地图数据解析完成)
- [§7 阶段 F:ETS2LA 设置](#7-阶段-fets2la-设置)
- [§8 阶段 G:首航测试](#8-阶段-g首航测试)
- [§9 故障决策树](#9-故障决策树)
- [§10 阶段 H:二次开发交接](#10-阶段-h二次开发交接)
- [§11 验收清单](#11-验收清单)
- [附录 A:事实来源与复核方法](#附录-a事实来源与复核方法)
- [附录 B:未验证与易过期项](#附录-b未验证与易过期项)
- [附录 C:中英 UI 对照](#附录-c中英-ui-对照)
- [附录 D:进度与交接记录模板](#附录-d进度与交接记录模板)

---

## §0 给 AI 的执行协议(必读,先读这节)

### 你的角色

你是**引导员**,不是替代操作者。安装器点击、游戏内设置、实际驾驶都由用户在 Windows 上完成;你负责给指令、判断验证点、排错、以及后续写插件代码。

### 硬性规则

1. **一次只给一个阶段的一个步骤**,等用户回报「看到了什么」再给下一步。不要一次性把全文倒给用户。
2. **每个阶段都有 ✅ 验证点。验证点没过,不要进入下一阶段。**
3. **不要凭记忆编造** ETS2LA 的按钮名、插件名、设置项。本文没写的,先让用户描述界面,或按 [附录 A](#附录-a事实来源与复核方法) 去查源码。
4. **用户界面与本文不符时,以实际界面为准**,并明确告诉用户「文档这里过期了」,同时把差异记进 [附录 D](#附录-d进度与交接记录模板)。本文基于 2026-12 的源码,ETS2LA 更新很快。
5. **区分「已核实」与「未验证」**:本文标 ⚠️ 的内容是推断或未实测,转述给用户时必须带上不确定性。
6. 用户在中国大陆,**GitHub 直连不稳定**,一律优先给中国镜像链接。

### 禁止事项

| 禁止 | 原因 |
| --- | --- |
| 建议用户付费购买 ETS2LA 或找"代装" | 它是免费开源项目,官方声明发现倒卖/安装收费会封 IP |
| 建议在禁止自动驾驶的 VTC / 排行榜使用 | 多数车队与排行榜视为作弊(Trucky 是少数允许的) |
| 替用户直接改游戏安装目录里的文件 | SDK 安装必须走 ETS2LA 界面,手改容易版本错配 |
| 向 ETS2LA 主仓库提交 AI 生成代码的 PR | 官方明文禁止(第三方插件不受此限) |
| 承诺「全自动送到目的地」 | 公司院内、渡口、路口内不启动,两头必须人工,见 §1 |
| 让用户在 TruckersMP 里做注入类改动 | 有反作弊,会封号 |

### 分工

| 你可以代做 | 必须用户做 |
| --- | --- |
| 跑 §2 的探测脚本、定位游戏路径、查内存/mod | 运行安装器、点 onboarding |
| 核对下载链接与版本对应关系 | 改游戏内转向设置 |
| 解释每一步在做什么、判断验证点 | 实际驾驶与接管 |
| 写插件代码、编译、排编译错 | 在游戏里复现问题并描述现象 |

### 开场先问用户的三件事

1. 游戏版本号是多少?(主菜单可见;不确定就先做 §2)
2. 游戏装在哪台电脑上?(**可能不是当前这台开发机**)
3. 之前有没有装过 ETS2LA 或其他遥测插件(如 SimHub / SPAD.neXt / Trucky)?

---

## §1 事实卡:不可违背的约束

AI 在引导全程都必须遵守这些事实,它们决定了用户能期待什么。

| # | 事实 | 影响 |
| --- | --- | --- |
| 1 | **ETS2LA 是游戏版本绑定的**。1.62 需 ETS2LA ≥ `2026.11.5257` | 版本不对一定不工作,先验版本 |
| 2 | 驾驶模式共三种:`Full Self-Driving`(默认)、`Lane Assist Only`、`Adaptive Cruise Control Only` | 用户要的是第一种 |
| 3 | **公司院内 / 渡口 / 路口内无法启动自动驾驶**,只在公共道路上启动 | 出库、进院、倒车入库、渡河都要人工 |
| 4 | `EnableAssists` 默认 **false**,`DesiredSpeed` 默认 **0** | **装完不按键一定不动,这不是故障** |
| 5 | 核心转向/速度插件(`Lane Assist`、`Adaptive Cruise Control`)**闭源但免费** | 能用作底座,**不能 fork 它们的实现** |
| 6 | 框架、地图解析、遥测、输入后端、事件总线**开源 GPL-3.0**;官方 `example-plugin` 模板 **MIT** | 自写插件可闭源商用 |
| 7 | 地图数据必须先解析完成才可能开车 | 首启动要等,见 §6 |
| 8 | `Data Fidelity = Extreme` 需 **≥20GB RAM**,不足只能到 `High` | 先查内存,见 §2 |
| 9 | ETS2LA 会加载 `文档/Euro Truck Simulator 2/mod` 下**全部** mod,含游戏里未启用的 | 先清理 mod 目录 |
| 10 | 只能解析**最新版本**的地图数据;旧版地图 mod 区域可能异常 | 地图 mod 是常见故障源 |
| 11 | 官方 SCS Telemetry SDK 的 Navigation **只有 Distance / Time / SpeedLimit,没有路线几何** | 「跟导航到终点」必须靠 ETS2LA 的 route 共享内存 |
| 12 | 联机:SCS 官方 Convoy 原生支持、TruckersMP 允许;多数 VTC/排行榜禁止 | 跑车队运单前先确认规则 |

---

## §2 阶段 A:环境体检

**目的**:在装任何东西之前,确认版本、路径、内存、mod、旧插件冲突。
**执行者**:AI 跑脚本(若游戏在这台机器上),否则由用户在游戏机上跑或手工回答。

### A1. 定位游戏与 Steam(实测过的脚本)

> 下面这段在 Windows 11 + PowerShell 5.1 上实测运行过(2026-12-23,本机 Steam 在 `D:\steam`)。
> **不要写死路径**——Steam 库可能在任意盘。

```powershell
# 1) 从注册表找 Steam
$steam = (Get-ItemProperty 'HKCU:\Software\Valve\Steam' -ErrorAction SilentlyContinue).SteamPath
if (-not $steam) { $steam = (Get-ItemProperty 'HKLM:\SOFTWARE\WOW6432Node\Valve\Steam' -ErrorAction SilentlyContinue).InstallPath }
if (-not $steam) { "未找到 Steam,请让用户提供游戏安装路径"; return }
$steam = $steam -replace '/','\'
"STEAM: $steam"

# 2) 列出所有 Steam 库
$libs = @($steam)
$vdf = Join-Path $steam 'steamapps\libraryfolders.vdf'
if (Test-Path $vdf) {
  $libs = (Select-String -Path $vdf -Pattern '"path"\s+"(.+)"') |
          ForEach-Object { $_.Matches[0].Groups[1].Value -replace '\\\\','\' }
}
"LIBS: $($libs -join ' | ')"

# 3) 找 ETS2(AppID 227300)
$found = $false
foreach ($lib in $libs) {
  $acf = Join-Path $lib 'steamapps\appmanifest_227300.acf'
  if (Test-Path $acf) {
    $found = $true
    $dir  = (Select-String -Path $acf -Pattern '"installdir"\s+"(.+)"').Matches[0].Groups[1].Value
    $game = Join-Path $lib "steamapps\common\$dir"
    "GAME: $game"
    $plug = Join-Path $game 'bin\win_x64\plugins'
    "PLUGINS DIR: $plug (exists=$(Test-Path $plug))"
    if (Test-Path $plug) { Get-ChildItem $plug -Filter *.dll | Select-Object Name,Length,LastWriteTime | Format-Table -AutoSize | Out-String }
  }
}
if (-not $found) { "未找到 ETS2(AppID 227300)。游戏可能装在另一台电脑上。" }
```

**✅ 验证点**:拿到 `GAME:` 路径。
**❌ 找不到**:说明游戏不在这台机器上(本项目开发机就是这种情况)。问清用户游戏机是哪台,后续 §3–§8 都在那台机上做。

### A2. 内存与游戏进程

```powershell
"RAM_GB: " + [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB,1)
$docs = [Environment]::GetFolderPath('MyDocuments')
"DOCS: $docs"
$ets2docs = Join-Path $docs 'Euro Truck Simulator 2'
"ETS2_DOCS_EXISTS: $(Test-Path $ets2docs)"
if (Test-Path (Join-Path $ets2docs 'mod')) {
  "MODS:"; Get-ChildItem (Join-Path $ets2docs 'mod') | Select-Object Name,Length | Format-Table -AutoSize | Out-String
}
$p = Get-Process eurotrucks2 -ErrorAction SilentlyContinue
if ($p) { "GAME_RUNNING: yes" } else { "GAME_RUNNING: no" }
```

> 用 `GetFolderPath('MyDocuments')` 而不是拼 `Documents`,因为 OneDrive 会重定向文档目录。
> 本段同样在本机实测运行过(2026-12-23,输出 `RAM_GB: 31.5` / `GAME_RUNNING: no`)。
> ⚠️ 进程名 `eurotrucks2` 未在有游戏的机器上验证过(本机没装游戏),若查不到请让用户看任务管理器确认。

**✅ 验证点**:

- RAM 数字已知 → 决定 §7 的 `Data Fidelity`
- mod 清单已知 → 让用户**只保留正在用的 mod**,其余移出该目录
- 游戏**已退出**(装 SDK 必须关游戏)

### A3. 确认游戏版本 = 1.62

优先级顺序:

1. 游戏主菜单上显示的版本号(最可靠)
2. Steam 库 → 右键 ETS2 → 属性 → 更新,确认没有停在旧 beta 分支
3. 装好 ETS2LA 后,地图解析通知会直接报版本:`解析位于 '...' 的安装实例（版本 1.62）`

**✅ 验证点**:确认是 1.62。
**❌ 不是 1.62**:去 ETS2LA 最新 release notes 的版本对应表查该游戏版本要求的 ETS2LA 版本(表在 release 正文里),**不要硬装最新版**。

### A4. 旧遥测插件冲突排查

问用户是否装过:`SimHub`、`SPAD.neXt`、`Trucky`、`TruckersMP` 相关工具。

- **`SPAD.neXt` 已知会导致 ETS2LA 卡在「游戏已暂停」**——它用同一块共享内存名却塞了不同版本的遥测插件。
- 若 A1 显示 `bin\win_x64\plugins` 里已有其他 DLL,先让用户备份该目录,再决定是否临时移走。

**✅ 验证点**:用户明确回答了装过哪些;若有 SPAD.neXt,提前告知需临时关闭。

---

## §3 阶段 B:下载与安装

**执行者**:用户下载并运行安装器;AI 给链接与文件选择建议。

### B1. 下载(中国镜像优先)

```text
https://cnb.cool/ETS2LA-CN/Euro-Truck-Simulator-2-Lane-Assist/-/releases/latest
```

这是 ETS2LA 官方在 release notes 里用中文声明的中国镜像,**从这里下载的文件更新也优先走中国仓库**。备用(需良好国际网络):`https://ets2la.com/#/download` 或 GitHub Releases。

| 文件 | 大小 | 建议 |
| --- | --- | --- |
| **`ETS2LA-win-release.msi`** | ~133 MB | **推荐**,官方下载量最高 |
| `ETS2LA-win-release-Portable.zip` | ~151 MB | 免安装,解压即用 |
| `ETS2LA-win-release-Setup.exe` | ~155 MB | 另一种安装器 |
| `ETS2LA-linux-release.AppImage` | ~152 MB | Linux(需 GLIBC 2.43),本项目用不到 |

**再次强调:免费开源,任何收费代装/售卖都是违规,官方会封 IP。**

### B2. 安装

运行 msi,按提示完成。⚠️ 安装器具体页面本文未逐屏核实,让用户描述界面即可。

**✅ 验证点**:能启动 ETS2LA 主程序,并进入首次引导界面。
**❌ 启动失败**:让用户描述报错;检查是否被安全软件拦截、是否需要重启。

---

## §4 阶段 C:首次启动 12 步引导

**执行者**:用户点击;AI 逐步说明每步在干什么。
**来源**:主仓库 `ETS2LA.UI/Pages/Onboarding/Onboarding.razor` 的 switch 分支,顺序已核实。

| 步(内部索引) | 界面 | 用户要做什么 | ✅ 验证点 |
| --- | --- | --- | --- |
| 0 | 欢迎 Welcome | 下一步 | — |
| 1 | 隐私政策 PrivacyPolicy | 阅读并同意 | — |
| 2 | 第二网站提示 SecondWebsiteNotice | 阅读 | — |
| 3 | **确认游戏已关闭** EnsureGameClosed | **确认游戏真的退出了** | 任务管理器无 `eurotrucks2` |
| 4 | **SDK 安装** SDKStep | **至少给一个游戏装上 SDK**;界面显示「等待…」直到装好 | 出现「继续」按钮(装好才会出现) |
| 5 | SDK 提醒 SDKReminder | 阅读 | — |
| 6 | 悬浮窗 Overlay | 按需配置(可先默认) | — |
| 7 | 控制键位 Controls | 可在此改键;界面会显示当前 Assists 状态/模式/目标速度 | 看到键位列表 |
| 8 | **推荐插件** PluginStep | 点 **「安装插件」**,完成后点 **「重启并继续」** | 出现「Success!」提示 |
| 9 | 免责声明 1 | 阅读确认 | — |
| 10 | 免责声明 2 | 阅读确认 | — |
| 11 | 完成 Finish | 结束引导 | 进入主界面 |

### 第 8 步那一个按钮实际装了什么(源码写死的 ID)

```text
tumppi066.laneassist              ← 转向(闭源,免费)
tumppi066.adaptivecruisecontrol   ← 速度(闭源,免费)
tumppi066.visualizationsockets    ← 可视化(开源)
```

**这三个就是「路上能自动开」的全部所需**,不需要再找别的插件。

**❌ 第 4 步 SDK 装不上**:确认游戏已完全退出;确认 A1 找到的游戏路径正确;必要时手动确认 `bin\win_x64\plugins` 目录可写。
**❌ 第 8 步插件下载失败**:插件是**联网从服务器下载**的。镜像版会优先走国内源;仍失败则让用户切换网络重试,或稍后在「插件管理器 / Catalogue」里重试。

---

## §5 阶段 D:游戏内设置

**执行者**:用户在游戏中改;AI 说明为什么必须改。

| 设置项(中文界面) | 必须值 |
| --- | --- |
| **转向灵敏度**(Steering Sensitivity) | **`1.0`** |
| **转向非线性**(Steering Non-Linearity) | **`0.0`** |

官方 FAQ 明确:方向盘输出对不上是**游戏侧设置问题,ETS2LA 修不了**。改物理的 mod 会让这两个值需要微调。

**✅ 验证点**:用户确认两个值已改。
**说明**:键鼠或方向盘都能用,但方向盘的非线性/灵敏度不对会直接导致转向幅度错乱。

---

## §6 阶段 E:等地图数据解析完成

**执行者**:程序自动进行;AI 负责让用户别急着试车。

首次会解析游戏地图。通知栏会依次出现(简体中文语言包原文):

```text
解析位于 '...' 的安装实例（版本 1.62）
正在解析区块 x/y...
地图数据解析完成
```

其他可能出现的:

| 通知 | 含义 / 处理 |
| --- | --- |
| `游戏安装位置"..."已完成解析。` | 之前解析过,正常 |
| `游戏安装位置"..."中找不到地图数据。此安装位置是否有效？` | 路径不对或安装损坏,回 §2 A1 |
| `从 ... 加载地图数据时出错` / `加载地图数据时发生错误` | 让用户提供完整报错;常见于地图 mod 版本不匹配 |
| `检测到已切换至 ...，正在等待游戏数据解析完成。` | 切换游戏/存档后重新解析,等着 |
| `解析仍会继续，但此文件中的信息将无法供 ETS2LA 使用。` | 某个文件解析失败,该区域可能异常 |

**✅ 验证点**:看到 **`地图数据解析完成`**。
**❌ 迟迟不完成或报错**:先按 §7 把 `Data Fidelity` 降一档、排除地图 mod,再重试。

---

## §7 阶段 F:ETS2LA 设置

**执行者**:用户在 ETS2LA 界面改;AI 给建议值。
**来源**:`ETS2LA.UI/Pages/Settings/Assists.razor`、`Data.razor`,选项名已核实。

### F1. 设置 → 辅助(Assists)

| 项 | 选项 | 首航建议 |
| --- | --- | --- |
| **Enabled Traffic Rules** | Traffic Lights / Gates / Speed Limits | **三个全勾上**(红绿灯、道闸、限速) |
| Steering Sensitivity | Slow / Normal / Fast | `Normal` |
| Acceleration Response | Slow / Normal / Fast | `Normal` |
| Following Distance | Near / Normal / (更远) | `Normal` |
| Collision Avoidance | Early / Medium / Late | `Medium` |
| **Maximum Speed** | 数值,0 = 不限 | **设一个上限**,别让它撒开跑 |
| Speedlimit Offset | 绝对值 / 百分比两种 | 先 `0` |
| Speed Limit Warning | Chime / Visual | 随意 |
| **Pause When Unstable** | 开关 | **建议开**,不稳时自动暂停 |
| Speed Control Step Size | 滑块 | 默认 |

### F2. 设置 → 数据(Data)

| 项 | 选项 | 建议 |
| --- | --- | --- |
| **Data Fidelity** | Medium / High / Extreme | **RAM ≥20GB 才可选 Extreme**,否则最高 `High`(程序会警告) |
| Curve Quality | Game / High | `Game` 够用 |
| Force Base Map Name | 开关 | **仅在地图 mod 冲突时开** |
| Force Map Load | 开关 | 默认 |
| Excluded Mods | 多选 | 把不用的 mod 排除 |

> 改 `Data Fidelity` / `Curve Quality` **需要重启 ETS2LA**,程序会弹窗询问。

**✅ 验证点**:交通规则三项已开、最高速度已设、Data Fidelity 与内存匹配。

---

## §8 阶段 G:首航测试

**执行者**:用户驾驶;AI 引导并判断现象。

### G1. 先做「最小可行测试」,不要一上来就跑长途

AI 应主动建议这个降风险顺序:

1. **白天、晴天**
2. **短途运单**,起终点都在同一城市附近或高速直连
3. **尽量高速公路**(路口少、无红绿灯、无对向车流)
4. **暂时禁用地图类 mod**(ProMods / RusMap 等组合最容易出问题)
5. 单机模式,**不要**在 VTC 排行榜运单里首测

### G2. 操作序列

| 步 | 操作 | 说明 |
| --- | --- | --- |
| 1 | 确认驾驶模式 = **Full Self-Driving** | 默认就是;另有 Lane Assist Only / ACC Only |
| 2 | 接任务、挂好货物 | 用户手动 |
| 3 | **手动开出公司院,上公共道路** | 院内不启动,这是设计如此 |
| 4 | 确认游戏内 GPS **有导航路线** | 没路线它不知道往哪开 |
| 5 | 按 **`↑` RES** | 启用辅助 + 给目标速度(`EnableAssists` 默认 false、`DesiredSpeed` 默认 0) |
| 6 | 观察干线行驶 | 手放在方向盘/键盘上,随时准备接管 |
| 7 | **快到目的地时按 `←` MODE 取消,手动接管** | 进院、倒车入库、交货都人工 |

默认键位:

| 键 | 作用 |
| --- | --- |
| `↑` | RES / 加速 |
| `↓` | SET / 减速 |
| `←` | MODE / **取消辅助** |
| `→` | Next / 确认 |

**✅ 阶段完成判定**:在公共道路上,按 `↑` 后车辆能自己保持车道、跟随导航路线转弯、按限速与前车调整速度,并能在需要时被 `←` 或人工操作接管。

**❌ 不动或异常**:走 [§9 故障决策树](#9-故障决策树)。

### G3. 让用户记录「掉链子清单」

这是二次开发的需求来源。让用户记下:在什么路况/什么位置失效、失效时的表现、是否需要人工接管。**没有这份实测清单就开始写代码,大概率修错地方。**

---

## §9 故障决策树

按顺序排查,不要跳步。

```text
症状:完全不动
├─ 1. 两个核心插件是否都已启用?(插件管理器里看 laneassist / adaptivecruisecontrol)
├─ 2. 是否按过 ↑ RES?(EnableAssists 默认 false、DesiredSpeed 默认 0,不按键必不动)
├─ 3. 车是否在公共道路上?(公司院内 / 渡口 / 路口内不启动 = 设计如此,不是 bug)
├─ 4. 地图数据解析完成了吗?(等「地图数据解析完成」通知)
├─ 5. 游戏内 GPS 有路线吗?
└─ 6. SDK 是否兼容?→ 完全关闭游戏 → 在 ETS2LA 设置里重装 SDK → 重启游戏和 ETS2LA

症状:卡在「游戏已暂停」(Game is paused.)
└─ 已知冲突:SPAD.neXt(占用同一共享内存名但塞了不同版本遥测插件)→ 关闭它
   其他插件也可能冲突,逐个禁用定位

症状:方向盘角度与 ETS2LA 输出不一致
└─ 游戏内 转向灵敏度=1.0、转向非线性=0.0;改物理的 mod 需微调。官方无法修复

症状:Overlay 全黑 / 闪烁
├─ NVIDIA:NVIDIA App 里 OpenGL GDI Compatibility = Prefer Compatible
│          + 关闭 Windows 显示设置「自动管理应用颜色」
├─ AMD:关闭 HDR + 关闭「自动管理应用颜色」
├─仍不行:重装显卡驱动
└─ 最后手段:显示设置里完全关闭 Overlay

症状:某些区域行为异常 / 地图相关报错
├─ 地图 mod 未跟上游戏版本(ETS2LA 只能解析最新地图格式)
├─ 设置→数据→开启 Force Base Map Name
├─ 设置→数据→Excluded Mods 排除可疑 mod
└─ ProMods + RusMap 这类组合可能用了不支持的道路类型,官方只保证原版兼容

症状:内存不足 / 解析极慢
└─ 设置→数据→Data Fidelity 降一档(<20GB RAM 最高只能 High),重启 ETS2LA

症状:插件下载失败
└─ 插件需联网下载;用中国镜像版本,或换网络重试,或在 Catalogue 里重装
```

**⚠️ 本文未覆盖的现象**:让用户提供完整报错文本 + 发生位置,按 [附录 A](#附录-a事实来源与复核方法) 查源码或语言包,不要编造解释。官方支持渠道:ETS2LA Discord `#support`、GitHub Issues、`contact@ets2la.com`。

---

## §10 阶段 H:二次开发交接

搭建跑通后才进入这里。

### H1. 能力边界(决定该开发什么)

| 环节 | 现状 | 二开价值 |
| --- | --- | --- |
| 接任务、挂接 | 人工 | 低(用户已接受) |
| 公司院内出库 | **ETS2LA 不做** | **高** |
| 干线行驶 | ETS2LA 已实现(闭源) | 低,别重造 |
| 收费站 | 社区插件 `Toll Booth Assistant` | 中,可直接用 |
| 渡口 / 火车 | 人工 | 中 |
| 超车 / 转向灯 / 手动挡换挡 | 社区插件 | 低,已有 |
| **终点进院 + 倒车入库交货** | **ETS2LA 不做** | **最高** |

**建议的第一个插件任务(按难度递增)**:

1. **运货任务状态机**:订阅任务/导航事件,做终点前预警减速、渡口与收费站接管提示、超时与罚款监控。纯逻辑,不碰控制,风险最低。
2. **终点接近提醒 + 自动降速**:用 `NavigationData` 的 `distanceToEnd` 做分级提示。
3. **院内路径与倒车入库**:最难,需要地图 prefab 数据 + 自己的路径跟踪。可参考 `yyysheng/ETS2mods`(倒车轨迹辅助,已适配 1.60,**无 license,只能借鉴思路**)。

### H2. 开发环境与模板

前置:**.NET 10 SDK** + **Bun**(前端) + VSCode + **C# Dev Kit** 扩展。

```bash
git clone --recurse-submodules https://github.com/ETS2LA/example-plugin.git
cd example-plugin
git submodule update --init --recursive   # 若克隆时没带 --recurse-submodules
```

- 模板自带 VSCode tasks;`ETS2LA.bat` / `.sh` 会编译 ETS2LA + 你的插件,并把 DLL 拷到正确位置后启动。
- 手动安装插件:把 `.dll` 放进 `Plugins/`;依赖库放进 `Libraries/`(**库名里要带 `Lib` 或 `Library`**)。
- **热重载**:先在插件管理器里**卸载**插件,再重新编译。
- 目录结构:

```text
current
├─ ETS2LA.exe
├─ Plugins
│   └─ MyPlugin.dll
└─ Libraries
    └─ MyPluginDependency.dll
```

- 若要从零编译主仓库:`dotnet restore` + `dotnet tool restore`,然后 VSCode 按 F5。

### H3. 插件 API(已核实的骨架)

```csharp
using ETS2LA.Shared;
using ETS2LA.Logging;

namespace MyPlugin;

public class MyPlugin : Plugin
{
    public override PluginInformation Info => new PluginInformation
    {
        Id = "yourname.jobpilot",
        Version = "1.0.0",
        Name = "JobPilot",
        Description = "运货任务状态机",
        AuthorName = "YourName",
        Dependencies = new List<string>()   // 依赖的 library 插件 id
    };

    // 默认 TickRate 之外可覆盖:public override float TickRate => 10f;
    // 官方建议:转向相关 ≤20 TPS,速度相关 ≤10 TPS,纯事件驱动可降到 1 或 0.1 TPS

    public override void Init()
    {
        base.Init();
        // 只跑一次。注册控制事件,例如:
        // ControlHandler.Current.On(ControlHandler.Defaults.Next.Id, OnNextPressed);
    }

    public override void OnEnable()
    {
        base.OnEnable();
        // 在这里订阅事件(不要在 Init 里订阅,太早)
        // Events.Current.Subscribe<NavigationData>("ETS2LA.Game.SDK.Navigation.Data", OnNav);
    }

    public override void Tick() { }

    public override void OnDisable()
    {
        base.OnDisable();
        // Events.Current.Unsubscribe<NavigationData>("ETS2LA.Game.SDK.Navigation.Data", OnNav);
    }

    public override void Shutdown() { base.Shutdown(); }
}
```

工程文件要点(来自官方模板 `.csproj`):`Microsoft.NET.Sdk.Razor`、`net10.0`、`ImplicitUsings`/`Nullable` enable,对 ETS2LA 各子项目用 `ProjectReference` 且 **`<Private>false</Private>`**。UI 用 `.razor` 文件。

> **插件之间不能直接互相引用类**,共享类型必须做成 **library 插件**放 `Libraries/`。

### H4. 可订阅的数据(已核实的事件名与字段)

| 能力 | 事件名 | 载荷要点 |
| --- | --- | --- |
| **完整导航路线** | `ETS2LA.Game.SDK.Navigation.Data` | `NavigationData.entries[]`,最多 **6000** 项;每项 `nodeUid`(ulong)、`distanceToEnd`(float)、`timeToEnd`(float)。另有 `Contains(nodeUid)` / `IndexFor(nodeUid)`。来自共享内存 `Local\ETS2LARoute`(Linux `/dev/shm/ETS2LARoute`),1 秒更新一次 |
| **红绿灯 + 道闸** | `ETS2LA.Game.SDK.Semaphore.Data` | `Semaphore`:`position`(Vector3)、`rotation`(Quaternion)、`type`(`TRAFFICLIGHT=1` / `GATE=2`)、`state`、`time_remaining`、`id`。枚举 `TrafficLightState`(OFF/ORANGETORED/RED/ORANGETOGREEN=4/GREEN=8/SLEEP=32)、`GateStates`(CLOSING/CLOSED/OPENING/OPEN) |
| 限速变化 | `TelemetryEvents.SpeedLimitChanged` | 新的限速值(float) |
| 周边车流 / 停放车辆 / 相机 | `ETS2LA.Game/SDK/Traffic.cs`、`ParkedVehicles.cs`、`Camera.cs` | 做避障与院内路径时用 |
| 遥测与任务状态 | `GameTelemetryData` | 官方 SDK 侧有 OnJob / JobDelivered / JobCancelled / Fined / Tollgate / Ferry / Train、货物损伤、挂车挂接状态 |
| 地图数据 | `ETS2LA.Game.Data` + TruckLib | HashFS 解包、`.ppd` prefab、`.sii` |
| 输入注入 | `ETS2LA.Controls` | Windows: SharpDX;Linux: SDL3 |

> **关键**:官方 SCS Telemetry SDK 的 Navigation 只有三个标量,**没有路线几何**。要「跟导航到终点」,必须用上面这个 `Navigation.Data`,或自己解析地图做规划。

### H5. 许可与上游规则

- 你的插件走官方 **MIT** 模板 → **可闭源商用**,不被主仓库 GPL-3.0 传染。
- 核心 `Lane Assist` / `ACC` **闭源**,只能调用不能 fork。开源的官方插件只有:`EndToEnd`、`InternalVisualization`、`VirtualDashcam`、`VisualizationSockets`。
- **ETS2LA 主仓库禁止 AI 生成代码的 PR**(Ask 模式提问可以,AI 写的代码基本全禁)。**第三方插件不受此限**。
- 发布插件:目前**没有**公共插件仓库,让用户手动把 DLL 拷进 `Plugins/`。想被收录可提 PR 到 `ETS2LA/plugins` 的 `catalogue.yaml`。

### H6. 可直接参考的社区插件(catalogue.yaml 实录)

| 插件 | 仓库 |
| --- | --- |
| Takeover on Braking | `Tumppi066/ETS2LA-Takeover-Plugin` |
| Automatic Blinkers | `Playzzero97/AutoBlinker` |
| Automatic Shifting (Manual Gearbox) | `Playzzero97/Automatic-Shifting--Manual-Transmission-` |
| Sway Detection | `Playzzero97/Sway-Detection` |
| **Automatic Overtake** | `reqt1m3out/Automatic-Overtake` |
| **Toll Booth Assistant** | `reqt1m3out/Toll-Booth-Assistant` |
| [Experimental] High-Speed Map Mode | `Playzzero97/High-Speed-Map-Mode` |

---

## §11 验收清单

让用户逐项确认,全绿才算搭建完成。

- [ ] 游戏版本 = 1.62,ETS2LA ≥ 2026.11.5257
- [ ] 游戏路径已定位,SDK 已通过 ETS2LA 界面安装成功
- [ ] 12 步引导走完,第 8 步三个推荐插件安装成功
- [ ] 游戏内 转向灵敏度 = 1.0、转向非线性 = 0.0
- [ ] 看到过「地图数据解析完成」通知
- [ ] 辅助设置:交通规则三项已开、Maximum Speed 已设
- [ ] Data Fidelity 与本机内存匹配(≥20GB 才 Extreme)
- [ ] mod 目录已清理,只留在用的 mod
- [ ] 模式 = Full Self-Driving
- [ ] 在公共道路上按 `↑` 后车辆能自动跟导航行驶
- [ ] `←` 或人工操作能可靠接管
- [ ] 已记录「掉链子清单」,作为二开需求输入
- [ ] 已明确:院内出库 / 渡口 / 终点倒车入库仍需人工

---

## 附录 A:事实来源与复核方法

**AI 若发现本文与实际不符,用这些路径自行复核**(GitHub 直连不稳时改用 API 或镜像)。

### 源码(仓库 `ETS2LA/ETS2LA`,分支 `main`)

| 事实 | 文件 |
| --- | --- |
| 12 步引导顺序 | `ETS2LA.UI/Pages/Onboarding/Onboarding.razor` |
| 推荐插件三个 ID | `ETS2LA.UI/Pages/Onboarding/Steps/PluginStep.razor` |
| SDK 安装步骤 | `ETS2LA.UI/Pages/Onboarding/Steps/SDKStep.razor` |
| 键位与状态显示 | `ETS2LA.UI/Pages/Onboarding/Steps/ControlsStep.razor` |
| 三种驾驶模式 / EnableAssists / DesiredSpeed 默认值 | `ETS2LA.State/Program.cs` |
| 辅助页全部选项 | `ETS2LA.UI/Pages/Settings/Assists.razor` |
| 数据页选项与内存门槛 | `ETS2LA.UI/Pages/Settings/Data.razor` |
| 导航路线 API | `ETS2LA.Game/SDK/Navigation.cs` |
| 红绿灯/道闸 API | `ETS2LA.Game/SDK/Semaphores.cs` |
| 遥测事件 | `ETS2LA.Game/Telemetry/Events.cs` |
| 简体中文 UI 文案 | `ETS2LA.Translations/Localization/zh_Hans.po` |

拉取方式(raw 通常比网页稳):

```text
https://raw.githubusercontent.com/ETS2LA/ETS2LA/main/<上表路径>
```

raw 失败时用 API(返回 base64,解码即可):

```text
https://api.github.com/repos/ETS2LA/ETS2LA/contents/<路径>
https://api.github.com/repos/ETS2LA/ETS2LA/releases/latest      # 版本对应表 + 中国镜像地址 + 下载文件名
https://api.github.com/repos/ETS2LA/plugins/contents/catalogue.yaml
https://api.github.com/repos/ETS2LA/example-plugin/git/trees/main?recursive=1
```

> 未认证 GitHub API 限额:Core 60 次/小时、Search 10 次/分钟,**按 IP 计**。带 token 可提到 5000 次/小时。

### 官方文档与页面

| 内容 | 位置 |
| --- | --- |
| 上手三步 + 默认键位 | `ETS2LA/website` 仓库 `help/01-index.md` |
| **能力边界 / 排错 / 联机规则 / mod 注意** | `ETS2LA/website` 仓库 `help/02-faq.md` |
| 插件开发概念 | `ETS2LA/documentation` 仓库 `docs/01-Introduction.md`、`docs/02-Core Concepts/01-PluginLoading.md`、`03-Development.md` |
| 官网 / 文档站 / Discord | `ets2la.com` · `docs.ets2la.com` · `ets2la.com/discord` |
| **中国镜像** | `cnb.cool/ETS2LA-CN/Euro-Truck-Simulator-2-Lane-Assist` |

### 本文引用的关键原文(便于 AI 核对)

- FAQ:「ETS2LA cannot start driving inside company areas, ferries or intersections. We will only begin driving once you are on a road.」
- FAQ:转向灵敏度须 1.0、非线性须 0.0,且「this issue is **not something we can fix**」
- FAQ:「Most leaderboards and VTC tools ban any sort of self driving.」**Trucky** 是少数允许的
- Introduction:「**ETS2LA does not allow agentic tools in our codebase** … This rule **does not affect third party plugins**」
- Release notes:中国镜像声明 + 「如发现有倒卖/安装收费行为 … 有权利封禁你的ip」

---

## 附录 B:未验证与易过期项

AI 转述这些时必须带不确定性。

| 项 | 状态 |
| --- | --- |
| 端到端实跑 | **未做**。本文全部结论来自源码/文档核实,没有在真实游戏里跑通一趟货 |
| 安装器逐屏界面 | 未核实,以用户实际界面为准 |
| 引导各步的具体文案 | 步序与关键按钮已核实,其余文案未逐字核对 |
| 进程名 `eurotrucks2` | 未在本机实测(本机无游戏) |
| `game.log.txt` 之类日志文件 | **本文未采用**,未核实其存在与内容 |
| 地图解析耗时 | 未测,取决于硬盘与 Data Fidelity |
| 版本号与下载文件大小 | 2026-12-23 快照,**会过期**,用 releases/latest 复核 |
| `Data Fidelity` 的 20GB 门槛 | 来自 UI 警告文案,非官方硬件需求文档 |
| 院内/倒车是否绝对不可用 | FAQ 说的是「无法**启动**」,不排除某些边界情况;让用户实测确认 |

### 本机(开发机)探测结果 — 2026-12-23 实测

```text
Steam        : D:\steam（注册表 HKCU\Software\Valve\Steam）
Steam 库     : 仅 D:\steam
ETS2(227300) : 未安装（common 下只有 Pummel Party / We Were Here Forever 等）
RAM          : 31.5 GB
文档目录     : 无 Euro Truck Simulator 2 文件夹
eurotrucks2  : 未运行
```

**结论:游戏不在当前这台开发机上。** §3–§8 必须在用户那台装了游戏的电脑上执行;本 Runbook 因此不写死任何游戏路径,改用 §2 A1 的探测脚本定位。

---

## 附录 C:中英 UI 对照

来自 `zh_Hans.po` 的实际译文(左侧英文为源码 msgid)。

| 英文 | 简体中文界面 |
| --- | --- |
| Recommended Plugins | 推荐插件 |
| Install Plugins | 安装插件 |
| Restart and Continue | 重启并继续 |
| Controls | 控制 |
| Assists | 辅助 |
| Data Parsing | 数据解析 |
| Steering Sensitivity | 转向灵敏度 |
| Force Base Map Name | 强制使用游戏默认地图名称 |
| Enable | 启用 |
| Parsing Map Data | 地图数据解析中 |
| Map Data Parsed | 地图数据解析完成 |
| Parsing sector {0} of {1}... | 正在解析区块 {0}/{1}... |
| Adaptive Cruise Control | 自适应巡航控制 |

⚠️ 部分英文词条在语言包里已被标记为弃用(`#~`),说明 UI 文案在变动。**以用户实际看到的界面为准。**

---

## 附录 D:进度与交接记录模板

AI 在引导过程中维护这张表;换 AI 接手时,把填好的表连同本文件一起交出去。

```text
=== ETS2LA 搭建进度 ===
游戏机是哪台      :
游戏版本          :
游戏安装路径      :
RAM(GB)          :
ETS2LA 版本       :
下载来源          : (镜像 / GitHub / 官网)
mod 清单          :
其他遥测工具      : (SimHub / SPAD.neXt / Trucky / 无)

阶段 A 环境体检   : [ ] 未开始 [ ] 进行中 [ ] 通过
阶段 B 下载安装   : [ ] 未开始 [ ] 进行中 [ ] 通过
阶段 C 12步引导   : [ ] 未开始 [ ] 进行中 [ ] 通过（当前第 __ 步）
阶段 D 游戏内设置 : [ ] 未开始 [ ] 进行中 [ ] 通过
阶段 E 地图解析   : [ ] 未开始 [ ] 进行中 [ ] 通过
阶段 F ETS2LA设置 : [ ] 未开始 [ ] 进行中 [ ] 通过
阶段 G 首航测试   : [ ] 未开始 [ ] 进行中 [ ] 通过
阶段 H 二开交接   : [ ] 未开始 [ ] 进行中 [ ] 通过

遇到的故障与解决  :
1.
2.

掉链子清单(二开需求输入):
1. 路况/位置 —— 现象 —— 是否需人工接管
2.

与本文不符之处(文档需更新):
1.

下一步该做什么    :
```

---

*本 Runbook 由 Claude Code 基于 ETS2LA 源码与官方文档核实整理,生成日 2026-12-23。源码类事实可复核(附录 A),运行时行为未端到端实测(附录 B)。ETS2LA 更新频繁,与实际界面冲突时以实际为准并回写本文。*
