"""I/O 层:TruckTel HTTP + ETS2LA 插件共享内存。只用 Python 标准库。

数据来源与结构均已对照源码核实,见 docs/数据来源与核实.md。
"""

import json
import os
import struct
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))

# ---- 共享内存名与结构(对照 ETS2LA/plugin README + src/processing/traffic.cpp)----
MMAP_ROUTE = r"Local\ETS2LARoute"
MMAP_SEMAPHORE = r"Local\ETS2LASemaphore"
MMAP_TRAFFIC = r"Local\ETS2LATraffic"
MMAP_STATUS = r"Local\ETS2LAPluginStatus"

ROUTE_ITEM = struct.Struct("<qff")          # uid, dist_to_end(m), time_to_end(s)
ROUTE_COUNT = 6000
ROUTE_SIZE = ROUTE_ITEM.size * ROUTE_COUNT  # 96000

SEM_ITEM = struct.Struct("<fffhhffffifii")  # x,y,z,cx,cz,qw,qx,qy,qz,type,time,state,id
SEM_COUNT = 40
SEM_SIZE = SEM_ITEM.size * SEM_COUNT        # 1920

VEH_ITEM = struct.Struct("<ffffffffffffhhbb")   # 54 字节
TRAILER_ITEM = struct.Struct("<ffffffffff")     # 40 字节
TRAFFIC_COUNT = 40
TRAFFIC_SIZE = (VEH_ITEM.size + 3 * TRAILER_ITEM.size) * TRAFFIC_COUNT   # 6960

STATUS_SIZE = 6                             # =i?? -> version, steer_overridden, accel_overridden
STATUS_FMT = struct.Struct("<i??")

# ETS2LA 插件的"直接输入"共享内存(对照 ETS2LA/plugin core.hpp InputMemData,static_assert 26 字节):
#   float steering; bool override_steering; double steering_timestamp;      // 0..12
#   float acceleration; bool override_acceleration; double acceleration_timestamp;  // 13..25
# 插件只认 0.2s 内的 timestamp,停写即自动释放。
# 为什么需要它:实测 ETS2 1.62.4.2 上 TruckTel 语义 steering 轴是**数字量**(|v|>=0.01 直接
# 饱和成 ±1,再按固定速率往满舵转),而 ETS2LAPluginInput.steering 是比例量(0.3 -> 0.300)。
MMAP_INPUT = r"Local\ETS2LAPluginInput"
INPUT_SIZE = 26
INPUT_FMT = struct.Struct("<f?df?d")         # = 26 字节,无对齐填充

SECTOR = 512.0        # placement_t::to_global_position(): cx*512 + pos.x

# 红绿灯状态(traffic_light->state)
LIGHT_OFF, LIGHT_O2R, LIGHT_RED, LIGHT_O2G, LIGHT_GREEN, LIGHT_SLEEP = 0, 1, 2, 4, 8, 32
# 道闸状态
GATE_CLOSING, GATE_CLOSED, GATE_OPENING, GATE_OPEN = 0, 1, 2, 3
TYPE_LIGHT, TYPE_GATE = 1, 2


def load_config(path=None):
    with open(path or os.path.join(HERE, "config.json"), encoding="utf-8") as f:
        return json.load(f)


# ------------------------------ 参数校验 ------------------------------
# 单位一律是 config.json 里的原始单位(m/s、m、rad、0-1),不是界面上的 km/h。
# 目的:挡住 0 / 负数 / inf / nan —— 这些值会让控制律除零或产出 NaN 指令。
PARAM_LIMITS = {
    "trucktel.timeout_s": (0.05, 5.0),
    "loop.tick_hz": (2.0, 60.0),
    "loop.send_deadband": (0.0, 0.2),
    "loop.max_read_fails": (1.0, 100.0),
    "map.coord_scale": (1e-3, 1e3),
    "route.lookahead_min_m": (2.0, 40.0),
    "route.lookahead_k_s": (0.0, 3.0),
    "route.search_near": (5.0, 600.0),
    "route.off_route_m": (3.0, 100.0),
    "route.heading_tol_deg": (10.0, 180.0),
    "route.stale_route_m": (20.0, 1000.0),
    "route.lane_offset_m": (-5.0, 5.0),
    "route.arrive_decel_mps2": (0.2, 6.0),
    "refuel.fuel_fraction": (0.01, 0.9),
    "refuel.range_km": (10.0, 800.0),
    "refuel.route_lat_m": (5.0, 200.0),
    "refuel.max_cost_m": (100.0, 100000.0),
    "refuel.replan_s": (0.5, 60.0),
    "route.approach_max_m": (10.0, 1000.0),
    "route.approach_lateral_m": (1.0, 20.0),
    "route.approach_heading_dot": (-1.0, 1.0),
    "route.arrive_m": (10.0, 500.0),
    "route.arrive_speed_mps": (0.0, 15.0),
    "steering.wheelbase_m": (1.0, 12.0),
    "steering.max_steer_rad": (0.1, 1.5),
    "steering.sign": (-1.0, 1.0),
    "steering.scale": (0.1, 5.0),
    "speed.cap_mps": (1.0, 40.0),
    "speed.a_lat_max_mps2": (0.3, 6.0),
    "speed.curve_window_m": (10.0, 200.0),
    "speed.curve_lookahead_m": (10.0, 500.0),
    "speed.curve_brake_mps2": (0.5, 8.0),
    "speed.curve_tangent_win_m": (1.0, 30.0),
    "speed.curve_sharp_r_m": (5.0, 200.0),
    "speed.curve_sharp_a_scale": (0.1, 1.0),
    "speed.curve_sharp_brake_scale": (0.1, 1.0),
    "speed.limit_offset_mps": (-10.0, 10.0),
    "speed.limit_scale": (1.0, 1.3),
    "speed.limit_scale_min_mps": (5.0, 40.0),
    "speed.kp": (0.01, 2.0),
    "speed.brake_gain": (0.1, 10.0),
    "speed.max_throttle": (0.05, 1.0),
    "speed.max_brake": (0.05, 1.0),
    "speed.hold_brake": (0.0, 1.0),
    "speed.fail_brake": (0.05, 1.0),
    "traffic_light.horizon_m": (10.0, 200.0),
    "traffic_light.lateral_m": (1.0, 20.0),
    "traffic_light.stop_margin_m": (0.0, 30.0),
    "traffic_light.comfort_decel_mps2": (0.5, 8.0),
    "traffic_light.sleep_speed_mps": (0.0, 20.0),
    "traffic_light.facing_dot": (-1.0, 1.0),
    "follow.horizon_m": (20.0, 300.0),
    "follow.lane_half_width_m": (0.8, 6.0),
    "follow.time_headway_s": (0.3, 5.0),
    "follow.min_gap_m": (2.0, 50.0),
    "follow.kp_gap": (0.05, 3.0),
    "follow.emergency_gap_m": (1.0, 20.0),
    "follow.a_brake_mps2": (0.5, 8.0),
    "follow.same_dir_dot": (-1.0, 1.0),
    "follow.ego_front_m": (0.0, 10.0),
    "follow.level_tol_m": (0.5, 20.0),
    "takeover.input_steer_threshold": (0.01, 1.0),
    "takeover.input_pedal_threshold": (0.01, 1.0),
    "trailer.a_lat_scale": (0.2, 1.5),
    "trailer.cap_scale": (0.2, 1.5),
    "trailer.follow_gap_add_m": (0.0, 60.0),
    "trailer.max_hitch_deg": (10.0, 170.0),
    "trailer.path_horizon_m": (10.0, 200.0),
    "trailer.path_step_m": (0.25, 5.0),
    "trailer.length_m": (4.0, 30.0),
    "trailer.front_overhang_m": (0.0, 5.0),
    "trailer.rear_overhang_m": (0.0, 8.0),
    "trailer.hitch_behind_m": (0.0, 10.0),
    "trailer.body_half_width_m": (0.8, 2.0),
    "trailer.lane_half_m": (1.2, 5.0),
    "trailer.path_gain": (0.0, 1.5),
    "trailer.path_shift_max_m": (0.0, 4.0),
    "trailer.path_max_slope": (0.005, 0.3),
    "stuck.speed_mps": (0.05, 3.0),
    "stuck.v_target_mps": (0.5, 30.0),
    "stuck.throttle": (0.05, 1.0),
    "stuck.sec": (0.5, 30.0),
    "overtake.lane_width_m": (2.5, 6.0),
    "overtake.min_lanes": (1.0, 6.0),
    "overtake.min_speed_mps": (3.0, 40.0),
    "overtake.trigger_gap_m": (8.0, 150.0),
    "overtake.trigger_speed_diff_mps": (0.1, 15.0),
    "overtake.clear_behind_m": (5.0, 100.0),
    "overtake.clear_ahead_m": (10.0, 200.0),
    "overtake.fast_back_m": (5.0, 200.0),
    "overtake.closing_mps": (0.5, 20.0),
    "overtake.clear_half_width_m": (1.0, 4.0),
    "overtake.lane_change_len_m": (15.0, 300.0),
    "overtake.return_ahead_m": (5.0, 120.0),
    "overtake.speed_boost_mps": (0.0, 10.0),
    "overtake.max_pass_s": (5.0, 180.0),
    "overtake.cooldown_s": (0.0, 120.0),
    "overtake.sharp_block_m": (10.0, 500.0),
    "overtake.check_ahead_m": (20.0, 500.0),
    "overtake.own_trailer_extra_m": (0.0, 40.0),
    "mppi.samples": (8.0, 512.0),
    "mppi.horizon": (4.0, 60.0),
    "mppi.dt_s": (0.05, 0.5),
    "mppi.lambda": (0.05, 50.0),
    "mppi.steer_rate": (0.2, 8.0),
    "mppi.accel_max_mps2": (0.3, 6.0),
    "mppi.brake_max_mps2": (0.5, 12.0),
    "mppi.w_lat": (0.0, 1000.0),
    "mppi.w_head": (0.0, 1000.0),
    "mppi.w_speed": (0.0, 1000.0),
    "mppi.w_progress": (0.0, 1000.0),
    "mppi.w_steer": (0.0, 1000.0),
    "mppi.w_steer_rate": (0.0, 1000.0),
    "mppi.w_accel": (0.0, 1000.0),
    "mppi.w_offroute": (0.0, 1e5),
    "mppi.w_stop": (0.0, 1e5),
    "mppi.w_gap": (0.0, 1e5),
    "mppi.noise_steer": (0.01, 2.0),
    "mppi.noise_accel": (0.01, 2.0),
    "mppi.noise_rho": (0.0, 0.95),
    "mppi.out_smooth": (0.0, 0.95),
    "mppi.mass_kg": (1000.0, 60000.0),
    "mppi.iz_kgm2": (1000.0, 200000.0),
    "mppi.lf_m": (0.3, 8.0),
    "mppi.lr_m": (0.3, 8.0),
    "mppi.cf_n_per_rad": (1000.0, 500000.0),
    "mppi.cr_n_per_rad": (1000.0, 500000.0),
}


def check_param(path, value):
    """-> None 表示可接受,否则返回中文拒绝理由。NaN/Inf 一律拒绝。"""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "不是数字"
    if v != v or v in (float("inf"), float("-inf")):
        return "不能是 NaN 或无穷大"
    if path == "steering.sign" and v not in (-1.0, 1.0):
        return "只能是 -1 或 1"
    lim = PARAM_LIMITS.get(path)
    if lim and not (lim[0] <= v <= lim[1]):
        return "超出允许范围 %g ~ %g" % lim
    return None


def config_problems(cfg):
    """启动时体检:返回 [(点分路径, 理由)],空列表表示没问题。"""
    bad = []
    for path in PARAM_LIMITS:
        cur = cfg
        try:
            for k in path.split("."):
                cur = cur[k]
        except (KeyError, TypeError):
            continue                      # 该项不存在(比如没配 mppi),跳过
        why = check_param(path, cur)
        if why:
            bad.append((path, why))
    return bad


# ------------------------------ TruckTel HTTP ------------------------------
class TruckTel:
    def __init__(self, base, timeout=0.5):
        self.base = base.rstrip("/")
        self.timeout = timeout

    def get(self, path):
        try:
            with urllib.request.urlopen(self.base + path, timeout=self.timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, ValueError, TimeoutError):
            return None

    def inputs(self):
        return self.get("/api/rest/input/list")

    def state(self):
        """truck.* 全量 + frame.paused(后者不在 truck 前缀下,单独取)
        + 本车挂车信息 trailer.#.connected / trailer.#.world.placement(只留这两个字段,别的不拉)。"""
        s = self.get("/api/rest/flat/truck")
        if s is None:
            return None
        s["frame.paused"] = self.get("/api/rest/single/frame/paused")
        tr = self.get("/api/rest/flat/trailer")
        if isinstance(tr, dict):
            for k, v in tr.items():
                if k.endswith(".connected") or k.endswith(".world.placement"):
                    s[k] = v
        return s

    def set_axis(self, name, value):
        return self.get("/api/rest/input/set/%s/%.5f" % (name, value)) is True

    def press(self, name):
        """按一下二进制语义通道(例如 geardrive 挂前进挡)。通道未声明时返回 False。"""
        return self.get("/api/rest/input/press/%s" % name) is True

    def neutral(self):
        for a in ("steering", "aforward", "abackward"):
            self.set_axis(a, 0.0)


# ------------------------------ 共享内存 ------------------------------
# 注意:不能用 Python 的 mmap.mmap(-1, size, name) —— 它在 Windows 上会
# **创建**不存在的命名映射,导致「插件没装」被误判成「读到了全零数据」。
# 这里用 OpenFileMappingW,只打开已存在的映射,不存在就明确失败。
FILE_MAP_READ = 0x0004

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    _k32.OpenFileMappingW.restype = wintypes.HANDLE
    _k32.MapViewOfFile.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                   wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t]
    _k32.MapViewOfFile.restype = ctypes.c_void_p
    _k32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]


class Shared:
    """只读打开命名共享内存。不存在 -> exists() False;尺寸不符 -> read() None。"""

    def __init__(self, name, size):
        self.name, self.size = name, size
        self._h = None
        self._addr = None
        self.last_error = 0

    def exists(self):
        """映射是否已由插件创建(不建立视图,纯探测)。"""
        if os.name != "nt":
            return False
        h = _k32.OpenFileMappingW(FILE_MAP_READ, False, self.name)
        if not h:
            self.last_error = ctypes.get_last_error()
            return False
        _k32.CloseHandle(h)
        return True

    def _open(self):
        h = _k32.OpenFileMappingW(FILE_MAP_READ, False, self.name)
        if not h:
            self.last_error = ctypes.get_last_error()
            return False
        addr = _k32.MapViewOfFile(h, FILE_MAP_READ, 0, 0, self.size)
        if not addr:
            self.last_error = ctypes.get_last_error()
            _k32.CloseHandle(h)
            return False
        self._h, self._addr = h, addr
        return True

    def read(self):
        if os.name != "nt":
            return None
        if self._addr is None and not self._open():
            return None
        try:
            return ctypes.string_at(self._addr, self.size)
        except OSError:
            self.close()
            return None

    def close(self):
        if self._addr is not None:
            _k32.UnmapViewOfFile(self._addr)
            self._addr = None
        if self._h is not None:
            _k32.CloseHandle(self._h)
            self._h = None


FILE_MAP_WRITE = 0x0002


class PluginInput:
    """写 Local\\ETS2LAPluginInput,让 ETS2LA 插件直接覆盖游戏转向(比例量 [-1,1])。

    正 = 左转(与 truck.effective.steering 同号)。只有在 ETS2LA 插件已加载并创建了
    这块共享内存时才能用;不存在 -> exists() False。超时 0.2s 未刷新插件自动松手。
    """

    def __init__(self):
        self.name, self.size = MMAP_INPUT, INPUT_SIZE
        self._h = None
        self._addr = None

    def exists(self):
        if os.name != "nt":
            return False
        h = _k32.OpenFileMappingW(FILE_MAP_WRITE, False, self.name)
        if not h:
            return False
        _k32.CloseHandle(h)
        return True

    def _open(self):
        h = _k32.OpenFileMappingW(FILE_MAP_WRITE, False, self.name)
        if not h:
            return False
        addr = _k32.MapViewOfFile(h, FILE_MAP_WRITE, 0, 0, self.size)
        if not addr:
            _k32.CloseHandle(h)
            return False
        self._h, self._addr = h, addr
        return True

    def _write(self, buf):
        if os.name != "nt":
            return False
        if self._addr is None and not self._open():
            return False
        ctypes.memmove(self._addr, buf, len(buf))
        return True

    def set_steering(self, value, t=None):
        """刷新转向目标。必须在控制循环里每拍调用(插件 0.2s 超时)。"""
        v = max(-1.0, min(1.0, float(value)))
        buf = INPUT_FMT.pack(v, True, t if t is not None else time.time(),
                             0.0, False, 0.0)
        return self._write(buf)

    def set_acceleration(self, value, t=None):
        """acceleration ∈[-1,1],正=油门、负=刹车(本包默认不用,刹车走 TruckTel)。"""
        v = max(-1.0, min(1.0, float(value)))
        buf = INPUT_FMT.pack(0.0, False, 0.0,
                             v, True, t if t is not None else time.time())
        return self._write(buf)

    def release(self):
        """撤销覆盖(转向保持当前角度,不会自动回正)。"""
        return self._write(INPUT_FMT.pack(0.0, False, 0.0, 0.0, False, 0.0))

    def close(self):
        if self._addr is not None:
            _k32.UnmapViewOfFile(self._addr)
            self._addr = None
        if self._h is not None:
            _k32.CloseHandle(self._h)
            self._h = None


def reset_inputs(cfg):
    """把自动驾驶可能残留的输入全部归零:释放 ETS2LA 插件转向覆盖 + TruckTel 三轴置 0。
    强制关闭控制台窗口(X)不会走 finally,_neutral() 来不及执行,最后发的刹车/油门会一直
    留在 TruckTel 语义输入上,表现为"关了自动驾驶手动踩油门没反应"。重开一次上位机
    或运行 reset_inputs.py 即可清除。返回 False 表示连不上 TruckTel。"""
    tt = TruckTel(cfg["trucktel"]["base"], cfg["trucktel"]["timeout_s"])
    if tt.inputs() is None:
        return False
    pin = PluginInput()
    if pin.exists():
        pin.release()
        pin.close()
    tt.neutral()
    return True


def read_route(sh):
    """-> [(uid, dist_to_end, time_to_end)]。插件仅在路线项数变化时重写。"""
    raw = sh.read()
    if raw is None:
        return []
    out = []
    for i in range(ROUTE_COUNT):
        uid, dist, t = ROUTE_ITEM.unpack_from(raw, i * ROUTE_ITEM.size)
        if uid:
            out.append((uid, dist, t))
    return out


def read_semaphores(sh):
    """-> [dict]。**局部坐标需自行转全局**:cx*512+x, cz*512+z。按距车远近排序。"""
    raw = sh.read()
    if raw is None:
        return []
    out = []
    for i in range(SEM_COUNT):
        (x, y, z, cx, cz, qw, qx, qy, qz,
         typ, trem, state, sid) = SEM_ITEM.unpack_from(raw, i * SEM_ITEM.size)
        if typ == 0 and sid == 0 and x == 0.0 and z == 0.0:
            continue
        out.append({
            "x": cx * SECTOR + x, "y": y, "z": cz * SECTOR + z,
            "q": (qw, qx, qy, qz),
            "type": typ, "state": state, "time": trem, "id": sid,
        })
    return out


def read_traffic(sh):
    """-> [dict]。坐标**已是全局**且为车体几何中心(插件用 aabox 算过)。

    每辆车后面紧跟 3 个挂车槽(traffic.cpp:343 `TrafficTrailer{x,y,z,qw,qx,qy,qz,w,h,len}`),
    空槽全零。**必须读挂车**:前方牵引车的挂车比车头更靠近本车,只看车头会把间距算大十几米。
    """
    raw = sh.read()
    if raw is None:
        return []
    stride = VEH_ITEM.size + 3 * TRAILER_ITEM.size
    out = []
    for i in range(TRAFFIC_COUNT):
        base = i * stride
        v = VEH_ITEM.unpack_from(raw, base)
        (x, y, z, qw, qx, qy, qz, w, h, length,
         speed, accel, ntrailer, vid, is_tmp, is_trailer) = v
        if vid == 0 and x == 0.0 and z == 0.0:
            continue
        if is_trailer:
            continue
        trailers = []
        for k in range(3):
            tb = base + VEH_ITEM.size + k * TRAILER_ITEM.size
            (tx, ty, tz, tqw, tqx, tqy, tqz,
             tw, th, tlen) = TRAILER_ITEM.unpack_from(raw, tb)
            if tlen <= 0.0:
                continue
            trailers.append({"x": tx, "y": ty, "z": tz,
                             "q": (tqw, tqx, tqy, tqz), "w": tw, "len": tlen})
        out.append({
            "x": x, "y": y, "z": z, "q": (qw, qx, qy, qz),
            "w": w, "h": h, "len": length,
            "speed": speed, "accel": accel, "id": vid, "is_tmp": bool(is_tmp),
            "trailers": trailers,
        })
    return out


def read_status(sh):
    raw = sh.read()
    if raw is None or len(raw) < STATUS_SIZE:
        return None
    return STATUS_FMT.unpack_from(raw, 0)     # (version, steer_overridden, accel_overridden)


# ------------------------------ 数学 ------------------------------
def quat_rotate(vx, vy, vz, q):
    """用四元数旋转向量。公式与插件 src/prism/common.cpp 一致。"""
    w, x, y, z = q
    x2, y2, z2 = x + x, y + y, z + z
    wx2, wy2, wz2 = w * x2, w * y2, w * z2
    xx2, xy2, xz2 = x * x2, x * y2, x * z2
    yy2, yz2, zz2 = y * y2, y * z2, z * z2
    return (
        vx * (1 - yy2 - zz2) + vy * (xy2 - wz2) + vz * (xz2 + wy2),
        vx * (xy2 + wz2) + vy * (1 - xx2 - zz2) + vz * (yz2 - wx2),
        vx * (xz2 - wy2) + vy * (yz2 + wx2) + vz * (1 - xx2 - yy2),
    )


def quat_forward_xz(q):
    """物体朝向的水平分量。游戏车体系 X 右 / Y 上 / Z 后,故前方为 -Z。"""
    fx, _fy, fz = quat_rotate(0.0, 0.0, -1.0, q)
    return fx, fz


def heading_forward_xz(heading):
    """heading ∈[0,1) 逆时针,0=北。world: X 东 / Y 上 / Z 南。"""
    import math
    th = heading * 2.0 * math.pi
    return -math.sin(th), -math.cos(th)


def to_ego(x, z, heading, tx, tz):
    """把世界点变换到车体系:返回 (纵向 lon, 横向 lat)。lat>0 = 在右侧。"""
    import math
    th = heading * 2.0 * math.pi
    s, c = math.sin(th), math.cos(th)
    dx, dz = tx - x, tz - z
    lon = -dx * s - dz * c
    lat = dx * c - dz * s
    return lon, lat


# ------------------------------ 地图 ------------------------------
def load_map(path, coord_scale=1.0):
    """uid(int) -> (x, y_up, z_south),游戏世界坐标系。

    接受三种格式:key 为十进制或 base36 字符串:
      {"4712345": [x, y, z]}
      {"4712345": {"x": .., "y": .., "z": ..}}
      [{"uid": 4712345, "x": .., "y": .., "z": ..}]
    用 make_map_nodes.py 从 parser 的 europe-nodes.json 生成(它会做轴交换)。
    """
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
            return float(v["x"]), float(v["y"]), float(v["z"])
        return float(v[0]), float(v[1]), float(v[2])

    items = data.items() if isinstance(data, dict) else ((r["uid"], r) for r in data)
    table = {}
    for k, v in items:
        x, y, z = as_xyz(v)
        table[as_key(k)] = (x * coord_scale, y * coord_scale, z * coord_scale)
    return table


def load_lanes(path):
    """读 map_lanes.json: "uidA_uidB" -> [fwd_off, rev_off] -> {(a,b): (fwd, rev)}。"""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    out = {}
    for k, v in data.items():
        try:
            a, b = k.split("_")
            out[(int(a), int(b))] = (float(v[0]), float(v[1]))
        except (ValueError, IndexError, TypeError):
            continue
    return out


def lane_counts_from_offsets(lanes, width=4.5):
    """没有 map_lanes_meta.json 时的兜底:从车道偏移反推每方向车道数。

    -> {(a,b): (nr, nl)}。nr=沿 a→b 方向的车道数,nl=沿 b→a 方向。
    依据 map_lanes 的生成公式 fwd = off + (nr-0.5)*W(off=道路 offset/2,0~3m),
    枚举 nr 使 off 落在合理区间,再要求 rev 也能用同一 off 与整数 nl 解释;
    找不到合理组合(例如反向 offset 的少数路)返回 (1,1) 保守处理。"""
    out = {}
    for k, (fwd, rev) in lanes.items():
        best = None
        for nr in range(0, 9):
            o = fwd - (nr - 0.5) * width
            if o < -0.05 or o > 3.3:
                continue
            nl = int(round((rev - o) / width + 0.5))
            if nl < 0:
                nl = 0
            res = abs(rev - (o + (nl - 0.5) * width))
            score = res + 0.01 * nr + max(0.0, -o)
            if best is None or score < best[0]:
                best = (score, nr, nl)
        out[k] = (best[1], best[2]) if best else (1, 1)
    return out


def load_lane_counts(meta_path, lanes):
    """车道数表:优先读 make_map_lanes.py 写的 map_lanes_meta.json(精确),
    没有就从 map_lanes 偏移推断。"""
    if meta_path and os.path.isfile(meta_path):
        try:
            with open(meta_path, encoding="utf-8") as f:
                data = json.load(f)
            out = {}
            for k, v in data.items():
                a, b = k.split("_")
                out[(int(a), int(b))] = (int(v[0]), int(v[1]))
            if out:
                return out
        except (OSError, ValueError, IndexError, TypeError):
            pass
    return lane_counts_from_offsets(lanes or {})


def lanes_ahead(route, table, counts, x, z, need_m):
    """当前所在路段及前方 need_m 米内,本方向最少有几条车道。
    -> {"lanes_now": int, "lanes_min": int, "ahead_m": float}
    没 counts / 定位不到 / 路段无车道数据 -> lanes_now=0(不允许超车)。"""
    import math
    empty = {"lanes_now": 0, "lanes_min": 0, "ahead_m": 0.0}
    if not counts or not route:
        return empty
    nodes = [(uid, table[uid][0], table[uid][2]) for uid, _d, _t in route if uid in table]
    if len(nodes) < 2:
        return empty
    best = None
    for k in range(len(nodes) - 1):
        ax, az = nodes[k][1], nodes[k][2]
        bx, bz = nodes[k + 1][1], nodes[k + 1][2]
        dx, dz = bx - ax, bz - az
        L2 = dx * dx + dz * dz
        if L2 < 1e-9:
            continue
        t = max(0.0, min(1.0, ((x - ax) * dx + (z - az) * dz) / L2))
        d = math.hypot(x - (ax + t * dx), z - (az + t * dz))
        if best is None or d < best[0]:
            best = (d, k, t)
    if best is None:
        return empty
    _d, k, t = best

    def count_at(i):
        a, b = nodes[i][0], nodes[i + 1][0]
        c = counts.get((a, b))
        if c is not None:
            return c[0]
        c = counts.get((b, a))
        if c is not None:
            return c[1]
        return None

    c0 = count_at(k)
    if c0 is None:
        return empty
    ahead = math.hypot(nodes[k + 1][1] - nodes[k][1], nodes[k + 1][2] - nodes[k][2]) * (1.0 - t)
    lanes_min = c0
    i = k + 1
    while ahead < need_m and i + 1 < len(nodes):
        c = count_at(i)
        lanes_min = min(lanes_min, 0 if c is None else c)
        ahead += math.hypot(nodes[i + 1][1] - nodes[i][1], nodes[i + 1][2] - nodes[i][2])
        i += 1
    return {"lanes_now": c0, "lanes_min": lanes_min, "ahead_m": ahead}


def own_trailers(state):
    """从 TruckTel 扁平状态里取已连接的本车挂车 -> [{'index','x','z','heading'}]。

    TruckTel 键:trailer.<0-9>.connected(bool)、trailer.<0-9>.world.placement
    ([x,y,z,heading,pitch,roll])。没挂车时返回 []。"""
    out = []
    if not state:
        return out
    for k, v in state.items():
        if not (k.startswith("trailer.") and k.endswith(".connected")):
            continue
        if v is not True:
            continue
        idx = k.split(".")[1]
        p = state.get("trailer.%s.world.placement" % idx)
        if isinstance(p, (list, tuple)) and len(p) >= 4:
            out.append({"index": idx, "x": float(p[0]), "z": float(p[2]),
                        "heading": float(p[3])})
    out.sort(key=lambda r: int(r["index"]) if str(r["index"]).isdigit() else 99)
    return out


def hitch_angle_deg(truck_heading, trailers):
    """牵引车航向与第一节挂车航向的夹角(带符号,度;绝对值为折角)。
    无挂车返回 None。"""
    if not trailers:
        return None
    dh = (trailers[0]["heading"] - truck_heading + 0.5) % 1.0 - 0.5
    return dh * 360.0


def load_turns(path):
    """读 map_turns.json: "uidA_uidB" -> [[x,z],...] -> {(a,b): [(x,z),...]}。"""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    out = {}
    for k, v in data.items():
        try:
            a, b = k.split("_")
            out[(int(a), int(b))] = v
        except (ValueError, IndexError, TypeError):
            continue
    return out


def build_lane_adjacency(lanes):
    """node -> [(neighbor, off_node_to_neighbor, off_neighbor_to_node)]。
    用于给"路线首节点在路口/中央隔离带上"时,按车实际驶来的那条路反推它的车道偏移。"""
    adj = {}
    for (a, b), (fwd, rev) in lanes.items():
        adj.setdefault(a, []).append((b, fwd, rev))
        adj.setdefault(b, []).append((a, rev, fwd))
    return adj


def offset_polyline(pts, seg_offsets):
    """把折线各段分别沿各自行驶方向向右平移 seg_offsets[i] 米(可为负=向左),
    顶点取相邻两条平移线的交点(斜接);位移超过 20m 时退回法线平均。
    pts 为 [(x, z, ...)],seg_offsets 长度 = len(pts)-1。保留第 2 位以后字段。"""
    import math
    n = len(pts)
    if n < 2 or len(seg_offsets) < n - 1:
        return list(pts)
    dirs, normals = [], []
    for i in range(n - 1):
        dx = pts[i + 1][0] - pts[i][0]
        dz = pts[i + 1][1] - pts[i][1]
        L = math.hypot(dx, dz)
        if L < 1e-9:
            dirs.append((0.0, 0.0))
            normals.append((0.0, 0.0))
        else:
            d = (dx / L, dz / L)
            dirs.append(d)
            normals.append((-d[1], d[0]))     # 行驶方向的右法线
    out = []
    for i in range(n):
        if i == 0:
            o = seg_offsets[0]
            x = pts[0][0] + o * normals[0][0]
            z = pts[0][1] + o * normals[0][1]
        elif i == n - 1:
            o = seg_offsets[-1]
            x = pts[i][0] + o * normals[-1][0]
            z = pts[i][1] + o * normals[-1][1]
        else:
            o1, o2 = seg_offsets[i - 1], seg_offsets[i]
            d1, d2 = dirs[i - 1], dirs[i]
            p1 = (pts[i - 1][0] + o1 * normals[i - 1][0],
                  pts[i - 1][1] + o1 * normals[i - 1][1])
            p2 = (pts[i][0] + o2 * normals[i][0],
                  pts[i][1] + o2 * normals[i][1])
            den = d1[0] * d2[1] - d1[1] * d2[0]
            x = z = None
            if abs(den) > 1e-6:
                t = ((p2[0] - p1[0]) * d2[1] - (p2[1] - p1[1]) * d2[0]) / den
                ix, iz = p1[0] + t * d1[0], p1[1] + t * d1[1]
                if math.hypot(ix - pts[i][0], iz - pts[i][1]) <= 20.0:
                    x, z = ix, iz
            if x is None:
                x = pts[i][0] + 0.5 * (o1 * normals[i - 1][0] + o2 * normals[i][0])
                z = pts[i][1] + 0.5 * (o1 * normals[i - 1][1] + o2 * normals[i][1])
        out.append((x, z) + tuple(pts[i][2:]))
    return out


def _end_tangent(base, at_end):
    """折线端点处、沿行驶方向的单位切线(跳过 <0.5m 的重复点);取不到返回 None。"""
    import math
    n = len(base)
    if n < 2:
        return None
    if at_end:
        x0, z0 = base[-1][0], base[-1][1]
        rng = range(n - 2, -1, -1)
    else:
        x0, z0 = base[0][0], base[0][1]
        rng = range(1, n)
    for i in rng:
        dx, dz = base[i][0] - x0, base[i][1] - z0
        L = math.hypot(dx, dz)
        if L > 0.5:
            if at_end:
                return -dx / L, -dz / L      # 终点:切线朝行驶方向(从内点指向终点)
            return dx / L, dz / L
    return None


def _lat_from_line(px, pz, qx, qz, tx, tz):
    """点 (px,pz) 相对过 (qx,qz)、单位方向 (tx,tz) 的直线的横向偏移(右正)。"""
    return (px - qx) * (-tz) + (pz - qz) * tx


def _blend_vals(base, o0, o1):
    """沿折线把横向偏移从 o0 平滑(smoothstep)过渡到 o1;返回每个顶点的偏移(len(base))。"""
    import math
    cum = [0.0]
    for i in range(1, len(base)):
        cum.append(cum[-1] + math.hypot(base[i][0] - base[i - 1][0],
                                        base[i][1] - base[i - 1][1]))
    total = cum[-1] or 1.0
    vals = []
    for s in cum:
        t = s / total
        t = t * t * (3.0 - 2.0 * t)
        vals.append(o0 + (o1 - o0) * t)
    return vals


def _shift_by_vals(base, vals):
    """按逐顶点横向偏移(右正)平移折线。顶点法线取相邻两段右法线的角平分线
    (按 1/cos(半转角) 放大,保证横向位移量等于 vals[i])。不用 offset_polyline
    的斜接交点:偏移量沿路变化时,近平行的两段偏移线交点可能跑到十几米外,
    产生往回折的点。"""
    import math
    n = len(base)
    if n < 2:
        return list(base)
    seg_n = []
    for i in range(n - 1):
        dx = base[i + 1][0] - base[i][0]
        dz = base[i + 1][1] - base[i][1]
        L = math.hypot(dx, dz)
        seg_n.append(None if L < 1e-9 else (-dz / L, dx / L))
    out = []
    for i in range(n):
        na = seg_n[i - 1] if i > 0 else None
        nb = seg_n[i] if i < n - 1 else None
        if na is not None and nb is not None:
            nx, nz = na[0] + nb[0], na[1] + nb[1]
            L = math.hypot(nx, nz)
            if L > 1e-6:
                nx, nz = nx / L, nz / L
                c = max(0.3, na[0] * nx + na[1] * nz)
                o = vals[i] / c
            else:
                nx, nz = nb
                o = vals[i]
        elif nb is not None:
            nx, nz = nb
            o = vals[i]
        elif na is not None:
            nx, nz = na
            o = vals[i]
        else:
            nx = nz = o = 0.0
        out.append((base[i][0] + o * nx, base[i][1] + o * nz) + tuple(base[i][2:]))
    return out


def route_points(route, table, lanes=None, fallback_offset=0.0, adj=None, ego=None,
                 turns=None, curves=None):
    """uid 序列 -> [(x, z, dist_to_end)],只取水平面;查不到的 uid 跳过。

    turns(map_turns.json): 路口/内部 prefab 的真实导向线(来自地图 prefab 的
    navCurves 车道曲线,已在本车道中心上),有则整段替换两点直线弦。
    curves(map_roads.json): 弯曲道路的中心线样条(节点位置+朝向的 Hermite 曲线),
    有则替换直线弦并按 lanes 车道数据平移到本方向右车道中心。
    两者合起来就是"真导航轨迹"的稠密点,解决长路段直线弦提前切弯/压路缘。

    没有 turns/curves 的段:给了 lanes(map_lanes.json 的加载结果)时,按每段道路的
    车道数据把直线段平移到本方向右车道中心(查不到的段用 fallback_offset)。

    额外处理:路线首节点若恰好是分隔路的中央隔离带节点(首段查不到道路数据、
    也没有 turns/curves),按 ego=(x,z,heading) 实际驶来的那条路(adj 里与方向一致、
    且车就在附近的入射道路)的车道偏移来摆正首点。"""
    import math
    pts = []
    uids = []
    for uid, dist, _t in route:
        p = table.get(uid)
        if p is not None:
            pts.append((p[0], p[2], dist))
            uids.append(uid)
    if len(pts) < 2:
        return pts

    if turns is not None or curves is not None:
        out = []
        for k in range(len(pts) - 1):
            ax, az, dA = pts[k]
            bx, bz, dB = pts[k + 1]
            ua, ub = uids[k], uids[k + 1]
            geo = turns.get((ua, ub)) if turns is not None else None
            if geo is not None and len(geo) >= 2:
                seg = [(float(g[0]), float(g[1])) for g in geo]
            else:
                off = 0.0
                if lanes is not None:
                    e = lanes.get((ua, ub))
                    if e is not None:
                        off = e[0]
                    else:
                        r = lanes.get((ub, ua))
                        off = r[1] if r is not None else fallback_offset
                crv = None
                rev = False
                if curves is not None:
                    crv = curves.get((ua, ub))
                    if crv is None:
                        crv = curves.get((ub, ua))
                        rev = crv is not None
                if crv is not None and len(crv) >= 2:
                    base = [(float(g[0]), float(g[1]), 0.0) for g in crv]
                    if rev:
                        base.reverse()
                else:
                    base = [(ax, az, 0.0), (bx, bz, 0.0)]
                # 路段两端若接路口导向线,把本段车道偏移接到导向线端点的实际横向位置。
                # 汇入/驶出段(如 fr hw2 exit one lane:主行车道 -2.25、汇入/出口车道 +2.25)
                # 在 map_lanes 里存的是主行车道偏移,而相邻 prefab 导向线走的是汇入/出口
                # 车道;直接按主行车道平移,路段起点/终点会和导向线差 4.5m,衔接吸附后车
                # 先被拽进主车道、到下一路口又拐回汇入车道(实车:汇入口"往右走一下"/
                # 一直走内侧车道)。这里沿路段从入口端偏移平滑过渡到出口端偏移,和游戏
                # prefab 导向线无缝衔接。
                o0 = o1 = off
                if turns is not None:
                    pg = turns.get((uids[k - 1], ua)) if k >= 1 else None
                    t0 = _end_tangent(base, False)
                    if pg is not None and len(pg) >= 2 and t0 is not None:
                        ls = _lat_from_line(pg[-1][0], pg[-1][1], base[0][0], base[0][1],
                                            t0[0], t0[1])
                        if 0.6 <= abs(ls - off) <= 10.0:
                            o0 = ls
                    ng = turns.get((ub, uids[k + 2])) if k + 2 < len(uids) else None
                    t1 = _end_tangent(base, True)
                    if ng is not None and len(ng) >= 2 and t1 is not None:
                        le = _lat_from_line(ng[0][0], ng[0][1], base[-1][0], base[-1][1],
                                            t1[0], t1[1])
                        if 0.6 <= abs(le - off) <= 10.0:
                            o1 = le
                if abs(o0 - o1) > 1e-6:
                    base = _shift_by_vals(base, _blend_vals(base, o0, o1))
                elif abs(o0) > 1e-9 and len(base) >= 2:
                    base = offset_polyline(base, [o0] * (len(base) - 1))
                seg = [(p[0], p[1]) for p in base]
            cum = [0.0]
            for j in range(1, len(seg)):
                cum.append(cum[-1] + math.hypot(seg[j][0] - seg[j - 1][0],
                                                seg[j][1] - seg[j - 1][1]))
            total = cum[-1] or 1.0
            start_j = 0
            if out and len(seg) >= 2:
                gap = math.hypot(seg[0][0] - out[-1][0], seg[0][1] - out[-1][1])
                if gap < 0.05:
                    start_j = 1
                elif gap < 30.0:
                    # 段与段衔接处可能有几米~十几米的错位(道路偏移终点 vs 路口导向线起点,
                    # 多车道单行路右车道偏移可达 11~24m),直接连会形成反向折返段,车会
                    # 顺着折返开出路外。把上一段终点吸附到新段起点,消除折返。
                    out[-1] = (seg[0][0], seg[0][1], out[-1][2])
                    start_j = 1
            for j in range(start_j, len(seg)):
                px, pz = seg[j]
                if j == 0 and out and math.hypot(px - out[-1][0], pz - out[-1][1]) < 0.05:
                    continue
                out.append((px, pz, dA + (dB - dA) * (cum[j] / total)))
        if out:
            out[-1] = (out[-1][0], out[-1][1], pts[-1][2])
        return out

    if lanes is None:
        return pts
    offs = []
    for i in range(len(pts) - 1):
        a, b = uids[i], uids[i + 1]
        e = lanes.get((a, b))
        if e is not None:
            offs.append(e[0])
        else:
            r = lanes.get((b, a))
            offs.append(r[1] if r is not None else fallback_offset)
    out = offset_polyline(pts, offs)

    first_known = lanes.get((uids[0], uids[1])) is not None or \
        lanes.get((uids[1], uids[0])) is not None
    if not first_known and adj and ego is not None and len(ego) >= 3:
        tx, tz, th = ego[0], ego[1], ego[2]
        fx, fz = heading_forward_xz(th)
        fn = math.hypot(fx, fz) or 1.0
        fx, fz = fx / fn, fz / fn
        best = None
        p0x, p0z = pts[0][0], pts[0][1]
        for item in adj.get(uids[0], ()):
            n, _off_out, off_in = item
            pn = table.get(n)
            if pn is None:
                continue
            nx, nz = pn[0], pn[2]
            dx, dz = p0x - nx, p0z - nz
            L = math.hypot(dx, dz)
            if L < 1e-6 or L > 800.0:
                continue
            ux, uz = dx / L, dz / L            # 这条路驶入首节点的方向
            dot = fx * ux + fz * uz
            if dot < 0.5:
                continue
            rx, rz = tx - nx, tz - nz
            along = rx * ux + rz * uz
            if not (L - 80.0 <= along <= L + 40.0):
                continue
            lateral = abs(rx * (-uz) + rz * ux)
            if lateral > 12.0:
                continue
            score = lateral - 5.0 * dot
            if best is None or score < best[0]:
                rx_n, rz_n = -uz, ux             # 驶入方向的右法线
                best = (score, p0x + off_in * rx_n, p0z + off_in * rz_n)
        if best is not None:
            out[0] = (best[1], best[2]) + tuple(out[0][2:])
    return out