"""3.6.3: connection pill must not oscillate during the connection test.

Reported sequence: checking -> direct -> checking -> secure. Every
intermediate route decision during the test was emitted straight to
the pill. Now ApiTestWorker holds status notifications for the whole
test and only the real final state is delivered, once.
"""
import os, socket, sys, tempfile, threading, time, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="kaman-363-")  # forced: setdefault is a no-op on Windows (APPDATA always set) and let a test overwrite the real config (3.6.17)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PyQt6.QtWidgets import QApplication
import translator_app_v3 as ui
import kaman_core as core
import tunnel

_app = QApplication.instance() or QApplication([])


class _Proc:
    def poll(self):
        return None


class PillHold363(unittest.TestCase):
    def setUp(self):
        self.states = []
        self.mgr = tunnel.TunnelManager.configure(
            on_status=lambda s: self.states.append(s.get("state")))
        self._srv = socket.socket()
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(1)
        self.port = self._srv.getsockname()[1]
        self._orig_route = ui._make_engine_with_route
        self._orig_make = ui.make_engine
        self._orig_forced = tunnel.ensure_tunnel_forced

    def tearDown(self):
        ui._make_engine_with_route = self._orig_route
        ui.make_engine = self._orig_make
        tunnel.ensure_tunnel_forced = self._orig_forced
        self._srv.close()

    def emit(self, state):
        self.mgr.proc = _Proc() if state == "tunnel" else None
        self.mgr.using_tunnel = state == "tunnel"
        self.mgr.is_active = state in ("direct", "tunnel")
        self.mgr.http_port = self.port if state == "tunnel" else 0
        return self.mgr._emit({"state": state})

    def test_hold_buffers_intermediate_and_delivers_final_once(self):
        with self.mgr.hold_status():
            self.emit("checking")
            self.emit("direct")
            # last_status still updates: tunnel-death watch not blind.
            self.assertEqual(self.mgr.last_status["state"], "direct")
            self.emit("checking")
            self.emit("tunnel")
            self.assertEqual(self.states, [])
        self.assertEqual(self.states, ["tunnel"])

    def test_nested_hold_releases_only_at_outermost(self):
        with self.mgr.hold_status():
            with self.mgr.hold_status():
                self.emit("checking")
            self.emit("direct")
            self.assertEqual(self.states, [])
        self.assertEqual(self.states, ["direct"])

    def test_no_hold_still_emits_immediately(self):
        self.emit("direct")
        self.assertEqual(self.states, ["direct"])

    def test_connection_test_pill_stable(self):
        class LocEngine:
            should_continue = None
            def test(self):
                raise ui.TranslationError(core.msg("gemini_location"))

        class OkEngine:
            should_continue = None
            def test(self):
                return True, "ok"

        def fake_route(cfg, **kw):
            self.emit("checking")
            self.emit("direct")
            return LocEngine()

        def fake_forced(cfg, **kw):
            self.emit("checking")
            self.emit("tunnel")
            return f"http://127.0.0.1:{self.port}"

        ui._make_engine_with_route = fake_route
        ui.make_engine = lambda cfg, proxy_url=None: OkEngine()
        tunnel.ensure_tunnel_forced = fake_forced
        worker = ui.ApiTestWorker({"provider": "gemini"}, timeout_s=30)
        got = []
        worker.done.connect(lambda ok, msg: got.append((ok, msg)))
        worker.start()
        t0 = time.monotonic()
        while not got and time.monotonic() - t0 < 15:
            _app.processEvents()
            time.sleep(0.01)
        worker.wait(3000)
        _app.processEvents()
        self.assertEqual(got, [(True, "ok")])
        # Only the real final state reached the pill, exactly once.
        self.assertEqual(self.states, ["tunnel"])

    def test_cancelled_test_delivers_one_final_status(self):
        release = threading.Event()

        class SlowEngine:
            should_continue = None
            def test(self):
                release.wait(10)
                return True, "ok"

        def fake_route(cfg, **kw):
            self.emit("checking")
            self.emit("direct")
            return SlowEngine()

        ui._make_engine_with_route = fake_route
        worker = ui.ApiTestWorker({"provider": "openai"}, timeout_s=60)
        got = []
        worker.done.connect(lambda ok, msg: got.append((ok, msg)))
        worker.start()
        time.sleep(0.5)
        worker.cancel()
        t0 = time.monotonic()
        while not got and time.monotonic() - t0 < 5:
            _app.processEvents()
            time.sleep(0.01)
        self.assertEqual(len(got), 1)
        self.assertFalse(got[0][0])
        # Cancel freed the UI but released no intermediate pill state.
        self.assertEqual(self.states, [])
        release.set()
        worker.wait(3000)
        deadline = time.monotonic() + 5
        while not self.states and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(self.states, ["direct"])


if __name__ == "__main__":
    unittest.main()
