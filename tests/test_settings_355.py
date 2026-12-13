# -*- coding: utf-8 -*-
"""3.5.5: settings dialog is prebuilt once in the background and the
same instance is re-shown; state refreshes from current config on
every show; theme/language change rebuilds it. Qt offscreen."""
import os
import sys
import tempfile
import time
import unittest

_TEST_HOME = tempfile.mkdtemp(prefix="kaman_v355_settings_")
os.environ["APPDATA"] = _TEST_HOME
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtCore import Qt, QEvent, QObject  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import kaman_core as core  # noqa: E402
import translator_app_v3 as ui  # noqa: E402

_app = None


class Settings355TestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global _app
        if _app is None:
            _app = QApplication(sys.argv)
        cls.app = _app

    def setUp(self):
        self.cfg = dict(core.CONFIG_DEFAULTS)
        core.save_config(dict(self.cfg))
        self.app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        ui.set_ui_lang("fa")
        self.app.setStyleSheet(ui.DARK_STYLESHEET)

    def _window(self):
        win = ui.ModernTranslatorApp()
        win.show()
        self.app.processEvents()
        return win

    def _open_once(self, win, events=None):
        orig_exec = ui.SettingsDialog.exec
        seen = {}

        def fake_exec(dlg):
            seen["dlg"] = dlg
            seen["visible"] = dlg.isVisible()
            dlg.close()
            return 0

        ui.SettingsDialog.exec = fake_exec
        try:
            t0 = time.perf_counter()
            win.open_settings()
            elapsed = time.perf_counter() - t0
        finally:
            ui.SettingsDialog.exec = orig_exec
        self.app.processEvents()
        return seen["dlg"], seen["visible"], elapsed

    def test_version_is_355(self):
        self.assertEqual(core.APP_VERSION, "3.5.10")

    def test_prebuilt_instance_reused_and_state_refreshed(self):
        win = self._window()
        built = []
        orig_init = ui.SettingsDialog.__init__

        def counting_init(self, cfg, parent=None, job=None):
            built.append(self)
            orig_init(self, cfg, parent, job)

        ui.SettingsDialog.__init__ = counting_init
        try:
            win._prebuild_settings()
            self.assertEqual(len(built), 1)
            dlg1, visible1, t_first = self._open_once(win)
            self.assertTrue(visible1)
            self.assertIs(dlg1, built[0])
            # unsaved edit + tab switch must not survive the next show
            dlg1.txt_model.setText("unsaved-edit-xyz")
            dlg1._tabs.setCurrentIndex(3)
            dlg1._expand_adv_group("updater")
            # disk config changes between shows are picked up
            disk = core.load_config()
            disk["model"] = "disk-model-355"
            core.save_config(disk)
            dlg2, visible2, t_second = self._open_once(win)
        finally:
            ui.SettingsDialog.__init__ = orig_init
        self.assertTrue(visible2)
        self.assertIs(dlg2, dlg1, "same prebuilt instance must be reused")
        self.assertEqual(len(built), 1, "dialog must not be rebuilt")
        self.assertEqual(dlg2.txt_model.text(), "disk-model-355")
        self.assertEqual(dlg2._tabs.currentIndex(), 0)
        self.assertFalse(dlg2._adv_groups["updater"].isChecked())
        print(f"\n355 open timing: first={t_first*1000:.1f}ms "
              f"second={t_second*1000:.1f}ms")
        win.close()
        self.app.processEvents()

    def test_theme_change_rebuilds_instance(self):
        win = self._window()
        win._prebuild_settings()
        first = win._settings_dlg
        self.assertIsNotNone(first)
        disk = core.load_config()
        disk["theme"] = "light" if ui.effective_theme(disk) == "dark" \
            else "dark"
        core.save_config(disk)
        dlg, visible, _t = self._open_once(win)
        self.assertTrue(visible)
        self.assertIsNot(dlg, first,
                         "theme change must rebuild the cached dialog")
        win.close()
        self.app.processEvents()

    def test_second_open_no_post_show_resize_move(self):
        win = self._window()
        win._prebuild_settings()
        self._open_once(win)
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
        try:
            self._open_once(win)
        finally:
            self.app.removeEventFilter(spy)
        print(f"\n355 second-open events: {events}")
        self.assertIn("Show", events)
        after_show = events[events.index("Show") + 1:]
        self.assertNotIn("Resize", after_show)
        self.assertNotIn("Move", after_show)
        win.close()
        self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
