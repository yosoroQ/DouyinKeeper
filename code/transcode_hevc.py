#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 HEVC (hvc1/hev1) 的 mp4 转码成 H.264，保留内嵌封面。

用法: python transcode_hevc.py --dir "D:\\愿虹光永驻天空\\douyin_likes"
"""
import argparse
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

LOCK = threading.Lock()


def log(*a):
    with LOCK:
        print(time.strftime("[%H:%M:%S]"), *a, flush=True)


def get_codec(path):
    try:
        head = path.open("rb").read(4 * 1024 * 1024)
    except Exception:
        return "?"
    for cc in (b"hvc1", b"hev1"):
        if cc in head:
            return "hevc"
    for cc in (b"avc1", b"avc3"):
        if cc in head:
            return "avc"
    for cc in (b"av01",):
        if cc in head:
            return "av1"
    return "?"


def get_covr(path):
    try:
        from mutagen.mp4 import MP4
        t = MP4(str(path)).tags
        if t and t.get("covr"):
            return bytes(t["covr"][0])
    except Exception:
        pass
    return None


def put_covr(path, data):
    from mutagen.mp4 import MP4, MP4Cover
    f = MP4(str(path))
    f["covr"] = [MP4Cover(data, MP4Cover.FORMAT_JPEG)]
    f.save()


def transcode_one(mp4, ffmpeg, crf="20", preset="veryfast", vcodec="h264_nvenc"):
    covr = get_covr(mp4)
    tmp = mp4.with_name(mp4.stem + ".__h264.mp4")
    if tmp.exists():
        tmp.unlink()

    def build(codec):
        if codec == "h264_nvenc":
            return [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(mp4), "-map", "0:v:0", "-map", "0:a?",
                    "-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr",
                    "-cq", str(crf), "-b:v", "0",
                    "-pix_fmt", "yuv420p", "-c:a", "copy",
                    "-movflags", "+faststart", str(tmp)]
        return [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(mp4), "-map", "0:v:0", "-map", "0:a?",
                "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
                "-pix_fmt", "yuv420p", "-c:a", "copy",
                "-movflags", "+faststart", str(tmp)]

    codecs = [vcodec] if vcodec == "libx264" else [vcodec, "libx264"]
    last_err = ""
    for codec in codecs:
        if tmp.exists():
            tmp.unlink()
        r = subprocess.run(build(codec), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=3600)
        if r.returncode == 0 and tmp.exists() and tmp.stat().st_size >= 1000:
            last_err = ""
            break
        last_err = (r.stderr or "").strip()[:300] or f"ffmpeg rc={r.returncode}"
    if last_err or not tmp.exists():
        if tmp.exists():
            tmp.unlink()
        raise RuntimeError(last_err or "转码失败")
    if covr:
        put_covr(tmp, covr)
    os.replace(tmp, mp4)
    return mp4.stat().st_size


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--crf", default="20")
    ap.add_argument("--preset", default="veryfast")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--vcodec", default="h264_nvenc",
                    help="编码器：h264_nvenc（GPU，默认）或 libx264（CPU）")
    args = ap.parse_args()

    import imageio_ffmpeg, shutil
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    # 工作区内的可执行文件受沙箱限制无法写外部盘，复制到系统盘再跑
    if str(ffmpeg).lower().startswith(str(Path(__file__).parent).lower()):
        ext = Path(os.environ.get("LOCALAPPDATA", "C:/Users/Public")) / "ffmpeg_douyin.exe"
        if not ext.exists() or ext.stat().st_size != Path(ffmpeg).stat().st_size:
            shutil.copyfile(ffmpeg, ext)
        ffmpeg = str(ext)
    log("ffmpeg:", ffmpeg)

    d = Path(args.dir)
    mp4s = sorted(d.rglob("*.mp4"))
    hevc = [m for m in mp4s if get_codec(m) == "hevc"]
    hevc.sort(key=lambda m: m.stat().st_size)   # 小的先转，避免大文件卡住队列
    log(f"mp4 总数 {len(mp4s)}，HEVC {len(hevc)}")
    if args.limit:
        hevc = hevc[:args.limit]
    ok = fail = 0
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(transcode_one, m, ffmpeg, args.crf, args.preset, args.vcodec): m for m in hevc}
        for i, f in enumerate(as_completed(futs), 1):
            m = futs[f]
            try:
                f.result()
                ok += 1
                log(f"[{i}/{len(hevc)}] OK  {m.name[:60]}")
            except Exception as e:
                fail += 1
                log(f"[{i}/{len(hevc)}] ERR {m.name[:50]} :: {type(e).__name__}: {str(e)[:160]}")
    log(f"完成：成功 {ok} / 失败 {fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
