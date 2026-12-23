# vendor/trucktel

这里放 **TruckTel 的官方发布包** `trucktel.zip`。

**本包没有内置二进制**,原因:TruckTel 的 release 下载走 `objects.githubusercontent.com`,
打包这台机器上直连不通(而 `api.github.com` / `raw.githubusercontent.com` 通)。
所以留给用户在游戏机上按需获取。

## 怎么填上

```bat
cd ..
python fetch_deps.py --install
```

或手动下载后放到本目录,再跑 `python fetch_deps.py --install`:

- 地址:`https://github.com/jvanstraten/TruckTel/releases/latest`
- 文件:`trucktel.zip`
- 版本:**v0.1.2**(2026-05-10)
- 官方声明大小:**2,856,671 字节**
- 许可:**MIT**

`fetch_deps.py` 会校验是不是 ZIP、打印 SHA256、比对字节数,并在解压时防目录穿越。

## 另一个依赖不在这里

**ETS2LA 游戏侧插件**(`ets2la_1.*.dll`,提供路线/红绿灯/车流)没有独立 release,
装一次 ETS2LA 让它 Install SDK 即可,详见上层 `README.md` 第 2 步。