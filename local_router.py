# -*- coding: utf-8 -*-
"""
local_router — مدیریت سرویس لوکال 9Router برای «تونل برای لوکال‌هاست».

وقتی گزینه روشن است، مترجم تونل خودش را بالا نگه می‌دارد و 9Router را
با پروکسی HTTP همان تونل دوباره اجرا می‌کند تا ترافیک بالادستی‌اش از
تونل برود؛ وقتی خاموش است، 9Router بدون پروکسی (مستقیم) اجرا می‌شود.
این ماژول هیچ وابستگی به Qt ندارد تا بدون پنجره هم قابل تست باشد.

9Router روی http://localhost:20128/v1 سرو می‌دهد و با
NODE_OPTIONS=--use-env-proxy به Node می‌گوید پروکسی محیط را بخواند.
راه‌اندازی موقتِ sidecar قبلی (اتر جدا روی 1851–1854 + تسک
9router-tunnel) با این قابلیت جایگزین می‌شود: migrate_sidecar آن را
جمع می‌کند (9Router متوقف، تسک حذف، اتر sidecar کشته) و بعد از آن
تونلِ مدیریت‌شدهٔ مترجم تنها تونل است. مترجم هرگز پروسسی را که خودش
نساخته نمی‌کشد — به‌جز همین sidecar که برای همین کار ساخته شده بود و
از روی پورت 1854 (بیرون بازهٔ مترجم و کمند) شناخته می‌شود.
"""

import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROUTER_PORT = 20128
ROUTER_API = "http://127.0.0.1:20128/v1/models"
SIDECAR_HTTP_PORT = 1854
SIDECAR_PORTS = (1851, 1852, 1853, 1854)
SIDECAR_TASK = "9router-tunnel"


def _no_window_kwargs():
    """kwargs برای subprocess در ویندوز تا پنجرهٔ کنسول (CMD) چشمک
    نزند (باگ 3.4.14). روی غیرویندوز خالی برمی‌گردد."""
    if sys.platform == "win32":
        return {"creationflags": getattr(
            subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


def _port_listening(port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(1.0)
    try:
        return sock.connect_ex(("127.0.0.1", port)) == 0
    finally:
        sock.close()


def find_node_exe():
    """node.exe: از PATH، وگرنه مسیر پیش‌فرض نصب."""
    for cand in (shutil.which("node"), shutil.which("node.exe"),
                 r"C:\Program Files\nodejs\node.exe",
                 r"C:\Program Files (x86)\nodejs\node.exe"):
        if cand and os.path.isfile(cand):
            return cand
    return None


def find_router_cli():
    """cli.js سراسری 9Router (npm global): از %APPDATA%\npm، وگرنه
    `npm root -g`."""
    appdata = os.environ.get("APPDATA") or ""
    cands = []
    if appdata:
        cands.append(os.path.join(
            appdata, "npm", "node_modules", "9router", "cli.js"))
    try:
        out = subprocess.run(
            ["npm", "root", "-g"], capture_output=True, text=True,
            timeout=15, **_no_window_kwargs())
        root = ((out.stdout or "").strip().splitlines() or [""])[0]
        if root:
            cands.append(os.path.join(root, "9router", "cli.js"))
    except Exception:
        pass
    for cand in cands:
        if cand and os.path.isfile(cand):
            return cand
    return None


def router_processes():
    """node.exe هایی که 9Router را اجرا می‌کنند: [{pid, ppid, cmd}].
    فقط win32؛ جاهای دیگر [] خالی. best-effort."""
    if sys.platform != "win32":
        return []
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process "
             "-Filter \"Name='node.exe'\" | "
             "Select-Object ProcessId,ParentProcessId,CommandLine | "
             "ConvertTo-Csv -NoTypeInformation"],
            capture_output=True, text=True, timeout=20,
            **_no_window_kwargs())
    except Exception:
        return []
    rows = []
    try:
        import csv
        import io
        for row in csv.DictReader(io.StringIO(res.stdout or "")):
            try:
                pid = int(row.get("ProcessId") or 0)
                ppid = int(row.get("ParentProcessId") or 0)
            except (TypeError, ValueError):
                continue
            cmd = row.get("CommandLine") or ""
            if pid and "9router" in cmd.lower():
                rows.append({"pid": pid, "ppid": ppid, "cmd": cmd})
    except Exception:
        return []
    return rows


def _port_owner_pid(port):
    """PID شنوندهٔ پورت (فقط win32؛ جاهای دیگر ۰)."""
    if sys.platform != "win32":
        return 0
    try:
        res = subprocess.run(
            ["netstat", "-ano"], capture_output=True, text=True,
            timeout=15, **_no_window_kwargs())
    except Exception:
        return 0
    for line in (res.stdout or "").splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[-2].upper() != "LISTENING":
            continue
        local = parts[1]
        if not local.endswith(f":{port}"):
            continue
        try:
            return int(parts[-1])
        except ValueError:
            continue
    return 0


def _process_image(pid):
    """نام تصویر پروسس (فقط win32؛ جاهای دیگر '')."""
    if sys.platform != "win32" or not pid:
        return ""
    try:
        res = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=15,
            **_no_window_kwargs())
    except Exception:
        return ""
    try:
        import csv
        import io
        for row in csv.reader(io.StringIO(res.stdout or "")):
            if len(row) >= 2 and row[1].strip() == str(pid):
                return row[0].strip().lower()
    except Exception:
        return ""
    return ""


def _taskkill(pid):
    try:
        subprocess.run(
            ["taskkill", "/F", "/PID", str(pid)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=15, **_no_window_kwargs())
        return True
    except Exception:
        return False


def stop_router(timeout_s=30):
    """9Router را کامل متوقف کن و برگردان True وقتی پورت 20128 آزاد
    شد. اول node های 9Router، بعد — اگر هنوز چیزی گوش می‌دهد — مالک
    پورت."""
    for proc in router_processes():
        _taskkill(proc["pid"])
    deadline = time.monotonic() + max(1, timeout_s)
    while time.monotonic() < deadline:
        if not _port_listening(ROUTER_PORT):
            return True
        owner = _port_owner_pid(ROUTER_PORT)
        if owner:
            _taskkill(owner)
        time.sleep(0.5)
    return not _port_listening(ROUTER_PORT)


def start_router(proxy_url=None):
    """9Router را جدا (بدون کنسول، ماندگار پس از بستن مترجم) اجرا کن.
    proxy_url یعنی با پروکسی تونل (NODE_OPTIONS=--use-env-proxy)؛
    None یعنی مستقیم. برمی‌گرداند {"ok", "pid"/"error"}."""
    node = find_node_exe()
    cli = find_router_cli()
    if not node or not cli:
        return {"ok": False, "error": "router-missing"}
    env = dict(os.environ)
    for key in list(env):
        if key.upper() in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            env.pop(key, None)
    env["NO_PROXY"] = "localhost,127.0.0.1"
    opts = (env.get("NODE_OPTIONS") or "").split()
    if proxy_url:
        if "--use-env-proxy" not in opts:
            opts.append("--use-env-proxy")
        env["HTTPS_PROXY"] = proxy_url
        env["HTTP_PROXY"] = proxy_url
    else:
        opts = [o for o in opts if o != "--use-env-proxy"]
    if opts:
        env["NODE_OPTIONS"] = " ".join(opts)
    else:
        env.pop("NODE_OPTIONS", None)
    kwargs = {"env": env, "stdin": subprocess.DEVNULL,
              "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
              "close_fds": True}
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS)
    try:
        proc = subprocess.Popen(
            [node, cli, "--tray", "--skip-update", "-p",
             str(ROUTER_PORT)], **kwargs)
    except Exception as exc:
        return {"ok": False, "error": f"spawn-failed: {exc}"}
    return {"ok": True, "pid": proc.pid}


def router_models_ok(timeout_s=60):
    """True وقتی /v1/models جواب می‌دهد (بدون پروکسی؛ سرویس لوکال
    است)."""
    req = urllib.request.Request(ROUTER_API, method="GET")
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout_s) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def upstream_connections(pid, proxy_port):
    """اتصال‌های خروجی پروسس 9Router: (tunneled, direct).

    tunneled = اتصال‌های ESTABLISHED به پروکسی لوکال (پورت پروکسی)؛
    direct = اتصال‌های ESTABLISHED به آدرس غیرلوکال. فقط win32؛
    جاهای دیگر (۰، ۰). برای پروب: با تونل روشن باید direct صفر باشد.
    """
    if sys.platform != "win32" or not pid:
        return 0, 0
    try:
        res = subprocess.run(
            ["netstat", "-ano"], capture_output=True, text=True,
            timeout=15, **_no_window_kwargs())
    except Exception:
        return 0, 0
    tunneled = 0
    direct = 0
    for line in (res.stdout or "").splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0].upper() != "TCP":
            continue
        if parts[-2].upper() != "ESTABLISHED":
            continue
        try:
            owner = int(parts[-1])
        except ValueError:
            continue
        if owner != pid:
            continue
        remote = parts[2]
        host, _, port = remote.rpartition(":")
        if host in ("127.0.0.1", "[::1]"):
            if port == str(proxy_port):
                tunneled += 1
            continue
        direct += 1
    return tunneled, direct


def sidecar_aether_pid():
    """PID اتر sidecar قبلی (شنوندهٔ 1854)؛ ۰ وقتی نیست یا مال ما
    نیست. فقط وقتی مالک پورت aether.exe باشد برمی‌گردد."""
    pid = _port_owner_pid(SIDECAR_HTTP_PORT)
    if not pid:
        return 0
    if _process_image(pid) != "aether.exe":
        return 0
    return pid


def migrate_sidecar():
    """sidecar قبلی را جمع کن: 9Router متوقف، تسک 9router-tunnel
    حذف، اتر sidecar (با درختش) کشته. برمی‌گرداند dict با migrated.
    وقتی sidecar نیست، هیچ کاری نمی‌کند."""
    pid = sidecar_aether_pid()
    if not pid:
        return {"ok": True, "migrated": False}
    stop_router()
    if sys.platform == "win32":
        try:
            subprocess.run(
                ["schtasks", "/delete", "/tn", SIDECAR_TASK, "/f"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=20, **_no_window_kwargs())
        except Exception:
            pass
        try:
            subprocess.run(
                ["taskkill", "/F", "/PID", str(pid), "/T"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=15, **_no_window_kwargs())
        except Exception:
            pass
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if not any(_port_listening(p) for p in SIDECAR_PORTS):
            break
        time.sleep(0.5)
    freed = not any(_port_listening(p) for p in SIDECAR_PORTS)
    return {"ok": freed, "migrated": True, "sidecar_pid": pid,
            "ports_free": freed}


def sync_router(desired_proxy, current_proxy=None, force_start=False,
                timeout_s=30):
    """9Router را به وضعیت خواسته‌شده برسان.

    desired_proxy: نشانی پروکسی تونل، یا None برای مستقیم.
    current_proxy: پروکسی‌ای که ما آخرین بار 9Router را با آن اجرا
    کردیم (None یعنی مستقیم، "unknown" یعنی نمی‌دانیم — آن‌وقت اگر
    9Router در حال اجراست، با وضعیت خواسته‌شده از نو اجرا می‌شود).
    وقتی 9Router در حال اجرا نیست و force_start نباشد، کاری نمی‌کند
    (سرویس را کاربر خودش کنترل می‌کند). وقتی تونل پایین است، این تابع
    صدا زده نمی‌شود — 9Router روی پروکسیِ مرده می‌ماند و خطای واضح
    می‌دهد، نه اینکه بی‌صدا به مستقیم برگردد.
    """
    running = _port_listening(ROUTER_PORT) or bool(router_processes())
    if not running:
        if not force_start:
            return {"ok": True, "action": "skipped-not-running"}
        res = start_router(desired_proxy)
        return {"ok": res["ok"], "action": "started",
                "pid": res.get("pid"), "error": res.get("error")}
    if current_proxy == desired_proxy:
        return {"ok": True, "action": "unchanged"}
    if not stop_router(timeout_s=timeout_s):
        return {"ok": False, "action": "stop-failed",
                "error": "router did not stop"}
    res = start_router(desired_proxy)
    return {"ok": res["ok"], "action": "relaunched",
            "pid": res.get("pid"), "error": res.get("error")}
