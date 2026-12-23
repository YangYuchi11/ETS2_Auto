"""环境自检:定位游戏、检查两个插件、端口、共享内存、地图数据。

  python check_env.py

不改任何东西,只读。全部通过再跑 autopilot.py。
"""

import json
import os
import re
import sys

import ets2io as io

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = []


def rec(ok, label, detail=""):
    RESULTS.append((ok, label, detail))
    mark = {True: "OK  ", False: "FAIL", None: "WARN"}[ok]
    print("[%s] %-34s %s" % (mark, label, detail))


def find_game():
    """注册表 -> libraryfolders.vdf -> appmanifest_227300.acf。不写死路径。"""
    import winreg
    steam = None
    for hive, key, val in (
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
    ):
        try:
            with winreg.OpenKey(hive, key) as k:
                steam = winreg.QueryValueEx(k, val)[0]
                if steam:
                    break
        except OSError:
            continue
    if not steam:
        return None, None
    steam = steam.replace("/", os.sep)
    libs = [steam]
    vdf = os.path.join(steam, "steamapps", "libraryfolders.vdf")
    if os.path.isfile(vdf):
        with open(vdf, encoding="utf-8", errors="replace") as f:
            libs = [m.group(1).replace("\\\\", "\\")
                    for m in re.finditer(r'"path"\s+"(.+?)"', f.read())] or libs
    for lib in libs:
        acf = os.path.join(lib, "steamapps", "appmanifest_227300.acf")
        if os.path.isfile(acf):
            with open(acf, encoding="utf-8", errors="replace") as f:
                m = re.search(r'"installdir"\s+"(.+?)"', f.read())
            if m:
                return steam, os.path.join(lib, "steamapps", "common", m.group(1))
    return steam, None


def main():
    print("=" * 78)
    print("ETS2 AutoPilot 环境自检")
    print("=" * 78)

    rec(sys.platform.startswith("win"), "操作系统为 Windows", sys.platform)
    rec(sys.version_info >= (3, 8), "Python >= 3.8", sys.version.split()[0])

    cfg = io.load_config()
    rec(True, "config.json 可读", cfg["trucktel"]["base"])

    steam, game = find_game()
    rec(bool(steam), "找到 Steam", steam or "注册表里没有")
    rec(bool(game), "找到 ETS2 (AppID 227300)", game or "本机没装,或不在 Steam 库里")

    plugdir = None
    if game:
        plugdir = os.path.join(game, "bin", "win_x64", "plugins")
        rec(os.path.isdir(plugdir), "游戏 plugins 目录存在", plugdir)
        if os.path.isdir(plugdir):
            dlls = [f for f in os.listdir(plugdir) if f.lower().endswith(".dll")]
            rec(any("trucktel" in f.lower() for f in dlls),
                "TruckTel 插件 DLL", ", ".join(dlls) or "(空)")
            # ETS2LA 的 SDK 实际安装的是 ets2la_plugin.dll(主插件) + 无扩展名的
            # 版本标记文件 ets2la_1.62(Installation.cs:InstallSDK 原样拷贝)。
            # 老版本/手工改名的包可能叫 ets2la_1.*.dll,一并接受。
            ets = [f for f in dlls if f.lower().startswith("ets2la_1.")
                   or f.lower() == "ets2la_plugin.dll"]
            rec(bool(ets), "ETS2LA 插件 DLL (ets2la_plugin.dll)",
                ", ".join(ets) or "缺它就没有路线/红绿灯/车流数据")

            ttroot = os.path.join(plugdir, "trucktel")
            cfgs = []
            for root, _dirs, files in os.walk(ttroot):
                for fn in files:
                    if fn == "config.yaml":
                        cfgs.append(os.path.join(root, fn))
            rec(bool(cfgs), "TruckTel config.yaml", "; ".join(cfgs) or "未找到")
            for p in cfgs:
                with open(p, encoding="utf-8", errors="replace") as f:
                    text = f.read()
                port = re.search(r"^\s*port\s*:\s*(\d+)", text, re.M)
                rec(None, "  端口(粗解析)", port.group(1) if port else "没解析到,自己看文件")
                for axis in ("steering", "aforward", "abackward"):
                    rec(bool(re.search(r"^\s+%s\s*:" % axis, text, re.M)),
                        "  config 声明 " + axis, p)

    tt = io.TruckTel(cfg["trucktel"]["base"], cfg["trucktel"]["timeout_s"])
    inputs = tt.inputs()
    rec(inputs is not None, "TruckTel HTTP 可访问", tt.base + "/api/rest/input/list")
    if inputs is not None:
        for axis in ("steering", "aforward", "abackward"):
            rec(inputs.get(axis) == "float", "输入轴已注册 " + axis,
                str(inputs.get(axis)))
        ver = tt.get("/api/rest/single/game/version")
        rec(None, "游戏版本(TruckTel 报告)", str(ver))
        state = tt.state()
        rec(state is not None, "能读到遥测", "truck.* %d 项" % len(state) if state else "")
        if state:
            rec("truck.world.placement" in state, "有车位姿",
                str(state.get("truck.world.placement")))

    for name, size, label in (
        (io.MMAP_ROUTE, io.ROUTE_SIZE, "路线共享内存"),
        (io.MMAP_SEMAPHORE, io.SEM_SIZE, "红绿灯共享内存"),
        (io.MMAP_TRAFFIC, io.TRAFFIC_SIZE, "车流共享内存"),
        (io.MMAP_STATUS, io.STATUS_SIZE, "插件状态共享内存"),
    ):
        sh = io.Shared(name, size)
        if not sh.exists():
            rec(False, label, "%s 不存在(ETS2LA 插件没加载)" % name)
        else:
            raw = sh.read()
            rec(raw is not None, label,
                name if raw is not None else "%s 存在但尺寸不符(期望 %d 字节)" % (name, size))
        sh.close()

    sh = io.Shared(io.MMAP_ROUTE, io.ROUTE_SIZE)
    route = io.read_route(sh)
    rec(None, "当前路线项数", "%d(游戏里设了导航才有)" % len(route))
    sh.close()

    mp = os.path.join(HERE, cfg["map"]["file"])
    if os.path.isfile(mp):
        try:
            table = io.load_map(mp, cfg["map"]["coord_scale"])
            rec(len(table) > 0, "map_nodes.json", "%d 个节点" % len(table))
            if route and table:
                hit = sum(1 for uid, _d, _t in route if uid in table)
                rec(hit > 0, "路线 uid 能对上地图",
                    "%d/%d 命中%s" % (hit, len(route),
                                     "" if hit else " ← 地图覆盖不足或轴/尺度不对"))
        except (OSError, ValueError, KeyError) as e:
            rec(False, "map_nodes.json 可解析", str(e))
    else:
        rec(False, "map_nodes.json 存在", "先跑 make_map_nodes.py")

    try:
        import ctypes
        kb = ctypes.c_ulonglong()
        ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kb))
        gb = kb.value / 1048576.0
        rec(None, "物理内存", "%.1f GB" % gb)
    except Exception:
        pass

    print("=" * 78)
    bad = [r for r in RESULTS if r[0] is False]
    if bad:
        print("有 %d 项未通过:" % len(bad))
        for _ok, label, detail in bad:
            print("  - %s  %s" % (label, detail))
        print("\n按 README.md 的步骤补齐后重跑本脚本。")
        return 1
    print("全部关键项通过。建议下一步:python autopilot.py --dry(只读观察,不发指令)")
    return 0


if __name__ == "__main__":
    sys.exit(main())