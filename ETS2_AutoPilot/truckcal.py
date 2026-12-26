"""换车后的一键标定:从 TruckTel 遥测推导轴距与最大前轮转角。

TruckTel 提供:
  - `truck.wheel.position`  fvector[] 各车轮在车体系的位置(X 右 / Y 上 / Z 后)
  - `truck.wheel.steerable` bool[]    是否可转向(前轴)
  - `truck.wheel.steering`  float[]   车轮转角,单位"圈"(±0.25 = ±90°)
  - `truck.effective.steering` float  实际转向输入 <-1..1>,正=左转

推导:
  - 轴距 = 后轴 z - 前轴 z(车体系 Z 轴向后,前轮 z 更小)
  - 最大前轮转角(rad) = |wheel.steering| / |effective.steering| * 2π
    (取多拍里 |effective.steering| 足够大的样本,取中位数抗噪)
"""

import math
import statistics

import ets2io as _io


def derive_wheelbase(state):
    """-> 轴距(m) 或 None。前轮(steerable)与后轮(非 steerable) z 坐标差。"""
    if not state:
        return None
    wp = state.get("truck.wheel.position")
    st = state.get("truck.wheel.steerable")
    if not wp or not st or len(wp) < 2 or len(wp) != len(st):
        return None
    front = [p[2] for p, s in zip(wp, st) if s]
    rear = [p[2] for p, s in zip(wp, st) if not s]
    if not front or not rear:
        return None
    try:
        wb = statistics.median(rear) - statistics.median(front)
    except (TypeError, ValueError, statistics.StatisticsError):
        return None
    if wb <= 0.5 or wb > 12.0:
        return None
    return round(float(wb), 3)


def derive_steer_ratio(samples):
    """samples: [(effective_steering, wheel_steering_rotations), ...]
    -> 每单位 effective.steering 对应的前轮转角(rad),取 |es|>=0.05 样本的中位数;无则 None。"""
    vals = []
    for es, ws in samples:
        if es is None or ws is None:
            continue
        try:
            es = float(es)
            ws = float(ws)
        except (TypeError, ValueError):
            continue
        if abs(es) < 0.05 or abs(ws) < 1e-5:
            continue
        vals.append(abs(ws) / abs(es) * 2.0 * math.pi)
    if not vals:
        return None
    r = statistics.median(vals)
    if r <= 0.05 or r > 2.0:
        return None
    return round(float(r), 3)


def derive(state, steer_samples=None):
    """从一帧遥测(可附带多拍转向样本)推导标定值。
    -> dict(wheelbase_m, max_steer_rad, truck_id, brand, name, source)"""
    wb = derive_wheelbase(state)
    ms = None
    if steer_samples:
        ms = derive_steer_ratio(steer_samples)
    if ms is None and state:
        ws = state.get("truck.wheel.steering")
        st = state.get("truck.wheel.steerable")
        es = state.get("truck.effective.steering")
        if ws and st and len(ws) == len(st):
            front_ws = [w for w, s in zip(ws, st) if s]
            if front_ws:
                ms = derive_steer_ratio([(es, statistics.median(front_ws))])
    return {
        "wheelbase_m": wb,
        "max_steer_rad": ms,
        "truck_id": (state or {}).get("truck.id"),
        "brand": (state or {}).get("truck.brand"),
        "name": (state or {}).get("truck.name"),
    }


def apply_to_config(cfg, d):
    """把推导值写进 cfg 的 steering 段(仅当通过参数校验)。-> [(path, old, new), ...]

    注意:纯跟踪的转向增益是 wheelbase_m / max_steer_rad 的比值,两个参数必须**成对**更新。
    只改轴距、不改最大转角会让转向增益变小 → 弯道推头(2026-12-26 实测:只把 4.0 改成 3.502
    后,隧道 R≈300m 左弯里车向外偏 5m 撞上右墙)。所以只有在 max_steer_rad 也测到样本时
    才一起写入;测不到转角就只报告推导值、不改 config。"""
    changes = []
    wb = d.get("wheelbase_m")
    ms = d.get("max_steer_rad")
    if wb is None or ms is None:
        return changes
    for key, path, v in (("wheelbase_m", "steering.wheelbase_m", wb),
                         ("max_steer_rad", "steering.max_steer_rad", ms)):
        why = _io.check_param(path, v)
        if why:
            continue
        sec = cfg.setdefault("steering", {})
        old = sec.get(key)
        if old is None or abs(float(old) - float(v)) > 1e-3:
            sec[key] = float(v)
            changes.append((path, old, float(v)))
    return changes
