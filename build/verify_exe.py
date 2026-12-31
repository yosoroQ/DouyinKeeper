#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对 dist\\DouyinKeeper.exe 做发布前自检。

检查项：
1. exe 内置依赖齐全，且能启动系统 Chrome；
2. GUI 能启动并正常退出；
3. exe 以 worker 模式执行「读取缓存 -> 过滤 -> 写清单 -> 收尾」全流程；
4. GUI 代码在冻结模式下复用自身 exe 启动 worker，并能实时读到文件日志；
5. 真实 GUI 流程默认只产出 manifest.csv / summary.txt，勾选调试后才产出
   run.log / manifest.json / selected.json。
"""
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "dist" / "DouyinKeeper.exe"
CODE = ROOT / "code"


def run_exe(args, timeout=240):
    return subprocess.run([str(EXE)] + args, timeout=timeout,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main():
    if not EXE.exists():
        raise SystemExit(f"未找到 {EXE}，请先运行 build\\build_exe.py")
    tmp = Path(tempfile.mkdtemp(prefix="dk-verify-"))
    results = {}

    # 1. 内置依赖 + 浏览器
    log = tmp / "selfcheck.log"
    rc = run_exe(["--worker", "selfcheck", "--log-file", str(log)]).returncode
    text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    results["selfcheck"] = {
        "exit": rc,
        "ok": rc == 0 and '"frozen": true' in text and '"browser_ok": true' in text,
    }
    print("[1] exe selfcheck:", results["selfcheck"], flush=True)

    # 2. GUI 启动
    marker = tmp / "gui.txt"
    rc2 = run_exe(["--selftest", "--selftest-file", str(marker)]).returncode
    results["gui"] = {
        "exit": rc2,
        "ok": rc2 == 0 and marker.exists()
              and marker.read_text(encoding="utf-8").strip() == "SELFTEST_OK",
    }
    print("[2] gui selftest:", results["gui"], flush=True)

    # 3. worker 全流程（空缓存放行，不访问网络）
    items = tmp / "items.json"
    items.write_text("[]", encoding="utf-8")
    out = tmp / "out_worker"
    selected = tmp / "selected_default.json"
    run_log = tmp / "worker_run.log"
    fin_log = tmp / "worker_fin.log"
    common = ["--out", str(out), "--start", "2026-12-20 00:00",
              "--end", "2026-12-27 23:59", "--threads", "2",
              "--items-file", str(items), "--cookie-file", str(tmp / "cookies.json"),
              "--selected-file", str(selected), "--reuse"]
    rc3 = run_exe(["--worker", "run", "--log-file", str(run_log)] + common).returncode
    rc4 = run_exe(["--worker", "finalize", "--log-file", str(fin_log),
                   "--out", str(out), "--selected-file", str(selected)]).returncode
    results["worker_pipeline"] = {
        "run_exit": rc3,
        "finalize_exit": rc4,
        "ok": rc3 == 0 and rc4 == 0
              and selected.exists()
              and (out / "manifest.csv").exists()
              and (out / "summary.txt").exists()
              and not (out / "selected.json").exists()
              and not (out / "manifest.json").exists()
              and not (out / "run.log").exists(),
    }
    print("[3] worker pipeline:", results["worker_pipeline"], flush=True)

    # 3b. 勾选调试文件时才输出 selected.json / manifest.json
    out_dbg = tmp / "out_debug"
    selected_dbg = out_dbg / "selected.json"
    dbg_args = ["--out", str(out_dbg), "--start", "2026-12-20 00:00",
                "--end", "2026-12-27 23:59", "--threads", "2",
                "--items-file", str(items), "--cookie-file", str(tmp / "cookies.json"),
                "--selected-file", str(selected_dbg), "--debug-files", "--reuse"]
    rc_dbg = run_exe(["--worker", "run", "--log-file", str(tmp / "worker_dbg.log")] + dbg_args).returncode
    rc_dbg_fin = run_exe(["--worker", "finalize", "--log-file", str(tmp / "worker_dbg_fin.log"),
                          "--out", str(out_dbg), "--selected-file", str(selected_dbg)]).returncode
    results["worker_debug_files"] = {
        "run_exit": rc_dbg,
        "finalize_exit": rc_dbg_fin,
        "ok": rc_dbg == 0 and rc_dbg_fin == 0
              and selected_dbg.exists()
              and (out_dbg / "manifest.json").exists()
              and (out_dbg / "manifest.csv").exists()
              and (out_dbg / "summary.txt").exists(),
    }
    print("[3b] worker debug files:", results["worker_debug_files"], flush=True)

    # 4. GUI 冻结模式：用 exe 自身启 worker，并读取文件日志
    sys.path.insert(0, str(CODE))
    import douyin_gui as g

    out_gui = tmp / "out_gui"
    run_log_gui = tmp / "worker_run_gui.log"
    selected_gui = tmp / "selected_gui.json"
    out_gui.mkdir(parents=True, exist_ok=True)
    real_exe = sys.executable
    sys.executable = str(EXE)
    try:
        g.FROZEN = True
        app = object.__new__(g.App)
        app.q = queue.Queue()
        app.proc = None
        app._stopping = False
        app.out_dir = out_gui
        app.running = False
        app.log_fp = None
        app.run_debug = False
        app.selected_file = selected_gui
        args = ["--out", str(out_gui), "--start", "2026-12-20 00:00",
                "--end", "2026-12-27 23:59", "--threads", "2",
                "--items-file", str(items), "--cookie-file", str(tmp / "cookies.json"),
                "--selected-file", str(selected_gui), "--reuse"]
        cmd = app._worker_cmd("run", args, run_log_gui)
        app._worker(cmd, run_log_gui)
        logs = []
        done = None
        while True:
            try:
                item = app.q.get_nowait()
            except queue.Empty:
                break
            if item[0] == "log":
                logs.append(item[1])
            elif item[0] == "done":
                done = item
        results["gui_worker"] = {
            "cmd_uses_exe": cmd[0] == str(EXE) and "--worker" in cmd,
            "done": done,
            "log_lines": len(logs),
            "ok": done is not None and done[1] == 0
                  and any("复用已抓列表" in x for x in logs)
                  and selected_gui.exists()
                  and not (out_gui / "selected.json").exists()
                  and not (out_gui / "manifest.json").exists()
                  and (out_gui / "summary.txt").exists(),
        }
        app._cleanup_selected_file()
        results["gui_worker"]["internal_selected_removed"] = not selected_gui.exists()
        results["gui_worker"]["ok"] = (
            results["gui_worker"]["ok"]
            and results["gui_worker"]["internal_selected_removed"])
    finally:
        sys.executable = real_exe
        g.FROZEN = False
        sys.path.remove(str(CODE))
    print("[4] gui->worker:", results["gui_worker"], flush=True)

    # 5. 真实 GUI 流程：默认输出目录只有 manifest.csv / summary.txt；
    #    勾选“输出调试文件”后才出现 run.log / manifest.json / selected.json
    import tkinter as tk

    g.CACHE_FILE = tmp / "items_gui.json"
    g.CACHE_FILE.write_text("[]", encoding="utf-8")
    g.TMP_DIR = tmp / "tmp_gui"
    g.TMP_DIR.mkdir(parents=True, exist_ok=True)
    g.LOG_DIR = tmp / "logs_gui"
    g.LOG_DIR.mkdir(parents=True, exist_ok=True)

    def _no_messagebox(*args, **kwargs):
        return None

    real_info = g.messagebox.showinfo
    real_warn = g.messagebox.showwarning
    real_error = g.messagebox.showerror
    g.messagebox.showinfo = _no_messagebox
    g.messagebox.showwarning = _no_messagebox
    g.messagebox.showerror = _no_messagebox
    real_exe = sys.executable
    sys.executable = str(EXE)
    g.FROZEN = True
    root = None
    try:
        root = tk.Tk()
        root.withdraw()
        app = g.App(root)
        app.out_var.set(str(tmp / "gui_out_root"))
        app.start_var.set("2026-12-20")
        app.end_var.set("2026-12-27")
        app.start_time_var.set("00:00")
        app.end_time_var.set("23:59")
        app.refresh_var.set(False)
        app.threads_var.set(2)

        def run_once(debug):
            app.debug_var.set(debug)
            app._start()
            deadline = time.time() + 180
            while app.running and time.time() < deadline:
                root.update()
                time.sleep(0.05)
            root.update()
            return (app.out_dir, app.running)

        out_clean, still_running_clean = run_once(False)
        clean_ok = (
            not still_running_clean
            and (out_clean / "manifest.csv").exists()
            and (out_clean / "summary.txt").exists()
            and not (out_clean / "run.log").exists()
            and not (out_clean / "manifest.json").exists()
            and not (out_clean / "selected.json").exists()
            and not (out_clean / "_worker_run.log").exists()
            and not (out_clean / "_worker_finalize.log").exists()
        )
        results["gui_default_clean"] = {
            "auto_selected_removed": not getattr(app, "selected_file", Path("x")).exists(),
            "ok": clean_ok,
        }
        print("[5] gui default clean:", results["gui_default_clean"], flush=True)

        out_debug, still_running_debug = run_once(True)
        results["gui_debug_files"] = {
            "run_log": (out_debug / "run.log").exists(),
            "manifest_json": (out_debug / "manifest.json").exists(),
            "selected_json": (out_debug / "selected.json").exists(),
            "ok": (not still_running_debug
                   and (out_debug / "run.log").exists()
                   and (out_debug / "manifest.json").exists()
                   and (out_debug / "selected.json").exists()
                   and (out_debug / "manifest.csv").exists()
                   and (out_debug / "summary.txt").exists()),
        }
        print("[5b] gui debug files:", results["gui_debug_files"], flush=True)

        # 同一输出目录再次关闭调试选项时，旧的调试文件应被清掉
        out_again, still_running_again = run_once(False)
        results["gui_debug_files_recleaned"] = {
            "ok": (not still_running_again
                   and (out_again / "manifest.csv").exists()
                   and (out_again / "summary.txt").exists()
                   and not (out_again / "run.log").exists()
                   and not (out_again / "manifest.json").exists()
                   and not (out_again / "selected.json").exists()),
        }
        print("[5c] gui debug files recleaned:", results["gui_debug_files_recleaned"], flush=True)
    finally:
        try:
            if root is not None:
                root.destroy()
        except Exception:
            pass
        g.messagebox.showinfo = real_info
        g.messagebox.showwarning = real_warn
        g.messagebox.showerror = real_error
        sys.executable = real_exe
        g.FROZEN = False

    # 汇总
    ok = all(v["ok"] for v in results.values())
    print("\n结果:", json.dumps(results, ensure_ascii=False, indent=1, default=str), flush=True)
    print("ALL PASS" if ok else "FAILED", flush=True)
    shutil.rmtree(tmp, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
