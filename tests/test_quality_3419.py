#!/usr/bin/env python3
"""3.4.19 Task 3 unit tests: polish_persian defect repair + safety cases,
heading-inline schema, HTML h3 export, extraction footnote separation.
Defect strings are the real ones measured on stored pages 56/57."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import kaman_core as core

Z = "\u200c"
polish = core.polish_persian


def test_real_defects_fixed():
    cases = {
        "زندگینامهنویسان": f"زندگی{Z}نامه{Z}نویسان",
        "توافقاند": f"توافق{Z}اند",
        "نمیتوانست": f"نمی{Z}توانست",
        "خانوادهاش": f"خانواده{Z}اش",
        "میرسد": f"می{Z}رسد",
        "میآمده": f"می{Z}آمده",
        "میکند": f"می{Z}کند",
        "دلآزده": f"دل{Z}آزده",
        "میستود": f"می{Z}ستود",
        "بزرگترین": f"بزرگ{Z}ترین",
        "عمیقتر": f"عمیق{Z}تر",
        "مینویسد": f"می{Z}نویسد",
        "کشیدهاند": f"کشیده{Z}اند",
        "کتابها": f"کتاب{Z}ها",
        "کتابهای من": f"کتاب{Z}های من",
        "کتابهایی": f"کتاب{Z}هایی",
        "خانهی او": f"خانه{Z}ی او",
        "شدهاست": "شده است",
        "کردهبود": "کرده بود",
        "روانشناسی": f"روان{Z}شناسی",
        "روانشناس": f"روان{Z}شناس",
        "جامعهشناسی": f"جامعه{Z}شناسی",
        "آنها": f"آن{Z}ها",
        "اینها": f"این{Z}ها",
        "سالها": f"سال{Z}ها",
        "دهها": f"ده{Z}ها",
        "ماها": f"ماه{Z}ها",
        "سختتر": f"سخت{Z}تر",
        "کوچکتر": f"کوچک{Z}تر",
        "میدانم": f"می{Z}دانم",
        "میگوید": f"می{Z}گوید",
        "نمیخواهم": f"نمی{Z}خواهم",
        "میکردند": f"می{Z}کردند",
        "میباشد": f"می{Z}باشد",
        "میشود": f"می{Z}شود",
    }
    for wrong, right in cases.items():
        got = polish(wrong)
        assert got == right, f"{wrong!r} -> {got!r}, expected {right!r}"


def test_footnote_and_ellipsis():
    assert polish("تغذیه می‌کرد.94 و ادامه") == f"تغذیه می{Z}کرد.۹۴ و ادامه"
    assert polish("زیگموند فروید (1856-1939)100") == "زیگموند فروید (۱۸۵۶-۱۹۳۹)۱۰۰"  # 3.5.19: digits unified
    assert polish("متن.... ادامه") == "متن… ادامه"
    assert polish("نسبت 3.14 است") == "نسبت 3.14 است"
    assert polish("نسخه 3.4.19") == "نسخه 3.4.19"


def test_arabic_letters_and_spacing():
    assert polish("يك كتاب") == "یک کتاب"
    assert polish("سلام ، دنیا ؟") == "سلام، دنیا؟"
    assert polish("« کتاب »") == "«کتاب»"
    assert polish(f"می{Z} شود") == f"می{Z}شود"


def test_safety_words_untouched():
    safe = [
        "میدان", "میزان", "میوه", "میهن", "میزبان", "میکروب", "میمون",
        "تنها", "تنهای من", "بها", "رها", "منها", "نهایی", "ابتدایی",
        "دفتر", "دختر", "مادر", "پدر", "برادر", "دیگر", "بهتر", "بهترین",
        "کمتر", "کمترین", "بیشتر", "بیشترین", "برتر", "برترین",
        "کارشناس", "دانشمند", "خردمند", "بلند", "چند", "زندان", "میدان",
        "خواند", "ماند", "تواند", "نشاند", "رساند", "خواباند", "آموزاند",
        "دهی", "وجهی", "شبهی", "تهی", "نهی",
        "دانشگاه", "کتابخانه", "بیمارستان", "همچنان", "همچنین",
        "نخستین", "اولین", "آخرین",
        f"می{Z}کند", f"کتاب{Z}ها", f"خانه{Z}ی",
    ]
    for word in safe:
        got = polish(word)
        assert got == word, f"safety: {word!r} -> {got!r}"


def test_sentence_level():
    src = "او نمیتوانست کتابهای بزرگترین نویسندگان را میخواند و خانوادهاش موافقاند."
    out = polish(src)
    assert f"نمی{Z}توانست" in out
    assert f"کتاب{Z}های" in out
    assert f"بزرگ{Z}ترین" in out
    assert f"می{Z}خواند" in out
    assert f"خانواده{Z}اش" in out
    assert f"موافق{Z}اند" in out


def test_response_to_output_polishes_and_keeps_heading_inline():
    raw = json.dumps({
        "title_or_headings": "",
        "subtitles": "",
        "authors": "",
        "publisher": "",
        "body_text": "پاراگراف ادامه دارد.\n\n## زیگموند فروید (1856-1939)\n\nاو میکند.",
    }, ensure_ascii=False)
    out = core.response_to_output(raw, "en2fa")
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert lines[0].startswith("پاراگراف"), out
    assert lines[1].startswith("زیگموند"), out  # 3.5.16: no raw Markdown
    assert f"می{Z}کند" in out
    assert "🔖" not in out


def test_front_matter_still_labelled():
    raw = json.dumps({
        "title_or_headings": "ایمان بی‌پدران",
        "subtitles": "",
        "authors": "پل ویتز",
        "publisher": "",
        "body_text": "متن",
    }, ensure_ascii=False)
    out = core.response_to_output(raw, "en2fa")
    assert "🔖 عنوان: ایمان" in out
    assert out.index("🔖") < out.index("متن")


def test_non_persian_target_not_polished():
    raw = json.dumps({"body_text": "He does it.94"}, ensure_ascii=False)
    out = core.response_to_output(raw, "fa2en")
    assert ".94" in out


def test_html_heading_export():
    html = core._html_translation("متن اول\n\n## سرفصل\n\nمتن <دوم>")
    assert "<h3>سرفصل</h3>" in html
    assert "&lt;دوم&gt;" in html


def test_extraction_footnote_separation():
    class FakePage:
        parent = None

        def get_text(self, kind="text", flags=0):
            return "He fed on it.94 Then more. The ratio is 3.14 exactly."

    out = core.extract_page_text(FakePage())
    # 3.5.0: نشان پانوشت صریح [^94] جای جداسازی با فاصله را گرفت
    assert "it.[^94]" in out, out
    assert "3.14" in out, out


def test_schema_and_prompts_carry_rules():
    assert "## " in core.JSON_SCHEMA_PART
    assert "front matter" in core.JSON_SCHEMA_PART
    for direction in ("en2fa", "ar2fa"):
        system = core.DIRECTIONS[direction]["system"]
        assert "ZWNJ" in system and "## " in system, direction
    qc = core.build_qc_prompt("src", "tr", "en2fa")
    assert "ZWNJ" in qc and "hoisted" in qc


def test_defaults():
    assert core.CONFIG_DEFAULTS["structure_ai"] is True
    assert core.CONFIG_DEFAULTS["context_tail_chars"] == 1200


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
