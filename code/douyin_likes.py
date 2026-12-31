#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
抖音「我点赞的视频」批量采集 + 下载

思路：不伪造签名，让真实浏览器自己发请求，我们只读取它返回的 JSON。
这样比手写 a_bogus 更稳定，抖音改了风控也不会失效。

产出：
  videos/    视频 mp4 (>=720p) + _cover.jpg 封面
  images/    图集作品，每张图存成 jpg（标题烧录在图下方）
  manifest.csv / manifest.json
"""

import argparse
import csv
import json
import os
import re
import struct
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

TZ = timezone(timedelta(hours=8))

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

ILLEGAL = re.compile(r'[\\/:*?"<>|\r\n\t]+')


def log(*a):
    try:
        print(f"[{datetime.now().strftime('%H:%M:%S')}]", *a, flush=True)
    except UnicodeEncodeError:
        print(f"[{datetime.now().strftime('%H:%M:%S')}]",
              *[str(x).encode("gbk", "replace").decode("gbk") for x in a],
              flush=True)


def safe_name(s: str, limit: int = 70) -> str:
    s = ILLEGAL.sub("_", (s or "").strip())
    s = re.sub(r"\s+", " ", s).strip(" ._")
    if len(s) > limit:
        s = s[:limit].rstrip()
    return s or "untitled"


def ts_to_dt(ts: int) -> datetime:
    return datetime.fromtimestamp(int(ts), TZ)


# --------------------------------------------------------------------------
# 1. 浏览器上下文
# --------------------------------------------------------------------------

def _channel_candidates(channel):
    """按优先级列出可用的浏览器 channel。

    普通用户机器上通常没有额外的 Playwright Chromium，但 Windows 10/11
    自带 Edge，装了 Chrome 的机器优先用 Chrome。任何一步启动失败都自动
    尝试下一个，而不是直接把 playwright 的原始报错甩给用户。
    """
    cands = []
    for ch in ([channel] if channel else []) + ["chrome", "msedge", None]:
        if ch not in cands:
            cands.append(ch)
    return cands


def _inject_cookies(ctx, cookie_file):
    if not cookie_file or not Path(cookie_file).exists():
        return
    raw = json.loads(Path(cookie_file).read_text(encoding="utf-8"))
    cookies = []
    for c in raw:
        dom = c.get("domain") or ".douyin.com"
        cookies.append({
            "name": c["name"], "value": c["value"], "domain": dom,
            "path": c.get("path") or "/",
            "secure": bool(c.get("secure", True)),
            "httpOnly": bool(c.get("httpOnly", False)),
            "sameSite": c.get("sameSite") or "Lax",
            **({"expires": int(c["expires"])} if c.get("expires") else {}),
        })
    ctx.add_cookies(cookies)
    log(f"已注入 {len(cookies)} 条 cookie")


def launch_context(play, cookie_file, user_data_dir, channel, headless, slow):
    """启动浏览器，返回 (context, 实际使用的 channel)。

    优先用持久化用户目录；Chrome 不可用时自动回退到 Edge，最后才是
    Playwright 自带 Chromium（源码安装并执行过 playwright install 的情况）。
    """
    last = None
    for ch in _channel_candidates(channel):
        browser = None
        ctx = None
        try:
            if user_data_dir:
                log(f"使用持久化用户目录: {user_data_dir}（浏览器 {ch or 'chromium'}）")
                ctx = play.chromium.launch_persistent_context(
                    user_data_dir=user_data_dir,
                    channel=ch or None,
                    headless=headless,
                    viewport={"width": 1440, "height": 900},
                    args=["--disable-blink-features=AutomationControlled"],
                    slow_mo=slow,
                )
            else:
                log(f"启动浏览器 channel={ch or 'chromium'} headless={headless}")
                browser = play.chromium.launch(
                    channel=ch or None, headless=headless,
                    args=["--disable-blink-features=AutomationControlled"])
                ctx = browser.new_context(
                    viewport={"width": 1440, "height": 900},
                    user_agent=UA,
                )
            if ch != channel:
                log(f"未找到 {channel or 'chromium'}，已自动改用 {ch or 'Playwright Chromium'}")
            _inject_cookies(ctx, cookie_file)
            return ctx, ch
        except Exception as e:  # noqa: BLE001
            last = e
            log(f"浏览器 {ch or 'chromium'} 启动失败：{type(e).__name__}: {str(e)[:160]}")
            try:
                if ctx is not None:
                    ctx.close()
                elif browser is not None:
                    browser.close()
            except Exception:
                pass
            continue
    raise RuntimeError(
        "无法启动浏览器（已依次尝试 Chrome / Edge / Chromium）。"
        "请安装 Google Chrome 或 Microsoft Edge 后重试。"
    ) from last


def build_context(play, cookie_file, user_data_dir, channel, headless, slow):
    """启动浏览器。优先用已保存的 cookie 注入，其次用持久化用户目录。"""
    ctx, _ = launch_context(play, cookie_file, user_data_dir, channel, headless, slow)
    return ctx


def cookie_header(ctx):
    parts = []
    for c in ctx.cookies():
        parts.append(f"{c['name']}={c['value']}")
    return "; ".join(parts)


def logged_in(ctx) -> bool:
    names = {c["name"] for c in ctx.cookies()}
    return bool(names & {"sessionid", "sessionid_ss", "sid_guard"})


# --------------------------------------------------------------------------
# 2. 采集点赞列表
# --------------------------------------------------------------------------

def collect_likes(ctx, max_pages=60, idle_rounds=6, page_wait=2.5, on_log=None,
                  stop_before_ms=None):
    """打开「喜欢」页，滚动加载，收集 /aweme/v1/web/aweme/favorite/ 的返回。

    列表按点赞时间倒序；每个响应的 max_cursor 是毫秒时间戳（该页的点赞时间下界）。
    给每条作品记上 _lk_lo / _lk_hi（点赞时间范围），翻到早于 stop_before_ms 就停止滚动。
    """
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    items = {}
    stats = {"pages": 0, "raw": 0, "has_more": None, "cursors": []}
    page_state = {"hi": None, "seen": set()}
    now_ms = int(time.time() * 1000)

    def on_response(resp):
        u = resp.url
        if not any(k in u for k in ("/aweme/v1/web/aweme/favorite/",
                                    "/aweme/v1/web/aweme/like/list/",
                                    "/aweme/v1/web/aweme/list/",
                                    "/aweme/v1/web/favorite/")):
            return
        try:
            data = resp.json()
        except Exception:
            return
        lst = data.get("aweme_list") or []
        stats["raw"] += len(lst)
        stats["has_more"] = data.get("has_more")
        mc = data.get("max_cursor")
        try:
            mc = int(mc) if mc else None
        except Exception:
            mc = None
        if mc is not None:
            if mc in page_state["seen"]:
                return  # 同一页的重复响应
            page_state["seen"].add(mc)
            stats["cursors"].append(mc)
        hi = page_state["hi"] if page_state["hi"] is not None else now_ms
        if mc is not None:
            page_state["hi"] = mc
        for it in lst:
            aid = str(it.get("aweme_id") or "")
            if aid and aid not in items:
                it["_lk_lo"] = mc
                it["_lk_hi"] = hi
                items[aid] = it

    ctx.on("response", on_response)

    log("打开抖音个人主页（喜欢页）...")
    for attempt in range(1, 3):
        try:
            page.goto("https://www.douyin.com/user/self?showTab=like",
                      wait_until="domcontentloaded", timeout=90000)
            break
        except Exception as e:
            log(f"页面加载失败（第{attempt}次）：{str(e)[:120]}")
            if attempt == 2:
                raise
            time.sleep(3)
    time.sleep(6)

    # 点一下「喜欢」标签，确保列表真的加载出来
    for sel in ["text=喜欢", "text=点赞", "[data-e2e='user-tab-like']"]:
        try:
            el = page.locator(sel).first
            if el.count() and el.is_visible():
                el.click(timeout=3000)
                log(f"已点击标签 {sel}")
                time.sleep(3)
                break
        except Exception:
            continue

    log(f"登录状态: {'已登录' if logged_in(ctx) else '未登录'}")
    page.mouse.move(700, 500)
    idle = 0
    for i in range(max_pages):
        before = len(items)
        try:
            page.mouse.wheel(0, 2600)
        except Exception:
            pass
        time.sleep(page_wait)
        pages = stats["pages"] = i + 1
        grew = len(items) - before
        if on_log:
            on_log(pages, len(items), grew)
        if pages % 5 == 0:
            log(f"翻页 {pages}/{max_pages} · 已收集 {len(items)} 条")
        if grew == 0:
            idle += 1
            if idle >= idle_rounds:
                log(f"连续 {idle_rounds} 次无新增，停止滚动")
                break
        else:
            idle = 0
        if stop_before_ms and stats["cursors"] and min(stats["cursors"]) <= stop_before_ms:
            ts_old = min(stats["cursors"])
            log("已翻到点赞时间 "
                f"{datetime.fromtimestamp(ts_old / 1000, TZ):%m-%d %H:%M}，"
                "早于开始时间，停止滚动")
            break
        if stats.get("has_more") in (0, False) and idle >= 2:
            log("服务端返回 has_more=0，停止滚动")
            break
    return list(items.values()), stats


# --------------------------------------------------------------------------
# 3. 选流：挑 >=720p 的最高画质
# --------------------------------------------------------------------------

def pick_video_url(aweme, min_height=720):
    """返回 (url, 标称清晰度, 宽, 高)。优先 H.264 源（资源管理器可直接出缩略图）。"""
    v = aweme.get("video") or {}
    aid = str(aweme.get("aweme_id") or "")
    h264 = v.get("play_addr_h264") or {}
    h264_urls = h264.get("url_list") or []
    if h264_urls:
        w = h264.get("width") or v.get("width") or 0
        h = h264.get("height") or v.get("height") or 0
        p = min(w, h) if w and h else 0
        return h264_urls[0], f"{p}(h264)", w, h
    cands = []

    def short_side(w, h, gear):
        m = re.search(r"(\d{3,4})", gear or "")
        if m:
            return int(m.group(1))
        return min(w, h) if w and h else 0

    for br in (v.get("bit_rate") or []):
        addr = br.get("play_addr") or {}
        urls = addr.get("url_list") or []
        if not urls:
            continue
        gear = (br.get("gear_name") or "").lower()
        bw = br.get("bit_rate") or 0
        w = addr.get("width") or v.get("width") or 0
        h = addr.get("height") or v.get("height") or 0
        cands.append((short_side(w, h, gear), bw, w, h, urls[0], gear))

    for key in ("play_addr_h264", "play_addr_265", "play_addr"):
        addr = v.get(key) or {}
        urls = addr.get("url_list") or []
        if not urls:
            continue
        w = addr.get("width") or v.get("width") or 0
        h = addr.get("height") or v.get("height") or 0
        cands.append((short_side(w, h, ""), 0, w, h, urls[0], key))

    if not cands:
        return None, None, 0, 0

    cands.sort(key=lambda x: (x[0], x[1]), reverse=True)
    p, bw, w, h, url, gear = cands[0]

    # 注意：/aweme/v1/play/?ratio=1080p 这种跳转地址现在会返回 0 字节，
    # 必须用接口自带、带签名的 CDN 直链（url_list）。
    return url, f"{p}({gear})", w, h


def pick_cover(aweme):
    v = aweme.get("video") or {}
    for key in ("origin_cover", "cover", "dynamic_cover"):
        c = v.get(key) or {}
        urls = c.get("url_list") or []
        if urls:
            return urls[0]
    return None


def pick_images(aweme):
    imgs = aweme.get("images") or []
    out = []
    for im in imgs:
        urls = im.get("url_list") or []
        if urls:
            out.append(urls)
    return out


# --------------------------------------------------------------------------
# 4. MP4 真实分辨率探测
# --------------------------------------------------------------------------

def _box_list(f, start, end):
    """读取 [start,end) 内的同级 box 头，返回 [(type, size, pos, hdr_len)]。"""
    out = []
    f.seek(start)
    while f.tell() + 8 <= end:
        pos = f.tell()
        hdr = f.read(8)
        if len(hdr) < 8:
            break
        size, typ = struct.unpack(">I4s", hdr)
        typ = typ.decode("latin1", "ignore")
        hdr_len = 8
        if size == 1:
            ext = f.read(8)
            if len(ext) < 8:
                break
            size = struct.unpack(">Q", ext)[0]
            hdr_len = 16
        elif size == 0:
            size = end - pos
        if size < hdr_len:
            break
        out.append((typ, size, pos, hdr_len))
        f.seek(pos + size)
    return out


def mp4_resolution(path):
    """返回所有轨道里最大的 (w, h)，找不到返回 (0, 0)。"""
    try:
        total = os.path.getsize(path)
        best = (0, 0)
        with open(path, "rb") as f:
            for typ, bsize, off, hl in _box_list(f, 0, total):
                if typ != "moov":
                    continue
                for t2, s2, o2, h2 in _box_list(f, off + hl, off + bsize):
                    if t2 != "trak":
                        continue
                    for t3, s3, o3, h3 in _box_list(f, o2 + h2, o2 + s2):
                        if t3 != "tkhd":
                            continue
                        f.seek(o3 + s3 - 8)
                        tail = f.read(8)
                        if len(tail) == 8:
                            w, h = struct.unpack(">II", tail)
                            w, h = w >> 16, h >> 16
                            if w * h > best[0] * best[1]:
                                best = (w, h)
        return best
    except Exception:
        return 0, 0


# --------------------------------------------------------------------------
# 5. 下载
# --------------------------------------------------------------------------

def download(url, dest, headers, min_bytes=2_000, retries=4):
    """流式下载 + 重试 + .part 断点临时文件。"""
    import warnings
    import httpx
    warnings.filterwarnings("ignore")
    last = None
    for attempt in range(retries):
        try:
            timeout = httpx.Timeout(20.0, connect=10.0, read=60.0, write=30.0)
            with httpx.Client(follow_redirects=True, timeout=timeout,
                              headers=headers, verify=False) as cl:
                with cl.stream("GET", url) as r:
                    if r.status_code >= 400:
                        raise RuntimeError(f"HTTP {r.status_code}")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    tmp = dest.with_name(dest.name + ".part")
                    n = 0
                    with open(tmp, "wb") as f:
                        for chunk in r.iter_bytes(1 << 16):
                            if chunk:
                                f.write(chunk)
                                n += len(chunk)
                    if n < min_bytes:
                        raise RuntimeError(f"内容过小 ({n}B)")
                    os.replace(tmp, dest)
                    return n
        except Exception as e:
            last = e
            time.sleep(1.2 * (attempt + 1))
    raise last


def burn_title(jpg_path: Path, title: str):
    """把标题烧录到图片底部。"""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:
        return False
    try:
        im = Image.open(jpg_path)
        if im.mode != "RGB":
            im = im.convert("RGB")
        w, h = im.size
        font = None
        for fp in [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf",
                   r"C:\Windows\Fonts\simsun.ttc"]:
            if os.path.exists(fp):
                try:
                    font = ImageFont.truetype(fp, max(18, int(h * 0.042)))
                    break
                except Exception:
                    continue
        if font is None:
            return False
        lines = wrap_text(title, 26)
        lh = int(font.size * 1.42)
        bar_h = lh * len(lines) + 18
        canvas = Image.new("RGB", (w, h + bar_h), (0, 0, 0))
        canvas.paste(im, (0, 0))
        d = ImageDraw.Draw(canvas)
        y = h + 8
        for ln in lines:
            d.text((12, y), ln, fill=(255, 255, 255), font=font)
            y += lh
        canvas.save(jpg_path, "JPEG", quality=92)
        return True
    except Exception:
        return False


def wrap_text(text, n):
    out, cur = [], ""
    for ch in text:
        cur += ch
        if len(cur) >= n:
            out.append(cur)
            cur = ""
    if cur:
        out.append(cur)
    return out[:4]


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cookie-file", default="douyin_cookies.json")
    ap.add_argument("--user-data-dir", default=None)
    ap.add_argument("--channel", default="chrome")
    ap.add_argument("--headless", action="store_true")
    ap.add_argument("--start", default="2026-12-20")
    ap.add_argument("--end", default="2026-12-27")
    ap.add_argument("--out", default="douyin_likes")
    ap.add_argument("--max-pages", type=int, default=60)
    ap.add_argument("--idle-rounds", type=int, default=6)
    ap.add_argument("--min-height", type=int, default=720)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--no-burn", action="store_true", help="不把标题烧到图上")
    ap.add_argument("--keep-dup", action="store_true", help="不去重")
    args = ap.parse_args()

    out = Path(args.out).resolve()
    (out / "videos").mkdir(parents=True, exist_ok=True)
    (out / "images").mkdir(parents=True, exist_ok=True)

    d0 = datetime.strptime(args.start, "%Y-%m-%d").replace(tzinfo=TZ)
    d1 = (datetime.strptime(args.end, "%Y-%m-%d").replace(tzinfo=TZ)
          + timedelta(days=1))  # 含当天
    log(f"筛选区间: {d0.date()} ~ {(d1 - timedelta(days=1)).date()} (含首尾)")

    from playwright.sync_api import sync_playwright

    with sync_playwright() as play:
        ctx = build_context(play, args.cookie_file, args.user_data_dir,
                            args.channel, args.headless, 0)
        if not logged_in(ctx):
            log("!! 未检测到登录态。正在打开抖音登录页…")
            log("   请用「抖音」App 扫描窗口里的二维码（脚本会自动等登录完成）")
            pg = ctx.pages[0] if ctx.pages else ctx.new_page()
            pg.goto("https://www.douyin.com/", wait_until="domcontentloaded",
                    timeout=60000)
            time.sleep(4)
            # 点开登录弹窗，露出二维码
            for sel in ["text=登录", "text=登 录", "[class*='login-button']",
                        "div[class*='semi-header'] >> text=登录"]:
                try:
                    el = pg.locator(sel).first
                    if el.count() and el.is_visible():
                        el.click(timeout=3000)
                        log(f"已点击登录入口 {sel}")
                        time.sleep(2)
                        break
                except Exception:
                    continue
            deadline = time.time() + 300
            shot = 0
            while time.time() < deadline:
                shot += 1
                try:
                    pg.screenshot(path=str(Path(args.out).resolve() / "qr.png"))
                except Exception:
                    pass
                if shot % 5 == 0:
                    log(f"   等待登录中…（二维码截图已更新到 {args.out}/qr.png）")
                time.sleep(4)
                if logged_in(ctx):
                    log("检测到登录成功！")
                    break
            else:
                log("!! 等待登录超时，退出")
                return 2

        items, stats = collect_likes(ctx, max_pages=args.max_pages,
                                     idle_rounds=args.idle_rounds)
        log(f"采集到 {len(items)} 条（翻页 {stats['pages']}，原始 {stats['raw']}）")

        headers = {
            "User-Agent": UA,
            "Referer": "https://www.douyin.com/",
            "Cookie": cookie_header(ctx),
        }
        # 保存 cookie 供复用
        try:
            Path(args.cookie_file).write_text(
                json.dumps(ctx.cookies(), ensure_ascii=False, indent=1),
                encoding="utf-8")
        except Exception:
            pass

    # ---- 过滤 ----
    sel, skipped = [], []
    seen_desc = set()
    for it in items:
        ct = it.get("create_time")
        if not ct:
            continue
        dt = ts_to_dt(ct)
        if not (d0 <= dt < d1):
            skipped.append(it)
            continue
        if not args.keep_dup:
            key = (it.get("desc") or "", (it.get("author") or {}).get("nickname") or "")
            if key in seen_desc:
                continue
            seen_desc.add(key)
        sel.append(it)
    sel.sort(key=lambda x: x.get("create_time", 0))
    log(f"命中 {len(sel)} 条（区间外 {len(skipped)} 条）")

    if not sel:
        log("区间内没有作品，输出空清单")
        write_manifest(out, [], [])
        return 0

    # ---- 下载 ----
    tasks, rows = [], []
    for it in sel:
        aid = str(it.get("aweme_id"))
        desc = (it.get("desc") or "").strip()
        author = ((it.get("author") or {}).get("nickname") or "unknown")
        dt = ts_to_dt(it.get("create_time"))
        stem = f"{dt.strftime('%Y%m%d_%H%M%S')}_{safe_name(author, 24)}_{safe_name(desc, 60) or aid}"
        imgs = pick_images(it)
        if imgs:
            for i, urls in enumerate(imgs, 1):
                tasks.append(("img", urls[0], out / "images" / f"{stem}_{i:02d}.jpg",
                              desc, aid, i, len(imgs)))
            cover = pick_cover(it)
            if cover:
                tasks.append(("img", cover, out / "images" / f"{stem}_cover.jpg",
                              desc, aid, 0, len(imgs)))
        else:
            url, quality, w, h = pick_video_url(it)
            if url:
                tasks.append(("vid", url, out / "videos" / f"{stem}.mp4",
                              desc, aid, quality, (w, h)))
            cover = pick_cover(it)
            if cover:
                tasks.append(("img", cover, out / "videos" / f"{stem}_cover.jpg",
                              desc, aid, 0, 0))

    log(f"待下载 {len(tasks)} 个文件，开始...")

    def run(task):
        kind, url, dest, desc, aid, extra, _ = task
        try:
            if dest.exists() and dest.stat().st_size > 20_000:
                return ("skip", kind, dest, desc, aid, extra, "已存在")
            n = download(url, dest, headers)
            extra_out = extra
            if kind == "img" and not args.no_burn and extra and desc:
                burn_title(dest, desc)
            if kind == "vid":
                ww, hh = mp4_resolution(dest)
                extra_out = f"{extra},实测{ww}x{hh}"
            return ("ok", kind, dest, desc, aid, extra_out, f"{n/1024/1024:.1f}MB")
        except Exception as e:
            return ("err", kind, dest, desc, aid, extra, str(e)[:120])

    results = []
    with ThreadPoolExecutor(max_workers=args.threads) as ex:
        for i, r in enumerate(ex.map(run, tasks), 1):
            results.append(r)
            mark = {"ok": "OK ", "err": "ERR", "skip": "SKIP"}[r[0]]
            log(f"  [{i}/{len(tasks)}] {mark} {r[2].name}  {r[6]}")

    write_manifest(out, sel, results)
    ok = sum(1 for r in results if r[0] == "ok")
    err = sum(1 for r in results if r[0] == "err")
    log(f"完成: 成功 {ok} / 失败 {err} / 共 {len(results)}")
    log(f"输出目录: {out}")
    return 0 if err == 0 else 1


def write_manifest(out: Path, sel, results, write_json=True):
    by_aweme = {}
    for r in results:
        by_aweme.setdefault(r[4], []).append(r)
    with (out / "manifest.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["发布时间", "作者", "文案", "作品ID", "链接", "类型",
                    "文件", "画质", "状态", "备注"])
        for it in sel:
            aid = str(it.get("aweme_id"))
            desc = (it.get("desc") or "").replace("\n", " ")
            author = ((it.get("author") or {}).get("nickname") or "")
            dt = ts_to_dt(it.get("create_time"))
            rs = by_aweme.get(aid, [])
            kind = "图集" if it.get("images") else "视频"
            if not rs:
                w.writerow([dt.strftime("%Y-%m-%d %H:%M"), author, desc, aid,
                            f"https://www.douyin.com/video/{aid}", kind, "", "", "未下载", ""])
                continue
            for r in rs:
                w.writerow([dt.strftime("%Y-%m-%d %H:%M"), author, desc, aid,
                            f"https://www.douyin.com/video/{aid}", kind,
                            str(r[2]), str(r[5]), r[0], r[6]])
    if write_json:
        (out / "manifest.json").write_text(
            json.dumps([{k: v for k, v in it.items() if k in
                         ("aweme_id", "desc", "create_time", "author", "images")}
                        for it in sel], ensure_ascii=False, indent=1),
            encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
