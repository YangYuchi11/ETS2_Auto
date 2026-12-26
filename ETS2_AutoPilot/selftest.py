"""离线自检:不需要游戏、不需要插件、不需要地图数据。

  python selftest.py

覆盖坐标系约定、纯跟踪、曲率限速、红绿灯/道闸、跟车、融合决策、
地图加载与 parser 轴交换转换。全部通过再上车。
"""

import copy
import json
import math
import os
import subprocess
import sys
import tempfile

import control
import ets2io as io

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = io.load_config()
PASS = FAIL = 0


def ck(label, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  PASS  %-48s %s" % (label, extra))
    else:
        FAIL += 1
        print("  FAIL  %-48s %s" % (label, extra))


def near(a, b, eps=1e-6):
    return abs(a - b) < eps


def pts_straight(n=80, dist0=1000.0):
    return [(0.0, -float(i), dist0 - i) for i in range(n)]


def state(x=0.0, z=0.0, h=0.0, speed=10.0, limit=25.0, paused=False):
    return {"truck.world.placement": [x, 0.0, z, h], "truck.speed": speed,
            "truck.navigation.speed.limit": limit, "frame.paused": paused}


def sem(lon, lat=0.0, typ=io.TYPE_LIGHT, st=io.LIGHT_RED, trem=5.0, sid=1):
    """ego 在原点朝北:前方 lon -> z=-lon;右侧 lat -> x=+lat。"""
    return {"x": lat, "y": 0.0, "z": -lon, "q": (1.0, 0, 0, 0),
            "type": typ, "state": st, "time": trem, "id": sid}


def veh(lon, lat=0.0, speed=10.0, length=8.0, q=(1.0, 0, 0, 0), vid=1, trailers=()):
    return {"x": lat, "y": 0.0, "z": -lon, "q": q, "w": 2.5, "h": 3.0,
            "len": length, "speed": speed, "accel": 0.0, "id": vid, "is_tmp": False,
            "trailers": list(trailers)}


def trailer(lon, lat=0.0, length=12.0, q=(1.0, 0, 0, 0)):
    return {"x": lat, "y": 0.0, "z": -lon, "q": q, "w": 2.5, "len": length}


Q_NORTH = (1.0, 0.0, 0.0, 0.0)
Q_SOUTH = (0.0, 0.0, 1.0, 0.0)      # 绕 Y 转 180°


def main():
    print("=" * 78)
    print("A. 坐标系与几何")
    print("=" * 78)
    for h, want, name in ((0.0, (0, -1), "北"), (0.25, (-1, 0), "西"),
                          (0.5, (0, 1), "南"), (0.75, (1, 0), "东")):
        fx, fz = io.heading_forward_xz(h)
        ck("heading %.2f = %s" % (h, name), near(fx, want[0], 1e-9) and near(fz, want[1], 1e-9),
           "(%.3f,%.3f)" % (fx, fz))

    lon, lat = io.to_ego(0, 0, 0.0, 10, 0)
    ck("朝北/目标在东 -> lat>0 lon≈0", lat > 9.9 and near(lon, 0, 1e-9), "lon=%.2f lat=%.2f" % (lon, lat))
    lon, lat = io.to_ego(0, 0, 0.0, 0, -10)
    ck("朝北/目标在北 -> lon>0 lat≈0", lon > 9.9 and near(lat, 0, 1e-9), "lon=%.2f lat=%.2f" % (lon, lat))

    fx, fz = io.quat_forward_xz(Q_NORTH)
    ck("单位四元数朝北", near(fx, 0, 1e-9) and near(fz, -1, 1e-9), "(%.2f,%.2f)" % (fx, fz))
    fx, fz = io.quat_forward_xz(Q_SOUTH)
    ck("绕Y180°朝南", near(fx, 0, 1e-9) and near(fz, 1, 1e-9), "(%.2f,%.2f)" % (fx, fz))

    st = CFG["steering"]
    s, k = control.pure_pursuit(0, 0, 0.0, 0, -20, st)
    ck("直行不转向", near(s, 0, 1e-9), "steer=%.4f" % s)
    s, k = control.pure_pursuit(0, 0, 0.0, 10, -20, st)
    ck("右弯 曲率>0", k > 0, "k=%.4f" % k)
    ck("右弯 转向<0", s < 0, "steer=%.4f" % s)
    s, k = control.pure_pursuit(0, 0, 0.0, -10, -20, st)
    ck("左弯 转向>0", s > 0, "steer=%.4f" % s)
    for h, tgt in ((0.75, (20, 0)), (0.5, (0, 20)), (0.25, (-20, 0))):
        s, _ = control.pure_pursuit(0, 0, h, tgt[0], tgt[1], st)
        ck("heading %.2f 正前方不转向" % h, near(s, 0, 1e-9), "steer=%.4f" % s)

    pts = pts_straight()
    px, pz = control.lookahead_point(pts, 0, 10.0)
    ck("前视选点 10m", near(pz, -10.0) and near(px, 0.0), "(%.2f,%.2f)" % (px, pz))
    p2 = [(0.0, 0.0, 9.0), (0.0, -4.0, 5.0), (0.0, -12.0, 0.0)]
    px, pz = control.lookahead_point(p2, 0, 6.0)
    ck("前视选点跨段插值", near(pz, -6.0), "(%.2f,%.2f)" % (px, pz))
    ck("直线曲率≈0", control.max_curvature_ahead(pts, 0, 45.0) < 1e-6)
    R = 50.0
    arc = [(R * math.sin(i * 0.02), -R * math.cos(i * 0.02), 1000.0 - i) for i in range(60)]
    kk = control.max_curvature_ahead(arc, 0, 45.0)
    ck("R=50m 圆弧曲率≈0.02", abs(kk - 1 / R) < 2e-3, "k=%.5f" % kk)

    # 路线项从"下一个节点"开始(ETS2LA 路线共享内存语义):车在 pts[0] 后方的同一路段上
    ahead = [(1.5, -43.0, 927.0), (1.5, -79.0, 819.0),
             (1.5, -115.0, 716.0), (1.5, -150.0, 600.0)]
    cfg0 = copy.deepcopy(CFG)
    cfg0["route"]["lane_offset_m"] = 0.0
    r_a = control.plan(state(speed=10.0), ahead, [], [], cfg0)
    ck("进近段:车在首节点后方不算偏航",
       r_a["bind"] != "安全停车" and r_a["off_m"] is not None and r_a["off_m"] < 2.0,
       "bind=%s off=%s" % (r_a["bind"], r_a["off_m"]))
    ck("进近段:剩余距离接上车到首节点",
       r_a["remaining_m"] is not None and abs(r_a["remaining_m"] - 970.0) < 1.0,
       "rem=%s" % r_a["remaining_m"])
    ck("进近段:直线路段转向接近 0", abs(r_a["steer"]) < 0.06, "steer=%.4f" % r_a["steer"])
    r_b = control.plan(state(x=15.0, speed=10.0), ahead, [], [], cfg0)
    ck("真偏航仍在进近判定外 -> 安全停车", r_b["bind"] == "安全停车", r_b["tag"])
    r_c = control.plan(state(h=0.5, speed=10.0), ahead, [], [], cfg0)
    ck("朝向相反不接虚拟首点 -> 安全停车", r_c["bind"] == "安全停车", r_c["tag"])

    # 车道偏移:道路中线(节点) -> 右车道中心(+x = 朝北时的右侧)
    sh = control.lane_shift(pts_straight(), 2.0)
    ck("车道偏移:向右平移 2m", all(near(q[0], 2.0) and near(q[1], -float(i)) for i, q in enumerate(sh)),
       "(%.2f,%.2f)" % (sh[0][0], sh[0][1]))
    ck("车道偏移:dist 字段保留", sh[10][2] == pts_straight()[10][2])
    shn = control.lane_shift(pts_straight(), -2.0)
    ck("车道偏移:负值向左", all(near(q[0], -2.0) for q in shn))
    # 车在道路中线上,路线先按车道偏移右移 2m 后,应往右打方向(steer<0)并报告约 2m 偏离
    raw_ahead = [(0.0, -43.0, 927.0), (0.0, -79.0, 819.0),
                 (0.0, -115.0, 716.0), (0.0, -150.0, 600.0)]
    r_l = control.plan(state(speed=10.0), control.lane_shift(raw_ahead, 2.0), [], [], CFG)
    ck("车道偏移:往右车道修正(off≈2m, steer<0)",
       r_l["bind"] != "安全停车" and abs(r_l["off_m"] - 2.0) < 0.2 and r_l["steer"] < -0.01,
       "off=%.2f steer=%.4f" % (r_l["off_m"], r_l["steer"]))

    # 按道路车道数据的逐段偏移(map_lanes.json):1->2 北向右移 2m,2->3 东向右移 7.25m
    lanes = {(1, 2): (2.0, 5.0), (2, 3): (7.25, 7.25)}
    tab2 = {1: (0.0, 0.0, 0.0), 2: (0.0, 0.0, -100.0), 3: (100.0, 0.0, -100.0)}
    rp3 = io.route_points([(1, 200.0, 0.0), (2, 100.0, 0.0), (3, 0.0, 0.0)], tab2,
                          lanes=lanes, fallback_offset=2.0)
    ck("逐段车道偏移:北向 2m / 东向 7.25m 斜接",
       near(rp3[0][0], 2.0) and near(rp3[0][1], 0.0) and near(rp3[1][0], 2.0)
       and near(rp3[1][1], -92.75) and near(rp3[2][0], 100.0) and near(rp3[2][1], -92.75)
       and rp3[1][2] == 100.0,
       "p1=(%.2f,%.2f) p2=(%.2f,%.2f) p3=(%.2f,%.2f)" % (
           rp3[0][0], rp3[0][1], rp3[1][0], rp3[1][1], rp3[2][0], rp3[2][1]))
    rp_rev = io.route_points([(2, 100.0, 0.0), (1, 200.0, 0.0)], tab2, lanes=lanes,
                             fallback_offset=2.0)
    ck("逐段车道偏移:反向走用 rev 偏移(5m 向左)",
       near(rp_rev[0][0], -5.0) and near(rp_rev[1][0], -5.0),
       "(%.2f,%.2f)" % (rp_rev[0][0], rp_rev[1][0]))
    tab3 = {4: (0.0, 0.0, 0.0), 5: (0.0, 0.0, -100.0)}
    rp_fb = io.route_points([(4, 100.0, 0.0), (5, 0.0, 0.0)], tab3, lanes={},
                            fallback_offset=1.5)
    ck("逐段车道偏移:查不到的段用 fallback", near(rp_fb[0][0], 1.5) and near(rp_fb[1][0], 1.5),
       "(%.2f,%.2f)" % (rp_fb[0][0], rp_fb[1][0]))
    # 路线首节点是分隔路中线上的路口节点:按车实际驶来的那条路的偏移摆正首点
    tab4 = {1: (0.0, 0.0, 50.0), 10: (0.0, 0.0, 0.0), 2: (0.0, 0.0, -50.0)}
    lanes4 = {(1, 10): (7.25, 7.25)}
    adj4 = io.build_lane_adjacency(lanes4)
    r_in = io.route_points([(10, 200.0, 0.0), (2, 100.0, 0.0)], tab4, lanes=lanes4,
                           fallback_offset=2.0, adj=adj4, ego=(0.0, 50.0, 0.0))
    ck("首节点按驶入道路摆正(分隔路右偏 7.25)",
       near(r_in[0][0], 7.25) and near(r_in[0][1], 0.0), "(%.2f,%.2f)" % (r_in[0][0], r_in[0][1]))
    r_in2 = io.route_points([(10, 200.0, 0.0), (2, 100.0, 0.0)], tab4, lanes=lanes4,
                            fallback_offset=2.0, adj=adj4, ego=(0.0, 50.0, 0.5))
    ck("首点摆正:朝向相反不误用入射道路",
       near(r_in2[0][0], 2.0), "(%.2f,%.2f)" % (r_in2[0][0], r_in2[0][1]))
    r_in3 = io.route_points([(10, 200.0, 0.0), (2, 100.0, 0.0)], tab4, lanes=lanes4,
                            fallback_offset=2.0, adj=adj4, ego=(0.0, 300.0, 0.0))
    ck("首点摆正:车离得太远不误用",
       near(r_in3[0][0], 2.0), "(%.2f,%.2f)" % (r_in3[0][0], r_in3[0][1]))

    # 路口真实导向线(turns):整段替换直线弦,几何已是车道中心不再加偏移,dist 按弧长插值
    turns_t = {(1, 2): [(0.0, 0.0), (6.0, -8.0), (6.0, -40.0)]}
    tab5 = {1: (0.0, 0.0, 0.0), 2: (0.0, 0.0, -40.0)}
    rp_t = io.route_points([(1, 100.0, 0.0), (2, 0.0, 0.0)], tab5, lanes=lanes,
                           fallback_offset=2.0, turns=turns_t)
    ck("路口导向线:turns 稠密点替换直线弦且不再偏移",
       len(rp_t) == 3 and near(rp_t[0][0], 0.0) and near(rp_t[1][0], 6.0)
       and near(rp_t[1][1], -8.0) and near(rp_t[2][1], -40.0),
       "n=%d %s" % (len(rp_t), [(round(p[0], 1), round(p[1], 1)) for p in rp_t]))
    ck("路口导向线:dist 按弧长插值",
       near(rp_t[1][2], 100.0 - 100.0 * 10.0 / 42.0, 1e-3) and rp_t[-1][2] == 0.0,
       "mid=%.2f end=%.2f" % (rp_t[1][2], rp_t[-1][2]))
    # 多车道单行路(右偏 11m)衔接路口导向线时的十几米错位要吸附掉,不能留反向折返段
    tab_s = {1: (0.0, 0.0, 0.0), 2: (0.0, 0.0, -100.0), 3: (0.0, 0.0, -200.0)}
    turns_s = {(2, 3): [(11.0, -100.0), (22.0, -130.0), (25.0, -180.0), (15.0, -200.0)]}
    rp_s = io.route_points([(1, 200.0, 0.0), (2, 100.0, 0.0), (3, 0.0, 0.0)], tab_s,
                           lanes={}, fallback_offset=0.0, turns=turns_s)
    ck("段间 >6m 错位吸附:不留反向折返点",
       len(rp_s) == 5 and near(rp_s[0][1], 0.0) and near(rp_s[1][0], 11.0)
       and near(rp_s[1][1], -100.0)
       and all(not (near(p[0], 0.0) and near(p[1], -100.0)) for p in rp_s),
       str([(round(p[0], 1), round(p[1], 1)) for p in rp_s]))

    # 弯曲道路样条(curves):按行驶方向反向取用并施加本方向右车道偏移
    curves_t = {(4, 3): [(0.0, -20.0), (4.0, -10.0), (0.0, 0.0)]}   # 存的是 4->3
    tab6 = {3: (0.0, 0.0, 0.0), 4: (0.0, 0.0, -20.0)}
    lanes6 = {(3, 4): (2.0, 5.0)}
    rp_c = io.route_points([(3, 100.0, 0.0), (4, 0.0, 0.0)], tab6, lanes=lanes6,
                           fallback_offset=0.0, turns={}, curves=curves_t)
    ck("弯曲道路样条:反向取用 + 右偏移 2m",
       len(rp_c) == 3 and near(rp_c[0][0], 1.857, 0.02) and near(rp_c[0][1], 0.743, 0.02)
       and near(rp_c[1][0], 6.157, 0.05) and near(rp_c[2][0], 1.857, 0.02)
       and near(rp_c[2][1], -20.743, 0.02),
       "n=%d %s" % (len(rp_c), [(round(p[0], 2), round(p[1], 2)) for p in rp_c]))

    # 路口导向线衔接:汇入/驶出段(主行车道偏移 -2.25,汇入/出口车道 +2.25)按相邻
    # 导向线端点实际车道把偏移沿路段平滑过渡,不能先拽进主车道再拐回(实车"往右走一下")
    tab_j = {0: (-12.0, 0.0, 40.0), 1: (-10.0, 0.0, 30.0), 2: (0.0, 0.0, 0.0),
             3: (0.0, 0.0, -100.0), 4: (5.0, 0.0, -130.0)}
    lanes_j = {(0, 1): (2.25, 0.0), (2, 3): (-2.25, 0.0)}
    route_j = [(0, 400.0, 0.0), (1, 300.0, 0.0), (2, 200.0, 0.0),
               (3, 100.0, 0.0), (4, 0.0, 0.0)]
    # (1) 汇入:进 B 的导向线终点在 +2.25,出 B 的导向线起点也在 +2.25
    turns_m = {(1, 2): [(-6.0, 32.0), (-2.0, 12.0), (2.25, 0.0)],
               (3, 4): [(2.25, -100.0), (3.0, -115.0), (6.0, -130.0)]}
    rp_m = io.route_points(route_j, tab_j, lanes=lanes_j, fallback_offset=2.0,
                           turns=turns_m, curves={})
    on_b = [p for p in rp_m if -100.5 < p[1] <= 0.5 and abs(p[0]) < 8.0]
    ck("汇入段:路线沿汇入车道(+2.25)走,不被拽到主行车道(-2.25)",
       len(on_b) >= 2 and all(near(p[0], 2.25, 0.35) for p in on_b),
       str([(round(p[0], 2), round(p[1], 1)) for p in on_b]))
    # (2) 驶出:进 B 的导向线终点在 -2.25(主行车道),出 B 的导向线起点在 +2.25(出口车道)
    turns_x = {(1, 2): [(-6.0, 32.0), (-3.0, 12.0), (-2.25, 0.0)],
               (3, 4): [(2.25, -100.0), (3.0, -115.0), (6.0, -130.0)]}
    rp_x = io.route_points(route_j, tab_j, lanes=lanes_j, fallback_offset=2.0,
                           turns=turns_x, curves={})
    in_b = [p for p in rp_x if -100.5 < p[1] <= 0.5 and abs(p[0]) < 8.0]
    xs = [p[0] for p in in_b]
    ck("驶出段:从主行车道(-2.25)平滑过渡到出口车道(+2.25)",
       len(in_b) >= 2 and near(xs[0], -2.25, 0.35) and near(xs[-1], 2.25, 0.35)
       and all(xs[i] <= xs[i + 1] + 1e-6 for i in range(len(xs) - 1)),
       str([round(x, 2) for x in xs]))
    # (3) 直行贯通:两端导向线都在主行车道 -2.25,全程保持 -2.25
    turns_s2 = {(1, 2): [(-6.0, 32.0), (-3.0, 12.0), (-2.25, 0.0)],
                (3, 4): [(-2.25, -100.0), (-2.0, -115.0), (-1.0, -130.0)]}
    rp_s2 = io.route_points(route_j, tab_j, lanes=lanes_j, fallback_offset=2.0,
                            turns=turns_s2, curves={})
    on_b2 = [p for p in rp_s2 if -100.5 < p[1] <= 0.5 and abs(p[0]) < 8.0]
    ck("直行贯通:两端都在主行车道时全程 -2.25 不摆",
       len(on_b2) >= 2 and all(near(p[0], -2.25, 0.35) for p in on_b2),
       str([(round(p[0], 2), round(p[1], 1)) for p in on_b2]))
    # (4) 带样条的驶出段不能出现斜接交点跑飞/往回折的点(偏移沿路变化时)
    curves_j = {(2, 3): [(0.0, 0.0), (-13.4, -1.8), (-27.0, -3.0), (-40.5, -3.4), (-54.0, -3.4)]}
    tab_j2 = {1: (-10.0, 0.0, 30.0), 2: (0.0, 0.0, 0.0), 3: (-54.0, 0.0, -3.4),
              4: (-60.0, 0.0, -30.0)}
    route_j2 = [(1, 300.0, 0.0), (2, 200.0, 0.0), (3, 100.0, 0.0), (4, 0.0, 0.0)]
    # 曲线朝西:右法线约 (0.13,-0.99);-2.25 在起点 (−0.3, +2.23),+2.25 在终点 (−54, −5.65)
    turns_x2 = {(1, 2): [(-6.0, 32.0), (-3.0, 12.0), (-0.3, 2.23)],
                (3, 4): [(-54.0, -5.65), (-58.0, -20.0), (-60.0, -30.0)]}
    rp_x2 = io.route_points(route_j2, tab_j2, lanes=lanes_j, fallback_offset=2.0,
                            turns=turns_x2, curves=curves_j)
    xs2 = [p[0] for p in rp_x2 if p[1] <= 0.0]
    ck("样条驶出段:无往回折点(斜接交点不跑飞)",
       len(rp_x2) >= 6 and len(xs2) >= 4
       and all(xs2[i] >= xs2[i + 1] - 0.5 for i in range(len(xs2) - 1)),
       str([(round(p[0], 1), round(p[1], 1)) for p in rp_x2]))

    # 补曲线用 Hermite 样条:端点在节点上、端切线等于节点 rotation;S 弯(两端切线
    # 偏角相反)弦中点横向偏差 > 0,直线(切线沿弦)偏差为 0
    import make_map_roads as mmr
    hz = mmr.hermite(0.0, 0.0, 100.0, 0.0, 0.15, -0.15)      # 弦沿 +x,两端切线向 ±z 偏
    hz_lat = max(abs(p[1]) for p in hz[1:-1])
    hl = mmr.hermite(0.0, 0.0, 100.0, 0.0, 0.0, 0.0)
    hl_lat = max(abs(p[1]) for p in hl[1:-1])
    ck("Hermite 补曲线:端点在节点、S 弯横向偏移、直线不偏",
       near(hz[0][0], 0.0, 1e-6) and near(hz[-1][0], 100.0, 1e-6)
       and near(hz[0][1], 0.0, 1e-6) and near(hz[-1][1], 0.0, 1e-6)
       and hz_lat > 1.0 and hl_lat < 1e-6,
       "s_lat=%.2f line_lat=%.4f" % (hz_lat, hl_lat))

    # 稀疏路线节点:两节点间距 95m,车走到中间(离最近节点 32m)不能误报偏离
    sparse = [(0.0, -43.0, 927.0), (0.0, -138.0, 608.0), (0.0, -200.0, 324.0),
              (0.0, -260.0, 0.0)]
    r_sp = control.plan(state(z=-100.0, speed=10.0), sparse, [], [], cfg0)
    ck("稀疏路线段中间不算偏航", r_sp["bind"] != "安全停车" and r_sp["off_m"] < 0.1,
       "bind=%s off=%s" % (r_sp["bind"], r_sp["off_m"]))
    ck("稀疏路线段剩余距离按投影插值",
       r_sp["remaining_m"] is not None and abs(r_sp["remaining_m"] - (927.0 - 0.6 * 319.0)) < 3.0,
       "rem=%.1f" % (r_sp["remaining_m"] or -1))
    r_sp2 = control.plan(state(x=2.0, z=-100.0, speed=10.0), control.lane_shift(sparse, 2.0),
                         [], [], CFG)
    ck("稀疏路线段+车道偏移:车在右车道中心 off≈0",
       r_sp2["bind"] != "安全停车" and r_sp2["off_m"] < 0.1 and abs(r_sp2["steer"]) < 0.03,
       "off=%.2f steer=%.4f" % (r_sp2["off_m"], r_sp2["steer"]))
    r_sp3 = control.plan(state(x=40.0, z=-100.0, speed=10.0), sparse, [], [], cfg0)
    ck("稀疏路线段:真横向偏离仍刹停", r_sp3["bind"] == "安全停车", r_sp3["tag"])

    # 稠密轨迹点数 > 旧 search_near(60):车在路线后段(第 100 个点附近)仍要能投影到
    dense = [(0.0, -2.0 * i, 240.0 - 2.0 * i) for i in range(120)]
    r_dn = control.plan(state(z=-200.0, speed=5.0), dense, [], [], cfg0)
    ck("稠密轨迹后段(>60 点)仍能定位不误报偏离",
       r_dn["bind"] != "安全停车" and r_dn["off_m"] is not None and r_dn["off_m"] < 0.1,
       "bind=%s off=%s" % (r_dn["bind"], r_dn["off_m"]))
    # 已到终点附近(在终点外 10m,≤arrive_m):不再报偏离,而是终点停稳
    end_line = [(0.0, -float(i), max(0.0, 40.0 - i)) for i in range(41)]
    r_past = control.plan(state(z=-50.0, speed=0.0), end_line, [], [], cfg0)
    ck("超过终点 ≤arrive_m:按终点停稳而非偏离报警",
       r_past["bind"] == "安全停车" or ("终点" in (r_past["tag"] or "") and r_past["v_target"] == 0.0
                                      and r_past["brake"] > 0),
       "%s | %s" % (r_past["tag"], r_past["bind"]))
    r_far = control.plan(state(z=-130.0, speed=0.0), end_line, [], [], cfg0)
    ck("超过终点 >arrive_m:仍按偏离刹停", r_far["bind"] == "安全停车" and "偏离" in r_far["tag"],
       r_far["tag"])
    # 朝向校验:车头反了/垂直路线时不能给油打满方向乱转,要刹停交还
    r_opp = control.plan(state(h=0.5, speed=5.0), pts_straight(), [], [], cfg0)
    ck("车头与路线反向:刹停并提示接管",
       r_opp["bind"] == "安全停车" and r_opp["throttle"] == 0.0 and "朝向" in r_opp["tag"],
       r_opp["tag"])
    r_perp = control.plan(state(h=0.75, speed=0.0), pts_straight(), [], [], cfg0)
    ck("车头与路线垂直(90°):可由纯跟踪纠正,不误判反了",
       r_perp["bind"] != "安全停车" or "朝向" not in r_perp["tag"], r_perp["tag"])
    r_okh = control.plan(state(h=0.02, speed=5.0), pts_straight(), [], [], cfg0)
    ck("小角度朝向偏差(<60°)仍可正常循迹", r_okh["bind"] != "安全停车", r_okh["tag"])
    # 导航限速 -1/0 表示无数据:不能当成 0 限速把车停死
    st_nolim = state(speed=10.0, limit=-1.0)
    r_nolim = control.plan(st_nolim, pts_straight(), [], [], cfg0)
    ck("导航限速 -1(无数据) 不把目标速度压成 0",
       r_nolim["v_target"] > 1.0 and r_nolim["bind"] != "游戏限速",
       "v=%.1f bind=%s" % (r_nolim["v_target"], r_nolim["bind"]))
    st_lim0 = state(speed=10.0, limit=0.0)
    r_lim0 = control.plan(st_lim0, pts_straight(), [], [], cfg0)
    ck("导航限速 0(无数据) 不把目标速度压成 0", r_lim0["v_target"] > 1.0, "v=%.1f" % r_lim0["v_target"])
    # 高速限速可上浮 10%(80->88km/h),市区 50 不上浮
    r_hw = control.plan(state(speed=15.0, limit=22.222), pts_straight(), [], [], cfg0)
    ck("高速限速 80 上浮 10% 到 88km/h(受 cap 约束)",
       r_hw["bind"] == "游戏限速" and abs(r_hw["v_target"] * 3.6 - 88.0) < 0.6,
       "v=%.1fkm/h bind=%s" % (r_hw["v_target"] * 3.6, r_hw["bind"]))
    r_city = control.plan(state(speed=5.0, limit=13.889), pts_straight(), [], [], cfg0)
    ck("市区限速 50 不上浮(保持 50km/h)",
       r_city["bind"] == "游戏限速" and abs(r_city["v_target"] * 3.6 - 50.0) < 0.3,
       "v=%.1fkm/h bind=%s" % (r_city["v_target"] * 3.6, r_city["bind"]))
    # 节点衔接处有几米的小反向连接段时,朝向校验应看前方 6m 切线,不能误报方向反了
    stub = [(0.0, 0.0, 100.0), (2.0, -1.0, 99.0), (0.0, -10.0, 90.0),
            (0.0, -40.0, 60.0), (0.0, -70.0, 30.0)]
    r_stub = control.plan(state(speed=5.0), stub, [], [], cfg0)
    ck("短连接段不误判朝向", r_stub["bind"] != "安全停车" and "朝向" not in r_stub["tag"],
       r_stub["tag"])
    # 前方 6m 切线跨过折点:应先累加各段位移(5m 直行 + 1m 右转),不能只取最后一段的 1m 方向
    turn6 = [(0.0, 0.0, 100.0), (0.0, -5.0, 95.0), (10.0, -5.0, 85.0), (20.0, -5.0, 75.0)]
    r_t6 = control.plan(state(speed=5.0), turn6, [], [], cfg0)
    ck("6m 切线跨折点不误判朝向", r_t6["bind"] != "安全停车" and "朝向" not in r_t6["tag"],
       r_t6["tag"])
    # 路线缓存过期:游戏导航剩余距离与缓存路线剩余距离对不上 -> 刹停并提示重启刷新
    st_stale = state(speed=5.0)
    st_stale["truck.navigation.distance"] = 1000.0
    r_st = control.plan(st_stale, pts_straight(), [], [], cfg0)
    ck("路线缓存过期:游戏剩余 1000m vs 缓存 ~1000m 不误报?" , "过期" not in r_st["tag"], r_st["tag"])
    st_stale2 = state(speed=5.0)
    st_stale2["truck.navigation.distance"] = 400.0
    r_st2 = control.plan(st_stale2, [(0.0, -float(i), 200.0 - i) for i in range(80)], [], [], cfg0)
    ck("路线缓存过期:标注差异 >80m 且 >30% -> 刹停提示",
       r_st2["bind"] == "安全停车" and "过期" in r_st2["tag"], r_st2["tag"])
    # 游戏导航已到终点(navdist≈0)但缓存路线还差几十米:是已到达,不是缓存过期
    st_arr = state(speed=5.0)
    st_arr["truck.navigation.distance"] = 0.0
    r_arr = control.plan(st_arr, [(0.0, -float(i), 110.0 - i) for i in range(80)], [], [], cfg0)
    ck("游戏导航已到终点:不误报缓存过期,走终点减速", "过期" not in r_arr["tag"]
       and ("终点" in r_arr["tag"] or r_arr["bind"] == "终点接近"), r_arr["tag"])

    # 终点停车:剩余 60m 内按 √(2ad) 降到 0,剩余 0 时目标 0 并保持制动
    end20 = [(0.0, -float(i), max(0.0, 20.0 - i)) for i in range(40)]
    end5 = [(0.0, -float(i), max(0.0, 5.0 - i)) for i in range(40)]
    end0 = [(0.0, -float(i), 0.0) for i in range(40)]
    r_a20 = control.plan(state(speed=10.0), end20, [], [], cfg0)
    r_a5 = control.plan(state(speed=10.0), end5, [], [], cfg0)
    r_a0 = control.plan(state(speed=0.0), end0, [], [], cfg0)
    ck("终点减速:20m 目标≈√(2ad)", abs(r_a20["v_target"] - math.sqrt(2 * 1.5 * 20.0)) < 0.1
       and "终点" in r_a20["tag"], "v=%.2f %s" % (r_a20["v_target"], r_a20["bind"]))
    ck("终点减速:越近目标越低", r_a5["v_target"] < r_a20["v_target"] and r_a5["v_target"] > 0,
       "5m=%.2f 20m=%.2f" % (r_a5["v_target"], r_a20["v_target"]))
    ck("终点到达:目标 0 并保持制动",
       r_a0["v_target"] == 0.0 and r_a0["brake"] > 0 and "终点" in r_a0["tag"],
       "v=%.2f brake=%.2f %s" % (r_a0["v_target"], r_a0["brake"], r_a0["tag"]))

    # 急转限速:稀疏长路段上的 45° 路口弯,外接圆会误算成缓弯;现在按转角给保守半径并提前减速,
    # 且急弯(R<30m)再加安全余量(0.55×横向加速度,刹车距离折算 0.65)
    turn_pts = [(0.0, 0.0, 100.0), (0.0, -20.0, 80.0), (14.0, -34.0, 40.0), (30.0, -40.0, 0.0)]
    v_now, d_sh = control.curve_speed_limit(turn_pts, 0, CFG["speed"])
    ck("急转限速:45° 弯按转角取保守半径并考虑刹车距离",
       d_sh is not None and abs(d_sh - 20.0) < 0.1 and 8.0 < v_now < 8.3,
       "v_now=%.2f m/s d_sharp=%.1f" % (v_now, d_sh or -1))
    r_turn = control.plan(state(speed=13.9, limit=25.0), turn_pts, [], [], cfg0)
    ck("急转限速:50km/h 接近 45° 弯提前压到约 29km/h",
       r_turn["bind"] == "弯道" and 8.0 < r_turn["v_target"] < 8.3,
       "v=%.1fkm/h %s" % (r_turn["v_target"] * 3.6, r_turn["bind"]))

    print("=" * 78)
    print("B. 红绿灯 / 道闸")
    print("=" * 78)
    LC = CFG["traffic_light"]
    v, why = control.light_speed_limit([sem(30)], 0, 0, 0.0, LC)
    ck("前方30m红灯 -> 限速", v < CFG["speed"]["cap_mps"] and why, "%.1fkm/h %s" % (v * 3.6, why))
    v0, _ = control.light_speed_limit([sem(3)], 0, 0, 0.0, LC)
    ck("红灯已在停车线内 -> 0", v0 == 0.0, "%.2f" % v0)
    v1, _ = control.light_speed_limit([sem(50)], 0, 0, 0.0, LC)
    v2, _ = control.light_speed_limit([sem(20)], 0, 0, 0.0, LC)
    ck("越近限速越低", v2 < v1, "%.1f < %.1f" % (v2, v1))
    v, _ = control.light_speed_limit([sem(30, st=io.LIGHT_GREEN)], 0, 0, 0.0, LC)
    ck("绿灯不限速", v == control.INF)
    v, _ = control.light_speed_limit([sem(-30)], 0, 0, 0.0, LC)
    ck("身后红灯忽略", v == control.INF)
    v, _ = control.light_speed_limit([sem(200)], 0, 0, 0.0, LC)
    ck("超出视距忽略", v == control.INF)
    v, _ = control.light_speed_limit([sem(30, lat=20)], 0, 0, 0.0, LC)
    ck("横向太远忽略", v == control.INF)
    v, _ = control.light_speed_limit([sem(30, st=io.LIGHT_O2R)], 0, 0, 0.0, LC)
    ck("黄转红按红灯", v < control.INF)
    v, why = control.light_speed_limit([sem(30, typ=io.TYPE_GATE, st=io.GATE_CLOSED)], 0, 0, 0.0, LC)
    ck("道闸关闭 -> 限速", v < control.INF and "道闸" in (why or ""), why or "")
    v, _ = control.light_speed_limit([sem(30, typ=io.TYPE_GATE, st=io.GATE_OPEN)], 0, 0, 0.0, LC)
    ck("道闸开启不限速", v == control.INF)
    v, _ = control.light_speed_limit([sem(30, st=io.LIGHT_SLEEP)], 0, 0, 0.0, LC)
    ck("黄闪 -> 减速不停车", 0 < v <= LC["sleep_speed_mps"], "%.1fkm/h" % (v * 3.6))

    print("=" * 78)
    print("C. 跟车")
    print("=" * 78)
    FC = CFG["follow"]
    v, why, gap = control.follow_speed_limit([veh(30, speed=10.0)], 0, 0, 0.0, 15.0, FC)
    ck("同向前车 -> 降速", v < 15.0 and why, "%.1fkm/h %s" % (v * 3.6, why))
    v, _, _ = control.follow_speed_limit([veh(30, q=Q_SOUTH)], 0, 0, 0.0, 15.0, FC)
    ck("对向车忽略", v == control.INF)
    v, _, _ = control.follow_speed_limit([veh(30, lat=5.0)], 0, 0, 0.0, 15.0, FC)
    ck("旁车道车忽略", v == control.INF)
    v, why, gap = control.follow_speed_limit([veh(8, speed=0.0)], 0, 0, 0.0, 15.0, FC)
    ck("间距过近 -> 紧急制动", v == 0.0 and "紧急" in (why or ""), why or "")
    v, _, _ = control.follow_speed_limit([], 0, 0, 0.0, 15.0, FC)
    ck("无车不限速", v == control.INF)
    v, _, _ = control.follow_speed_limit([veh(200)], 0, 0, 0.0, 15.0, FC)
    ck("超出视距忽略", v == control.INF)
    va, _, ga = control.follow_speed_limit([veh(40, speed=10.0)], 0, 0, 0.0, 15.0, FC)
    vb, _, gb = control.follow_speed_limit([veh(20, speed=10.0)], 0, 0, 0.0, 15.0, FC)
    ck("越近限速越低", vb < va, "%.1f < %.1f" % (vb, va))

    # 前方是"牵引车+挂车":挂车尾部比车头更靠近本车,必须按挂车算
    rig = veh(30, speed=10.0, length=8.0, trailers=[trailer(19, length=12.0)])
    v, why, gap = control.follow_speed_limit([rig], 0, 0, 0.0, 15.0, FC)
    ck("挂车尾部计入间距", near(gap, 19 - FC["ego_front_m"] - 6.0, 1e-6),
       "gap=%.1fm(只看车头会算成 23.0m)" % gap)
    v2, _, gap2 = control.follow_speed_limit([veh(30, speed=10.0)], 0, 0, 0.0, 15.0, FC)
    ck("有挂车时限速更低", v < v2, "%.1f < %.1f km/h" % (v * 3.6, v2 * 3.6))
    v, why, gap = control.follow_speed_limit(
        [veh(30, speed=10.0, trailers=[trailer(12, length=12.0)])], 0, 0, 0.0, 15.0, FC)
    ck("挂车贴近 -> 紧急制动", v == 0.0 and "紧急" in (why or ""), why or "")
    v, _, gap = control.follow_speed_limit(
        [veh(30, trailers=[trailer(19, lat=6.0)])], 0, 0, 0.0, 15.0, FC)
    ck("旁车道挂车忽略(车头仍算)",
       near(gap, 30 - FC["ego_front_m"] - 4.0, 1e-6), "gap=%.1fm" % gap)
    v, _, gap = control.follow_speed_limit(
        [veh(30, speed=10.0, trailers=[trailer(19), trailer(6, length=12.0)])],
        0, 0, 0.0, 15.0, FC)
    ck("多挂取最靠后的一节", gap < 0.0 and v == 0.0, "gap=%.1fm" % gap)

    # 前车 10m/s、间距 73m:线性跟车给 23.2m/s,但刹车距离上限只允许 sqrt(v_lead²+2*a*(gap-emergency))
    v_brk, why_brk, gap_brk = control.follow_speed_limit(
        [veh(80, speed=10.0)], 0, 0, 0.0, 22.0, FC)
    want_brk = math.sqrt(10.0 ** 2 + 2.0 * FC["a_brake_mps2"] * (gap_brk - FC["emergency_gap_m"]))
    ck("跟车刹车距离上限:高速探到慢车立刻压到能刹住的速度",
       near(v_brk, want_brk, 0.05) and "制动距离" in (why_brk or ""),
       "v=%.1f 期望=%.1f %s" % (v_brk, want_brk, why_brk or ""))
    v_nc, why_nc, _ = control.follow_speed_limit(
        [veh(60, speed=10.0)], 0, 0, 0.0, 22.0, FC)
    ck("跟车刹车距离上限:间距近时线性跟车更保守",
       "制动距离" not in (why_nc or ""), "v=%.2f %s" % (v_nc, why_nc or ""))

    # 弯道/匝道:前车在弯过去之后,车体系矩形判成旁车道;沿路线投影能提前发现
    arc = [(30.0 * math.sin(a), -30.0 * (1.0 - math.cos(a)), 1000.0 - 30.0 * a)
           for a in [i * 0.05 for i in range(80)]]
    # 车在弧线起点朝东(弧线切向),前车放在弧线上约 60m 弧长处,朝向与弧线一致
    kcar = 40
    fx, fz = arc[kcar + 1][0] - arc[kcar][0], arc[kcar + 1][1] - arc[kcar][1]
    ang = math.atan2(-fx, -fz)
    qcar = (0.0, math.sin(ang / 2.0), 0.0, math.cos(ang / 2.0))
    car = {"x": arc[kcar][0], "y": 0.0, "z": arc[kcar][1], "q": qcar,
           "w": 2.5, "h": 3.0, "len": 4.5, "speed": 0.0, "accel": 0.0,
           "id": 9, "is_tmp": False, "trailers": []}
    v_ego, _, gap_ego = control.follow_speed_limit([car], arc[0][0], arc[0][1], 0.75, 15.0, FC)
    v_rt, why_rt, gap_rt = control.follow_speed_limit_route([car], arc, 0, 15.0, FC)
    ck("路线投影跟车:弯道后的前车能被发现(车体系会漏)",
       v_rt < control.INF and gap_rt is not None and gap_rt > 20.0,
       "route v=%.1f gap=%s | ego v=%.1f gap=%s" % (v_rt, gap_rt, v_ego, gap_ego))
    v_empty, _, _ = control.follow_speed_limit_route([], arc, 0, 15.0, FC)
    ck("路线投影跟车:无车不限速", v_empty == control.INF)
    car_back = dict(car, x=arc[0][0] - 20.0, z=arc[0][1] + 20.0, q=Q_SOUTH)
    v_back, _, _ = control.follow_speed_limit_route([car_back], arc, 0, 15.0, FC)
    ck("路线投影跟车:对向车忽略", v_back == control.INF)

    # 共享内存里挂车是紧跟车头的 3 个槽,偏移/步长必须对
    stride = io.VEH_ITEM.size + 3 * io.TRAILER_ITEM.size
    buf = bytearray(io.TRAFFIC_SIZE)
    io.VEH_ITEM.pack_into(buf, 0, 4.0, 0.0, -30.0, 1.0, 0, 0, 0,
                          2.5, 3.0, 8.0, 10.0, 0.0, 1, 7, 0, 0)
    io.TRAILER_ITEM.pack_into(buf, io.VEH_ITEM.size, 4.0, 0.0, -19.0,
                              1.0, 0, 0, 0, 2.5, 4.0, 12.0)

    class _Raw:
        def read(self):
            return bytes(buf)

    got = io.read_traffic(_Raw())
    ck("read_traffic 解出 1 辆车", len(got) == 1, "n=%d" % len(got))
    ck("read_traffic 解出 1 节挂车", len(got[0]["trailers"]) == 1,
       "n=%d" % len(got[0]["trailers"]))
    ck("挂车坐标/长度正确",
       near(got[0]["trailers"][0]["z"], -19.0) and near(got[0]["trailers"][0]["len"], 12.0),
       repr(got[0]["trailers"][0]))
    ck("空挂车槽跳过", got[0]["trailers"][0]["len"] == 12.0)

    print("=" * 78)
    print("D. 融合决策")
    print("=" * 78)
    pts = pts_straight()
    cfg_line0 = copy.deepcopy(CFG)
    cfg_line0["route"]["lane_offset_m"] = 0.0
    r = control.plan(state(speed=10.0), pts, [], [], cfg_line0)
    ck("直行 给油不刹车", r["throttle"] > 0 and r["brake"] == 0.0 and near(r["steer"], 0, 1e-9), r["tag"])
    r = control.plan(state(paused=True), pts, [], [], CFG)
    ck("暂停 三轴归零", (r["steer"], r["throttle"], r["brake"]) == (0.0, 0.0, 0.0), r["tag"])
    r = control.plan(state(x=500.0), pts, [], [], CFG)
    ck("偏离路线 刹停而非全松",
       r["steer"] == 0.0 and r["throttle"] == 0.0 and r["brake"] >= CFG["speed"]["fail_brake"],
       "brake=%.2f %s" % (r["brake"], r["tag"]))
    # 偏航且游戏导航剩余距离与缓存路线对不上 -> 提示疑似导航已改、路线缓存未刷新
    st_stale = state(x=500.0)
    st_stale["truck.navigation.distance"] = 1189.0
    r_stale = control.plan(st_stale, pts_straight(40, dist0=30.0), [], [], CFG)
    ck("偏航时提示疑似导航缓存未刷新",
       "缓存" in (r_stale["tag"] or "") and r_stale["brake"] > 0.0, r_stale["tag"])
    st_ok = state(x=500.0)
    st_ok["truck.navigation.distance"] = 30.0
    r_ok = control.plan(st_ok, pts_straight(40, dist0=30.0), [], [], CFG)
    ck("偏航且导航剩余距离对得上 -> 只提示偏离",
       "缓存" not in (r_ok["tag"] or "") and "偏离路线" in (r_ok["tag"] or ""), r_ok["tag"])
    r = control.plan(state(), [(0.0, 0.0, 0.0)], [], [], CFG)
    ck("路线点不足 刹停而非全松",
       r["throttle"] == 0.0 and r["brake"] > 0.0, "brake=%.2f" % r["brake"])
    r = control.plan(state(), pts_straight(40, dist0=30.0), [], [], CFG)
    ck("终点接近 降速+提示", r["v_target"] <= CFG["route"]["arrive_speed_mps"] and "接管" in r["tag"], r["tag"])
    base = control.plan(state(speed=15.0), pts, [], [], CFG)
    red = control.plan(state(speed=15.0), pts, [sem(25)], [], CFG)
    ck("红灯拉低目标速度", red["v_target"] < base["v_target"], "%.1f < %.1f" % (red["v_target"], base["v_target"]))
    ck("红灯成为约束项", "红灯" in (red["bind"] or ""), red["bind"] or "")
    stopped = control.plan(state(speed=0.0), pts, [sem(3)], [], CFG)
    ck("红灯停稳 保持制动", stopped["throttle"] == 0.0 and stopped["brake"] >= CFG["speed"]["hold_brake"],
       "brake=%.2f" % stopped["brake"])
    led = control.plan(state(speed=15.0), pts, [], [veh(20, speed=5.0)], CFG)
    ck("跟车成为约束项", "跟车" in (led["bind"] or ""), led["bind"] or "")

    print("=" * 78)
    print("E. 地图加载与坐标转换")
    print("=" * 78)
    tmp = tempfile.mkdtemp()
    uid = 4712345
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    b36, n = "", uid
    while n:
        b36 = digits[n % 36] + b36
        n //= 36
    forms = {
        "dict_list": {str(uid): [10.0, 2.0, -30.0]},
        "dict_obj": {str(uid): {"x": 10.0, "y": 2.0, "z": -30.0}},
        "list_obj": [{"uid": uid, "x": 10.0, "y": 2.0, "z": -30.0}],
        "base36": {b36: [10.0, 2.0, -30.0]},
    }
    for name, payload in forms.items():
        p = os.path.join(tmp, name + ".json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(payload, f)
        t = io.load_map(p)
        ck("load_map " + name, t.get(uid) == (10.0, 2.0, -30.0), repr(t.get(uid)))

    t = io.load_map(os.path.join(tmp, "dict_list.json"), coord_scale=0.5)
    ck("coord_scale 生效", t[uid] == (5.0, 1.0, -15.0), repr(t[uid]))
    t = io.load_map(os.path.join(tmp, "dict_list.json"))
    rp = io.route_points([(uid, 100.0, 10.0), (999, 90.0, 9.0), (0, 0.0, 0.0)], t)
    ck("route_points join 并跳过未知 uid", rp == [(10.0, -30.0, 100.0)], repr(rp))

    # parser 输出 -> 必须换回游戏轴序:world = [n.x, n.z, n.y]
    # parser 的 BigInt 走 toString(16),uid 是十六进制字符串
    src = os.path.join(tmp, "europe-nodes.json")
    with open(src, "w", encoding="utf-8") as f:
        json.dump([{"uid": format(uid, "x"), "x": 10.0, "y": -30.0, "z": 2.0}], f)
    out = os.path.join(tmp, "converted.json")
    proc = subprocess.run([sys.executable, os.path.join(HERE, "make_map_nodes.py"),
                           src, "--out=" + out], capture_output=True, text=True,
                          encoding="utf-8", errors="replace",
                          env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    ok = proc.returncode == 0 and os.path.isfile(out)
    ck("make_map_nodes 可运行", ok, (proc.stderr or "").strip()[:60])
    if ok:
        with open(out, encoding="utf-8") as f:
            conv = json.load(f)
        ck("parser 轴交换正确 [x,z,y]", conv[str(uid)] == [10.0, 2.0, -30.0], repr(conv[str(uid)]))

    ck("路线结构 16 字节", io.ROUTE_ITEM.size == 16)
    ck("路线内存 96000 字节", io.ROUTE_SIZE == 96000)
    ck("红绿灯内存 1920 字节", io.SEM_SIZE == 1920)
    ck("车流内存 6960 字节", io.TRAFFIC_SIZE == 6960)
    ck("状态内存 6 字节", io.STATUS_SIZE == 6)

    print("=" * 78)
    print("F. 运行时安全行为(假 I/O,不需要游戏)")
    print("=" * 78)
    import time

    import runtime

    class FakeTT:
        def __init__(self):
            self.sent = []

        def inputs(self):
            return {"steering": "float", "aforward": "float", "abackward": "float"}

        def state(self):
            return state(speed=10.0)

        def set_axis(self, name, value):
            self.sent.append((name, value))
            return True

        def neutral(self):
            for a in ("steering", "aforward", "abackward"):
                self.set_axis(a, 0.0)

    class FakeReaders:
        def __init__(self, route):
            self._route = route

        def route(self):
            return self._route

        def sems(self):
            return []

        def traffic(self):
            return []

        def status(self):
            return None

        def probe(self):
            return {"route": True, "sems": True, "traffic": True, "status": True}

        def close(self):
            pass

    uid0 = 1000
    table = {uid0 + i: (0.0, 0.0, -float(i)) for i in range(80)}
    route = [(uid0 + i, 1000.0 - i, 100.0) for i in range(80)]

    # F1 只读模式绝不发指令
    tt = FakeTT()
    r = runtime.Runner(copy.deepcopy(CFG), tt, FakeReaders(route), table, dry=True)
    r.start()
    time.sleep(0.35)
    snap = r.snapshot()
    r.stop()
    ck("DRY 模式不发送任何指令", tt.sent == [], "sent=%d" % len(tt.sent))
    ck("DRY 仍在计算决策", snap.get("alive") and snap.get("route_pts", 0) > 0,
       "pts=%s" % snap.get("route_pts"))
    ck("快照含俯视图数据", bool(snap.get("view")), "")

    # F2 非只读启用后会发指令
    tt2 = FakeTT()
    r2 = runtime.Runner(copy.deepcopy(CFG), tt2, FakeReaders(route), table, dry=False)
    r2.start()
    time.sleep(0.25)
    before = len(tt2.sent)
    ck("未启用时不发指令", before == 0, "sent=%d" % before)
    ck("待机时也探测 TruckTel(状态灯不误报断线)", r2.snapshot().get("link_ok") is True)
    r2.set_enabled(True)
    time.sleep(0.35)
    ck("启用后开始发指令", len(tt2.sent) > 0, "sent=%d" % len(tt2.sent))
    s2 = r2.snapshot()
    ck("快照有约束项与目标速度", s2.get("bind") is not None and s2.get("v_target_kph", 0) > 0,
       "%s %.1fkm/h" % (s2.get("bind"), s2.get("v_target_kph", 0)))

    # F3 停用立即归零
    tt2.sent.clear()
    r2.set_enabled(False)
    ck("停用后归零三轴",
       tt2.sent == [("steering", 0.0), ("aforward", 0.0), ("abackward", 0.0)],
       repr(tt2.sent[:3]))

    # F4 急停归零
    r2.set_enabled(True)
    time.sleep(0.2)
    tt2.sent.clear()
    r2.emergency_stop()
    ck("急停归零三轴",
       tt2.sent[:3] == [("steering", 0.0), ("aforward", 0.0), ("abackward", 0.0)],
       repr(tt2.sent[:3]))
    ck("急停后状态为未启用", r2.snapshot()["enabled"] is False)

    # F5 参数热重载生效
    cfg2 = copy.deepcopy(CFG)
    cfg2["speed"]["cap_mps"] = 5.0
    r2.reload_config(cfg2)
    r2.set_enabled(True)
    time.sleep(0.35)
    ck("热重载后目标速度受新上限约束", r2.snapshot()["v_target_kph"] <= 5.0 * 3.6 + 0.1,
       "%.1fkm/h" % r2.snapshot()["v_target_kph"])
    r2.stop()
    ck("stop 后归零", tt2.sent[-3:] == [("steering", 0.0), ("aforward", 0.0), ("abackward", 0.0)],
       repr(tt2.sent[-3:]))

    # F5b 卡住保护:目标要开、油门踩着但车速一直为 0(顶到施工围挡/护栏等) ->
    # 自动停控、归零三轴并在日志里提示;正常到达终点减速(目标速度低)不误触发
    class StuckTT(FakeTT):
        def __init__(self, st):
            super().__init__()
            self._st = st

        def state(self):
            return self._st

    cfg_sk = copy.deepcopy(CFG)
    cfg_sk["stuck"]["sec"] = 0.8
    tt_sk = StuckTT(state(speed=0.0))
    r_sk = runtime.Runner(cfg_sk, tt_sk, FakeReaders(route), table, dry=False)
    r_sk.start()
    r_sk.set_enabled(True)
    time.sleep(1.4)
    snap_sk = r_sk.snapshot()
    logged_sk = any("疑似顶住障碍物" in m for _t, m in r_sk.logs)
    r_sk.stop()
    ck("卡住保护:顶着障碍不动 -> 停控归零并提示",
       logged_sk and snap_sk.get("enabled") is False and ("aforward", 0.0) in tt_sk.sent,
       "logged=%s en=%s" % (logged_sk, snap_sk.get("enabled")))
    tt_end = StuckTT(state(x=0.0, z=-78.0, speed=0.0))
    route_end = [(uid0 + i, float(79 - i), 100.0) for i in range(80)]
    r_end = runtime.Runner(cfg_sk, tt_end, FakeReaders(route_end), table, dry=False)
    r_end.start()
    r_end.set_enabled(True)
    time.sleep(1.2)
    snap_end = r_end.snapshot()
    logged_end = any("疑似顶住障碍物" in m for _t, m in r_end.logs)
    r_end.stop()
    ck("卡住保护:终点减速/计划内停车不误触发", (not logged_end) and snap_end.get("enabled") is True,
       "logged=%s en=%s tag=%s" % (logged_end, snap_end.get("enabled"), snap_end.get("tag")))

    # F6 转向走 ETS2LAPluginInput(比例通道):每拍都写插件,TruckTel 不再发 steering
    ck("ETS2LAPluginInput 结构 26 字节", io.INPUT_SIZE == 26 and io.INPUT_FMT.size == 26)
    _b = io.INPUT_FMT.pack(0.3, True, 123.5, 0.0, False, 0.0)
    _s, _ov, _ts, _a, _pa, _ats = io.INPUT_FMT.unpack(_b)
    ck("ETS2LAPluginInput 往返",
       abs(_s - 0.3) < 1e-6 and _ov is True and _ts == 123.5 and _a == 0.0 and _pa is False)

    class FakePin:
        def __init__(self):
            self.writes, self.released, self.closed = [], 0, False

        def set_steering(self, v, t=None):
            self.writes.append(v)
            return True

        def release(self):
            self.released += 1
            return True

        def close(self):
            self.closed = True

    pin = FakePin()
    tt_p = FakeTT()
    r_p = runtime.Runner(copy.deepcopy(CFG), tt_p, FakeReaders(route), table,
                         dry=False, pin=pin)
    r_p.start()
    r_p.set_enabled(True)
    time.sleep(0.35)
    ck("插件通道: 每拍刷新转向(>1次)", len(pin.writes) >= 2, "writes=%d" % len(pin.writes))
    ck("插件通道: 转向值有界", all(-1.0 <= v <= 1.0 for v in pin.writes))
    ck("插件通道: TruckTel 不再发 steering",
       all(a != "steering" for a, _v in tt_p.sent), repr(tt_p.sent[:3]))
    r_p.set_enabled(False)
    ck("插件通道: 停用即释放覆盖", pin.released >= 1)
    r_p.stop()
    ck("插件通道: stop 关闭映射", pin.closed is True)

    # F7 异常停车(failsafe)时必须释放插件转向覆盖,否则手动打方向没反应
    class PausedTT(FakeTT):
        def state(self):
            return state(speed=0.0, paused=True)

    pin2 = FakePin()
    tt_f = PausedTT()
    r_f = runtime.Runner(copy.deepcopy(CFG), tt_f, FakeReaders(route), table,
                         dry=False, pin=pin2)
    r_f.start()
    r_f.set_enabled(True)
    time.sleep(0.3)
    ck("failsafe 时释放插件转向覆盖(可手动打方向)",
       pin2.released >= 1 and len(pin2.writes) == 0,
       "released=%d writes=%d" % (pin2.released, len(pin2.writes)))
    r_f.stop()

    print("=" * 78)
    print("G. P0 安全加固")
    print("=" * 78)
    # G1 异常刹停:低速用保持制动,高速用 fail_brake,暂停才全零
    f = control.failsafe(state(speed=20.0), CFG, "x")
    ck("高速异常用 fail_brake", near(f["brake"], CFG["speed"]["fail_brake"]), "%.2f" % f["brake"])
    f = control.failsafe(state(speed=0.0), CFG, "x")
    ck("停稳异常用 hold_brake", near(f["brake"], CFG["speed"]["hold_brake"]), "%.2f" % f["brake"])
    f = control.failsafe(state(speed=20.0, paused=True), CFG, "x")
    ck("暂停时仍三轴全零", (f["steer"], f["throttle"], f["brake"]) == (0.0, 0.0, 0.0))
    f = control.failsafe({}, CFG, "x")
    ck("拿不到速度也不崩", f["brake"] >= 0.0)

    # G2 参数校验
    ck("拒绝 NaN", io.check_param("steering.wheelbase_m", float("nan")) is not None)
    ck("拒绝 Inf", io.check_param("speed.cap_mps", float("inf")) is not None)
    ck("拒绝 0 轴距", io.check_param("steering.wheelbase_m", 0) is not None)
    ck("拒绝 0 最大转角", io.check_param("steering.max_steer_rad", 0) is not None)
    ck("拒绝负时距", io.check_param("follow.time_headway_s", -1) is not None)
    ck("拒绝非 ±1 转向符号", io.check_param("steering.sign", 0.5) is not None)
    ck("接受合法值", io.check_param("steering.wheelbase_m", 4.0) is None)
    ck("拒绝非数字", io.check_param("speed.cap_mps", "abc") is not None)
    ck("默认 config 全部合法", io.config_problems(CFG) == [], repr(io.config_problems(CFG)))
    badcfg = copy.deepcopy(CFG)
    badcfg["steering"]["max_steer_rad"] = 0.0
    ck("坏 config 被体检揪出", len(io.config_problems(badcfg)) >= 1)
    ck("坏 config 拒绝启动", runtime.build(badcfg, dry=True)[0] is None)

    # G3 控制线程异常兜底:注入一个会抛异常的 plan
    class BoomTT(FakeTT):
        pass

    tt3 = BoomTT()
    r3 = runtime.Runner(copy.deepcopy(CFG), tt3, FakeReaders(route), table, dry=False)
    orig_plan = control.plan

    def boom(*_a, **_k):
        raise ZeroDivisionError("注入的故障")

    control.plan = boom
    try:
        r3.start()
        r3.set_enabled(True)
        time.sleep(0.35)
        s3 = r3.snapshot()
    finally:
        control.plan = orig_plan
    ck("异常后 alive=False", s3["alive"] is False)
    ck("异常后自动关闭控制", s3["enabled"] is False)
    ck("异常后归零三轴",
       tt3.sent[-3:] == [("steering", 0.0), ("aforward", 0.0), ("abackward", 0.0)],
       repr(tt3.sent[-3:]))
    ck("异常写进日志", any("异常" in m for _t, m in r3.logs))
    r3.stop()

    # G4 玩家接管自动断开
    class HumanTT(FakeTT):
        def state(self):
            s = state(speed=10.0)
            s["truck.input.steering"] = 0.6      # 人在打方向
            return s

    cfg4 = copy.deepcopy(CFG)
    cfg4["takeover"]["enabled"] = True
    tt4 = HumanTT()
    r4 = runtime.Runner(cfg4, tt4, FakeReaders(route), table, dry=False)
    r4.start()
    r4.set_enabled(True)
    time.sleep(0.35)
    ck("检测到玩家操作即断开", r4.snapshot()["enabled"] is False, r4.snapshot()["tag"])
    ck("接管事件写进日志", any("玩家操作" in m for _t, m in r4.logs))
    r4.stop()
    cfg4["takeover"]["enabled"] = False
    tt5 = HumanTT()
    r5 = runtime.Runner(cfg4, tt5, FakeReaders(route), table, dry=False)
    r5.start()
    r5.set_enabled(True)
    time.sleep(0.3)
    ck("接管检测默认关闭时不误触发", r5.snapshot()["enabled"] is True)
    r5.stop()

    print("=" * 78)
    print("H. MPPI 控制器(闭环仿真)")
    print("=" * 78)
    import mppi as mppi_mod
    import sim as simmod

    mcfg = copy.deepcopy(CFG)
    mcfg["controller"]["mode"] = "mppi"
    mcfg["loop"]["tick_hz"] = 20
    mcfg["route"]["lane_offset_m"] = 0.0       # 仿真路径本身就是参考线,不加车道偏移

    mp = mppi_mod.MPPI(mcfg, seed=7)
    st0, th0, br0 = mp.step(0.0, 0.0, 0.0, 12.0, pts_straight(), 0, 14.0, None, None)
    ck("MPPI 输出有界", -1 <= st0 <= 1 and 0 <= th0 <= 1 and 0 <= br0 <= 1,
       "steer=%.3f thr=%.2f brk=%.2f" % (st0, th0, br0))

    # 右弯前几拍必须往右打(sign=-1 → 负)
    msign = mppi_mod.MPPI(mcfg, seed=7)
    cp = simmod.curve_path(60.0)
    for _ in range(3):
        sgn, _t, _b = msign.step(0.0, 0.0, 0.0, 12.0, cp, 0, 12.0, None, None)
    ck("右弯初始转向为负", sgn < 0.0, "steer=%.3f" % sgn)

    # 停车线:前方 12m 处必须停,不能给油
    mstop = mppi_mod.MPPI(mcfg, seed=7)
    for _ in range(10):
        s4, t4, b4 = mstop.step(0.0, 0.0, 0.0, 10.0, pts_straight(), 0, 0.0, 12.0, None)
    ck("前方停车线 -> 刹车不给油", t4 == 0.0 and b4 > 0.0, "thr=%.2f brk=%.2f" % (t4, b4))

    ma = mppi_mod.MPPI(mcfg, seed=11)
    mb = mppi_mod.MPPI(mcfg, seed=11)
    ra = ma.step(0.0, 0.0, 0.0, 12.0, cp, 0, 12.0, None, None)
    rb = mb.step(0.0, 0.0, 0.0, 12.0, cp, 0, 12.0, None, None)
    ck("同种子结果可复现", ra == rb, repr(ra))

    dcfg = copy.deepcopy(mcfg)
    dcfg["mppi"]["model"] = "dynamic"
    md = mppi_mod.MPPI(dcfg, seed=3)
    sd, td, bd = md.step(0.0, 0.0, 0.0, 15.0, cp, 0, 15.0, None, None)
    ck("动力学模型可运行且输出有界",
       all(v == v for v in (sd, td, bd)) and -1 <= sd <= 1 and 0 <= td <= 1 and 0 <= bd <= 1,
       "steer=%.3f thr=%.2f brk=%.2f" % (sd, td, bd))

    # 闭环:这才是有意义的评价(开环把车钉在原点会越打越多,是测法错误)
    cases = [("直行", simmod.straight_path(), 0.8, 0.8),
             ("R80 弯", simmod.curve_path(80.0), 0.0, 1.0),
             ("R40 弯", simmod.curve_path(40.0), 0.0, 1.2)]
    for name, path, lat0, lim in cases:
        rm = simmod.run(mcfg, path, "mppi", seconds=8.0, lat0=lat0)
        rp = simmod.run(mcfg, path, "pure_pursuit", seconds=8.0, lat0=lat0)
        ck("闭环 %s MPPI 横向 RMS < %.1fm" % (name, lim), rm and rm["rms"] < lim,
           "%.3fm(纯跟踪 %.3fm)" % (rm["rms"], rp["rms"]) if rm else "None")
        ck("闭环 %s MPPI 不发散" % name, rm and rm["peak"] < 3.0,
           "峰值 %.3fm" % rm["peak"] if rm else "None")
        ck("闭环 %s 转向不抖" % name, rm and rm["max_jump"] < 0.4,
           "maxΔ=%.3f" % rm["max_jump"] if rm else "None")

    r = control.plan(state(speed=12.0), pts_straight(), [], [], mcfg,
                     mppi=mppi_mod.MPPI(mcfg, seed=5))
    ck("plan 接入 MPPI 后输出有界",
       -1 <= r["steer"] <= 1 and 0 <= r["throttle"] <= 1 and 0 <= r["brake"] <= 1,
       "steer=%.3f" % r["steer"])
    ck("MPPI 仍受红绿灯约束",
       "红灯" in (control.plan(state(speed=15.0), pts_straight(), [sem(25)], [], mcfg,
                            mppi=mppi_mod.MPPI(mcfg, seed=5))["bind"] or ""))

    mperf = mppi_mod.MPPI(CFG, seed=1)
    mperf.step(0.0, 0.0, 0.0, 15.0, pts_straight(), 0, 15.0, None, None)
    t0 = time.perf_counter()
    for _ in range(5):
        mperf.step(0.0, 0.0, 0.0, 15.0, pts_straight(), 0, 15.0, None, None)
    ms = (time.perf_counter() - t0) / 5 * 1000
    ck("默认规模单拍耗时 < 40ms(20Hz 可用)", ms < 40.0, "%.1fms" % ms)

    ck("停止线取最近障碍", near(control.stop_line_lon([sem(40), sem(20)], 0, 0, 0.0, CFG["traffic_light"]),
                          20 - CFG["traffic_light"]["stop_margin_m"]))
    ck("绿灯不产生停止线",
       control.stop_line_lon([sem(30, st=io.LIGHT_GREEN)], 0, 0, 0.0, CFG["traffic_light"]) is None)

    # 回归:曾经出现过"直路上打满方向"——代价变大后数值 softmax 退化成均匀权重,
    # nominal 随机游走到饱和再也出不来。改用排名权重后必须不会再犯。
    mlong = mppi_mod.MPPI(mcfg, seed=7)
    mx = mz = mh = 0.0
    mv, mda = 21.9, 0.0
    worst_steer = 0.0
    sp = simmod.straight_path()
    pi2 = 0
    for k in range(600):                      # 30s @20Hz,贴着限速跑直路
        if k % 1 == 0:
            sub = sp[pi2:]
            ii, _off = control.nearest_index(sub, mx, mz, 60)
            pi2 += ii
            stt = {"truck.world.placement": [mx, 0.0, mz, mh], "truck.speed": mv,
                   "truck.navigation.speed.limit": 25.0, "frame.paused": False}
            rr = control.plan(stt, sub, [], [], mcfg, mppi=mlong)
            worst_steer = max(worst_steer, abs(rr["steer"]))
            dcmd = rr["steer"] / (mcfg["steering"]["sign"] * mcfg["steering"]["scale"]) \
                * mcfg["steering"]["max_steer_rad"]
            mda += (dcmd - mda) * min(1.0, 0.05 / 0.15)
            mv = max(0.0, mv + (rr["throttle"] * 3.0 - rr["brake"] * 6.0) * 0.05)
            mh -= mv * math.tan(mda) / mcfg["steering"]["wheelbase_m"] * 0.05 / (2 * math.pi)
            mh %= 1.0
            th = mh * 2 * math.pi
            mx += -mv * math.sin(th) * 0.05
            mz += -mv * math.cos(th) * 0.05
    ck("长跑直路不打满方向(饱和回归)", worst_steer < 0.6, "max|steer|=%.3f" % worst_steer)

    print("=" * 78)
    print("I. 录制与回放")
    print("=" * 78)
    import recorder
    import replay

    rdir = tempfile.mkdtemp()
    rpath = os.path.join(rdir, "t.jsonl")
    rec = recorder.Recorder(rpath, CFG, max_mb=64)
    frames_in = []
    for k in range(6):
        stt = state(speed=10.0 + k, z=-float(k))
        pp = pts_straight()
        sm = [sem(30)]
        vh = [veh(40, speed=8.0, trailers=[trailer(29)])]
        out = control.plan(stt, pp, sm, vh, CFG)
        rec.frame(stt, pp, sm, vh, out)
        frames_in.append((stt, pp, sm, vh, out))
    rec.close()
    meta, got = recorder.load(rpath)
    ck("记录行数 = 帧数+1(meta)", rec.n == 7, "n=%d" % rec.n)
    ck("回放读回帧数正确", len(got) == 6, "n=%d" % len(got))
    ck("meta 里带 config", bool(meta and meta.get("cfg", {}).get("speed")))
    ck("路线去重生效(第2帧起 route=null)",
       sum(1 for line in open(rpath, encoding="utf-8")
           if '"route":null' in line) == 5)
    ck("补齐后路线点数一致", all(len(g["pts"]) == len(frames_in[i][1])
                          for i, g in enumerate(got)))
    ck("挂车往返不丢", len(got[0]["vehs"][0]["trailers"]) == 1)
    ck("红绿灯往返一致", got[0]["sems"][0]["state"] == io.LIGHT_RED)

    # 同配置回放:纯跟踪是确定性的,决策必须逐帧一致
    cfg_same = copy.deepcopy(CFG)
    diffs = []
    for i, g in enumerate(got):
        r = control.plan(g["state"], g["pts"], g["sems"], g["vehs"], cfg_same)
        diffs.append(abs(r["steer"] - frames_in[i][4]["steer"]))
    ck("同配置回放决策一致", max(diffs) < 1e-6, "maxΔ=%.2e" % max(diffs))

    # --set 校验与非法拒绝
    cset = replay.apply_sets(copy.deepcopy(CFG), ["speed.cap_mps=18"])
    ck("--set 生效", cset["speed"]["cap_mps"] == 18.0)
    try:
        replay.apply_sets(copy.deepcopy(CFG), ["steering.wheelbase_m=0"])
        rejected = False
    except SystemExit:
        rejected = True
    ck("--set 拒绝非法值", rejected)

    # 运行时挂载记录器:开启后 stop 应落盘
    cfg_rec = copy.deepcopy(CFG)
    cfg_rec["record"] = {"enabled": True, "dir": rdir, "max_mb": 64}
    tt6 = FakeTT()
    r6 = runtime.Runner(cfg_rec, tt6, FakeReaders(route), table, dry=True)
    r6.start()
    time.sleep(0.35)
    ck("运行时报告正在记录", r6.snapshot().get("recording") is True)
    rp = r6.rec_path
    r6.stop()
    ck("stop 后记录已关闭", r6.snapshot().get("recording") is False)
    ck("记录文件已落盘且有内容", os.path.isfile(rp) and os.path.getsize(rp) > 200,
       "%d 字节" % (os.path.getsize(rp) if os.path.isfile(rp) else -1))
    _m2, f2 = recorder.load(rp)
    ck("真实运行时记录可回放", len(f2) >= 2, "%d 帧" % len(f2))

    print("=" * 78)
    print("J. 本车挂车(自动识别 / 限速缩放 / 折角告警)")
    print("=" * 78)
    # TruckTel 扁平键:trailer.<idx>.connected / world.placement
    st_t = state(speed=12.0)
    st_t["trailer.0.connected"] = True
    st_t["trailer.0.world.placement"] = [0.0, 0.0, 8.0, 0.0, 0.0, 0.0]
    st_t["trailer.1.connected"] = False
    own = io.own_trailers(st_t)
    ck("识别已连接挂车", len(own) == 1 and own[0]["index"] == "0", repr(own))
    ck("未挂接 trailer.1 被忽略", all(t["index"] != "1" for t in own))
    ck("无挂车字段 -> 空列表", io.own_trailers(state()) == [])
    ck("折角计算:同向 0°", abs(io.hitch_angle_deg(0.0, own)) < 1e-6)
    ck("折角计算:挂车偏 20°", abs(io.hitch_angle_deg(0.0, [{"heading": 20 / 360.0}])) - 20.0 < 1e-6)
    ck("折角无挂车 -> None", io.hitch_angle_deg(0.0, []) is None)

    # 带挂车:同一路线/状态下硬上限和弯道限速更保守、跟车间距更大、tag 标明带挂车
    cfg_tr = copy.deepcopy(CFG)
    cfg_tr["route"]["lane_offset_m"] = 0.0
    st_notr = state(speed=12.0, limit=30.0)
    r_nt = control.plan(st_notr, pts_straight(), [], [], cfg_tr)
    r_tr = control.plan(st_t, pts_straight(), [], [], cfg_tr)
    ck("带挂车被识别并标记", r_tr["trailer"] is True and "带挂车" in r_tr["tag"]
       and r_nt["trailer"] is False)
    # 用弯道看限速:同一条 45° 弯,带挂车目标速度更低
    turn_t = [(0.0, 0.0, 100.0), (0.0, -20.0, 80.0), (14.0, -34.0, 40.0), (30.0, -40.0, 0.0)]
    st_t2 = dict(st_t, **{"truck.speed": 13.9, "truck.world.placement": [0.0, 0.0, 0.0, 0.0]})
    r_t_nt = control.plan(state(speed=13.9, limit=25.0), turn_t, [], [], cfg_tr)
    r_t_tr = control.plan(st_t2, turn_t, [], [], cfg_tr)
    ck("带挂车过弯限速更低", r_t_tr["v_target"] < r_t_nt["v_target"] - 0.1,
       "无挂车%.1f 带挂车%.1f" % (r_t_nt["v_target"], r_t_tr["v_target"]))

    # 跟车:带挂车时期望间距更大 -> 同样前车/距离下允许速度不高于无挂车
    lead_car = [veh(30.0, speed=8.0)]
    r_f_nt = control.plan(state(speed=12.0, limit=30.0), pts_straight(), [], lead_car, cfg_tr)
    r_f_tr = control.plan(st_t, pts_straight(), [], lead_car, cfg_tr)
    ck("带挂车跟车更保守", r_f_tr["v_target"] <= r_f_nt["v_target"] + 1e-6,
       "无挂车%.2f 带挂车%.2f" % (r_f_nt["v_target"], r_f_tr["v_target"]))

    # 折角过大:限速按 0.6 倍并告警
    st_big = state(speed=12.0, limit=30.0)
    st_big["trailer.0.connected"] = True
    st_big["trailer.0.world.placement"] = [0.0, 0.0, 8.0, 80 / 360.0, 0.0, 0.0]
    r_big = control.plan(st_big, pts_straight(), [], [], cfg_tr)
    ck("折角过大:告警且限速收紧", "折角" in r_big["tag"] and r_big["v_target"] < r_tr["v_target"],
       "%.1f vs %.1f %s" % (r_big["v_target"], r_tr["v_target"], r_big["tag"]))
    cfg_off = copy.deepcopy(cfg_tr)
    cfg_off["trailer"]["enabled"] = False
    r_off = control.plan(st_t, pts_straight(), [], [], cfg_off)
    ck("trailer.enabled=false 关闭挂车处理", r_off["trailer"] is False)

    # 运动学挂车路径检查:直线不越界;右弯内切 -> 尽量左让线;R 大不触发;S 弯反弯不叠加
    def _arc(Rq, n=180):
        return [(Rq * (1 - math.cos(s / Rq)), -Rq * math.sin(s / Rq), 200.0 - s)
                for s in [float(i) for i in range(n)]]
    tp_j = cfg_tr["trailer"]
    rc_s = control.trailer_path_check([(0.0, -float(i), 100.0 - i) for i in range(80)],
                                      0.0, 0.0, tp_j)
    ck("挂车路径检查:直线不越界不让线", rc_s["cut_m"] == 0.0 and rc_s["shift_m"] == 0.0,
       "cut=%.3f shift=%.3f" % (rc_s["cut_m"], rc_s["shift_m"]))
    rc_r = control.trailer_path_check(_arc(30.0), 0.0, 0.0, tp_j)
    ck("挂车路径检查:右弯 R30 内切越界(cut>0)且向左让线",
       rc_r["cut_m"] > 0.2 and rc_r["shift_m"] > 0.1, "cut=%.3f shift=%.3f" % (rc_r["cut_m"], rc_r["shift_m"]))
    # 让线在路径右法线方向为负(左)
    _j = 40
    _dx, _dz = rc_r["pts"][_j][0] - _arc(30.0)[_j][0], rc_r["pts"][_j][1] - _arc(30.0)[_j][1]
    _tx, _tz = _arc(30.0)[_j + 1][0] - _arc(30.0)[_j][0], _arc(30.0)[_j + 1][1] - _arc(30.0)[_j][1]
    _ln = math.hypot(_tx, _tz)
    _lat = _dx * (-_tz / _ln) + _dz * (_tx / _ln)
    ck("挂车路径检查:右弯让线方向为左(lat<0)", _lat < -0.05, "lat=%.3f" % _lat)
    rc_l = control.trailer_path_check(_arc(-30.0), 0.0, 0.0, tp_j)
    ck("挂车路径检查:左弯 cut<0 对称", rc_l["cut_m"] < -0.2 and rc_l["shift_m"] > 0.1,
       "cut=%.3f shift=%.3f" % (rc_l["cut_m"], rc_l["shift_m"]))
    rc_b = control.trailer_path_check(_arc(100.0), 0.0, 0.0, tp_j)
    ck("挂车路径检查:R100 大弯不触发", rc_b["shift_m"] == 0.0, "cut=%.3f" % rc_b["cut_m"])
    rc_c = control.trailer_path_check(_arc(30.0), 0.0, 0.0, tp_j)
    _kmax = control.max_curvature_ahead(rc_c["pts"], 0, 60.0)
    ck("挂车路径检查:让线后路径曲率不失控", _kmax < 2.0 / 30.0, "κ=%.4f (1/R=%.4f)" % (_kmax, 1 / 30.0))
    rc_off = dict(tp_j, path_check=False)
    c2 = copy.deepcopy(cfg_tr); c2["trailer"]["path_check"] = False
    st_curve = dict(state(speed=10.0), **{"truck.world.placement": [0.0, 0.0, 0.0, 0.0],
                                          "trailer.0.connected": True,
                                          "trailer.0.world.placement": [0.0, 0.0, 9.0, 0.0, 0.0, 0.0]})
    r_on = control.plan(st_curve, _arc(30.0), [], [], cfg_tr)
    r_off2 = control.plan(st_curve, _arc(30.0), [], [], c2)
    ck("plan 接入挂车路径检查:越界时让线并写 tag",
       r_on["trailer_shift_m"] > 0.1 and "让线" in r_on["tag"] and r_off2["trailer_shift_m"] == 0.0,
       "on shift=%.2f off shift=%.2f" % (r_on["trailer_shift_m"], r_off2["trailer_shift_m"]))
    ck("plan:无挂车时不跑路径检查", r_nt["trailer_shift_m"] == 0.0 and r_nt["trailer_cut_m"] == 0.0)
    # 与超车路径不冲突:不超车(overtake 关闭)时参考线正常
    ck("参数校验:trailer.path_* 合法", io.check_param("trailer.path_max_slope", 0.03) is None
       and io.check_param("trailer.path_gain", 0.8) is None)

    # 车道数:map_lanes 偏移反推 + lanes_ahead
    lanes_j = {(1, 2): (6.75, -2.25), (2, 3): (11.25, -2.25), (3, 4): (2.25, 2.25)}
    cnt = io.lane_counts_from_offsets(lanes_j)
    ck("车道数反推:双车道单行/三车道单行/双向一车道",
       cnt[(1, 2)][0] == 2 and cnt[(2, 3)][0] == 3 and cnt[(3, 4)] == (1, 1), repr(cnt))
    tab_j = {1: (0.0, 0.0, 0.0), 2: (0.0, 0.0, -100.0), 3: (0.0, 0.0, -200.0),
             4: (0.0, 0.0, -300.0)}
    rte_j = [(1, 400.0, 0.0), (2, 300.0, 0.0), (3, 200.0, 0.0), (4, 100.0, 0.0)]
    la = io.lanes_ahead(rte_j, tab_j, cnt, 0.0, -50.0, 120.0)
    ck("lanes_ahead:当前段 2 车道,前方 120m 内最少 2",
       la["lanes_now"] == 2 and la["lanes_min"] == 2, repr(la))
    la2 = io.lanes_ahead(rte_j, tab_j, cnt, 0.0, -50.0, 260.0)
    ck("lanes_ahead:看满 260m 后遇到单车道 -> min=1",
       la2["lanes_now"] == 2 and la2["lanes_min"] == 1, repr(la2))
    la3 = io.lanes_ahead([(1, 100.0, 0.0)], tab_j, cnt, 0.0, -50.0, 120.0)
    ck("lanes_ahead:剩余路线不足 2 节点 -> 0", la3["lanes_now"] == 0, repr(la3))
    ck("lanes_ahead:没车道数 -> 0", io.lanes_ahead(rte_j, tab_j, None, 0, -50, 120)["lanes_now"] == 0)

    print("=" * 78)
    print("K. 高速条件超车(状态机 / 变道路径 / 间隙检查)")
    print("=" * 78)
    cfg_oc = copy.deepcopy(CFG)
    cfg_oc["route"]["lane_offset_m"] = 0.0
    cfg_oc["overtake"]["enabled"] = True
    cfg_oc["overtake"]["min_speed_mps"] = 15.0
    oc = control.Overtake()
    # 车放在原点朝北:x=0 为右车道中心,x=-4.5 为左车道中心,前车 lon=20 -> 世界 z=-20
    st_oc = dict(state(speed=20.0, limit=30.0), **{"truck.world.placement": [0.0, 0.0, 0.0, 0.0]})
    st_oc_left = dict(st_oc, **{"truck.world.placement": [-4.5, 0.0, 0.0, 0.0]})
    pts_oc = [(0.0, -float(i), 500.0 - i) for i in range(400)]
    lanes_2 = {"lanes_now": 2, "lanes_min": 2, "ahead_m": 300.0}
    slow = veh(20.0, lat=0.0, speed=15.0, vid=1)
    r0 = control.plan(st_oc, pts_oc, [], [slow], cfg_oc, overtake=oc, lanes=lanes_2, dt=0.1)
    ck("满足条件 -> 进入向左变道", oc.phase == "change_left" and r0["overtake"] == "超车变道",
       "phase=%s steer=%.3f %s" % (oc.phase, r0["steer"], r0["tag"]))
    ck("变道时向左打方向(steer>0,右转符号为负)", r0["steer"] > 0.0, "steer=%.4f" % r0["steer"])
    for _ in range(60):
        control.plan(st_oc, pts_oc, [], [slow], cfg_oc, overtake=oc, lanes=lanes_2, dt=0.1)
    ck("变道完成 -> 进入左侧超越", oc.phase == "passing", "phase=%s" % oc.phase)
    # 车已在左车道(x=-4.5),原车道慢车(lat=+4.5)不在跟车走廊内 -> 不被它限速
    r1 = control.plan(st_oc_left, pts_oc, [], [slow], cfg_oc, overtake=oc, lanes=lanes_2, dt=0.1)
    ck("超越时不受原车道慢车限速", "跟车" not in (r1["bind"] or ""),
       "bind=%s v=%.1f" % (r1["bind"], r1["v_target"]))
    # 被超越的慢车还在右道车体前方 20m(并排/未拉开) -> 留在左道
    r2 = control.plan(st_oc_left, pts_oc, [], [slow], cfg_oc, overtake=oc, lanes=lanes_2, dt=0.1)
    ck("右道被超车辆未拉开 -> 继续留在左道", oc.phase == "passing", "phase=%s" % oc.phase)
    # 被超越的车已落到车后 30m -> 右道安全,可以回去
    passed = veh(-30.0, lat=0.0, speed=15.0, vid=6)
    r3 = control.plan(st_oc_left, pts_oc, [], [passed], cfg_oc, overtake=oc, lanes=lanes_2, dt=0.1)
    ck("右道已空 -> 进入回原车道且向右打方向(steer<0)",
       oc.phase == "returning" and r3["steer"] < 0.0, "phase=%s steer=%.4f" % (oc.phase, r3["steer"]))
    for _ in range(80):
        control.plan(st_oc_left, pts_oc, [], [passed], cfg_oc, overtake=oc, lanes=lanes_2, dt=0.1)
    ck("回原车道完成 -> idle + 冷却中", oc.phase == "idle" and oc.cooldown > 0.0,
       "phase=%s cd=%.1f" % (oc.phase, oc.cooldown))
    # 右道后方 15m 有车(车距不足) -> 也不回
    o_back = control.Overtake()
    o_back.phase = "passing"
    r_b = control.plan(st_oc_left, pts_oc, [], [veh(-15.0, lat=0.0, speed=15.0, vid=7)],
                       cfg_oc, overtake=o_back, lanes=lanes_2, dt=0.1)
    ck("右道后方车距不足 -> 继续留在左道", o_back.phase == "passing", "phase=%s" % o_back.phase)

    # 各种不满足条件的情况(车在原点右车道)
    def _idle_after(traffic, lanes_i, st_i=None, sems_i=()):
        o2 = control.Overtake()
        r = control.plan(st_i or st_oc, pts_oc, list(sems_i), traffic,
                         cfg_oc, overtake=o2, lanes=lanes_i, dt=0.1)
        return o2.phase == "idle", r

    ok_idle, r_i = _idle_after([slow], {"lanes_now": 1, "lanes_min": 1})
    ck("单车道不超车", ok_idle and "2车道" in (r_i["overtake_why"] or ""), r_i["overtake_why"])
    ok_idle, r_i = _idle_after([slow], {"lanes_now": 2, "lanes_min": 1})
    ck("前方车道减少不超车", ok_idle and "车道减少" in (r_i["overtake_why"] or ""), r_i["overtake_why"])
    ok_idle, r_i = _idle_after([veh(20.0, lat=0.0, speed=23.5)], lanes_2)
    ck("前车不慢不超车", ok_idle and "前车不慢" in (r_i["overtake_why"] or ""), r_i["overtake_why"])
    ok_idle, r_i = _idle_after([], lanes_2)
    ck("本车道无前车不超车", ok_idle and "无前车" in (r_i["overtake_why"] or ""), r_i["overtake_why"])
    st_slow = dict(st_oc, **{"truck.speed": 10.0})
    ok_idle, r_i = _idle_after([slow], lanes_2, st_slow)
    ck("车速未达高速门槛不超车", ok_idle and "高速门槛" in (r_i["overtake_why"] or ""), r_i["overtake_why"])
    # 左车道有车(侧方) -> 不开始
    left_car = veh(-5.0, lat=-4.5, speed=22.0, vid=4)
    ok_idle, r_i = _idle_after([slow, left_car], lanes_2)
    ck("左车道有车不开始超车", ok_idle and ("车" in (r_i["overtake_why"] or "")), r_i["overtake_why"])
    # 左车道后方快车逼近 -> 不开始
    fast_back = veh(-40.0, lat=-4.5, speed=26.0, vid=5)
    ok_idle, r_i = _idle_after([slow, fast_back], lanes_2)
    ck("左车道后方快车不开始超车", ok_idle and "快车" in (r_i["overtake_why"] or ""), r_i["overtake_why"])
    # 前方红灯 -> 不开始
    ok_idle, r_i = _idle_after([slow], lanes_2, sems_i=[sem(40.0)])
    ck("前方红灯不超车", ok_idle and "灯/闸" in (r_i["overtake_why"] or ""), r_i["overtake_why"])
    # 前方急弯 -> 不开始
    curve_oc = [(0.0, 0.0, 100.0), (0.0, -20.0, 80.0), (14.0, -34.0, 40.0), (30.0, -40.0, 0.0)]
    o3 = control.Overtake()
    r_cv = control.plan(st_oc, [(0.0, -float(i), 500.0 - i) for i in range(10)] + curve_oc[1:],
                        [], [slow], cfg_oc, overtake=o3, lanes=lanes_2, dt=0.1)
    ck("前方急弯不超车", o3.phase == "idle" and "急弯" in (r_cv["overtake_why"] or ""),
       r_cv["overtake_why"])

    # 变道路径几何:左偏移 -4.5m,平滑过渡,终点落在左车道中心,首点偏移≈0
    base_l = [(0.0, -float(i), 100.0 - i) for i in range(120)]
    lp = control.lane_change_path(base_l, 0.0, -4.5, 60.0)
    ck("lane_change_path:首点仍在原车道(≈0)", abs(lp[0][0]) < 0.05, "x0=%.3f" % lp[0][0])
    ck("lane_change_path:60m 后到达左车道中心(-4.5)", abs(lp[61][0] + 4.5) < 0.05,
       "x61=%.3f" % lp[61][0])
    ck("lane_change_path:终点保持在左车道", abs(lp[-1][0] + 4.5) < 0.05, "xend=%.3f" % lp[-1][0])
    mid = lp[30][0]
    ck("lane_change_path:中途在 0 和 -4.5 之间(S 形)", -4.5 < mid < 0.0, "x30=%.3f" % mid)
    ck("lane_change_path:无横向阶跃", max(abs(lp[k + 1][0] - lp[k][0]) for k in range(len(lp) - 1)) < 0.2)
    ck("lane_change_path:偏移 0 时原样返回", control.lane_change_path(base_l, 0.0, 0.0, 60.0) == base_l)

    # overtake.enabled=false(默认)时,Overtake 传入也不生效,行为与旧版一致
    cfg_oc_off = copy.deepcopy(CFG)
    cfg_oc_off["route"]["lane_offset_m"] = 0.0
    o4 = control.Overtake()
    r_off = control.plan(st_oc, pts_oc, [], [slow], cfg_oc_off, overtake=o4, lanes=lanes_2, dt=0.1)
    ck("overtake.enabled=false:不超车且 tag 无超车", o4.phase == "idle" and "超车" not in r_off["tag"], r_off["tag"])
    # 不带 overtake 参数(旧调用方式)也不受影响
    r_old = control.plan(st_oc, pts_oc, [], [slow], cfg_oc_off)
    ck("旧调用方式(不传 overtake/lanes)行为不变", r_old["overtake"] == "" and "超车" not in r_old["tag"])

    print("=" * 78)
    print("L. 低油量自动找加油站")
    print("=" * 78)
    import refuel
    RC = CFG["refuel"]
    ck("低油量阈值:油量 50/600 且续航 103km -> 需要找加油站",
       refuel.should_refuel(50.6, 600.0, 103.0, RC) is True)
    ck("低油量阈值:油量 400/600 续航 900km -> 不需要",
       refuel.should_refuel(400.0, 600.0, 900.0, RC) is False)
    ck("低油量阈值:油量 0 -> 不规划(已熄火交给提示)",
       refuel.should_refuel(0.0, 600.0, 0.0, RC) is False)
    ck("低油量阈值:关闭开关时不触发",
       refuel.should_refuel(10.0, 600.0, 30.0, dict(RC, enabled=False)) is False)
    ck("油量恢复:50/600 -> 300/600 退出找加油站",
       refuel.refueled(300.0, 600.0, 700.0, RC) is True)
    ck("油量恢复:50/600 -> 120/600 仍在找",
       refuel.refueled(120.0, 600.0, 100.0, RC) is False)
    # 油量比例低但续航很远(119L/600 但续航 270km):触发后不能立刻"已恢复",否则每拍横跳
    ck("油量恢复对偶:119L/600 续航270km 触发后不立刻退出",
       refuel.should_refuel(119.5, 600.0, 270.0, RC) is True
       and refuel.refueled(119.5, 600.0, 270.0, RC) is False)
    ck("油量恢复对偶:300L 续航700km 两项都恢复才退出",
       refuel.should_refuel(300.0, 600.0, 700.0, RC) is False
       and refuel.refueled(300.0, 600.0, 700.0, RC) is True)

    # 小图:1-2-3-4 一条直路,3 号节点上有加油站
    nodes = {1: (0.0, 0.0, 0.0), 2: (0.0, 0.0, -100.0), 3: (0.0, 0.0, -200.0), 4: (0.0, 0.0, -300.0)}
    lanes = {(1, 2): (2.0, 0.0), (2, 3): (2.0, 0.0), (3, 4): (2.0, 0.0)}
    meta = {"1_2": [1, 0], "2_3": [1, 0], "3_4": [1, 0]}
    gas = [(0.0, -200.0)]
    gr = refuel.GasRouter(nodes, lanes, meta, {}, {}, gas)
    # 车在节点 1 附近朝南(h=0.0 -> 前方 (0,-1))
    res = gr.route_to_gas(0.0, 5.0, 0.0)
    ck("道路图找最近加油站:沿单向路找到 3 号节点",
       res is not None and res["path"] == [1, 2, 3] and abs(res["cost_m"] - 205.0) < 20.0,
       repr(res and (res["path"], round(res["cost_m"], 1))))
    rroute = refuel.build_refuel_route(res, {k: v[:2] for k, v in nodes.items()})
    ck("改道路线可转成 route_points 输入", len(rroute) == 3 and rroute[0][0] == 1 and rroute[-1][0] == 3)
    # 反向:车朝北,单向路只能向南 -> 找不到(没有对向车道)
    res_back = gr.route_to_gas(0.0, 5.0, 0.5)
    ck("道路图找最近加油站:方向不对不瞎改道", res_back is None)
    # 没有加油站 -> None
    gr2 = refuel.GasRouter(nodes, lanes, meta, {}, {}, [])
    ck("道路图找最近加油站:无加油站 -> None", gr2.route_to_gas(0.0, 5.0, 0.0) is None)

    # 沿任务路线找顺路加油站:只在未走部分找、横向太远不算、终点前没有就 None
    rpts = [(0.0, -float(i), 500.0 - i) for i in range(100)]     # 直路 100m,朝北
    glist = [(30.0, -50.0), (3.0, -70.0), (80.0, -20.0)]
    f = refuel.find_gas_on_route(rpts, glist, 0, max_lat_m=20.0)
    ck("路线顺路找加油站:取前方最近且在横向上限内的",
       f is not None and abs(f["ahead_m"] - 70.0) < 2.0 and abs(f["lat_m"] - 3.0) < 0.2,
       repr(f and {k: round(v, 1) if isinstance(v, float) else v for k, v in f.items()}))
    f2 = refuel.find_gas_on_route(rpts, glist, 80, max_lat_m=20.0)
    ck("路线顺路找加油站:已经走过的加油站不再考虑", f2 is None, repr(f2))
    f3 = refuel.find_gas_on_route(rpts, glist, 0, max_lat_m=2.0)
    ck("路线顺路找加油站:横向超过上限 -> None", f3 is None, repr(f3))
    f4 = refuel.find_gas_on_route(rpts, glist, 0, max_lat_m=20.0, max_cost_m=50.0)
    ck("路线顺路找加油站:超过最远距离 -> None", f4 is None, repr(f4))
    f5 = refuel.find_gas_on_route(rpts, [(3.0, 20.0)], 0, max_lat_m=20.0)
    ck("路线顺路找加油站:车身后的加油站不算", f5 is None, repr(f5))
    f6 = refuel.find_gas_on_route(rpts, [], 0, max_lat_m=20.0)
    ck("路线顺路找加油站:没有加油站 -> None", f6 is None, repr(f6))

    # 高架桥/下穿道:平面重合但高差 7.6m 的车不能算前车
    car_low = veh(20.0, lat=0.0, speed=0.0)
    car_low["y"] = 41.75
    v_lvl, why_lvl, gap_lvl = control.follow_speed_limit(
        [car_low], 0, 0, 0.0, 15.0, FC, ego_y=49.32)
    ck("跟车高度过滤:桥下 7.6m 的车忽略(不刹车)", v_lvl == control.INF and gap_lvl is None,
       "v=%s why=%s" % (v_lvl, why_lvl))
    car_same = dict(car_low, y=50.0)
    v_same, why_same, gap_same = control.follow_speed_limit(
        [car_same], 0, 0, 0.0, 15.0, FC, ego_y=49.32)
    ck("跟车高度过滤:同层车照常跟车", v_same < control.INF and gap_same is not None,
       "v=%.1f gap=%s" % (v_same, gap_same))
    # 没有 y 数据时不误过滤
    noy = veh(30.0, speed=10.0)
    noy.pop("y", None)
    v_noy, _, gap_noy = control.follow_speed_limit(
        [noy], 0, 0, 0.0, 15.0, FC, ego_y=49.32)
    ck("跟车高度过滤:无 y 数据不过滤", v_noy < control.INF and gap_noy is not None,
       "v=%.1f gap=%s" % (v_noy, gap_noy))

    # Runner._maybe_refuel 端到端:用假 TT/Readers + 临时 gas 文件跑一遍
    class _RefTT:
        def __init__(self, fuel, rng):
            self._s = state(speed=10.0)
            self._s["truck.fuel.amount"] = fuel
            self._s["truck.fuel.capacity"] = 600.0
            self._s["truck.fuel.range"] = rng
            self._s["truck.world.placement"] = [0.0, 0.0, 0.0, 0.0]
        def inputs(self):
            return {"steering": "float", "aforward": "float", "abackward": "float"}
        def state(self):
            return dict(self._s)
        def set_axis(self, a, v):
            return True
        def neutral(self):
            pass
    tmpg = tempfile.mkdtemp()
    gp = os.path.join(tmpg, "gas.json")
    json.dump([[3.0, -70.0]], open(gp, "w"))
    cfg_r = copy.deepcopy(CFG)
    cfg_r["map"]["gas_file"] = gp
    cfg_r["route"]["lane_offset_m"] = 0.0
    r_rt = runtime.Runner(cfg_r, _RefTT(100.0, 80.0), FakeReaders([]),
                          {1000 + i: (0.0, 0.0, -float(i)) for i in range(100)}, dry=True)
    gpts = [(0.0, -float(i), 500.0 - i) for i in range(100)]
    rr_ = r_rt._maybe_refuel(r_rt._tt.state(), (0.0, 0.0, 0.0), cfg_r, gpts)
    ck("Runner 顺路找加油站:低油量时返回去加油站路线",
       rr_ is not None and len(rr_) > 50 and rr_[-1][0] == 3.0 and rr_[-1][1] == -70.0,
       "len=%s" % (len(rr_) if rr_ else None))
    # 关闭开关 -> 不触发
    cfg_r["refuel"]["enabled"] = False
    r_rt2 = runtime.Runner(cfg_r, _RefTT(100.0, 80.0), FakeReaders([]),
                           {1000 + i: (0.0, 0.0, -float(i)) for i in range(100)}, dry=True)
    ck("Runner 顺路找加油站:开关关闭时不触发",
       r_rt2._maybe_refuel(r_rt2._tt.state(), (0.0, 0.0, 0.0), cfg_r, gpts) is None)

    # 已经到加油站门口:任务路线只剩 1 个点到加油站,补点避免 plan 报"路线点不足"
    cfg_r["refuel"]["enabled"] = True
    gp2 = os.path.join(tmpg, "gas2.json")
    json.dump([[3.0, -71.0]], open(gp2, "w"))
    cfg_r["map"]["gas_file"] = gp2
    r_rt3 = runtime.Runner(cfg_r, _RefTT(100.0, 80.0), FakeReaders([]),
                           {1000 + i: (0.0, 0.0, -float(i)) for i in range(100)}, dry=True)
    short_pts = [(0.0, -70.0, 10.0), (0.0, -71.0, 5.0), (0.0, -72.0, 0.0)]
    rr_short = r_rt3._maybe_refuel(r_rt3._tt.state(), (0.0, -70.0, 0.0), cfg_r, short_pts)
    ck("Runner 顺路找加油站:到加油站门口路线补足 3 点",
       rr_short is not None and len(rr_short) >= 3,
       "len=%s" % (len(rr_short) if rr_short else None))

    print("=" * 78)
    print("M. 换车一键标定")
    print("=" * 78)
    import truckcal
    st_cal = {
        "truck.id": "vehicle.mercedes.actros", "truck.brand": "Mercedes-Benz",
        "truck.name": "Actros",
        "truck.wheel.position": [[-1.01, 0.503, -1.565], [1.01, 0.503, -1.565],
                                 [-0.88, 0.503, 1.938], [0.88, 0.503, 1.938]],
        "truck.wheel.steerable": [True, True, False, False],
        "truck.wheel.steering": [0.0333, 0.0297, 0.0, 0.0],
        "truck.effective.steering": 0.283,
    }
    ck("轴距推导:前后轴 z 差 3.503m", near(truckcal.derive_wheelbase(st_cal), 3.503, 1e-3),
       "wb=%s" % truckcal.derive_wheelbase(st_cal))
    ck("最大转角推导:0.5 输入 0.056 圈 -> 约 0.70rad(40°)", 0.65 < (truckcal.derive_steer_ratio(
        [(0.283, 0.0315), (0.5, 0.056), (-0.5, -0.056)]) or 0) < 0.75,
       "r=%s" % truckcal.derive_steer_ratio([(0.283, 0.0315), (0.5, 0.056), (-0.5, -0.056)]))
    ck("转向样本太小时不推导", truckcal.derive_steer_ratio([(0.01, 0.001)]) is None)
    d = truckcal.derive(st_cal, [(0.283, 0.0315), (0.5, 0.056)])
    ck("derive 返回车型信息", d["truck_id"] == "vehicle.mercedes.actros" and d["wheelbase_m"] == 3.503,
       repr(d))
    cfg_cal = copy.deepcopy(CFG)
    cfg_cal["steering"]["wheelbase_m"] = 4.0
    cfg_cal["steering"]["max_steer_rad"] = 0.6
    d_both = dict(d, max_steer_rad=0.65)
    ch = truckcal.apply_to_config(cfg_cal, d_both)
    ck("apply 成对写回轴距与转角并报告变化",
       any(p == "steering.wheelbase_m" and abs(v - 3.503) < 1e-3 for p, _o, v in ch)
       and any(p == "steering.max_steer_rad" and abs(v - 0.65) < 1e-3 for p, _o, v in ch)
       and cfg_cal["steering"]["wheelbase_m"] == 3.503 and cfg_cal["steering"]["max_steer_rad"] == 0.65,
       repr(ch))
    ch2 = truckcal.apply_to_config(cfg_cal, d_both)
    ck("相同值不重复报告变化", ch2 == [], repr(ch2))
    # 只测到轴距、没测到最大转角 -> 不改 config(否则转向增益 wheelbase/max_steer 变小,弯道推头撞墙)
    cfg_one = copy.deepcopy(CFG)
    cfg_one["steering"]["wheelbase_m"] = 4.0
    ch3 = truckcal.apply_to_config(cfg_one, dict(d, max_steer_rad=None))
    ck("只测到轴距不改 config(防止转向增益失真)", ch3 == [] and cfg_one["steering"]["wheelbase_m"] == 4.0,
       repr(ch3))
    ck("车轮位置缺失 -> None", truckcal.derive_wheelbase({}) is None)

    print("=" * 78)
    print("通过 %d,失败 %d" % (PASS, FAIL))
    print("ALL PASS" if FAIL == 0 else "SOME FAILED —— 不要上车,先修")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())