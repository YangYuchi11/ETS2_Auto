"""上位机图形界面(tkinter,Python 标准库,零 pip 安装)。

  python gui.py            正常启动
  python gui.py --dry      只读模式:显示决策但不向游戏发任何指令
  python gui.py --smoke    自检:用假数据构建界面并刷新一帧后退出(不需要游戏)

界面提供:连接状态灯、实时数据、俯视图(路线/红绿灯/前车)、
参数在线修改(写回 config.json)、启用/停用、急停、日志。
热键 F8/F9 在界面开着时也生效。
"""

import json
import os
import sys
import tkinter as tk
from tkinter import ttk

import ets2io as io
import runtime
from runtime import fake_snapshot

HERE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(HERE, "config.json")

OK = "#2e7d32"
BAD = "#c62828"
WARN = "#ef6c00"
IDLE = "#9e9e9e"
CANVAS_BG = "#101418"
SCALE = 3.0          # px / m

LIGHT_COLOR = {
    io.LIGHT_RED: "#e53935", io.LIGHT_O2R: "#fb8c00",
    io.LIGHT_O2G: "#fdd835", io.LIGHT_GREEN: "#43a047",
    io.LIGHT_OFF: "#616161", io.LIGHT_SLEEP: "#fdd835",
}

# 参数面板: (显示名, config 路径, 单位换算倍数, 单位)
PARAMS = [
    ("最高车速", ("speed", "cap_mps"), 3.6, "km/h"),
    ("横向加速度上限", ("speed", "a_lat_max_mps2"), 1.0, "m/s²"),
    ("最大油门", ("speed", "max_throttle"), 1.0, "0-1"),
    ("前视距离基数", ("route", "lookahead_min_m"), 1.0, "m"),
    ("前视速度系数", ("route", "lookahead_k_s"), 1.0, "s"),
    ("偏离容忍", ("route", "off_route_m"), 1.0, "m"),
    ("终点接管距离", ("route", "arrive_m"), 1.0, "m"),
    ("跟车时距", ("follow", "time_headway_s"), 1.0, "s"),
    ("最小间距", ("follow", "min_gap_m"), 1.0, "m"),
    ("车道半宽", ("follow", "lane_half_width_m"), 1.0, "m"),
    ("红灯视距", ("traffic_light", "horizon_m"), 1.0, "m"),
    ("红灯横向走廊", ("traffic_light", "lateral_m"), 1.0, "m"),
    ("转向量程系数", ("steering", "scale"), 1.0, "倍"),
    ("转向符号", ("steering", "sign"), 1.0, "±1"),
]


def cfg_get(cfg, path):
    cur = cfg
    for k in path:
        cur = cur[k]
    return cur


def cfg_set(cfg, path, value):
    cur = cfg
    for k in path[:-1]:
        cur = cur[k]
    cur[path[-1]] = value


class App:
    def __init__(self, root, dry=False, fake=False):
        self.root = root
        self.dry = dry
        self.fake = fake
        self.cfg = io.load_config()
        self.runner = None
        self._log_shown = 0

        root.title("ETS2 AutoPilot 上位机%s" % ("  [只读 DRY]" if dry else ""))
        root.geometry("1180x760")
        root.minsize(980, 640)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self._build_top()
        body = ttk.Frame(root, padding=(10, 4))
        body.pack(fill="both", expand=True)
        self._build_left(body)
        self._build_canvas(body)
        self._build_right(body)
        self._build_bottom()

        if fake:
            self._set_lamps({"link": True, "route": True, "sems": True,
                             "traffic": True, "map": True})
            self.var_mode.set("演示数据(未连接游戏)")
            root.after_idle(lambda: self.refresh(fake_snapshot()))
        else:
            self.connect()
        self.canvas.bind("<Configure>", lambda _e: self.refresh(
            self.runner.snapshot() if self.runner is not None else fake_snapshot()))
        self.root.after(100, self._tick)

    # ---------------- 布局 ----------------
    def _build_top(self):
        top = ttk.Frame(self.root, padding=(10, 8))
        top.pack(fill="x")
        ttk.Label(top, text="ETS2 AutoPilot", font=("Segoe UI", 14, "bold")).pack(side="left")
        self.lamps = {}
        for key, name in (("link", "TruckTel"), ("route", "路线"), ("sems", "红绿灯"),
                          ("traffic", "车流"), ("map", "地图")):
            fr = ttk.Frame(top)
            fr.pack(side="left", padx=(14, 0))
            cv = tk.Canvas(fr, width=12, height=12, highlightthickness=0)
            dot = cv.create_oval(1, 1, 11, 11, fill=IDLE, outline="")
            cv.pack(side="left")
            ttk.Label(fr, text=name).pack(side="left", padx=(4, 0))
            self.lamps[key] = (cv, dot)
        self.var_mode = tk.StringVar(value="未连接")
        ttk.Label(top, textvariable=self.var_mode, foreground="#555").pack(side="right")

    def _build_left(self, parent):
        left = ttk.LabelFrame(parent, text="实时数据", padding=8, width=280)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        self.vals = {}
        rows = [
            ("state", "状态"), ("speed", "当前车速"), ("target", "目标车速"),
            ("bind", "限速来源"), ("steer", "转向指令"), ("eff", "实际转向"),
            ("pedal", "油门 / 刹车"), ("off", "偏离路线"), ("remain", "距终点"),
            ("gap", "前车间距"), ("counts", "路线点/灯/车"), ("map", "地图节点"),
        ]
        for key, name in rows:
            fr = ttk.Frame(left)
            fr.pack(fill="x", pady=2)
            ttk.Label(fr, text=name, width=11, foreground="#555").pack(side="left")
            v = tk.StringVar(value="—")
            lbl = ttk.Label(fr, textvariable=v, font=("Consolas", 10, "bold"))
            lbl.pack(side="left", fill="x", expand=True)
            self.vals[key] = v
        ttk.Separator(left).pack(fill="x", pady=6)
        self.var_tag = tk.StringVar(value="")
        ttk.Label(left, textvariable=self.var_tag, wraplength=250,
                  foreground="#333").pack(fill="x")

    def _build_canvas(self, parent):
        mid = ttk.LabelFrame(parent, text="俯视图(前方为上,本车在底部)", padding=6)
        mid.pack(side="left", fill="both", expand=True, padx=8)
        self.canvas = tk.Canvas(mid, bg=CANVAS_BG, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        ttk.Label(mid, text="绿/红圆=红绿灯  橙圆=道闸  灰框=交通车  蓝线=导航路线",
                  foreground="#666").pack(anchor="w")

    def _build_right(self, parent):
        right = ttk.LabelFrame(parent, text="参数(应用后写回 config.json)", padding=8)
        right.pack(side="left", fill="y")
        self.entries = {}
        for name, path, mul, unit in PARAMS:
            fr = ttk.Frame(right)
            fr.pack(fill="x", pady=1)
            ttk.Label(fr, text=name, width=14, foreground="#555").pack(side="left")
            e = ttk.Entry(fr, width=8)
            e.insert(0, "%.3g" % (cfg_get(self.cfg, path) * mul))
            e.pack(side="left")
            ttk.Label(fr, text=unit, foreground="#888").pack(side="left", padx=(4, 0))
            self.entries[path] = (e, mul)
        ttk.Button(right, text="应用参数", command=self.apply_params).pack(fill="x", pady=(8, 2))
        ttk.Button(right, text="重载 config.json", command=self.reload_from_disk).pack(fill="x")
        ttk.Separator(right).pack(fill="x", pady=6)
        ttk.Button(right, text="重新连接", command=self.connect).pack(fill="x")

    def _build_bottom(self):
        bot = ttk.Frame(self.root, padding=(10, 6))
        bot.pack(fill="both")
        bar = ttk.Frame(bot)
        bar.pack(fill="x")
        self.btn_toggle = tk.Button(bar, text="启用控制 (F8)", width=22, height=2,
                                    bg="#2e7d32", fg="white",
                                    font=("Segoe UI", 11, "bold"), command=self.toggle)
        self.btn_toggle.pack(side="left")
        tk.Button(bar, text="急停 / 归零", width=16, height=2, bg="#c62828", fg="white",
                  font=("Segoe UI", 11, "bold"), command=self.estop).pack(side="left", padx=8)
        ttk.Label(bar, text="F8 开关 · F9 退出 · 关窗自动归零 · 仅单机使用",
                  foreground="#666").pack(side="left", padx=8)
        self.log = tk.Text(bot, height=8, font=("Consolas", 9), state="disabled",
                           bg="#fafafa")
        self.log.pack(fill="both", expand=True, pady=(6, 0))

    # ---------------- 动作 ----------------
    def logline(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def connect(self):
        if self.runner is not None:
            self.runner.stop()
            self.runner = None
        self.cfg = io.load_config()
        runner, err = runtime.build(self.cfg, dry=self.dry)
        if err:
            self.var_mode.set("连接失败")
            self.logline("× " + err)
            self._set_lamps({"link": False, "route": False, "sems": False,
                             "traffic": False, "map": False})
            return
        self.runner = runner
        runner.start()
        self.var_mode.set("已连接 · %s" % ("只读 DRY" if self.dry else "可发送指令"))
        self.logline("已连接。地图节点 %d 个。" % runner.snapshot()["map_nodes"])
        probe = runner._rd.probe() if hasattr(runner._rd, "probe") else {}
        self._set_lamps({"link": True, "route": probe.get("route", True),
                         "sems": probe.get("sems", True),
                         "traffic": probe.get("traffic", True), "map": True})

    def toggle(self):
        if self.runner is None:
            self.logline("还没连上,先点「重新连接」。")
            return
        self.runner.toggle()

    def estop(self):
        if self.runner is not None:
            self.runner.emergency_stop()
        self.logline("急停已执行。")

    def apply_params(self):
        changed, rejected = 0, 0
        for path, (entry, mul) in self.entries.items():
            dotted = ".".join(path)
            try:
                v = float(entry.get()) / mul
            except (ValueError, ZeroDivisionError):
                self.logline("× 参数不是数字:%s" % dotted)
                rejected += 1
                continue
            why = io.check_param(dotted, v)
            if why:
                self.logline("× 拒绝 %s:%s" % (dotted, why))
                rejected += 1
                continue
            cfg_set(self.cfg, path, v)
            changed += 1
        if changed:
            with open(CFG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=2)
            if self.runner is not None:
                self.runner.reload_config(self.cfg)
        self.logline("已应用 %d 项参数%s。" % (
            changed, (",拒绝 %d 项" % rejected) if rejected else "并写回 config.json"))
        if rejected:
            self.reload_from_disk()      # 输入框回滚成实际生效值

    def reload_from_disk(self):
        self.cfg = io.load_config()
        for _name, path, mul, _unit in PARAMS:
            e, _m = self.entries[path]
            e.delete(0, "end")
            e.insert(0, "%.3g" % (cfg_get(self.cfg, path) * mul))
        if self.runner is not None:
            self.runner.reload_config(self.cfg)
        self.logline("已从 config.json 重载。")

    def on_close(self):
        if self.runner is not None:
            self.runner.stop()
        self.root.destroy()

    # ---------------- 刷新 ----------------
    def _set_lamps(self, states):
        for key, ok in states.items():
            cv, dot = self.lamps[key]
            cv.itemconfigure(dot, fill=OK if ok else BAD)

    def _tick(self):
        if self.fake:
            return
        if self.runner is not None:
            self.refresh(self.runner.snapshot())
            for ts, text in list(self.runner.logs)[self._log_shown:]:
                self.logline("[%s] %s" % (ts, text))
            self._log_shown = len(self.runner.logs)
            if self.runner.quit_requested:
                self.on_close()
                return
        self.root.after(100, self._tick)

    def refresh(self, s):
        v = self.vals
        if not s.get("alive"):
            v["state"].set("未运行")
        elif not s.get("link_ok", True):
            v["state"].set("遥测中断")
        else:
            v["state"].set(("只读观察" if s.get("dry") else "控制中")
                           if s.get("enabled") else "待机(未启用)")
        v["speed"].set("%.1f km/h" % s.get("speed_kph", 0.0))
        v["target"].set("%.1f km/h" % s.get("v_target_kph", 0.0))
        v["bind"].set(s.get("bind") or "—")
        v["steer"].set("%+.3f" % s.get("steer", 0.0))
        v["eff"].set("%+.3f" % s.get("eff_steer", 0.0))
        v["pedal"].set("%.2f / %.2f" % (s.get("throttle", 0.0), s.get("brake", 0.0)))
        v["off"].set("—" if s.get("off_m") is None else "%.1f m" % s["off_m"])
        v["remain"].set("—" if s.get("remaining_m") is None else "%.0f m" % s["remaining_m"])
        v["gap"].set("—" if s.get("lead_gap_m") is None else "%.1f m" % s["lead_gap_m"])
        v["counts"].set("%d / %d / %d" % (s.get("route_pts", 0), s.get("n_sem", 0), s.get("n_veh", 0)))
        v["map"].set(str(s.get("map_nodes", 0)))
        self.var_tag.set(s.get("tag", ""))

        on = bool(s.get("enabled"))
        self.btn_toggle.configure(text=("停用控制 (F8)" if on else "启用控制 (F8)"),
                                  bg=("#c62828" if on else "#2e7d32"))
        if s.get("ets2la_conflict"):
            self.var_mode.set("⚠ ETS2LA 主程序在接管,请关掉它")
        self._draw(s.get("view"))

    def _draw(self, view):
        c = self.canvas
        c.delete("all")
        # 注意:布局前 winfo_width() 返回 1(不是 0),不能用 `or 默认值` 兜底
        W = c.winfo_width()
        H = c.winfo_height()
        if W < 50:
            W = 560
        if H < 50:
            H = 420
        cx, cy = W / 2.0, H - 36

        def pt(lon, lat):
            return cx + lat * SCALE, cy - lon * SCALE

        for d in range(0, 141, 20):
            _x, y = pt(d, 0)
            if y < 0:
                break
            c.create_line(0, y, W, y, fill="#1e2630")
            c.create_text(4, y - 8, text="%dm" % d, anchor="w", fill="#4a5560",
                          font=("Consolas", 8))
        c.create_line(cx, 0, cx, H, fill="#1e2630")

        if view:
            route = view.get("route") or []
            if len(route) >= 2:
                flat = []
                for lon, lat in route:
                    flat.extend(pt(lon, lat))
                c.create_line(*flat, fill="#42a5f5", width=2, smooth=True)
            for lon, lat, length in view.get("vehs") or []:
                x, y = pt(lon, lat)
                half = max(length * SCALE / 2.0, 3)
                c.create_rectangle(x - 7, y - half, x + 7, y + half,
                                   outline="#90a4ae", fill="#37474f")
            for lon, lat, typ, state in view.get("sems") or []:
                x, y = pt(lon, lat)
                col = (LIGHT_COLOR.get(state, "#616161") if typ == io.TYPE_LIGHT
                       else ("#43a047" if state == io.GATE_OPEN else "#fb8c00"))
                c.create_oval(x - 5, y - 5, x + 5, y + 5, fill=col, outline="")

        c.create_polygon(cx, cy - 12, cx - 8, cy + 8, cx + 8, cy + 8,
                         fill="#eeeeee", outline="")
        c.create_text(cx + 12, cy, text="本车", anchor="w", fill="#9e9e9e",
                      font=("Consolas", 8))


def main():
    dry = "--dry" in sys.argv
    smoke = "--smoke" in sys.argv
    root = tk.Tk()
    app = App(root, dry=dry or smoke, fake=smoke)
    if smoke:
        root.update_idletasks()
        root.update()
        app.refresh(fake_snapshot())
        root.update()
        print("GUI smoke OK:界面构建与一帧刷新成功。")
        root.destroy()
        return 0
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())