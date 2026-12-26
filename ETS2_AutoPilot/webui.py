"""网页版上位机(标准库 http.server,零 pip,页面全内联,离线可用)。

  python webui.py                 启动并自动打开浏览器(仅本机可访问)
  python webui.py --dry           只读模式:显示决策但不向游戏发指令
  python webui.py --host 0.0.0.0  允许局域网访问(手机/平板可开,注意安全)
  python webui.py --port 8765     换端口
  python webui.py --no-browser    不自动开浏览器

同一套控制逻辑来自 runtime.py,与 gui.py / autopilot.py 完全一致。
"""

import argparse
import json
import os
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import ets2io as io
import runtime
import time as _time
import truckcal

HERE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(HERE, "config.json")

# 参数面板元数据:显示名 / 点分路径 / 显示倍数 / 单位 / 分组
PARAM_META = [
    ("最高车速", "speed.cap_mps", 3.6, "km/h", "速度"),
    ("横向加速度上限", "speed.a_lat_max_mps2", 1, "m/s²", "速度"),
    ("最大油门", "speed.max_throttle", 1, "0-1", "速度"),
    ("高速限速系数", "speed.limit_scale", 1, "倍", "速度"),
    ("前视距离基数", "route.lookahead_min_m", 1, "m", "循迹"),
    ("前视速度系数", "route.lookahead_k_s", 1, "s", "循迹"),
    ("偏离容忍", "route.off_route_m", 1, "m", "循迹"),
    ("终点接管距离", "route.arrive_m", 1, "m", "循迹"),
    ("转向量程系数", "steering.scale", 1, "倍", "转向"),
    ("转向符号", "steering.sign", 1, "±1", "转向"),
    ("轴距", "steering.wheelbase_m", 1, "m", "转向"),
    ("跟车时距", "follow.time_headway_s", 1, "s", "跟车"),
    ("最小间距", "follow.min_gap_m", 1, "m", "跟车"),
    ("车道半宽", "follow.lane_half_width_m", 1, "m", "跟车"),
    ("紧急制动间距", "follow.emergency_gap_m", 1, "m", "跟车"),
    ("红灯视距", "traffic_light.horizon_m", 1, "m", "红绿灯"),
    ("红灯横向走廊", "traffic_light.lateral_m", 1, "m", "红绿灯"),
    ("停车线余量", "traffic_light.stop_margin_m", 1, "m", "红绿灯"),
    ("挂车横向g缩放", "trailer.a_lat_scale", 1, "倍", "挂车/超车"),
    ("挂车最高速缩放", "trailer.cap_scale", 1, "倍", "挂车/超车"),
    ("挂车附加间距", "trailer.follow_gap_add_m", 1, "m", "挂车/超车"),
    ("挂车折角告警", "trailer.max_hitch_deg", 1, "°", "挂车/超车"),
    ("超车触发距离", "overtake.trigger_gap_m", 1, "m", "挂车/超车"),
    ("超车速度门槛", "overtake.min_speed_mps", 3.6, "km/h", "挂车/超车"),
    ("超车变道长度", "overtake.lane_change_len_m", 1, "m", "挂车/超车"),
    ("超车后侧净距", "overtake.clear_behind_m", 1, "m", "挂车/超车"),
    ("低油量自动找加油站", "refuel.enabled", 1, "开/关", "加油"),
    ("加油顺路横向上限", "refuel.route_lat_m", 1, "m", "加油"),
    ("加油最远距离", "refuel.max_cost_m", 1000, "km", "加油"),
]
ALLOWED = {p for _n, p, _m, _u, _g in PARAM_META}


def cfg_get(cfg, dotted):
    cur = cfg
    for k in dotted.split("."):
        cur = cur[k]
    return cur


def cfg_set(cfg, dotted, value):
    keys = dotted.split(".")
    cur = cfg
    for k in keys[:-1]:
        cur = cur[k]
    cur[keys[-1]] = value


class Hub:
    """持有 runner,给 HTTP 层用。"""

    def __init__(self, dry, record=False):
        self.dry = dry
        self.record = record
        self.lock = threading.Lock()
        self.runner = None
        self.err = None
        self.cfg = self._load()
        self.connect()

    def _load(self):
        c = io.load_config()
        if self.record:
            c.setdefault("record", {})["enabled"] = True   # 只在内存里开,不改磁盘配置
        return c

    def connect(self):
        with self.lock:
            if self.runner is not None:
                self.runner.stop()
                self.runner = None
            self.cfg = self._load()
            r, err = runtime.build(self.cfg, dry=self.dry)
            self.err = err
            if r is not None:
                r.start()
                self.runner = r
            return err

    def state(self):
        with self.lock:
            r = self.runner
        if r is None:
            return {"connected": False, "error": self.err, "dry": self.dry,
                    "logs": [], "lamps": {}}
        s = r.snapshot()
        probe = r._rd.probe() if hasattr(r._rd, "probe") else {}
        s["connected"] = True
        s["error"] = None
        s["logs"] = [{"t": t, "m": m} for t, m in list(r.logs)[-60:]]
        s["lamps"] = {"link": bool(s.get("link_ok")), "route": probe.get("route", False),
                      "sems": probe.get("sems", False), "traffic": probe.get("traffic", False),
                      "map": s.get("map_nodes", 0) > 0}
        return s

    def cmd(self, name):
        with self.lock:
            r = self.runner
        if name == "reconnect":
            return self.connect()
        if r is None:
            return "未连接"
        if name == "enable":
            r.set_enabled(True)
        elif name == "disable":
            r.set_enabled(False)
        elif name == "toggle":
            r.toggle()
        elif name == "estop":
            r.emergency_stop()
        else:
            return "未知命令"
        return None

    def apply(self, updates):
        with self.lock:
            changed, rejected = 0, []
            for dotted, raw in updates.items():
                if dotted not in ALLOWED:
                    rejected.append("%s:不在白名单" % dotted)
                    continue
                # 界面用显示单位(km/h 等),这里换算回 config 原始单位再校验
                mul = next((m for _n, p, m, _u, _g in PARAM_META if p == dotted), 1)
                if dotted == "refuel.enabled":
                    v = bool(raw) and str(raw).lower() not in ("0", "false", "off", "no", "")
                    cfg_set(self.cfg, dotted, v)
                    changed += 1
                    continue
                try:
                    v = float(raw) / mul
                except (TypeError, ValueError, ZeroDivisionError):
                    rejected.append("%s:不是数字" % dotted)
                    continue
                why = io.check_param(dotted, v)
                if why:
                    rejected.append("%s:%s" % (dotted, why))
                    continue
                cfg_set(self.cfg, dotted, v)
                changed += 1
            if changed:
                with open(CFG_PATH, "w", encoding="utf-8") as f:
                    json.dump(self.cfg, f, ensure_ascii=False, indent=2)
                if self.runner is not None:
                    self.runner.reload_config(self.cfg)
            for r in rejected:
                if self.runner is not None:
                    self.runner.log("参数被拒绝 " + r)
            return {"changed": changed, "rejected": rejected}

    def meta(self):
        out = []
        for n, p, m, u, g in PARAM_META:
            val = cfg_get(self.cfg, p)
            if p == "refuel.enabled":
                out.append({"name": n, "path": p, "mul": 1, "unit": u, "group": g,
                            "value": bool(val), "bool": True})
            elif p == "refuel.max_cost_m":
                # config 里是米,界面按 km 显示和编辑
                out.append({"name": n, "path": p, "mul": 1000, "unit": u, "group": g,
                            "value": float(val) / 1000.0})
            else:
                out.append({"name": n, "path": p, "mul": m, "unit": u, "group": g,
                            "value": val * m})
        return out

    def calibrate_truck(self, seconds=2.5):
        """换车后一键标定:读当前车辆遥测推导轴距 / 最大前轮转角并写回 config.json。

        轴距来自 truck.wheel.position(前轴/后轴 z 差),瞬时可得;
        最大前轮转角需要转向输入(effective.steering)样本,停车直行时采不到就保持原值。"""
        tt = io.TruckTel(self.cfg["trucktel"]["base"], self.cfg["trucktel"]["timeout_s"])
        s = tt.state()
        if not s:
            return {"ok": False, "error": "读不到 TruckTel 遥测(游戏在跑?)"}
        samples = []
        n = max(1, int(seconds / 0.25))
        for _ in range(n):
            s2 = tt.state() or s
            ws = s2.get("truck.wheel.steering") or []
            st = s2.get("truck.wheel.steerable") or []
            front = [w for w, f in zip(ws, st) if f]
            if front:
                samples.append((s2.get("truck.effective.steering"),
                                sum(front) / len(front)))
            _time.sleep(0.25)
        d = truckcal.derive(s, samples)
        if d["wheelbase_m"] is None:
            return {"ok": False, "error": "读不到车轮位置(需要 TruckTel 遥测 truck.wheel.position)"}
        changes = truckcal.apply_to_config(self.cfg, d)
        note = None
        if d.get("max_steer_rad") is None:
            note = ("已测到轴距 %.3fm,但没采到打方向样本(最大转角未知);"
                    "为避免转向增益失真,本次不改 config。请在行驶中打一下方向再点标定"
                    % d["wheelbase_m"])
        if changes:
            with open(CFG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=2)
            if self.runner is not None:
                self.runner.reload_config(self.cfg)
                for path, old, new in changes:
                    self.runner.log("换车标定:%s %s -> %s" % (
                        path, ("%.3f" % old) if old is not None else "无", "%.3f" % new))
        return {"ok": True, "derived": d, "changes": [
            {"path": p, "old": o, "new": v} for p, o, v in changes], "note": note}


PAGE = r"""<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ETS2 AutoPilot</title>
<style>
:root{
  --bg:#070b14; --panel:#131b2c; --panel2:#0f1626; --sunk:#0a0f1b;
  --line:#232e49; --line2:#2f3c5c;
  --txt:#e9eef8; --dim:#8b98b4; --faint:#5f6c88;
  --amber:#ffb020; --cyan:#38d9e8; --good:#3ddc84; --bad:#ff5a5a; --blue:#5b9dff;
}
*{box-sizing:border-box}
body{margin:0;color:var(--txt);min-height:100vh;padding:18px 16px 26px;
  font:14px/1.55 "Segoe UI","Microsoft YaHei",system-ui,sans-serif;
  background:
    radial-gradient(900px 460px at 12% -8%,rgba(255,176,32,.10) 0%,transparent 62%),
    radial-gradient(1000px 520px at 88% 0%,rgba(56,217,232,.09) 0%,transparent 60%),
    var(--bg)}
.wrap{width:100%;margin:0 auto}
h1{font-size:19px;margin:0;letter-spacing:.6px;font-weight:700}
.ic{width:16px;height:16px;flex:0 0 auto;fill:none;stroke:currentColor;
  stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.ic.lg{width:19px;height:19px}
.ic.xl{width:26px;height:26px;stroke-width:1.7}
header{display:flex;align-items:center;gap:13px;flex-wrap:wrap;margin-bottom:16px}
.logo{width:44px;height:44px;flex:0 0 auto;display:grid;place-items:center;border-radius:13px;
  color:#20140a;background:linear-gradient(140deg,#ffcb5c,#ff8a3d);
  box-shadow:0 6px 18px -6px rgba(255,150,40,.65)}
.titles{min-width:0}
.sub{font-size:11.5px;color:var(--faint);letter-spacing:2.4px}
.badge{display:inline-flex;align-items:center;gap:6px;padding:5px 11px;border-radius:999px;
  font-size:12px;font-weight:600;background:var(--panel2);border:1px solid var(--line);color:var(--dim)}
.badge.live{color:#06210f;background:linear-gradient(140deg,#5ff0a4,#28c46f);border-color:transparent}
.badge.dry{color:#241703;background:linear-gradient(140deg,#ffcb5c,#ffa021);border-color:transparent}
.badge.rec{color:#fff;background:linear-gradient(140deg,#ff7a7a,#d63a3a);border-color:transparent}
.badge.rec[hidden]{display:none}
.pills{display:flex;gap:7px;flex-wrap:wrap;margin-left:auto;min-width:0}
.pill{display:inline-flex;align-items:center;gap:6px;font-size:12px;color:var(--dim);
  background:var(--panel2);border:1px solid var(--line);border-radius:999px;padding:4px 11px 4px 9px}
.pill.ok{color:#c9f5dd;border-color:rgba(61,220,132,.35)}
.pill.no{color:#ffc9c9;border-color:rgba(255,90,90,.4)}
.pill .ic{width:14px;height:14px}
.pill.ok .ic{color:var(--good)}
.pill.no .ic{color:var(--bad)}
.grid{display:grid;grid-template-columns:minmax(288px,1fr) minmax(360px,2.7fr) minmax(288px,1fr);
  gap:14px;align-items:stretch}
@media(max-width:1180px){.grid{grid-template-columns:1fr 1fr}.view{grid-column:1/-1;order:-1}}
@media(max-width:760px){.grid{grid-template-columns:minmax(0,1fr)}body{padding:14px 12px 22px}}
.card{min-width:0;padding:15px;border-radius:16px;border:1px solid var(--line);
  background:linear-gradient(180deg,var(--panel) 0%,#0d1422 100%);
  box-shadow:inset 0 1px 0 rgba(255,255,255,.045),0 14px 30px -20px #000}
.card h2{display:flex;align-items:center;gap:7px;margin:0 0 12px;font-size:11.5px;font-weight:700;
  text-transform:uppercase;letter-spacing:1.5px;color:var(--dim)}
.card h2 .ic{color:var(--amber)}
.cluster{position:relative;display:grid;place-items:center;margin:2px 0 6px}
.speedo{width:100%;max-width:212px;height:auto;display:block;overflow:visible}
.speedo .trk{fill:none;stroke:#1b2438;stroke-width:11;stroke-linecap:round}
.speedo .val{fill:none;stroke:url(#gArc);stroke-width:11;stroke-linecap:round;
  transition:stroke-dasharray .18s linear;filter:drop-shadow(0 0 6px rgba(56,217,232,.45))}
.speedo .tick{stroke:#33405f;stroke-width:1.6;stroke-linecap:round}
.speedo .tick.maj{stroke:#55648a;stroke-width:2}
.speedo .tl{fill:var(--faint);font:9px Consolas,monospace;text-anchor:middle}
.speedo .tgt{stroke:var(--amber);stroke-width:3;stroke-linecap:round;
  filter:drop-shadow(0 0 5px rgba(255,176,32,.7))}
.readout{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);
  text-align:center;pointer-events:none}
.readout .big{font:700 44px/1 Consolas,"SF Mono",monospace;font-variant-numeric:tabular-nums;
  letter-spacing:-1px;text-shadow:0 0 22px rgba(56,217,232,.28)}
.readout .unit{font-size:10.5px;color:var(--faint);letter-spacing:2.5px;margin-top:2px}
.readout .tgtxt{font-size:11.5px;color:var(--dim);margin-top:7px}
.readout .tgtxt b{color:var(--amber);font-family:Consolas,monospace;font-size:13px}
.pedals{display:grid;gap:6px;margin:10px 0 12px}
.pedal{display:flex;align-items:center;gap:8px;font-size:11.5px;color:var(--dim)}
.pedal .pl{display:inline-flex;align-items:center;gap:5px;width:62px;flex:0 0 auto}
.pedal .pl .ic{width:14px;height:14px;color:var(--faint)}
.track{position:relative;flex:1;min-width:0;height:7px;border-radius:999px;background:var(--sunk);
  border:1px solid var(--line);overflow:hidden}
.track.steer::after{content:"";position:absolute;left:50%;top:0;bottom:0;width:1px;background:var(--line2)}
.fill{position:absolute;top:0;bottom:0;left:0;width:0;border-radius:999px;transition:width .15s,left .15s}
.fill.thr{background:linear-gradient(90deg,#2aa866,#5ff0a4)}
.fill.brk{background:linear-gradient(90deg,#b83232,#ff7a7a)}
.fill.str{background:linear-gradient(90deg,#2b7fd4,#7cc4ff)}
.pv{width:46px;flex:0 0 auto;text-align:right;font-family:Consolas,monospace;color:var(--txt)}
.bindwrap{margin-bottom:12px}
.bind{display:inline-flex;align-items:center;gap:7px;padding:6px 12px;border-radius:9px;
  font-weight:700;font-size:12.5px;background:rgba(255,176,32,.13);color:var(--amber);
  border:1px solid rgba(255,176,32,.34)}
.bind.red{background:rgba(255,90,90,.13);color:#ff8f8f;border-color:rgba(255,90,90,.36)}
.bind.blue{background:rgba(91,157,255,.13);color:#9cc6ff;border-color:rgba(91,157,255,.36)}
.bind.mute{background:var(--panel2);color:var(--dim);border-color:var(--line)}
.rows{display:grid;grid-template-columns:auto minmax(0,1fr);gap:6px 10px;font-size:12.5px;
  padding-top:11px;border-top:1px solid var(--line)}
.rows .k{display:inline-flex;align-items:center;gap:6px;color:var(--dim)}
.rows .k .ic{width:13px;height:13px;color:var(--faint)}
.rows .v{font-family:Consolas,monospace;text-align:right;overflow-wrap:anywhere;
  font-variant-numeric:tabular-nums}
.card.view,.card.data{display:flex;flex-direction:column}
.card.data .logh{margin-top:14px}
.card.data #log{flex:1;min-height:118px;height:auto}
canvas{width:100%;max-width:100%;flex:1;min-height:470px;display:block;border-radius:12px;
  background:radial-gradient(120% 90% at 50% 100%,#0c1322 0%,#060a12 70%);
  border:1px solid var(--line)}
.legend{font-size:11px;color:var(--dim);margin-top:9px;display:flex;gap:13px;flex-wrap:wrap}
.legend span{display:inline-flex;align-items:center;gap:5px}
.legend i{width:9px;height:9px;border-radius:3px;flex:0 0 auto}
.pgroup{margin-bottom:9px}
.pgroup .t{display:flex;align-items:center;gap:6px;font-size:11px;color:var(--cyan);
  margin:10px 0 5px;letter-spacing:.8px;font-weight:600}
.pgroup .t .ic{width:14px;height:14px}
.prow{display:flex;align-items:center;gap:7px;margin:4px 0}
.prow label{flex:1;min-width:0;font-size:12px;color:var(--dim)}
.prow input{width:68px;flex:0 0 auto;background:var(--sunk);border:1px solid var(--line);
  color:var(--txt);border-radius:7px;padding:5px 7px;font-family:Consolas,monospace;font-size:12px;
  text-align:right}
.prow input:focus{outline:none;border-color:var(--cyan);box-shadow:0 0 0 3px rgba(56,217,232,.14)}
.prow .u{font-size:11px;color:var(--faint);width:34px;flex:0 0 auto}
button{display:inline-flex;align-items:center;justify-content:center;gap:8px;cursor:pointer;
  border:none;border-radius:12px;font-weight:700;font-size:14px;padding:13px 20px;color:#06210f;
  background:linear-gradient(140deg,#5ff0a4,#28c46f);transition:filter .15s,transform .08s;
  box-shadow:0 10px 24px -14px rgba(40,196,111,.9)}
button:hover{filter:brightness(1.1)}
button:active{transform:translateY(1px)}
button.stop{color:#fff;background:linear-gradient(140deg,#ff7a7a,#d63a3a);
  box-shadow:0 10px 24px -14px rgba(214,58,58,.9)}
button.ghost{width:100%;margin-top:7px;font-size:12px;font-weight:600;padding:9px 12px;
  color:var(--txt);background:var(--panel2);border:1px solid var(--line);box-shadow:none}
button.ghost:hover{border-color:var(--line2);background:#141d31}
.bar{display:flex;gap:11px;align-items:center;flex-wrap:wrap;margin-top:15px}
.hint{font-size:11.5px;color:var(--faint)}
#log{background:var(--sunk);border:1px solid var(--line);border-radius:11px;padding:10px 12px;
  height:148px;overflow:auto;font:12px/1.65 Consolas,monospace;color:#b9c4dc;
  overflow-wrap:anywhere}
#log .t{color:#55617c;margin-right:8px}
.err{display:flex;gap:8px;align-items:flex-start;background:rgba(255,90,90,.11);
  border:1px solid rgba(255,90,90,.38);color:#ffb3b3;padding:11px 13px;border-radius:12px;
  margin-bottom:13px;font-size:13px}
.err[hidden]{display:none}
.tag{color:var(--faint);font-size:11.5px;margin-top:9px;overflow-wrap:anywhere}
/* 超宽屏(≥2000px):整体放大一档,避免三列被拉宽后内容显得空荡 */
@media(min-width:2000px){
  body{font-size:16px}
  h1{font-size:23px}
  .sub{font-size:13px}
  .logo{width:52px;height:52px;border-radius:15px}
  .ic{width:18px;height:18px}
  .ic.lg{width:21px;height:21px}
  .ic.xl{width:30px;height:30px}
  .card{padding:20px;border-radius:18px}
  .card h2{font-size:13px;margin-bottom:14px}
  .badge,.pill{font-size:13px}
  .speedo{max-width:300px}
  .readout .unit{font-size:12px}
  .readout .tgtxt{font-size:13px}
  .pedal{font-size:13px}
  .pedal .pl{width:76px}
  .pv{width:58px}
  .track{height:9px}
  .bind{font-size:14px;padding:8px 14px}
  .rows{font-size:14px;gap:8px 12px}
  .prow label{font-size:13.5px}
  .prow input{width:88px;font-size:13.5px;padding:7px 9px}
  .prow .u{font-size:12px;width:44px}
  .pgroup .t{font-size:12.5px}
  button{font-size:15.5px;padding:15px 24px}
  button.ghost{font-size:13.5px;padding:11px 14px}
  #log{font-size:13px}
  .legend,.tag,.hint{font-size:12.5px}
}
/* 宽屏且够高时:整页锁在一屏内,画布/日志自适应收缩,
   底部「启用/急停」永远可见(浏览器放大后也不用滚动去找按钮)。
   卡片内容放不下时卡片内部滚动,不撑长整页。 */
@media (min-width:1181px) and (min-height:600px){
  body{height:100vh;height:100dvh;overflow:hidden}
  .wrap{height:100%;display:flex;flex-direction:column;min-height:0}
  header,.bar,#err{flex:0 0 auto}
  .grid{flex:1 1 auto;min-height:0;grid-auto-rows:minmax(0,1fr)}
  .card{min-height:0;overflow:auto;scrollbar-width:thin;scrollbar-color:#2f3c5c transparent}
  .card.view,.card.params{overflow:hidden;display:flex;flex-direction:column}
  .card.data{display:flex;flex-direction:column}
  .card.data #log{flex:1 1 auto;min-height:56px}
  .card.data .rows{gap:5px 10px}
  .card.data .pedals{margin:8px 0 10px}
  .card.data .bindwrap{margin-bottom:10px}
  .card.params #params{flex:1 1 auto;min-height:0;overflow:auto;
    scrollbar-width:thin;scrollbar-color:#2f3c5c transparent}
  .card.params button{flex:0 0 auto}
  .speedo{max-width:min(clamp(190px,12vw,320px),26vh)}
  .readout .big{font-size:clamp(28px,5.4vh,52px)}
  canvas{min-height:140px}
  #params::-webkit-scrollbar,.card::-webkit-scrollbar{width:8px;height:8px}
  #params::-webkit-scrollbar-thumb,.card::-webkit-scrollbar-thumb{background:#2f3c5c;border-radius:8px}
  #params::-webkit-scrollbar-track,.card::-webkit-scrollbar-track{background:transparent}
}
</style></head><body>
<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>
<!-- 图标:Tabler Icons v3.31.0 (MIT, (c) Paweł Kuna),内联以保证离线可用 -->
<symbol id="i-truck" viewBox="0 0 24 24"><path d="M7 17m-2 0a2 2 0 1 0 4 0a2 2 0 1 0 -4 0"/><path d="M17 17m-2 0a2 2 0 1 0 4 0a2 2 0 1 0 -4 0"/><path d="M5 17h-2v-11a1 1 0 0 1 1 -1h9v12m-4 0h6m4 0h2v-6h-8m0 -5h5l3 5"/></symbol>
<symbol id="i-truck-delivery" viewBox="0 0 24 24"><path d="M7 17m-2 0a2 2 0 1 0 4 0a2 2 0 1 0 -4 0"/><path d="M17 17m-2 0a2 2 0 1 0 4 0a2 2 0 1 0 -4 0"/><path d="M5 17h-2v-4m-1 -8h11v12m-4 0h6m4 0h2v-6h-8m0 -5h5l3 5"/><path d="M3 9l4 0"/></symbol>
<symbol id="i-traffic-lights" viewBox="0 0 24 24"><path d="M7 2m0 5a5 5 0 0 1 5 -5h0a5 5 0 0 1 5 5v10a5 5 0 0 1 -5 5h0a5 5 0 0 1 -5 -5z"/><path d="M12 7m-1 0a1 1 0 1 0 2 0a1 1 0 1 0 -2 0"/><path d="M12 12m-1 0a1 1 0 1 0 2 0a1 1 0 1 0 -2 0"/><path d="M12 17m-1 0a1 1 0 1 0 2 0a1 1 0 1 0 -2 0"/></symbol>
<symbol id="i-steering-wheel" viewBox="0 0 24 24"><path d="M12 12m-9 0a9 9 0 1 0 18 0a9 9 0 1 0 -18 0"/><path d="M12 12m-2 0a2 2 0 1 0 4 0a2 2 0 1 0 -4 0"/><path d="M12 14l0 7"/><path d="M10 12l-6.75 -2"/><path d="M14 12l6.75 -2"/></symbol>
<symbol id="i-gauge" viewBox="0 0 24 24"><path d="M12 12m-9 0a9 9 0 1 0 18 0a9 9 0 1 0 -18 0"/><path d="M12 12m-1 0a1 1 0 1 0 2 0a1 1 0 1 0 -2 0"/><path d="M13.41 10.59l2.59 -2.59"/><path d="M7 12a5 5 0 0 1 5 -5"/></symbol>
<symbol id="i-route" viewBox="0 0 24 24"><path d="M3 19a2 2 0 1 0 4 0a2 2 0 0 0 -4 0"/><path d="M19 7a2 2 0 1 0 0 -4a2 2 0 0 0 0 4z"/><path d="M11 19h5.5a3.5 3.5 0 0 0 0 -7h-8a3.5 3.5 0 0 1 0 -7h4.5"/></symbol>
<symbol id="i-road" viewBox="0 0 24 24"><path d="M4 19l4 -14"/><path d="M16 5l4 14"/><path d="M12 8v-2"/><path d="M12 13v-2"/><path d="M12 18v-2"/></symbol>
<symbol id="i-map-2" viewBox="0 0 24 24"><path d="M12 18.5l-3 -1.5l-6 3v-13l6 -3l6 3l6 -3v7.5"/><path d="M9 4v13"/><path d="M15 7v5.5"/><path d="M21.121 20.121a3 3 0 1 0 -4.242 0c.418 .419 1.125 1.045 2.121 1.879c1.051 -.89 1.759 -1.516 2.121 -1.879z"/><path d="M19 18v.01"/></symbol>
<symbol id="i-alert-triangle" viewBox="0 0 24 24"><path d="M12 9v4"/><path d="M10.363 3.591l-8.106 13.534a1.914 1.914 0 0 0 1.636 2.871h16.214a1.914 1.914 0 0 0 1.636 -2.87l-8.106 -13.536a1.914 1.914 0 0 0 -3.274 0z"/><path d="M12 16h.01"/></symbol>
<symbol id="i-power" viewBox="0 0 24 24"><path d="M7 6a7.75 7.75 0 1 0 10 0"/><path d="M12 4l0 8"/></symbol>
<symbol id="i-hand-stop" viewBox="0 0 24 24"><path d="M8 13v-7.5a1.5 1.5 0 0 1 3 0v6.5"/><path d="M11 5.5v-2a1.5 1.5 0 1 1 3 0v8.5"/><path d="M14 5.5a1.5 1.5 0 0 1 3 0v6.5"/><path d="M17 7.5a1.5 1.5 0 0 1 3 0v8.5a6 6 0 0 1 -6 6h-2h.208a6 6 0 0 1 -5.012 -2.7a69.74 69.74 0 0 1 -.196 -.3c-.312 -.479 -1.407 -2.388 -3.286 -5.728a1.5 1.5 0 0 1 .536 -2.022a1.867 1.867 0 0 1 2.28 .28l1.47 1.47"/></symbol>
<symbol id="i-plug-connected" viewBox="0 0 24 24"><path d="M7 12l5 5l-1.5 1.5a3.536 3.536 0 1 1 -5 -5l1.5 -1.5z"/><path d="M17 12l-5 -5l1.5 -1.5a3.536 3.536 0 1 1 5 5l-1.5 1.5z"/><path d="M3 21l2.5 -2.5"/><path d="M18.5 5.5l2.5 -2.5"/><path d="M10 11l-2 2"/><path d="M13 14l-2 2"/></symbol>
<symbol id="i-refresh" viewBox="0 0 24 24"><path d="M20 11a8.1 8.1 0 0 0 -15.5 -2m-.5 -4v4h4"/><path d="M4 13a8.1 8.1 0 0 0 15.5 2m.5 4v-4h-4"/></symbol>
<symbol id="i-adjustments" viewBox="0 0 24 24"><path d="M4 10a2 2 0 1 0 4 0a2 2 0 0 0 -4 0"/><path d="M6 4v4"/><path d="M6 12v8"/><path d="M10 16a2 2 0 1 0 4 0a2 2 0 0 0 -4 0"/><path d="M12 4v10"/><path d="M12 18v2"/><path d="M16 7a2 2 0 1 0 4 0a2 2 0 0 0 -4 0"/><path d="M18 4v1"/><path d="M18 9v11"/></symbol>
<symbol id="i-terminal-2" viewBox="0 0 24 24"><path d="M8 9l3 3l-3 3"/><path d="M13 15l3 0"/><path d="M3 4m0 2a2 2 0 0 1 2 -2h14a2 2 0 0 1 2 2v12a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2z"/></symbol>
<symbol id="i-flag-3" viewBox="0 0 24 24"><path d="M5 14h14l-4.5 -4.5l4.5 -4.5h-14v16"/></symbol>
<symbol id="i-ruler-measure" viewBox="0 0 24 24"><path d="M19.875 12c.621 0 1.125 .512 1.125 1.143v5.714c0 .631 -.504 1.143 -1.125 1.143h-15.875a1 1 0 0 1 -1 -1v-5.857c0 -.631 .504 -1.143 1.125 -1.143h15.75z"/><path d="M9 12v2"/><path d="M6 12v3"/><path d="M12 12v3"/><path d="M18 12v3"/><path d="M15 12v2"/><path d="M3 3v4"/><path d="M3 5h18"/><path d="M21 3v4"/></symbol>
<symbol id="i-gas-station" viewBox="0 0 24 24"><path d="M14 11h1a2 2 0 0 1 2 2v3a1.5 1.5 0 0 0 3 0v-7l-3 -3"/><path d="M4 20v-14a2 2 0 0 1 2 -2h6a2 2 0 0 1 2 2v14"/><path d="M3 20l12 0"/><path d="M18 7v1a1 1 0 0 0 1 1h1"/><path d="M4 11l10 0"/></symbol>
</defs></svg>
<div class="wrap">
<header>
  <div class="logo"><svg class="ic xl"><use href="#i-truck-delivery"/></svg></div>
  <div class="titles">
    <h1>ETS2 AutoPilot</h1>
    <div class="sub">循迹 · 红绿灯 · 跟车</div>
  </div>
  <span class="badge" id="mode">连接中…</span>
  <span class="badge" id="stateBadge">—</span>
  <span class="badge" id="ctlBadge">—</span>
  <span class="badge rec" id="recBadge" hidden>● REC</span>
  <div class="pills" id="pills"></div>
</header>
<div id="err" class="err" hidden></div>
<div class="grid">
  <section class="card data">
    <h2><svg class="ic"><use href="#i-gauge"/></svg>仪表</h2>
    <div class="cluster">
      <svg class="speedo" viewBox="0 0 140 140">
        <defs><linearGradient id="gArc" x1="0" y1="1" x2="1" y2="0">
          <stop offset="0" stop-color="#2aa866"/><stop offset=".5" stop-color="#38d9e8"/>
          <stop offset="1" stop-color="#ffb020"/>
        </linearGradient></defs>
        <path class="trk" d="M21.5 98 A56 56 0 1 1 118.5 98" pathLength="100"/>
        <path class="val" id="arcVal" d="M21.5 98 A56 56 0 1 1 118.5 98"
              pathLength="100" stroke-dasharray="0 100"/>
        <g id="ticks"></g>
        <line class="tgt" id="tgtTick" x1="70" y1="14" x2="70" y2="26"/>
      </svg>
      <div class="readout">
        <div class="big" id="gSpeed">0</div>
        <div class="unit">KM/H</div>
        <div class="tgtxt">目标 <b id="gTarget">0</b></div>
      </div>
    </div>
    <div class="pedals">
      <div class="pedal">
        <span class="pl"><svg class="ic"><use href="#i-gas-station"/></svg>油门</span>
        <div class="track"><i class="fill thr" id="barThr"></i></div>
        <span class="pv" id="valThr">0.00</span>
      </div>
      <div class="pedal">
        <span class="pl"><svg class="ic"><use href="#i-hand-stop"/></svg>刹车</span>
        <div class="track"><i class="fill brk" id="barBrk"></i></div>
        <span class="pv" id="valBrk">0.00</span>
      </div>
      <div class="pedal">
        <span class="pl"><svg class="ic"><use href="#i-steering-wheel"/></svg>转向</span>
        <div class="track steer"><i class="fill str" id="barStr"></i></div>
        <span class="pv" id="valStr">0.000</span>
      </div>
    </div>
    <div class="bindwrap"><span class="bind" id="bind">—</span></div>
    <div class="rows" id="rows"></div>
    <div class="tag" id="tag"></div>
    <h2 class="logh"><svg class="ic"><use href="#i-terminal-2"/></svg>日志</h2>
    <div id="log"></div>
  </section>
  <section class="card view">
    <h2><svg class="ic"><use href="#i-route"/></svg>俯视图 · 前方为上</h2>
    <canvas id="cv"></canvas>
    <div class="legend">
      <span><i style="background:#5b9dff"></i>导航路线</span>
      <span><i style="background:#ff5a5a"></i>红灯</span>
      <span><i style="background:#3ddc84"></i>绿灯</span>
      <span><i style="background:#ffb020"></i>道闸</span>
      <span><i style="background:#7f8cab"></i>交通车 / 挂车</span>
      <span><i style="background:rgba(56,217,232,.35)"></i>跟车走廊</span>
    </div>
  </section>
  <section class="card params">
    <h2><svg class="ic"><use href="#i-adjustments"/></svg>参数 · 应用即生效</h2>
    <div id="params"></div>
    <button class="ghost" id="apply"><svg class="ic"><use href="#i-adjustments"/></svg>应用参数并写回 config.json</button>
    <button class="ghost" id="calibrate"><svg class="ic"><use href="#i-steering-wheel"/></svg>换车一键标定(轴距/转向)</button>
    <button class="ghost" id="reconnect"><svg class="ic"><use href="#i-refresh"/></svg>重新连接</button>
  </section>
</div>
<div class="bar">
  <button id="toggle"><svg class="ic lg"><use href="#i-power"/></svg><span>启用控制</span></button>
  <button class="stop" id="estop"><svg class="ic lg"><use href="#i-hand-stop"/></svg>急停 / 归零</button>
  <span class="hint">F8 开关 · F9 退出 · 关闭服务自动归零 · 仅单机使用</span>
</div>
</div>
<script>
const $ = s => document.querySelector(s);
let META = [], lastLog = 0, alive = true;

const PILL = {link:['TruckTel','plug-connected'],route:['路线','route'],
              sems:['红绿灯','traffic-lights'],traffic:['车流','truck'],map:['地图','map-2']};
const GICON = {'速度':'gauge','循迹':'route','转向':'steering-wheel',
               '跟车':'truck','红绿灯':'traffic-lights','挂车/超车':'truck-delivery',
               '加油':'gas-station'};
const VMAX = 100;                       // 表盘满量程 km/h
const svg = (n,cls) => `<svg class="ic ${cls||''}"><use href="#i-${n}"/></svg>`;
const clamp01 = v => Math.max(0, Math.min(1, v));

function setErr(msg){
  const b = $('#err');
  if(!msg){ b.hidden = true; return; }
  b.hidden = false;
  b.innerHTML = svg('alert-triangle','lg') + '<span></span>';
  b.querySelector('span').textContent = msg;
}

async function api(path, body){
  const opt = body ? {method:'POST',headers:{'Content-Type':'application/json'},
                      body:JSON.stringify(body)} : {};
  const r = await fetch(path, opt);
  return r.json();
}

function buildTicks(){
  let h = '';
  for(let v=0; v<=VMAX; v+=10){
    const maj = v % 20 === 0;
    const a = (150 + 240*v/VMAX) * Math.PI/180;
    const c = Math.cos(a), s = Math.sin(a);
    const r0 = maj ? 43 : 47, r1 = 50;
    h += `<line class="tick${maj?' maj':''}" x1="${(70+r0*c).toFixed(1)}" y1="${(70+r0*s).toFixed(1)}"`
       + ` x2="${(70+r1*c).toFixed(1)}" y2="${(70+r1*s).toFixed(1)}"/>`;
    if(maj) h += `<text class="tl" x="${(70+35*c).toFixed(1)}" y="${(73+35*s).toFixed(1)}">${v}</text>`;
  }
  $('#ticks').innerHTML = h;
}

function buildParams(){
  const groups = {};
  META.forEach(m => (groups[m.group] = groups[m.group] || []).push(m));
  $('#params').innerHTML = Object.entries(groups).map(([g, items]) =>
    `<div class="pgroup"><div class="t">${svg(GICON[g]||'adjustments')}${g}</div>` + items.map(m =>
      m.bool
        ? `<div class="prow"><label>${m.name}</label>
           <input type="checkbox" data-path="${m.path}" data-bool="1" ${m.value?'checked':''} style="width:18px;height:18px">
           <span class="u">${m.value?'开':'关'}</span></div>`
        : `<div class="prow"><label>${m.name}</label>
           <input data-path="${m.path}" data-mul="${m.mul}" value="${(+m.value).toPrecision(4)*1}">
           <span class="u">${m.unit}</span></div>`).join('') + '</div>').join('');
}

function rows(s){
  const f = (v,u,d=1) => v==null ? '—' : (+v).toFixed(d)+u;
  const data = [
    ['steering-wheel','实际转向', (s.eff_steer??0).toFixed(3)],
    ['route','偏离路线', f(s.off_m,' m')],
    ['flag-3','距终点', s.remaining_m==null?'—':Math.round(s.remaining_m)+' m'],
    ['truck','前车间距', f(s.lead_gap_m,' m')],
    ['gas-station','燃油',
     s.fuel_l==null ? '—'
       : ((+s.fuel_l).toFixed(0) + (s.fuel_cap_l ? '/' + (+s.fuel_cap_l).toFixed(0) : '') + ' L'
          + (s.fuel_range_km!=null ? ' · 续航' + Math.round(s.fuel_range_km) + 'km' : '')
          + (s.engine_on===false ? ' · 发动机熄火!' : '')
          + (s.fuel_warning ? ' · 低油量!' : ''))],
    ['road','路线点/灯/车', (s.route_pts??0)+' / '+(s.n_sem??0)+' / '+(s.n_veh??0)],
    ['map-2','地图节点', s.map_nodes??0],
    ['truck-delivery','挂车 / 折角',
     s.trailer ? ('带挂车' + (s.hitch_deg!=null ? ' ' + (+s.hitch_deg).toFixed(0) + '°' : '')
                 + (s.trailer_shift_m > 0.05 ? ' · 让线' + (+s.trailer_shift_m).toFixed(1) + 'm'
                    : (Math.abs(s.trailer_cut_m||0) > 0.15 ? ' · 越界' + (+s.trailer_cut_m).toFixed(1) + 'm' : ''))) : '无'],
    ['road','超车', (s.overtake || '') + (s.overtake_why ? ' · ' + s.overtake_why : '')],
  ];
  $('#rows').innerHTML = data.map(([ic,k,v]) =>
    `<div class="k">${svg(ic)}${k}</div><div class="v">${v}</div>`).join('');
}

// ------------------------------ 俯视图 ------------------------------
function rr(x,a,b,w,h,r){
  r = Math.max(0, Math.min(r, w/2, h/2));
  x.beginPath();
  x.moveTo(a+r,b);
  x.arcTo(a+w,b,a+w,b+h,r); x.arcTo(a+w,b+h,a,b+h,r);
  x.arcTo(a,b+h,a,b,r);     x.arcTo(a,b,a+w,b,r);
  x.closePath();
}

function drawTruck(x,a,b,w,h,ego){
  const top = b - h*0.62, left = a - w/2, pad = Math.max(0.6, w*0.05);
  const g = x.createLinearGradient(left,top,left,top+h);
  if(ego){ g.addColorStop(0,'#3a86c8'); g.addColorStop(1,'#16324f'); }
  else   { g.addColorStop(0,'#3c4763'); g.addColorStop(1,'#212a40'); }
  rr(x,left,top,w,h,w*0.22);
  x.fillStyle = g; x.fill();
  x.strokeStyle = ego ? '#8ccdff' : '#8b98b4'; x.lineWidth = ego ? Math.max(1.4,w*0.06) : Math.max(1,w*0.04);
  x.stroke();
  rr(x,left+pad,top+pad,w-pad*2,h*0.32,w*0.18);          // 驾驶室
  x.fillStyle = ego ? 'rgba(140,205,255,.38)' : 'rgba(180,192,214,.20)'; x.fill();
  if(ego){
    const lw = Math.max(2.2, w*0.18), lh = Math.max(1.8, w*0.14);
    x.fillStyle = '#ffe0a0'; x.shadowColor = '#ffb020'; x.shadowBlur = Math.max(9, w*0.6);
    x.fillRect(left+pad,top+pad,lw,lh);
    x.fillRect(left+w-pad-lw,top+pad,lw,lh);
    x.shadowBlur = 0;
  }
}

function drawLight(x,a,b,st,S){
  const w = Math.max(10, 2.3*S), h = w*2.25, left = a-w/2, top = b-h/2;
  rr(x,left,top,w,h,w*0.3);
  x.fillStyle = '#0c1322'; x.fill();
  x.strokeStyle = '#3b4a6d'; x.lineWidth = Math.max(1, S*0.16); x.stroke();
  const on = (st===2||st===1) ? 0 : (st===8 ? 2 : ((st===4||st===32) ? 1 : -1));
  const cols = ['#ff5a5a','#ffb020','#3ddc84'];
  for(let i=0;i<3;i++){
    x.beginPath(); x.arc(a, top+h*0.22+i*h*0.28, w*0.26, 0, 7);
    if(i===on){ x.fillStyle = cols[i]; x.shadowColor = cols[i]; x.shadowBlur = w; }
    else { x.fillStyle = '#1e2739'; x.shadowBlur = 0; }
    x.fill(); x.shadowBlur = 0;
  }
}

function drawGate(x,a,b,st,S){
  const open = st===3, w = Math.max(20, 4.6*S), h = Math.max(4.5, S);
  x.save(); x.translate(a,b); if(open) x.rotate(-1.15);
  rr(x,-w/2,-h/2,w,h,h*0.45);
  x.fillStyle = open ? 'rgba(61,220,132,.85)' : '#ffb020'; x.fill();
  x.strokeStyle = '#0c1322'; x.lineWidth = 1; x.stroke();
  x.restore();
}

function draw(view){
  const cv = $('#cv'), dpr = devicePixelRatio||1;
  const W = cv.clientWidth, H = cv.clientHeight;
  if(W < 50 || H < 50) return;
  cv.width = W*dpr; cv.height = H*dpr;
  const x = cv.getContext('2d'); x.setTransform(dpr,0,0,dpr,0,0);
  x.clearRect(0,0,W,H);
  const S = Math.max(2.2, Math.min(H/135, 14)), cx = W/2, cy = H/2;
  const P = (lon,lat) => [cx+lat*S, cy-lon*S];

  const half = (view && view.lane_half) || 2.2;
  x.fillStyle = 'rgba(56,217,232,.075)';
  x.fillRect(cx-half*S, 0, half*2*S, H);
  x.strokeStyle = 'rgba(56,217,232,.30)'; x.lineWidth = 1; x.setLineDash([4,5]);
  x.beginPath();
  x.moveTo(cx-half*S,0); x.lineTo(cx-half*S,H);
  x.moveTo(cx+half*S,0); x.lineTo(cx+half*S,H);
  x.stroke(); x.setLineDash([]);

  const fs = Math.max(10, Math.round(S*1.7));
  x.strokeStyle = '#151d2e'; x.fillStyle = '#4a5674'; x.font = fs+'px Consolas'; x.lineWidth = 1;
  for(let d=-60; d<=140; d+=20){
    const [,y] = P(d,0); if(y < fs+2 || y > H-2) continue;
    x.beginPath(); x.moveTo(0,y); x.lineTo(W,y); x.stroke();
    x.fillText((d>=0?'+':'')+d+'m', 6, y-4);
  }

  if(!view) return;
  const hz = view.horizon || 90, [,hy] = P(hz,0);
  if(hy > fs && hy < H){
    x.strokeStyle = 'rgba(255,176,32,.32)'; x.setLineDash([6,6]);
    x.beginPath(); x.moveTo(0,hy); x.lineTo(W,hy); x.stroke(); x.setLineDash([]);
    x.fillStyle = 'rgba(255,176,32,.75)';
    x.fillText('跟车视距 '+hz+'m', Math.max(6, W-fs*11), hy-5);
  }

  const r = view.route||[];
  if(r.length > 1){
    x.lineJoin = x.lineCap = 'round';
    x.beginPath();
    r.forEach(([lon,lat],i)=>{const[a,b]=P(lon,lat); i?x.lineTo(a,b):x.moveTo(a,b);});
    x.strokeStyle = 'rgba(91,157,255,.20)'; x.lineWidth = Math.max(6, S*1.9); x.stroke();
    x.strokeStyle = '#5b9dff'; x.lineWidth = Math.max(2.4, S*0.5); x.stroke();
  }
  (view.vehs||[]).forEach(([lon,lat,len])=>{
    const [a,b] = P(lon,lat);
    drawTruck(x, a, b, Math.max(2.5*S,10), Math.max(len*S,12), false);
  });
  // 本车挂车(若有):画在车后,中心在 (lon,lat),朝向差 dheading(度)
  (view.own_trailers||[]).forEach(([lon,lat,dh])=>{
    const [a,b] = P(lon,lat);
    x.save(); x.translate(a, b); x.rotate(-(dh||0)*Math.PI*2);
    drawTruck(x, 0, 0, Math.max(2.5*S,10), Math.max(12*S,36), false);
    x.restore();
  });
  (view.sems||[]).forEach(([lon,lat,typ,st])=>{
    const [a,b] = P(lon,lat);
    if(typ === 1) drawLight(x,a,b,st,S); else drawGate(x,a,b,st,S);
  });
  drawTruck(x, cx, cy, Math.max(2.6*S,12), Math.max(9*S,28), true);
  x.fillStyle = '#8b98b4'; x.font = fs+'px Consolas';
  x.fillText('本车', cx+Math.max(16, 2.2*S), cy+4);
}

function bindStyle(t){
  if(!t) return ['mute','gauge'];
  if(/红灯|紧急|过近|道闸/.test(t)) return ['red','traffic-lights'];
  if(/弯道|游戏限速/.test(t)) return ['blue','gauge'];
  if(/跟车/.test(t)) return ['','truck'];
  if(/终点|接管/.test(t)) return ['','flag-3'];
  return ['mute','gauge'];
}

function render(s){
  if(!s.connected){
    setErr('未连接:' + (s.error||'未知原因'));
    $('#mode').innerHTML = svg('alert-triangle') + '未连接';
    $('#mode').className = 'badge';
  } else {
    setErr(null);
    $('#mode').innerHTML = svg(s.dry?'alert-triangle':'plug-connected')
                         + (s.dry ? '只读 DRY' : '可发送指令');
    $('#mode').className = 'badge ' + (s.dry?'dry':'live');
  }
  const st = !s.alive ? '未运行' : (s.enabled ? (s.dry?'只读观察':'控制中') : '待机(未启用)');
  $('#stateBadge').textContent = st;
  const cm = s.controller || 'pure_pursuit';
  $('#ctlBadge').innerHTML = svg(cm === 'mppi' ? 'adjustments' : 'route')
    + (cm === 'mppi' ? ('MPPI ' + (s.mppi_ms||0).toFixed(0) + 'ms') : '纯跟踪');
  $('#recBadge').hidden = !s.recording;

  const v = Math.max(0, s.speed_kph??0), vt = Math.max(0, s.v_target_kph??0);
  $('#gSpeed').textContent = Math.round(v);
  $('#gTarget').textContent = Math.round(vt);
  $('#arcVal').setAttribute('stroke-dasharray', (clamp01(v/VMAX)*100).toFixed(2)+' 100');
  const ta = (150 + 240*clamp01(vt/VMAX)) * Math.PI/180;
  const tc = Math.cos(ta), ts = Math.sin(ta), tk = $('#tgtTick');
  tk.setAttribute('x1',(70+42*tc).toFixed(1)); tk.setAttribute('y1',(70+42*ts).toFixed(1));
  tk.setAttribute('x2',(70+62*tc).toFixed(1)); tk.setAttribute('y2',(70+62*ts).toFixed(1));

  const thr = s.throttle??0, brk = s.brake??0, str = s.steer??0;
  $('#barThr').style.width = (clamp01(thr)*100)+'%';
  $('#barBrk').style.width = (clamp01(brk)*100)+'%';
  const sp = Math.max(-1, Math.min(1, str));
  $('#barStr').style.left = (50 + Math.min(0,sp)*50)+'%';
  $('#barStr').style.width = (Math.abs(sp)*50)+'%';
  $('#valThr').textContent = thr.toFixed(2);
  $('#valBrk').textContent = brk.toFixed(2);
  $('#valStr').textContent = str.toFixed(3);

  const [cls, ic] = bindStyle(s.bind);
  $('#bind').className = 'bind ' + cls;
  $('#bind').innerHTML = svg(ic) + '<span></span>';
  $('#bind').querySelector('span').textContent = s.bind || '无约束';
  $('#tag').textContent = s.tag || '';
  // 燃油/熄火告警:燃油耗尽时控制层仍会显示"目标xxkm/h"但车不会动,必须显式提示
  let warn = '';
  if(s.engine_on===false) warn = '发动机熄火(燃油耗尽?),请加油或救援后重试';
  else if(s.refuel && s.refuel_gas_m!=null) warn = '低油量:自动改道去最近加油站 ' + (s.refuel_gas_m/1000).toFixed(1) + 'km';
  else if(s.fuel_warning && s.fuel_l!=null && +s.fuel_l<=0) warn = '燃油耗尽,请加油';
  else if(s.fuel_warning) warn = '低油量' + (s.fuel_range_km!=null ? ',续航约' + Math.round(s.fuel_range_km) + 'km' : '');
  // 距离路线太远导致自动驾驶无法启用/被安全停车:明确提示怎么处理
  else if(/偏离路线/.test(s.tag||'')) {
    warn = '离导航路线太远(偏离' + (s.off_m!=null ? Math.round(s.off_m) : '?') + 'm),自动驾驶无法启用:' +
           '请手动把车开回路线附近,或重新设置导航后再启用';
  }
  if(warn) setErr(warn);
  rows(s); draw(s.view);

  const on = !!s.enabled, t = $('#toggle');
  t.querySelector('span').textContent = on ? '停用控制' : '启用控制';
  t.className = on ? 'stop' : '';
  const lamps = s.lamps||{};
  $('#pills').innerHTML = Object.entries(PILL).map(([k,[n,i]])=>
    `<span class="pill ${lamps[k]?'ok':'no'}">${svg(i)}${n}</span>`).join('');
  const logs = s.logs||[];
  if(logs.length !== lastLog){
    $('#log').innerHTML = logs.map(l=>`<div><span class="t">${l.t}</span>${l.m}</div>`).join('');
    $('#log').scrollTop = $('#log').scrollHeight;
    lastLog = logs.length;
  }
}

async function loop(){
  try{ render(await api('/api/state')); }
  catch(e){ setErr('与上位机服务失去联系:'+e); }
  setTimeout(loop, 120);
}

$('#toggle').onclick = async () => { await api('/api/cmd',{cmd:'toggle'}); };
$('#estop').onclick  = async () => { await api('/api/cmd',{cmd:'estop'}); };
$('#reconnect').onclick = async () => { await api('/api/cmd',{cmd:'reconnect'}); META=(await api('/api/meta')).meta; buildParams(); };
$('#calibrate').onclick = async () => {
  const b = $('#calibrate');
  b.innerHTML = svg('steering-wheel') + '标定中…(约2.5秒)';
  try{
    const r = await api('/api/calibrate', {});
    if(!r.ok){ b.innerHTML = svg('alert-triangle') + (r.error || '标定失败'); }
    else {
      const ch = r.changes || [];
      const d = r.derived || {};
      const msg = ch.length
        ? ('已更新:' + ch.map(c => c.path.split('.').pop() + ' ' + (+c.new).toFixed(3)).join(' , '))
        : (r.note || ('已是最新:轴距 ' + (+d.wheelbase_m).toFixed(3) + 'm' + (d.max_steer_rad!=null ? ' , 转角 ' + (+d.max_steer_rad).toFixed(3) + 'rad' : '')));
      b.innerHTML = svg('steering-wheel') + msg;
      META = (await api('/api/meta')).meta; buildParams();
    }
  }catch(e){ b.innerHTML = svg('alert-triangle') + ('标定失败:' + e); }
  setTimeout(()=>{ b.innerHTML = svg('steering-wheel') + '换车一键标定(轴距/转向)'; }, 4200);
};
$('#apply').onclick = async () => {
  const updates = {};
  document.querySelectorAll('#params input').forEach(i => {
    if(i.dataset.bool){ updates[i.dataset.path] = i.checked; return; }
    updates[i.dataset.path] = parseFloat(i.value);   // 送显示值,服务端换算+校验
  });
  const r = await api('/api/config', updates);
  const b = $('#apply'), bad = r.rejected || [];
  b.innerHTML = svg(bad.length ? 'alert-triangle' : 'adjustments')
              + (bad.length ? ('已应用 ' + r.changed + ' 项,拒绝 ' + bad.length + ' 项(见日志)')
                            : ('已应用 ' + r.changed + ' 项'));
  setTimeout(()=>{ b.innerHTML = svg('adjustments') + '应用参数并写回 config.json'; }, 2600);
  if(bad.length){ META = (await api('/api/meta')).meta; buildParams(); }
};

(async () => {
  buildTicks();
  META = (await api('/api/meta')).meta;
  buildParams(); loop();
})();
</script></body></html>
"""


class DemoHub(Hub):
    """演示模式:不连游戏,用假数据渲染界面。装依赖之前先看长什么样。"""

    def __init__(self):
        self.dry = True
        self.lock = threading.Lock()
        self.runner = None
        self.err = None
        self.cfg = io.load_config()
        self.enabled = True
        self.msg = "演示数据,未连接游戏,不会发送任何指令"

    def connect(self):
        return None

    def state(self):
        s = runtime.fake_snapshot()
        s["enabled"] = self.enabled
        if not self.enabled:
            # 关掉后按真实行为显示:不发指令,三轴归零,提示接管
            s.update(steer=0.0, throttle=0.0, brake=0.25,
                     v_target_kph=0.0, bind="未启用", tag="未启用(演示)")
        s["connected"] = True
        s["error"] = None
        s["logs"] = [{"t": "demo", "m": self.msg}]
        s["lamps"] = {"link": True, "route": True, "sems": True,
                      "traffic": True, "map": True}
        return s

    def cmd(self, name):
        # 演示模式只改界面状态,永远不碰游戏
        if name in ("enable", "disable", "toggle"):
            self.enabled = (not self.enabled) if name == "toggle" else (name == "enable")
            self.msg = "演示:已%s控制(仍然不会向游戏发送任何指令)" % (
                "启用" if self.enabled else "关闭")
        elif name == "estop":
            self.enabled = False
            self.msg = "演示:急停,三轴归零"
        elif name == "reconnect":
            self.msg = "演示模式无需连接游戏"
        return None

    def calibrate_truck(self):
        return {"ok": False, "error": "演示模式:不连接游戏,无法读取车轮遥测"}


def make_handler(hub):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_a):
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            data = body if isinstance(body, bytes) else json.dumps(
                body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/":
                self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
            elif path == "/api/state":
                self._send(200, hub.state())
            elif path == "/api/meta":
                self._send(200, {"meta": hub.meta(), "dry": hub.dry})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            path = self.path.split("?")[0]
            n = int(self.headers.get("Content-Length") or 0)
            try:
                payload = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                payload = {}
            if path == "/api/cmd":
                err = hub.cmd(payload.get("cmd", ""))
                self._send(200, {"ok": err is None, "error": err})
            elif path == "/api/calibrate":
                self._send(200, hub.calibrate_truck())
            elif path == "/api/config":
                self._send(200, hub.apply(payload))
            else:
                self._send(404, {"error": "not found"})

    return H


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--dry", action="store_true", help="只读,不发指令")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--demo", action="store_true", help="演示数据,不连游戏")
    ap.add_argument("--record", action="store_true", help="录制行车数据,供 replay.py 回放")
    args = ap.parse_args()

    if not args.demo:
        # 单实例保护:Windows 上 HTTPServer.allow_reuse_address 会让第二个实例也能绑同一端口,
        # 两个实例同时发转向/油门会互相覆盖、打架。端口已有人监听就直接拒绝启动。
        import socket
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.settimeout(0.3)
        host_probe = "127.0.0.1" if args.host == "0.0.0.0" else args.host
        try:
            busy = probe.connect_ex((host_probe, args.port)) == 0
        except OSError:
            busy = False
        finally:
            probe.close()
        if busy:
            print("! 端口 %d 已被占用——很可能已经有一个 5_web/6_web 在运行。" % args.port)
            print("  请先关掉旧的黑窗口再启动(两个实例同时控制会打架、把车开歪),")
            print("  或用 --port 换一个端口。")
            return 1

    hub = DemoHub() if args.demo else Hub(args.dry, record=args.record)
    if hub.err:
        print("! 启动时未连接:%s" % hub.err)
        print("  界面仍会打开,补齐依赖后点「重新连接」即可。")
    srv = ThreadingHTTPServer((args.host, args.port), make_handler(hub))
    url = "http://%s:%d/" % ("127.0.0.1" if args.host == "0.0.0.0" else args.host, args.port)
    print("上位机已启动:%s%s" % (url, "  [只读 DRY]" if args.dry else ""))
    if args.host == "0.0.0.0":
        print("⚠ 已对局域网开放。任何同网设备都能控制你的游戏,自行确认网络安全。")
    print("Ctrl+C 停止(会自动归零三轴)。")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.shutdown()
        with hub.lock:
            if hub.runner is not None:
                hub.runner.stop()
        print("\n已停止,三轴归零。")
    return 0


if __name__ == "__main__":
    sys.exit(main())