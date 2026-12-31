#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
抖音点赞视频下载器 —— 桌面 GUI 客户端

主参数：日期区间（点赞时间范围）
输出目录：默认桌面\\点赞视频_<start>_<end>\\
依赖：单文件 exe 已内置；源码运行需要 playwright / httpx / pillow / mutagen
"""
import json
import os
import queue
import subprocess
import sys
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

FROZEN = bool(getattr(sys, "frozen", False))
WS = Path(__file__).resolve().parent
VENV_SITE = WS / ".venv" / "Lib" / "site-packages"


def _data_dir():
    """运行期数据（配置 / 缓存 / 登录态 / 临时文件）不放程序目录。

    单文件 exe 解压目录是临时目录，程序也可能被放在 Program Files 这类
    只读位置，因此统一放到当前用户的 LOCALAPPDATA。"""
    env = os.environ.get("DOUYINKEEPER_DATA_DIR")
    if env:
        return Path(env)
    base = os.environ.get("LOCALAPPDATA") or str(
        Path.home() / "AppData" / "Local")
    return Path(base) / "DouyinKeeper"


def _default_out_root():
    desktop = Path.home() / "Desktop"
    if desktop.is_dir():
        return desktop
    return Path.home()


DATA_DIR = _data_dir()
CONFIG_DIR = DATA_DIR
TMP_DIR = DATA_DIR / "tmp"
LOG_DIR = DATA_DIR / "logs"


def _pick_python():
    """子进程优先用项目自带的 .venv，其次用当前解释器。"""
    if FROZEN:
        return Path(sys.executable)
    cands = [WS / ".venv" / "Scripts" / "python.exe",
             WS.parent / ".venv" / "Scripts" / "python.exe",
             Path(sys.executable).with_name("python.exe")]
    for c in cands:
        if c.exists():
            return c
    return Path(sys.executable)


def _venv_site():
    for base in (WS, WS.parent):
        p = base / ".venv" / "Lib" / "site-packages"
        if p.exists():
            return p
    return VENV_SITE


PY = _pick_python()
ENTRY_SCRIPT = WS / "dk_entry.py"
CACHE_FILE = DATA_DIR / "items_raw.json"
PROFILE_DIR = DATA_DIR / "chrome_profile_login"
COOKIE_FILE = DATA_DIR / "douyin_cookies.json"
DEFAULT_OUT = str(_default_out_root())
CONFIG_FILE = CONFIG_DIR / "gui_config.json"

BG = "#f5f6f8"
ACCENT = "#fe2c55"


def load_config():
    try:
        if CONFIG_FILE.exists():
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.q = queue.Queue()
        self.proc = None
        self.running = False
        self.out_dir = None
        self._stopping = False
        self.log_fp = None
        self.cfg = load_config()

        root.title("抖音点赞视频下载器")
        root.geometry("860x640")
        root.minsize(760, 560)
        root.configure(bg=BG)
        try:
            root.iconbitmap(default="")
        except Exception:
            pass
        self._center()
        self._build()
        self._poll()
        self._update_cache_info()

    # ---------------- UI ----------------
    def _center(self):
        self.root.update_idletasks()
        w, h = 860, 640
        x = (self.root.winfo_screenwidth() - w) // 2
        y = (self.root.winfo_screenheight() - h) // 3
        self.root.geometry(f"{w}x{h}+{max(x, 0)}+{max(y, 0)}")

    def _build(self):
        today = date.today()
        default_end = self.cfg.get("end") or today.isoformat()
        default_start = self.cfg.get("start") or (today - timedelta(days=7)).isoformat()
        out_default = self.cfg.get("out") or DEFAULT_OUT
        threads_default = self.cfg.get("threads", 8)

        main = ttk.Frame(self.root, padding=16)
        main.pack(fill="both", expand=True)

        header = ttk.Label(main, text="抖音点赞视频下载器",
                           font=("Microsoft YaHei UI", 18, "bold"))
        header.pack(anchor="w")
        sub = ttk.Label(main, text="选择点赞时间区间，一键下载你点赞过的视频 / 图集（H.264 原流，≥720p，封面内嵌，资源管理器可预览）",
                        font=("Microsoft YaHei UI", 9), foreground="#666")
        sub.pack(anchor="w", pady=(2, 14))

        # 日期区间
        box = ttk.LabelFrame(main, text=" 时间范围（按点赞时间筛选） ", padding=12)
        box.pack(fill="x", pady=(0, 10))

        row = ttk.Frame(box)
        row.pack(fill="x")
        ttk.Label(row, text="开始日期").pack(side="left")
        self.start_var = tk.StringVar(value=default_start)
        ttk.Entry(row, textvariable=self.start_var, width=10).pack(side="left", padx=(6, 4))
        self.start_time_var = tk.StringVar(value=self.cfg.get("start_time") or "00:00")
        ttk.Entry(row, textvariable=self.start_time_var, width=6).pack(side="left", padx=(0, 14))
        ttk.Label(row, text="结束日期").pack(side="left")
        self.end_var = tk.StringVar(value=default_end)
        ttk.Entry(row, textvariable=self.end_var, width=10).pack(side="left", padx=(6, 4))
        self.end_time_var = tk.StringVar(value=self.cfg.get("end_time") or "23:59")
        ttk.Entry(row, textvariable=self.end_time_var, width=6).pack(side="left", padx=(0, 14))
        ttk.Label(row, text="日期 YYYY-MM-DD，时间 HH:MM",
                  foreground="#888").pack(side="left")

        quick = ttk.Frame(box)
        quick.pack(fill="x", pady=(8, 0))
        ttk.Label(quick, text="快捷选择：", foreground="#666").pack(side="left")
        for label, days in (("最近 7 天", 7), ("最近 15 天", 15), ("最近 30 天", 30),
                            ("昨天", 1), ("今天", 0)):
            ttk.Button(quick, text=label, width=10,
                       command=lambda d=days: self._quick_range(d)).pack(side="left", padx=3)

        # 输出目录
        box2 = ttk.LabelFrame(main, text=" 输出目录 ", padding=12)
        box2.pack(fill="x", pady=(0, 10))
        row2 = ttk.Frame(box2)
        row2.pack(fill="x")
        self.out_var = tk.StringVar(value=out_default)
        ttk.Entry(row2, textvariable=self.out_var).pack(side="left", fill="x", expand=True)
        ttk.Button(row2, text="浏览…", command=self._choose_out).pack(side="left", padx=(8, 0))

        # 选项
        box3 = ttk.LabelFrame(main, text=" 选项 ", padding=12)
        box3.pack(fill="x", pady=(0, 10))
        self.refresh_var = tk.BooleanVar(value=not CACHE_FILE.exists())
        ttk.Checkbutton(box3, text="重新抓取点赞列表（约 2~3 分钟，需要登录）",
                        variable=self.refresh_var,
                        command=self._update_cache_info).pack(anchor="w")
        self.cache_label = ttk.Label(box3, text="", foreground="#888")
        self.cache_label.pack(anchor="w", padx=(24, 0), pady=(2, 6))

        row3 = ttk.Frame(box3)
        row3.pack(fill="x")
        ttk.Label(row3, text="并发下载线程数").pack(side="left")
        self.threads_var = tk.IntVar(value=int(threads_default))
        ttk.Spinbox(row3, from_=1, to=16, width=5,
                    textvariable=self.threads_var).pack(side="left", padx=(6, 16))
        ttk.Label(row3, text="（网络不稳定时调小）", foreground="#888").pack(side="left")

        self.debug_var = tk.BooleanVar(value=bool(self.cfg.get("debug_files", False)))
        ttk.Checkbutton(
            box3,
            text="输出调试文件（run.log / manifest.json / selected.json，排查问题时勾选）",
            variable=self.debug_var).pack(anchor="w", pady=(6, 0))

        # 按钮区
        btn = ttk.Frame(main)
        btn.pack(fill="x", pady=(0, 8))
        self.start_btn = ttk.Button(btn, text="开始下载", command=self._start)
        self.start_btn.pack(side="left")
        self.stop_btn = ttk.Button(btn, text="停止", command=self._stop, state="disabled")
        self.stop_btn.pack(side="left", padx=6)
        self.open_btn = ttk.Button(btn, text="打开输出目录", command=self._open_out, state="disabled")
        self.open_btn.pack(side="left")

        self.status_var = tk.StringVar(value="就绪")
        ttk.Label(main, textvariable=self.status_var, foreground="#333").pack(anchor="w")
        self.pb = ttk.Progressbar(main, mode="indeterminate")
        self.pb.pack(fill="x", pady=(4, 8))

        # 日志
        logf = ttk.Frame(main)
        logf.pack(fill="both", expand=True)
        self.log = tk.Text(logf, height=10, wrap="word", state="disabled",
                           font=("Consolas", 9), bg="#ffffff", relief="solid",
                           borderwidth=1)
        sb = ttk.Scrollbar(logf, command=self.log.yview)
        self.log.configure(yscrollcommand=sb.set)
        self.log.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        self._log("提示：不勾选【重新抓取点赞列表】= 直接使用上次抓到的列表（快）；")
        self._log("      勾选 = 用浏览器重新翻点赞页（慢，登录失效时会弹出二维码）。")
        self._log("")

    def _quick_range(self, days):
        end = date.today()
        start = end - timedelta(days=days)
        self.start_var.set(start.isoformat())
        self.end_var.set(end.isoformat())
        self.start_time_var.set("00:00")
        self.end_time_var.set("23:59")

    def _choose_out(self):
        d = filedialog.askdirectory(initialdir=self.out_var.get() or DEFAULT_OUT,
                                    title="选择输出目录")
        if d:
            self.out_var.set(d)

    def _update_cache_info(self):
        if not CACHE_FILE.exists():
            self.cache_label.configure(text="缓存列表：无（将重新抓取）")
            return
        try:
            data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            ts = datetime.fromtimestamp(CACHE_FILE.stat().st_mtime)
            self.cache_label.configure(
                text=f"缓存列表：{len(data)} 条 · 更新于 {ts.strftime('%m-%d %H:%M')}"
                     f"（{self._ago(ts)}）")
        except Exception:
            self.cache_label.configure(text="缓存列表：读取失败")

    @staticmethod
    def _ago(ts):
        mins = int((datetime.now() - ts).total_seconds() // 60)
        if mins < 1:
            return "刚刚"
        if mins < 60:
            return f"{mins} 分钟前"
        if mins < 1440:
            return f"{mins // 60} 小时前"
        return f"{mins // 1440} 天前"

    # ---------------- 运行 ----------------
    def _start(self):
        if self.running:
            return
        s = self.start_var.get().strip()
        e = self.end_var.get().strip()
        st = (self.start_time_var.get().strip() or "00:00")
        et = (self.end_time_var.get().strip() or "23:59")
        try:
            d0 = datetime.strptime(s, "%Y-%m-%d").date()
            d1 = datetime.strptime(e, "%Y-%m-%d").date()
        except ValueError:
            messagebox.showerror("日期格式错误", "开始/结束日期格式应为 YYYY-MM-DD，例如 2026-12-20")
            return

        def _hm(x):
            for fmt in ("%H:%M", "%H:%M:%S"):
                try:
                    t = datetime.strptime(x, fmt).time()
                    return t.hour, t.minute
                except ValueError:
                    pass
            return None

        t0 = _hm(st)
        t1 = _hm(et)
        if t0 is None or t1 is None:
            messagebox.showerror("时间格式错误", "开始/结束时间应为 HH:MM，例如 13:00")
            return
        start_dt = datetime(d0.year, d0.month, d0.day, t0[0], t0[1])
        end_dt = datetime(d1.year, d1.month, d1.day, t1[0], t1[1])
        if start_dt > end_dt:
            messagebox.showerror("时间范围错误", "开始时间不能晚于结束时间")
            return
        st = f"{t0[0]:02d}:{t0[1]:02d}"
        et = f"{t1[0]:02d}:{t1[1]:02d}"
        self.start_time_var.set(st)
        self.end_time_var.set(et)
        out_root = Path(self.out_var.get().strip() or DEFAULT_OUT)
        full_day = (t0 == (0, 0) and t1 == (23, 59))
        suffix = "" if full_day else f"_{t0[0]:02d}{t0[1]:02d}-{t1[0]:02d}{t1[1]:02d}"
        out_dir = out_root / f"点赞视频_{d0.isoformat()}_{d1.isoformat()}{suffix}"
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except Exception as ex:
            messagebox.showerror("输出目录不可用", f"无法创建 {out_dir}：\n{ex}")
            return

        self.out_dir = out_dir
        self.run_debug = bool(self.debug_var.get())
        self.selected_file = (
            (out_dir / "selected.json") if self.run_debug
            else (TMP_DIR / f"selected_{os.getpid()}.json"))
        try:
            self.selected_file.unlink()
        except Exception:
            pass
        if not self.run_debug:
            # 同一输出目录可能留有旧版本/上次调试的产物，默认模式下清掉
            for name in ("run.log", "manifest.json", "selected.json"):
                try:
                    (out_dir / name).unlink()
                except Exception:
                    pass
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        # 默认日志只写到用户目录（输出目录保持干净）；勾选调试时才写 run.log
        try:
            if self.log_fp:
                self.log_fp.close()
            ui_log = ((out_dir / "run.log") if self.run_debug
                      else (LOG_DIR / "last_run.log"))
            self.log_fp = open(ui_log, "w", encoding="utf-8")
        except Exception:
            self.log_fp = None
        self.running = True
        self._stopping = False
        self.open_btn.configure(state="disabled")
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.progress_start()

        refresh = self.refresh_var.get()
        try:
            threads = max(1, min(16, int(self.threads_var.get() or 8)))
        except Exception:
            threads = 8
        run_log = LOG_DIR / "worker_run.log"
        try:
            run_log.unlink()
        except FileNotFoundError:
            pass
        except Exception:
            pass
        run_args = ["--out", str(out_dir),
                    "--start", f"{d0.isoformat()} {st}",
                    "--end", f"{d1.isoformat()} {et}",
                    "--threads", str(threads),
                    "--items-file", str(CACHE_FILE),
                    "--cookie-file", str(COOKIE_FILE),
                    "--selected-file", str(self.selected_file)]
        if self.run_debug:
            run_args += ["--debug-files"]
        if refresh:
            run_args += ["--user-data-dir", str(PROFILE_DIR)]
        else:
            run_args += ["--reuse"]
        cmd = self._worker_cmd("run", run_args, run_log)

        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.status_var.set("准备中…")
        self._log(f"开始：{d0} {st} ~ {d1} {et}（结束时间含该分钟），输出到 {out_dir}")
        if refresh:
            self._log("模式：重新抓取点赞列表（会打开浏览器窗口，请勿关闭窗口；"
                      "若出现登录二维码请用抖音 App 扫码；抓取约需 1~4 分钟）")
            self._log("提示：抓取期间每 5 页会显示一次进度，抓完自动开始下载。")
        else:
            self._log("模式：使用上次抓到的点赞列表（很快）；如需更新列表请勾选“重新抓取点赞列表”。")
        self._log("命令: " + " ".join(cmd))
        t = threading.Thread(target=self._worker, args=(cmd, run_log), daemon=True)
        t.start()

    def _worker_cmd(self, kind, args, log_path):
        """单文件 exe 用自身当 worker；源码模式用当前 Python 跑 dk_entry.py。"""
        if FROZEN:
            return [sys.executable, "--worker", kind, "--log-file", str(log_path)] + args
        return [str(PY), str(ENTRY_SCRIPT), "--worker", kind,
                "--log-file", str(log_path)] + args

    def _worker_env(self):
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["DOUYINKEEPER_DATA_DIR"] = str(DATA_DIR)
        site = _venv_site()
        if not FROZEN and site.exists():
            old_pp = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = str(site) + ((os.pathsep + old_pp) if old_pp else "")
        try:
            TMP_DIR.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        env["TEMP"] = str(TMP_DIR)
        env["TMP"] = str(TMP_DIR)
        return env

    def _tail_worker_log(self, log_path, proc):
        """worker 是 --windowed exe 时没有 stdout，日志写入文件后在这里实时转发。"""
        last = ""
        fp = None
        while True:
            if fp is None:
                try:
                    fp = open(log_path, "r", encoding="utf-8", errors="replace")
                except Exception:
                    fp = None
            if fp is not None:
                try:
                    line = fp.readline()
                except Exception:
                    line = ""
                if line:
                    last = line
                    self.q.put(("log", line.rstrip("\r\n")))
                    continue
            if proc.poll() is not None:
                # 进程退出后再把文件末尾读干净，避免漏掉最后几行。
                if fp is not None:
                    try:
                        rest = fp.read()
                    except Exception:
                        rest = ""
                    if rest:
                        for ln in rest.splitlines():
                            self.q.put(("log", ln))
                break
            time.sleep(0.08)
        if fp is not None:
            try:
                fp.close()
            except Exception:
                pass
        return last

    def _run_worker_process(self, cmd, log_path, env):
        rc = -1
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            open(log_path, "a", encoding="utf-8").close()
            self.proc = subprocess.Popen(
                cmd, cwd=str(WS), stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                env=env, creationflags=(0x08000000 if os.name == "nt" else 0))
            self._tail_worker_log(log_path, self.proc)
            rc = self.proc.wait()
            if rc != 0:
                self.q.put(("log", f"[GUI] 子进程退出码 {rc}（详情见上方日志）"))
        except Exception as ex:
            self.q.put(("log", f"[GUI] 启动失败: {ex}"))
        finally:
            self.proc = None
        return rc

    def _worker(self, cmd, run_log):
        env = self._worker_env()
        rc = self._run_worker_process(cmd, run_log, env)

        if self._stopping:
            self.q.put(("done", rc, self.out_dir))
            return

        sel_ok = False
        try:
            selected = getattr(self, "selected_file", None)
            sel_ok = bool(selected and Path(selected).exists())
        except Exception:
            pass
        if not sel_ok:
            self.q.put(("log", "— 下载/抓取阶段失败，未生成清单（原因见上方日志）"))
            self.q.put(("done", rc, self.out_dir))
            return

        self.q.put(("log", "— 下载阶段结束，正在生成清单…"))
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        fin_log = LOG_DIR / "worker_finalize.log"
        try:
            fin_log.unlink()
        except Exception:
            pass
        fin_args = ["--out", str(self.out_dir),
                    "--selected-file", str(getattr(self, "selected_file", ""))]
        fin_cmd = self._worker_cmd("finalize", fin_args, fin_log)
        try:
            self._run_worker_process(fin_cmd, fin_log, env)
        except Exception as ex:
            self.q.put(("log", f"[GUI] 清单生成失败: {ex}"))
        self.q.put(("done", rc, self.out_dir))

    def _stop(self):
        self._stopping = True
        self.status_var.set("正在停止…")
        p = self.proc
        if p is not None:
            try:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)],
                               capture_output=True, timeout=15)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass

    def _finish(self, rc, out_dir):
        self.running = False
        self.progress_stop()
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self.open_btn.configure(state="normal")
        self._cleanup_worker_logs(out_dir)
        self._cleanup_selected_file()

        summary = ""
        if out_dir:
            sp = out_dir / "summary.txt"
            if sp.exists():
                try:
                    summary = sp.read_text(encoding="utf-8")
                except Exception:
                    summary = ""

        if self._stopping:
            self.status_var.set("已停止")
            self._log("用户已停止。")
            self._close_log()
            return

        log_lines = self.log.get("1.0", "end").strip().splitlines()
        tail = "\n".join(log_lines[-8:])
        missing = 0
        for ln in summary.splitlines():
            if ln.startswith("缺失作品:"):
                try:
                    missing = int(ln.split(":", 1)[1].strip())
                except Exception:
                    pass

        if summary and missing == 0:
            self.status_var.set("完成")
            head = "\n".join(summary.splitlines()[:6])
            self._log("完成：\n" + head)
            messagebox.showinfo(
                "下载完成",
                "下载完成！\n\n" + head +
                f"\n\n输出目录：\n{out_dir}" +
                ("\n\n日志已保存在输出目录的 run.log"
                 if getattr(self, "run_debug", False) else ""))
        elif summary:
            self.status_var.set(f"完成（{missing} 个作品缺失）")
            head = "\n".join(summary.splitlines()[:6])
            self._log("部分完成：\n" + head)
            msg = "有部分作品没下载成功。\n\n" + head
            if tail:
                msg += "\n\n最后几行日志：\n" + tail
            msg += f"\n\n输出目录：\n{out_dir}"
            msg += ("\n日志文件：run.log" if getattr(self, "run_debug", False)
                    else "\n如需日志，请勾选“输出调试文件”后重试。")
            messagebox.showwarning("部分完成", msg)
        else:
            self.status_var.set("失败")
            self._log(f"运行失败（退出码 {rc}）。")
            err_lines = [l for l in log_lines
                         if "失败：" in l or l.startswith("!!")
                         or "Error" in l or "Timeout" in l or "超时" in l]
            reason = "\n".join(err_lines[-4:]) if err_lines else tail
            advice = self._advice_from_log(log_lines)
            msg = ("运行失败。\n\n失败原因：\n" + (reason or "(日志为空)")
                   + "\n\n解决办法：\n" + advice
                   + f"\n\n输出目录：\n{out_dir}")
            msg += ("\n日志文件：run.log" if getattr(self, "run_debug", False)
                    else "\n如需排查，请勾选“输出调试文件”后重试。")
            messagebox.showerror("运行失败", msg)
        self._close_log()

    @staticmethod
    def _advice_from_log(lines):
        text = "\n".join(lines)
        if "ModuleNotFoundError" in text or "No module named" in text:
            return ("运行环境缺少依赖。请到 GitHub Releases 下载最新版完整 "
                    "DouyinKeeper.exe（已内置全部依赖），不要直接运行源码启动器。")
        if "No such file or directory" in text and "douyin_gui" in text:
            return "请下载最新版完整 DouyinKeeper.exe，单个文件即可直接运行。"
        if ("Executable doesn't exist" in text or "无法启动浏览器" in text
                or "浏览器渠道" in text):
            return ("没有找到可用的 Chrome / Edge。请安装 Google Chrome 或 "
                    "Microsoft Edge 后重试。")
        if "等待登录超时" in text or "未检测到登录态" in text:
            return "请勾选“重新抓取点赞列表”后重新开始，在弹出的浏览器窗口里用抖音 App 扫码登录。"
        if "mkdtemp" in text or ("EPERM" in text and "playwright-artifacts" in text):
            return "临时目录写入被拒。请重启客户端后重试（新版已改用用户目录下的临时文件夹）。"
        if "getaddrinfo" in text or "ConnectError" in text or "ProxyError" in text:
            return "网络连接失败：检查网络/代理后重试，已下载的文件会自动跳过。"
        if ("Target" in text and "closed" in text) or "browser has been closed" in text:
            return "抓取时浏览器窗口被关闭了：重新开始，抓取期间不要关掉弹出的浏览器窗口。"
        if "PermissionError" in text or "Access is denied" in text or "拒绝访问" in text:
            return "文件写入被拒绝：确认输出目录可写，或换一个输出目录后重试。"
        if "未生成清单" in text:
            return "下载/抓取阶段失败：请查看上方日志里以【!!】开头的那一行，按其中原因处理；或重试一次。"
        return ("请重试一次；若仍失败，请在选项里勾选“输出调试文件”后重试，"
                "并把输出目录里的 run.log 发给技术人员。")

    def _close_log(self):
        try:
            if self.log_fp:
                self.log_fp.close()
        except Exception:
            pass
        self.log_fp = None

    @staticmethod
    def _cleanup_worker_logs(out_dir):
        """worker 日志已实时写入界面日志，收尾时删掉内部临时文件。"""
        paths = [LOG_DIR / "worker_run.log", LOG_DIR / "worker_finalize.log"]
        if out_dir:
            # 清理旧版本留在输出目录的临时 worker 日志
            paths += [Path(out_dir) / "_worker_run.log",
                      Path(out_dir) / "_worker_finalize.log"]
        for p in paths:
            try:
                p.unlink()
            except Exception:
                pass

    def _cleanup_selected_file(self):
        """selected.json 默认只是内部中间文件；勾选调试时才保留在输出目录。"""
        if getattr(self, "run_debug", False):
            return
        p = getattr(self, "selected_file", None)
        if not p:
            return
        try:
            Path(p).unlink()
        except Exception:
            pass

    def _open_out(self):
        target = self.out_dir
        if target is None or not target.exists():
            target = Path(self.out_var.get().strip() or DEFAULT_OUT)
        try:
            target.mkdir(parents=True, exist_ok=True)
            os.startfile(str(target))
        except Exception as ex:
            messagebox.showerror("打开失败", str(ex))

    def progress_start(self):
        self.pb.configure(mode="indeterminate")
        self.pb.start(12)

    def progress_stop(self):
        self.pb.stop()
        self.pb.configure(value=0)

    # ---------------- 日志轮询 ----------------
    def _poll(self):
        try:
            while True:
                kind, *rest = self.q.get_nowait()
                if kind == "log":
                    self._log(rest[0])
                    self._status_from_line(rest[0])
                elif kind == "done":
                    self._finish(rest[0], rest[1])
        except queue.Empty:
            pass
        self.root.after(120, self._poll)

    def _status_from_line(self, line):
        if "打开抖音个人主页" in line or "使用持久化用户目录" in line:
            self.status_var.set("正在抓取点赞列表…（约 1~4 分钟）")
        elif "翻页 " in line:
            self.status_var.set(line.split("] ", 1)[-1])
        elif "采集到" in line:
            self.status_var.set("列表抓取完成，准备下载…")
        elif "待下载" in line:
            self.status_var.set("正在下载视频 / 图片…")
        elif "完成: 成功" in line:
            self.status_var.set("正在生成清单…")
        elif "等待登录" in line or "未检测到登录态" in line:
            self.status_var.set("等待扫码登录…")

    def _log(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")
        if self.log_fp:
            try:
                self.log_fp.write(text + "\n")
                self.log_fp.flush()
            except Exception:
                pass

    # ---------------- 配置 ----------------
    def on_close(self):
        if self.running:
            if not messagebox.askokcancel(
                    "任务进行中",
                    "抓取/下载还在进行中，关闭窗口会中断任务。\n确定要退出吗？"):
                return
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            CONFIG_FILE.write_text(json.dumps({
                "start": self.start_var.get(),
                "end": self.end_var.get(),
                "start_time": self.start_time_var.get(),
                "end_time": self.end_time_var.get(),
                "out": self.out_var.get(),
                "threads": int(self.threads_var.get()),
                "debug_files": bool(self.debug_var.get()),
            }, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass
        if self.running and self.proc is not None:
            try:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)],
                               capture_output=True, timeout=15)
            except Exception:
                pass
        self.root.destroy()


def main():
    selftest = "--selftest" in sys.argv
    selftest_file = None
    if "--selftest-file" in sys.argv:
        i = sys.argv.index("--selftest-file")
        if i + 1 < len(sys.argv):
            selftest_file = Path(sys.argv[i + 1])
    root = tk.Tk()
    app = App(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    if selftest:
        root.after(900, root.destroy)
    root.mainloop()
    if selftest:
        print("SELFTEST_OK")
        if selftest_file:
            try:
                selftest_file.parent.mkdir(parents=True, exist_ok=True)
                selftest_file.write_text("SELFTEST_OK", encoding="utf-8")
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    main()
