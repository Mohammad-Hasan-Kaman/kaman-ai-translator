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


if __name__ == "__main__":
    unittest.main()
