"""3.6.0: French directions, marker/negation prompt rules, output cleanup."""
import os, sys, tempfile, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="kaman-360-")  # forced: setdefault is a no-op on Windows (APPDATA always set) and let a test overwrite the real config (3.6.17)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import kaman_core as core


class TestFrench360(unittest.TestCase):
    def test_twelve_directions(self):
        self.assertEqual(len(core.DIRECTIONS), 12)
        for key in ("fr2fa", "fa2fr", "fr2en", "en2fr", "fr2ar", "ar2fr"):
            self.assertIn(key, core.DIRECTIONS)
        self.assertTrue(core.DIRECTIONS["fr2fa"]["rtl"])
        self.assertFalse(core.DIRECTIONS["fa2fr"]["rtl"])
        self.assertTrue(core.DIRECTIONS["fa2fr"]["source_rtl"])

    def test_prompt_rules_all_directions(self):
        for key, d in core.DIRECTIONS.items():
            self.assertIn("Footnote/citation markers", d["system"], key)
            self.assertIn("NEGATION", d["system"], key)
            self.assertIn("COMPLETENESS", d["system"], key)

    def test_marker_cleanup(self):
        out = core.clean_output_markdown(
            "متن نمونه است.[^94] و ارجاع دیگر.¹²", "ar2fa")
        self.assertNotIn("[^", out)
        self.assertIn("۹۴", out)
        self.assertIn("[12]", out)
        out_ar = core.clean_output_markdown("نص تجريبي.[^94]", "en2ar")
        self.assertNotIn("[^", out_ar)
        self.assertIn("94", out_ar)


if __name__ == "__main__":
    unittest.main()
