"""3.5.16: no raw Markdown in final text, footnotes at page end, bidi isolates."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import kaman_core as core

SAMPLE = (
    "## زندگی نیچه\n"
    "نیچه در ۱۵ اکتبر ۱۸۴۴ به دنیا آمد و پسر یک کشیش لوتری بود. "
    "کتاب *Aus meinem Leben* و سرود *Jesu meine Zuversicht* "
    "[عیسی، ایمان من] در خاطراتش آمده است.۲\n"
    "> *اینکه او کیست.*۲\n"
    "متن **مهم** و [پیوند](https://example.com) است.\n"
    "| نام | سال |\n|---|---|\n| نیچه | 1844 |\n"
    "> نقل‌قول واقعی از نیچه"
)


def test_no_raw_markdown_and_footnote_at_end():
    out = core.response_to_output(
        json.dumps({"body_text": SAMPLE}, ensure_ascii=False), "en2fa")
    for marker in ("*", ">", "#", "`"):
        assert marker not in out, (marker, out)
    assert "«" in out and "Aus meinem Leben" in out
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert lines[-1].startswith("۲. اینکه او کیست"), out
    assert "نیچه | ۱۸۴۴" in out or "نیچه | 1844" in out


def test_latin_runs_isolated():
    out = core.response_to_output(
        json.dumps({"body_text": SAMPLE}, ensure_ascii=False), "en2fa")
    assert "⁨Aus meinem Leben⁩" in out
    assert "⁨https://example.com⁩" in out


def test_prompt_rules():
    prompt = core.build_prompt("Hello.", "en2fa")
    assert "Persian punctuation must be natural" in prompt
    assert "END of the page" in core.STRUCTURE_MARKER_RULES
