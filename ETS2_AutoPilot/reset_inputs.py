"""把自动驾驶残留的输入归零(释放插件转向覆盖 + TruckTel 三轴置 0)。

用途:控制台被直接关掉/进程被杀后,最后发出的刹车/油门会留在 TruckTel 语义轴上,
导致手动驾驶时像被踩着刹车。运行本脚本即可恢复手动控制,不需要重启游戏。

  python reset_inputs.py
"""
import sys

import ets2io as io


def main():
    cfg = io.load_config()
    if io.reset_inputs(cfg):
        print("已归零:插件转向覆盖已释放,TruckTel steering/aforward/abackward = 0。")
        print("现在可以手动驾驶了。")
        return 0
    print("连不上 TruckTel(%s)。游戏在跑吗?" % cfg["trucktel"]["base"])
    return 1


if __name__ == "__main__":
    sys.exit(main())