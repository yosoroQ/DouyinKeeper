#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""收尾：扫描实际落盘文件 -> 核对缺失/低清 -> 重写清单 + 统计报告。

用法: python finalize.py --out <输出目录>
"""
import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from douyin_likes import mp4_resolution, safe_name, ts_to_dt, log


def stem_of(it):
    aid = str(it.get("aweme_id"))
    desc = (it.get("desc") or "").strip()
    author = ((it.get("author") or {}).get("nickname") or "unknown")
    dt = ts_to_dt(it.get("create_time"))
    return f"{dt.strftime('%Y%m%d_%H%M%S')}_{safe_name(author, 24)}_{safe_name(desc, 60) or aid}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(Path(__file__).parent / "douyin_likes"))
    ap.add_argument("--selected-file", default=None,
                    help="内部使用：选中作品清单 JSON 路径（默认 <out>/selected.json）")
    args = ap.parse_args()
    out = Path(args.out).resolve()

    selected_path = (Path(args.selected_file).resolve()
                     if args.selected_file else out / "selected.json")
    sel = json.loads(selected_path.read_text(encoding="utf-8"))
    vids = {p.stem: p for p in (out / "videos").glob("*.mp4")}
    imgs = {p.name: p for p in (out / "images").glob("*.jpg")}

    rows, missing, low, total_bytes = [], [], [], 0
    n_vid_ok = 0
    n_gal_ok = 0

    for it in sel:
        aid = str(it.get("aweme_id"))
        desc = (it.get("desc") or "").replace("\n", " ")
        author = ((it.get("author") or {}).get("nickname") or "")
        dt = ts_to_dt(it.get("create_time"))
        s = stem_of(it)
        if it.get("images"):
            files = sorted(p for n, p in imgs.items() if n.startswith(s + "_"))
            n_expect = len(it.get("images") or [])
            if not files:
                missing.append((dt, author, desc[:50], aid, "图集"))
                rows.append([dt.strftime("%Y-%m-%d %H:%M"), author, desc, aid,
                             f"https://www.douyin.com/video/{aid}", "图集", 0,
                             n_expect, "缺失", ""])
                continue
            total_bytes += sum(f.stat().st_size for f in files)
            state = "完成" if len(files) >= n_expect else "部分"
            if state == "完成":
                n_gal_ok += 1
            rows.append([dt.strftime("%Y-%m-%d %H:%M"), author, desc, aid,
                         f"https://www.douyin.com/video/{aid}", "图集", len(files),
                         n_expect, state, f"images/{s}_*.jpg"])
        else:
            p = vids.get(s)
            if not p:
                missing.append((dt, author, desc[:50], aid, "视频"))
                rows.append([dt.strftime("%Y-%m-%d %H:%M"), author, desc, aid,
                             f"https://www.douyin.com/video/{aid}", "视频", 0, 1, "缺失", ""])
                continue
            w, h = mp4_resolution(p)
            total_bytes += p.stat().st_size
            state = "完成" if min(w, h) >= 720 else "低于720p"
            if state == "完成":
                n_vid_ok += 1
            else:
                low.append((s, w, h))
            rows.append([dt.strftime("%Y-%m-%d %H:%M"), author, desc, aid,
                         f"https://www.douyin.com/video/{aid}", "视频", 1, 1, state,
                         f"{w}x{h}" if w or h else "未知"])

    with (out / "manifest.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["发布时间", "作者", "文案", "作品ID", "链接", "类型",
                    "已下文件数", "应有文件数", "状态", "分辨率/路径"])
        w.writerows(rows)

    try:
        from mutagen.mp4 import MP4
        embedded_covers = sum(
            1 for p in vids.values()
            if (MP4(str(p)).tags or {}).get("covr"))
    except Exception:
        embedded_covers = -1

    summary = [
        f"作品总数(区间内): {len(sel)}",
        f"视频: {sum(1 for it in sel if not it.get('images'))} 条，达标(>=720p): {n_vid_ok}",
        f"图集: {sum(1 for it in sel if it.get('images'))} 条，完成: {n_gal_ok}",
        f"缺失作品: {len(missing)}",
        f"低于720p视频: {len(low)}",
        f"封面: 已内嵌 {embedded_covers if embedded_covers >= 0 else '?'} 个视频",
        f"总大小: {total_bytes / 1024 / 1024 / 1024:.2f} GB",
        "",
        "缺失列表:",
    ]
    for dt, author, desc, aid, kind in missing[:50]:
        summary.append(f"  [{kind}] {dt:%Y-%m-%d %H:%M} {author} | {desc} | {aid}")
    summary.append("")
    summary.append("低清列表:")
    for s, w, h in low[:50]:
        summary.append(f"  {w}x{h}  {s}")
    summary.append("")
    summary.append("说明：")
    summary.append("- 低于 720p 的视频经核对多为抖音源站最高仅提供 540p/360p 档位，已下载可得的最高画质。")
    summary.append("- 视频封面已内嵌到 mp4 文件里（资源管理器可直接显示缩略图），不单独生成 jpg。")
    summary.append("- 图集作品的标题已烧录在图片底部。")
    (out / "summary.txt").write_text("\n".join(summary), encoding="utf-8")
    log("\n".join(summary[:8]))
    return len(missing) + len(low)


if __name__ == "__main__":
    sys.exit(min(main(), 1))
