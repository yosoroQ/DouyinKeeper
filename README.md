# DouyinKeeper · 抖音点赞与消息下载器

**把你抖音里点赞过的视频、图文，以及私信/群聊里分享的视频，按时间范围批量下载到本地的 Windows 桌面工具。**

DouyinKeeper 不伪造签名：它启动一个真实的 Chrome，登录你的账号，读取页面自己发出的请求，再把内容原样取回来。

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
| **详细日志** | 界面日志框实时输出；输出目录同时保存 `run.log` 和 `manifest.csv` |

> 消息（群聊/私聊分享）下载目前是**实验性**功能，见下文「消息下载」。

---

## 截图

![DouyinKeeper 桌面客户端](http://qny.expressisland.cn/2026/20261227200442366.png)

---

## 下载

**Windows x64 — [⬇ DouyinKeeper.exe](https://github.com/yosoroQ/DouyinKeeper/releases/download/v1.0.0/DouyinKeeper.exe)**（约 9 MB）

`DouyinKeeper.exe` 是轻量启动器：把它放到项目根目录或 `exe\` 里，按下面步骤装好 Python 环境后双击即可。

---

## 安装与运行

需要 Windows 10/11、Python 3.10+（已在 3.14 上测试）、本机 Chrome。

```bat
python -m venv .venv
.venv\Scripts\pip install -r code\requirements.txt
.venv\Scripts\python code\douyin_gui.py
```

也可以把 `code\douyin_gui.py` 用 `.venv\Scripts\pythonw.exe` 启动，做成桌面快捷方式。

**第一次运行时**：程序会打开抖音，若未登录请在窗口里扫码登录（登录态会保存在 `code\chrome_profile_login`，之后复用）。

> 需要驱动浏览器，所以电脑上要装 Chrome（`playwright` 会自动使用系统 Chrome，无需另外下载浏览器）。

---

## 使用方法

1. 双击打开客户端（或运行上面的命令）；
2. 填写 **开始日期 / 开始时间** 和 **结束日期 / 结束时间**（日期 `YYYY-MM-DD`，时间 `HH:MM`；例如 2026-12-27 13:00 ～ 18:00，结束时间含该分钟），或用快捷按钮；
3. 选择输出目录（默认 `C:\Users\yo\Desktop\code`）；
4. 需要刷新点赞列表时勾选「重新抓取点赞列表」；否则直接用上次的缓存（快）；
5. 点「开始下载」，日志框实时显示进度，完成后弹出结果摘要。

输出目录结构：

```
点赞视频_<开始日期>_<结束日期>\
├── videos\        视频 mp4（内嵌封面）
├── images\        图集 jpg（标题烧录在底部）
├── manifest.csv   每个作品的 时间/作者/文案/链接/分辨率/状态
├── summary.txt    统计摘要
└── run.log        本次运行的完整日志
```

文件名格式：`发布时间_作者_文案截断.mp4`（文件名里的时间是视频发布时间；筛选按点赞时间）。

> 说明：喜欢列表接口没有给每条视频的精确点赞时间，只给了每页的 `max_cursor`（毫秒时间戳）；本工具用它作为该页的点赞时间边界来筛选，因此时间窗口边界那一页可能多带几条。

---

## 消息（群聊 / 私聊）下载（实验性）

`code\douyin_msg_demo.py` 可以打开抖音「消息」里的一个会话，按时间范围下载里面分享的视频/图文：

```bat
.venv\Scripts\python code\douyin_msg_demo.py --group "青年大学习" --start 2026-12-21 --end 2026-12-27 --out "C:\Users\yo\Desktop\code\消息_青年大学习"
```

- 会打开右侧「私信」面板、点进对应群聊，向上滚动加载历史；
- 消息数据来自 `imapi.douyin.com` 的 protobuf 响应，脚本用小解析器（`msg_proto.py`）读出**精确到毫秒的时间戳**和分享的作品 ID；
- 所以界面上显示的「周一 / 昨天 / 12-20 / 13 分钟前」不影响筛选——用的是接口返回的真实时间；
- 支持 `--shard i --shards n` 分片（需要各自可登录的浏览器配置）。

**已知问题**：部分分享页拿不到视频详情（图文页、风控、区域限制等）会被记为失败跳过；连续大量打开视频页可能触发风控，建议慢一点、分批跑。此功能还在打磨中，欢迎提 issue。

---

## 从源码 / 目录结构

```
DouyinKeeper\
├── README.md               中文文档（默认）
├── README.EN.md            英文文档
├── BLOG.md / BLOG.html     开发手记
├── LICENSE                 MIT
├── screenshot\main.png     客户端首页截图
└── code\
    ├── douyin_gui.py       桌面界面（Tkinter）
    ├── douyin_run.py       下载主流程：过滤 → 下载 → 写清单
    ├── douyin_likes.py     浏览器采集、选流、封面/分辨率工具
    ├── finalize.py         扫描落盘文件、核对结果、生成清单/摘要
    ├── douyin_msg_demo.py  消息群聊下载（实验性）
    ├── msg_proto.py        消息 protobuf 最小解析器
    ├── transcode_hevc.py   HEVC → H.264 转码工具（可选）
    ├── embed_covers.py     批量把封面 jpg 嵌入已有 mp4
    ├── backfill_covers.py  给已有目录补封面 jpg
    ├── redownload_h264.py  重新下载 H.264 原流替换
    └── requirements.txt
```

---

## 技术要点

* **不伪造签名**：用 Playwright 驱动真实 Chrome，读取浏览器自己发起的 `aweme/v1/web/aweme/favorite/`、`.../aweme/detail/` 等请求结果；页面会自己生成 `a_bogus` 等签名参数。
* **视频选择**：优先 `video.play_addr_h264`；没有时回退到 `bit_rate` 里按短边挑最高档；不再使用会返回空内容的 `play.php?ratio=` 跳转地址。
* **封面**：用 `mutagen` 把 JPEG 写进 MP4 的 `moov/udta/meta/ilst/covr`，不重新编码；HEVC 视频在未装 HEVC 扩展的 Windows 上不出缩略图，所以下载优先 H.264 原流。
* **图文**：保存全部图片（转 JPG），标题用 Pillow 烧录在图注底部。
* **消息**：拦截 `imapi.douyin.com` 的 protobuf 响应并做最小 wire-format 解析，取 `msg_id`、`ts`（毫秒）、`content`（JSON，含 `itemId`/`content_title`）；再用视频详情页的 `aweme/detail` + 点击视频抓取作品详情。
* **稳定性**：`TEMP` 指到可写目录（避免 `mkdtemp EPERM`）、请求失败重试、失败快速跳过、增量写清单、日志写 `run.log`。

---

## 常见问题

**Q：一定要登录吗？** 是，点赞列表和私信都要登录你自己的账号；登录态只保存在本机 `code\chrome_profile_login`。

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
