# -*- coding: utf-8 -*-
"""3.5.7: reset-to-defaults in settings, Kamand parity. Every option
returns to its default (theme/language included, like Kamand) while
API keys, base URLs and engine profiles are preserved; Gemini model
lands on gemini-4-hydrogen. Qt offscreen, isolated APPDATA."""
import os
import sys
import tempfile
import unittest
from unittest import mock

_TEST_HOME = tempfile.mkdtemp(prefix="kaman_v357_reset_")
os.environ["APPDATA"] = _TEST_HOME
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import kaman_core as core  # noqa: E402
import translator_app_v3 as ui  # noqa: E402

_app = None


def _changed_cfg():
    cfg = dict(core.CONFIG_DEFAULTS)
    cfg.update({
        "provider": "openai",
        "api_key": "dummy-openai-key",
        "base_url": "http://localhost:20128/v1",
        "model": "custom-local-model",
        "key_url": "https://example.invalid/key",
        "theme": "light",
        "ui_lang": "en",
        "direction": "fa2en",
        "temperature": 0.9,
        "chunk_max_chars": 1234,
        "quality_mode": "fast",
        "gemini_fallback": False,
        "structure_auto": False,
        "structure_ai": False,
        "structure_editor": False,
        "tunnel": {"mode": "direct", "psiphon": False,
                   "region": "DE", "local_tunnel": True},
        "profiles": {
            "gemini": {"api_key": "dummy-gemini-key",
                       "base_url": "https://gw.example.invalid/v1",
                       "proxy": "http://127.0.0.1:9999",
                       "model": "gemini-3.6-flash", "key_url": ""},
            "openai": {"api_key": "dummy-openai-key",
                       "base_url": "http://localhost:20128/v1",
                       "model": "custom-local-model",
                       "key_url": "https://example.invalid/key"},
            "anthropic": {"api_key": "dummy-anthropic-key",
                          "base_url": "https://anthropic-gw.example.invalid",
                          "base_mode": "custom",
                          "model": "claude-custom", "key_url": ""},
        },
    })
    return cfg


class Reset357TestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global _app
        if _app is None:
            _app = QApplication(sys.argv)
        cls.app = _app

    def setUp(self):
        ui.set_ui_lang("fa")
        core.save_config(_changed_cfg())

    def test_version_is_357(self):
        self.assertEqual(core.APP_VERSION, "3.5.10")

    def test_core_reset_preserves_credentials(self):
        fresh = core.reset_settings(_changed_cfg())
        # defaults restored
        self.assertEqual(fresh["provider"], "gemini")
        self.assertEqual(fresh["theme"], "system")
        self.assertEqual(fresh["ui_lang"], "fa")
        self.assertEqual(fresh["direction"], "en2fa")
        self.assertEqual(fresh["temperature"],
                         core.CONFIG_DEFAULTS["temperature"])
        self.assertEqual(fresh["chunk_max_chars"],
                         core.CONFIG_DEFAULTS["chunk_max_chars"])
        self.assertEqual(fresh["quality_mode"], "max")
        self.assertTrue(fresh["gemini_fallback"])
        self.assertTrue(fresh["structure_auto"])
        self.assertEqual(fresh["tunnel"], core.CONFIG_DEFAULTS["tunnel"])
        # credentials / addresses / profiles preserved
        self.assertEqual(fresh["profiles"]["gemini"]["api_key"],
                         "dummy-gemini-key")
        self.assertEqual(fresh["profiles"]["gemini"]["base_url"],
                         "https://gw.example.invalid/v1")
        self.assertEqual(fresh["profiles"]["gemini"]["proxy"],
                         "http://127.0.0.1:9999")
        self.assertEqual(fresh["profiles"]["openai"]["api_key"],
                         "dummy-openai-key")
        self.assertEqual(fresh["profiles"]["openai"]["base_url"],
                         "http://localhost:20128/v1")
        self.assertEqual(fresh["profiles"]["openai"]["key_url"],
                         "https://example.invalid/key")
        self.assertEqual(fresh["profiles"]["anthropic"]["api_key"],
                         "dummy-anthropic-key")
        self.assertEqual(fresh["profiles"]["anthropic"]["base_url"],
                         "https://anthropic-gw.example.invalid")
        self.assertEqual(fresh["profiles"]["anthropic"]["base_mode"],
                         "custom")
        # models back to defaults; Gemini on 4-hydrogen
        self.assertEqual(fresh["model"], "gemini-4-hydrogen")
        self.assertEqual(fresh["profiles"]["gemini"]["model"],
                         "gemini-4-hydrogen")
        self.assertEqual(fresh["profiles"]["openai"]["model"], "")
        self.assertEqual(fresh["profiles"]["anthropic"]["model"],
                         core.ANTHROPIC_DEFAULT_MODEL)
        # flat fields follow the preserved Gemini profile
        self.assertEqual(fresh["api_key"], "dummy-gemini-key")
        self.assertEqual(fresh["base_url"],
                         "https://gw.example.invalid/v1")

    def test_dialog_reset_button_flow(self):
        dialog = ui.SettingsDialog(core.load_config(), None)
        self.assertTrue(hasattr(dialog, "btn_reset_settings"))
        # change a few options in the form first
        dialog.combo_quality.setCurrentIndex(
            dialog.combo_quality.findData("fast"))
        dialog.chk_struct_auto.setChecked(False)
        dialog.combo_theme.setCurrentIndex(
            dialog.combo_theme.findData("light"))
        saved = []
        dialog.saved.connect(saved.append)
        with mock.patch.object(
                ui.QMessageBox, "question",
                return_value=QMessageBox.StandardButton.Yes):
            dialog.btn_reset_settings.click()
        self.app.processEvents()
        # widgets show the fresh defaults immediately
        self.assertEqual(dialog.combo_provider.currentData(), "gemini")
        self.assertEqual(dialog.combo_quality.currentData(), "max")
        self.assertTrue(dialog.chk_struct_auto.isChecked())
        self.assertEqual(dialog.combo_theme.currentData(), "system")
        self.assertEqual(dialog.combo_ui_lang.currentData(), "fa")
        self.assertEqual(dialog.txt_model.text(), "gemini-4-hydrogen")
        self.assertTrue(dialog.chk_tunnel.isChecked())
        self.assertEqual(dialog.combo_tunnel_mode.currentData(), "auto")
        self.assertNotEqual(dialog.lbl_status.text(), "")
        self.assertEqual(len(saved), 1)
        # disk: defaults written, keys/base still there
        disk = core.load_config()
        self.assertEqual(disk["theme"], "system")
        self.assertEqual(disk["ui_lang"], "fa")
        self.assertEqual(disk["quality_mode"], "max")
        self.assertEqual(disk["model"], "gemini-4-hydrogen")
        self.assertEqual(disk["profiles"]["gemini"]["api_key"],
                         "dummy-gemini-key")
        self.assertEqual(disk["profiles"]["openai"]["base_url"],
                         "http://localhost:20128/v1")
        self.assertEqual(disk["profiles"]["anthropic"]["api_key"],
                         "dummy-anthropic-key")
        dialog.close()

    def test_dialog_reset_cancel_keeps_everything(self):
        dialog = ui.SettingsDialog(core.load_config(), None)
        with mock.patch.object(
                ui.QMessageBox, "question",
                return_value=QMessageBox.StandardButton.No):
            dialog.btn_reset_settings.click()
        self.app.processEvents()
        disk = core.load_config()
        self.assertEqual(disk["theme"], "light")
        self.assertEqual(disk["quality_mode"], "fast")
        dialog.close()


if __name__ == "__main__":
    unittest.main()
