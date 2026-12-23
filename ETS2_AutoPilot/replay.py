"""回放:拿真实记录的数据离线重跑控制器,不用开游戏。

  python replay.py records\\run.jsonl                       决策对比(默认)
  python replay.py run.jsonl --controller mppi               换控制器看它会怎么开
  python replay.py run.jsonl --set speed.a_lat_max_mps2=2.0  改参数再跑
  python replay.py run.jsonl --mode closedloop               用记录里的真实路线做闭环仿真
  python replay.py run.jsonl --list                          只看这段记录的概况

两种模式,含义完全不同,别混:

  decisions   把**记录里的真实车辆状态**逐拍喂给控制器,看它会下什么指令,
              和当时实际下的指令比。这是**开环**:车不会因为你换了控制器而改变轨迹,
              所以它回答的是"决策差异",不是"开得好不好"。

  closedloop  取记录里的**真实路线几何**当参考路径,用 sim.py 的车辆模型跑闭环。
              这才能比较跟踪精度,但车辆响应是仿真的,不是实车的。
"""

import argparse
import json
import math
import os

import control
import ets2io as io
import mppi as mppi_mod
import recorder
import sim as simmod


def apply_sets(cfg, pairs):
    for p in pairs or ():
        if "=" not in p:
            raise SystemExit("--set 需要 键=值 形式:%s" % p)
        k, v = p.split("=", 1)
        k = k.strip()
        try:
            val = float(v)
        except ValueError:
            val = v.strip().strip('"')
        why = io.check_param(k, val) if isinstance(val, float) else None
        if why:
            raise SystemExit("拒绝 %s=%s:%s" % (k, v, why))
        cur = cfg
        keys = k.split(".")
        for kk in keys[:-1]:
            cur = cur.setdefault(kk, {})
        cur[keys[-1]] = val
    return cfg


def summarize(meta, frames):
    if not frames:
        print("这段记录没有数据帧。")
        return
    dur = (frames[-1]["ts"] or 0) - (frames[0]["ts"] or 0)
    sp = [f["state"].get("truck.speed", 0.0) * 3.6 for f in frames]
    binds = {}
    for f in frames:
        b = (f["out"] or [None] * 5)[4]
        binds[b] = binds.get(b, 0) + 1
    print("帧数 %d,时长 %.1fs,平均 %.1fHz" % (len(frames), dur, len(frames) / dur if dur else 0))
    print("车速 %.0f ~ %.0f km/h,平均 %.0f" % (min(sp), max(sp), sum(sp) / len(sp)))
    print("路线点数 %d ~ %d" % (min(len(f["pts"]) for f in frames),
                             max(len(f["pts"]) for f in frames)))
    print("当时的限速来源分布:")
    for b, n in sorted(binds.items(), key=lambda kv: -kv[1])[:8]:
        print("   %-28s %5d 帧 (%.0f%%)" % (b, n, 100.0 * n / len(frames)))
    if meta:
        print("录制于 %s,当时 tick_hz=%s" % (meta.get("started"), meta.get("hz")))


def split_segments(frames, jump_m=25.0):
    """按位置跳变切段。多段工况拼在一个文件里时,有状态的控制器(MPPI)
    会在接缝处看到"瞬移",必须重置,否则差异统计全是接缝噪声。"""
    segs, cur, prev = [], [], None
    for f in frames:
        p = f["state"].get("truck.world.placement")
        if p and prev is not None:
            if math.hypot(p[0] - prev[0], p[2] - prev[2]) > jump_m:
                if cur:
                    segs.append(cur)
                cur = []
        if p:
            prev = p
        cur.append(f)
    if cur:
        segs.append(cur)
    return segs


def decisions(cfg, frames, controller, seed):
    cfg = dict(cfg)
    cfg["controller"] = dict(cfg.get("controller") or {}, mode=controller)
    segs = split_segments(frames)
    if len(segs) > 1:
        print("记录含 %d 个不连续片段(位置跳变),已分段并在接缝处重置控制器。" % len(segs))
    ds, dt_, db, dv = [], [], [], []
    changed = skipped = failsafe = 0
    worst = None
    for seg in segs:
        mp = mppi_mod.MPPI(cfg, seed=seed) if controller == "mppi" else None
        for f in seg:
            if len(f["pts"]) < 3:
                skipped += 1
                continue
            r = control.plan(f["state"], f["pts"], f["sems"], f["vehs"], cfg, mppi=mp)
            o = f["out"] or [0, 0, 0, 0, None]
            if r["bind"] == "安全停车":
                failsafe += 1
            d = abs(r["steer"] - (o[0] or 0))
            ds.append(d)
            dt_.append(abs(r["throttle"] - (o[1] or 0)))
            db.append(abs(r["brake"] - (o[2] or 0)))
            dv.append(abs(r["v_target"] - (o[3] or 0)) * 3.6)
            if r["bind"] != o[4]:
                changed += 1
            if worst is None or d > worst[0]:
                worst = (d, f["ts"], o[0], r["steer"], o[4], r["bind"])
    if not ds:
        print("没有可回放的帧(路线点不足)。")
        return
    n = len(ds)
    rms = math.sqrt(sum(x * x for x in ds) / n)
    print("回放 %d 帧(跳过 %d 帧路线不足),控制器=%s" % (n, skipped, controller))
    print("转向差异  平均 %.4f  RMS %.4f  最大 %.4f" % (sum(ds) / n, rms, max(ds)))
    print("油门差异  平均 %.4f  最大 %.4f" % (sum(dt_) / n, max(dt_)))
    print("刹车差异  平均 %.4f  最大 %.4f" % (sum(db) / n, max(db)))
    print("目标速度差 平均 %.2f km/h  最大 %.2f" % (sum(dv) / n, max(dv)))
    print("限速来源改变 %d 帧 (%.1f%%);新控制器进入安全停车 %d 帧" % (
        changed, 100.0 * changed / n, failsafe))
    if worst:
        print("最大转向差异那一帧:原 %.3f → 新 %.3f(%s → %s)" % (
            worst[2], worst[3], worst[4], worst[5]))
    print("\n注意:这是开环对比,回答的是\"决策差异\",不是\"开得好不好\"。")


def closedloop(cfg, frames, controller, seconds):
    best = max(frames, key=lambda f: len(f["pts"]))
    pts = best["pts"]
    if len(pts) < 20:
        print("记录里的路线太短,做不了闭环。")
        return
    v0 = max(3.0, best["state"].get("truck.speed", 12.0))
    print("用记录中最长的一段路线(%d 点)做闭环,初速 %.0f km/h" % (len(pts), v0 * 3.6))
    for ct in ([controller] if controller != "both" else ["pure_pursuit", "mppi"]):
        r = simmod.run(cfg, pts, ct, seconds=seconds, v0=v0, lat0=0.0)
        simmod.show(ct, r)
    print("\n注意:路线是真的,车辆响应是仿真模型,不是实车。")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--mode", choices=["decisions", "closedloop"], default="decisions")
    ap.add_argument("--controller", default="pure_pursuit",
                    help="pure_pursuit / mppi;closedloop 下可用 both")
    ap.add_argument("--set", action="append", dest="sets", metavar="键=值")
    ap.add_argument("--seconds", type=float, default=20.0)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--use-recorded-config", action="store_true",
                    help="用录制当时的 config,而不是现在的")
    args = ap.parse_args()

    if not os.path.isfile(args.file):
        raise SystemExit("找不到记录文件:%s" % args.file)
    meta, frames = recorder.load(args.file)
    if args.list:
        summarize(meta, frames)
        return
    cfg = (meta or {}).get("cfg") if args.use_recorded_config else None
    cfg = json.loads(json.dumps(cfg)) if cfg else io.load_config()
    apply_sets(cfg, args.sets)
    bad = io.config_problems(cfg)
    if bad:
        raise SystemExit("参数非法:%s" % bad[:5])
    summarize(meta, frames)
    print("-" * 70)
    if args.mode == "decisions":
        decisions(cfg, frames, args.controller, args.seed)
    else:
        closedloop(cfg, frames, args.controller, args.seconds)


if __name__ == "__main__":
    main()