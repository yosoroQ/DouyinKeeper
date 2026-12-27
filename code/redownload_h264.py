#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把被转码过的视频换回抖音 H.264 原流（不重编码），保留内嵌封面。

用法: python redownload_h264.py --dir "D:\\愿虹光永驻天空\\douyin_likes" --since "2026-12-27 17:30"
"""
import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from douyin_likes import UA, pick_cover, pick_video_url, safe_name, ts_to_dt, log
from douyin_run import (_download, _fetch_bytes, _to_jpeg_bytes,
                        _embed_cover_bytes, _has_covr)


def build_index(items):
    m = {}
    for it in items:
        aid = str(it.get("aweme_id"))
        desc = (it.get("desc") or "").strip()
        author = ((it.get("author") or {}).get("nickname") or "unknown")
        dt = ts_to_dt(it.get("create_time"))
        stem = (f"{dt.strftime('%Y%m%d_%H%M%S')}_{safe_name(author, 24)}_"
                f"{safe_name(desc, 60) or aid}")
        m[stem] = it
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--items", default=str(Path(__file__).parent / "douyin_likes" / "items_raw.json"))
    ap.add_argument("--since", default="2026-12-27 17:30")
    ap.add_argument("--until", default="",
                    help="只处理修改时间早于该时刻的文件（替换后 mtime 会变新，重试不会重复）")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    d = Path(args.dir)
    items = json.loads(Path(args.items).read_text(encoding="utf-8"))
    index = build_index(items)
    since_ts = datetime.strptime(args.since, "%Y-%m-%d %H:%M").timestamp()
    until_ts = (datetime.strptime(args.until, "%Y-%m-%d %H:%M").timestamp()
                if args.until else None)

    mp4s = [m for m in sorted(d.glob("*.mp4"))
            if m.stat().st_mtime >= since_ts and ".__h264" not in m.name
            and (until_ts is None or m.stat().st_mtime < until_ts)]
    log(f"items {len(items)}，目标文件（{args.since} 之后修改的）{len(mp4s)} 个")
    if args.limit:
        mp4s = mp4s[:args.limit]

    jobs, missing = [], []
    for m in mp4s:
        it = index.get(m.stem)
        if not it:
            missing.append(m.name)
            continue
        url, q, w, h = pick_video_url(it)
        if not url:
            missing.append(m.name)
            continue
        jobs.append((m, it, url))
    log(f"可重新下载 {len(jobs)}，匹配不到 {len(missing)}")
    for n in missing[:10]:
        log("  匹配不到:", n[:80])

    if args.dry_run:
        for m, it, url in jobs[:5]:
            log(f"  {m.name[:50]} -> {url[:70]}")
        return 0

    headers = {"User-Agent": UA, "Referer": "https://www.douyin.com/"}
    ckf = Path(__file__).parent / "douyin_cookies.json"
    if ckf.exists():
        ck = json.loads(ckf.read_text(encoding="utf-8"))
        headers["Cookie"] = "; ".join(f"{c['name']}={c['value']}" for c in ck)

    def run(job):
        m, it, url = job
        try:
            before = m.stat().st_size
            _download(url, m, headers, retries=4)   # 写 .part 成功后原子替换
            cover = pick_cover(it)
            if cover and not _has_covr(m):
                cb = _to_jpeg_bytes(_fetch_bytes(cover, headers, 3))
                if cb:
                    _embed_cover_bytes(m, cb)
            after = m.stat().st_size
            return ("ok", m.name, before, after)
        except Exception as e:
            return ("err", m.name, 0, f"{type(e).__name__}: {str(e)[:100]}")

    ok = err = 0
    tb = ta = 0
    with ThreadPoolExecutor(max_workers=args.threads) as ex:
        futs = [ex.submit(run, j) for j in jobs]
        for i, f in enumerate(as_completed(futs), 1):
            r = f.result()
            if r[0] == "ok":
                ok += 1
                tb += r[2]
                ta += r[3]
                if i % 10 == 0 or i <= 3:
                    log(f"[{i}/{len(jobs)}] OK {r[1][:50]}  {r[2]/1048576:.1f}MB->{r[3]/1048576:.1f}MB")
            else:
                err += 1
                log(f"[{i}/{len(jobs)}] ERR {r[1][:50]}  {r[3]}")
    log(f"完成：成功 {ok} / 失败 {err} / 匹配不到 {len(missing)}")
    log(f"总大小 {tb/1073741824:.2f}GB -> {ta/1073741824:.2f}GB")
    return 0 if err == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
