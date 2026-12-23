"""
最小依赖的 ETS2 自主控制脚本 —— 只用 Python 标准库,零 pip 安装。

原理:
  TruckTel 插件在游戏进程内起一个 HTTP 服务器,同时暴露
    读: GET /api/rest/flat/truck            -> 遥测 JSON
    写: GET /api/rest/input/set/<轴>/<浮点>  -> 模拟量输入(虚拟输入设备)
  所以控制算法完全跑在游戏外部,任何语言都行,这里用 Python 演示。

=========================== 前置准备 ===========================
1. 下载 TruckTel:
   https://github.com/jvanstraten/TruckTel/releases/latest
   开发阶段下 trucktel-examples.zip(含示例 app);只跑不要示例可下 trucktel.zip
2. 解压到游戏插件目录:
   <游戏安装目录>/bin/win_x64/plugins/
   解压后应出现 plugins/trucktel/ 目录(里面是 license 和 app 子目录)
3. 启动游戏一次。TruckTel 会弹出 landing page,上面能看到端口号。
   若没装任何 app,它会生成一个默认 app 和默认 config.yaml。
4. 编辑那个 app 的 config.yaml,打开输入子系统并声明你要的轴:

     input:
       float:
         steering: My steering axis
         aforward: My throttle axis
         abackward: My brake axis

   注意:默认 config.yaml 里输入子系统是【完全关闭】的,必须自己声明。
   注意:只声明你真正要用的通道。注册输入本身就会改变游戏行为
        (官方例子:一旦绑定 engineelect,E 键就只启动发动机不再启动电路)。
5. 重启游戏(或游戏控制台执行 sdk reinit)。
6. 验证通道注册成功:
   浏览器打开 http://127.0.0.1:<端口>/api/rest/input/list
   应看到 {"steering":"float","aforward":"float","abackward":"float", ...}
7. 把下面 BASE 的端口改成你自己的。

=========================== 用法 ===========================
  python minimal_control.py            运行控制循环
  python minimal_control.py calibrate  标定转向量程(重要,见下)

  F8 = 开/关控制    F9 = 退出
  关闭时会把三个轴归零,退出/异常时也会归零。

=========================== 重要警告 ===========================
* SCS 官方【没有文档说明浮点输入的量程】。TruckTel 只把上限硬设为 ±100000。
  相机轴用 <-1,1> 会非常慢,所以不要假设 steering 也是 <-1,1>。
  先跑 calibrate 子命令,看 truck.input.steering / truck.effective.steering
  实际收到多少,再定 STEER_SCALE。
* 本脚本未对接真实游戏测试过(编写时机器上没装游戏)。先在空旷场地/低速试。
* 虚拟输入与玩家输入是"混合(mix)"关系,不是覆盖。你发 0 不代表玩家不能开。
* 只在单机用。多数 VTC/排行榜禁止自动驾驶。
"""

import ctypes
import json
import sys
import time
import urllib.error
import urllib.request

# ----------------------------- 配置 -----------------------------
BASE = "http://127.0.0.1:8080"  # ← 改成你 config.yaml 里的端口
TICK_HZ = 10                    # 控制频率。转向类别超过 20Hz 没意义
HTTP_TIMEOUT = 0.5              # 秒。本机 HTTP,超时说明插件没加载

STEER_SCALE = 1.0               # ← 用 calibrate 标定后再改
MAX_THROTTLE = 0.6              # 安全上限,先别给满油
MAX_BRAKE = 1.0
SEND_DEADBAND = 0.01            # 变化小于此值不重发,省 HTTP 请求

VK_F8, VK_F9 = 0x77, 0x78       # 开关 / 退出

AXES = ("steering", "aforward", "abackward")

# ----------------------------- HTTP -----------------------------


def _get(path):
    """GET 并解析 JSON。失败返回 None,不抛异常。"""
    try:
        with urllib.request.urlopen(BASE + path, timeout=HTTP_TIMEOUT) as r:
            return json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError, TimeoutError):
        return None


def read_truck():
    """一次拿回 truck.* 全部遥测(扁平字典)。

    嫌 payload 大可以在 config.yaml 里用 custom_structures 定义只含所需键的
    自定义结构,然后请求那个结构。见 TruckTel doc/api.md。
    """
    return _get("/api/rest/flat/truck")


def set_axis(name, value):
    """写一个浮点轴。返回 True 表示插件已接受(通道存在)。"""
    return _get("/api/rest/input/set/%s/%.5f" % (name, value)) is True


def neutral():
    """三轴归零。关闭控制、退出、异常时都必须调用。"""
    for a in AXES:
        set_axis(a, 0.0)


def list_inputs():
    return _get("/api/rest/input/list")


# ----------------------------- 热键 -----------------------------

_user32 = ctypes.windll.user32
_user32.GetAsyncKeyState.restype = ctypes.c_short


def key_down(vk):
    return bool(_user32.GetAsyncKeyState(vk) & 0x8000)


class Edge:
    """上升沿检测,避免按住热键时反复触发。"""

    def __init__(self, vk):
        self.vk = vk
        self.prev = False

    def fired(self):
        now = key_down(self.vk)
        fired = now and not self.prev
        self.prev = now
        return fired


# --------------------------- 控制算法 ---------------------------


def control_law(s):
    """★★★ 你只需要改这个函数 ★★★

    输入 s: 扁平遥测字典,常用键(单位见 TruckTel doc/api.md):
      s["truck.speed"]                     float  m/s,负值=倒车
      s["truck.input.steering"]            float  <-1,1>,逆时针为正
      s["truck.effective.steering"]        float  仿真实际使用的转向
      s["truck.engine.enabled"]            bool
      s["truck.cruise_control"]            float  m/s,0=未启用
      s["truck.world.placement"]           位置+朝向(dplacement)
      s["truck.local.velocity.angular"]    车体系角速度(转/秒)
      s["truck.local.velocity.linear"]     车体系线速度(m/s)
      s["trailer.0.connected"]             bool   挂车是否挂上

    返回 (steer, throttle, brake):
      steer    归一化转向指令,-1..1(左负右正需自行标定确认)
      throttle 0..1
      brake    0..1

    下面这个默认实现是【定速巡航】,只用来验证整条链路通不通,
    不碰转向(steer 恒为 0)。换成你自己的算法即可。
    """
    speed = s.get("truck.speed", 0.0)
    target = 13.9  # m/s ≈ 50 km/h

    err = target - speed
    p = 0.08 * err  # 纯 P 控制

    throttle = min(max(p, 0.0), MAX_THROTTLE)
    brake = min(max(-p, 0.0), MAX_BRAKE)
    steer = 0.0  # ← 你的横向控制算法放这里
    return steer, throttle, brake


# ----------------------------- 主循环 -----------------------------


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def run():
    inputs = list_inputs()
    if inputs is None:
        print("连不上 TruckTel (%s)。检查:游戏在跑?插件装了?端口对?" % BASE)
        return 1
    missing = [a for a in AXES if inputs.get(a) != "float"]
    if missing:
        print("这些轴没注册成 float: %s" % ", ".join(missing))
        print("当前已注册: %s" % json.dumps(inputs, ensure_ascii=False))
        print("去 config.yaml 的 input.float 里声明它们,然后重启游戏。")
        return 1

    print("TruckTel 已连接。F8 = 开/关控制,F9 = 退出。")
    enabled = False
    toggle, quit_ = Edge(VK_F8), Edge(VK_F9)
    last_sent = {a: None for a in AXES}
    period = 1.0 / TICK_HZ
    fails = 0

    try:
        while True:
            t0 = time.perf_counter()

            if quit_.fired():
                break
            if toggle.fired():
                enabled = not enabled
                if not enabled:
                    neutral()
                    last_sent = {a: None for a in AXES}
                print("\n[控制 %s]" % ("开启" if enabled else "关闭"))

            if enabled:
                s = read_truck()
                if s is None:
                    fails += 1
                    if fails >= 5:  # 连续读不到就自动断开,避免盲发指令
                        print("\n连续读不到遥测,自动关闭控制。")
                        enabled = False
                        neutral()
                        last_sent = {a: None for a in AXES}
                        fails = 0
                else:
                    fails = 0
                    steer, throttle, brake = control_law(s)
                    cmd = {
                        "steering": clamp(steer * STEER_SCALE, -1.0, 1.0),
                        "aforward": clamp(throttle, 0.0, MAX_THROTTLE),
                        "abackward": clamp(brake, 0.0, MAX_BRAKE),
                    }
                    for a, v in cmd.items():
                        if last_sent[a] is None or abs(v - last_sent[a]) > SEND_DEADBAND:
                            if set_axis(a, v):
                                last_sent[a] = v

                    print(
                        "\r速度 %5.1f km/h | 转向 %+0.3f | 油门 %0.2f | 刹车 %0.2f   "
                        % (s.get("truck.speed", 0.0) * 3.6,
                           s.get("truck.effective.steering", 0.0),
                           cmd["aforward"], cmd["abackward"]),
                        end="", flush=True,
                    )

            time.sleep(max(0.0, period - (time.perf_counter() - t0)))
    except KeyboardInterrupt:
        pass
    finally:
        neutral()
        print("\n已归零三轴,退出。")
    return 0


def calibrate():
    """标定转向量程:发已知指令,读回游戏实际收到的值。

    SCS 没文档说明浮点输入量程,所以必须实测。
    车要停稳、发动机关掉更安全(转向仍会动方向盘)。
    """
    inputs = list_inputs()
    if inputs is None:
        print("连不上 TruckTel (%s)。" % BASE)
        return 1
    if inputs.get("steering") != "float":
        print("steering 未注册为 float,先去 config.yaml 声明。")
        return 1

    print("将依次发送转向指令并读回实际值。按 Ctrl+C 中止。")
    print("%10s %14s %16s" % ("发送", "input.steering", "effective.steering"))
    try:
        for v in (0.0, 0.1, 0.25, 0.5, 1.0, -0.1, -0.5, -1.0, 0.0):
            set_axis("steering", v)
            time.sleep(0.4)
            s = read_truck() or {}
            print("%10.3f %14s %16s" % (
                v,
                s.get("truck.input.steering", "?"),
                s.get("truck.effective.steering", "?"),
            ))
    except KeyboardInterrupt:
        pass
    finally:
        neutral()
        print("已归零。若 input.steering 始终远小于发送值,说明需要放大 STEER_SCALE。")
    return 0


if __name__ == "__main__":
    if not sys.platform.startswith("win"):
        print("热键用的是 Windows API,本脚本只在 Windows 上跑。")
        sys.exit(1)
    sys.exit(calibrate() if len(sys.argv) > 1 and sys.argv[1] == "calibrate" else run())