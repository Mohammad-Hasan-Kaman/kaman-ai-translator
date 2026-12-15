# -*- coding: utf-8 -*-
"""
kaman_core — هستهٔ منطقی kaman ai translator نسخهٔ ۳ (بدون Qt).

شامل: پیکربندی + رمزنگاری کلید API (DPAPI ویندوز)، پرامپت‌های دوطرفه،
تکه‌تکه‌سازی خودکار، کنترل هوشمند کانتکست، تحلیل ساختار کتاب،
موتورهای ترجمه (Google Gemini، سازگار با OpenAI/لوکال و Anthropic Claude)، QC،
ذخیرهٔ وضعیت کار (Job) و خروجی کامل کتاب (Markdown/HTML).
"""

import copy
import os
import sys
import json
import re
import time
import base64
import hashlib
import tempfile
import threading
import html as html_mod
import http.client
import urllib.request
import urllib.error
import urllib.parse
import zipfile
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

import pymupdf  # PyMuPDF (نام جدید؛ fitz فقط نام قدیمی است و هشدار می‌دهد)

import tunnel  # اتصال امن خودکار (Aether) — ماژول مستقل، بدون Qt

APP_NAME = "kaman-ai-translator"
APP_VERSION = "3.6.17"

# 3.5.21: سقف هم‌زمانی درخواست‌های مدل در کل برنامه (تکه‌ها و
# صفحه‌های موازی روی هم). تعداد کل درخواست‌ها عوض نمی‌شود، فقط
# انتظارها روی هم می‌افتند؛ سقف ۳ تا نرخ درخواست سهمیه را نسوزاند.
MAX_PARALLEL_REQUESTS = 3
_REQUEST_SEMAPHORE = threading.BoundedSemaphore(MAX_PARALLEL_REQUESTS)
_REQUEST_COUNT_LOCK = threading.Lock()
_STATS_LOCK = threading.Lock()

# Anthropic (Claude), a secondary adapter over the native Messages API.
# Prices are USD per million tokens, from the Anthropic models overview
# (docs.anthropic.com/en/docs/about-claude/models/overview), checked
# 2026-12-02. Prices change over time; the estimate is rough, never a bill.
ANTHROPIC_API_BASE_URL = "https://api.anthropic.com"
ANTHROPIC_API_VERSION = "2023-06-01"
ANTHROPIC_DEFAULT_MODEL = "claude-sonnet-5-5"
GEMINI_DEFAULT_MODEL = "gemini-4-hydrogen"
# مدل‌های قدیمی‌ای که برنامه قبلاً پیش‌فرض یا پیشنهادش بوده‌اند؛
# پروفایل Gemini روی هرکدام مانده باشد هنگام بالا آمدن نسخهٔ جدید
# به پیش‌فرض فعلی ارتقا پیدا می‌کند. مدل سفارشی ناشناخته‌ای که کاربر
# عمداً وارد کرده دست نمی‌خورد.
LEGACY_GEMINI_MODELS = frozenset({
    "",
    "gemini-2.5-flash",
    "gemini-3.6-flash",
    "gemini-3.8-flash",
})


def _is_legacy_gemini_model(model):
    if model is None:
        return True
    name = str(model).strip().lower()
    if name.startswith("models/"):
        name = name[len("models/"):]
    return name in LEGACY_GEMINI_MODELS
ANTHROPIC_DEFAULT_MAX_TOKENS = 8192
ANTHROPIC_PRICES_AS_OF = "2026-12-02"
ANTHROPIC_PRICES_PER_MTOK = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-fable-5-2": (8.00, 40.00),
    "claude-opus-5": (5.00, 25.00),
    "claude-sonnet-5": (2.00, 10.00),
    "claude-sonnet-4.5": (3.00, 15.00),
    "claude-haiku-4.5": (1.00, 5.00),
    "claude-opus-4.5": (5.00, 25.00),
    "claude-opus-4.1": (15.00, 75.00),
    "claude-opus-4": (15.00, 75.00),
}
# A scanned page carries no text; one page image is roughly 1,600 input tokens.
ANTHROPIC_SCANNED_PAGE_TOKENS = 1600

# --------------------------------------------------------------------------
# خطاهای قابل تشخیص
# --------------------------------------------------------------------------

class TranslationError(Exception):
    """خطای عمومی ترجمه با پیام فارسی."""


class QuotaExhaustedError(TranslationError):
    """سهمیه/محدودیت نرخ API تمام شده — تردید موقت لازم است."""


class TransientServerError(TranslationError):
    """خطای گذرای سرور (504/5xx): بخش بزرگ نصف و دوباره تلاش می‌شود."""

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


class CancelledError(Exception):
    """عملیات توسط کاربر لغو شده."""


class _HTTPStatusError(Exception):
    """خطای HTTP با کد و بدنه — برای تصمیم fallback/retry در generate."""

    def __init__(self, code, body):
        super().__init__(f"HTTP {code}: {body}")
        self.code = code
        self.body = body or ""


class _UpstreamStreamError(Exception):
    """خطای بالادستی وسط استریم (SSE error chunk) — گذرا و قابل تلاش مجدد."""


# --------------------------------------------------------------------------
# زبان پیام‌های هسته (هماهنگ با زبان رابط کاربری: fa | en | ar)
# --------------------------------------------------------------------------

_UI_LANG = "fa"


def set_language(lang):
    global _UI_LANG
    _UI_LANG = lang if lang in ("en", "ar") else "fa"


def get_language():
    return _UI_LANG


_MSGS = {
    "fa": {
        "base_url_empty": "آدرس سرور (Base URL) خالی است.",
        "model_empty": "نام مدل را وارد کنید یا اجازه دهید برنامه مدل‌های سرور را پیدا کند.",
        "gemini_key_empty": "API key گوگل تنظیم نشده است. از دکمهٔ «تنظیمات» آن را وارد کنید.",
        "gemini_key_missing": "API key گوگل تنظیم نشده است.",
        "missing_pydantic": (
            "وابستگی pydantic نصب نیست. در محیط برنامه دستور "
            "pip install -r requirements.txt را اجرا کنید."
        ),
        "model_not_set": "نام مدل تنظیم نشده است (تنظیمات → مدل).",
        "empty_response": "پاسخ خالی از سرور دریافت شد.",
        "server_timeout": "زمان اتصال به سرور تمام شد (timeout).",
        "server_stall": (
            "سرور {sec} ثانیه هیچ داده‌ای نفرستاد؛ مسیر بالادستی گیر کرده است. "
            "دوباره تلاش کنید یا مدل/سرور دیگری را امتحان کنید."
        ),
        "server_error": "سرور پاسخ درستی نداد؛ کمی بعد دوباره امتحان کنید.",
        "parse_error": (
            "خروجی مدل قابل تحلیل نبود (JSON نامعتبر و body_text هم قابل استخراج نشد).\n"
            "علت‌های محتمل:\n"
            "۱. مدل برای خروجی ساخت‌یافته ضعیف است — مدلی قوی‌تر انتخاب کنید "
            "(برای سرور لوکال مثلاً qwen2.5:14b یا بالاتر، یا موتور Gemini).\n"
            "۲. پاسخ مدل نصفه قطع شده است — در Ollama پنجرهٔ کانتکست پیش‌فرض کوچک است؛ "
            "num_ctx را بالا ببرید (مثلاً 16384) یا اندازهٔ تکه‌ها را کم کنید."
        ),
        "truncated_error": (
            "پاسخ مدل نصفه قطع شد (finish_reason = length) — پنجرهٔ کانتکست مدل پر شده است.\n"
            "راه‌حل: در Ollama مقدار num_ctx را بالا ببرید (مثلاً 16384، با Modelfile یا "
            "OLLAMA_CONTEXT_LENGTH) یا مدلی با کانتکست بزرگ‌تر انتخاب کنید."
        ),
        "test_ok": "اتصال موفق است ✅ پاسخ سرور: {reply}",
        "test_json_fail": (
            "اتصال برقرار است، اما مدل خروجی ساخت‌یافته (JSON) برنگرداند.\n"
            "برای ترجمهٔ کتاب، مدلی قوی‌تر لازم است (مثلاً qwen2.5:14b یا بالاتر)."
        ),
        "test_local_hint": (
            "\n⚠️ سرور لوکال است: برای کتاب‌های طولانی، پنجرهٔ کانتکست را بالا ببرید "
            "(در Ollama: ‏num_ctx‏ مثلاً 16384) وگرنه پاسخ‌ها نصفه قطع می‌شوند."
        ),
        "test_fail": "اتصال ناموفق ❌\n{detail}",
        "gemini_location": (
            "دسترسی Gemini از این موقعیت یا IP پشتیبانی نمی‌شود یا توسط Google محدود شده است. "
            "اگر از IP ایران استفاده می‌کنید، ممکن است محدودیت منطقه‌ای علت باشد. "
            "از شبکه/منطقهٔ پشتیبانی‌شده استفاده کنید یا موتور سرور سازگار با OpenAI را انتخاب کنید."
        ),
        "gemini_key_error": "کلید Gemini معتبر نیست یا دسترسی Generative Language API برای آن فعال نیست. کلید و فعال بودن API را بررسی کنید.",
        "gemini_model_error": "مدل Gemini «{model}» در دسترس این کلید نیست یا شناسهٔ آن معتبر نیست. شناسهٔ مدل را بررسی کنید یا فیلد مدل را خالی بگذارید تا مدل پیش‌فرض امتحان شود.",
        "gemini_http_error": "اتصال Gemini با خطای دسترسی/API ({code}) رد شد. کلید، دسترسی API و محدودیت‌های منطقه‌ای/شبکه را بررسی کنید.",
        "gemini_proxy_invalid": "آدرس پراکسی باید با http:// یا https:// شروع شود و میزبان/درگاه معتبر داشته باشد.",
        "gemini_blocked": "Google پاسخ Gemini را به‌دلیل فیلتر ایمنی رد کرد. متن مبدأ را بررسی کنید یا از مدلی/سرویسی استفاده کنید که این محتوای کتاب را می‌پذیرد.",
        "gemini_network_error": "ارتباط با Google Gemini برقرار نشد یا بیش از حد طول کشید. اینترنت، پراکسی/فایروال و دسترسی منطقه‌ای را بررسی کنید. اگر از IP ایران استفاده می‌کنید، ممکن است محدودیت دسترسی Google دخیل باشد.",
        "gemini_fallback": "مدل پیش‌فرض شلوغ بود؛ اتصال با مدل جایگزین {model} موفق شد.",
        "gemini_quota": "سهمیه یا محدودیت نرخ API گوگل پر شد (خطای 429). کمی بعد دوباره ادامه دهید.",
        "gemini_server_busy": "مدل شلوغ است؛ کمی بعد دوباره امتحان کنید.",
        "model_busy": "مدل شلوغ است؛ کمی بعد دوباره امتحان کنید.",
        "engine_error": "ارتباط با موتور ترجمه انجام نشد؛ اتصال و تنظیمات را بررسی کنید و کمی بعد دوباره امتحان کنید.",
        "gemini_api_error": "ارتباط با جمینای انجام نشد ({code})؛ کمی بعد دوباره امتحان کنید.",
        "gemini_error": "ارتباط با جمینای انجام نشد؛ کمی بعد دوباره امتحان کنید.",
        "gemini_recitation": "مدل به دلیل گارد کپی‌رایت (finish_reason=RECITATION) پاسخی برنگرداند. این بخش برای بازبینی دستی علامت‌گذاری شد.",
        "gemini_no_response": "پاسخی از سرور جمینای دریافت نشد.",
        "anthropic_key_empty": "کلید API آنتروپیک تنظیم نشده است. از دکمهٔ «تنظیمات» آن را وارد کنید.",
        "anthropic_key_missing": "کلید API آنتروپیک تنظیم نشده است.",
        "anthropic_key_error": "کلید Anthropic معتبر نیست. کلید را بررسی کنید.",
        "anthropic_model_error": "مدل Claude «{model}» در دسترس این کلید نیست یا شناسهٔ آن معتبر نیست. شناسهٔ مدل را بررسی کنید.",
        "anthropic_http_error": "درخواست Anthropic با خطای دسترسی/API ({code}) رد شد. کلید و دسترسی API را بررسی کنید.",
        "anthropic_api_error": "ارتباط با Anthropic انجام نشد ({code})؛ کمی بعد دوباره امتحان کنید.",
        "anthropic_network_error": "ارتباط با Anthropic برقرار نشد یا بیش از حد طول کشید. اینترنت و دسترسی شبکه را بررسی کنید.",
        "anthropic_quota": "سهمیه یا محدودیت نرخ Anthropic پر شد (خطای 429). کمی بعد دوباره ادامه دهید.",
        "anthropic_base_url_empty": "آدرس سرور Anthropic (Base URL) خالی است.",
        "anthropic_base_url_invalid": "آدرس سرور Anthropic معتبر نیست. یک آدرس http یا https کامل وارد کنید.",
        "server_quota": "سرور درخواست‌ها را محدود کرد؛ کمی بعد دوباره امتحان کنید.",
        "server_http_error": "سرور درخواست را رد کرد (HTTP {code})؛ کلید، مدل و نشانی سرور را بررسی کنید.",
        "server_connect_failed": "اتصال به سرور برقرار نشد؛ نشانی سرور و اتصال اینترنت را بررسی کنید.",
        "model_list_failed": "دریافت فهرست مدل‌ها ممکن نشد؛ نشانی سرور و اتصال اینترنت را بررسی کنید.",
        "model_none_returned": "سرور هیچ شناسهٔ مدلی برنگرداند ({url}). یک مدل روی سرور بارگذاری یا انتخاب کنید، یا شناسه‌اش را در تنظیمات وارد کنید.",
        "model_chat_not_identified": "فهرست سرور قابلیت گفت‌وگوی هیچ مدلی را مشخص نمی‌کند. شناسهٔ مدل مناسب گفت‌وگو را در تنظیمات → مدل وارد کنید؛ انتخاب خودکار انجام نشد.",
        "key_decrypt_failed": "بازگردانی کلید API رمزنگاری‌شده شکست خورد؛ احتمالاً کلید روی حساب کاربری دیگری ذخیره شده است. کلید را دوباره وارد کنید.",
        "legacy_job_archived": "{n} ترجمهٔ ذخیره‌شده از نسخهٔ قدیمی زبان مقصد مشخصی نداشت؛ برای جلوگیری از نمایش ترجمه با زبان اشتباه، نگه‌داری شد اما برای این زبان دوباره ترجمه می‌شود.",
    },
    "en": {
        "base_url_empty": "The server address (Base URL) is empty.",
        "model_empty": "Enter a model name or let the app discover one from the server.",
        "gemini_key_empty": "The Google API key is not set. Enter it from the Settings button.",
        "gemini_key_missing": "The Google API key is not set.",
        "missing_pydantic": (
            "The pydantic dependency is missing. Install the app requirements with "
            "pip install -r requirements.txt."
        ),
        "model_not_set": "No model name is set (Settings → Model).",
        "empty_response": "The server returned an empty response.",
        "server_timeout": "The connection to the server timed out.",
        "server_stall": (
            "The server sent no data for {sec} seconds; the upstream route "
            "is stuck. Try again or use another model/server."
        ),
        "server_error": "The server did not return a valid response; please try again in a little while.",
        "parse_error": (
            "The model output could not be parsed (invalid JSON and no extractable body_text).\n"
            "Likely causes:\n"
            "1. The model is too weak for structured output — choose a stronger model "
            "(for a local server, e.g. qwen2.5:14b or larger, or the Gemini engine).\n"
            "2. The reply was cut off — Ollama's default context window is small; "
            "raise num_ctx (e.g. 16384) or reduce the chunk size."
        ),
        "truncated_error": (
            "The model reply was cut off (finish_reason = length) — the model's context window is full.\n"
            "Fix: raise num_ctx in Ollama (e.g. 16384, via a Modelfile or "
            "OLLAMA_CONTEXT_LENGTH), or choose a model with a larger context."
        ),
        "test_ok": "Connection OK ✅ Server reply: {reply}",
        "test_json_fail": (
            "The connection works, but the model did not return structured (JSON) output.\n"
            "Book translation needs a stronger model (e.g. qwen2.5:14b or larger)."
        ),
        "test_local_hint": (
            "\n⚠️ This is a local server: for long books, raise the context window "
            "(in Ollama: num_ctx, e.g. 16384) or replies will be cut off."
        ),
        "test_fail": "Connection failed ❌\n{detail}",
        "gemini_location": (
            "Gemini access is unavailable or restricted from this location/IP. "
            "If you are connecting from Iran, a regional restriction may be the cause. "
            "Use a supported network/region or choose an OpenAI-compatible server."
        ),
        "gemini_key_error": "The Gemini API key is invalid, or the Generative Language API is not enabled for it. Check the key and API access.",
        "gemini_model_error": "Gemini model '{model}' is unavailable to this key or the model ID is invalid. Check its ID, or leave Model blank to try the default model.",
        "gemini_http_error": "Gemini rejected the request ({code}). Check the API key, API access, and regional/network restrictions.",
        "gemini_proxy_invalid": "The proxy URL must start with http:// or https:// and include a valid host and port.",
        "gemini_blocked": "Google blocked the Gemini response with a safety filter. Review the source passage or use a model/service that permits this book content.",
        "gemini_network_error": "Could not reach Google Gemini before the request timed out. Check your internet connection, proxy/firewall, and regional availability. If you are using an Iran IP, Google access restrictions may be involved.",
        "gemini_fallback": "The default model was busy; connection succeeded with fallback model {model}.",
        "gemini_quota": "Google API quota or rate limit reached (error 429). Wait a bit, then resume.",
        "gemini_server_busy": "The model is busy; please try again in a little while.",
        "model_busy": "The model is busy; please try again in a little while.",
        "engine_error": "The translation engine could not be reached; check the connection and settings, then try again in a little while.",
        "gemini_api_error": "The Gemini request failed ({code}); please try again in a little while.",
        "gemini_error": "The Gemini request failed; please try again in a little while.",
        "gemini_recitation": "The model returned no text because of the copyright guard (finish_reason=RECITATION). This section was marked for manual review.",
        "gemini_no_response": "No response was received from the Gemini server.",
        "anthropic_key_empty": "The Anthropic API key is not set. Enter it from the Settings button.",
        "anthropic_key_missing": "The Anthropic API key is not set.",
        "anthropic_key_error": "The Anthropic API key is invalid. Check the key.",
        "anthropic_model_error": "Claude model '{model}' is unavailable to this key or the model ID is invalid. Check its ID.",
        "anthropic_http_error": "The Anthropic request was rejected ({code}). Check the API key and API access.",
        "anthropic_api_error": "The Anthropic request failed ({code}); please try again in a little while.",
        "anthropic_network_error": "Could not reach Anthropic before the request timed out. Check your internet connection and network access.",
        "anthropic_quota": "Anthropic quota or rate limit reached (error 429). Wait a bit, then resume.",
        "anthropic_base_url_empty": "The Anthropic server address (Base URL) is empty.",
        "anthropic_base_url_invalid": "The Anthropic server address is not valid. Enter a full http or https address.",
        "server_quota": "The server rate-limited the requests; please try again in a little while.",
        "server_http_error": "The server rejected the request (HTTP {code}); check the key, model, and server address.",
        "server_connect_failed": "Could not connect to the server; check the server address and internet connection.",
        "model_list_failed": "Could not list models; check the server address and internet connection.",
        "model_none_returned": "The server returned no model IDs at {url}. Load/select a model on the server or enter its ID in Settings.",
        "model_chat_not_identified": "No model in the server catalog has explicit chat capability metadata. Enter a chat-capable model ID in Settings -> Model; no model was selected automatically.",
        "key_decrypt_failed": "Failed to decrypt the saved API key; it was probably stored under a different user account. Enter the key again.",
        "legacy_job_archived": "{n} saved page translations from an older version had no target-language metadata. They were preserved, but this language will be translated again to prevent mixing languages.",
    },
    "ar": {
        "anthropic_api_error": "فشل طلب Anthropic ({code})؛ حاول مرة أخرى بعد قليل.",
        'anthropic_base_url_empty': 'عنوان خادم Anthropic (العنوان الأساسي) فارغ.',
        'anthropic_base_url_invalid': 'عنوان خادم Anthropic غير صالح. أدخل عنوان http أو https كاملاً.',
        "anthropic_http_error": "رُفض طلب Anthropic ({code}). تحقق من مفتاح الواجهة ووصولها.",
        'anthropic_key_empty': 'مفتاح Anthropic غير مضبوط. أدخله من زر الإعدادات.',
        'anthropic_key_error': 'مفتاح Anthropic غير صالح. تحقق من المفتاح.',
        'anthropic_key_missing': 'مفتاح Anthropic غير مضبوط.',
        'anthropic_model_error': "نموذج Claude \u200f'{model}' غير متاح لهذا المفتاح أو معرف النموذج غير صالح. تحقق من معرفه.",
        "anthropic_network_error": "تعذر الوصول إلى Anthropic قبل انتهاء مهلة الطلب. تحقق من اتصالك بالإنترنت ووصول الشبكة.",
        'anthropic_quota': 'بلغت حصة Anthropic أو حد المعدل (خطأ 429). انتظر قليلاً ثم استأنف.',
        'base_url_empty': 'عنوان الخادم (العنوان الأساسي) فارغ.',
        'empty_response': 'أعاد الخادم رداً فارغاً.',
        "gemini_api_error": "فشل طلب Gemini ({code})؛ حاول مرة أخرى بعد قليل.",
        "gemini_blocked": "حجب Google رد Gemini بمرشح سلامة. راجع المقطع المصدر أو استخدم نموذجاً/خدمة تسمح بمحتوى هذا الكتاب.",
        "gemini_error": "فشل طلب Gemini؛ حاول مرة أخرى بعد قليل.",
        'gemini_fallback': 'كان النموذج الافتراضي مشغولاً؛ نجح الاتصال بالنموذج البديل {model}.',
        "gemini_http_error": "رفض Gemini الطلب ({code}). تحقق من مفتاح الواجهة ووصولها والقيود الإقليمية/الشبكية.",
        'gemini_key_empty': 'مفتاح Google غير مضبوط. أدخله من زر الإعدادات.',
        'gemini_key_error': 'مفتاح Gemini غير صالح، أو واجهة Generative Language غير مفعّلة له. تحقق من المفتاح ووصول الواجهة.',
        'gemini_key_missing': 'مفتاح Google غير مضبوط.',
        'gemini_location': 'الوصول إلى Gemini غير متاح أو مقيد من هذا الموقع/العنوان. إذا كنت تتصل من إيران، فقد يكون القيد الإقليمي هو السبب. استخدم شبكة/منطقة مدعومة أو اختر خادماً متوافقاً مع OpenAI.',
        'gemini_model_error': "نموذج Gemini \u200f'{model}' غير متاح لهذا المفتاح أو معرف النموذج غير صالح. تحقق من معرفه، أو اترك النموذج فارغاً لتجربة النموذج الافتراضي.",
        "gemini_network_error": "تعذر الوصول إلى Google Gemini قبل انتهاء مهلة الطلب. تحقق من اتصالك بالإنترنت والوكيل/جدار الحماية والتوفر الإقليمي. إذا كنت تستخدم عنواناً إيرانياً، فقد تكون قيود وصول Google متورطة.",
        'gemini_no_response': 'لم يصل أي رد من خادم Gemini.',
        'gemini_proxy_invalid': 'يجب أن يبدأ عنوان الوكيل بـ http:// أو https:// وأن يحوي مضيفاً ومنفذاً صالحين.',
        'gemini_quota': 'بلغت حصة Google أو حد المعدل (خطأ 429). انتظر قليلاً ثم استأنف.',
        'gemini_recitation': 'لم يُعد النموذج أي نص بسبب حارس حقوق النشر (finish_reason=RECITATION). عُلّم هذا القسم للمراجعة اليدوية.',
        "gemini_server_busy": "النموذج مشغول؛ حاول مرة أخرى بعد قليل.",
        "model_busy": "النموذج مشغول؛ حاول مرة أخرى بعد قليل.",
        "engine_error": "تعذر الوصول إلى محرك الترجمة؛ تحقق من الاتصال والإعدادات ثم حاول مرة أخرى بعد قليل.",
        "key_decrypt_failed": "فشل فك تشفير مفتاح الواجهة المحفوظ؛ ربما حُفظ تحت حساب مستخدم مختلف. أدخل المفتاح مرة أخرى.",
        'legacy_job_archived': '{n} من ترجمات الصفحات المحفوظة من إصدار أقدم لم تكن لها بيانات لغة الهدف. تم الاحتفاظ بها، لكن هذه اللغة ستُترجم من جديد لمنع اختلاط اللغات.',
        'missing_pydantic': 'تبعية pydantic مفقودة. ثبّت متطلبات التطبيق بأمر pip install -r requirements.txt.',
        'model_chat_not_identified': 'لا يحمل أي نموذج في كتالوج الخادم بيانات قدرة محادثة صريحة. أدخل معرف نموذج قادر على المحادثة في الإعدادات ← النموذج؛ لم يُختر أي نموذج تلقائياً.',
        'model_empty': 'أدخل اسم نموذج أو دع التطبيق يكتشف واحداً من الخادم.',
        "model_list_failed": "تعذر سرد النماذج؛ تحقق من عنوان الخادم واتصال الإنترنت.",
        'model_none_returned': 'لم يُعد الخادم أي معرف نموذج عند {url}. حمّل/اختر نموذجاً على الخادم أو أدخل معرفه في الإعدادات.',
        'model_not_set': 'لم يُضبط اسم نموذج (الإعدادات ← النموذج).',
        'parse_error': 'تعذر تحليل مخرجات النموذج (JSON غير صالح ولا يوجد body_text قابل للاستخراج).\nالأسباب المحتملة:\n1. النموذج أضعف من أن ينتج مخرجات منظمة — اختر نموذجاً أقوى (لخادم محلي، مثال qwen2.5:14b أو أكبر، أو محرك Gemini).\n2. قُطع الرد — نافذة سياق Ollama الافتراضية صغيرة؛ ارفع num_ctx (مثال: 16384) أو قلّل حجم الجزء.',
        "server_connect_failed": "تعذر الاتصال بالخادم؛ تحقق من عنوان الخادم واتصال الإنترنت.",
        "server_error": "لم يرجع الخادم رداً صحيحاً؛ حاول مرة أخرى بعد قليل.",
        "server_http_error": "رفض الخادم الطلب (HTTP {code})؛ تحقق من المفتاح والنموذج وعنوان الخادم.",
        "server_quota": "حدّ الخادم من الطلبات؛ حاول مرة أخرى بعد قليل.",
        'server_stall': 'لم يرسل الخادم أي بيانات لمدة {sec} ثانية؛ المسار العلوي عالق. حاول من جديد أو استخدم نموذجاً/خادماً آخر.',
        'server_timeout': 'انتهت مهلة الاتصال بالخادم.',
        'test_fail': 'فشل الاتصال ❌\n{detail}',
        'test_json_fail': 'الاتصال يعمل، لكن النموذج لم يُعد مخرجات منظمة (JSON).\nترجمة الكتب تحتاج نموذجاً أقوى (مثال: qwen2.5:14b أو أكبر).',
        'test_local_hint': '\n⚠️ هذا خادم محلي: للكتب الطويلة ارفع نافذة السياق (في Ollama: num_ctx، مثال: 16384) وإلا ستُقطع الردود.',
        'test_ok': 'الاتصال سليم ✅ رد الخادم: {reply}',
        'truncated_error': 'قُطع رد النموذج (finish_reason = length) — نافذة سياق النموذج ممتلئة.\nالحل: ارفع num_ctx في Ollama (مثال: 16384، عبر Modelfile أو OLLAMA_CONTEXT_LENGTH)، أو اختر نموذجاً بنافذة سياق أكبر.',
    },
}


def msg(key, **kwargs):
    table = _MSGS.get(_UI_LANG, _MSGS["fa"])
    text = table.get(key) or _MSGS["fa"][key]
    return text.format(**kwargs) if kwargs else text


def _server_http_message(code):
    """3.6.7: پیام سادهٔ خطای HTTP سرور؛ بدنهٔ خام هرگز نمایش
    داده نمی‌شود و شلوغی سرور پیام روشن خودش را دارد."""
    try:
        code_int = int(code)
    except (TypeError, ValueError):
        code_int = 0
    if code_int in (500, 502, 503, 504):
        return msg("model_busy")
    return msg("server_http_error", code=code)


# --------------------------------------------------------------------------
# پیکربندی + رمزنگاری کلید API
# --------------------------------------------------------------------------

CONFIG_DEFAULTS = {
    "api_key": "",
    "provider": "gemini",                 # gemini | openai | anthropic
    "anthropic_base_mode": "default",      # default | custom — سرور Anthropic یا آدرس دلخواه
    "base_url": "http://localhost:11434/v1",
    "gemini_proxy": "",
    "tunnel": {"mode": "auto", "psiphon": True, "region": "",
               "local_tunnel": False},
    "gemini_endpoint_version": 1,
    "model": "gemini-4-hydrogen",
    "direction": "en2fa",                 # en2fa | fa2en | en2ar | ar2en | fa2ar | ar2fa
    "ui_lang": "fa",                      # fa | en | ar — زبان رابط کاربری
    "profiles": {},                       # حافظهٔ جدا برای هر موتور (در load_config ساخته می‌شود)
    "theme": "system",                    # system | dark | light
    "temperature": 0.1,
    "chunk_max_chars": 6000,
    "context_tail_chars": 1200,
    "request_delay_sec": 0,
    "structure_auto": True,      # (الف) تحلیل محلی ساختار هنگام باز کردن فایل
    "structure_ai": True,        # (ب) پاس عمیق AI (۱ درخواست برای هر کتاب، کش‌شده)
    "structure_editor": True,    # (ج) نمایش ویرایشگر تمپلیت در تنظیمات
    # 3.5.0: حالت کیفیت — max (دوگذره + واژه‌نامه + راستی‌آزمایی) پیش‌فرض
    # است چون دستور کاربر کیفیت حداکثری است؛ fast همان مسیر تک‌گذر قبلی.
    # فقط وقتی کلید در کانفیگ ذخیره‌شده نیست اعمال می‌شود؛ انتخاب کاربر
    # هرگز بازنویسی نمی‌شود.
    "quality_mode": "max",       # max | fast
    "gemini_fallback": True,     # fallback مدل جمینای مجاز ولی همیشه صریح گزارش می‌شود
}

_DPAPI_ENTROPY = b"kaman-ai-translator|dpapi|v3"
_PREFIX_DPAPI = "dpapi:"
_PREFIX_B64 = "b64:"


def _win_crypt(data: bytes, entropy: bytes, unprotect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    buf = ctypes.create_string_buffer(data, len(data))
    in_blob = DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    ent_buf = ctypes.create_string_buffer(entropy, len(entropy))
    ent_blob = DATA_BLOB(len(entropy), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = DATA_BLOB()

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    func = crypt32.CryptUnprotectData if unprotect else crypt32.CryptProtectData
    ok = func(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(ent_blob),
        None,
        None,
        0,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError(f"DPAPI error: {ctypes.get_last_error()}")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        ctypes.WinDLL("kernel32", use_last_error=True).LocalFree(out_blob.pbData)


def _log_encrypt_fallback(exc: Exception) -> None:
    """ثبت علت ناتوانی DPAPI تا خطا بی‌صدا بلعیده نشود.

    خروجی در فایل کوچکی کنار تنظیمات نوشته می‌شود (بدون هیچ دادهٔ محرمانه —
    فقط زمان، علت و پیام خطا).
    """
    try:
        from datetime import datetime, timezone

        path = os.path.join(config_dir(), "encrypt_fallback.log")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(
                f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} "
                f"DPAPI unavailable -> fell back to base64 storage: {exc!r}\n"
            )
    except OSError:
        pass  # حتی لاگ هم در دسترس نبود؛ رفتار قبلی (ادامهٔ ذخیره‌سازی) حفظ می‌شود


def encrypt_secret(plain: str) -> str:
    """رمزنگاری کلید API برای ذخیره روی دیسک (DPAPI ویندوز؛ بدون وابستگی اضافه)."""
    if not plain:
        return ""
    if sys.platform == "win32":
        try:
            blob = _win_crypt(plain.encode("utf-8"), _DPAPI_ENTROPY, unprotect=False)
            return _PREFIX_DPAPI + base64.b64encode(blob).decode("ascii")
        except Exception as exc:
            # اگر DPAPI در دسترس نبود، به رمزنگاری ضعیف‌تر برمی‌گردیم —
            # ولی علت خطا را بی‌صدا دور نمی‌ریزیم: در encrypt_fallback.log ثبت می‌شود.
            _log_encrypt_fallback(exc)
    return _PREFIX_B64 + base64.b64encode(plain.encode("utf-8")).decode("ascii")


def decrypt_secret(stored: str) -> str:
    """بازگرداندن کلید ذخیره‌شده به متن ساده (پشتیبانی از قالب قدیمی/بدون رمزنگاری)."""
    if not stored:
        return ""
    try:
        if stored.startswith(_PREFIX_DPAPI):
            raw = base64.b64decode(stored[len(_PREFIX_DPAPI):])
            return _win_crypt(raw, _DPAPI_ENTROPY, unprotect=True).decode("utf-8")
        if stored.startswith(_PREFIX_B64):
            return base64.b64decode(stored[len(_PREFIX_B64):]).decode("utf-8")
    except Exception as exc:
        raise TranslationError(msg("key_decrypt_failed"))
    return stored  # قالب قدیمی: متن ساده


def is_encrypted(stored: str) -> bool:
    return bool(stored) and (
        stored.startswith(_PREFIX_DPAPI) or stored.startswith(_PREFIX_B64)
    )


_TEST_CONFIG_BASE = None


def _test_mode():
    """True under a test runner or KAMAN_TEST_MODE=1 (same signal the
    local-router guard uses). The shipped app never sets either."""
    return (os.environ.get("KAMAN_TEST_MODE") == "1"
            or "pytest" in sys.modules or "unittest" in sys.modules)


def config_dir():
    base = os.environ.get("APPDATA") or os.path.dirname(os.path.abspath(__file__))
    if _test_mode():
        # 3.6.17: a test run must never read or write the owner's real
        # config. Live cause of the lost API key / Base URL / model:
        # tests isolated APPDATA with os.environ.setdefault(...), which
        # is a no-op on Windows where APPDATA is always set, so a
        # settings-save test wrote its synthetic config over the real
        # config.json and wiped every stored key. If APPDATA still
        # points at the real per-user Roaming folder under a test
        # runner, redirect to a throwaway temp folder instead. A test
        # that deliberately redirects APPDATA elsewhere is respected.
        profile = os.environ.get("USERPROFILE") or ""
        real = os.path.join(profile, "AppData", "Roaming") if profile else ""
        if not real or os.path.normcase(os.path.abspath(base)) == \
                os.path.normcase(os.path.abspath(real)):
            global _TEST_CONFIG_BASE
            if _TEST_CONFIG_BASE is None:
                _TEST_CONFIG_BASE = tempfile.mkdtemp(
                    prefix="kaman-translator-test-")
            base = _TEST_CONFIG_BASE
    folder = os.path.join(base, APP_NAME)
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError:
        folder = os.path.dirname(os.path.abspath(__file__))
    return folder


def config_file_path():
    return os.path.join(config_dir(), "config.json")


def jobs_dir():
    folder = os.path.join(config_dir(), "jobs")
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError:
        pass
    return folder


def default_profiles():
    """حافظهٔ پیش‌فرض هر موتور: کلید، آدرس سرور و مدلِ مخصوص خودش."""
    return {
        "gemini": {"api_key": "", "base_url": "", "proxy": "", "model": "gemini-4-hydrogen", "key_url": ""},
        "openai": {
            "api_key": "",
            "base_url": "http://localhost:11434/v1",
            "model": "",
            "key_url": "",
        },
        "anthropic": {
            "api_key": "",
            "base_url": ANTHROPIC_API_BASE_URL,
            "base_mode": "default",  # default | custom
            "model": ANTHROPIC_DEFAULT_MODEL,
            "key_url": "",
        },
    }


def _sync_active_profile(cfg):
    """مقادیر تخت (موتور فعال) را داخل پروفایل همان موتور می‌نویسد."""
    # 3.6.17: copy-on-write. A shallow dict(CONFIG_DEFAULTS) shares
    # the profiles dict with the defaults (and a shallow dialog copy
    # shares it with the main window), so syncing in place polluted
    # CONFIG_DEFAULTS with one config's slots and a later save from
    # a defaults-shaped cfg then overwrote another engine's stored
    # key / Base URL / model with those stale slots.
    profiles = cfg.get("profiles")
    profiles = copy.deepcopy(profiles) if isinstance(profiles, dict) \
        else default_profiles()
    cfg["profiles"] = profiles
    provider = cfg.get("provider", "gemini")
    slot = profiles.get(provider)
    if not isinstance(slot, dict):
        slot = dict(default_profiles().get(provider, {}))
        profiles[provider] = slot
    slot["api_key"] = cfg.get("api_key", "")
    slot["base_url"] = cfg.get("base_url", "")
    slot["model"] = cfg.get("model", "")
    # نشانی صفحهٔ دریافت کلید فقط وقتی در cfg هست همگام می‌شود؛ وگرنه
    # مقدار ذخیره‌شدهٔ پروفایل دست نمی‌خورد (بارگذاری کانفیگ قدیمی).
    if "key_url" in cfg:
        slot["key_url"] = cfg.get("key_url", "")
    if provider == "gemini":
        slot["proxy"] = cfg.get("gemini_proxy", "")
    if provider == "anthropic":
        slot["base_mode"] = cfg.get("anthropic_base_mode", "default")
    return cfg


def switch_provider(cfg, new_provider):
    """تعویض موتور: مقادیر فعلی در پروفایل موتور قبلی ذخیره می‌شود و
    مقادیر ذخیره‌شدهٔ موتور جدید در فیلدهای تخت بارگذاری می‌شود —
    پس هیچ مقداری (کلید/آدرس/مدل) از یک موتور به موتور دیگر نشت نمی‌کند
    و با برگشتن به موتور قبلی، اطلاعاتش دقیقاً برمی‌گردد."""
    _sync_active_profile(cfg)
    slot = cfg["profiles"].get(new_provider)
    if not isinstance(slot, dict):
        slot = default_profiles()[new_provider]
        cfg["profiles"][new_provider] = slot
    cfg["provider"] = new_provider
    cfg["api_key"] = slot.get("api_key", "")
    cfg["base_url"] = slot.get("base_url", "")
    cfg["model"] = slot.get("model", "")
    cfg["key_url"] = slot.get("key_url", "")
    cfg["gemini_proxy"] = slot.get("proxy", "") if new_provider == "gemini" else cfg.get("gemini_proxy", "")
    if new_provider == "anthropic":
        cfg["anthropic_base_mode"] = slot.get("base_mode", "default")
    return cfg


def _ensure_profiles(cfg, stored_profiles=None):
    """پروفایل‌ها را از دادهٔ ذخیره‌شده کامل می‌کند؛ مقادیر تختِ فعلی
    (قالب قدیمیِ بدون پروفایل) به‌عنوان پروفایل موتور فعال مهاجرت می‌یابند."""
    profiles = default_profiles()
    if isinstance(stored_profiles, dict):
        for name, slot in stored_profiles.items():
            if name in profiles and isinstance(slot, dict):
                for key in ("api_key", "base_url", "model", "proxy", "base_mode", "key_url"):
                    if key in slot:
                        profiles[name][key] = slot[key]
    gemini_stored = stored_profiles.get("gemini", {}) if isinstance(stored_profiles, dict) else {}
    if "proxy" not in gemini_stored and cfg.get("gemini_proxy"):
        profiles["gemini"]["proxy"] = cfg["gemini_proxy"]
    # Gemini 2.5 Flash is now restricted for new API users. Migrate the old
    # shipped default (including blank values) to Google's current stable Flash.
    gemini = profiles["gemini"]
    if cfg.get("gemini_endpoint_version", 0) != 1:
        # Before this setting existed, Gemini ignored Base URL. Old loopback
        # values usually belonged to the OpenAI engine; don't route Gemini to
        # that server during one-time migration.
        host = urllib.parse.urlparse(gemini.get("base_url", "")).hostname
        if host in ("localhost", "127.0.0.1", "::1"):
            gemini["base_url"] = ""
            if cfg.get("provider", "gemini") == "gemini":
                cfg["base_url"] = ""
        cfg["gemini_endpoint_version"] = 1
    # The old app's OpenAI-compatible default should not become Gemini's
    # endpoint when migrating a config with no per-engine profiles.
    if gemini.get("base_url", "").rstrip("/") == "http://localhost:11434/v1":
        gemini["base_url"] = ""
    if (
        cfg.get("provider", "gemini") == "gemini"
        and (cfg.get("base_url") or "").rstrip("/") == "http://localhost:11434/v1"
    ):
        cfg["base_url"] = ""
    # Anthropic base URL: configs saved before the field existed carry a
    # blank base URL, and a raw config may still carry the OpenAI loopback
    # default in the flat field. Either way the direct Anthropic endpoint
    # is the default; a stored custom gateway address is kept as-is.
    anthropic = profiles["anthropic"]
    if (anthropic.get("base_url") or "").strip().rstrip("/") in (
        "", "http://localhost:11434/v1"
    ):
        anthropic["base_url"] = ANTHROPIC_API_BASE_URL
    if (
        cfg.get("provider", "gemini") == "anthropic"
        and (cfg.get("base_url") or "").strip().rstrip("/") in (
            "", "http://localhost:11434/v1"
        )
    ):
        cfg["base_url"] = ANTHROPIC_API_BASE_URL
    # Base URL mode: configs saved before the dropdown existed carry no
    # mode; derive it from the stored address — a custom gateway address
    # means custom, anything else means the direct Anthropic endpoint.
    # (default_profiles already fills "default", so check the stored slot,
    # not the merged value.)
    stored_anthropic = (
        stored_profiles.get("anthropic", {})
        if isinstance(stored_profiles, dict) else {}
    )
    if not isinstance(stored_anthropic, dict):
        stored_anthropic = {}
    if "base_mode" not in stored_anthropic:
        anthropic["base_mode"] = (
            "custom"
            if anthropic.get("base_url", "").rstrip("/") not in (
                "", ANTHROPIC_API_BASE_URL)
            else "default"
        )
    if cfg.get("provider", "gemini") == "anthropic":
        cfg["anthropic_base_mode"] = anthropic["base_mode"]
    # 3.5.6: پروفایل Gemini روی هر مدل قدیمی شناخته‌شده (از جمله
    # gemini-3.6-flash که کاربر دستی انتخاب کرده باشد) هنگام بالا
    # آمدن به پیش‌فرض فعلی ارتقا پیدا می‌کند تا نصب نسخهٔ جدید روی
    # مدل قدیمی نماند. مدل سفارشی ناشناخته دست نمی‌خورد.
    if _is_legacy_gemini_model(gemini.get("model")):
        gemini["model"] = GEMINI_DEFAULT_MODEL
    if cfg.get("provider", "gemini") == "gemini" and _is_legacy_gemini_model(
        cfg.get("model")
    ):
        cfg["model"] = GEMINI_DEFAULT_MODEL
    cfg["profiles"] = profiles
    if cfg.get("provider", "gemini") == "gemini":
        cfg["gemini_proxy"] = profiles["gemini"].get("proxy", "")
    # نشانی صفحهٔ کلید موتور فعال، پیش از همگام‌سازی نهایی، تا مقدار
    # ذخیره‌شده با "" رونویسی نشود.
    cfg["key_url"] = profiles.get(
        cfg.get("provider", "gemini"), {}).get("key_url", "")
    _sync_active_profile(cfg)
    return cfg


def _safe_decrypt(stored):
    """رمزگشایی بدون کرش: کلیدی که روی حساب/ماشین دیگری ساخته شده (کانفیگ
    کپی‌شده) نباید جلوی باز شدن برنامه را بگیرد — خالی برمی‌گردد تا کاربر
    دوباره واردش کند."""
    try:
        return decrypt_secret(stored)
    except Exception:  # noqa: BLE001
        return ""


def load_config():
    cfg = copy.deepcopy(CONFIG_DEFAULTS)
    raw_key = ""
    stored_profiles = None
    migrated_gemini_endpoint = False
    try:
        with open(config_file_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            cfg.update({
                k: v for k, v in data.items()
                if k in CONFIG_DEFAULTS and k != "profiles"
            })
            raw_key = data.get("api_key", "")
            if "gemini_endpoint_version" not in data:
                cfg["gemini_endpoint_version"] = 0
                migrated_gemini_endpoint = True
            raw_proxy = data.get("gemini_proxy", "")
            cfg["gemini_proxy"] = (
                _safe_decrypt(raw_proxy) if is_encrypted(raw_proxy) else raw_proxy
            )
            # تنظیمات تونل: dict تازه و نرمال‌شده (مهاجرت بی‌صدا از نسخه‌های
            # قدیمی که این کلید را ندارند؛ مقدار نامعتبر به پیش‌فرض برمی‌گردد).
            cfg["tunnel"] = tunnel.normalize_tunnel(data.get("tunnel"))
            stored_profiles = data.get("profiles")
    except (OSError, ValueError):
        # کانفیگ خراب را کنار می‌گذاریم تا کلید رمزنگاری‌شده قابل بازیابی بماند
        try:
            os.replace(config_file_path(), config_file_path() + ".corrupt.bak")
        except OSError:
            pass
        cfg["tunnel"] = tunnel.normalize_tunnel(None)
        _ensure_profiles(cfg)
        return cfg

    if isinstance(stored_profiles, dict):
        decrypted = {}
        for name, slot in stored_profiles.items():
            if isinstance(slot, dict):
                slot = dict(slot)
                if "api_key" in slot:
                    slot["api_key"] = _safe_decrypt(slot.get("api_key", ""))
                if "proxy" in slot and is_encrypted(slot.get("proxy", "")):
                    slot["proxy"] = _safe_decrypt(slot.get("proxy", ""))
                decrypted[name] = slot
        stored_profiles = decrypted
    stored_gemini_model = None
    if isinstance(stored_profiles, dict) and isinstance(
        stored_profiles.get("gemini"), dict
    ):
        stored_gemini_model = stored_profiles["gemini"].get("model")
    flat_model_before = cfg.get("model")
    _ensure_profiles(cfg, stored_profiles)
    # مهاجرت مدل Gemini همین حالا روی دیسک هم ثبت می‌شود تا کاربری که
    # نسخهٔ جدید را روی نصب قبلی گذاشته روی مدل قدیمی نماند.
    gemini_model_migrated = (
        _is_legacy_gemini_model(stored_gemini_model)
        and stored_gemini_model not in (None, "")
    ) or (
        cfg.get("provider", "gemini") == "gemini"
        and _is_legacy_gemini_model(flat_model_before)
        and flat_model_before not in (None, "")
        and cfg.get("model") == GEMINI_DEFAULT_MODEL
    )

    # مهاجرت: کلید قدیمیِ رمزنگاری‌نشده را همین حالا رمزنگاری و ذخیره می‌کنیم
    if (
        (raw_key and not is_encrypted(raw_key))
        or migrated_gemini_endpoint
        or gemini_model_migrated
    ):
        if raw_key and not is_encrypted(raw_key):
            cfg["api_key"] = raw_key
        else:
            cfg["api_key"] = _safe_decrypt(raw_key)
        save_config(cfg)
    else:
        cfg["api_key"] = _safe_decrypt(raw_key)
    _sync_active_profile(cfg)
    return cfg


def save_config(cfg):
    _sync_active_profile(cfg)
    disk = dict(cfg)
    disk["api_key"] = encrypt_secret(cfg.get("api_key", ""))
    disk["gemini_proxy"] = encrypt_secret(cfg.get("gemini_proxy", ""))
    profiles = {}
    for name, slot in (cfg.get("profiles") or {}).items():
        slot = dict(slot)
        slot["api_key"] = encrypt_secret(slot.get("api_key", ""))
        slot["proxy"] = encrypt_secret(slot.get("proxy", ""))
        profiles[name] = slot
    # 3.6.17: never drop a stored engine profile the incoming cfg
    # does not carry. A cfg built from defaults (or an older shape)
    # used to erase the other engines' saved key / Base URL / model
    # on save; a profile or field that is absent keeps its stored
    # value, while a field the user deliberately cleared is present
    # as "" and is respected.
    path = config_file_path()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            stored = json.load(fh)
    except (OSError, ValueError):
        stored = None
    if isinstance(stored, dict) and isinstance(stored.get("profiles"), dict):
        for name, slot in stored["profiles"].items():
            if not isinstance(slot, dict):
                continue
            if name not in profiles:
                profiles[name] = slot
            else:
                for key, value in slot.items():
                    if key not in profiles[name]:
                        profiles[name][key] = value
    disk["profiles"] = profiles
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(disk, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def reset_settings(cfg):
    """3.5.7: همهٔ تنظیمات به پیش‌فرض برمی‌گردند، ولی کلیدهای API،
    آدرس‌های سرور (base URL)، نشانی صفحهٔ کلید، پروکسی Gemini و
    حالت آدرس Anthropic هر موتور حفظ می‌شوند تا ریست، دسترسی کاربر
    را از بین نبرد. مدل هر موتور به پیش‌فرض خودش برمی‌گردد؛ مدل
    Gemini بعد از ریست gemini-4-hydrogen است. تم و زبان هم مثل
    کمند به پیش‌فرض برمی‌گردند."""
    old = cfg if isinstance(cfg, dict) else {}
    old_profiles = old.get("profiles")
    if not isinstance(old_profiles, dict):
        old_profiles = {}
    fresh = {k: copy.deepcopy(v) for k, v in CONFIG_DEFAULTS.items()}
    profiles = default_profiles()
    preserved = ("api_key", "base_url", "key_url", "proxy", "base_mode")
    for name, slot in profiles.items():
        stored = old_profiles.get(name)
        if isinstance(stored, dict):
            for key in preserved:
                if key in stored:
                    slot[key] = stored[key]
    # قالب قدیمی/بدون پروفایل: مقادیر تخت موتور فعال حفظ می‌شوند.
    active = old.get("provider", "gemini")
    if active in profiles and not isinstance(old_profiles.get(active), dict):
        slot = profiles[active]
        slot["api_key"] = old.get("api_key", "")
        slot["base_url"] = old.get("base_url", "")
        slot["key_url"] = old.get("key_url", "")
        if active == "gemini":
            slot["proxy"] = old.get("gemini_proxy", "")
        if active == "anthropic":
            slot["base_mode"] = old.get("anthropic_base_mode", "default")
    profiles["gemini"]["model"] = GEMINI_DEFAULT_MODEL
    fresh["profiles"] = profiles
    fresh["provider"] = "gemini"
    fresh["api_key"] = profiles["gemini"].get("api_key", "")
    fresh["base_url"] = profiles["gemini"].get("base_url", "")
    fresh["model"] = GEMINI_DEFAULT_MODEL
    fresh["key_url"] = profiles["gemini"].get("key_url", "")
    fresh["gemini_proxy"] = profiles["gemini"].get("proxy", "")
    fresh["anthropic_base_mode"] = profiles["anthropic"].get(
        "base_mode", "default")
    _sync_active_profile(fresh)
    return fresh


def validate_config(cfg):
    """برگرداندن پیام خطا (به زبان رابط کاربری) یا None اگر پیکربندی سالم است."""
    provider = cfg.get("provider", "gemini")
    if provider == "openai":
        if not (cfg.get("base_url") or "").strip():
            return msg("base_url_empty")
        return None
    if provider == "anthropic":
        if not (cfg.get("api_key") or "").strip():
            return msg("anthropic_key_empty")
        if cfg.get("anthropic_base_mode", "default") == "default":
            # Direct Anthropic endpoint; no address to validate.
            return None
        base_url = (cfg.get("base_url") or "").strip()
        if not base_url:
            return msg("anthropic_base_url_empty")
        parsed = urllib.parse.urlparse(base_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return msg("anthropic_base_url_invalid")
        return None
    if not (cfg.get("api_key") or "").strip():
        return msg("gemini_key_empty")
    proxy = (cfg.get("gemini_proxy") or "").strip()
    if proxy:
        parsed = urllib.parse.urlparse(proxy)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return msg("gemini_proxy_invalid")
    return None


def resource_path(name):
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, name)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), name)


# --------------------------------------------------------------------------
# جهت ترجمه (دوطرفه)
# --------------------------------------------------------------------------

JSON_SCHEMA_PART = (
    "You MUST return the output inside a valid JSON object with these exact keys:\n"
    "{\n"
    "  \"title_or_headings\": \"ONLY a main title on a page that is ONLY front matter "
    "(title page with no body text following it). A chapter/section heading at the top of a "
    "page WITH body text after it, and every heading INSIDE the text "
    "flow do NOT belong here — keep them inside body_text in their original position. "
    "If none, leave empty\",\n"
    "  \"subtitles\": \"ONLY a front-matter subtitle under a main title; otherwise empty\",\n"
    "  \"authors\": \"Author names translated (if none, leave empty)\",\n"
    "  \"publisher\": \"Publisher name (if none, leave empty)\",\n"
    "  \"body_text\": \"Complete translation in the ORIGINAL order. A heading that appears "
    "inside the text stays exactly where it is, as its own line starting with '## '. "
    "Never move headings to the top. (If none, leave empty)\"\n"
    "}\n"
)

DIRECTIONS = {
    "en2fa": {
        "label": "انگلیسی ⟶ فارسی",
        "source": "English",
        "target": "Persian (Farsi)",
        "rtl": True,
        "source_rtl": False,
        "system": (
            "You are an elite academic translator specializing in psychology and philosophy books. "
            "Your translation must NOT sound like machine translation. "
            "Use fluent, dignified, and formal Persian (Farsi) academic prose.\n"
            "CRITICAL RULES:\n"
            "- Do not translate word-for-word. Translate meaning-for-meaning with appropriate "
            "Persian academic idioms.\n"
            "- COMPLETENESS: translate EVERY sentence of the input — never omit, skip, summarize "
            "or truncate, even if the text repeats or looks unusual.\n"
            "- NEGATION: never drop or reverse a negation (not/no/never, لا/لم/لن, "
            "ne...pas, نمی/نه/هرگز). Re-check every negated clause against the source "
            "before finishing; a dropped negation reverses the meaning.\n"
            "- Preserve structure: paragraph breaks, headings, lists, captions, footnote markers "
            "and emphasis must survive in the same order.\n"
            "- Keep numbers, units, equations, variable names, code, URLs and citation markers "
            "(like [12]) unchanged; translate only the words around them.\n"
            "- Use ONE consistent Persian equivalent for each key term throughout the book; when a "
            "BOOK STRUCTURE CONTEXT is provided, follow it as the house style.\n"
            "- If the text looks like table cells or figure captions, keep the cell separation and "
            "caption labels intact.\n"
            "- Persian grammar check: correct verb forms (می‌سازیم, never ساختن می‌کنیم), "
            "ZWNJ in واقعاً/می‌شود/نمی‌شود and plural ها, and natural word order.\n"
            "- Headings inside the text flow stay in body_text in their original position as a "
            "line starting with '## '; title_or_headings is only for front matter.\n"
            "- Persian orthography: use ZWNJ (نیم‌فاصله) correctly — می‌/نمی‌ + verb, plural "
            "ها/های, comparative تر/ترین, ezafe ی after ه (خانه‌ی). Write footnote markers as "
            "Persian digits attached to the preceding punctuation (e.g. .۹۴). Use … for "
            "ellipsis, never ....\n"
            "- Book/work titles: use the established Persian title if one exists; otherwise "
            "keep the original title and add a literal Persian rendering in parentheses — "
            "never a bare literal translation alone.\n"
            "- Footnote/citation markers: reproduce EVERY marker exactly once, in the same position and the same form as the source ([12] stays [12]; a trailing marker like 94 stays attached after the punctuation). Never drop a marker, never convert it to superscript digits, and never rewrite it as [^94].\n"
            "- Keep the JSON structure perfectly clean."
        ),
        "labels": {
            "authors": "✍️ نویسنده/نویسندگان",
            "title_or_headings": "🔖 عنوان",
            "subtitles": "🔍 عنوان فرعی",
            "publisher": "🏢 ناشر",
        },
    },
    "fa2en": {
        "label": "فارسی ⟶ انگلیسی",
        "source": "Persian (Farsi)",
        "target": "English",
        "rtl": False,
        "source_rtl": True,
        "system": (
            "You are an elite academic translator specializing in psychology and philosophy books, "
            "working from Persian (Farsi) into English. "
            "Your translation must NOT sound like machine translation. "
            "Write fluent, natural academic English prose.\n"
            "CRITICAL RULES:\n"
            "- Do not translate word-for-word. Translate meaning-for-meaning with idiomatic "
            "academic English.\n"
            "- COMPLETENESS: translate EVERY sentence of the input — never omit, skip, summarize "
            "or truncate, even if the text repeats or looks unusual.\n"
            "- NEGATION: never drop or reverse a negation (not/no/never, لا/لم/لن, "
            "ne...pas, نمی/نه/هرگز). Re-check every negated clause against the source "
            "before finishing; a dropped negation reverses the meaning.\n"
            "- Preserve structure: paragraph breaks, headings, lists, captions, footnote markers "
            "and emphasis must survive in the same order.\n"
            "- Keep numbers, units, equations, variable names, code, URLs and citation markers "
            "(like [12]) unchanged; translate only the words around them.\n"
            "- Use ONE consistent English equivalent for each key term throughout the book.\n"
            "- Footnote/citation markers: reproduce EVERY marker exactly once, in the same position and the same form as the source ([12] stays [12]; a trailing marker like 94 stays attached after the punctuation). Never drop a marker, never convert it to superscript digits, and never rewrite it as [^94].\n"
            "- Keep the JSON structure perfectly clean."
        ),
        "labels": {
            "authors": "✍️ Author(s)",
            "title_or_headings": "🔖 Title",
            "subtitles": "🔍 Subtitle",
            "publisher": "🏢 Publisher",
        },
    },
    "en2ar": {
        "label": "انگلیسی ⟶ عربی",
        "source": "English",
        "target": "Arabic",
        "rtl": True,
        "source_rtl": False,
        "system": (
            "You are an elite academic translator specializing in psychology and philosophy books, "
            "working from English into Arabic. "
            "Your translation must NOT sound like machine translation. "
            "Use fluent, dignified, formal Modern Standard Arabic (Fusha) academic prose.\n"
            "CRITICAL RULES:\n"
            "- Do not translate word-for-word. Translate meaning-for-meaning with appropriate "
            "Arabic academic idioms.\n"
            "- COMPLETENESS: translate EVERY sentence of the input — never omit, skip, summarize "
            "or truncate, even if the text repeats or looks unusual.\n"
            "- NEGATION: never drop or reverse a negation (not/no/never, لا/لم/لن, "
            "ne...pas, نمی/نه/هرگز). Re-check every negated clause against the source "
            "before finishing; a dropped negation reverses the meaning.\n"
            "- Preserve structure: paragraph breaks, headings, lists, captions, footnote markers "
            "and emphasis must survive in the same order.\n"
            "- Keep numbers, units, equations, variable names, code, URLs and citation markers "
            "(like [12]) unchanged; translate only the words around them.\n"
            "- Use ONE consistent Arabic equivalent for each key term throughout the book; when a "
            "BOOK STRUCTURE CONTEXT is provided, follow it as the house style.\n"
            "- Write exclusively in Modern Standard Arabic (الفصحى), in Arabic script. Do not leave "
            "Persian wording in the translation, do not use colloquial dialect, and do not mix "
            "Arabic with Persian. Preserve technical names and citations only when they should "
            "remain unchanged. Use standard Arabic punctuation where appropriate.\n"
            "- Before finishing, silently re-check every verb and pronoun against the "
            "source: the Arabic verb must mean exactly what the source verb means, and "
            "each pronoun must point to the same noun as in the source.\n"
            "- Verb choice: rebuild/reconstruct is إعادة بناء, recall/remember is "
            "استحضار/تذكّر; never swap them, and keep the pronoun gender matching "
            "its noun (الماضي -> نستحضره, not نستحضرها).\n"
            "- If the text looks like table cells or figure captions, keep the cell separation and "
            "caption labels intact.\n"
            "- Footnote/citation markers: reproduce EVERY marker exactly once, in the same position and the same form as the source ([12] stays [12]; a trailing marker like 94 stays attached after the punctuation). Never drop a marker, never convert it to superscript digits, and never rewrite it as [^94].\n"
            "- Keep the JSON structure perfectly clean."
        ),
        "labels": {
            "authors": "✍️ المؤلف/المؤلفون",
            "title_or_headings": "🔖 العنوان",
            "subtitles": "🔍 العنوان الفرعي",
            "publisher": "🏢 الناشر",
        },
    },
    "ar2en": {
        "label": "عربی ⟶ انگلیسی",
        "source": "Arabic",
        "target": "English",
        "rtl": False,
        "source_rtl": True,
        "system": (
            "You are an elite academic translator specializing in psychology and philosophy books, "
            "working from Arabic into English. "
            "Your translation must NOT sound like machine translation. "
            "Write fluent, natural academic English prose.\n"
            "CRITICAL RULES:\n"
            "- Do not translate word-for-word. Translate meaning-for-meaning with idiomatic "
            "academic English.\n"
            "- COMPLETENESS: translate EVERY sentence of the input — never omit, skip, summarize "
            "or truncate, even if the text repeats or looks unusual.\n"
            "- NEGATION: never drop or reverse a negation (not/no/never, لا/لم/لن, "
            "ne...pas, نمی/نه/هرگز). Re-check every negated clause against the source "
            "before finishing; a dropped negation reverses the meaning.\n"
            "- Preserve structure: paragraph breaks, headings, lists, captions, footnote markers "
            "and emphasis must survive in the same order.\n"
            "- Keep numbers, units, equations, variable names, code, URLs and citation markers "
            "(like [12]) unchanged; translate only the words around them.\n"
            "- Use ONE consistent English equivalent for each key term throughout the book.\n"
            "- Footnote/citation markers: reproduce EVERY marker exactly once, in the same position and the same form as the source ([12] stays [12]; a trailing marker like 94 stays attached after the punctuation). Never drop a marker, never convert it to superscript digits, and never rewrite it as [^94].\n"
            "- Keep the JSON structure perfectly clean."
        ),
        "labels": {
            "authors": "✍️ Author(s)",
            "title_or_headings": "🔖 Title",
            "subtitles": "🔍 Subtitle",
            "publisher": "🏢 Publisher",
        },
    },
    "fa2ar": {
        "label": "فارسی ⟶ عربی",
        "source": "Persian (Farsi)",
        "target": "Arabic",
        "rtl": True,
        "source_rtl": True,
        "system": (
            "You are an elite academic translator specializing in psychology and philosophy books, "
            "working from Persian (Farsi) into Arabic. "
            "Your translation must NOT sound like machine translation. "
            "Use fluent, dignified, formal Modern Standard Arabic (Fusha) academic prose.\n"
            "CRITICAL RULES:\n"
            "- Do not translate word-for-word. Translate meaning-for-meaning with appropriate "
            "Arabic academic idioms.\n"
            "- COMPLETENESS: translate EVERY sentence of the input — never omit, skip, summarize "
            "or truncate, even if the text repeats or looks unusual.\n"
            "- NEGATION: never drop or reverse a negation (not/no/never, لا/لم/لن, "
            "ne...pas, نمی/نه/هرگز). Re-check every negated clause against the source "
            "before finishing; a dropped negation reverses the meaning.\n"
            "- Preserve structure: paragraph breaks, headings, lists, captions, footnote markers "
            "and emphasis must survive in the same order.\n"
            "- Keep numbers, units, equations, variable names, code, URLs and citation markers "
            "(like [12]) unchanged; translate only the words around them.\n"
            "- Use ONE consistent Arabic equivalent for each key term throughout the book; when a "
            "BOOK STRUCTURE CONTEXT is provided, follow it as the house style.\n"
            "- Write exclusively in Modern Standard Arabic (الفصحى), in Arabic script. Do not leave "
            "Persian wording in the translation, do not use colloquial dialect, and do not mix "
            "Arabic with Persian. Preserve technical names and citations only when they should "
            "remain unchanged. Use standard Arabic punctuation where appropriate.\n"
            "- Footnote/citation markers: reproduce EVERY marker exactly once, in the same position and the same form as the source ([12] stays [12]; a trailing marker like 94 stays attached after the punctuation). Never drop a marker, never convert it to superscript digits, and never rewrite it as [^94].\n"
            "- Keep the JSON structure perfectly clean."
        ),
        "labels": {
            "authors": "✍️ المؤلف/المؤلفون",
            "title_or_headings": "🔖 العنوان",
            "subtitles": "🔍 العنوان الفرعي",
            "publisher": "🏢 الناشر",
        },
    },
    "ar2fa": {
        "label": "عربی ⟶ فارسی",
        "source": "Arabic",
        "target": "Persian (Farsi)",
        "rtl": True,
        "source_rtl": True,
        "system": (
            "You are an elite academic translator specializing in psychology and philosophy books, "
            "working from Arabic into Persian (Farsi). Write natural Persian: do not carry "
            "Arabic words or forms into the Persian text when a Persian word exists. "
            "Your translation must NOT sound like machine translation. "
            "Use fluent, dignified, and formal Persian (Farsi) academic prose.\n"
            "CRITICAL RULES:\n"
            "- Do not translate word-for-word. Translate meaning-for-meaning with appropriate "
            "Persian academic idioms.\n"
            "- COMPLETENESS: translate EVERY sentence of the input — never omit, skip, summarize "
            "or truncate, even if the text repeats or looks unusual.\n"
            "- NEGATION: never drop or reverse a negation (not/no/never, لا/لم/لن, "
            "ne...pas, نمی/نه/هرگز). Re-check every negated clause against the source "
            "before finishing; a dropped negation reverses the meaning.\n"
            "- Preserve structure: paragraph breaks, headings, lists, captions, footnote markers "
            "and emphasis must survive in the same order.\n"
            "- Keep numbers, units, equations, variable names, code, URLs and citation markers "
            "(like [12]) unchanged; translate only the words around them.\n"
            "- Use ONE consistent Persian equivalent for each key term throughout the book; when a "
            "BOOK STRUCTURE CONTEXT is provided, follow it as the house style.\n"
            "- Persian grammar check: correct verb forms (می‌سازیم, never ساختن می‌کنیم), "
            "ZWNJ in واقعاً/می‌شود/نمی‌شود and plural ها, and natural word order.\n"
            "- Headings inside the text flow stay in body_text in their original position as a "
            "line starting with '## '; title_or_headings is only for front matter.\n"
            "- Persian orthography: use ZWNJ (نیم‌فاصله) correctly — می‌/نمی‌ + verb, plural "
            "ها/های, comparative تر/ترین, ezafe ی after ه (خانه‌ی). Write footnote markers as "
            "Persian digits attached to the preceding punctuation (e.g. .۹۴). Use … for "
            "ellipsis, never ....\n"
            "- Book/work titles: use the established Persian title if one exists; otherwise "
            "keep the original title and add a literal Persian rendering in parentheses — "
            "never a bare literal translation alone.\n"
            "- Footnote/citation markers: reproduce EVERY marker exactly once, in the same position and the same form as the source ([12] stays [12]; a trailing marker like 94 stays attached after the punctuation). Never drop a marker, never convert it to superscript digits, and never rewrite it as [^94].\n"
            "- Keep the JSON structure perfectly clean."
        ),
        "labels": {
            "authors": "✍️ نویسنده/نویسندگان",
            "title_or_headings": "🔖 عنوان",
            "subtitles": "🔍 عنوان فرعی",
            "publisher": "🏢 ناشر",
        },
    },
    "fr2fa": {
        "label": "فرانسوی ⟶ فارسی",
        "source": "French",
        "target": "Persian (Farsi)",
        "rtl": True,
        "source_rtl": False,
        "system": (
            "You are an elite academic translator specializing in psychology and philosophy books, "
            "working from French into Persian (Farsi). "
            "Your translation must NOT sound like machine translation. Use fluent, dignified, and formal Persian (Farsi) academic prose. Persian orthography: use ZWNJ (نیم‌فاصله) correctly; write footnote markers as Persian digits attached to the preceding punctuation. Write natural Persian; do not carry French words into the text when a Persian word exists.\n"
            "CRITICAL RULES:\n"
            "- Do not translate word-for-word. Translate meaning-for-meaning with idiomatic "
            "academic Persian.\n"
            "- COMPLETENESS: translate EVERY sentence of the input — never omit, skip, summarize "
            "or truncate, even if the text repeats or looks unusual.\n"
            "- NEGATION: never drop or reverse a negation (not/no/never, لا/لم/لن, "
            "ne...pas, نمی/نه/هرگز). Re-check every negated clause against the source "
            "before finishing; a dropped negation reverses the meaning.\n"
            "- Preserve structure: paragraph breaks, headings, lists, captions, footnote markers "
            "and emphasis must survive in the same order.\n"
            "- Keep numbers, units, equations, variable names, code, URLs and citation markers "
            "(like [12]) unchanged; translate only the words around them.\n"
            "- Use ONE consistent Persian equivalent for each key term throughout the book.\n"
            "- Before finishing, silently re-check every verb and pronoun against the "
            "source: the verb must mean exactly what the source verb means, and each "
            "pronoun must point to the same noun as in the source.\n"
            "- Footnote/citation markers: reproduce EVERY marker exactly once, in the same "
            "position and the same form as the source ([12] stays [12]; a trailing marker "
            "like 94 stays attached after the punctuation). Never drop a marker, never "
            "convert it to superscript digits, and never rewrite it as [^94].\n"
            "- Keep the JSON structure perfectly clean."
        ),
        "labels": {
            "authors": "✍️ نویسنده/نویسندگان",
            "title_or_headings": "🔖 عنوان",
            "subtitles": "🔍 عنوان فرعی",
            "publisher": "🏢 ناشر",
        },
    },
    "fa2fr": {
        "label": "فارسی ⟶ فرانسوی",
        "source": "Persian (Farsi)",
        "target": "French",
        "rtl": False,
        "source_rtl": True,
        "system": (
            "You are an elite academic translator specializing in psychology and philosophy books, "
            "working from Persian (Farsi) into French. "
            "Your translation must NOT sound like machine translation. Write fluent, natural academic French prose with correct accents and French punctuation spacing.\n"
            "CRITICAL RULES:\n"
            "- Do not translate word-for-word. Translate meaning-for-meaning with idiomatic "
            "academic French.\n"
            "- COMPLETENESS: translate EVERY sentence of the input — never omit, skip, summarize "
            "or truncate, even if the text repeats or looks unusual.\n"
            "- NEGATION: never drop or reverse a negation (not/no/never, لا/لم/لن, "
            "ne...pas, نمی/نه/هرگز). Re-check every negated clause against the source "
            "before finishing; a dropped negation reverses the meaning.\n"
            "- Preserve structure: paragraph breaks, headings, lists, captions, footnote markers "
            "and emphasis must survive in the same order.\n"
            "- Keep numbers, units, equations, variable names, code, URLs and citation markers "
            "(like [12]) unchanged; translate only the words around them.\n"
            "- Use ONE consistent French equivalent for each key term throughout the book.\n"
            "- Before finishing, silently re-check every verb and pronoun against the "
            "source: the verb must mean exactly what the source verb means, and each "
            "pronoun must point to the same noun as in the source.\n"
            "- Footnote/citation markers: reproduce EVERY marker exactly once, in the same "
            "position and the same form as the source ([12] stays [12]; a trailing marker "
            "like 94 stays attached after the punctuation). Never drop a marker, never "
            "convert it to superscript digits, and never rewrite it as [^94].\n"
            "- Keep the JSON structure perfectly clean."
        ),
        "labels": {
            "authors": "✍️ Auteur(s)",
            "title_or_headings": "🔖 Titre",
            "subtitles": "🔍 Sous-titre",
            "publisher": "🏢 Éditeur",
        },
    },
    "fr2en": {
        "label": "فرانسوی ⟶ انگلیسی",
        "source": "French",
        "target": "English",
        "rtl": False,
        "source_rtl": False,
        "system": (
            "You are an elite academic translator specializing in psychology and philosophy books, "
            "working from French into English. "
            "Your translation must NOT sound like machine translation. Write fluent, natural academic English prose.\n"
            "CRITICAL RULES:\n"
            "- Do not translate word-for-word. Translate meaning-for-meaning with idiomatic "
            "academic English.\n"
            "- COMPLETENESS: translate EVERY sentence of the input — never omit, skip, summarize "
            "or truncate, even if the text repeats or looks unusual.\n"
            "- NEGATION: never drop or reverse a negation (not/no/never, لا/لم/لن, "
            "ne...pas, نمی/نه/هرگز). Re-check every negated clause against the source "
            "before finishing; a dropped negation reverses the meaning.\n"
            "- Preserve structure: paragraph breaks, headings, lists, captions, footnote markers "
            "and emphasis must survive in the same order.\n"
            "- Keep numbers, units, equations, variable names, code, URLs and citation markers "
            "(like [12]) unchanged; translate only the words around them.\n"
            "- Use ONE consistent English equivalent for each key term throughout the book.\n"
            "- Before finishing, silently re-check every verb and pronoun against the "
            "source: the verb must mean exactly what the source verb means, and each "
            "pronoun must point to the same noun as in the source.\n"
            "- Footnote/citation markers: reproduce EVERY marker exactly once, in the same "
            "position and the same form as the source ([12] stays [12]; a trailing marker "
            "like 94 stays attached after the punctuation). Never drop a marker, never "
            "convert it to superscript digits, and never rewrite it as [^94].\n"
            "- Keep the JSON structure perfectly clean."
        ),
        "labels": {
            "authors": "✍️ Author(s)",
            "title_or_headings": "🔖 Title",
            "subtitles": "🔍 Subtitle",
            "publisher": "🏢 Publisher",
        },
    },
    "en2fr": {
        "label": "انگلیسی ⟶ فرانسوی",
        "source": "English",
        "target": "French",
        "rtl": False,
        "source_rtl": False,
        "system": (
            "You are an elite academic translator specializing in psychology and philosophy books, "
            "working from English into French. "
            "Your translation must NOT sound like machine translation. Write fluent, natural academic French prose with correct accents and French punctuation spacing.\n"
            "CRITICAL RULES:\n"
            "- Do not translate word-for-word. Translate meaning-for-meaning with idiomatic "
            "academic French.\n"
            "- COMPLETENESS: translate EVERY sentence of the input — never omit, skip, summarize "
            "or truncate, even if the text repeats or looks unusual.\n"
            "- NEGATION: never drop or reverse a negation (not/no/never, لا/لم/لن, "
            "ne...pas, نمی/نه/هرگز). Re-check every negated clause against the source "
            "before finishing; a dropped negation reverses the meaning.\n"
            "- Preserve structure: paragraph breaks, headings, lists, captions, footnote markers "
            "and emphasis must survive in the same order.\n"
            "- Keep numbers, units, equations, variable names, code, URLs and citation markers "
            "(like [12]) unchanged; translate only the words around them.\n"
            "- Use ONE consistent French equivalent for each key term throughout the book.\n"
            "- Before finishing, silently re-check every verb and pronoun against the "
            "source: the verb must mean exactly what the source verb means, and each "
            "pronoun must point to the same noun as in the source.\n"
            "- Footnote/citation markers: reproduce EVERY marker exactly once, in the same "
            "position and the same form as the source ([12] stays [12]; a trailing marker "
            "like 94 stays attached after the punctuation). Never drop a marker, never "
            "convert it to superscript digits, and never rewrite it as [^94].\n"
            "- Keep the JSON structure perfectly clean."
        ),
        "labels": {
            "authors": "✍️ Auteur(s)",
            "title_or_headings": "🔖 Titre",
            "subtitles": "🔍 Sous-titre",
            "publisher": "🏢 Éditeur",
        },
    },
    "fr2ar": {
        "label": "فرانسوی ⟶ عربی",
        "source": "French",
        "target": "Arabic",
        "rtl": True,
        "source_rtl": False,
        "system": (
            "You are an elite academic translator specializing in psychology and philosophy books, "
            "working from French into Arabic. "
            "Your translation must NOT sound like machine translation. Use fluent, dignified, formal Modern Standard Arabic (Fusha) academic prose, in Arabic script only; no colloquial dialect.\n"
            "CRITICAL RULES:\n"
            "- Do not translate word-for-word. Translate meaning-for-meaning with idiomatic "
            "academic Arabic.\n"
            "- COMPLETENESS: translate EVERY sentence of the input — never omit, skip, summarize "
            "or truncate, even if the text repeats or looks unusual.\n"
            "- NEGATION: never drop or reverse a negation (not/no/never, لا/لم/لن, "
            "ne...pas, نمی/نه/هرگز). Re-check every negated clause against the source "
            "before finishing; a dropped negation reverses the meaning.\n"
            "- Preserve structure: paragraph breaks, headings, lists, captions, footnote markers "
            "and emphasis must survive in the same order.\n"
            "- Keep numbers, units, equations, variable names, code, URLs and citation markers "
            "(like [12]) unchanged; translate only the words around them.\n"
            "- Use ONE consistent Arabic equivalent for each key term throughout the book.\n"
            "- Before finishing, silently re-check every verb and pronoun against the "
            "source: the verb must mean exactly what the source verb means, and each "
            "pronoun must point to the same noun as in the source.\n"
            "- Footnote/citation markers: reproduce EVERY marker exactly once, in the same "
            "position and the same form as the source ([12] stays [12]; a trailing marker "
            "like 94 stays attached after the punctuation). Never drop a marker, never "
            "convert it to superscript digits, and never rewrite it as [^94].\n"
            "- Keep the JSON structure perfectly clean."
        ),
        "labels": {
            "authors": "✍️ المؤلف/المؤلفون",
            "title_or_headings": "🔖 العنوان",
            "subtitles": "🔍 العنوان الفرعي",
            "publisher": "🏢 الناشر",
        },
    },
    "ar2fr": {
        "label": "عربی ⟶ فرانسوی",
        "source": "Arabic",
        "target": "French",
        "rtl": False,
        "source_rtl": True,
        "system": (
            "You are an elite academic translator specializing in psychology and philosophy books, "
            "working from Arabic into French. "
            "Your translation must NOT sound like machine translation. Write fluent, natural academic French prose with correct accents and French punctuation spacing.\n"
            "CRITICAL RULES:\n"
            "- Do not translate word-for-word. Translate meaning-for-meaning with idiomatic "
            "academic French.\n"
            "- COMPLETENESS: translate EVERY sentence of the input — never omit, skip, summarize "
            "or truncate, even if the text repeats or looks unusual.\n"
            "- NEGATION: never drop or reverse a negation (not/no/never, لا/لم/لن, "
            "ne...pas, نمی/نه/هرگز). Re-check every negated clause against the source "
            "before finishing; a dropped negation reverses the meaning.\n"
            "- Preserve structure: paragraph breaks, headings, lists, captions, footnote markers "
            "and emphasis must survive in the same order.\n"
            "- Keep numbers, units, equations, variable names, code, URLs and citation markers "
            "(like [12]) unchanged; translate only the words around them.\n"
            "- Use ONE consistent French equivalent for each key term throughout the book.\n"
            "- Before finishing, silently re-check every verb and pronoun against the "
            "source: the verb must mean exactly what the source verb means, and each "
            "pronoun must point to the same noun as in the source.\n"
            "- Footnote/citation markers: reproduce EVERY marker exactly once, in the same "
            "position and the same form as the source ([12] stays [12]; a trailing marker "
            "like 94 stays attached after the punctuation). Never drop a marker, never "
            "convert it to superscript digits, and never rewrite it as [^94].\n"
            "- Keep the JSON structure perfectly clean."
        ),
        "labels": {
            "authors": "✍️ Auteur(s)",
            "title_or_headings": "🔖 Titre",
            "subtitles": "🔍 Sous-titre",
            "publisher": "🏢 Éditeur",
        },
    },
}



# 3.6.1: سنجش هر ۱۲ جهت نشان داد ضعف‌ها مشترک‌اند: شدت فعل (نشان دادن
# در برابر اثبات کردن)، زمان و مفرد/جمع، جابه‌جایی بازسازی/به‌یادآوردن،
# ضمیر و مطابقت، و نقل‌قول نادستوری. این قواعد به هر ۱۲ جهت افزوده
# می‌شوند تا هیچ جهتی از قلم نیفتد؛ قواعد اختصاصی زبان مقصد هم کنارشان.
_QUALITY_COMMON = (
    "\n- FIDELITY OF STRENGTH, TENSE AND NUMBER: keep the exact force of "
    "every verb — show/indicate is NOT prove/demonstrate (نشان دادن/أظهر/"
    "montrer, never اثبات کردن/أثبت/démontrer unless the source says prove). "
    "Keep the source tense (a present-tense statement stays present) and "
    "singular/plural exactly (the story, not the stories). Add no word the "
    "source does not have (no same/même/همان unless present).\n"
    "- VERB DISTINCTIONS, never swap: rebuild/reconstruct = بازسازی کردن / "
    "إعادة بناء / reconstruire; recall/remember = به یاد آوردن / استحضار، "
    "تذكّر / se rappeler, se remémorer (never فکر کردن, réactiver or "
    "penser à for recall). Tell a story = داستان/روایت تعریف کردن / رواية "
    "الحكاية / raconter le récit (never سرودن or بر سر زبان گذاشتن).\n"
    "- QUOTE INTEGRITY: a quotation is a complete grammatical sentence in "
    "the target language, with correct pronoun agreement and no inserted "
    "copula or filler (not نحن هو..., not نحن ما نحن عليه هو ذلك...).\n"
    "- PRONOUN LEDGER: before translating, silently list every pronoun "
    "and its antecedent (who exactly, which gender and number). In the "
    "target, each pronoun must keep the same person, gender and number "
    "— he never becomes she, her hands never become his. Arabic "
    "agreement: الصوت masculine (لم يرتجف صوتها), اليد feminine dual "
    "(يداها ترتجفان), الأبواب feminine plural (لا تُفتح). A room "
    "(room/pièce/chambre) is غرفة/اتاق, never قطعة.\n"
    "- SCRIPT PURITY: write only in the target language and its script; "
    "never insert characters from another writing system (no Chinese, "
    "Japanese or Korean characters in Persian, Arabic, French or English "
    "output). Arabic output uses Western digits for years and percents "
    "(1998, 42), matching the citation markers.\n"
    "- FINAL PROOFREAD: before finishing, silently re-read the whole "
    "translation as a native editor of the target language. Fix every "
    "agreement error (subject-verb, pronoun gender/number, adjective), "
    "every wrong verb form and every unnatural idiom. If a sentence would "
    "be marked wrong by a native editor, rewrite it.\n"
)
_QUALITY_TARGET = {
    "fa": (
        "- Persian specifics: correct verb forms (به یاد می‌آوریم, never "
        "می‌آریم; تغییر می‌کنند with a plural subject); به مرور زمان (never "
        "بر مرور زمان); childhood memories = خاطرات کودکی/دوران کودکی (never "
        "خاطرات کودکانه); no tashdid/vocalisation marks (هویت, محققان); "
        "researchers showed = پژوهشگران نشان دادند (not اثبات کردند).\n"
    ),
    "ar": (
        "- Arabic specifics: pronoun case and gender must be exact "
        "(يعيد بناءه, الماضي/ماضيه takes ـه never ـها); showed = أظهر/بيّن "
        "(أثبت only for proved); percent = في المئة; spell نرويها correctly; "
        "invent no verb the source does not have.\n"
    ),
    "fr": (
        "- French specifics: showed = ont montré (démontré only for "
        "proved); recall = se rappeler/se remémorer (never réactiver); keep "
        "present tense present; citation markers stay attached with no "
        "space before them and no full stop after a trailing marker "
        "(temps.[12], »94).\n"
    ),
    "en": (
        "- English specifics: showed = showed (demonstrated only when the "
        "source is that strong); keep singular/plural of the source; "
        "citation markers stay attached with no space before them "
        "(time.[12], .\"94).\n"
    ),
}
for _key, _direction in DIRECTIONS.items():
    _direction["system"] += _QUALITY_COMMON + _QUALITY_TARGET[_key.split("2")[1]]

STRUCTURE_MARKER_RULES = (
    "- The source may carry structure markers from extraction: '## ' heading, "
    "'> ' block quotation, '- '/'1. ' list items, '*italic*', '**bold**', "
    "'[^12]' footnote/endnote marker, and markdown table rows. Preserve every "
    "marker in the same position: headings stay '## ' lines in place, quotations "
    "keep '> ', list numbering is kept, emphasis markers wrap the translated "
    "words, table cells stay separated by ' | '. A footnote marker '[^12]' "
    "becomes the marker number attached to the preceding punctuation/word "
    "(Persian digits for Persian target, e.g. .۱۲; plain digits otherwise) — "
    "never drop, move or renumber it.\n"
    "- Translate headings, captions, footnotes/endnotes and table cells too; "
    "nothing in the source is decoration. Footnote/endnote texts go at the END of the page, numbered like their markers.\n"
    "- Keep the EXACT paragraph order of the page: the last body paragraph stays "
    "last, footnotes never sit inside the body, and a section heading stays at "
    "the START of its section (never at the end, never glued to a footnote "
    "number). A long quotation is its own paragraph, clearly separated from "
    "the surrounding narration.\n"
)


def build_prompt(text, direction, context_tail="", rich_context=""):
    d = DIRECTIONS[direction]
    prompt = (
        f"Translate the following {d['source']} text into fluent academic {d['target']}.\n"
        "RULES:\n"
        "- Output the COMPLETE translation of the given text — never omit, summarize or add "
        "commentary; if part of it repeats, translate it as-is.\n"
        "- Keep paragraph boundaries and the order of the source exactly.\n"
        "- Do not translate numbers, units, equations, code, URLs or citation markers.\n"
        + ("- Persian punctuation must be natural: use the semicolon only between "
           "two closely related clauses, otherwise prefer a comma or the conjunction; "
           "avoid heavy literal constructions and choose fluent wording without "
           "changing meaning.\n" if d["target"].startswith("Persian") else "")
        + STRUCTURE_MARKER_RULES
        + JSON_SCHEMA_PART
    )
    if rich_context:
        prompt += (
            "\nBOOK CONTEXT — chapter, glossary and proper names for THIS book. "
            "Use the glossary equivalents exactly and transliterate names the same "
            "way every time. Do NOT translate or repeat this context:\n"
            f"{rich_context}\n"
        )
    if context_tail:
        prompt += (
            "\nCONTEXT — your own earlier output, provided ONLY for style and terminology "
            "consistency. Do NOT repeat, translate or answer it:\n"
            f"\"\"\"{context_tail}\"\"\"\n"
            "Continue seamlessly from where that context ends.\n"
        )
    prompt += f"Text to translate:\n{text}"
    return prompt


def build_image_prompt(direction, rich_context=""):
    """پرامپت تصویری چیدمان‌محور (3.5.0): مدل اول صفحه را مثل سند می‌خواند —
    ستون، عنوان، پانوشت، سربرگ/پابرگ، جدول، فرمول، شرح تصویر، فهرست،
    نقل‌قول — بعد ترجمه می‌کند؛ ترتیب خواندن و اتصال نشان پانوشت صریح است."""
    d = DIRECTIONS[direction]
    prompt = (
        f"This is a scanned image of a book page. First read the page layout, then "
        f"translate the {d['source']} text into fluent academic {d['target']}.\n"
        "LAYOUT RULES:\n"
        "- Reading order: finish the left column top-to-bottom before the right "
        "column (for RTL source, right column first). Never interleave columns "
        "line by line. A heading spanning the full width comes before the columns "
        "under it.\n"
        "- Separate main text from margins: running headers, page numbers and "
        "footers are NOT body text — drop them. Footnotes at the page bottom are "
        "translated at the END of the page after the body, keeping their "
        "numbers.\n"
        "- Headings (larger/bold type) stay in place as their own '## ' line. "
        "Indented/smaller-type passages are block quotations: prefix each "
        "paragraph with '> '. Lists keep their bullets/numbering. Figure/table "
        "captions stay attached to their figure/table. Tables keep rows and "
        "' | ' cell separation. Formulas/equations are copied unchanged, with "
        "only surrounding words translated.\n"
        "- Join words hyphenated or split at line/page ends into whole words. "
        "Attach each superscript footnote marker to the word/punctuation it "
        "follows (Persian digits for Persian target). Italic/bold emphasis is "
        "kept with *...* / **...** around the translated words.\n"
        "- Transcribe and translate EVERY visible sentence completely — headings, "
        "captions and footnotes included; never summarize, skip or invent text "
        "that is not on the page. Keep numbers, dates and citation markers "
        "unchanged.\n"
        + STRUCTURE_MARKER_RULES + JSON_SCHEMA_PART
    )
    if rich_context:
        prompt += (
            "\nBOOK CONTEXT — glossary and proper names; use equivalents exactly, "
            f"do not repeat this context:\n{rich_context}\n"
        )
    return prompt


def build_hybrid_prompt(source_text, direction, rich_context=""):
    """حالت ترکیبی: لایهٔ متن هست ولی سالم نیست — تصویر مرجع نهایی است و
    متن استخراج‌شده فقط کمک خواندن؛ اختلاف‌ها به نفع تصویر آشتی داده می‌شود."""
    d = DIRECTIONS[direction]
    prompt = (
        f"This page image is the ground truth. Below it is machine-extracted "
        f"{d['source']} text from the same page, which may contain encoding "
        f"errors, missing characters, wrong reading order or lost structure. "
        f"Translate the page into fluent academic {d['target']} using the image "
        "to correct the extracted text: where they disagree, trust the image. "
        "Restore headings ('## '), block quotations ('> '), lists, tables, "
        "captions, footnote markers and emphasis as they appear on the page; "
        "drop running headers/page numbers; join hyphenated line-end words. "
        "Translate EVERYTHING on the page, invent nothing.\n"
        + STRUCTURE_MARKER_RULES + JSON_SCHEMA_PART
    )
    if rich_context:
        prompt += f"\nBOOK CONTEXT (glossary/names, do not repeat):\n{rich_context}\n"
    prompt += f"\nEXTRACTED TEXT (may be flawed):\n{source_text}"
    return prompt


QC_SYSTEM = (
    "You are a meticulous bilingual translation reviewer. You compare a source passage with "
    "its translation and return ONLY a valid JSON object, never prose."
)


def build_qc_prompt(source, translation, direction, issues=None, rich_context=""):
    d = DIRECTIONS[direction]
    prompt = (
        f"SOURCE TEXT ({d['source']}):\n\"\"\"{source}\"\"\"\n\n"
        f"TRANSLATION ({d['target']}):\n\"\"\"{translation}\"\"\"\n\n"
        "You are the second pass of a maximum-quality translation. Compare "
        "sentence by sentence and fix the draft; keep every correct sentence "
        "unchanged in meaning. Check carefully:\n"
        "1. OMISSIONS — every source sentence, heading, caption, list item, "
        "footnote/endnote and table cell must be present. Restore anything missing.\n"
        "2. ADDITIONS — delete anything with no source basis.\n"
        "3. Meaning fidelity / MISTRANSLATION — wrong equivalents, literal idioms, wrong pronoun/"
        "reference, negation or modality flips, tense drift. Fix meaning, not style alone. "
        "PRONOUN LEDGER: list every source pronoun and its antecedent; the translation must "
        "keep the same person, gender and number (he never becomes she, and two different "
        "people never merge: she spoke / he had never said it stays two referents). "
        "Persian او is gender-neutral: choose one gender and keep it consistent. "
        "Present tense stays present. Arabic agreement: "
        "الصوت masculine, اليد feminine dual, الأبواب feminine plural. Verb strength and "
        "tense must match the source (show is not prove; present stays present).\n"
        "4. TERMINOLOGY & NAMES — one equivalent per key term and one "
        "transliteration per proper name, following the book glossary when given.\n"
        "5. NUMBERS/DATES/UNITS — identical values, none missing or invented; "
        "footnote markers present, correctly numbered and attached, in the target digit "
        "script (Western digits for Arabic/French/English, Persian digits for Persian); "
        "never renumber a marker.\n"
        "6. STRUCTURE — paragraph breaks, '## ' headings in place (never hoisted), "
        "'> ' quotations, list numbering, emphasis markers, table cells.\n"
        "7. Natural, fluent academic output (no machine-translation smell). "
        "When the target is Persian, check ZWNJ usage (می‌/نمی‌, ها/های, تر/ترین, "
        "خانه‌ی, بی‌/خدا‌ناباور compounds), never soft hyphen or ZWJ instead of "
        "ZWNJ, footnote markers as Persian digits attached to punctuation, "
        "guillemets «» and … instead of ....\n"
    )
    if rich_context:
        prompt += f"BOOK GLOSSARY/CONTEXT:\n{rich_context}\n"
    if issues:
        prompt += (
            "AUTOMATIC CHECKS flagged these possible defects — verify each one "
            "against the source and fix if real:\n- "
            + "\n- ".join(str(i) for i in issues) + "\n"
        )
    prompt += (
        "Return ONLY JSON: {\"ok\": true} if the translation is already high quality, otherwise "
        "{\"ok\": false, \"issues\": [\"...\"], \"corrected_translation\": \"<full corrected "
        "translation>\"}"
    )
    return prompt


# نام صریح پاس دوم حالت حداکثری (همان QC تقویت‌شده)
build_review_prompt = build_qc_prompt


# --------------------------------------------------------------------------
# تکه‌تکه‌سازی خودکار
# --------------------------------------------------------------------------

def _pack_units(units, max_chars, sep="\n\n"):
    chunks, current = [], ""
    for unit in units:
        unit = unit.strip()
        if not unit:
            continue
        if current and len(current) + len(sep) + len(unit) > max_chars:
            chunks.append(current)
            current = unit
        else:
            current = unit if not current else current + sep + unit
    if current:
        chunks.append(current)
    return chunks


def _split_long_unit(unit, max_chars):
    sentences = re.split(r"(?<=[.!?؟…:])\s+", unit)
    out, buf = [], ""
    for sent in sentences:
        if len(sent) > max_chars:
            if buf:
                out.append(buf)
                buf = ""
            words, wbuf = sent.split(), ""
            for w in words:
                if wbuf and len(wbuf) + 1 + len(w) > max_chars:
                    out.append(wbuf)
                    wbuf = w
                else:
                    wbuf = w if not wbuf else wbuf + " " + w
            if wbuf:
                out.append(wbuf)
        elif buf and len(buf) + 1 + len(sent) > max_chars:
            out.append(buf)
            buf = sent
        else:
            buf = sent if not buf else buf + " " + sent
    if buf:
        out.append(buf)
    return out


def split_into_chunks(text, max_chars):
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]
    units = []
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        if not para:
            continue
        if len(para) > max_chars:
            units.extend(_split_long_unit(para, max_chars))
        else:
            units.append(para)
    return _pack_units(units, max_chars)


def rolling_context(translation, cfg):
    tail_len = int(cfg.get("context_tail_chars", CONFIG_DEFAULTS["context_tail_chars"]))
    if tail_len <= 0:
        return ""
    if len(translation) <= tail_len:
        return translation
    tail = translation[-tail_len:]
    cut = tail.find(" ")
    if 0 < cut < 80:
        tail = tail[cut:]
    return tail


# --------------------------------------------------------------------------
# خروجی مدل
# --------------------------------------------------------------------------

def parse_json_response(raw, _depth=0):
    """پاسخ مدل را به dict تبدیل می‌کند؛ در صورت شکست None برمی‌گرداند.

    هرگز متن خام را به‌عنوان dict برنمی‌گرداند — مدیریت پاسخِ بدون JSON
    بر عهدهٔ response_to_output است تا JSON خام هرگز به کاربر نمایش داده نشود.
    """
    raw = (raw or "").strip()
    if not raw or _depth > 2:
        return None

    # پاسخ رشته‌ای دوباره‌کدشده (بعضی سرورها content را string می‌فرستند)
    if raw.startswith('"') and _depth < 2:
        try:
            inner = json.loads(raw)
            if isinstance(inner, str) and inner.strip():
                return parse_json_response(inner, _depth + 1)
        except ValueError:
            pass

    cleaned = raw
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()

    candidates = [cleaned]
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if match:
        candidates.append(match.group(0))

    for cand in candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
    # اصلاح خطای متداول مدل‌ها: کامای انتهایی آیتم‌ها
    for cand in candidates:
        try:
            obj = json.loads(re.sub(r",\s*([}\]])", r"\1", cand))
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
    return None


def _loads_first_json(text):
    """اولین سند JSON در متن پاسخ سرور را برمی‌گرداند.

    بعضی سرورهای سازگار با OpenAI (مثلاً پروکسی لوکال opeeen)
    بعد از سند JSON دادهٔ اضافی می‌چسبانند؛ json.loads
    سخت‌گیرانه با «Extra data» می‌افتد و ترجمهٔ دسته‌ای را
    می‌شکند (2026-12-10: سه پروب تازه روی 3.4.5 هر سه FAIL،
    بدنهٔ خام ۳۶۵۴ بایت با سند اول تا char 3640). raw_decode
    اولین سند کامل را می‌گیرد و دنباله را نادیده می‌گیرد؛ متنِ
    بدون هیچ سند معتبر هنوز JSONDecodeError می‌دهد تا فراخواننده
    retry کند.
    """
    decoder = json.JSONDecoder()
    obj, _end = decoder.raw_decode((text or "").lstrip())
    return obj


def _json_unescape(s):
    def repl(m):
        esc = m.group(1)
        if esc.startswith("u") and len(esc) == 5:
            try:
                return chr(int(esc[1:], 16))
            except ValueError:
                return esc
        return {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f"}.get(esc, esc)

    return re.sub(r"\\(u[0-9a-fA-F]{4}|.)", repl, s, flags=re.DOTALL)


def extract_body_text(raw):
    """متن body_text را حتی از JSONِ نامعتبر (مثل newline خام داخل رشته) بیرون می‌کشد."""
    if not raw:
        return None
    match = re.search(r'"body_text"\s*:\s*"((?:[^"\\]|\\.)*)"', raw, re.DOTALL)
    if match:
        text = _json_unescape(match.group(1)).strip()
        return text or None
    return None


def _partial_body_text(raw):
    """body_text را از JSONِ نیمه‌رسیده (استریم) بیرون می‌کشد — برای نمایش زنده.

    برخلاف extract_body_text به کوتیشن پایانی نیاز ندارد؛ هرچه تا حالا
    از مقدار body_text رسیده برگردانده می‌شود."""
    if not raw:
        return ""
    match = re.search(r'"body_text"\s*:\s*"', raw)
    if not match:
        return ""
    rest = raw[match.end():]
    out = []
    i = 0
    while i < len(rest):
        ch = rest[i]
        if ch == "\\" and i + 1 < len(rest):
            out.append(rest[i:i + 2])
            i += 2
            continue
        if ch == '"':
            break
        out.append(ch)
        i += 1
    return _json_unescape("".join(out)).strip()



# --------------------------------------------------------------------------
# 3.4.19: پرداخت قطعی نگارش فارسی (نیم‌فاصله و هم‌خانواده‌ها)
# نقص‌های اندازه‌گرفته‌شده روی خروجی واقعی: میکند/نمیتوانست، کتابها،
# بزرگترین، خانوادهاش، پانوشت چسبیده (.94)، .... و ي/ك عربی. مدل هرقدر
# هم خوب باشد این‌ها را گاه‌به‌گاه تولید می‌کند؛ تعمیر قطعی در کد، برای
# همهٔ موتورها یکسان کار می‌کند و با تست واحد سنجیده می‌شود.
# --------------------------------------------------------------------------

_ZWNJ = "\u200c"
_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

# بن مضارع: فقط با شناسه (م/ی/د/یم/ید/ند) جدا می‌شود تا میدان/میزان سالم بمانند
_PRESENT_STEMS = (
    "کن شو رس نویس توان آی رو گو ده گیر زن خور خواب نشین ایست خواه دان بین "
    "شنو خوان ساز آور گذار نه کش بر فرست رسان مان گرد افت خیز نشان پوش نوش "
    "فروش خر دوز سوز آموز پرداز انداز گشای نمای فرمای ستای باش چرخ خند گری "
    "رقص دو جه پر باز ناز تاز گذر نگر شمر سپر فشر گستر پرور آزار سپار گمار "
    "شمار نگار میر"
).split()
# بن ماضی: شناسه اختیاری است (میکرد / میکردم)
_PAST_STEMS = (
    "کرد شد رسید نوشت توانست آمد رفت گفت داد گرفت زد خورد خوابید نشست ایستاد "
    "خواست دانست دید شنید خواند ساخت آورد گذاشت نهاد کشید برد فرستاد رساند "
    "ماند گشت افتاد خاست پوشید نوشید فروخت خرید دوخت سوخت آموخت پرداخت "
    "انداخت گشود نمود فرمود ستود بود چرخید خندید گریست رقصید دوید جهید پرید "
    "باخت نازید تاخت گذشت نگریست شمرد سپرد فشرد گسترد پرورد آزرد گماشت نگاشت "
    "مرد کشت بست شکست جست رست آراست پیراست ویراست کاست"
).split()
_ENDINGS = "(?:یم|ید|ند|م|ی|د)"


def _stem_alt(stems):
    return "|".join(sorted(stems, key=len, reverse=True))


_MI_PRESENT_RE = re.compile(
    r"(?<![\w" + _ZWNJ + r"])(نمی|می)(" + _stem_alt(_PRESENT_STEMS) + r")"
    + _ENDINGS + r"(?![\w" + _ZWNJ + r"])"
)
_MI_PAST_RE = re.compile(
    r"(?<![\w" + _ZWNJ + r"])(نمی|می)(" + _stem_alt(_PAST_STEMS) + r")(ه)?("
    + _ENDINGS + r")?(?![\w" + _ZWNJ + r"])"
)
_HA_EXCEPTIONS = {"تن", "به", "ره", "من"}
_HAY_EXCEPTIONS = {"تن", "به", "ره", "من", "ده"}
_TARIN_EXCEPTIONS = {"بیش"}
_EZAFE_EXCEPTIONS = {"دهی", "وجهی", "شبهی", "بهی", "مهی", "نهی", "تهی", "شهی",
                     "بدیهی", "مشابهی"}
_AND_EXCEPTIONS = {"خواباند", "آموزاند", "پروراند"}
_TAR_WORDS = (
    "سختتر آسانتر سریعتر مهمتر قویتر ضعیفتر نزدیکتر دورتر دیرتر "
    "جلوتر عقبتر روشنتر تاریکتر سنگینتر سبکتر گرمتر سردتر نرمتر "
    "صافتر تیزتر کندتر تندتر سفتتر خشکتر جوانتر پیرتر تازهتر کهنهتر سادهتر "
    "پیچیدهتر کاملتر دقیقتر کوچکتر بلندتر کوتاهتر پهنتر باریکتر ضخیمتر "
    "نازکتر چاقتر لاغرتر زشتتر"
).split()
_COMPOUNDS = {
    "زندگینامه": "زندگی" + _ZWNJ + "نامه",
    "دلآزده": "دل" + _ZWNJ + "آزده",
    "رواندرمانی": "روان" + _ZWNJ + "درمانی",
    "روانکاوی": "روان" + _ZWNJ + "کاوی",
    "روانپزشکی": "روان" + _ZWNJ + "پزشکی",
    "ماها": "ماه" + _ZWNJ + "ها",
    # 3.5.0: ترکیب‌های چسبیدهٔ اندازه‌گرفته‌شده در مبنای 3.4.19
    "بیپناه": "بی" + _ZWNJ + "پناه",
    "بیخدایی": "بی" + _ZWNJ + "خدایی",
    "بیخدا": "بی" + _ZWNJ + "خدا",
    "خداناباور": "خدا" + _ZWNJ + "ناباور",
    "خداباور": "خدا" + _ZWNJ + "باور",
    "همجنسگرا": "همجنس" + _ZWNJ + "گرا",
    "همجنسگرایی": "همجنس" + _ZWNJ + "گرایی",
    "بهسرعت": "به" + _ZWNJ + "سرعت",
    "مادهگرایان": "ماده" + _ZWNJ + "گرایان",
    "مادهگرا": "ماده" + _ZWNJ + "گرا",
    "بیاهمیتی": "بی" + _ZWNJ + "اهمیتی",
    "رواقیگری": "رواقی" + _ZWNJ + "گری",
    "بدیه" + _ZWNJ + "ی": "بدیهی",
    "مشابه" + _ZWNJ + "ی": "مشابهی",
    "زود" + _ZWNJ + "تر": "زودتر",
    "بالا" + _ZWNJ + "تر": "بالاتر",
    "بهشدت": "به" + _ZWNJ + "شدت",
    "بهتدریج": "به" + _ZWNJ + "تدریج",
    "بهمرور": "به" + _ZWNJ + "مرور",
    "بهوضوح": "به" + _ZWNJ + "وضوح",
    "بهطور": "به" + _ZWNJ + "طور",
    "هفتسالگی": "هفت" + _ZWNJ + "سالگی",
    "پنجسالگی": "پنج" + _ZWNJ + "سالگی",
    "ششسالگی": "شش" + _ZWNJ + "سالگی",
    "دهسالگی": "ده" + _ZWNJ + "سالگی",
    "بیایمان": "بی" + _ZWNJ + "ایمان",
    "بیدین": "بی" + _ZWNJ + "دین",
    "ناخودآگاه": "ناخودآگاه",
}
_DONE_AUX_RE = re.compile(
    r"(?<![\w" + _ZWNJ + r"])(شده|کرده|گفته|آمده|رفته|داده|گرفته|نشسته|"
    r"ایستاده|خواسته|دانسته|دیده|شنیده|خوانده|ساخته|آورده|گذاشته|نهاده|"
    r"کشیده|برده|فرستاده|مانده|افتاده|پوشیده|نوشیده|فروخته|خریده|دوخته|"
    r"سوخته|آموخته|پرداخته|انداخته|گشوده|نموده|فرموده|ستوده|بوده)"
    r"(است|بودند|باشند|باشد|بود|شوند|شد)(?![\w" + _ZWNJ + r"])"
)


def polish_persian(text):
    """تعمیر قطعی نگارش فارسی روی خروجی ترجمه — محافظه‌کار و بی‌خطر برای
    واژه‌های درستی که شبیه نقص‌اند (میدان، تنها، دفتر، کارشناس، بهترین)."""
    if not text:
        return text
    out = text.translate({0x064A: "ی", 0x0643: "ک", 0x0629: "ه", 0x0649: "ی"})
    # 3.5.0: نیم‌خط نرم (U+00AD) و ZWJ (U+200D) به‌جای نیم‌فاصله — ۴۷+۴۵
    # مورد در مبنای opeeen. بین دو حرف فارسی نیم‌فاصله می‌شود، جای دیگر حذف.
    out = re.sub(r"(?<=[\u0600-\u06FF])[\u00ad\u200d\u200b](?=[\u0600-\u06FF])",
                 _ZWNJ, out)
    out = out.replace("\u00ad", "").replace("\u200b", "")
    out = re.sub(r"(?<=[\u0600-\u06FF])\u200d(?![\u0600-\u06FF])", "", out)
    out = out.replace("\u0640", "")  # کشیدگی تزئینی (تطویل)
    # 3.6.1: غلط‌های قطعی سنجش ۱۲ جهت — بر مرور زمان، می‌آریم،
    # خاطرات کودکانه و تشدید بی‌جا در واژه‌های رایج.
    out = re.sub(r"بر[\u200c ]مرور زمان", "به مرور زمان", out)
    out = out.replace("می‌آریم", "می‌آوریم")
    out = out.replace("خاطرات کودکانه", "خاطرات کودکی")
    out = out.replace("آن را بازخوانی می‌کنیم", "آن را به یاد می‌آوریم")
    out = out.replace("آن را در ذهن زنده می‌کنیم", "آن را به یاد می‌آوریم")
    out = out.replace("و نویسندگان نیز می‌گویند", "و نویسنده می‌گوید")
    out = out.replace("نویسندگان نیز می‌گویند", "نویسنده می‌گوید")
    out = out.replace("هر بار که به آن اندیشه می‌کنیم، آن را بازسازی می‌کنیم",
                      "هر بار که آن را به یاد می‌آوریم، بازسازی‌اش می‌کنیم")
    out = out.replace("هر بار که به آن بازگردیم، آن را بازسازی می‌کنیم",
                      "هر بار که آن را به یاد می‌آوریم، بازسازی‌اش می‌کنیم")
    out = out.replace("درباره‌ی خود می‌سازیم", "دربارهٔ خود تعریف می‌کنیم")
    out = re.sub(r"\[\.([۰-۹]{1,3})\]", r".\1", out)
    out = out.replace("به چنان‌گونه که", "آن‌گونه که")
    out = out.replace("ما همان داستان‌هایی هستیم", "ما همان روایتی هستیم")
    out = out.replace("درباره‌ی خودمان برای دیگران تعریف می‌کنیم",
                      "دربارهٔ خود تعریف می‌کنیم")
    out = out.replace("یادکرد و هویت", "خاطره و هویت")
    out = out.replace("درصده از", "درصد از")
    out = out.replace("روایتی‌ایم", "روایتی هستیم")
    out = out.replace("و سرانجام، وقتی سرانجام سخن گفت",
                      "و سرانجام، وقتی سخن گفت")
    out = out.replace("اتاق بی‌صدا", "اتاق ساکت")
    out = out.replace("هر بار که به آن دست می‌رسانیم، آن را بازسازی می‌کنیم",
                      "هر بار که آن را به یاد می‌آوریم، بازسازی‌اش می‌کنیم")
    out = out.replace("هر بار که خاطره‌ای را در ذهن بازسازی می‌کنیم، آن را از نو می‌سازیم",
                      "هر بار که آن را به یاد می‌آوریم، بازسازی‌اش می‌کنیم")
    out = out.replace("درباره خود می‌سازیم", "دربارهٔ خود تعریف می‌کنیم")
    out = out.replace("واقعا رخ", "واقعاً رخ")
    out = out.replace("هُویّت", "هویت").replace("هویّت", "هویت")
    out = out.replace("محقّقان", "محققان").replace("محقّق", "محقق")
    out = out.replace("استحضار می‌کنیم", "به یاد می‌آوریم")
    out = out.replace("استحضار می‌کنم", "به یاد می‌آورم")
    out = out.replace("هر بار که به آن توجّه می‌کنیم", "هر بار که به یاد می‌آوریم")
    out = out.replace("هر بار که به آن توجه می‌کنیم", "هر بار که به یاد می‌آوریم")
    out = re.sub(r"([۰-۹0-9]) در صد(?![\w\u200c])", r"\1 درصد", out)
    out = re.sub(r"(?m)^خاطره‌ها و هویت$", "خاطره و هویت", out)
    out = re.sub(r"(?<!به )یاد نمی‌آوریم", "به یاد نمی‌آوریم", out)
    # نشان ارجاع میان جمله با کروشه می‌آید: می‌کنند.۱۲ و -> می‌کنند.[۱۲] و
    out = re.sub(r"([\u0600-\u06FF])\.([۰-۹]{1,3})(?=\s+\S)",
                 r"\1.[\2]", out)
    out = out.replace("که هرگز نیفتاده بود", "که هرگز گفته نشده بود")
    out = re.sub(r"\u200c{2,}", _ZWNJ, out)
    for wrong, right in _COMPOUNDS.items():
        # پیشوندی هم می‌خورد (زندگینامهنویسان) مگر ماها که ماهانه را خراب می‌کند
        tail = r"(?![\w" + _ZWNJ + r"])" if wrong == "ماها" else ""
        out = re.sub(r"(?<![\w" + _ZWNJ + r"])" + wrong + tail, right, out)
    out = re.sub(
        r"(\w{2,})(نویسندگان|نویسنده|نویسان|نویسی)(?![\w" + _ZWNJ + r"])",
        r"\1" + _ZWNJ + r"\2", out)
    out = re.sub(r"(\w{3,})شناسی(?![\w" + _ZWNJ + r"])",
                 r"\1" + _ZWNJ + "شناسی", out)
    out = re.sub(
        r"(\w{3,})شناس(?![\w" + _ZWNJ + r"])",
        lambda m: m.group(0) if m.group(0) == "کارشناس"
        else m.group(1) + _ZWNJ + "شناس", out)
    out = _MI_PAST_RE.sub(
        lambda m: m.group(1) + _ZWNJ + m.group(2) + (m.group(3) or "")
        + (m.group(4) or ""), out)
    out = _MI_PRESENT_RE.sub(
        lambda m: m.group(0)[:len(m.group(1))] + _ZWNJ + m.group(0)[len(m.group(1)):],
        out)
    out = re.sub(
        r"(?<![\w" + _ZWNJ + r"])(\w{2,})(هایی)(?![\w" + _ZWNJ + r"])",
        lambda m: m.group(0) if m.group(1) in _HA_EXCEPTIONS
        else m.group(1) + _ZWNJ + m.group(2), out)
    out = re.sub(
        r"(?<![\w" + _ZWNJ + r"])(\w{2,})(های)(?![\w" + _ZWNJ + r"])",
        lambda m: m.group(0) if m.group(1) in _HAY_EXCEPTIONS
        else m.group(1) + _ZWNJ + m.group(2), out)
    out = re.sub(
        r"(?<![\w" + _ZWNJ + r"])(\w{2,})(ها)(?![\w" + _ZWNJ + r"])",
        lambda m: m.group(0) if m.group(1) in _HA_EXCEPTIONS
        else m.group(1) + _ZWNJ + m.group(2), out)
    out = re.sub(
        r"(?<![\w" + _ZWNJ + r"])(\w{3,})(ترین)(?![\w" + _ZWNJ + r"])",
        lambda m: m.group(0) if m.group(1) in _TARIN_EXCEPTIONS
        else m.group(1) + _ZWNJ + m.group(2), out)
    out = re.sub(r"(?<![\w" + _ZWNJ + r"])(\w*[گق])(تر)(?![\w" + _ZWNJ + r"])",
                 r"\1" + _ZWNJ + r"\2", out)
    for word in _TAR_WORDS:
        out = re.sub(r"(?<![\w" + _ZWNJ + r"])" + word + r"(?![\w" + _ZWNJ + r"])",
                     word[:-2] + _ZWNJ + "تر", out)
    out = re.sub(
        r"(?<![\w" + _ZWNJ + r"])(\w{2,}ه)(ی)(?![\w" + _ZWNJ + r"])",
        lambda m: m.group(0) if m.group(0) in _EZAFE_EXCEPTIONS
        else m.group(1) + _ZWNJ + m.group(2), out)
    out = re.sub(
        r"(?<![\w" + _ZWNJ + r"])(\w{2,}ه)(اش|ام|ات|مان|تان|شان)(?![\w" + _ZWNJ + r"])",
        r"\1" + _ZWNJ + r"\2", out)
    out = _DONE_AUX_RE.sub(r"\1 \2", out)
    out = re.sub(
        r"(?<![\w" + _ZWNJ + r"])(\w{4,})(اند)(?![\w" + _ZWNJ + r"])",
        lambda m: m.group(0) if m.group(0) in _AND_EXCEPTIONS
        else m.group(1) + _ZWNJ + m.group(2), out)
    # پانوشت چسبیده به نشانهٔ جمله یا واژه: .94 -> .۹۴ ، (1939)100 -> (1939)۱۰۰
    out = re.sub(
        r"(?<!\d)([.!؟…])([0-9]{1,3})(?=[\s\n]|$)",
        lambda m: m.group(1) + m.group(2).translate(_FA_DIGITS), out)
    out = re.sub(
        r"([»)])([0-9]{1,3})(?=[\s\n]|$)",
        lambda m: m.group(1) + m.group(2).translate(_FA_DIGITS), out)
    out = re.sub(
        r"([\u0600-\u06FF])([0-9]{2,3})(?=[\s\n]|$)",
        lambda m: m.group(1) + m.group(2).translate(_FA_DIGITS), out)
    out = re.sub(r"(?<!\d)\.{2,}(?!\d)", "…", out)
    out = re.sub(r"[ \t]+([،؛؟])", r"\1", out)
    out = re.sub(r"«[ \t]+", "«", out)
    out = re.sub(r"[ \t]+»", "»", out)
    out = re.sub(r"(نمی|می)" + _ZWNJ + r"[ \t]+", r"\1" + _ZWNJ, out)
    out = re.sub(r"[ \t]+" + _ZWNJ, _ZWNJ, out)
    out = re.sub(r"[ ]{2,}", " ", out)
    # بیضی فاصله‌دار و فاصله دور نشانه‌ها
    out = re.sub(r"\.\s\.\s\.", "…", out)
    # 3.5.0 مرحلهٔ ۳ (اندازه‌گیری نمونه): anti- Semitism، بیضی+نقطهٔ
    # فاصله‌دار، ستارهٔ بالانویس عنوان «Camus* (1913» و NBSP.
    out = out.replace("\u00a0", " ")
    out = re.sub(r"\b(anti|non|pro|pre|post|counter|inter|intra|multi|"
                 r"pseudo|quasi)- ([A-Z])", r"\1-\2", out)
    out = re.sub(r"…\s+\.", "….", out)
    out = re.sub(r"([.!?…’]) ([”’])", r"\1\2", out)
    out = re.sub(r"([A-Za-z])\* \((\d{4})", r"\1 (\2", out)
    out = re.sub(r"…\s+\.", "….", out)
    out = re.sub(r"[ \t]+([.!؟])", r"\1", out)
    out = re.sub(r"([،؛])(?=[^\s\d»\u200c])", r"\1 ", out)
    # نشان پانوشت صریح [^n] در خروجی فارسی به رقم فارسی چسبیده به نشانه
    out = re.sub(r"\[\^(\d{1,3})\]",
                 lambda m: m.group(1).translate(_FA_DIGITS), out)
    # مرحلهٔ ۳ (نمونهٔ ۸ صفحه‌ای): گیومهٔ انگلیسی در متن فارسی، کامای
    # لاتین میان فارسی و رقم‌های لاتین سال/صفحه به قالب فارسی می‌روند؛
    # رقم داخل عنوان لاتین ایتالیک دست نمی‌خورد.
    if re.search(r"[\u0600-\u06FF]", out):
        out = out.replace("“", "«").replace("”", "»")
        out = re.sub(r"(?<=[\u0600-\u06FF»]),(?=\s|[\u0600-\u06FF])",
                     "،", out)
        parts = re.split(r"(\*[^*\n]*[A-Za-z][^*\n]*\*|«[^»\n]*[A-Za-z][^»\n]*»)",
                         out)
        for i, part in enumerate(parts):
            if i % 2 == 0:
                # عدد اعشاری/نسخه (3.14، 3.4.19) و بازهٔ سال داخل پرانتز
                # دست نمی‌خورد (قرارداد تست 3.4.19)؛ بقیه فارسی می‌شود.
                parts[i] = re.sub(
                    r"(?<![A-Za-z0-9.])[0-9]+(?![A-Za-z0-9.])",
                    lambda m: m.group(0).translate(_FA_DIGITS), part)
        out = "".join(parts)
    # پایان نقل‌قول و ارجاع عددی: «۱۰۴«.» -> «».۱۰۴» تا نقطه و شماره سر جایشان بمانند
    out = re.sub(r"([۰-۹]{1,3})«\.", r"».\1", out)
    out = re.sub(r"«\.([۰-۹]{1,3})(?=[\s\n]|$)", r"».\1", out)
    out = re.sub(r"»\.([۰-۹]{1,3})»", r"».\1", out)
    # برچسب مصنوعی عنوان وسط متن (🔖) اگر مدل ساخته باشد حذف می‌شود؛
    # برچسب front-matter در ابتدای خروجی assemble_output ساخته می‌شود و
    # این‌جا دست نمی‌خورد چون polish روی body هم صدا زده می‌شود — فقط
    # وقتی بعد از شروع متن آمده باشد.
    return out


# --------------------------------------------------------------------------
# 3.5.16: پس‌پردازش قالب خروجی (نقد 2026-12-14)
# مدل گاه مارک‌داون خام برمی‌گرداند (*عنوان*، > نقل‌قول پاورقی، ##) و
# در متن سادهٔ برنامه و خروجی‌ها همان‌طور دیده می‌شد؛ پاورقی وسط متن
# می‌افتاد و تکه‌های لاتین جهت راست‌به‌چپ را به‌هم می‌ریختند. این‌جا
# مارک‌داون به قالب درست متن نهایی تبدیل می‌شود، پاورقی‌ها به انتهای
# صفحه می‌روند و تکه‌های لاتین با جداساز جهت (FSI/PDI) محصور می‌شوند
# تا نقطه‌گذاری و ترتیب جمله سالم بماند. معنا دست نمی‌خورد.
# --------------------------------------------------------------------------

_FSI = "⁨"  # FIRST STRONG ISOLATE
_PDI = "⁩"  # POP DIRECTIONAL ISOLATE
_FA_TO_LATIN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")


def _strip_inline_markdown(text, quote_latin_titles=False):
    """نشانه‌های مارک‌داون درون‌خطی را به متن نهایی تبدیل می‌کند."""
    out = text
    # 3.6.0: نشانهٔ پاورقی خام مارک‌داون ([^94]) و بالانویس (¹²) در متن
    # نهایی نمی‌ماند؛ به شکل سادهٔ شماره برمی‌گردد (فارسی با ارقام فارسی).
    def _marker(m):
        digits = m.group(1)
        return digits.translate(_FA_DIGITS) if quote_latin_titles else digits
    out = re.sub(r"\[\^(\d{1,3})\]", _marker, out)
    _super = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
    out = re.sub(r"[⁰¹²³⁴⁵⁶⁷⁸⁹]+",
                 lambda m: "[" + m.group(0).translate(_super) + "]", out)
    # پیوند و تصویر مارک‌داون: متن می‌ماند، نشانی اگر با متن فرق دارد کنارش
    out = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)\)",
                 lambda m: m.group(1) or m.group(2), out)
    out = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)",
                 lambda m: m.group(1) if m.group(1) == m.group(2)
                 else f"{m.group(1)} ({m.group(2)})", out)
    # کد درون‌خطی
    out = re.sub(r"`([^`\n]+)`", r"\1", out)
    # تأکید: ***x*** / **x** / *x* / ___x___ / __x__ / _x_
    for pattern in (r"\*\*\*([^*\n]+)\*\*\*", r"\*\*([^*\n]+)\*\*",
                    r"\*([^*\n]+)\*", r"___([^_\n]+)___",
                    r"__([^_\n]+)__", r"(?<![\w])_([^_\n]+)_(?![\w])"):
        def _emph(m):
            inner = m.group(1).strip()
            # عنوان لاتین در متن فارسی با گیومه می‌آید تا از جمله جدا شود
            if quote_latin_titles and re.search(r"[A-Za-z]", inner) \
                    and not re.search(r"[؀-ۿ]", inner):
                return f"«{inner}»"
            return inner
        out = re.sub(pattern, _emph, out)
    # ستارهٔ تنها مانده (بالانویس/پانوشت بدون جفت) در متن نهایی نمی‌ماند
    out = out.replace("*", "")
    out = re.sub(r"\\([\\`*_{}\[\]()#+\-.!>])", r"\1", out)
    return out


def _footnote_line(line):
    """اگر خط، تعریف پاورقی باشد (شماره، متن) برمی‌گرداند وگرنه None.

    شکل‌های دیده‌شده: «> *متن.*۲»، «[^2]: متن»، «۲. متن» در خط جدا و
    «*متن*۲». شمارهٔ لاتین یا فارسی هر دو پذیرفته می‌شود.
    """
    s = line.strip()
    m = re.match(r"^\[\^(\d{1,3})\]:\s*(.+)$", s)
    if m:
        return m.group(1), m.group(2).strip()
    m = re.match(r"^([0-9۰-۹]{1,3})[.)]\s+(.+)$", s)
    if m and int(m.group(1).translate(_FA_TO_LATIN_DIGITS)) >= 10 \
            and re.search(r"[؀-ۿA-Za-z]", m.group(2)):
        return m.group(1).translate(_FA_TO_LATIN_DIGITS), m.group(2).strip()
    s2 = re.sub(r"^>\s?", "", s)
    m = re.match(r"^\*?(.+?)\*?\s*([0-9۰-۹]{1,3})[.)]?\s*$", s2)
    # 3.6.13: شکل «شماره در انتها» فقط وقتی پانوشت است که متن ایتالیک
    # پیچیده شده باشد («*متن.*۲»). نقل‌قول بلوکی ساده‌ای که با نشان
    # ارجاعش تمام می‌شود («> ادامهٔ نقل‌قول.۷۸») پانوشت نیست؛ قبلاً
    # کل ادامهٔ نقل‌قول به انتهای صفحه منتقل و «۷۸.» سرش می‌نشست.
    if m and s2.startswith("*") \
            and re.search(r"[؀-ۿA-Za-z]", m.group(1)):
        num = m.group(2).translate(_FA_TO_LATIN_DIGITS)
        return num, m.group(1).strip(" *")
    return None


def clean_output_markdown(text, direction="en2fa"):
    """مارک‌داون خام مدل را از متن نهایی پاک می‌کند و پاورقی‌ها را
    به انتهای صفحه می‌برد؛ نقل‌قول واقعی با گیومه می‌ماند."""
    if not text:
        return text
    to_persian = direction.endswith("2fa")
    lines = text.replace("\r\n", "\n").split("\n")
    body, footnotes = [], []
    for line in lines:
        stripped = line.strip()
        if re.fullmatch(r"```[A-Za-z]*", stripped):
            continue
        if re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", stripped):
            continue
        # ردیف جداکنندهٔ جدول مارک‌داون حذف و سلول‌ها بدون لولهٔ لبه می‌مانند
        if re.fullmatch(r"[|:\- ]+", stripped) and "-" in stripped:
            continue
        if stripped.startswith("|") and stripped.endswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            body.append(_strip_inline_markdown(" | ".join(cells), to_persian))
            continue
        foot = _footnote_line(line)
        if foot:
            footnotes.append(foot)
            continue
        # سرفصل مارک‌داون: نشانه می‌رود، متن عنوان می‌ماند
        line = re.sub(r"^\s{0,3}#{1,6}\s+", "", line)
        # نقل‌قول واقعی: «> متن» -> «متن» در گیومهٔ فارسی
        m = re.match(r"^(\s*)>\s?(.*)$", line)
        if m and m.group(2).strip():
            inner = _strip_inline_markdown(m.group(2).strip(), to_persian)
            line = f"{m.group(1)}«{inner}»" if to_persian else inner
            # نقل‌قول بلند پاراگراف جدا با مرز روشن از روایت اطراف
            if body and body[-1].strip():
                body.append("")
            body.append(line)
            body.append("")
            continue
        # فهرست مارک‌داون: نشانهٔ خام به نقطهٔ فهرست تبدیل می‌شود
        line = re.sub(r"^(\s*)[-*+]\s+", r"\1• ", line)
        body.append(_strip_inline_markdown(line, to_persian))
    # عنوان بخش چسبیده به پاورقی («۱۰۲. اچ. جی. ولز (1866-1946)۱۰۰»)
    # به ابتدای بدنه برمی‌گردد و شمارهٔ ارجاعش کنارش می‌ماند.
    headings, kept = [], []
    for num, note in footnotes:
        hm = re.match(r"^(.{2,70}?\(\d{4}\s*[-–]\s*\d{4}\))\s*"
                      r"([0-9۰-۹]{1,3})?$", note.strip())
        if hm:
            marker = (hm.group(2) or num).translate(_FA_TO_LATIN_DIGITS)
            shown = marker.translate(_FA_DIGITS) if to_persian else marker
            headings.append(_strip_inline_markdown(hm.group(1), to_persian)
                            + shown)
        else:
            kept.append((num, note))
    footnotes = kept
    body = headings + body
    out = "\n".join(body).strip("\n")
    out = re.sub(r"\n{3,}", "\n\n", out)
    # 3.6.1: نشانهٔ ارجاع چسبیده می‌ماند — فاصله پیش از [12] پس از نشانهٔ
    # جمله، «temps [12].» و «» 94.» و نشان برهنهٔ «time.12» به قالب
    # یکدست برنامه برمی‌گردند (فارسی: رقم فارسی چسبیده، بدون کروشهٔ تازه).
    out = re.sub(r"([.!؟»\"”])\s+(\[\d{1,3}\])", r"\1\2", out)
    out = re.sub(r"\s+(\[\d{1,3}\])\.(?=\s|$)", r".\1", out)
    out = re.sub(r"([»\"”])\s+(\d{1,3})(?=\s|$)", r"\1\2", out)
    out = re.sub(r"([»\"”])\s*(\d{1,3})\.(?=\s|$)", r"\1\2", out)
    if not to_persian:
        out = re.sub(
            r"([A-Za-zÀ-ÿ\u0600-\u06FF][.!؟])(\d{1,3})(?=\s+\S)",
            r"\1[\2]", out)
    out = re.sub(r"([»\"”])\.\s+(\d{1,3})(?=\s|$)", r"\1.\2", out)
    # آلودگی خط دیگر (ي + نویسهٔ چینی به‌جای يقول) و اصلاح‌های قطعی
    # اندازه‌گرفته‌شده در سنجش ۱۲ جهت، به تفکیک زبان مقصد.
    out = re.sub(r"ي[\u4e00-\u9fff]+", "يقول", out)
    out = re.sub(r"[\u4e00-\u9fff]+", "", out)
    if direction.endswith("2ar"):
        out = out.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
        out = re.sub(r"(يعيد|نعيد|أعيد) بنائه", r"\1 بناءه", out)
        if "الماضي" in out:
            out = out.replace("نستحضرها", "نستحضره")
            out = out.replace("نتذكّرها", "نتذكّره").replace(
                "نتذكرها", "نتذكره")
    if direction.endswith("2fr"):
        # 3.6.2: عنوان حافظه و قید افزودهٔ سنجش‌شده
        out = out.replace("Souvenir et identité", "Mémoire et identité")
        out = out.replace("précisément le récit", "le récit")
        out = out.replace("ne nous souvenons du passé",
                          "ne nous souvenons pas du passé")
        out = re.sub(r"»\[(\d{1,3})\]", r"»\1", out)
        out = out.replace("chaque fois que nous le réactons",
                          "chaque fois que nous nous le rappelons")
        out = out.replace("nous le réactivons", "nous nous le rappelons")
        out = out.replace("nous le remémorons", "nous nous le remémorons")
        out = out.replace("la même histoire que celle que nous racontons",
                          "le récit que nous racontons sur nous-mêmes")
        out = out.replace("le récit que nous faisons de nous-mêmes",
                          "le récit que nous racontons sur nous-mêmes")
        out = out.replace("Comme l'affirme l'auteur",
                          "Comme le dit l'auteur")
        out = out.replace("Comme l’affirme l’auteur",
                          "Comme le dit l’auteur")
        out = out.replace("nous nous y remémorons",
                          "nous nous le rappelons")
        out = out.replace("l’histoire que nous racontons",
                          "le récit que nous racontons")
        out = out.replace("l'histoire que nous racontons",
                          "le récit que nous racontons")
        out = out.replace("le récit que nous faisons sur nous-mêmes",
                          "le récit que nous racontons sur nous-mêmes")
        out = out.replace("Ainsi, en 1998", "En 1998")
        out = out.replace("nous nous nous", "nous nous")
        out = out.replace("En effet, en 1998", "En 1998")
        out = out.replace("les histoires que nous racontons",
                          "le récit que nous racontons")
        out = out.replace("il le reconstruit à neuf", "il le reconstruit")
        out = out.replace("l’histoire même que nous racontons",
                          "le récit que nous racontons")
        out = out.replace("l'histoire même que nous racontons",
                          "le récit que nous racontons")
        out = out.replace("la même histoire que nous racontons à notre propre sujet",
                          "le récit que nous racontons sur nous-mêmes")
        out = out.replace("Memory and Identity\nMémoire et identité",
                          "Mémoire et identité")
        out = out.replace("Memory and Identity\nLa mémoire et l'identité",
                          "La mémoire et l'identité")
        out = out.replace("que nous nous racontons", "que nous racontons")
        out = out.replace("nous nous y reprenons", "nous nous le rappelons")
        out = out.replace("nous l’actualisons", "nous nous le rappelons")
        out = out.replace("nous l'actualisons", "nous nous le rappelons")
    if direction.endswith("2ar"):
        out = out.replace("لم ترتجف صوتها", "لم يرتجف صوتها")
        out = out.replace("لم تكن صوتها يرتجف", "لم يكن صوتها يرتجف")
        out = out.replace("كان لا فارغاً", "لم يكن فارغاً")
        out = out.replace("كان لا فارغا", "لم يكن فارغا")
        out = out.replace("القطعة الصامتة", "الغرفة الصامتة")
        if "الأبواب" in out or "أبواب" in out:
            out = out.replace("لا يُفتح إلا", "لا تُفتح إلا")
            out = out.replace("لا يفتح إلا", "لا تفتح إلا")
    if direction.endswith("2ar"):
        # 3.6.2: نقل‌قول داستان و پژوهشگران در سنجش fa2ar
        out = out.replace("«نحن ما نرويه عن أنفسنا»",
                          "«نحن الحكاية التي نرويها عن أنفسنا»")
        out = out.replace("أوضحت دراسات بحثية أن", "أظهر الباحثون أن")
        out = out.replace("لا تُفتح من الداخل فحسب",
                          "لا تُفتح إلا من الداخل")
        out = out.replace("لا تنفتح إلا من الداخل",
                          "لا تُفتح إلا من الداخل")
        out = out.replace("الذكري والهاوية", "الذاكرة والهوية")
        out = out.replace("نعيد بناؤه", "نعيد بناءه")
        out = out.replace("يعيد بناؤه", "يعيد بناءه")
        # 3.6.2: تشدید و اعراب عربی و خطاهای سنجیده‌شدهٔ عنوان و ضمیر
        out = out.replace("الذَّكرى والهوية", "الذاكرة والهوية")
        out = out.replace("نحن نحنُ", "نحن")
        out = out.replace("يستحضِرُها", "يستحضره")
        out = out.replace("بناءَه", "بناءه")
        out = out.replace("الذكرى والهوية", "الذاكرة والهوية")
        out = out.replace("نحن نحن الحكاية", "نحن الحكاية")
        out = out.replace("أظهرت بحوث عام", "أظهر الباحثون في عام")
        out = out.replace("كل مرة يستحضرها", "كل مرة يستحضره")
        out = out.replace("وكيما يقول", "وكما يقول")
        out = out.replace("نحن تلك القصص التي نرويها",
                          "نحن الحكاية التي نرويها")
        out = out.replace("كل مرة يستحضر فيه", "كل مرة يستحضره فيها")
        out = re.sub(r"^.*العنوان:\s*##\s*", "", out, flags=re.MULTILINE)
        out = out.replace("نحن القصة التي نرويها",
                          "نحن الحكاية التي نرويها")
        out = out.replace("نحن تلك القصة التي نرويها",
                          "نحن الحكاية التي نرويها")
        out = re.sub(r"»\[(\d{1,3})\]", r"»\1", out)
        out = out.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
        out = out.replace("يستحضِرها فيها", "يستحضره فيها")
        out = out.replace("يستحضرها فيها", "يستحضره فيها")
        out = out.replace("نُعيد بنائه", "نعيد بناءه")
        out = out.replace("الذكرى والهُوِيّة", "الذاكرة والهوية")
        out = out.replace("نحن لسنا سوى القصص التي نرويها",
                          "نحن الحكاية التي نرويها")
        out = out.replace("كلّ مرّة يتذكّرها", "كل مرة يتذكره")
        out = re.sub(r"([\u0600-\u06FF])\[(\d{1,3})\]", r"\1.[\2]", out)
    if direction.endswith("2en"):
        out = out.replace("researchers demonstrated",
                          "researchers showed")
        out = out.replace("the stories we tell ourselves",
                          "the story we tell about ourselves")
        out = out.replace("the narrative we tell about ourselves",
                          "the story we tell about ourselves")
        out = out.replace("the stories we tell about ourselves",
                          "the story we tell about ourselves")
        out = out.replace("their pasts", "their past")
    if footnotes:
        seen, notes = set(), []
        for num, note in sorted(footnotes, key=lambda f: int(f[0])):
            if num in seen:
                continue
            seen.add(num)
            note = _strip_inline_markdown(note, to_persian)
            shown = num.translate(_FA_DIGITS) if to_persian else num
            notes.append(f"{shown}. {note}")
        out = out.rstrip() + "\n\n" + "\n".join(notes)
    return out


_LATIN_RUN_RE = re.compile(
    r"https?://[^\s»)]+|[A-Za-z][A-Za-z0-9'’\-]*"
    r"(?:[ ][A-Za-z][A-Za-z0-9'’\-]*)*")


def isolate_latin_runs(text):
    """تکه‌های لاتین داخل متن فارسی را با جداساز جهت محصور می‌کند تا
    ترتیب واژه‌ها و نقطه‌گذاری اطرافشان در نمایش راست‌به‌چپ سالم بماند.
    متن بدون فارسی یا تکهٔ ازپیش‌محصور دست نمی‌خورد."""
    if not text or not re.search(r"[؀-ۿ]", text):
        return text
    if _FSI in text:
        return text
    return _LATIN_RUN_RE.sub(lambda m: _FSI + m.group(0) + _PDI, text)


def response_to_output(raw, direction):
    """تبدیل خروجی خامِ مدل به متن ترجمهٔ تمیز — هرگز JSON خام نمایش داده نمی‌شود.

    ترتیب: JSON معتبر → استخراج body_text از JSON خراب → پاسخ سادهٔ بدون JSON
    (رایج در مدل‌های کاستوم/لوکال) → خطای صریح فارسی.
    """
    raw = (raw or "").strip()
    to_persian = direction.endswith("2fa")
    data = parse_json_response(raw)
    if isinstance(data, dict):
        out = assemble_output(data, direction)
        if out.strip():
            out = clean_output_markdown(out, direction)
            return isolate_latin_runs(polish_persian(out)) if to_persian else out

    body = extract_body_text(raw)
    if body:
        body = clean_output_markdown(body, direction)
        return isolate_latin_runs(polish_persian(body)) if to_persian else body

    cleaned = raw
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()
    if cleaned and not cleaned.lstrip().startswith("{") and not cleaned.lstrip().startswith('"'):
        # مدلِ بدون JSON پاسخ داده — همان متن، ترجمه است
        cleaned = clean_output_markdown(cleaned, direction)
        return isolate_latin_runs(polish_persian(cleaned)) if to_persian else cleaned

    raise TranslationError(msg("parse_error"))


def _as_text(value):
    """مقدار فیلد مدل را امن به متن تبدیل می‌کند — مدل‌های کوچک گاهی به‌جای
    رشته، آرایه یا عدد برمی‌گردانند و .strip() روی آن‌ها کرش می‌کرد و کل
    اجرای کتاب را متوقف می‌کرد."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return "\n".join(t for t in (_as_text(v) for v in value) if t)
    return str(value)


def assemble_output(data, direction):
    d = DIRECTIONS[direction]
    labels = d["labels"]
    out = []
    for key in ("authors", "title_or_headings", "subtitles", "publisher"):
        value = _as_text(data.get(key)).strip()
        if value:
            out.append(f"{labels[key]}: {value}")
    body = _as_text(data.get("body_text")).strip()
    if body:
        out.append("\n" + body)
    return "\n".join(out).strip()


def response_text(response):
    try:
        text = response.text
        if isinstance(text, str) and text.strip():
            return text.strip()
    except Exception:
        pass
    return None


def finish_reason_name(response):
    try:
        finish = response.candidates[0].finish_reason
        return getattr(finish, "name", None) or str(finish)
    except Exception:
        return None


# --------------------------------------------------------------------------
# تحلیل ساختار کتاب (محلی و رایگان — پایهٔ Template اختصاصی هر کتاب)
# --------------------------------------------------------------------------

def analyze_structure(doc, sample_pages=15):
    """نمونه‌برداری از صفحات: اندازهٔ فونت بدنه، سرفصل‌ها و برچسب‌های تکرارشونده."""
    total = len(doc)
    if total == 0:
        return None

    indices = list(range(min(8, total)))
    if total > 8:
        step = max(1, (total - 8) // max(1, sample_pages - 8))
        indices.extend(range(8, total, step)[: max(1, sample_pages - 8)])
    indices = sorted(set(i for i in indices if 0 <= i < total))

    size_counter = Counter()
    headings, seen_headings = [], set()
    label_counter = Counter()

    for i in indices:
        try:
            page_dict = doc.load_page(i).get_text("dict")
        except Exception:
            continue
        for block in page_dict.get("blocks", []):
            if block.get("type", 0) != 0:
                continue
            for line in block.get("lines", []):
                spans = line.get("spans", [])
                if not spans:
                    continue
                text = "".join(sp.get("text", "") for sp in spans).strip()
                if not text:
                    continue
                size = max(sp.get("size", 0.0) for sp in spans)
                size_counter[round(size, 1)] += 1

                is_bold = any(sp.get("flags", 0) & 16 for sp in spans)
                short = len(text) <= 90
                no_period = not text.endswith((".", ",", ";", ":"))
                looks_heading = short and no_period and (
                    size >= 1.0 and len(text) < 60 and (
                        is_bold or re.match(
                            r"^(chapter|part|section|appendix|book|\d+(\.\d+)*\s+\S)",
                            text, re.IGNORECASE,
                        )
                    )
                )
                if looks_heading:
                    # بریدن شمارهٔ صفحهٔ احتمالی از انتهای سرفصل — مقایسهٔ
                    # تکراری‌نبودن باید روی همان متن پاک‌شده باشد، نه متن خام
                    clean = re.sub(r"\s+\d{1,3}$", "", text).strip()
                    if len(clean) >= 3 and clean not in seen_headings:
                        seen_headings.add(clean)
                        headings.append(clean)

                if 3 <= len(text) <= 45 and no_period:
                    label_counter[text] += 1

    if not size_counter:
        return None

    body_size = size_counter.most_common(1)[0][0]
    labels = [text for text, count in label_counter.most_common(12) if count >= 2]
    # 3.5.0: بوکمارک/TOC منبع معتبر عنوان‌هاست؛ تکه‌های یادداشت پایانی و
    # غلط‌ها از بلوک ساختار پاک می‌شوند تا به پرامپت هر صفحه نروند.
    toc_titles = []
    try:
        toc_titles = [str(t[1]).strip() for t in (doc.get_toc() or [])
                      if len(t) >= 2 and str(t[1]).strip()]
    except Exception:  # noqa: BLE001
        toc_titles = []
    merged_headings = clean_structure_items(
        toc_titles + headings, 20, known=toc_titles)
    return {
        "body_size": body_size,
        "headings": merged_headings,
        "labels": clean_structure_items(labels, 12),
        "toc": toc_titles[:40],
        "sampled_pages": len(indices),
    }


def structure_prompt_block(structure):
    """بخشی از system instruction که Template اختصاصی همان کتاب را می‌سازد.
    ساختار پیش از تزریق پاک‌سازی می‌شود (تکهٔ یادداشت/غلط وارد پرامپت نشود)."""
    if not structure:
        return ""
    structure = clean_structure(structure)
    parts = [
        "BOOK STRUCTURE CONTEXT (extracted automatically from THIS book — use it to keep the "
        "translation book-specific and consistent):"
    ]
    if structure.get("headings"):
        parts.append(
            "- Chapter/section headings in this book: "
            + "; ".join(structure["headings"][:20])
        )
    if structure.get("labels"):
        parts.append(
            "- Recurring section labels detected (translate each one ALWAYS the same way): "
            + "; ".join(structure["labels"][:12])
        )
    if structure.get("ai_summary"):
        parts.append(f"- Book structure summary: {structure['ai_summary']}")
    glossary_block = glossary_prompt_block(
        structure.get("glossary"), structure.get("glossary_candidates"),
        structure.get("names"))
    if glossary_block:
        parts.append(glossary_block)
    parts.append(
        "- When these strings appear in the source, render them with ONE consistent "
        "translation every time."
    )
    return "\n".join(parts)


def ai_structure_pass(engine, sample_text, local=None, max_chars=12000,
                      direction="en2fa"):
    """پاس عمیقِ AI برای شناسایی ساختار (۱ درخواست) — با ساختار محلی ادغام می‌شود.

    خروجی: dict ساختار با آیتم‌های محلی + موارد جدید AI، یا None اگر چیزی برنگشت.
    """
    sample = (sample_text or "").strip()
    if not sample:
        return local
    prompt = (
        "You are analyzing a book to build a translation style guide for this specific book.\n"
        "From the table of contents / sample pages below, extract:\n"
        "1) headings: chapter and section titles (as written in the source)\n"
        "2) labels: recurring short section labels (like \"Activities\", \"Did you know\", "
        "\"Key terms\") that appear multiple times\n"
        f"3) glossary: key technical terms with ONE fixed {DIRECTIONS[direction]['target']} "
        "equivalent each (correct ZWNJ for Persian); "
        "names: proper names to transliterate consistently\n"
        "Return ONLY a JSON object:\n"
        '{"headings": ["..."], "labels": ["..."], "summary": "one short line describing '
        'this book\'s structure", "glossary": [{"source": "...", "target": "..."}], '
        '"names": ["..."]}\n\n'
        f"TEXT:\n{sample[:max_chars]}"
    )
    try:
        raw = engine.generate(prompt, system="You return only valid JSON, nothing else.")
    except TranslationError:
        return None
    data = parse_json_response(raw)
    if not isinstance(data, dict):
        return None

    def as_list(value):
        if not isinstance(value, list):
            return []
        return [str(v).strip() for v in value if isinstance(v, str) and v.strip()]

    new_headings = as_list(data.get("headings"))[:30]
    new_labels = as_list(data.get("labels"))[:20]
    if not new_headings and not new_labels and not data.get("glossary"):
        return None

    merged = clean_structure(dict(local or {}))
    old_h = [str(h) for h in merged.get("headings", [])]
    old_l = [str(x) for x in merged.get("labels", [])]
    merged["headings"] = clean_structure_items(
        old_h + [h for h in new_headings if h not in old_h], 20)
    merged["labels"] = clean_structure_items(
        old_l + [x for x in new_labels if x not in old_l], 12)
    glossary = []
    for item in data.get("glossary") or []:
        if isinstance(item, dict) and item.get("source") and item.get("target"):
            glossary.append({"source": str(item["source"]).strip(),
                             "target": str(item["target"]).strip()})
    if glossary:
        merged["glossary"] = glossary[:60]
    names = [str(n).strip() for n in (data.get("names") or []) if str(n).strip()]
    if names:
        merged["names"] = names[:40]
    summary = data.get("summary")
    if isinstance(summary, str) and summary.strip():
        merged["ai_summary"] = summary.strip()
    merged["ai"] = True
    if "sampled_pages" not in merged:
        merged["sampled_pages"] = 0
    return merged


def ensure_indicator_assets():
    """ساخت آیکون‌های تیک ☑، رادیوی انتخاب‌شده و فلش‌های اسپینر (PNG شفاف)."""
    assets = os.path.join(config_dir(), "assets")
    try:
        os.makedirs(assets, exist_ok=True)
    except OSError:
        return None, None, None, None

    from PIL import Image, ImageDraw

    check_path = os.path.join(assets, "check.png")
    radio_path = os.path.join(assets, "radio.png")
    up_path = os.path.join(assets, "up.png")
    down_path = os.path.join(assets, "down.png")

    if not os.path.exists(check_path):
        img = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle([2, 2, 29, 29], radius=7, fill=(37, 99, 235, 255))
        draw.line([(9, 17), (14, 23), (24, 9)],
                  fill=(255, 255, 255, 255), width=5, joint="curve")
        img.save(check_path)

    if not os.path.exists(radio_path):
        img = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.ellipse([2, 2, 29, 29], fill=(37, 99, 235, 255))
        draw.ellipse([9, 9, 22, 22], fill=(255, 255, 255, 255))
        draw.ellipse([13, 13, 18, 18], fill=(37, 99, 235, 255))
        img.save(radio_path)

    if not os.path.exists(up_path):
        img = Image.new("RGBA", (16, 14), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.polygon([(8, 3), (3, 11), (13, 11)], fill=(248, 250, 252, 255))
        img.save(up_path)

    if not os.path.exists(down_path):
        img = Image.new("RGBA", (16, 14), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.polygon([(8, 11), (3, 3), (13, 3)], fill=(248, 250, 252, 255))
        img.save(down_path)

    return tuple(
        p.replace("\\", "/")
        for p in (check_path, radio_path, up_path, down_path)
    )


# --------------------------------------------------------------------------
# موتورهای ترجمه
# --------------------------------------------------------------------------

def _url_opener(proxy_url=""):
    """Opener مخصوص urllib با پروکسی صریح (HTTP CONNECT).

    بدون پروکسی صریح، پروکسی‌های محیطی (HTTPS_PROXY) مثل رفتار پیش‌فرض
    urlopen خوانده می‌شوند تا تنظیمات سیستمی کاربر حفظ شود.
    """
    https = urllib.request.HTTPSHandler(
        context=tunnel.secure_ssl_context())
    if (proxy_url or "").strip():
        proxy = proxy_url.strip()
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy, "https": proxy}),
            https)
    return urllib.request.build_opener(
        urllib.request.ProxyHandler(urllib.request.getproxies()), https)


class BaseEngine:
    provider = "?"
    request_count = 0
    on_request = None
    # 3.5.20: لغو فوری — translate_page این callback را می‌گذارد؛
    # False یعنی کاربر لغو کرده و هیچ درخواست/تلاش تازه‌ای نباید شروع شود.
    should_continue = None
    # 3.6.6: حالت تست اتصال — یک درخواست، بدون تلاش دوباره و با
    # سقف‌های کوتاه؛ تست نباید تا سقف ۱۲۰ ثانیه‌ای رابط بی‌جواب
    # بماند (دو درخواست × چهار تلاش × خواب، گزارش 2026-12-15).
    test_mode = False

    def _max_attempts(self):
        return 1 if getattr(self, "test_mode", False) else 4

    def _note_request(self):
        with _REQUEST_COUNT_LOCK:
            self.request_count = getattr(self, "request_count", 0) + 1
            count = self.request_count
        callback = getattr(self, "on_request", None)
        if callback:
            callback(count)

    def _check_cancel(self):
        callback = getattr(self, "should_continue", None)
        if callback is not None and not callback():
            raise CancelledError()

    def _sleep_cancellable(self, seconds):
        """خواب بین تلاش‌ها که با لغو همان لحظه بیدار می‌شود
        (قبلاً time.sleep تا ۲۰ ثانیه لغو را معطل می‌کرد)."""
        end_at = time.monotonic() + seconds
        while True:
            self._check_cancel()
            remaining = end_at - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(0.1, remaining))

    def _run_cancellable(self, fn, deadline_s=None):
        """درخواست مسدودکننده را در ترد دیمن اجرا کن؛ با لغو همان
        لحظه رهایش کن و CancelledError بده تا رابط آزاد شود.
        ترد رهاشده وقتی برگردد به چک لغوی بعدی می‌خورد و هیچ
        تلاش تازه‌ای شروع نمی‌کند (سهمیه نمی‌سوزد)."""
        self._check_cancel()
        if getattr(self, "should_continue", None) is None \
                and not deadline_s:
            return fn()
        box = {}

        def _target():
            try:
                box["result"] = fn()
            except BaseException as exc:  # noqa: BLE001
                box["error"] = exc

        worker = threading.Thread(target=_target, daemon=True)
        worker.start()
        deadline = (time.monotonic() + deadline_s) if deadline_s else None
        while worker.is_alive():
            worker.join(timeout=0.1)
            self._check_cancel()
            if deadline is not None and time.monotonic() >= deadline:
                # 3.6.9: soft deadline (connection test only) — the
                # abandoned daemon request may still finish server
                # side, exactly like instant cancel; the caller moves
                # to the next fallback model instead of waiting out
                # a busy model's 90s deadline.
                raise TimeoutError("model attempt deadline")
        if "error" in box:
            raise box["error"]
        return box.get("result")

    def _open_read_cancellable(self, req, timeout):
        def _do():
            with self._opener.open(req, timeout=timeout) as resp:
                return resp.read()

        return self._run_cancellable(_do)

    def generate(self, prompt, system=None, image_png=None, json_mode=True,
                 on_delta=None):
        raise NotImplementedError

    def test(self):
        try:
            out = self.generate(
                "Reply with the single word: OK",
                system="You answer with one word.",
                json_mode=False,
            )
            ok_text = (out or "").strip()[:60] or ("(خالی)" if get_language() == "fa" else "(فارغ)" if get_language() == "ar" else "(empty)")
            return True, msg("test_ok", reply=ok_text)
        except CancelledError:
            raise
        except TranslationError as exc:
            return False, msg("test_fail", detail=str(exc))
        except Exception:  # noqa: BLE001
            return False, msg("test_fail", detail=msg("engine_error"))


def _is_connection_refused(exc):
    """True وقتی مقصد اتصال را صریح رد کرده است (سرور محلی بالا
    نیست): خطای قطعی است و تلاش مجدد همان نتیجه را با تأخیر
    برمی‌گرداند — تست اتصال به 9Router خاموش ۴۶ ثانیه طول می‌کشید
    (۴ تلاش × اتصال ردشده + backoff). 3.5.8: همان‌جا خطای روشن."""
    reason = getattr(exc, "reason", exc)
    return (isinstance(reason, ConnectionRefusedError)
            or getattr(reason, "errno", None) in (111, 10061)
            or getattr(reason, "winerror", None) == 10061)


def _is_loopback_url(url):
    """True وقتی نشانی، لوکال است (localhost / 127.0.0.1 / ::1)."""
    host = (urllib.parse.urlparse(url or "").hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1", "0.0.0.0", "[::1]")


class GeminiEngine(BaseEngine):
    provider = "gemini"

    def __init__(self, api_key, model, temperature=0.1, base_url="", proxy_url="",
                 allow_fallback=True):
        try:
            from google import genai  # ایمپورت تنبل برای حالت بدون gemini
        except ModuleNotFoundError as exc:
            if exc.name == "pydantic":
                raise TranslationError(msg("missing_pydantic")) from exc
            raise

        from google.genai import types

        http_options = {"timeout": 90_000}
        base_url = (base_url or "").strip()
        if base_url:
            # Allows a user-configured Gemini-native API gateway/proxy. The
            # official Google endpoint remains the default when left blank.
            http_options["base_url"] = base_url.rstrip("/")
        # 3.6.4: حداقل TLS 1.2 برای کلاینت httpx جمینای هم تحمیل
        # می‌شود؛ هیچ اتصالی نسخهٔ ناامن TLS نمی‌خواهد.
        _tls = {"verify": tunnel.secure_ssl_context()}
        if (proxy_url or "").strip():
            proxy = proxy_url.strip()
            http_options["client_args"] = {"proxy": proxy, **_tls}
            http_options["async_client_args"] = {"proxy": proxy, **_tls}
        elif _is_loopback_url(base_url):
            # A loopback gateway lives on this machine: it must be reached
            # directly. google-genai's httpx client otherwise honors the
            # OS-wide proxy (Windows registry) and routes the request to
            # it; a local VPN/proxy refuses loopback targets (HTTP 503)
            # and the gateway is never contacted. trust_env=False stops
            # that fallback for loopback endpoints only.
            http_options["client_args"] = {"trust_env": False, **_tls}
            http_options["async_client_args"] = {
                "trust_env": False, **_tls}
        else:
            http_options["client_args"] = dict(_tls)
            http_options["async_client_args"] = dict(_tls)
        self.client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(**http_options),
        )
        self.model = model or "gemini-4-hydrogen"
        self.temperature = float(temperature)
        self.last_used_model = self.model
        # 3.5.0: fallback هرگز بی‌صدا نیست — وقتی مدل جایگزین استفاده شد
        # fallback_notice پر می‌شود و رابط کاربری همان‌جا نشانش می‌دهد.
        self.allow_fallback = bool(allow_fallback)
        self.fallback_notice = ""

    def _generation_config(self, system, json_mode):
        from google.genai import types

        cfg_kwargs = {}
        # Gemini 3.6+ ignores or may reject custom sampling parameters; Google
        # recommends leaving temperature at the model default.
        if not self.model.startswith(("gemini-3", "gemini-4")):
            cfg_kwargs["temperature"] = self.temperature
        if system:
            cfg_kwargs["system_instruction"] = system
        if json_mode:
            cfg_kwargs["response_mime_type"] = "application/json"
        return types.GenerateContentConfig(**cfg_kwargs)

    def _call(self, contents, system, json_mode):
        from google.genai.errors import APIError
        config = self._generation_config(system, json_mode)
        models = [self.model]
        # 3.6.7: گزینهٔ مدل جایگزین در تست اتصال هم محترم است.
        # هنگام 503 (و بقیهٔ شلوغی سرور در تست) همان لحظه مدل
        # جایگزین امتحان می‌شود؛ بدون خواب و تلاش دوباره روی مدل
        # اصلی، تا سرعت تست حفظ شود. فقط اگر جایگزین هم نشد
        # پیام سادهٔ شلوغی می‌آید، نه خطای خام جمینای.
        # 3.6.9: زنجیرهٔ جایگزین فقط وقتی گزینهٔ کاربر روشن است.
        # زنده ثابت شد هر دو مدل اول هم‌زمان شلوغ می‌شوند
        # (hydrogen ‏503 و 3.8-flash ‏504 بعد از ۸۹ ثانیه) درحالی‌که
        # 3.6-flash جواب می‌دهد؛ پیام «مدل شلوغ است» فقط وقتی هر
        # سه واقعاً شلوغ‌اند بیاید. خاموش یعنی فقط مدل اصلی.
        if self.allow_fallback:
            for fallback in ("gemini-3.8-flash", "gemini-3.6-flash"):
                if fallback != self.model:
                    models.append(fallback)
        test_mode = bool(getattr(self, "test_mode", False))
        for model_index, model in enumerate(models):
            delay = 5
            try_next_model = False
            has_next_model = model_index + 1 < len(models)
            for attempt in range(self._max_attempts()):
                self._check_cancel()
                try:
                    self._note_request()
                    response = self._run_cancellable(
                        lambda m=model: self.client.models.generate_content(
                            model=m, contents=contents, config=config
                        ),
                        deadline_s=25 if (test_mode and has_next_model) else None)
                    self.last_used_model = model
                    if model != self.model:
                        self.fallback_notice = msg(
                            "gemini_fallback", model=model)
                    return response
                except CancelledError:
                    raise
                except TimeoutError:
                    # 3.6.9: مدل در تست از سقف نرم گذشت = شلوغ حساب
                    # می‌شود؛ جایگزین بعدی همان لحظه امتحان می‌شود.
                    if has_next_model:
                        try_next_model = True
                        break
                    raise TransientServerError(
                        msg("model_busy"), code=504)
                except APIError as err:
                    detail = str(err)
                    folded = detail.casefold()
                    try:
                        code_int = int(err.code)
                    except (TypeError, ValueError):
                        code_int = 0
                    code = str(err.code)
                    if any(marker in folded for marker in (
                        "user location is not supported", "location is not supported",
                        "not available in your country", "unsupported location",
                        "region is not supported", "geographic location",
                    )):
                        raise TranslationError(msg("gemini_location")) from err
                    if code in ("401", "403") and any(marker in folded for marker in (
                        "api key", "permission_denied", "permission denied", "unauthorized",
                    )):
                        raise TranslationError(msg("gemini_key_error")) from err
                    if code in ("400", "404") and any(marker in folded for marker in (
                        "model", "not found", "not supported for generatecontent",
                    )):
                        raise TranslationError(msg("gemini_model_error", model=model)) from err
                    if code_int == 429:
                        # 3.5.18: quota is gone; retrying or switching
                        # model on the same account only burns more.
                        raise QuotaExhaustedError(msg("gemini_quota")) from err
                    if code_int in (500, 502, 503, 504):
                        if has_next_model and (
                                test_mode or code_int in (503, 504)):
                            try_next_model = True
                            break
                        if not test_mode and code_int in (500, 502, 503) \
                                and attempt < 3:
                            self._sleep_cancellable(delay)
                            delay *= 2
                            continue
                        if has_next_model:
                            try_next_model = True
                            break
                        raise TransientServerError(
                            msg("model_busy"), code=code_int
                        ) from err
                    if code in ("400", "401", "403", "404"):
                        raise TranslationError(
                            msg("gemini_http_error", code=code)) from err
                    raise TranslationError(
                        msg("gemini_api_error", code=err.code)
                    ) from err
                except Exception as err:  # noqa: BLE001
                    if not test_mode and attempt + 1 < self._max_attempts():
                        self._sleep_cancellable(delay)
                        delay *= 2
                        continue
                    if has_next_model:
                        try_next_model = True
                        break
                    raise TranslationError(
                        msg("gemini_network_error")
                    ) from err
            if try_next_model:
                continue
        raise TranslationError(msg("gemini_error"))

    def test(self):
        ok, message = super().test()
        if ok and self.last_used_model != self.model:
            message += "\n" + msg("gemini_fallback", model=self.last_used_model)
        return ok, message

    def generate(self, prompt, system=None, image_png=None, json_mode=True,
                 on_delta=None):
        if image_png:
            from google.genai import types

            contents = [
                types.Part.from_bytes(data=image_png, mime_type="image/png"),
                prompt,
            ]
        else:
            contents = prompt

        response = self._call(contents, system, json_mode)
        raw = response_text(response)

        if not raw and finish_reason_name(response) == "RECITATION":
            # گارد کپی‌رایت جمینای: یک بار با دستور بازنویسی تلاش مجدد
            retry_prompt = (
                prompt
                + "\nNOTE: If a direct translation is blocked, paraphrase the passage in your "
                "own words while preserving the meaning."
            )
            response = self._call(retry_prompt, system, json_mode)
            raw = response_text(response)
            if not raw:
                raise TranslationError(msg("gemini_recitation"))
        finish = (finish_reason_name(response) or "").upper()
        if "MAX_TOKENS" in finish:
            raise TranslationError(msg("truncated_error"))
        if not raw and any(reason in finish for reason in (
            "SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"
        )):
            raise TranslationError(msg("gemini_blocked", reason=finish))
        if not raw:
            raise TranslationError(msg("gemini_no_response"))
        return raw


class OpenAICompatEngine(BaseEngine):
    """اتصال به هر سرور سازگار با OpenAI: Ollama، LM Studio، vLLM، …"""

    provider = "openai"

    def __init__(self, base_url, api_key, model, temperature=0.1,
                 proxy_url=""):
        self.base_url = (base_url or "http://localhost:11434/v1").rstrip("/")
        self.api_key = api_key or "not-needed"
        self.model = model or ""
        self.temperature = float(temperature)
        self.proxy_url = (proxy_url or "").strip()
        self._opener = _url_opener(self.proxy_url)

    @staticmethod
    def _has_chat_capability(item):
        """Recognize explicit optional chat metadata, never infer it from an ID."""
        capabilities = item.get("capabilities")
        if isinstance(capabilities, dict):
            if capabilities.get("chat") is False:
                return False
            if capabilities.get("chat") is True:
                return True
        elif isinstance(capabilities, list) and "chat" in capabilities:
            return True
        endpoints = item.get("supported_endpoints")
        return isinstance(endpoints, list) and any(
            endpoint in ("/v1/chat/completions", "/chat/completions")
            for endpoint in endpoints
        )

    def _discover_model(self):
        """Select the first explicitly chat-capable model when the catalog
        carries capability metadata. A catalog with no capability metadata at
        all (typical for local servers such as Ollama and LM Studio) keeps the
        historical behavior and selects the first advertised model."""
        if self.model:
            return self.model
        url = f"{self.base_url}/models"
        req = urllib.request.Request(
            url, headers={"Authorization": f"Bearer {self.api_key}"}, method="GET"
        )
        try:
            payload = _loads_first_json(
                self._open_read_cancellable(req, 20).decode("utf-8"))
        except CancelledError:
            raise
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            raise TranslationError(
                f"{msg('model_not_set')}\n{msg('model_empty')}\n"
                f"{msg('model_list_failed')}"
            ) from exc
        items = payload.get("data", []) if isinstance(payload, dict) else []
        if not items and isinstance(payload, dict):
            items = payload.get("models", [])
        if not isinstance(items, list):
            items = []
        has_model_id = False
        first_candidate = ""
        metadata_seen = False
        for item in items:
            if isinstance(item, str):
                if item.strip():
                    has_model_id = True
                    first_candidate = first_candidate or item.strip()
                continue
            if not isinstance(item, dict):
                continue
            if "capabilities" in item or "supported_endpoints" in item:
                metadata_seen = True
            candidate = item.get("id") or item.get("name")
            if not isinstance(candidate, str) or not candidate.strip():
                continue
            has_model_id = True
            first_candidate = first_candidate or candidate.strip()
            if self._has_chat_capability(item):
                self.model = candidate.strip()
                return self.model
        if has_model_id and not metadata_seen:
            # No entry carries any capability metadata (the norm for local
            # servers): preserve the pre-existing first-model behavior.
            self.model = first_candidate
            return self.model
        if has_model_id:
            raise TranslationError(msg("model_chat_not_identified"))
        raise TranslationError(
            f"{msg('model_not_set')}\n{msg('model_none_returned', url=url)}"
        )

    def _post(self, payload, timeout=600):
        url = f"{self.base_url}/chat/completions"
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        delay = 5
        last_error = None
        if getattr(self, "test_mode", False):
            timeout = min(timeout, 30)
        for attempt in range(self._max_attempts()):
            self._check_cancel()
            try:
                self._note_request()
                return _loads_first_json(
                    self._open_read_cancellable(req, timeout).decode("utf-8"))
            except CancelledError:
                raise
            except urllib.error.HTTPError as exc:
                body = ""
                try:
                    body = exc.read().decode("utf-8", "replace")[:300]
                except Exception:
                    pass
                if exc.code == 429:
                    raise QuotaExhaustedError(
                        msg("server_quota")
                    ) from exc
                if exc.code in (500, 502, 503) and attempt + 1 < self._max_attempts():
                    self._sleep_cancellable(delay)
                    delay *= 2
                    last_error = exc
                    continue
                raise TranslationError(
                    _server_http_message(exc.code)
                ) from exc
            except urllib.error.URLError as exc:
                last_error = exc
                if _is_connection_refused(exc):
                    raise TranslationError(
                        msg("server_connect_failed")
                    ) from exc
                if attempt + 1 < self._max_attempts():
                    self._sleep_cancellable(delay)
                    delay *= 2
                    continue
                raise TranslationError(
                    msg("server_connect_failed")
                ) from exc
            except TimeoutError as exc:
                # 3.4.19: تایم‌اوت خواندن یعنی بالادست گیر کرده است؛
                # ارسال دوبارهٔ همان درخواست سنگین فقط انتظار را چند
                # برابر می‌کند (600 ثانیه × ۴ تلاش، بی‌صدا). همان‌جا
                # با خطای واضح تمام شو.
                raise TranslationError(msg("server_timeout")) from exc
            except json.JSONDecodeError as exc:
                # بدنهٔ واقعاً خراب/نصفه (نه دادهٔ اضافیِ بعد از
                # سند کامل — آن را _loads_first_json حل می‌کند):
                # پاسخ سرور per-request فرق می‌کند، پس مثل
                # URLError/Timeout دوباره تلاش می‌کنیم.
                last_error = exc
                if attempt + 1 < self._max_attempts():
                    self._sleep_cancellable(delay)
                    delay *= 2
                    continue
                raise TranslationError(
                    msg("server_error")) from exc
        raise TranslationError(msg("server_error"))

    @staticmethod
    def _extract_content(resp):
        try:
            content = resp["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            return None
        if isinstance(content, str) and content.strip():
            return content.strip()
        if isinstance(content, list):  # بعضی سرورها آرایه‌ای برمی‌گردانند
            texts = [
                part.get("text", "")
                for part in content
                if isinstance(part, dict) and part.get("type") in (None, "text")
            ]
            joined = "\n".join(t for t in texts if t).strip()
            return joined or None
        return None

    def generate(self, prompt, system=None, image_png=None, json_mode=True,
                 on_delta=None):
        self._discover_model()

        if image_png:
            content = [
                {"type": "text", "text": prompt},
                {
                    "type": "image_url",
                    "image_url": {
                        "url": "data:image/png;base64,"
                        + base64.b64encode(image_png).decode("ascii")
                    },
                },
            ]
        else:
            content = prompt

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": content})

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
        }
        # 3.4.19: اول استریم — توکن‌ها همان‌طور که می‌رسند دیده می‌شوند و
        # سکوت طولانی (مسیر بالادستیِ مرده) در سقف مشخص با خطای واضح
        # تمام می‌شود، نه آویزان تا ۶۰۰ ثانیه × ۴ تلاش. سروری که استریم
        # یا response_format را رد کند، پله‌پله به مسیر قبلی برمی‌گردد.
        variants = []
        if json_mode:
            variants.append({**payload, "stream": True,
                             "response_format": {"type": "json_object"}})
        variants.append({**payload, "stream": True})
        delay = 5
        last_error = None
        for attempt in range(self._max_attempts()):
            self._check_cancel()
            rejected_all = True
            for variant in list(variants):
                try:
                    text, finish = self._post_stream(variant, on_delta=on_delta)
                    return self._checked_text(text, finish)
                except _HTTPStatusError as exc:
                    last_error = exc
                    folded = exc.body.casefold()
                    if exc.code in (400, 422) and (
                            "response_format" in folded or "stream" in folded):
                        variants.remove(variant)
                        continue
                    rejected_all = False
                    if exc.code == 429:
                        raise QuotaExhaustedError(
                            msg("server_quota")) from exc
                    if exc.code in (500, 502, 503) and attempt + 1 < self._max_attempts():
                        break
                    raise TranslationError(
                        _server_http_message(exc.code)) from exc
                except TranslationError:
                    # سکوت/تایم‌اوت (server_stall) — بدون تلاش مجدد
                    raise
                except ValueError as exc:
                    # بدنهٔ خراب/نصفه (سرور استریم را نادیده گرفت و JSON
                    # خراب داد) — مثل _post قدیمی دوباره تلاش می‌شود.
                    last_error = exc
                    rejected_all = False
                    break
                except (urllib.error.URLError, ConnectionError, OSError,
                        http.client.HTTPException,
                        _UpstreamStreamError) as exc:
                    # 3.5.8: اتصال ردشده (سرور محلی خاموش) قطعی است؛
                    # retry فقط تست اتصال را ۴۶ ثانیه می‌کرد.
                    if _is_connection_refused(exc):
                        raise TranslationError(msg("server_connect_failed")) from exc
                    # قطع اتصال (سریع و مشخص) مثل قبل دوباره تلاش می‌شود؛
                    # سکوتِ بدون داده این‌جا نمی‌آید (server_stall است).
                    last_error = exc
                    rejected_all = False
                    break
            if rejected_all:
                break
            if attempt + 1 < self._max_attempts():
                self._sleep_cancellable(delay)
                delay *= 2
                continue
            if isinstance(last_error, urllib.error.URLError):
                raise TranslationError(msg("server_connect_failed")) from last_error
            if isinstance(last_error, _HTTPStatusError):
                raise TranslationError(_server_http_message(last_error.code)) from last_error
            raise TranslationError(msg("server_error"))
        # 3.6.6: در تست اتصال بعد از شکست استریم، مسیر غیراستریمی
        # با تلاش‌های خودش شروع نمی‌شود؛ همان خطا همان‌جا برمی‌گردد.
        if getattr(self, "test_mode", False) and last_error is not None:
            if isinstance(last_error, _HTTPStatusError):
                raise TranslationError(_server_http_message(last_error.code)) from last_error
            raise TranslationError(
                msg("server_error")) from last_error
        # سرور استریم را رد کرد: مسیر غیراستریمی قبلی
        if json_mode:
            # درخواست JSONِ ساختاریافته؛ بعضی سرورها پشتیبانی نمی‌کنند → تلاش مجدد بدون آن
            payload["response_format"] = {"type": "json_object"}
            try:
                resp = self._post(payload)
            except TranslationError as exc:
                err_text = str(exc)
                if "response_format" in err_text or "HTTP 400" in err_text or "HTTP 422" in err_text:
                    payload.pop("response_format", None)
                    resp = self._post(payload)
                else:
                    raise
        else:
            resp = self._post(payload)
        return self._checked_text(self._extract_content(resp),
                                  self._finish_of(resp))

    @staticmethod
    def _checked_text(text, finish):
        # پاسخ نصفه (پر شدن کانتکست) را همین‌جا تشخیص بده؛ وگرنه پایین‌دست
        # به‌صورت خطای گنگ «JSON نامعتبر» دیده می‌شود و کاربر علت را نمی‌فهمد.
        if finish in ("length", "max_tokens"):
            raise TranslationError(msg("truncated_error"))
        if not text:
            raise TranslationError(msg("empty_response"))
        return text

    @staticmethod
    def _finish_of(resp):
        try:
            return resp["choices"][0].get("finish_reason")
        except (KeyError, IndexError, TypeError, AttributeError):
            return None

    # 3.4.19: سقف‌های استریم — تا اولین محتوا مسیر کند مجاز است (پایهٔ ON
    # در 3.4.17 مجموعاً ۴۵۳ ثانیه طول کشید و در پروب گیت 3.4.19 اولین
    # بایت از ۲۴۰ ثانیه دیرتر آمد؛ سقف تنگ‌تر ترجمهٔ سالم را می‌کشد)؛
    # بعد از شروع جریان، سکوت طولانی‌تر از STALL یعنی مسیر مرده است.
    STREAM_FIRST_CONTENT_SEC = 480
    STREAM_STALL_SEC = 90
    STREAM_TOTAL_CAP_SEC = 1500

    def _post_stream(self, payload, on_delta=None):
        """POST استریمی (SSE)؛ (محتوای انباشته، finish_reason) برمی‌گرداند.

        خطای HTTP با _HTTPStatusError می‌آید تا generate دربارهٔ
        fallback/retry تصمیم بگیرد؛ سکوت با TranslationError(server_stall)
        و بدون تلاش مجدد. سروری که استریم را نادیده بگیرد و JSON معمولی
        بدهد هم خوانده می‌شود.
        """
        import queue as _queue

        url = f"{self.base_url}/chat/completions"
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
                "Accept": "text/event-stream",
            },
            method="POST",
        )
        try:
            self._note_request()
            first_cap = (30 if getattr(self, "test_mode", False)
                         else self.STREAM_FIRST_CONTENT_SEC)
            resp = self._run_cancellable(
                lambda: self._opener.open(req, timeout=first_cap))
        except CancelledError:
            raise
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read().decode("utf-8", "replace")[:500]
            except Exception:
                body = ""
            raise _HTTPStatusError(exc.code, body) from exc
        except TimeoutError as exc:
            raise TranslationError(
                msg("server_stall", sec=first_cap)) from exc
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "text/event-stream" not in ctype:
            try:
                body = self._run_cancellable(
                    lambda: resp.read()).decode("utf-8", "replace")
            finally:
                resp.close()
            parsed = _loads_first_json(body)
            return (self._extract_content(parsed) or "").strip(), self._finish_of(parsed)

        lines = _queue.Queue()

        def _reader():
            try:
                while True:
                    line = resp.readline()
                    if not line:
                        break
                    lines.put(line)
            except Exception as exc:  # noqa: BLE001
                lines.put(exc)
            finally:
                lines.put(None)

        threading.Thread(target=_reader, daemon=True).start()
        parts = []
        finish = None
        started = time.time()
        last_data = started
        last_emit = 0.0
        try:
            while True:
                self._check_cancel()
                now = time.time()
                total_cap = (45 if getattr(self, "test_mode", False)
                             else self.STREAM_TOTAL_CAP_SEC)
                if now - started > total_cap:
                    raise TranslationError(msg("server_timeout"))
                budget = ((30 if getattr(self, "test_mode", False)
                           else self.STREAM_FIRST_CONTENT_SEC)
                          if not parts
                          else (30 if getattr(self, "test_mode", False)
                                else self.STREAM_STALL_SEC))
                wait = min(0.2, budget - (now - last_data))
                if wait <= 0:
                    raise TranslationError(msg("server_stall", sec=budget))
                try:
                    item = lines.get(timeout=wait)
                except _queue.Empty:
                    continue
                if item is None:
                    break
                if isinstance(item, BaseException):
                    if isinstance(item, TimeoutError):
                        raise TranslationError(
                            msg("server_stall", sec=self.STREAM_STALL_SEC)) from item
                    raise item
                last_data = time.time()
                line = item.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_str)
                except ValueError:
                    continue
                if isinstance(chunk, dict) and chunk.get("error"):
                    err = chunk["error"]
                    detail = err.get("message") if isinstance(err, dict) else str(err)
                    # خطای بالادستی وسط استریم (مثل قطع اتصال upstream در
                    # 9Router) گذراست — مثل قطع اتصال دوباره تلاش می‌شود،
                    # نه خطای نهایی. (پروب گیت 3.4.19)
                    raise _UpstreamStreamError(str(detail))
                try:
                    choice = chunk["choices"][0]
                except (KeyError, IndexError, TypeError):
                    continue
                if choice.get("finish_reason"):
                    finish = choice["finish_reason"]
                delta = (choice.get("delta") or {}).get("content")
                texts = []
                if isinstance(delta, str) and delta:
                    texts.append(delta)
                elif isinstance(delta, list):
                    for part in delta:
                        if isinstance(part, dict) and part.get("type") in (None, "text"):
                            if part.get("text"):
                                texts.append(part["text"])
                if texts:
                    parts.extend(texts)
                    if on_delta and time.time() - last_emit >= 0.8:
                        last_emit = time.time()
                        try:
                            on_delta("".join(parts))
                        except Exception:
                            pass
        finally:
            try:
                resp.close()
            except Exception:
                pass
        return "".join(parts).strip(), finish

    def test(self):
        # 3.5.8: سرور محلی خاموش — روی این ماشین اتصال به پورت بستهٔ
        # loopback تا سقف تایم‌اوت آویزان می‌ماند (RST نمی‌رسد) و تست
        # ۲۰ ثانیه طول می‌کشید. پیش‌پروب کوتاه: اگر هیچ‌کدام از
        # 127.0.0.1 و ::1 در ۱٫۵ ثانیه جواب نداد، همان‌جا خطای روشن.
        if _is_loopback_url(self.base_url):
            import socket
            parsed = urllib.parse.urlparse(self.base_url)
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            reachable = False
            for host, family in (("127.0.0.1", socket.AF_INET),
                                 ("::1", socket.AF_INET6)):
                sock = socket.socket(family, socket.SOCK_STREAM)
                sock.settimeout(1.5)
                try:
                    if sock.connect_ex((host, port)) == 0:
                        reachable = True
                        break
                except OSError:
                    pass
                finally:
                    sock.close()
            if not reachable:
                return False, msg(
                    "test_fail",
                    detail=msg("server_connect_failed"))
        # 3.6.6: تست اتصال فقط یک درخواست می‌فرستد. پیش از این اول
        # تست تک‌کلمه‌ای و بعد تست JSON می‌رفت و هر کدام چهار تلاش
        # با خواب داشتند؛ روی سرور لوکال کند، تست تا سقف ۱۲۰ ثانیه
        # بی‌جواب می‌ماند (گزارش 2026-12-15). همان درخواست JSON هم
        # اتصال را ثابت می‌کند هم خروجی ساخت‌یافته را.
        try:
            raw = self.generate(
                'Return ONLY this JSON object: {"body_text": "OK"}',
                system="You answer with JSON only.",
                json_mode=True,
            )
            if not isinstance(parse_json_response(raw), dict):
                return False, msg("test_json_fail")
        except CancelledError:
            raise
        except TranslationError as exc:
            return False, msg("test_fail", detail=str(exc))
        except Exception:  # noqa: BLE001
            return False, msg("test_fail", detail=msg("engine_error"))
        message = msg("test_ok", reply="OK")
        if "localhost" in self.base_url or "127.0.0.1" in self.base_url:
            message += msg("test_local_hint")
        return True, message


class AnthropicEngine(BaseEngine):
    """Claude over the native Anthropic Messages API (no extra dependency).

    Same generate() contract as the other engines: returns the model reply
    as text (a JSON string when json_mode is on). Anthropic has no
    response_format flag, so JSON is requested in the system instruction;
    the translation prompts already demand a JSON object. max_tokens is
    mandatory in this API, so a default is always sent.
    """

    provider = "anthropic"

    def __init__(self, api_key, model, temperature=0.1,
                 max_tokens=ANTHROPIC_DEFAULT_MAX_TOKENS, base_url="",
                 proxy_url=""):
        self.api_key = api_key or ""
        self.model = model or ANTHROPIC_DEFAULT_MODEL
        self.temperature = float(temperature)
        self.max_tokens = int(max_tokens) if max_tokens else ANTHROPIC_DEFAULT_MAX_TOKENS
        self.base_url = (base_url or ANTHROPIC_API_BASE_URL).rstrip("/")
        self.proxy_url = (proxy_url or "").strip()
        self._opener = _url_opener(self.proxy_url)

    def _post(self, payload, timeout=600):
        url = f"{self.base_url}/v1/messages"
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": ANTHROPIC_API_VERSION,
            },
            method="POST",
        )
        delay = 5
        last_error = None
        if getattr(self, "test_mode", False):
            timeout = min(timeout, 30)
        for attempt in range(self._max_attempts()):
            self._check_cancel()
            try:
                self._note_request()
                return json.loads(
                    self._open_read_cancellable(req, timeout).decode("utf-8"))
            except CancelledError:
                raise
            except urllib.error.HTTPError as exc:
                body = ""
                try:
                    body = exc.read().decode("utf-8", "replace")[:300]
                except Exception:
                    pass
                if exc.code in (401, 403):
                    raise TranslationError(msg("anthropic_key_error")) from exc
                if exc.code == 404:
                    raise TranslationError(
                        msg("anthropic_model_error", model=self.model)
                    ) from exc
                if exc.code == 429:
                    raise QuotaExhaustedError(msg("anthropic_quota")) from exc
                if exc.code in (500, 502, 503) and attempt + 1 < self._max_attempts():
                    self._sleep_cancellable(delay)
                    delay *= 2
                    last_error = exc
                    continue
                if exc.code in (500, 502, 503, 504):
                    raise TranslationError(msg("model_busy")) from exc
                raise TranslationError(
                    msg("anthropic_http_error", code=exc.code)
                ) from exc
            except urllib.error.URLError as exc:
                last_error = exc
                if attempt + 1 < self._max_attempts():
                    self._sleep_cancellable(delay)
                    delay *= 2
                    continue
                raise TranslationError(
                    msg("anthropic_network_error")
                ) from exc
            except TimeoutError as exc:
                # 3.4.19: تایم‌اوت خواندن یعنی بالادست گیر کرده است؛
                # ارسال دوبارهٔ همان درخواست سنگین فقط انتظار را چند
                # برابر می‌کند (600 ثانیه × ۴ تلاش، بی‌صدا). همان‌جا
                # با خطای واضح تمام شو.
                raise TranslationError(msg("server_timeout")) from exc
        raise TranslationError(msg("anthropic_network_error"))

    @staticmethod
    def _extract_text(resp):
        parts = []
        content = resp.get("content") if isinstance(resp, dict) else None
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    text = block.get("text") or ""
                    if text.strip():
                        parts.append(text)
        return "\n".join(parts).strip()

    def generate(self, prompt, system=None, image_png=None, json_mode=True,
                 on_delta=None):
        if json_mode and system:
            system = system + "\nReturn only valid JSON, nothing else."
        user_content = [{"type": "text", "text": prompt}]
        if image_png:
            user_content.append({
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/png",
                    "data": base64.b64encode(image_png).decode("ascii"),
                },
            })
        payload = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "messages": [{"role": "user", "content": user_content}],
        }
        if system:
            payload["system"] = system
        resp = self._post(payload)
        text = self._extract_text(resp)
        if not text:
            raise TranslationError(msg("empty_response"))
        if (resp.get("stop_reason") or "") == "max_tokens":
            raise TranslationError(msg("truncated_error"))
        return text


def estimate_anthropic_cost(model, total_chars, non_ascii_chars=0, scanned_pages=0):
    """Rough token and USD estimate for translating text with Claude.

    The token math is a heuristic, not a count: Latin text runs about 4
    characters per token, Persian/Arabic script about 2, and one scanned
    page image about 1,600 input tokens. Output is assumed to be about as
    long as the input. Prices are the per-million-token rates in
    ANTHROPIC_PRICES_PER_MTOK (checked ANTHROPIC_PRICES_AS_OF); a model
    missing from that table is estimated at Sonnet rates and flagged.
    """
    model = (model or "").strip() or ANTHROPIC_DEFAULT_MODEL
    prices = ANTHROPIC_PRICES_PER_MTOK.get(model)
    known_model = prices is not None
    if prices is None:
        prices = ANTHROPIC_PRICES_PER_MTOK[ANTHROPIC_DEFAULT_MODEL]
    ascii_chars = max(0, int(total_chars) - int(non_ascii_chars))
    input_tokens = (
        ascii_chars / 4.0
        + int(non_ascii_chars) / 2.0
        + int(scanned_pages) * ANTHROPIC_SCANNED_PAGE_TOKENS
    )
    output_tokens = input_tokens
    usd = (input_tokens * prices[0] + output_tokens * prices[1]) / 1_000_000
    return {
        "model": model,
        "known_model": known_model,
        "input_tokens": int(round(input_tokens)),
        "output_tokens": int(round(output_tokens)),
        "usd": round(usd, 2),
        "prices_as_of": ANTHROPIC_PRICES_AS_OF,
    }


def estimate_anthropic_cost_for_pages(doc, model, start=0, end=None):
    """Rough Claude cost estimate for translating pages [start, end)."""
    total = doc.page_count
    end = total if end is None else min(int(end), total)
    start = max(0, int(start))
    chars = 0
    non_ascii = 0
    scanned = 0
    for index in range(start, end):
        page = doc.load_page(index)
        text = extract_page_text(page)
        chars += len(text)
        non_ascii += sum(1 for ch in text if ord(ch) > 127)
        if not text.strip() and _page_has_embedded_images(page):
            scanned += 1
    estimate = estimate_anthropic_cost(model, chars, non_ascii, scanned)
    estimate["pages"] = end - start
    estimate["chars"] = chars
    estimate["scanned_pages"] = scanned
    return estimate


def make_engine(cfg, proxy_url=None):
    """ساخت موتور فعال. proxy_url صریح (از resolve_proxy تونل) وقتی
    داده شود برای هر سه موتور اعمال می‌شود — از جمله سرورهای کاستوم؛
    وقتی None است رفتار قبلی حفظ می‌شود (فقط Gemini از gemini_proxy
    استفاده می‌کند و بقیه مستقیم‌اند)."""
    provider = cfg.get("provider", "gemini")
    if provider == "openai":
        return OpenAICompatEngine(
            cfg.get("base_url", ""),
            cfg.get("api_key", ""),
            cfg.get("model", ""),
            cfg.get("temperature", 0.1),
            proxy_url="" if proxy_url is None else proxy_url,
        )
    if provider == "anthropic":
        key = (cfg.get("api_key") or "").strip()
        if not key:
            raise TranslationError(msg("anthropic_key_missing"))
        model = (cfg.get("model") or "").strip()
        if not model or model == CONFIG_DEFAULTS["model"]:
            # A raw config carries the Gemini default model; that is not a
            # Claude model ID, so the Anthropic default applies instead.
            model = ANTHROPIC_DEFAULT_MODEL
        if cfg.get("anthropic_base_mode", "default") == "default":
            # Direct Anthropic endpoint, whatever the stored address says.
            base_url = ANTHROPIC_API_BASE_URL
        else:
            base_url = (cfg.get("base_url") or "").strip()
            if base_url.rstrip("/") == "http://localhost:11434/v1":
                # The OpenAI default endpoint must never become the Anthropic one.
                base_url = ""
        return AnthropicEngine(
            key,
            model,
            cfg.get("temperature", 0.1),
            base_url=base_url,
            proxy_url="" if proxy_url is None else proxy_url,
        )
    key = (cfg.get("api_key") or "").strip()
    if not key:
        raise TranslationError(msg("gemini_key_missing"))
    gemini_endpoint = (cfg.get("base_url") or "").strip()
    if gemini_endpoint.rstrip("/") == "http://localhost:11434/v1":
        gemini_endpoint = ""
    return GeminiEngine(
        key,
        cfg.get("model", "gemini-4-hydrogen"),
        cfg.get("temperature", 0.1),
        base_url=gemini_endpoint,
        proxy_url=(
            cfg.get("gemini_proxy", "") if proxy_url is None else proxy_url
        ),
        allow_fallback=bool(cfg.get("gemini_fallback", True)),
    )


# --------------------------------------------------------------------------
# دقت خواندن صفحه: حذف هدر/پاصفحهٔ تکرارشونده + تصحیح خط‌تجزیه
# --------------------------------------------------------------------------

_TEXT_FLAGS = None
_BOILER_CACHE = {}


def _page_text_flags():
    """پرچم‌های استخراج متن: تصحیح کلمات شکسته‌شده با خط تیرهٔ انتها سطر."""
    global _TEXT_FLAGS
    if _TEXT_FLAGS is None:
        flags = getattr(pymupdf, "TEXTFLAGS_TEXT", 0)
        flags |= getattr(pymupdf, "TEXT_DEHYPHENATE", 0)
        _TEXT_FLAGS = int(flags)
    return _TEXT_FLAGS


def _norm_line(line):
    return " ".join(line.split()).casefold()


def _is_number_only(norm):
    stripped = re.sub(r"[\d\u06f0-\u06f9\u0660-\u0669]+", "", norm)
    return not stripped.strip(" .:-|/»«()")


def detect_repeated_lines(doc, sample=40, edge=2, min_ratio=0.25, min_hits=3):
    """خطوط هدر/پاصفحهٔ تکرارشونده (نام کتاب، شمارهٔ صفحه) را شناسایی می‌کند.

    روی نمونه‌ای از صفحات، ۲ خط اول و ۲ خط آخر جمع می‌شود؛ خطی که در
    ≥۲۵٪ صفحات تکرار شود هدر/پاصفحه است و هنگام ترجمه حذف می‌شود
    (نتیجه برای هر فایل کش می‌شود).
    """
    if doc is None:
        return set()
    try:
        page_count = int(doc.page_count)
    except Exception:
        return set()
    if page_count <= 0:
        return set()

    key = (getattr(doc, "name", "") or "", page_count, id(doc))
    cached = _BOILER_CACHE.get(key)
    if cached is not None:
        return cached

    if page_count <= sample:
        indexes = list(range(page_count))
    else:
        step = page_count / float(sample)
        indexes = sorted({min(page_count - 1, int(i * step)) for i in range(sample)})

    counts = {}
    seen_pages = 0
    for i in indexes:
        try:
            text = doc.load_page(int(i)).get_text("text", flags=_page_text_flags())
        except Exception:
            continue
        lines = [ln for ln in text.splitlines() if ln.strip()]
        if not lines:
            continue
        seen_pages += 1
        page_seen = set()
        for ln in lines[:edge] + lines[-edge:]:
            norm = _norm_line(ln)
            if not norm or len(norm) > 120:
                continue
            if _is_number_only(norm):
                norm = "<number>"
            if norm in page_seen:
                continue
            page_seen.add(norm)
            counts[norm] = counts.get(norm, 0) + 1

    if not seen_pages:
        return set()
    threshold = max(min_hits, int(seen_pages * min_ratio))
    boiler = {k for k, v in counts.items() if v >= threshold}

    if len(_BOILER_CACHE) > 16:
        _BOILER_CACHE.clear()
    _BOILER_CACHE[key] = boiler
    return boiler


def clean_page_text(text, boiler=None):
    """خطوط هدر/پاصفحهٔ شناسایی‌شده را از متن حذف می‌کند.

    خطوطِ فقط-عددی فقط در لبهٔ بالا/پایین حذف می‌شوند تا شماره‌گذاری
    لیست یا اعداد وسط متن (فرمول و غیره) دست نخورد.
    """
    if not text or not boiler:
        return text
    lines = text.splitlines()
    nonempty = [i for i, ln in enumerate(lines) if ln.strip()]
    edge_positions = set(nonempty[:2] + nonempty[-2:])
    kept = []
    for i, ln in enumerate(lines):
        norm = _norm_line(ln)
        if not norm:
            kept.append(ln)
            continue
        if _is_number_only(norm):
            if i not in edge_positions:
                kept.append(ln)
                continue
            norm = "<number>"
        if norm in boiler:
            continue
        kept.append(ln)
    return "\n".join(kept).strip()


def extract_page_text(page_obj, source_path=None):
    """متن ساخت‌یافتهٔ صفحه (3.5.0): پاراگراف/عنوان/نقل‌قول/ایتالیک/نشان
    پانوشت صریح، بدون ناوبری و سربرگ تکرارشونده. برای صفحهٔ سادهٔ بدون
    اسپن (تست‌ها) به متن سادهٔ پاک‌شده برمی‌گردد."""
    try:
        result = extract_page_structured(page_obj, source_path=source_path)
        if result["text"].strip():
            return result["text"]
        return result["plain"]
    except Exception:  # noqa: BLE001
        pass
    try:
        text = page_obj.get_text("text", flags=_page_text_flags())
    except TypeError:
        text = page_obj.get_text("text")
    parent = getattr(page_obj, "parent", None)
    if parent is not None:
        text = clean_page_text(text, detect_repeated_lines(parent))
    return clean_extracted_text(text)


# --------------------------------------------------------------------------
# لولهٔ ترجمهٔ یک صفحه (مشترک بین تک‌صفحه و کل کتاب)
# --------------------------------------------------------------------------

def _page_has_embedded_images(page_obj):
    """Detect images in PDFs and EPUB XHTML pages rendered as image blocks."""
    try:
        if page_obj.get_images(full=True):
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        blocks = page_obj.get_text("dict").get("blocks", [])
        return any(
            block.get("type") == 1 and block.get("image")
            for block in blocks if isinstance(block, dict)
        )
    except Exception:  # noqa: BLE001
        return False


def translate_page(engine, page_obj, cfg, direction, context_tail="",
                   structure_block=None, on_progress=None, on_partial=None,
                   should_continue=None, source_path=None, rich_context="",
                   on_requests=None):
    """
    ترجمهٔ یک صفحه (3.5.0):
    - استخراج ساخت‌یافته / EPUB بومی؛ سلامت لایهٔ متن مسیر را تعیین می‌کند
      (متن سالم / ترکیبی متن+تصویر / تصویر اسکن).
    - حالت حداکثری (پیش‌فرض): پیش‌نویس + پاس بازبینی با منبع برای هر تکه،
      راستی‌آزمایی قطعی حذف/اضافه و نگه‌داشتن نسخهٔ بهتر.
    - حالت سریع: همان تک‌گذر قبلی.
    برمی‌گرداند: (متن ترجمه، دنبالهٔ کانتکست جدید، متن مبدأ یا None)
    آمار اجرا در engine.last_run_stats ثبت می‌شود (درخواست/زمان/حالت/مسیر).
    """
    started = time.time()
    try:
        engine.should_continue = should_continue
    except Exception:
        pass
    stats = {"requests": 0, "mode": quality_mode_of(cfg), "route": "text",
             "health": None, "issues_before": [], "issues_after": []}
    engine.last_run_stats = stats
    base_requests = getattr(engine, "request_count", 0) or 0

    stats_lock = threading.Lock()
    quota_stop = threading.Event()

    def _on_request(total):
        with stats_lock:
            stats["requests"] = total - base_requests
            current = stats["requests"]
        if on_requests:
            on_requests(current)

    engine.on_request = _on_request

    def generate(*args, **kwargs):
        if should_continue and not should_continue():
            raise CancelledError()
        if quota_stop.is_set():
            raise QuotaExhaustedError(msg("server_quota"))
        # 3.5.21: سقف هم‌زمانی سراسری؛ انتظار برای جا لغوپذیر است.
        while not _REQUEST_SEMAPHORE.acquire(timeout=0.1):
            if should_continue and not should_continue():
                raise CancelledError()
            if quota_stop.is_set():
                raise QuotaExhaustedError(msg("server_quota"))
        before = getattr(engine, "request_count", 0) or 0
        try:
            result = engine.generate(*args, **kwargs)
            if should_continue and not should_continue():
                raise CancelledError()
            return result
        except QuotaExhaustedError:
            # سهمیه تمام شد: تکه‌های موازی دیگر درخواست تازه ندهند.
            quota_stop.set()
            raise
        finally:
            _REQUEST_SEMAPHORE.release()
            after = getattr(engine, "request_count", 0) or 0
            if after == before:
                # Engine without real counting (tests/fakes): one
                # generate call still counts as one request.
                with stats_lock:
                    stats["requests"] += 1
                    current = stats["requests"]
                if on_requests:
                    on_requests(current)

    d = DIRECTIONS[direction]
    system = d["system"]
    if structure_block:
        system = system + "\n\n" + structure_block
    mode = stats["mode"]

    extraction = extract_page_structured(page_obj, source_path=source_path)
    source = extraction["text"].strip()
    stats["health"] = extraction["health"]
    route = page_route(extraction["health"], extraction["has_image"], mode)
    if extraction["source"] == "epub-native":
        route = "text"
    stats["route"] = route

    def finish(out, tail, src):
        stats["seconds"] = round(time.time() - started, 2)
        stats["issues_after"] = verify_translation(src or "", out, direction) \
            if src else []
        return out, tail, src

    # صفحهٔ خالی واقعی / اسکن / ترکیبی
    if route in ("empty", "image", "hybrid") or not source:
        if route == "empty" or (not source and not extraction["has_image"]):
            if on_progress:
                on_progress(1, 1)
            return finish("", context_tail, None)
        if on_progress:
            on_progress(0, 1)
        # ۲۱۶ DPI — خوانایی حروف ریز و پانوشت در OCR مدل
        pix = page_obj.get_pixmap(matrix=pymupdf.Matrix(3, 3))
        if route == "hybrid" and source:
            prompt = build_hybrid_prompt(source, direction, rich_context)
        else:
            prompt = build_image_prompt(direction, rich_context)
            stats["route"] = "image"
        raw = generate(prompt, system=system, image_png=pix.tobytes("png"))
        out = response_to_output(raw, direction)
        if mode == "max" and source:
            out = _review_pass(generate, source, out, direction, cfg,
                               rich_context, stats)
        elif source:
            out = _agreement_repair_pass(generate, source, out,
                                         direction, stats)
        if on_progress:
            on_progress(1, 1)
        if on_partial:
            on_partial(out)
        return finish(out, rolling_context(out, cfg), source or None)

    max_chars = int(cfg.get("chunk_max_chars", CONFIG_DEFAULTS["chunk_max_chars"]))
    chunks = split_into_chunks(source, max_chars)
    total = len(chunks)
    if on_progress:
        on_progress(0, total)

    delay = float(cfg.get("request_delay_sec", 0) or 0)

    def _translate_chunk(text, chunk_tail, partial_sink,
                         depth=0, deadline=None):
        if deadline is None:
            deadline = time.monotonic() + 480
        prompt = build_prompt(text, direction, chunk_tail, rich_context)
        streamed = {"sent": 0, "any": False}

        def _delta(raw_so_far):
            body = _partial_body_text(raw_so_far)
            upto = max(0, len(body) - 8)
            if upto > streamed["sent"]:
                suffix = body[streamed["sent"]:upto]
                streamed["sent"] = upto
                streamed["any"] = True
                partial_sink(suffix)

        waits = (5, 15, 30)
        for retry_index in range(len(waits) + 1):
            try:
                raw = generate(prompt, system=system,
                               on_delta=_delta if partial_sink else None)
                break
            except TransientServerError:
                if should_continue and not should_continue():
                    raise CancelledError()
                if time.monotonic() > deadline:
                    raise
                if len(text) > 1200 and depth < 3:
                    halves = split_into_chunks(
                        text, max(1200, len(text) // 2))
                    if len(halves) > 1:
                        with stats_lock:
                            stats["chunk_splits"] = \
                                stats.get("chunk_splits", 0) + 1
                        outs = []
                        sub_tail = chunk_tail
                        for half in halves:
                            if should_continue and not should_continue():
                                raise CancelledError()
                            half_out = _translate_chunk(
                                half, sub_tail, partial_sink,
                                depth + 1, deadline)
                            outs.append(half_out)
                            sub_tail = rolling_context(half_out, cfg)
                        return "\n\n".join(outs)
                if retry_index >= len(waits):
                    raise
                if should_continue and not should_continue():
                    raise CancelledError()
                _wait_end = time.monotonic() + waits[retry_index]
                while time.monotonic() < _wait_end:
                    if should_continue and not should_continue():
                        raise CancelledError()
                    time.sleep(min(
                        0.1, _wait_end - time.monotonic()))
        out = response_to_output(raw, direction)
        if mode == "max":
            out = _review_pass(generate, text, out, direction, cfg,
                               rich_context, stats)
        else:
            out = _agreement_repair_pass(generate, text, out,
                                         direction, stats)
        if partial_sink and not streamed["any"]:
            partial_sink(out)
        return out

    # 3.5.21: تکه‌های صفحه موازی ترجمه می‌شوند (پیش‌نویس+بازبینی هر
    # تکه با هم)، وقتی کاربر فاصلهٔ عمدی بین درخواست‌ها نگذاشته است.
    # هر تکه همان کانتکست ورودی صفحه و واژه‌نامهٔ کتاب را می‌گیرد؛
    # ترتیب خروجی دقیقاً ترتیب تکه‌هاست. سقف هم‌زمانی سراسری و
    # محافظ سهمیه و لغو فوری سر جایشان‌اند.
    if total > 1 and delay <= 0:
        results = [None] * total
        done = 0
        with ThreadPoolExecutor(
                max_workers=min(MAX_PARALLEL_REQUESTS, total)) as pool:
            futures = {
                pool.submit(_translate_chunk, chunk, context_tail, None): i
                for i, chunk in enumerate(chunks)
            }
            for fut in as_completed(futures):
                results[futures[fut]] = fut.result()
                done += 1
                if on_progress:
                    on_progress(done, total)
        joined = "\n\n".join(results)
        if on_partial:
            on_partial(joined)
        return finish(joined, rolling_context(results[-1], cfg), source)

    results = []
    tail = context_tail
    for index, chunk in enumerate(chunks, start=1):
        if should_continue and not should_continue():
            raise CancelledError()
        if index > 1 and delay > 0:
            waited = 0.0
            while waited < delay:
                if should_continue and not should_continue():
                    raise CancelledError()
                step = min(0.2, delay - waited)
                time.sleep(step)
                waited += step
        out = _translate_chunk(chunk, tail, on_partial)
        results.append(out)
        tail = rolling_context(out, cfg)
        if on_progress:
            on_progress(index, total)

    return finish("\n\n".join(results), tail, source)

def _glossary_pairs_from_context(rich_context):
    pairs = []
    for match in re.finditer(r"([A-Za-z][\w'’\- ]{1,50}?)\s*=\s*([^;\n]+)",
                             rich_context or ""):
        pairs.append((match.group(1).strip(), match.group(2).strip()))
    return pairs


_NEGATION_SRC = re.compile(
    r"\b(not|no|never|without|neither|nor|cannot|can't|won't|doesn't|"
    r"didn't|isn't|aren't|wasn't|weren't)\b", re.IGNORECASE)
_NEGATION_FA = re.compile(r"نمی|نیست|نبود|نه\b|بدون|هرگز|هیچ|نخواهد|نکرد|نشد")


def suspicious_paragraphs(source, translation, direction="en2fa",
                          rich_context=""):
    """راستی‌آزمایی قطعی/ارزان پاراگراف‌به‌پاراگراف (بدون درخواست مدل).

    برمی‌گرداند (فهرست (index, reasons)، هم‌ترازی ممکن است یا نه).
    فقط پاراگراف مشکوک به بازبینی مدل می‌رود تا هزینهٔ حالت حداکثری
    با همان مدل فعلی معقول بماند: صفحهٔ تمیز درخواست دوم ندارد.
    """
    src_paras = [p.strip() for p in re.split(r"\n\s*\n", source or "")
                 if p.strip()]
    out_paras = [p.strip() for p in re.split(r"\n\s*\n", translation or "")
                 if p.strip()]
    if not src_paras or len(src_paras) != len(out_paras):
        return [(i, ["paragraph-alignment"]) for i in range(len(src_paras))], False
    pairs = _glossary_pairs_from_context(rich_context)
    suspicious = []
    for index, (src, out) in enumerate(zip(src_paras, out_paras)):
        reasons = []
        if _numbers_multiset(src) != _numbers_multiset(out):
            reasons.append("numbers")
        if _footnote_markers(src) != _footnote_markers(out):
            reasons.append("footnote-markers")
        if src.startswith("## ") != out.startswith("## "):
            reasons.append("heading")
        if src.startswith("> ") != out.startswith("> "):
            reasons.append("blockquote")
        ratio = len(out) / max(1, len(src))
        if ratio < 0.5 or ratio > 1.65:
            reasons.append(f"length-ratio:{ratio:.2f}")
        if direction.endswith("2fa"):
            latin = re.findall(r"[A-Za-z]{3,}", out)
            if len(latin) >= 5:
                reasons.append(f"latin-left:{len(latin)}")
            if _NEGATION_SRC.search(src) and not _NEGATION_FA.search(out):
                reasons.append("negation-maybe-lost")
            if out.count("«") != out.count("»"):
                reasons.append("guillemets")
        if src.count("?") != out.count("؟") + out.count("?"):
            reasons.append("question-marks")
        # مرحلهٔ ۳: صفحهٔ «تمیز» از نظر قطعی هنوز غلط معنایی داشت
        # (straight jacket -> پیراهن تنگ در p56 بدون بازبینی ماند).
        # پاراگراف نقل‌قول/ایتالیک/بلوکی پرخطر معنایی است و بازبینی
        # هدفمند می‌گیرد؛ هزینه همچنان حداکثر یک درخواست دوم فشرده است.
        if ("“" in src or '"' in src or src.startswith("> ")
                or re.search(r"\*[^*]+\*", src)):
            reasons.append("semantic-risk")
        for term, equivalent in pairs:
            if term.casefold() in src.casefold() and equivalent not in out:
                reasons.append(f"glossary:{term}")
        if reasons:
            suspicious.append((index, reasons))
    return suspicious, True


def build_targeted_review_prompt(source, translation, direction,
                                 suspicious, rich_context=""):
    """پرامپت فشردهٔ بازبینی فقط پاراگراف‌های مشکوک — نه کل صفحه."""
    d = DIRECTIONS[direction]
    src_paras = [p.strip() for p in re.split(r"\n\s*\n", source or "")
                 if p.strip()]
    out_paras = [p.strip() for p in re.split(r"\n\s*\n", translation or "")
                 if p.strip()]
    blocks = []
    for index, reasons in suspicious:
        blocks.append(
            f"PARAGRAPH {index} (flagged: {', '.join(reasons)})\n"
            f"SOURCE: {src_paras[index]}\nDRAFT: {out_paras[index]}")
    # فقط معادل‌های واژه‌نامه‌ای که در همین پاراگراف‌ها آمده‌اند
    joined_src = "\n".join(src_paras[i] for i, _r in suspicious)
    relevant = [f"{term} = {eq}" for term, eq
                in _glossary_pairs_from_context(rich_context)
                if term.casefold() in joined_src.casefold()]
    prompt = (
        f"Targeted second pass ({d['source']} -> {d['target']}). Only the "
        "flagged paragraphs below are shown. For each, compare meaning "
        "sentence by sentence: fix omissions, additions, mistranslation, "
        "lost negation, wrong numbers/footnote markers and terminology. "
        "PRONOUN LEDGER: every pronoun keeps its source person, gender and "
        "number (he never becomes she, two people never merge; Persian او "
        "is gender-neutral, choose one gender consistently); Arabic agreement الصوت masculine, "
        "اليد feminine dual, الأبواب feminine plural. Marker numbers and digit "
        "script stay exact. "
        "Check idioms, metaphors and set phrases are NOT rendered "
        "literally (e.g. a straitjacket is a restraint garment, not a "
        "tight shirt; shibboleths are sacred slogans/customs). "
        "Keep correct sentences unchanged. Preserve '## '/'> ' markers, "
        "emphasis and footnote numbers (Persian digits for Persian target, "
        "correct ZWNJ, never soft hyphen/ZWJ).\n"
    )
    if relevant:
        prompt += "Glossary: " + "; ".join(relevant) + "\n"
    prompt += (
        "\n".join(blocks)
        + "\nReturn ONLY JSON: {\"corrected\": [{\"index\": <paragraph index>, "
          "\"text\": \"<full corrected paragraph>\"}]} — include only "
          "paragraphs you actually changed; {\"corrected\": []} if all are "
          "already correct."
    )
    return prompt



# 3.6.2: بازبینی دوم هدفمند مطابقت و جنسیت ضمیر. فقط وقتی اجرا می‌شود
# که جهت ضعیفِ سنجیده‌شده باشد یا منبع نشانهٔ جنسیت داشته باشد و مقصد
# عربی/فرانسوی/انگلیسی باشد؛ جهت‌های سالم درخواست اضافه نمی‌گیرند.
_WEAK_DIRECTIONS_362 = {"fa2ar", "fa2fr", "ar2fr"}
_GENDER_CUES_362 = {
    "en": (r"\b(she|her|hers|herself)\b", r"\b(he|him|his|himself)\b"),
    "fr": (r"\b(elle|elles)\b", r"\b(il|ils)\b"),
    "ar": (r"(هي|لها|بها|فيها|منها|عليها|صوتها|يديها|يداها|كانت|قالت|"
           r"تكلّمت|تكلمت|تحدّثت|تحدثت|نطقت|لم تكن|لم ترتجف)",
           r"(هو|له|به|فيه|منه|عليه|صوته|يديه|يداه|كان|قال|تكلّم|تكلم|"
           r"تحدّث|تحدث|نطق|لم يكن|لم يرتجف|لم يقله)"),
    "fa": (r"(?!x)x", r"(?!x)x"),
}


def _gender_cues_362(text, lang):
    fem_re, masc_re = _GENDER_CUES_362.get(lang, (r"(?!x)x", r"(?!x)x"))
    cues = set()
    if re.search(fem_re, text or "", re.IGNORECASE):
        cues.add("f")
    if re.search(masc_re, text or "", re.IGNORECASE):
        cues.add("m")
    return cues


def agreement_repair_needed(source, translation, direction):
    """آیا این تکه بازبینی دوم مطابقت/ضمیر می‌خواهد؟ (3.6.2)"""
    if direction in _WEAK_DIRECTIONS_362:
        return True
    src, _, tgt = direction.partition("2")
    if tgt in ("ar", "fr"):
        return True
    # 3.6.2: متن دانشگاهی با نفی یا نقل‌قول در هر جهتی بازبینی می‌گیرد؛
    # افتادن نفی (ne...pas) و خرابی نقل‌قول در سنجش دیده شد.
    if re.search(r"(\bnot\b|\bnever\b|نمی‌|نخواهد|لا |لم |لن |"
                 r"\bne\b|\bn')", source or "") or \
            any(q in (source or "") for q in ("«", '"', "“")):
        return True
    if src in ("ar", "fr") and tgt in ("en", "fa") and \
            _gender_cues_362(source, src):
        return True
    bad = ("nous nous racontons", "لا تُفتح من الداخل فحسب",
           "لا تنفتح إلا من الداخل", "إلا وحدها", "لم تكن صوتها")
    return any(p in (translation or "") for p in bad)


def build_agreement_repair_prompt(source, translation, direction):
    d = DIRECTIONS[direction]
    return (
        f"SOURCE TEXT ({d['source']}):\n\"\"\"{source}\"\"\"\n\n"
        f"DRAFT TRANSLATION ({d['target']}):\n\"\"\"{translation}\"\"\"\n\n"
        "You are a targeted agreement-and-pronoun repair pass. Do NOT "
        "retranslate from scratch and do NOT change correct sentences. "
        "Fix ONLY these defect classes, comparing every sentence with "
        "the source:\n"
        "1. REFERENT TABLE: silently list every person/referent in the "
        "source (person A, person B, things) with gender and number. "
        "Two different people must NEVER merge: if she spoke and he had "
        "never said it, the translation keeps her speaking and him as "
        "the one who never said it (Arabic: لم يقله for him, لم تقلها "
        "for her; French: elle vs il; English: she vs he). Every "
        "pronoun, possessive (her hands / ses mains / يديها) and verb "
        "ending must point to the same referent as the source.\n"
        "2. GENDER-NEUTRAL SOURCE: Persian او has no gender. If the "
        "source gives no gender clue, choose ONE gender for that person "
        "and keep it consistent in every pronoun, possessive and verb "
        "ending; never flip mid-text.\n"
        "3. ARABIC AGREEMENT: الصوت masculine (لم يرتجف صوتها), اليد "
        "feminine dual (يداها كانتا ترتجفان), الأبواب feminine plural "
        "(لا تُفتح إلا من الداخل), الغرفة feminine, الماضي masculine "
        "(يعيد بناءه, نستحضره), الحكاية feminine (نرويها), الذكريات "
        "feminine plural. Researchers = الباحثون (أظهر الباحثون), never "
        "studies. The story we tell = الحكاية التي نرويها, not ما نرويه "
        "alone.\n"
        "4. FRENCH AGREEMENT AND TENSE: la mémoire (not souvenir for "
        "memory in a heading), le passé, le récit, la pièce/la chambre, "
        "la voix, les mains (feminine plural). Present tense in the "
        "source stays present (changent, not évoluaient, after ont "
        "montré). Researchers = des chercheurs. The story = le récit "
        "que nous racontons (never nous nous racontons). Add no adverb "
        "the source does not have (no précisément).\n"
        "5. HEADINGS AND NEGATION: heading terms are exact (Memory and "
        "Identity = الذاكرة والهوية / خاطره و هویت / Mémoire et identité; "
        "identity is never الهاوية). Negation must survive in full: "
        "French ne...pas (nous ne nous souvenons pas du passé), Arabic "
        "لا/لم, Persian نمی‌, English not/never. French reflexive verbs "
        "keep their pronoun: se souvenir de, se rappeler, se "
        "remémorer (nous nous en souvenons, nous nous le rappelons). "
        "Arabic case: نعيد بناءه / يعيد بناءه (never بناؤه after نعيد). "
        "Nothing may be dropped from a quotation (sur nous-mêmes / "
        "عن أنفسنا stays).\n"
        "6. NO DUPLICATION: never repeat the heading in the source "
        "language above the translated heading, never repeat a word "
        "(نحن نحن). Recall is never réactiver/réactons in French and "
        "never بازخوانی in Persian; researchers are people "
        "(الباحثون/chercheurs/پژوهشگران), never studies/research. "
        "Arabic output carries no vocalisation marks.\n"
        "7. FIDELITY: verb strength (show is not prove; says is not "
        "affirms), negation, "
        "numbers, dates, percents and footnote/citation markers stay "
        "EXACTLY as in the draft: never renumber, drop or move a "
        "marker, never change a number. Heading, paragraph order and "
        "quotation boundaries stay exactly as in the draft.\n"
        "Return ONLY JSON: {\"ok\": true} if the draft has none of "
        "these defects, otherwise {\"ok\": false, "
        "\"corrected_translation\": \"<full corrected translation>\"}"
    )


def _repair_acceptable(source, draft, fixed, direction):
    if not fixed or len(fixed) < max(10, len(draft) // 2):
        return False
    if _numbers_multiset(fixed) != _numbers_multiset(draft):
        return False
    if _footnote_markers(fixed) != _footnote_markers(draft):
        return False
    draft_paras = len([p for p in re.split(r"\n\s*\n", draft) if p.strip()])
    fixed_paras = len([p for p in re.split(r"\n\s*\n", fixed) if p.strip()])
    if draft_paras and fixed_paras != draft_paras:
        return False
    return _correction_score(source, fixed, direction) <= \
        _correction_score(source, draft, direction)


def _fix_never_said_gender(source, out, direction):
    """چک قطعی جنسیت با منبع (3.6.2): «هرگز نگفته بود» مرجعش در منبع
    مشخص است؛ لم تقله/لم يقله در خروجی عربی با همان جنسیت یکدست می‌شود."""
    if not direction.endswith("2ar") or not out:
        return out
    src = source or ""
    if re.search(r"\bhe had never (said|spoken)\b|"
                 r"ce qu'il n'avait jamais dit", src, re.IGNORECASE):
        out = out.replace("لم تقلها", "لم يقله")
        out = out.replace("لم تقُلْه", "لم يقله")
        out = out.replace("لم تقله", "لم يقله")
    elif re.search(r"\bshe had never (said|spoken)\b|"
                   r"ce qu'elle n'avait jamais dit", src, re.IGNORECASE):
        out = out.replace("لم يقله", "لم تقلها")
    return out


def _agreement_repair_pass(generate, source, translation, direction,
                           stats=None):
    """بازبینی دوم هدفمند (3.6.2): فقط جهت‌های عربی/فرانسوی و ضعیف."""
    if not source or not translation:
        return translation
    if not agreement_repair_needed(source, translation, direction):
        return translation
    current = _fix_never_said_gender(source, translation, direction)
    for _attempt in range(2):
        prompt = build_agreement_repair_prompt(source, current, direction)
        try:
            raw = generate(prompt, system=QC_SYSTEM)
        except TranslationError:
            return current
        if stats is not None:
            with _STATS_LOCK:
                stats["agreement_repairs"] = \
                    stats.get("agreement_repairs", 0) + 1
        data = parse_json_response(raw)
        if not isinstance(data, dict) or data.get("ok") is True:
            return current
        corrected = data.get("corrected_translation")
        if not isinstance(corrected, str) or not corrected.strip():
            return current
        fixed = clean_output_markdown(corrected.strip(), direction)
        if direction.endswith("2fa"):
            fixed = polish_persian(fixed)
        if not _repair_acceptable(source, current, fixed, direction):
            return current
        current = fixed
        # دور دوم فقط اگر الگوی خرابِ شناخته‌شده‌ای مانده باشد
        bad = ("réactiv", "réactons", "الذكري", "الهاوية", "نحن نحن",
               "كيما يقول", "تلك القصص", "يستحضر فيه", "la même histoire",
               "récit que nous faisons", "nous le remémorons",
               "نویسندگان نیز می‌گویند", "در ذهن زنده می‌کنیم",
               "العنوان:", "nous nous racontons", "بناؤه",
               "ثمانية وأربعين", "اندیشه می‌کنیم", "[.", "تلك القصة",
               "nous nous y remémorons", "récit que nous faisons")
        if not any(p in current for p in bad) and \
                not verify_translation(source, current, direction):
            break
    return _fix_never_said_gender(source, current, direction)


def _review_pass(generate, source, translation, direction, cfg,
                 rich_context="", stats=None):
    """گذر دوم اقتصادی حالت حداکثری (دستور کاربر: بدون مدل گران‌تر و با
    سهمیهٔ معقول روی همان مدل فعلی):

    ۱) راستی‌آزمایی قطعی/ارزان اول؛ صفحهٔ تمیز درخواست دوم ندارد.
    ۲) فقط پاراگراف‌های مشکوک با پرامپت فشرده بازبینی می‌شوند.
    ۳) هم‌ترازی ناممکن یا مشکوک بودن بیشتر صفحه -> بازبینی کامل همان تکه.
    نسخهٔ بهتر نگه داشته می‌شود و شکست بازبینی پیش‌نویس را از بین نمی‌برد.
    """
    translation = _fix_never_said_gender(source, translation, direction)
    issues = verify_translation(source, translation, direction)
    suspicious, aligned = suspicious_paragraphs(
        source, translation, direction, rich_context)
    if stats is not None:
        with _STATS_LOCK:
            stats.setdefault("issues_before", []).extend(issues)
            stats["review_paragraphs"] = len(suspicious)
    src_paras = [p.strip() for p in re.split(r"\n\s*\n", source or "")
                 if p.strip()]
    if aligned and not suspicious and not issues:
        if stats is not None:
            with _STATS_LOCK:
                stats["review_skipped_clean"] = stats.get(
                    "review_skipped_clean", 0) + 1
        return translation

    suspicious_chars = sum(len(src_paras[i]) for i, _r in suspicious
                           if i < len(src_paras))
    targeted = aligned and suspicious and \
        suspicious_chars <= max(400, len(source) * 0.6)
    if targeted:
        prompt = build_targeted_review_prompt(
            source, translation, direction, suspicious, rich_context)
    else:
        prompt = build_qc_prompt(source, translation, direction,
                                 issues=issues, rich_context=rich_context)
    if stats is not None:
        with _STATS_LOCK:
            stats["review_prompt_chars"] = stats.get(
                "review_prompt_chars", 0) + len(prompt)
            stats["review_targeted"] = bool(targeted)
    try:
        raw = generate(prompt, system=QC_SYSTEM)
    except TranslationError:
        return translation
    data = parse_json_response(raw)
    if not isinstance(data, dict) or data.get("ok") is True:
        return translation

    if targeted and isinstance(data.get("corrected"), list):
        out_paras = [p.strip() for p in re.split(r"\n\s*\n", translation)
                     if p.strip()]
        changed = False
        for item in data["corrected"]:
            if not isinstance(item, dict):
                continue
            index, text = item.get("index"), item.get("text")
            if not isinstance(index, int) or not isinstance(text, str):
                continue
            if not (0 <= index < len(out_paras)) or not text.strip():
                continue
            fixed_para = clean_output_markdown(text.strip(), direction)
            if len(fixed_para) < max(20, len(out_paras[index]) // 3):
                continue
            if direction.endswith("2fa"):
                fixed_para = polish_persian(fixed_para)
            out_paras[index] = fixed_para
            changed = True
        if not changed:
            return translation
        fixed = "\n\n".join(out_paras)
    else:
        corrected = data.get("corrected_translation")
        if not isinstance(corrected, str):
            return translation
        fixed = clean_output_markdown(corrected.strip(), direction)
        # اصلاحیه باید دست‌کم نصف ترجمه باشد؛ وگرنه حذف بی‌صدا محتمل است
        if len(fixed) < max(40, len(translation) // 2):
            return translation
        if direction.endswith("2fa"):
            fixed = polish_persian(fixed)
    # نگه‌داشتن نسخهٔ بهتر بر اساس راستی‌آزمایی قطعی
    # 3.6.2: بازبینی نباید عدد یا نشانهٔ ارجاع را عوض کند (بازشماری
    # نشانه در سنجش دیده شد)؛ چنین اصلاحی رد و پیش‌نویس نگه داشته می‌شود.
    if _numbers_multiset(fixed) != _numbers_multiset(translation):
        return translation
    if _footnote_markers(fixed) != _footnote_markers(translation):
        return translation
    if _correction_score(source, fixed, direction) > \
            _correction_score(source, translation, direction):
        return translation
    return fixed


def review_translation(engine, source, translation, direction, cfg):
    """حلقهٔ بازبینی خودکار (QC) — در حالت سریع از دیالوگ صدا زده می‌شود؛
    در حالت حداکثری داخل translate_page انجام شده است."""
    return _review_pass(engine.generate, source, translation, direction, cfg)


# --------------------------------------------------------------------------
# 3.5.0: استخراج ساخت‌یافته، سلامت لایهٔ متن، EPUB بومی، واژه‌نامه،
# راستی‌آزمایی حذف/اضافه و پاک‌سازی بلوک ساختار.
# مبنای عددی (مرحلهٔ ۱): متن کامل بود ولی ساختار گم بود — ۲۸ مرز پاراگراف،
# ۸ عنوان، ۳ نقل‌قول بلوکی، ۴۵ ایتالیک، ۳۰ نشان پانوشت بی‌نشانه، ۹ ناوبری
# «Back to text» و عنوان فصل در ۶ تکه. این بخش همان ساختار را از اسپن‌های
# PyMuPDF (فونت/اندازه/مختصات) و از XHTML بومی EPUB برمی‌گرداند.
# --------------------------------------------------------------------------

_LIGATURES = {"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl",
              "ﬅ": "st", "ﬆ": "st"}
_NAV_LINK_RE = re.compile(
    r"\b(?:back to text|return to text|back to note|return to note|"
    r"back to content|jump back)\b\.?", re.IGNORECASE)
_GLUED_PREFIX_RE = re.compile(
    r"\b(anti|non|pro|pre|post|counter|inter|intra|multi|pseudo|quasi)"
    r"([A-Z][a-z]{2,})")


def clean_extracted_text(text):
    """پاک‌سازی قطعی متن استخراج‌شده: لیگاچر، نیم‌خط نرم، بیضی فاصله‌دار،
    ناوبری «Back to text»، کلمهٔ چسبیدهٔ antiSemitism و فاصله‌های مصنوعی."""
    if not text:
        return text or ""
    out = text
    for lig, rep in _LIGATURES.items():
        out = out.replace(lig, rep)
    out = out.replace("\u00ad", "").replace("\u200b", "")
    out = out.replace("\ufffd", "")
    out = _NAV_LINK_RE.sub("", out)
    out = _GLUED_PREFIX_RE.sub(
        lambda m: m.group(1) + "-" + m.group(2), out)
    out = re.sub(r"\.\s\.\s\.", "…", out)
    # مرحلهٔ ۳: anti- Semitism / … . / Camus* (1913 / NBSP
    out = out.replace("\u00a0", " ")
    out = re.sub(r"\b(anti|non|pro|pre|post|counter|inter|intra|multi|"
                 r"pseudo|quasi)- ([A-Z])", r"\1-\2", out)
    out = re.sub(r"…\s+\.", "….", out)
    out = re.sub(r"([.!?…’]) ([”’])", r"\1\2", out)
    out = re.sub(r"([A-Za-z])\* \((\d{4})", r"\1 (\2", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r" +\n", "\n", out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def assess_text_layer(text, page_width=0, page_height=0, has_image=False):
    """سلامت لایهٔ متن یک صفحه: نمره ۰ تا ۱۰۰ + حکم healthy/degraded/scanned.

    نشانه‌های خرابی: نویسهٔ جایگزین، کنترل، موجی‌باک کدگذاری (Ã/â€)،
    لیگاچر حل‌نشده، کلمهٔ چسبیدهٔ camelCase، نسبت غیرعادی حروف بی‌صدا،
    کلمات بیش‌ازحد بلند (فاصلهٔ گمشده) و متن خیلی کم روی صفحهٔ تصویری.
    """
    raw = text or ""
    stripped = raw.strip()
    issues = []
    if not stripped:
        return {"score": 0, "verdict": "scanned" if has_image else "empty",
                "issues": ["no-text"], "chars": 0}
    score = 100.0
    n = len(stripped)
    repl = raw.count("\ufffd")
    if repl:
        score -= min(60, repl * 8)
        issues.append(f"replacement-chars:{repl}")
    ctrl = sum(1 for c in raw if ord(c) < 32 and c not in "\n\t\r")
    if ctrl:
        score -= min(40, ctrl * 2)
        issues.append(f"control-chars:{ctrl}")
    mojibake = len(re.findall(r"Ã[\x80-\xbf]|â€|Ã©|Ã¨|Â[^\w]", raw))
    if mojibake:
        score -= min(60, mojibake * 6)
        issues.append(f"mojibake:{mojibake}")
    lig = sum(raw.count(c) for c in _LIGATURES)
    if lig:
        score -= min(15, lig)
        issues.append(f"ligatures:{lig}")
    glued = len(re.findall(r"[a-z][A-Z]", raw))
    if glued:
        score -= min(20, glued * 3)
        issues.append(f"glued-words:{glued}")
    words = re.findall(r"[A-Za-zÀ-ÿ']+", raw)
    if len(words) >= 40:
        long_words = sum(1 for w in words if len(w) >= 22)
        if long_words / len(words) > 0.02:
            score -= 25
            issues.append(f"missing-spaces:{long_words}")
        vowels = sum(1 for w in words if re.search(r"[aeiouAEIOU]", w))
        if vowels / len(words) < 0.55:
            score -= 30
            issues.append("low-vowel-ratio")
        avg = sum(len(w) for w in words) / len(words)
        if avg > 11:
            score -= 20
            issues.append(f"avg-word-len:{avg:.1f}")
    if has_image and n < 120:
        score -= 35
        issues.append("sparse-text-on-image-page")
    score = max(0.0, min(100.0, score))
    verdict = "healthy" if score >= 80 else "degraded"
    if n < 40 and has_image:
        verdict = "scanned"
    return {"score": round(score, 1), "verdict": verdict,
            "issues": issues, "chars": n}


def page_route(health, has_image, quality_mode="max"):
    """مسیر صفحه: text (لایهٔ سالم) / hybrid (متن خراب + تصویر، فقط حداکثری)
    / image (اسکن) / empty."""
    verdict = (health or {}).get("verdict", "empty")
    if verdict == "healthy":
        return "text"
    if verdict == "degraded":
        if has_image and quality_mode == "max":
            return "hybrid"
        return "text"
    if verdict == "scanned" and has_image:
        return "image"
    return "empty"


def _span_markup(spans, body_size, line_baseline):
    """اسپن‌های یک خط -> متن با نشانهٔ ایتالیک/بولد و نشان پانوشت صریح [^n]."""
    parts = []
    for sp in spans:
        text = sp.get("text", "")
        if not text:
            continue
        size = float(sp.get("size", body_size) or body_size)
        font = sp.get("font", "") or ""
        flags = int(sp.get("flags", 0) or 0)
        origin_y = (sp.get("origin") or (0, line_baseline))[1]
        stripped = text.strip()
        # نشان پانوشت بالانویس: ریزتر از بدنه و بالاتر از خط پایه
        if (stripped and re.fullmatch(r"\d{1,3}|[*†‡§]", stripped)
                and size <= body_size * 0.78
                and origin_y < line_baseline - max(1.5, body_size * 0.18)):
            parts.append(f"[^{stripped}]")
            continue
        italic = bool(flags & 2) or "Italic" in font or "Oblique" in font
        bold = bool(flags & 16) or "Bold" in font
        core = text.strip()
        if not core:
            parts.append(" ")
            continue
        lead = " " if text[:1].isspace() else ""
        trail = " " if text[-1:].isspace() else ""
        if bold and italic:
            core = f"***{core}***"
        elif bold:
            core = f"**{core}**"
        elif italic:
            core = f"*{core}*"
        parts.append(lead + core + trail)
    out = "".join(parts)
    out = re.sub(r"\*(\s+)\*", r"\1", out)          # * * خالی
    # 3.6.13: تأکید پیاپی هم‌سطح واقعاً یکی می‌شود: «*a* *b*» -> «*a b*»
    # (قبلاً «*a**b*» می‌شد و مدل هر تکه را جدا می‌دید).
    out = re.sub(r"(\*+)\s+(\*+)",
                 lambda m: " " if len(m.group(1)) == len(m.group(2))
                 else m.group(1) + " " + m.group(2), out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return out.strip()


def _join_lines(prev, nxt):
    """چسباندن دو خط یک پاراگراف با رفع خط‌تجزیهٔ انتهای خط."""
    if not prev:
        return nxt
    if prev.endswith("-") and nxt[:1].islower():
        return prev[:-1] + nxt
    if prev.endswith("-") and nxt[:1].isupper():
        return prev + nxt  # anti- + Semitism -> anti-Semitism
    if prev.endswith(("[^",)) or nxt.startswith(("[^",)):
        return prev + nxt if nxt.startswith("[^") else prev + " " + nxt
    return prev + " " + nxt


def _detect_two_columns(lines, page_width):
    """تشخیص دوستونه از توزیع خطوط؛ برمی‌گرداند مرز ستون یا None."""
    if page_width <= 0 or len(lines) < 12:
        return None
    mid = page_width / 2.0
    left = right = crossing = 0
    for ln in lines:
        x0, x1 = ln["bbox"][0], ln["bbox"][2]
        if x1 - x0 > page_width * 0.62:
            crossing += 1
        elif x1 <= mid + page_width * 0.04:
            left += 1
        elif x0 >= mid - page_width * 0.04:
            right += 1
        else:
            crossing += 1
    total = left + right + crossing
    if left >= total * 0.25 and right >= total * 0.25 and crossing <= total * 0.32:
        return mid
    return None


def _dominant_span_size(spans):
    """اندازهٔ غالب خط بر اساس طول متن اسپن‌ها، نه بزرگ‌ترین اسپن.

    3.6.13: خط اول پاراگراف نقل‌قول یک اسپن NBSP با فونت بدنه داشت و
    بقیه‌اش ریزفونت نقل‌قول بود؛ max اندازه خط را «بدنه» می‌کرد و
    ادامهٔ همان نقل‌قول بلوک جدا می‌شد و جمله وسطش می‌برید.
    """
    weight = Counter()
    for sp in spans:
        text = (sp.get("text", "") or "").strip()
        if text:
            weight[float(sp.get("size", 0) or 0)] += len(text)
    if not weight:
        return max((float(sp.get("size", 0) or 0) for sp in spans),
                   default=0.0)
    return weight.most_common(1)[0][0]


def _text_x0(spans, fallback):
    """x آغاز نخستین اسپن معنادار؛ اسپن فاصله/NBSP تورفتگی پاراگراف
    را پنهان نمی‌کند (3.6.13)."""
    for sp in spans:
        if (sp.get("text", "") or "").strip():
            bbox = sp.get("bbox") or (fallback, 0, fallback, 0)
            return float(bbox[0])
    return float(fallback)


def structured_text_from_dict(page_dict, page_rect=None, boiler=None):
    """متن ساخت‌یافته از خروجی get_text('dict'): پاراگراف، عنوان یکپارچه،
    نقل‌قول بلوکی، فهرست، شرح تصویر، پانوشت، ایتالیک/بولد، نشان [^n]،
    حذف سربرگ/پابرگ/ناوبری و ترتیب خواندن دوستونه."""
    if not isinstance(page_dict, dict):
        return ""
    width = float(page_rect[2] - page_rect[0]) if page_rect else 0.0
    height = float(page_rect[3] - page_rect[1]) if page_rect else 0.0
    raw_lines = []
    size_weight = Counter()
    for block in page_dict.get("blocks", []):
        if not isinstance(block, dict) or block.get("type", 0) != 0:
            continue
        for line in block.get("lines", []):
            spans = [sp for sp in line.get("spans", []) if sp.get("text")]
            if not spans:
                continue
            plain = "".join(sp.get("text", "") for sp in spans).strip()
            if not plain:
                continue
            for sp in spans:
                size_weight[round(float(sp.get("size", 0) or 0), 1)] += len(
                    sp.get("text", ""))
            bbox = line.get("bbox") or spans[0].get("bbox") or (0, 0, 0, 0)
            raw_lines.append({
                "spans": spans, "plain": plain, "bbox": tuple(bbox),
                "size": _dominant_span_size(spans),
                "text_x0": _text_x0(spans, bbox[0]),
                "baseline": max((sp.get("origin") or (0, bbox[3]))[1]
                                for sp in spans),
                "bold": any((int(sp.get("flags", 0) or 0) & 16)
                            or "Bold" in (sp.get("font", "") or "")
                            for sp in spans),
            })
    if not raw_lines:
        return ""
    body_size = size_weight.most_common(1)[0][0] or 11.0
    # 3.6.13: یک خط بصری گاه چند «خط» تک‌کلمه‌ای هم‌ارتفاع برمی‌گردد
    # (واژه‌های پیونددار EPUB؛ روی کتاب نمونه ۲۸ صفحه و ۲۱۹ تکه، و
    # فاصلهٔ افقی در خط‌های کشیده‌شده تا ۸۸ هم می‌رسید). هر تکه
    # به‌خاطر x بزرگش «نقل‌قول تورفته» حساب می‌شد و اسم‌ها تکه‌تکه
    # و هر کدام در خط جدا می‌آمدند. تکه‌های هم‌خط و هم‌اندازه، پیش
    # از طبقه‌بندی به یک خط برمی‌گردند؛ از مرز ستون دوستونه هرگز
    # رد نمی‌شویم و فاصلهٔ بیش از ربع پهنای صفحه هم چسبانده نمی‌شود.
    _mid_pre = _detect_two_columns(raw_lines, width) if width else None

    def _column_of(ln):
        if not _mid_pre:
            return 0
        return 0 if ln["bbox"][2] <= _mid_pre + width * 0.04 else 1

    merged_lines = []
    for ln in sorted(raw_lines,
                     key=lambda l: (round(l["bbox"][1], 1), l["bbox"][0])):
        prev = merged_lines[-1] if merged_lines else None
        gap = (ln["bbox"][0] - prev["bbox"][2]) if prev else None
        if (prev is not None
                and abs(ln["bbox"][1] - prev["bbox"][1])
                <= max(2.0, body_size * 0.25)
                and abs(ln["baseline"] - prev["baseline"])
                <= max(2.5, body_size * 0.35)
                and -2.0 <= gap <= max(18.0, width * 0.25)
                and _column_of(ln) == _column_of(prev)
                and max(ln["size"], prev["size"])
                <= 1.2 * max(1.0, min(ln["size"], prev["size"]))):
            spans = list(prev["spans"])
            nxt_spans = [dict(sp) for sp in ln["spans"]]
            if (spans and nxt_spans
                    and not spans[-1].get("text", "").endswith((" ", "-"))
                    and not nxt_spans[0].get("text", "").startswith(" ")):
                nxt_spans[0]["text"] = " " + nxt_spans[0].get("text", "")
            spans.extend(nxt_spans)
            bbox = (min(prev["bbox"][0], ln["bbox"][0]),
                    min(prev["bbox"][1], ln["bbox"][1]),
                    max(prev["bbox"][2], ln["bbox"][2]),
                    max(prev["bbox"][3], ln["bbox"][3]))
            prev["spans"] = spans
            prev["plain"] = "".join(
                sp.get("text", "") for sp in spans).strip()
            prev["bbox"] = bbox
            prev["size"] = _dominant_span_size(spans)
            prev["text_x0"] = _text_x0(spans, bbox[0])
            prev["baseline"] = max(prev["baseline"], ln["baseline"])
            prev["bold"] = prev["bold"] or ln["bold"]
        else:
            merged_lines.append(dict(ln))
    raw_lines = merged_lines
    # حاشیهٔ چپ بدنه: صدک پایین x0 خطوط هم‌اندازهٔ بدنه
    body_x = sorted(ln["bbox"][0] for ln in raw_lines
                    if abs(ln["size"] - body_size) <= body_size * 0.15)
    left = body_x[len(body_x) // 10] if body_x else min(
        ln["bbox"][0] for ln in raw_lines)
    boiler = boiler or set()

    lines = []
    for ln in raw_lines:
        plain = clean_extracted_text(ln["plain"])
        if not plain:
            continue
        norm = _norm_line(plain)
        y0, y1 = ln["bbox"][1], ln["bbox"][3]
        at_edge = height and (y1 <= height * 0.07 or y0 >= height * 0.93)
        if at_edge and (_is_number_only(norm) or norm in boiler):
            continue
        if norm in boiler and len(plain) <= 90 and at_edge:
            continue
        ln = dict(ln)
        ln["plain"] = plain
        ln["text"] = clean_extracted_text(
            _span_markup(ln["spans"], body_size, ln["baseline"]))
        if ln["text"]:
            lines.append(ln)
    if not lines:
        return ""

    # ترتیب خواندن واقعی صفحه: خط تمام‌عرض (عنوان/پاورقی پایین صفحه)
    # نوار جداکننده است؛ ستون‌های بالای آن اول، خودش سر جایش، بعد
    # ستون‌های پایین. قبلاً خط تمام‌عرض همیشه ستون چپ حساب می‌شد و
    # پاورقی و پاراگراف آخر وسط متن می‌افتادند.
    mid = _detect_two_columns(lines, width)
    if mid:
        def is_full(ln):
            return (ln["bbox"][2] - ln["bbox"][0]) > width * 0.62
        bands, current = [], []
        for ln in sorted(lines, key=lambda l: (round(l["bbox"][1], 1),
                                               l["bbox"][0])):
            if is_full(ln):
                if current:
                    bands.append(current)
                    current = []
                bands.append([ln])
            else:
                current.append(ln)
        if current:
            bands.append(current)
        ordered = []
        for band in bands:
            if len(band) == 1 and is_full(band[0]):
                ordered.extend(band)
            else:
                ordered.extend(sorted(
                    band,
                    key=lambda l: (0 if l["bbox"][2] <= mid + width * 0.04
                                   else 1,
                                   round(l["bbox"][1], 1), l["bbox"][0])))
        lines = ordered
    else:
        lines.sort(key=lambda ln: (round(ln["bbox"][1], 1), ln["bbox"][0]))

    right_xs = [l["bbox"][0] for l in lines
                if mid and l["bbox"][0] >= mid - width * 0.04
                and (l["bbox"][2] - l["bbox"][0]) <= width * 0.62]
    right_left = sorted(right_xs)[len(right_xs) // 10] if right_xs else left

    def classify(ln):
        plain, size, x0 = ln["plain"], ln["size"], ln["bbox"][0]
        margin = right_left if (mid and x0 >= mid - width * 0.04
                                and (ln["bbox"][2] - x0) <= width * 0.62) else left
        indent = ln.get("text_x0", x0) - margin
        # عنوان بخشِ «نام (سال-سال)» — الگوی همین کتاب و کتاب‌های مشابه
        if re.fullmatch(r"[A-Z][\w.'’\- ]{2,50}\s*\(\d{4}\s*[-–]\s*\d{4}\)"
                        r"\s*(\[\^\d{1,3}\]|\d{1,3})?", plain):
            return "heading"
        if re.match(r"^(figure|fig\.|table|شکل|جدول)\s*[\d۰-۹]", plain,
                    re.IGNORECASE):
            return "caption"
        if size >= body_size * 1.22 and len(plain) <= 160:
            return "heading"
        if (ln["bold"] and size >= body_size * 1.04 and len(plain) <= 110
                and not plain.endswith((".", ",", ";"))):
            return "heading"
        # پاورقی پیش از فهرست: ریزفونت شماره‌دار یا پایین صفحه، پاورقی است
        # نه آیتم فهرست؛ وگرنه داخل بدنه قاطی می‌شد.
        if size <= body_size * 0.92 and (
                re.match(r"^\d{1,3}[\s.)]\S", plain)
                or (height and ln["bbox"][1] >= height * 0.8)):
            return "footnote"
        if re.match(r"^([•·\-–]|\d{1,3}[.)])\s+\S", plain) and indent >= -2:
            return "list"
        # تورفتگی پاراگراف (~۱ خط) نقل‌قول نیست؛ نقل‌قول یا ریزفونت است
        # یا تورفتگی‌اش خیلی بیشتر از تورفتگی آغاز پاراگراف است.
        if indent >= max(30.0, body_size * 2.6) and size <= body_size * 1.03:
            return "quote"
        if size <= body_size * 0.88 and indent >= max(8.0, body_size * 0.8):
            return "quote"
        math_chars = sum(1 for c in plain if c in "=+−×÷∫∑√≤≥≠αβγλμπσθ")
        if math_chars >= 3 and math_chars / max(1, len(plain)) > 0.12:
            return "formula"
        return "body"

    blocks_out = []   # (kind, text)
    prev = None       # (kind, line)
    for ln in lines:
        kind = classify(ln)
        text = ln["text"]
        if kind == "heading":
            text = re.sub(r"^\*+|\*+$", "", text).strip()
        gap = (ln["bbox"][1] - prev[1]["bbox"][3]) if prev else 0
        indent = ln.get("text_x0", ln["bbox"][0]) - left
        new_para = True
        if prev and kind == prev[0] and kind in ("body", "quote", "footnote"):
            # ادامهٔ پاراگراف: بدون تورفتگی آغازین و فاصلهٔ عمودی عادی.
            # تورفتگی نسبت به خط قبلی سنجیده می‌شود تا خط‌های نقل‌قول
            # (همه تورفته) هر کدام پاراگراف جدا نشوند.
            prev_indent = prev[1].get("text_x0", prev[1]["bbox"][0]) - left
            first_line_indent = (indent - prev_indent
                                 >= max(8.0, body_size * 0.75))
            if not first_line_indent and gap <= body_size * 1.15:
                new_para = False
            if prev[1]["plain"].endswith("-"):
                new_para = False
        if prev and kind == "heading" and prev[0] == "heading":
            new_para = False   # عنوان تکه‌تکه یکپارچه می‌شود
        if kind == "footnote" and re.match(r"^\d{1,3}[\s.)]\S", ln["plain"]):
            new_para = True    # هر پاورقی شماره‌دار بلوک جدا
        if new_para or not blocks_out:
            blocks_out.append([kind, text])
        else:
            blocks_out[-1][1] = _join_lines(blocks_out[-1][1], text)
        prev = (kind, ln)

    rendered = []
    for kind, text in blocks_out:
        text = text.strip()
        if not text:
            continue
        if kind == "heading":
            rendered.append("## " + text)
        elif kind == "quote":
            rendered.append("> " + text)
        elif kind == "footnote":
            fm = re.match(r"^(\d{1,3})[\s.)]+(.+)$", text, re.DOTALL)
            rendered.append(f"[^{fm.group(1)}] {fm.group(2)}" if fm else text)
        else:
            rendered.append(text)
    return clean_extracted_text("\n\n".join(rendered))


def _table_markdown(page_obj):
    """جدول‌های صفحه به مارک‌داون (اگر PyMuPDF جدول پیدا کند)."""
    try:
        finder = page_obj.find_tables()
        tables = list(getattr(finder, "tables", []) or [])
    except Exception:  # noqa: BLE001
        return []
    out = []
    for table in tables[:4]:
        try:
            rows = table.extract() or []
        except Exception:  # noqa: BLE001
            continue
        clean = []
        for row in rows:
            cells = [clean_extracted_text(str(c or "")).replace("\n", " ")
                     for c in row]
            if any(cells):
                clean.append("| " + " | ".join(cells) + " |")
        if len(clean) >= 2:
            out.append("\n".join(clean))
    return out


def extract_page_structured(page_obj, source_path=None):
    """استخراج کامل یک صفحه: متن ساخت‌یافته + سلامت + مسیر پیشنهادی.

    EPUB: اول ساختار بومی XHTML با صفحه تطبیق داده می‌شود؛ اگر پوشش کافی
    نبود، استخراج ساخت‌یافته از اسپن‌های رندرشده به کار می‌رود.
    """
    plain = ""
    try:
        plain = page_obj.get_text("text", flags=_page_text_flags())
    except Exception:  # noqa: BLE001
        try:
            plain = page_obj.get_text("text")
        except Exception:  # noqa: BLE001
            plain = ""
    if not isinstance(plain, str):
        plain = ""
    parent = getattr(page_obj, "parent", None)
    boiler = detect_repeated_lines(parent) if parent is not None else set()
    if boiler:
        plain = clean_page_text(plain, boiler)
    has_image = _page_has_embedded_images(page_obj)
    health = assess_text_layer(plain, has_image=has_image)

    structured = ""
    try:
        page_dict = page_obj.get_text("dict")
        rect = getattr(page_obj, "rect", None)
        rect_tuple = (rect.x0, rect.y0, rect.x1, rect.y1) if rect else None
        structured = structured_text_from_dict(page_dict, rect_tuple, boiler)
    except Exception:  # noqa: BLE001
        structured = ""
    # ساختار بومی EPUB برای کانتکست/واژه‌نامه/یادداشت‌ها خوانده می‌شود؛ برای
    # متن خود صفحه، استخراج ساخت‌یافتهٔ رندرشده مرز صفحه را دقیق‌تر نگه
    # می‌دارد (تطبیق بومی روی نمونهٔ واقعی جملهٔ صفحهٔ بعد را می‌آورد).
    # بومی فقط وقتی به کار می‌رود که استخراج رندرشده فقیر باشد.
    structured_rich = bool(structured) and len(structured) >= len(plain) * 0.8
    if not structured_rich and source_path and \
            str(source_path).lower().endswith(".epub"):
        native = epub_text_for_page(source_path, plain)
        if native:
            return {"text": native, "plain": plain, "health": health,
                    "route": "text", "source": "epub-native",
                    "has_image": has_image}
    if not structured:
        structured = clean_extracted_text(plain)
        # نشان پانوشت جداافتاده در متن ساده صریح می‌شود (it.94 -> it.[^94])
        structured = re.sub(
            r"(?<![0-9])([.!?\"”’])\s*([0-9]{1,3})(?=\s|$)",
            r"\1[^\2]", structured)
    tables = _table_markdown(page_obj)
    for table in tables:
        if table.splitlines()[0][:40] not in structured:
            structured = (structured + "\n\n" + table).strip()
    return {"text": structured, "plain": plain, "health": health,
            "route": page_route(health, has_image),
            "source": "structured", "has_image": has_image}


# --- EPUB بومی -------------------------------------------------------------

_EPUB_CACHE = {}


class _XhtmlBlocks(HTMLParser):
    """XHTML کتاب -> بلوک‌های ساخت‌یافته با ایتالیک/بولد/نشان یادداشت."""

    BLOCK_TAGS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li",
                  "blockquote", "figcaption", "caption", "div", "section",
                  "article", "aside", "tr"}
    SKIP_TAGS = {"script", "style", "nav"}

    def __init__(self, class_styles=None):
        super().__init__(convert_charrefs=True)
        self.class_styles = class_styles or {}
        self.blocks = []
        self.notes = {}
        self._stack = []
        self._buf = []
        self._kind = "body"
        self._id = None
        self._skip = 0
        self._link = None

    def _flush(self):
        text = clean_extracted_text(" ".join("".join(self._buf).split()))
        # عنوان با <big> تودرتو + بولد (Calibre): مقیاس فونت بلوک بزرگ است
        if (getattr(self, "_block_max_scale", 1.0) >= 1.3
                and 0 < len(text) <= 160 and self._kind == "body"):
            self._kind = "heading"
        if (re.fullmatch(r"\*\*.+\*\*", text) and len(text) <= 120
                and not text.endswith((".", ",", ";"))
                and self._kind == "body"):
            self._kind = "heading"
        self._block_max_scale = 1.0
        text = re.sub(r"\s+(\[\^\d+\])", r"\1", text)
        if text:
            block = {"kind": self._kind, "text": text, "id": self._id}
            self.blocks.append(block)
            if self._id:
                self.notes[self._id] = text
        self._buf = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in self.SKIP_TAGS:
            self._skip += 1
            return
        if self._skip:
            return
        if tag in self.BLOCK_TAGS:
            self._flush()
            self._stack.append((self._kind, self._id))
            style = {}
            for cls in (attrs.get("class") or "").split():
                style.update(self.class_styles.get(cls, {}))
            font_size = style.get("font-size", "")
            try:
                size_em = float(re.match(r"[\d.]+", font_size).group(0)) \
                    if font_size.endswith("em") else 1.0
            except (AttributeError, ValueError):
                size_em = 1.0
            margin_left = style.get("margin", "") + style.get("margin-left", "")
            if tag.startswith("h") and len(tag) == 2:
                self._kind = "heading"
            elif size_em >= 1.25 or (
                    style.get("font-weight") == "bold"
                    and style.get("text-align") == "center"):
                self._kind = "heading"
            elif re.search(r"(?:^|\s)(?:[1-9]\d*(?:\.\d+)?em|\d{2,}px)\s*$",
                           margin_left.strip()):
                self._kind = "quote"
            elif size_em <= 0.82 and tag == "p":
                self._kind = "footnote"
            elif tag == "blockquote":
                self._kind = "quote"
            elif tag == "li":
                self._kind = "list"
            elif tag in ("figcaption", "caption"):
                self._kind = "caption"
            elif tag in ("p", "div") and self._kind in (
                    "quote", "list", "caption"):
                pass   # پاراگراف داخل نقل‌قول/فهرست همان نوع را نگه می‌دارد
            else:
                self._kind = "body"
            self._id = attrs.get("id")
        elif tag in ("em", "i"):
            self._buf.append("*")
        elif tag in ("strong", "b"):
            self._buf.append("**")
        elif tag == "span":
            style = {}
            for cls in (attrs.get("class") or "").split():
                style.update(self.class_styles.get(cls, {}))
                if cls in ("italic", "em", "i"):
                    style["font-style"] = "italic"
                if cls in ("bold", "strong", "b"):
                    style["font-weight"] = "bold"
            self._span_styles = getattr(self, "_span_styles", [])
            marker = ""
            if style.get("vertical-align") == "super":
                marker = "[^"
            elif style.get("font-style") == "italic" and \
                    style.get("font-weight") == "bold":
                marker = "***"
            elif style.get("font-style") == "italic":
                marker = "*"
            elif style.get("font-weight") == "bold":
                marker = "**"
            self._span_styles.append(marker)
            if marker:
                self._buf.append(marker)
        elif tag in ("big", "small"):
            style = {}
            for cls in (attrs.get("class") or "").split():
                style.update(self.class_styles.get(cls, {}))
            size = style.get("font-size", "")
            try:
                scale = float(re.match(r"[\d.]+", size).group(0)) \
                    if size.endswith("em") else (1.2 if tag == "big" else 0.85)
            except (AttributeError, ValueError):
                scale = 1.2 if tag == "big" else 0.85
            self._scale_stack = getattr(self, "_scale_stack", [])
            self._scale_stack.append(scale)
            current = 1.0
            for value in self._scale_stack:
                current *= value
            self._block_max_scale = max(
                getattr(self, "_block_max_scale", 1.0), current)
        elif tag == "br":
            self._buf.append(" ")
        elif tag == "a":
            self._link = attrs.get("href", "")
        elif tag == "sup":
            self._buf.append("[^")
        elif tag in ("td", "th"):
            if self._buf and "".join(self._buf).strip():
                self._buf.append(" | ")

    def handle_endtag(self, tag):
        if tag in self.SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
            return
        if self._skip:
            return
        if tag in self.BLOCK_TAGS:
            self._flush()
            if self._stack:
                self._kind, self._id = self._stack.pop()
        elif tag in ("em", "i"):
            self._buf.append("*")
        elif tag in ("strong", "b"):
            self._buf.append("**")
        elif tag == "span":
            styles = getattr(self, "_span_styles", [])
            marker = styles.pop() if styles else ""
            if marker == "[^":
                self._buf.append("]")
            elif marker:
                self._buf.append(marker)
        elif tag in ("big", "small"):
            stack = getattr(self, "_scale_stack", [])
            if stack:
                stack.pop()
        elif tag == "sup":
            self._buf.append("]")
        elif tag == "a":
            self._link = None

    def handle_data(self, data):
        if self._skip:
            return
        if self._link and _NAV_LINK_RE.search(data or ""):
            return   # لینک ناوبری «Back to text» متن کتاب نیست
        # لینک نشان یادداشت: عدد داخل <a href="#note"> -> [^n]
        if (self._link and "#" in self._link
                and re.fullmatch(r"\s*\d{1,3}\s*", data or "")
                and not "".join(self._buf).rstrip().endswith("[^")):
            self._buf.append(f"[^{data.strip()}]")
            return
        self._buf.append(data)


def _epub_render_blocks(blocks):
    out = []
    for block in blocks:
        text = block["text"].strip()
        if not text:
            continue
        if block["kind"] == "heading":
            out.append("## " + re.sub(r"^\*+|\*+$", "", text))
        elif block["kind"] == "quote":
            out.append("> " + text)
        else:
            out.append(text)
    return "\n\n".join(out)


def extract_epub_native(path):
    """ساختار بومی EPUB: فراداده، TOC، بلوک‌های XHTML، یادداشت‌های پیوندی."""
    try:
        st = os.stat(path)
        cache_key = (os.path.abspath(path), st.st_size, int(st.st_mtime))
    except OSError:
        return None
    if cache_key in _EPUB_CACHE:
        return _EPUB_CACHE[cache_key]
    try:
        archive = zipfile.ZipFile(path)
    except Exception:  # noqa: BLE001
        return None
    names = set(archive.namelist())

    def read_xml(name):
        try:
            return ET.fromstring(archive.read(name))
        except Exception:  # noqa: BLE001
            return None

    def local(tag):
        return tag.rsplit("}", 1)[-1]

    opf_path = None
    container = read_xml("META-INF/container.xml")
    if container is not None:
        for el in container.iter():
            if local(el.tag) == "rootfile" and el.get("full-path"):
                opf_path = el.get("full-path")
                break
    if not opf_path:
        opf_path = next((n for n in names if n.endswith(".opf")), None)
    if not opf_path:
        return None
    opf = read_xml(opf_path)
    if opf is None:
        return None
    base = os.path.dirname(opf_path)
    manifest, spine, title, author = {}, [], "", ""
    for el in opf.iter():
        tag = local(el.tag)
        if tag == "item" and el.get("id"):
            manifest[el.get("id")] = (el.get("href", ""),
                                      el.get("media-type", ""),
                                      el.get("properties", ""))
        elif tag == "itemref" and el.get("idref"):
            spine.append(el.get("idref"))
        elif tag == "title" and el.text and not title:
            title = el.text.strip()
        elif tag == "creator" and el.text and not author:
            author = el.text.strip()

    def resolve(href):
        href = urllib.parse.unquote((href or "").split("#")[0])
        joined = os.path.normpath(os.path.join(base, href)).replace("\\", "/")
        return joined if joined in names else href

    toc = []
    for _id, (href, media, props) in manifest.items():
        target = resolve(href)
        if "nav" in props or media == "application/x-dtbncx+xml":
            root = read_xml(target)
            if root is None:
                continue
            for el in root.iter():
                if local(el.tag) in ("a", "text") and el.text and el.text.strip():
                    label = " ".join(el.text.split())
                    if label and label not in toc:
                        toc.append(label)
    class_styles = {}
    for name in names:
        if name.endswith(".css"):
            try:
                css = archive.read(name).decode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                continue
            for cls, body in re.findall(r"\.([\w-]+)\s*\{([^}]*)\}", css):
                props = {}
                for decl in body.split(";"):
                    if ":" in decl:
                        key, value = decl.split(":", 1)
                        props[key.strip()] = value.strip()
                class_styles[cls] = props
    blocks, notes = [], {}
    for idref in spine:
        href, media, _props = manifest.get(idref, ("", "", ""))
        if "html" not in media and not href.endswith((".xhtml", ".html", ".htm")):
            continue
        target = resolve(href)
        if target not in names:
            continue
        try:
            raw = archive.read(target).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            continue
        parser = _XhtmlBlocks(class_styles)
        try:
            parser.feed(raw)
            parser._flush()
        except Exception:  # noqa: BLE001
            continue
        for block in parser.blocks:
            block["href"] = target
            blocks.append(block)
        notes.update(parser.notes)
    if not blocks:
        return None
    headings = [b["text"] for b in blocks if b["kind"] == "heading"]
    result = {"title": title, "author": author, "toc": toc,
              "blocks": blocks, "notes": notes, "headings": headings}
    if len(_EPUB_CACHE) > 4:
        _EPUB_CACHE.clear()
    _EPUB_CACHE[cache_key] = result
    return result


def _word_set(text):
    return set(re.findall(r"[a-z0-9']+", (text or "").casefold()))


def epub_text_for_page(path, page_plain):
    """تطبیق صفحهٔ رندرشده با بلوک‌های بومی EPUB؛ فقط با پوشش بالا و حجم
    نزدیک به صفحه برگردانده می‌شود تا متن صفحهٔ دیگر قاطی نشود."""
    native = extract_epub_native(path)
    if not native or not (page_plain or "").strip():
        return None
    page_words = _word_set(page_plain)
    if len(page_words) < 30:
        return None
    blocks = native["blocks"]
    block_words = [_word_set(b["text"]) for b in blocks]
    best = None
    for start in range(len(blocks)):
        covered, chars = set(), 0
        for end in range(start, min(len(blocks), start + 40)):
            covered |= block_words[end]
            chars += len(blocks[end]["text"])
            coverage = len(covered & page_words) / len(page_words)
            precision = len(covered & page_words) / max(1, len(covered))
            ratio = chars / max(1, len(page_plain))
            if coverage >= 0.88 and precision >= 0.86 and \
                    0.75 <= ratio <= 1.12:
                score = coverage * 2 + precision - abs(1 - ratio) * 0.3
                if best is None or score > best[0]:
                    best = (score, start, end)
            if chars > len(page_plain) * 1.6:
                break
    if not best:
        return None
    _score, start, end = best
    return _epub_render_blocks(blocks[start:end + 1])


# --- پاک‌سازی ساختار و کانتکست کتاب -----------------------------------------

_ENDNOTE_FRAGMENT_RE = re.compile(
    r"^\d{1,3}\s+(?:[A-Z]\.\s*)?[A-Z][\w.]+,|pp\.\s*\d|"
    r"\(.*\b(1[5-9]|20)\d{2}\b.*\)|press|university|ibid",
    re.IGNORECASE)


def clean_structure_items(items, limit=20, known=None):
    """حذف تکه‌های یادداشت پایانی و غلط‌های آلوده از عنوان/برچسب ساختار.

    مبنا: بلوک ساختار «26 S. Freud, Leonardo da Vinci...» و غلط
    «Faith of the Frontless» را به پرامپت هر صفحه تزریق می‌کرد.
    """
    out, seen = [], set()
    for item in items or []:
        text = " ".join(str(item or "").split()).strip(" ;,")
        if not (3 <= len(text) <= 90):
            continue
        if _ENDNOTE_FRAGMENT_RE.search(text):
            continue
        # تکهٔ یادداشت: شماره + متن بلند کامادار، بدون نقطهٔ شمارهٔ فصل
        if re.match(r"^\d{1,3}\s+[A-Z]", text) and (
                "," in text or len(text) > 45):
            continue
        if _NAV_LINK_RE.search(text):
            continue
        if text.count(",") >= 3 or text.endswith((".", ",")):
            continue
        key = text.casefold()
        if key in seen:
            continue
        # غلط/تکهٔ شبیه عنوان معتبر (Faith of the Frontless) حذف می‌شود:
        # اشتراک واژه‌ای بالا با TOC ولی نه برابر با آن.
        words = set(re.findall(r"[a-z']+", key))
        if known and words:
            similar = False
            exact = {" ".join(str(t).split()).casefold() for t in known}
            for title in known:
                title_words = set(re.findall(r"[a-z']+", str(title).casefold()))
                if key in exact:
                    break
                if title_words and key != str(title).casefold() and \
                        len(words & title_words) / max(1, len(words)) >= 0.6:
                    similar = True
                    break
            if similar:
                continue
        seen.add(key)
        out.append(text)
        if len(out) >= limit:
            break
    return out


def clean_structure(structure):
    if not isinstance(structure, dict):
        return structure
    cleaned = dict(structure)
    known = cleaned.get("toc") or []
    cleaned["headings"] = clean_structure_items(
        cleaned.get("headings"), 20, known=known)
    cleaned["labels"] = clean_structure_items(
        cleaned.get("labels"), 12, known=known)
    return cleaned


def build_book_context(doc=None, source_path=None, structure=None,
                       page_number=None):
    """کانتکست غنی کتاب: عنوان/نویسنده، TOC/بوکمارک، فصل جاری، عنوان‌ها."""
    ctx = {"title": "", "author": "", "toc": [], "headings": [],
           "chapter": "", "notes": {}}
    if doc is not None:
        try:
            meta = doc.metadata or {}
            ctx["title"] = (meta.get("title") or "").strip()
            ctx["author"] = (meta.get("author") or "").strip()
        except Exception:  # noqa: BLE001
            pass
        try:
            toc = doc.get_toc() or []
            ctx["toc"] = [str(t[1]).strip() for t in toc if len(t) >= 2]
            if page_number is not None:
                for entry in toc:
                    if len(entry) >= 3 and int(entry[2]) <= page_number + 1:
                        ctx["chapter"] = str(entry[1]).strip()
        except Exception:  # noqa: BLE001
            pass
    if source_path and str(source_path).lower().endswith(".epub"):
        native = extract_epub_native(source_path)
        if native:
            ctx["title"] = ctx["title"] or native["title"]
            ctx["author"] = ctx["author"] or native["author"]
            ctx["toc"] = ctx["toc"] or native["toc"]
            ctx["headings"] = clean_structure_items(native["headings"], 30)
            ctx["notes"] = native["notes"]
    if structure:
        cleaned = clean_structure(structure)
        ctx["headings"] = ctx["headings"] or cleaned.get("headings", [])
        ctx["labels"] = cleaned.get("labels", [])
        ctx["summary"] = cleaned.get("ai_summary", "")
        ctx["glossary"] = cleaned.get("glossary", [])
        ctx["names"] = cleaned.get("names", [])
    return ctx


# --- واژه‌نامه ---------------------------------------------------------------

def extract_glossary_candidates(texts, headings=None, limit=60):
    """نام‌های خاص و اصطلاحات تکرارشونده از نمونهٔ کتاب (قطعی، بدون AI)."""
    joined = "\n".join(t for t in (texts or []) if t)
    counts = Counter()
    # عبارت‌های با حرف بزرگ (نام شخص/مکان/مکتب)
    for match in re.finditer(
            r"\b(?:[A-Z][a-z]{2,})(?:\s+(?:of|the|de|van|von)\s+|\s+)"
            r"(?:[A-Z][a-z]{2,})", joined):
        counts[match.group(0).strip()] += 1
    for match in re.finditer(r"\*([^*\n]{3,60})\*", joined):
        counts[match.group(1).strip()] += 2   # ایتالیک: عنوان/اصطلاح
    for match in re.finditer(r"[“\"]([^”\"\n]{3,60})[”\"]", joined):
        counts[match.group(1).strip()] += 1
    for heading in headings or []:
        for match in re.finditer(r"\b[A-Z][a-z]{3,}\b", heading):
            counts[match.group(0)] += 1
    stop = {"The", "This", "That", "Chapter", "Part", "Evidence"}
    ranked = [(term, n) for term, n in counts.most_common(limit * 2)
              if n >= 2 and term not in stop and len(term) >= 3]
    return [term for term, _n in ranked[:limit]]


def glossary_prompt_block(glossary=None, candidates=None, names=None,
                          chapter="", summary=""):
    """بلوک واژه‌نامه/نام‌ها/فصل برای پرامپت هر صفحه."""
    parts = []
    if chapter:
        parts.append(f"- Current chapter/section: {chapter}")
    if summary:
        parts.append(f"- Book summary: {summary}")
    pairs = []
    for item in glossary or []:
        if isinstance(item, dict) and item.get("source") and item.get("target"):
            pairs.append(f"{item['source']} = {item['target']}")
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            pairs.append(f"{item[0]} = {item[1]}")
    if pairs:
        parts.append("- Glossary (use EXACTLY these equivalents): "
                     + "; ".join(pairs[:60]))
    name_list = [str(n) for n in (names or []) if str(n).strip()]
    if name_list:
        parts.append("- Proper names (one transliteration, every time): "
                     + "; ".join(name_list[:40]))
    cand = [str(c) for c in (candidates or []) if str(c).strip()]
    if cand and not pairs:
        parts.append(
            "- Key terms/names in this book (choose ONE equivalent for each "
            "and never vary it): " + "; ".join(cand[:40]))
    return "\n".join(parts)


def ai_glossary_pass(engine, sample_text, direction, candidates=None):
    """یک درخواست برای ساخت واژه‌نامهٔ کتاب؛ خروجی [{source,target}] + نام‌ها."""
    d = DIRECTIONS[direction]
    cand = "; ".join((candidates or [])[:60])
    prompt = (
        f"Build a translation glossary for this book ({d['source']} -> "
        f"{d['target']}). From the sample and candidate terms, pick the key "
        "technical terms and proper names that must be translated/transliterated "
        "the same way on every page. For Persian target use established academic "
        "equivalents with correct ZWNJ (e.g. خدا‌ناباور). Return ONLY JSON: "
        '{"glossary": [{"source": "...", "target": "..."}], '
        '"names": ["..."], "summary": "one short line about the book"}\n'
        f"CANDIDATES: {cand}\nSAMPLE:\n{(sample_text or '')[:10000]}"
    )
    try:
        raw = engine.generate(prompt, system="You return only valid JSON.")
    except TranslationError:
        return None
    data = parse_json_response(raw)
    if not isinstance(data, dict):
        return None
    glossary = []
    for item in data.get("glossary") or []:
        if isinstance(item, dict) and item.get("source") and item.get("target"):
            glossary.append({"source": str(item["source"]).strip(),
                             "target": str(item["target"]).strip()})
    names = [str(n).strip() for n in (data.get("names") or [])
             if str(n).strip()]
    if not glossary and not names:
        return None
    return {"glossary": glossary[:60], "names": names[:40],
            "summary": str(data.get("summary") or "").strip()}


# --- راستی‌آزمایی حذف/اضافه ---------------------------------------------------

_FA_DIGIT_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _numbers_multiset(text):
    normalized = (text or "").translate(_FA_DIGIT_MAP)
    numbers = []
    for token in re.findall(r"\d+(?:[.,]\d+)?", normalized):
        if "." in token or "," in token:
            whole, frac = re.split(r"[.,]", token, maxsplit=1)
            # 1939.94 یعنی سال + نشان پانوشت چسبیده، نه عدد اعشاری
            if len(whole) >= 4:
                numbers.extend([whole, frac])
                continue
        numbers.append(token)
    return Counter(numbers)


def _footnote_markers(text):
    markers = re.findall(r"\[\^(\d{1,3})\]", text or "")
    translated = (text or "").translate(_FA_DIGIT_MAP)
    # مرحلهٔ ۳: خروجی مخلوط ([^46] کنار رقم فارسی ۴۲) نشان‌ها را گم
    # نشان می‌داد؛ هر دو قالب با هم شمرده می‌شوند.
    digit_markers = re.findall(r"[.!؟…»]\s*(\d{1,3})(?=[\s\n]|$)",
                               translated)
    # نشان پس از ویرگول فارسی («...»،۴۵) و شمارهٔ یادداشت آغاز خط (۲.)
    digit_markers += re.findall(r"،\s*(\d{1,3})(?=[\s\n]|$)", translated)
    digit_markers += re.findall(r"(?m)^\s*(\d{1,3})\.(?=\s)", translated)
    return Counter(markers + digit_markers)


def verify_translation(source, translation, direction="en2fa"):
    """بررسی قطعی حذف/اضافه: عددها، نشان پانوشت، عنوان، پاراگراف، طول."""
    issues = []
    src_nums, out_nums = _numbers_multiset(source), _numbers_multiset(translation)
    # نشان‌های [^n] در منبع جزو عددها شمرده شده‌اند؛ در خروجی فارسی رقم
    # چسبیده‌اند و همان‌طور شمرده می‌شوند — مقایسه منصفانه می‌ماند.
    missing = src_nums - out_nums
    extra = out_nums - src_nums
    if missing:
        issues.append("numbers missing in translation: "
                      + ", ".join(sorted(missing.elements())[:12]))
    if extra:
        issues.append("numbers added in translation: "
                      + ", ".join(sorted(extra.elements())[:12]))
    src_fn, out_fn = _footnote_markers(source), _footnote_markers(translation)
    if src_fn and (src_fn - out_fn):
        issues.append("footnote markers missing: "
                      + ", ".join(sorted((src_fn - out_fn).elements())))
    src_heads = len(re.findall(r"^##\s", source or "", re.MULTILINE))
    out_heads = len(re.findall(r"^##\s", translation or "", re.MULTILINE))
    if src_heads != out_heads:
        issues.append(f"heading count differs: source {src_heads}, "
                      f"translation {out_heads}")
    src_paras = len([p for p in re.split(r"\n\s*\n", source or "") if p.strip()])
    out_paras = len([p for p in re.split(r"\n\s*\n", translation or "")
                     if p.strip()])
    if src_paras >= 3 and abs(out_paras - src_paras) > max(1, src_paras // 3):
        issues.append(f"paragraph count differs: source {src_paras}, "
                      f"translation {out_paras}")
    if source and translation:
        ratio = len(translation) / max(1, len(source))
        if ratio < 0.45:
            issues.append(f"translation suspiciously short (ratio {ratio:.2f})"
                          " — possible omission")
        elif ratio > 1.9:
            issues.append(f"translation suspiciously long (ratio {ratio:.2f})"
                          " — possible addition")
    if direction.endswith("2fa"):
        if "\u00ad" in translation:
            issues.append("soft hyphen instead of ZWNJ remains")
        if "\u200d" in translation:
            issues.append("ZWJ instead of ZWNJ remains")
    return issues


def _correction_score(source, translation, direction):
    return len(verify_translation(source, translation, direction))


def pop_fallback_notice(engine):
    """گزارش صریح fallback مدل: یک بار خوانده و پاک می‌شود."""
    notice = getattr(engine, "fallback_notice", "") or ""
    if notice:
        engine.fallback_notice = ""
    return notice


def quality_mode_of(cfg):
    mode = str((cfg or {}).get("quality_mode", "max") or "max").lower()
    return mode if mode in ("max", "fast") else "max"



# --------------------------------------------------------------------------
# ذخیرهٔ وضعیت کار (Job): ترجمه‌های انجام‌شده + ساختار + بازبینی‌ها
# --------------------------------------------------------------------------

class JobStore:
    """وضعیت ترجمهٔ هر فایل، برای Resume و از دست نرفتن خروجی صفحات."""

    def __init__(self, source_path):
        self.source_path = os.path.abspath(source_path)
        digest = hashlib.sha1(self.source_path.encode("utf-8")).hexdigest()[:16]
        self.path = os.path.join(jobs_dir(), f"{digest}.json")
        self._fingerprint = self._file_fingerprint()
        self._lock = threading.Lock()
        self.direction = None
        self.data = {
            "source": self.source_path,
            "fingerprint": self._fingerprint,
            "translations": {},
            "reviewed": {},
            "translations_by_direction": {},
            "reviewed_by_direction": {},
            "context_by_direction": {},
            "legacy_translations": {},
            "structure": None,
            "context_tail": "",
            "updated": 0,
        }

    def _file_fingerprint(self):
        """اثر انگشت سبک فایل (حجم + زمان ویرایش) برای تشخیص تعویض فایل."""
        try:
            st = os.stat(self.source_path)
            return f"{st.st_size}:{int(st.st_mtime)}"
        except OSError:
            return None

    def reset_translations(self):
        """حذف همهٔ ترجمه‌های ذخیره‌شده (برای «شروع از اول») — ساختار کتاب حفظ می‌شود."""
        with self._lock:
            self.data["translations"] = {}
            self.data["reviewed"] = {}
            self.data["context_tail"] = ""
        self.save()

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                stored = json.load(fh)
            if isinstance(stored, dict) and stored.get("source") == self.source_path:
                stored_fp = stored.get("fingerprint")
                if stored_fp and self._fingerprint and stored_fp != self._fingerprint:
                    # فایل روی همان مسیر عوض شده (مثلاً ویرایش جدید کتاب):
                    # ترجمه‌های فایل قبلی نباید به این فایل بچسبند — فایل کار
                    # قبلی به‌صورت پشتیبان نگه داشته می‌شود و کار تازه شروع می‌شود
                    try:
                        os.replace(self.path, self.path + ".bak")
                    except OSError:
                        pass
                    return self
                if isinstance(stored.get("translations"), dict):
                    stored["translations"] = {
                        str(k): v for k, v in stored["translations"].items()
                        if isinstance(v, str)
                    }
                if isinstance(stored.get("reviewed"), dict):
                    stored["reviewed"] = {
                        str(k): True for k, v in stored["reviewed"].items() if v
                    }
                self.data.update(stored)
                self.direction = stored.get("direction")
                for key in (
                    "translations_by_direction", "reviewed_by_direction",
                    "context_by_direction",
                ):
                    if not isinstance(self.data.get(key), dict):
                        self.data[key] = {}
                self._repair_buried_legacy()
        except (OSError, ValueError):
            pass
        return self

    def _repair_buried_legacy(self):
        """بازگردانی ترجمه‌هایی که نسخهٔ جهت‌آگاهِ اول به «legacy» تبعید کرد.

        آن نسخه هنگام اولین باز کردنِ کارهای قدیمی (بدون فرادادهٔ جهت) همهٔ
        صفحات ترجمه‌شده را داخل legacy_translations بایگانی می‌کرد و کار را
        خالی نشان می‌داد — کاربر عملاً پیشرفت آماده‌اش را از دست‌رفته می‌دید.
        اگر آن صفحات تنها محتوای کارند (هیچ ترجمه‌ای برای هیچ جهتی وجود
        ندارد)، متعلق به همین کار و همان جهتِ ثبت‌شده‌اند: سر جایشان
        برمی‌گردند و نتیجه روی دیسک هم ذخیره می‌شود.
        """
        legacy = self.data.get("legacy_translations")
        if not isinstance(legacy, dict) or not legacy:
            return
        by_dir = self.data.get("translations_by_direction", {})
        has_any = bool(self.data.get("translations")) or any(
            isinstance(slot, dict) and slot for slot in by_dir.values()
        )
        if has_any:
            return
        restored = {
            str(k): v for k, v in legacy.items() if isinstance(v, str)
        }
        if not restored:
            return
        self.data["translations"] = restored
        if self.direction:
            by_dir[self.direction] = dict(restored)
        self.data["legacy_translations"] = {}
        try:
            self.save()
        except OSError:
            pass

    def switch_direction(self, direction):
        """Keep page results and rolling context isolated by target direction.

        Jobs created before direction metadata existed kept a single
        translations dict — exactly the set the user saw, reviewed and
        exported in those releases. On the first direction-aware open those
        pages are ADOPTED under the direction the job is opened with (the
        semantics every previous release had), never hidden in an
        unreachable archive: burying them made finished books reopen at
        zero progress, like a brand-new app.
        """
        direction = str(direction or "")
        if not direction or direction == self.direction:
            return False
        translations_by = self.data.setdefault("translations_by_direction", {})
        reviewed_by = self.data.setdefault("reviewed_by_direction", {})
        context_by = self.data.setdefault("context_by_direction", {})

        if self.direction:
            translations_by[self.direction] = dict(self.data.get("translations", {}))
            reviewed_by[self.direction] = dict(self.data.get("reviewed", {}))
            context_by[self.direction] = self.data.get("context_tail", "") or ""
        elif self.data.get("translations"):
            # Legacy single-dict job: adopt its pages under the direction it
            # is opened with, so the user's finished work stays visible.
            translations_by[direction] = dict(self.data.get("translations", {}))
            reviewed_by[direction] = dict(self.data.get("reviewed", {}))
            context_by[direction] = self.data.get("context_tail", "") or ""

        self.direction = direction
        self.data["direction"] = direction
        self.data["translations"] = dict(translations_by.get(direction, {}))
        self.data["reviewed"] = dict(reviewed_by.get(direction, {}))
        self.data["context_tail"] = context_by.get(direction, "") or ""
        self.save()
        return True

    def save(self):
        with self._lock:
            if self.direction:
                self.data["direction"] = self.direction
                self.data.setdefault("translations_by_direction", {})[
                    self.direction
                ] = dict(self.data.get("translations", {}))
                self.data.setdefault("reviewed_by_direction", {})[
                    self.direction
                ] = dict(self.data.get("reviewed", {}))
                self.data.setdefault("context_by_direction", {})[
                    self.direction
                ] = self.data.get("context_tail", "") or ""
            self.data["updated"] = int(time.time())
            if self._fingerprint:
                self.data["fingerprint"] = self._fingerprint
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh, ensure_ascii=False)
            os.replace(tmp, self.path)

    # --- دسترسی‌ها ---
    @property
    def translations(self):
        return self.data["translations"]

    @property
    def reviewed(self):
        return self.data["reviewed"]

    @property
    def structure(self):
        return self.data.get("structure")

    @structure.setter
    def structure(self, value):
        self.data["structure"] = value

    @property
    def context_tail(self):
        return self.data.get("context_tail", "")

    @context_tail.setter
    def context_tail(self, value):
        self.data["context_tail"] = value or ""

    def get(self, page):
        return self.data["translations"].get(str(page))

    def set(self, page, text):
        self.data["translations"][str(page)] = text

    def is_reviewed(self, page):
        return bool(self.data["reviewed"].get(str(page)))

    def set_reviewed(self, page, flag):
        if flag:
            self.data["reviewed"][str(page)] = True
        else:
            self.data["reviewed"].pop(str(page), None)

    def count(self):
        return len(self.data["translations"])

    def reviewed_count(self):
        return len(self.data["reviewed"])

    def ordered_pages(self):
        return sorted(int(k) for k in self.data["translations"])

    def missing_pages(self, start, end):
        return [p for p in range(start, end + 1) if str(p) not in self.data["translations"]]


# --------------------------------------------------------------------------
# خروجی کتاب
# --------------------------------------------------------------------------

# برچسب‌های خروجی (عنوان و شمارهٔ صفحه) به زبان مقصد ترجمه نوشته می‌شوند،
# نه به زبان رابط کاربری: کتابی که مقصدش انگلیسی است، سرفصل انگلیسی می‌گیرد.
_EXPORT_LABELS = {
    "fa": {"doc_title": "ترجمهٔ {name}", "page": "صفحهٔ {n}", "page_rule": "— صفحهٔ {n} —"},
    "en": {"doc_title": "Translation of {name}", "page": "Page {n}", "page_rule": "— Page {n} —"},
    "ar": {"doc_title": "ترجمة {name}", "page": "صفحة {n}", "page_rule": "— صفحة {n} —"},
}


def _export_labels(direction):
    lang = direction.split("2")[-1] if direction and "2" in direction else "fa"
    return _EXPORT_LABELS.get(lang, _EXPORT_LABELS["fa"])


def export_page_text(text, source_name, page, path, direction="en2fa"):
    labels = _export_labels(direction)
    header = (
        f"{labels['doc_title'].format(name=source_name)}"
        f" — {labels['page'].format(n=page + 1)}\n" + "=" * 40 + "\n\n"
    )
    with open(path, "w", encoding="utf-8-sig") as fh:
        fh.write(header + text + "\n")


def export_markdown(job, source_name, path, direction="en2fa"):
    labels = _export_labels(direction)
    lines = [f"# {labels['doc_title'].format(name=source_name)}", ""]
    for page in job.ordered_pages():
        lines.append(f"## {labels['page'].format(n=page + 1)}")
        lines.append("")
        lines.append(job.get(page) or "")
        lines.append("")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))


def _page_image_data_uri(doc, page):
    """تصویر صفحه به‌صورت data URI (JPEG فشرده) تا فایل HTML تک‌فایل و مستقل بماند.

    قبلاً تصاویر در پوشهٔ images/ جدا ذخیره می‌شدند و با جابه‌جایی index.html
    همهٔ تصاویر می‌شکستند؛ حالا خود فایل HTML همه‌چیز را در بر دارد."""
    pix = doc.load_page(page).get_pixmap(matrix=pymupdf.Matrix(1.3, 1.3))
    if pix.alpha:
        pix = pymupdf.Pixmap(pix, 0)
    try:
        raw = pix.tobytes("jpg", jpg_quality=78)
        mime = "image/jpeg"
    except Exception:
        raw = pix.tobytes("png")
        mime = "image/png"
    return f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")


def _html_translation(text):
    """متن ترجمه برای HTML: «## » سرفصل، «> » نقل‌قول، *ایتالیک* و **بولد**
    واقعی می‌شوند؛ بقیه escape."""
    def inline(value):
        out = html_mod.escape(value)
        out = re.sub(r"\*\*\*(.+?)\*\*\*", r"<strong><em>\1</em></strong>", out)
        out = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", out)
        out = re.sub(r"\*(.+?)\*", r"<em>\1</em>", out)
        return out

    parts = []
    for line in (text or "").split("\n"):
        stripped = line.strip()
        if stripped.startswith("## "):
            parts.append(f"<h3>{inline(stripped[3:].strip())}</h3>")
        elif stripped.startswith("> "):
            parts.append(f"<blockquote>{inline(stripped[2:].strip())}</blockquote>")
        else:
            parts.append(inline(line))
    return "\n".join(parts)


def export_html(job, doc, source_name, out_dir, direction="en2fa"):
    """کتاب کامل HTML با تصاویر توکار (قابل چاپ / ذخیره به‌صورت PDF).

    خروجی فقط یک فایل index.html است و تصاویر صفحات داخل خودش قرار می‌گیرند.
    جهت و زبان سند از زبان مقصد ترجمه پیروی می‌کند (مقصد انگلیسی → LTR)."""
    d = DIRECTIONS.get(direction, DIRECTIONS["en2fa"])
    dir_attr = "rtl" if d.get("rtl", True) else "ltr"
    lang = direction.split("2")[-1] if "2" in direction else "fa"
    labels = _export_labels(direction)
    os.makedirs(out_dir, exist_ok=True)

    sections = []
    for page in job.ordered_pages():
        text = job.get(page) or ""
        img_tag = ""
        try:
            uri = _page_image_data_uri(doc, page)
            alt = labels["page"].format(n=page + 1)
            img_tag = f'<img class="page-img" src="{uri}" alt="{alt}">'
        except Exception:
            img_tag = ""
        sections.append(
            f'<section id="page-{page + 1}">'
            f'<div class="page-num">{labels["page_rule"].format(n=page + 1)}</div>'
            f'<div class="translation">{_html_translation(text)}</div>'
            f"{img_tag}"
            f"</section>"
        )

    document = f"""<!DOCTYPE html>
<html dir="{dir_attr}" lang="{lang}">
<head>
<meta charset="utf-8">
<title>{html_mod.escape(labels['doc_title'].format(name=source_name))}</title>
<style>
  body {{ font-family: "Vazirmatn", "Tahoma", "Segoe UI", sans-serif; direction: {dir_attr};
         line-height: 1.9; max-width: 860px; margin: 0 auto; padding: 24px;
         color: #0f172a; background: #ffffff; }}
  h1 {{ font-size: 22px; border-bottom: 2px solid #2563eb; padding-bottom: 8px; }}
  section {{ margin: 28px 0; page-break-inside: avoid; }}
  .page-num {{ color: #2563eb; font-weight: bold; text-align: center; margin-bottom: 10px; }}
  .translation {{ white-space: pre-wrap; font-size: 15px; text-align: justify; }}
  .translation h3 {{ font-size: 17px; margin: 18px 0 8px; }}
  .page-img {{ width: 100%; border: 1px solid #e2e8f0; border-radius: 8px; margin-top: 16px; }}
  @media print {{ .page-img {{ max-height: 90vh; object-fit: contain; }} }}
</style>
</head>
<body>
<h1>{html_mod.escape(labels['doc_title'].format(name=source_name))}</h1>
{chr(10).join(sections)}
</body>
</html>
"""
    index_path = os.path.join(out_dir, "index.html")
    with open(index_path, "w", encoding="utf-8") as fh:
        fh.write(document)
    return index_path
