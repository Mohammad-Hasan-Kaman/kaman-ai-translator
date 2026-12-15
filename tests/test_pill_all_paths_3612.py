# -*- coding: utf-8 -*-
"""3.6.12: the connection pill shows only the real final state on
every path - no flicker, no wrong direct.

Live report 2026-12-15 14:44: after saving settings the pill
flipped back to "direct". The provider had been a local server
with the local-tunnel option on and the tunnel up; the save
switched the provider to Gemini. Route re-evaluation probed the
Gemini root directly with no geo guard: from IR the root answers
404 (proven live the same hour) while the API itself is blocked,
so the probe counted as "direct works", the tunnel was torn down,
and the monitor's direct-ok memory was poisoned so the tunnel was
never rebuilt. Every pill path is exercised here several times:
settings save (same provider, provider change, direct/tunnel
mode, local-tunnel toggle), connection test hold, theme/language,
periodic monitor, and tunnel rebuild.
"""
import os
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="kaman-3612-")  # forced: setdefault is a no-op on Windows (APPDATA always set) and let a test overwrite the real config (3.6.17)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtWidgets import QApplication

import kaman_core as core
import translator_app_v3 as ui
import tunnel

_app = QApplication.instance() or QApplication([])

LOCAL = "http://127.0.0.1:31415/v1"
TUNNEL_CFG = {"mode": "auto", "psiphon": True, "region": "",
              "local_tunnel": True}


def make_manager(states, country="IR"):
    mgr = tunnel.TunnelManager(
        on_status=lambda s: states.append(s.get("state")))
    mgr.using_tunnel = True
    mgr.is_active = True
    mgr.http_port = 1844
    mgr.socks_port = 1845
    mgr.proc = object()
    mgr.killed = []
    mgr._kill_proc = lambda **kw: (mgr.killed.append(True),
                                   setattr(mgr, "proc", None))
    mgr._release_job = lambda: None
    mgr.detect_ip = lambda: {"ip": "1.2.3.4", "country": country}
    # Live: the Gemini/Anthropic root answers 404 from IR and
    # verify_direct counts that as reachable.
    mgr.verify_direct = lambda url, timeout_s=8: True
    mgr._last_direct_status = 404
    mgr._settings = dict(TUNNEL_CFG)
    mgr.last_ip = "1.2.3.4"
    mgr.last_country = country
    return mgr


def stub_ladder(mgr, ok=True):
    mgr.find_binary = lambda: "aether.exe"
    mgr.bin_path = "aether.exe"
    mgr._repair_identity_access = lambda: None
    mgr._gool_identity_ready = lambda: True
    mgr._fetch_exit_ip = lambda: None
    mgr.attempts = lambda: [{"id": "gool", "label": "GB exit"}]

    def run_attempt(attempt, timeout_s, sni, targets):
        if ok:
            mgr.using_tunnel = True
            mgr.http_port = 1844
            mgr.proc = object()
            return {"ok": True}
        return {"ok": False, "error": "timeout"}

    mgr.run_attempt = run_attempt


class SettingsSavePaths(unittest.TestCase):
    def test_his_sequence_local_to_gemini_repeated(self):
        for _ in range(3):
            states = []
            mgr = make_manager(states)
            mgr._set_route("openai", LOCAL, "auto")
            mgr._emit()
            cfg = {"provider": "gemini", "base_url": "",
                   "tunnel": dict(TUNNEL_CFG)}
            proxy, route = tunnel.resolve_proxy(cfg, manager=mgr)
            self.assertEqual(states, ["tunnel", "tunnel"])
            self.assertTrue(mgr.using_tunnel)
            self.assertIsNotNone(mgr.proc)
            self.assertEqual(proxy, "http://127.0.0.1:1844")
            self.assertIsNone(mgr._direct_ok_route)
            # The monitor tick after the save keeps the tunnel.
            mgr.verify_proxy = lambda *a, **k: True
            mgr.refresh(tunnel_cfg=cfg["tunnel"], provider="gemini",
                        base_url="")
            self.assertEqual(set(states), {"tunnel"})
            self.assertTrue(mgr.using_tunnel)

    def test_local_to_anthropic_repeated(self):
        for _ in range(3):
            states = []
            mgr = make_manager(states)
            mgr._set_route("openai", LOCAL, "auto")
            mgr._emit()
            cfg = {"provider": "anthropic", "base_url": "",
                   "anthropic_base_mode": "default",
                   "tunnel": dict(TUNNEL_CFG)}
            tunnel.resolve_proxy(cfg, manager=mgr)
            self.assertEqual(states, ["tunnel", "tunnel"])
            self.assertTrue(mgr.using_tunnel)

    def test_same_provider_save_no_checking_flicker(self):
        for provider, base in (("openai", LOCAL), ("gemini", "")):
            for _ in range(3):
                states = []
                mgr = make_manager(states)
                mgr._set_route(provider, base, "auto")
                mgr._emit()
                cfg = {"provider": provider, "base_url": base,
                       "tunnel": dict(TUNNEL_CFG)}
                tunnel.resolve_proxy(cfg, manager=mgr)
                self.assertEqual(states, ["tunnel", "tunnel"])
                self.assertTrue(mgr.using_tunnel)

    def test_provider_change_to_local_without_local_tunnel(self):
        for _ in range(3):
            states = []
            mgr = make_manager(states)
            mgr._set_route("gemini", "", "auto")
            mgr._emit()
            cfg = {"provider": "openai", "base_url": LOCAL,
                   "tunnel": dict(TUNNEL_CFG, local_tunnel=False)}
            tunnel.resolve_proxy(cfg, manager=mgr)
            self.assertEqual(states, ["tunnel", "direct"])
            self.assertFalse(mgr.using_tunnel)

    def test_provider_change_to_reachable_custom_gateway(self):
        for _ in range(3):
            states = []
            mgr = make_manager(states)
            mgr._set_route("openai", LOCAL, "auto")
            mgr._emit()
            cfg = {"provider": "openai",
                   "base_url": "https://gateway.example.com/v1",
                   "tunnel": dict(TUNNEL_CFG)}
            tunnel.resolve_proxy(cfg, manager=mgr)
            self.assertEqual(states, ["tunnel", "direct"])
            self.assertFalse(mgr.using_tunnel)

    def test_direct_mode_save(self):
        for _ in range(3):
            states = []
            mgr = make_manager(states)
            mgr._set_route("gemini", "", "auto")
            mgr._emit()
            mgr.apply_settings(dict(TUNNEL_CFG, mode="direct"))
            cfg = {"provider": "gemini", "base_url": "",
                   "tunnel": dict(TUNNEL_CFG, mode="direct")}
            tunnel.resolve_proxy(cfg, manager=mgr)
            self.assertEqual(states[0], "tunnel")
            self.assertEqual(set(states[1:]), {"direct"})
            self.assertFalse(mgr.using_tunnel)

    def test_tunnel_mode_save(self):
        for _ in range(3):
            states = []
            mgr = make_manager(states)
            mgr._set_route("openai", LOCAL, "auto")
            mgr._emit()
            cfg = {"provider": "gemini", "base_url": "",
                   "tunnel": dict(TUNNEL_CFG, mode="tunnel")}
            tunnel.resolve_proxy(cfg, manager=mgr)
            self.assertEqual(states, ["tunnel", "tunnel"])
            self.assertTrue(mgr.using_tunnel)

    def test_local_tunnel_toggle_off_and_on(self):
        for _ in range(3):
            states = []
            mgr = make_manager(states)
            mgr._set_route("openai", LOCAL, "auto")
            mgr._emit()
            off = {"provider": "openai", "base_url": LOCAL,
                   "tunnel": dict(TUNNEL_CFG, local_tunnel=False)}
            tunnel.resolve_proxy(off, manager=mgr)
            self.assertEqual(states, ["tunnel", "direct"])
            stub_ladder(mgr)
            on = {"provider": "openai", "base_url": LOCAL,
                  "tunnel": dict(TUNNEL_CFG)}
            tunnel.resolve_proxy(on, manager=mgr)
            # Ladder climb is a real intermediate, then secure.
            self.assertEqual(states[-2:], ["checking", "tunnel"])
            self.assertTrue(mgr.using_tunnel)


class ConnectionTestPath(unittest.TestCase):
    def test_test_probe_never_flips_pill_repeated(self):
        for _ in range(3):
            states = []
            mgr = make_manager(states)
            mgr._set_route("openai", LOCAL, "auto")
            mgr._emit()
            release = mgr.acquire_status_hold()
            try:
                cfg = {"provider": "gemini", "base_url": "",
                       "tunnel": dict(TUNNEL_CFG)}
                tunnel.resolve_proxy(cfg, manager=mgr)
                mgr.note_direct("openai", LOCAL, "auto")
                mgr.refresh(tunnel_cfg=cfg["tunnel"],
                            provider="gemini", base_url="")
                self.assertEqual(states, ["tunnel"])
                self.assertTrue(mgr.using_tunnel)
            finally:
                release()
            self.assertEqual(set(states), {"tunnel"})
            self.assertTrue(mgr.using_tunnel)

    def test_direct_save_during_test_lands_once(self):
        states = []
        mgr = make_manager(states)
        mgr._set_route("gemini", "", "auto")
        mgr._emit()
        release = mgr.acquire_status_hold()
        try:
            mgr.apply_settings(dict(TUNNEL_CFG, mode="direct"))
            self.assertEqual(states, ["tunnel"])
            self.assertFalse(mgr.using_tunnel)
        finally:
            release()
        self.assertEqual(states, ["tunnel", "direct"])


class MonitorPath(unittest.TestCase):
    def test_tick_alive_tunnel_repeated(self):
        states = []
        mgr = make_manager(states)
        mgr._set_route("gemini", "", "auto")
        mgr._emit()
        mgr.verify_proxy = lambda *a, **k: True
        for _ in range(3):
            mgr.refresh(tunnel_cfg=dict(TUNNEL_CFG),
                        provider="gemini", base_url="")
        self.assertEqual(set(states), {"tunnel"})
        self.assertTrue(mgr.using_tunnel)

    def test_tick_direct_probe_failure_keeps_secure(self):
        for _ in range(3):
            states = []
            mgr = make_manager(states)
            mgr._set_route("gemini", "", "auto")
            mgr._emit()
            mgr.detect_ip = lambda: None
            mgr.refresh(tunnel_cfg=dict(TUNNEL_CFG),
                        provider="gemini", base_url="")
            self.assertEqual(states, ["tunnel", "tunnel"])
            self.assertTrue(mgr.using_tunnel)

    def test_tick_offline_single_emit_when_no_tunnel(self):
        states = []
        mgr = make_manager(states)
        mgr.using_tunnel = False
        mgr.http_port = 0
        mgr.proc = None
        mgr._set_route("gemini", "", "auto")
        mgr._emit()
        mgr.detect_ip = lambda: None
        mgr.refresh(tunnel_cfg=dict(TUNNEL_CFG), provider="gemini",
                    base_url="")
        self.assertEqual(states, ["direct", "offline"])

    def test_poisoned_direct_ok_never_suppresses_tunnel(self):
        states = []
        mgr = make_manager(states)
        mgr.using_tunnel = False
        mgr.http_port = 0
        mgr.proc = None
        mgr._set_route("gemini", "", "auto")
        mgr._direct_ok_route = ("gemini", "", "1.2.3.4")
        calls = []

        def fake_ensure(**kwargs):
            calls.append(kwargs)
            mgr.using_tunnel = True
            mgr.http_port = 1844
            return mgr._emit()

        mgr.ensure = fake_ensure
        mgr.refresh(tunnel_cfg=dict(TUNNEL_CFG), provider="gemini",
                    base_url="")
        self.assertEqual(len(calls), 1)
        self.assertEqual(states, ["tunnel"])

    def test_dead_proxy_rebuild_publishes_final_once(self):
        for _ in range(3):
            states = []
            mgr = make_manager(states)
            mgr._set_route("gemini", "", "auto")
            mgr._emit()
            mgr.verify_proxy = lambda *a, **k: False
            stub_ladder(mgr)
            mgr.refresh(tunnel_cfg=dict(TUNNEL_CFG),
                        provider="gemini", base_url="")
            self.assertNotIn("error", states)
            self.assertNotIn("direct", states)
            self.assertEqual(states[-1], "tunnel")
            self.assertTrue(mgr.using_tunnel)


class RebuildPath(unittest.TestCase):
    def test_force_keeps_healthy_tunnel(self):
        for _ in range(3):
            states = []
            mgr = make_manager(states)
            mgr._set_route("openai", LOCAL, "auto")
            mgr._emit()
            proc = mgr.proc
            mgr.verify_proxy = lambda *a, **k: True
            mgr.ensure(mode="auto", provider="gemini", base_url="",
                       tunnel_cfg=dict(TUNNEL_CFG), force=True)
            self.assertEqual(states, ["tunnel", "tunnel"])
            self.assertIs(mgr.proc, proc)
            self.assertEqual(mgr.killed, [])

    def test_force_rebuilds_dead_tunnel_killing_old_helper(self):
        states = []
        mgr = make_manager(states)
        mgr._set_route("gemini", "", "auto")
        mgr._emit()
        mgr.verify_proxy = lambda *a, **k: False
        stub_ladder(mgr)
        mgr.ensure(mode="auto", provider="gemini", base_url="",
                   tunnel_cfg=dict(TUNNEL_CFG), force=True)
        self.assertEqual(states, ["tunnel", "checking", "tunnel"])
        self.assertEqual(len(mgr.killed), 1)
        self.assertTrue(mgr.using_tunnel)


class UiPaths(unittest.TestCase):
    def setUp(self):
        self.window = ui.ModernTranslatorApp()
        self.window.show()
        _app.processEvents()
        self.mgr = tunnel.TunnelManager.get()
        self.states = []
        orig = self.window._emit_tunnel_status

        def record(status):
            self.states.append(status.get("state"))
            orig(status)

        self.mgr.on_status = record
        self.mgr.using_tunnel = True
        self.mgr.is_active = True
        self.mgr.http_port = 1844
        self.mgr.proc = object()
        self.mgr._kill_proc = lambda **kw: setattr(
            self.mgr, "proc", None)
        self.mgr._release_job = lambda: None
        self.mgr.detect_ip = lambda: {"ip": "1.2.3.4",
                                      "country": "IR"}
        self.mgr.verify_direct = lambda url, timeout_s=8: True
        self.mgr.verify_proxy = lambda *a, **k: True
        self.mgr._settings = dict(TUNNEL_CFG)
        self.mgr._set_route("openai", LOCAL, "auto")
        self.mgr._emit()
        _app.processEvents()
        self.assertEqual(self.window._tunnel_last_state, "tunnel")

    def tearDown(self):
        self.mgr.proc = None
        self.mgr.using_tunnel = False
        self.window.close()
        _app.processEvents()

    def _wait_workers(self):
        for worker in list(self.window._tunnel_refresh_workers):
            self.assertTrue(worker.wait(10000))
        _app.processEvents()

    def test_theme_and_language_keep_state_repeated(self):
        for _ in range(3):
            for theme in ("light", "dark"):
                self.window.cfg["theme"] = theme
                self.window.apply_theme()
                self.assertEqual(self.window._tunnel_last_state,
                                 "tunnel")
                self.assertEqual(self.window.lbl_tunnel.text(),
                                 ui.S("tunnel_status_tunnel"))
            for lang in ("en", "ar", "fa"):
                previous = ui._UI_LANG
                ui.set_ui_lang(lang)
                self.window.refresh_ui_language(previous)
                self.assertEqual(self.window._tunnel_last_state,
                                 "tunnel")
                self.assertEqual(self.window.lbl_tunnel.text(),
                                 ui.S("tunnel_status_tunnel"))

    def test_settings_save_sequence_repeated(self):
        # His exact sequence through the real dialog: open
        # settings, switch the local provider to Gemini, save,
        # close - several times. The pill stays secure.
        cfg = dict(core.CONFIG_DEFAULTS)
        cfg.update({"provider": "openai", "base_url": LOCAL,
                    "tunnel": dict(TUNNEL_CFG), "theme": "dark",
                    "ui_lang": "fa"})
        core.save_config(cfg)
        self.window.cfg = dict(cfg)
        for _ in range(3):
            self.states.clear()
            dialog = ui.SettingsDialog(dict(cfg), self.window)
            dialog.saved.connect(self.window.on_settings_saved)
            for i in range(dialog.combo_provider.count()):
                if dialog.combo_provider.itemData(i) == "gemini":
                    dialog.combo_provider.setCurrentIndex(i)
            dialog.save()
            self._wait_workers()
            self.assertEqual(self.window._tunnel_last_state,
                             "tunnel")
            self.assertEqual(set(self.states), {"tunnel"})
            self.assertTrue(self.mgr.using_tunnel)
            dialog.deleteLater()
            _app.processEvents()

    def test_save_reevaluate_waits_out_test_hold(self):
        cfg = {"provider": "gemini", "base_url": "",
               "tunnel": dict(TUNNEL_CFG)}
        release = self.mgr.acquire_status_hold()
        worker = ui._TunnelRefreshWorker(cfg, reevaluate=True)
        worker.start()
        time.sleep(0.4)
        self.assertTrue(worker.isRunning())
        release()
        self.assertTrue(worker.wait(10000))
        _app.processEvents()
        self.assertEqual(self.window._tunnel_last_state, "tunnel")
        self.assertNotIn("direct", self.states)
        self.assertNotIn("checking", self.states)


if __name__ == "__main__":
    unittest.main()
