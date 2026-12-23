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


def project_on_route(pts, x, z, limit):
    """把车投影到折线的前 limit 个点组成的各线段上。
    -> (seg_j, t, proj_x, proj_z, off_m, remaining_m)

    必须按**线段**算偏离,不能按最近节点算:ETS2LA 导出的路线节点很稀
    (实测相邻节点 35~95m,中间没有点),车走到两节点中间时离最近节点
    可达 30~60m,会误报"偏离路线"刹停。
    """
    n = min(len(pts), limit)
    if n < 1:
        return 0, 0.0, x, z, INF, 0.0
    if n < 2:
        p = pts[0]
        return 0, 0.0, p[0], p[1], math.hypot(p[0] - x, p[1] - z), \
            p[2] if len(p) > 2 else 0.0
    best = None
    for j in range(n - 1):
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

    - 平滑弯:相邻三点外接圆曲率 R_circ;
    - 急转(转角≥15°):外接圆在稀疏长路段上会把半径算得过大(实测 33° 路口被算成
      R≈100m → 允许 57km/h 不减速),再与保守半径 R_cap=max(8,600/θ°) 取较小者;
    - 每个弯点允许速度 v_c 再按刹车距离反推当前允许速度 sqrt(v_c² + 2·a_brake·d),
      提前减速到目标弯速。"""
    a_lat = S["a_lat_max_mps2"]
    a_brk = S.get("curve_brake_mps2", 2.0)
    horizon = S.get("curve_lookahead_m", 120.0)
    best = INF
    d_sharp = None
    acc = 0.0
    prev = pts[i]
    for j in range(i + 1, len(pts)):
        cur = pts[j]
        seg = math.hypot(cur[0] - prev[0], cur[1] - prev[1])
        acc += seg
        if j + 1 < len(pts):
            nxt = pts[j + 1]
            ax, az = cur[0] - prev[0], cur[1] - prev[1]
            bx, bz = nxt[0] - cur[0], nxt[1] - cur[1]
            la, lb = math.hypot(ax, az), math.hypot(bx, bz)
            if la > 1e-6 and lb > 1e-6:
                cosang = max(-1.0, min(1.0, (ax * bx + az * bz) / (la * lb)))
                ang_deg = math.degrees(math.acos(cosang))
                ca = math.hypot(nxt[0] - prev[0], nxt[1] - prev[1])
                area2 = abs(ax * bz - az * bx)
                r_circ = (la * lb * ca / (2.0 * area2)) if area2 > 1e-6 else INF
                r_eff = r_circ
                if ang_deg >= 15.0:
                    r_cap = max(8.0, 450.0 / ang_deg)
                    r_eff = min(r_eff, r_cap)
                    if d_sharp is None or acc < d_sharp:
                        d_sharp = acc
                if r_eff < 1e5:
                    v_c = math.sqrt(a_lat * r_eff)
                    v_now = math.sqrt(v_c * v_c + 2.0 * a_brk * acc)
                    if v_now < best:
                        best = v_now
        prev = cur
        if acc > horizon:
            break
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
def follow_speed_limit(traffic, x, z, heading, speed, cfg):
    """-> (限速 m/s 或 INF, 说明, 净间距 m 或 None)。

    车头与它的每个挂车都当作独立矩形逐个算,**取最靠后的那个后保险杠**。
    否则前方是"牵引车+挂车"时,只算车头会把净间距高估一整个挂车长度。
    """
    if not cfg["enabled"]:
        return INF, None, None
    ofx, ofz = heading_forward_xz(heading)
    onorm = math.hypot(ofx, ofz) or 1.0
    lead, lead_gap = None, INF
    for t in traffic:
        parts = [t] + list(t.get("trailers") or ())
        for p in parts:
            lon, lat = to_ego(x, z, heading, p["x"], p["z"])
            if lon <= 0.0 or lon > cfg["horizon_m"]:
                continue
            if abs(lat) > cfg["lane_half_width_m"]:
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

    desired = max(cfg["min_gap_m"], cfg["time_headway_s"] * max(speed, 0.0))
    if lead_gap < cfg["emergency_gap_m"]:
        return 0.0, "前车过近 %.1fm 紧急制动" % lead_gap, lead_gap
    v = max(0.0, lead["speed"] + cfg["kp_gap"] * (lead_gap - desired))
    return v, "跟车 间距%.1fm(期望%.1fm)" % (lead_gap, desired), lead_gap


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
           "off_m": None, "remaining_m": None, "lead_gap_m": None, "failsafe": True}
    out.update(kw)
    out["tag"] = tag
    if state.get("frame.paused") is True:
        return out
    v = state.get("truck.speed", 0.0) or 0.0
    out["brake"] = S["fail_brake"] if abs(v) > 0.5 else S["hold_brake"]
    out["bind"] = "安全停车"
    return out


def plan(state, pts, sems, traffic, cfg, mppi=None):
    """-> dict(steer, throttle, brake, tag, v_target, bind, off_m, remaining_m, lead_gap_m)。
    异常工况一律进入 failsafe(刹停),不是全松。"""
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

    # 车道偏移已经在 io.route_points() 里按每段道路的车道数据做好(路口段用 lane_offset_m 兜底)
    pts, approach_off = align_route_to_ego(pts, x, z, heading, R)
    # 稠密轨迹点数远多于节点数(1 个节点间段 ≈ 5~12 点),固定只搜前 search_near 个点会在
    # 路线后半段搜不到自己 → 误报偏离。这里全量搜索(mppi 也用投影后的短切片)。
    j, t, projx, projz, off, remaining = project_on_route(pts, x, z, len(pts))
    if approach_off is not None:
        off = approach_off
    at_end = (remaining <= 1e-6 and j >= len(pts) - 2) or \
        (j >= len(pts) - 2 and t >= 0.999)
    if off > R["off_route_m"] and not (at_end and off <= R.get("arrive_m", 60.0)):
        return failsafe(state, cfg, "偏离路线 %.1fm,安全停车" % off, off_m=off)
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
        diff = abs(nav_dist - remaining)
        if diff > R.get("stale_route_m", 80.0) and diff > 0.30 * max(nav_dist, remaining, 1.0):
            return failsafe(state, cfg,
                            "导航路线缓存过期(游戏剩余%.0fm,缓存路线%.0fm),请重启游戏刷新插件路线再试" % (nav_dist, remaining),
                            off_m=off)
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
                                off_m=off)
    # 从车的投影点开始重新起算剩余路径,前视/曲率都从投影点往前走
    pts = [(projx, projz, remaining)] + list(pts[j + 1:])
    i = 0

    v_curve, d_sharp = curve_speed_limit(pts, i, S)
    L = R["lookahead_min_m"] + R["lookahead_k_s"] * max(speed, 0.0)
    if d_sharp is not None:
        # 临近急转点缩短前视,减少纯跟踪切内弯压路缘
        L = min(L, max(3.0, 0.35 * d_sharp + 2.0))
    px, pz = lookahead_point(pts, i, L)
    steer, _k = pure_pursuit(x, z, heading, px, pz, cfg["steering"])
    nav = state.get("truck.navigation.speed.limit", 0.0) or INF
    v_nav = nav + S["limit_offset_mps"] if nav != INF else INF

    cands = [("硬上限", S["cap_mps"]), ("弯道", v_curve), ("游戏限速", v_nav)]
    arriving = remaining < R["arrive_m"]
    if arriving:
        # 终点前先压到 arrive_speed_mps,再按匀减速曲线随剩余距离降到 0,到终点停稳
        d_rem = max(remaining, 0.0)
        v_arr = min(R["arrive_speed_mps"],
                    math.sqrt(2.0 * R.get("arrive_decel_mps2", 1.5) * d_rem))
        cands.append(("终点接近", v_arr))

    v_light, why_light = light_speed_limit(sems, x, z, heading, cfg["traffic_light"])
    if why_light:
        cands.append((why_light, v_light))
    v_follow, why_follow, gap_follow = follow_speed_limit(
        traffic, x, z, heading, speed, cfg["follow"])
    if why_follow:
        cands.append((why_follow, v_follow))

    bind, v_target = min(cands, key=lambda kv: kv[1])
    v_target = max(v_target, 0.0)

    mode = (cfg.get("controller") or {}).get("mode", "pure_pursuit")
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

    tag = "%s | 目标%.0fkm/h | %s" % (
        ("终点%.0fm 准备接管" % remaining) if arriving else ("循迹 偏离%.1fm" % off),
        v_target * 3.6, bind)
    return {"steer": steer, "throttle": throttle, "brake": brake,
            "v_target": v_target, "bind": bind, "tag": tag,
            "off_m": off, "remaining_m": remaining, "lead_gap_m": gap_follow}