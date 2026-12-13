# -*- coding: utf-8 -*-
"""3.5.6: Gemini model migration completed. An existing profile left on
any known legacy Gemini model (including a manually chosen
gemini-3.6-flash) upgrades to gemini-4-hydrogen on startup and the
migration is persisted; an unknown custom model is left untouched;
a fresh install still starts on gemini-4-hydrogen."""
import json
import os
import sys
import tempfile
import unittest

_TEST_HOME = tempfile.mkdtemp(prefix="kaman_v356_model_")
os.environ["APPDATA"] = _TEST_HOME
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import kaman_core as core  # noqa: E402

LEGACY = ("gemini-2.5-flash", "gemini-3.6-flash", "gemini-3.8-flash",
          "models/gemini-3.6-flash", "")


def _cfg(provider="gemini", model="gemini-3.6-flash"):
    cfg = dict(core.CONFIG_DEFAULTS)
    cfg["provider"] = provider
    cfg["model"] = model
    cfg["gemini_endpoint_version"] = 1
    return cfg


def _stored(model):
    return {"gemini": {"api_key": "", "base_url": "", "model": model}}


class GeminiModelMigration356TestCase(unittest.TestCase):
    def test_version_is_356(self):
        self.assertEqual(core.APP_VERSION, "3.5.10")

    def test_every_legacy_model_migrates_profile_and_flat(self):
        for legacy in LEGACY:
            with self.subTest(legacy=legacy):
                cfg = core._ensure_profiles(_cfg(model=legacy), _stored(legacy))
                self.assertEqual(cfg["profiles"]["gemini"]["model"],
                                 "gemini-4-hydrogen")
                self.assertEqual(cfg["model"], "gemini-4-hydrogen")

    def test_manually_chosen_36_flash_migrates(self):
        cfg = core._ensure_profiles(
            _cfg(model="gemini-3.6-flash"), _stored("gemini-3.6-flash"))
        self.assertEqual(cfg["profiles"]["gemini"]["model"],
                         "gemini-4-hydrogen")
        self.assertEqual(cfg["model"], "gemini-4-hydrogen")

    def test_unknown_custom_model_untouched(self):
        custom = "my-custom-gemini-model"
        cfg = core._ensure_profiles(_cfg(model=custom), _stored(custom))
        self.assertEqual(cfg["profiles"]["gemini"]["model"], custom)
        self.assertEqual(cfg["model"], custom)

    def test_current_default_stays(self):
        cfg = core._ensure_profiles(
            _cfg(model="gemini-4-hydrogen"), _stored("gemini-4-hydrogen"))
        self.assertEqual(cfg["profiles"]["gemini"]["model"],
                         "gemini-4-hydrogen")
        self.assertEqual(cfg["model"], "gemini-4-hydrogen")

    def test_gemini_profile_migrates_while_openai_active(self):
        cfg = _cfg(provider="openai", model="opeeen")
        cfg = core._ensure_profiles(cfg, _stored("gemini-3.6-flash"))
        self.assertEqual(cfg["profiles"]["gemini"]["model"],
                         "gemini-4-hydrogen")
        self.assertEqual(cfg["model"], "opeeen")

    def test_fresh_install_starts_on_hydrogen(self):
        self.assertEqual(core.CONFIG_DEFAULTS["model"], "gemini-4-hydrogen")
        self.assertEqual(core.default_profiles()["gemini"]["model"],
                         "gemini-4-hydrogen")

    def _write_config(self, data):
        path = core.config_file_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        return path

    def test_load_config_migrates_and_persists_old_profile(self):
        data = dict(core.CONFIG_DEFAULTS)
        data.update(provider="gemini", model="gemini-3.6-flash",
                    api_key="", gemini_endpoint_version=1)
        data["profiles"] = _stored("gemini-3.6-flash")
        path = self._write_config(data)
        cfg = core.load_config()
        self.assertEqual(cfg["profiles"]["gemini"]["model"],
                         "gemini-4-hydrogen")
        self.assertEqual(cfg["model"], "gemini-4-hydrogen")
        with open(path, encoding="utf-8") as fh:
            disk = json.load(fh)
        self.assertEqual(disk["profiles"]["gemini"]["model"],
                         "gemini-4-hydrogen")
        self.assertEqual(disk["model"], "gemini-4-hydrogen")

    def test_load_config_keeps_custom_model_on_disk(self):
        custom = "my-custom-gemini-model"
        data = dict(core.CONFIG_DEFAULTS)
        data.update(provider="gemini", model=custom,
                    api_key="", gemini_endpoint_version=1)
        data["profiles"] = _stored(custom)
        path = self._write_config(data)
        cfg = core.load_config()
        self.assertEqual(cfg["profiles"]["gemini"]["model"], custom)
        self.assertEqual(cfg["model"], custom)
        with open(path, encoding="utf-8") as fh:
            disk = json.load(fh)
        self.assertEqual(disk["profiles"]["gemini"]["model"], custom)


if __name__ == "__main__":
    unittest.main()
