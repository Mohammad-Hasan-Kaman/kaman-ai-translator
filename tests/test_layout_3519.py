"""3.5.19: paragraph order, footnotes separated, heading at section
start, unified digits, bidi quote end, long-quote boundary."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kaman_core as core

SAMPLE = (
    "ولز در خودزندگی‌نامه‌اش از پدرش نوشته است.۱۰۰\n"
    "۱۰۱. یادداشت نخست دربارهٔ ولز.\n"
    "پاراگراف میانی متن اصلی است و ادامه دارد.۱۰۳\n"
    "> احساس خصومت متقابل میان آن‌ها بود و تا مرز تحقیر پیش می‌رفت.۱۰۴«.\n"
    "ولز که از پدر و برادرانش فاصله گرفته بود، در خودزندگی‌نامهٔ خویش چنین نوشت.\n"
    "۱۰۲. اچ. جی. ولز (1866-1946)۱۰۰\n"
    "۱۰۴. یادداشت پایانی.\n"
)

def test_layout_order_footnotes_heading_digits():
    out = core.response_to_output(
        json.dumps({"body_text": SAMPLE}, ensure_ascii=False), "en2fa")
    lines = [l for l in out.splitlines() if l.strip()]
    # heading at section start, unified Persian digits, marker attached
    assert lines[0].startswith("اچ. جی. ولز (۱۸۶۶-۱۹۴۶)۱۰۰"), lines[0]
    assert "1866" not in out and "1946" not in out
    # last body paragraph stays last body paragraph (before footnotes)
    body_end = out.index("۱۰۱. یادداشت نخست")
    assert out.index("فاصله گرفته بود") < body_end
    assert out.index("پاراگراف میانی") < out.index("فاصله گرفته بود")
    # footnotes at end, sorted, not inside body
    assert out.index("۱۰۱.") < out.index("۱۰۴. یادداشت پایانی")
    # bidi: quote end normalised, no reversed marker
    assert "۱۰۴«." not in out
    assert "».۱۰۴" in out
    # long quote own paragraph
    assert "\n\n«احساس خصومت" in out

def _line(text, x0, y0, x1, size=11.0, bold=False):
    return {"bbox": (x0, y0, x1, y0 + size + 2),
            "spans": [{"text": text, "size": size,
                       "bbox": (x0, y0, x1, y0 + size + 2),
                       "origin": (x0, y0 + size),
                       "flags": 16 if bold else 0,
                       "font": "Times-Bold" if bold else "Times"}]}

def test_extraction_reading_order_and_footnotes():
    lines = []
    lines.append(_line("H. G. Wells (1866-1946)100", 60, 40, 540, 14, True))
    for i in range(7):
        lines.append(_line(f"Left column sentence number {i} continues here.",
                           60, 80 + i * 16, 290))
        lines.append(_line(f"Right column sentence number {i} continues here.",
                           310, 80 + i * 16, 540))
    lines.append(_line("Distant from his father and brothers, he wrote on.",
                       60, 220, 540))
    lines.append(_line("100 A footnote about Wells and his family history.",
                       60, 700, 540, 9))
    lines.append(_line("101 Another footnote with more detail here.",
                       60, 714, 540, 9))
    page = {"blocks": [{"type": 0, "lines": lines}]}
    out = core.structured_text_from_dict(page, (0, 0, 600, 800))
    assert out.index("## H. G. Wells") < out.index("Left column")
    assert out.index("Left column sentence number 6") < \
        out.index("Right column sentence number 0")
    assert out.index("Right column sentence number 6") < \
        out.index("Distant from his father")
    assert out.index("Distant from his father") < out.index("[^100]")
    assert "[^100] A footnote" in out and "[^101] Another" in out

def test_prompt_order_rules():
    p = core.build_prompt("Hello.", "en2fa")
    assert "EXACT paragraph order" in p
    assert "END of the page" in p
