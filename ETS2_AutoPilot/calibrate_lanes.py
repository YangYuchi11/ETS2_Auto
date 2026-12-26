"""用路口导向线(map_turns.json)实测校正 map_lanes.json 的车道偏移。

为什么需要:map_lanes.json 原来的车道偏移是按 road look 的车道数/offset 用固定
4.5m 车道宽估算的。对电车路/隔离带/多车道单行路(如 ger34 "ger r2 tram"、
ger16 3 车道单行)误差可达 2~9m:实测 ger16 最右可通行车道在中心线右侧仅
+2.25m,旧公式给 11.25m,车会顺着偏出去的路线压人行道/护栏。

路口 prefab 的导航曲线(map_turns.json,游戏真实导向线)端点落在各条道路的
真实车道中心。按 road look 汇总所有 turn 端点的横向偏移,取最靠右的稳定簇
作为该 road look 本方向最右车道中心:
  - 单行路(lanesLeft=0 或 lanesRight=0):直接取实测最右簇(可能为负,如出口匝道)
  - 双向对称路(lanesLeft==lanesRight):取实测簇绝对值的最大者(两侧对称)
  - 双向不对称路:有正簇才覆盖,否则保留原公式值

用法:
  python calibrate_lanes.py <parser输出目录>          # 原地更新 map_lanes.json
  python calibrate_lanes.py <parser输出目录> --dry    # 只统计不写文件
"""

import collections
import json
import math
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def clusters(vals, tol=0.35, min_n=8, fallback_n=2):
    """返回稳定簇 [(中位数, 样本数)]。

    样本够多时用 min_n(8) 过滤噪声;样本本身少于 min_n 的冷门 look(如 5 车道
    ger28 只有 6 个端点样本)退回 fallback_n(2),否则这些 look 永远不会被实测校正,
    一直沿用 (n-0.5)*4.5 的公式(ger28 给 20.25m,实测最右可通行车道只有 +6.75m,
    车顺着路线压出路外卡住)。"""
    if not vals:
        return []
    vs = sorted(vals)
    out, cur = [], [vs[0]]
    for v in vs[1:]:
        if v - cur[-1] <= tol:
            cur.append(v)
        else:
            out.append(cur)
            cur = [v]
    out.append(cur)
    need = min_n if len(vs) >= min_n else fallback_n
    return [(statistics.median(c), len(c)) for c in out if len(c) >= need]


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 1
    src = args[0]
    dry = "--dry" in sys.argv
    with open(os.path.join(HERE, "map_lanes.json"), encoding="utf-8") as f:
        table = json.load(f)
    with open(os.path.join(HERE, "map_lanes_meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    with open(os.path.join(HERE, "map_nodes.json"), encoding="utf-8") as f:
        raw_nodes = json.load(f)
    tab = {int(k): (v[0], v[2]) for k, v in raw_nodes.items()}
    with open(os.path.join(HERE, "map_turns.json"), encoding="utf-8") as f:
        raw_turns = json.load(f)
    turns = {}
    for k, v in raw_turns.items():
        try:
            a, b = k.split("_")
            turns[(int(a), int(b))] = v
        except (ValueError, IndexError):
            continue
    with open(os.path.join(src, "europe-roads.json"), encoding="utf-8") as f:
        roads = json.load(f)
    with open(os.path.join(src, "europe-roadLooks.json"), encoding="utf-8") as f:
        looks = {x["token"]: x for x in json.load(f)}

    pairlook = {}
    for r in roads:
        try:
            ua = int(r["startNodeUid"], 16)
            ub = int(r["endNodeUid"], 16)
        except (KeyError, ValueError):
            continue
        pairlook[(ua, ub)] = r.get("roadLookToken")
    adj = collections.defaultdict(list)
    for (a, b) in pairlook:
        adj[a].append(b)
        adj[b].append(a)

    look_samples = collections.defaultdict(lambda: {"fwd": [], "rev": []})
    for (u, v), geo in turns.items():
        if len(geo) < 2:
            continue
        pv = tab.get(v)
        if pv is None:
            continue
        ex, ez = geo[-1][0], geo[-1][1]
        vx, vz = ex - geo[-2][0], ez - geo[-2][1]
        vl = math.hypot(vx, vz)
        if vl < 1e-6:
            continue
        vx, vz = vx / vl, vz / vl
        best = None
        for nb in adj.get(v, ()):
            q = tab.get(nb)
            if q is None:
                continue
            dx, dz = q[0] - pv[0], q[1] - pv[1]
            L = math.hypot(dx, dz)
            if L < 30.0:
                continue
            ux, uz = dx / L, dz / L
            dot = vx * ux + vz * uz
            if dot > 0.9 and (best is None or dot > best[0]):
                best = (dot, nb, ux, uz)
        if best is None:
            continue
        _dot, nb, ux, uz = best
        lat = (ex - pv[0]) * (-uz) + (ez - pv[1]) * ux
        lon = (ex - pv[0]) * ux + (ez - pv[1]) * uz
        if not (-30.0 < lon < 5.0):
            continue
        if (v, nb) in pairlook:
            look_samples[pairlook[(v, nb)]]["fwd"].append(lat)
        elif (nb, v) in pairlook:
            look_samples[pairlook[(nb, v)]]["rev"].append(lat)

    override = {}
    for tok, d in look_samples.items():
        lk = looks.get(tok)
        if not lk:
            continue
        nl = len(lk.get("lanesLeft") or [])
        nr = len(lk.get("lanesRight") or [])
        for side in ("fwd", "rev"):
            cl = clusters(d[side])
            if not cl:
                continue
            if nl == 0 or nr == 0:
                # 单行路:只有一侧有车道,取实测最右簇(带符号)
                val = round(max(cl, key=lambda c: c[0])[0], 3)
                # "exit one lane" 模板(如 ger17 hw2 exit one lane / ger18 hw3 exit one lane /
                # balt8 hw5 exit one lane):最右车道是出口/汇入车道,不是主行车道。实测
                # 主路(prefab turn)接在它左边一条车道(ger17: -2.25→ger13、+2.25→ger2 出口),
                # 若按最右车道走,高速右侧有汇入口时车会拐进汇入车道再拐回来。
                # 车道数 >=3(至少 2 条主行车道 + 1 条出口/汇入)时取右侧主行车道 = 最右 - 4.5m;
                # 单车道匝道(R1)和 R2 模板(出口道不明确)不改。
                side_n = nr if side == "fwd" else nl
                name = (lk.get("name") or "").lower()
                if "exit one lane" in name and side_n >= 3:
                    val = round(val - 4.5, 3)
            elif nl == nr:
                # 双向对称:两侧对称,取绝对值最大簇
                val = round(max(abs(c[0]) for c in cl), 3)
            else:
                # 双向不对称:只用正簇
                pos = [c for c in cl if c[0] > 0.2]
                if not pos:
                    continue
                val = round(max(c[0] for c in pos), 3)
            override.setdefault(tok, {})[side] = val

    # 对称路只测到一个方向时镜像到另一方向
    for tok, lk in looks.items():
        nl = len(lk.get("lanesLeft") or [])
        nr = len(lk.get("lanesRight") or [])
        if nl == nr and nl > 0:
            ov = override.get(tok, {})
            if "fwd" in ov and "rev" not in ov:
                ov["rev"] = ov["fwd"]
            elif "rev" in ov and "fwd" not in ov:
                ov["fwd"] = ov["rev"]

    changed_fwd = changed_rev = 0
    for key, vals in table.items():
        a, b = key.split("_")
        tok = pairlook.get((int(a), int(b)))
        ov = override.get(tok)
        if not ov:
            continue
        m = meta.get(key, [0, 0])
        if "fwd" in ov and m[0] > 0:
            if abs(vals[0] - ov["fwd"]) > 0.25:
                changed_fwd += 1
            vals[0] = ov["fwd"]
        if "rev" in ov and m[1] > 0:
            if abs(vals[1] - ov["rev"]) > 0.25:
                changed_rev += 1
            vals[1] = ov["rev"]

    print("road look 实测覆盖: %d 个 | 道路对修正 fwd=%d rev=%d"
          % (len(override), changed_fwd, changed_rev))
    for tok in ("ger1", "ger2", "ger13", "ger16", "ger18", "ger31", "ger32",
                "ger34", "look8", "ger7", "un22_2m", "look1", "look3"):
        if tok in override:
            print("  %-8s -> %s" % (tok, override[tok]))
    if not dry:
        with open(os.path.join(HERE, "map_lanes.json"), "w", encoding="utf-8") as f:
            json.dump(table, f, separators=(",", ":"))
        print("已写回 map_lanes.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
