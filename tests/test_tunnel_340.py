# -*- coding: utf-8 -*-
"""Tunnel 3.4.0: Aether + Psiphon — core, config migration, proxy injection,
the three modes, independence from Kemend, and the both-apps-open
coexistence scenario. Offline: tests/fake_aether.py stands in for the
real Aether binary (same flags, real HTTP CONNECT proxy).
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

_TEST_HOME = tempfile.mkdtemp(prefix="kaman_v340_tunnel_")
os.environ["APPDATA"] = _TEST_HOME
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import kaman_core as core
import tunnel

HERE = os.path.dirname(os.path.abspath(__file__))
FAKE_AETHER = os.path.join(HERE, "fake_aether.py")
PROXY = "http://127.0.0.1:1832"
# Translator port range (separate from Kemend's 1819-1831 by design).
RANGE_LO, RANGE_HI = 1832, 1844


def _proxy_handler_proxies(opener):
    for handler in opener.handlers:
        if isinstance(handler, urllib.request.ProxyHandler):
            return handler.proxies
    return None


def _wait_port_open(port, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(0.5)
        try:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return True
        finally:
            sock.close()
        time.sleep(0.2)
    return False


def _wait_port_closed(port, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(0.5)
        try:
            if sock.connect_ex(("127.0.0.1", port)) != 0:
                return True
        finally:
            sock.close()
        time.sleep(0.2)
    return False


class _TargetHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"target-ok"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def _start_target_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _TargetHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/"


def _fetch_via_proxy(proxy_url, url, timeout=10):
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
    with opener.open(url, timeout=timeout) as resp:
        return resp.status, resp.read()


def _install_fake_aether(tmpdir):
    """Copy the fake binary into the shipped vendor layout.

    On Windows the fake is a Python script, which Windows cannot
    execute as a .exe: a small .bat launcher next to it runs the
    script with the test interpreter (same flags, same behavior).
    """
    vendor = os.path.join(tmpdir, "vendor", "aether")
    os.makedirs(vendor, exist_ok=True)
    dest = os.path.join(vendor, "aether.exe")
    shutil.copyfile(FAKE_AETHER, dest)
    os.chmod(dest, 0o755)
    script = os.path.join(vendor, "fake_aether.py")
    shutil.copyfile(FAKE_AETHER, script)
    if sys.platform != "win32":
        # K8: اگر checkout پایان خط CRLF داشته باشد، shebang روی
        # لینوکس می‌شود `python3\r` و پروسس با کد ۱۲۷ می‌میرد؛
        # پایان خط‌ها را به LF نرمال می‌کنیم تا تست روی هر checkout
        # سبزی باشد (روی ویندوز مسیر .bat است و اثر ندارد).
        for path in (dest, script):
            with open(path, "rb") as fh:
                data = fh.read()
            with open(path, "wb") as fh:
                fh.write(data.replace(b"\r\n", b"\n"))
        os.chmod(dest, 0o755)
    if sys.platform == "win32":
        bat = os.path.join(vendor, "aether.bat")
        with open(bat, "w", encoding="utf-8") as fh:
            fh.write("@echo off\r\n")
            fh.write(f'"{sys.executable}" "%~dp0fake_aether.py" %*\r\n')
    return os.path.join(tmpdir, "vendor")


class TestNormalizeTunnel(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(tunnel.normalize_tunnel(None),
                         {"mode": "auto", "psiphon": True, "region": "",
                          "local_tunnel": False})
        self.assertEqual(tunnel.normalize_tunnel({}),
                         {"mode": "auto", "psiphon": True, "region": "",
                          "local_tunnel": False})

    def test_stored_values_kept(self):
        got = tunnel.normalize_tunnel(
            {"mode": "tunnel", "psiphon": False, "region": "de"})
        self.assertEqual(got, {"mode": "tunnel", "psiphon": False,
                               "region": "DE", "local_tunnel": False})

    def test_invalid_mode_falls_back_to_auto(self):
        got = tunnel.normalize_tunnel({"mode": "warp-only"})
        self.assertEqual(got["mode"], "auto")

    def test_stored_isolation_is_ignored(self):
        # 3.4.16 (ایراد ۶، جایگزین ایراد ۴): بخش جداسازی کامل حذف شد؛
        # مقدار ذخیره‌شدهٔ قدیمی (auto/on/off/نامعتبر) نادیده گرفته
        # می‌شود و کلید isolation اصلاً برنمی‌گردد.
        for value in ("auto", "on", "off", "bogus"):
            got = tunnel.normalize_tunnel({"isolation": value})
            self.assertNotIn("isolation", got)
        self.assertNotIn("isolation", tunnel.normalize_tunnel(None))

    def test_non_dict_falls_back_to_defaults(self):
        self.assertEqual(tunnel.normalize_tunnel("auto")["mode"], "auto")
        self.assertEqual(tunnel.normalize_tunnel(42)["mode"], "auto")

    def test_region_truncated_to_two_chars(self):
        got = tunnel.normalize_tunnel({"region": "deu"})
        self.assertEqual(got["region"], "DE")

    def test_result_is_a_fresh_dict(self):
        got = tunnel.normalize_tunnel(None)
        got["mode"] = "direct"
        self.assertEqual(tunnel.TUNNEL_DEFAULTS["mode"], "auto")


class TestEffectiveBaseUrl(unittest.TestCase):
    def test_default_localhost_base_is_empty_for_gemini(self):
        cfg = dict(core.CONFIG_DEFAULTS, provider="gemini")
        self.assertEqual(tunnel.effective_base_url(cfg), "")

    def test_default_localhost_base_is_empty_for_anthropic(self):
        cfg = dict(core.CONFIG_DEFAULTS, provider="anthropic")
        self.assertEqual(tunnel.effective_base_url(cfg), "")

    def test_anthropic_custom_base_is_used(self):
        cfg = dict(core.CONFIG_DEFAULTS, provider="anthropic",
                   anthropic_base_mode="custom",
                   base_url="https://proxy.example.com")
        self.assertEqual(tunnel.effective_base_url(cfg),
                         "https://proxy.example.com")

    def test_openai_localhost_base_is_used(self):
        cfg = dict(core.CONFIG_DEFAULTS, provider="openai",
                   base_url="http://127.0.0.1:11434/v1")
        self.assertEqual(tunnel.effective_base_url(cfg),
                         "http://127.0.0.1:11434/v1")

    def test_openai_remote_base_is_used(self):
        cfg = dict(core.CONFIG_DEFAULTS, provider="openai",
                   base_url="https://api.example.com/v1")
        self.assertEqual(tunnel.effective_base_url(cfg),
                         "https://api.example.com/v1")

    def test_gemini_custom_endpoint_is_used(self):
        cfg = dict(core.CONFIG_DEFAULTS, provider="gemini",
                   base_url="https://gemini.example.com")
        self.assertEqual(tunnel.effective_base_url(cfg),
                         "https://gemini.example.com")


class TestProviderEndpoint(unittest.TestCase):
    def test_defaults(self):
        url, local = tunnel.provider_endpoint("gemini")
        self.assertEqual(url, "https://generativelanguage.googleapis.com/")
        self.assertFalse(local)
        url, local = tunnel.provider_endpoint("anthropic")
        self.assertEqual(url, "https://api.anthropic.com/")
        self.assertFalse(local)
        url, local = tunnel.provider_endpoint("openai")
        self.assertEqual(url, "http://localhost:11434/")
        self.assertTrue(local)

    def test_loopback_base_url_never_tunnels(self):
        for base in ("http://127.0.0.1:11434/v1",
                     "http://localhost:8080/v1",
                     "http://[::1]:11434/v1"):
            _url, local = tunnel.provider_endpoint("openai", base)
            self.assertTrue(local, base)

    def test_remote_custom_base_url_tunnels(self):
        url, local = tunnel.provider_endpoint(
            "openai", "https://api.example.com/v1")
        self.assertEqual(url, "https://api.example.com/")
        self.assertFalse(local)
        url, local = tunnel.provider_endpoint(
            "anthropic", "https://proxy.example.com")
        self.assertEqual(url, "https://proxy.example.com/")
        self.assertFalse(local)


class TestStatusFromResponse(unittest.TestCase):
    def test_ok_statuses(self):
        for status in (200, 201, 204, 301, 404, 500):
            self.assertTrue(tunnel._status_from_response(status, ""),
                            status)

    def test_geo_blocked_statuses_fail(self):
        self.assertFalse(tunnel._status_from_response(403, ""))
        self.assertFalse(tunnel._status_from_response(451, ""))
        self.assertFalse(tunnel._status_from_response(None, ""))


class TestConfigMigration(unittest.TestCase):
    def setUp(self):
        path = core.config_file_path()
        if os.path.exists(path):
            os.remove(path)

    def test_missing_config_gets_tunnel_defaults(self):
        cfg = core.load_config()
        self.assertEqual(cfg["tunnel"], tunnel.TUNNEL_DEFAULTS)

    def test_old_config_without_tunnel_migrates(self):
        cfg = dict(core.CONFIG_DEFAULTS)
        cfg.pop("tunnel", None)
        core.save_config(cfg)
        restored = core.load_config()
        self.assertEqual(restored["tunnel"], tunnel.TUNNEL_DEFAULTS)

    def test_tunnel_settings_round_trip(self):
        cfg = dict(core.CONFIG_DEFAULTS)
        cfg["tunnel"] = {"mode": "tunnel", "psiphon": True, "region": "DE"}
        core.save_config(cfg)
        restored = core.load_config()
        self.assertEqual(restored["tunnel"],
                         {"mode": "tunnel", "psiphon": True, "region": "DE",
                          "local_tunnel": False})

    def test_invalid_stored_mode_migrates_to_auto(self):
        cfg = dict(core.CONFIG_DEFAULTS)
        cfg["tunnel"] = {"mode": "warp-only", "psiphon": True, "region": ""}
        core.save_config(cfg)
        restored = core.load_config()
        self.assertEqual(restored["tunnel"]["mode"], "auto")


class TestProxyInjection(unittest.TestCase):
    def test_openai_engine_uses_proxy_opener(self):
        engine = core.OpenAICompatEngine(
            "http://127.0.0.1:11434/v1", "key", "model",
            proxy_url=PROXY)
        self.assertEqual(engine.proxy_url, PROXY)
        self.assertEqual(_proxy_handler_proxies(engine._opener),
                         {"http": PROXY, "https": PROXY})

    def test_anthropic_engine_uses_proxy_opener(self):
        engine = core.AnthropicEngine("key", "claude-sonnet-5-5",
                                      proxy_url=PROXY)
        self.assertEqual(engine.proxy_url, PROXY)
        self.assertEqual(_proxy_handler_proxies(engine._opener),
                         {"http": PROXY, "https": PROXY})

    def test_engines_without_proxy_keep_env_proxies(self):
        with mock.patch.object(urllib.request, "getproxies",
                               return_value={}):
            engine = core.OpenAICompatEngine(
                "http://127.0.0.1:11434/v1", "key", "model")
            self.assertEqual(engine.proxy_url, "")
            # urllib drops a ProxyHandler with an empty proxy map, so
            # the opener is plain direct — no proxy handler at all.
            self.assertIsNone(_proxy_handler_proxies(engine._opener))

    def test_make_engine_passes_proxy_to_all_three(self):
        cfg = dict(core.CONFIG_DEFAULTS, provider="openai",
                   base_url="http://127.0.0.1:11434/v1",
                   api_key="k", model="m")
        engine = core.make_engine(cfg, proxy_url=PROXY)
        self.assertEqual(engine.proxy_url, PROXY)

        cfg = dict(core.CONFIG_DEFAULTS, provider="anthropic",
                   api_key="k", model="claude-sonnet-5-5")
        engine = core.make_engine(cfg, proxy_url=PROXY)
        self.assertEqual(engine.proxy_url, PROXY)

        cfg = dict(core.CONFIG_DEFAULTS, provider="gemini",
                   api_key="k", model="gemini-3.8-flash")
        engine = core.make_engine(cfg, proxy_url=PROXY)
        opts = engine.client._api_client._http_options
        self.assertEqual(opts.client_args["proxy"], PROXY)

    def test_make_engine_without_proxy_keeps_old_behavior(self):
        cfg = dict(core.CONFIG_DEFAULTS, provider="openai",
                   base_url="http://127.0.0.1:11434/v1",
                   api_key="k", model="m")
        self.assertEqual(core.make_engine(cfg).proxy_url, "")
        cfg = dict(core.CONFIG_DEFAULTS, provider="anthropic",
                   api_key="k", model="claude-sonnet-5-5")
        self.assertEqual(core.make_engine(cfg).proxy_url, "")

    def test_make_engine_custom_openai_endpoint_gets_proxy(self):
        cfg = dict(core.CONFIG_DEFAULTS, provider="openai",
                   base_url="https://custom.example.com/v1",
                   api_key="k", model="m")
        engine = core.make_engine(cfg, proxy_url=PROXY)
        self.assertEqual(engine.proxy_url, PROXY)
        self.assertEqual(engine.base_url, "https://custom.example.com/v1")


class TestTunnelManagerModes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kaman_v340_mgr_")
        self.mgr = tunnel.TunnelManager(
            vendor_dir=os.path.join(self.tmp, "vendor"),
            data_dir=self.tmp)

    def tearDown(self):
        self.mgr.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_direct_mode_never_spawns(self):
        with mock.patch.object(
                tunnel.TunnelManager, "_spawn_attempt",
                side_effect=AssertionError("must not spawn")):
            route = self.mgr.ensure(mode="direct", provider="gemini")
        self.assertFalse(route["using_tunnel"])
        self.assertIsNone(self.mgr.proc)
        self.assertEqual(route["state"], "direct")

    def test_auto_ir_uses_tunnel(self):
        self.mgr.detect_ip = lambda: {"ip": "1.2.3.4", "country": "IR"}
        self.mgr.verify_direct = lambda url, timeout_s=8: False
        calls = []
        orig = self.mgr.run_attempt

        def fake_run(attempt, timeout_s, sni, targets):
            calls.append(attempt["id"])
            self.mgr.using_tunnel = True
            self.mgr.http_port = 1835
            self.mgr.protocol_label = attempt["label"]
            return {"ok": True}

        self.mgr.run_attempt = fake_run
        # K7: تست نباید به باینری untracked در درخت کاری وابسته
        # باشد؛ find_binary موک می‌شود تا روی checkout تمیز هم
        # سبز باشد (روی PC باینری واقعی هست و همین مسیر می‌رود).
        with mock.patch.object(
                tunnel.TunnelManager, "find_binary",
                return_value=os.path.join(self.tmp, "aether.exe")):
            route = self.mgr.ensure(mode="auto", provider="gemini")
        self.assertTrue(route["using_tunnel"])
        self.assertTrue(calls)
        # نردبان 3.5.0: بعد از رد شدن مسیر عادی، پلهٔ خروجی کشوری
        # gool-GB اول است، نه MASQUE با خروجی ایرانی.
        self.assertEqual(calls[0], "gool-gb")

    def test_auto_us_direct_ok_stays_direct(self):
        self.mgr.detect_ip = lambda: {"ip": "8.8.8.8", "country": "US"}
        self.mgr.verify_direct = lambda url, timeout_s=8: True
        with mock.patch.object(
                tunnel.TunnelManager, "run_attempt",
                side_effect=AssertionError("must not spawn")):
            route = self.mgr.ensure(mode="auto", provider="gemini")
        self.assertFalse(route["using_tunnel"])

    def test_auto_us_direct_fails_goes_tunnel(self):
        self.mgr.detect_ip = lambda: {"ip": "8.8.8.8", "country": "US"}
        self.mgr.verify_direct = lambda url, timeout_s=8: False
        self.mgr.run_attempt = lambda a, t, s, tg: (
            setattr(self.mgr, "using_tunnel", True),
            setattr(self.mgr, "http_port", 1835),
            {"ok": True})[-1]
        # K7: مثل test_auto_ir_uses_tunnel — بدون باینری واقعی هم
        # باید سبز باشد.
        with mock.patch.object(
                tunnel.TunnelManager, "find_binary",
                return_value=os.path.join(self.tmp, "aether.exe")):
            route = self.mgr.ensure(mode="auto", provider="gemini")
        self.assertTrue(route["using_tunnel"])

    def test_budget_caps_total_time(self):
        # K2: با budget_s=0 هیچ تلاشی شروع نمی‌شود و ensure فوراً
        # با خطا برمی‌گردد (سقف کلی، نه سقف هر تلاش).
        self.mgr.detect_ip = lambda: {"ip": "1.2.3.4", "country": "IR"}
        self.mgr.verify_direct = lambda url, timeout_s=8: False
        with mock.patch.object(
                tunnel.TunnelManager, "find_binary",
                return_value=os.path.join(self.tmp, "aether.exe")), \
                mock.patch.object(
                    tunnel.TunnelManager, "run_attempt",
                    side_effect=AssertionError("must not run")):
            start = time.time()
            route = self.mgr.ensure(mode="tunnel", provider="gemini",
                                    budget_s=0)
            elapsed = time.time() - start
        self.assertEqual(route["state"], "error")
        self.assertEqual(self.mgr.last_error, "tunnel-failed")
        self.assertLess(elapsed, 5)

    def test_budget_caps_per_attempt_timeout(self):
        # K2: با بودجهٔ کوتاه، timeout هر تلاش min(120, باقی‌مانده)
        # است — نه ۱۲۰ ثانیهٔ کامل.
        self.mgr.detect_ip = lambda: {"ip": "1.2.3.4", "country": "IR"}
        self.mgr.verify_direct = lambda url, timeout_s=8: False
        seen = []

        def fake_run(attempt, timeout_s, sni, targets):
            seen.append(timeout_s)
            return {"ok": False, "error": "timeout"}

        self.mgr.run_attempt = fake_run
        with mock.patch.object(
                tunnel.TunnelManager, "find_binary",
                return_value=os.path.join(self.tmp, "aether.exe")):
            self.mgr.ensure(mode="tunnel", provider="gemini",
                            budget_s=30)
        self.assertTrue(seen)
        self.assertLessEqual(max(seen), 30)

    def test_on_attempt_reports_failed_attempts(self):
        # K2: بعد از هر تلاش ناموفق، پیشرفت (برچسب، شماره، کل)
        # گزارش می‌شود تا UI وضعیت را نشان بدهد.
        self.mgr.detect_ip = lambda: {"ip": "1.2.3.4", "country": "IR"}
        self.mgr.verify_direct = lambda url, timeout_s=8: False
        self.mgr.run_attempt = lambda a, t, s, tg: {
            "ok": False, "error": "timeout"}
        seen = []
        with mock.patch.object(
                tunnel.TunnelManager, "find_binary",
                return_value=os.path.join(self.tmp, "aether.exe")):
            route = self.mgr.ensure(
                mode="tunnel", provider="gemini",
                on_attempt=lambda label, i, n: seen.append((label, i, n)))
        self.assertEqual(route["state"], "error")
        self.assertTrue(seen)
        total = len(self.mgr.attempts())
        for label, i, n in seen:
            self.assertEqual(n, total)
            self.assertTrue(1 <= i <= total)
        # هر تلاش نردبان دقیقاً یک بار گزارش می‌شود (با ۳ SNI برای
        # MASQUE، گزارش به‌ازای هر SNI است — پس دست‌کم به‌اندازهٔ
        # تعداد تلاش‌هاست).
        self.assertGreaterEqual(len(seen), total)

    def test_request_stop_cancels_ensure(self):
        # K2: لغو وسط نردبان، ensure را با خطای cancelled تمام
        # می‌کند و تلاش بعدی شروع نمی‌شود.
        self.mgr.detect_ip = lambda: {"ip": "1.2.3.4", "country": "IR"}
        self.mgr.verify_direct = lambda url, timeout_s=8: False
        calls = []

        def fake_run(attempt, timeout_s, sni, targets):
            calls.append(attempt["id"])
            self.mgr.request_stop()
            return {"ok": False, "error": "cancelled"}

        self.mgr.run_attempt = fake_run
        with mock.patch.object(
                tunnel.TunnelManager, "find_binary",
                return_value=os.path.join(self.tmp, "aether.exe")):
            route = self.mgr.ensure(mode="tunnel", provider="gemini")
        self.assertEqual(route["state"], "error")
        self.assertEqual(self.mgr.last_error, "cancelled")
        self.assertEqual(len(calls), 1)

    def test_loopback_never_tunnels_and_never_detects_ip(self):
        self.mgr.detect_ip = mock.Mock(
            side_effect=AssertionError("must not detect ip"))
        route = self.mgr.ensure(mode="auto", provider="openai",
                                base_url="http://127.0.0.1:11434/v1")
        self.assertFalse(route["using_tunnel"])
        self.mgr.detect_ip.assert_not_called()

    def test_ladder_with_psiphon(self):
        # نردبان 3.5.0: خروجی کشوری gool-GB اول، تلاش‌های WARP
        # قبلی وسط، زنجیرهٔ سایفون آخر.
        ids = [a["id"] for a in self.mgr.attempts()]
        self.assertEqual(ids, ["gool-gb", "masque-h2", "masque-h3",
                               "wg", "gool", "mim", "psiphon",
                               "psiphon-only"])

    def test_ladder_without_psiphon(self):
        self.mgr._settings = {"mode": "auto", "psiphon": False,
                              "region": ""}
        ids = [a["id"] for a in self.mgr.attempts()]
        self.assertEqual(ids, ["gool-gb", "masque-h2", "masque-h3",
                               "wg", "gool", "mim"])

    def test_build_args_masque_sni_and_ports(self):
        self.mgr.socks_port = 1832
        self.mgr.http_port = 1833
        args = self.mgr.build_args(tunnel.BASE_ATTEMPTS[0],
                                   sni="chatgpt.com")
        self.assertIn("--masque-sni", args)
        self.assertIn("chatgpt.com", args)
        self.assertIn("127.0.0.1:1832", args)
        self.assertIn("127.0.0.1:1833", args)
        self.assertIn("--noize", args)
        self.assertIn("--quick-reconnect", args)

    def test_build_args_psiphon_region(self):
        self.mgr._settings = {"mode": "auto", "psiphon": True,
                              "region": "de"}
        args = self.mgr.build_args(tunnel.PSIPHON_ATTEMPTS[0])
        self.assertIn("--psiphon-region", args)
        self.assertIn("DE", args)
        args = self.mgr.build_args(tunnel.BASE_ATTEMPTS[0])
        self.assertNotIn("--psiphon-region", args)

    def test_masque_sni_rotation(self):
        self.assertEqual(tunnel.TunnelManager.masque_snis_for("1.2.3.4"),
                         ["chatgpt.com", "scopus.com", "sourceforge.net"])
        self.assertEqual(
            tunnel.TunnelManager.masque_snis_for("2001:db8::1"), [None])

    def test_free_port_uses_translator_range(self):
        port = self.mgr.free_port()
        self.assertGreaterEqual(port, RANGE_LO)
        self.assertLessEqual(port, RANGE_HI)

    def test_free_port_skips_occupied_ports(self):
        # اولین پورت آزاد بازه را خودمان اشغال می‌کنیم؛ اگر برنامهٔ
        # واقعی مترجم روی 1832 تونل داشته باشد، تست نباید روی bind
        # بمیرد — موضوع تست رد کردن پورت اشغال است، نه خالی بودن بازه.
        sock = None
        occupied = None
        for candidate in range(RANGE_LO, RANGE_HI + 1):
            trial = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                trial.bind(("127.0.0.1", candidate))
            except OSError:
                trial.close()
                continue
            trial.listen(1)
            sock, occupied = trial, candidate
            break
        if sock is None:
            self.skipTest("translator port range fully occupied")
        try:
            port = self.mgr.free_port()
            self.assertNotEqual(port, occupied)
            self.assertGreaterEqual(port, RANGE_LO)
            self.assertLessEqual(port, RANGE_HI)
        finally:
            sock.close()

    def test_find_binary(self):
        vendor = _install_fake_aether(self.tmp)
        mgr2 = tunnel.TunnelManager(vendor_dir=vendor,
                                    data_dir=self.tmp)
        found = mgr2.find_binary()
        self.assertTrue(found.endswith("aether.exe"))
        self.assertTrue(os.path.isfile(found))
        self.assertTrue(found.startswith(self.tmp))
        # No candidate anywhere -> None (the repo checkout itself
        # ships the real binary, so patch the candidate list here).
        with mock.patch.object(
                tunnel.TunnelManager, "_candidate_binary_paths",
                return_value=[]):
            self.assertIsNone(tunnel.TunnelManager(
                vendor_dir="/nonexistent", data_dir=self.tmp
            ).find_binary())

    def test_no_adopt_method(self):
        # Independence rule (user order 19:32): the translator never
        # adopts another app's tunnel — there is no adopt at all.
        self.assertFalse(hasattr(self.mgr, "adopt_existing"))


class TestAutoLadderFastFail(unittest.TestCase):
    """3.4.5 (TUNNEL-AUTO root cause 2026-12-09): the auto ladder burned
    its whole 240 s budget on the first 4 MASQUE SNI slots (20.2 +
    86.9 + 86.4 + 52.5 s) and never reached the chained-Psiphon
    fallback, although Psiphon connects in ~13-18 s. Deterministic
    verify outcomes must fail fast, a geo-blocked egress must not
    rotate SNIs, and the Psiphon fallback keeps a 60 s reserve."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kaman_v345_fastfail_")
        self.mgr = tunnel.TunnelManager(
            vendor_dir=os.path.join(self.tmp, "vendor"),
            data_dir=self.tmp)

    def tearDown(self):
        self.mgr.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _mock_spawn(self):
        proc = mock.Mock()
        proc.pid = 424242
        proc.poll.return_value = None
        return proc

    def _mock_verify(self, calls, geo_blocked, any_response):
        def fake_verify(proxy, timeout, targets, alive=None):
            calls.append(1)
            self.mgr._last_verify_geo_blocked = geo_blocked
            self.mgr._last_verify_any_response = any_response
            return False
        return fake_verify

    def test_geo_blocked_fails_fast_without_slow_retries(self):
        calls = []
        self.mgr._spawn_attempt = lambda a, s=None: self._mock_spawn()
        self.mgr._port_open = lambda port: True
        self.mgr.verify_proxy = self._mock_verify(calls, True, True)
        result = self.mgr.run_attempt(tunnel.BASE_ATTEMPTS[0], 120, None,
                                      ["https://example.com/"])
        self.assertEqual(result.get("error"), "geo-blocked")
        self.assertEqual(len(calls), 1)

    def test_dead_proxy_gives_up_after_three_silent_rounds(self):
        calls = []
        self.mgr._spawn_attempt = lambda a, s=None: self._mock_spawn()
        self.mgr._port_open = lambda port: True
        self.mgr.verify_proxy = self._mock_verify(calls, False, False)
        result = self.mgr.run_attempt(tunnel.BASE_ATTEMPTS[0], 120, None,
                                      ["https://example.com/"])
        self.assertEqual(result.get("error"), "timeout")
        self.assertEqual(len(calls), 3)

    def test_psiphon_keeps_slow_handshake_allowance(self):
        calls = []
        self.mgr._spawn_attempt = lambda a, s=None: self._mock_spawn()
        self.mgr._port_open = lambda port: True
        self.mgr.verify_proxy = self._mock_verify(calls, False, False)
        result = self.mgr.run_attempt(tunnel.PSIPHON_ATTEMPTS[0], 300,
                                      None, ["https://example.com/"])
        self.assertEqual(result.get("error"), "timeout")
        self.assertEqual(len(calls), 10)

    def test_geo_blocked_skips_sni_rotation(self):
        self.mgr.detect_ip = lambda: {"ip": "1.2.3.4", "country": "IR"}
        self.mgr.verify_direct = lambda url, timeout_s=8: False
        seen = []

        def fake_run(attempt, timeout_s, sni, targets):
            seen.append((attempt["id"], sni))
            if attempt["id"] == "masque-h2":
                return {"ok": False, "error": "geo-blocked"}
            if attempt["id"] == "psiphon":
                self.mgr.using_tunnel = True
                self.mgr.http_port = 1835
                self.mgr.protocol_label = attempt["label"]
                return {"ok": True}
            return {"ok": False, "error": "timeout"}

        self.mgr.run_attempt = fake_run
        with mock.patch.object(
                tunnel.TunnelManager, "find_binary",
                return_value=os.path.join(self.tmp, "aether.exe")):
            route = self.mgr.ensure(mode="auto", provider="gemini")
        self.assertTrue(route["using_tunnel"])
        h2_calls = [s for a, s in seen if a == "masque-h2"]
        self.assertEqual(len(h2_calls), 1)
        self.assertIn("psiphon", [a for a, _s in seen])

    def test_verify_requires_provider_answer_when_strict(self):
        # Provider probe times out while the tunnel comes up, generic
        # target answers: verify must NOT pass on the generic target
        # alone, or a geo-blocked egress would be accepted unseen.
        def fake_get(url, timeout_s, proxy=None, no_proxy=False):
            if "generativelanguage" in url:
                return None
            return 204, ""

        with mock.patch.object(tunnel, "_http_get",
                               side_effect=fake_get):
            ok = self.mgr.verify_proxy(
                "http://127.0.0.1:1833", 3,
                ["https://generativelanguage.googleapis.com/",
                 "https://www.google.com/generate_204"])
        self.assertFalse(ok)

    def test_verify_passes_when_provider_answers(self):
        # Provider root answers without a geo-block (404 on the API
        # root counts as reachable): verify may pass.
        def fake_get(url, timeout_s, proxy=None, no_proxy=False):
            if "generativelanguage" in url:
                return 404, "not found"
            return 204, ""

        with mock.patch.object(tunnel, "_http_get",
                               side_effect=fake_get):
            ok = self.mgr.verify_proxy(
                "http://127.0.0.1:1833", 10,
                ["https://generativelanguage.googleapis.com/",
                 "https://www.google.com/generate_204"])
        self.assertTrue(ok)

    def test_budget_reserves_sixty_seconds_for_psiphon(self):
        self.mgr.detect_ip = lambda: {"ip": "1.2.3.4", "country": "IR"}
        self.mgr.verify_direct = lambda url, timeout_s=8: False
        seen = []

        def fake_run(attempt, timeout_s, sni, targets):
            seen.append((attempt["id"], timeout_s))
            return {"ok": False, "error": "timeout"}

        self.mgr.run_attempt = fake_run
        with mock.patch.object(
                tunnel.TunnelManager, "find_binary",
                return_value=os.path.join(self.tmp, "aether.exe")):
            self.mgr.ensure(mode="tunnel", provider="gemini",
                            budget_s=90)
        first = [t for a, t in seen if a == "masque-h2"][0]
        self.assertLessEqual(first, 30)
        self.assertGreaterEqual(first, 20)


class TestRefreshNoDeadlock(unittest.TestCase):
    """3.4.6 (GUI tunnel never came up, 2026-12-10): refresh() held the
    plain Lock while _refresh_locked() called ensure(), which tried to
    re-acquire the same Lock -- the 45 s timer thread deadlocked on its
    first tick, the pill stayed 'direct' forever, no aether child ever
    spawned, and every later ensure() (key-page worker, test
    connection, batch) blocked until its own watchdog fired. The lock
    must be re-entrant."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kaman_v346_refresh_")
        self.mgr = tunnel.TunnelManager(
            vendor_dir=os.path.join(self.tmp, "vendor"),
            data_dir=self.tmp)
        self.mgr._detect_ip_run = lambda: {"ip": "46.34.173.222",
                                           "country": "IR", "city": ""}
        self.mgr.verify_direct = lambda url, timeout_s=8: False
        self.mgr._system_vpn_active = lambda: True
        self.mgr.run_attempt = lambda a, t, s, tg: {"ok": False,
                                                    "error": "timeout"}
        self.mgr.find_binary = lambda: os.path.join(self.tmp, "aether.exe")

    def tearDown(self):
        self.mgr.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_refresh_returns_when_tunnel_needed(self):
        box = {}
        th = threading.Thread(
            target=lambda: box.update({"route": self.mgr.refresh()}),
            daemon=True)
        th.start()
        th.join(timeout=10)
        self.assertFalse(th.is_alive(), "refresh() deadlocked")
        self.assertEqual(box["route"]["state"], "error")
        self.assertEqual(box["route"]["error"], "tunnel-failed")

    def test_ensure_still_works_after_refresh(self):
        self.mgr.refresh()
        route = self.mgr.ensure(mode="auto", provider="gemini")
        self.assertEqual(route["error"], "tunnel-failed")


class TestDirectTeardown(unittest.TestCase):
    """3.4.8 PILL-TEARDOWN (run2f, 2026-12-10): saving direct never
    reached the tunnel manager -- SettingsDialog.save() only wrote
    the config file and on_settings_saved() never touched the
    manager, while the 45 s refresh() only read the manager's own
    stale _settings (mode=auto from the last ensure). The aether
    child (pid 26376) survived a confirmed direct save for 320 s
    and the pill stayed on 'secure connection'. Saving direct must
    now kill the child and flip the pill to 'direct'."""

    DIRECT = {"mode": "direct", "psiphon": False, "region": ""}
    AUTO = {"mode": "auto", "psiphon": True, "region": ""}

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kaman_v348_teardown_")
        self.mgr = tunnel.TunnelManager(
            vendor_dir=os.path.join(self.tmp, "vendor"),
            data_dir=self.tmp)
        self.mgr.detect_ip = lambda: {"ip": "1.2.3.4", "country": "IR"}
        self.mgr.verify_direct = lambda url, timeout_s=8: False
        self.child = None

    def tearDown(self):
        self.mgr.stop()
        if self.child is not None and self.child.poll() is None:
            self.child.terminate()
            try:
                self.child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.child.kill()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _bring_tunnel_up(self):
        """تونلِ بالا را شبیه‌سازی کن: یک فرزند واقعی (نه aether)
        که مدیر مالکش است، با همان وضعیتی که ensure() بعد از
        اتصال موفق می‌گذارد."""
        self.child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(120)"])
        self.mgr.proc = self.child
        self.mgr.using_tunnel = True
        self.mgr.is_active = True
        self.mgr.http_port = 1835
        self.mgr.socks_port = 1832
        self.mgr.protocol_label = "Psiphon in tunnel"
        self.mgr._settings = dict(self.AUTO)

    def _assert_child_dead(self):
        deadline = time.time() + 5
        while time.time() < deadline:
            if self.child.poll() is not None:
                return
            time.sleep(0.1)
        self.fail("aether child still alive after direct teardown")

    def test_apply_settings_direct_kills_child_and_flips_state(self):
        self._bring_tunnel_up()
        route = self.mgr.apply_settings(self.DIRECT)
        self.assertEqual(route["state"], "direct")
        self.assertFalse(route["using_tunnel"])
        self.assertIsNone(self.mgr.proc)
        self.assertEqual(self.mgr.http_proxy_url(), "")
        self._assert_child_dead()

    def test_refresh_with_direct_cfg_kills_child(self):
        # کمربند دوم: تیک دوره‌ای هم باید با کانفیگ تازه teardown
        # کند، نه فقط با کپیِ کهنهٔ _settings.
        self._bring_tunnel_up()
        route = self.mgr.refresh(tunnel_cfg=self.DIRECT)
        self.assertEqual(route["state"], "direct")
        self.assertFalse(route["using_tunnel"])
        self.assertIsNone(self.mgr.proc)
        self.assertEqual(self.mgr._settings["mode"], "direct")
        self._assert_child_dead()

    def test_bare_refresh_honours_stored_direct_settings(self):
        # وقتی تنظیمات direct ذخیره شده، refresh() بدون آرگومان هم
        # باید teardown کند (در run2f دقیقاً همین ذخیره هرگز اتفاق
        # نیفتاد، پس refresh تا ۳۲۰ ثانیه هیچ نکرد).
        self._bring_tunnel_up()
        self.mgr._settings = tunnel.normalize_tunnel(self.DIRECT)
        route = self.mgr.refresh()
        self.assertEqual(route["state"], "direct")
        self.assertIsNone(self.mgr.proc)
        self._assert_child_dead()

    def test_apply_settings_direct_while_ensure_in_flight(self):
        # نردبان ensure() در ترد دیگری قفل را گرفته: apply_settings
        # نباید روی ترد UI قفل کند؛ تنظیمات ذخیره می‌شود، توقف
        # خواسته می‌شود و تیک بعدی refresh teardown را تمام می‌کند.
        # (قفل RLock است و در همان ترد دوباره گرفته می‌شود، پس
        # نگه‌داشتنش باید از ترد دیگر باشد.)
        self._bring_tunnel_up()
        acquired = threading.Event()
        release = threading.Event()

        def _hold_lock():
            self.mgr._lock.acquire()
            acquired.set()
            release.wait(timeout=10)
            self.mgr._lock.release()

        holder = threading.Thread(target=_hold_lock, daemon=True)
        holder.start()
        self.assertTrue(acquired.wait(timeout=5))
        try:
            route = self.mgr.apply_settings(self.DIRECT)
        finally:
            release.set()
            holder.join(timeout=5)
        self.assertIsNone(route)
        self.assertEqual(self.mgr._settings["mode"], "direct")
        self.assertTrue(self.mgr._stop_event.is_set())
        # فرزند هنوز زنده است (قفل دست نردبان بود)؛ تیک بعدی
        # باید بکشدش.
        self.assertIsNone(self.child.poll())
        route = self.mgr.refresh()
        self.assertEqual(route["state"], "direct")
        self.assertIsNone(self.mgr.proc)
        self._assert_child_dead()

    def test_apply_settings_non_direct_keeps_tunnel(self):
        self._bring_tunnel_up()
        route = self.mgr.apply_settings(self.AUTO)
        self.assertIsNone(route)
        self.assertTrue(self.mgr.using_tunnel)
        self.assertIs(self.mgr.proc, self.child)
        self.assertIsNone(self.child.poll())

    def test_apply_settings_non_direct_change_cancels_in_flight(self):
        # TWO-STEP (3.4.10, run2h): ذخیرهٔ اول auto با psiphon=False
        # نردبان BASE-تنها را استارت زد؛ ذخیرهٔ دوم (psiphon=True)
        # فقط در فایل نشست و نردبان در حال اجرا آن را ندید — تا
        # ۶۰۳ ثانیه بالا نیامد. حالا ذخیره‌ای که psiphon را عوض
        # می‌کند و نردبان در ترد دیگری قفل را گرفته، باید نردبان را
        # لغو کند تا ensure بعدی با تنظیمات تازه کار کند.
        self._bring_tunnel_up()
        self.mgr._settings = tunnel.normalize_tunnel(
            dict(self.AUTO, psiphon=False))
        acquired = threading.Event()
        release = threading.Event()

        def _hold_lock():
            self.mgr._lock.acquire()
            acquired.set()
            release.wait(timeout=10)
            self.mgr._lock.release()

        holder = threading.Thread(target=_hold_lock, daemon=True)
        holder.start()
        self.assertTrue(acquired.wait(timeout=5))
        try:
            route = self.mgr.apply_settings(self.AUTO)
        finally:
            release.set()
            holder.join(timeout=5)
        self.assertIsNone(route)
        self.assertTrue(self.mgr._settings["psiphon"])
        self.assertTrue(self.mgr._stop_event.is_set())
        # فرزند هنوز زنده است (قفل دست نردبان بود)؛ نردبان لغو شده
        # و ensure بعدی باید با تنظیمات تازه (سایفون در نردبان)
        # کار کند.
        self.assertIsNone(self.child.poll())
        self.assertIn("psiphon",
                      [a["id"] for a in self.mgr.attempts()])
        calls = []

        def fake_run(attempt, timeout_s, sni, targets):
            calls.append(attempt["id"])
            self.mgr.using_tunnel = True
            self.mgr.http_port = 1835
            self.mgr.protocol_label = attempt["label"]
            return {"ok": True}

        self.mgr.using_tunnel = False
        self.mgr.http_port = 0
        self.mgr.run_attempt = fake_run
        with mock.patch.object(
                tunnel.TunnelManager, "find_binary",
                return_value=os.path.join(self.tmp, "aether.exe")):
            route = self.mgr.ensure(mode="auto", provider="gemini")
        self.assertTrue(route["using_tunnel"])
        self.assertTrue(calls)
        self.assertNotEqual(self.mgr.last_error, "cancelled")

    def test_apply_settings_non_direct_unchanged_does_not_cancel(self):
        # ذخیرهٔ بی‌ربط (هیچ کلید نردبانی عوض نشده) نباید نردبان
        # در حال اجرا را بلغزاند — فقط ذخیره می‌شود.
        self._bring_tunnel_up()
        acquired = threading.Event()
        release = threading.Event()

        def _hold_lock():
            self.mgr._lock.acquire()
            acquired.set()
            release.wait(timeout=10)
            self.mgr._lock.release()

        holder = threading.Thread(target=_hold_lock, daemon=True)
        holder.start()
        self.assertTrue(acquired.wait(timeout=5))
        try:
            route = self.mgr.apply_settings(self.AUTO)
        finally:
            release.set()
            holder.join(timeout=5)
        self.assertIsNone(route)
        self.assertFalse(self.mgr._stop_event.is_set())
        self.assertTrue(self.mgr.using_tunnel)
        self.assertIsNone(self.child.poll())


class TestRecipeFirstLadder(unittest.TestCase):
    """3.4.10: بالاآمدن سرد ۳۲۰–۴۸۰ ثانیه‌ای — نردبان همیشه از اول
    می‌رفت (۵ تلاش WARP-تنها که روی این شبکه جواب نداده‌اند) و آخر
    به سایفون می‌رسید، در حالی که _save_recipe() از 3.4.0 روی هر
    موفقیت رسپی را می‌نوشت و هیچ‌جا خوانده نمی‌شد. حالا تلاشِ موفقِ
    دفعهٔ قبل اول می‌آید؛ نردبان کامل به‌عنوان fallback می‌ماند.
    3.5.0 (نردبان مسیرها): رسپی دیگر جلوتر از پلهٔ خروجی کشوری
    gool-GB نمی‌آید و به جای دوم می‌رود تا ترتیب عادی ← خروجی
    کشوری ← سایفون حفظ شود."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kaman_v3410_recipe_")
        self.mgr = tunnel.TunnelManager(
            vendor_dir=os.path.join(self.tmp, "vendor"),
            data_dir=self.tmp)

    def tearDown(self):
        self.mgr.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write_recipe(self, content):
        path = os.path.join(self.mgr.data_dir(), "recipe.json")
        with open(path, "w", encoding="utf-8") as fh:
            if isinstance(content, str):
                fh.write(content)
            else:
                json.dump(content, fh)

    def _ids(self):
        return [a["id"] for a in self.mgr.attempts()]

    def test_recipe_psiphon_moves_second_after_country_exit(self):
        self._write_recipe({"attempt": "psiphon", "at": 1234567890})
        ids = self._ids()
        self.assertEqual(ids[:2], ["gool-gb", "psiphon"])
        self.assertEqual(sorted(ids), sorted(
            ["gool-gb", "masque-h2", "masque-h3", "wg", "gool", "mim",
             "psiphon", "psiphon-only"]))
        self.assertEqual(len(ids), len(set(ids)))

    def test_recipe_middle_attempt_moves_second(self):
        self._write_recipe({"attempt": "wg", "at": 1234567890})
        self.assertEqual(self._ids(),
                         ["gool-gb", "wg", "masque-h2", "masque-h3",
                          "gool", "mim", "psiphon", "psiphon-only"])

    def test_recipe_country_exit_stays_first(self):
        self._write_recipe({"attempt": "gool-gb", "at": 1})
        self.assertEqual(self._ids(),
                         ["gool-gb", "masque-h2", "masque-h3", "wg",
                          "gool", "mim", "psiphon", "psiphon-only"])

    def test_recipe_unknown_id_keeps_order(self):
        self._write_recipe({"attempt": "no-such-attempt", "at": 1})
        self.assertEqual(self._ids(),
                         ["gool-gb", "masque-h2", "masque-h3", "wg",
                          "gool", "mim", "psiphon", "psiphon-only"])

    def test_recipe_missing_keeps_order(self):
        self.assertEqual(self._ids(),
                         ["gool-gb", "masque-h2", "masque-h3", "wg",
                          "gool", "mim", "psiphon", "psiphon-only"])

    def test_recipe_corrupt_keeps_order(self):
        self._write_recipe("{not json")
        self.assertEqual(self._ids(),
                         ["gool-gb", "masque-h2", "masque-h3", "wg",
                          "gool", "mim", "psiphon", "psiphon-only"])

    def test_recipe_non_dict_keeps_order(self):
        self._write_recipe("[1, 2, 3]")
        self.assertEqual(self._ids(),
                         ["gool-gb", "masque-h2", "masque-h3", "wg",
                          "gool", "mim", "psiphon", "psiphon-only"])

    def test_recipe_psiphon_ignored_when_psiphon_off(self):
        self._write_recipe({"attempt": "psiphon", "at": 1})
        self.mgr._settings = {"mode": "auto", "psiphon": False,
                              "region": ""}
        self.assertEqual(self._ids(),
                         ["gool-gb", "masque-h2", "masque-h3", "wg",
                          "gool", "mim"])

    def test_ensure_tries_country_exit_before_recipe_psiphon(self):
        # نردبان 3.5.0: حتی با رسپیِ سایفون، پلهٔ خروجی کشوری اول
        # آزموده می‌شود و رسپی بلافاصله بعد از آن می‌آید.
        self._write_recipe({"attempt": "psiphon", "at": 1})
        self.mgr.detect_ip = lambda: {"ip": "1.2.3.4", "country": "IR"}
        self.mgr.verify_direct = lambda url, timeout_s=8: False
        calls = []

        def fake_run(attempt, timeout_s, sni, targets):
            calls.append(attempt["id"])
            if attempt["id"] == "gool-gb":
                return {"ok": False, "error": "geo-blocked"}
            self.mgr.using_tunnel = True
            self.mgr.http_port = 1835
            self.mgr.protocol_label = attempt["label"]
            return {"ok": True}

        self.mgr.run_attempt = fake_run
        with mock.patch.object(
                tunnel.TunnelManager, "find_binary",
                return_value=os.path.join(self.tmp, "aether.exe")):
            route = self.mgr.ensure(mode="auto", provider="gemini")
        self.assertTrue(route["using_tunnel"])
        self.assertEqual(calls, ["gool-gb", "psiphon"])


class TestStalePsiphonReap(unittest.TestCase):
    """3.4.11 (پروب 3.4.10، ۲۰۲۶-۱۲-۱۰): فرزند سایفونِ یک رانِ قبلی
    (‏PID 1236‎، والد مرده) قفل datastore را ~۲٫۵ ساعت نگه داشت و هر
    تلاش سایفونِ بعد با tryDatastoreOpenDB timeout مرد. پیش از هر تلاش
    سایفون، یتیم‌های خودمان (باینری خودمان + والدِ aether زنده نیست)
    کشته می‌شوند؛ فرزند برنامهٔ دیگر هرگز لمس نمی‌شود."""

    PS_CSV = ('"ProcessId","ParentProcessId","ExecutablePath"\r\n'
              '"1236","24896","C:\\Users\\Nik\\AppData\\Local\\Temp\\'
              '_MEI000069ac2\\vendor\\aether\\pt\\psiphon-tunnel-core.exe"\r\n'
              '"2345","9999","C:\\Users\\Nik\\kaman-ai-translator\\vendor\\'
              'aether\\pt\\psiphon-tunnel-core.exe"\r\n'
              '"3456","7777","C:\\Tools\\PattN\\psiphon-tunnel-core.exe"\r\n'
              '"4567","27504","C:\\Users\\Nik\\AppData\\Local\\Temp\\'
              '_MEI000069ac2\\vendor\\aether\\pt\\psiphon-tunnel-core.exe"\r\n')

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kaman_v3411_reap_")
        self.mgr = tunnel.TunnelManager(
            vendor_dir=os.path.join(self.tmp, "vendor"),
            data_dir=self.tmp)

    def tearDown(self):
        self.mgr.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, calls, tasklist_rows):
        """subprocess.run را موک کن: powershell لیست را می‌دهد، tasklist
        والد را می‌گوید، taskkill ثبت می‌شود."""
        def fake_run(argv, **kwargs):
            calls.append(argv)
            if argv[0] == "powershell":
                return mock.Mock(stdout=self.PS_CSV, returncode=0)
            if argv[0] == "tasklist":
                pid = argv[2].split()[-1]
                image = tasklist_rows.get(pid, "")
                out = (f'"{image}","{pid}","Console","1","1,000 K"\r\n'
                       if image else "INFO: No tasks are running.\r\n")
                return mock.Mock(stdout=out, returncode=0)
            return mock.Mock(stdout="", returncode=0)
        return fake_run

    def test_reap_kills_only_own_binary_with_dead_parent(self):
        # 1236: باینری خودمان + والد مرده -> کشته می‌شود.
        # 2345: باینری خودمان + والد زندهٔ غیر-aether -> کشته می‌شود.
        # 3456: باینری برنامهٔ دیگر -> دست نمی‌خورد.
        # 4567: باینری خودمان + والد aether زنده -> دست نمی‌خورد.
        calls = []
        tasklist_rows = {"24896": "", "9999": "explorer.exe",
                         "7777": "", "27504": "aether.exe"}
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(tunnel.subprocess, "run",
                                  side_effect=self._run(calls,
                                                        tasklist_rows)):
            killed = self.mgr._reap_stale_psiphon()
        taskkills = [c for c in calls if c[0] == "taskkill"]
        self.assertEqual(killed, 2)
        self.assertEqual(sorted(c[-1] for c in taskkills), ["1236", "2345"])

    def test_reap_noop_when_no_psiphon_processes(self):
        calls = []
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(tunnel.subprocess, "run",
                                  side_effect=self._run(calls, {})):
            with mock.patch.object(
                    tunnel.TunnelManager, "_list_psiphon_processes",
                    return_value=[]):
                killed = self.mgr._reap_stale_psiphon()
        self.assertEqual(killed, 0)
        self.assertFalse([c for c in calls if c[0] == "taskkill"])

    def test_reap_ignores_enumeration_failure(self):
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(tunnel.subprocess, "run",
                                  side_effect=OSError("no powershell")):
            killed = self.mgr._reap_stale_psiphon()
        self.assertEqual(killed, 0)

    def test_reap_is_noop_off_windows(self):
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch.object(tunnel.subprocess, "run") as run_mock:
            killed = self.mgr._reap_stale_psiphon()
        self.assertEqual(killed, 0)
        run_mock.assert_not_called()

    def test_run_attempt_reaps_before_psiphon(self):
        reaped = []
        self.mgr._reap_stale_psiphon = lambda: reaped.append(1) or 0
        self.mgr._spawn_attempt = lambda a, s=None: self._mock_spawn()
        self.mgr._port_open = lambda port: True
        self.mgr.verify_proxy = lambda *a, **k: False
        self.mgr.run_attempt(tunnel.PSIPHON_ATTEMPTS[0], 5, None,
                             ["https://example.com/"])
        self.assertEqual(len(reaped), 1)

    def _mock_spawn(self):
        proc = mock.Mock()
        proc.pid = 424242
        proc.poll.return_value = None
        return proc

    def test_verify_stops_when_process_dies(self):
        # پروسس وسط verify مرده: verify همان دور اول برمی‌گردد و هیچ
        # مقصدی را پروب نمی‌کند.
        fetched = []
        with mock.patch.object(
                tunnel, "_http_get",
                side_effect=lambda *a, **k: fetched.append(1) or (204, "")):
            ok = self.mgr.verify_proxy(
                "http://127.0.0.1:1835", 15,
                ["https://www.google.com/generate_204"],
                alive=lambda: False)
        self.assertFalse(ok)
        self.assertEqual(fetched, [])

    def test_run_attempt_fails_fast_when_proc_dies(self):
        # پروسس پیش از verify مرده: «process exited» بدون هیچ verify.
        proc = mock.Mock()
        proc.pid = 424242
        proc.poll.return_value = 1
        self.mgr._spawn_attempt = lambda a, s=None: proc
        self.mgr._port_open = lambda port: True
        verified = []
        self.mgr.verify_proxy = lambda *a, **k: verified.append(1) or True
        started = time.time()
        result = self.mgr.run_attempt(tunnel.BASE_ATTEMPTS[0], 120, None,
                                      ["https://example.com/"])
        self.assertEqual(result.get("error"), "process exited")
        self.assertEqual(verified, [])
        self.assertLess(time.time() - started, 10)


class TestFailureCooldown(unittest.TestCase):
    """3.4.12 (OPS-14 روی 3.4.11): با fail-fast نردبان در ~۹ ثانیه
    می‌مرد و تیکِ ۴۵ ثانیه‌ای پیش از نمونه‌برداری درایور نردبان تازه
    ساخته بود، پس pill به‌جای حالتِ پایانی «در حال اتصال…» بود.
    پس از شکستِ کاملِ نردبان، مانیتور دوره‌ای ۱۲۰ ثانیه مکث می‌کند و
    pill روی «اتصال امن نشد» می‌ماند؛ تلاشِ صریحِ کاربر و ذخیرهٔ
    تازهٔ تنظیمات از مکث رد می‌شوند و لغو، مکث نمی‌سازد."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kaman_v3412_cool_")
        self.mgr = tunnel.TunnelManager(
            vendor_dir=os.path.join(self.tmp, "vendor"),
            data_dir=self.tmp)
        self.mgr.detect_ip = lambda: {"ip": "1.2.3.4", "country": "IR"}
        self.mgr.verify_direct = lambda url, timeout_s=8: False
        self.calls = []

        def fake_run(attempt, timeout_s, sni, targets):
            self.calls.append(attempt["id"])
            return {"ok": False, "error": "timeout"}

        self.mgr.run_attempt = fake_run

    def tearDown(self):
        self.mgr.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _fail_once(self):
        with mock.patch.object(
                tunnel.TunnelManager, "find_binary",
                return_value=os.path.join(self.tmp, "aether.exe")):
            route = self.mgr.ensure(mode="auto", provider="gemini")
        self.assertEqual(route["state"], "error")
        self.assertIsNotNone(self.mgr._last_failure_at)

    def _cfg(self):
        return {"mode": "auto", "psiphon": True, "region": ""}

    def test_refresh_holds_error_state_during_cooldown(self):
        self._fail_once()
        before = len(self.calls)
        out = self.mgr.refresh(tunnel_cfg=self._cfg())
        self.assertEqual(out["state"], "error")
        self.assertEqual(len(self.calls), before)

    def test_refresh_retries_after_cooldown_expires(self):
        self._fail_once()
        self.mgr._last_failure_at = (
            time.monotonic() - tunnel.TUNNEL_FAILURE_COOLDOWN_S - 1)
        before = len(self.calls)
        out = self.mgr.refresh(tunnel_cfg=self._cfg())
        self.assertEqual(out["state"], "error")
        self.assertGreater(len(self.calls), before)

    def test_settings_save_clears_cooldown(self):
        self._fail_once()
        self.mgr.apply_settings({"mode": "tunnel", "psiphon": True,
                                 "region": ""})
        self.assertIsNone(self.mgr._last_failure_at)
        before = len(self.calls)
        self.mgr.refresh(tunnel_cfg=self._cfg())
        self.assertGreater(len(self.calls), before)

    def test_direct_ensure_bypasses_cooldown(self):
        self._fail_once()
        before = len(self.calls)
        with mock.patch.object(
                tunnel.TunnelManager, "find_binary",
                return_value=os.path.join(self.tmp, "aether.exe")):
            self.mgr.ensure(mode="tunnel", provider="gemini",
                            force=True)
        self.assertGreater(len(self.calls), before)

    def test_cancelled_ensure_sets_no_cooldown(self):
        def fake_cancel(attempt, timeout_s, sni, targets):
            self.calls.append(attempt["id"])
            self.mgr.request_stop()
            return {"ok": False, "error": "cancelled"}

        self.mgr.run_attempt = fake_cancel
        with mock.patch.object(
                tunnel.TunnelManager, "find_binary",
                return_value=os.path.join(self.tmp, "aether.exe")):
            route = self.mgr.ensure(mode="auto", provider="gemini")
        self.assertEqual(route["state"], "error")
        self.assertIsNone(self.mgr._last_failure_at)


class TestKeyPageTunnelProvider(unittest.TestCase):
    """3.4.13 (OPS-13 روی 3.4.11): موتورِ لوکال (OpenAI روی
    127.0.0.1:20128) باعث می‌شد ensure() با is_local بی‌صدا برگردد و
    تونلِ صفحهٔ کلید هرگز بالا نیاید — دکمهٔ enable ترد را روشن
    می‌کرد ولی هیچ aetherای اسپاون نمی‌شد و صفحه در ۶۰۰ ثانیه باز
    نشد. صفحهٔ کلید راه‌دور است، پس برای موتور لوکال به Gemini
    برمی‌گردیم تا تونل ساخته شود."""

    def test_local_openai_falls_back_to_gemini(self):
        self.assertEqual(
            tunnel.key_page_tunnel_provider(
                "openai", "http://127.0.0.1:20128/v1"),
            ("gemini", ""))

    def test_default_openai_ollama_falls_back_to_gemini(self):
        self.assertEqual(
            tunnel.key_page_tunnel_provider("openai", ""),
            ("gemini", ""))

    def test_localhost_anthropic_base_falls_back_to_gemini(self):
        self.assertEqual(
            tunnel.key_page_tunnel_provider(
                "anthropic", "http://localhost:8080/v1"),
            ("gemini", ""))

    def test_remote_openai_unchanged(self):
        self.assertEqual(
            tunnel.key_page_tunnel_provider(
                "openai", "https://api.openai.com/v1"),
            ("openai", "https://api.openai.com/v1"))

    def test_gemini_unchanged(self):
        self.assertEqual(
            tunnel.key_page_tunnel_provider("gemini", ""),
            ("gemini", ""))


class TestNoConsoleWindow(unittest.TestCase):
    """3.4.14: همهٔ هلپرهای کنسولی ویندوز (powershell/tasklist/
    taskkill) بدون CREATE_NO_WINDOW یک پنجرهٔ CMD باز و بسته
    می‌کردند — دو فراخوانی _system_vpn_active در هر _emit موقع باز
    شدن برنامه، و taskkill موقع کشتن aether موقع کار. هر
    subprocess.run در tunnel.py باید creationflags را بگیرد؛
    _spawn_attempt و launch_key_page از قبل داشتند."""

    EXPECTED = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kaman_v3414_nowin_")
        self.mgr = tunnel.TunnelManager(
            vendor_dir=os.path.join(self.tmp, "vendor"),
            data_dir=self.tmp)

    def tearDown(self):
        self.mgr.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _assert_no_window(self, calls):
        self.assertTrue(calls, "no subprocess.run call was made")
        for argv, kwargs in calls:
            self.assertIn("creationflags", kwargs, argv[0])
            self.assertEqual(kwargs["creationflags"], self.EXPECTED,
                             argv[0])

    def test_system_vpn_check_spawns_without_window(self):
        calls = []

        def fake_run(argv, **kwargs):
            calls.append((argv, kwargs))
            return mock.Mock(stdout="", returncode=0)

        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(tunnel.subprocess, "run",
                                  side_effect=fake_run), \
                mock.patch("urllib.request.getproxies",
                           return_value={}):
            self.assertFalse(self.mgr._system_vpn_active())
        self.assertEqual([c[0][0] for c in calls],
                         ["powershell", "tasklist"])
        self._assert_no_window(calls)

    def test_aether_env_always_strips_system_proxy_vars(self):
        # 3.4.16 (ایراد ۶): پروسس تونل همیشه از متغیرهای پروکسی VPN
        # سیستم جدا ساخته می‌شود — دیگر هیچ کلید isolationای نیست که
        # این را خاموش کند؛ _aether_env همیشه dict برمی‌گرداند، نه None.
        fake_env = {"PATH": "C:\\Windows", "HTTP_PROXY": "http://1.2.3.4:8080",
                    "HTTPS_PROXY": "http://1.2.3.4:8080",
                    "ALL_PROXY": "socks5://1.2.3.4:1080",
                    "AETHER_FOO": "1"}
        with mock.patch.dict(tunnel.os.environ, fake_env, clear=True):
            env = self.mgr._aether_env()
        self.assertIsInstance(env, dict)
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "AETHER_FOO"):
            self.assertNotIn(key, env)
        self.assertEqual(env["NO_PROXY"], "localhost,127.0.0.1")
        self.assertEqual(env["PATH"], "C:\\Windows")

    def test_list_psiphon_processes_spawns_without_window(self):
        calls = []

        def fake_run(argv, **kwargs):
            calls.append((argv, kwargs))
            return mock.Mock(stdout="\"ProcessId\",\"ParentProcessId\","
                             "\"ExecutablePath\"\r\n", returncode=0)

        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(tunnel.subprocess, "run",
                                  side_effect=fake_run):
            self.assertEqual(self.mgr._list_psiphon_processes(), [])
        self._assert_no_window(calls)

    def test_parent_check_spawns_without_window(self):
        calls = []

        def fake_run(argv, **kwargs):
            calls.append((argv, kwargs))
            return mock.Mock(stdout="INFO: No tasks are running.\r\n",
                             returncode=0)

        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(tunnel.subprocess, "run",
                                  side_effect=fake_run):
            self.assertFalse(self.mgr._parent_is_live_aether(4242))
        self._assert_no_window(calls)

    def test_kill_proc_spawns_without_window(self):
        calls = []
        proc = mock.Mock()
        proc.poll.return_value = None
        proc.pid = 4242
        self.mgr.proc = proc

        def fake_run(argv, **kwargs):
            calls.append((argv, kwargs))
            return mock.Mock(stdout="", returncode=0)

        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(tunnel.subprocess, "run",
                                  side_effect=fake_run):
            self.mgr._kill_proc()
        self.assertEqual([c[0][0] for c in calls], ["taskkill"])
        self._assert_no_window(calls)

    def test_reap_spawns_without_window(self):
        calls = []
        tasklist_rows = {"24896": "", "9999": "explorer.exe",
                         "7777": "", "27504": "aether.exe"}

        def fake_run(argv, **kwargs):
            calls.append((argv, kwargs))
            if argv[0] == "powershell":
                return mock.Mock(
                    stdout=TestStalePsiphonReap.PS_CSV, returncode=0)
            if argv[0] == "tasklist":
                pid = argv[2].split()[-1]
                image = tasklist_rows.get(pid, "")
                out = (f'"{image}","{pid}","Console","1","1,000 K"\r\n'
                       if image else "INFO: No tasks are running.\r\n")
                return mock.Mock(stdout=out, returncode=0)
            return mock.Mock(stdout="", returncode=0)

        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(tunnel.subprocess, "run",
                                  side_effect=fake_run):
            killed = self.mgr._reap_stale_psiphon()
        self.assertEqual(killed, 2)
        self.assertTrue(any(c[0][0] == "taskkill" for c in calls))
        self._assert_no_window(calls)


class TestProxyValidation(unittest.TestCase):
    def test_valid_proxy_urls(self):
        for url in ("http://127.0.0.1:1835",
                    "http://proxy.example.com:8080",
                    "https://proxy.example.com:8443",
                    "socks5://127.0.0.1:1080",
                    "socks://127.0.0.1:1080"):
            self.assertTrue(tunnel.is_valid_proxy_url(url), url)

    def test_invalid_proxy_urls(self):
        for url in ("", "   ", "127.0.0.1:1835", "example.com",
                    "ftp://proxy.example.com:21",
                    "http://", "http://exa mple.com:8080",
                    "http://127.0.0.1:1835/x y"):
            self.assertFalse(tunnel.is_valid_proxy_url(url), url)

    def test_key_page_proxy_rejects_bad_manual(self):
        # K13: نشانی دستی بی‌معنی به مرورگر فرستاده نمی‌شود.
        cfg = {"provider": "gemini", "gemini_proxy": "not a proxy"}
        manager = mock.Mock()
        manager.http_proxy_url.return_value = "http://127.0.0.1:1835"
        proxy, via = tunnel.key_page_proxy(cfg, manager)
        self.assertEqual((proxy, via), ("", "bad_manual"))


class TestResolveProxy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kaman_v340_resolve_")
        self.mgr = tunnel.TunnelManager(
            vendor_dir=os.path.join(self.tmp, "vendor"),
            data_dir=self.tmp)

    def tearDown(self):
        self.mgr.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_manual_gemini_proxy_wins_without_tunnel(self):
        cfg = dict(core.CONFIG_DEFAULTS, provider="gemini",
                   gemini_proxy="http://127.0.0.1:9999")
        with mock.patch.object(
                tunnel.TunnelManager, "ensure",
                side_effect=AssertionError("must not ensure")):
            proxy, route = tunnel.resolve_proxy(cfg, manager=self.mgr)
        self.assertEqual(proxy, "http://127.0.0.1:9999")
        self.assertEqual(route["via"], "manual")

    def test_local_server_is_direct_without_tunnel(self):
        cfg = dict(core.CONFIG_DEFAULTS, provider="openai",
                   base_url="http://127.0.0.1:11434/v1")
        with mock.patch.object(
                tunnel.TunnelManager, "ensure",
                side_effect=AssertionError("must not ensure")):
            proxy, route = tunnel.resolve_proxy(cfg, manager=self.mgr)
        self.assertEqual(proxy, "")
        self.assertEqual(route["via"], "direct")

    def test_tunnel_route_returns_proxy(self):
        self.mgr.ensure = lambda **kw: {"using_tunnel": True,
                                        "state": "tunnel"}
        self.mgr.http_port = 1835
        self.mgr.using_tunnel = True
        cfg = dict(core.CONFIG_DEFAULTS, provider="gemini")
        proxy, route = tunnel.resolve_proxy(cfg, manager=self.mgr)
        self.assertEqual(proxy, "http://127.0.0.1:1835")
        self.assertEqual(route["via"], "tunnel")

    def test_gemini_default_config_is_not_treated_as_local(self):
        # Regression: CONFIG_DEFAULTS carries the OpenAI localhost
        # base_url; for Gemini that must not mean "local" or the
        # tunnel would never engage for Gemini/Anthropic.
        self.mgr.ensure = lambda **kw: {"using_tunnel": True,
                                        "state": "tunnel"}
        self.mgr.http_port = 1835
        self.mgr.using_tunnel = True
        cfg = dict(core.CONFIG_DEFAULTS, provider="gemini")
        self.assertEqual(cfg.get("base_url"), "http://localhost:11434/v1")
        proxy, route = tunnel.resolve_proxy(cfg, manager=self.mgr)
        self.assertEqual(proxy, "http://127.0.0.1:1835")
        self.assertEqual(route["via"], "tunnel")

    def test_local_server_tears_down_stale_tunnel(self):
        # 3.4.16 (pill وابسته به ارائه‌دهنده): تونلِ بالا مالِ
        # gemini بود؛ با عوض شدن به سرور لوکال، pill باید همان‌جا
        # «مستقیم» شود، نه اینکه روی «اتصال امن» بماند.
        self.mgr.using_tunnel = True
        self.mgr.http_port = 1835
        self.mgr._route_provider = "gemini"
        self.mgr._route_base_url = ""
        self.mgr._route_mode = "auto"
        cfg = dict(core.CONFIG_DEFAULTS, provider="openai",
                   base_url="http://127.0.0.1:11434/v1")
        proxy, route = tunnel.resolve_proxy(cfg, manager=self.mgr)
        self.assertEqual(proxy, "")
        self.assertEqual(route["via"], "direct")
        self.assertFalse(self.mgr.using_tunnel)
        self.assertEqual(self.mgr._route_provider, "openai")

    def test_manual_proxy_tears_down_stale_tunnel(self):
        self.mgr.using_tunnel = True
        self.mgr.http_port = 1835
        self.mgr._route_provider = "gemini"
        self.mgr._route_base_url = ""
        self.mgr._route_mode = "auto"
        cfg = dict(core.CONFIG_DEFAULTS, provider="gemini",
                   gemini_proxy="http://127.0.0.1:9999")
        proxy, route = tunnel.resolve_proxy(cfg, manager=self.mgr)
        self.assertEqual(proxy, "http://127.0.0.1:9999")
        self.assertFalse(self.mgr.using_tunnel)

    def test_ensure_tunnel_forced_direct_returns_empty(self):
        cfg = dict(core.CONFIG_DEFAULTS, provider="gemini",
                   tunnel={"mode": "direct", "psiphon": True, "region": ""})
        self.assertEqual(tunnel.ensure_tunnel_forced(cfg, manager=self.mgr),
                         "")


class TestProviderAwarePill(unittest.TestCase):
    """3.4.16: pill وابسته به ارائه‌دهندهٔ فعلی است، نه فقط به اینکه
    تونل بالاست یا نه. تونلِ بالا مالِ تصمیمِ ارائه‌دهندهٔ قبلی است؛
    ensure() با ارائه‌دهندهٔ دیگر باید مستقیمِ او را دوباره بسنجد:
    مستقیمِ تازه → تخریب + «مستقیم»، مسدود → همان تونل می‌ماند.
    مانیتور دوره‌ای هم دیگر geminiِ ثابت را نمی‌سنجد."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kaman_v3416_pill_")
        self.mgr = tunnel.TunnelManager(
            vendor_dir=os.path.join(self.tmp, "vendor"),
            data_dir=self.tmp)
        # تونلِ بالا برای gemini را شبیه‌سازی کن (بدون اسپاون aether).
        self.mgr.using_tunnel = True
        self.mgr.http_port = 1835
        self.mgr.is_active = True
        self.mgr._route_provider = "gemini"
        self.mgr._route_base_url = ""
        self.mgr._route_mode = "auto"
        self.mgr.detect_ip = lambda: {"ip": "1.2.3.4", "country": "DE"}

    def tearDown(self):
        self.mgr.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_same_provider_keeps_tunnel_without_reprobe(self):
        def _boom(url):
            raise AssertionError("must not probe the same provider")
        self.mgr.verify_direct = _boom
        route = self.mgr.ensure(mode="auto", provider="gemini")
        self.assertTrue(route["using_tunnel"])
        self.assertEqual(route["state"], "tunnel")

    def test_switch_to_directly_reachable_tears_down(self):
        self.mgr.verify_direct = lambda url: True
        route = self.mgr.ensure(mode="auto", provider="openai",
                                base_url="https://api.example.com")
        self.assertFalse(self.mgr.using_tunnel)
        self.assertEqual(route["state"], "direct")
        self.assertEqual(self.mgr._route_provider, "openai")

    def test_switch_to_blocked_keeps_tunnel(self):
        self.mgr.verify_direct = lambda url: False
        route = self.mgr.ensure(mode="auto", provider="anthropic")
        self.assertTrue(self.mgr.using_tunnel)
        self.assertEqual(route["state"], "tunnel")
        self.assertEqual(self.mgr._route_provider, "anthropic")

    def test_switch_to_local_tears_down(self):
        route = self.mgr.ensure(mode="auto", provider="openai",
                                base_url="http://127.0.0.1:11434/v1")
        self.assertFalse(self.mgr.using_tunnel)
        self.assertEqual(route["state"], "direct")

    def test_refresh_uses_current_provider_not_hardcoded_gemini(self):
        self.mgr.using_tunnel = False
        self.mgr._route_provider = None
        seen = {}

        def fake_ensure(mode, provider, base_url="", **kw):
            seen.update(mode=mode, provider=provider, base_url=base_url)
            return {"state": "error"}

        self.mgr.ensure = fake_ensure
        self.mgr.detect_ip = lambda: {"ip": "1.2.3.4", "country": "IR"}
        self.mgr.refresh(provider="openai",
                         base_url="https://api.example.com")
        self.assertEqual(seen.get("provider"), "openai")
        self.assertEqual(seen.get("base_url"), "https://api.example.com")


class _FakeAetherCase(unittest.TestCase):
    """Base for tests that really spawn the fake Aether binary."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kaman_v340_fake_")
        self.vendor = _install_fake_aether(self.tmp)
        self.data = os.path.join(self.tmp, "data")
        self.mgr = tunnel.TunnelManager(vendor_dir=self.vendor,
                                        data_dir=self.data)
        if sys.platform == "win32":
            # Windows cannot execute the .py fake as an .exe; run it
            # through the .bat launcher (same flags, same behavior).
            self.mgr.bin_path = os.path.join(
                self.vendor, "aether", "aether.bat")
        self.server, self.target_url = _start_target_server()

    def tearDown(self):
        self.mgr.stop()
        try:
            self.server.shutdown()
            self.server.server_close()
        except Exception:
            pass
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestFakeAetherIntegration(_FakeAetherCase):
    def test_run_attempt_spawns_own_proxy_and_passes_traffic(self):
        result = self.mgr.run_attempt(tunnel.BASE_ATTEMPTS[0], 60, None,
                                      [self.target_url])
        try:
            self.assertTrue(result.get("ok"), result)
            self.assertTrue(self.mgr.using_tunnel)
            self.assertGreaterEqual(self.mgr.socks_port, RANGE_LO)
            self.assertLessEqual(self.mgr.socks_port, RANGE_HI)
            self.assertGreaterEqual(self.mgr.http_port, RANGE_LO)
            self.assertLessEqual(self.mgr.http_port, RANGE_HI)
            self.assertNotEqual(self.mgr.socks_port, self.mgr.http_port)
            proxy = self.mgr.http_proxy_url()
            status, body = _fetch_via_proxy(proxy, self.target_url)
            self.assertEqual(status, 200)
            self.assertEqual(body, b"target-ok")
            self.assertTrue(self.mgr.verify_proxy(proxy, 15,
                                                  [self.target_url]))
        finally:
            owned = self.mgr.proc
            owned_port = self.mgr.http_port
            self.mgr.stop()
            if owned is not None:
                self.assertIsNotNone(owned.poll())
            self.assertTrue(_wait_port_closed(owned_port, timeout=5))

    def test_ensure_tunnel_mode_end_to_end(self):
        self.mgr.detect_ip = lambda: {"ip": "8.8.8.8", "country": "US"}
        self.mgr._fetch_exit_ip = lambda: None
        real_verify = tunnel.TunnelManager.verify_proxy
        self.mgr.verify_proxy = (
            lambda proxy, timeout, targets, alive=None: real_verify(
                self.mgr, proxy, timeout, [self.target_url],
                alive=alive))
        route = self.mgr.ensure(mode="tunnel", provider="gemini")
        try:
            self.assertTrue(route["using_tunnel"], route)
            proxy = self.mgr.http_proxy_url()
            self.assertTrue(proxy.startswith("http://127.0.0.1:18"))
            status, body = _fetch_via_proxy(proxy, self.target_url)
            self.assertEqual((status, body), (200, b"target-ok"))
        finally:
            self.mgr.stop()

    def test_stop_kills_only_the_owned_process(self):
        result = self.mgr.run_attempt(tunnel.BASE_ATTEMPTS[0], 60, None,
                                      [self.target_url])
        self.assertTrue(result.get("ok"), result)
        owned = self.mgr.proc
        self.assertIsNotNone(owned)
        self.assertIsNone(owned.poll())
        http_port = self.mgr.http_port
        self.mgr.stop()
        self.assertIsNotNone(owned.poll())
        self.assertTrue(_wait_port_closed(http_port, timeout=5))


class TestCoexistence(_FakeAetherCase):
    """Both apps open at once (user note 19:38): Kemend's tunnel and the
    translator's tunnel must not interfere — each runs its own Aether on
    its own port, with its own WARP identity and data dir, and closing
    one must not kill the other's tunnel."""

    # Kemend's range (1819-1831); the simulated Kemend tunnel takes
    # two ports that are actually bindable right now, so a real Kemend
    # tunnel — or a leftover listener from an earlier test — can never
    # make this test bind-fail.
    KEMEND_RANGE = (1819, 1831)

    def _bindable_port_in_kemend_range(self, exclude=frozenset()):
        for port in range(self.KEMEND_RANGE[0], self.KEMEND_RANGE[1] + 1):
            if port in exclude:
                continue
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
            finally:
                sock.close()
        return None

    def setUp(self):
        super().setUp()
        self.kemend_data = os.path.join(self.tmp, "kemend-data")
        os.makedirs(self.kemend_data, exist_ok=True)
        self.kemend_socks = self._bindable_port_in_kemend_range()
        self.kemend_http = self._bindable_port_in_kemend_range(
            exclude={self.kemend_socks})
        self.assertIsNotNone(self.kemend_socks)
        self.assertIsNotNone(self.kemend_http)
        # Simulate Kemend's running tunnel: a fake Aether on Kemend's
        # range, with its own data dir.
        self.kemend_proc = subprocess.Popen(
            [sys.executable, FAKE_AETHER,
             "--bind", f"127.0.0.1:{self.kemend_socks}",
             "--http-proxy", f"127.0.0.1:{self.kemend_http}"],
            cwd=self.kemend_data,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.assertTrue(_wait_port_open(self.kemend_socks, timeout=10))
        self.assertTrue(_wait_port_open(self.kemend_http, timeout=10))

    def tearDown(self):
        try:
            if self.kemend_proc.poll() is None:
                self.kemend_proc.terminate()
                try:
                    self.kemend_proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.kemend_proc.kill()
        except Exception:
            pass
        super().tearDown()

    def _stub_network(self):
        self.mgr.detect_ip = lambda: {"ip": "8.8.8.8", "country": "US"}
        self.mgr._fetch_exit_ip = lambda: None
        real_verify = tunnel.TunnelManager.verify_proxy
        self.mgr.verify_proxy = (
            lambda proxy, timeout, targets, alive=None: real_verify(
                self.mgr, proxy, timeout, [self.target_url],
                alive=alive))

    def test_translator_ignores_kemend_range(self):
        # Even with Kemend's tunnel up on its range, the translator's
        # free-port scan stays inside its own 1832-1844 range.
        port = self.mgr.free_port()
        self.assertGreaterEqual(port, RANGE_LO)
        self.assertLessEqual(port, RANGE_HI)
        self.assertNotIn(port, (self.kemend_socks, self.kemend_http))

    def test_both_tunnels_up_independent(self):
        self._stub_network()
        route = self.mgr.ensure(mode="tunnel", provider="gemini")
        try:
            self.assertTrue(route["using_tunnel"], route)
            # Own ports, inside the translator range — never Kemend's.
            self.assertGreaterEqual(self.mgr.http_port, RANGE_LO)
            self.assertLessEqual(self.mgr.http_port, RANGE_HI)
            self.assertGreaterEqual(self.mgr.socks_port, RANGE_LO)
            self.assertLessEqual(self.mgr.socks_port, RANGE_HI)
            self.assertNotIn(self.mgr.http_port,
                             (self.kemend_socks, self.kemend_http))
            # Own process, own WARP identity folder.
            self.assertIsNotNone(self.mgr.proc)
            self.assertNotEqual(self.mgr.proc.pid, self.kemend_proc.pid)
            self.assertNotEqual(os.path.abspath(self.mgr.data_dir()),
                                os.path.abspath(self.kemend_data))
            # Both tunnels pass real traffic at the same time.
            status, body = _fetch_via_proxy(self.mgr.http_proxy_url(),
                                            self.target_url)
            self.assertEqual((status, body), (200, b"target-ok"))
            kemend_proxy = f"http://127.0.0.1:{self.kemend_http}"
            status, body = _fetch_via_proxy(kemend_proxy, self.target_url)
            self.assertEqual((status, body), (200, b"target-ok"))
        finally:
            owned = self.mgr.proc
            owned_port = self.mgr.http_port
            self.mgr.stop()
            # Closing the translator kills only its own Aether.
            if owned is not None:
                self.assertIsNotNone(owned.poll())
            self.assertTrue(_wait_port_closed(owned_port, timeout=5))
            # Kemend's tunnel is untouched: process alive, ports open,
            # still passing traffic.
            self.assertIsNone(self.kemend_proc.poll())
            self.assertTrue(_wait_port_open(self.kemend_http, timeout=5))
            status, body = _fetch_via_proxy(
                f"http://127.0.0.1:{self.kemend_http}", self.target_url)
            self.assertEqual((status, body), (200, b"target-ok"))

    def test_stop_without_own_tunnel_touches_nothing(self):
        self.mgr.stop()
        self.assertIsNone(self.kemend_proc.poll())
        self.assertTrue(_wait_port_open(self.kemend_http, timeout=5))


class TestCleanShutdown3415(unittest.TestCase):
    """3.4.15 (هشدار «Failed to remove temporary directory» موقع بستن
    3.4.14): بعد از مرگ پروسس پایتون، aether یتیم (PID 11812) و
    فرزند سایفونش (PID 6608) زنده ماندند و چون تصویرشان داخل
    _MEI000017982 بود، bootloader نتوانست پوشهٔ موقت را پاک کند —
    با handle64 ثابت شد هیچ هندل فایل دیگری _MEI را نگه نمی‌داشت
    و با کشتن یتیم‌ها پوشه پاک شد. stop() قدیمی فقط taskkill را
    شلیک می‌کرد: نه منتظر مرگ می‌ماند، نه سایفون را می‌کشت، نه به
    نردبان می‌گفت بایستد، و باینری هم از داخل _MEI اجرا می‌شد."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kaman_v3415_shutdown_")
        self.mgr = tunnel.TunnelManager(
            vendor_dir=os.path.join(self.tmp, "vendor"),
            data_dir=self.tmp)

    def tearDown(self):
        self.mgr.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_find_binary_prefers_installed_copy_when_frozen(self):
        # نصب‌شده: کپیِ کنار exe بر _MEI می‌چربد. (مسیر مورد انتظار
        # را مثل خود کد می‌سازیم: abspath روی لینوکس «C:/…» را
        # نسبی می‌بیند.)
        exe = os.path.join("C:" + os.sep, "App", "kaman.exe")
        installed = os.path.join(
            os.path.dirname(os.path.abspath(exe)),
            "vendor", "aether", "aether.exe")
        with mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "executable", exe), \
                mock.patch.object(
                    tunnel.os.path, "isfile",
                    side_effect=lambda p: p == installed):
            self.assertEqual(self.mgr.find_binary(), installed)

    def test_find_binary_falls_back_to_meipass_when_no_installed_copy(self):
        # portable: کنار exe کپی نیست — _MEI مثل قبل.
        mei = os.path.join(self.tmp, "_MEI99999")
        expected = os.path.join(mei, "vendor", "aether", "aether.exe")
        with mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "executable",
                                  os.path.join(self.tmp, "kaman.exe")), \
                mock.patch.object(sys, "_MEIPASS", mei, create=True), \
                mock.patch.object(
                    tunnel.os.path, "isfile",
                    side_effect=lambda p: p == expected):
            self.assertEqual(self.mgr.find_binary(), expected)

    def test_find_binary_dev_uses_vendor_dir(self):
        # dev (غیرfrozen): vendor ریپو، بدون دخالت sys.executable.
        target = os.path.join(self.tmp, "vendor", "aether")
        os.makedirs(target)
        exe = os.path.join(target, "aether.exe")
        with open(exe, "w", encoding="utf-8") as fh:
            fh.write("fake")
        with mock.patch.object(sys, "frozen", False, create=True):
            self.assertEqual(self.mgr.find_binary(), exe)

    def test_stop_kills_proc_waits_and_closes_stdout(self):
        calls = []

        def fake_run(argv, **kwargs):
            calls.append(argv)
            return mock.Mock(stdout="", returncode=0)

        proc = mock.Mock()
        proc.pid = 4242
        proc.poll.return_value = None
        proc.stdout = mock.Mock()
        self.mgr.proc = proc
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(tunnel.subprocess, "run",
                                  side_effect=fake_run), \
                mock.patch("urllib.request.getproxies",
                           return_value={}):
            ok = self.mgr.stop()
        self.assertTrue(ok)
        self.assertTrue(self.mgr._stop_event.is_set())
        self.assertTrue(self.mgr._shutting_down)
        self.assertIsNone(self.mgr.proc)
        taskkills = [c for c in calls if c[0] == "taskkill"]
        self.assertTrue(any("4242" in c for c in taskkills),
                        taskkills)
        self.assertTrue(any("/T" in c for c in taskkills), taskkills)
        # 3.4.18 (item 2): stdout is NOT closed explicitly any more
        # -- the Psiphon child inherits the aether's stdout pipe, and
        # closing it while the drain thread is blocked in readline()
        # deadlocks (the drain thread holds the BufferedReader lock).
        # The drain thread (daemon) exits on EOF after the Psiphon
        # reap, and the Popen's __del__ closes the pipes on GC.
        proc.stdout.close.assert_not_called()

    def test_kill_our_psiphon_scopes_by_parent_pid(self):
        # فقط سایفونِ aether خودمان (ppid=11812) کشته می‌شود؛
        # سایفون Kamand (ppid=11908، والد زنده) و PattN دست نمی‌خورند.
        rows = [
            {"pid": 6608, "ppid": 11812,
             "exe": ("C:\\Users\\Nik\\AppData\\Local\\Temp\\_MEI000017982"
                     "\\vendor\\aether\\pt\\psiphon-tunnel-core.exe")},
            {"pid": 7777, "ppid": 11908,
             "exe": ("E:\\KamanTube\\Kemand\\resources\\vendor\\aether"
                     "\\pt\\psiphon-tunnel-core.exe")},
            {"pid": 8888, "ppid": 9999,
             "exe": "C:\\Tools\\PattN\\psiphon-tunnel-core.exe"},
        ]
        calls = []

        def fake_run(argv, **kwargs):
            calls.append(argv)
            return mock.Mock(stdout="", returncode=0)

        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(
                    tunnel.TunnelManager, "_list_psiphon_processes",
                    return_value=rows), \
                mock.patch.object(tunnel.subprocess, "run",
                                  side_effect=fake_run):
            killed = self.mgr._kill_our_psiphon(11812)
        self.assertEqual(killed, 1)
        taskkills = [c for c in calls if c[0] == "taskkill"]
        self.assertEqual([c[-1] for c in taskkills], ["6608"])

    def test_run_attempt_cancelled_when_stop_requested(self):
        self.mgr.bin_path = os.path.abspath(__file__)
        self.mgr.request_stop()
        spawned = []
        self.mgr._spawn_attempt = (
            lambda a, s=None: spawned.append(1) or mock.Mock())
        result = self.mgr.run_attempt(
            tunnel.BASE_ATTEMPTS[0], 5, None, ["https://example.com/"])
        self.assertEqual(result.get("error"), "cancelled")
        self.assertEqual(spawned, [])

    def test_ensure_refuses_ladder_when_shutting_down(self):
        self.mgr._shutting_down = True
        spawned = []
        self.mgr._spawn_attempt = (
            lambda a, s=None: spawned.append(1) or mock.Mock())
        route = self.mgr.ensure(mode="tunnel", provider="gemini")
        self.assertEqual(route.get("state"), "error")
        self.assertEqual(spawned, [])

    def test_stop_kills_real_child(self):
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(120)"])
        self.mgr.proc = child
        self.mgr.using_tunnel = True
        try:
            ok = self.mgr.stop()
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
        self.assertTrue(ok)
        self.assertIsNotNone(child.poll())


class TestLocalTunnel3417(unittest.TestCase):
    """3.4.17 «تونل برای لوکال‌هاست»: گزینهٔ عمومی و اختیاری برای
    لوکال‌هاست؛ پیش‌فرض خاموش."""
    LOCAL_BASE = "http://localhost:20128/v1"

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kaman_v3417_local_")
        self.mgr = tunnel.TunnelManager(
            vendor_dir=os.path.join(self.tmp, "vendor"),
            data_dir=self.tmp)
        self.cfg_on = {"mode": "auto", "psiphon": True, "region": "",
                       "local_tunnel": True}
        self.cfg_off = {"mode": "auto", "psiphon": True, "region": "",
                        "local_tunnel": False}

    def tearDown(self):
        self.mgr.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _fake_run_ok(self, port=1844):
        def fake_run(attempt, timeout_s, sni, targets):
            self.mgr.using_tunnel = True
            self.mgr.http_port = port
            self.mgr.protocol_label = attempt["label"]
            return {"ok": True}
        return fake_run

    def _mock_binary(self):
        return mock.patch.object(
            tunnel.TunnelManager, "find_binary",
            return_value=os.path.join(self.tmp, "aether.exe"))

    def test_normalize_local_tunnel_default_off(self):
        self.assertFalse(
            tunnel.normalize_tunnel(None)["local_tunnel"])
        self.assertFalse(
            tunnel.normalize_tunnel({})["local_tunnel"])
        self.assertTrue(
            tunnel.normalize_tunnel({"local_tunnel": True})[
                "local_tunnel"])
        # غیربولی نادیده گرفته می‌شود.
        self.assertFalse(
            tunnel.normalize_tunnel({"local_tunnel": "yes"})[
                "local_tunnel"])

    def test_local_engine_off_stays_direct(self):
        with mock.patch.object(
                tunnel.TunnelManager, "run_attempt",
                side_effect=AssertionError("must not spawn")):
            route = self.mgr.ensure(
                mode="auto", provider="openai", base_url=self.LOCAL_BASE,
                tunnel_cfg=self.cfg_off)
        self.assertFalse(route["using_tunnel"])
        self.assertEqual(route["state"], "direct")
        self.assertIsNone(self.mgr.proc)

    def test_local_engine_on_uses_tunnel(self):
        self.mgr.run_attempt = self._fake_run_ok()
        with self._mock_binary():
            route = self.mgr.ensure(
                mode="auto", provider="openai", base_url=self.LOCAL_BASE,
                tunnel_cfg=self.cfg_on)
        self.assertTrue(route["using_tunnel"])
        self.assertEqual(route["state"], "tunnel")
        self.assertEqual(self.mgr.http_port, 1844)

    def test_local_engine_on_direct_mode_wins(self):
        with mock.patch.object(
                tunnel.TunnelManager, "run_attempt",
                side_effect=AssertionError("must not spawn")):
            route = self.mgr.ensure(
                mode="direct", provider="openai",
                base_url=self.LOCAL_BASE, tunnel_cfg=self.cfg_on)
        self.assertFalse(route["using_tunnel"])
        self.assertEqual(route["state"], "direct")

    def test_local_engine_on_keeps_existing_tunnel(self):
        self.mgr.using_tunnel = True
        self.mgr.http_port = 1844
        self.mgr.is_active = True
        self.mgr._set_route("gemini", "", "auto")
        with mock.patch.object(
                tunnel.TunnelManager, "run_attempt",
                side_effect=AssertionError("must not rebuild")):
            route = self.mgr.ensure(
                mode="auto", provider="openai", base_url=self.LOCAL_BASE,
                tunnel_cfg=self.cfg_on)
        self.assertTrue(route["using_tunnel"])
        self.assertEqual(route["state"], "tunnel")

    def test_local_engine_off_tears_down_existing_tunnel(self):
        self.mgr.using_tunnel = True
        self.mgr.http_port = 1844
        self.mgr.is_active = True
        self.mgr._set_route("gemini", "", "auto")
        route = self.mgr.ensure(
            mode="auto", provider="openai", base_url=self.LOCAL_BASE,
            tunnel_cfg=self.cfg_off)
        self.assertFalse(route["using_tunnel"])
        self.assertEqual(route["state"], "direct")

    def test_pinned_http_port(self):
        self.mgr._settings = dict(self.cfg_on)
        self.assertEqual(self.mgr._pinned_http_port(), 1844)
        self.mgr._settings = dict(self.cfg_off)
        self.assertEqual(self.mgr._pinned_http_port(), 0)
        # پورت ثابت گرفته شده باشد → پین نیست.
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", 1844))
        except OSError:
            # پورت از قبل گرفته شده: پین هم نیست.
            self.mgr._settings = dict(self.cfg_on)
            self.assertEqual(self.mgr._pinned_http_port(), 0)
            return
        try:
            sock.listen(1)
            self.mgr._settings = dict(self.cfg_on)
            self.assertEqual(self.mgr._pinned_http_port(), 0)
        finally:
            sock.close()

    def test_run_attempt_pins_http_port(self):
        self.mgr._settings = dict(self.cfg_on)
        self.mgr.bin_path = os.path.join(self.tmp, "aether.exe")
        proc = mock.Mock()
        proc.poll.return_value = None
        proc.stdout = None
        self.mgr._spawn_attempt = lambda a, s=None: (
            setattr(self.mgr, "proc", proc),
            setattr(self.mgr, "_last_aether_pid", 1234),
            proc)[-1]
        self.mgr._port_open = lambda port: True
        self.mgr.verify_proxy = lambda *a, **k: True
        attempt = {"id": "psiphon",
                   "args": ["--masque", "--h2", "--psiphon"],
                   "label": "Psiphon in tunnel", "masque": True}
        result = self.mgr.run_attempt(attempt, 30, None, ["https://x/"])
        self.assertTrue(result["ok"])
        self.assertEqual(self.mgr.http_port, 1844)
        self.assertEqual(self.mgr._psiphon_http_port, 1844)
        self.assertNotEqual(self.mgr.socks_port, 1844)
        self.assertNotEqual(self.mgr._psiphon_socks_port, 1844)

    def test_resolve_proxy_local_on(self):
        self.mgr.run_attempt = self._fake_run_ok()
        cfg = {"provider": "openai", "base_url": self.LOCAL_BASE,
               "tunnel": dict(self.cfg_on)}
        with self._mock_binary():
            proxy, route = tunnel.resolve_proxy(cfg, manager=self.mgr)
        # موتورِ خود برنامه مستقیم به localhost وصل می‌شود…
        self.assertEqual(proxy, "")
        # …ولی pill «اتصال امن» است چون ترافیک بالادستیِ سرویس لوکال
        # از تونل می‌رود.
        self.assertTrue(route["using_tunnel"])
        self.assertEqual(route["state"], "tunnel")

    def test_resolve_proxy_local_off(self):
        cfg = {"provider": "openai", "base_url": self.LOCAL_BASE,
               "tunnel": dict(self.cfg_off)}
        with mock.patch.object(
                tunnel.TunnelManager, "run_attempt",
                side_effect=AssertionError("must not spawn")):
            proxy, route = tunnel.resolve_proxy(cfg, manager=self.mgr)
        self.assertEqual(proxy, "")
        self.assertFalse(route["using_tunnel"])
        self.assertEqual(route["state"], "direct")

    def test_refresh_keeps_local_tunnel(self):
        # کشور US است تا needs_tunnel فقط از شاخهٔ «مسیر لوکال +
        # گزینه روشن» بیاید، نه از IR بودن.
        self.mgr.detect_ip = lambda: {"ip": "8.8.8.8", "country": "US"}
        self.mgr.verify_proxy = lambda *a, **k: True
        self.mgr._fetch_exit_ip = lambda: None
        self.mgr.using_tunnel = True
        self.mgr.http_port = 1844
        self.mgr.is_active = True
        self.mgr._set_route("openai", self.LOCAL_BASE, "auto")
        route = self.mgr.refresh(
            tunnel_cfg=dict(self.cfg_on), provider="openai",
            base_url=self.LOCAL_BASE)
        self.assertTrue(route["using_tunnel"])
        self.assertEqual(route["state"], "tunnel")

    def test_refresh_tears_down_when_off(self):
        self.mgr.detect_ip = lambda: {"ip": "8.8.8.8", "country": "US"}
        self.mgr.using_tunnel = True
        self.mgr.http_port = 1844
        self.mgr.is_active = True
        self.mgr._set_route("openai", self.LOCAL_BASE, "auto")
        route = self.mgr.refresh(
            tunnel_cfg=dict(self.cfg_off), provider="openai",
            base_url=self.LOCAL_BASE)
        self.assertFalse(route["using_tunnel"])
        self.assertEqual(route["state"], "direct")


if __name__ == "__main__":
    unittest.main()
