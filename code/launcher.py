#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DouyinKeeper 轻量启动器（PyInstaller 打包成 exe）。

exe 只负责：找到 douyin_gui.py 和 Python 解释器，然后把桌面界面启动起来。
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path


def _msg(text):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, "DouyinKeeper", 0x30)
    except Exception:
        print(text)


def _find_gui(exe_dir):
    cands = [exe_dir / "douyin_gui.py",
             exe_dir / "code" / "douyin_gui.py",
             exe_dir.parent / "code" / "douyin_gui.py",
             exe_dir.parent / "douyin_gui.py"]
    for c in cands:
        if c.exists():
            return c
    return None


def _find_python(gui_path):
    code_dir = gui_path.parent
    names = ["pythonw.exe", "python.exe"]
    for root in (code_dir, code_dir.parent):
        for nm in names:
            p = root / ".venv" / "Scripts" / nm
            if p.exists():
                return p
    for nm in names:
        w = shutil.which(nm)
        if w:
            return Path(w)
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Python"
    if local.exists():
        for d in sorted(local.glob("pythoncore-*")):
            for nm in names:
                p = d / nm
                if p.exists():
                    return p
    for base in (Path(r"C:\Program Files"), Path(r"C:\Program Files (x86)")):
        if base.exists():
            for d in sorted(base.glob("Python*")):
                for nm in names:
                    p = d / nm
                    if p.exists():
                        return p
    return None


def main():
    exe_dir = Path(sys.executable).resolve().parent
    gui = _find_gui(exe_dir)
    if not gui:
        _msg("找不到 douyin_gui.py。\n请把 DouyinKeeper.exe 放在项目根目录或 exe/ 文件夹里运行。")
        return 1
    py = _find_python(gui)
    if not py:
        _msg("找不到 Python。\n请安装 Python 3.10+ 并执行：\n  pip install -r code\\requirements.txt")
        return 1
    subprocess.Popen([str(py), str(gui)], cwd=str(gui.parent))
    return 0


if __name__ == "__main__":
    sys.exit(main())
