# -*- coding: utf-8 -*-
"""Browser key page 3.4.1: open the provider's key page through the app's
own secure connection (tunnel proxy), with a separate browser window and a
manual-address fallback. Offline except the two Chrome integration tests,
which use a local logging proxy + a local target page and skip when
google-chrome is not installed.
"""
import http.client
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest import mock

_TEST_HOME = tempfile.mkdtemp(prefix="kaman_v341_keypage_")
os.environ["APPDATA"] = _TEST_HOME
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import kaman_core as core
import tunnel
import translator_app_v3 as ui

MARKER = "KEY341-MARKER-ALPHA"


class _FakeManager:
    """TunnelManager stand-in: only http_proxy_url matters here."""

    def __init__(self, proxy=""):
        self._proxy = proxy

    def http_proxy_url(self):
        return self._proxy


class TestKeyPageUrls(unittest.TestCase):
    def test_key_page_urls(self):
        self.assertEqual(
            ui.KEY_PAGE_URLS["gemini"],
            "https://aistudio.google.com/app/apikey")
        self.assertEqual(
            ui.KEY_PAGE_URLS["anthropic"],
            "https://console.anthropic.com/settings/keys")
        cfg = {"provider": "gemini"}
        self.assertEqual(ui.key_page_url_for(cfg),
                         "https://aistudio.google.com/app/apikey")
        cfg = {"provider": "anthropic"}
        self.assertEqual(ui.key_page_url_for(cfg),
                         "https://console.anthropic.com/settings/keys")

    def test_key_page_url_openai_from_profile(self):
        cfg = {"provider": "openai",
               "profiles": {"openai": {"key_url": ""}}}
        self.assertEqual(ui.key_page_url_for(cfg), "")
        cfg["profiles"]["openai"]["key_url"] = "https://example.com/keys"
        self.assertEqual(ui.key_page_url_for(cfg),
                         "https://example.com/keys")


class TestKeyPageProxy(unittest.TestCase):
    def test_key_page_proxy_prefers_manual_over_tunnel(self):
        # Coordinator decision 3 (overrides spec section 8.1):
        # manual user address > tunnel > direct.
        cfg = {"provider": "gemini",
               "gemini_proxy": "http://127.0.0.1:9999"}
        proxy, via = tunnel.key_page_proxy(
            cfg, _FakeManager("http://127.0.0.1:1835"))
        self.assertEqual(proxy, "http://127.0.0.1:9999")
        self.assertEqual(via, "manual")

    def test_key_page_proxy_prefers_tunnel(self):
        cfg = {"provider": "gemini"}
        proxy, via = tunnel.key_page_proxy(
            cfg, _FakeManager("http://127.0.0.1:1835"))
        self.assertEqual(proxy, "http://127.0.0.1:1835")
        self.assertEqual(via, "tunnel")

    def test_key_page_proxy_none_when_both_down(self):
        cfg = {"provider": "gemini"}
        proxy, via = tunnel.key_page_proxy(cfg, _FakeManager(""))
        self.assertEqual(proxy, "")
        self.assertEqual(via, "none")

    def test_key_page_proxy_anthropic_ignores_manual_gemini_proxy(self):
        cfg = {"provider": "anthropic",
               "gemini_proxy": "http://127.0.0.1:9999"}
        proxy, via = tunnel.key_page_proxy(
            cfg, _FakeManager("http://127.0.0.1:1835"))
        self.assertEqual(proxy, "http://127.0.0.1:1835")
        self.assertEqual(via, "tunnel")

    def test_key_page_proxy_does_not_bring_tunnel_up(self):
        # A down manager stays down: key_page_proxy never calls ensure.
        manager = mock.Mock()
        manager.http_proxy_url.return_value = ""
        proxy, via = tunnel.key_page_proxy({"provider": "gemini"}, manager)
        self.assertEqual((proxy, via), ("", "none"))
        manager.ensure.assert_not_called()
        manager.ensure_forced.assert_not_called()

    def test_http_proxy_url_never_none(self):
        manager = tunnel.TunnelManager()
        manager.using_tunnel = False
        manager.http_port = 0
        self.assertEqual(manager.http_proxy_url(), "")
        manager.using_tunnel = True
        manager.http_port = 0
        self.assertEqual(manager.http_proxy_url(), "")
        manager.http_port = 1835
        self.assertEqual(manager.http_proxy_url(), "http://127.0.0.1:1835")
        self.assertIsInstance(manager.http_proxy_url(), str)


class _FakeWinreg:
    """Minimal winreg stand-in: {(root, subkey): {value-name: value}}."""

    HKEY_CURRENT_USER = "HKCU"
    HKEY_LOCAL_MACHINE = "HKLM"

    def __init__(self, values):
        self._values = values
        self.opened = []

    def OpenKey(self, root, sub):
        self.opened.append((root, sub))
        if (root, sub) not in self._values:
            raise OSError("no such key")
        return (root, sub)

    def QueryValueEx(self, key, name):
        return self._values[key][name], None

    def CloseKey(self, key):
        pass


def _win32_fake(prog_id=None, app_paths=None):
    values = {}
    if prog_id is not None:
        for sub in (
            r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice",
            r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice",
        ):
            values[("HKCU", sub)] = {"ProgId": prog_id}
    for name, path in (app_paths or {}).items():
        values[("HKLM",
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\\"
                + name)] = {"": path}
    return _FakeWinreg(values)


class TestDetectDefaultBrowser(unittest.TestCase):
    def _detect(self, prog_id=None, app_paths=None):
        fake = _win32_fake(prog_id, app_paths)
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(ui, "winreg", fake), \
                mock.patch("os.path.isfile", return_value=True):
            return ui.detect_default_browser(), fake

    def test_detect_default_browser_chrome(self):
        info, _ = self._detect(
            "ChromeHTML", {"chrome.exe": r"C:\Chrome\chrome.exe"})
        self.assertEqual(info["kind"], "chrome")
        self.assertEqual(info["prog_id"], "ChromeHTML")
        self.assertEqual(info["exe"], r"C:\Chrome\chrome.exe")

    def test_detect_default_browser_edge(self):
        info, _ = self._detect(
            "MSEdgeHTM", {"msedge.exe": r"C:\Edge\msedge.exe"})
        self.assertEqual(info["kind"], "edge")
        self.assertEqual(info["exe"], r"C:\Edge\msedge.exe")

    def test_detect_default_browser_firefox(self):
        info, _ = self._detect("FirefoxURL")
        self.assertEqual(info["kind"], "firefox")
        self.assertEqual(info["prog_id"], "FirefoxURL")

    def test_detect_default_browser_unknown_when_key_missing(self):
        info, fake = self._detect(None)
        self.assertEqual(info, {"kind": "unknown", "exe": None,
                                "prog_id": None})
        self.assertTrue(fake.opened)  # the registry was actually consulted

    def test_detect_default_browser_unknown_off_windows(self):
        fake = _win32_fake("ChromeHTML")
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch.object(ui, "winreg", fake):
            info = ui.detect_default_browser()
        self.assertEqual(info, {"kind": "unknown", "exe": None,
                                "prog_id": None})
        self.assertEqual(fake.opened, [])  # registry never touched


class TestChromiumLaunch(unittest.TestCase):
    def test_chromium_launch_argv(self):
        argv = ui._chromium_launch_argv(
            "/usr/bin/google-chrome", "http://127.0.0.1:1835",
            "https://aistudio.google.com/app/apikey", "/tmp/prof")
        self.assertEqual(argv, [
            "/usr/bin/google-chrome",
            "--proxy-server=http://127.0.0.1:1835",
            "--user-data-dir=/tmp/prof",
            "https://aistudio.google.com/app/apikey",
        ])

    def test_launch_firefox_returns_fallback(self):
        with mock.patch.object(
                ui, "detect_default_browser",
                return_value={"kind": "firefox", "exe": None,
                              "prog_id": "FirefoxURL"}), \
                mock.patch.object(ui.subprocess, "Popen") as popen:
            ok, reason = ui.launch_key_page(
                "gemini", "http://127.0.0.1:1835")
        self.assertEqual((ok, reason), (False, "firefox"))
        popen.assert_not_called()

    def test_launch_unknown_returns_fallback(self):
        with mock.patch.object(
                ui, "detect_default_browser",
                return_value={"kind": "unknown", "exe": None,
                              "prog_id": None}), \
                mock.patch.object(ui.subprocess, "Popen") as popen:
            ok, reason = ui.launch_key_page(
                "gemini", "http://127.0.0.1:1835")
        self.assertEqual((ok, reason), (False, "browser_unknown"))
        popen.assert_not_called()

    def test_launch_chrome_uses_popen_argv_without_shell(self):
        with mock.patch.object(
                ui, "detect_default_browser",
                return_value={"kind": "chrome",
                              "exe": "/usr/bin/google-chrome",
                              "prog_id": "ChromeHTML"}), \
                mock.patch.object(ui, "tunnel_browser_profile_dir",
                                  return_value="/tmp/prof"), \
                mock.patch.object(ui.subprocess, "Popen") as popen:
            ok, reason = ui.launch_key_page(
                "gemini", "http://127.0.0.1:1835")
        self.assertEqual((ok, reason), (True, "ok"))
        popen.assert_called_once()
        args, kwargs = popen.call_args
        self.assertEqual(args[0], [
            "/usr/bin/google-chrome",
            "--proxy-server=http://127.0.0.1:1835",
            "--user-data-dir=/tmp/prof",
            "https://aistudio.google.com/app/apikey",
        ])
        self.assertNotIn("shell", kwargs)


class TestKeyUrlValidation(unittest.TestCase):
    def test_custom_key_url_must_be_https(self):
        self.assertTrue(ui.is_valid_key_page_url("https://example.com/keys"))
        self.assertFalse(ui.is_valid_key_page_url("http://example.com/keys"))
        self.assertFalse(ui.is_valid_key_page_url("example.com/keys"))
        self.assertFalse(ui.is_valid_key_page_url(""))
        # http only for a local test target.
        self.assertTrue(ui.is_valid_key_page_url("http://127.0.0.1:8899/"))
        self.assertTrue(ui.is_valid_key_page_url("http://localhost:8899/"))


class TestKeyUrlProfiles(unittest.TestCase):
    def test_key_url_does_not_leak_between_providers(self):
        cfg = dict(core.CONFIG_DEFAULTS)
        cfg["provider"] = "openai"
        cfg = core._ensure_profiles(cfg)
        # The flat field is the source of truth at switch time (as the
        # dialog's _collect fills it from the text field).
        cfg["key_url"] = "https://example.com/keys"
        core.switch_provider(cfg, "openai")
        self.assertEqual(cfg["key_url"], "https://example.com/keys")
        core.switch_provider(cfg, "gemini")
        self.assertEqual(cfg["key_url"], "")
        self.assertEqual(cfg["profiles"]["openai"]["key_url"],
                         "https://example.com/keys")
        core.switch_provider(cfg, "openai")
        self.assertEqual(cfg["key_url"], "https://example.com/keys")

    def test_config_migration_adds_key_url(self):
        stored = {
            "gemini": {"api_key": "", "base_url": "",
                       "model": "gemini-3.8-flash"},
            "openai": {"api_key": "", "base_url": "http://localhost:11434/v1",
                       "model": ""},
        }
        cfg = dict(core.CONFIG_DEFAULTS)
        cfg = core._ensure_profiles(cfg, stored)
        for name in ("gemini", "openai", "anthropic"):
            self.assertIn("key_url", cfg["profiles"][name])
            self.assertEqual(cfg["profiles"][name]["key_url"], "")

    def test_load_config_migrates_old_file(self):
        import json
        data = dict(core.CONFIG_DEFAULTS)
        data["api_key"] = ""
        data["profiles"] = {
            "gemini": {"api_key": "", "base_url": "",
                       "model": "gemini-3.8-flash"},
        }
        path = core.config_file_path()
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        cfg = core.load_config()
        self.assertEqual(cfg["profiles"]["gemini"]["key_url"], "")
        self.assertEqual(cfg["profiles"]["openai"]["key_url"], "")


# --------------------------------------------- Chrome integration (13, 14)

class _TargetHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = f"<html><body>{MARKER}</body></html>".encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class _LoggingProxyHandler(BaseHTTPRequestHandler):
    log_lines = []
    log_lock = threading.Lock()

    def log_message(self, *args):
        pass

    def _log(self, line):
        with self.log_lock:
            self.log_lines.append(line)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        host, port = parsed.hostname, parsed.port or 80
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        self._log(f"HTTP GET {host}:{port}{path}")
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        conn = http.client.HTTPConnection(host, port, timeout=10)
        headers = {k: v for k, v in self.headers.items()
                   if k.lower() not in ("proxy-connection", "connection",
                                        "host")}
        conn.request("GET", path, body=body, headers=headers)
        resp = conn.getresponse()
        data = resp.read()
        self.send_response(resp.status, resp.reason)
        for k, v in resp.getheaders():
            if k.lower() not in ("connection", "transfer-encoding"):
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        conn.close()


def _start_server(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


class TestChromeViaTunnelProxy(unittest.TestCase):
    """Spec section 3, replayed: the key page really goes through the
    proxy, and only when Chrome is told not to bypass loopback."""

    @classmethod
    def setUpClass(cls):
        cls.chrome = shutil.which("google-chrome")
        if cls.chrome is None:
            raise unittest.SkipTest("google-chrome not installed")

    def setUp(self):
        _LoggingProxyHandler.log_lines = []
        self.target = _start_server(_TargetHandler)
        self.proxy = _start_server(_LoggingProxyHandler)
        self.target_url = (
            f"http://127.0.0.1:{self.target.server_address[1]}/")
        self.proxy_url = (
            f"http://127.0.0.1:{self.proxy.server_address[1]}")
        self.tmpdir = tempfile.mkdtemp(prefix="kaman_v341_chrome_")

    def tearDown(self):
        self.target.shutdown()
        self.proxy.shutdown()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _run_chrome(self, extra_args):
        profile = os.path.join(self.tmpdir, "prof")
        cmd = [self.chrome, "--headless=new", "--no-sandbox",
               "--disable-gpu", "--no-first-run", "--disable-extensions",
               f"--user-data-dir={profile}"] + extra_args + [
               "--dump-dom", "--virtual-time-budget=5000", self.target_url]
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=90)
        return proc.stdout

    def _target_hits(self):
        port = self.target.server_address[1]
        return [line for line in _LoggingProxyHandler.log_lines
                if f"127.0.0.1:{port}" in line]

    def test_chrome_headless_via_tunnel_proxy(self):
        dom = self._run_chrome([
            f"--proxy-server={self.proxy_url}",
            "--proxy-bypass-list=<-loopback>",
        ])
        self.assertIn(MARKER, dom)
        self.assertTrue(self._target_hits(),
                        f"proxy log has no hit for the target: "
                        f"{_LoggingProxyHandler.log_lines!r}")

    def test_chrome_headless_without_bypass_flag_misses_loopback(self):
        dom = self._run_chrome([f"--proxy-server={self.proxy_url}"])
        self.assertIn(MARKER, dom)  # loads directly, bypassing the proxy
        self.assertEqual(self._target_hits(), [],
                         f"proxy log unexpectedly hit the target: "
                         f"{_LoggingProxyHandler.log_lines!r}")


# ------------------------------------------------------- settings dialog UI

from PyQt6.QtWidgets import QApplication  # noqa: E402

_app = None


def _set_combo_data(combo, data):
    for i in range(combo.count()):
        if combo.itemData(i) == data:
            combo.setCurrentIndex(i)
            return
    raise AssertionError(f"no combo item {data!r}")


class KeyPageUiTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global _app
        if _app is None:
            _app = QApplication(sys.argv)
        cls.app = _app

    def setUp(self):
        self.cfg = dict(core.CONFIG_DEFAULTS)
        self.window = ui.ModernTranslatorApp()
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.app.processEvents()

    def _dialog(self, cfg=None):
        dialog = ui.SettingsDialog(cfg if cfg is not None else self.cfg,
                                   self.window)
        dialog.show()
        self.app.processEvents()
        return dialog

    def _dialog_for(self, provider, key_url=""):
        cfg = dict(core.CONFIG_DEFAULTS)
        cfg["provider"] = provider
        cfg = core._ensure_profiles(cfg)
        cfg["key_url"] = key_url
        core.switch_provider(cfg, provider)
        return self._dialog(cfg)

    def test_api_label_is_key_not_api_key(self):
        dialog = self._dialog()
        from PyQt6.QtWidgets import QLabel
        texts = [lbl.text() for lbl in dialog.findChildren(QLabel)]
        self.assertIn("کلید:", texts)
        self.assertNotIn("API Key:", texts)

    def test_get_key_button_gemini(self):
        dialog = self._dialog_for("gemini")
        self.assertTrue(dialog.btn_get_key.isVisible())
        self.assertEqual(dialog.btn_get_key.text(), "دریافت کلید گوگل")
        self.assertFalse(dialog.txt_key_url.isVisible())

    def test_get_key_button_anthropic(self):
        dialog = self._dialog_for("anthropic")
        self.assertTrue(dialog.btn_get_key.isVisible())
        self.assertEqual(dialog.btn_get_key.text(), "دریافت کلید کلاد")
        self.assertFalse(dialog.txt_key_url.isVisible())

    def test_get_key_button_hidden_openai_without_url(self):
        dialog = self._dialog_for("openai", "")
        self.assertFalse(dialog.btn_get_key.isVisible())
        self.assertTrue(dialog.txt_key_url.isVisible())

    def test_get_key_button_shown_openai_with_url(self):
        dialog = self._dialog_for("openai", "https://example.com/keys")
        self.assertTrue(dialog.btn_get_key.isVisible())
        self.assertEqual(dialog.btn_get_key.text(), "دریافت کلید")
        self.assertEqual(dialog.txt_key_url.text(), "https://example.com/keys")

    def test_get_key_button_appears_when_url_typed(self):
        dialog = self._dialog_for("openai", "")
        dialog.txt_key_url.setText("https://example.com/keys")
        self.app.processEvents()
        self.assertTrue(dialog.btn_get_key.isVisible())

    def test_browser_address_row_shows_dash_when_tunnel_down(self):
        dialog = self._dialog()
        self.assertEqual(dialog.lbl_tunnel_browser_addr.text(), "—")
        self.assertFalse(dialog.btn_copy_browser_addr.isEnabled())

    def test_get_key_click_with_tunnel_up_launches(self):
        dialog = self._dialog_for("gemini")
        with mock.patch.object(
                tunnel, "key_page_proxy",
                return_value=("http://127.0.0.1:1835", "tunnel")), \
                mock.patch.object(ui, "launch_key_page",
                                  return_value=(True, "ok")) as launch:
            dialog.btn_get_key.click()
            self.app.processEvents()
        launch.assert_called_once()
        args, _kwargs = launch.call_args
        self.assertEqual(args[0], "gemini")
        self.assertEqual(args[1], "http://127.0.0.1:1835")
        self.assertEqual(dialog.lbl_status.text(), "صفحهٔ ساخت کلید در مرورگر باز شد؛ کلید را اینجا بچسبانید.")

    def test_get_key_click_direct_mode_shows_enable_button(self):
        cfg = dict(core.CONFIG_DEFAULTS)
        cfg["tunnel"] = {"mode": "direct", "psiphon": False, "region": ""}
        dialog = self._dialog(cfg)
        self.assertFalse(dialog.chk_tunnel.isChecked())
        dialog.btn_get_key.click()
        self.app.processEvents()
        self.assertEqual(dialog.lbl_status.text(),
                         "اتصال امن خاموش است. برای باز کردن صفحه از راه امن، اول آن را روشن کنید.")
        self.assertTrue(dialog.btn_enable_tunnel.isVisible())

    def test_clear_browser_profile_removes_folder(self):
        dialog = self._dialog()
        folder = ui.tunnel_browser_profile_dir()
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "dummy.txt"), "w") as fh:
            fh.write("x")
        dialog.btn_clear_browser_profile.click()
        self.app.processEvents()
        self.assertFalse(os.path.isdir(folder))
        self.assertEqual(dialog.lbl_status.text(),
                         "ورودهای پنجرهٔ امن پاک شد.")

    def test_copy_browser_address_copies_to_clipboard(self):
        dialog = self._dialog()
        dialog.lbl_tunnel_browser_addr.setText("http://127.0.0.1:1835")
        dialog.btn_copy_browser_addr.setEnabled(True)
        dialog.btn_copy_browser_addr.click()
        self.app.processEvents()
        self.assertEqual(
            self.app.clipboard().text(), "http://127.0.0.1:1835")
        self.assertEqual(dialog.lbl_status.text(), "نشانی کپی شد.")

    def test_enable_tunnel_button_checks_toggle_and_starts_worker(self):
        cfg = dict(core.CONFIG_DEFAULTS)
        cfg["tunnel"] = {"mode": "direct", "psiphon": False, "region": ""}
        dialog = self._dialog(cfg)
        dialog.btn_get_key.click()
        self.app.processEvents()
        self.assertTrue(dialog.btn_enable_tunnel.isVisible())
        with mock.patch.object(
                dialog, "_start_tunnel_for_key_page") as start:
            dialog.btn_enable_tunnel.click()
            self.app.processEvents()
        self.assertTrue(dialog.chk_tunnel.isChecked())
        self.assertEqual(dialog.combo_tunnel_mode.currentData(), "auto")
        self.assertEqual(dialog.lbl_status.text(),
                         "در حال برقراری اتصال امن…")
        start.assert_called_once()

    def test_open_direct_button_opens_key_page_without_tunnel(self):
        dialog = self._dialog_for("gemini")
        dialog.btn_open_direct.setVisible(True)
        with mock.patch.object(
                ui.QDesktopServices, "openUrl") as open_url:
            dialog.btn_open_direct.click()
            self.app.processEvents()
        open_url.assert_called_once()
        url = open_url.call_args.args[0].toString()
        self.assertEqual(url, "https://aistudio.google.com/app/apikey")
        self.assertFalse(dialog.btn_open_direct.isVisible())

    def test_get_key_never_saves_config(self):
        # Clicking "get key" must not write the config file.
        dialog = self._dialog_for("gemini")
        path = core.config_file_path()
        if os.path.exists(path):
            os.remove(path)
        with mock.patch.object(
                tunnel, "key_page_proxy",
                return_value=("http://127.0.0.1:1835", "tunnel")), \
                mock.patch.object(ui, "launch_key_page",
                                  return_value=(True, "ok")):
            dialog.btn_get_key.click()
            self.app.processEvents()
        self.assertFalse(os.path.exists(path))


if __name__ == "__main__":
    unittest.main()
