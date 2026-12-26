"""低油量自动找最近加油站:在道路图(map_lanes + map_turns)上做有向 Dijkstra。

地图数据来自 maps parser:
  - map_nodes.json        uid -> (x, y, z) 游戏坐标
  - map_lanes.json        "a_b" -> [fwd_off, rev_off];map_lanes_meta.json -> [nr, nl]
  - map_turns.json        "a_b" -> [(x, z), ...] 路口导向线
  - map_roads.json        "a_b" -> [(x, z), ...] 弯曲道路中心线(只用来算边长)
  - map_gas.json          [[x, z], ...] 加油站 POI(由 make_gas_stations.py 生成)

纯函数 + 只读数据,不碰 I/O,可离线自检。
"""

import collections
import heapq
import math

from ets2io import heading_forward_xz


def should_refuel(fuel_l, cap_l, range_km, cfg):
    """是否进入低油量找加油站模式。cfg 是 config["refuel"]。"""
    if not cfg.get("enabled", True):
        return False
    if fuel_l is None:
        return False
    try:
        fuel_l = float(fuel_l)
    except (TypeError, ValueError):
        return False
    if fuel_l <= 0.0:
        return False                      # 已经熄火,规划也没用,交给提示
    if range_km is not None and range_km >= 0.0:
        if float(range_km) <= float(cfg.get("range_km", 120.0)):
            return True
    if cap_l:
        frac = fuel_l / float(cap_l)
        if frac <= float(cfg.get("fuel_fraction", 0.2)):
            return True
    return False


def refueled(fuel_l, cap_l, range_km, cfg):
    """油量已恢复到阈值以上 -> 退出找加油站模式。

    必须与 should_refuel 对偶:should 是"续航 <= range_km 或 油量比例 <= fuel_fraction"
    任一满足就触发;退出必须**两项都恢复**(带迟滞),否则像油量 119/600、续航 270km
    这种"比例低但续航远"的状态会在触发/退出之间每拍反复横跳(实测日志刷屏、
    路线在导航和加油站之间来回切换)。"""
    if fuel_l is None:
        return False
    try:
        fuel_l = float(fuel_l)
    except (TypeError, ValueError):
        return False
    frac_ok = True
    if cap_l:
        frac_ok = fuel_l / float(cap_l) > float(cfg.get("fuel_fraction", 0.2)) + 0.08
    range_ok = True
    if range_km is not None and float(range_km) >= 0.0:
        range_ok = float(range_km) > float(cfg.get("range_km", 120.0)) * 1.25
    return frac_ok and range_ok


class GasRouter:
    def __init__(self, nodes, lanes, meta, turns, curves, gas_list):
        """nodes: uid -> (x, z) 或 (x, y, z);lanes/meta/turns/curves 同 map_*.json 加载结果。"""
        self.nodes = {}
        for uid, p in nodes.items():
            self.nodes[uid] = (p[0], p[2]) if len(p) >= 3 else (p[0], p[1])
        self.adj = collections.defaultdict(list)
        for key, _offs in lanes.items():
            if isinstance(key, tuple):
                a, b = key
            else:
                try:
                    a, b = key.split("_")
                    a, b = int(a), int(b)
                except (ValueError, IndexError):
                    continue
            m = meta.get("%d_%d" % (a, b), [1, 1]) if meta else [1, 1]
            pa, pb = self.nodes.get(a), self.nodes.get(b)
            if pa is None or pb is None:
                continue
            w = self._edge_len(a, b, curves)
            if m[0] > 0:
                self.adj[a].append((b, w))
            if m[1] > 0:
                self.adj[b].append((a, w))
        for key in turns or ():
            if isinstance(key, tuple):
                a, b = key
            else:
                try:
                    a, b = key.split("_")
                    a, b = int(a), int(b)
                except (ValueError, IndexError):
                    continue
            if a in self.nodes and b in self.nodes:
                self.adj[a].append((b, self._edge_len(a, b, turns)))
        self._grid = collections.defaultdict(list)
        for uid in self.adj:
            x, z = self.nodes[uid]
            self._grid[(int(x // 100), int(z // 100))].append(uid)
        self._gas_at = {}
        for g in gas_list or ():
            gx, gz = float(g[0]), float(g[1])
            for uid, d in self._near_graph_nodes(gx, gz, 80.0):
                prev = self._gas_at.get(uid)
                if prev is None or d < prev[2]:
                    self._gas_at[uid] = (gx, gz, d)
                break                     # 只取最近的一个图节点
        self._edge_cache = {}

    def _edge_len(self, a, b, geo_map):
        if geo_map:
            for k in ((a, b), (b, a)):
                pts = geo_map.get(k)
                if pts and len(pts) >= 2:
                    L = 0.0
                    for i in range(1, len(pts)):
                        L += math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
                    if L > 1e-6:
                        return L
        pa, pb = self.nodes[a], self.nodes[b]
        return math.hypot(pb[0] - pa[0], pb[1] - pa[1])

    def _near_graph_nodes(self, x, z, max_d):
        out = []
        gx, gz = int(x // 100), int(z // 100)
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                for uid in self._grid.get((gx + dx, gz + dz), ()):
                    nx, nz = self.nodes[uid]
                    d = math.hypot(nx - x, nz - z)
                    if d <= max_d:
                        out.append((uid, d))
        out.sort(key=lambda t: t[1])
        return out

    def route_to_gas(self, x, z, heading, max_cost_m=20000.0, start_radius_m=80.0):
        """-> dict(path=[uid,...], cost_m, gas=(gx, gz), gas_poi_dist_m) 或 None。

        从车附近可达的道路图节点出发,沿道路方向做 Dijkstra,找到最近的加油站图节点。
        起点要求有至少一条出边的方向与车头夹角 <~100°(dot >= -0.2),避免选到对向车道。"""
        if not self.adj or not self._gas_at:
            return None
        fx, fz = heading_forward_xz(heading)
        fn = math.hypot(fx, fz) or 1.0
        fx, fz = fx / fn, fz / fn
        dist = {}
        prev = {}
        pq = []
        # 优先:车就在某条同向道路边上 -> 从该边的终点节点开始算(路线从车前方开始)
        for uid, _d in self._near_graph_nodes(x, z, start_radius_m):
            ux, uz = self.nodes[uid]
            for v, w in self.adj.get(uid, ()):
                vx, vz = self.nodes[v]
                L = math.hypot(vx - ux, vz - uz)
                if L < 1e-6:
                    continue
                dx, dz = vx - ux, vz - uz
                if (fx * dx + fz * dz) / L < 0.5:
                    continue
                t = ((x - ux) * dx + (z - uz) * dz) / (L * L)
                if t < -0.15 or t > 1.15:
                    continue
                lat = abs((x - ux) * (-dz) + (z - uz) * dx) / L
                if lat > start_radius_m:
                    continue
                t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
                rem = (1.0 - t) * L + lat * 3.0
                if rem < dist.get(v, 1e18):
                    dist[v] = rem
                    prev[v] = uid          # 路径从种子边的起点 uid 开始,车能投影到这条边上
                    heapq.heappush(pq, (rem, v))
        if not pq:
            # 兜底:车在路口/停车场里,没有正好压着的同向边 -> 用附近节点做起点
            starts = []
            for uid, d in self._near_graph_nodes(x, z, start_radius_m):
                if uid in self._gas_at:
                    starts.append((d, uid))
                    continue
                ux, uz = self.nodes[uid]
                for v, _w in self.adj.get(uid, ()):
                    vx, vz = self.nodes[v]
                    L = math.hypot(vx - ux, vz - uz)
                    if L > 1e-6 and (fx * (vx - ux) + fz * (vz - uz)) / L >= -0.2:
                        starts.append((d, uid))
                        break
            for d, uid in starts:
                if d < dist.get(uid, 1e18):
                    dist[uid] = d
                    prev[uid] = None
                    heapq.heappush(pq, (d, uid))
        if not pq:
            return None
        goal = None
        while pq:
            d, u = heapq.heappop(pq)
            if d > dist.get(u, 1e18):
                continue
            if d > max_cost_m:
                break
            if u in self._gas_at:
                goal = u
                break
            for v, w in self.adj.get(u, ()):
                nd = d + w
                if nd < dist.get(v, 1e18):
                    dist[v] = nd
                    prev[v] = u
                    heapq.heappush(pq, (nd, v))
        if goal is None:
            return None
        path = []
        u = goal
        seen = set()
        while u is not None and u not in seen:
            seen.add(u)
            path.append(u)
            u = prev.get(u)
        path.reverse()
        gx, gz, gd = self._gas_at[goal]
        return {"path": path, "cost_m": dist[goal], "gas": (gx, gz), "gas_poi_dist_m": gd}


def find_gas_on_route(route_pts, gas_list, start_idx, max_lat_m=60.0,
                      max_cost_m=20000.0):
    """在当前任务路线**还没走的部分**(route_pts[start_idx:])上找最近的加油站。

    只认离路线横向 <= max_lat_m 的(服务区/路边加油站),而且必须真的在路线
    前方(沿路线弧长 > 0);到终点都没有就返回 None —— 不绕路、不冒险掉头。
    route_pts: [(x, z, ...), ...] 稠密路线;gas_list: [[x, z], ...]。
    -> dict(gas=(gx, gz), ahead_m, lat_m, idx) 或 None。
    """
    n = len(route_pts)
    s = max(0, min(int(start_idx), n - 1))
    if n - s < 2 or not gas_list:
        return None
    cum = [0.0] * (n - s)
    for k in range(1, n - s):
        cum[k] = cum[k - 1] + math.hypot(route_pts[s + k][0] - route_pts[s + k - 1][0],
                                          route_pts[s + k][1] - route_pts[s + k - 1][1])
    # 路线点按 150m 网格建索引,避免 1600 个加油站 × 1000 个路线点全量扫描
    cell = 150.0
    grid = collections.defaultdict(list)
    for k in range(s, n):
        px, pz = route_pts[k][0], route_pts[k][1]
        grid[(int(px // cell), int(pz // cell))].append(k)
    best = None
    for gx, gz in gas_list:
        gx, gz = float(gx), float(gz)
        cx, cz = int(gx // cell), int(gz // cell)
        cand = []
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                cand.extend(grid.get((cx + dx, cz + dz), ()))
        if not cand:
            continue
        # 用候选点相邻线段精算横向距离与弧长位置
        for k in cand:
            for j in (k - 1, k):
                if j < s or j >= n - 1:
                    continue
                ax, az = route_pts[j][0], route_pts[j][1]
                bx, bz = route_pts[j + 1][0], route_pts[j + 1][1]
                dx, dz = bx - ax, bz - az
                L2 = dx * dx + dz * dz
                if L2 < 1e-12:
                    continue
                t = ((gx - ax) * dx + (gz - az) * dz) / L2
                # 只接受垂足落在线段内(或非常接近端点)的情况:否则会把离得远的
                # 线段端点当成"横向距离",误选前方更近但根本不顺路的加油站
                if t < -0.02 or t > 1.02:
                    continue
                t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
                qx, qz = ax + t * dx, az + t * dz
                lat = math.hypot(gx - qx, gz - qz)
                ahead = cum[j - s] + t * math.sqrt(L2)
                if lat <= max_lat_m and ahead > 0.0 and ahead <= max_cost_m:
                    if best is None or ahead < best["ahead_m"]:
                        best = {"gas": (gx, gz), "ahead_m": ahead, "lat_m": lat,
                                "idx": j, "qx": qx, "qz": qz}
    return best


def build_refuel_route(result, nodes):
    """把 route_to_gas 的结果转成 route_points 能吃的 [(uid, dist_to_end, t)] 列表。"""
    path = result["path"]
    pts = []
    for uid in path:
        p = nodes.get(uid)
        if p is None:
            continue
        if len(p) >= 3:
            pts.append((uid, p[0], p[2]))
        else:
            pts.append((uid, p[0], p[1]))
    if len(pts) < 2:
        return []
    cum = [0.0]
    for i in range(1, len(pts)):
        cum.append(cum[-1] + math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]))
    total = cum[-1]
    return [(uid, total - cum[i], 0.0) for i, (uid, _x, _z) in enumerate(pts)]


def trim_route_to_ego(pts, x, z, max_off_m=200.0, look=300):
    """把稠密路线裁到车的投影点开始:车在路径起点后方/侧方时,不裁会误报偏离路线。"""
    n = min(len(pts), look)
    if n < 2:
        return pts
    best = None
    for j in range(n - 1):
        ax, az = pts[j][0], pts[j][1]
        bx, bz = pts[j + 1][0], pts[j + 1][1]
        dx, dz = bx - ax, bz - az
        L2 = dx * dx + dz * dz
        if L2 < 1e-12:
            t = 0.0
        else:
            t = ((x - ax) * dx + (z - az) * dz) / L2
            t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
        px, pz = ax + t * dx, az + t * dz
        off = math.hypot(x - px, z - pz)
        if best is None or off < best[0]:
            best = (off, j, px, pz)
    if best is None or best[0] > max_off_m:
        return pts
    off, j, px, pz = best
    d0 = pts[j][2] if len(pts[j]) > 2 else 0.0
    if j == 0 and off > 1.0:
        # 车在路线起点侧方/后方:把车当前位置作为虚拟首点接到路线头
        return [(x, z, d0 + off)] + list(pts)
    if j == 0:
        return pts
    # 保留 j+1 起的剩余点;把投影点作为新首点(dist 用 j 处近似)
    return [(px, pz, d0)] + list(pts[j + 1:])
