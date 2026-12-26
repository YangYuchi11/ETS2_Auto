"""后台运行时:控制循环跑在线程里,控制台和 GUI 共用同一套逻辑。

对外只暴露:
  build(cfg, dry)  -> (Runner, 错误信息或 None)     组装默认 I/O
  Runner.start() / stop() / set_enabled() / emergency_stop()
  Runner.snapshot() -> dict 快照(线程安全)
  Runner.reload_config(cfg)
  Runner.logs      -> deque[(时间字符串, 文本)]

依赖注入:Runner(cfg, tt, readers, table, dry) 里的 tt/readers 可换成假对象,
所以 selftest.py 能在没有游戏的情况下测启停与归零行为。
"""

import collections
import ctypes
import math
import os
import threading
import time
import traceback

import control
import ets2io as io
import mppi as mppi_mod
import recorder as rec_mod
import refuel as refuel_mod


class Readers:
    """把四块共享内存包成无参调用,便于替换成假对象。"""

    def __init__(self):
        self._r = io.Shared(io.MMAP_ROUTE, io.ROUTE_SIZE)
        self._s = io.Shared(io.MMAP_SEMAPHORE, io.SEM_SIZE)
        self._t = io.Shared(io.MMAP_TRAFFIC, io.TRAFFIC_SIZE)
        self._p = io.Shared(io.MMAP_STATUS, io.STATUS_SIZE)

    def route(self):
        return io.read_route(self._r)

    def sems(self):
        return io.read_semaphores(self._s)

    def traffic(self):
        return io.read_traffic(self._t)

    def status(self):
        return io.read_status(self._p)

    def probe(self):
        return {"route": self._r.exists(), "sems": self._s.exists(),
                "traffic": self._t.exists(), "status": self._p.exists()}

    def close(self):
        for sh in (self._r, self._s, self._t, self._p):
            sh.close()


def build(cfg, dry=False, map_path=None):
    """-> (Runner, err)。err 非 None 时 Runner 为 None。"""
    bad = io.config_problems(cfg)
    if bad:
        return None, ("config.json 有非法参数(会让控制律除零或产出 NaN),已拒绝启动:"
                      + ";".join("%s %s" % (p, w) for p, w in bad[:6]))
    tt = io.TruckTel(cfg["trucktel"]["base"], cfg["trucktel"]["timeout_s"])
    inputs = tt.inputs()
    if inputs is None:
        return None, "连不上 TruckTel(%s)。游戏在跑?插件装了?端口对?" % tt.base
    missing = [a for a in ("steering", "aforward", "abackward")
               if inputs.get(a) != "float"]
    if missing and not dry:
        return None, ("这些轴没注册成 float:%s。去 TruckTel 的 config.yaml 声明 input.float 后重启游戏。"
                      % ", ".join(missing))
    path = map_path or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    cfg["map"]["file"])
    try:
        table = io.load_map(path, cfg["map"]["coord_scale"])
    except (OSError, ValueError, KeyError) as e:
        return None, "读不到 %s:%s。先跑 make_map_nodes.py。" % (path, e)
    if not table:
        return None, "map_nodes.json 是空的。先跑 make_map_nodes.py。"
    readers = Readers()
    if not readers.probe()["route"]:
        return None, ("读不到 %s —— ETS2LA 插件(ets2la_1.*.dll)没装或版本不匹配。"
                      % io.MMAP_ROUTE)
    backend = (cfg.get("input") or {}).get("steering_backend", "trucktel")
    pin = None
    if backend == "ets2la_plugin":
        pin = io.PluginInput()
        if not dry and not pin.exists():
            return None, ("steering_backend=ets2la_plugin 但读不到 %s —— "
                          "ETS2LA 插件没加载或版本不匹配。" % io.MMAP_INPUT)
    elif backend != "trucktel":
        return None, "input.steering_backend 只能是 trucktel 或 ets2la_plugin:%r" % (backend,)
    lanes = None
    adj = None
    lane_counts = None
    lf = (cfg.get("map") or {}).get("lanes_file", "map_lanes.json")
    lpath = lf if os.path.isabs(lf) else os.path.join(os.path.dirname(os.path.abspath(__file__)), lf)
    if os.path.isfile(lpath):
        try:
            lanes = io.load_lanes(lpath)
            adj = io.build_lane_adjacency(lanes)
        except (OSError, ValueError):
            lanes = None
            adj = None
    if lanes is not None:
        mf = (cfg.get("map") or {}).get("lanes_meta_file", "map_lanes_meta.json")
        mpath = mf if os.path.isabs(mf) else os.path.join(os.path.dirname(os.path.abspath(__file__)), mf)
        try:
            lane_counts = io.load_lane_counts(mpath, lanes)
        except (OSError, ValueError):
            lane_counts = None
    turns = None
    tf = (cfg.get("map") or {}).get("turns_file", "map_turns.json")
    tpath = tf if os.path.isabs(tf) else os.path.join(os.path.dirname(os.path.abspath(__file__)), tf)
    if os.path.isfile(tpath):
        try:
            turns = io.load_turns(tpath)
        except (OSError, ValueError):
            turns = None
    curves = None
    cf = (cfg.get("map") or {}).get("curves_file", "map_roads.json")
    cpath = cf if os.path.isabs(cf) else os.path.join(os.path.dirname(os.path.abspath(__file__)), cf)
    if os.path.isfile(cpath):
        try:
            curves = io.load_turns(cpath)
        except (OSError, ValueError):
            curves = None
    if not dry:
        # 启动时清掉上次被强杀的进程残留在 TruckTel 语义轴上的刹车/油门,
        # 以及 ETS2LA 插件的转向覆盖;否则手动驾驶会像被踩着刹车
        try:
            if pin is not None:
                pin.release()
            tt.neutral()
        except Exception:
            pass
    return Runner(cfg, tt, readers, table, dry=dry, pin=pin, lanes=lanes, adj=adj,
                  turns=turns, curves=curves, lane_counts=lane_counts), None


class Runner:
    def __init__(self, cfg, tt, readers, table, dry=False, pin=None, lanes=None, adj=None,
                 turns=None, curves=None, lane_counts=None):
        self._cfg = cfg
        self._tt = tt
        self._rd = readers
        self._table = table
        self._dry = dry
        self._pin = pin            # 非 None: 转向走 ETS2LAPluginInput(比例量)
        self._lanes = lanes        # {(uidA,uidB): (右车道偏移fwd, rev)};None=不做车道偏移
        self._adj = adj            # node -> [(neighbor, off_node→nb, off_nb→node)]
        self._turns = turns        # {(uidA,uidB): [(x,z),...]} 路口真实导向线;None=直线弦
        self._curves = curves      # {(uidA,uidB): [(x,z),...]} 弯曲道路中心线样条
        self._lane_counts = lane_counts   # {(uidA,uidB): (nr,nl)} 超车用
        self._gas_router = None
        self._gas_list = None             # 加油站 POI 坐标列表
        self._refuel = False              # 低油量找加油站模式
        self._refuel_route = None         # 找加油站时的路线(替代游戏导航路线)
        self._refuel_info = None          # {cost_m, gas, target}
        self._refuel_next = 0.0
        self._route_j = None              # 上一拍投影段号(进度窗口,防自重叠绕圈)
        self._stuck_t = 0.0               # 卡住检测:目标要开、踩着油门却不动持续了几秒
        self._overtake = control.Overtake()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._enabled = bool(dry)
        self._thread = None
        self._snap = {"enabled": self._enabled, "dry": dry, "tag": "未开始",
                      "speed_kph": 0.0, "v_target_kph": 0.0, "steer": 0.0,
                      "throttle": 0.0, "brake": 0.0, "bind": None,
                      "off_m": None, "remaining_m": None, "lead_gap_m": None,
                      "route_pts": 0, "n_sem": 0, "n_veh": 0,
                      "map_nodes": len(table), "view": None, "alive": False,
                      "ets2la_conflict": False, "link_ok": False,
                      "trailer": False, "hitch_deg": None,
                      "trailer_cut_m": 0.0, "trailer_shift_m": 0.0,
                      "overtake": "", "overtake_why": "",
                      "fuel_l": None, "fuel_cap_l": None, "fuel_range_km": None,
                      "fuel_warning": False, "engine_on": None,
                      "refuel": False, "refuel_gas_m": None, "refuel_cost_m": None}
        self.logs = collections.deque(maxlen=400)
        self._last = {"steering": None, "aforward": None, "abackward": None}
        self._next_ping = 0.0
        self._fails = 0
        self._hk_toggle = _Edge(cfg["hotkeys"]["toggle_vk"])
        self._hk_quit = _Edge(cfg["hotkeys"]["quit_vk"])
        self.quit_requested = False
        self._mppi = mppi_mod.MPPI(cfg) if "mppi" in cfg else None
        self._snap["controller"] = (cfg.get("controller") or {}).get("mode", "pure_pursuit")
        self._snap["mppi_ms"] = 0.0
        self._rec = None
        self.rec_path = None
        rc = cfg.get("record") or {}
        if rc.get("enabled"):
            try:
                d = rc.get("dir") or "records"
                if not os.path.isabs(d):
                    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), d)
                p = os.path.join(d, time.strftime("run-%Y%m%d-%H%M%S.jsonl"))
                self._rec = rec_mod.Recorder(p, cfg, rc.get("max_mb", 64))
                self.rec_path = p
                self.log("行车记录已开启:%s" % p)
            except OSError as e:
                self.log("行车记录开启失败(不影响控制):%s" % e)
        self._snap["recording"] = self._rec is not None

    # ---------------- 对外 ----------------
    def log(self, text):
        self.logs.append((time.strftime("%H:%M:%S"), text))

    def snapshot(self):
        with self._lock:
            return dict(self._snap)

    def set_enabled(self, on):
        with self._lock:
            self._enabled = bool(on)
            self._snap["enabled"] = bool(on)
        if not on:
            self._neutral()
            self._stuck_t = 0.0
        if self._mppi is not None:
            self._mppi.reset()          # 重新启用时不要沿用上一次的控制序列
        self._overtake.reset()
        self.log("控制 %s" % ("开启" if on else "关闭"))

    def toggle(self):
        self.set_enabled(not self.snapshot()["enabled"])

    def emergency_stop(self):
        self.set_enabled(False)
        self._neutral()
        self.log("急停:已关闭控制并归零三轴")

    def reload_config(self, cfg):
        with self._lock:
            self._cfg = cfg
            self._snap["controller"] = (cfg.get("controller") or {}).get("mode", "pure_pursuit")
        if self._mppi is not None:
            self._mppi.reload(cfg)
        self.log("参数已重载")

    def start(self):
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        self.log("运行时已启动%s" % ("(DRY 只读)" if self._dry else ""))

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        self._neutral()
        self._rd.close()
        if self._pin is not None:
            self._pin.close()
        if self._rec is not None:
            n = self._rec.n
            self._rec.close()
            self._rec = None
            with self._lock:
                self._snap["recording"] = False
            self.log("行车记录已保存:%s(%d 行)" % (self.rec_path, n))
        self.log("运行时已停止,三轴归零")

    # ---------------- 内部 ----------------
    def _neutral(self):
        if not self._dry:
            if self._pin is not None:
                self._pin.release()
            self._tt.neutral()
        self._last = {"steering": None, "aforward": None, "abackward": None}

    def _send(self, cmd, failsafe=False, moving=False):
        if self._dry:
            return
        if failsafe and not moving:
            # 已经停稳却进入 failsafe(方向反了/偏离/暂停等):不要再踩着 0.25 刹车占着踏板,
            # 直接释放插件转向覆盖并把自己发的三轴归零,让司机能立即手动接管、调头。
            if self._pin is not None:
                self._pin.release()
            for a in ("steering", "aforward", "abackward"):
                if self._last.get(a) != 0.0:
                    if self._tt.set_axis(a, 0.0):
                        self._last[a] = 0.0
            return
        if self._pin is not None:
            if failsafe:
                # 高速异常需要刹停时:放开插件转向覆盖,让司机能立刻手动打方向
                self._pin.release()
            elif not self._pin.set_steering(cmd.get("steering", 0.0)):
                # 每拍都刷新:插件 0.2s 收不到新时间戳就自动放开转向
                raise IOError("写 %s 失败" % io.MMAP_INPUT)
        db = self._cfg["loop"]["send_deadband"]
        for a, v in cmd.items():
            if a == "steering" and self._pin is not None:
                continue                      # 转向已由插件通道下发
            if self._last[a] is None or abs(v - self._last[a]) > db:
                if self._tt.set_axis(a, v):
                    self._last[a] = v

    def _maybe_refuel(self, state, ego, cfg, game_pts):
        """低油量自动找**当前任务路线前方**的最近加油站。-> 稠密路线点列表 或 None。

        只在任务路线还没走的部分(route_pts[j:])上找离路线横向 <= max_lat_m 的加油站,
        沿原路线开过去,不绕路、不掉头;到终点都没有就返回 None(按原路线继续)。
        进入条件见 refuel.should_refuel();油量恢复(refuel.refueled)后自动退出。"""
        rc = cfg.get("refuel") or {}
        if not rc.get("enabled", True):
            if self._refuel:
                self._refuel = False
                self._refuel_route = None
                self._refuel_info = None
                self.log("低油量自动找加油站已在参数里关闭,回到原导航路线")
            return None
        if state is None or ego is None or not game_pts:
            return None
        fuel_l = state.get("truck.fuel.amount")
        cap_l = state.get("truck.fuel.capacity")
        range_km = state.get("truck.fuel.range")
        if self._refuel and refuel_mod.refueled(fuel_l, cap_l, range_km, rc):
            self._refuel = False
            self._refuel_route = None
            self._refuel_info = None
            self.log("油量已恢复,退出找加油站模式,回到原导航路线")
        want = self._refuel or refuel_mod.should_refuel(fuel_l, cap_l, range_km, rc)
        if not want:
            return None
        if self._gas_list is None:
            self._build_gas_router(cfg)
        if not self._gas_list:
            return None
        now = time.time()
        if self._refuel_route is not None and now < self._refuel_next:
            return self._refuel_route
        # 找当前任务路线上的位置
        j, _t, _px, _pz, _off, _rem = control.project_on_route(
            game_pts, ego[0], ego[1], len(game_pts))
        found = refuel_mod.find_gas_on_route(
            game_pts, self._gas_list, j,
            max_lat_m=float(rc.get("route_lat_m", 60.0)),
            max_cost_m=float(rc.get("max_cost_m", 20000.0)))
        self._refuel_next = now + float(rc.get("replan_s", 3.0))
        if found is None:
            if not self._refuel:
                self.log("低油量,但任务路线前方 %.0fkm 内没有顺路的加油站,按原路线继续"
                         % (float(rc.get("max_cost_m", 20000.0)) / 1000.0))
            self._refuel = True
            self._refuel_route = None
            self._refuel_info = None
            return None
        # 用任务路线从车到加油站的那一段作为改道路线,末尾补上加油站 POI 点
        k_gas = found["idx"]
        seg = [(p[0], p[1]) for p in game_pts[j:k_gas + 1]]
        if not seg:
            seg = [(ego[0], ego[1])]
        seg.append((found["gas"][0], found["gas"][1]))
        cum = [0.0]
        for k in range(1, len(seg)):
            cum.append(cum[-1] + math.hypot(seg[k][0] - seg[k - 1][0],
                                             seg[k][1] - seg[k - 1][1]))
        total = cum[-1]
        rroute = [(seg[k][0], seg[k][1], total - cum[k]) for k in range(len(seg))]
        if len(rroute) < 3:
            # 已经到加油站门口(路线只剩 1~2 个点):补点避免 plan 报"路线点不足",
            # 并提示用户手动进站加油(加油站停靠/加油是游戏交互,自动开不进油泵)
            last = rroute[-1]
            while len(rroute) < 3:
                rroute.append((last[0], last[1], 0.0))
            if not getattr(self, "_refuel_arrived", False):
                self._refuel_arrived = True
                self.log("已到加油站门口(前方%.0fm),请手动进站加油" % found["ahead_m"])
        else:
            self._refuel_arrived = False
        if not self._refuel:
            self.log("低油量:任务路线前方 %.1fkm 有加油站(横向%.0fm),顺路去加油(续航%s)"
                     % (found["ahead_m"] / 1000.0, found["lat_m"],
                        ("%.0fkm" % range_km) if range_km is not None else "未知"))
            self._refuel = True
        self._refuel_route = rroute
        self._refuel_info = {"cost_m": found["ahead_m"], "gas": found["gas"],
                             "lat_m": found["lat_m"]}
        return rroute

    def _build_gas_router(self, cfg):
        import json as _json
        here = os.path.dirname(os.path.abspath(__file__))
        mp = cfg.get("map") or {}
        def _load(name):
            p = name if os.path.isabs(name) else os.path.join(here, name)
            try:
                with open(p, encoding="utf-8") as f:
                    return _json.load(f)
            except (OSError, ValueError):
                return None
        self._gas_list = _load(mp.get("gas_file", "map_gas.json"))
        if self._gas_list is not None and not isinstance(self._gas_list, list):
            self._gas_list = None

    def _view(self, state, pts, sems, vehs):
        """给 GUI 俯视图准备车体系坐标 (lon 前, lat 右)。"""
        p = state.get("truck.world.placement")
        if not p or len(p) < 4:
            return None
        x, z, h = p[0], p[2], p[3]
        route = []
        for px, pz, _d in pts:
            lon, lat = io.to_ego(x, z, h, px, pz)
            if -10.0 <= lon <= 140.0:
                route.append((lon, lat))
            elif lon > 140.0:
                route.append((lon, lat))   # 留一个超出视界的点,让折线画到画布边缘
                break
        sl = []
        for s in sems:
            lon, lat = io.to_ego(x, z, h, s["x"], s["z"])
            if -10.0 <= lon <= 120.0:
                sl.append((lon, lat, s["type"], s["state"]))
        vl = []
        for t in vehs:
            for part in [t] + list(t.get("trailers") or ()):
                lon, lat = io.to_ego(x, z, h, part["x"], part["z"])
                if -30.0 <= lon <= 120.0 and abs(lat) <= 30.0:
                    vl.append((lon, lat, part["len"]))
        # 本车挂车(若有):给俯视图画在后面,长度 TruckTel 不给,用占位长度由前端画
        own = []
        for tr in io.own_trailers(state):
            lon, lat = io.to_ego(x, z, h, tr["x"], tr["z"])
            own.append((lon, lat, (tr["heading"] - h + 0.5) % 1.0 - 0.5))
        return {"route": route, "sems": sl, "vehs": vl, "own_trailers": own,
                "lane_half": self._cfg["follow"]["lane_half_width_m"],
                "horizon": self._cfg["follow"]["horizon_m"]}

    def _loop(self):
        """异常兜底:任何未预料到的异常都必须**归零 + 关闭 + 标记已停**。

        没有这层的话,控制线程会静默死掉,而界面还显示"控制中"——
        比崩溃更危险,因为你以为它在开。
        """
        try:
            self._run()
        except Exception:
            self.log("控制线程异常,已紧急停止:\n" + traceback.format_exc(limit=4))
            try:
                self._neutral()
            except Exception:
                pass
            with self._lock:
                self._enabled = False
                self._snap["enabled"] = False
                self._snap["tag"] = "控制线程异常,已停止(见日志)"
                self._snap["bind"] = "故障"
        finally:
            if self._rec is not None:
                try:
                    self._rec.close()
                except OSError:
                    pass
                self._rec = None
            with self._lock:
                self._snap["alive"] = False
                self._snap["recording"] = False

    def _run(self):
        period = 1.0 / self._cfg["loop"]["tick_hz"]
        maxfails = self._cfg["loop"]["max_read_fails"]
        warned = False
        while not self._stop.is_set():
            t0 = time.perf_counter()
            if self._hk_quit.fired():
                self.quit_requested = True
                self._stop.set()
                break
            if self._hk_toggle.fired():
                self.toggle()

            with self._lock:
                enabled, cfg, dry = self._enabled, self._cfg, self._dry

            if not enabled:
                # 待机时也每秒轻量探测一次 TruckTel,否则界面上的 TruckTel 状态灯一直是灭的,
                # 看起来像"连不上"(控制循环只有启用后才会读遥测)
                now = time.monotonic()
                if now >= self._next_ping:
                    self._next_ping = now + 1.0
                    ok = self._tt.inputs() is not None
                    with self._lock:
                        self._snap["alive"] = True
                        self._snap["link_ok"] = ok
                time.sleep(period)
                continue

            state = self._tt.state()
            place0 = state.get("truck.world.placement") if state else None
            ego = (place0[0], place0[2], place0[3]) if place0 and len(place0) >= 4 else None
            route_raw = self._rd.route()
            game_pts = io.route_points(route_raw, self._table, lanes=self._lanes,
                                       fallback_offset=cfg["route"].get("lane_offset_m", 0.0),
                                       adj=self._adj, ego=ego, turns=self._turns,
                                       curves=self._curves)
            # 低油量找加油站:只在当前任务路线前方找顺路加油站,用路线到加油站的一段
            refuel_route = self._maybe_refuel(state, ego, cfg, game_pts)
            # 路线变了(改导航/改道):上一拍的投影段号 prev_j 对新路线无意义,
            # 不清会越界(实测短路线 36 项时 prev_j=1097 导致 project_on_route 崩溃)
            try:
                _rt_sig = (len(route_raw), route_raw[0][0] if route_raw else None,
                           route_raw[-1][0] if route_raw else None,
                           bool(refuel_route))
            except (TypeError, IndexError):
                _rt_sig = None
            if _rt_sig != getattr(self, "_rt_sig", None):
                self._rt_sig = _rt_sig
                self._route_j = None
            pts = refuel_route if refuel_route else game_pts
            sems = self._rd.sems()
            vehs = self._rd.traffic()

            if state is None:
                self._fails += 1
                if self._fails >= maxfails:
                    self.log("连续 %d 次读不到遥测,自动关闭控制" % maxfails)
                    self.set_enabled(False)
                    self._fails = 0
                with self._lock:
                    self._snap["link_ok"] = False
                    self._snap["tag"] = "读不到遥测(%d)" % self._fails
                time.sleep(period)
                continue

            self._fails = 0
            st = self._rd.status()
            # 走插件转向通道时,标志位里的"转向被覆盖"就是我们自己,不算冲突
            conflict = bool(st and ((st[1] and self._pin is None) or st[2]))
            if conflict and not warned:
                self.log("ETS2LA 主程序正在接管转向/速度,会打架,请关掉它")
                warned = True
            elif not conflict:
                warned = False

            # 玩家接管检测:注意 PluginStatus 那两个 bool 是"ETS2LA 主程序在覆盖",
            # 不是人在操作(核实自 plugin core.cpp:300)。人的操作只能看遥测输入轴。
            tk = cfg.get("takeover") or {}
            if tk.get("enabled"):
                si = state.get("truck.input.steering")
                ti = state.get("truck.input.throttle")
                bi = state.get("truck.input.brake")
                hit = ((si is not None and abs(si) > tk["input_steer_threshold"])
                       or (ti is not None and abs(ti) > tk["input_pedal_threshold"])
                       or (bi is not None and abs(bi) > tk["input_pedal_threshold"]))
                if hit:
                    self.log("检测到玩家操作(转向%s 油门%s 刹车%s),自动交还控制"
                             % (si, ti, bi))
                    self.set_enabled(False)
                    with self._lock:
                        self._snap["tag"] = "玩家接管,已交还控制"
                    time.sleep(period)
                    continue

            oc = cfg.get("overtake") or {}
            lanes_info = None
            if oc.get("enabled") and ego is not None and self._lane_counts:
                lanes_info = io.lanes_ahead(route_raw, self._table, self._lane_counts,
                                            ego[0], ego[1],
                                            float(oc.get("check_ahead_m", 120.0)))
            now_t = time.perf_counter()
            dt_tick = now_t - getattr(self, "_last_tick", now_t)
            if dt_tick <= 0.0 or dt_tick > 1.0:
                dt_tick = period
            self._last_tick = now_t
            plan_state = state
            if self._refuel and refuel_route:
                # 找加油站时参考路线是本地改道路线,与游戏导航目的地不同:
                # 不能拿游戏的导航剩余距离做"缓存过期"比对,否则误判刹停。
                plan_state = dict(state)
                plan_state.pop("truck.navigation.distance", None)
                plan_state["truck.navigation.speed.limit"] = 0.0
            r = control.plan(plan_state, pts, sems, vehs, cfg, mppi=self._mppi,
                             overtake=self._overtake, lanes=lanes_info, dt=dt_tick,
                             prev_j=self._route_j)
            self._route_j = r.get("route_j", self._route_j)
            if self._refuel and refuel_route and self._refuel_info:
                r["tag"] = (r["tag"] + " | 去加油站 %.1fkm" % (self._refuel_info["cost_m"] / 1000.0))
            # 因离路线太远被安全停车时,日志里明确提示用户怎么恢复(每 15 秒最多一次)
            if r.get("failsafe") and "偏离路线" in (r.get("tag") or ""):
                now_t2 = time.time()
                if now_t2 - getattr(self, "_off_log_t", 0.0) > 15.0:
                    self._off_log_t = now_t2
                    self.log("自动驾驶未启用:离导航路线太远(%s),请手动把车开回路线附近或重设导航后再启用"
                             % (r.get("tag") or ""))
            # 卡住保护:控制器要往前开、油门踩着却长时间不动(顶到施工围挡/护栏/路缘/没被
            # 跟车看到的障碍物),继续给油只会把车顶坏。停掉控制、归零三轴,提示人工处理。
            # 红灯/道闸/跟车/终点/安全停车这些"计划内停车"不算。
            sk = cfg.get("stuck") or {}
            if sk.get("enabled", True):
                spd = abs(state.get("truck.speed", 0.0) or 0.0)
                bind = r.get("bind") or ""
                hold = any(s in bind for s in ("红灯", "道闸", "跟车", "终点", "安全停车"))
                wants_go = (not r.get("failsafe") and not hold
                            and r.get("v_target", 0.0) > float(sk.get("v_target_mps", 3.0))
                            and (r.get("throttle", 0.0) or 0.0) > float(sk.get("throttle", 0.15))
                            and (r.get("brake", 0.0) or 0.0) < 0.05)
                if wants_go and spd < float(sk.get("speed_mps", 0.4)):
                    self._stuck_t += dt_tick
                else:
                    self._stuck_t = 0.0
                lim_s = float(sk.get("sec", 3.0))
                if self._stuck_t >= lim_s:
                    self._stuck_t = 0.0
                    self.log("疑似顶住障碍物:目标%.0fkm/h、油门%.2f 但速度 %.1fkm/h 持续%.1fs,"
                             "已停止控制并归零三轴;请手动倒车/绕行(或按 F1 用拖吊服务)后再启用"
                             % (r.get("v_target", 0.0) * 3.6, r.get("throttle", 0.0), spd * 3.6, lim_s))
                    self.set_enabled(False)
                    with self._lock:
                        self._snap["tag"] = "疑似卡住(顶到障碍物),已停止控制,请手动处理"
                        self._snap["bind"] = "卡住保护"
                    time.sleep(period)
                    continue
            # 空挡(N)时油门只会空转:如果能正常行驶却挂在空挡,脉冲按一下 geardrive
            # (需 TruckTel config.yaml 声明 input.binary.geardrive 并重启游戏;没声明就安全忽略)
            if (not r.get("failsafe") and r.get("v_target", 0.0) > 0.5
                    and state.get("truck.displayed.gear") == 0
                    and time.time() - getattr(self, "_gear_t", 0.0) > 1.5):
                self._gear_t = time.time()
                press = getattr(self._tt, "press", None)
                if press is not None and press("geardrive"):
                    self.log("检测到空挡,按了一下前进挡(geardrive)")
            view_pts = pts
            place = state.get("truck.world.placement")
            if place and len(place) >= 4:
                # 路线项从"下一个节点"开始;俯视图把车当前位置接到路线头,避免蓝线悬在车前方
                # (车道偏移已在 route_points 里按道路数据做好)
                view_pts, _aoff = control.align_route_to_ego(
                    pts, place[0], place[2], place[3], cfg["route"])
            if self._rec is not None:
                try:
                    self._rec.frame(state, pts, sems, vehs, r)
                except OSError as e:
                    self.log("行车记录写入失败,已停止记录:%s" % e)
                    self._rec = None
                    with self._lock:
                        self._snap["recording"] = False
            self._send({"steering": r["steer"], "aforward": r["throttle"],
                        "abackward": r["brake"]}, failsafe=bool(r.get("failsafe")),
                       moving=abs(state.get("truck.speed", 0.0) or 0.0) > 0.5)

            with self._lock:
                # 注意不要把本拍开头读到的旧 enabled 写回快照:若这一拍中途点了急停/关闭,
                # set_enabled() 已把 enabled 置 False;写回旧值会让界面一直显示"控制中",
                # 而且下一次点「启用控制」会被 toggle 成关闭(表现为点了没反应)。
                self._snap.update({
                    "alive": True, "link_ok": True, "dry": dry,
                    "tag": r["tag"], "bind": r["bind"],
                    "speed_kph": state.get("truck.speed", 0.0) * 3.6,
                    "v_target_kph": r["v_target"] * 3.6,
                    "steer": r["steer"], "throttle": r["throttle"], "brake": r["brake"],
                    "eff_steer": state.get("truck.effective.steering", 0.0),
                    "off_m": r["off_m"], "remaining_m": r["remaining_m"],
                    "lead_gap_m": r["lead_gap_m"],
                    "route_pts": len(pts), "n_sem": len(sems), "n_veh": len(vehs),
                    "ets2la_conflict": conflict,
                    "mppi_ms": (self._mppi.last_ms if self._mppi is not None else 0.0),
                    "trailer": bool(r.get("trailer")),
                    "hitch_deg": r.get("hitch_deg"),
                    "trailer_cut_m": r.get("trailer_cut_m", 0.0),
                    "trailer_shift_m": r.get("trailer_shift_m", 0.0),
                    "overtake": r.get("overtake") or "",
                    "overtake_why": r.get("overtake_why") or "",
                    "fuel_l": state.get("truck.fuel.amount"),
                    "fuel_cap_l": state.get("truck.fuel.capacity"),
                    "fuel_range_km": state.get("truck.fuel.range"),
                    "fuel_warning": bool(state.get("truck.fuel.warning")),
                    "engine_on": state.get("truck.engine.enabled"),
                    "refuel": bool(self._refuel),
                    "refuel_gas_m": (self._refuel_info["cost_m"]
                                     if self._refuel_info else None),
                    "refuel_cost_m": (self._refuel_info["cost_m"]
                                      if self._refuel_info else None),
                    "view": self._view(state, view_pts, sems, vehs),
                })
            time.sleep(max(0.0, period - (time.perf_counter() - t0)))
        with self._lock:
            self._snap["alive"] = False


class _Edge:
    def __init__(self, vk):
        self.vk, self.prev = vk, False

    def fired(self):
        if os.name != "nt":
            return False
        now = bool(ctypes.windll.user32.GetAsyncKeyState(self.vk) & 0x8000)
        f = now and not self.prev
        self.prev = now
        return f


def fake_snapshot():
    """演示数据:没装游戏也能预览界面(gui.py --smoke / webui.py --demo)。"""
    route = [(float(d), 0.0) for d in range(0, 121, 4)]
    return {
        "alive": True, "link_ok": True, "enabled": True, "dry": True,
        "tag": "循迹 偏离0.4m | 目标50km/h | 红灯 32m", "bind": "红灯 32m",
        "speed_kph": 43.2, "v_target_kph": 50.0, "steer": -0.042, "eff_steer": -0.039,
        "throttle": 0.18, "brake": 0.0, "off_m": 0.4, "remaining_m": 8421.0,
        "lead_gap_m": 20.0, "route_pts": 612, "n_sem": 3, "n_veh": 5,
        "map_nodes": 123456, "ets2la_conflict": False,
        "controller": "mppi", "mppi_ms": 7.4,
        "view": {"route": route,
                 "sems": [(32.0, 2.5, io.TYPE_LIGHT, io.LIGHT_RED),
                          (78.0, -3.0, io.TYPE_LIGHT, io.LIGHT_GREEN),
                          (95.0, 0.0, io.TYPE_GATE, io.GATE_CLOSED)],
                 "vehs": [(40.0, 0.3, 8.0), (29.0, 0.3, 12.0),
                          (60.0, -3.6, 12.0), (45.0, 3.4, 5.0)],
                 "lane_half": 2.2, "horizon": 90.0},
    }


if os.name == "nt":
    ctypes.windll.user32.GetAsyncKeyState.restype = ctypes.c_short