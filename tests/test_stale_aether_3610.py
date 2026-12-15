"""3.6.10: orphaned Aether helpers held every tunnel port, so the
secure connection never came up. The app reaps only its own orphans
(exact binary path, no live translator parent) and free_port falls
back to an OS port when the fixed range is full."""
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tunnel


def _manager():
    m = tunnel.TunnelManager.__new__(tunnel.TunnelManager)
    m.bin_path = r"E:\Kaman AI Translator\Kaman AI Translator\vendor\aether\aether.exe"
    m.proc = None
    m.vendor_dir = None
    m.on_log = None
    m._settings = {}
    return m


OWN = r"E:\Kaman AI Translator\Kaman AI Translator\vendor\aether\aether.exe"
KAMAND = r"E:\KamanTube\Kamand\resources\vendor\aether\aether.exe"


def _reap(rows, parents, current_pid=0):
    m = _manager()
    if current_pid:
        m.proc = mock.Mock(pid=current_pid)
    killed = []

    def fake_run(cmd, **kw):
        killed.append(cmd)
        return mock.Mock(returncode=0)

    with mock.patch.object(tunnel.sys, "platform", "win32"), \
            mock.patch.object(m, "_list_processes", return_value=rows), \
            mock.patch.object(m, "_parent_name",
                              side_effect=lambda ppid: parents.get(ppid, "")), \
            mock.patch.object(tunnel.subprocess, "run", side_effect=fake_run):
        n = m._reap_stale_aether()
    return n, [c[2] for c in killed]


def test_orphan_own_aether_reaped():
    n, pids = _reap([{"pid": 2260, "ppid": 7016, "exe": OWN}], {})
    assert n == 1 and pids == ["2260"]


def test_kamand_aether_never_touched():
    n, pids = _reap([{"pid": 22284, "ppid": 9999, "exe": KAMAND}], {})
    assert n == 0 and pids == []


def test_live_translator_parent_kept():
    n, _ = _reap([{"pid": 3000, "ppid": 4000, "exe": OWN}],
                 {4000: "kaman-ai-translator-3.6.9.exe"})
    assert n == 0


def test_current_proc_kept():
    n, _ = _reap([{"pid": 5000, "ppid": 6000, "exe": OWN}], {},
                 current_pid=5000)
    assert n == 0


def test_reused_parent_pid_still_reaped():
    n, _ = _reap([{"pid": 2260, "ppid": 7016, "exe": OWN}],
                 {7016: "explorer.exe"})
    assert n == 1


def test_free_port_ephemeral_when_range_full():
    m = _manager()
    with mock.patch.object(m, "_port_in_use", return_value=True):
        port = m.free_port()
    assert port not in range(tunnel.PORT_BASE,
                              tunnel.PORT_BASE + tunnel.PORT_SCAN_COUNT)
    assert port > 0


def test_free_port_prefers_range():
    m = _manager()
    with mock.patch.object(m, "_port_in_use",
                           side_effect=lambda p: p != 1835):
        assert m.free_port() == 1835


def test_maybe_reap_throttled():
    m = _manager()
    with mock.patch.object(m, "_reap_stale_aether", return_value=6) as r:
        assert m._maybe_reap_stale_aether() == 6
        assert m._maybe_reap_stale_aether() == 0
        assert r.call_count == 1
