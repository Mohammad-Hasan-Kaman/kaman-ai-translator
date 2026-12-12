#!/usr/bin/env python3
"""3.5.0 maximum-quality pipeline tests: structured extraction, EPUB
native structure, text-layer health/routing, glossary, omission/addition
verification, two-pass max mode vs fast, explicit model fallback, and
expanded Persian polish. Defect strings come from the 3.4.19 baseline."""
import json
import os
import sys
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import kaman_core as core

Z = "\u200c"


def span(text, size=11, x=50, y=100, font="Serif", flags=0):
    return {"text": text, "size": size, "font": font, "flags": flags,
            "bbox": (x, y, x + len(text) * 5, y + size),
            "origin": (x, y + size)}


def line(spans, y):
    return {"spans": spans, "bbox": (spans[0]["bbox"][0], y, 350, y + 14)}


def sample_blocks():
    return [
        {"type": 0, "lines": [
            line([span("2.", 18, 50, 40, "Serif Bold", 16)], 40),
            line([span("Evidence: Atheists", 18, 50, 62, "Serif Bold", 16)], 62),
            line([span("and Their Fathers", 18, 50, 84, "Serif Bold", 16)], 84)]},
        {"type": 0, "lines": [
            line([span("SINCE I WILL BE looking at ", 11, 50, 120),
                  span("atheists", 11, 200, 120, "Serif Italic", 2),
                  span(" and faith.", 11, 240, 120),
                  span("9", 7, 300, 116)], 120),
            line([span("The pattern continues here with more body text.", 11, 50, 136)], 136),
            line([span("New paragraph starts indented and goes on here.", 11, 72, 152)], 152),
            line([span("It continues on the next line of the paragraph.", 11, 50, 168)], 168)]},
        {"type": 0, "lines": [
            line([span("A quoted passage in smaller indented type here.", 9.5, 86, 200)], 200),
            line([span("Second quoted line in the same block quote.", 9.5, 86, 214)], 214)]},
        {"type": 0, "lines": [
            line([span("1. First item in the list of the model here", 11, 50, 250)], 250),
            line([span("2. Second item follows with numbering kept", 11, 50, 266)], 266)]},
    ]


def test_structured_extraction_recovers_structure():
    out = core.structured_text_from_dict(
        {"blocks": sample_blocks()}, (0, 0, 400, 600))
    assert "## 2. Evidence: Atheists and Their Fathers" in out, out
    assert "*atheists*" in out
    assert "faith.[^9]" in out
    assert "\n\nNew paragraph starts indented" in out
    assert "paragraph. It continues" not in out  # same paragraph joined
    assert "> A quoted passage" in out
    assert out.count("> ") == 1  # quote lines merged into one paragraph
    assert "1. First item" in out and "2. Second item" in out


def test_two_column_reading_order():
    lines = []
    for i in range(8):
        for x, label in ((40, "Left"), (320, "Right")):
            ln = line([span(f"{label} column line {i} with body text.",
                            11, x, 100 + i * 16)], 100 + i * 16)
            ln["bbox"] = (x, ln["bbox"][1], x + 240, ln["bbox"][3])
            lines.append(ln)
    out = core.structured_text_from_dict(
        {"blocks": [{"type": 0, "lines": lines}]}, (0, 0, 640, 600))
    assert out.index("Left column line 7") < out.index("Right column line 0")


def test_header_footer_and_nav_removed():
    blocks = [
        {"type": 0, "lines": [line([span("Faith of the Fatherless", 9, 50, 10)], 10)]},
        {"type": 0, "lines": [line([span(
            "Body text that is long enough to be the real content of page.",
            11, 50, 200)], 200)]},
        {"type": 0, "lines": [line([span("144", 9, 200, 580)], 580)]},
    ]
    out = core.structured_text_from_dict(
        {"blocks": blocks}, (0, 0, 400, 600),
        boiler={"faith of the fatherless"})
    assert "Body text" in out
    assert "Fatherless" not in out and "\n144" not in out
    assert core.clean_extracted_text(
        "Note text. Back to text. antiSemitism . . . ﬁgure"
    ) == "Note text. anti-Semitism … figure"


def test_text_layer_health_and_routing():
    healthy = core.assess_text_layer(
        "Hello world, this is a normal English sentence with enough words "
        "to judge the text layer health properly today and tomorrow.")
    assert healthy["verdict"] == "healthy"
    degraded = core.assess_text_layer(
        "Ã©Ã¨ â€™ \ufffd\ufffd abcdefghijklmnopqrstuvwxyzabcdefghij")
    assert degraded["verdict"] == "degraded"
    scanned = core.assess_text_layer("", has_image=True)
    assert scanned["verdict"] == "scanned"
    assert core.page_route(healthy, True, "max") == "text"
    assert core.page_route(degraded, True, "max") == "hybrid"
    assert core.page_route(degraded, True, "fast") == "text"
    assert core.page_route(scanned, True, "max") == "image"
    assert core.page_route(scanned, False, "max") == "empty"


def _make_epub(path):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("META-INF/container.xml",
                   '<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:'
                   'opendocument:xmlns:container"><rootfiles>'
                   '<rootfile full-path="OEBPS/content.opf"/>'
                   '</rootfiles></container>')
        z.writestr("OEBPS/content.opf",
                   '<?xml version="1.0"?><package xmlns="http://www.idpf.org/'
                   '2007/opf"><metadata xmlns:dc="http://purl.org/dc/elements/'
                   '1.1/"><dc:title>Test Book</dc:title>'
                   '<dc:creator>An Author</dc:creator></metadata><manifest>'
                   '<item id="c1" href="c1.xhtml" '
                   'media-type="application/xhtml+xml"/>'
                   '<item id="notes" href="notes.xhtml" '
                   'media-type="application/xhtml+xml"/></manifest>'
                   '<spine><itemref idref="c1"/><itemref idref="notes"/>'
                   '</spine></package>')
        z.writestr("OEBPS/c1.xhtml",
                   '<html><body><h2>Chapter One</h2><p>Body text about '
                   '<em>atheism</em> and fathers in history and psychology '
                   'today.<a href="notes.xhtml#n1">1</a> More body follows '
                   'here for length and words.</p><blockquote><p>Quoted '
                   'words from another writer about faith and family life.'
                   '</p></blockquote></body></html>')
        z.writestr("OEBPS/notes.xhtml",
                   '<html><body><h2>Notes</h2><p id="n1">1 A note about '
                   'the source book and its author. '
                   '<a href="c1.xhtml">Back to text</a></p></body></html>')


def test_epub_native_structure(tmp_path=None):
    path = os.path.join(str(tmp_path) if tmp_path else "/tmp",
                        "test3420.epub")
    _make_epub(path)
    native = core.extract_epub_native(path)
    assert native["title"] == "Test Book"
    assert native["headings"] == ["Chapter One", "Notes"]
    assert "source book" in native["notes"]["n1"]
    rendered = core._epub_render_blocks(native["blocks"])
    assert "## Chapter One" in rendered
    assert "*atheism*" in rendered and "today.[^1]" in rendered
    assert "> Quoted words" in rendered
    assert "Back to text" not in rendered
    ctx = core.build_book_context(None, path, None)
    assert ctx["title"] == "Test Book" and ctx["headings"]


def test_structure_block_cleaning():
    polluted = {
        "headings": ["26 S. Freud, Leonardo da Vinci and a Memory of His",
                     "2. Evidence: Atheists and Their Fathers",
                     "Faith of the Frontless"],
        "labels": ["Key Terms", "3 Ibid., chap. 5 and 6."],
        "toc": ["Faith of the Fatherless: The Psychology of Atheism",
                "2. Evidence: Atheists and Their Fathers"],
    }
    block = core.structure_prompt_block(polluted)
    assert "Freud, Leonardo" not in block
    assert "Frontless" not in block
    assert "Ibid" not in block
    assert "Evidence: Atheists" in block and "Key Terms" in block


def test_glossary_candidates_and_block():
    texts = ["Sigmund Freud wrote about atheism. Freud and the defective "
             "father hypothesis. Sigmund Freud again on *atheism* and "
             "*defective father* patterns in history."]
    candidates = core.extract_glossary_candidates(texts, ["Freud and Fathers"])
    assert any("Freud" in c for c in candidates)
    block = core.glossary_prompt_block(
        [{"source": "atheist", "target": f"خدا{Z}ناباور"}],
        candidates, ["Sigmund Freud"], chapter="2. Evidence")
    assert "atheist = " in block and "Current chapter" in block
    assert "Sigmund Freud" in block


def test_verify_translation_omission_addition():
    source = "## Head\n\nText in 1939.[^94] Ratio 3.14 here.\n\nMore text."
    good = f"## عنوان\n\nمتن در 1939.۹۴ نسبت 3.14 است.\n\nمتن بیشتر."
    assert core.verify_translation(source, good, "en2fa") == []
    bad = "متن بدون عدد و عنوان"
    issues = core.verify_translation(source, bad, "en2fa")
    assert any("numbers missing" in i for i in issues)
    assert any("footnote" in i for i in issues)
    assert any("heading" in i for i in issues)
    added = good + " سال 2050 اضافه شد."
    assert any("numbers added" in i
               for i in core.verify_translation(source, added, "en2fa"))


def test_polish_expanded_baseline_defects():
    cases = {
        "کتاب\u00adها": f"کتاب{Z}ها",
        "می\u200dکند": f"می{Z}کند",
        "بیخدایی": f"بی{Z}خدایی",
        "بیپناه": f"بی{Z}پناه",
        "همجنسگرا": f"همجنس{Z}گرا",
        "بهسرعت": f"به{Z}سرعت",
        "هفتسالگی": f"هفت{Z}سالگی",
        "خداناباور": f"خدا{Z}ناباور",
        "متن . . . ادامه": "متن … ادامه",
    }
    for wrong, right in cases.items():
        got = core.polish_persian(wrong)
        assert got == right, f"{wrong!r} -> {got!r}, expected {right!r}"
    assert "\u00ad" not in core.polish_persian("a\u00adb")
    assert "\u200d" not in core.polish_persian(f"می{Z}کند\u200d")


class FakePage:
    parent = None
    rect = None

    def get_text(self, kind="text", flags=0):
        if kind == "dict":
            return {"blocks": sample_blocks()}
        return ("Evidence atheists fathers faith pattern paragraph quoted "
                "list model numbering text body history psychology today")

    def get_images(self, full=True):
        return []


class FakeEngine:
    def __init__(self):
        self.calls = []

    def generate(self, prompt, system=None, image_png=None, json_mode=True,
                 on_delta=None):
        self.calls.append(prompt)
        if "second pass" in prompt:
            return json.dumps(
                {"ok": False, "issues": ["omission"],
                 "corrected_translation":
                 "## ۲. شواهد: خدا‌ناباوران و پدرانشان\n\nمتن اصلاح‌شدهٔ کامل "
                 "صفحه با همهٔ جمله‌ها و نشان پانوشت.۹ و ادامهٔ پاراگراف."},
                ensure_ascii=False)
        return json.dumps({"body_text": "پیش‌نویس ناقص"}, ensure_ascii=False)


def test_max_mode_two_passes_fast_one():
    cfg = dict(core.CONFIG_DEFAULTS)
    assert core.quality_mode_of(cfg) == "max"
    engine = FakeEngine()
    out, _tail, source = core.translate_page(engine, FakePage(), cfg, "en2fa")
    assert len(engine.calls) == 2, engine.calls
    assert "اصلاح‌شده" in out
    assert engine.last_run_stats["requests"] == 2
    assert engine.last_run_stats["mode"] == "max"
    assert "## 2. Evidence" in source

    cfg["quality_mode"] = "fast"
    fast = FakeEngine()
    out_fast, _t, _s = core.translate_page(fast, FakePage(), cfg, "en2fa")
    assert len(fast.calls) == 1
    assert "پیش‌نویس" in out_fast


def test_review_keeps_better_version():
    class WorseEngine:
        def generate(self, prompt, system=None, image_png=None,
                     json_mode=True, on_delta=None):
            return json.dumps(
                {"ok": False, "corrected_translation":
                 "ترجمهٔ بدتر بدون عدد و بدون عنوان ولی به اندازهٔ کافی بلند "
                 "برای رد شدن از آستانهٔ نصف طول ترجمهٔ اصلی این صفحه است."},
                ensure_ascii=False)

    source = "## Head\n\nText in 1939.[^94] and more words here."
    draft = "## عنوان\n\nمتن در 1939.۹۴ و واژه‌های بیشتر این‌جا."
    out = core.review_translation(
        WorseEngine(), source, draft, "en2fa", dict(core.CONFIG_DEFAULTS))
    assert out == draft


def test_image_and_hybrid_prompts_carry_layout_rules():
    image = core.build_image_prompt("en2fa")
    for marker in ("left column", "page numbers", "block quotations",
                   "hyphenated", "captions", "Tables"):
        assert marker in image, marker
    hybrid = core.build_hybrid_prompt("flawed text", "en2fa")
    assert "ground truth" in hybrid and "flawed text" in hybrid
    prompt = core.build_prompt("Text [^9]", "en2fa", rich_context="GLOSS")
    assert "GLOSS" in prompt and "[^12]" in prompt


def test_fallback_notice_is_explicit():
    class Engine:
        fallback_notice = "مدل جایگزین استفاده شد"

    engine = Engine()
    assert core.pop_fallback_notice(engine) == "مدل جایگزین استفاده شد"
    assert core.pop_fallback_notice(engine) == ""
    assert core.CONFIG_DEFAULTS["gemini_fallback"] is True
    assert core.CONFIG_DEFAULTS["quality_mode"] == "max"
    assert core.APP_VERSION == "3.5.0"


def test_max_review_is_targeted_and_economical():
    # صفحهٔ تمیز: راستی‌آزمایی قطعی پاس می‌شود و درخواست دوم ساخته نمی‌شود
    source = ("## Head\n\nText in 1939 about fathers and faith in "
              "history.[^94]\n\nMore text about psychology and family.")
    clean = ("## عنوان\n\nمتن در 1939 دربارهٔ پدران و ایمان در "
             "تاریخ.۹۴\n\nمتن بیشتر دربارهٔ روان‌شناسی و خانواده.")
    suspicious, aligned = core.suspicious_paragraphs(source, clean, "en2fa")
    assert aligned and suspicious == [], suspicious

    class CountingEngine:
        def __init__(self):
            self.calls = []

        def generate(self, prompt, system=None, image_png=None,
                     json_mode=True, on_delta=None):
            self.calls.append(prompt)
            return json.dumps({"corrected": []})

    engine = CountingEngine()
    stats = {}
    out = core._review_pass(engine.generate, source, clean, "en2fa",
                            dict(core.CONFIG_DEFAULTS), stats=stats)
    assert out == clean and engine.calls == []
    assert stats["review_skipped_clean"] == 1

    # فقط پاراگراف مشکوک (عدد گمشده) با پرامپت فشرده بازبینی می‌شود
    draft = clean.replace("1939", "سال")
    suspicious, aligned = core.suspicious_paragraphs(source, draft, "en2fa")
    assert aligned and [i for i, _r in suspicious] == [1], suspicious
    prompt = core.build_targeted_review_prompt(
        source, draft, "en2fa", suspicious)
    assert "PARAGRAPH 1" in prompt and "More text about psychology" not in prompt

    class TargetedEngine:
        def __init__(self):
            self.calls = []

        def generate(self, prompt, system=None, image_png=None,
                     json_mode=True, on_delta=None):
            self.calls.append(prompt)
            return json.dumps({"corrected": [
                {"index": 1, "text": clean.split("\n\n")[1]}]},
                ensure_ascii=False)

    engine2 = TargetedEngine()
    stats2 = {}
    fixed = core._review_pass(engine2.generate, source, draft, "en2fa",
                              dict(core.CONFIG_DEFAULTS), stats=stats2)
    # مرحلهٔ ۳: رقم سال در پاراگراف اصلاح‌شده فارسی می‌شود (1939 -> ۱۹۳۹)
    assert fixed == clean.replace("1939", "۱۹۳۹")
    assert len(engine2.calls) == 1 and stats2["review_targeted"] is True
    assert stats2["review_prompt_chars"] < len(
        core.build_qc_prompt(source, draft, "en2fa"))


def test_html_export_quote_and_emphasis():
    html = core._html_translation("## عنوان\n\n> نقل‌قول *مهم* و **پررنگ**")
    assert "<h3>عنوان</h3>" in html
    assert "<blockquote>" in html and "<em>مهم</em>" in html
    assert "<strong>پررنگ</strong>" in html


def test_stage3_measured_fixes():
    # استخراج: anti- Semitism / بیضی+نقطه / ستارهٔ عنوان
    cleaned = core.clean_extracted_text(
        "anti- Semitism … . Albert Camus* (1913-1960)")
    assert "anti-Semitism" in cleaned and "…." in cleaned
    assert "Camus (1913-1960)" in cleaned
    # پرداخت: گیومه، کامای لاتین، رقم سال فارسی، عنوان لاتین دست‌نخورده
    polished = core.polish_persian(
        "او گفت “سلام”, در سال 1914 و *Title 50 Years* و مادهگرایان")
    assert "«سلام»،" in polished and "۱۹۱۴" in polished
    assert "*Title 50 Years*" in polished and "ماده‌گرایان" in polished
    # نشان پانوشت مخلوط گم شمرده نمی‌شود
    assert core._footnote_markers("متن.»۴۲ و [^47]") == {"42": 1, "47": 1}
    # پاراگراف نقل‌قول/ایتالیک بازبینی معنایی هدفمند می‌گیرد
    suspicious, aligned = core.suspicious_paragraphs(
        "> quoted *text* here.\n\nplain text here.",
        "> نقل *متن* این‌جا.\n\nمتن ساده این‌جا.", "en2fa")
    assert aligned and suspicious[0][0] == 0
    assert "semantic-risk" in suspicious[0][1]


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {name}: {exc!r}")
    print(f"{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
