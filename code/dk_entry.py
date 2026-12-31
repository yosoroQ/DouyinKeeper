#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DouyinKeeper 统一入口。

用法：
  python dk_entry.py                 # 启动桌面界面
  DouyinKeeper.exe                   # 启动桌面界面（打包后）
  DouyinKeeper.exe --worker run ...  # 内部使用：子进程执行下载流程
  DouyinKeeper.exe --worker finalize ...  # 内部使用：子进程生成清单
  DouyinKeeper.exe --worker selfcheck ... # 构建自检：模块 + 浏览器

打包成单文件 exe 后，GUI 仍然通过子进程运行下载流程；子进程直接复用
exe 自身（sys.executable），不再依赖外部的 python / douyin_run.py。
"""
import os
import sys
import traceback


def _data_dir():
    base = os.environ.get("LOCALAPPDATA") or str(
        os.path.join(os.path.expanduser("~"), "AppData", "Local"))
    return os.path.join(base, "DouyinKeeper")


def _write_crash_log():
    try:
        d = _data_dir()
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "crash.log"), "a", encoding="utf-8") as f:
            f.write("\n===== crash =====\n")
            traceback.print_exc(file=f)
    except Exception:
        pass


def _show_error(text):
    """GUI 进程启动失败时尽量弹窗提示；worker / selftest 不弹窗。"""
    if "--selftest" in sys.argv:
        return
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, "DouyinKeeper", 0x10)
    except Exception:
        try:
            print(text)
        except Exception:
            pass


def _redirect_worker_output(log_path):
    """打包为 --windowed 后 sys.stdout / sys.stderr 为 None，
    子进程统一把日志写入文件，由 GUI 主进程读取并显示。"""
    if not log_path:
        return None
    try:
        os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
        fp = open(log_path, "a", encoding="utf-8", errors="replace", buffering=1)
    except Exception:
        return None
    sys.stdout = fp
    sys.stderr = fp
    return fp


def _selfcheck():
    """构建自检：确认打包后的 exe 内确实带有运行依赖，并能驱动浏览器。"""
    import importlib
    import json
    import platform

    result = {
        "frozen": bool(getattr(sys, "frozen", False)),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
    }
    for name in ("playwright", "httpx", "PIL", "mutagen"):
        try:
            mod = importlib.import_module(name)
            result[name] = getattr(mod, "__version__", "ok")
        except Exception as e:  # noqa: BLE001
            result[name] = f"ERROR {type(e).__name__}: {e}"

    if not str(result.get("playwright", "")).startswith("ERROR"):
        try:
            from douyin_likes import launch_context
            from playwright.sync_api import sync_playwright

            with sync_playwright() as play:
                ctx, channel = launch_context(play, None, None, "chrome", True, 0)
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.set_content("<html><title>DouyinKeeper</title><body>ok</body></html>")
                title = page.title()
                ctx.close()
            result["browser"] = channel or "chromium"
            result["browser_title"] = title
            result["browser_ok"] = title == "DouyinKeeper"
        except Exception as e:  # noqa: BLE001
            result["browser"] = f"ERROR {type(e).__name__}: {e}"
            result["browser_ok"] = False

    print(json.dumps(result, ensure_ascii=False, indent=1), flush=True)
    ok = all(not str(v).startswith("ERROR") for v in result.values())
    return 0 if ok and result.get("browser_ok", False) else 1


def _run_worker(argv):
    """argv 形如 ['--worker', 'run', '--out', ...] 。"""
    import argparse

    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--worker", required=True, choices=["run", "finalize", "selfcheck"])
    ap.add_argument("--log-file", default=None)
    known, rest = ap.parse_known_args(argv)

    fp = _redirect_worker_output(known.log_file)
    try:
        sys.argv = [sys.argv[0]] + rest
        if known.worker == "run":
            import douyin_run
            return int(douyin_run.main() or 0)
        if known.worker == "finalize":
            import finalize
            return int(finalize.main() or 0)
        return int(_selfcheck())
    finally:
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except Exception:
            pass
        if fp is not None:
            try:
                fp.close()
            except Exception:
                pass


def main():
    argv = sys.argv[1:]
    if argv and argv[0] == "--worker":
        try:
            return _run_worker(argv)
        except SystemExit as e:
            return int(e.code or 0)
        except BaseException:  # noqa: BLE001
            traceback.print_exc()
            _write_crash_log()
            return 1

    try:
        import douyin_gui
        return int(douyin_gui.main() or 0)
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001
        _write_crash_log()
        _show_error(
            "DouyinKeeper 启动失败。\n\n"
            f"{traceback.format_exc(limit=3)}\n"
            f"崩溃日志已写入：{os.path.join(_data_dir(), 'crash.log')}\n\n"
            "请下载最新版 DouyinKeeper.exe 后重试。"
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
