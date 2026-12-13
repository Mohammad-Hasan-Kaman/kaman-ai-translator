# -*- coding: utf-8 -*-
"""3.5.10: unmovable locked identity + single instance.

Live evidence 2026-12-13 18:58: identity files owned by
BUILTIN\\Administrators (restrictive Aether ACL from an elevated run)
could neither be opened nor moved aside by the normal user, so the
3.5.8 move-aside repair failed and both gool and MASQUE h2 died with
"Access is denied (os error 5)". Two translator instances (3.5.7 and
3.5.9) were running at once.

Offline simulation: opening the locked identity files and moving them
both raise PermissionError, exactly like the admin-owned ACL. The
ladder must still connect through the user-owned fallback identity
folder, for every attempt. No real Aether, no network.
"""
import inspect
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_TEST_HOME = tempfile.mkdtemp(prefix="kaman_v3510_home_")
os.environ["APPDATA"] = _TEST_HOME
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tunnel


class _LockedIdentityCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kaman_v3510_")
        self.logs = []
        self.mgr = tunnel.TunnelManager(
            vendor_dir=os.path.join(self.tmp, "vendor"),
            data_dir=self.tmp, on_log=self.logs.append)
        self.mgr.detect_ip = lambda: {"ip": "1.2.3.4", "country": "IR"}
        self.mgr._system_vpn_active = lambda: False
        self.folder = self.mgr.data_dir()
        self.locked = []
        for name in tunnel.IDENTITY_FILES:
            path = os.path.join(self.folder, name)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("admin-owned identity")
            self.locked.append(os.path.abspath(path))

    def tearDown(self):
        self.mgr.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _locked_patches(self):
        real_open = open
        real_replace = os.replace
        locked = set(self.locked)

        def denying_open(file, mode="r", *a, **kw):
            if os.path.abspath(str(file)) in locked:
                raise PermissionError(13, "Access is denied")
            return real_open(file, mode, *a, **kw)

        def denying_replace(src, dst, *a, **kw):
            if os.path.abspath(str(src)) in locked:
                raise PermissionError(13, "Access is denied")
            return real_replace(src, dst, *a, **kw)

        return (mock.patch("builtins.open", denying_open),
                mock.patch("os.replace", denying_replace))


class TestUnmovableIdentityFallback(_LockedIdentityCase):
    def test_repair_selects_fallback_and_keeps_locked_files(self):
        open_patch, replace_patch = self._locked_patches()
        with open_patch, replace_patch:
            stuck = self.mgr._repair_identity_access()
        self.assertEqual(stuck, [])
        fallback = os.path.join(self.folder, "identity-user")
        self.assertEqual(self.mgr.identity_dir(), fallback)
        self.assertTrue(os.path.isdir(fallback))
        for path in self.locked:
            self.assertTrue(os.path.exists(path), path)
        marker = os.path.join(self.folder, tunnel.IDENTITY_DIR_MARKER)
        with open(marker, encoding="utf-8") as fh:
            self.assertEqual(fh.read().strip(), "identity-user")

    def test_every_attempt_uses_fallback_identity(self):
        open_patch, replace_patch = self._locked_patches()
        with open_patch, replace_patch:
            self.mgr._repair_identity_access()
        self.mgr.socks_port = 1832
        self.mgr.http_port = 1833
        fallback = os.path.join(self.folder, "identity-user")
        ids = [a["id"] for a in self.mgr.attempts()]
        for want in ("gool-gb", "masque-h2", "masque-h3"):
            self.assertIn(want, ids)
        for attempt in self.mgr.attempts():
            args = self.mgr.build_args(attempt)
            masque_cfg = args[args.index("--masque-config") + 1]
            wg_cfg = args[args.index("--wg-config") + 1]
            self.assertEqual(os.path.dirname(masque_cfg), fallback,
                             attempt["id"])
            self.assertEqual(os.path.dirname(wg_cfg), fallback,
                             attempt["id"])

    def test_ladder_connects_through_fallback(self):
        calls = []

        def fake_run(attempt, timeout_s, sni, targets):
            calls.append(attempt["id"])
            # The attempt really would spawn Aether with the
            # fallback identity; simulate its fresh identity landing
            # there and traffic passing.
            args = self.mgr.build_args(attempt, sni)
            masque_cfg = args[args.index("--masque-config") + 1]
            self.assertEqual(
                os.path.basename(os.path.dirname(masque_cfg)),
                "identity-user")
            with open(os.path.join(
                    os.path.dirname(masque_cfg),
                    tunnel.GOOL_IDENTITY_FILE), "w",
                    encoding="utf-8") as fh:
                fh.write("fresh user-owned identity")
            self.mgr.using_tunnel = True
            self.mgr.http_port = 1835
            self.mgr.protocol_label = attempt["label"]
            return {"ok": True}

        self.mgr.run_attempt = fake_run
        open_patch, replace_patch = self._locked_patches()
        with open_patch, replace_patch, mock.patch.object(
                tunnel.TunnelManager, "find_binary",
                return_value=os.path.join(self.tmp, "aether.exe")):
            route = self.mgr.ensure(mode="auto", provider="gemini")
        self.assertTrue(route["using_tunnel"])
        self.assertEqual(calls, ["gool-gb"])
        self.assertTrue(self.mgr._gool_identity_ready())

    def test_next_run_reuses_warm_fallback(self):
        open_patch, replace_patch = self._locked_patches()
        with open_patch, replace_patch:
            self.mgr._repair_identity_access()
        fallback = os.path.join(self.folder, "identity-user")
        with open(os.path.join(fallback, tunnel.GOOL_IDENTITY_FILE),
                  "w", encoding="utf-8") as fh:
            fh.write("warm identity")
        mgr2 = tunnel.TunnelManager(
            vendor_dir=os.path.join(self.tmp, "vendor"),
            data_dir=self.tmp, on_log=self.logs.append)
        try:
            self.assertTrue(mgr2._gool_identity_ready())
            open_patch, replace_patch = self._locked_patches()
            with open_patch, replace_patch:
                self.assertEqual(mgr2._repair_identity_access(), [])
            self.assertEqual(mgr2.identity_dir(), fallback)
        finally:
            mgr2.stop()

    def test_locked_fallback_moves_to_next_candidate(self):
        fallback = os.path.join(self.folder, "identity-user")
        os.makedirs(fallback)
        locked2 = os.path.join(fallback, "aether-masque.toml")
        with open(locked2, "w", encoding="utf-8") as fh:
            fh.write("admin-owned identity")
        self.locked.append(os.path.abspath(locked2))
        open_patch, replace_patch = self._locked_patches()
        with open_patch, replace_patch:
            stuck = self.mgr._repair_identity_access()
        self.assertEqual(stuck, [])
        self.assertEqual(
            self.mgr.identity_dir(),
            os.path.join(self.folder, "identity-user-2"))

    def test_accessible_primary_stays_primary(self):
        mgr = tunnel.TunnelManager(
            vendor_dir=os.path.join(self.tmp, "vendor"),
            data_dir=os.path.join(self.tmp, "clean"),
            on_log=self.logs.append)
        try:
            self.assertEqual(mgr._repair_identity_access(), [])
            self.assertEqual(mgr.identity_dir(), mgr.data_dir())
        finally:
            mgr.stop()


class TestSingleInstance3510(unittest.TestCase):
    def test_mutex_name_independent_of_exe_and_version(self):
        import translator_app_v3 as ui
        profile = os.path.join(self.tmp_profile(), "kaman-ai-translator")
        name = ui._single_instance_mutex_name(profile)
        self.assertTrue(name.startswith(
            "Local\\KamanAITranslator.SingleInstance."))
        # Same profile, however the exe is named or versioned: the
        # name is derived from the profile only.
        self.assertEqual(
            name, ui._single_instance_mutex_name(profile + os.sep))
        other = ui._single_instance_mutex_name(
            os.path.join(self.tmp_profile(), "other-profile"))
        self.assertNotEqual(name, other)

    def tmp_profile(self):
        return tempfile.gettempdir()

    def test_main_acquires_mutex_before_window(self):
        import translator_app_v3 as ui
        src = inspect.getsource(ui)
        main_at = src.rindex('if __name__ == "__main__":')
        main_src = src[main_at:]
        self.assertLess(main_src.index("_acquire_single_instance()"),
                        main_src.index("QApplication(sys.argv)"))
        self.assertLess(main_src.index("_acquire_single_instance()"),
                        main_src.index("ModernTranslatorApp()"))
        self.assertIn("_activate_existing_instance()", main_src)
        self.assertIn("CreateMutexW", src)
        self.assertIn("ERROR_ALREADY_EXISTS", src)


if __name__ == "__main__":
    unittest.main()
