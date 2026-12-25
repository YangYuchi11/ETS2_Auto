"""生成 map_lanes.json 与 map_lanes_meta.json。

map_lanes.json:每条道路(按起止节点 uid)对应"右侧车道中心"相对节点中线的偏移。
为什么需要:地图节点在道路中线上。单幅路(1+1 车道)右车道中心 ≈ 中线右 2.25m;
分隔路(如 City 2 lanes 1m offset)中线在中央隔离带上,右侧车行道慢车道中心可能
在右 7m+,统一偏移 2m 会直接压上绿化隔离带。每条路的车道数/隔离带宽度在
europe-roadLooks.json 里(parser 输出),按节点对查出即可。

公式(对照 maps parser 的 packages/libs/map/linestring.ts:214):
  车道宽按 4.5m 估算;道路中线 = 道路中心,方向为 startNode -> endNode。
  沿 start->end 行驶:right_off = offset/2 + (lanesRight - 0.5) * 4.5
  沿 end->start 行驶:right_off = offset/2 + (lanesLeft  - 0.5) * 4.5

map_lanes_meta.json:同键 -> [nr, nl](沿 start->end / end->start 的车道数),
超车判断"本方向是否有 ≥2 条车道"用(没有它时程序退化为从偏移反推,可能偏保守)。

用法:
  python make_map_lanes.py <parser输出目录(含 europe-roads.json / europe-roadLooks.json)>
  python make_map_lanes.py out --out=map_lanes.json
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LANE_WIDTH = 4.5          # 与 maps parser linestring.ts 的 4.5 保持一致


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 1
    src = args[0]
    out = os.path.join(HERE, "map_lanes.json")
    out_meta = None
    for a in sys.argv[1:]:
        if a.startswith("--out="):
            out = a[len("--out="):]
        elif a.startswith("--meta="):
            out_meta = a[len("--meta="):]
    if out_meta is None:
        out_meta = os.path.join(os.path.dirname(os.path.abspath(out)), "map_lanes_meta.json")
    roads_p = os.path.join(src, "europe-roads.json")
    looks_p = os.path.join(src, "europe-roadLooks.json")
    with open(looks_p, encoding="utf-8") as f:
        looks = {r["token"]: r for r in json.load(f)}
    with open(roads_p, encoding="utf-8") as f:
        roads = json.load(f)
    # 可选的完整 road_look 数据(含 laneOffsetsRight/Left 宽度与 roadOffset):
    # parser 的 europe-roadLooks.json 没导出这些字段,而带电车/隔离带的道路
    # (如 ger34 "ger r2 tram": laneOffsetsRight=[[-3.75,0],[-4.5,0],[-4.5,0]])
    # 各车道宽度并不都是 4.5m,统一按 4.5 算会把最右车道多偏出 2~3m 压上人行道。
    full_looks = {}
    full_p = None
    for a in sys.argv[1:]:
        if a.startswith("--looks-full="):
            full_p = a[len("--looks-full="):]
    if full_p is None:
        cand = os.path.join(HERE, "road_looks_full.json")
        if os.path.isfile(cand):
            full_p = cand
    if full_p and os.path.isfile(full_p):
        with open(full_p, encoding="utf-8") as f:
            full_looks = json.load(f)

    def lane_widths(offsets, count):
        """从 laneOffsets 取每条车道的宽度(第一项绝对值;缺失回退 4.5m)。"""
        ws = []
        for i in range(count):
            if offsets and i < len(offsets):
                t = offsets[i]
                w = abs(float(t[0])) if t and float(t[0]) != 0.0 else 0.0
                if w <= 0.0 and len(t) > 1:
                    w = abs(float(t[1]))
                ws.append(w if w > 0.0 else LANE_WIDTH)
            else:
                ws.append(LANE_WIDTH)
        return ws

    def side_offset(count, offsets, fallback_off):
        """本侧最右车道中心相对节点中线的偏移。
        SCS 的 road_offset 是车行道中心到道路中线的距离(不是中线宽度的一半):
        实测 look8(offset=1,L2R2) 车道中心在 ±3.25/±7.75,即 offset + (n-0.5)*4.5。
        有 laneOffsets(如 ger34 电车路)时按各车道真实宽度累加;
        其 road_offset 已包含在 laneOffsets 的起点里,不能再重复加。"""
        if count <= 0:
            return None
        if offsets and len(offsets) >= count:
            ws = lane_widths(offsets, count)
            # 从中心线向外依次排车道:最右车道中心 = 前面所有车道宽度 + 自身宽度/2
            return round(sum(ws[:-1]) + ws[-1] / 2.0, 3)
        return round(fallback_off + (count - 0.5) * LANE_WIDTH, 3)

    table = {}
    meta = {}
    skipped = 0
    for r in roads:
        lk = looks.get(r.get("roadLookToken"))
        a, b = r.get("startNodeUid"), r.get("endNodeUid")
        if lk is None or not a or not b or a == "0" or b == "0":
            skipped += 1
            continue
        try:
            ua, ub = int(a, 16), int(b, 16)
        except ValueError:
            skipped += 1
            continue
        off = float(lk.get("offset") or 0.0)
        nl = len(lk.get("lanesLeft") or [])
        nr = len(lk.get("lanesRight") or [])
        fl = full_looks.get(r.get("roadLookToken")) or {}
        olr = fl.get("laneOffsetsRight") or []
        oll = fl.get("laneOffsetsLeft") or []
        # 左右车道数一致且 laneOffsets 成对给出时(如 ger34 电车+2 车道),
        # 用真实车道宽度累加;否则沿用旧公式
        fwd = side_offset(nr, olr, off)
        rev = side_offset(nl, oll, off)
        if fwd is None:
            fwd = 0.0
        if rev is None:
            rev = 0.0
        key = "%d_%d" % (ua, ub)
        table[key] = [fwd, rev]
        meta[key] = [nr, nl]

    with open(out, "w", encoding="utf-8") as f:
        json.dump(table, f, separators=(",", ":"))
    with open(out_meta, "w", encoding="utf-8") as f:
        json.dump(meta, f, separators=(",", ":"))
    multi = sum(1 for v in meta.values() if v[0] >= 2)
    print("写出:%s" % out)
    print("写出:%s" % out_meta)
    print("道路对:%d(跳过 %d,其中正向≥2车道 %d)" % (len(table), skipped, multi))
    return 0


if __name__ == "__main__":
    sys.exit(main())
