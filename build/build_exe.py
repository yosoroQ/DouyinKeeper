#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""构建单文件 DouyinKeeper.exe。

用法（在项目根目录，使用装有构建依赖的 Python）：
    python build\\build_exe.py

产物：dist\\DouyinKeeper.exe
该 exe 内置 Python 解释器、项目源码和 playwright/httpx/Pillow/mutagen，
普通用户下载后直接双击即可，不需要安装 Python 或 pip 安装依赖。
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CODE = ROOT / "code"
DIST = ROOT / "dist"
WORK = ROOT / "build" / "_pyinstaller"
SPEC_DIR = WORK / "spec"

MODULES = [
    "playwright",
    "httpx",
    "PIL",
    "mutagen",
]


def main():
    for mod in MODULES:
        try:
            __import__(mod)
        except Exception as e:  # noqa: BLE001
            raise SystemExit(f"构建环境缺少 {mod}：{e}\n请先 pip install -r code/requirements.txt 以及 pyinstaller")
    try:
        __import__("PyInstaller")
    except Exception as e:  # noqa: BLE001
        raise SystemExit(f"构建环境缺少 PyInstaller：{e}")

    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True, exist_ok=True)
    SPEC_DIR.mkdir(parents=True, exist_ok=True)
    DIST.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--noupx",
        "--onefile", "--windowed",
        "--name", "DouyinKeeper",
        "--paths", str(CODE),
        "--collect-all", "playwright",
        "--collect-all", "mutagen",
        "--hidden-import", "douyin_gui",
        "--hidden-import", "douyin_run",
        "--hidden-import", "finalize",
        "--hidden-import", "tkinter",
        "--version-file", str(ROOT / "build" / "version_info.txt"),
        "--distpath", str(DIST),
        "--workpath", str(WORK),
        "--specpath", str(SPEC_DIR),
        str(CODE / "dk_entry.py"),
    ]
    print("运行:", " ".join(cmd), flush=True)
    subprocess.check_call(cmd, cwd=str(ROOT))

    exe = DIST / "DouyinKeeper.exe"
    if not exe.exists():
        raise SystemExit("构建失败：未生成 dist/DouyinKeeper.exe")
    size = exe.stat().st_size
    print(f"构建完成: {exe} ({size / 1024 / 1024:.1f} MB)", flush=True)


if __name__ == "__main__":
    main()
