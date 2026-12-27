#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给已有视频目录补封面图（<视频名>_cover.jpg）。

来源：同目录（或指定）的 items_raw.json 里的 video.cover / origin_cover / dynamic_cover。
用法：python backfill_covers.py --dir "D:\\愿虹光永驻天空\\douyin_likes"
"""
import argparse
import io
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from douyin_likes import UA, pick_cover, safe_name, ts_to_dt, log


def norm(s):
    s = (s or "").strip()
    s = s.replace("-默认视频", "").replace("默认视频", "")
    s = re.sub(r"\s+", "", s)
    return s.lower()


def build_index(items):
    by_stem, by_desc = {}, {}
    for it in items:
        aid = str(it.get("aweme_id"))
        desc = (it.get("desc") or "").strip()
        author = ((it.get("author") or {}).get("nickname") or "unknown")
        dt = ts_to_dt(it.get("create_time"))
        stem = f"{dt.strftime('%Y%m%d_%H%M%S')}_{safe_name(author, 24)}_{safe_name(desc, 60) or aid}"
        by_stem[stem] = it
        nd = norm(desc)
        if nd:
            by_desc.setdefault(nd, it)
    return by_stem, by_desc


def match_item(mp4: Path, by_stem, by_desc, items):
    it = by_stem.get(mp4.stem)
    if it:
        return it, "文件名"
    for k in (mp4.stem, mp4.stem.replace("-默认视频", "")):
        nk = norm(k)
        if not nk:
            continue
        if nk in by_desc:
            return by_desc[nk], "描述"
        # 包含关系（取最长匹配项更稳）
        cands = []
        for nd, item in by_desc.items():
            if len(nd) >= 6 and (nd in nk or nk in nd):
                cands.append((len(nd), item))
        if cands:
            cands.sort(key=lambda x: x[0], reverse=True)
            return cands[0][1], "描述模糊"
    return None, ""


def to_jpg_bytes(data: bytes):
    """尽量统一存成真正的 JPEG，保证资源管理器能预览。"""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        if im.mode != "RGB":
            im = im.convert("RGB")
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=92)
        return buf.getvalue(), True
    except Exception:
        return data, False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--items", default=None)
    ap.add_argument("--cookie-file",
                    default=str(Path(__file__).parent / "douyin_cookies.json"))
    ap.add_argument("--threads", type=int, default=8)
    args = ap.parse_args()

    d = Path(args.dir)
    items_file = Path(args.items) if args.items else d / "items_raw.json"
    items = json.loads(items_file.read_text(encoding="utf-8"))
    log(f"items: {len(items)}  目录: {d}")

    headers = {"User-Agent": UA, "Referer": "https://www.douyin.com/"}
    ckf = Path(args.cookie_file)
    if ckf.exists():
        ck = json.loads(ckf.read_text(encoding="utf-8"))
        headers["Cookie"] = "; ".join(f"{c['name']}={c['value']}" for c in ck)

    mp4s = sorted(d.rglob("*.mp4"))
    log(f"找到 {len(mp4s)} 个 mp4")

    by_stem, by_desc = build_index(items)

    todo, nomatch = [], []
    for m in mp4s:
        cover = m.with_name(m.stem + "_cover.jpg")
        if cover.exists() and cover.stat().st_size > 800:
            continue
        it, how = match_item(m, by_stem, by_desc, items)
        if not it:
            nomatch.append(m)
            continue
        url = pick_cover(it)
        if not url:
            nomatch.append(m)
            continue
        todo.append((m, cover, url, how))

    log(f"待补封面 {len(todo)}，无法匹配 {len(nomatch)}")
    for m in nomatch:
        log("  无法匹配:", m.name[:80])

    import httpx
    import warnings
    warnings.filterwarnings("ignore")

    def fetch(t):
        m, cover, url, how = t
        last = None
        for attempt in range(3):
            try:
                with httpx.Client(follow_redirects=True, verify=False,
                                  timeout=httpx.Timeout(20, read=60),
                                  headers=headers) as cl:
                    r = cl.get(url)
                    if r.status_code >= 400:
                        raise RuntimeError(f"HTTP {r.status_code}")
                    data = r.content
                    if len(data) < 500:
                        raise RuntimeError(f"内容过小({len(data)}B)")
                    jpg, converted = to_jpg_bytes(data)
                    cover.write_bytes(jpg)
                    return ("ok", cover.name, how, converted, len(jpg))
            except Exception as e:
                last = e
                time.sleep(1.0 * (attempt + 1))
        return ("err", cover.name, how, str(last)[:80], 0)

    ok = err = 0
    with ThreadPoolExecutor(max_workers=args.threads) as ex:
        futs = [ex.submit(fetch, t) for t in todo]
        for i, f in enumerate(as_completed(futs), 1):
            r = f.result()
            if r[0] == "ok":
                ok += 1
                if i % 20 == 0 or i <= 5:
                    log(f"[{i}/{len(todo)}] OK {r[1][:60]} ({r[2]}, {'转JPG' if r[3] else '原图'}, {r[4]//1024}KB)")
            else:
                err += 1
                log(f"[{i}/{len(todo)}] ERR {r[1][:60]} {r[3]}")
    log(f"完成：成功 {ok} / 失败 {err} / 无法匹配 {len(nomatch)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
