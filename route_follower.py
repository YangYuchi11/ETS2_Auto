"""
最小的「跟着导航路线走」实现 —— 纯 Python 标准库,零 pip 安装。

============================ 数据流 ============================
  ETS2LA/plugin (MIT DLL)                 TruckTel (MIT DLL)
        │ Local\\ETS2LARoute                    │ HTTP
        │ (uid, dist_to_end, time_to_end)       │ 读: 位姿/车速/限速/暂停
        ▼                                       │ 写: steering/aforward/abackward
   route uid 序列 ──join──► map_nodes.json       ▼
                          (uid -> x,y,z)      控制指令
                              │
                              ▼
                    纯跟踪 pure pursuit → 转向
                    曲率限速 + P 控制   → 油门/刹车

============================ 前置准备 ============================
1) TruckTel:见 minimal_control.py 的说明(已做过就跳过)。
2) ETS2LA/plugin:提供 Local\\ETS2LARoute 共享内存。
   https://github.com/ETS2LA/plugin  (MIT,基于 dariowouters/ts-extra-utilities)
   注意:该仓库【没有 releases】,拿 DLL 的两条路:
     a. 装一次 ETS2LA(它的安装流程会把插件装进游戏),之后不必运行 ETS2LA 主程序
     b. 自己 CMake 编译(仓库带 vendor/scs_sdk,不需要另外下 SDK)
   ⚠️ 它靠内存特征码定位引擎结构,游戏版本(1.62)对不对得上必须实测。
3) map_nodes.json:uid -> 世界坐标。两条路任选:
     a. 【不用编译】truckermudgeon/maps 的 parser 一次性导出:
          npx parser -i <游戏目录> -o <输出目录>
        再把其中的 Node 列表转成本文件要的格式(见下)。
     b. 【最少总依赖】fork ETS2LA/plugin,在路线导出里把 node->coords 一起写出来
        (node_item_t 第一个字段就是 int3_t coords),这样连地图文件都不用解析。
        走这条路要把 COORD_SCALE 标定成定点整数的换算系数。

   本文件接受的 map_nodes.json 格式(三种都认):
     {"4712345": [x, y, z], ...}
     {"4712345": {"x": .., "y": .., "z": ..}, ...}
     [{"uid": 4712345, "x": .., "y": .., "z": ..}, ...]
   key 支持十进制或 base36(maps 的 demo 数据用 base36)。

============================ 用法 ============================
  python route_follower.py selftest   # 不接游戏,自检几何与控制数学(建议先跑)
  python route_follower.py            # 实际运行,F8 开关,F9 退出

============================ 坐标系(已核实) ============================
 TruckTel doc/api.md:
   world: X 向东, Y 向上, Z 向南
   truck.world.placement = [x, y, z, heading, pitch, roll]
   heading ∈ [0,1) 对应 [0,360°),从上方看逆时针;0=北, 0.25=西, 0.5=南, 0.75=东
   truck.input.steering ∈ <-1,1>,逆时针为正(即正=左转)
 由此: forward = (-sinθ, -cosθ),  right = (cosθ, -sinθ),  θ = heading*2π

============================ 必须标定/注意 ============================
* STEER_SIGN / STEER_SCALE:语义转向轴的量程和正负号 SCS 没有文档,必须实测。
  先用 minimal_control.py calibrate 确认,再改这里。
* COORD_SCALE:只有走「fork 插件导出 int32 定点坐标」那条路才需要改。
* WHEELBASE / MAX_STEER_RAD / A_LAT_MAX:先按默认试,牵挂车后 A_LAT_MAX 要调小。
* 院内/渡口/路口内游戏 GPS 与路线可能不可用;终点前 ARRIVE_M 米会主动降速并提示接管。
* 未接真实游戏端到端测试过。先空旷场地、低速、短途。单机使用。
"""

import ctypes
import json
import math
import mmap
import os
import struct
import sys
import time
import urllib.error
import urllib.request

# ----------------------------- 配置 -----------------------------
BASE = "http://127.0.0.1:8080"      # TruckTel 端口,见它的 config.yaml
TICK_HZ = 10
HTTP_TIMEOUT = 0.5

ROUTE_MMAP = r"Local\ETS2LARoute"
ROUTE_ITEM = struct.Struct("<qff")   # uid(int64), dist_to_end(m), time_to_end(s)
ROUTE_COUNT = 6000
ROUTE_SIZE = ROUTE_ITEM.size * ROUTE_COUNT      # 96000。README 里的 80_000 是笔误

MAP_JSON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "map_nodes.json")
COORD_SCALE = 1.0        # 定点坐标换算系数;用 parser 导出的浮点坐标就保持 1.0

LOOKAHEAD_MIN = 6.0      # m,最小前视距离
LOOKAHEAD_K = 0.7        # s,前视距离随速度增长:L = LOOKAHEAD_MIN + LOOKAHEAD_K * v
SEARCH_NEAR = 60         # 只在前 N 个路线点里找最近点(路线本身是有序的)
CURVE_WINDOW_M = 45.0    # 往前看多少米算最大曲率(用于限速)

WHEELBASE = 4.0          # m,牵引车轴距
MAX_STEER_RAD = 0.6      # rad,满舵对应的车轮转角
STEER_SIGN = -1.0        # 右转为正曲率,而输入正=左转,所以取负。实测确认!
STEER_SCALE = 1.0        # 语义轴量程标定后改这里

A_LAT_MAX = 2.5          # m/s^2,可接受横向加速度(带挂车调小)
SPEED_CAP = 22.0         # m/s ≈ 79 km/h,硬上限
KP_SPEED = 0.10
MAX_THROTTLE = 0.5
MAX_BRAKE = 1.0

OFF_ROUTE_M = 25.0       # 离路线超过这个距离就交还控制权
ARRIVE_M = 60.0          # 距终点多少米开始降速+提示接管
ARRIVE_SPEED = 8.0       # m/s
SEND_DEADBAND = 0.01

VK_F8, VK_F9 = 0x77, 0x78
AXES = ("steering", "aforward", "abackward")


# ----------------------------- HTTP -----------------------------
def _get(path):
    try:
        with urllib.request.urlopen(BASE + path, timeout=HTTP_TIMEOUT) as r:
            return json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError, TimeoutError):
        return None


def read_state():
    """一次拿 truck.*,再单独拿 frame.paused(它不在 truck 前缀下)。"""
    s = _get("/api/rest/flat/truck")
    if s is None:
        return None
    s["frame.paused"] = _get("/api/rest/single/frame/paused")
    return s


def set_axis(name, value):
    return _get("/api/rest/input/set/%s/%.5f" % (name, value)) is True


def neutral():
    for a in AXES:
        set_axis(a, 0.0)


# ----------------------------- 路线 -----------------------------
_route_mmap = None


def read_route():
    """读导航路线,返回 [(uid, dist_to_end, time_to_end), ...],已过滤空槽。

    注意:插件只在【路线项数变化时】重写这块内存,不是每帧刷新。
    """
    global _route_mmap
    try:
        if _route_mmap is None:
            _route_mmap = mmap.mmap(-1, ROUTE_SIZE, ROUTE_MMAP, access=mmap.ACCESS_READ)
        _route_mmap.seek(0)
        raw = _route_mmap.read(ROUTE_SIZE)
    except (OSError, ValueError):
        if _route_mmap is not None:
            try:
                _route_mmap.close()
            except Exception:
                pass
            _route_mmap = None
        return []
    out = []
    for i in range(ROUTE_COUNT):
        uid, dist, t = ROUTE_ITEM.unpack_from(raw, i * ROUTE_ITEM.size)
        if uid == 0:
            continue
        out.append((uid, dist, t))
    return out


def load_map(path):
    """uid(int) -> (x, y, z)。兼容 dict / list、十进制 / base36 key。"""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    def as_key(k):
        if isinstance(k, int):
            return k
        try:
            return int(k)
        except ValueError:
            return int(k, 36)

    def as_xyz(v):
        if isinstance(v, dict):
            return (float(v["x"]), float(v["y"]), float(v["z"]))
        return (float(v[0]), float(v[1]), float(v[2]))

    table = {}
    if isinstance(data, dict):
        it = data.items()
    else:
        it = ((r["uid"], r) for r in data)
    for k, v in it:
        x, y, z = as_xyz(v)
        table[as_key(k)] = (x * COORD_SCALE, y * COORD_SCALE, z * COORD_SCALE)
    return table


def route_points(route, table):
    """把 uid 序列换成坐标序列,顺带保留 dist_to_end。查不到的点跳过。"""
    pts = []
    for uid, dist, _t in route:
        p = table.get(uid)
        if p is not None:
            pts.append((p[0], p[2], dist))   # 只用水平面 (x, z)
    return pts


# ----------------------------- 几何 -----------------------------
def nearest_index(pts, x, z, limit=SEARCH_NEAR):
    best, best_d2 = 0, float("inf")
    for i in range(min(limit, len(pts))):
        dx, dz = pts[i][0] - x, pts[i][1] - z
        d2 = dx * dx + dz * dz
        if d2 < best_d2:
            best, best_d2 = i, d2
    return best, math.sqrt(best_d2)


def lookahead_point(pts, i, L):
    """从第 i 点沿路线往前走 L 米,返回插值出的前视点。"""
    acc = 0.0
    ax, az = pts[i][0], pts[i][1]
    for j in range(i + 1, len(pts)):
        bx, bz = pts[j][0], pts[j][1]
        seg = math.hypot(bx - ax, bz - az)
        if seg > 1e-6 and acc + seg >= L:
            t = (L - acc) / seg
            return ax + (bx - ax) * t, az + (bz - az) * t
        acc += seg
        ax, az = bx, bz
    return pts[-1][0], pts[-1][1]      # 路线不够长就用终点


def max_curvature_ahead(pts, i, window_m=CURVE_WINDOW_M):
    """用相邻三点的外接圆估曲率,取前 window_m 米内最大值(用于限速)。"""
    kmax, acc = 0.0, 0.0
    a = pts[i]
    for j in range(i + 1, len(pts) - 1):
        b, c = pts[j], pts[j + 1]
        ab = math.hypot(b[0] - a[0], b[1] - a[1])
        bc = math.hypot(c[0] - b[0], c[1] - b[1])
        ca = math.hypot(a[0] - c[0], a[1] - c[1])
        area2 = abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]))
        if ab * bc * ca > 1e-9:
            kmax = max(kmax, 2.0 * area2 / (ab * bc * ca))   # κ = 4*Area/(abc)
        acc += ab
        a = b
        if acc >= window_m:
            break
    return kmax


def pure_pursuit(x, z, heading, px, pz):
    """返回 (归一化转向, 曲率)。曲率>0 = 右弯。"""
    th = heading * 2.0 * math.pi
    s, c = math.sin(th), math.cos(th)
    dx, dz = px - x, pz - z
    lat = dx * c - dz * s          # right = (cosθ, -sinθ),正 = 目标在右侧
    L2 = dx * dx + dz * dz
    if L2 < 1e-6:
        return 0.0, 0.0
    kappa = 2.0 * lat / L2
    delta = math.atan(kappa * WHEELBASE)
    steer = STEER_SIGN * STEER_SCALE * delta / MAX_STEER_RAD
    return clamp(steer, -1.0, 1.0), kappa


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


# ----------------------------- 控制 -----------------------------
def compute(s, pts):
    """返回 (steer, throttle, brake, 状态字符串)。任何异常工况都返回零指令。"""
    if not pts or len(pts) < 3:
        return 0.0, 0.0, 0.0, "路线点不足(检查 map_nodes.json 覆盖)"
    if s.get("frame.paused") is True:
        return 0.0, 0.0, 0.0, "游戏已暂停"

    place = s.get("truck.world.placement")
    if not place or len(place) < 4:
        return 0.0, 0.0, 0.0, "拿不到车位姿"
    x, _y, z, heading = place[0], place[1], place[2], place[3]
    speed = s.get("truck.speed", 0.0)

    i, off = nearest_index(pts, x, z)
    if off > OFF_ROUTE_M:
        return 0.0, 0.0, 0.0, "偏离路线 %.1fm,交还控制" % off

    L = LOOKAHEAD_MIN + LOOKAHEAD_K * max(speed, 0.0)
    px, pz = lookahead_point(pts, i, L)
    steer, _k = pure_pursuit(x, z, heading, px, pz)

    kmax = max_curvature_ahead(pts, i)
    v_curve = math.sqrt(A_LAT_MAX / kmax) if kmax > 1e-6 else SPEED_CAP
    limit = s.get("truck.navigation.speed.limit", 0.0) or SPEED_CAP
    v_target = min(SPEED_CAP, v_curve, limit)

    remaining = pts[i][2]
    arriving = remaining < ARRIVE_M
    if arriving:
        v_target = min(v_target, ARRIVE_SPEED)

    err = v_target - speed
    throttle = clamp(KP_SPEED * err, 0.0, MAX_THROTTLE)
    brake = clamp(-KP_SPEED * err * 2.0, 0.0, MAX_BRAKE)

    tag = "终点 %.0fm,准备人工接管" % remaining if arriving else "循迹中 偏离%.1fm" % off
    return steer, throttle, brake, "%s 目标%.0fkm/h" % (tag, v_target * 3.6)


# ----------------------------- 热键 -----------------------------
_user32 = ctypes.windll.user32
_user32.GetAsyncKeyState.restype = ctypes.c_short


class Edge:
    def __init__(self, vk):
        self.vk, self.prev = vk, False

    def fired(self):
        now = bool(_user32.GetAsyncKeyState(self.vk) & 0x8000)
        f = now and not self.prev
        self.prev = now
        return f


# ----------------------------- 主循环 -----------------------------
def run():
    if _get("/api/rest/input/list") is None:
        print("连不上 TruckTel (%s)。游戏在跑?插件装了?端口对?" % BASE)
        return 1
    try:
        table = load_map(MAP_JSON)
    except (OSError, ValueError, KeyError) as e:
        print("读不到 map_nodes.json (%s): %s" % (MAP_JSON, e))
        print("先用 truckermudgeon/maps 的 parser 或 TruckLib 导出 uid->坐标。")
        return 1
    print("地图节点 %d 个。F8 开关,F9 退出。" % len(table))

    enabled, fails = False, 0
    toggle, quit_ = Edge(VK_F8), Edge(VK_F9)
    last = {a: None for a in AXES}
    period = 1.0 / TICK_HZ

    try:
        while True:
            t0 = time.perf_counter()
            if quit_.fired():
                break
            if toggle.fired():
                enabled = not enabled
                if not enabled:
                    neutral()
                    last = {a: None for a in AXES}
                print("\n[循迹 %s]" % ("开启" if enabled else "关闭"))

            if enabled:
                s = read_state()
                pts = route_points(read_route(), table)
                if s is None:
                    fails += 1
                    if fails >= 5:
                        print("\n连续读不到遥测,自动关闭。")
                        enabled, fails = False, 0
                        neutral()
                        last = {a: None for a in AXES}
                else:
                    fails = 0
                    steer, throttle, brake, tag = compute(s, pts)
                    cmd = {"steering": steer, "aforward": throttle, "abackward": brake}
                    for a, v in cmd.items():
                        if last[a] is None or abs(v - last[a]) > SEND_DEADBAND:
                            if set_axis(a, v):
                                last[a] = v
                    print("\r%-52s 实际%5.1fkm/h 转向%+0.2f" % (
                        tag, s.get("truck.speed", 0.0) * 3.6,
                        s.get("truck.effective.steering", 0.0)), end="", flush=True)

            time.sleep(max(0.0, period - (time.perf_counter() - t0)))
    except KeyboardInterrupt:
        pass
    finally:
        neutral()
        if _route_mmap is not None:
            try:
                _route_mmap.close()
            except Exception:
                pass
        print("\n已归零三轴,退出。")
    return 0


# ----------------------------- 自检 -----------------------------
def selftest():
    """不接游戏,验证几何与控制数学。"""
    ok = True

    def check(label, cond, extra=""):
        nonlocal ok
        ok = ok and bool(cond)
        print("%-46s %s %s" % (label, "PASS" if cond else "FAIL", extra))

    # heading 约定:0=北(-Z), 0.25=西(-X), 0.5=南(+Z), 0.75=东(+X)
    # 朝北行驶,目标正前方 -> 转向应为 0
    st, k = pure_pursuit(0, 0, 0.0, 0, -20)
    check("朝北/目标正北: 不转向", abs(st) < 1e-6, "steer=%.4f" % st)

    # 朝北,目标在东侧(+X) = 右弯 -> 曲率>0, 转向<0(输入正=左转)
    st, k = pure_pursuit(0, 0, 0.0, 10, -20)
    check("右弯: 曲率为正", k > 0, "k=%.4f" % k)
    check("右弯: 转向为负", st < 0, "steer=%.4f" % st)

    # 朝北,目标在西侧(-X) = 左弯 -> 转向>0
    st, k = pure_pursuit(0, 0, 0.0, -10, -20)
    check("左弯: 转向为正", st > 0, "steer=%.4f" % st)

    # 朝东(heading=0.75),目标正东 -> 不转向
    st, k = pure_pursuit(0, 0, 0.75, 20, 0)
    check("朝东/目标正东: 不转向", abs(st) < 1e-6, "steer=%.4f" % st)

    # 朝南(heading=0.5),目标正南 -> 不转向
    st, k = pure_pursuit(0, 0, 0.5, 0, 20)
    check("朝南/目标正南: 不转向", abs(st) < 1e-6, "steer=%.4f" % st)

    # 前视选点:直线上走 L 米
    pts = [(0.0, -float(i), 100.0 - i) for i in range(100)]
    px, pz = lookahead_point(pts, 0, 10.0)
    check("前视选点 10m", abs(pz + 10.0) < 1e-6 and abs(px) < 1e-6, "(%.2f,%.2f)" % (px, pz))

    # 前视选点:落在两段之间要插值
    pts2 = [(0.0, 0.0, 9.0), (0.0, -4.0, 5.0), (0.0, -12.0, 0.0)]
    px, pz = lookahead_point(pts2, 0, 6.0)
    check("前视选点插值", abs(pz + 6.0) < 1e-6, "(%.2f,%.2f)" % (px, pz))

    # 直线曲率 ~0,圆弧曲率 ~1/R
    straight = [(0.0, -float(i), 1000.0 - i) for i in range(60)]
    check("直线最大曲率≈0", max_curvature_ahead(straight, 0) < 1e-6)
    R = 50.0
    arc = [(R * math.sin(i * 0.02), -R * math.cos(i * 0.02), 0.0) for i in range(60)]
    k = max_curvature_ahead(arc, 0)
    check("R=50m 圆弧曲率≈0.02", abs(k - 1.0 / R) < 2e-3, "k=%.5f" % k)

    # compute: 直行工况
    s = {"truck.world.placement": [0, 0, 0, 0.0], "truck.speed": 10.0,
         "truck.navigation.speed.limit": 25.0, "frame.paused": False}
    st, th, br, tag = compute(s, straight)
    check("直行: 不转向", abs(st) < 1e-6, tag)
    check("直行: 给油不刹车", th > 0 and br == 0.0)

    # compute: 暂停必须零指令
    s2 = dict(s, **{"frame.paused": True})
    st, th, br, tag = compute(s2, straight)
    check("暂停: 三轴归零", (st, th, br) == (0.0, 0.0, 0.0), tag)

    # compute: 偏离路线必须零指令
    s3 = dict(s); s3["truck.world.placement"] = [500, 0, 0, 0.0]
    st, th, br, tag = compute(s3, straight)
    check("偏离路线: 三轴归零", (st, th, br) == (0.0, 0.0, 0.0), tag)

    # compute: 终点接近要降速
    near_end = [(0.0, -float(i), 30.0 - i) for i in range(31)]
    st, th, br, tag = compute(s, near_end)
    check("终点接近: 提示接管", "接管" in tag, tag)

    # compute: 路线点不足要零指令
    st, th, br, tag = compute(s, [(0.0, 0.0, 0.0)])
    check("路线点不足: 三轴归零", (st, th, br) == (0.0, 0.0, 0.0), tag)

    print("\n%s" % ("ALL PASS" if ok else "SOME FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        sys.exit(selftest())
    if not sys.platform.startswith("win"):
        print("热键与共享内存用的是 Windows API,只在 Windows 上跑。")
        sys.exit(1)
    sys.exit(run())