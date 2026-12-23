"""标定与观测工具。

  python calibrate.py            转向量程/符号标定(车停稳,会动方向盘)
  python calibrate.py --watch    只读观测:位姿 / 最近路线点 / 车体系偏移 / 红绿灯 / 前车
  python calibrate.py --axes     列出 TruckTel 已注册的输入通道

--watch 是验证坐标系是否对上的关键工具:
  正常时「最近路线点」的 lon 应为小正数或接近 0,lat 应在 ±3m 内。
  如果 lat 动辄几百米,说明 map_nodes.json 的轴序或尺度错了。
"""

import math
import os
import sys
import time

import control
import ets2io as io


def _fmt(v):
    return "无此键" if v is None else "%+.2f" % v


def watch(cfg):
    tt = io.TruckTel(cfg["trucktel"]["base"], cfg["trucktel"]["timeout_s"])
    table = io.load_map(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     cfg["map"]["file"]), cfg["map"]["coord_scale"])
    sh_r = io.Shared(io.MMAP_ROUTE, io.ROUTE_SIZE)
    sh_s = io.Shared(io.MMAP_SEMAPHORE, io.SEM_SIZE)
    sh_t = io.Shared(io.MMAP_TRAFFIC, io.TRAFFIC_SIZE)
    print("只读观测,Ctrl+C 退出。地图节点 %d 个。" % len(table))
    try:
        while True:
            s = tt.state()
            if s is None:
                print("\r连不上 TruckTel…", end="", flush=True)
                time.sleep(0.5)
                continue
            p = s.get("truck.world.placement") or [0, 0, 0, 0]
            x, z, h = p[0], p[2], p[3]
            pts = io.route_points(io.read_route(sh_r), table)
            sems = io.read_semaphores(sh_s)
            traf = io.read_traffic(sh_t)
            if pts:
                i, off = control.nearest_index(pts, x, z, cfg["route"]["search_near"])
                lon, lat = io.to_ego(x, z, h, pts[i][0], pts[i][1])
                geo = "路线%d点 最近#%d lon%+.1f lat%+.1f 偏离%.1f" % (len(pts), i, lon, lat, off)
            else:
                geo = "无路线点(游戏里设导航?map 覆盖?)"
            vl, wl = control.light_speed_limit(sems, x, z, h, cfg["traffic_light"])
            vf, wf, gap = control.follow_speed_limit(
                traf, x, z, h, s.get("truck.speed", 0.0), cfg["follow"])
            # 接管检测标定:手动打方向/踩踏板,看这三个值动不动。
            # 动 => 可以把 config.takeover.enabled 打开;恒为 0/None => 不能开。
            hum = "人输入 转向%s 油门%s 刹车%s" % (
                _fmt(s.get("truck.input.steering")),
                _fmt(s.get("truck.input.throttle")),
                _fmt(s.get("truck.input.brake")))
            print("\r%-52s | 灯:%-14s | 车:%-18s | %s" % (
                geo, (wl or "无") + ("" if vl == control.INF else " %.0fkm/h" % (vl * 3.6)),
                (wf or "无"), hum), end="", flush=True)
            time.sleep(0.2)
    except KeyboardInterrupt:
        print("\n退出。")
    finally:
        for sh in (sh_r, sh_s, sh_t):
            sh.close()
    return 0


def sweep(cfg):
    tt = io.TruckTel(cfg["trucktel"]["base"], cfg["trucktel"]["timeout_s"])
    backend = (cfg.get("input") or {}).get("steering_backend", "trucktel")
    if backend == "ets2la_plugin":
        return _sweep_plugin(cfg, tt)
    inputs = tt.inputs()
    if inputs is None:
        print("连不上 TruckTel(%s)。" % tt.base)
        return 1
    if inputs.get("steering") != "float":
        print("steering 未注册为 float。先去 TruckTel 的 config.yaml 声明 input.float。")
        return 1
    print("车请停稳。将发送一串转向指令并读回游戏实际值。Ctrl+C 中止。")
    print("%10s %16s %18s" % ("发送", "input.steering", "effective.steering"))
    try:
        for v in (0.0, 0.1, 0.25, 0.5, 1.0, -0.1, -0.5, -1.0, 0.0):
            tt.set_axis("steering", v)
            time.sleep(0.4)
            s = tt.state() or {}
            print("%10.3f %16s %18s" % (v,
                                        s.get("truck.input.steering", "?"),
                                        s.get("truck.effective.steering", "?")))
    except KeyboardInterrupt:
        pass
    finally:
        tt.neutral()
    print("\n判读:")
    print("  input.steering 远小于发送值 -> 放大 config.json 的 steering.scale")
    print("  方向盘转的方向与预期相反   -> 把 steering.sign 取反")
    print("  已归零三轴。")
    return 0


def _sweep_plugin(cfg, tt):
    """走 ETS2LAPluginInput(比例转向)。每拍刷新时间戳,每档停 1.7s 等插件 1.5s 缓入结束。"""
    pin = io.PluginInput()
    if not pin.exists():
        print("读不到 %s。ETS2LA 插件没加载。" % io.MMAP_INPUT)
        return 1
    print("车请停稳。走 ETS2LA 插件输入通道(比例转向),每档保持约 1.7s。Ctrl+C 中止。")
    print("%10s %18s" % ("发送", "effective.steering"))
    try:
        for v in (0.0, 0.1, 0.25, 0.5, 1.0, -0.1, -0.5, -1.0, 0.0):
            t_end = time.time() + 1.7
            while time.time() < t_end:
                if not pin.set_steering(v):
                    print("\n写 %s 失败" % io.MMAP_INPUT)
                    return 1
                time.sleep(0.05)
            s = tt.state() or {}
            print("%10.3f %18s" % (v, s.get("truck.effective.steering", "?")))
    except KeyboardInterrupt:
        pass
    finally:
        pin.release()
        pin.close()
        tt.neutral()
    print("\n判读:")
    print("  effective.steering ≈ 发送值(正=左转) 即正常;本通道是比例的,不需要 scale/sign 修正。")
    print("  若反向 -> 在 config.json 把 steering.sign 取反。")
    print("  已释放插件转向并归零 TruckTel 三轴。")
    return 0


def main():
    cfg = io.load_config()
    if "--axes" in sys.argv:
        tt = io.TruckTel(cfg["trucktel"]["base"], cfg["trucktel"]["timeout_s"])
        print(tt.inputs())
        return 0
    if "--watch" in sys.argv:
        return watch(cfg)
    return sweep(cfg)


if __name__ == "__main__":
    sys.exit(main())