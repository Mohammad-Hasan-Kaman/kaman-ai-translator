"""3.5.18: quota guard — 429 stops at once, requests are counted."""
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import kaman_core as core


def test_gemini_429_stops_without_retry_or_fallback():
    from google.genai.errors import APIError

    engine = core.GeminiEngine("test-key", "gemini-4-hydrogen")
    failure = APIError(429, {"message": "RESOURCE_EXHAUSTED"})
    engine.client.models.generate_content = mock.Mock(side_effect=failure)
    with mock.patch("kaman_core.time.sleep") as sleep:
        try:
            engine._call("prompt", None, False)
            raise AssertionError("expected QuotaExhaustedError")
        except core.QuotaExhaustedError:
            pass
    # Exactly one real request: no retry, no fallback model burn.
    assert engine.client.models.generate_content.call_count == 1
    assert engine.request_count == 1
    sleep.assert_not_called()


def test_anthropic_429_stops_without_retry():
    import urllib.error

    engine = core.AnthropicEngine("test-key", "claude-test")
    calls = []

    def fail(req, timeout=None):
        calls.append(1)
        raise urllib.error.HTTPError(
            req.full_url, 429, "Too Many Requests", None, None)

    engine._opener = mock.Mock()
    engine._opener.open = fail
    with mock.patch("kaman_core.time.sleep") as sleep:
        try:
            engine._post({"model": "x", "messages": []})
            raise AssertionError("expected QuotaExhaustedError")
        except core.QuotaExhaustedError:
            pass
    assert len(calls) == 1
    assert engine.request_count == 1
    sleep.assert_not_called()


class FakePage:
    def __init__(self, text):
        self._text = text


def test_per_page_request_count_is_reported(monkeypatch):
    monkeypatch.setattr(core, "extract_page_structured",
                        lambda page_obj, source_path=None: {
                            "text": page_obj._text, "health": "good",
                            "has_image": False, "source": "pdf-text"})
    monkeypatch.setattr(core, "page_route", lambda *a, **k: "text")
    seen = []

    class Engine(core.BaseEngine):
        last_run_stats = None

        def generate(self, prompt, system=None, image_png=None,
                     json_mode=True, on_delta=None):
            self._note_request()  # one real HTTP attempt
            self._note_request()  # plus one retry inside the engine
            return '{"body_text": "ترجمه"}'

    engine = Engine()
    out, _tail, _src = core.translate_page(
        engine, FakePage("A short paragraph."),
        {"quality_mode": "fast"}, "en2fa", on_requests=seen.append)
    assert "ترجمه" in out
    assert seen == [1, 2]
    assert engine.last_run_stats["requests"] == 2
