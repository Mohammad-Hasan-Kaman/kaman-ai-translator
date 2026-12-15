"""3.6.5: pill still flipped to direct during the connection test.

Live evidence 2026-12-15: running instance was really 3.6.4
(started 10:49:43, provider openai local with local_tunnel on);
the monitor log shows a route-ladder climb at 10:54:40 inside the
reported test window, connected 10:55:08. Resolving the test route
could tear the tunnel down and publish a direct final state, then
the monitor rebuilt the tunnel and the pill flipped back to secure
connection. A connection test is now only a probe: it does not
tear the tunnel down, does not take over route ownership and does
not publish intermediate states. The pill stays completely fixed
during the test and only the real final state is shown once.
"""
import os, sys, tempfile, time, types, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="kaman-365-")  # forced: setdefault is a no-op on Windows (APPDATA always set) and let a test overwrite the real config (3.6.17)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PyQt6.QtWidgets import QApplication
import translator_app_v3 as ui
import tunnel

_app = QApplication.instance() or QApplication([])


class PillHold365(unittest.TestCase):
    def setUp(self):
        self.states = []
        self.mgr = tunnel.TunnelManager.configure(
            on_status=lambda s: self.states.append(s.get("state")))
        self.mgr.using_tunnel = True
        self.mgr.is_active = True
        self.mgr.http_port = 1844
        self.mgr._emit({"state": "tunnel"})
        self.assertEqual(self.states, ["tunnel"])

    def test_direct_probe_during_test_keeps_tunnel_and_pill(self):
        release = self.mgr.acquire_status_hold()
        try:
            # Route resolution for a local/direct test provider.
            route = self.mgr.note_direct("openai", "http://127.0.0.1:20128/v1", "auto")
            self.assertEqual(route["state"], "direct")
            self.assertFalse(route["using_tunnel"])
            # Tunnel itself is untouched and nothing reached the pill.
            self.assertTrue(self.mgr.using_tunnel)
            self.assertEqual(self.mgr.http_port, 1844)
            self.assertEqual(self.states, ["tunnel"])
            self.mgr._emit({"state": "checking"})
            self.mgr._emit({"state": "direct"})
            self.assertEqual(self.states, ["tunnel"])
        finally:
            release()
        # Only the real final state, once: still secure connection.
        self.assertEqual(self.states, ["tunnel", "tunnel"])

    def test_teardown_during_hold_preserves_tunnel(self):
        release = self.mgr.acquire_status_hold()
        try:
            route = self.mgr._teardown_locked()
            self.assertEqual(route["state"], "direct")
            self.assertTrue(self.mgr.using_tunnel)
            self.assertEqual(self.states, ["tunnel"])
        finally:
            release()
        self.assertEqual(self.states, ["tunnel"])

    def test_status_emitted_before_hold_delivered_after_is_held(self):
        self.mgr.using_tunnel = False
        stale = self.mgr._emit({"state": "direct"})
        # Delivery already happened for that emit; simulate the race
        # where delivery lands after the hold was taken.
        self.states.clear()
        self.mgr.using_tunnel = True
        release = self.mgr.acquire_status_hold()
        try:
            self.mgr._deliver_status(dict(stale))
            self.assertEqual(self.states, [])
        finally:
            release()
        self.assertEqual(self.states, ["tunnel"])

    def test_ui_drops_status_without_seq_during_hold(self):
        fake = types.SimpleNamespace(_tunnel_last_seq=0)
        release = self.mgr.acquire_status_hold()
        try:
            ui.ModernTranslatorApp._on_tunnel_status(
                fake, {"state": "direct"})
            self.assertFalse(hasattr(fake, "_tunnel_last_state"))
        finally:
            release()

    def test_real_sequence_repeated(self):
        # His exact sequence, several times in a row: press test,
        # route resolution emits checking/direct, test finishes.
        for _ in range(3):
            release = self.mgr.acquire_status_hold()
            try:
                self.mgr._emit({"state": "checking"})
                self.mgr.note_direct("gemini", "", "auto")
                self.mgr._emit({"state": "direct"})
                self.assertNotIn("direct", self.states)
                self.assertNotIn("checking", self.states)
            finally:
                release()
            self.assertEqual(self.states[-1], "tunnel")
        self.assertEqual(set(self.states), {"tunnel"})


if __name__ == "__main__":
    unittest.main()
