# -*- coding: utf-8 -*-
"""3.5.4: settings window has no black frame in light theme (palette
background, no WA_OpaquePaintEvent), dialog opens already centered
(no post-show move), tunnel pill restyles with theme and language.
Qt offscreen."""
import os
import sys
import tempfile
import unittest

_TEST_HOME = tempfile.mkdtemp(prefix="kaman_v353_settings_")
os.environ["APPDATA"] = _TEST_HOME
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMainWindow  # noqa: E402

import kaman_core as core  # noqa: E402
import translator_app_v3 as ui  # noqa: E402

_app = None


class Settings353TestCase(unittest.TestCase):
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

    def test_dialog_edges_match_theme(self):
        for theme in ("dark", "light"):
            cfg = dict(self.cfg, theme=theme)
            self.app.setStyleSheet(
                ui.LIGHT_STYLESHEET if theme == "light"
                else ui.DARK_STYLESHEET)
            dlg = ui.SettingsDialog(cfg, None)
            dlg.show()
            self.app.processEvents()
            img = dlg.grab().toImage()
            w, h = img.width(), img.height()
            for x, y in ((2, 2), (w // 2, 2), (2, h // 2), (w // 2, h - 3)):
                self.assertEqual(
                    img.pixelColor(x, y).name(), ui.WINDOW_BG[theme],
                    f"{theme} edge at {x},{y}")
            dlg.close()
            self.app.processEvents()

    def test_dialog_opens_centered_without_post_show_move(self):
        parent = QMainWindow()
        parent.resize(1100, 760)
        parent.move(120, 80)
        parent.show()
        self.app.processEvents()
        dlg = ui.SettingsDialog(dict(self.cfg, theme="light"), parent)
        center = parent.frameGeometry().center()
        geo = dlg.frameGeometry()
        geo.moveCenter(center)
        dlg.move(geo.topLeft())
        dlg.winId()
        moves_after_show = []
        orig_move = dlg.moveEvent

        def spy(event):
            if dlg.isVisible():
                moves_after_show.append(event.pos())
            orig_move(event)
        dlg.moveEvent = spy
        dlg.show()
        self.app.processEvents()
        self.assertEqual(moves_after_show, [])
        self.assertLessEqual(
            abs(dlg.frameGeometry().center().x() - center.x()), 4)
        dlg.close()
        parent.close()
        self.app.processEvents()

    def test_pill_restyles_with_theme_and_language(self):
        win = ui.ModernTranslatorApp()
        win.show()
        self.app.processEvents()
        win.cfg["theme"] = "dark"
        win.apply_theme()
        win._on_tunnel_status({"state": "direct"})
        self.assertIn("#26261f", win._tunnel_pill.styleSheet())
        win.cfg["theme"] = "light"
        win.apply_theme()
        self.assertIn("#eef2f7", win._tunnel_pill.styleSheet())
        self.assertIn("#64748b", win.lbl_tunnel.styleSheet())
        ui.set_ui_lang("en")
        win.refresh_ui_language("fa")
        self.assertEqual(win.lbl_tunnel.text(), "Direct")
        ui.set_ui_lang("fa")
        win.refresh_ui_language("en")
        self.assertEqual(win.lbl_tunnel.text(), "مستقیم")
        win.close()
        self.app.processEvents()

    def test_version_is_353(self):
        self.assertEqual(core.APP_VERSION, "3.5.10")


if __name__ == "__main__":
    unittest.main()
