"""3.6.13: fragmented visual lines and a quote ending in its marker.

Real page (EPUB rendered by PyMuPDF): one visual line came back as
single-word lines at the same y (linked names), each classified as an
indented block quote, so the translation showed every name fragment in
guillemets on its own line. The first line of a quote paragraph carried
an NBSP span at body size, so that line was body and its continuation a
separate quote ending in marker 78; output cleanup then treated that
quote as a footnote definition and moved it to the page end.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kaman_core as core


def _span(text, x, y, size=11.0, font="Charis SIL Regular", flags=4, w=None):
    w = w if w is not None else len(text) * size * 0.45
    return {"text": text, "size": size, "font": font, "flags": flags,
            "bbox": (x, y, x + w, y + size + 5), "origin": (x, y + size)}


def _line(spans):
    return {"bbox": (min(s["bbox"][0] for s in spans),
                     min(s["bbox"][1] for s in spans),
                     max(s["bbox"][2] for s in spans),
                     max(s["bbox"][3] for s in spans)),
            "spans": spans}


def _body(text, y, x=33.0, size=11.0):
    return _line([_span(text, x, y, size, w=367 - x)])


def _sample_page():
    lines = [
        _body("Even before his death, he saw himself as having", 108.9, 44),
        _body("two major masters whom he took as models.", 122.1),
        _body("spiritual fathers. As he put it:", 135.3),
        _body("The earliest fascination I can recall is associated",
              160.3, 55, 8.2),
        _body("with the master, whose parables disclosed insights.",
              170.2, 55, 8.2),
        _body("He remained a model too sublime to follow.", 180.1, 55, 8.2),
        _line([_span("\xa0\xa0\xa0", 55, 189.2, 11.0, w=9.7),
               _span("It was in my ninth year that the presence of "
                     "Reb Menahem of Kotzk,", 64.7, 192.5, 8.2,
                     w=367 - 64.7)]),
        _body("known as the Kotzker, entered my life. Since then he has",
              203.2, 55, 8.2),
        _body("remained a steady companion in our world.", 213.1, 55, 8.2),
        _body("We can see that from his early youth, he felt influenced",
              272.8),
        _body("by male models on whom he patterned his life.", 286.0),
        _body("To anyone who knows the history, the figures treated", 385.0),
        _body("make a representative list: Pascal, Berkeley, Butler,", 398.2),
        _body("Burke, Mendelssohn, Paley, Wilberforce, Chateaubriand,",
              411.4),
        _line([_span("Schleiermacher, ", 33, 424.6, 11.0, w=81.2)]),
    ]
    lines[8]["spans"].append(_span("78", 300, 210.0, 6.4, flags=5, w=8))
    x = 123.3
    for word, wid in [("John ", 27.1), ("Henry ", 33.2), ("Cardinal ", 44.7),
                      ("Newman, ", 49.4), ("Alexis ", 32.6), ("de", 11.6)]:
        lines.append(_line([_span(word, x, 424.6, 11.0, w=wid)]))
        x += wid + 9.0
    lines.append(_body("Tocqueville, Kierkegaard, Chesterton, Schweitzer,",
                       437.8))
    lines.append(_body("Heschel. But otherwise, the list is one of", 451.0))
    x = 33.0
    for word, wid in [("father-son ", 49.4), ("relationships—or ", 81.3),
                      ("of ", 12.3), ("good ", 24.9),
                      ("father-substitute-and-son", 113.3)]:
        lines.append(_line([_span(word, x, 464.2, 11.0,
                                  "Charis SIL Italic", 6, wid)]))
        x += wid + 13.2
    return {"blocks": [{"type": 0, "lines": lines}]}


def test_fragmented_names_stay_in_the_sentence():
    out = core.structured_text_from_dict(_sample_page(), (0, 0, 400, 600))
    assert "Schleiermacher, John Henry Cardinal Newman, Alexis de " \
           "Tocqueville" in out, out
    assert "> John" not in out and "> Henry" not in out, out
    assert "*father-son relationships—or of good " \
           "father-substitute-and-son*" in out, out


def test_quote_paragraph_not_split_at_nbsp_line():
    out = core.structured_text_from_dict(_sample_page(), (0, 0, 400, 600))
    assert "> It was in my ninth year" in out, out
    assert "Kotzk, known as the Kotzker, entered my life" in out, out
    assert out.count("> ") == 2, out  # two quote paragraphs, no more


def test_quote_ending_in_marker_is_not_a_footnote():
    model = (
        "متن بدنهٔ نخست است و ادامه دارد.\n"
        "> در نه سالگی‌ام بود که حضور ربی مناخم مندل کوتسک، معروف به "
        "کوتسکر، وارد زندگی من شد و همدم همیشگی من باقی مانده است.۷۸\n"
        "پاراگراف بعدی بدنه است و پس از نقل‌قول می‌آید و ادامه دارد.\n"
        "۷۹. پانوشت واقعی در پایان صفحه."
    )
    out = core.clean_output_markdown(model, "en2fa")
    assert out.index("در نه سالگی") < out.index("پاراگراف بعدی"), out
    assert "۷۸. در نه سالگی" not in out, out
    assert out.rstrip().endswith("۷۹. پانوشت واقعی در پایان صفحه."), out


def test_short_italic_footnote_still_moves_to_end():
    out = core.clean_output_markdown(
        "بدنه است.\n> *اینکه او کیست.*۲\nادامهٔ بدنه است.", "en2fa")
    assert out.rstrip().endswith("۲. اینکه او کیست."), out


def test_two_columns_are_not_merged_across_the_gutter():
    lines = []
    for i in range(8):
        for x, label in ((40, "Left"), (320, "Right")):
            ln = _line([_span(f"{label} column line {i} with body text.",
                              x, 100 + i * 16, 11.0, w=240)])
            lines.append(ln)
    out = core.structured_text_from_dict(
        {"blocks": [{"type": 0, "lines": lines}]}, (0, 0, 640, 600))
    assert out.index("Left column line 7") < \
        out.index("Right column line 0"), out
    assert "Left column line 0 with body text. Right" not in out, out
