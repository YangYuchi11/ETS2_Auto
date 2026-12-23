"""闭环仿真台 —— 不开游戏就能比较/调参控制器。

  python sim.py                      默认:直行 + R80 弯 + R40 弯,两种控制器对比
  python sim.py --radius 40 --seconds 24
  python sim.py --controller mppi --samples 256 --noise 0.6 --rho 0.9
  python sim.py --model dynamic      用动力学模型(参数未标定,仅供实验)

plant 是带执行器一阶滞后(0.15s)的运动学自行车,积分步长 0.02s;
控制器按 config.loop.tick_hz 决策。**每拍只喂"剩余路线"**,和 ETS2LA 插件的行为一致。

⚠️ 这是仿真,不是实车。plant 与 MPPI 内部模型同族,所以这里的表现是**乐观上界**;
真实轮胎、挂车铰接、路面坡度都不在里面。用它排除"明显错"的参数,不要用它下"能上路"的结论。
"""

import argparse
import copy
import math

import control
import ets2io as io
import mppi as mppi_mod


def straight_path(n=800, step=1.0):
    return [(0.0, -step * k, 5000.0 - step * k) for k in range(n)]


def curve_path(radius=80.0, n=800, step=1.0):
    """世界系右弯:X 东、Z 南,起点朝北。"""
    return [(radius * (1 - math.cos(step * k / radius)),
             -radius * math.sin(step * k / radius),
             5000.0 - step * k) for k in range(n)]


def run(cfg, pts, controller="mppi", seconds=24.0, v0=15.0, lat0=0.0, seed=7, rec=None):
    c = copy.deepcopy(cfg)
    c["controller"]["mode"] = controller
    hz = c["loop"]["tick_hz"]
    m = mppi_mod.MPPI(c, seed=seed)
    st = c["steering"]
    maxd = st["max_steer_rad"]
    x, z, h, v, dact = lat0, 0.0, 0.0, v0, 0.0
    dt, cdt, tnext, pi = 0.02, 1.0 / hz, 0.0, 0
    import time as _time
    t0_wall = _time.time()
    steer = thr = brk = 0.0
    errs, steers, speeds = [], [], []
    ms = []
    for k in range(int(seconds / dt)):
        t = k * dt
        if t >= tnext:
            tnext += cdt
            sub = pts[pi:]
            if len(sub) < 4:
                break
            i, off = control.nearest_index(sub, x, z, c["route"]["search_near"])
            pi += i
            state = {"truck.world.placement": [x, 0.0, z, h], "truck.speed": v,
                     "truck.navigation.speed.limit": 25.0, "frame.paused": False}
            r = control.plan(state, sub, [], [], c, mppi=m)
            if rec is not None:
                rec.frame(state, sub, [], [], r, ts=t0_wall + t)
            steer, thr, brk = r["steer"], r["throttle"], r["brake"]
            errs.append(off)
            steers.append(steer)
            speeds.append(v)
            ms.append(m.last_ms)
        dcmd = steer / (st["sign"] * st["scale"]) * maxd
        dact += (dcmd - dact) * min(1.0, dt / 0.15)
        v = max(0.0, v + (thr * 3.0 - brk * 6.0) * dt)
        h -= v * math.tan(dact) / st["wheelbase_m"] * dt / (2 * math.pi)
        h %= 1.0
        th = h * 2 * math.pi
        x += -v * math.sin(th) * dt
        z += -v * math.cos(th) * dt
    if len(errs) < 8:
        return None
    tail = errs[int(len(errs) * 0.6):]
    jumps = [abs(steers[i + 1] - steers[i]) for i in range(len(steers) - 1)]
    return {
        "rms": math.sqrt(sum(e * e for e in tail) / len(tail)),
        "peak": max(tail),
        "end": errs[-1],
        "max_jump": max(jumps) if jumps else 0.0,
        "ms": sum(ms) / len(ms) if ms else 0.0,
        "n": len(errs),
    }


def show(tag, r):
    if r is None:
        print("%-30s 数据不足" % tag)
        return
    print("%-30s 后段RMS=%6.3fm  峰值=%6.3fm  末值=%6.3fm  maxΔ转向=%.3f  %.1fms/拍"
          % (tag, r["rms"], r["peak"], r["end"], r["max_jump"], r["ms"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--controller", choices=["mppi", "pure_pursuit", "both"], default="both")
    ap.add_argument("--radius", type=float, default=0.0, help="0=只跑直行")
    ap.add_argument("--seconds", type=float, default=24.0)
    ap.add_argument("--speed", type=float, default=15.0, help="初速 m/s")
    ap.add_argument("--lat0", type=float, default=0.8, help="初始横向偏置 m")
    ap.add_argument("--hz", type=float, default=0.0, help="覆盖 loop.tick_hz")
    ap.add_argument("--samples", type=int, default=0)
    ap.add_argument("--noise", type=float, default=0.0)
    ap.add_argument("--rho", type=float, default=-1.0)
    ap.add_argument("--smooth", type=float, default=-1.0)
    ap.add_argument("--model", choices=["kinematic", "dynamic"], default="")
    ap.add_argument("--record", metavar="文件.jsonl", default="",
                    help="把仿真过程录成行车记录,可直接喂给 replay.py(不用开游戏就能试回放)")
    args = ap.parse_args()

    cfg = io.load_config()
    if args.hz:
        cfg["loop"]["tick_hz"] = args.hz
    for key, val in (("samples", args.samples), ("noise_steer", args.noise),
                     ("noise_accel", args.noise)):
        if val:
            cfg["mppi"][key] = val
    if args.rho >= 0:
        cfg["mppi"]["noise_rho"] = args.rho
    if args.smooth >= 0:
        cfg["mppi"]["out_smooth"] = args.smooth
    if args.model:
        cfg["mppi"]["model"] = args.model

    cases = [("直行(偏置%.1fm)" % args.lat0, straight_path(), args.lat0)]
    for r in ([args.radius] if args.radius else ([80.0, 40.0] if args.radius == 0 else [])):
        cases.append(("R=%.0fm 右弯" % r, curve_path(r), 0.0))
    ctrls = ["pure_pursuit", "mppi"] if args.controller == "both" else [args.controller]
    rec = None
    if args.record:
        import recorder
        rec = recorder.Recorder(args.record, cfg, cfg.get("record", {}).get("max_mb", 64))
    for ci, (name, pts, lat0) in enumerate(cases):
        print("--- %s ---" % name)
        for ct in ctrls:
            show(ct, run(cfg, pts, ct, args.seconds, args.speed, lat0,
                         rec=rec if (ci == 0 and ct == ctrls[0]) else None))
    if rec is not None:
        rec.close()
        print("\n已录制 %d 行 → %s" % (rec.n, args.record))
        print("试回放:py -3 replay.py \"%s\" --controller mppi" % args.record)


if __name__ == "__main__":
    main()