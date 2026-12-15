"""3.6.2: targeted agreement/pronoun repair + review acceptance gate."""
import json, os, sys, tempfile, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="kaman-362-")  # forced: setdefault is a no-op on Windows (APPDATA always set) and let a test overwrite the real config (3.6.17)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import kaman_core as core


class TestQuality362(unittest.TestCase):
    def test_version(self):
        self.assertTrue(core.APP_VERSION.startswith("3.6."))

    def test_repair_triggering(self):
        # weak measured directions always repair
        for d in ("fa2ar", "fa2fr", "ar2fr"):
            self.assertTrue(core.agreement_repair_needed("متن", "texte", d), d)
        # gendered source into Arabic/French repairs
        self.assertTrue(core.agreement_repair_needed(
            "She spoke; he had never said it.", "x", "en2ar"))
        self.assertTrue(core.agreement_repair_needed(
            "Elle parla; il ne l'avait jamais dit.", "x", "fr2ar"))
        # healthy direction, no gender cue: no extra request
        self.assertFalse(core.agreement_repair_needed(
            "We rebuild the past.", "x", "en2fa"))
        # Arabic/French target always repairs (agreement risk)
        self.assertTrue(core.agreement_repair_needed(
            "We rebuild the past.", "x", "en2fr"))

    def test_repair_prompt_referents(self):
        p = core.build_agreement_repair_prompt("She spoke.", "x", "en2ar")
        self.assertIn("REFERENT TABLE", p)
        self.assertIn("NEVER merge", p)
        self.assertIn("GENDER-NEUTRAL", p)
        self.assertIn("لم يقله", p)

    def test_repair_pass_accepts_and_gates(self):
        src = "She spoke. He had never said it.[7]"
        draft = "تكلّمت. لم تقلها قط.[7]"
        fixed = "تكلّمت. لم يقله قط.[7]"
        calls = []
        def gen(prompt, system=None):
            calls.append(prompt)
            return json.dumps({"ok": False,
                               "corrected_translation": fixed},
                              ensure_ascii=False)
        out = core._agreement_repair_pass(gen, src, draft, "en2ar")
        self.assertIn("لم يقله", out)
        self.assertEqual(len(calls), 1)
        # renumbered marker must be rejected, draft kept
        def gen_bad(prompt, system=None):
            return json.dumps({"ok": False, "corrected_translation":
                               "تكلّمت. لم يقله قط.[1]"}, ensure_ascii=False)
        out = core._agreement_repair_pass(gen_bad, src, draft, "en2ar")
        # renumber rejected; deterministic gender fix on draft remains
        self.assertIn("لم يقله", out)
        self.assertIn("[7]", out)
        # no trigger: generate is never called
        def gen_boom(prompt, system=None):
            raise AssertionError("must not be called")
        out = core._agreement_repair_pass(
            gen_boom, "We rebuild it.", "ما بازسازی می‌کنیم.", "en2fa")
        self.assertIn("بازسازی", out)

    def test_review_gate_rejects_renumber(self):
        src = "She spoke.[7] \"Some doors open.\"31"
        draft = "Elle parla.[7] « Certaines portes s'ouvrent. »31"
        def gen(prompt, system=None):
            return json.dumps({"ok": False, "corrected_translation":
                               "Elle parla.[7] « Certaines portes "
                               "s'ouvrent. »[1]"}, ensure_ascii=False)
        out = core._review_pass(gen, src, draft, "en2fr", {})
        self.assertEqual(out, draft)

    def test_cleanup_362(self):
        out = core.clean_output_markdown(
            "Souvenir et identité\n\nprécisément le récit", "fa2fr")
        self.assertIn("Mémoire et identité", out)
        self.assertNotIn("précisément", out)
        out = core.clean_output_markdown(
            "أوضحت دراسات بحثية أن «نحن ما نرويه عن أنفسنا»", "fa2ar")
        self.assertIn("أظهر الباحثون", out)
        self.assertIn("الحكاية التي نرويها", out)


    def test_never_said_gender_check(self):
        src = "Elle parla; plein de ce qu'il n'avait jamais dit."
        out = core._fix_never_said_gender(src, "مليئًا بما لم تقله قط", "fr2ar")
        self.assertIn("لم يقله", out)
        src = "She spoke; full of what he had never said."
        out = core._fix_never_said_gender(src, "بما لم تقلها قط", "en2ar")
        self.assertIn("لم يقله", out)


if __name__ == "__main__":
    unittest.main()
