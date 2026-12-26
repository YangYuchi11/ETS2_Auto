"""补全 map_roads.json:给漏掉的小 S 弯道路段补 Hermite 中心线样条。

背景:map_roads.json 原来是按"道路 length 明显大于节点弦长"筛出来的,只补了
C 形弯;S 形弯(先左后右)起终点偏移抵消,length≈弦长,被漏掉,路线退化成两点
直线弦,和真实路面最多差 ~2m,实车在弦两端会晃一下(偏离 2m 左右)。
节点数据(europe-nodes.json)带有 rotation(弧度,切线方向 (cos r, sin r),已用现有
46638 条曲线验证误差 < 0.01m),可以直接对缺曲线的路段做同样的 Hermite 样条:
  P(t) = h00*A + h10*L*tA + h01*B + h11*L*tB
只补满足以下条件、且原来没有的段(已有条目原样保留):
  - 两节点 rotation 都非 0、弦长 >= 8m
  - 两端切线与弦夹角 <= 40°(排除 prefab 内部/反向节点等旋转不可靠的段)
  - 样条相对弦的最大横向偏差 >= 0.25m(真正的弯道)
  - 跳过不可行驶的隐身/人行道 look(blke/invis/sw)

用法:
  python make_map_roads.py <parser输出目录>          # 原地补全 map_roads.json
  python make_map_roads.py <parser输出目录> --dry    # 只统计
"""

import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
N_PTS = 9
MIN_LAT_M = 0.25
MAX_DEV_DEG = 40.0
MIN_LEN_M = 8.0


def hermite(ax, az, bx, bz, ra, rb, n=N_PTS):
    L = math.hypot(bx - ax, bz - az)
    tax, taz = math.cos(ra), math.sin(ra)
    tbx, tbz = math.cos(rb), math.sin(rb)
    out = []
    for i in range(n):
        t = i / (n - 1.0)
        h00 = 2 * t ** 3 - 3 * t ** 2 + 1
        h10 = t ** 3 - 2 * t ** 2 + t
        h01 = -2 * t ** 3 + 3 * t ** 2
        h11 = t ** 3 - t ** 2
        x = h00 * ax + h10 * L * tax + h01 * bx + h11 * L * tbx
        z = h00 * az + h10 * L * taz + h01 * bz + h11 * L * tbz
        out.append([round(x, 2), round(z, 2)])
    return out


def bad_look(tok):
    t = (tok or "").lower()
    return (not t) or ("blke" in t) or ("invis" in t) or t.endswith("_sw") or "_sw" in t


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 1
    src = args[0]
    dry = "--dry" in sys.argv
    with open(os.path.join(HERE, "map_roads.json"), encoding="utf-8") as f:
        curves = json.load(f)
    with open(os.path.join(src, "europe-nodes.json"), encoding="utf-8") as f:
        nodes = {n["uid"]: n for n in json.load(f)}
    with open(os.path.join(src, "europe-roads.json"), encoding="utf-8") as f:
        roads = json.load(f)

    added = 0
    for r in roads:
        try:
            a = int(r["startNodeUid"], 16)
            b = int(r["endNodeUid"], 16)
        except (KeyError, ValueError):
            continue
        ka, kb = "%d_%d" % (a, b), "%d_%d" % (b, a)
        if ka in curves or kb in curves:
            continue
        if bad_look(r.get("roadLookToken")):
            continue
        na = nodes.get("%x" % a)
        nb = nodes.get("%x" % b)
        if na is None or nb is None:
            continue
        ra, rb = na.get("rotation") or 0.0, nb.get("rotation") or 0.0
        if ra == 0.0 or rb == 0.0:
            continue
        ax, az = na["x"], na["y"]          # parser 节点的 y 是游戏水平 Z
        bx, bz = nb["x"], nb["y"]
        L = math.hypot(bx - ax, bz - az)
        if L < MIN_LEN_M:
            continue
        cx, cz = (bx - ax) / L, (bz - az) / L
        da = math.degrees(math.acos(max(-1.0, min(1.0, math.cos(ra) * cx + math.sin(ra) * cz))))
        db = math.degrees(math.acos(max(-1.0, min(1.0, math.cos(rb) * cx + math.sin(rb) * cz))))
        if max(da, db) > MAX_DEV_DEG:
            continue
        pts = hermite(ax, az, bx, bz, ra, rb)
        lat_max = max(abs((p[0] - ax) * (-cz) + (p[1] - az) * cx) for p in pts[1:-1])
        if lat_max < MIN_LAT_M:
            continue
        curves[ka] = pts
        added += 1
    print("map_roads.json: 新增 %d 条(共 %d 条)" % (added, len(curves)))
    if not dry and added:
        with open(os.path.join(HERE, "map_roads.json"), "w", encoding="utf-8") as f:
            json.dump(curves, f, separators=(",", ":"))
        print("已写回 map_roads.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
