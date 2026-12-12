# -*- coding: utf-8 -*-
"""3.5.1 settings tests: reorganized tabs/groups, nothing removed,
and opening the dialog must not run heavy work (aether --version
subprocess / psiphon list parse) on the UI thread. Qt offscreen."""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

_TEST_HOME = tempfile.mkdtemp(prefix="kaman_v351_settings_")
os.environ["APPDATA"] = _TEST_HOME
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtWidgets import QApplication  # noqa: E402

import kaman_core as core  # noqa: E402
import translator_app_v3 as ui  # noqa: E402

_app = None


class Settings351TestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global _app
        if _app is None:
            _app = QApplication(sys.argv)
        cls.app = _app

    def setUp(self):
        self.cfg = dict(core.CONFIG_DEFAULTS)

    def _dialog(self, show=False):
        dialog = ui.SettingsDialog(self.cfg, None)
        if show:
            dialog.show()
            self.app.processEvents()
        return dialog

    def test_tab_order(self):
        dialog = self._dialog()
        tabs = [dialog._tabs.widget(i) for i in range(dialog._tabs.count())]
        self.assertEqual(tabs, [dialog._tab_general, dialog._tab_keys,
                                dialog._tab_connection,
                                dialog._tab_advanced])
        dialog.close()

    def test_nothing_removed(self):
        dialog = self._dialog()
        # Every option that existed in 3.5.0 must still exist.
        for name in (
            "combo_provider", "txt_base", "combo_anthropic_base",
            "txt_gemini_proxy", "chk_tunnel", "chk_tunnel_local",
            "combo_tunnel_mode", "chk_tunnel_psiphon",
            "txt_tunnel_region", "btn_tunnel_reset",
            "lbl_tunnel_browser_addr", "btn_copy_browser_addr",
            "btn_clear_browser_profile", "txt_api", "chk_show",
            "txt_key_url", "btn_get_key", "txt_model",
            "btn_open_data", "combo_theme", "combo_ui_lang",
            "combo_quality", "chk_gemini_fallback",
            "chk_struct_auto", "chk_struct_ai", "chk_struct_editor",
            "txt_headings", "txt_labels", "btn_upd_check",
            "lbl_upd_status", "lbl_upd_failure", "btn_test",
        ):
            self.assertTrue(hasattr(dialog, name), f"missing option: {name}")
        self.assertEqual(set(dialog._upd_rows), {"aether", "psiphon_servers"})
        dialog.close()

    def test_advanced_groups_collapsed_and_expandable(self):
        dialog = self._dialog(show=True)
        self.assertEqual(
            set(dialog._adv_groups),
            {"appearance", "advconn", "updater", "data"})
        for header in dialog._adv_groups.values():
            self.assertFalse(header.isChecked())
        dialog._expand_adv_group("advconn")
        self.assertTrue(dialog._adv_groups["advconn"].isChecked())
        dialog.close()
        self.app.processEvents()

    def test_open_does_not_run_updater_status_on_ui_thread(self):
        calls = []

        def fake_status(self_updater):
            calls.append(time.monotonic())
            return []

        with mock.patch.object(ui.updater_mod.CoreUpdater, "status",
                               fake_status):
            dialog = self._dialog()
            self.assertEqual(calls, [],
                             "status() must not run during construction")
            dialog.show()
            deadline = time.monotonic() + 10
            while not calls and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.02)
            self.assertTrue(calls, "deferred status worker never ran")
            dialog.close()
            self.app.processEvents()

    def test_collect_roundtrip(self):
        dialog = self._dialog()
        cfg = dialog._collect()
        self.assertEqual(cfg["provider"], self.cfg.get("provider", "gemini"))
        self.assertIn("tunnel", cfg)
        self.assertEqual(cfg["theme"], self.cfg.get("theme", "system"))
        dialog.close()


if __name__ == "__main__":
    unittest.main()
