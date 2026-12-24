"""行车记录:把每一拍的输入与决策落成 JSONL,供 replay.py 离线回放调参。

只在 `config.record.enabled` 为真(或命令行 `--record`)时启用,默认关闭。

格式(每行一个 JSON 对象):
  {"t":"meta","v":1,"ts":...,"cfg":{...},"hz":10}
  {"t":"f","ts":...,"state":{...},"route":[[x,z,d],...],"sems":[...],"vehs":[...],"out":[...]}

**路线去重**:相邻两拍路线几何几乎不变时只写 `"route":null`,回放时沿用上一条。
这是体积的关键——路线动辄几百点,每拍全写会让文件涨到几百 MB/小时。

文件超过 `max_mb` 自动滚动到 `<名>.1.jsonl`、`.2.jsonl`…,不覆盖旧数据。
"""

import json
import os
import time

KEYS = (
    "truck.world.placement", "truck.speed", "truck.effective.steering",
    "truck.navigation.speed.limit", "truck.navigation.distance",
    "truck.input.steering", "truck.input.throttle", "truck.input.brake",
    "truck.cruise_control", "frame.paused", "game.version",
    "job.destination.city.id", "job.planned_distance.km",
)


def _r(v, n=3):
    return round(v, n) if isinstance(v, float) else v


def _route_sig(pts):
    """路线指纹:点数 + 首尾与中间几点,足够识别"路线变了"。"""
    if not pts:
        return None
    idx = [0, len(pts) // 2, len(pts) - 1]
    return (len(pts), tuple((round(pts[i][0], 1), round(pts[i][1], 1)) for i in idx))


class Recorder:
    def __init__(self, path, cfg, max_mb=64.0):
        self.path = path
        self.max_bytes = int(max_mb * 1024 * 1024)
        self.part = 0
        self.n = 0
        self._sig = None
        self._fh = None
        self._cfg = cfg
        d = os.path.dirname(os.path.abspath(path))
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        self._open()

    def _open(self):
        p = self.path if self.part == 0 else "%s.%d%s" % (
            os.path.splitext(self.path)[0], self.part, os.path.splitext(self.path)[1])
        self._fh = open(p, "w", encoding="utf-8", newline="\n")
        self._bytes = 0
        self._sig = None                      # 新文件必须重写一次完整路线
        self._write({"t": "meta", "v": 1, "ts": time.time(), "hz": self._cfg["loop"]["tick_hz"],
                     "cfg": self._cfg, "started": time.strftime("%Y-%m-%d %H:%M:%S")})

    def _write(self, obj):
        line = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
        self._fh.write(line)
        self._bytes += len(line.encode("utf-8"))
        self.n += 1
        if self.n % 10 == 0:
            self._fh.flush()

    def frame(self, state, pts, sems, vehs, out, ts=None):
        if self._bytes > self.max_bytes:
            self._fh.close()
            self.part += 1
            self._open()
        sig = _route_sig(pts)
        same = (sig is not None and sig == self._sig)
        self._sig = sig
        st = {k: state[k] for k in KEYS if k in state}
        for k in state:
            if k.startswith("trailer.") and (k.endswith(".connected")
                                            or k.endswith(".world.placement")):
                st[k] = state[k]
        if "truck.world.placement" in st:
            st["truck.world.placement"] = [_r(v, 4) for v in st["truck.world.placement"]]
        if "trailer.0.world.placement" in st and isinstance(st["trailer.0.world.placement"], list):
            st["trailer.0.world.placement"] = [_r(v, 4) for v in st["trailer.0.world.placement"]]
        self._write({
            "t": "f", "ts": _r(time.time() if ts is None else ts, 3),
            "state": st,
            "route": None if same else [[_r(a, 2), _r(b, 2), _r(c, 1)] for a, b, c in pts[:200]],
            "sems": [[_r(s["x"], 2), _r(s["z"], 2), s["type"], s["state"]] for s in sems],
            "vehs": [[_r(t["x"], 2), _r(t["z"], 2), _r(t["len"], 2), _r(t["speed"], 2),
                      [_r(q, 4) for q in t["q"]],
                      [[_r(p["x"], 2), _r(p["z"], 2), _r(p["len"], 2),
                        [_r(q, 4) for q in p["q"]]] for p in (t.get("trailers") or ())]]
                     for t in vehs],
            "out": [_r(out.get("steer"), 4), _r(out.get("throttle"), 4), _r(out.get("brake"), 4),
                    _r(out.get("v_target"), 3), out.get("bind"), _r(out.get("off_m"), 3),
                    _r(out.get("remaining_m"), 1), _r(out.get("lead_gap_m"), 3)],
        })

    def close(self):
        if self._fh is not None:
            try:
                self._fh.flush()
                self._fh.close()
            finally:
                self._fh = None


def load(path):
    """读回记录 -> (meta, frames)。frames 里 route 已补齐,vehs/sems 还原成 dict。"""
    meta, frames, last_route = None, [], []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            o = json.loads(line)
            if o.get("t") == "meta":
                meta = o
                continue
            if o.get("t") != "f":
                continue
            if o.get("route") is not None:
                last_route = [tuple(p) for p in o["route"]]
            sems = [{"x": a, "z": b, "type": c, "state": d} for a, b, c, d in o.get("sems", [])]
            vehs = []
            for a, b, ln, sp, q, trs in o.get("vehs", []):
                vehs.append({"x": a, "z": b, "len": ln, "speed": sp, "q": tuple(q),
                             "trailers": [{"x": ta, "z": tb, "len": tl, "q": tuple(tq)}
                                          for ta, tb, tl, tq in trs]})
            frames.append({"ts": o.get("ts"), "state": o.get("state", {}),
                           "pts": last_route, "sems": sems, "vehs": vehs,
                           "out": o.get("out")})
    return meta, frames