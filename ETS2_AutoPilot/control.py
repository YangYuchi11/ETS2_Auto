"""控制层:纯函数,不碰 I/O,可离线自检(selftest.py)。

循迹 = 纯跟踪(pure pursuit,默认) 或 MPPI(mppi.py,配置切换)
限速 = min(硬上限, 曲率限速, 游戏限速, 红绿灯限速, 跟车限速)
异常 = failsafe() 刹停,不是全松
"""

import math

import ets2io as _io
from ets2io import (
    GATE_OPEN, LIGHT_GREEN, LIGHT_O2G, LIGHT_O2R, LIGHT_OFF, LIGHT_RED, LIGHT_SLEEP,
    TYPE_GATE, TYPE_LIGHT, heading_forward_xz, quat_forward_xz, to_ego,
)

INF = float("inf")


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


# ------------------------------ 路线几何 ------------------------------
def nearest_index(pts, x, z, limit):
    best, best_d2 = 0, INF
    for i in range(min(limit, len(pts))):
        dx, dz = pts[i][0] - x, pts[i][1] - z
        d2 = dx * dx + dz * dz
        if d2 < best_d2:
            best, best_d2 = i, d2
    return best, math.sqrt(best_d2)


def project_on_route(pts, x, z, limit, start=0):
    """把车投影到折线 [start, limit) 的点组成的各线段上。
    -> (seg_j, t, proj_x, proj_z, off_m, remaining_m)

    必须按**线段**算偏离,不能按最近节点算:ETS2LA 导出的路线节点很稀
    (实测相邻节点 35~95m,中间没有点),车走到两节点中间时离最近节点
    可达 30~60m,会误报"偏离路线"刹停。
    start: 从第几个线段开始搜(进度窗口,避免路线自重叠时吸到后面的重复段)。"""
    n = min(len(pts), limit)
    s = max(0, min(int(start), n - 2))   # 起点不能越过最后一条线段(否则 best 为 None)
    if n < 1:
        return 0, 0.0, x, z, INF, 0.0
    if n < 2:
        p = pts[0]
        return 0, 0.0, p[0], p[1], math.hypot(p[0] - x, p[1] - z), \
            p[2] if len(p) > 2 else 0.0
    best = None
    for j in range(s, n - 1):
        ax, az = pts[j][0], pts[j][1]
        bx, bz = pts[j + 1][0], pts[j + 1][1]
        dx, dz = bx - ax, bz - az
        L2 = dx * dx + dz * dz
        if L2 < 1e-12:
            t = 0.0
        else:
            t = ((x - ax) * dx + (z - az) * dz) / L2
            t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
        px, pz = ax + t * dx, az + t * dz
        off = math.hypot(x - px, z - pz)
        if best is None or off < best[0]:
            best = (off, j, t, px, pz)
    off, j, t, px, pz = best
    d0 = pts[j][2] if len(pts[j]) > 2 else 0.0
    d1 = pts[j + 1][2] if len(pts[j + 1]) > 2 else d0
    return j, t, px, pz, off, d0 + (d1 - d0) * t


def lane_shift(pts, offset_m):
    """把整条折线统一向右(+offset,靠右行驶)/向左(-offset)平移 offset_m 米。
    单段/未知道路的均匀偏移用;按道路车道数据的逐段偏移在 ets2io.route_points 里做。"""
    if len(pts) < 2 or abs(offset_m) < 1e-9:
        return list(pts)
    return _io.offset_polyline(pts, [offset_m] * (len(pts) - 1))


def align_route_to_ego(pts, x, z, heading, route_cfg):
    """Ets2la 插件的路线项是**下一个节点开始**的:车通常在"上一节点 -> pts[0]"这段
    还没走完的线段上,离 pts[0] 可能有几十米。直接拿 pts 算最近点会误判"偏离路线"。

    若车在 pts[0]->pts[1] 的反向延长线附近、朝向前方、且距离合理,就把车当前位置
    作为虚拟首点接到路线前面(路线从车开始)。返回 (pts2, lateral_off 或 None)。
    不满足条件时原样返回(None),交给 off_route_m 判断真偏航。
    """
    if len(pts) < 2:
        return pts, None
    p0x, p0z = pts[0][0], pts[0][1]
    p1x, p1z = pts[1][0], pts[1][1]
    ux, uz = p1x - p0x, p1z - p0z
    n = math.hypot(ux, uz)
    if n < 1e-6:
        return pts, None
    ux, uz = ux / n, uz / n
    rx, rz = x - p0x, z - p0z
    along = rx * ux + rz * uz                   # <0 = 在 pts[0] 后方(还没到)
    lateral = abs(rx * (-uz) + rz * ux)         # 到路线的横向距离
    max_along = route_cfg.get("approach_max_m", 250.0)
    max_lat = route_cfg.get("approach_lateral_m", 6.0)
    min_dot = route_cfg.get("approach_heading_dot", 0.7)
    if not (-max_along <= along < 0.0) or lateral > max_lat:
        return pts, None
    d = math.hypot(p0x - x, p0z - z)
    if d < 1e-6:
        return pts, None
    fx, fz = heading_forward_xz(heading)
    fn = math.hypot(fx, fz) or 1.0
    dot = (fx * (p0x - x) + fz * (p0z - z)) / (fn * d)
    if dot < min_dot:
        return pts, None
    rem = pts[0][2] + d
    return [(x, z, rem)] + list(pts), lateral


def lookahead_point(pts, i, L):
    acc, ax, az = 0.0, pts[i][0], pts[i][1]
    for j in range(i + 1, len(pts)):
        bx, bz = pts[j][0], pts[j][1]
        seg = math.hypot(bx - ax, bz - az)
        if seg > 1e-6 and acc + seg >= L:
            t = (L - acc) / seg
            return ax + (bx - ax) * t, az + (bz - az) * t
        acc += seg
        ax, az = bx, bz
    return pts[-1][0], pts[-1][1]


def max_curvature_ahead(pts, i, window_m):
    """相邻三点外接圆估曲率,κ = 4*Area/(a*b*c)。"""
    kmax, acc, a = 0.0, 0.0, pts[i]
    for j in range(i + 1, len(pts) - 1):
        b, c = pts[j], pts[j + 1]
        ab = math.hypot(b[0] - a[0], b[1] - a[1])
        bc = math.hypot(c[0] - b[0], c[1] - b[1])
        ca = math.hypot(a[0] - c[0], a[1] - c[1])
        area2 = abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]))
        if ab * bc * ca > 1e-9:
            kmax = max(kmax, 2.0 * area2 / (ab * bc * ca))
        acc += ab
        a = b
        if acc >= window_m:
            break
    return kmax


def curve_speed_limit(pts, i, S):
    """-> (v_now, d_sharp)。沿前方折点估算"现在允许的最高速度",并返回最近急转点距离。

    - 平滑弯:取前后各至少 curve_tangent_win_m(默认 8m)的弦做三点外接圆曲率,
      避免密集样条点间距不均(3~7m 小段 + 2~4° 噪声转角)把 R 估小、高速上莫名限速;
    - 急转(转角≥15°):外接圆在稀疏长路段上会把半径算得过大,再与保守半径
      R_cap=max(8, 450/θ°) 取较小者;
    - 急弯/小半径(r_eff < curve_sharp_r_m, 默认 30m):再乘额外安全余量
      a_lat × curve_sharp_a_scale(默认 0.55) 且刹车距离按 curve_sharp_brake_scale
      (默认 0.65) 折算 —— 带 22t 挂车实测 88° 小弯(R≈13m)以 26km/h 进弯会侧翻,
      而 18km/h 侧向加速度仅 1.8m/s² 安全;必须在进弯前就压到安全速度;
    - 每个弯点允许速度 v_c 再按刹车距离反推当前允许速度 sqrt(v_c² + 2·a_brake·d)。"""
    a_lat = S["a_lat_max_mps2"]
    a_brk = S.get("curve_brake_mps2", 2.0)
    horizon = S.get("curve_lookahead_m", 120.0)
    win = S.get("curve_tangent_win_m", 8.0)
    sharp_r = S.get("curve_sharp_r_m", 30.0)
    sharp_a = S.get("curve_sharp_a_scale", 0.45)
    sharp_brk = S.get("curve_sharp_brake_scale", 0.55)
    n = len(pts)
    if n < i + 2:
        return INF, None
    # 累积弧长(相对 pts[i])
    cum = [0.0] * (n - i)
    for k in range(i + 1, n):
        cum[k - i] = cum[k - i - 1] + math.hypot(pts[k][0] - pts[k - 1][0],
                                                  pts[k][1] - pts[k - 1][1])
    best = INF
    d_sharp = None
    for j in range(i + 1, n - 1):
        acc = cum[j - i]
        if acc > horizon + win:
            break
        # 前后各取至少 win 米弦长的点,平滑短段噪声
        pidx = j - 1
        while pidx > i and (cum[j - i] - cum[pidx - i]) < win:
            pidx -= 1
        nidx = j + 1
        while nidx < n - 1 and (cum[nidx - i] - cum[j - i]) < win:
            nidx += 1
        prev, cur, nxt = pts[pidx], pts[j], pts[nidx]
        ax, az = cur[0] - prev[0], cur[1] - prev[1]
        bx, bz = nxt[0] - cur[0], nxt[1] - cur[1]
        la, lb = math.hypot(ax, az), math.hypot(bx, bz)
        if la <= 1e-6 or lb <= 1e-6:
            continue
        cosang = max(-1.0, min(1.0, (ax * bx + az * bz) / (la * lb)))
        ang_deg = math.degrees(math.acos(cosang))
        ca = math.hypot(nxt[0] - prev[0], nxt[1] - prev[1])
        area2 = abs(ax * bz - az * bx)
        r_circ = (la * lb * ca / (2.0 * area2)) if area2 > 1e-6 else INF
        r_eff = r_circ
        is_sharp = False
        if ang_deg >= 15.0:
            r_cap = max(8.0, 450.0 / ang_deg)
            r_eff = min(r_eff, r_cap)
            is_sharp = True
        if r_eff < sharp_r:
            is_sharp = True
        if is_sharp and (d_sharp is None or acc < d_sharp):
            d_sharp = acc
        if r_eff < 1e5:
            if is_sharp:
                v_c = math.sqrt(a_lat * sharp_a * r_eff)
                v_now = math.sqrt(v_c * v_c + 2.0 * a_brk * sharp_brk * acc)
            else:
                v_c = math.sqrt(a_lat * r_eff)
                v_now = math.sqrt(v_c * v_c + 2.0 * a_brk * acc)
            if v_now < best:
                best = v_now
    return best, d_sharp


def pure_pursuit(x, z, heading, px, pz, st):
    """-> (归一化转向, 曲率)。曲率>0 = 右弯;输入正=左转,故 sign 默认 -1。"""
    _lon, lat = to_ego(x, z, heading, px, pz)
    dx, dz = px - x, pz - z
    L2 = dx * dx + dz * dz
    if L2 < 1e-6:
        return 0.0, 0.0
    kappa = 2.0 * lat / L2
    delta = math.atan(kappa * st["wheelbase_m"])
    steer = st["sign"] * st["scale"] * delta / st["max_steer_rad"]
    return clamp(steer, -1.0, 1.0), kappa


# ------------------------------ 红绿灯 / 道闸 ------------------------------
def light_speed_limit(sems, x, z, heading, cfg):
    """-> (限速 m/s 或 INF, 说明)。保守策略:宁误停不闯红灯。"""
    if not cfg["enabled"]:
        return INF, None
    ofx, ofz = heading_forward_xz(heading)
    best, why = INF, None
    for s in sems:
        lon, lat = to_ego(x, z, heading, s["x"], s["z"])
        if lon <= 0.0 or lon > cfg["horizon_m"]:
            continue
        if abs(lat) > cfg["lateral_m"]:
            continue
        if cfg["facing_filter"]:
            sfx, sfz = quat_forward_xz(s["q"])
            n1 = math.hypot(ofx, ofz) or 1.0
            n2 = math.hypot(sfx, sfz) or 1.0
            if (ofx * sfx + ofz * sfz) / (n1 * n2) > cfg["facing_dot"]:
                continue

        stop, label = False, None
        if s["type"] == TYPE_LIGHT:
            state = s["state"]
            if state == LIGHT_GREEN:
                continue
            if state in (LIGHT_OFF, LIGHT_SLEEP):
                if cfg["stop_on_sleep"]:
                    stop, label = True, "黄闪/熄灭"
                else:
                    v = cfg["sleep_speed_mps"]
                    if v < best:
                        best, why = v, "黄闪/熄灭 减速"
                    continue
            is_red = (state == LIGHT_RED
                      or (state == LIGHT_O2R and cfg["orange_to_red_is_red"])
                      or (state == LIGHT_O2G and cfg["orange_to_green_is_red"]))
            if not is_red:
                continue
            stop, label = True, "红灯"
        elif s["type"] == TYPE_GATE:
            if s["state"] == GATE_OPEN:
                continue
            stop, label = True, "道闸未开"
        else:
            continue

        if stop:
            d = lon - cfg["stop_margin_m"]
            v = 0.0 if d <= 0.0 else math.sqrt(2.0 * cfg["comfort_decel_mps2"] * d)
            if v < best:
                best, why = v, "%s %.0fm" % (label, lon)
    return best, why


# ------------------------------ 跟车 ------------------------------
def _same_level(ego_y, p, cfg):
    """高度过滤:高架桥/立交/下穿道上,平面 (x,z) 重合但高度差几米的车不是同一层,
    不能当本车道前车(实测在桥上被桥下 7.6m 的车误判成前车,停着不走)。
    任一方没有 y 数据时不过滤;高差 <= cfg.level_tol_m 视为同层。"""
    if ego_y is None:
        return True
    py = p.get("y")
    if py is None:
        return True
    try:
        return abs(float(py) - float(ego_y)) <= float(cfg.get("level_tol_m", 3.0))
    except (TypeError, ValueError):
        return True


def follow_speed_limit(traffic, x, z, heading, speed, cfg, lane_offset=0.0, ego_y=None):
    """-> (限速 m/s 或 INF, 说明, 净间距 m 或 None)。

    车头与它的每个挂车都当作独立矩形逐个算,**取最靠后的那个后保险杠**。
    否则前方是"牵引车+挂车"时,只算车头会把净间距高估一整个挂车长度。
    lane_offset: 本车所处车道的中心在车体系里的横向位置(右为正)。默认 0;
    超车时由 plan 传入目标车道相对车体的位置,避免把原车道的慢车当成前车。
    ego_y: 本车高度(游戏 Y 轴),用于过滤高架桥下/上层的车。"""
    if not cfg["enabled"]:
        return INF, None, None
    ofx, ofz = heading_forward_xz(heading)
    onorm = math.hypot(ofx, ofz) or 1.0
    lead, lead_gap = None, INF
    for t in traffic:
        parts = [t] + list(t.get("trailers") or ())
        for p in parts:
            if not _same_level(ego_y, p, cfg):
                continue
            lon, lat = to_ego(x, z, heading, p["x"], p["z"])
            if lon <= 0.0 or lon > cfg["horizon_m"]:
                continue
            if abs(lat - lane_offset) > cfg["lane_half_width_m"]:
                continue
            tfx, tfz = quat_forward_xz(p["q"])
            tnorm = math.hypot(tfx, tfz) or 1.0
            if (ofx * tfx + ofz * tfz) / (onorm * tnorm) < cfg["same_dir_dot"]:
                continue                  # 对向车/横穿车,忽略
            gap = lon - cfg["ego_front_m"] - p["len"] * 0.5
            if gap < lead_gap:
                lead, lead_gap = t, gap   # 速度取所属车头,不是挂车
    if lead is None:
        return INF, None, None
    return _follow_target(lead, lead_gap, speed, cfg)


def _follow_target(lead, lead_gap, speed, cfg):
    """由前车净间距算跟车限速:舒适跟车 + 刹车距离硬上限。

    只按 kp_gap*(gap-desired) 线性跟车时,高速下"刚探到停着的车"仍允许远高于
    能刹住的速度(实测 79km/h 在弯道出口才探到事故车流,间距 28m 仍给 45km/h,
    最后紧急制动也没停住)。再加一条 v <= sqrt(2*a_brake*max(0,gap-emergency_gap))
    的刹车距离上限,探到得越晚、限速降得越快。"""
    desired = max(cfg["min_gap_m"], cfg["time_headway_s"] * max(speed, 0.0))
    if lead_gap < cfg["emergency_gap_m"]:
        return 0.0, "前车过近 %.1fm 紧急制动" % lead_gap, lead_gap
    v = max(0.0, lead["speed"] + cfg["kp_gap"] * (lead_gap - desired))
    a_brk = float(cfg.get("a_brake_mps2", 2.5))
    d_stop = max(0.0, lead_gap - cfg["emergency_gap_m"])
    v_lead = max(0.0, lead.get("speed", 0.0) or 0.0)
    v_brk = math.sqrt(v_lead * v_lead + 2.0 * a_brk * d_stop)
    why = "跟车 间距%.1fm(期望%.1fm)" % (lead_gap, desired)
    if v_brk < v:
        v = v_brk
        why += " 制动距离"
    return v, why, lead_gap


def follow_speed_limit_route(traffic, pts, i, speed, cfg, lane_offset=0.0, ego_y=None):
    """沿参考路线投影的跟车探测 -> (限速 m/s 或 INF, 说明, 净间距 m 或 None)。

    车体系矩形(lon/lat)在弯道/出口匝道上会把前方弯过去之后的车判成"旁车道",
    要等车头几乎对准才突然发现,间距瞬间从无穷大跳到几十米。这里把每辆前车
    (含挂车)投影到参考路线 pts[i:] 上,沿路线弧长算纵向距离、到路线横向距离
    算车道归属;只要路线前方 horizon_m 内、在本车道走廊内且同向就计入。"""
    if not cfg["enabled"]:
        return INF, None, None
    hz = cfg["horizon_m"]
    n = len(pts)
    sub = [(pts[i][0], pts[i][1], 0.0)]
    acc = 0.0
    prev = pts[i]
    for k in range(i + 1, n):
        cur = pts[k]
        acc += math.hypot(cur[0] - prev[0], cur[1] - prev[1])
        if acc > hz + 2.0:
            break
        sub.append((cur[0], cur[1], acc))
        prev = cur
    if len(sub) < 2:
        return INF, None, None
    half_w = cfg["lane_half_width_m"]
    lead, lead_gap = None, INF
    for t in traffic:
        parts = [t] + list(t.get("trailers") or ())
        for p in parts:
            if not _same_level(ego_y, p, cfg):
                continue
            px, pz = p["x"], p["z"]
            bd, balong, btx, btz = INF, 0.0, 0.0, 0.0
            for k in range(len(sub) - 1):
                ax, az, as_ = sub[k]
                bx, bz, bs = sub[k + 1]
                dx, dz = bx - ax, bz - az
                L2 = dx * dx + dz * dz
                if L2 < 1e-9:
                    continue
                tt = ((px - ax) * dx + (pz - az) * dz) / L2
                tt = 0.0 if tt < 0.0 else (1.0 if tt > 1.0 else tt)
                qx, qz = ax + tt * dx, az + tt * dz
                d = math.hypot(px - qx, pz - qz)
                if d < bd:
                    L = math.sqrt(L2)
                    bd = d
                    balong = as_ + tt * L
                    btx, btz = dx / L, dz / L
            if bd > half_w:
                continue
            if balong <= 0.0 or balong > hz:
                continue
            tfx, tfz = quat_forward_xz(p["q"])
            tnorm = math.hypot(tfx, tfz) or 1.0
            if (tfx * btx + tfz * btz) / tnorm < cfg["same_dir_dot"]:
                continue
            gap = balong - cfg["ego_front_m"] - p["len"] * 0.5
            if gap < lead_gap:
                lead, lead_gap = t, gap
    if lead is None:
        return INF, None, None
    return _follow_target(lead, lead_gap, speed, cfg)


def lead_in_lane(traffic, x, z, heading, cfg, lane_offset=0.0, ego_y=None):
    """-> (前车 dict 或 None, 净间距)。超车判定用:看本车道最近同向前车。"""
    if not traffic:
        return None, None
    ofx, ofz = heading_forward_xz(heading)
    onorm = math.hypot(ofx, ofz) or 1.0
    lead, lead_gap = None, INF
    for t in traffic:
        parts = [t] + list(t.get("trailers") or ())
        for p in parts:
            if not _same_level(ego_y, p, cfg):
                continue
            lon, lat = to_ego(x, z, heading, p["x"], p["z"])
            if lon <= 0.0 or lon > cfg["horizon_m"]:
                continue
            if abs(lat - lane_offset) > cfg["lane_half_width_m"]:
                continue
            tfx, tfz = quat_forward_xz(p["q"])
            tnorm = math.hypot(tfx, tfz) or 1.0
            if (ofx * tfx + ofz * tfz) / (onorm * tnorm) < cfg["same_dir_dot"]:
                continue
            gap = lon - cfg["ego_front_m"] - p["len"] * 0.5
            if gap < lead_gap:
                lead, lead_gap = t, gap
    return lead, (lead_gap if lead is not None else None)


def lane_clearance(traffic, x, z, heading, speed, half_w, center_lat,
                   behind_m, ahead_m, fast_back_m=0.0, closing_mps=3.0,
                   ego_y=None, level_tol_m=3.0):
    """目标车道(中心 center_lat、半宽 half_w,车体系)在 [-behind_m, ahead_m] 内是否无车,
    以及后方 fast_back_m 内是否有同向快车逼近。-> (bool, 原因或 None)。"""
    for t in traffic:
        parts = [t] + list(t.get("trailers") or ())
        for p in parts:
            if not _same_level(ego_y, p, {"level_tol_m": level_tol_m}):
                continue
            lon, lat = to_ego(x, z, heading, p["x"], p["z"])
            if abs(lat - center_lat) > half_w:
                continue
            if -behind_m <= lon <= ahead_m:
                return False, "目标车道有车(纵向%.0fm)" % lon
            if fast_back_m > behind_m and -fast_back_m <= lon < -behind_m:
                spd = t.get("speed", 0.0) or 0.0
                if spd - speed > closing_mps:
                    return False, "后方快车逼近(%.0fm,快%.0fm/s)" % (
                        -lon, spd - speed)
    return True, None


def _smooth01(t):
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    return t * t * (3.0 - 2.0 * t)


def _cum_dist(pts):
    cum = [0.0]
    for k in range(1, len(pts)):
        cum.append(cum[-1] + math.hypot(pts[k][0] - pts[k - 1][0],
                                        pts[k][1] - pts[k - 1][1]))
    return cum


def _shift_polyline(pts, vals):
    """按每个顶点的平均法线直接偏移 vals[i] 米(右正,左负)。
    不用 offset_polyline 的斜接交点:缓弯(转角极小)上偏移量沿路变化时,
    交点会滑移十几米,把路径拧出虚假曲率。这里逐点平移,绝不滑移。"""
    n = len(pts)
    if n < 2:
        return list(pts)
    seg_n = []
    for k in range(n - 1):
        dx, dz = pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1]
        L = math.hypot(dx, dz)
        seg_n.append((-dz / L, dx / L) if L > 1e-9 else (0.0, 0.0))
    out = []
    for k in range(n):
        if k == 0:
            nx, nz = seg_n[0]
        elif k == n - 1:
            nx, nz = seg_n[-1]
        else:
            nx, nz = seg_n[k - 1][0] + seg_n[k][0], seg_n[k - 1][1] + seg_n[k][1]
            ln = math.hypot(nx, nz)
            if ln > 1e-9:
                nx, nz = nx / ln, nz / ln
            else:
                nx, nz = seg_n[k]
        o = vals[k]
        out.append((pts[k][0] + o * nx, pts[k][1] + o * nz) + tuple(pts[k][2:]))
    return out


def _path_samples(pts, step_m, horizon_m):
    """按里程等距重采样折线 -> [(x, z, tx, tz, s)],切线单位化。"""
    cum = _cum_dist(pts)
    total = cum[-1]
    n = int(min(total, horizon_m) / step_m) + 1
    out = []
    j = 0
    for k in range(n):
        s = k * step_m
        while j + 1 < len(pts) - 1 and cum[j + 1] < s:
            j += 1
        seg = cum[j + 1] - cum[j]
        f = 0.0 if seg < 1e-9 else (s - cum[j]) / seg
        f = 0.0 if f < 0.0 else (1.0 if f > 1.0 else f)
        x0, z0 = pts[j][0], pts[j][1]
        x1, z1 = pts[j + 1][0], pts[j + 1][1]
        tx, tz = x1 - x0, z1 - z0
        tl = math.hypot(tx, tz) or 1.0
        out.append((x0 + (x1 - x0) * f, z0 + (z1 - z0) * f, tx / tl, tz / tl, s))
    return out


def trailer_path_check(pts, heading, trailer_heading, tp):
    """运动学挂车路径检查 + 让线补偿(前进,单轴铰接模型)。

    pts 从车当前位置(投影点)起沿基础路径向前。模型:挂车轴(距鞍座 L =
    车长-前悬-后悬)始终被牵引车鞍座拖着走;逐点推演挂车朝向与车尾中心,
    把车厢后两角投影到路径法线上,与 ±lane_half_m 比较得到越界量。
    越界时把牵引车参考线向反方向平滑让线(最多 path_shift_max_m),并把让线
    量按"挂车滞后"提前 lag 米,使牵引车提前靠外走。
    -> {"cut_m": 让线前最大越界(右正/左负,m), "shift_m": 最大让线量(m), "pts": 新路径}
    """
    step = float(tp.get("path_step_m", 1.0))
    horizon = float(tp.get("path_horizon_m", 60.0))
    half_w = float(tp.get("body_half_width_m", 1.25))
    length_m = float(tp.get("length_m", 13.6))
    front_oh = float(tp.get("front_overhang_m", 1.6))
    rear_oh = float(tp.get("rear_overhang_m", 2.5))
    hitch_b = float(tp.get("hitch_behind_m", 3.2))
    lane_half = float(tp.get("lane_half_m", 2.25))
    gain = float(tp.get("path_gain", 0.8))
    shift_max = float(tp.get("path_shift_max_m", 1.5))
    L = max(1.0, length_m - front_oh - rear_oh)
    if len(pts) < 2 or horizon <= 0.0:
        return None
    samples = _path_samples(pts, step, horizon)
    if len(samples) < 3:
        return None
    th = heading if trailer_heading is None else trailer_heading
    tfx, tfz = heading_forward_xz(th)
    p0 = samples[0]
    H0 = (p0[0] - p0[2] * hitch_b, p0[1] - p0[3] * hitch_b)
    A = (H0[0] - tfx * L, H0[1] - tfz * L)
    lag_n = int(round((L + rear_oh) / max(step, 0.1)))
    over = [0.0] * len(samples)
    cut_abs, cut_signed = 0.0, 0.0
    for idx, (px, pz, tx, tz, s) in enumerate(samples):
        Hk = (px - tx * hitch_b, pz - tz * hitch_b)
        vx, vz = Hk[0] - A[0], Hk[1] - A[1]
        d = math.hypot(vx, vz)
        if d < 1e-9:
            ux, uz = tfx, tfz
        else:
            ux, uz = vx / d, vz / d
        A = (Hk[0] - ux * L, Hk[1] - uz * L)
        tfx, tfz = ux, uz
        tailx = A[0] - ux * rear_oh
        tailz = A[1] - uz * rear_oh
        rx, rz = -uz, ux
        j_lo = max(0, idx - lag_n - 10)
        j_hi = min(len(samples) - 1, idx + 2)
        if j_lo > j_hi:
            j_lo = j_hi
        best_j, best_d2 = j_lo, INF
        for j in range(j_lo, j_hi + 1):
            q = samples[j]
            ex, ez = tailx - q[0], tailz - q[1]
            d2 = ex * ex + ez * ez
            if d2 < best_d2:
                best_d2, best_j = d2, j
        q = samples[best_j]
        nx, nz = -q[3], q[2]           # 路径右法线
        lat_r = (tailx + rx * half_w - q[0]) * nx + (tailz + rz * half_w - q[1]) * nz
        lat_l = (tailx - rx * half_w - q[0]) * nx + (tailz - rz * half_w - q[1]) * nz
        ov_r = max(0.0, lat_r - lane_half)
        ov_l = max(0.0, -lane_half - lat_l)
        if ov_r > 0.0 or ov_l > 0.0:
            signed = ov_r - ov_l        # 右越界为正、左越界为负
            over[idx] = -signed         # 让线方向取反
            if abs(signed) > cut_abs:
                cut_abs, cut_signed = abs(signed), signed
    if cut_abs < 1e-3:
        return {"cut_m": 0.0, "shift_m": 0.0, "pts": pts}
    # 让线量按挂车滞后提前:位置 i 处的量取未来 lag 范围内的**同号**最大值,
    # 避免 S 弯反弯处把左右两个方向的让线叠加成尖角。
    lead = [0.0] * len(samples)
    win = lag_n + 4
    for i in range(len(samples)):
        seg = over[i:i + win + 1]
        same = [v for v in seg if v * over[i] > 0.0]
        lead[i] = max(same, key=abs) if same else 0.0
    # 5m 滑动平均平滑,再乘增益并限幅
    kwin = max(1, int(round(5.0 / max(step, 0.1))))
    sm = []
    for i in range(len(lead)):
        lo, hi = max(0, i - kwin), min(len(lead), i + kwin + 1)
        v = sum(lead[lo:hi]) / (hi - lo) * gain
        sm.append(max(-shift_max, min(shift_max, v)))
    # 横向位移的斜率限幅:相邻采样(step 米)让线量变化不超过 max_slope*step,
    # 避免让线本身把路径扭出新曲率(否则 R=15 急弯补偿后更急)。
    max_slope = float(tp.get("path_max_slope", 0.03))
    lim = max_slope * max(step, 0.1)
    for i in range(1, len(sm)):
        sm[i] = max(sm[i - 1] - lim, min(sm[i - 1] + lim, sm[i]))
    for i in range(len(sm) - 2, -1, -1):
        sm[i] = max(sm[i + 1] - lim, min(sm[i + 1] + lim, sm[i]))
    # 在原路径点上按实际弧长取值后再做一次斜率限幅(节点间距不均,不能只限采样数组)
    cum = _cum_dist(pts)
    vals = []
    for k in range(len(pts)):
        s = cum[k]
        f = s / step
        i0 = int(f)
        if i0 >= len(sm) - 1:
            v = sm[-1] if s > 0.0 else 0.0
        else:
            fr = f - i0
            v = sm[i0] * (1.0 - fr) + sm[i0 + 1] * fr
        vals.append(v)
    for k in range(1, len(vals)):
        ds = cum[k] - cum[k - 1]
        d = max_slope * max(ds, 1e-6)
        vals[k] = max(vals[k - 1] - d, min(vals[k - 1] + d, vals[k]))
    for k in range(len(vals) - 2, -1, -1):
        ds = cum[k + 1] - cum[k]
        d = max_slope * max(ds, 1e-6)
        vals[k] = max(vals[k + 1] - d, min(vals[k + 1] + d, vals[k]))
    vals[0] = 0.0                    # 起点不动:车当前在投影点上,保持偏离判断不变
    for k in range(1, len(vals)):
        ds = cum[k] - cum[k - 1]
        d = max_slope * max(ds, 1e-6)
        vals[k] = max(vals[k - 1] - d, min(vals[k - 1] + d, vals[k]))
    shift_m = max(abs(v) for v in vals)
    if shift_m < 1e-3:
        return {"cut_m": cut_signed, "shift_m": 0.0, "pts": pts}
    return {"cut_m": cut_signed, "shift_m": shift_m,
            "pts": _shift_polyline(pts, vals)}


def lane_change_path(pts, cur_off, target_off, ramp_len):
    """把路径横向从 cur_off 平滑过渡到 target_off(右为正),过渡长度 ramp_len(沿路里程)。
    pts[0] 应在车投影点附近;返回新列表,保留第 2 位以后的字段。"""
    if len(pts) < 2 or abs(target_off - cur_off) < 1e-3:
        return list(pts)
    cum = [0.0]
    for k in range(1, len(pts)):
        cum.append(cum[-1] + math.hypot(pts[k][0] - pts[k - 1][0],
                                        pts[k][1] - pts[k - 1][1]))
    vo = [cur_off + (target_off - cur_off) * _smooth01(d / ramp_len) for d in cum]
    seg_off = [0.5 * (vo[k] + vo[k + 1]) for k in range(len(pts) - 1)]
    return _io.offset_polyline(pts, seg_off)


# ------------------------------ 高速超车 ------------------------------
OV_PHASES = {"idle": None, "change_left": "超车变道", "passing": "左侧超越",
             "returning": "超车回原车道"}


class Overtake:
    """条件超车状态机(有状态,由 runtime 持有并在每拍调用 update)。

    idle -> change_left -> passing -> returning -> idle
    只做保守的"左侧超车":条件不满足就不开始;一旦开始变道就完成变道,
    在左车道等到右车道安全才回去。变道几何由 lane_change_path 生成。

    所有横向量都在**本车体系、以基础(右车道)路线中心为 0**:
      e        本车相对基础路线的带符号横向偏移(右正)
      本车在右车道中心      → e=0
      本车在左车道中心      → e=-lane_width
      目标车道中心在本车体系中的横向位置 = target - e
    """

    def __init__(self):
        self.reset()

    def reset(self):
        self.phase = "idle"
        self.t = 0.0
        self.cooldown = 0.0
        self.target = 0.0
        self.why = ""

    def label(self):
        return OV_PHASES.get(self.phase)

    def _ramp_time(self, speed, oc):
        return max(1.2, oc["lane_change_len_m"] / max(speed, 3.0))

    def update(self, x, z, heading, speed, traffic, cfg, lanes, v_free,
               why_light, arriving, d_sharp, e, dt, rear_extra=0.0, ego_y=None):
        """每拍调用 -> (target, 说明)。target=0 表示右车道, -lane_width 表示左车道。
        e: 本车相对基础路线的带符号横向偏移(右正)。"""
        oc = cfg.get("overtake") or {}
        fc = cfg["follow"]
        lw = oc["lane_width_m"]
        self.why = ""
        if self.cooldown > 0.0:
            self.cooldown -= dt
        target = self.target

        if self.phase == "idle":
            target = 0.0
            if self.cooldown > 0.0:
                self.why = "超车冷却中"
                return 0.0, self.why
            if arriving:
                self.why = "接近终点"
                return 0.0, self.why
            if why_light:
                self.why = "前方灯/闸"
                return 0.0, self.why
            if d_sharp is not None and d_sharp < oc.get("sharp_block_m", 100.0):
                self.why = "前方急弯"
                return 0.0, self.why
            li = lanes or {}
            if int(li.get("lanes_now", 0)) < int(oc["min_lanes"]):
                self.why = "本方向不足%d车道" % int(oc["min_lanes"])
                return 0.0, self.why
            if int(li.get("lanes_min", 0)) < int(oc["min_lanes"]):
                self.why = "前方%.0fm内车道减少/路口" % oc["check_ahead_m"]
                return 0.0, self.why
            if speed < oc["min_speed_mps"] or v_free < oc["min_speed_mps"]:
                self.why = "车速未达高速门槛"
                return 0.0, self.why
            lead, gap = lead_in_lane(traffic, x, z, heading, fc, -e, ego_y=ego_y)
            if lead is None or gap is None:
                self.why = "本车道无前车"
                return 0.0, self.why
            if gap > oc["trigger_gap_m"]:
                self.why = "前车距离%.0fm偏大" % gap
                return 0.0, self.why
            if v_free - lead["speed"] < oc["trigger_speed_diff_mps"]:
                self.why = "前车不慢/无超车余量"
                return 0.0, self.why
            center = -lw - e                          # 左车道中心(车体系)
            ok, why = lane_clearance(
                traffic, x, z, heading, speed, oc["clear_half_width_m"], center,
                oc["clear_behind_m"] + rear_extra, oc["clear_ahead_m"],
                oc["fast_back_m"], oc["closing_mps"], ego_y=ego_y)
            if not ok:
                self.why = why
                return 0.0, self.why
            self.phase = "change_left"
            self.t = 0.0
            self.target = -lw
            self.why = "向左变道"
            return self.target, self.why

        if self.phase == "change_left":
            self.target = -lw
            self.t += dt
            if self.t >= self._ramp_time(speed, oc):
                self.phase = "passing"
                self.t = 0.0
            self.why = "向左变道"
            return self.target, self.why

        if self.phase == "passing":
            self.target = -lw
            self.t += dt
            center = -e                               # 右车道中心(车体系)
            ok, _why = lane_clearance(
                traffic, x, z, heading, speed, oc["clear_half_width_m"], center,
                oc["clear_behind_m"] + rear_extra, oc["return_ahead_m"],
                oc["fast_back_m"], oc["closing_mps"])
            timed_out = self.t >= oc["max_pass_s"]
            if ok or timed_out:
                self.phase = "returning"
                self.t = 0.0
                self.target = 0.0
                self.why = "超车超时,回原车道" if (timed_out and not ok) else "右道安全,回原车道"
                return self.target, self.why
            self.why = "左侧超越中"
            return self.target, self.why

        if self.phase == "returning":
            self.target = 0.0
            self.t += dt
            if self.t >= 0.6 * self._ramp_time(speed, oc):
                self.phase = "idle"
                self.t = 0.0
                self.cooldown = oc["cooldown_s"]
            self.why = "返回原车道"
            return self.target, self.why

        self.reset()
        return 0.0, ""


# ------------------------------ 融合 ------------------------------
def stop_line_lon(sems, x, z, heading, cfg):
    """前方需要停车的最近障碍(红灯/未开道闸)的纵向位置,已扣掉停车余量。

    注意:用的是**灯/道闸自身的位置**,不是真正的停止线几何。
    ETS2LA 插件不导出停止线,这是近似,余量由 stop_margin_m 兜。
    """
    if not cfg["enabled"]:
        return None
    best = None
    for s in sems:
        lon, lat = to_ego(x, z, heading, s["x"], s["z"])
        if lon <= 0.0 or lon > cfg["horizon_m"] or abs(lat) > cfg["lateral_m"]:
            continue
        if s["type"] == TYPE_LIGHT:
            st = s["state"]
            if st == LIGHT_GREEN:
                continue
            if st in (LIGHT_OFF, LIGHT_SLEEP) and not cfg["stop_on_sleep"]:
                continue
            if st == LIGHT_O2G and not cfg["orange_to_green_is_red"]:
                continue
            if st == LIGHT_O2R and not cfg["orange_to_red_is_red"]:
                continue
        elif s["type"] == TYPE_GATE:
            if s["state"] == GATE_OPEN:
                continue
        else:
            continue
        pos = lon - cfg["stop_margin_m"]
        if best is None or pos < best:
            best = pos
    return best


def failsafe(state, cfg, tag, **kw):
    """异常工况的安全指令:**不是全松,而是刹停**。

    只有"游戏已暂停"才三轴全零(游戏冻结了,发什么都没意义)。
    其余情况(丢路线/偏离过大/拿不到位姿)如果也全零,车会在高速上空挡滑行,
    这是本包早期版本的一个真实隐患。
    """
    S = cfg["speed"]
    out = {"steer": 0.0, "throttle": 0.0, "brake": 0.0, "v_target": 0.0, "bind": None,
           "off_m": None, "remaining_m": None, "lead_gap_m": None, "failsafe": True,
           "trailer": False, "hitch_deg": None, "overtake": ""}
    out.update(kw)
    out["tag"] = tag
    if state.get("frame.paused") is True:
        return out
    v = state.get("truck.speed", 0.0) or 0.0
    out["brake"] = S["fail_brake"] if abs(v) > 0.5 else S["hold_brake"]
    out["bind"] = "安全停车"
    return out


def _trailer_params(cfg, state):
    """带挂车时对速度/跟车参数的缩放。
    -> (a_lat_scale, gap_add_m, trailer, hitch_deg, trailer_heading)"""
    tr = _io.own_trailers(state)
    if not tr:
        return 1.0, 0.0, False, None, None
    tp = cfg.get("trailer") or {}
    if not tp.get("enabled", True):
        return 1.0, 0.0, False, None, None
    return (float(tp.get("a_lat_scale", 0.65)),
            float(tp.get("follow_gap_add_m", 6.0)),
            True, _io.hitch_angle_deg(state.get("truck.world.placement", [0, 0, 0, 0])[3], tr),
            tr[0]["heading"])


def plan(state, pts, sems, traffic, cfg, mppi=None, overtake=None, lanes=None, dt=None,
         prev_j=None):
    """-> dict(steer, throttle, brake, tag, v_target, bind, off_m, remaining_m, lead_gap_m,
              trailer, hitch_deg, overtake)。
    异常工况一律进入 failsafe(刹停),不是全松。
    带挂车(state 里有已连接的自车 trailer.#.world.placement)时:
      - 横向加速度上限/最高车速按 trailer.a_lat_scale / cap_scale 自动收紧,
        跟车距离按 trailer.follow_gap_add_m 加大(只对纵向,不改变路线几何);
      - 折角 |hitch_deg| > trailer.max_hitch_deg 时按 0.6 倍限速并给提示。
    overtake: control.Overtake 实例(有状态);给定时在高速多车道满足条件时左侧超车,
    返回的 target_off 已体现在 steer/路径里,并在 tag 里标明阶段。
    lanes: io.lanes_ahead 的结果(前方本方向最少车道数),没有则不做超车。"""
    oc_cfg = cfg.get("overtake") or {}
    ctrls = cfg.get("controller") or {}
    mode = ctrls.get("mode", "pure_pursuit")
    oc_on = bool(oc_cfg.get("enabled")) and overtake is not None
    if state.get("frame.paused") is True:
        return failsafe(state, cfg, "游戏已暂停")
    if not pts or len(pts) < 3:
        return failsafe(state, cfg, "路线点不足(检查 map_nodes.json),安全停车")
    place = state.get("truck.world.placement")
    if not place or len(place) < 4:
        return failsafe(state, cfg, "拿不到车位姿,安全停车")

    x, z, heading = place[0], place[2], place[3]
    speed = state.get("truck.speed", 0.0)
    R, S = cfg["route"], cfg["speed"]
    a_lat_scale, gap_add, has_trailer, hitch_deg, trailer_head = _trailer_params(cfg, state)

    # 车道偏移已经在 io.route_points() 里按每段道路的车道数据做好(路口段用 lane_offset_m 兜底)
    pts, approach_off = align_route_to_ego(pts, x, z, heading, R)
    # 稠密轨迹点数远多于节点数(1 个节点间段 ≈ 5~12 点),固定只搜前 search_near 个点会在
    # 路线后半段搜不到自己 → 误报偏离。这里全量搜索(mppi 也用投影后的短切片)。
    # 路线自重叠(园区/公司院内回环)时全量取最近会吸到后面的重复段 → 原地绕圈:
    # 给了 prev_j(上一拍投影段号)时优先在 [prev_j-2, prev_j+window] 的进度窗口里搜,
    # 窗口内找不到(偏离窗口内所有点 > off_route_m)才回退全量搜索。
    j, t, projx, projz, off, remaining = project_on_route(pts, x, z, len(pts))
    if prev_j is not None and 0 <= prev_j < len(pts) - 1:
        win = int(R.get("project_window", 80))
        jw, tw, pxw, pzw, offw, remw = project_on_route(
            pts, x, z, min(len(pts), prev_j + win + 1), start=max(0, prev_j - 2))
        if offw <= R["off_route_m"] and (offw <= off + 1.0 or off > R["off_route_m"]):
            j, t, projx, projz, off, remaining = jw, tw, pxw, pzw, offw, remw
    if approach_off is not None:
        off = approach_off
    at_end = (remaining <= 1e-6 and j >= len(pts) - 2) or \
        (j >= len(pts) - 2 and t >= 0.999)
    if oc_on and (at_end or remaining <= R.get("arrive_m", 60.0)):
        overtake.reset()
    if off > R["off_route_m"] and not (at_end and off <= R.get("arrive_m", 60.0)):
        # 偏航时再看游戏导航剩余距离与缓存路线是否对得上:对不上多半是中途改了导航
        # 但插件没刷新路线缓存(实测在园区改目标后出现,只提示"偏离路线"会误导成路线错)。
        _tag = "偏离路线 %.1fm,安全停车" % off
        _nd = state.get("truck.navigation.distance")
        try:
            _nd = float(_nd) if _nd is not None else None
        except (TypeError, ValueError):
            _nd = None
        if _nd is not None and _nd >= 0.0 and abs(_nd - remaining) > R.get("stale_route_m", 80.0) \
                and abs(_nd - remaining) > 0.30 * max(_nd, remaining, 1.0):
            _tag = ("偏离路线 %.1fm(游戏导航剩余%.0fm,缓存路线%.0fm,疑似导航已改但路线缓存未刷新),安全停车"
                    % (off, _nd, remaining))
        return failsafe(state, cfg, _tag, off_m=off,
                        trailer=has_trailer, hitch_deg=hitch_deg)
    # 路线缓存过期检查:ETS2LA 插件只在"路线项数变化"时才重写 Local\ETS2LARoute。
    # 如果中途改了导航/任务但项数恰好相同(如都是 9 项),共享内存里还是旧路线,
    # 会出现"车头明明朝着游戏导航、缓存却说方向反了 178°"的假象。
    # 用游戏自身的导航剩余距离(truck.navigation.distance)和缓存路线剩余距离对比。
    nav_dist = state.get("truck.navigation.distance")
    if nav_dist is not None and off <= R["off_route_m"]:
        try:
            nav_dist = float(nav_dist)
        except (TypeError, ValueError):
            nav_dist = None
    else:
        nav_dist = None
    if nav_dist is not None and nav_dist >= 0.0:
        # 游戏导航已到终点(nav_dist≈0)而缓存路线还剩一点(插件最后一个节点离终点还有几十米):
        # 这不是缓存过期,而是已经到达——把剩余距离按 0 处理,让终点减速逻辑把车停稳接管。
        if nav_dist <= 5.0 and remaining <= R.get("arrive_m", 60.0) + 150.0:
            remaining = 0.0
        diff = abs(nav_dist - remaining)
        if diff > R.get("stale_route_m", 80.0) and diff > 0.30 * max(nav_dist, remaining, 1.0):
            return failsafe(state, cfg,
                            "导航路线缓存过期(游戏剩余%.0fm,缓存路线%.0fm),请重启游戏刷新插件路线再试" % (nav_dist, remaining),
                            off_m=off, trailer=has_trailer, hitch_deg=hitch_deg)
    # 朝向校验:车头必须大致顺着路线走。朝向反了/被手动调头后,纯跟踪会打满方向原地乱转,
    # 必须直接刹停交还,不能给油。
    # 切线取前方约 6m 的路线方向,而不是紧邻的下一个点——稠密轨迹在节点衔接处可能有
    # 几米长的连接段(方向甚至略微折返),拿它算夹角会误报“方向反了”。
    tx = tz = None
    ax_t, az_t, acc_t = projx, projz, 0.0
    for kk in range(j + 1, len(pts)):
        bx_t, bz_t = pts[kk][0], pts[kk][1]
        sseg = math.hypot(bx_t - ax_t, bz_t - az_t)
        if sseg <= 1e-9:
            continue
        if acc_t + sseg >= 6.0:
            f = (6.0 - acc_t) / sseg
            # 目标点在当前段上的位置,切线必须是从投影点到它的**总位移**
            tx = ax_t + (bx_t - ax_t) * f - projx
            tz = az_t + (bz_t - az_t) * f - projz
            break
        acc_t += sseg
        ax_t, az_t = bx_t, bz_t
    if tx is None and j + 1 < len(pts):
        tx, tz = pts[j + 1][0] - projx, pts[j + 1][1] - projz
    if tx is not None:
        tlen = math.hypot(tx, tz)
        if tlen > 0.3:
            fx, fz = heading_forward_xz(heading)
            fn = math.hypot(fx, fz) or 1.0
            c = max(-1.0, min(1.0, (fx * tx + fz * tz) / (fn * tlen)))
            ang = math.degrees(math.acos(c))
            if ang > R.get("heading_tol_deg", 120.0):
                return failsafe(state, cfg,
                                "车头朝向与路线夹角 %.0f°(方向反了?),安全停车,请接管调头" % ang,
                                off_m=off, trailer=has_trailer, hitch_deg=hitch_deg)
    # 从车的投影点开始重新起算剩余路径,前视/曲率都从投影点往前走
    base_pts = [(projx, projz, remaining)] + list(pts[j + 1:])
    i = 0

    S_eff = dict(S)
    if has_trailer:
        S_eff["a_lat_max_mps2"] = S["a_lat_max_mps2"] * a_lat_scale
        S_eff["cap_mps"] = S["cap_mps"] * float((cfg.get("trailer") or {}).get("cap_scale", 1.0))
        if hitch_deg is not None and abs(hitch_deg) > float((cfg.get("trailer") or {}).get("max_hitch_deg", 60.0)):
            S_eff["cap_mps"] *= 0.6
    v_curve, d_sharp = curve_speed_limit(base_pts, i, S_eff)

    # ---- 超车:先决定目标车道,再据此生成参考路径 ----
    # 不超车时 base_pts 就是原来的右车道路径,行为与旧版完全一致。
    # 横向坐标统一为"车体系里相对基础路线的偏移,右正";车体到基础路线的横向偏移 e
    # 由 to_ego(车, 路线投影点) 取 lat 分量。
    e_now = 0.0
    if oc_on or (lanes is not None):
        # 基础路线在车体处的前方一点(投影点本身),其横向位置即 -e
        e_now = -to_ego(x, z, heading, projx, projz)[1]
    v_free = min(S_eff["cap_mps"], v_curve)
    # 游戏在无导航限速数据时返回 0 或 -1(实测 1.62 返回 -1.0);不能当成 0 m/s 限速,
    # 否则 cands 取最小得到 v_target=0,车会一直停在原地不动。
    nav = state.get("truck.navigation.speed.limit", 0.0)
    if nav is None or nav <= 0.0:
        nav = INF
    if nav != INF:
        # 高速限速可按 limit_scale 上浮(默认 1.1,即 80->88km/h),只对 >= limit_scale_min_mps
        # 的限速生效(市区 50/60 不超速),最终仍受 cap_mps 硬上限约束。
        nav_eff = nav
        if nav >= float(S.get("limit_scale_min_mps", 19.0)):
            nav_eff = nav * float(S.get("limit_scale", 1.0))
        v_nav = nav_eff + S["limit_offset_mps"]
    else:
        v_nav = INF
    v_free = min(v_free, v_nav)
    v_light, why_light = light_speed_limit(sems, x, z, heading, cfg["traffic_light"])
    arriving_now = remaining < R["arrive_m"]
    ov_label = ""
    ov_target = 0.0
    lane_off = 0.0                      # 当前车体相对参考路径的横向偏移(右为正,用于跟车走廊)
    if oc_on:
        rear_extra = float(oc_cfg.get("own_trailer_extra_m", 0.0)) if has_trailer else 0.0
        ov_target, _ov_why = overtake.update(
            x, z, heading, speed, traffic, cfg, lanes, v_free,
            why_light, arriving_now, d_sharp, e_now,
            dt if dt is not None else 1.0, rear_extra=rear_extra,
            ego_y=(place[1] if len(place) >= 3 else None))
        ov_label = overtake.label() or ""
        if ov_label:
            # 当前阶段目标车道中心(相对基础路线,右正):左 -lw,右 0
            tgt_abs = ov_target
            start_abs = e_now                        # 当前车实际所在横向位置
            if abs(tgt_abs - start_abs) > 1e-3:
                ramp = float(oc_cfg["lane_change_len_m"])
                if overtake.phase == "returning":
                    ramp = max(12.0, 0.6 * ramp)
                base_pts = lane_change_path(base_pts, start_abs, tgt_abs, ramp)
            # 车体系里目标车道中心的横向位置 = tgt_abs - e_now(右正),直接用作跟车走廊
            lane_off = tgt_abs - e_now

    pts = base_pts
    # 带挂车:运动学挂车路径检查。沿前方路径推演挂车后轴/车尾轨迹,车尾越出
    # 车道横向范围时把牵引车参考线向弯道外侧平滑让一点(超前于挂车滞后)。
    trailer_cut_m = 0.0
    trailer_shift_m = 0.0
    if has_trailer and (cfg.get("trailer") or {}).get("path_check", True):
        tpc = trailer_path_check(base_pts, heading, trailer_head, cfg.get("trailer") or {})
        if tpc is not None:
            trailer_cut_m = tpc["cut_m"]
            trailer_shift_m = tpc["shift_m"]
            if trailer_shift_m > 0.0:
                pts = tpc["pts"]
    L = R["lookahead_min_m"] + R["lookahead_k_s"] * max(speed, 0.0)
    if d_sharp is not None:
        # 临近急转点缩短前视,减少纯跟踪切内弯压路缘
        L = min(L, max(3.0, 0.35 * d_sharp + 2.0))
    px, pz = lookahead_point(pts, i, L)
    steer, _k = pure_pursuit(x, z, heading, px, pz, cfg["steering"])

    cands = [("硬上限", S_eff["cap_mps"]), ("弯道", v_curve), ("游戏限速", v_nav)]
    if ov_label and overtake.phase in ("passing", "returning"):
        cands.append(("超车加速", S_eff["cap_mps"] + float(oc_cfg.get("speed_boost_mps", 2.5))))
    arriving = remaining < R["arrive_m"]
    if arriving:
        # 终点前先压到 arrive_speed_mps,再按匀减速曲线随剩余距离降到 0,到终点停稳
        d_rem = max(remaining, 0.0)
        v_arr = min(R["arrive_speed_mps"],
                    math.sqrt(2.0 * R.get("arrive_decel_mps2", 1.5) * d_rem))
        cands.append(("终点接近", v_arr))

    if why_light:
        cands.append((why_light, v_light))
    fc_eff = dict(cfg["follow"])
    if gap_add > 0.0:
        fc_eff["min_gap_m"] = fc_eff["min_gap_m"] + gap_add
        fc_eff["emergency_gap_m"] = fc_eff["emergency_gap_m"] + gap_add * 0.5
        fc_eff["horizon_m"] = max(fc_eff["horizon_m"], fc_eff["min_gap_m"] + 40.0)
    ego_y = place[1] if len(place) >= 3 else None
    v_follow, why_follow, gap_follow = follow_speed_limit(
        traffic, x, z, heading, speed, fc_eff, lane_offset=lane_off, ego_y=ego_y)
    # 弯道/匝道上再沿参考路线投影探测一次:车体系矩形会把弯过去之后的前车当旁车道,
    # 取两者更保守的限速(间距按更小的那个)。超车变道时参考线仍是原车道,
    # 投影会把原车道慢车误判成本车道前车,此时只用带 lane_offset 的车体系探测。
    if ov_label and overtake.phase in ("passing", "returning"):
        v_route, why_route, gap_route = INF, None, None
    else:
        v_route, why_route, gap_route = follow_speed_limit_route(
            traffic, pts, i, speed, fc_eff, lane_offset=lane_off, ego_y=ego_y)
    if v_route < v_follow:
        v_follow, why_follow = v_route, why_route
        gap_follow = gap_route
    elif gap_route is not None and (gap_follow is None or gap_route < gap_follow):
        gap_follow = gap_route
    if why_follow:
        cands.append((why_follow, v_follow))

    bind, v_target = min(cands, key=lambda kv: kv[1])
    v_target = max(v_target, 0.0)

    if mppi is not None and mode == "mppi":
        stop_lon = stop_line_lon(sems, x, z, heading, cfg["traffic_light"])
        lead_lon = (gap_follow + cfg["follow"]["ego_front_m"]
                    if gap_follow is not None else None)
        steer, throttle, brake = mppi.step(x, z, heading, speed, pts, i,
                                           v_target, stop_lon, lead_lon)
    else:
        err = v_target - speed
        throttle = clamp(S["kp"] * err, 0.0, S["max_throttle"])
        brake = clamp(-S["kp"] * S["brake_gain"] * err, 0.0, S["max_brake"])
        if v_target < 0.5 and speed < 0.5:
            steer, throttle, brake = 0.0, 0.0, S["hold_brake"]   # 停稳后回正并保持制动

    tr_note = ""
    if has_trailer:
        tr_note = " | 带挂车"
        if hitch_deg is not None and abs(hitch_deg) > float((cfg.get("trailer") or {}).get("max_hitch_deg", 60.0)):
            tr_note += " 折角%.0f°!" % hitch_deg
        if trailer_shift_m > 0.0:
            tr_note += " 让线%.1fm(挂车越界%.1fm)" % (trailer_shift_m, abs(trailer_cut_m))
        elif abs(trailer_cut_m) > 0.15:
            tr_note += " 挂车越界%.1fm!" % abs(trailer_cut_m)
    ov_note = (" | " + (ov_label or "超车待命")) if oc_on else ""
    tag = "%s | 目标%.0fkm/h | %s%s%s" % (
        ("终点%.0fm 准备接管" % remaining) if arriving else ("循迹 偏离%.1fm" % off),
        v_target * 3.6, bind, ov_note, tr_note)
    return {"steer": steer, "throttle": throttle, "brake": brake,
            "v_target": v_target, "bind": bind, "tag": tag,
            "off_m": off, "remaining_m": remaining, "lead_gap_m": gap_follow,
            "trailer": has_trailer, "hitch_deg": hitch_deg,
            "trailer_cut_m": trailer_cut_m, "trailer_shift_m": trailer_shift_m,
            "overtake": (ov_label or ("待命" if oc_on else "")),
            "overtake_why": ("" if ov_label else (overtake.why if oc_on else "")),
            "route_j": j}
