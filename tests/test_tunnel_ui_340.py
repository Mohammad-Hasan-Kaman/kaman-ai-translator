# -*- coding: utf-8 -*-
"""Tunnel 3.4.0 UI tests: the settings dialog (single toggle, advanced
modes, Psiphon, region, reset) and the main-window status line + retry
button. Qt offscreen; no network, no real Aether.
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

_TEST_HOME = tempfile.mkdtemp(prefix="kaman_v340_ui_")
os.environ["APPDATA"] = _TEST_HOME
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtWidgets import QApplication, QLabel

import kaman_core as core
import translator_app_v3 as ui

_app = None


def _set_combo_data(combo, data):
    for i in range(combo.count()):
        if combo.itemData(i) == data:
            combo.setCurrentIndex(i)
            return
    raise AssertionError(f"no combo item {data!r}")


class TunnelUiTestCase(unittest.TestCase):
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

    # --------------------------------------------------- settings dialog

    def test_dialog_defaults(self):
        dialog = self._dialog()
        self.assertTrue(dialog.chk_tunnel.isChecked())
        self.assertEqual(dialog.combo_tunnel_mode.currentData(), "auto")
        self.assertTrue(dialog.chk_tunnel_psiphon.isChecked())
        self.assertEqual(dialog.txt_tunnel_region.text(), "")
        self.assertEqual(dialog.chk_tunnel.text(), "اتصال امن خودکار")

    def test_toggle_off_forces_direct(self):
        dialog = self._dialog()
        dialog.chk_tunnel.setChecked(False)
        self.app.processEvents()
        self.assertEqual(dialog.combo_tunnel_mode.currentData(), "direct")
        self.assertEqual(dialog._collect()["tunnel"]["mode"], "direct")

    def test_toggle_on_restores_auto(self):
        dialog = self._dialog()
        dialog.chk_tunnel.setChecked(False)
        dialog.chk_tunnel.setChecked(True)
        self.app.processEvents()
        self.assertEqual(dialog.combo_tunnel_mode.currentData(), "auto")
        self.assertEqual(dialog._collect()["tunnel"]["mode"], "auto")

    def test_mode_tunnel_collected(self):
        dialog = self._dialog()
        _set_combo_data(dialog.combo_tunnel_mode, "tunnel")
        self.assertEqual(dialog._collect()["tunnel"]["mode"], "tunnel")

    def test_psiphon_off_collected_and_disables_region(self):
        dialog = self._dialog()
        dialog.chk_tunnel_psiphon.setChecked(False)
        self.app.processEvents()
        self.assertFalse(dialog.txt_tunnel_region.isEnabled())
        self.assertFalse(dialog._collect()["tunnel"]["psiphon"])

    def test_region_collected_uppercase_and_capped(self):
        dialog = self._dialog()
        dialog.txt_tunnel_region.setText("de")
        self.assertEqual(dialog._collect()["tunnel"]["region"], "DE")
        dialog.txt_tunnel_region.setText("deu")
        self.assertEqual(dialog.txt_tunnel_region.text(), "de")
        self.assertEqual(dialog._collect()["tunnel"]["region"], "DE")

    def test_reset_restores_defaults(self):
        dialog = self._dialog()
        dialog.chk_tunnel.setChecked(False)
        dialog.chk_tunnel_psiphon.setChecked(False)
        dialog.txt_tunnel_region.setText("DE")
        dialog.btn_tunnel_reset.click()
        self.app.processEvents()
        self.assertTrue(dialog.chk_tunnel.isChecked())
        self.assertEqual(dialog.combo_tunnel_mode.currentData(), "auto")
        self.assertTrue(dialog.chk_tunnel_psiphon.isChecked())
        self.assertEqual(dialog.txt_tunnel_region.text(), "")

    def test_advanced_disabled_when_toggle_off(self):
        dialog = self._dialog()
        dialog.chk_tunnel.setChecked(False)
        self.app.processEvents()
        self.assertFalse(dialog.combo_tunnel_mode.isEnabled())
        self.assertFalse(dialog.chk_tunnel_psiphon.isEnabled())

    def test_isolation_section_removed(self):
        # 3.4.16 (ایراد ۶، جایگزین ایراد ۴): بخش جداسازی کامل حذف
        # شد — نه کمبو، نه برچسب، نه راهنما؛ مقدار ذخیره‌شدهٔ قدیمی
        # (auto) هم در _collect برنمی‌گردد. حالت اتصال سه گزینه‌اش
        # (auto/tunnel/direct) را دارد.
        cfg = dict(core.CONFIG_DEFAULTS)
        cfg["tunnel"] = {"mode": "auto", "psiphon": True, "region": "",
                         "isolation": "auto"}
        dialog = self._dialog(cfg)
        self.assertFalse(hasattr(dialog, "combo_tunnel_isolation"))
        self.assertFalse(hasattr(dialog, "lbl_tunnel_isolation_hint"))
        labels = [w.text() for w in dialog.findChildren(QLabel)]
        self.assertFalse(any("جداسازی" in t for t in labels))
        self.assertEqual(dialog.combo_tunnel_mode.count(), 3)
        self.assertEqual(
            [dialog.combo_tunnel_mode.itemData(i)
             for i in range(dialog.combo_tunnel_mode.count())],
            ["auto", "tunnel", "direct"])
        self.assertNotIn("isolation", dialog._collect()["tunnel"])

    def test_dialog_loads_stored_tunnel_settings(self):
        cfg = dict(core.CONFIG_DEFAULTS)
        cfg["tunnel"] = {"mode": "tunnel", "psiphon": False,
                         "region": "DE"}
        dialog = self._dialog(cfg)
        self.assertTrue(dialog.chk_tunnel.isChecked())
        self.assertEqual(dialog.combo_tunnel_mode.currentData(), "tunnel")
        self.assertFalse(dialog.chk_tunnel_psiphon.isChecked())
        self.assertEqual(dialog.txt_tunnel_region.text(), "DE")

    def test_no_jargon_in_main_flow_copy(self):
        dialog = self._dialog()
        main_copy = (dialog.chk_tunnel.text() + " "
                     + dialog.lbl_tunnel_hint.text())
        for word in ("SOCKS", "proxy", "API", "socks"):
            self.assertNotIn(word, main_copy)

    # ------------------------------------------------------ status line

    def test_status_label_default_is_checking(self):
        # 3.4.14: قرص در شروع «در حال بررسی» است، نه «مستقیم» —
        # تا اولین تیک مانیتور تشخیص تمام نشده است.
        self.assertEqual(self.window.lbl_tunnel.text(), "در حال بررسی")
        self.assertTrue(self.window.btn_tunnel_retry.isHidden())

    def test_status_tunnel(self):
        self.window._on_tunnel_status(
            {"state": "tunnel", "protocol": "MASQUE · HTTP/2",
             "exit_country": "DE", "last_check": "12:00:00"})
        self.assertEqual(self.window.lbl_tunnel.text(), "اتصال امن")
        self.assertTrue(self.window.btn_tunnel_retry.isHidden())
        tip = self.window.lbl_tunnel.toolTip()
        self.assertIn("MASQUE · HTTP/2", tip)
        self.assertIn("DE", tip)
        self.assertIn("12:00:00", tip)

    def test_status_error_shows_retry(self):
        self.window._on_tunnel_status(
            {"state": "error", "error": "tunnel-failed"})
        self.assertEqual(self.window.lbl_tunnel.text(), "اتصال امن نشد")
        self.assertFalse(self.window.btn_tunnel_retry.isHidden())
        self.assertTrue(self.window.btn_tunnel_retry.isEnabled())

    def test_status_direct_hides_retry(self):
        self.window._on_tunnel_status(
            {"state": "error", "error": "tunnel-failed"})
        self.window._on_tunnel_status({"state": "direct"})
        self.assertEqual(self.window.lbl_tunnel.text(), "مستقیم")
        self.assertTrue(self.window.btn_tunnel_retry.isHidden())

    def test_status_checking(self):
        self.window._on_tunnel_status({"state": "checking"})
        self.assertEqual(self.window.lbl_tunnel.text(), "در حال بررسی")
        self.assertTrue(self.window.btn_tunnel_retry.isHidden())

    def test_close_requests_tunnel_stop_before_stopping(self):
        # 3.4.15: بستن پنجره اول لغو نرم تونل را می‌خواهد (تا نردبانِ
        # در حال اجرا aether تازه نسازد) و بعد stop() می‌کند — ترتیب
        # برعکس یعنی aether تازه بعد از کشتن اسپاون می‌شد و
        # bootloader موقع پاک کردن _MEI هشدار می‌داد.
        manager = mock.Mock()
        with mock.patch.object(ui.tunnel.TunnelManager, "get",
                               return_value=manager):
            self.window.close()
            self.app.processEvents()
        names = [c[0] for c in manager.method_calls]
        self.assertIn("request_stop", names)
        self.assertIn("stop", names)
        self.assertLess(names.index("request_stop"),
                        names.index("stop"))

    def test_status_colors_are_theme_aware(self):
        # The expected variant follows the machine's effective theme
        # (light on the VM, dark on a dark-mode PC); each variant is
        # at least 4.5:1 against its theme background (WCAG AA).
        dark = ui.effective_theme(self.window.cfg) == "dark"
        self.window._on_tunnel_status({"state": "tunnel"})
        self.assertIn("#16a34a" if dark else "#15803d",
                      self.window.lbl_tunnel.styleSheet())
        self.window._on_tunnel_status({"state": "checking"})
        self.assertIn("#d97706" if dark else "#b45309",
                      self.window.lbl_tunnel.styleSheet())
        self.window._on_tunnel_status({"state": "error"})
        self.assertIn("#f87171" if dark else "#dc2626",
                      self.window.lbl_tunnel.styleSheet())
        self.window._on_tunnel_status({"state": "direct"})
        self.assertIn("#a39e93" if dark else "#64748b",
                      self.window.lbl_tunnel.styleSheet())

    # ------------------------------------------- 3.4.17 local tunnel

    def test_local_defaults_off(self):
        # 3.4.17: «تونل برای لوکال‌هاست» گزینهٔ عمومی و اختیاری است؛
        # پیش‌فرض خاموش.
        dialog = self._dialog()
        self.assertFalse(dialog.chk_tunnel_local.isChecked())
        self.assertEqual(dialog.chk_tunnel_local.text(),
                         "تونل برای لوکال‌هاست")
        self.assertFalse(dialog._collect()["tunnel"]["local_tunnel"])
        self.assertFalse(
            core.CONFIG_DEFAULTS["tunnel"]["local_tunnel"])

    def test_local_collected_when_checked(self):
        dialog = self._dialog()
        dialog.chk_tunnel_local.setChecked(True)
        self.assertTrue(dialog._collect()["tunnel"]["local_tunnel"])

    def test_local_disabled_when_tunnel_off(self):
        dialog = self._dialog()
        dialog.chk_tunnel.setChecked(False)
        self.app.processEvents()
        self.assertFalse(dialog.chk_tunnel_local.isEnabled())

    def test_local_reset_clears(self):
        dialog = self._dialog()
        dialog.chk_tunnel_local.setChecked(True)
        dialog.btn_tunnel_reset.click()
        self.app.processEvents()
        self.assertFalse(dialog.chk_tunnel_local.isChecked())
        self.assertFalse(dialog._collect()["tunnel"]["local_tunnel"])

    def test_local_loads_stored(self):
        cfg = dict(core.CONFIG_DEFAULTS)
        cfg["tunnel"] = {"mode": "auto", "psiphon": True, "region": "",
                         "local_tunnel": True}
        dialog = self._dialog(cfg)
        self.assertTrue(dialog.chk_tunnel_local.isChecked())
        self.assertTrue(dialog._collect()["tunnel"]["local_tunnel"])

    def test_local_sync_starts_router_worker(self):
        # همگام‌سازی 9Router فقط وقتی کارگر ساخته می‌شود که وضعیت
        # عوض شده باشد؛ زیر test-runner کارگر واقعی ساخته نمی‌شود،
        # پس _LocalRouterWorker موک می‌شود و گارد دور زده می‌شود.
        self.window._router_last_proxy = None
        self.window.cfg["tunnel"] = {"mode": "auto", "psiphon": True,
                                     "region": "",
                                     "local_tunnel": True}
        with mock.patch.object(ui, "_local_router_disabled",
                               return_value=False), \
                mock.patch.object(ui, "_LocalRouterWorker") as worker_cls:
            worker = worker_cls.return_value
            self.window._on_tunnel_status(
                {"state": "tunnel", "using_tunnel": True,
                 "port": 1844})
            worker_cls.assert_called_once()
            args, kwargs = worker_cls.call_args
            self.assertEqual(args[0], "sync")
            self.assertEqual(kwargs["proxy_url"],
                             "http://127.0.0.1:1844")
            self.assertIsNone(kwargs["current_proxy"])
            worker.start.assert_called_once()

    def test_local_sync_skips_when_tunnel_down(self):
        self.window._router_last_proxy = None
        self.window.cfg["tunnel"] = {"mode": "auto", "psiphon": True,
                                     "region": "",
                                     "local_tunnel": True}
        with mock.patch.object(ui, "_local_router_disabled",
                               return_value=False), \
                mock.patch.object(ui, "_LocalRouterWorker") as worker_cls:
            # تونل پایین/خطا → 9Router دست نمی‌خورد (خطای واضح، نه
            # برگشت بی‌صدا به مستقیم).
            self.window._on_tunnel_status(
                {"state": "error", "error": "tunnel-failed"})
            worker_cls.assert_not_called()

    def test_local_sync_off_returns_router_direct(self):
        self.window._router_last_proxy = "http://127.0.0.1:1844"
        self.window.cfg["tunnel"] = {"mode": "auto", "psiphon": True,
                                     "region": "",
                                     "local_tunnel": False}
        with mock.patch.object(ui, "_local_router_disabled",
                               return_value=False), \
                mock.patch.object(ui, "_LocalRouterWorker") as worker_cls:
            self.window._on_tunnel_status({"state": "direct"})
            worker_cls.assert_called_once()
            args, kwargs = worker_cls.call_args
            self.assertIsNone(kwargs["proxy_url"])


class LocalRouterWorkerLifecycleTestCase(unittest.TestCase):
    """رگرسیون کرش 3.4.17: «QThread: Destroyed while thread is still
    running» — مرجع کارگر _LocalRouterWorker فقط در finished رها
    می‌شود، نه در done (done از run فرستاده می‌شود و ترد هنوز در
    حال خروج است)."""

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

    def test_done_keeps_startup_worker_reference(self):
        worker = mock.MagicMock()
        self.window._startup_router_worker = worker
        self.window._on_startup_router_done({"ok": True,
                                             "migrated": True})
        self.assertIs(self.window._startup_router_worker, worker)

    def test_done_keeps_sync_worker_reference(self):
        worker = mock.MagicMock()
        self.window._local_router_worker = worker
        self.window._on_local_router_done(
            {"ok": True, "action": "relaunched"},
            "http://127.0.0.1:1844")
        self.assertIs(self.window._local_router_worker, worker)
        self.assertEqual(self.window._router_last_proxy,
                         "http://127.0.0.1:1844")

    def test_finished_clears_only_its_own_worker(self):
        worker = mock.MagicMock()
        other = mock.MagicMock()
        self.window._local_router_worker = worker
        with mock.patch.object(self.window, "sender",
                               return_value=other):
            self.window._on_local_router_finished()
        self.assertIs(self.window._local_router_worker, worker)
        with mock.patch.object(self.window, "sender",
                               return_value=worker):
            self.window._on_local_router_finished()
        self.assertIsNone(self.window._local_router_worker)

    def test_finished_clears_startup_worker(self):
        worker = mock.MagicMock()
        self.window._startup_router_worker = worker
        with mock.patch.object(self.window, "sender",
                               return_value=worker):
            self.window._on_startup_router_finished()
        self.assertIsNone(self.window._startup_router_worker)

    def test_real_worker_lifecycle_no_crash(self):
        # کارگر واقعی با sync_router موک‌شده (فوری برمی‌گردد)؛
        # چرخه دقیق برنامه: done → ثبت وضعیت، finished →
        # deleteLater + رها کردن مرجع. ۲۵ چرخه پیاپی بدون کرش.
        import time

        holder = {"worker": None, "done": 0}

        def on_done(res):
            holder["done"] += 1

        def on_finished():
            if holder["worker"] is not None and \
                    not holder["worker"].isRunning():
                holder["worker"] = None

        with mock.patch.object(ui.local_router, "sync_router",
                               return_value={"ok": True,
                                             "action":
                                             "skipped-not-running"}):
            for _ in range(25):
                worker = ui._LocalRouterWorker(
                    "sync", proxy_url=None, current_proxy=None)
                worker.done.connect(on_done)
                worker.finished.connect(worker.deleteLater)
                worker.finished.connect(on_finished)
                holder["worker"] = worker
                worker.start()
                deadline = time.monotonic() + 10
                while not worker.isFinished() and \
                        time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(0.005)
                self.assertTrue(worker.isFinished())
                self.app.processEvents()
        self.assertEqual(holder["done"], 25)
        self.assertIsNone(holder["worker"])


if __name__ == "__main__":
    unittest.main()
