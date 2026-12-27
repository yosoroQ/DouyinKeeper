#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 <视频>_cover.jpg 嵌入同名 mp4 内部（iTunes 风格 covr），成功后删除 jpg。

用法: python embed_covers.py --dir "D:\\愿虹光永驻天空\\douyin_likes"
"""
import argparse
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))


def to_jpeg(data):
    if data[:3] == b"\xff\xd8\xff":
        return data
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    if im.mode != "RGB":
        im = im.convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--keep-jpg", action="store_true", help="嵌入后保留 jpg")
    args = ap.parse_args()
    from mutagen.mp4 import MP4, MP4Cover

    d = Path(args.dir)
    jpgs = sorted(d.rglob("*_cover.jpg"))
    print(f"目录: {d}  封面 jpg: {len(jpgs)}")
    ok = fail = 0
    for i, jpg in enumerate(jpgs, 1):
        stem = jpg.name[:-len("_cover.jpg")]
        mp4 = jpg.with_name(stem + ".mp4")
        if not mp4.exists():
            print(f"[{i}/{len(jpgs)}] 跳过（找不到视频）: {jpg.name[:60]}")
            fail += 1
            continue
        try:
            data = to_jpeg(jpg.read_bytes())
            f = MP4(str(mp4))
            f["covr"] = [MP4Cover(data, MP4Cover.FORMAT_JPEG)]
            f.save()
            f2 = MP4(str(mp4))
            if not (f2.tags and f2.tags.get("covr")):
                raise RuntimeError("重新读取时 covr 不存在")
            ok += 1
            if not args.keep_jpg:
                jpg.unlink()
            if i % 20 == 0 or i <= 3:
                print(f"[{i}/{len(jpgs)}] OK {mp4.name[:60]}")
        except Exception as e:
            fail += 1
            print(f"[{i}/{len(jpgs)}] ERR {mp4.name[:50]}: {type(e).__name__}: {e}")
    print(f"完成：成功嵌入 {ok} / 失败 {fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
