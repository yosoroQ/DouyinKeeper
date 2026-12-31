# DouyinKeeper

**A Windows desktop tool that downloads the videos and image posts you liked on Douyin — filtered by the time you liked them.**

DouyinKeeper fakes nothing: it launches a real browser (Chrome, falling back to Edge when Chrome is missing) with your Douyin session, lets the page sign and send its own requests, and saves what comes back.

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
| **Logs & manifest** | Live log pane in the GUI; the output folder keeps only `manifest.csv` and `summary.txt` by default, with optional debug files from a UI checkbox |

---

## Screenshot

![DouyinKeeper 桌面客户端](screenshot/main.png)

---

## Download

**Windows 10/11 x64 — [⬇ Download DouyinKeeper.exe](https://github.com/yosoroQ/DouyinKeeper/releases/download/v1.0.2/DouyinKeeper.exe)** (~63 MB, complete single-file build)

No Python, no pip, no source checkout required: download the exe and double-click it. The Python runtime, GUI, downloader and all dependencies are bundled inside.

> Chrome or Edge is required (Windows 10/11 ships with Edge). If Windows SmartScreen warns about the unsigned exe, choose "More info" → "Run anyway".

---

## Quick start

1. Download `DouyinKeeper.exe`, put it in any writable folder and double-click it;
2. On the first likes refresh, scan the QR code in the browser window with the Douyin app (the session is stored locally and reused);
3. Pick a date/time range and output folder, then click **Start**.

Runtime data (session, cache, config, temp files) is kept in `%LOCALAPPDATA%\DouyinKeeper`, never next to the exe, and requires no administrator rights.

### Run from source / build

Requires Windows 10/11, Python 3.10+, and Chrome or Edge.

```bat
python -m venv .venv
.venv\Scripts\pip install -r code\requirements.txt
.venv\Scripts\python code\douyin_gui.py
```

Build the complete single-file exe (output: `dist\DouyinKeeper.exe`):

```bat
python -m venv .build-venv
.build-venv\Scripts\pip install -r code\requirements.txt pyinstaller
.build-venv\Scripts\python build\build_exe.py
.build-venv\Scripts\python build\verify_exe.py
```

`build\verify_exe.py` checks bundled dependencies, browser launch, GUI startup and the full worker pipeline.

---

## Usage

1. Open the client;
2. Pick **start / end date and time** (`YYYY-MM-DD` + `HH:MM`; the end minute is inclusive) or use a quick button;
3. Choose the output folder (default: the current user's Desktop; files are written to `Desktop\点赞视频_<start>_<end>\`);
4. Tick **Re-fetch likes list** to refresh the cached list, or leave it unticked to reuse the cache;
5. Leave **Output debug files** unticked for normal use; tick it only when troubleshooting;
6. Click **Start**. The log pane shows progress; a summary pops up when done.

Output layout:

```
videos_<start>_<end>\
├── videos\        mp4 files (embedded cover)
├── images\        jpg files for image posts (caption burned in)
├── manifest.csv   date / author / caption / link / resolution / status
└── summary.txt    totals
```

These are the only files written by default. Tick **Output debug files** in the GUI to additionally generate `run.log`, `manifest.json` and `selected.json` for troubleshooting.

File names: `published_at_author_caption.mp4` (filename time is the publish time; filtering uses the like time).

> Note: the likes API gives no per-item like timestamp, only a page-level `max_cursor` (ms); the tool uses it as the like-time boundary for each page, so the page on a window edge may include a few extra items.

---

## Source layout

```
DouyinKeeper\
├── README.md               Chinese docs (default)
├── README.EN.md            English docs
├── BLOG.md / BLOG.html     development notes
├── LICENSE                 MIT
├── screenshot\main.png     GUI first screen
├── code\
    ├── douyin_gui.py       Tkinter desktop UI
    ├── dk_entry.py         unified entry: GUI / frozen-exe worker dispatch
    ├── douyin_run.py       main pipeline: filter → download → manifest
    ├── douyin_likes.py     browser scraping, stream pick, cover/resolution helpers
    ├── finalize.py         scans files, builds manifest/summary
    ├── transcode_hevc.py   HEVC → H.264 utility (optional)
    ├── embed_covers.py     embed existing cover jpgs into mp4s
    ├── backfill_covers.py  fetch cover jpgs for an existing folder
    ├── redownload_h264.py  re-download H.264 originals
│   └── requirements.txt
├── build\
│   ├── build_exe.py        PyInstaller build script
│   ├── verify_exe.py       pre-release exe self-check
│   └── version_info.txt    Windows file version info
```

---

## How it works

* **No signature forging** — Playwright drives a real browser (Chrome first, Edge as fallback) and reads the responses of `aweme/v1/web/aweme/favorite/`, `.../aweme/detail/` etc.; the page itself generates `a_bogus` and friends.
* **Stream choice** — prefers `video.play_addr_h264`; otherwise falls back to the highest `bit_rate` gear rated by short side; avoids the empty `play.php?ratio=` redirect.
* **Cover** — written with `mutagen` into `moov/udta/meta/ilst/covr` without re-encoding. HEVC videos show no Explorer thumbnail without the HEVC extension, hence the H.264 preference.
* **Image posts** — all images saved as JPG, caption burned in with Pillow.
* **Robustness** — `TEMP` pointed at a writable folder (avoids `mkdtemp EPERM`), retries, fast-skip on failure, incremental manifest; logs are shown live in the GUI and `run.log` is saved only when debug files are enabled.

---

## FAQ

**Do I have to log in?** Yes — likes are account data. The session stays local in `%LOCALAPPDATA%\DouyinKeeper\chrome_profile_login`.

**Why is the exe 60+ MB?** It is the complete single-file build with the Python runtime, GUI, downloader and all dependencies inside. The old 9 MB "tiny launcher" required a separate Python install and dependencies, which broke for regular users, so it has been retired.

**Why does the output folder only contain `manifest.csv` and `summary.txt`?** That is the default clean mode. `run.log`, `manifest.json` and `selected.json` are generated only when **Output debug files** is ticked in the GUI.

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
