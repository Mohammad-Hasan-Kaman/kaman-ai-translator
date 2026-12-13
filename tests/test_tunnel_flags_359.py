"""3.5.9: Aether 2.5.0 interactive questions must never hang an attempt.

Kamand's tunnel died because --masque alone left the transport choice
unpinned and Aether 2.5.0 asked interactively forever. Translator had
the same masque-h3 attempt and no -4 pin and an open stdin.
"""
import inspect
import unittest

import tunnel


class TestTunnelFlags359(unittest.TestCase):
    def test_masque_h3_pins_transport(self):
        attempt = next(a for a in tunnel.BASE_ATTEMPTS
                       if a["id"] == "masque-h3")
        self.assertIn("--h3", attempt["args"])

    def test_every_attempt_pins_ipv4(self):
        mgr = tunnel.TunnelManager()
        mgr.socks_port = 1832
        mgr.http_port = 1833
        for attempt in mgr.attempts():
            args = mgr.build_args(attempt)
            self.assertIn("-4", args, attempt["id"])
            self.assertIn("--scan", args, attempt["id"])

    def test_spawn_closes_stdin(self):
        src = inspect.getsource(tunnel.TunnelManager._spawn_attempt)
        self.assertIn("stdin", src)
        self.assertIn("DEVNULL", src)


if __name__ == "__main__":
    unittest.main()
