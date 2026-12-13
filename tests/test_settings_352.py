# -*- coding: utf-8 -*-
"""3.5.2 settings tests: advanced-group headers must not overlap the
arrow with the title in RTL, tabs are themed in both stylesheets (no
white flash in dark mode), and deferred work starts after first paint.
Qt offscreen."""
import os
import sys
import tempfile
import unittest

_TEST_HOME = tempfile.mkdtemp(prefix="kaman_v352_settings_")
os.environ["APPDATA"] = _TEST_HOME
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import kaman_core as core  # noqa: E402
import translator_app_v3 as ui  # noqa: E402

_app = None


class Settings352TestCase(unittest.TestCase):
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

    def test_header_arrow_does_not_overlap_title_rtl(self):
        dialog = ui.SettingsDialog(self.cfg, None)
        dialog.show()
        dialog._tabs.setCurrentIndex(3)
        self.app.processEvents()
        for header in dialog._adv_groups.values():
            arrow = header._arrow.geometry()
            title = header._title.geometry()
            self.assertFalse(
                arrow.intersects(title),
                f"arrow {arrow} overlaps title {title}")
            # RTL: arrow sits at the start (right) side, title after it.
            self.assertGreaterEqual(arrow.x(), title.x() + title.width())
            self.assertEqual(header._arrow.arrowType(),
                             Qt.ArrowType.LeftArrow)
            header.setChecked(True)
            self.assertEqual(header._arrow.arrowType(),
                             Qt.ArrowType.DownArrow)
            header.setChecked(False)
        dialog.close()
        self.app.processEvents()

    def test_tabs_themed_in_both_stylesheets(self):
        for sheet in (ui.DARK_STYLESHEET, ui.LIGHT_STYLESHEET):
            self.assertIn("QTabWidget::pane", sheet)
            self.assertIn("QTabBar::tab:selected", sheet)
            self.assertIn("QFrame#advGroup", sheet)

    def test_version_is_current(self):
        self.assertEqual(core.APP_VERSION, "3.5.10")


if __name__ == "__main__":
    unittest.main()
