# -*- coding: utf-8 -*-
r"""运行日志 —— 打包版没有控制台, 程序在别人电脑上自己关掉时什么都看不到 (2026-11-22 实遇)。

写到 %APPDATA%\DDCCI-Nanwei\debug.log (超过 1MB 换新, 旧的留一份 debug.old.log):
- faulthandler: 原生崩溃 (ctypes / 驱动 DLL / .NET 里的访问冲突) 也能留下 Python 调用栈
- 未捕获异常 (主线程 + 其它线程)
- 扫描每一步的开始/结束/耗时, 卡死或崩溃时看最后一行就知道死在哪一步
每次写完立刻 flush, 进程被硬杀也不丢。
"""
import datetime
import faulthandler
import os
import platform
import sys
import threading
import time
import traceback

_f = None
_lock = threading.Lock()


def log_dir():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "DDCCI-Nanwei")


def log(msg):
    if _f is None:
        return
    line = "%s [%s] %s\n" % (datetime.datetime.now().strftime("%m-%d %H:%M:%S.%f")[:-3],
                             threading.current_thread().name, msg)
    with _lock:
        try:
            _f.write(line)
            _f.flush()
        except Exception:
            pass


class step:
    """with runlog.step("扫描 gpu 0x5E"): ...  —— 记开始、结束、耗时和异常。"""

    def __init__(self, what):
        self.what = what

    def __enter__(self):
        self.t = time.perf_counter()
        log("开始 " + self.what)
        return self

    def __exit__(self, et, ev, tb):
        ms = (time.perf_counter() - self.t) * 1000
        if et is None:
            log("结束 %s (%.0f ms)" % (self.what, ms))
        else:
            log("异常 %s (%.0f ms): %s: %s" % (self.what, ms, et.__name__, ev))
        return False


def setup(version_text=""):
    """进程一开始就调。失败了也不影响程序本身。"""
    global _f
    try:
        d = log_dir()
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "debug.log")
        if os.path.exists(path) and os.path.getsize(path) > 1024 * 1024:
            old = os.path.join(d, "debug.old.log")
            if os.path.exists(old):
                os.remove(old)
            os.replace(path, old)
        _f = open(path, "a", encoding="utf-8", buffering=1)
        _f.write("\n" + "=" * 60 + "\n")
        faulthandler.enable(_f, all_threads=True)
        # 无控制台打包版 sys.stdout/stderr 可能是 None, 谁往里写都会炸
        if sys.stdout is None:
            sys.stdout = _f
        if sys.stderr is None:
            sys.stderr = _f

        def hook(et, ev, tb):
            log("未捕获异常:\n" + "".join(traceback.format_exception(et, ev, tb)))
        sys.excepthook = hook
        if hasattr(threading, "excepthook"):
            threading.excepthook = lambda a: log("线程 %s 未捕获异常:\n%s" % (
                a.thread.name if a.thread else "?",
                "".join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback))))
        log("启动 %s | Windows %s (%s) | Python %s | %s" % (
            version_text, platform.version(), platform.machine(), platform.python_version(),
            sys.executable))
        return path
    except Exception:
        return None
