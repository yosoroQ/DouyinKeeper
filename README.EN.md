# DouyinKeeper

**A Windows desktop tool that downloads the videos and image posts you liked on Douyin — plus videos shared in your private chats and group chats — filtered by a date range.**

DouyinKeeper fakes nothing: it launches a real Chrome with your Douyin session, lets the page sign and send its own requests, and saves what comes back.

[中文](README.md)

## Features

| | |
| --- | --- |
| **Liked-time filter** | Only items you liked between the start and end time, precise to the minute; the list is ordered by like time and scrolling stops automatically before the start time |
| **Liked videos** | Every video / image post in your "Likes" list, in bulk |
| **Original streams** | Prefers the H.264 original (`play_addr_h264`) — no re-encoding, no quality loss |
| **Resolution** | Picks the highest gear where available, measures the real resolution of every file and records it |
| **Embedded cover** | The cover is written into the MP4 as an iTunes `covr` atom, so Explorer shows a thumbnail — no sidecar jpg |
| **Image posts** | Every image is saved as jpg with the caption burned onto the bottom |
| **Resume-friendly** | Existing files are skipped automatically; rerun a different range anytime |
| **Cache & login** | The likes list is cached; when the session expires a browser QR login is shown |
| **Logs** | Live log pane in the GUI, plus `run.log` and `manifest.csv` in the output folder |

> Message (group/private chat) download is **experimental** — see below.

---

## Screenshot

![DouyinKeeper 桌面客户端](http://qny.expressisland.cn/2026/20261227200442366.png)

---

## Download

**Windows x64 — [⬇ DouyinKeeper.exe](https://github.com/yosoroQ/DouyinKeeper/releases/download/v1.0.0/DouyinKeeper.exe)** (~9 MB)

`DouyinKeeper.exe` is a tiny launcher: drop it in the project root or `exe\`, set up the Python environment below, then double-click.

---

## Install & run

Requires Windows 10/11, Python 3.10+ (tested on 3.14), and Chrome installed.

```bat
python -m venv .venv
.venv\Scripts\pip install -r code\requirements.txt
.venv\Scripts\python code\douyin_gui.py
```

For a desktop shortcut, launch `code\douyin_gui.py` with `.venv\Scripts\pythonw.exe`.

On first run the app opens Douyin — scan the QR code if you are not logged in. The session is stored in `code\chrome_profile_login` and reused afterwards.

---

## Usage

1. Open the client;
2. Pick **start / end date and time** (`YYYY-MM-DD` + `HH:MM`; the end minute is inclusive) or use a quick button;
3. Choose the output folder (default `C:\Users\yo\Desktop\code`);
4. Tick **Re-fetch likes list** to refresh the cached list, or leave it unticked to reuse the cache;
5. Click **Start**. The log pane shows progress; a summary pops up when done.

Output layout:

```
videos_<start>_<end>\
├── videos\        mp4 files (embedded cover)
├── images\        jpg files for image posts (caption burned in)
├── manifest.csv   date / author / caption / link / resolution / status
├── summary.txt    totals
└── run.log        full run log
```

File names: `published_at_author_caption.mp4` (filename time is the publish time; filtering uses the like time).

> Note: the likes API gives no per-item like timestamp, only a page-level `max_cursor` (ms); the tool uses it as the like-time boundary for each page, so the page on a window edge may include a few extra items.

---

## Messages (group / private chats) — experimental

`code\douyin_msg_demo.py` opens a conversation in Douyin's message panel and downloads the shared videos/image posts in a date range:

```bat
.venv\Scripts\python code\douyin_msg_demo.py --group "青年大学习" --start 2026-12-21 --end 2026-12-27 --out "C:\Users\yo\Desktop\code\群聊_青年大学习"
```

- It opens the "Messages" side panel, clicks the conversation, and scrolls up to load history;
- Message data comes from `imapi.douyin.com` protobuf responses, decoded by a tiny wire-format parser (`msg_proto.py`) that yields **millisecond timestamps** and the shared item IDs;
- The UI labels ("周一", "昨天", "12-20", "13 min ago") therefore don't matter for filtering — real timestamps are used;
- `--shard i --shards n` can split the work (each shard needs a logged-in browser profile).

**Known issues**: some shared pages don't expose details (image pages, risk control, region locks) and are skipped as failures; opening too many video pages quickly may trigger anti-bot checks. Treat this feature as a work in progress.

---

## Source layout

```
DouyinKeeper\
├── README.md               Chinese docs (default)
├── README.EN.md            English docs
├── BLOG.md / BLOG.html     development notes
├── LICENSE                 MIT
├── screenshot\main.png     GUI first screen
└── code\
    ├── douyin_gui.py       Tkinter desktop UI
    ├── douyin_run.py       main pipeline: filter → download → manifest
    ├── douyin_likes.py     browser scraping, stream pick, cover/resolution helpers
    ├── finalize.py         scans files, builds manifest/summary
    ├── douyin_msg_demo.py  chat download (experimental)
    ├── msg_proto.py        minimal protobuf parser for chat messages
    ├── transcode_hevc.py   HEVC → H.264 utility (optional)
    ├── embed_covers.py     embed existing cover jpgs into mp4s
    ├── backfill_covers.py  fetch cover jpgs for an existing folder
    ├── redownload_h264.py  re-download H.264 originals
    └── requirements.txt
```

---

## How it works

* **No signature forging** — Playwright drives real Chrome and reads the responses of `aweme/v1/web/aweme/favorite/`, `.../aweme/detail/` etc.; the page itself generates `a_bogus` and friends.
* **Stream choice** — prefers `video.play_addr_h264`; otherwise falls back to the highest `bit_rate` gear rated by short side; avoids the empty `play.php?ratio=` redirect.
* **Cover** — written with `mutagen` into `moov/udta/meta/ilst/covr` without re-encoding. HEVC videos show no Explorer thumbnail without the HEVC extension, hence the H.264 preference.
* **Image posts** — all images saved as JPG, caption burned in with Pillow.
* **Chat messages** — intercepts protobuf from `imapi.douyin.com`, decodes `msg_id` / `ts` (ms) / `content` (JSON with `itemId`, `content_title`); item details are captured from the video page's `aweme/detail` response.
* **Robustness** — `TEMP` pointed at a writable folder (avoids `mkdtemp EPERM`), retries, fast-skip on failure, incremental manifest, `run.log`.

---

## FAQ

**Do I have to log in?** Yes — likes and messages are account data. The session stays local in `code\chrome_profile_login`.

**Will my account get banned?** The tool only reads your own visible data and never likes/follows/spams. Still, use it at a normal pace.

**Why is there no thumbnail for some videos?** Windows only natively thumbnails H.264; the app already prefers H.264 and embeds a `covr` cover. Press F5 in Explorer to refresh.

**Deleted / private videos?** Skipped and recorded as failures in `manifest.csv`.

**Only my own data?** Download only content you are entitled to access, and follow Douyin's terms — don't redistribute other people's works.

---

## Credits & license

* [Playwright](https://playwright.dev/python/) — real-browser automation (Apache-2.0)
* [httpx](https://www.python-httpx.org/) — HTTP downloads (BSD-3-Clause)
* [Pillow](https://python-pillow.org/) — image processing (MIT-CMU)
* [mutagen](https://mutagen.readthedocs.io/) — MP4 cover embedding (GPL-2.0)
* [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg) — optional transcoding (BSD-2-Clause)

Released under the [MIT License](LICENSE).
