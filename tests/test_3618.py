# -*- coding: utf-8 -*-
"""3.6.18 owner orders (2026-12-15 21:17):

1. Cursor problem back after saving settings: the dialog closes
   under a stationary mouse over a text panel and the old
   push/pop-Arrow refresh left the visible OS cursor as Arrow even
   over the translation box. The refresh now pushes the shape that
   belongs under the mouse, the contract is re-asserted on settings
   save/close and theme re-apply, and if it still does not hold the
   user is told to close and reopen the app.
2. Whole-book translation went to the next page before finishing
   the current one (parallel pages, all providers). Pages now
   translate strictly one at a time, in order, saved and delivered
   before the next page starts, context chained page to page.
3. Tunnel dropping mid-book killed the translation. The tunnel now
   rebuilds itself (even with a stale using_tunnel flag and a dead
   process), the same page continues with a fresh engine on the
   correct route, bounded to MAX_TUNNEL_RECOVERIES per page; the
   periodic monitor never kills the tunnel under an in-flight
   request.
"""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="kaman-3618-")
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QMessageBox

import kaman_core as core
import translator_app_v3 as ui
import tunnel
from kaman_core import TranslationError, QuotaExhaustedError

_app = QApplication.instance() or QApplication([])
ARROW = Qt.CursorShape.ArrowCursor
IBEAM = Qt.CursorShape.IBeamCursor


class _FakeJob:
    context_tail = "ctx0"

    def __init__(self):
        self.pages = {}
        self.saves = 0
        self.saved_order = []

    def switch_direction(self, d):
        pass

    def missing_pages(self, a, b):
        return [p for p in range(a, b + 1) if p not in self.pages]

    def set(self, p, text):
        self.pages[p] = text
        self.saved_order.append(p)

    def save(self):
        self.saves += 1


class _FakeDoc:
    def load_page(self, p):
        return p

    def close(self):
        pass


class TestSequentialPages3618(unittest.TestCase):
    def _run_batch(self, provider):
        events = []
        live = {"n": 0, "peak": 0}
        contexts = {}

        def fake_translate_page(eng, page_obj, cfg, direction, **kw):
            live["n"] += 1
            live["peak"] = max(live["peak"], live["n"])
            contexts[page_obj] = kw.get("context_tail")
            events.append(("translate", page_obj))
            time.sleep(0.05)
            live["n"] -= 1
            return (f"page-{page_obj}", f"tail-{page_obj}", "src")

        job = _FakeJob()
        cfg = dict(core.CONFIG_DEFAULTS)
        cfg["provider"] = provider
        cfg["request_delay_sec"] = 0
        with mock.patch.object(ui, "_make_engine_with_route",
                               lambda c: object()), \
                mock.patch.object(ui, "translate_page",
                                  fake_translate_page), \
                mock.patch.object(core, "pop_fallback_notice",
                                  lambda eng: None):
            worker = ui.BatchWorker(
                _FakeDoc(), cfg, job, 0, 5, "en2fa", None, False, 0,
                source_path="book.pdf")
            worker.page_started.connect(
                lambda p: events.append(("started", p)))
            worker.page_done.connect(
                lambda p, t: events.append(("done", p)))
            worker.run()
        _app.processEvents()
        return job, events, live, contexts

    def test_pages_one_at_a_time_in_order_all_providers(self):
        for provider in ("openai", "anthropic", "gemini"):
            job, events, live, contexts = self._run_batch(provider)
            self.assertEqual(live["peak"], 1, provider)
            self.assertEqual(job.saved_order, [0, 1, 2, 3, 4, 5],
                             provider)
            # strict started -> done -> started -> done, never a
            # second page started before the previous is done
            seq = [e for e in events if e[0] in ("started", "done")]
            self.assertEqual(
                seq,
                [x for p in range(6)
                 for x in (("started", p), ("done", p))],
                provider)
            # context chains from the previous page, not the start
            self.assertEqual(contexts[0], "ctx0")
            for p in range(1, 6):
                self.assertEqual(contexts[p], f"tail-{p - 1}",
                                 provider)
            self.assertEqual(job.context_tail, "tail-5")


class _FakeManager:
    def __init__(self):
        self.using_tunnel = True
        self.http_port = 1844
        self.proc = mock.Mock()
        self.proc.poll.return_value = None  # alive at page start
        self.last_status = {"state": "tunnel"}
        self.active = 0

    def kill_tunnel(self):
        self.proc.poll.return_value = 1
        self.last_status = {"state": "error"}

    def note_translation_started(self):
        self.active += 1

    def note_translation_finished(self):
        self.active -= 1


class TestTunnelRecovery3618(unittest.TestCase):
    def _cfg(self, provider="anthropic", mode="auto"):
        cfg = dict(core.CONFIG_DEFAULTS)
        cfg["provider"] = provider
        cfg["base_url"] = "http://127.0.0.1:31415"
        cfg["tunnel"] = {"mode": mode, "psiphon": True, "region": "",
                         "local_tunnel": True}
        return cfg

    def _run(self, cfg, action, rebuild_result=True):
        mgr = _FakeManager()
        self.mgr = mgr
        rebuilds = []
        statuses = []

        def fake_rebuild(c, manager=None, **kw):
            rebuilds.append(c.get("provider"))
            mgr.proc.poll.return_value = None
            mgr.last_status = {"state": "tunnel"}
            return rebuild_result

        new_engine = mock.Mock()
        with mock.patch.object(tunnel.TunnelManager, "get",
                               classmethod(lambda cls: mgr)), \
                mock.patch.object(tunnel, "rebuild_tunnel_forced",
                                  fake_rebuild), \
                mock.patch.object(ui, "_make_engine_with_route",
                                  lambda c, **kw: new_engine):
            result, engine = ui._call_with_location_retry(
                cfg, mock.Mock(), action,
                on_status=statuses.append)
        return result, engine, new_engine, rebuilds, statuses, mgr

    def test_tunnel_down_rebuilds_and_same_page_continues(self):
        calls = []

        def action(eng):
            calls.append(eng)
            if len(calls) == 1:
                self.mgr.kill_tunnel()  # dies mid-page
                raise TranslationError(ui.S("tunnel_down"))
            return "page-text"

        result, engine, new_engine, rebuilds, statuses, mgr = \
            self._run(self._cfg(), action)
        self.assertEqual(result, "page-text")
        self.assertIs(engine, new_engine)
        self.assertEqual(len(calls), 2)
        self.assertEqual(rebuilds, ["anthropic"])
        self.assertEqual(statuses, [ui.S("tunnel_recovering")])
        self.assertEqual(mgr.active, 0)

    def test_connection_error_with_dead_tunnel_recovers_all(self):
        for provider, msg in (
                ("openai", "server_connect_failed"),
                ("anthropic", "anthropic_network_error"),
                ("gemini", "gemini_network_error")):
            calls = []

            def action(eng, msg=msg, calls=calls):
                calls.append(1)
                if len(calls) == 1:
                    self.mgr.kill_tunnel()
                    raise TranslationError(core.msg(msg))
                return "ok"

            result, *_rest, rebuilds, _st, _mgr = self._run(
                self._cfg(provider=provider), action)
            self.assertEqual(result, "ok", provider)
            self.assertEqual(rebuilds, [provider], provider)

    def test_recovery_is_capped(self):
        calls = []

        def action(eng):
            calls.append(1)
            self.mgr.kill_tunnel()
            raise TranslationError(ui.S("tunnel_down"))

        with self.assertRaises(TranslationError):
            self._run(self._cfg(), action)
        # first try + MAX_TUNNEL_RECOVERIES retries, no more
        self.assertEqual(len(calls),
                         1 + ui.MAX_TUNNEL_RECOVERIES)

    def test_direct_mode_and_quota_never_rebuild(self):
        def down(eng):
            self.mgr.kill_tunnel()
            raise TranslationError(ui.S("tunnel_down"))

        with self.assertRaises(TranslationError):
            self._run(self._cfg(mode="direct"), down)

        def quota(eng):
            raise QuotaExhaustedError("quota")

        with self.assertRaises(QuotaExhaustedError):
            self._run(self._cfg(), quota)

    def test_rebuild_forced_clears_stale_dead_tunnel(self):
        tmp = tempfile.mkdtemp(prefix="kaman-3618-mgr-")
        mgr = tunnel.TunnelManager(data_dir=tmp)
        mgr.using_tunnel = True
        mgr.http_port = 1844
        mgr.proc = mock.Mock()
        mgr.proc.poll.return_value = 1
        killed = []
        mgr._kill_proc = lambda **kw: killed.append(kw)
        ensured = []

        def fake_ensure(mode=None, provider=None, base_url=None,
                        tunnel_cfg=None, force=False, **kw):
            ensured.append((mode, provider, force))
            mgr.using_tunnel = True
            mgr.http_port = 1844
            return {}

        mgr.ensure = fake_ensure
        ok = mgr.rebuild_forced(
            provider="anthropic",
            base_url="http://127.0.0.1:31415",
            tunnel_cfg={"mode": "auto", "local_tunnel": True})
        self.assertTrue(ok)
        self.assertEqual(killed, [{"reap_psiphon": True}])
        self.assertEqual(ensured, [("tunnel", "anthropic", True)])
        # direct mode never builds a tunnel
        self.assertFalse(mgr.rebuild_forced(
            tunnel_cfg={"mode": "direct"}))

    def test_monitor_never_kills_tunnel_during_translation(self):
        tmp = tempfile.mkdtemp(prefix="kaman-3618-mon-")
        mgr = tunnel.TunnelManager(data_dir=tmp)
        mgr.detect_ip = lambda: {"ip": "1.2.3.4", "country": "IR"}
        mgr.last_ip = "1.2.3.4"
        mgr.last_country = "IR"
        mgr.is_active = True
        mgr.using_tunnel = True
        mgr.http_port = 1844
        mgr._route_provider = "anthropic"
        mgr._route_base_url = "http://127.0.0.1:31415"
        mgr._route_mode = "auto"
        mgr._settings = tunnel.normalize_tunnel(
            {"mode": "auto", "local_tunnel": True})
        mgr.verify_proxy = lambda *a, **k: False
        killed = []
        mgr._kill_proc = lambda **kw: killed.append(1)
        mgr.note_translation_started()
        try:
            mgr.refresh(tunnel_cfg={"mode": "auto",
                                    "local_tunnel": True},
                        provider="anthropic",
                        base_url="http://127.0.0.1:31415")
        finally:
            mgr.note_translation_finished()
        self.assertEqual(killed, [])
        self.assertTrue(mgr.using_tunnel)


class TestCursor3618(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = ui.ModernTranslatorApp()
        cls.win.resize(1400, 900)
        cls.win.show()
        _app.processEvents()

    def assert_contract(self):
        win = self.win
        self.assertEqual(win.txt_source.viewport().cursor().shape(),
                         ARROW)
        self.assertEqual(win.txt_output.viewport().cursor().shape(),
                         IBEAM)
        self.assertIsNone(QApplication.overrideCursor())

    def test_settings_save_x3_keeps_contract(self):
        win = self.win
        win.txt_source.setVisible(True)
        win.txt_source.setPlainText("uploaded page text " * 40)
        win.txt_output.setText("translated text " * 40)
        for _ in range(3):
            dlg = ui.SettingsDialog(win.cfg, win)
            dlg.saved.connect(win.on_settings_saved)
            dlg.show()
            _app.processEvents()
            dlg.save()
            _app.processEvents()
            self.assertTrue(win._check_cursor_after_settings())
            self.assert_contract()

    def test_refresh_pushes_expected_shape_not_always_arrow(self):
        # The 3.6.18 root cause: refresh always pushed Arrow, so a
        # stationary mouse over the translation box kept the Arrow
        # after the settings dialog closed.
        seen = []
        real_set = QApplication.setOverrideCursor

        def spy(shape):
            seen.append(shape)
            return real_set(shape)

        with mock.patch.object(QApplication, "setOverrideCursor",
                               staticmethod(spy)):
            ui.refresh_cursor_under_mouse(IBEAM)
        self.assertEqual(seen, [IBEAM])
        self.assertIsNone(QApplication.overrideCursor())

    def test_broken_contract_tells_user_to_reopen(self):
        win = self.win
        warnings = []
        with mock.patch.object(
                QMessageBox, "warning",
                staticmethod(lambda *a, **k: warnings.append(a))), \
                mock.patch.object(
                    win, "_reassert_cursor_contract",
                    lambda: False):
            ok = win._check_cursor_after_settings()
        self.assertFalse(ok)
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0][1],
                         ui.S("cursor_restart_title"))
        self.assertEqual(warnings[0][2],
                         ui.S("cursor_restart_body"))
        # restore the real contract for other tests
        self.assertTrue(win._reassert_cursor_contract())
        self.assert_contract()


if __name__ == "__main__":
    unittest.main()
