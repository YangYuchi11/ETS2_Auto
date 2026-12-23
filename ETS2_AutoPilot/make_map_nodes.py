"""生成 map_nodes.json(uid -> 游戏世界坐标)。

★ 关键:truckermudgeon/maps 的 parser 导出节点时做了**轴交换**,直接用会全错。
  源码 packages/clis/parser/game-files/sector-parser.ts 的 toNode():
      x: rawNode.pos[0] / 256
      y: rawNode.pos[2] / 256      ← parser 的 y 是游戏的 Z(水平)
      z: rawNode.pos[1] / 256      ← parser 的 z 是游戏的 Y(高度)
  而 TruckTel 的 truck.world.placement 是游戏系:X 东 / Y 上 / Z 南。
  所以本脚本把它换回来:world = [n.x, n.z, n.y]。

用法:
  # 1) 先用 parser 导出(需要 Node/npm/node-gyp,一次性)
  #    npx parser -i "D:\\steam\\steamapps\\common\\Euro Truck Simulator 2" -o out
  # 2) 转换
  python make_map_nodes.py out\\europe-nodes.json
  python make_map_nodes.py out                 # 给目录也行,自动找 europe-nodes.json
  python make_map_nodes.py out\\usa-nodes.json  # ATS 同理

  # 另一条路:fork ETS2LA/plugin 直接导出 node->coords(int32 定点)
  python make_map_nodes.py my_route_dump.json --raw-fixed
  #   --raw-fixed = 除以 256 且【不做轴交换】。定点系数 256 来自上面的 parser 源码,
  #   内存里的 int3 是否同编码需实测:车停某节点上,对比 telemetry 车位置。
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FIXED_SCALE = 256.0


def find_nodes_file(path):
    if os.path.isfile(path):
        return path
    if os.path.isdir(path):
        for name in ("europe-nodes.json", "usa-nodes.json", "nodes.json"):
            p = os.path.join(path, name)
            if os.path.isfile(p):
                return p
    raise SystemExit("找不到节点文件:%s(需要 europe-nodes.json)" % path)


def as_uid(v, hex_mode=False):
    """parser 输出的 BigInt 走 BigInt.prototype.toJSON = toString(16),uid 是十六进制字符串
    (libs/io/write.ts)。--raw-fixed 等其他来源才可能是十进制或 base36。"""
    if isinstance(v, int):
        return v
    s = str(v).strip()
    if hex_mode:
        try:
            return int(s, 16)
        except ValueError:
            pass
    try:
        return int(s)
    except ValueError:
        return int(s, 36)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    raw_fixed = "--raw-fixed" in sys.argv
    out = os.path.join(HERE, "map_nodes.json")
    for a in sys.argv[1:]:
        if a.startswith("--out="):
            out = a[len("--out="):]
    if not args:
        print(__doc__)
        return 1
    src = find_nodes_file(args[0])

    with open(src, encoding="utf-8") as f:
        data = json.load(f)
    rows = data if isinstance(data, list) else list(data.values())

    table, skipped = {}, 0
    for r in rows:
        if not isinstance(r, dict) or "uid" not in r:
            skipped += 1
            continue
        try:
            uid = as_uid(r["uid"], hex_mode=not raw_fixed)
            x, y, z = float(r["x"]), float(r["y"]), float(r["z"])
        except (KeyError, TypeError, ValueError):
            skipped += 1
            continue
        if raw_fixed:
            # 内存 int32 定点:游戏轴序,除以 256,不交换
            table[str(uid)] = [x / FIXED_SCALE, y / FIXED_SCALE, z / FIXED_SCALE]
        else:
            # parser 输出:换回游戏轴序 (x, y_up, z_south) = (x, z, y)
            table[str(uid)] = [x, z, y]

    with open(out, "w", encoding="utf-8") as f:
        json.dump(table, f, separators=(",", ":"))

    print("源文件:%s" % src)
    print("模式  :%s" % ("raw-fixed(/256,不交换轴)" if raw_fixed else "parser 输出(已换回游戏轴序)"))
    print("写出  :%s" % out)
    print("节点  :%d 个(跳过 %d)" % (len(table), skipped))
    if table:
        k = next(iter(table))
        print("样例  :uid=%s -> %s" % (k, table[k]))
    print("\n下一步:python check_env.py 检查环境,再 python autopilot.py --dry 观察决策。")
    return 0


if __name__ == "__main__":
    sys.exit(main())