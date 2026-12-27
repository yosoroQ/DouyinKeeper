#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""演示：下载抖音「消息」里某个群聊在指定时间范围内的分享视频/图文。

用法:
  python douyin_msg_demo.py --group "青年大学习" --start 2026-12-21 --end 2026-12-27 \
      --out "C:\\Users\\yo\\Desktop\\code\\消息_青年大学习_2026-12-21_2026-12-27"
"""
import argparse
import csv
import io
import json
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from playwright.sync_api import sync_playwright

WS = Path(__file__).resolve().parent
sys.path.insert(0, str(WS))
from douyin_likes import UA, pick_video_url, pick_cover, burn_title, safe_name
from douyin_run import _download, _fetch_bytes, _to_jpeg_bytes, _embed_cover_bytes, _has_covr
from msg_proto import parse_messages


def log(*a):
    print(f"[{datetime.now():%H:%M:%S}]", *a, flush=True)


def collect_bodies(page, group, start_ts, max_scrolls=70):
    """打开私信面板 -> 点进群聊 -> 向上滚动加载历史，返回所有 get_by_conversation 响应体。"""
    bodies = []
    page.on("response", lambda r: _body_cb(r, bodies))

    page.goto("https://www.douyin.com/", wait_until="domcontentloaded", timeout=60000)
    time.sleep(5)
    c = page.evaluate("""() => {
      const all = [...document.querySelectorAll('*')];
      const arr = all.filter(e => (e.innerText||'').trim() === '消息').map(e => {
        const r = e.getBoundingClientRect();
        return {x: r.x + r.width/2, y: r.y + r.height/2};
      }).filter(z => z.y < 80 && z.x > 1000);
      return arr.length ? arr[0] : null;
    }""")
    if not c:
        raise RuntimeError("找不到消息入口")
    page.mouse.click(c["x"], c["y"])
    time.sleep(7)

    rect = None
    for attempt in range(20):
        rect = page.evaluate(
            """(g) => {
              const items = [...document.querySelectorAll('[class*="conversationConversationItem"]')];
              const hit = items.find(e => (e.innerText||'').includes(g));
              if (!hit) return null;
              const r = hit.getBoundingClientRect();
              return {x: r.x + r.width/2, y: r.y + r.height/2};
            }""", group)
        if rect:
            break
        time.sleep(1.5)
        if attempt == 5:
            # 列表可能没显示完，滚动一下会话列表
            try:
                page.mouse.move(1250, 500)
                page.mouse.wheel(0, 600)
            except Exception:
                pass
    if not rect:
        names = page.evaluate(
            """() => [...document.querySelectorAll('[class*="conversationConversationItem"]')]
                    .map(e => (e.innerText||'').split('\\n')[0].slice(0,20)).slice(0, 30)""")
        raise RuntimeError(f"会话列表里找不到群聊：{group}；当前列表: {names}")
    page.mouse.click(rect["x"], rect["y"])
    time.sleep(8)

    page.mouse.move(1240, 400)
    oldest = None
    idle = 0
    for i in range(max_scrolls):
        n0 = len(bodies)
        try:
            page.mouse.wheel(0, -2000)
        except Exception:
            pass
        time.sleep(1.2)
        if len(bodies) > n0:
            idle = 0
            msgs = []
            for b in bodies[n0:]:
                msgs += parse_messages(b)
            ts = [m["ts"] for m in msgs if m.get("ts")]
            if ts:
                oldest = min(oldest, min(ts)) if oldest else min(ts)
            log(f"  滚动 {i+1}: 加载 {len(msgs)} 条，最早到 {datetime.fromtimestamp(oldest/1000):%m-%d %H:%M}")
            if oldest <= start_ts:
                break
        else:
            idle += 1
            if idle >= 12:
                log("  连续无新消息，停止滚动")
                break
    return bodies


def _body_cb(resp, bodies):
    u = resp.url
    if "imapi.douyin.com" in u and "get_by_conversation" in u:
        try:
            bodies.append(resp.body())
        except Exception:
            pass


def msg_item(content):
    """从消息 content JSON 里取共享作品 id + 标题。"""
    if not isinstance(content, dict):
        return None, ""
    aid = content.get("itemId") or (content.get("aweme_info") or {}).get("item_id") or content.get("item_id")
    title = (content.get("content_title") or content.get("description")
             or (content.get("aweme_info") or {}).get("description") or "")
    return (str(aid) if aid else None), title


def fetch_detail(page, aid):
    """打开视频/图文页并拿到详情。返回 (aweme_detail, is_note, img_urls)。

    注意：有些视频页在加载时就会自己发 aweme/detail 请求，点视频反而不会发；
    所以先包住 goto 抓响应，抓不到再尝试点击视频。
    """
    for attempt in range(1):
        # 1) 页面加载时的 detail 请求
        try:
            with page.expect_response(lambda r: "/aweme/detail/" in r.url, timeout=2500) as ri:
                page.goto(f"https://www.douyin.com/video/{aid}",
                          wait_until="domcontentloaded", timeout=60000)
            data = ri.value.json().get("aweme_detail") or {}
            if data:
                if data.get("images"):
                    urls = []
                    for im in data["images"]:
                        u = (im.get("url_list") or [""])[0]
                        if u:
                            urls.append(u)
                    return None, True, urls
                return data, False, []
        except Exception:
            pass

        # 2) 图文页：从 DOM 取大图
        try:
            time.sleep(0.8)
            if "/note/" in page.url:
                imgs = None
                for _ in range(8):
                    try:
                        imgs = page.evaluate("""() => {
                          return [...document.querySelectorAll('img')]
                            .filter(i => (i.naturalWidth||0) >= 600 && (i.src||'').includes('douyinpic.com'))
                            .map(i => i.src);
                        }""")
                        break
                    except Exception:
                        time.sleep(2)
                if imgs:
                    seen, out = set(), []
                    for u in imgs:
                        if u not in seen:
                            seen.add(u)
                            out.append(u)
                    return None, True, out
                return None, True, []
        except Exception:
            pass

        # 3) 点击视频再抓一次
        try:
            try:
                page.wait_for_selector("video", timeout=4000)
            except Exception:
                pass
            time.sleep(0.4)
            with page.expect_response(lambda r: "/aweme/detail/" in r.url, timeout=4000) as ri2:
                page.locator("video").first.click(timeout=2500)
            data = ri2.value.json().get("aweme_detail") or {}
            if data:
                if data.get("images"):
                    urls = []
                    for im in data["images"]:
                        u = (im.get("url_list") or [""])[0]
                        if u:
                            urls.append(u)
                    return None, True, urls
                return data, False, []
        except Exception as e:
            log(f"    detail 失败({aid}) 尝试{attempt+1}: {str(e)[:80]}")
        # 4) 兜底：页面没有 video 但有大图 -> 当图文处理
        try:
            if page.locator("video").count() == 0:
                imgs = page.evaluate("""() => {
                  return [...document.querySelectorAll('img')]
                    .filter(i => (i.naturalWidth||0) >= 600 && (i.src||'').includes('douyinpic.com'))
                    .map(i => i.src);
                }""")
                if imgs:
                    seen, out2 = set(), []
                    for u in imgs:
                        if u not in seen:
                            seen.add(u)
                            out2.append(u)
                    return None, True, out2
        except Exception:
            pass
        time.sleep(0.8)
    return None, False, []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", default="青年大学习")
    ap.add_argument("--start", default="2026-12-21")
    ap.add_argument("--end", default="2026-12-27")
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-scrolls", type=int, default=70)
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--shards", type=int, default=1)
    ap.add_argument("--profile-dir", default="")
    args = ap.parse_args()

    out = Path(args.out)
    (out / "videos").mkdir(parents=True, exist_ok=True)
    (out / "images").mkdir(parents=True, exist_ok=True)

    start = datetime.strptime(args.start, "%Y-%m-%d")
    end = datetime.strptime(args.end, "%Y-%m-%d") + timedelta(days=1)
    start_ts, end_ts = start.timestamp() * 1000, end.timestamp() * 1000

    with sync_playwright() as p:
        prof = args.profile_dir or str(WS / "chrome_profile_login")
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=prof, channel="chrome",
            headless=False, viewport={"width": 1440, "height": 900},
            args=["--disable-blink-features=AutomationControlled", "--no-first-run",
                  "--no-default-browser-check"])
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        if args.profile_dir:
            try:
                cj = json.loads((WS / "douyin_cookies.json").read_text(encoding="utf-8"))
                cookies = []
                for c in cj:
                    cookies.append({
                        "name": c["name"], "value": c["value"],
                        "domain": c.get("domain") or ".douyin.com",
                        "path": c.get("path") or "/",
                        "secure": bool(c.get("secure", True)),
                        "httpOnly": bool(c.get("httpOnly", False)),
                        "sameSite": c.get("sameSite") or "Lax",
                        **({"expires": int(c["expires"])} if c.get("expires") else {}),
                    })
                ctx.add_cookies(cookies)
                log(f"已注入 cookie {len(cookies)} 条")
            except Exception as e:
                log("注入 cookie 失败:", str(e)[:80])

        log(f"打开群聊「{args.group}」并向上加载历史…")
        bodies = collect_bodies(page, args.group, start_ts, args.max_scrolls)
        log(f"共抓到 {len(bodies)} 个消息响应")

        seen, msgs = set(), []
        for b in bodies:
            for m in parse_messages(b):
                mid = m.get("msg_id")
                if mid and mid not in seen:
                    seen.add(mid)
                    msgs.append(m)
        log(f"去重后 {len(msgs)} 条消息")

        items = {}
        for m in msgs:
            ts = m.get("ts")
            if not ts or ts < start_ts or ts >= end_ts:
                continue
            aid, title = msg_item(m.get("content"))
            if not aid:
                continue
            if aid not in items or ts < items[aid]["ts"]:
                items[aid] = {"aid": aid, "ts": ts, "title": title}
        log(f"区间内分享作品（去重）: {len(items)}")

        headers = {"User-Agent": UA, "Referer": "https://www.douyin.com/"}
        ck = ctx.cookies()
        headers["Cookie"] = "; ".join(f"{c['name']}={c['value']}" for c in ck)

        rows = []
        ok_v = ok_i = fail = 0
        ordered = sorted(items.items(), key=lambda kv: kv[1]["ts"])
        ordered = [kv for i, kv in enumerate(ordered) if i % args.shards == args.shard]
        log(f"本分片处理 {len(ordered)} 个作品（shard {args.shard}/{args.shards}）")
        for idx, (aid, it) in enumerate(ordered, 1):
            dt = datetime.fromtimestamp(it["ts"] / 1000)
            title = (it["title"] or "").strip()
            stem = f"{dt.strftime('%Y%m%d_%H%M%S')}_{safe_name(title, 50) or aid}"
            log(f"[{idx}/{len(ordered)}] {dt:%m-%d %H:%M} {aid} {title[:40]}")

            existing = (list((out / "videos").glob(stem + "*.mp4"))
                        + list((out / "images").glob(stem + "_*.jpg")))
            if existing:
                if any(p.suffix == ".mp4" for p in existing):
                    ok_v += 1
                    rows.append([dt.strftime("%Y-%m-%d %H:%M"), "视频", aid, title, "已存在", f"videos/{existing[0].name}"])
                else:
                    ok_i += 1
                    rows.append([dt.strftime("%Y-%m-%d %H:%M"), "图文", aid, title, "已存在", f"images/{existing[0].name}"])
                continue

            detail, is_note, img_urls = fetch_detail(page, aid)

            if is_note:
                if not img_urls:
                    fail += 1
                    rows.append([dt.strftime("%Y-%m-%d %H:%M"), "图文", aid, title, "失败(无图)", ""])
                    log("    图文无图，跳过")
                    continue
                saved = 0
                for i, u in enumerate(img_urls, 1):
                    dest = out / "images" / f"{stem}_{i:02d}.jpg"
                    try:
                        data = _fetch_bytes(u, headers, 3)
                        data = _to_jpeg_bytes(data)
                        dest.write_bytes(data)
                        if title:
                            burn_title(dest, title)
                        saved += 1
                    except Exception as e:
                        log(f"    图片失败: {str(e)[:60]}")
                ok_i += 1
                rows.append([dt.strftime("%Y-%m-%d %H:%M"), "图文", aid, title, "完成", f"images/{stem}_*.jpg ({saved})"])
                continue

            if not detail:
                fail += 1
                rows.append([dt.strftime("%Y-%m-%d %H:%M"), "视频", aid, title, "失败(详情)", ""])
                log("    详情失败")
                continue

            url, quality, w, h = pick_video_url(detail)
            if not url:
                fail += 1
                rows.append([dt.strftime("%Y-%m-%d %H:%M"), "视频", aid, title, "失败(无地址)", ""])
                log("    无视频地址")
                continue
            dest = out / "videos" / f"{stem}.mp4"
            try:
                for attempt in range(3):
                    try:
                        _download(url, dest, headers, retries=3)
                        break
                    except Exception as e:
                        if attempt == 2:
                            raise
                        time.sleep(2)
                cover = pick_cover(detail)
                if cover and not _has_covr(dest):
                    try:
                        cb = _to_jpeg_bytes(_fetch_bytes(cover, headers, 3))
                        if cb:
                            _embed_cover_bytes(dest, cb)
                    except Exception:
                        pass
                ok_v += 1
                rows.append([dt.strftime("%Y-%m-%d %H:%M"), "视频", aid, title, "完成", f"videos/{dest.name} ({quality})"])
                log(f"    OK {dest.stat().st_size/1048576:.1f}MB")
            except Exception as e:
                fail += 1
                rows.append([dt.strftime("%Y-%m-%d %H:%M"), "视频", aid, title, "失败", str(e)[:80]])
                log(f"    下载失败: {str(e)[:80]}")

        suffix = f"_shard{args.shard}" if args.shards > 1 else ""
        with (out / f"manifest{suffix}.csv").open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["消息时间", "类型", "作品ID", "标题", "状态", "文件"])
            w.writerows(rows)
        summary = [
            f"群聊: {args.group}",
            f"时间范围: {args.start} ~ {args.end}",
            f"区间内分享作品: {len(items)}",
            f"本分片: shard {args.shard}/{args.shards} 共 {len(ordered)} 个",
            f"视频成功: {ok_v}  图文成功: {ok_i}  失败: {fail}",
        ]
        (out / f"summary{suffix}.txt").write_text("\n".join(summary), encoding="utf-8")
        log("完成: " + " / ".join(summary))
        ctx.close()


if __name__ == "__main__":
    main()
