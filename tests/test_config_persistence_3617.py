# -*- coding: utf-8 -*-
"""3.6.17: saved API key / Base URL / model must persist.

Live report 2026-12-15 19:12: the owner's key, Base URL and chosen
model were gone. They had saved fine; a settings-save test run at
18:12 the same day overwrote the real config.json with its synthetic
config because it isolated APPDATA with os.environ.setdefault(...),
a no-op on Windows where APPDATA is always set.

Proven here, in an isolated profile with a test key only:
- dialog save -> disk -> reload -> reopened dialog shows the same
  key / Base URL / model for every engine, across provider switches;
- save_config never drops a stored engine profile the incoming cfg
  does not carry, while a deliberately cleared field stays cleared;
- under a test runner, config_dir() refuses the real per-user
  Roaming folder even when APPDATA still points at it.
"""
import json
import os
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["KAMAN_TEST_MODE"] = "1"
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="kaman-3617-")  # forced, never setdefault
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtWidgets import QApplication

import kaman_core as core
import translator_app_v3 as ui

_app = QApplication.instance() or QApplication([])

VALUES = {
    "gemini": ("TESTKEY-GEM-3617", "https://example.invalid/gem", "gemini-test-3617"),
    "openai": ("TESTKEY-OAI-3617", "http://127.0.0.1:31415/v1", "oai-test-3617"),
    "anthropic": ("TESTKEY-ANT-3617", "https://example.invalid/ant", "ant-test-3617"),
}


def _set_provider(dlg, provider):
    for i in range(dlg.combo_provider.count()):
        if dlg.combo_provider.itemData(i) == provider:
            dlg.combo_provider.setCurrentIndex(i)
            return
    raise AssertionError(provider)


class TestConfigPersistence3617(unittest.TestCase):
    def test_dialog_save_reload_reopen_all_engines(self):
        cfg = core.load_config()
        dlg = ui.SettingsDialog(cfg, None)
        for provider, (key, base, model) in VALUES.items():
            _set_provider(dlg, provider)
            if provider == "anthropic":
                for i in range(dlg.combo_anthropic_base.count()):
                    if dlg.combo_anthropic_base.itemData(i) == "custom":
                        dlg.combo_anthropic_base.setCurrentIndex(i)
            dlg.txt_api.setText(key)
            dlg.txt_base.setText(base)
            dlg.txt_model.setText(model)
        dlg.save()

        with open(core.config_file_path(), encoding="utf-8") as fh:
            raw = json.load(fh)
        self.assertEqual(set(raw["profiles"]), set(VALUES))
        for provider, (key, base, model) in VALUES.items():
            slot = raw["profiles"][provider]
            self.assertTrue(slot["api_key"].startswith(("dpapi:", "b64:")))
            self.assertNotIn(key, json.dumps(raw))  # never stored in plain text
            self.assertEqual(slot["base_url"], base)
            self.assertEqual(slot["model"], model)

        # Close/reopen: fresh load + fresh dialog, every engine intact.
        cfg2 = core.load_config()
        dlg2 = ui.SettingsDialog(cfg2, None)
        dlg2.refresh_from_config(cfg2)
        for provider, (key, base, model) in VALUES.items():
            _set_provider(dlg2, provider)
            self.assertEqual(dlg2.txt_api.text(), key, provider)
            self.assertEqual(dlg2.txt_base.text(), base, provider)
            self.assertEqual(dlg2.txt_model.text(), model, provider)
        dlg.deleteLater()
        dlg2.deleteLater()

    def test_save_never_drops_missing_profile_but_clear_sticks(self):
        cfg = core.load_config()
        core.switch_provider(cfg, "gemini")
        cfg["api_key"], cfg["base_url"], cfg["model"] = VALUES["gemini"]
        core.save_config(cfg)

        # A defaults-shaped cfg carrying only the openai slot (the
        # exact shape that wiped the real config) must not erase the
        # stored gemini profile.
        synthetic = dict(core.CONFIG_DEFAULTS)
        synthetic.update({"provider": "openai",
                          "base_url": VALUES["openai"][1]})
        core.save_config(synthetic)
        cfg2 = core.load_config()
        self.assertEqual(cfg2["profiles"]["gemini"]["api_key"], VALUES["gemini"][0])
        self.assertEqual(cfg2["profiles"]["gemini"]["base_url"], VALUES["gemini"][1])
        self.assertEqual(cfg2["profiles"]["gemini"]["model"], VALUES["gemini"][2])

        # A field the user deliberately clears stays cleared.
        core.switch_provider(cfg2, "gemini")
        cfg2["api_key"] = ""
        core.save_config(cfg2)
        cfg3 = core.load_config()
        self.assertEqual(cfg3["profiles"]["gemini"]["api_key"], "")

    def test_test_mode_refuses_real_roaming(self):
        fake_profile = tempfile.mkdtemp(prefix="kaman-3617-user-")
        real_roaming = os.path.join(fake_profile, "AppData", "Roaming")
        old = {k: os.environ.get(k) for k in ("APPDATA", "USERPROFILE")}
        try:
            os.environ["USERPROFILE"] = fake_profile
            os.environ["APPDATA"] = real_roaming
            folder = core.config_dir()
            self.assertNotEqual(
                os.path.normcase(os.path.abspath(folder)),
                os.path.normcase(os.path.abspath(
                    os.path.join(real_roaming, core.APP_NAME))))
            self.assertFalse(os.path.exists(
                os.path.join(real_roaming, core.APP_NAME)))
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


if __name__ == "__main__":
    unittest.main()
