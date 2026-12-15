"""3.6.1: 12-direction quality rules + deterministic marker/Persian cleanup."""
import os, sys, tempfile, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="kaman-361-")  # forced: setdefault is a no-op on Windows (APPDATA always set) and let a test overwrite the real config (3.6.17)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import kaman_core as core


class TestQuality361(unittest.TestCase):
    def test_version(self):
        self.assertTrue(core.APP_VERSION.startswith("3.6."))

    def test_shared_rules_all_directions(self):
        self.assertEqual(len(core.DIRECTIONS), 12)
        for key, d in core.DIRECTIONS.items():
            self.assertIn("FIDELITY OF STRENGTH", d["system"], key)
            self.assertIn("VERB DISTINCTIONS", d["system"], key)
            self.assertIn("QUOTE INTEGRITY", d["system"], key)
            self.assertIn("FINAL PROOFREAD", d["system"], key)

    def test_target_rules(self):
        self.assertIn("Persian specifics", core.DIRECTIONS["en2fa"]["system"])
        self.assertIn("Arabic specifics", core.DIRECTIONS["fa2ar"]["system"])
        self.assertIn("French specifics", core.DIRECTIONS["ar2fr"]["system"])
        self.assertIn("English specifics", core.DIRECTIONS["fr2en"]["system"])

    def test_marker_normalisation(self):
        self.assertIn("time.[12] As", core.clean_output_markdown(
            "memories change over time. [12] As the author", "fa2en"))
        self.assertIn("time.[12] As", core.clean_output_markdown(
            "memories change over time.12 As the author", "ar2en"))
        self.assertIn("temps.[12]", core.clean_output_markdown(
            "changent avec le temps [12]. Comme", "ar2fr"))
        self.assertIn("»94", core.clean_output_markdown(
            "« Nous sommes le récit » 94.", "ar2fr"))
        # decimal numbers are untouched
        self.assertIn("3.14", core.clean_output_markdown(
            "the value is 3.14 today", "fa2en"))

    def test_persian_fixes(self):
        out = core.polish_persian(
            "بر‌مرور زمان به یاد می‌آریم و خاطرات کودکانه و هُویّت")
        self.assertIn("به مرور زمان", out)
        self.assertIn("می‌آوریم", out)
        self.assertIn("خاطرات کودکی", out)
        self.assertIn("هویت", out)
        self.assertNotIn("هُویّت", out)


    def test_round2_cleanup(self):
        out = core.clean_output_markdown(
            "كما ي写道 الكاتب: «نحن السرد».94", "fr2ar")
        self.assertIn("يقول", out)
        self.assertNotIn("写", out)
        out = core.clean_output_markdown(
            "لا يستحضر ماضيه بل يعيد بنائه في عام ١٩٩٨ ونستحضرها والماضي",
            "fa2ar")
        self.assertIn("يعيد بناءه", out)
        self.assertIn("1998", out)
        self.assertIn("نستحضره", out)
        out = core.clean_output_markdown(
            "le récit que nous nous racontons sur nous-mêmes", "ar2fr")
        self.assertIn("que nous racontons", out)
        out = core.clean_output_markdown(
            "the stories we tell about ourselves and their pasts", "fa2en")
        self.assertIn("the story we tell", out)
        self.assertIn("their past", out)
        out = core.polish_persian(
            "استحضار می‌کنیم و ۴۲ در صد و تغییر می‌کنند.۱۲ و ادامه")
        self.assertIn("به یاد می‌آوریم", out)
        self.assertIn("۴۲ درصد", out)
        self.assertIn(".[۱۲] و", out)


    def test_round3_cleanup(self):
        for key, d in core.DIRECTIONS.items():
            self.assertIn("PRONOUN LEDGER", d["system"], key)
        out = core.clean_output_markdown(
            "القطعة الصامتة لم ترتجف صوتها وبعض الأبواب لا يُفتح إلا من الداخل",
            "fr2ar")
        self.assertIn("الغرفة الصامتة", out)
        self.assertIn("لم يرتجف صوتها", out)
        self.assertIn("لا تُفتح إلا", out)
        out = core.polish_persian("پر از چیز‌هایی بود که هرگز نیفتاده بود")
        self.assertIn("گفته نشده بود", out)


    def test_review_prompts_have_ledger(self):
        qc = core.build_qc_prompt("She spoke.", "Elle parla.", "en2fr")
        self.assertIn("PRONOUN LEDGER", qc)
        self.assertIn("never renumber", qc)
        targeted = core.build_targeted_review_prompt(
            "She spoke.\n\nHe left.", "Elle parla.\n\nIl partit.",
            "en2fr", [(0, ["semantic-risk"])])
        self.assertIn("PRONOUN LEDGER", targeted)


if __name__ == "__main__":
    unittest.main()
