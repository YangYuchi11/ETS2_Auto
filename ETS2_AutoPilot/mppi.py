"""MPPI(Model Predictive Path Integral)控制器 —— 纯 Python 标准库,无 numpy。

为什么用它替代纯跟踪:
  纯跟踪只解几何,不管动力学、不管转向速率、不管纵向,遇到曲率突变会瞬间打方向。
  MPPI 每拍采样 K 条控制序列,用车辆模型 rollout 出轨迹,按代价加权平均,
  天然处理**转向速率限制、加减速限制、停车线、前车间距**这些约束。

两种模型(`mppi.model`):
  "kinematic" —— 运动学自行车。**只需要轴距**,参数可测量,默认用这个。
  "dynamic"   —— 动力学自行车(含侧偏角/横摆角速度)。需要质量、横摆惯量、
                 前后轮侧偏刚度。**这些参数 ETS2 没公开,必须实车标定**,
                 没标定就用它,可能比运动学还差。默认值只是量级合理的占位。

参考路径在**本车体系**下给出(lon 前 / lat 右),每拍重建一次,
rollout 也在同一固定坐标系里做,省掉大量坐标变换。

代价项权重全部在 config.json 的 mppi 段,可在线调。
"""

import math
import random
import time

from ets2io import to_ego

INF = float("inf")


def _wrap(a):
    while a > math.pi:
        a -= 2.0 * math.pi
    while a < -math.pi:
        a += 2.0 * math.pi
    return a


def _clamp(v, lo, hi):
    return lo if v < lo else (hi if v > hi else v)


class RefPath:
    """本车体系下的参考折线,支持"从上次段号继续往前"的单调投影查找。

    单调查找既快(O(1) 摊还),又避免环岛/立交处吸附到错误分支。
    """

    def __init__(self, pts_ego, max_seg=90):
        self.ax, self.ay, self.dx, self.dy, self.L, self.ang = [], [], [], [], [], []
        n = min(len(pts_ego), max_seg + 1)
        for k in range(n):
            lon, lat = pts_ego[k][0], pts_ego[k][1]
            self.ax.append(lon)
            self.ay.append(lat)
        for k in range(len(self.ax) - 1):
            dx = self.ax[k + 1] - self.ax[k]
            dy = self.ay[k + 1] - self.ay[k]
            L = math.hypot(dx, dy)
            if L < 1e-6:
                dx, dy, L = 1.0, 0.0, 1e-6
            self.dx.append(dx / L)
            self.dy.append(dy / L)
            self.L.append(L)
            self.ang.append(math.atan2(dy, dx))
        self.n = len(self.L)
        self.cum = [0.0]
        for L in self.L:
            self.cum.append(self.cum[-1] + L)

    def project(self, hint, lon, lat, look=6):
        """-> (段号, 有符号横向偏差, 该段切线角, 沿路里程)。

        横向偏差符号:路径切线左侧为正(与 lat 右为正的约定相反,只用于代价平方,
        符号本身不影响结果;heading 误差才决定转向方向)。
        """
        if self.n == 0:
            return 0, lat, 0.0, lon
        hi = min(self.n, hint + look)
        best, bd, bt = hint, INF, 0.0
        k = max(0, hint - 1)
        while k < hi:
            rx = lon - self.ax[k]
            ry = lat - self.ay[k]
            t = _clamp(rx * self.dx[k] + ry * self.dy[k], 0.0, self.L[k])
            ex = rx - t * self.dx[k]
            ey = ry - t * self.dy[k]
            d = ex * ex + ey * ey
            if d < bd:
                bd, best, bt = d, k, t
            k += 1
        s = self.cum[best] + bt
        ex = lon - (self.ax[best] + bt * self.dx[best])
        ey = lat - (self.ay[best] + bt * self.dy[best])
        sign = 1.0 if (self.dx[best] * ey - self.dy[best] * ex) >= 0 else -1.0
        return best, sign * math.sqrt(bd), self.ang[best], s


class MPPI:
    """有状态(热启动控制序列)。启用/停用时应调用 reset()。"""

    def __init__(self, cfg, seed=None):
        self.cfg = cfg
        self.rng = random.Random(seed)
        m = cfg["mppi"]
        self.K = int(m["samples"])
        self.T = int(m["horizon"])
        self.U = [[0.0, 0.0] for _ in range(self.T)]
        self.last_cost = INF
        self.last_ms = 0.0
        self.reset()

    def reset(self):
        for t in range(self.T):
            self.U[t][0] = 0.0
            self.U[t][1] = 0.0
        self._delta = 0.0
        self._u0 = 0.0
        self._u1 = 0.0
        self.last_cost = INF

    def reload(self, cfg):
        m = cfg["mppi"]
        K, T = int(m["samples"]), int(m["horizon"])
        if T != self.T:
            self.U = [[0.0, 0.0] for _ in range(T)]
            self.T = T
        self.K = K
        self.cfg = cfg

    # ---------------- 车辆模型 ----------------
    def _rollout(self, s0, du, ref, v_ref, stop_lon, lead_lon, m, S, R, FC):
        """s0 = (lon, lat, psi, v, delta)。返回总代价。"""
        lon, lat, psi, v, delta = s0
        vy, r = 0.0, 0.0
        dt = m["dt_s"]
        wb = self.cfg["steering"]["wheelbase_m"]
        maxd = self.cfg["steering"]["max_steer_rad"]
        rate = m["steer_rate"] * dt
        amax, bmax = m["accel_max_mps2"], m["brake_max_mps2"]
        dyn = m["model"] == "dynamic"
        mass, iz = m["mass_kg"], m["iz_kgm2"]
        lf, lr = m["lf_m"], m["lr_m"]
        cf, cr = m["cf_n_per_rad"], m["cr_n_per_rad"]
        off_lim = R["off_route_m"]
        min_gap = FC["min_gap_m"]
        ego_front = FC["ego_front_m"]
        cost = 0.0
        idx = 0
        prev_s = 0.0
        u0p, u1p = self.U[0][0], self.U[0][1]

        for t in range(self.T):
            u0 = _clamp(self.U[t][0] + du[t][0], -1.0, 1.0)
            u1 = _clamp(self.U[t][1] + du[t][1], -1.0, 1.0)

            # 控制代价(含变化率,抑制抖动)
            cost += (m["w_steer"] * u0 * u0
                     + m["w_steer_rate"] * (u0 - u0p) * (u0 - u0p)
                     + m["w_accel"] * u1 * u1)
            u0p, u1p = u0, u1

            # 转向:一阶趋近 + 速率限制(这就是纯跟踪缺的那一环)
            want = u0 * maxd
            delta += _clamp(want - delta, -rate, rate)
            a = u1 * amax if u1 >= 0.0 else u1 * bmax
            v = max(0.0, v + a * dt)

            if dyn and v > 1.0:
                sf = math.atan2(vy + lf * r, v) - delta
                sr = math.atan2(vy - lr * r, v)
                fyf = -cf * sf
                fyr = -cr * sr
                vy += ((fyf + fyr) / mass - v * r) * dt
                r += (lf * fyf - lr * fyr) / iz * dt
                vy = _clamp(vy, -8.0, 8.0)
                r = _clamp(r, -1.5, 1.5)
                lon += (v * math.cos(psi) - vy * math.sin(psi)) * dt
                lat += (v * math.sin(psi) + vy * math.cos(psi)) * dt
                psi += r * dt
            else:
                lon += v * math.cos(psi) * dt
                lat += v * math.sin(psi) * dt
                psi += v * math.tan(_clamp(delta, -1.4, 1.4)) / wb * dt

            idx, e_lat, tang, s_along = ref.project(idx, lon, lat)
            e_head = _wrap(psi - tang)
            dv = v - v_ref
            cost += (m["w_lat"] * e_lat * e_lat
                     + m["w_head"] * e_head * e_head
                     + m["w_speed"] * dv * dv)
            cost -= m["w_progress"] * max(0.0, s_along - prev_s)
            prev_s = s_along

            over = abs(e_lat) - off_lim
            if over > 0.0:
                cost += m["w_offroute"] * over * over
            if stop_lon is not None:
                past = lon - stop_lon
                if past > 0.0:
                    cost += m["w_stop"] * (past * past + 4.0 * v)
            if lead_lon is not None:
                short = min_gap - (lead_lon - lon - ego_front)
                if short > 0.0:
                    cost += m["w_gap"] * short * short

        # 终端代价加重,避免"前几拍好、末尾发散"
        cost += 3.0 * (m["w_lat"] * e_lat * e_lat + m["w_speed"] * (v - v_ref) ** 2)
        return cost

    # ---------------- 主入口 ----------------
    def step(self, x, z, heading, speed, pts, i, v_ref, stop_lon, lead_lon):
        """-> (归一化转向, 油门 0-1, 刹车 0-1)。所有输入均为原始物理量。"""
        t0 = time.perf_counter()
        m = self.cfg["mppi"]
        S, R, FC = self.cfg["speed"], self.cfg["route"], self.cfg["follow"]
        st = self.cfg["steering"]

        # 参考路径转到本车体系(只做一次)
        ego = []
        for px, pz, _d in pts[i:i + 91]:
            lon, lat = to_ego(x, z, heading, px, pz)
            ego.append((lon, lat))
        if len(ego) < 2:
            return 0.0, 0.0, S["hold_brake"]
        ref = RefPath(ego)

        s0 = (0.0, 0.0, 0.0, max(0.0, speed), self._delta)
        K, T = self.K, self.T
        ns, na = m["noise_steer"], m["noise_accel"]
        gauss = self.rng.gauss
        rho = _clamp(m.get("noise_rho", 0.8), 0.0, 0.95)
        keep = math.sqrt(max(1e-6, 1.0 - rho * rho))
        costs = [0.0] * K
        noises = [None] * K
        for k in range(K):
            # 时间相关噪声(AR(1)):独立白噪声几乎探不出"先反打一秒再回正"
            # 这类多步动作,会让 MPPI 卡在局部最优(实测表现为弯道稳态外偏)。
            du = []
            p0 = p1 = 0.0
            for _t in range(T):
                p0 = rho * p0 + keep * gauss(0.0, ns)
                p1 = rho * p1 + keep * gauss(0.0, na)
                du.append([p0, p1])
            noises[k] = du
            costs[k] = self._rollout(s0, du, ref, v_ref, stop_lon, lead_lon, m, S, R, FC)

        cmin = min(costs)
        # **按排名**给权重,而不是按代价数值。
        # 数值 softmax 有两个失效模式,实测都踩到过:
        #   代价差 << 温度 → 权重近似均匀 → nominal 随机游走到饱和;
        #   代价差 >> 温度 → 只取单一样本 → 剧烈抖动。
        # 用相对温度归一也不够:所有 rollout 都很糟时 spread 同样巨大,又退回均匀。
        # 排名权重与代价量级完全无关,选择压力恒定,饱和后也能恢复。
        # lambda 的含义:精英比例 ≈ lambda*10%(lambda=1 → 前 10% 样本主导)。
        order = sorted(range(K), key=lambda i: costs[i])
        tau = max(1.0, _clamp(m["lambda"], 0.05, 50.0) * 0.1 * K)
        ws = [0.0] * K
        for rank, i in enumerate(order):
            ws[i] = math.exp(-rank / tau)
        tot = sum(ws) or 1.0
        inv = 1.0 / tot
        for t in range(T):
            a0 = a1 = 0.0
            for k in range(K):
                w = ws[k] * inv
                d = noises[k][t]
                a0 += w * d[0]
                a1 += w * d[1]
            self.U[t][0] = _clamp(self.U[t][0] + a0, -1.0, 1.0)
            self.U[t][1] = _clamp(self.U[t][1] + a1, -1.0, 1.0)

        u0, u1 = self.U[0]
        # 输出低通:采样噪声会让 u0 逐拍抖,平滑后再送执行器
        a = _clamp(m.get("out_smooth", 0.5), 0.0, 0.95)
        self._u0 = a * self._u0 + (1.0 - a) * u0
        self._u1 = a * self._u1 + (1.0 - a) * u1
        u0, u1 = self._u0, self._u1
        # 热启动:序列左移一格,末尾补零
        self.U.pop(0)
        self.U.append([0.0, 0.0])
        self._delta += _clamp(u0 * st["max_steer_rad"] - self._delta,
                              -m["steer_rate"] * m["dt_s"], m["steer_rate"] * m["dt_s"])

        steer = _clamp(st["sign"] * st["scale"] * u0, -1.0, 1.0)
        throttle = _clamp(u1, 0.0, 1.0) * S["max_throttle"]
        brake = _clamp(-u1, 0.0, 1.0) * S["max_brake"]
        if v_ref < 0.5 and speed < 0.5:
            throttle, brake = 0.0, S["hold_brake"]
        self.last_cost = cmin
        self.last_ms = (time.perf_counter() - t0) * 1000.0
        return steer, throttle, brake