"""3.6.9: fallback chain only when the user option is ON.

Live cause (2026-12-15 12:06): option ON, gemini-4-hydrogen 503,
the single fallback gemini-3.8-flash also busy (504 after 89s),
gemini-3.6-flash answered in 17.5s. ON = chain tried on busy;
OFF = primary only, never a fallback attempt.
"""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="kaman-369-")  # forced: setdefault is a no-op on Windows (APPDATA always set) and let a test overwrite the real config (3.6.17)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import kaman_core as core


def engine(allow_fallback=True, test_mode=True, model="gemini-4-hydrogen"):
    eng = core.GeminiEngine("test-key", model,
                            allow_fallback=allow_fallback)
    eng.test_mode = test_mode
    return eng


def api_error(code):
    from google.genai.errors import APIError
    return APIError(code, {"message": "busy", "status": "UNAVAILABLE"})


def called_models(eng):
    return [c.kwargs["model"] for c in
            eng.client.models.generate_content.call_args_list]


class FallbackChain369(unittest.TestCase):
    def setUp(self):
        core.set_language("fa")

    def test_on_chain_reaches_third_model(self):
        eng = engine(allow_fallback=True, test_mode=True)
        expected = object()
        eng.client.models.generate_content = mock.Mock(
            side_effect=[api_error(503), api_error(504), expected])
        with mock.patch("kaman_core.time.sleep") as sleep:
            response = eng._call("prompt", None, False)
        self.assertIs(response, expected)
        self.assertEqual(called_models(eng), [
            "gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash"])
        self.assertIn("gemini-3.6-flash", eng.fallback_notice)
        sleep.assert_not_called()

    def test_on_translation_chain_reaches_third_model(self):
        eng = engine(allow_fallback=True, test_mode=False)
        expected = object()
        eng.client.models.generate_content = mock.Mock(
            side_effect=[api_error(503), api_error(503), expected])
        response = eng._call("prompt", None, False)
        self.assertIs(response, expected)
        self.assertEqual(len(called_models(eng)), 3)

    def test_off_never_tries_fallback_test_mode(self):
        eng = engine(allow_fallback=False, test_mode=True)
        eng.client.models.generate_content = mock.Mock(
            side_effect=[api_error(503)])
        with self.assertRaises(core.TransientServerError):
            eng._call("prompt", None, False)
        self.assertEqual(called_models(eng), ["gemini-4-hydrogen"])
        self.assertEqual(eng.fallback_notice, "")

    def test_off_never_tries_fallback_translation(self):
        eng = engine(allow_fallback=False, test_mode=False)
        eng.client.models.generate_content = mock.Mock(
            side_effect=[api_error(503)] * 4)
        with mock.patch.object(eng, "_sleep_cancellable"):
            with self.assertRaises(core.TransientServerError):
                eng._call("prompt", None, False)
        self.assertEqual(set(called_models(eng)), {"gemini-4-hydrogen"})

    def test_on_custom_primary_still_gets_chain(self):
        eng = engine(allow_fallback=True, test_mode=True,
                     model="gemini-3.6-flash")
        expected = object()
        eng.client.models.generate_content = mock.Mock(
            side_effect=[api_error(503), expected])
        response = eng._call("prompt", None, False)
        self.assertIs(response, expected)
        self.assertEqual(called_models(eng),
                         ["gemini-3.6-flash", "gemini-3.8-flash"])

    def test_on_all_busy_message_only_at_end(self):
        eng = engine(allow_fallback=True, test_mode=True)
        eng.client.models.generate_content = mock.Mock(
            side_effect=[api_error(503), api_error(504), api_error(503)])
        with self.assertRaises(core.TransientServerError) as ctx:
            eng._call("prompt", None, False)
        self.assertEqual(str(ctx.exception), core.msg("model_busy"))
        self.assertEqual(len(called_models(eng)), 3)

    def test_test_mode_soft_deadline_moves_to_next_model(self):
        eng = engine(allow_fallback=True, test_mode=True)
        expected = object()

        def slow_then_ok(model, contents, config):
            if model == "gemini-4-hydrogen":
                time.sleep(2)
                raise api_error(503)
            return expected

        eng.client.models.generate_content = mock.Mock(
            side_effect=slow_then_ok)
        real = eng._run_cancellable
        eng._run_cancellable = lambda fn, deadline_s=None: real(
            fn, deadline_s=0.3 if deadline_s else None)
        started = time.monotonic()
        response = eng._call("prompt", None, False)
        self.assertIs(response, expected)
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual(called_models(eng),
                         ["gemini-4-hydrogen", "gemini-3.8-flash"])

    def test_make_engine_wires_option(self):
        base = {"provider": "gemini", "api_key": "k",
                "model": "gemini-4-hydrogen"}
        on = core.make_engine(dict(base, gemini_fallback=True))
        off = core.make_engine(dict(base, gemini_fallback=False))
        self.assertTrue(on.allow_fallback)
        self.assertFalse(off.allow_fallback)


if __name__ == "__main__":
    unittest.main()
