"""3.5.17: a transient Gemini 504 must not dead-end a page.

A large chunk that hits TransientServerError is split smaller and
continued; a small chunk is retried with spacing; the final message is
simple Persian with no raw detail.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import kaman_core as core


class FakePage:
    def __init__(self, text):
        self._text = text


def _page(text):
    return FakePage(text)


def test_large_chunk_splits_and_continues(monkeypatch):
    monkeypatch.setattr(core, "extract_page_structured", lambda page_obj, source_path=None: {
        "text": page_obj._text, "health": "good", "has_image": False,
        "source": "pdf-text"})
    monkeypatch.setattr(core, "page_route", lambda *a, **k: "text")
    monkeypatch.setattr(core.time, "sleep", lambda *_: None)

    calls = []

    class Engine:
        last_run_stats = None

        def generate(self, prompt, system=None, image_png=None,
                     json_mode=True, on_delta=None):
            calls.append(len(prompt))
            # The big first request dies with a transient 504; the
            # smaller halves succeed.
            if len(calls) == 1:
                raise core.TransientServerError(
                    core.msg("gemini_server_busy"), code=504)
            return json.dumps({"body_text": "ترجمهٔ بخش"},
                              ensure_ascii=False)

    para = ("This is a long sentence about history and science. " * 40)
    source = para + "\n\n" + para + "\n\n" + para
    assert len(source) > 4000
    out, _tail, _src = core.translate_page(
        Engine(), _page(source), {"quality_mode": "fast",
                                  "chunk_max_chars": 6000}, "en2fa")
    assert out.count("ترجمهٔ بخش") >= 2
    assert len(calls) >= 3  # 1 failed big + smaller halves


def test_small_chunk_retries_then_succeeds(monkeypatch):
    monkeypatch.setattr(core, "extract_page_structured", lambda page_obj, source_path=None: {
        "text": page_obj._text, "health": "good", "has_image": False,
        "source": "pdf-text"})
    monkeypatch.setattr(core, "page_route", lambda *a, **k: "text")
    sleeps = []
    clock = {"t": 0.0}
    def fake_sleep(s):
        sleeps.append(s)
        clock["t"] += s
    monkeypatch.setattr(core.time, "sleep", fake_sleep)
    monkeypatch.setattr(core.time, "monotonic", lambda: clock["t"])

    calls = []

    class Engine:
        last_run_stats = None

        def generate(self, prompt, system=None, image_png=None,
                     json_mode=True, on_delta=None):
            calls.append(1)
            if len(calls) < 3:
                raise core.TransientServerError(
                    core.msg("gemini_server_busy"), code=504)
            return json.dumps({"body_text": "ترجمه شد"},
                              ensure_ascii=False)

    out, _tail, _src = core.translate_page(
        Engine(), _page("A short paragraph to translate."),
        {"quality_mode": "fast"}, "en2fa")
    assert "ترجمه شد" in out
    # 3.5.20: retry waits are cancellable slices, same total
    assert abs(sum(sleeps) - 20) < 0.2
    assert all(step <= 0.1 + 1e-9 for step in sleeps)


def test_final_message_is_simple_persian():
    core.set_language("fa")
    message = core.msg("model_busy")
    assert "504" not in message
    assert "DEADLINE" not in message
    assert message == "مدل شلوغ است؛ کمی بعد دوباره امتحان کنید."
