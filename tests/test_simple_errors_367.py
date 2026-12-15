"""3.6.7: raw engine errors never reach the UI; Gemini 503 tries the
fallback model immediately in test and translation (report 2026-12-15:
connection test printed the full English UNAVAILABLE 503 payload, and
the enabled fallback option was ignored in test mode)."""
import io
import os
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="kaman-367-")  # forced: setdefault is a no-op on Windows (APPDATA always set) and let a test overwrite the real config (3.6.17)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import kaman_core as core

RAW = "UNAVAILABLE high demand raw-secret-detail"


def gemini_engine(allow_fallback=True, test_mode=False):
    eng = core.GeminiEngine(
        "test-key", "gemini-4-hydrogen", allow_fallback=allow_fallback)
    eng.test_mode = test_mode
    return eng


def api_error(code):
    from google.genai.errors import APIError
    return APIError(code, {"message": RAW, "status": "UNAVAILABLE"})


class SimpleErrors367(unittest.TestCase):
    def setUp(self):
        core.set_language("fa")

    def tearDown(self):
        core.set_language("fa")

    def assert_no_raw(self, text):
        self.assertNotIn("UNAVAILABLE", text)
        self.assertNotIn("high demand", text)
        self.assertNotIn("raw-secret-detail", text)

    def test_test_mode_503_tries_fallback_immediately(self):
        eng = gemini_engine(allow_fallback=True, test_mode=True)
        expected = object()
        eng.client.models.generate_content = mock.Mock(
            side_effect=[api_error(503), expected])
        with mock.patch("kaman_core.time.sleep") as sleep:
            response = eng._call("prompt", None, False)
        self.assertIs(response, expected)
        called = [c.kwargs["model"] for c in
                  eng.client.models.generate_content.call_args_list]
        self.assertEqual(called, ["gemini-4-hydrogen", "gemini-3.8-flash"])
        sleep.assert_not_called()
        self.assertIn("gemini-3.8-flash", eng.fallback_notice)

    def test_translation_503_tries_fallback_immediately(self):
        eng = gemini_engine(allow_fallback=True, test_mode=False)
        expected = object()
        eng.client.models.generate_content = mock.Mock(
            side_effect=[api_error(503), expected])
        with mock.patch("kaman_core.time.sleep") as sleep:
            response = eng._call("prompt", None, False)
        self.assertIs(response, expected)
        self.assertEqual(
            eng.client.models.generate_content.call_count, 2)
        sleep.assert_not_called()

    def test_test_mode_503_fallback_also_busy_simple_message(self):
        eng = gemini_engine(allow_fallback=True, test_mode=True)
        eng.client.models.generate_content = mock.Mock(
            side_effect=[api_error(503), api_error(503), api_error(503)])
        with mock.patch("kaman_core.time.sleep") as sleep:
            with self.assertRaises(core.TransientServerError) as ctx:
                eng._call("prompt", None, False)
        self.assertEqual(str(ctx.exception), core.msg("model_busy"))
        self.assert_no_raw(str(ctx.exception))
        self.assertNotIn("503", str(ctx.exception))
        self.assertEqual(
            eng.client.models.generate_content.call_count, 3)
        sleep.assert_not_called()

    def test_test_mode_503_no_fallback_simple_message_fast(self):
        eng = gemini_engine(allow_fallback=False, test_mode=True)
        eng.client.models.generate_content = mock.Mock(
            side_effect=[api_error(503)])
        with mock.patch("kaman_core.time.sleep") as sleep:
            with self.assertRaises(core.TransientServerError) as ctx:
                eng._call("prompt", None, False)
        self.assertEqual(str(ctx.exception), core.msg("model_busy"))
        self.assert_no_raw(str(ctx.exception))
        self.assertEqual(
            eng.client.models.generate_content.call_count, 1)
        sleep.assert_not_called()

    def test_busy_and_engine_messages_all_languages_no_detail(self):
        keys = (
            "model_busy", "engine_error", "server_error",
            "gemini_http_error", "gemini_network_error",
            "gemini_api_error", "gemini_error", "gemini_blocked",
            "anthropic_http_error", "anthropic_api_error",
            "anthropic_network_error", "server_quota",
            "server_http_error", "server_connect_failed",
            "model_list_failed", "key_decrypt_failed",
        )
        for lang in ("fa", "en", "ar"):
            core.set_language(lang)
            for key in keys:
                template = core._MSGS[lang][key]
                self.assertNotIn("{detail}", template, (lang, key))
                self.assertNotIn("{url}", template, (lang, key))
                self.assertNotIn("{reason}", template, (lang, key))
                text = core.msg(
                    key, code=503, detail=RAW, url=RAW, reason=RAW)
                self.assert_no_raw(text)

    def test_openai_503_simple_busy_no_raw_body(self):
        eng = core.OpenAICompatEngine(
            "http://example.invalid", "x", "m")
        eng.test_mode = True

        def fake_stream(payload, on_delta=None):
            raise core._HTTPStatusError(503, RAW)

        eng._post_stream = fake_stream
        with self.assertRaises(core.TranslationError) as ctx:
            eng.generate("hi", json_mode=True)
        self.assertEqual(str(ctx.exception), core.msg("model_busy"))
        self.assert_no_raw(str(ctx.exception))

    def test_openai_other_http_error_simple_no_raw_body(self):
        eng = core.OpenAICompatEngine(
            "http://example.invalid", "x", "m")
        eng.test_mode = True

        def fake_open(req, timeout):
            raise urllib.error.HTTPError(
                req.full_url, 400, RAW, hdrs=None,
                fp=io.BytesIO(RAW.encode()))

        eng._open_read_cancellable = fake_open
        with self.assertRaises(core.TranslationError) as ctx:
            eng._post({"model": "m", "messages": []})
        self.assertIn("HTTP 400", str(ctx.exception))
        self.assert_no_raw(str(ctx.exception))

    def test_anthropic_503_simple_busy_no_raw_body(self):
        eng = core.AnthropicEngine("x", "claude-test")
        eng.test_mode = True

        def fake_open(req, timeout):
            raise urllib.error.HTTPError(
                req.full_url, 503, RAW, hdrs=None,
                fp=io.BytesIO(RAW.encode()))

        eng._open_read_cancellable = fake_open
        with self.assertRaises(core.TranslationError) as ctx:
            eng._post({"model": "claude-test", "messages": []})
        self.assertEqual(str(ctx.exception), core.msg("model_busy"))
        self.assert_no_raw(str(ctx.exception))

    def test_generic_engine_test_error_never_raw(self):
        class BoomEngine(core.BaseEngine):
            def generate(self, prompt, system=None, image_png=None,
                         json_mode=True, on_delta=None):
                raise RuntimeError(RAW)

        ok, message = BoomEngine().test()
        self.assertFalse(ok)
        self.assert_no_raw(message)
        self.assertIn(core.msg("engine_error"), message)


if __name__ == "__main__":
    unittest.main()
