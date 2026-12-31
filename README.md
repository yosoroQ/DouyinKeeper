# DouyinKeeper · 抖音点赞视频下载器

**把你抖音里点赞过的视频、图文，按点赞时间范围批量下载到本地的 Windows 桌面工具。**

DouyinKeeper 不伪造签名：它启动一个真实的浏览器（Chrome，缺失时自动改用 Edge），登录你的账号，读取页面自己发出的请求，再把内容原样取回来。

[English](README.EN.md)

---

## 功能一览

| | |
| --- | --- |
| **按点赞时间筛选** | 只下你在开始时间 ~ 结束时间之间点赞的作品，精确到分钟；喜欢列表按点赞时间倒序，翻到开始时间之前会自动停止滚动 |
| **点赞视频** | 你「喜欢」列表里的视频、图文，批量下载 |
| **视频原流** | 优先 H.264 原流（`play_addr_h264`），不重编码，画质不掉 |
| **高清画质** | 同分辨率下优先更高等档位，逐条实测分辨率并记入清单 |
| **内嵌封面** | 封面写进 MP4（iTunes `covr`），资源管理器直接显示缩略图，不额外生成 jpg |
| **图集处理** | 图文作品的每张图存为 jpg，标题烧录在图底部 |
| **断点续跑** | 已存在的文件自动跳过；换日期区间、中断重跑都方便 |
| **缓存与登录** | 点赞列表可缓存复用；登录失效时会弹出浏览器二维码 |
| **日志与清单** | 界面日志框实时输出；输出目录默认只保留 `manifest.csv` 和 `summary.txt`，排查问题时可在界面勾选「输出调试文件」 |

---

## 截图

![DouyinKeeper 桌面客户端](screenshot/main.png)

---

## 下载

**Windows 10/11 x64 — [⬇ 下载 DouyinKeeper.exe](https://github.com/yosoroQ/DouyinKeeper/releases/download/v1.0.2/DouyinKeeper.exe)**（约 63 MB，完整单文件版）

下载后**不需要安装 Python、不需要 pip、不需要把 exe 放到项目目录里**，双击即可运行。程序已内置 Python 解释器、界面、下载逻辑和 playwright / httpx / Pillow / mutagen 等全部依赖。

> 运行需要本机有 Chrome 或 Edge（Windows 10/11 一般自带 Edge）。如果 Windows SmartScreen 提示“已保护你的电脑”，点击“更多信息”→“仍要运行”即可（exe 未购买代码签名证书）。

---

## 快速开始

1. 下载 `DouyinKeeper.exe`，放到任意有写入权限的文件夹，双击运行；
2. 首次抓取点赞列表时，在弹出的浏览器窗口里用抖音 App 扫码登录（登录态只保存在本机，之后复用）；
3. 设置时间范围、输出目录，点击“开始下载”。

运行数据（登录态、缓存、配置、临时文件）保存在 `%LOCALAPPDATA%\DouyinKeeper`，不会写入 exe 所在目录，也不需要管理员权限。

### 从源码运行与构建

需要 Windows 10/11、Python 3.10+，以及 Chrome 或 Edge。

```bat
python -m venv .venv
.venv\Scripts\pip install -r code\requirements.txt
.venv\Scripts\python code\douyin_gui.py
```

构建完整单文件 exe（产物在 `dist\DouyinKeeper.exe`）：

```bat
python -m venv .build-venv
.build-venv\Scripts\pip install -r code\requirements.txt pyinstaller
.build-venv\Scripts\python build\build_exe.py
.build-venv\Scripts\python build\verify_exe.py
```

`build\verify_exe.py` 会检查 exe 内置依赖、浏览器启动、GUI 启动和完整 worker 流程。

---

## 使用方法

1. 双击打开客户端（或运行上面的命令）；
2. 填写 **开始日期 / 开始时间** 和 **结束日期 / 结束时间**（日期 `YYYY-MM-DD`，时间 `HH:MM`；例如 2026-12-27 13:00 ～ 18:00，结束时间含该分钟），或用快捷按钮；
3. 选择输出目录（默认是当前用户桌面，实际输出到 `桌面\点赞视频_<开始日期>_<结束日期>\`）；
4. 需要刷新点赞列表时勾选「重新抓取点赞列表」；否则直接用上次的缓存（快）；
5. 一般不需要动「输出调试文件」；只有排查问题或反馈 bug 时才勾选；
6. 点「开始下载」，日志框实时显示进度，完成后弹出结果摘要。

输出目录结构：

```
点赞视频_<开始日期>_<结束日期>\
├── videos\        视频 mp4（内嵌封面）
├── images\        图集 jpg（标题烧录在底部）
├── manifest.csv   每个作品的 时间/作者/文案/链接/分辨率/状态
└── summary.txt    统计摘要
```

默认只输出上面这些文件。勾选界面里的「输出调试文件」后，才会额外生成 `run.log`、`manifest.json`、`selected.json`（用于排查问题）。

文件名格式：`发布时间_作者_文案截断.mp4`（文件名里的时间是视频发布时间；筛选按点赞时间）。

> 说明：喜欢列表接口没有给每条视频的精确点赞时间，只给了每页的 `max_cursor`（毫秒时间戳）；本工具用它作为该页的点赞时间边界来筛选，因此时间窗口边界那一页可能多带几条。

---

## 从源码 / 目录结构

```
DouyinKeeper\
├── README.md               中文文档（默认）
├── README.EN.md            英文文档
├── BLOG.md / BLOG.html     开发手记
├── LICENSE                 MIT
├── screenshot\main.png     客户端首页截图
├── code\
    ├── douyin_gui.py       桌面界面（Tkinter）
    ├── dk_entry.py         统一入口：GUI / 冻结 exe 的 worker 分发
    ├── douyin_run.py       下载主流程：过滤 → 下载 → 写清单
    ├── douyin_likes.py     浏览器采集、选流、封面/分辨率工具
    ├── finalize.py         扫描落盘文件、核对结果、生成清单/摘要
    ├── transcode_hevc.py   HEVC → H.264 转码工具（可选）
    ├── embed_covers.py     批量把封面 jpg 嵌入已有 mp4
    ├── backfill_covers.py  给已有目录补封面 jpg
    ├── redownload_h264.py  重新下载 H.264 原流替换
│   └── requirements.txt
├── build\
│   ├── build_exe.py        PyInstaller 构建脚本
│   ├── verify_exe.py       发布前 exe 自检脚本
│   └── version_info.txt    Windows 文件版本信息
```

---

## 技术要点

* **不伪造签名**：用 Playwright 驱动真实浏览器（优先 Chrome，自动回退 Edge），读取浏览器自己发起的 `aweme/v1/web/aweme/favorite/`、`.../aweme/detail/` 等请求结果；页面会自己生成 `a_bogus` 等签名参数。
* **视频选择**：优先 `video.play_addr_h264`；没有时回退到 `bit_rate` 里按短边挑最高档；不再使用会返回空内容的 `play.php?ratio=` 跳转地址。
* **封面**：用 `mutagen` 把 JPEG 写进 MP4 的 `moov/udta/meta/ilst/covr`，不重新编码；HEVC 视频在未装 HEVC 扩展的 Windows 上不出缩略图，所以下载优先 H.264 原流。
* **图文**：保存全部图片（转 JPG），标题用 Pillow 烧录在图注底部。
* **稳定性**：`TEMP` 指到可写目录（避免 `mkdtemp EPERM`）、请求失败重试、失败快速跳过、增量写清单；界面实时显示日志，仅勾选调试文件时保存 `run.log`。

---

## 常见问题

**Q：一定要登录吗？** 是，点赞列表要登录你自己的账号；登录态只保存在本机 `%LOCALAPPDATA%\DouyinKeeper\chrome_profile_login`。

**Q：下载的 exe 为什么有 60 多 MB？** 它是完整单文件版，内置了 Python 解释器、界面、下载逻辑和全部依赖；旧版 9 MB 的“轻量启动器”需要本机另装 Python 与依赖，普通用户很容易踩坑，因此已废弃。

**Q：输出目录为什么只有 `manifest.csv` 和 `summary.txt`？** 这是默认的简洁模式；`run.log`、`manifest.json`、`selected.json` 只有在界面勾选「输出调试文件」后才会生成。

**Q：会不会封号？** 工具只是读取你自己账号可见的数据，不做刷量、不批量关注。但仍建议正常速度使用、不要长时间高频抓取。

**Q：为什么有些视频没有缩略图？** Windows 原生只对 H.264 生成缩略图；本工具已优先下载 H.264 并用 `covr` 内嵌封面。若仍不显示，在资源管理器按 F5 刷新。

**Q：视频被删了 / 私密了？** 会被跳过并记入 `manifest.csv` 的「失败」行。

**Q：只能下载自己的数据吗？** 请只下载你自己账号有权访问的内容；请遵守抖音用户协议，不要转发或公开他人的作品。

---

## 致谢与许可

* [Playwright](https://playwright.dev/python/) —— 驱动真实浏览器（Apache-2.0）
* [httpx](https://www.python-httpx.org/) —— HTTP 下载（BSD-3-Clause）
* [Pillow](https://python-pillow.org/) —— 图片处理（MIT-CMU）
* [mutagen](https://mutagen.readthedocs.io/) —— MP4 内嵌封面（GPL-2.0）
* [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg) —— 可选转码（BSD-2-Clause）

本项目以 [MIT 许可证](LICENSE) 发布。
