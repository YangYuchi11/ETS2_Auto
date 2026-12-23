"""控制台入口(无界面)。想要图形上位机请用 gui.py。

  python autopilot.py            F8 开关,F9 退出
  python autopilot.py --dry      只读不发指令(第一次强烈建议)
  python autopilot.py --record   同时录制行车数据,供 replay.py 离线回放

参数全在 config.json。控制逻辑在 control.py,后台循环在 runtime.py。
"""

import sys
import time

import ets2io as io
import runtime


def main():
    dry = "--dry" in sys.argv
    cfg = io.load_config()
    if "--record" in sys.argv:
        cfg.setdefault("record", {})["enabled"] = True
    runner, err = runtime.build(cfg, dry=dry)
    if err:
        print("× %s" % err)
        return 1
    if runner.rec_path:
        print("行车记录:%s" % runner.rec_path)

    print("地图节点 %d 个。%s" % (runner.snapshot()["map_nodes"],
                              "【DRY 只读,不发指令,Ctrl+C 退出】" if dry else "F8 开关,F9 退出"))
    runner.start()
    shown = 0
    try:
        while not runner.quit_requested:
            for ts, text in list(runner.logs)[shown:]:
                print("\n[%s] %s" % (ts, text))
            shown = len(runner.logs)
            s = runner.snapshot()
            if s["alive"] and s["enabled"]:
                print("\r%-74s 实际%5.1fkm/h 转向%+0.2f 灯%d 车%d" % (
                    s["tag"][:74], s["speed_kph"], s.get("eff_steer", 0.0),
                    s["n_sem"], s["n_veh"]), end="", flush=True)
            time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    finally:
        runner.stop()
        print("\n已退出。")
    return 0


if __name__ == "__main__":
    if not sys.platform.startswith("win"):
        print("热键与命名共享内存用的是 Windows API,只在 Windows 上跑。")
        sys.exit(1)
    sys.exit(main())