"""下载并安装 TruckTel 插件。只用标准库。

  python fetch_deps.py                     只下载到 vendor/trucktel/
  python fetch_deps.py --install           下载并解压到游戏 plugins 目录(自动定位游戏)
  python fetch_deps.py --url <镜像地址>     用自定义/镜像地址下载
  python fetch_deps.py --install --plugins "D:\\...\\bin\\win_x64\\plugins"

为什么需要这一步:本包**没有内置二进制**。TruckTel 的 release 下载走
objects.githubusercontent.com,国内常直连不通,所以留给用户在游戏机上按需拉取。

ETS2LA 插件(提供路线/红绿灯/车流)不在这里下载,它没有独立 release:
  装一次 ETS2LA → 设置里点 Install SDK → DLL 会出现在游戏 plugins 目录,
  名字形如 ets2la_1.62.dll。原始文件在 ETS2LA 安装目录 Assets/SDKs/<版本>/Windows/。
  详见 README.md 第 2 步。
"""

import hashlib
import os
import sys
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR = os.path.join(HERE, "vendor", "trucktel")
DEFAULT_URL = ("https://github.com/jvanstraten/TruckTel/releases/download/"
               "v0.1.2/trucktel.zip")
EXPECT_SIZE = 2856671        # v0.1.2 官方 asset 声明的字节数


def find_plugins_dir():
    from check_env import find_game
    _steam, game = find_game()
    if not game:
        return None
    return os.path.join(game, "bin", "win_x64", "plugins")


def main():
    url = DEFAULT_URL
    plugins = None
    for i, a in enumerate(sys.argv):
        if a == "--url" and i + 1 < len(sys.argv):
            url = sys.argv[i + 1]
        if a.startswith("--url="):
            url = a[len("--url="):]
        if a == "--plugins" and i + 1 < len(sys.argv):
            plugins = sys.argv[i + 1]
        if a.startswith("--plugins="):
            plugins = a[len("--plugins="):]
    install = "--install" in sys.argv

    os.makedirs(VENDOR, exist_ok=True)
    dst = os.path.join(VENDOR, "trucktel.zip")
    print("下载:%s" % url)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ets2-autopilot-setup"})
        with urllib.request.urlopen(req, timeout=120) as r, open(dst, "wb") as f:
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                f.write(chunk)
    except Exception as e:
        print("× 下载失败:%s" % e)
        print("  国内直连 GitHub release 常失败。办法:")
        print("  1) 用浏览器/下载工具手动下,放到 %s" % dst)
        print("  2) 或 python fetch_deps.py --url <你能访问的镜像地址>")
        return 1

    data = open(dst, "rb").read()
    print("大小:%d 字节(官方声明 %d)" % (len(data), EXPECT_SIZE))
    print("SHA256:%s" % hashlib.sha256(data).hexdigest())
    if data[:2] != b"PK":
        print("× 不是 ZIP,可能下到了错误页面。删掉重试。")
        return 1
    if len(data) != EXPECT_SIZE:
        print("! 字节数与 v0.1.2 官方声明不一致 —— 可能是别的版本或被改写,自行核对来源。")

    if not install:
        print("\n已下载。要装进游戏:python fetch_deps.py --install")
        return 0

    if plugins is None:
        plugins = find_plugins_dir()
    if not plugins:
        print("× 没定位到游戏。用 --plugins 显式指定 plugins 目录。")
        return 1
    os.makedirs(plugins, exist_ok=True)
    print("\n解压到:%s" % plugins)
    with zipfile.ZipFile(dst) as z:
        names = z.namelist()
        for n in names:
            # 防目录穿越
            target = os.path.realpath(os.path.join(plugins, n))
            if not target.startswith(os.path.realpath(plugins) + os.sep) and \
               target != os.path.realpath(plugins):
                print("× 压缩包内有可疑路径,已中止:%s" % n)
                return 1
        z.extractall(plugins)
    print("已解压 %d 个条目。" % len(names))
    print("\n下一步:")
    print("  1) 启动游戏一次,TruckTel 会弹 landing page 并生成默认 config.yaml")
    print("  2) 编辑 <plugins>\\trucktel\\<app>\\config.yaml,加上 input.float 三根轴")
    print("  3) 把端口填进本包 config.json,重启游戏,再跑 check_env.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())