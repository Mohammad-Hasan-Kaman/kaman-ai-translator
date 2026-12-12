#!/usr/bin/env python3
"""3.4.19 Task 1 unit tests: streaming, stall detection, no timeout-retry,
bounded tunnel lock. Run: python -m pytest tests/test_streaming_3419.py
or plain: python tests/test_streaming_3419.py"""
import io
import json
import os
import sys
import threading
import time
import urllib.error

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

import kaman_core as core
import tunnel as tunnel_mod


class FakeResp:
    def __init__(self, lines=(), body=b"", ctype="text/event-stream",
                 block_after=None):
        self._lines = list(lines)
        self._body = body
        self.headers = {"Content-Type": ctype}
        self._block_after = block_after
        self._served = 0
        self.closed = False

    def readline(self):
        if self._block_after is not None and self._served >= self._block_after:
            time.sleep(30)  # black hole: never answers in test time
            return b""
        if self._lines:
            self._served += 1
            return self._lines.pop(0)
        return b""

    def read(self):
        return self._body

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class FakeOpener:
    """Each open() pops the next scripted outcome: FakeResp or Exception."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def open(self, req, timeout=None):
        self.calls.append(req)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def sse(*contents, finish="stop"):
    lines = []
    for text in contents:
        chunk = {"choices": [{"delta": {"content": text},
                              "finish_reason": None}]}
        lines.append(("data: " + json.dumps(chunk) + "\n").encode())
    chunk = {"choices": [{"delta": {}, "finish_reason": finish}]}
    lines.append(("data: " + json.dumps(chunk) + "\n").encode())
    lines.append(b"data: [DONE]\n")
    return lines


def make_engine(outcomes):
    eng = core.OpenAICompatEngine("http://localhost:9/v1", "k", "m")
    eng._opener = FakeOpener(outcomes)
    return eng


def http_error(code, body):
    return urllib.error.HTTPError(
        "http://localhost:9/v1/chat/completions", code, "err", {},
        io.BytesIO(body.encode()))


def test_streaming_assembly_and_delta():
    eng = make_engine([FakeResp(sse('{"body_text": "سلام ', 'دنیا"}'))])
    deltas = []
    out = eng.generate("p", on_delta=deltas.append)
    assert out == '{"body_text": "سلام دنیا"}', out
    assert deltas and deltas[-1].startswith('{"body_text"')
    payload = json.loads(eng._opener.calls[0].data)
    assert payload["stream"] is True
    assert payload["response_format"] == {"type": "json_object"}


def test_stall_fails_fast_no_retry():
    eng = make_engine([FakeResp(sse('{"body_text": "x'), block_after=1)])
    eng.STREAM_STALL_SEC = 0.6
    eng.STREAM_FIRST_CONTENT_SEC = 0.6
    started = time.time()
    try:
        eng.generate("p")
        raise AssertionError("expected stall error")
    except core.TranslationError as exc:
        assert "0.6" in str(exc) or "داده" in str(exc) or "data" in str(exc), exc
    elapsed = time.time() - started
    assert elapsed < 5, elapsed
    assert len(eng._opener.calls) == 1, "stall must not retry"


def test_first_content_budget_then_stall():
    # headers arrive, no content at all: first-content budget applies
    eng = make_engine([FakeResp([], block_after=0)])
    eng.STREAM_STALL_SEC = 0.3
    eng.STREAM_FIRST_CONTENT_SEC = 1.2
    started = time.time()
    try:
        eng.generate("p")
        raise AssertionError("expected stall error")
    except core.TranslationError:
        pass
    elapsed = time.time() - started
    assert 1.0 <= elapsed < 5, elapsed
    assert len(eng._opener.calls) == 1


def test_stream_rejected_falls_back_to_plain_post():
    plain = json.dumps({"choices": [{"message": {"content": "ok"},
                                     "finish_reason": "stop"}]}).encode()
    eng = make_engine([
        http_error(400, "stream is not supported"),
        http_error(400, "stream is not supported"),
        FakeResp(body=plain, ctype="application/json"),
    ])
    out = eng.generate("p")
    assert out == "ok"
    assert len(eng._opener.calls) == 3
    last_payload = json.loads(eng._opener.calls[-1].data)
    assert "stream" not in last_payload


def test_response_format_rejected_stream_continues_without_it():
    eng = make_engine([
        http_error(400, "response_format not supported"),
        FakeResp(sse("hello")),
    ])
    out = eng.generate("p")
    assert out == "hello"
    second = json.loads(eng._opener.calls[1].data)
    assert second["stream"] is True and "response_format" not in second


def test_non_sse_json_answer_to_stream_request():
    plain = json.dumps({"choices": [{"message": {"content": "plain-ok"},
                                     "finish_reason": "stop"}]}).encode()
    eng = make_engine([FakeResp(body=plain, ctype="application/json")])
    assert eng.generate("p") == "plain-ok"


def test_post_timeout_no_retry():
    eng = make_engine([TimeoutError("read timed out")])
    try:
        eng._post({"model": "m", "messages": []})
        raise AssertionError("expected timeout error")
    except core.TranslationError:
        pass
    assert len(eng._opener.calls) == 1, "timeout must not retry"


def test_connect_error_still_retries():
    eng = make_engine([
        urllib.error.URLError("refused"),
        FakeResp(sse("back")),
    ])
    assert eng.generate("p") == "back"
    assert len(eng._opener.calls) == 2


def test_partial_body_text():
    raw = '{"title_or_headings": "x", "body_text": "سلام دنیا\\nخط دوم'
    assert core._partial_body_text(raw) == "سلام دنیا\nخط دوم"
    assert core._partial_body_text('{"title": "x"') == ""
    assert core._partial_body_text("") == ""
    closed = '{"body_text": "تمام"}'
    assert core._partial_body_text(closed) == "تمام"


def test_translate_page_streams_suffixes():
    class FakeEngine:
        provider = "openai"

        def generate(self, prompt, system=None, image_png=None,
                     json_mode=True, on_delta=None):
            full = json.dumps({"body_text": "این یک متن آزمایشی طولانی است"},
                              ensure_ascii=False)
            if on_delta:
                for i in range(10, len(full), 10):
                    on_delta(full[:i])
                    time.sleep(0.01)
                on_delta(full)
            return full

    class FakePage:
        number = 0

        def get_text(self, kind="text", flags=0):
            return "This is a long test text for translation."

        def get_images(self, full=False):
            return []

    partials = []
    cfg = dict(core.CONFIG_DEFAULTS)
    text, _tail, _src = core.translate_page(
        FakeEngine(), FakePage(), cfg, "en2fa", on_partial=partials.append)
    joined = "".join(partials)
    assert "این یک متن آزمایشی" in joined, joined
    # final assembled output must not be re-sent as a partial (no duplication)
    assert all("عنوان" not in p for p in partials), partials
    assert "این یک متن آزمایشی طولانی است" in text


def _hold_lock(mgr):
    held = threading.Event()
    release = threading.Event()

    def _hold():
        mgr._lock.acquire()
        held.set()
        release.wait(30)
        mgr._lock.release()

    threading.Thread(target=_hold, daemon=True).start()
    assert held.wait(5)
    return release


def test_note_direct_bounded_when_lock_held():
    mgr = tunnel_mod.TunnelManager()
    release = _hold_lock(mgr)
    try:
        started = time.time()
        result = mgr.note_direct("openai", "http://localhost:20128/v1", "auto")
        elapsed = time.time() - started
    finally:
        release.set()
    assert 2.5 <= elapsed < 6, elapsed
    assert result["state"] == "direct"


def test_resolve_proxy_direct_bounded_when_lock_held():
    # حالت مستقیم نباید پشت نردبان تونل بایستد (صف batch در test_v3
    # با موتور stub دقایق بی‌صدا ماند چون ensure قفل را می‌خواست).
    mgr = tunnel_mod.TunnelManager()
    release = _hold_lock(mgr)
    try:
        started = time.time()
        proxy, route = tunnel_mod.resolve_proxy(
            {"provider": "gemini",
             "tunnel": {"mode": "direct", "psiphon": False,
                        "region": "", "local_tunnel": False}},
            manager=mgr)
        elapsed = time.time() - started
    finally:
        release.set()
    assert proxy == "" and route["via"] == "direct", route
    assert elapsed < 6, elapsed


def test_refresh_detects_ip_outside_lock():
    mgr = tunnel_mod.TunnelManager()
    calls = []
    mgr.detect_ip = lambda: calls.append(1) or {"ip": "1.2.3.4", "country": "IR"}
    release = _hold_lock(mgr)
    try:
        result = mgr.refresh()
    finally:
        release.set()
    assert calls, "detect_ip must run even while the lock is held"
    assert result is None  # tick skipped, lock busy


def test_sse_upstream_error_retries():
    err_line = b'data: {"error": {"message": "upstream connection lost"}}\n'
    eng = make_engine([
        FakeResp([err_line]),
        FakeResp(sse("recovered")),
    ])
    assert eng.generate("p") == "recovered"
    assert len(eng._opener.calls) == 2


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
