#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""续跑驱动：复用已抓列表 -> 过滤区间 -> 并发下载（重试）+ 增量清单。"""
import argparse
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path

from douyin_likes import (
    TZ, UA, build_context, logged_in, collect_likes, cookie_header,
    pick_video_url, pick_cover, pick_images, mp4_resolution, burn_title,
    safe_name, ts_to_dt, write_manifest, log,
)


def _ensure_temp():
    """当前环境里系统临时目录不可写（Playwright 会报 EPERM mkdtemp），
    统一改用工作区下的 .tmp 目录。"""
    import os
    import tempfile
    base = os.environ.get("DOUYINKEEPER_DATA_DIR")
    d = (Path(base) / "tmp") if base else (Path(__file__).parent / ".tmp")
    try:
        d.mkdir(parents=True, exist_ok=True)
        probe = d / "write_test.tmp"
        probe.write_text("x", encoding="utf-8")
        probe.unlink()
        os.environ["TEMP"] = str(d)
        os.environ["TMP"] = str(d)
        tempfile.tempdir = str(d)
    except Exception:
        pass


def build_tasks(sel, out):
    tasks = []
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
        else:
            url, quality, w, h = pick_video_url(it)
            if url:
                # 封面不落盘成 jpg，而是下载后内嵌进 mp4（iTunes 风格 covr）
                tasks.append(("vid", url, out / "videos" / f"{stem}.mp4",
                              desc, aid, quality, (w, h, pick_cover(it))))
    return tasks


def _kill_stale_chrome(profile_dir):
    """清掉上次异常退出残留的、占用本 profile 的 Chrome，避免配置被锁导致抓取失败。"""
    try:
        prof = str(profile_dir).replace("'", "''")
        ps = ("Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
              "Where-Object { $_.CommandLine -like '*" + prof + "*' } | "
              "ForEach-Object { Stop-Process -Id $_.ProcessId -Force "
              "-ErrorAction SilentlyContinue }")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       capture_output=True, timeout=20)
    except Exception:
        pass


def _scrape(args, out, items_path, headers):
    """打开浏览器抓点赞列表并写缓存；返回 False 表示等待扫码登录超时。"""
    if args.user_data_dir:
        _kill_stale_chrome(args.user_data_dir)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as play:
        ctx = build_context(play, args.cookie_file, args.user_data_dir,
                            args.channel, args.headless, 0)
        if not logged_in(ctx):
            log("!! 未检测到登录态。请在弹出的浏览器窗口里扫码登录（用抖音 App 扫）…")
            pg = ctx.pages[0] if ctx.pages else ctx.new_page()
            pg.goto("https://www.douyin.com/", wait_until="domcontentloaded",
                    timeout=60000)
            time.sleep(4)
            try:
                pg.locator("text=登录").first.click(timeout=3000)
                time.sleep(2)
            except Exception:
                pass
            deadline = time.time() + 300
            while time.time() < deadline:
                if logged_in(ctx):
                    log("登录成功，继续抓取点赞列表…")
                    break
                time.sleep(2)
            else:
                log("!! 等待登录超时（5 分钟内没有扫码登录）")
                return False
        stop_ms = int(_parse_dt(args.start).timestamp() * 1000)
        items, stats = collect_likes(ctx, max_pages=args.max_pages,
                                     idle_rounds=args.idle_rounds,
                                     stop_before_ms=stop_ms)
        log(f"采集到 {len(items)} 条（翻页 {stats['pages']}，原始 {stats['raw']}）")
        items_path.write_text(json.dumps(items, ensure_ascii=False),
                              encoding="utf-8")
        headers["Cookie"] = cookie_header(ctx)
        try:
            Path(args.cookie_file).write_text(
                json.dumps(ctx.cookies(), ensure_ascii=False, indent=1),
                encoding="utf-8")
        except Exception:
            pass
    return True


def _parse_dt(s, end_of_day=False):
    """解析时间参数：支持 YYYY-MM-DD 或 YYYY-MM-DD HH:MM[:SS]。"""
    s = (s or "").strip().replace("T", " ")
    has_time = " " in s
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(s, fmt)
        except ValueError:
            continue
        if end_of_day and not has_time:
            dt = dt.replace(hour=23, minute=59)
        return dt.replace(tzinfo=TZ)
    raise SystemExit(f"时间格式应为 YYYY-MM-DD 或 YYYY-MM-DD HH:MM，收到：{s}")


def main():
    _ensure_temp()
    ap = argparse.ArgumentParser()
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--items-file", default=None,
                    help="点赞列表缓存 JSON 路径（默认写/读 <out>/items_raw.json）")
    ap.add_argument("--selected-file", default=None,
                    help="内部使用：选中作品清单 JSON 路径（默认 <out>/selected.json）")
    ap.add_argument("--debug-files", action="store_true",
                    help="输出 manifest.json 等排查用文件")
    ap.add_argument("--cookie-file", default="douyin_cookies.json")
    ap.add_argument("--user-data-dir", default=None)
    ap.add_argument("--channel", default="chrome")
    ap.add_argument("--headless", action="store_true")
    ap.add_argument("--start", default="2026-12-20")
    ap.add_argument("--end", default="2026-12-27")
    ap.add_argument("--out", default="douyin_likes")
    ap.add_argument("--max-pages", type=int, default=60)
    ap.add_argument("--idle-rounds", type=int, default=6)
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--no-burn", action="store_true")
    ap.add_argument("--retries", type=int, default=4)
    args = ap.parse_args()

    out = Path(args.out).resolve()
    (out / "videos").mkdir(parents=True, exist_ok=True)
    (out / "images").mkdir(parents=True, exist_ok=True)

    d0 = _parse_dt(args.start)
    # 结束时间按「含该分钟」处理：结束时刻 +1 分钟后作为开区间上界
    d1 = _parse_dt(args.end, end_of_day=True) + timedelta(minutes=1)

    items_path = (Path(args.items_file).resolve() if args.items_file
                  else out / "items_raw.json")
    items_path.parent.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": UA, "Referer": "https://www.douyin.com/"}

    if args.reuse and items_path.exists():
        items = json.loads(items_path.read_text(encoding="utf-8"))
        log(f"复用已抓列表: {len(items)} 条")
        ckf = Path(args.cookie_file)
        if ckf.exists():
            ck = json.loads(ckf.read_text(encoding="utf-8"))
            headers["Cookie"] = "; ".join(f"{c['name']}={c['value']}" for c in ck)
            log(f"复用 cookie {len(ck)} 条")
    else:
        try:
            ok = _scrape(args, out, items_path, headers)
            if not ok:
                return 2
            items = json.loads(items_path.read_text(encoding="utf-8"))
        except Exception as e:
            log(f"!! 抓取点赞列表失败：{type(e).__name__}: {str(e)[:200]}")
            log("   常见原因：登录失效 / 网络不稳 / 浏览器窗口被提前关闭。")
            log("   请重试；仍失败请在“重新抓取”时用抖音 App 扫码登录。")
            return 2

    # ---- 过滤（优先按点赞时间；没有点赞时间信息的旧缓存退回发布时间）----
    d0_ms = int(d0.timestamp() * 1000)
    d1_ms = int(d1.timestamp() * 1000)
    n_like_bounds = sum(1 for it in items
                        if it.get("_lk_lo") is not None or it.get("_lk_hi") is not None)
    if n_like_bounds == 0:
        log("!! 缓存里没有点赞时间信息（旧缓存），本次按视频发布时间筛选")
    sel, skipped, seen = [], 0, set()
    for it in items:
        lo, hi = it.get("_lk_lo"), it.get("_lk_hi")
        if lo is not None or hi is not None:
            in_range = ((hi is None or int(hi) > d0_ms)
                        and (lo is None or int(lo) < d1_ms))
        else:
            ct = it.get("create_time")
            if not ct:
                continue
            in_range = d0 <= ts_to_dt(ct) < d1
        if not in_range:
            skipped += 1
            continue
        key = (it.get("desc") or "", (it.get("author") or {}).get("nickname") or "")
        if key in seen:
            continue
        seen.add(key)
        sel.append(it)
    if any(it.get("_lk_hi") is not None for it in sel):
        sel.sort(key=lambda x: int(x.get("_lk_hi") or 0), reverse=True)
    else:
        sel.sort(key=lambda x: x.get("create_time", 0))
    log(f"命中 {len(sel)} 条（区间外 {skipped} 条，"
        f"{'按点赞时间' if n_like_bounds else '按发布时间'}）")
    selected_path = (Path(args.selected_file).resolve()
                     if args.selected_file else out / "selected.json")
    selected_path.parent.mkdir(parents=True, exist_ok=True)
    selected_path.write_text(json.dumps(sel, ensure_ascii=False),
                             encoding="utf-8")

    if not sel:
        write_manifest(out, [], [], write_json=args.debug_files)
        return 0

    tasks = build_tasks(sel, out)
    log(f"待下载 {len(tasks)} 个文件（{len(sel)} 个作品），线程 {args.threads}")

    import httpx, warnings
    warnings.filterwarnings("ignore")

    def run(task):
        kind, url, dest, desc, aid, extra, _ = task
        min_size = 1500 if kind == "img" else 30000
        try:
            existed = dest.exists() and dest.stat().st_size > min_size
            if existed and kind == "vid" and "(h264)" in str(extra):
                # 旧文件若是 HEVC，而这次能拿到 H.264 原流，就重新下载替换
                codecs = _video_fourcc(dest)
                if codecs and not ({"avc1", "avc3"} & codecs):
                    existed = False
            if existed:
                state, n = "skip", dest.stat().st_size
            else:
                n = _download(url, dest, headers, args.retries)
                state = "ok"
            extra_out = extra
            if kind == "img" and not args.no_burn and extra and desc:
                burn_title(dest, desc)
            if kind == "vid":
                ww, hh = mp4_resolution(dest)
                extra_out = f"{extra},实测{ww}x{hh}"
                cover_url = _[2] if isinstance(_, (tuple, list)) and len(_) > 2 else None
                if cover_url and not _has_covr(dest):
                    try:
                        cb = _to_jpeg_bytes(_fetch_bytes(cover_url, headers, args.retries))
                        if cb and _embed_cover_bytes(dest, cb):
                            extra_out += ",已嵌封面"
                        elif cb:
                            log(f"  [警告] 封面嵌入失败: {dest.name[:60]}")
                    except Exception as ce:
                        log(f"  [警告] 封面下载失败: {type(ce).__name__}: {str(ce)[:80]}")
            note = "已存在" if state == "skip" else f"{n / 1024 / 1024:.1f}MB"
            return (state, kind, dest, desc, aid, extra_out, note)
        except Exception as e:
            return ("err", kind, dest, desc, aid, extra, f"{type(e).__name__}: {str(e)[:80]}")

    results = []
    start = time.time()
    with ThreadPoolExecutor(max_workers=args.threads) as ex:
        futs = {ex.submit(run, t): t for t in tasks}
        for i, fut in enumerate(as_completed(futs), 1):
            r = fut.result()
            results.append(r)
            mark = {"ok": "OK ", "err": "ERR", "skip": "SKIP"}[r[0]]
            log(f"[{i}/{len(tasks)}] {mark} {r[2].name[:70]}  {r[6]}")
            if i % 50 == 0:
                try:
                    write_manifest(out, sel, results, write_json=args.debug_files)
                except Exception:
                    pass
                log(f"  ...进度 {i}/{len(tasks)}  用时 {int(time.time()-start)}s")

    write_manifest(out, sel, results, write_json=args.debug_files)
    ok = sum(1 for r in results if r[0] == "ok")
    err = sum(1 for r in results if r[0] == "err")
    skip = sum(1 for r in results if r[0] == "skip")
    log(f"完成: 成功 {ok} / 跳过 {skip} / 失败 {err} / 共 {len(results)}")
    if err:
        log("失败清单:")
        for r in results:
            if r[0] == "err":
                log("  ", r[2].name[:60], "::", r[6])
    log(f"输出目录: {out}")
    return 0 if err == 0 else 1


def _download(url, dest, headers, retries=4):
    import httpx, os, time
    last = None
    for attempt in range(retries):
        try:
            timeout = httpx.Timeout(20.0, connect=10.0, read=90.0, write=30.0)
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
                    if n < 1500:
                        raise RuntimeError(f"内容过小({n}B)")
                    os.replace(tmp, dest)
                    return n
        except Exception as e:
            last = e
            time.sleep(1.5 * (attempt + 1))
    raise last


def _video_fourcc(mp4_path):
    """读 mp4 的 stsd sample entry，返回视频编码 fourcc 集合（avc1/hvc1/...）。"""
    try:
        data = Path(mp4_path).open("rb").read(4 * 1024 * 1024)
    except Exception:
        return set()
    import struct
    out = set()
    idx = 0
    while True:
        i = data.find(b"stsd", idx)
        if i < 0:
            break
        pos = i + 12
        if pos + 8 <= len(data):
            try:
                fourcc = data[pos + 4:pos + 8].decode("latin1", "ignore")
                out.add(fourcc)
            except Exception:
                pass
        idx = i + 4
    return out


def _has_covr(mp4_path):
    """MP4 里是否已经带内嵌封面。"""
    try:
        from mutagen.mp4 import MP4
        tags = MP4(str(mp4_path)).tags
        return bool(tags and tags.get("covr"))
    except Exception:
        return False


def _embed_cover_bytes(mp4_path, jpg_bytes):
    """把 JPEG 封面写入 mp4 的 moov/udta/meta/ilst/covr（不重编码、不动音视频流）。"""
    try:
        from mutagen.mp4 import MP4, MP4Cover
        f = MP4(str(mp4_path))
        f["covr"] = [MP4Cover(jpg_bytes, MP4Cover.FORMAT_JPEG)]
        f.save()
        return True
    except Exception as e:
        log(f"  [警告] 写入内嵌封面失败 {Path(mp4_path).name[:50]}: {type(e).__name__}: {str(e)[:80]}")
        return False


def _to_jpeg_bytes(data):
    """封面若不是 JPEG（如 webp），转成 JPEG 以便写入 covr。"""
    if data[:3] == b"\xff\xd8\xff":
        return data
    try:
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        if im.mode != "RGB":
            im = im.convert("RGB")
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=92)
        return buf.getvalue()
    except Exception:
        return data


def _fetch_bytes(url, headers, retries=4):
    """下载一张封面图到内存。"""
    import httpx
    import warnings
    warnings.filterwarnings("ignore")
    last = None
    for attempt in range(retries):
        try:
            with httpx.Client(follow_redirects=True, verify=False,
                              timeout=httpx.Timeout(20, read=60),
                              headers=headers) as cl:
                r = cl.get(url)
                if r.status_code >= 400:
                    raise RuntimeError(f"HTTP {r.status_code}")
                if len(r.content) < 500:
                    raise RuntimeError(f"内容过小({len(r.content)}B)")
                return r.content
        except Exception as e:
            last = e
            time.sleep(1.0 * (attempt + 1))
    raise last


if __name__ == "__main__":
    sys.exit(main())
