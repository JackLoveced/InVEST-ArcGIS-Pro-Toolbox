# -*- coding: utf-8 -*-
"""Subprocess runner executing worker.py inside _invest_env with sanitized env and cancellation."""
import json
import os
import queue
import subprocess
import tempfile
import threading
import time

from . import config

EVENT_PREFIX = "@@INVEST_EVENT@@"
WORKER_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "worker.py")

_DROPDOWN_CACHE = {}


def get_short_path_name(long_path):
    """Return Windows 8.3 short path when available (helps C libs with non-ASCII paths)."""
    if os.name != "nt" or not long_path:
        return long_path
    try:
        import ctypes
        buf_size = ctypes.windll.kernel32.GetShortPathNameW(long_path, None, 0)
        if buf_size:
            buf = ctypes.create_unicode_buffer(buf_size)
            res = ctypes.windll.kernel32.GetShortPathNameW(long_path, buf, buf_size)
            if res:
                return buf.value
    except Exception:
        pass
    return long_path


def build_clean_env(python_exe):
    env = os.environ.copy()
    for key in (
        "GDAL_DATA",
        "GDAL_DRIVER_PATH",
        "PROJ_LIB",
        "PROJ_DATA",
        "PYTHONHOME",
        "PYTHONPATH",
        "PYTHONSTARTUP",
        "CONDA_PREFIX",
        "CONDA_DEFAULT_ENV",
        "CONDA_SHLVL",
    ):
        env.pop(key, None)

    env_dir = config.get_env_dir_from_python(python_exe)
    if env_dir and os.path.isdir(env_dir):
        short_env_dir = get_short_path_name(env_dir)
        prepend = [
            env_dir,
            os.path.join(env_dir, "Library", "bin"),
            os.path.join(env_dir, "Scripts"),
            os.path.join(env_dir, "Library", "usr", "bin"),
            os.path.join(env_dir, "Library", "mingw-w64", "bin"),
        ]
        existing = env.get("PATH", "")
        env["PATH"] = os.pathsep.join(
            [d for d in prepend if os.path.isdir(d)] + ([existing] if existing else [])
        )
        env["CONDA_PREFIX"] = env_dir
        env["_INVEST_ENV_DIR"] = env_dir
        env["_INVEST_ENV_SHORT_DIR"] = short_env_dir

        gdal_data = os.path.join(env_dir, "Library", "share", "gdal")
        proj_data = os.path.join(env_dir, "Library", "share", "proj")
        if os.path.isdir(gdal_data):
            env["GDAL_DATA"] = gdal_data
        if os.path.isdir(proj_data):
            env["PROJ_DATA"] = proj_data
            env["PROJ_LIB"] = proj_data

    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def _kill_process_tree(pid):
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return
        except Exception:
            pass


def _emit_to_messages(messages, level, text):
    if messages is None or not text:
        return
    if level in ("ERROR", "CRITICAL"):
        messages.addErrorMessage(text)
    elif level == "WARNING":
        messages.addWarningMessage(text)
    else:
        messages.addMessage(text)


def run_worker_action(
    action,
    payload=None,
    messages=None,
    check_cancel=True,
    timeout=None,
    python_exe_override=None,
):
    """Execute a worker.py action in the isolated Python runtime and return result dict."""
    python_exe = config.resolve_python_exe(python_exe_override)
    if not python_exe or not os.path.isfile(python_exe):
        raise RuntimeError(
            "未找到可用的 InVEST Python 运行环境 (_invest_env)。请先运行“00. 环境与配置 -> 环境安装、诊断与设置”或双击“一键初始化环境.bat”。"
        )

    payload_fd, payload_path = tempfile.mkstemp(prefix="invest_payload_", suffix=".json")
    try:
        with os.fdopen(payload_fd, "w", encoding="utf-8") as f:
            json.dump(payload or {}, f, ensure_ascii=False)

        cmd = [python_exe, "-u", WORKER_SCRIPT, "--action", action, "--payload", payload_path]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env=build_clean_env(python_exe),
            universal_newlines=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creationflags,
        )

        line_queue = queue.Queue()

        def _reader():
            try:
                for line in proc.stdout:
                    line_queue.put(line)
            finally:
                line_queue.put(None)

        t = threading.Thread(target=_reader, daemon=True)
        t.start()

        arcpy_mod = None
        if check_cancel:
            try:
                import arcpy as _arcpy
                arcpy_mod = _arcpy
            except Exception:
                arcpy_mod = None

        result_data = None
        worker_error = None
        raw_tail = []
        start_ts = time.monotonic()
        eof = False

        while not eof or not line_queue.empty():
            if check_cancel and arcpy_mod is not None:
                try:
                    if arcpy_mod.env.isCancelled:
                        _kill_process_tree(proc.pid)
                        raise RuntimeError("任务已被用户在 ArcGIS Pro 中取消。")
                except RuntimeError:
                    raise
                except Exception:
                    pass

            if timeout is not None and (time.monotonic() - start_ts) > timeout:
                _kill_process_tree(proc.pid)
                raise TimeoutError(
                    "InVEST worker action '{0}' timed out after {1}s".format(action, timeout)
                )

            try:
                line = line_queue.get(timeout=0.25)
            except queue.Empty:
                if proc.poll() is not None and not t.is_alive():
                    break
                continue

            if line is None:
                eof = True
                continue

            stripped = line.rstrip("\r\n")
            if stripped.startswith(EVENT_PREFIX):
                try:
                    evt = json.loads(stripped[len(EVENT_PREFIX):])
                except Exception:
                    continue
                etype = evt.get("type")
                if etype == "log":
                    _emit_to_messages(messages, evt.get("level", "INFO"), evt.get("message", ""))
                elif etype == "result":
                    result_data = evt.get("data")
                elif etype == "error":
                    worker_error = evt
            elif stripped:
                raw_tail.append(stripped)
                if len(raw_tail) > 40:
                    raw_tail.pop(0)

        rc = proc.wait()
        if worker_error is not None:
            err_msg = worker_error.get("error") or "Unknown worker error"
            tb = worker_error.get("traceback") or ""
            raise RuntimeError("{0}\n{1}".format(err_msg, tb).strip())
        if rc != 0:
            tail_txt = "\n".join(raw_tail)
            raise RuntimeError(
                "InVEST worker failed (exit code {0}):\n{1}".format(rc, tail_txt)
            )
        return result_data
    finally:
        try:
            if os.path.exists(payload_path):
                os.remove(payload_path)
        except Exception:
            pass


def fetch_dynamic_dropdowns(model_id, args):
    """Cached wrapper for OptionStringInput.dropdown_function in updateParameters."""
    key = (model_id, json.dumps(args or {}, sort_keys=True, ensure_ascii=False))
    if key in _DROPDOWN_CACHE:
        return _DROPDOWN_CACHE[key]
    try:
        res = run_worker_action(
            "dynamic_dropdowns",
            {"model_id": model_id, "args": args or {}},
            messages=None,
            check_cancel=False,
            timeout=15,
        )
        if isinstance(res, dict):
            _DROPDOWN_CACHE[key] = res
            return res
    except Exception:
        pass
    return {}
