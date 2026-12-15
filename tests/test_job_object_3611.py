"""3.6.11: Aether must never outlive the app.

Root cause of the 3.6.10 orphans: the helper was an independent
process whose only way to die was the app's stop path, so a crash, a
kill, or a close that hit its cap left it holding the tunnel ports.
Now every helper is spawned suspended, bound to a Job Object with
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE, then resumed; closing the job
(what the OS does when the app process ends, however it ends) kills
the helper and its own child. These tests run the real spawn path
with a stand-in helper that itself spawns a child, like Psiphon.
"""
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
from unittest import mock

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tunnel

pytestmark = pytest.mark.skipif(
    sys.platform != "win32", reason="Job Objects are Windows-only")

HELPER = r"""
import json, os, subprocess, sys, time
ready = sys.argv[1]
child = subprocess.Popen(
    [sys.executable, "-c", "import time; time.sleep(120)"])
with open(ready, "w", encoding="utf-8") as fh:
    json.dump({"pid": os.getpid(), "child_pid": child.pid}, fh)
time.sleep(120)
"""


def _alive(pid):
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    # PROCESS_QUERY_LIMITED_INFORMATION
    handle = kernel32.OpenProcess(0x1000, False, int(pid))
    if not handle:
        return False
    try:
        code = ctypes.c_ulong(0)
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def _wait_dead(pid, timeout_s=10):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if not _alive(pid):
            return True
        time.sleep(0.1)
    return not _alive(pid)


def _spawn_helper():
    tmp = tempfile.mkdtemp(prefix="job3611-")
    ready = os.path.join(tmp, "ready.json")
    manager = tunnel.TunnelManager(data_dir=tmp)
    manager.bin_path = getattr(sys, "_base_executable", sys.executable)
    manager.build_args = lambda attempt, sni=None: ["-c", HELPER, ready]
    proc = manager._spawn_attempt({"id": "probe", "label": "probe"})
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if os.path.exists(ready):
            with open(ready, encoding="utf-8") as fh:
                info = json.load(fh)
            if info.get("child_pid"):
                return manager, proc, info
        time.sleep(0.1)
    raise AssertionError("helper did not become ready")


def _cleanup(manager, info):
    try:
        manager._release_job()
    except Exception:
        pass
    for pid in (info.get("pid"), info.get("child_pid")):
        if pid and _alive(pid):
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=15)


def test_job_has_kill_on_close_flag():
    job = tunnel._create_kill_on_close_job()
    assert job
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class _IoCounters(ctypes.Structure):
            _fields_ = [(n, ctypes.c_ulonglong) for n in (
                "ReadOperationCount", "WriteOperationCount",
                "OtherOperationCount", "ReadTransferCount",
                "WriteTransferCount", "OtherTransferCount")]

        class _BasicLimit(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", ctypes.c_ulong),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", ctypes.c_ulong),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", ctypes.c_ulong),
                ("SchedulingClass", ctypes.c_ulong),
            ]

        class _ExtendedLimit(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", _BasicLimit),
                ("IoInfo", _IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        info = _ExtendedLimit()
        ok = kernel32.QueryInformationJobObject(
            ctypes.c_void_p(job),
            tunnel._JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(info), ctypes.sizeof(info), None)
        assert ok
        assert info.BasicLimitInformation.LimitFlags & \
            tunnel._JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    finally:
        tunnel._close_win_handle(job)


def test_spawn_binds_helper_and_closing_job_kills_whole_tree():
    manager, proc, info = _spawn_helper()
    try:
        assert manager._job_bound_pid == proc.pid == info["pid"]
        assert _alive(info["pid"]) and _alive(info["child_pid"])
        # Closing the job is exactly what the OS does to the handle
        # when the app process ends - normally, by crash, or killed.
        assert manager._release_job() is True
        assert _wait_dead(info["pid"]), "helper survived job close"
        assert _wait_dead(info["child_pid"]), \
            "helper's child survived job close"
    finally:
        _cleanup(manager, info)


def test_normal_stop_kills_helper_and_releases_job():
    manager, proc, info = _spawn_helper()
    try:
        assert manager._job_bound_pid == proc.pid
        assert manager.stop(deadline_s=5) is True
        assert manager._job_handle is None
        assert _wait_dead(info["pid"])
        assert _wait_dead(info["child_pid"])
    finally:
        _cleanup(manager, info)


def test_assign_failure_still_resumes_and_stop_kills():
    tmp = tempfile.mkdtemp(prefix="job3611-")
    ready = os.path.join(tmp, "ready.json")
    manager = tunnel.TunnelManager(data_dir=tmp)
    manager.bin_path = getattr(sys, "_base_executable", sys.executable)
    manager.build_args = lambda attempt, sni=None: ["-c", HELPER, ready]
    with mock.patch.object(tunnel, "_assign_pid_to_job",
                           return_value=False):
        proc = manager._spawn_attempt({"id": "probe", "label": "probe"})
    info = {}
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and not info.get("child_pid"):
            if os.path.exists(ready):
                with open(ready, encoding="utf-8") as fh:
                    info = json.load(fh)
            time.sleep(0.1)
        # Unbound fallback must not leave the helper suspended forever.
        assert info.get("pid") == proc.pid
        assert manager._job_bound_pid == 0
        assert _alive(info["pid"])
        assert manager.stop(deadline_s=5) is True
        assert _wait_dead(info["pid"])
        assert _wait_dead(info["child_pid"])
    finally:
        _cleanup(manager, info or {"pid": proc.pid})
