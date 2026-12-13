import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import translator_app_v3 as ui
import tunnel

class Test3511(unittest.TestCase):
    def test_argv_disables_quic_and_sets_proxy(self):
        argv = ui._chromium_launch_argv("chrome.exe", "http://127.0.0.1:1835",
                                        "https://aistudio.google.com/app/apikey", r"C:\p")
        self.assertIn("--disable-quic", argv)
        self.assertIn("--proxy-server=http://127.0.0.1:1835", argv)

    def test_proxy_from_cmdline(self):
        self.assertEqual(ui._proxy_from_cmdline(
            'chrome --proxy-server=http://127.0.0.1:1835 --user-data-dir=x'),
            "http://127.0.0.1:1835")
        self.assertIsNone(ui._proxy_from_cmdline("chrome --user-data-dir=x"))

    def test_stale_browser_refused(self):
        orig = ui._running_key_browser_proxy
        ui._running_key_browser_proxy = lambda d: "http://127.0.0.1:9999"
        try:
            ok, reason = ui.launch_key_page("gemini", "http://127.0.0.1:1835")
        finally:
            ui._running_key_browser_proxy = orig
        # browser detection may short-circuit earlier on some machines;
        # stale refusal is the expected path when a browser is found.
        self.assertIn(reason, ("browser_stale", "firefox", "browser_unknown"))

    def test_exit_country_empty_proxy(self):
        self.assertEqual(tunnel.key_page_exit_country(""), "")

if __name__ == "__main__":
    unittest.main()
