"""3.5.18: retry/split cascade for one chunk has a hard deadline."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import kaman_core as core


class FakePage:
    def __init__(self, text):
        self._text = text


def test_chunk_deadline_stops_retry_cascade(monkeypatch):
    monkeypatch.setattr(core, "extract_page_structured",
                        lambda page_obj, source_path=None: {
                            "text": page_obj._text, "health": "good",
                            "has_image": False, "source": "pdf-text"})
    monkeypatch.setattr(core, "page_route", lambda *a, **k: "text")
    clock = [0.0]
    monkeypatch.setattr(core.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(core.time, "sleep",
                        lambda s: clock.__setitem__(0, clock[0] + s))
    calls = []

    class Engine:
        last_run_stats = None

        def generate(self, prompt, system=None, image_png=None,
                     json_mode=True, on_delta=None):
            calls.append(1)
            clock[0] += 200  # each model call burns 200s then 504s
            raise core.TransientServerError(
                core.msg("gemini_server_busy"), code=504)

    try:
        core.translate_page(Engine(), _page(), {"quality_mode": "fast"},
                            "en2fa")
        raise AssertionError("expected TransientServerError")
    except core.TransientServerError:
        pass
    assert len(calls) == 3  # deadline stops the 4th retry


def _page():
    return FakePage("A short paragraph to translate.")
