"""从 maps parser 的 europe-pois.json 提取加油站坐标 -> map_gas.json。

europe-pois.json 里 icon == "gas_ico" 的条目就是加油站/服务区加油站(约 1600 个)。
parser 的 POI 坐标与 europe-nodes.json 同轴: x = 游戏 X(东), y = 游戏 Z(南),
直接存成 [[x, z], ...],与 map_nodes.json 的 (x, z) 一致。

用法:
  python make_gas_stations.py <parser输出目录>   # 默认 D:\\ETS2_Pro\\_downloads\\maps-out
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SRC = r"D:\ETS2_Pro\_downloads\maps-out"


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    src = args[0] if args else DEFAULT_SRC
    pois_path = os.path.join(src, "europe-pois.json")
    with open(pois_path, encoding="utf-8") as f:
        pois = json.load(f)
    out = []
    seen = set()
    for p in pois:
        if p.get("icon") != "gas_ico":
            continue
        try:
            x = float(p["x"])
            z = float(p["y"])
        except (KeyError, TypeError, ValueError):
            continue
        key = (round(x), round(z))
        if key in seen:
            continue
        seen.add(key)
        out.append([round(x, 2), round(z, 2)])
    dst = os.path.join(HERE, "map_gas.json")
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(out, f, separators=(",", ":"))
    print("加油站: %d 个 -> %s" % (len(out), dst))
    return 0


if __name__ == "__main__":
    sys.exit(main())
