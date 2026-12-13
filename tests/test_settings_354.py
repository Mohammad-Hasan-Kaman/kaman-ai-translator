# -*- coding: utf-8 -*-
"""3.5.4: settings dialog paints before it shows (no blank small
window first), updater shows live install stages, stage survives tab
switches, and a finished update immediately reads up-to-date with the
new version. Qt offscreen; updater path simulated, real cores
untouched."""
import os
import sys
import tempfile
import unittest

_TEST_HOME = tempfile.mkdtemp(prefix="kaman_v354_settings_")
os.environ["APPDATA"] = _TEST_HOME
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtCore import Qt, QEvent, QObject  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import kaman_core as core  # noqa: E402
import translator_app_v3 as ui  # noqa: E402
import updater as updater_mod  # noqa: E402

_app = None


class Settings354TestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global _app
        if _app is None:
            _app = QApplication(sys.argv)
        cls.app = _app

    def setUp(self):
        self.cfg = dict(core.CONFIG_DEFAULTS)
        self.app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        ui.set_ui_lang("fa")
        self.app.setStyleSheet(ui.DARK_STYLESHEET)

    def test_version_is_354(self):
        self.assertEqual(core.APP_VERSION, "3.5.10")

    def test_dialog_paints_before_show_no_post_show_resize(self):
        win = ui.ModernTranslatorApp()
        win.show()
        self.app.processEvents()
        events = []

        class Spy(QObject):
            def eventFilter(self, obj, ev):
                if isinstance(obj, ui.SettingsDialog) and ev.type() in (
                        QEvent.Type.Show, QEvent.Type.Resize,
                        QEvent.Type.Move, QEvent.Type.Paint):
                    events.append(ev.type().name)
                return False
        spy = Spy()
        self.app.installEventFilter(spy)
        seen = {}
        orig_exec = ui.SettingsDialog.exec

        def fake_exec(dlg):
            seen["visible_in_exec"] = dlg.isVisible()
            dlg.close()
            return 0
        ui.SettingsDialog.exec = fake_exec
        try:
            win.open_settings()
        finally:
            ui.SettingsDialog.exec = orig_exec
            self.app.removeEventFilter(spy)
        self.assertTrue(seen["visible_in_exec"])
        self.assertIn("Show", events)
        self.assertIn("Paint", events)
        # content painted before the window became visible
        self.assertLess(events.index("Paint"), events.index("Show"))
        after_show = events[events.index("Show") + 1:]
        self.assertNotIn("Resize", after_show)
        self.assertNotIn("Move", after_show)
        win.close()
        self.app.processEvents()

    def test_updater_stages_live_tab_switch_and_done_state(self):
        dlg = ui.SettingsDialog(dict(self.cfg, theme="dark"), None)
        dlg.show()
        self.app.processEvents()
        # live stages appear in the same row area
        for stage, text in (("downloading", "دانلود"),
                            ("installing", "نصب"),
                            ("health", "سلامت")):
            dlg._upd_progress(stage)
            self.assertIn(text, dlg.lbl_upd_status.text())
        # switching tabs and back keeps the live stage
        dlg._tabs.setCurrentIndex(0)
        self.app.processEvents()
        dlg._tabs.setCurrentIndex(3)
        self.app.processEvents()
        self.assertIn("سلامت", dlg.lbl_upd_status.text())
        # finished update: up-to-date + new version immediately,
        # update button stays off, no manual check needed
        rows = [
            {"id": "aether", "current": "2.5.0", "latest": None,
             "update_available": None},
            {"id": "psiphon_servers", "current": "2026-12-11",
             "entries": 420, "latest": None, "update_available": None},
        ]
        dlg._upd_done({"action": "update",
                       "result": {"id": "aether", "updated": True,
                                  "from": "2.5.0", "to": "2.6.0"},
                       "rows": rows})
        lbl_state, btn_update = dlg._upd_rows["aether"]
        self.assertIn("به‌روز است", lbl_state.text())
        self.assertIn("۲.۶.۰", lbl_state.text())
        self.assertFalse(btn_update.isEnabled())
        self.assertIn("انجام شد", dlg.lbl_upd_status.text())
        dlg.close()
        self.app.processEvents()

    def test_core_updater_emits_progress_stages(self):
        stages = []
        upd = updater_mod.CoreUpdater(
            vendor_dir=_TEST_HOME, data_dir=_TEST_HOME,
            on_progress=stages.append)
        upd._fetch = lambda *a, **k: (304, {}, b"")
        result = upd.update_psiphon_servers()
        self.assertFalse(result["updated"])
        self.assertEqual(stages, ["downloading"])


if __name__ == "__main__":
    unittest.main()
