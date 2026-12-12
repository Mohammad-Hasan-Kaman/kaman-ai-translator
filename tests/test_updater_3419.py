#!/usr/bin/env python3
"""3.4.19 Task 4 unit tests: psiphon_servers verify/install/entries and
CoreUpdater check/update/backup/restore with a fake fetcher.
The real bundled list is verified when vendor/psiphon_servers.dat exists
(PC repo); elsewhere that one test skips."""
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.error
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import psiphon_servers as ps
import tunnel as tunnel_mod
import updater as upd


def _tmp():
    return tempfile.mkdtemp(prefix="t3419-upd-")


def test_real_bundled_list_verifies():
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(here, "..", "vendor", ps.LIST_FILE),
        os.path.join(here, "..", "psiphon_servers.dat"),
    ]
    packed = None
    for cand in candidates:
        if os.path.isfile(cand):
            packed = open(cand, "rb").read()
            break
    if packed is None:
        print("SKIP real bundled list (not present)")
        return
    _entries, count = ps.verify(packed)
    assert count >= ps.MINIMUM_ENTRIES, count
    # tamper: flip a byte inside the compressed payload
    bad = bytearray(packed)
    bad[len(bad) // 2] ^= 0xFF
    try:
        ps.verify(bytes(bad))
        raise AssertionError("tampered list verified")
    except ps.PsiphonListError:
        pass


def test_install_bundled_freshness_and_entries():
    root = _tmp()
    bundled = os.path.join(root, "vendor")
    active = os.path.join(root, "data", "aether")
    os.makedirs(bundled)
    src = None
    here = os.path.dirname(os.path.abspath(__file__))
    for cand in (os.path.join(here, "..", "vendor", ps.LIST_FILE),
                 os.path.join(here, "..", "psiphon_servers.dat")):
        if os.path.isfile(cand):
            src = cand
            break
    if src is None:
        print("SKIP install_bundled (no real list)")
        return
    shutil.copy2(src, os.path.join(bundled, ps.LIST_FILE))
    stamp = int(time.time()) - 3600
    with open(os.path.join(bundled, ps.STAMP_FILE), "w") as fh:
        fh.write(str(stamp))
    assert ps.install_bundled(bundled, active) is True
    entries = ps.entries_file(active)
    assert entries and os.path.isfile(entries)
    with open(entries, encoding="utf-8") as fh:
        assert ps.entry_count(fh.read()) >= ps.MINIMUM_ENTRIES
    # second run: active is as new as bundled -> no reinstall
    assert ps.install_bundled(bundled, active) is False
    # newer bundled replaces active
    with open(os.path.join(bundled, ps.STAMP_FILE), "w") as fh:
        fh.write(str(stamp + 7200))
    assert ps.install_bundled(bundled, active) is True
    state = ps.list_state(bundled, active)
    assert state["present"] and state["entries"] >= ps.MINIMUM_ENTRIES
    shutil.rmtree(root, ignore_errors=True)


def _fake_aether_zip(version="2.5.0"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for archive_path, _dest in upd.AETHER_FILES:
            archive.writestr(archive_path, f"fake-{version}-{archive_path}")
    return buf.getvalue()


class FakeManager:
    using_tunnel = False

    def __init__(self, health_ok=True):
        self.health_ok = health_ok
        self.ensure_calls = 0
        self.stop_calls = 0

    def http_proxy_url(self):
        return ""

    def ensure(self, mode="auto", provider="gemini", budget_s=None):
        self.ensure_calls += 1
        self.using_tunnel = self.health_ok
        return {"using_tunnel": self.health_ok}

    def stop(self):
        self.stop_calls += 1
        self.using_tunnel = False
        return True

    def stop_for_core_update(self):
        self.stop_calls += 1
        self.using_tunnel = False
        return True


def _make_updater(root, fetcher, manager=None):
    vendor = os.path.join(root, "vendor")
    data = os.path.join(root, "data")
    os.makedirs(os.path.join(vendor, "aether", "pt"), exist_ok=True)
    os.makedirs(os.path.join(vendor, "aether", "LICENSES"), exist_ok=True)
    for _archive_path, dest in upd.AETHER_FILES:
        target = os.path.join(vendor, dest)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w") as fh:
            fh.write("old-" + dest)
    return upd.CoreUpdater(vendor, data, tunnel_manager=manager,
                           fetcher=fetcher), vendor, data


def _github_fetcher(zip_bytes, checksum_ok=True, tag="v2.5.0"):
    digest = hashlib.sha256(zip_bytes).hexdigest()
    if not checksum_ok:
        digest = "0" * 64
    release = {
        "tag_name": tag,
        "assets": [
            {"name": upd.AETHER_ASSET,
             "browser_download_url": "https://example.invalid/aether.zip"},
            {"name": upd.AETHER_CHECKSUM_ASSET,
             "browser_download_url": "https://example.invalid/aether.zip.sha256"},
        ],
    }

    def fetch(url, headers):
        if "api.github.com" in url:
            return 200, {}, json.dumps(release).encode()
        if url.endswith(".sha256"):
            return 200, {}, f"{digest}  {upd.AETHER_ASSET}\n".encode()
        if url.endswith(".zip"):
            return 200, {}, zip_bytes
        return 404, {}, b""

    return fetch


def test_aether_update_happy_path():
    root = _tmp()
    manager = FakeManager(health_ok=True)
    updater, vendor, _data = _make_updater(
        root, _github_fetcher(_fake_aether_zip()), manager)
    updater.aether_current_version = lambda: (2, 4, 0)
    # health reads version from the swapped exe; fake exe is text, so
    # stub the post-swap version read to the new version
    calls = {"n": 0}

    def version_after():
        calls["n"] += 1
        return (2, 4, 0) if calls["n"] == 1 else (2, 5, 0)

    updater.aether_current_version = version_after
    result = updater.update_aether()
    assert result["updated"] and result["to"] == "2.5.0", result
    assert result["verification"] == "sha256"
    with open(os.path.join(vendor, "aether", "aether.exe")) as fh:
        assert fh.read().startswith("fake-2.5.0")
    assert os.path.isdir(result["backup"])
    assert manager.ensure_calls == 1
    shutil.rmtree(root, ignore_errors=True)


def test_aether_checksum_mismatch_refused():
    root = _tmp()
    updater, vendor, _data = _make_updater(
        root, _github_fetcher(_fake_aether_zip(), checksum_ok=False),
        FakeManager())
    updater.aether_current_version = lambda: (2, 4, 0)
    try:
        updater.update_aether()
        raise AssertionError("checksum mismatch accepted")
    except upd.UpdateError as exc:
        assert "checksum" in str(exc)
    with open(os.path.join(vendor, "aether", "aether.exe")) as fh:
        assert fh.read().startswith("old-")
    shutil.rmtree(root, ignore_errors=True)


def test_aether_health_failure_restores_and_stores_failure():
    root = _tmp()
    manager = FakeManager(health_ok=False)
    updater, vendor, _data = _make_updater(
        root, _github_fetcher(_fake_aether_zip()), manager)
    calls = {"n": 0}

    def version_after():
        calls["n"] += 1
        return (2, 4, 0) if calls["n"] == 1 else (2, 5, 0)

    updater.aether_current_version = version_after
    try:
        updater.update_aether()
        raise AssertionError("health failure accepted")
    except upd.UpdateDisruption:
        pass
    with open(os.path.join(vendor, "aether", "aether.exe")) as fh:
        assert fh.read().startswith("old-"), "previous version not restored"
    assert updater.stored_failure() is not None
    shutil.rmtree(root, ignore_errors=True)


def test_psiphon_update_and_restore():
    root = _tmp()
    here = os.path.dirname(os.path.abspath(__file__))
    src = None
    for cand in (os.path.join(here, "..", "vendor", ps.LIST_FILE),
                 os.path.join(here, "..", "psiphon_servers.dat")):
        if os.path.isfile(cand):
            src = cand
            break
    if src is None:
        print("SKIP psiphon update (no real list)")
        return
    packed = open(src, "rb").read()

    def fetch(url, headers):
        return 200, {"last-modified": "Sat, 12 Dec 2026 05:40:00 GMT"}, packed

    updater, vendor, data = _make_updater(root, fetch, FakeManager())
    result = updater.update_psiphon_servers(force=True)
    assert result["updated"] and result["entries"] >= ps.MINIMUM_ENTRIES
    assert result["verification"] == "psiphon-signature"
    entries = ps.entries_file(os.path.join(data, "aether"))
    assert entries and os.path.isfile(entries)

    # tampered download is refused before replacement
    bad = bytearray(packed)
    bad[100] ^= 0xFF

    def fetch_bad(url, headers):
        return 200, {}, bytes(bad)

    updater2, _v, _d = _make_updater(root, fetch_bad, FakeManager())
    try:
        updater2.update_psiphon_servers(force=True)
        raise AssertionError("tampered list accepted")
    except upd.UpdateError:
        pass
    shutil.rmtree(root, ignore_errors=True)


def test_check_reports_both_engines():
    root = _tmp()

    def fetch(url, headers):
        if "api.github.com" in url:
            return _github_fetcher(_fake_aether_zip())(url, headers)
        return 304, {}, b""

    updater, _vendor, _data = _make_updater(root, fetch, FakeManager())
    updater.aether_current_version = lambda: (2, 4, 0)
    rows = updater.check()
    by_id = {row["id"]: row for row in rows}
    assert by_id["aether"]["latest"] == "2.5.0"
    assert by_id["aether"]["update_available"] is True
    assert by_id[ps.LIST_FILE.split(".")[0]]["update_available"] in (True, False)
    shutil.rmtree(root, ignore_errors=True)


def test_corrupt_active_list_replaced_by_bundled():
    root = _tmp()
    bundled = os.path.join(root, "vendor")
    active = os.path.join(root, "data", "aether")
    os.makedirs(bundled)
    os.makedirs(active)
    here = os.path.dirname(os.path.abspath(__file__))
    src = None
    for cand in (os.path.join(here, "..", "vendor", ps.LIST_FILE),
                 os.path.join(here, "..", "psiphon_servers.dat")):
        if os.path.isfile(cand):
            src = cand
            break
    if src is None:
        print("SKIP corrupt active (no real list)")
        return
    shutil.copy2(src, os.path.join(bundled, ps.LIST_FILE))
    stamp = int(time.time()) - 7200
    with open(os.path.join(bundled, ps.STAMP_FILE), "w") as fh:
        fh.write(str(stamp))
    active_path = os.path.join(active, ps.LIST_FILE)
    with open(active_path, "wb") as fh:
        fh.write(b"corrupt")
    newer = stamp + 3600
    os.utime(active_path, (newer, newer))
    assert ps.install_bundled(bundled, active) is True
    entries = ps.entries_file(active)
    assert entries and os.path.isfile(entries)
    shutil.rmtree(root, ignore_errors=True)


def test_updater_vendor_dir_never_mei():
    manager = tunnel_mod.TunnelManager(vendor_dir=os.path.join("repo", "vendor"))
    old_frozen = getattr(tunnel_mod.sys, "frozen", None)
    old_exe = tunnel_mod.sys.executable
    old_meipass = getattr(tunnel_mod.sys, "_MEIPASS", None)
    try:
        tunnel_mod.sys.frozen = True
        tunnel_mod.sys.executable = os.path.join(
            "installed", "kaman-ai-translator-3.4.19.exe")
        tunnel_mod.sys._MEIPASS = os.path.join("temp", "_MEI123")
        assert manager.updater_vendor_dir() == os.path.abspath(
            os.path.join("installed", "vendor"))
    finally:
        if old_frozen is None:
            try:
                del tunnel_mod.sys.frozen
            except AttributeError:
                pass
        else:
            tunnel_mod.sys.frozen = old_frozen
        tunnel_mod.sys.executable = old_exe
        if old_meipass is None:
            try:
                del tunnel_mod.sys._MEIPASS
            except AttributeError:
                pass
        else:
            tunnel_mod.sys._MEIPASS = old_meipass


def test_stop_for_core_update_keeps_manager_restartable():
    manager = tunnel_mod.TunnelManager()
    manager.request_stop()
    assert manager.stop_for_core_update() is True
    assert manager._shutting_down is False
    assert not manager._stop_event.is_set()
    # بستن واقعی برنامه نباید با آپدیت زنده شود
    manager._shutting_down = True
    assert manager.stop_for_core_update() is False
    assert manager._shutting_down is True


def test_fetch_http_error_falls_back_and_no_system_route():
    root = _tmp()
    manager = FakeManager()
    manager.http_proxy_url = lambda: "http://127.0.0.1:1844"
    updater, _vendor, _data = _make_updater(root, None, manager)
    assert updater._routes() == [
        ("tunnel", "http://127.0.0.1:1844"), ("direct", "")]

    class Resp:
        status = 200
        headers = {}

        def read(self):
            return b"ok"

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class Opener:
        def __init__(self, outcome):
            self.outcome = outcome

        def open(self, req, timeout=None):
            if isinstance(self.outcome, BaseException):
                raise self.outcome
            return self.outcome

    outcomes = [
        Opener(urllib.error.HTTPError(
            "https://example.invalid", 403, "blocked", {}, io.BytesIO(b""))),
        Opener(Resp()),
    ]
    old_build = upd.urllib.request.build_opener
    try:
        upd.urllib.request.build_opener = lambda *args: outcomes.pop(0)
        status, _headers, body = updater._fetch("https://example.invalid")
    finally:
        upd.urllib.request.build_opener = old_build
    assert status == 200 and body == b"ok"
    shutil.rmtree(root, ignore_errors=True)


def test_extract_failure_is_not_disruption():
    root = _tmp()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("aether.exe", "only-one-file")
    updater, vendor, _data = _make_updater(
        root, _github_fetcher(buf.getvalue()), FakeManager())
    updater.aether_current_version = lambda: (2, 4, 0)
    try:
        updater.update_aether()
        raise AssertionError("incomplete zip accepted")
    except upd.UpdateDisruption as exc:
        raise AssertionError(f"extract failure became disruption: {exc}")
    except upd.UpdateError:
        pass
    assert updater.stored_failure() is None
    with open(os.path.join(vendor, "aether", "aether.exe")) as fh:
        assert fh.read().startswith("old-")
    shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {name}: {exc!r}")
    print(f"{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
