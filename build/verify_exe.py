#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对 dist\\DouyinKeeper.exe 做发布前自检。

检查项：
1. exe 内置依赖齐全，且能启动系统 Chrome；
2. GUI 能启动并正常退出；
3. exe 以 worker 模式执行「读取缓存 -> 过滤 -> 写清单 -> 收尾」全流程；
4. GUI 代码在冻结模式下复用自身 exe 启动 worker，并能实时读到文件日志。
"""
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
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
    run_log = tmp / "worker_run.log"
    fin_log = tmp / "worker_fin.log"
    common = ["--out", str(out), "--start", "2026-12-20 00:00",
              "--end", "2026-12-27 23:59", "--threads", "2",
              "--items-file", str(items), "--cookie-file", str(tmp / "cookies.json"),
              "--reuse"]
    rc3 = run_exe(["--worker", "run", "--log-file", str(run_log)] + common).returncode
    rc4 = run_exe(["--worker", "finalize", "--log-file", str(fin_log),
                   "--out", str(out)]).returncode
    results["worker_pipeline"] = {
        "run_exit": rc3,
        "finalize_exit": rc4,
        "ok": rc3 == 0 and rc4 == 0
              and (out / "selected.json").exists()
              and (out / "manifest.csv").exists()
              and (out / "summary.txt").exists(),
    }
    print("[3] worker pipeline:", results["worker_pipeline"], flush=True)

    # 4. GUI 冻结模式：用 exe 自身启 worker，并读取文件日志
    sys.path.insert(0, str(CODE))
    import douyin_gui as g

    out_gui = tmp / "out_gui"
    run_log_gui = out_gui / "_worker_run.log"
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
        args = ["--out", str(out_gui), "--start", "2026-12-20 00:00",
                "--end", "2026-12-27 23:59", "--threads", "2",
                "--items-file", str(items), "--cookie-file", str(tmp / "cookies.json"),
                "--reuse"]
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
                  and (out_gui / "selected.json").exists()
                  and (out_gui / "summary.txt").exists(),
        }
    finally:
        sys.executable = real_exe
        g.FROZEN = False
        sys.path.remove(str(CODE))
    print("[4] gui->worker:", results["gui_worker"], flush=True)

    # 汇总
    ok = all(v["ok"] for v in results.values())
    print("\n结果:", json.dumps(results, ensure_ascii=False, indent=1, default=str), flush=True)
    print("ALL PASS" if ok else "FAILED", flush=True)
    shutil.rmtree(tmp, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
