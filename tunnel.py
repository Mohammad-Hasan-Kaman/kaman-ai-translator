# -*- coding: utf-8 -*-
"""
tunnel — اتصال امن خودکار برای مترجم هوش مصنوعی کمن.

ارکستراسیون بی‌صدای هستهٔ Aether (https://github.com/CluvexStudio/Aether)
برای دور زدن فیلترینگ و تحریم‌های منطقه‌ای — پورت Python از TunnelManager
کمند، با همان قرارداد رفتاری:

  1. موقعیت/کشور کاربر از روی IP عمومی تشخیص داده می‌شود.
  2. نردبان مسیرها (3.5.0): اول مسیر عادی (اینترنت خود کاربر)؛ اگر
     ارائه‌دهنده از آن مسیر بسته/رد شد (403/451/429/قطعی)، پلهٔ خروجی
     کشوری gool-GB با اتر خود مترجم بالا می‌آید و همان ارائه‌دهنده از
     خروجی GB دوباره آزموده می‌شود؛ اگر آن هم کار نکرد، تلاش‌های WARP
     قبلی و در آخر زنجیرهٔ سایفون. در حالت auto تونل فقط وقتی بالا
     می‌آید که ارائه‌دهنده مستقیم در دسترس نباشد؛ وگرنه ترافیک مستقیم
     می‌رود و هیچ تونلی بی‌دلیل روشن نمی‌ماند.
  3. در حالت tunnel همیشه از تونل استفاده می‌شود (اتصال برنامه کاملاً
     از اتصال کاربر جداست) و در حالت direct تونل کاملاً خاموش است.
  4. هر تلاش فقط وقتی قبول می‌شود که ترافیک واقعیِ همان ارائه‌دهنده
     از پروکسی عبور کند، نه فقط با باز بودن پورت — چون خروجی تونل ممکن
     است برای یک مقصد خاص از نظر جغرافیایی مسدود باشد (سابقه: 451 تیک‌تاک).
  5. هویت WARP در اولین اجرا خودکار ثبت می‌شود و تا وقتی کار می‌کند
     هرگز حذف نمی‌شود؛ فقط هنگام رد شدن آرشیو می‌شود.
  6. استقلال کامل از کمند: مترجم همیشه نمونهٔ اتر خودش را spawn و
     مدیریت می‌کند و تونل هیچ برنامهٔ دیگری را قرض نمی‌گیرد — حتی
     وقتی کمند باز است و تونلش بالاست. هر برنامه نمونهٔ خودش را روی
     پورت خودش، با هویت WARP و پوشهٔ app-data جداگانه بالا می‌آورد و
     مترجم هرگز پروسسی را که خودش spawn نکرده نمی‌کشد. برای همین
     بازهٔ پورت مترجم (۱۸۳۲–۱۸۴۴) از بازهٔ کمند (۱۸۱۹–۱۸۳۱، که کمند
     اسکن و adopt می‌کند) جداست تا دو تونل هم‌زمان با هم تداخل نکنند.

نکتهٔ معماری: Aether علاوه بر SOCKS5 یک HTTP CONNECT proxy هم می‌دهد
(`--http-proxy`) و هر دو شنونده همان تونل را سرو می‌کنند. مترجم فقط از
HTTP proxy استفاده می‌کند تا هیچ وابستگی تازه‌ای لازم نباشد (نه
httpx[socks]، نه PySocks): Gemini از plumbing موجودِ proxy استفاده می‌کند
و دو موتور دیگر با ProxyHandler استاندارد urllib.

سایفون از نسخهٔ 2.3.0 داخل خود باینری Aether ساخته شده است: `--psiphon`
سایفون را داخل تونل WARP می‌برد (خروجی = آی‌پی سرور سایفون، خارجی) و
`--psiphon-only` سایفون خالص است. حالت‌های سایفون به پوشهٔ pt/ کنار
باینری نیاز دارند (scripts/fetch_aether.py آن را می‌آورد).

این ماژول هیچ وابستگی به Qt ندارد تا تست‌هایش بدون PyQt6 هم اجرا شوند؛
رابط کاربری از طریق callbackهای on_status/on_log به آن وصل می‌شود.
"""

import contextlib
import io
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import psiphon_servers

AETHER_VERSION = "2.5.0"


def secure_ssl_context():
    """زمینهٔ TLS امن برای همهٔ اتصال‌های شبکهٔ برنامه (3.6.4).

    حداقل TLS 1.2 تحمیل می‌شود و بررسی گواهی/نام میزبان روشن
    می‌ماند؛ هیچ مسیر شبکه‌ای نسخهٔ ناامن TLS (1.0/1.1) نمی‌خواهد.
    هشدار Program Compatibility Assistant ویندوز در 2026-12-15
    همین را گزارش کرده بود.
    """
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context
APP_DATA_FOLDER = "Kaman AI Translator"

# بازهٔ پورت مترجم: ۱۸۳۲–۱۸۴۴. کمند بازهٔ ۱۸۱۹–۱۸۳۱ را اسکن و adopt
# می‌کند، پس مترجم عمداً بازهٔ جداگانه دارد تا وقتی هر دو برنامه
# هم‌زمان بازند، تونل‌هایشان با هم تداخل نکنند (کمند نتواند تونل مترجم
# را adopt کند و مترجم نتواند روی پورت کمند بنشیند). اسکن پورت آزاد
# پورتی را که برنامهٔ دیگر گرفته رد می‌کند.
PORT_BASE = 1832
PORT_SCAN_COUNT = 13

# پورت ثابت پروکسی HTTP تونل وقتی «تونل برای لوکال‌هاست» روشن است
# (3.4.17): سرویس لوکال با همین نشانیِ ثابت به تونل وصل می‌شود؛ وقتی
# تونل از نو ساخته می‌شود (تغییر IP، مانیتور)، همان پورت دوباره گرفته
# می‌شود تا سرویس لوکال لازم نباشد دوباره راه‌اندازی شود. آخرین پورت
# بازهٔ مترجم است تا با پورت‌های SOCKS/سایفونِ نردبان که از اول بازه
# برداشته می‌شوند تداخل نکند. اگر گرفته شده باشد، نردبان با پورت آزاد
# ادامه می‌دهد و لایهٔ UI سرویس لوکال را به نشانی تازه وصل می‌کند.
LOCAL_HTTP_PORT = PORT_BASE + PORT_SCAN_COUNT - 1  # 1844

# بودجهٔ هر صحت‌سنجی سرتاسری و تعداد تلاش‌های کند هر مسیر (برگرفته از
# اندازه‌گیری کمند: مسیر سالم در همان تلاش اول در ~۱–۴ ثانیه verify
# می‌شود؛ مسیر خراب کل بودجه را می‌سوزاند).
VERIFY_TIMEOUT_S = 15
MAX_SLOW_TRIES = 5
ATTEMPT_TIMEOUT_S = 120
DIRECT_PROBE_TIMEOUT_S = 8

# رزرو زمانی برای fallback سایفون زنجیره‌ای (برگرفته از اندازه‌گیری
# ۲۰۲۶-۱۲-۰۹: برقراری سایفون ۱۲٫۶–۱۷٫۷ ثانیه؛ ۶۰ ثانیه ~۳ برابر حاشیه
# دارد). وقتی بودجهٔ کلی تنظیم شده و از این مقدار بزرگ‌تر است،
# تلاش‌های معمولی اجازه ندارند این سهم را بسوزانند تا نردبان همیشه
# به سایفون برسد.
PSIPHON_RESERVE_S = 60
# صحت‌سنجی‌های پیاپیِ کاملاً بی‌پاسخ (هیچ مقصدی هیچ پاسخی نداد) که
# یعنی مسیر داده مرده است، نه کند. سه دور ≈ ۴۵ ثانیه سکوت بعد از باز
# شدن پورت؛ مسیر سالمی که تا ۳۰ ثانیه بعد از باز شدن پورت بالا بیاید
# هنوز در دور دوم جواب می‌دهد.
MAX_DEAD_VERIFY_ROUNDS = 3

# سقف کلی اتصال از راه دکمهٔ «دریافت کلید» (مشخصات §۵٫۳): هرچقدر هم
# نردبان تلاش طولانی باشد، این فلو بیشتر از این طول نمی‌کشد.
# ۱۲۰ ثانیه هرگز به سایفون نمی‌رسید (نردبان 3.4.5 حدود ۲۰۰+ ثانیه
# تا سایفون نیاز دارد: در diag ۱۶۰٫۹ ثانیه فقط تا قبل از wg؛
# سایفون در ~۱۹۸–۲۲۰ ثانیه؛ OPS-12 در ۱۵۲٫۶ ثانیه به «اتصال امن
# برقرار نشد» رسید). ۲۴۰ ثانیه کمترین تغییر است.
KEY_PAGE_TUNNEL_BUDGET_S = 240

# مکثِ پس از شکستِ نردبان در مانیتور دوره‌ای (ثانیه): وقتی نردبان
# کامل شکست خورد، تیک ۴۵ ثانیه‌ای تا این مدت نردبان تازه نمی‌سازد و
# pill روی «اتصال امن نشد» می‌ماند (به‌جای چرخهٔ داغِ تلاشِ پیاپی و
# چشمک‌زدن pill بین «در حال اتصال…» و «نشد»). تلاشِ صریحِ کاربر
# (دکمهٔ تلاش دوباره، صفحهٔ کلید، ترجمه) از این مکث رد می‌شود — فقط
# مانیتور دوره‌ای صبر می‌کند. (3.4.12، OPS-14 روی 3.4.11: با
# fail-fast نردبان در ~۹ ثانیه می‌مرد و تیکِ بعدی پیش از نمونه‌برداری
# درایور نردبان تازه ساخته بود، پس pill به‌جای حالتِ پایانی «در حال
# اتصال…» بود.)
TUNNEL_FAILURE_COOLDOWN_S = 120

# سقف کلی نردبان وقتی فراخوان بودجه نداده است (3.5.8): پیش از این
# مانیتور/تست اتصال بدون بودجه نردبان را صدا می‌زدند و یک شکست محلی
# (Access is denied روی فایل هویت) کل ۱۷ اسلات را در ~۸٫۵ دقیقه
# می‌سوزاند؛ نشان تمام آن مدت «در حال بررسی» می‌ماند و تست اتصال
# تمام نمی‌شد. حالا هر ensure سقف دارد؛ ثبت سرد هویت gool (تا
# ~۲۲۱ ثانیه اندازه‌گیری‌شده) سقف جدا و بزرگ‌تر می‌گیرد تا وسط
# آماده‌سازی خروجی خارجی نمیرد.
LADDER_BUDGET_S = 240
# سرد: سقف تلاش gool ‏(300) + رزرو سایفون (60) + حاشیهٔ سنجش‌ها.
LADDER_COLD_BUDGET_S = 420

# توقف سریع روی خطای محلی یکسان (3.5.8): اگر چند تلاش پشت سر هم با
# همان خطای محلی (Access is denied / os error 5) بمیرند، گونه‌های
# دیگر نردبان هم همان فایل/مجوز را می‌خواهند و فقط وقت می‌سوزانند؛
# نردبان همان‌جا با خطای روشن تمام می‌شود.
LOCAL_ERROR_FAIL_FAST = 2
LOCAL_ERROR_MARKERS = ("access is denied", "os error 5",
                       "permission denied")

# فایل‌های هویتی که اتر در پوشهٔ داده می‌نویسد و روی آن‌ها ACL
# محدود (OWNER RIGHTS/SYSTEM/Administrators) می‌گذارد. اگر یک بار
# اتر با elevation اجرا شده باشد (مثلاً پروب/نصب)، مالک فایل
# Administrators می‌شود و اجرای عادی برنامه دیگر نمی‌تواند آن را
# باز کند: هر تلاش MASQUE با «Access is denied (os error 5)» همان
# لحظه می‌میرد (اثبات زنده 2026-12-13: اجرای elevated سالم، اجرای
# عادی مرگ فوری؛ WireGuard و Psiphon خالص که هویت MASQUE
# نمی‌خواهند سالم ماندند).
IDENTITY_FILES = (
    "aether.toml",
    "aether-lastconn.toml",
    "aether-masque.toml",
    "aether-masque-gool.toml",
    "aether-masque-secondary.toml",
    "aether-masque-lastconn.toml",
)

# مسیر هویت جایگزین (3.5.10): اصلاح 3.5.8 فایل غیرقابل‌دسترس را
# کنار می‌گذاشت، ولی وقتی مالک فایل Administrators است کاربر عادی
# حتی جابه‌جایش هم نمی‌تواند بکند (اثبات زنده 2026-12-13 ساعت
# 18:58: هر دو تلاش gool و MASQUE h2 با Access is denied مردند و
# نردبان ایستاد). حالا اگر فایل هویتی نه باز شود نه کنار برود،
# نردبان نمی‌میرد: همهٔ تلاش‌ها (gool و h3 و h2 و بقیه) به زیرپوشهٔ
# هویتیِ متعلق به کاربر در همان پوشهٔ aether می‌روند و اتر آنجا
# هویت تازه با مالکیت کاربر می‌سازد. انتخاب در identity-dir.txt
# ثبت می‌شود تا اجرای بعدی همان هویت گرم جایگزین را ادامه دهد،
# نه اینکه هر بار ثبت سرد تازه بسازد. فایل‌های قفل‌شدهٔ اصلی دست
# نمی‌خورند و حذف نمی‌شوند.
IDENTITY_FALLBACK_DIRS = (
    "identity-user",
    "identity-user-2",
    "identity-user-3",
    "identity-user-4",
    "identity-user-5",
)
IDENTITY_DIR_MARKER = "identity-dir.txt"
_IDENTITY_FALLBACK_RE = re.compile(r"identity-user(?:-[a-z0-9]+)*")

BLOCKED_COUNTRIES = ["IR"]

TUNNEL_DEFAULTS = {"mode": "auto", "psiphon": True, "region": "",
                     "local_tunnel": False}
# 3.4.17 («تونل برای لوکال‌هاست»): وقتی روشن است، تونل حتی با موتور
# لوکال هم بالا می‌ماند تا سرویس‌های لوکال (9Router روی localhost)
# از آن بگذرند؛ پیش‌فرض خاموش — تونلِ لوکال هرگز خودبه‌خود روشن
# نمی‌شود. حالت direct همیشه بر این گزینه می‌چربد (تونل کاملاً خاموش).
# 3.4.16 (ایراد ۶، جایگزین ایراد ۴): بخش «جداسازی» کامل حذف شد —
# کلید isolation دیگر نه در پیش‌فرض‌هاست، نه در UI؛ مقدار ذخیره‌شدهٔ
# قدیمی در normalize_tunnel نادیده گرفته می‌شود. پروسس تونل همیشه از
# متغیرهای پروکسی VPN سیستم جدا ساخته می‌شود (_aether_env)، چون تونل
# فقط وقتی اسپاون می‌شود که واقعاً در حال استفاده است؛ در حالت مستقیم
# اصلاً تونلی در کار نیست که جداسازی معنایی داشته باشد.

# همتای MASQUE که PattN با آن کار می‌کند (یک لبهٔ عمومی Cloudflare):
# با peer ثابت، اتر مستقیم به دروازهٔ شناخته‌شده وصل می‌شود و اسکن
# ۲۰۷۹ نامزد لازم نیست — اتصال در ~۵ ثانیه بالا می‌آید، نه ۳۹ ثانیه
# یا تایم‌اوت. اگر این peer از کار بیفتد، نردبان سراغ تلاش بعدی می‌رود.
MASQUE_PEER = "162.159.199.102:443"

# کشورهایی که ارائه‌دهنده‌های بزرگ از آن‌ها سرویس نمی‌دهند؛ تونل فقط
# وقتی لازم است که کشور شناسایی‌شده در این فهرست باشد (حالت auto).
# کاربر روی VPN با خروجی غیرایرانی، از اتصال خودش استفاده می‌کند.

MASQUE_SNI_V4 = [
    "chatgpt.com",
    # 3.5.15: chatgpt.com روی اینترنت صاحب برنامه فیلتر شده
    # (2026-12-14) و grok.com آنجا رد می‌شود (اندازه‌گیری زنده:
    # اتصال در 4.2 ثانیه)؛ scopus.com مرده است و هر تلاش ~80
    # ثانیه می‌سوزاند. grok.com دوم است تا نام فیلترشدهٔ اول
    # به نامی بیفتد که جواب می‌دهد.
    "grok.com",
    "scopus.com",
    "sourceforge.net",
    "speedtest.net",
    "npmjs.com",
    "tandfonline.com",
    "speedtest.org",
    "qaraati.ir",
    "iranva.ir",
    "yahoo.com",
]
MASQUE_SNI_TRIES = 3

# پلهٔ خروجی کشوری نردبان (3.5.0، دستور کاربر 2026-12-12): gool با
# NAT64 کشور GB — اندازه‌گیری واقعی اتر 2.5.0 روی همین شبکه: برقراری
# گرم 4.4s، پاسخ 0.72s، خروجی دقیق GB و هر دو ارائه‌دهندهٔ سنجیده‌شده
# (Gemini و OpenRouter) باز؛ h3 با هندشیک DE کندتر (29.9s، پاسخ
# 6.68s) و وابسته به بالا آمدن سایفون بود، پس قدم میانی gool-GB است.
# دستور دقیقاً همان دستور اثبات‌شدهٔ پروب است: بدون --peer و بدون
# چرخش SNI (پرچم masque ندارد تا build_args آن‌ها را اضافه نکند).
# هویت gool در <masque config>-gool.toml کنار بقیهٔ هویت‌ها در پوشهٔ
# داده می‌ماند؛ ثبت سرد آن یک‌بار است (در پروب 221s) و سقف جدا دارد.
COUNTRY_EXIT_ATTEMPT = {"id": "gool-gb",
                        "args": ["--gool", "--nat64", "GB"],
                        "label": "GB exit · gool", "country_exit": True}
GOOL_IDENTITY_FILE = "aether-masque-gool.toml"
GOOL_GB_WARM_TIMEOUT_S = 60
GOOL_GB_COLD_TIMEOUT_S = 300

# نردبان تلاش‌ها، به ترتیب. سایفون فقط وقتی در تنظیمات روشن است اضافه
# می‌شود؛ `--psiphon-reverse` عمداً در نردبان نیست چون خروجی‌اش WARP
# است و مشکل مسدود بودن جغرافیایی خروجی را حل نمی‌کند.
BASE_ATTEMPTS = [
    {"id": "masque-h2", "args": ["--masque", "--h2"],
     "label": "MASQUE · HTTP/2", "masque": True},
    {"id": "masque-h3", "args": ["--masque", "--h3"],
     "label": "MASQUE · HTTP/3", "masque": True},
    {"id": "wg", "args": ["--wg"], "label": "WireGuard"},
    {"id": "gool", "args": ["--gool"],
     "label": "WireGuard over MASQUE", "masque": True},
    {"id": "mim", "args": ["--mim"],
     "label": "MASQUE in MASQUE", "masque": True},
]
PSIPHON_ATTEMPTS = [
    # Chained Psiphon is the FALLBACK (only when the normal route is
    # blocked for the provider): MASQUE-H2 to the fixed peer, with
    # Psiphon chained inside (aether -> warp -> psiphon -> internet),
    # so the egress is Psiphon's, not WARP's. Same recipe as PattN's
    # working setup (idea only). "masque" makes the SNI loop and the
    # fixed --peer apply here too.
    {"id": "psiphon",
     "args": ["--masque", "--h2", "--psiphon", "--psiphon-mode", "auto"],
     "label": "Psiphon in tunnel", "masque": True},
    {"id": "psiphon-only", "args": ["--psiphon-only"], "label": "Psiphon"},
]

PROVIDER_ENDPOINTS = {
    "gemini": "https://generativelanguage.googleapis.com/",
    "anthropic": "https://api.anthropic.com/",
}

# کدهایی که یعنی «تونل ترافیک را عبور می‌دهد ولی مقصد، این خروجی را
# از نظر جغرافیایی مسدود کرده است» — چنین مسیری برای آن ارائه‌دهنده
# مردود است و نردبان سراغ تلاش بعدی (خروجی دیگر) می‌رود.
GEO_BLOCKED_CODES = (403, 451)
LOCATION_MARKERS = (
    "location", "country", "not supported", "unavailable",
    "not available in your", "geographic",
)

# پسوند مسیر باینری فرزند سایفونِ خودِ مترجم — هم کپیِ repo (dev) و هم
# استخراجِ موقتِ PyInstaller (‏_MEI…\vendor\aether\pt\…‎) به همین پسوند
# ختم می‌شوند؛ فرزندِ PattN/Kemend پوشهٔ خودش را دارد و این پسوند را
# ندارد. برای تشخیص «مال ماست» در پاک‌سازی یتیم‌ها (3.4.11).
PSIPHON_CHILD_SUFFIX = "vendor\\aether\\pt\\psiphon-tunnel-core.exe"


def normalize_tunnel(stored):
    """تنظیمات تونل را از دادهٔ ذخیره‌شده کامل می‌کند (مهاجرت بی‌صدا).

    همیشه یک dict تازه برمی‌گرداند تا CONFIG_DEFAULTS مشترک جهش نکند.
    """
    out = dict(TUNNEL_DEFAULTS)
    if isinstance(stored, dict):
        if stored.get("mode") in ("auto", "tunnel", "direct"):
            out["mode"] = stored["mode"]
        if isinstance(stored.get("psiphon"), bool):
            out["psiphon"] = stored["psiphon"]
        if isinstance(stored.get("region"), str):
            out["region"] = stored["region"].strip().upper()[:2]
        if isinstance(stored.get("local_tunnel"), bool):
            out["local_tunnel"] = stored["local_tunnel"]
        # 3.4.16 (ایراد ۶): کلید قدیمیِ isolation نادیده گرفته می‌شود —
        # بخش جداسازی از تنظیمات حذف شد؛ نه خوانده می‌شود، نه برگردانده
        # می‌شود.
    return out


def _is_loopback(host):
    return (host or "").lower() in (
        "localhost", "127.0.0.1", "::1", "0.0.0.0", "[::1]",
    )


def is_valid_proxy_url(url):
    """نشانی پروکسی دستی معتبر است؟ همان قانون validate_config در
    kaman_core (scheme الزامی + hostname)، به‌علاوهٔ socks5/socks که
    کرومیوم می‌پذیرد. مقدار بی‌معنی (بدون scheme، با فاصله، بدون
    host) یعنی صفحهٔ کلید بی‌صدا لود نمی‌شود، پس پیش از فرستادن به
    مرورگر/موتور رد می‌شود."""
    text = (url or "").strip()
    if not text or any(ch.isspace() for ch in text):
        return False
    parsed = urllib.parse.urlparse(text)
    if parsed.scheme not in ("http", "https", "socks5", "socks"):
        return False
    if not parsed.hostname:
        return False
    return True


def provider_endpoint(provider, base_url=""):
    """آدرس ریشهٔ ارائه‌دهنده برای صحت‌سنجی + اینکه آیا لوکال است.

    برمی‌گرداند (endpoint_url, is_local). سرور لوکال هرگز به تونل
    نیاز ندارد و همیشه مستقیم است.
    """
    base_url = (base_url or "").strip()
    if base_url:
        parsed = urllib.parse.urlparse(base_url)
        host = (parsed.hostname or "").lower()
        if _is_loopback(host):
            return base_url.rstrip("/") + "/", True
        root = f"{parsed.scheme or 'https'}://{parsed.netloc}/"
        return root, False
    if provider == "anthropic":
        return PROVIDER_ENDPOINTS["anthropic"], False
    if provider == "openai":
        # بدون آدرس، سرور پیش‌فرض لوکال است (Ollama).
        return "http://localhost:11434/", True
    return PROVIDER_ENDPOINTS["gemini"], False


def effective_base_url(cfg):
    """آدرس پایهٔ مؤثر ارائه‌دهندهٔ فعال از روی cfg.

    فیلد base_url در cfg پیش‌فرضش آدرس لوکال Ollama است (پیش‌فرض
    OpenAI)؛ برای Gemini/Anthropic این مقدار بی‌معناست و نباید باعث
    شود ارائه‌دهنده «لوکال» شمرده شود و تونل هرگز بالا نیاید. همان
    منطق make_engine در kaman_core: آدرس لوکالِ پیش‌فرض خالی شمرده
    می‌شود و Anthropic در حالت default همیشه به api.anthropic.com
    می‌رود.
    """
    cfg = cfg or {}
    provider = (cfg.get("provider") or "gemini").strip().lower()
    base_url = (cfg.get("base_url") or "").strip()
    if base_url.rstrip("/") == "http://localhost:11434/v1":
        return ""
    if provider == "anthropic":
        if (cfg.get("anthropic_base_mode") or "default") == "default":
            return ""
    return base_url


def key_page_tunnel_provider(provider, base_url=""):
    """ارائه‌دهندهٔ مؤثر برای تونلِ صفحهٔ دریافت کلید.

    صفحهٔ کلید همیشه یک صفحهٔ راه‌دور است (aistudio، console، یا
    نشانی سفارشی کاربر)؛ تونل باید ترافیک راه‌دور را ببرد. وقتی
    موتورِ فعال یک سرور لوکال است (مثلاً OpenAI روی 127.0.0.1)،
    ensure() با is_local بی‌صدا برمی‌گردد و هیچ تونلی بالا نمی‌آید
    — پس OPS-13: دکمهٔ «روشن کردن اتصال امن» ترد را روشن می‌کند ولی
    تونل هرگز بالا نمی‌آید و صفحه باز نمی‌شود. در این حالت به Gemini
    (راه‌دور) برمی‌گردیم تا تونل ساخته و صحت‌سنجی شود؛ تونل
    ارائه‌دهنده‌محور نیست و صفحهٔ کلید از همان اتصال باز می‌شود.
    برای موتور راه‌دور، همان (provider, base_url) برمی‌گردد.
    """
    _endpoint, is_local = provider_endpoint(provider, base_url)
    if is_local:
        return "gemini", ""
    return (provider or "gemini"), (base_url or "")


def _status_from_response(status, body):
    """True وقتی پاسخ HTTP یعنی مسیر به مقصد می‌رسد و مسدود نیست."""
    if status is None:
        return False
    if status in GEO_BLOCKED_CODES:
        folded = (body or "").casefold()
        if any(m in folded for m in LOCATION_MARKERS):
            return False
        # 403 بدون نشانهٔ مکانی هم برای مقصد مسدود شمرده می‌شود؛
        # مسیر امن‌تر این است که تلاش بعدی امتحان شود.
        return False
    return 100 <= status < 600


def _strict_geo_blocked(endpoint, country):
    """True وقتی ریشهٔ ارائه‌دهندهٔ شناخته‌شدهٔ سخت‌گیر (Gemini/
    Anthropic) از کشور مسدود سنجیده می‌شود: ریشه مستقیم جواب
    می‌دهد (از IR ‏404) ولی خود API از آن کشور مسدود است، پس
    پاسخ ریشه «مستقیم کار می‌کند» را ثابت نمی‌کند و هیچ تصمیم
    مستقیمی نباید بر آن بنا شود (3.6.12: شاخهٔ تغییر ارائه‌دهنده
    این نگهبان را نداشت؛ ذخیرهٔ تنظیمات با تعویض ارائه‌دهندهٔ
    لوکال به Gemini تونل را تخریب و برچسب را «مستقیم» کرد و
    مانیتور هم به‌خاطر direct_ok مسموم دیگر تونل را نساخت)."""
    return (endpoint in PROVIDER_ENDPOINTS.values()
            and (country or "") in BLOCKED_COUNTRIES)


def _direct_status_ok(status):
    """True وقتی پاسخ مستقیم یعنی مسیر عادی برای ارائه‌دهنده کار
    می‌کند و نردبان لازم نیست. 403/451 (بسته/رد جغرافیایی)، 429
    (رد نرخ — خروجی دیگر ممکن است قبول شود)، 5xx و بی‌پاسخی یعنی
    پلهٔ بعدی نردبان (خروجی کشوری) آزموده شود."""
    if status is None:
        return False
    if status in GEO_BLOCKED_CODES or status == 429 or status >= 500:
        return False
    return 100 <= status < 600


def _http_get_raw(url, timeout_s, proxy=None, no_proxy=False):
    """GET ساده؛ برمی‌گرداند (status, body) یا None در صورت نرسیدن.
    no_proxy یعنی پروکسی سیستمی (که VPN سیستم ممکن است گذاشته باشد)
    کاملاً نادیده گرفته شود.

    توجه: این نسخهٔ خام است — سوکتِ گیرکرده می‌تواند فراخوانی را
    بیش از timeout_s نگه دارد (پروب زندهٔ 3.4.18: timeout سوکتِ
    urllib جلوی سیاه‌چالهٔ سایفونِ یتیم را نمی‌گیرد). همیشه از
    _http_get (نسخهٔ محدودشده) استفاده کن.
    """
    handlers = []
    if proxy:
        handlers.append(
            urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        )
    elif no_proxy:
        # یک ProxyHandler خالی یعنی «بدون پروکسی»؛ برخلاف opener
        # پیش‌فرض که پروکسی را از محیط/رجیستری می‌خواند.
        handlers.append(urllib.request.ProxyHandler({}))
    handlers.append(urllib.request.HTTPSHandler(
        context=secure_ssl_context()))
    opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(url, method="GET")
    try:
        with opener.open(req, timeout=timeout_s) as resp:
            return resp.status, resp.read(4096).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(4096).decode("utf-8", "replace")
        except Exception:
            body = ""
        return exc.code, body
    except Exception:
        return None


def _http_get(url, timeout_s, proxy=None, no_proxy=False):
    """GET ساده با سقفِ سختِ زمانی که سوکت هم نمی‌تواند از آن رد شود.

    3.4.18 (مورد ۲، پروب زنده): فرزندِ یتیمِ سایفون بعد از مرگ
    aether زنده می‌ماند و روی درگاهِ پروکسی گوش می‌دهد ولی هرگز
    جواب نمی‌دهد — سیاه‌چاله‌ای که timeout سوکتِ urllib جلویش را
    نمی‌گیرد و تردِ مانیتور را دقیقه‌ها در verify_proxy گیر
    می‌اندازد (بیلد ۵: تیکِ 00:56:31 پنج‌ونیم دقیقه گیر کرد؛ بیلد ۶:
    با وجودِ محدود کردنِ verify، تیکِ 02:04:33 دوباره گیر کرد —
    چون detect_ip هم از همین فراخوانیِ خام استفاده می‌کرد). این
    تابع فراخوانیِ خام را در تردِ دیمن می‌دود و حداکثر timeout+۲
    ثانیه منتظر می‌ماند؛ اگر تردِ سوکت گیر کرد، همان‌جا None
    برمی‌گردد و تردِ گیرکرده با بسته‌شدن برنامه می‌میرد. همهٔ
    فراخوان‌های HTTP مدیر تونل از همین‌جا می‌گذرند.
    """
    box = {}

    def _run():
        try:
            box["r"] = _http_get_raw(url, timeout_s, proxy=proxy,
                                     no_proxy=no_proxy)
        except BaseException as exc:  # noqa: BLE001
            box["e"] = exc

    th = threading.Thread(target=_run, daemon=True)
    th.start()
    th.join(timeout=timeout_s + 2)
    if th.is_alive():
        return None
    if "e" in box:
        return None
    return box.get("r")


def _http_get_bounded(url, timeout_s, proxy=None, no_proxy=False):
    """نامِ مستعارِ _http_get (برای سازگاری) — همان سقفِ سخت."""
    return _http_get(url, timeout_s, proxy=proxy, no_proxy=no_proxy)


def _parse_trace(text):
    kv = {}
    for line in (text or "").split("\n"):
        i = line.find("=")
        if i > 0:
            kv[line[:i]] = line[i + 1:]
    return {
        "ip": kv.get("ip") or None,
        "country": (kv.get("loc") or "").upper(),
        "city": kv.get("city") or kv.get("colocode") or "",
    }


def _no_window_kwargs():
    """kwargs برای subprocess.run/Popen در ویندوز تا پنجرهٔ کنسول (CMD)
    چشمک نزند.

    powershell/tasklist/taskkill برنامه‌های کنسولی‌اند؛ بدون
    CREATE_NO_WINDOW هر فراخوانی — از جمله دو فراخوانی
    _system_vpn_active در هر _emit و taskkill موقع کشتن aether —
    یک پنجرهٔ CMD باز و بسته می‌کند (باگ 3.4.14: چشمک CMD موقع باز
    شدن برنامه و موقع کار). روی غیرویندوز خالی برمی‌گردد؛
    getattr است چون CREATE_NO_WINDOW فقط در ویندوز تعریف شده."""
    if sys.platform == "win32":
        return {"creationflags": getattr(
            subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


# 3.6.11: پیوند عمر اتر به عمر خود برنامه با Job Object ویندوز.
#
# علت یتیم شدن (اثبات 2026-12-15 در 3.6.10: شش اترِ نمونه‌های قبلی
# هر ۱۳ پورت 1832 تا 1844 را گرفته بودند): اتر یک پروسس مستقل بود و
# تنها راه مرگش stop()/atexit برنامه بود. بستن عادی با سقف ۱٫۵ ثانیه،
# کرش، کشته شدن پروسس، یا بسته شدن توسط نصاب — در همهٔ این‌ها یا
# stop() اصلاً اجرا نمی‌شود یا پیش از مرگ واقعی اتر تمام می‌شود و اتر
# (و فرزند سایفونش) زنده می‌ماند و پورت‌ها را نگه می‌دارد.
#
# پیشگیری در ریشه: هر اتر عضو یک Job Object با
# JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE می‌شود و دستهٔ Job فقط دست خود
# برنامه است (غیرقابل‌ارث). هر وقت پروسس برنامه به هر شکل تمام شود —
# عادی، کرش، taskkill — سیستم‌عامل دسته را می‌بندد و همهٔ عضوهای Job
# (اتر و فرزند سایفونش که خودکار عضو می‌شود) همان‌جا کشته می‌شوند.
# پاک‌سازی یتیم‌های 3.6.10 به‌عنوان پشتیبان سر جایش می‌ماند.
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_CREATE_SUSPENDED = 0x00000004


def _close_win_handle(handle):
    if not handle or sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(
            ctypes.c_void_p(handle))
    except Exception:
        pass


def _create_kill_on_close_job():
    """Job Object تازه با KILL_ON_JOB_CLOSE بساز؛ دسته (int) یا None.

    دسته با lpJobAttributes=NULL ساخته می‌شود، پس ارث‌بری نیست: اتر و
    هیچ فرزند دیگری دسته را به ارث نمی‌برد وگرنه با مرگ برنامه Job
    بسته نمی‌شد. هیچ سقف دیگری (حافظه/تعداد پروسس) گذاشته نمی‌شود و
    breakaway هم مجاز نیست تا فرزند سایفون نتواند از Job بیرون بزند.
    best-effort: هر خطایی یعنی None و اسپاون مثل قبل ادامه پیدا می‌کند
    (پاک‌سازی یتیم 3.6.10 پشتیبان است)."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class _IoCounters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_ulonglong) for name in (
                "ReadOperationCount", "WriteOperationCount",
                "OtherOperationCount", "ReadTransferCount",
                "WriteTransferCount", "OtherTransferCount")]

        class _BasicLimit(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class _ExtendedLimit(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", _BasicLimit),
                ("IoInfo", _IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.CreateJobObjectW.argtypes = [
            wintypes.LPVOID, wintypes.LPCWSTR]
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = _ExtendedLimit()
        info.BasicLimitInformation.LimitFlags = \
            _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        kernel32.SetInformationJobObject.restype = wintypes.BOOL
        kernel32.SetInformationJobObject.argtypes = [
            wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID,
            wintypes.DWORD]
        ok = kernel32.SetInformationJobObject(
            job, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(info), ctypes.sizeof(info))
        if not ok:
            _close_win_handle(int(job))
            return None
        return int(job)
    except Exception:
        return None


def _assign_pid_to_job(job, pid):
    """پروسس pid را عضو Job کن؛ True یعنی پیوند عمر برقرار شد."""
    if not job or not pid or sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [
            wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        # PROCESS_SET_QUOTA | PROCESS_TERMINATE — همان دسترسی‌ای که
        # AssignProcessToJobObject می‌خواهد، نه بیشتر.
        proc = kernel32.OpenProcess(0x0100 | 0x0001, False, int(pid))
        if not proc:
            return False
        try:
            kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
            kernel32.AssignProcessToJobObject.argtypes = [
                wintypes.HANDLE, wintypes.HANDLE]
            return bool(kernel32.AssignProcessToJobObject(
                ctypes.c_void_p(job), proc))
        finally:
            _close_win_handle(int(proc))
    except Exception:
        return False


def _resume_suspended_pid(pid):
    """ترد اصلی پروسس معلق را ادامه بده (بعد از پیوند Job).

    Popen دستهٔ ترد را نمی‌دهد، پس تردهای pid از snapshot سیستم
    پیدا می‌شوند. پروسس تازه‌ساخته‌شدهٔ معلق فقط همان یک ترد اصلی
    را دارد. چند بار تلاش می‌شود تا snapshot جا نماند؛ برمی‌گرداند
    True وقتی دست‌کم یک ترد ادامه پیدا کرد."""
    if not pid or sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class _ThreadEntry(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ThreadID", wintypes.DWORD),
                ("th32OwnerProcessID", wintypes.DWORD),
                ("tpBasePri", wintypes.LONG),
                ("tpDeltaPri", wintypes.LONG),
                ("dwFlags", wintypes.DWORD),
            ]

        kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        kernel32.CreateToolhelp32Snapshot.argtypes = [
            wintypes.DWORD, wintypes.DWORD]
        kernel32.OpenThread.restype = wintypes.HANDLE
        kernel32.OpenThread.argtypes = [
            wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        for _ in range(20):
            # TH32CS_SNAPTHREAD
            snap = kernel32.CreateToolhelp32Snapshot(0x00000004, 0)
            if not snap or int(snap) == -1:
                time.sleep(0.05)
                continue
            resumed = 0
            try:
                entry = _ThreadEntry()
                entry.dwSize = ctypes.sizeof(entry)
                found = kernel32.Thread32First(
                    snap, ctypes.byref(entry))
                while found:
                    if entry.th32OwnerProcessID == int(pid):
                        # THREAD_SUSPEND_RESUME
                        thread = kernel32.OpenThread(
                            0x0002, False, entry.th32ThreadID)
                        if thread:
                            try:
                                if kernel32.ResumeThread(
                                        thread) != 0xFFFFFFFF:
                                    resumed += 1
                            finally:
                                _close_win_handle(int(thread))
                    entry.dwSize = ctypes.sizeof(entry)
                    found = kernel32.Thread32Next(
                        snap, ctypes.byref(entry))
            finally:
                _close_win_handle(int(snap))
            if resumed:
                return True
            time.sleep(0.05)
        return False
    except Exception:
        return False


class TunnelManager:
    """مدیر تونل Aether برای یک پروسس مترجم (بدون Qt)."""

    def __init__(self, vendor_dir=None, data_dir=None,
                 on_status=None, on_log=None):
        self.vendor_dir = vendor_dir
        self.data_dir_path = data_dir
        self.on_status = on_status
        self.on_log = on_log
        self.bin_path = None
        self.proc = None
        self.socks_port = 0
        self.http_port = 0
        self.using_tunnel = False
        self.is_active = False
        self.last_ip = None
        self.last_country = None
        self.exit_ip = None
        self.exit_country = None
        self.protocol_label = None
        self.recipe_key = None
        self.last_check = None
        self.last_error = None
        self.last_status = None
        self._forced = False
        self._rejecting = False
        self._ip_cache = None
        self._settings = dict(TUNNEL_DEFAULTS)
        # 3.4.16 (pill وابسته به ارائه‌دهنده): ارائه‌دهنده/آدرس/حالتی
        # که تصمیمِ مسیرِ فعلی برایش گرفته شد. تونلِ بالا مالِ همین
        # تصمیم است؛ ensure() با ارائه‌دهندهٔ دیگر باید دسترسی مستقیم
        # او را دوباره بسنجد، نه اینکه همان مسیر را برگرداند.
        self._route_provider = None
        self._route_base_url = None
        self._route_mode = None
        # تصمیم «مستقیم کار می‌کند» برای (ارائه‌دهنده، آدرس، IP) —
        # مانیتور دوره‌ای با همان IP دوباره پروب مستقیم نمی‌زند و
        # تونل بی‌دلیل بالا نمی‌آورد؛ IP عوض شود، تصمیم تازه گرفته
        # می‌شود.
        self._direct_ok_route = None
        self._last_direct_status = None
        # ردّ آخرین نردبان: [(attempt_id, "ok"/error), ...] به ترتیب
        # اجرا — برای گزارش/پروب ترتیب پله‌ها.
        self.last_ladder = []
        # RLock، نه Lock: refresh() قفل را می‌گیرد و
        # _refresh_locked() وقتی تونل لازم است ensure() را صدا
        # می‌زند که همان قفل را دوباره می‌خواهد. با Lock ساده،
        # ترد تایمر ۴۵ ثانیه‌ای GUI در اولین تیک deadlock می‌کرد:
        # pill برای همیشه «مستقیم» می‌ماند، فرزند aether هرگز
        # ظاهر نمی‌شد و هر ensure() بعدی (صفحهٔ کلید، تست اتصال،
        # ترجمهٔ دسته‌ای) تا watchdog خودش قفل می‌ماند (اثبات:
        # t346-probe-deadlock، 2026-12-10).
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._output_lines = []
        self._last_failure_at = None
        # 3.4.15: پرچم خاموش شدن — وقتی stop() صدا زده شد، هیچ نردبان
        # در حال اجرا حق اسپاونِ aether تازه ندارد (وگرنه stop()
        # پروسس را می‌کشت و نردبان بلافاصله یکی تازه می‌ساخت و
        # bootloader موقع پاک کردن _MEI هشدار می‌داد).
        self._shutting_down = False
        # pid آخرین aether خودمان — برای اینکه موقع خاموش شدن، فرزند
        # سایفونِ همان aether را با والدش پیدا کنیم، حتی وقتی aether
        # مرده و سایفون یتیم شده است.
        self._last_aether_pid = 0
        # پوشهٔ هویتی که _repair_identity_access برای این اجرا حل
        # کرده است (اصلی یا جایگزین کاربر، 3.5.10)؛ None یعنی هنوز
        # حل نشده و identity_dir() پوشهٔ اصلی را می‌دهد.
        self._identity_dir = None
        # 3.6.3: نگه‌داشتن انتشار وضعیت (تست اتصال). حین نگه‌داری،
        # _emit وضعیت آخر را ذخیره می‌کند ولی on_status صدا زده
        # نمی‌شود؛ هنگام آزاد شدن بیرونی‌ترین نگه‌داری فقط وضعیت
        # نهایی یک بار می‌رسد تا برچسب اتصال نوسان نکند.
        self._status_hold_depth = 0
        self._status_hold_lock = threading.Lock()
        self._held_status = None
        # 3.6.4: شمارهٔ ترتیب هر وضعیت. انتشار بیرون از قفل نگه‌داری
        # انجام می‌شد و وضعیت میانیِ پیش از تست می‌توانست بعد از
        # شروع تست (صف سیگنال Qt) یا بعد از وضعیت نهایی به برچسب
        # برسد و نوسان بسازد. حالا هر وضعیت شماره دارد و تحویل
        # فقط به ترتیب شماره انجام می‌شود؛ کهنه دور ریخته می‌شود.
        self._status_seq = 0
        self._status_delivered_seq = 0
        self._status_delivery_lock = threading.Lock()
        # 3.6.11: دستهٔ Job Object که عمر اتر (و سایفونش) را به عمر
        # همین پروسس گره می‌زند؛ تنبل و فقط در اولین اسپاون ساخته
        # می‌شود و تا خاموشی کامل تونل (stop/teardown) یا مرگ پروسس
        # باز می‌ماند. _job_bound_pid یعنی pid آخرین اتری که پیوندش
        # ثابت شد (۰ یعنی پیوند برقرار نشد و پشتیبان 3.6.10 حاکم است).
        self._job_handle = None
        self._job_bound_pid = 0
        self._job_lock = threading.Lock()
        # 3.6.18: ترجمهٔ در جریان. مانیتور دوره‌ای وقتی ترجمه‌ای
        # در جریان است تونل را زیر درخواست در حال انجام نمی‌کشد؛
        # پروب ناموفقش می‌تواند گذرا باشد و کشتن پروسس همان
        # درخواست را می‌کشت («تونل وسط ترجمهٔ کل کتاب قطع شد»).
        # اگر تونل واقعاً مرده باشد نگهبان ترجمه همان‌جا می‌بیند
        # و بازسازی + ادامهٔ همان صفحه انجام می‌شود.
        self._translation_active = 0
        self._translation_lock = threading.Lock()

    def _set_route(self, provider, base_url, mode):
        """ثبت تصمیمِ مسیر برای ارائه‌دهنده/آدرس/حالتِ داده‌شده."""
        self._route_provider = provider
        self._route_base_url = base_url
        self._route_mode = mode

    def note_translation_started(self):
        with self._translation_lock:
            self._translation_active += 1

    def note_translation_finished(self):
        with self._translation_lock:
            self._translation_active = max(
                0, self._translation_active - 1)

    def translation_active(self):
        with self._translation_lock:
            return self._translation_active > 0

    def request_stop(self):
        """لغو نرم تلاشِ در جریان (از ترد UI): حلقهٔ تلاش بین
        مرحله‌ها آن را می‌بیند و پروسس جاری را می‌کشد."""
        self._stop_event.set()

    def _clear_stop(self):
        self._stop_event.clear()

    # ------------------------------------------------------------ مسیرها

    def data_dir(self):
        if self.data_dir_path:
            path = os.path.join(self.data_dir_path, "aether")
        else:
            base = os.environ.get("APPDATA") or os.path.expanduser("~")
            path = os.path.join(base, APP_DATA_FOLDER, "aether")
        os.makedirs(path, exist_ok=True)
        return path

    def _candidate_binary_paths(self):
        paths = []
        # 3.4.15: در اجرای نصب‌شده (frozen)، اول کپیِ کنار exe
        # ({app}\vendor\aether — همان که Inno Setup می‌گذارد) را
        # برمی‌داریم، نه کپیِ _MEI را. پس تصویر aether (و فرزند
        # سایفونش) بیرون از پوشهٔ موقت PyInstaller است و حتی اگر
        # فرزندی موقع خروج زنده بماند، bootloader می‌تواند _MEI را
        # پاک کند. در اجرای portable (کنار exe کپی نیست) و dev،
        # مثل قبل به _MEI / ریپو برمی‌گردیم.
        if getattr(sys, "frozen", False):
            exe_dir = os.path.dirname(os.path.abspath(sys.executable))
            paths.append(
                os.path.join(exe_dir, "vendor", "aether", "aether.exe"))
            paths.append(os.path.join(exe_dir, "vendor", "aether.exe"))
        if self.vendor_dir:
            paths.append(
                os.path.join(self.vendor_dir, "aether", "aether.exe"))
            paths.append(os.path.join(self.vendor_dir, "aether.exe"))
        if hasattr(sys, "_MEIPASS"):
            paths.append(
                os.path.join(sys._MEIPASS, "vendor", "aether", "aether.exe"))
        here = os.path.dirname(os.path.abspath(__file__))
        paths.append(os.path.join(here, "vendor", "aether", "aether.exe"))
        paths.append(os.path.join(here, "vendor", "aether.exe"))
        return paths

    def find_binary(self):
        if self.bin_path and os.path.isfile(self.bin_path):
            return self.bin_path
        for cand in self._candidate_binary_paths():
            if os.path.isfile(cand):
                self.bin_path = cand
                return cand
        return None

    def bundled_vendor_dir(self):
        """پوشهٔ vendor باندل‌شده (لیست سایفون آنجاست) — همان ترتیب
        اولویت باینری اتر: کنار exe نصب‌شده، vendor_dir، _MEI، ریپو."""
        candidates = []
        if getattr(sys, "frozen", False):
            exe_dir = os.path.dirname(os.path.abspath(sys.executable))
            candidates.append(os.path.join(exe_dir, "vendor"))
        if self.vendor_dir:
            candidates.append(self.vendor_dir)
        if hasattr(sys, "_MEIPASS"):
            candidates.append(os.path.join(sys._MEIPASS, "vendor"))
        here = os.path.dirname(os.path.abspath(__file__))
        candidates.append(os.path.join(here, "vendor"))
        for cand in candidates:
            if os.path.isfile(os.path.join(
                    cand, psiphon_servers.LIST_FILE)):
                return cand
        return candidates[0] if candidates else here

    def updater_vendor_dir(self):
        """هدف جایگزینی آپدیت‌کننده: vendor کنار exe نصب‌شده (یا ریپو در
        dev) — هرگز _MEI موقت PyInstaller، وگرنه آپدیت با بستن برنامه
        گم می‌شود. لیست باندل برای بوت‌استرپ جداگانه از
        bundled_vendor_dir خوانده می‌شود."""
        if getattr(sys, "frozen", False):
            exe_dir = os.path.dirname(os.path.abspath(sys.executable))
            return os.path.join(exe_dir, "vendor")
        if self.vendor_dir:
            return self.vendor_dir
        here = os.path.dirname(os.path.abspath(__file__))
        return os.path.join(here, "vendor")

    def psiphon_entries_path(self):
        """فایل ورودی‌های بررسی‌شدهٔ لیست سایفون یا None (3.4.19:
        بوت‌استرپ — اولین اتصال سایفون به دانلود لیست وابسته نیست).
        باندل تازه‌تر هنگام همین فراخوانی جای لیست فعال را می‌گیرد."""
        try:
            return psiphon_servers.ensure_entries(
                self.bundled_vendor_dir(), self.data_dir())
        except Exception:
            return None

    def _log(self, text):
        if self.on_log:
            try:
                self.on_log(text)
            except Exception:
                pass

    def status_hold_active(self):
        """True وقتی انتشار وضعیت نگه داشته شده است (تست اتصال)."""
        with self._status_hold_lock:
            return self._status_hold_depth > 0

    def acquire_status_hold(self):
        """نگه‌داری انتشار وضعیت را همین حالا بگیر (3.6.4).

        برمی‌گرداند تابعی برای آزاد کردن؛ آزاد کردن دوباره بی‌اثر
        است. تست اتصال نگه‌داری را در لحظهٔ زدن دکمه (ساخت کارگر
        روی ترد رابط) می‌گیرد، نه وقتی ترد دیمن تست شروع شد؛ وگرنه
        تیک مانیتور یا تصمیم مسیر در فاصلهٔ شروع ترد به برچسب
        می‌رسید. هنگام آزاد شدن بیرونی‌ترین نگه‌داری فقط وضعیت
        واقعی نهایی یک بار منتشر می‌شود.
        """
        with self._status_hold_lock:
            self._status_hold_depth += 1
        released = []

        def release():
            if released:
                return
            released.append(True)
            status = None
            with self._status_hold_lock:
                self._status_hold_depth -= 1
                if self._status_hold_depth == 0:
                    held = self._held_status
                    self._held_status = None
                    if held is not None:
                        # 3.6.5: وضعیت نهایی از وضعیت واقعی مدیر
                        # ساخته می‌شود، نه از آخرین وضعیت میانی
                        # نگه‌داشته‌شده. تست اتصال مسیر ارائه‌دهندهٔ
                        # دیگری را می‌سنجد و «مستقیم» میانی می‌ساخت،
                        # بعد مانیتور دوباره «اتصال امن» می‌کرد و
                        # برچسب نوسان می‌دید. حالا اگر تونل واقعاً
                        # بالاست نهایی «اتصال امن» است و فقط یک بار
                        # می‌رسد.
                        status = dict(held)
                        if self.using_tunnel:
                            status["state"] = "tunnel"
                        elif held.get("state") in ("error", "offline"):
                            status["state"] = held["state"]
                        elif self.is_active:
                            status["state"] = "direct"
                        status.update({
                            "using_tunnel": self.using_tunnel,
                            "protocol": self.protocol_label,
                            "port": self.http_port,
                            "exit_country": self.exit_country,
                            "last_check": time.strftime("%H:%M:%S"),
                        })
                        self._status_seq += 1
                        status["_seq"] = self._status_seq
                        self.last_status = dict(status)
            if status is not None:
                self._deliver_status(status, force=True)

        return release

    @contextlib.contextmanager
    def hold_status(self):
        """انتشار وضعیت به رابط را تا پایان بلوک نگه دار (3.6.3).

        وضعیت‌های میانی (در حال بررسی/مستقیم/دوباره در حال بررسی)
        به برچسب اتصال نمی‌رسند؛ فقط وضعیت واقعی نهایی هنگام آزاد
        شدن بیرونی‌ترین نگه‌داری یک بار منتشر می‌شود. last_status
        در تمام مدت به‌روز می‌ماند تا نگهبان مرگ تونل کور نشود.
        """
        release = self.acquire_status_hold()
        try:
            yield
        finally:
            release()

    def _deliver_status(self, status, force=False):
        """وضعیت را فقط اگر از آخرین وضعیت تحویل‌شده تازه‌تر است
        به رابط بده (3.6.4). تحویل زیر قفل جدا انجام می‌شود تا دو
        ترد وضعیت‌ها را برعکس ترتیب به برچسب نرسانند.

        3.6.5: وضعیتی که پیش از نگه‌داری ساخته شده ولی تحویلش بعد
        از شروع تست می‌رسد هم نگه داشته می‌شود؛ وگرنه «مستقیم»
        میانی وسط تست روی برچسب می‌نشست. فقط آزاد شدن نگه‌داری
        (force) وضعیت نهایی را یک بار تحویل می‌دهد."""
        seq = status.get("_seq") or 0
        if not force:
            with self._status_hold_lock:
                if self._status_hold_depth > 0:
                    held = self._held_status
                    if held is None or seq >= (held.get("_seq") or 0):
                        self._held_status = dict(status)
                    return
        with self._status_delivery_lock:
            if seq and seq <= self._status_delivered_seq:
                return
            if seq:
                self._status_delivered_seq = seq
            if self.on_status:
                try:
                    self.on_status(status)
                except Exception:
                    pass

    def _emit(self, extra=None):
        # 3.4.18: هر انتشار، «آخرین بررسی» را همان‌جا می‌زند — پیش از
        # این فقط مسیرهای ensure/teardown زمان می‌زدند و تیک دوره‌ای
        # که همان وضعیت را دوباره emit می‌کرد، زمانِ کهنه را نشان
        # می‌داد (3.4.17: «آخرین بررسی» ~۱۳ دقیقه یخ زد).
        # وضعیتِ آخر هم ذخیره می‌شود تا نگهبان ترجمه (و پروب‌ها)
        # بدون سیگنال، مرگ تونل را ببینند.
        self.last_check = time.strftime("%H:%M:%S")
        status = {
            "state": (
                "tunnel" if self.using_tunnel
                else ("direct" if self.is_active else "checking")
            ),
            "ip": self.last_ip,
            "country": self.last_country,
            "exit_ip": self.exit_ip,
            "exit_country": self.exit_country,
            "using_tunnel": self.using_tunnel,
            "protocol": self.protocol_label,
            "system_vpn": self._system_vpn_active(),
            "port": self.http_port,
            "last_check": self.last_check,
            "error": self.last_error,
        }
        if extra:
            status.update(extra)
        with self._status_hold_lock:
            self._status_seq += 1
            status["_seq"] = self._status_seq
            held = self._status_hold_depth > 0
            if held:
                self._held_status = dict(status)
        self.last_status = dict(status)
        if not held:
            self._deliver_status(status)
        return status

    def http_proxy_url(self):
        if self.using_tunnel and self.http_port:
            return f"http://127.0.0.1:{self.http_port}"
        return ""

    # -------------------------------------------------------- تشخیص IP

    def detect_ip(self):
        if self._ip_cache and time.time() - self._ip_cache[0] < 15:
            return self._ip_cache[1]
        info = self._detect_ip_run()
        if info:
            self._ip_cache = (time.time(), info)
        return info

    def _detect_ip_run(self):
        # 3.4.16 (ایراد ۶): پروب‌ها همیشه متغیرهای پروکسی سیستم را
        # دور می‌زنند — همان رفتاری که جداسازیِ روشن داشت؛ با حذف
        # بخش جداسازی، رفتارِ پیش‌فرضِ همیشگیِ کاربر حفظ می‌شود.
        no_proxy = True
        got = _http_get("https://cloudflare.com/cdn-cgi/trace", 5,
                        no_proxy=no_proxy)
        if got:
            _status, body = got
            info = _parse_trace(body)
            if info.get("ip"):
                return info
        got = _http_get("https://ipapi.co/json/", 5, no_proxy=no_proxy)
        if got:
            _status, body = got
            try:
                obj = json.loads(body)
                if obj.get("ip"):
                    return {
                        "ip": obj["ip"],
                        "country": (obj.get("country_code") or "").upper(),
                        "city": obj.get("city") or "",
                    }
            except ValueError:
                pass
        got = _http_get("https://api.ipify.org?format=json", 5)
        if got:
            _status, body = got
            try:
                return {"ip": json.loads(body)["ip"], "country": None}
            except (ValueError, KeyError):
                pass
        return None

    # ------------------------------------------------------------ پورت‌ها

    @staticmethod
    def _port_in_use(port):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(1.2)
        try:
            return sock.connect_ex(("127.0.0.1", port)) == 0
        finally:
            sock.close()

    def free_port(self, exclude=frozenset()):
        for port in range(PORT_BASE, PORT_BASE + PORT_SCAN_COUNT):
            if port in exclude:
                continue
            if not self._port_in_use(port):
                return port
        # 3.6.10: بازهٔ ثابت پر است (مثلاً اترهای یتیمِ ران‌های قبل
        # همهٔ پورت‌ها را گرفته‌اند). برگرداندن PORT_BASE یعنی تلاش
        # حتماً با «address in use» می‌میرد و اتصال امن هرگز بالا
        # نمی‌آید؛ به‌جایش یک پورت آزاد از سیستم‌عامل بگیر تا تونل
        # باز هم برقرار شود.
        for _ in range(8):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            except OSError:
                return PORT_BASE
            finally:
                sock.close()
            if port not in exclude:
                return port
        return PORT_BASE

    def _port_open(self, port):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(1.5)
        try:
            return sock.connect_ex(("127.0.0.1", port)) == 0
        finally:
            sock.close()

    # ----------------------------------------------------- صحت‌سنجی مسیر

    # ------------------------------------------- تشخیص VPN سیستم
    # (فقط تشخیص — برای وضعیت؛ بخش «جداسازی» در 3.4.16 حذف شد.)

    def _system_vpn_active(self):
        """True وقتی یک VPN سیستمی فعال به‌نظر می‌رسد: یک پروکسی
        سیستمی تنظیم شده، یا یک آداپتور VPN/TAP/TUN/WireGuard بالاست،
        یا یک برنامهٔ VPN/تونل (مثل PattN کاربر) در حال اجراست.
        نتیجه حداکثر ۱۲۰ ثانیه کش می‌شود؛ هر خطا یعنی «فعال نیست»."""
        now = time.time()
        cached = getattr(self, "_vpn_check_cache", None)
        if cached and now - cached[0] < 120:
            return cached[1]
        active = False
        try:
            if urllib.request.getproxies():
                active = True
        except Exception:
            pass
        if not active and sys.platform == "win32":
            try:
                out = subprocess.run(
                    ["powershell", "-NoProfile", "-Command",
                     "Get-NetAdapter | Where-Object { $_.Status -eq 'Up' "
                     "-and $_.InterfaceDescription -match "
                     "'VPN|TAP|TUN|WireGuard|OpenVPN|SoftEther|Cisco|Forti' "
                     "} | Select-Object -First 1 -ExpandProperty Name"],
                    capture_output=True, text=True, timeout=15,
                    **_no_window_kwargs())
                if (out.stdout or "").strip():
                    active = True
            except Exception:
                pass
        if not active and sys.platform == "win32":
            # PattN کاربر پروکسی‌محور است (TUN ندارد و پروکسی سیستمی
            # هم نمی‌گذارد)؛ پس خودِ پروسس‌هایش نشانهٔ VPN فعال‌اند.
            # نمونهٔ اترِ خود مترجم هرگز PattN.exe یا p-xray-p.exe
            # نیست، پس این بررسی با تونل خود برنامه تداخل ندارد.
            try:
                out = subprocess.run(
                    ["tasklist", "/FO", "TABLE"],
                    capture_output=True, text=True, timeout=15,
                    **_no_window_kwargs())
                lowered = (out.stdout or "").lower()
                if ("pattn.exe" in lowered
                        or "p-xray-p.exe" in lowered):
                    active = True
            except Exception:
                pass
        self._vpn_check_cache = (now, active)
        return active

    def _aether_env(self):
        """محیط اجرای اتر؛ متغیرهای پروکسی و AETHER_* محیط (که VPN
        سیستم ممکن است گذاشته باشد) همیشه حذف می‌شوند تا نمونهٔ اترِ
        خود برنامه مستقل از VPN سیستم کار کند. این تابع فقط وقتی صدا
        زده می‌شود که تونل واقعاً اسپاون می‌شود (3.4.16، ایراد ۶:
        جداسازی به حالت اتصال گره خورد — تونلِ در حال استفاده همیشه
        جدا است؛ در حالت مستقیم اصلاً پروسس تونلی نیست)."""
        env = dict(os.environ)
        for key in list(env):
            upper = key.upper()
            if upper in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
                         "NO_PROXY") or upper.startswith("AETHER_"):
                env.pop(key, None)
        env["NO_PROXY"] = "localhost,127.0.0.1"
        return env

    def verify_proxy(self, proxy_url, timeout_s, targets, alive=None):
        """True وقتی ترافیک واقعی از پروکسی به یکی از مقصدها می‌رسد
        و آن مقصد، این خروجی را مسدود نکرده است. استثنا: اگر خودِ
        ارائه‌دهنده (targets[0]، وقتی ریشهٔ شناخته‌شده است) این خروجی
        را با 403/451 رد کند، این مسیر برای آن ارائه‌دهنده مردود است —
        تلاش رد می‌شود تا نردبان سراغ خروجی بعدی (fallback سایفون)
        برود، حتی اگر مقصدهای عمومی از همین پروکسی جواب بدهند.
        وقتی ارائه‌دهنده سخت‌گیرانه است، جواب یک مقصد عمومی به‌تنهایی
        کافی نیست: ریشهٔ ارائه‌دهنده باید دست‌کم یک بار بدون رد
        جغرافیایی جواب داده باشد. وگرنه پروب ارائه‌دهنده ممکن است
        هنگام بالا آمدن تونل تایم‌اوت خورده باشد و خروجی مسدودشده
        به‌اشتباه قبول شود. alive (وقتی داده شود) تابعی است که
        False می‌دهد وقتی پروسس aether مرده است — verify دیگر ۱۵
        ثانیهٔ کامل را با پروسس مرده نمی‌سوزاند (3.4.11)."""
        deadline = time.time() + timeout_s
        provider_root = targets[0] if targets else ""
        strict_provider = provider_root in PROVIDER_ENDPOINTS.values()
        # دلیل رد، برای تصمیم سریع run_attempt: ردِ مسدودِ جغرافیایی
        # (ارائه‌دهنده خروجی را با 403/451 رد کرد) یعنی خروجی برای
        # این ارائه‌دهنده مرده است و تکرار همان پروکسی فایده ندارد؛
        # بی‌پاسخی کامل یعنی مسیر داده مرده است.
        self._last_verify_geo_blocked = False
        self._last_verify_any_response = False
        provider_ok = False
        while time.time() < deadline:
            if self._stop_event.is_set():
                return False
            if alive is not None:
                try:
                    if not alive():
                        return False
                except Exception:
                    pass
            for url in targets:
                remain = max(1, int(deadline - time.time()))
                got = _http_get_bounded(url, min(8, remain),
                                        proxy=proxy_url)
                if not got:
                    continue
                self._last_verify_any_response = True
                if (strict_provider and url == provider_root
                        and got[0] in GEO_BLOCKED_CODES):
                    self._last_verify_geo_blocked = True
                    return False
                if url == provider_root:
                    # ریشهٔ ارائه‌دهنده بدون رد جغرافیایی جواب داد:
                    # این خروجی می‌تواند به ارائه‌دهنده برسد.
                    provider_ok = True
                if _status_from_response(*got):
                    if (not strict_provider) or provider_ok:
                        return True
                    # مقصد عمومی جواب داد ولی ریشهٔ ارائه‌دهنده هنوز
                    # هیچ جوابی نداده (احتمالاً پروبش هنگام بالا آمدن
                    # تونل تایم‌اوت خورد) — دور بعد دوباره سراغش
                    # می‌رویم، به‌جای قبول خروجیِ شاید مسدود.
                if time.time() >= deadline:
                    break
            if time.time() < deadline:
                time.sleep(1.5)
        return False

    def verify_direct(self, url, timeout_s=DIRECT_PROBE_TIMEOUT_S):
        # 3.4.16 (ایراد ۶): پروب مستقیم هم مثل قبلِ جداسازیِ روشن،
        # متغیرهای پروکسی سیستم را دور می‌زند (رفتار حفظ‌شده).
        # 3.5.0 (نردبان): 403/451/429/5xx/بی‌پاسخی یعنی مسیر عادی
        # برای این ارائه‌دهنده بسته/رد است و پلهٔ خروجی کشوری باید
        # آزموده شود (_direct_status_ok).
        got = _http_get(url, timeout_s, no_proxy=True)
        self._last_direct_status = got[0] if got else None
        return bool(got) and _direct_status_ok(got[0])

    # ----------------------------------------------------------- چرخهٔ عمر

    def _ensure_job(self):
        """دستهٔ Job این مدیر را برگردان (ساخت تنبل، یک بار).

        getattr چون تست‌ها مدیر را با __new__ می‌سازند. ساخت ناموفق
        یعنی None و اسپاون بدون پیوند ادامه پیدا می‌کند؛ دفعهٔ بعد
        دوباره تلاش می‌شود."""
        if sys.platform != "win32":
            return None
        job = getattr(self, "_job_handle", None)
        if job:
            return job
        lock = getattr(self, "_job_lock", None)
        if lock is None:
            lock = self._job_lock = threading.Lock()
        with lock:
            job = getattr(self, "_job_handle", None)
            if not job:
                job = _create_kill_on_close_job()
                self._job_handle = job
                if not job:
                    try:
                        self._log(
                            "Could not create the tunnel lifetime "
                            "guard; stale-helper cleanup remains "
                            "as backstop.")
                    except Exception:
                        pass
            return job

    def _release_job(self):
        """دستهٔ Job را ببند؛ هر عضوی که هنوز زنده است (اتر و
        سایفونش، حتی آن‌که _kill_proc ردش را گم کرده باشد) همان‌جا
        کشته می‌شود. فقط در خاموشی کامل تونل صدا زده می‌شود؛
        اسپاون بعدی Job تازه می‌سازد. برمی‌گرداند True اگر دسته‌ای
        بسته شد."""
        job = getattr(self, "_job_handle", None)
        self._job_handle = None
        self._job_bound_pid = 0
        if job:
            _close_win_handle(job)
            return True
        return False

    def stop(self, deadline_s=8):
        """تونلِ خودمان را کامل خاموش کن و برمی‌گردان True وقتی هیچ
        فرزندِ خودمان (aether یا سایفونش) زنده نمانده است.

        3.4.15 (هشدار «Failed to remove temporary directory» موقع
        بستن 3.4.14): stop() قدیمی فقط taskkill را شلیک می‌کرد و
        همان‌جا برمی‌گشت — نه منتظر مرگ پروسس می‌ماند، نه فرزند
        سایفون را می‌کشت، نه به نردبانِ در حال اجرا می‌گفت بایستد.
        در عمل aether یتیم (PID 11812) و سایفونش (PID 6608) بعد از
        مرگ پروسس پایتون زنده ماندند و چون تصویرشان داخل
        _MEI000017982 بود، bootloader نتوانست پوشهٔ موقت را پاک
        کند و دیالوگ Warning باز ماند. حالا: اول لغو نرم (نردبان
        به‌جای اسپاون تازه همان‌جا تمام می‌شود)، بعد کشتن + انتظار
        برای مرگ واقعی + کشتنِ جداگانهٔ سایفونِ خودمان + یک دور
        تسویه برای اسپاونی که وسط خاموش شدن درز کند."""
        self.request_stop()
        self._shutting_down = True
        deadline = time.monotonic() + max(0.5, deadline_s)
        while True:
            remain = max(0.1, deadline - time.monotonic())
            self._kill_proc(wait_s=min(2, remain), reap_psiphon=True)
            if self.proc is None and not self._our_psiphon_alive():
                break
            if time.monotonic() >= deadline:
                break
            time.sleep(0.3)
        # 3.6.11: stop یعنی برنامه دارد بسته می‌شود و تونل در این
        # پروسس دیگر بالا نمی‌آید (_shutting_down). بستن Job هر
        # عضوی را که از taskkill جا مانده باشد همان‌جا می‌کشد تا
        # بستن عادی هم مثل کرش/کشتن، هیچ اتر یتیمی جا نگذارد.
        self._release_job()
        self._forced = False
        self.is_active = False
        self.using_tunnel = False
        self.http_port = 0
        self.socks_port = 0
        self.protocol_label = None
        self.last_error = None
        self._last_failure_at = None
        self._direct_ok_route = None
        self._route_provider = None
        self._route_base_url = None
        self._route_mode = None
        self._emit()
        return self.proc is None and not self._our_psiphon_alive()

    def stop_for_core_update(self, timeout_s=15):
        """تونل را برای تعویض فایل هسته ببند، ولی مدیر را قابل‌راه‌اندازی
        نگه دار.

        stop() مخصوص بستن برنامه است و _shutting_down را برای همیشه
        روشن می‌گذارد؛ آپدیت‌کننده اگر همان را صدا بزند، تست سلامتِ
        هستهٔ تازه در ensure() همان‌جا cancelled می‌شود و اتصال امن تا
        بستن و باز کردن برنامه مرده می‌ماند (پروب زندهٔ 3.4.19:
        health-tunnel-not-up). این مسیر نردبان جاری را لغو می‌کند،
        فرزندها را می‌کشد و پرچم‌ها را پاک می‌کند تا ensure() بعدی
        با هستهٔ تازه بالا بیاید. اگر برنامه واقعاً در حال بسته‌شدن
        باشد، چیزی را زنده نمی‌کند و False برمی‌گرداند."""
        if self._shutting_down:
            return False
        self.request_stop()
        if not self._lock.acquire(timeout=timeout_s):
            return False
        try:
            if self._shutting_down:
                return False
            deadline = time.monotonic() + 8
            while True:
                self._kill_proc(wait_s=2, reap_psiphon=True)
                if self.proc is None and not self._our_psiphon_alive():
                    break
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.3)
            # 3.6.11: فایل هسته قرار است عوض شود؛ عضوی که از کشتن جا
            # مانده باشد با بستن Job می‌میرد و قفل فایل را رها
            # می‌کند. ensure بعدی Job تازه می‌سازد.
            self._release_job()
            self._forced = False
            self.is_active = False
            self.using_tunnel = False
            self.http_port = 0
            self.socks_port = 0
            self.protocol_label = None
            self.exit_ip = None
            self.exit_country = None
            self.last_error = None
            self._last_failure_at = None
            self._route_provider = None
            self._route_base_url = None
            self._route_mode = None
            self._clear_stop()
            self._emit()
            return self.proc is None and not self._our_psiphon_alive()
        finally:
            self._lock.release()

    def _direct_route_status(self):
        """مسیر مستقیم برای همین فراخوان، بدون دست‌کاری وضعیت
        مدیر و بدون انتشار به برچسب (3.6.5: تست اتصال)."""
        return {"state": "direct", "using_tunnel": False,
                "port": 0, "protocol": None, "error": None,
                "last_check": time.strftime("%H:%M:%S")}

    def note_direct(self, provider, base_url, mode):
        """مسیرِ بدون تونل برای ارائه‌دهندهٔ فعلی ثبت شود (3.4.16:
        pill وابسته به ارائه‌دهنده).

        وقتی resolve_proxy بدون ensure به «مستقیم» می‌رسد (سرور
        لوکال، یا پروکسی دستی کاربر)، مدیر تونل هیچ _emitای نمی‌دید
        و pill روی «اتصال امن»ِ ارائه‌دهندهٔ قبلی می‌ماند — با اینکه
        ترافیک ارائه‌دهندهٔ فعلی اصلاً از تونل نمی‌رود. پس اینجا
        تصمیم به ارائه‌دهندهٔ تازه منتقل می‌شود و اگر تونلی بالاست
        تخریب می‌شود تا pill همان‌جا «مستقیم» شود. وقتی تونلی بالا
        نیست فقط وضعیت تازه emit می‌شود (ارزان و بی‌خطر).
        """
        # 3.6.5: حین تست اتصال، حل مسیر فقط یک سنجش است؛ تونل
        # تخریب نمی‌شود، مالکیت مسیر عوض نمی‌شود و «مستقیم» به
        # برچسب نمی‌رسد. پیش از این تست ارائه‌دهندهٔ لوکال/مستقیم
        # تونل را می‌کشت و برچسب «مستقیم» می‌شد، بعد تیک مانیتور
        # دوباره «اتصال امن» می‌کرد.
        if self.status_hold_active():
            return self._direct_route_status()
        # 3.4.19: قفل با سقف گرفته می‌شود — شروع ترجمهٔ موتور لوکال
        # هرگز نباید پشت یک refresh گیرکرده بایستد (متن خالیِ بی‌پایان).
        # اگر قفل مشغول بود، کتاب‌داری pill به تیک بعدی می‌رسد؛ مسیر
        # مستقیم همین حالا برگردانده می‌شود.
        if not self._lock.acquire(timeout=3.0):
            self._log("note_direct: tunnel lock busy, skipping pill update")
            return {"state": "direct", "using_tunnel": False}
        try:
            self._set_route(provider, base_url, mode)
            # مسیر بدون تونل برای این ارائه‌دهنده ثبت شد؛ مانیتور
            # دوره‌ای نباید بی‌دلیل نردبان بسازد (نردبان 3.5.0).
            self._direct_ok_route = (provider, base_url, self.last_ip)
            if self.proc is not None or self.using_tunnel:
                route = self._teardown_locked()
                self._direct_ok_route = (provider, base_url,
                                         self.last_ip)
                return route
            self.using_tunnel = False
            self.is_active = True
            self.last_check = time.strftime("%H:%M:%S")
            return self._emit()
        finally:
            self._lock.release()

    def _teardown_locked(self, force=False):
        """تونل را بکش و وضعیت را «مستقیم» کن؛ فقط وقتی قفل دست
        ماست صدا زده می‌شود. برخلاف stop()، is_active=True می‌ماند
        تا pill «مستقیم» نشان بدهد نه «در حال اتصال…»."""
        # 3.6.5: حین نگه‌داری تست اتصال تونل تخریب نمی‌شود؛
        # مسیر مستقیم فقط برای همین فراخوان برگردانده می‌شود.
        # 3.6.12: force یعنی قصد صریح کاربر (ذخیرهٔ حالت مستقیم)،
        # نه سنجش تست؛ تخریب همان‌جا انجام می‌شود و انتشارش زیر
        # نگه‌داری می‌ماند تا وضعیت نهایی «مستقیم» یک بار برسد.
        if self.status_hold_active() and not force:
            return self._direct_route_status()
        if self.proc is not None:
            self._kill_proc(reap_psiphon=True)
        # 3.6.11: تونل خاموش شد (حالت مستقیم)؛ بستن Job عضوی را که
        # از کشتن جا مانده باشد می‌کشد تا در حالت مستقیم پورت نگه
        # ندارد. روشن کردن دوبارهٔ تونل Job تازه می‌سازد.
        self._release_job()
        self.using_tunnel = False
        self.protocol_label = None
        self.exit_ip = None
        self.exit_country = None
        self.http_port = 0
        self.socks_port = 0
        self.is_active = True
        self.last_error = None
        self.last_check = time.strftime("%H:%M:%S")
        self._forced = False
        self._last_failure_at = None
        return self._emit()

    def apply_settings(self, tunnel_cfg):
        """تنظیمات تازهٔ تونل را اعمال کن (مسیر ذخیرهٔ تنظیمات).

        PILL-TEARDOWN (3.4.8, run2f): ذخیرهٔ direct هیچ‌وقت به مدیر
        تونل نمی‌رسید — نه stop() صدا زده می‌شد، نه ensure()، و
        refresh() هم فقط کپیِ کهنهٔ _settings (mode=auto) را
        می‌خواند؛ پس فرزند aether بعد از ذخیرهٔ direct تا ۳۲۰ ثانیه
        زنده ماند و pill روی «اتصال امن» ماند. حالا ذخیرهٔ direct
        فرزند را همان‌جا می‌کشد و pill را به «مستقیم» برمی‌گرداند.
        TWO-STEP (3.4.10, run2h): ذخیرهٔ دوم (psiphon=True) فقط در
        فایل می‌نشست و نردبانِ در حال اجرا — که فهرست تلاش را در
        شروعش ساخته بود — آن را نمی‌دید؛ نردبان BASE-تنها تا ۶۰۳
        ثانیه بالا نیامد با اینکه فرزند aether زنده بود. حالا وقتی
        یکی از کلیدهای مربوط به نردبان (mode، psiphon، region)
        عوض شده و نردبان در ترد دیگری در جریان است،
        request_stop() نردبان را لغو می‌کند تا تیک بعدی refresh با
        تنظیمات تازه نردبان تازه بسازد؛ وقتی نردبانی در جریان نیست
        فقط ذخیره می‌شود. وقتی چیزی عوض نشده فقط ذخیره می‌شود تا
        ذخیره‌های بی‌ربط نردبان را نلغزانند. اگر نردبان ensure() در
        ترد دیگری در جریان باشد، قفل گرفته نمی‌شود: تنظیمات همان‌جا
        ذخیره می‌شود و request_stop() نردبان را لغو می‌کند تا تیک
        بعدی refresh (که حالا mode=direct را می‌بیند) teardown را
        تمام کند. برمی‌گرداند وضعیت تازه، یا None وقتی کاری برای
        انجام فوری نیست."""
        settings = normalize_tunnel(tunnel_cfg)
        old = normalize_tunnel(self._settings)
        # 3.6.12: local_tunnel هم کلید نردبان است؛ تغییرش حین
        # نردبان در جریان باید آن را لغو کند تا تیک بعدی با
        # تنظیم تازه تصمیم بگیرد، نه با مقدار کهنه.
        changed = any(settings.get(key) != old.get(key)
                      for key in ("mode", "psiphon", "region",
                                  "local_tunnel"))
        self._settings = settings
        # ذخیرهٔ تازهٔ کاربر یعنی قصد تازه — مکثِ پس از شکستِ قبلی
        # دیگر معتبر نیست (3.4.12).
        self._last_failure_at = None
        if settings.get("mode") != "direct":
            if not changed:
                return None
            if not self._lock.acquire(blocking=False):
                self.request_stop()
                return None
            self._lock.release()
            return None
        self._forced = False
        if not self._lock.acquire(blocking=False):
            self.request_stop()
            return None
        try:
            self._log("Tunnel disabled by user (direct mode)")
            return self._teardown_locked(force=True)
        finally:
            self._lock.release()

    def _kill_proc(self, wait_s=3, reap_psiphon=False):
        """فرزند aether خودمان را بکش و — برخلاف نسخهٔ قدیمی که فقط
        taskkill را شلیک می‌کرد — منتظر مرگ واقعی‌اش بمان
        (proc.wait). reap_psiphon یعنی فرزند سایفونِ همان aether را
        هم جدا بکش (فقط در خاموش شدن / teardown و شاخهٔ پروکسیِ
        مرده؛ وسط نردبان، پاک‌سازی یتیم‌ها پیش از تلاش سایفون همان
        کار را می‌کند).

        3.4.18 (مورد ۲، پروب زنده — علتِ ریشه‌ایِ گیر کردنِ تردِ
        مانیتور): فرزندِ سایفون لولهٔ stdout اتر را به ارث می‌برد؛
        اگر بعد از مرگ aether زنده بماند، تردِ drain در ()readline
        گیر می‌کند و قفلِ BufferedReader را نگه می‌دارد، و
        proc.stdout.close() همان‌جا deadlock می‌شود (تردِ تیکِ
        02:28:18 در بیلد ۷ دقیقه‌ها گیر کرد؛ کشتنِ دستیِ سایفون
        همان‌جا ترد را آزاد کرد و تونل بازسازی شد). پس سایفون
        اول کشته می‌شود تا لوله EOF بگیرد و تردِ drain تمام شود،
        و stdout دیگر صریح بسته نمی‌شود — تردِ drain (دیمن) با
        EOF تمام می‌شود و __del__ پروسس لوله‌ها را موقع GC
        می‌بندد.
        """
        proc = self.proc
        if proc is None:
            return
        self.proc = None
        pid = getattr(proc, "pid", 0)
        if pid:
            self._last_aether_pid = pid
        if reap_psiphon:
            try:
                self._kill_our_psiphon(pid)
            except Exception:
                pass
        try:
            if proc.poll() is None:
                if sys.platform == "win32":
                    subprocess.run(
                        ["taskkill", "/PID", str(pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=10,
                        **_no_window_kwargs(),
                    )
                else:
                    proc.terminate()
                try:
                    proc.wait(timeout=max(0, wait_s))
                except subprocess.TimeoutExpired:
                    try:
                        if sys.platform == "win32":
                            subprocess.run(
                                ["taskkill", "/PID", str(pid), "/T", "/F"],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                timeout=10,
                                **_no_window_kwargs(),
                            )
                        else:
                            proc.kill()
                    except Exception:
                        pass
                    try:
                        proc.wait(timeout=2)
                    except Exception:
                        pass
        except Exception:
            pass

    def _kill_our_psiphon(self, aether_pid):
        """فرزندهای psiphon-tunnel-core اسپاون‌شده توسط aether
        خودمان (ppid = همان aether) را بکش؛ فقط win32.

        taskkill /T روی aether همیشه نوه را نمی‌گیرد (3.4.11:
        سایفون ~۲٫۵ ساعت بعد از مرگ aether زنده ماند و قفل
        datastore را نگه داشت) و تصویر سایفون هم داخل _MEI است، پس
        زنده ماندنش به‌تنهایی برای هشدار bootloader کافی است.
        محدودهٔ دقیقاً والد است: سایفونِ کمند (والدش aether کمند)
        هرگز لمس نمی‌شود — ppid مرده هم هنوز والدِ اصلی را نشان
        می‌دهد، پس یتیمِ خودمان بعد از مرگ aether هم پیدا می‌شود.
        برمی‌گرداند تعداد کشته‌شده."""
        if sys.platform != "win32" or not aether_pid:
            return 0
        killed = 0
        for proc in self._list_psiphon_processes():
            if proc.get("ppid") != aether_pid:
                continue
            try:
                subprocess.run(
                    ["taskkill", "/F", "/PID", str(proc["pid"])],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, timeout=15,
                    **_no_window_kwargs())
                killed += 1
            except Exception:
                continue
        return killed

    def _our_psiphon_alive(self):
        """True وقتی هنوز سایفونی با والدِ aether خودمان زنده است."""
        pid = getattr(self, "_last_aether_pid", 0)
        if not pid or sys.platform != "win32":
            return False
        try:
            return any(p.get("ppid") == pid
                       for p in self._list_psiphon_processes())
        except Exception:
            return False

    def _list_processes(self, name):
        """همهٔ پروسس‌های زنده با نام داده‌شده را با pid، والد و مسیر
        اجرایی برگردان (فقط win32؛ جاهای دیگر [] خالی). best-effort:
        هر خطایی یعنی []."""
        if sys.platform != "win32":
            return []
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "Get-CimInstance Win32_Process "
                 f"-Filter \"Name='{name}'\" | "
                 "Select-Object ProcessId,ParentProcessId,"
                 "ExecutablePath | ConvertTo-Csv -NoTypeInformation"],
                capture_output=True, text=True, timeout=20,
                **_no_window_kwargs())
        except Exception:
            return []
        rows = []
        try:
            import csv
            row_iter = csv.DictReader(io.StringIO(res.stdout or ""))
            for row in row_iter:
                try:
                    pid = int(row.get("ProcessId") or 0)
                    ppid = int(row.get("ParentProcessId") or 0)
                except (TypeError, ValueError):
                    continue
                if pid:
                    rows.append({"pid": pid, "ppid": ppid,
                                 "exe": row.get("ExecutablePath") or ""})
        except Exception:
            return []
        return rows

    def _list_psiphon_processes(self):
        """همهٔ psiphon-tunnel-core.exeهای زنده را با pid، والد و مسیر
        اجرایی برگردان (فقط win32؛ جاهای دیگر [] خالی). best-effort:
        هر خطایی یعنی []."""
        if sys.platform != "win32":
            return []
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "Get-CimInstance Win32_Process "
                 "-Filter \"Name='psiphon-tunnel-core.exe'\" | "
                 "Select-Object ProcessId,ParentProcessId,"
                 "ExecutablePath | ConvertTo-Csv -NoTypeInformation"],
                capture_output=True, text=True, timeout=20,
                **_no_window_kwargs())
        except Exception:
            return []
        rows = []
        try:
            import csv
            import io
            for row in csv.DictReader(io.StringIO(res.stdout or "")):
                try:
                    pid = int(row.get("ProcessId") or 0)
                    ppid = int(row.get("ParentProcessId") or 0)
                except (TypeError, ValueError):
                    continue
                if pid:
                    rows.append({"pid": pid, "ppid": ppid,
                                 "exe": row.get("ExecutablePath") or ""})
        except Exception:
            return []
        return rows

    def _parent_is_live_aether(self, ppid):
        """True وقتی پروسس والد هنوز زنده است و aether.exe است — یعنی
        فرزند سایفون صاحبِ زنده دارد و مال نوبتِ در جریان است، نه یتیم.
        والدِ مرده یا غیر-aether یعنی یتیم."""
        if not ppid:
            return False
        try:
            res = subprocess.run(
                ["tasklist", "/FI", f"PID eq {ppid}", "/FO", "CSV",
                 "/NH"],
                capture_output=True, text=True, timeout=15,
                **_no_window_kwargs())
        except Exception:
            return False
        try:
            import csv
            import io
            for row in csv.reader(io.StringIO(res.stdout or "")):
                if len(row) >= 2 and row[1].strip() == str(ppid):
                    return row[0].strip().lower() == "aether.exe"
        except Exception:
            return False
        return False

    def _reap_stale_psiphon(self):
        r"""یتیم‌های psiphon-tunnel-core را که قفل datastore سایفون را
        گرفته‌اند بکش؛ فقط پیش از تلاش سایفون صدا زده می‌شود.

        3.4.11 (پروب 3.4.10، ۲۰۲۶-۱۲-۱۰): فرزند سایفونِ تلاشِ موفقِ
        ۱۶:۰۴ (‏PID 1236‎، والد aether ‏24896‎) وقتی aether در پایان
        ران کشته شد زنده ماند و قفل datastore در
        ‏aether.toml-psiphon\‎‏ را ~۲٫۵ ساعت نگه داشت؛ هر تلاش سایفونِ
        بعد با ‏tryDatastoreOpenDB timeout‎‏ مرد و aether با exit 1
        بیرون رفت، نردبان به WARPهای geo-blocked افتاد و تونل هرگز
        بالا نیامد — با اینکه رسپی‌اول (3.4.10) درست کار می‌کرد.
        فقط باینری خودمان (پسوند ‏vendor\aether\pt\…‎) و فقط وقتی
        والد aether زنده نیست؛ فرزند PattN/Kemend (پوشهٔ خودشان،
        والد زنده) هرگز لمس نمی‌شود. best-effort؛ تعداد کشته‌شده
        برگردانده می‌شود."""
        if sys.platform != "win32":
            return 0
        killed = 0
        for proc in self._list_psiphon_processes():
            exe = (proc.get("exe") or "").replace("/", "\\").lower()
            if not exe.endswith(PSIPHON_CHILD_SUFFIX):
                continue
            if self._parent_is_live_aether(proc.get("ppid") or 0):
                continue
            try:
                subprocess.run(
                    ["taskkill", "/F", "/PID", str(proc["pid"])],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, timeout=15,
                    **_no_window_kwargs())
                killed += 1
            except Exception:
                continue
        if killed:
            self._log(f"Removed {killed} stale Psiphon helper(s) "
                      "left by an earlier run…")
        return killed

    def _parent_name(self, ppid):
        """نام پروسس والد یا '' اگر مرده/نامعلوم است."""
        if not ppid or sys.platform != "win32":
            return ""
        try:
            res = subprocess.run(
                ["tasklist", "/FI", f"PID eq {ppid}", "/FO", "CSV",
                 "/NH"],
                capture_output=True, text=True, timeout=15,
                **_no_window_kwargs())
        except Exception:
            return ""
        try:
            import csv
            for row in csv.reader(io.StringIO(res.stdout or "")):
                if len(row) >= 2 and row[1].strip() == str(ppid):
                    return row[0].strip().lower()
        except Exception:
            return ""
        return ""

    def _reap_stale_aether(self):
        """اترهای یتیمِ خود مترجم را بکش (3.6.10).

        گزارش 2026-12-15: اتصال امن نمی‌شد. زنده ثابت شد شش اتر از
        نمونه‌های قبلی برنامه (والد همه مرده) زنده مانده و هر ۱۳
        پورت بازهٔ 1832 تا 1844 را گرفته بودند؛ هر تلاش نردبان با
        «http proxy listener cannot use 127.0.0.1:1832» می‌مرد.
        بستن/نصب نمونهٔ قبلی اترش را جا گذاشته بود و هیچ پاک‌سازی‌ای
        برای خود اتر وجود نداشت (فقط فرزند سایفون پاک می‌شد).

        فقط باینری دقیق خودمان (مسیرهای کاندید همین برنامه) و فقط
        وقتی والد زندهٔ مترجم/پایتون ندارد؛ اتر کمند و PattN مسیر
        دیگری دارند و هرگز لمس نمی‌شوند. پروسس فعلی خودمان هم نه.
        best-effort؛ تعداد کشته‌شده برگردانده می‌شود."""
        if sys.platform != "win32":
            return 0
        own = {os.path.normcase(os.path.abspath(p))
               for p in self._candidate_binary_paths()}
        if self.bin_path:
            own.add(os.path.normcase(os.path.abspath(self.bin_path)))
        current_pid = getattr(self.proc, "pid", 0) or 0
        killed = 0
        for proc in self._list_processes("aether.exe"):
            exe = proc.get("exe") or ""
            if not exe:
                continue
            if os.path.normcase(os.path.abspath(exe)) not in own:
                continue
            if proc["pid"] == current_pid:
                continue
            parent = self._parent_name(proc.get("ppid") or 0)
            if parent.startswith("kaman-ai-translator") or \
                    parent.startswith("python"):
                continue
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(proc["pid"]), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, timeout=15,
                    **_no_window_kwargs())
                killed += 1
            except Exception:
                continue
        if killed:
            self._log(f"Removed {killed} stale tunnel helper(s) "
                      "left by an earlier run…")
        return killed

    def _maybe_reap_stale_aether(self):
        """پاک‌سازی یتیم‌ها پیش از تخصیص پورت، حداکثر هر دو دقیقه
        یک بار تا نردبان کند نشود."""
        now = time.monotonic()
        last = getattr(self, "_last_aether_reap_at", 0) or 0
        if now - last < 120:
            return 0
        self._last_aether_reap_at = now
        try:
            return self._reap_stale_aether()
        except Exception:
            return 0

    def _load_recipe(self):
        try:
            with open(os.path.join(self.data_dir(), "recipe.json"),
                      encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                return None
            return data.get("attempt")
        except (OSError, ValueError, AttributeError):
            return None

    def _save_recipe(self, attempt_id):
        try:
            with open(os.path.join(self.data_dir(), "recipe.json"),
                      "w", encoding="utf-8") as fh:
                json.dump({"attempt": attempt_id, "at": time.time()}, fh)
        except OSError:
            pass

    # ------------------------------------------------------------- تلاش‌ها

    def attempts(self):
        """نردبان تلاش‌ها، به ترتیب: پلهٔ خروجی کشوری gool-GB اول،
        بعد تلاش‌های WARP قبلی، و زنجیرهٔ سایفون آخر (3.5.0). تلاشِ
        موفقِ دفعهٔ قبل (رسپی) اگر در نردبان باشد به جای دوم می‌آید
        — هرگز جلوتر از پلهٔ کشوری، وگرنه رسپیِ سایفون ترتیب نردبان
        (عادی ← خروجی کشوری ← سایفون) را دور می‌زد.

        3.4.10 (بالاآمدن سرد ۳۲۰–۴۸۰ ثانیه‌ای): نردبانِ سرد همیشه
        از اول می‌رفت — ۵ تلاش WARP-تنها که روی این شبکه هیچ‌وقت
        جواب نداده‌اند — و آخر به سایفون می‌رسید، در حالی که
        `_save_recipe()` از 3.4.0 روی هر موفقیت رسپی را در
        recipe.json می‌نوشت و هیچ‌جا خوانده نمی‌شد. حالا رسپی
        خوانده می‌شود و همان تلاش به اول نردبان می‌رود (بدون
        تکرار)؛ هیچ تلاشی حذف نمی‌شود — نردبان کامل به‌عنوان
        fallback می‌ماند. رسپیِ نبود/خراب/خارج از نردبان ترتیب را
        عوض نمی‌کند، و رسپیِ سایفون وقتی سایفون در تنظیمات خاموش
        است نادیده گرفته می‌شود (تلاش‌های سایفون در نردبان نیستند).
        """
        attempts = [COUNTRY_EXIT_ATTEMPT] + list(BASE_ATTEMPTS)
        if self._settings.get("psiphon", True):
            attempts.extend(PSIPHON_ATTEMPTS)
        try:
            recipe = self._load_recipe()
        except Exception:
            recipe = None
        if recipe and recipe != COUNTRY_EXIT_ATTEMPT["id"]:
            for i, attempt in enumerate(attempts):
                if attempt["id"] == recipe:
                    if i > 1:
                        attempts.insert(1, attempts.pop(i))
                    break
        return attempts

    def identity_dir(self):
        """پوشه‌ای که فایل‌های هویت این اجرا در آن‌اند: اصلی، یا
        جایگزینِ متعلق به کاربر وقتی اصلی قفل است (3.5.10). همهٔ
        تلاش‌های نردبان (gool و h3 و h2 و بقیه) از همین پوشه
        می‌خوانند، چون --masque-config/--wg-config و cwd اتر از
        اینجا می‌آیند و بقیهٔ فایل‌های هویت از آن دو مشتق می‌شوند.
        """
        return self._identity_dir or self.data_dir()

    def _marked_identity_dir(self):
        """زیرپوشهٔ هویت جایگزینی که اجرای قبلی انتخاب و در
        identity-dir.txt ثبت کرده است، یا None. نام اعتبارسنجی
        می‌شود تا نشان خراب/دستکاری‌شده مسیر را از پوشهٔ داده
        بیرون نبرد."""
        try:
            with open(os.path.join(self.data_dir(),
                                   IDENTITY_DIR_MARKER),
                      encoding="utf-8") as fh:
                name = fh.read().strip()
        except OSError:
            return None
        if not _IDENTITY_FALLBACK_RE.fullmatch(name):
            return None
        return os.path.join(self.data_dir(), name)

    def _identity_candidate_dirs(self):
        """نامزدهای پوشهٔ هویت به ترتیب اولویت: جایگزینِ ثبت‌شدهٔ
        اجرای قبلی (هویت گرمش ادامه پیدا کند)، پوشهٔ اصلی، بعد
        زیرپوشه‌های جایگزین کاربر."""
        base = self.data_dir()
        candidates = []
        marked = self._marked_identity_dir()
        if marked:
            candidates.append(marked)
        candidates.append(base)
        for name in IDENTITY_FALLBACK_DIRS:
            path = os.path.join(base, name)
            if path not in candidates:
                candidates.append(path)
        return candidates

    def _identity_candidate_usable(self, folder):
        """این پوشه برای هویت این اجرا قابل استفاده است؟

        فایل هویتی غیرقابل‌دسترس اول کنار گذاشته می‌شود (3.5.8؛
        حذف نمی‌شود)؛ اگر کنار هم نرود — مالک Administrators و
        کاربر عادی حق جابه‌جایی ندارد (3.5.10) — پوشه نامزد
        رد می‌شود تا نردبان به جایگزین برود، نه اینکه بمیرد.
        نوشتن‌پذیری خود پوشه هم آزموده می‌شود، چون اتر باید
        هویت تازه و lastconn را همین‌جا بسازد.
        برمی‌گرداند (usable, stuck_names)."""
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            return False, []
        stuck = []
        for name in IDENTITY_FILES:
            path = os.path.join(folder, name)
            if not os.path.isfile(path):
                continue
            try:
                with open(path, "r+b"):
                    pass
                continue
            except OSError:
                pass
            stamp = time.strftime("%Y%m%d-%H%M%S")
            aside = f"{path}.inaccessible-{stamp}"
            try:
                os.replace(path, aside)
                self._log(
                    f"Identity file {name} was not accessible to "
                    "this user (left by an elevated run?) - moved "
                    "aside so Aether can create a fresh one…")
            except OSError:
                stuck.append(name)
                self._log(
                    f"Identity file {name} is not accessible and "
                    "could not be moved aside.")
        if stuck:
            return False, stuck
        probe = os.path.join(
            folder,
            f".identity-write-probe-{os.getpid()}-"
            f"{threading.get_ident()}")
        try:
            with open(probe, "wb") as fh:
                fh.write(b"")
        except OSError:
            return False, []
        try:
            os.remove(probe)
        except OSError:
            # ساخت موفق یعنی اتر می‌تواند هویت بسازد؛ حذف نشدن
            # فایل آزمایشی (مثلاً ACL بدون حق حذف فرزند) پوشه را
            # رد نمی‌کند.
            pass
        return True, []

    def _gool_identity_ready(self):
        folder = (self._identity_dir
                  or self._marked_identity_dir()
                  or self.data_dir())
        path = os.path.join(folder, GOOL_IDENTITY_FILE)
        if not os.path.isfile(path):
            return False
        try:
            with open(path, "r+b"):
                pass
        except OSError:
            # هست ولی این کاربر نمی‌تواند بازش کند: برای نردبان
            # آماده نیست و ثبت هویت جایگزین سرد حساب می‌شود.
            return False
        return True

    def _repair_identity_access(self):
        """پوشهٔ هویت این اجرا را پیش از نردبان حل کن (3.5.8+3.5.10).

        فایل هویتی که اجرای عادی برنامه نمی‌تواند بازش کند (مالک
        Administrators از یک اجرای elevated قبلی + ACL محدود اتر)
        هر تلاش MASQUE را با Access is denied می‌کشد. اول کنار
        گذاشتنش آزموده می‌شود (3.5.8)؛ اگر آن هم ممکن نبود
        (3.5.10، اثبات زنده 2026-12-13) نردبان نمی‌میرد: همهٔ
        تلاش‌ها به زیرپوشهٔ هویتیِ متعلق به کاربر می‌روند و اتر
        آنجا هویت تازه می‌سازد. انتخاب جایگزین در نشان ثبت
        می‌شود تا اجرای بعدی همان هویت گرم را ادامه دهد.
        برمی‌گرداند [] وقتی پوشه‌ای قابل استفاده پیدا شد؛ فقط
        وقتی هیچ نامزدی کار نکرد فهرست فایل‌های گیرکرده را
        برمی‌گرداند و توقف سریع روی خطای محلی آن را محدود می‌کند.
        """
        base = self.data_dir()
        stuck_all = []
        for folder in self._identity_candidate_dirs():
            usable, stuck = self._identity_candidate_usable(folder)
            stuck_all.extend(stuck)
            if usable:
                return self._adopt_identity_dir(base, folder)
        # آخرین چاره: زیرپوشهٔ تازه با نام یکتا، تا حتی اگر هر
        # پنج جایگزین ثابت هم قفل بودند نردبان به اتصال برسد؛
        # نشان آن را برای اجرای بعدی نگه می‌دارد.
        for extra in range(3):
            name = (f"identity-user-{int(time.time() * 1000):x}-"
                    f"{os.getpid():x}-{extra}")
            folder = os.path.join(base, name)
            usable, stuck = self._identity_candidate_usable(folder)
            stuck_all.extend(stuck)
            if usable:
                return self._adopt_identity_dir(base, folder)
        self._identity_dir = base
        return stuck_all

    def _adopt_identity_dir(self, base, folder):
        changed = self._identity_dir != folder
        self._identity_dir = folder
        marker = os.path.join(base, IDENTITY_DIR_MARKER)
        if folder == base:
            # پوشهٔ اصلی سالم است؛ نشان جایگزین کهنه (اگر بود و
            # نامزدش رد شده بود) دیگر لازم نیست.
            try:
                os.remove(marker)
            except OSError:
                pass
        else:
            if changed:
                self._log(
                    "Tunnel identity files in the main folder are "
                    "not accessible to this user - using the "
                    f"alternate identity folder "
                    f"{os.path.basename(folder)} so the secure "
                    "connection can still be established…")
            try:
                with open(marker, "w", encoding="utf-8") as fh:
                    fh.write(os.path.basename(folder) + "\n")
            except OSError:
                pass
        return []

    def _last_error_line(self):
        """آخرین خط خطای اتر از خروجی تلاش جاری (برای گزارش و
        تشخیص خطای محلی یکسان در توقف سریع)."""
        tail = ""
        for ln in (self._output_lines or []):
            if "ERROR" in ln or ln.strip().startswith("Error:"):
                tail = ln.strip()[:160]
        return tail

    def _attempt_timeout(self, attempt):
        """سقف زمانی هر تلاش. پلهٔ کشوری گرم سریع است (اندازه‌گیری
        4.4s؛ سقف 60s حاشیهٔ کافی دارد) ولی ثبت سرد هویت gool
        یک‌بار تا ~221s طول کشید، پس وقتی هویتش هنوز نیست سقف جدا
        می‌گیرد تا نردبان وسط آماده‌سازی خروجی خارجی نمیرد."""
        if attempt.get("country_exit"):
            if self._gool_identity_ready():
                return GOOL_GB_WARM_TIMEOUT_S
            return GOOL_GB_COLD_TIMEOUT_S
        return ATTEMPT_TIMEOUT_S

    @staticmethod
    def masque_snis_for(ip):
        if isinstance(ip, str) and ":" in ip:
            return [None]  # IPv6: نام پیش‌فرض Aether دست نخورده می‌ماند
        return MASQUE_SNI_V4[:MASQUE_SNI_TRIES]

    def build_args(self, attempt, sni=None):
        args = list(attempt["args"])
        if sni and attempt.get("masque"):
            args += ["--masque-sni", sni]
        if attempt.get("masque"):
            # peer ثابت (ایدهٔ PattN): اتصال مستقیم به دروازهٔ
            # شناخته‌شده، بدون اسکن ۲۰۷۹ نامزد.
            args += ["--peer", MASQUE_PEER]
        region = (self._settings.get("region") or "").strip().upper()
        if attempt["id"].startswith("psiphon"):
            # 3.4.19: لیست امضاشدهٔ باندل‌شده به اتر داده می‌شود تا
            # اولین اتصال سایفون منتظر دانلود لیست نماند؛ بدون لیست
            # سالم پرچم حذف می‌شود و سایفون خودش لیست می‌گیرد.
            entries = self.psiphon_entries_path()
            if entries:
                args += ["--psiphon-server-entries", entries]
            # PattN's working setup uses a JP Psiphon exit; when the user
            # has not chosen a region, the Psiphon fallback defaults to JP
            # (an explicit user region still wins).
            args += ["--psiphon-region", region or "JP"]
        if attempt["id"] == "psiphon":
            # The Psiphon egress is served on its OWN ports, not on the
            # main --http-proxy port (which stays WARP). The default bind
            # 127.0.0.1:1821 would collide with Kemend's port range, so
            # both are set explicitly to translator-range free ports.
            psiphon_socks = getattr(self, "_psiphon_socks_port", 0) or 0
            psiphon_http = getattr(self, "_psiphon_http_port", 0) or 0
            if psiphon_socks:
                args += ["--psiphon-bind", f"127.0.0.1:{psiphon_socks}"]
            if psiphon_http:
                args += ["--psiphon-http", f"127.0.0.1:{psiphon_http}"]
        args += [
            "-4",
            "--noize", "firewall",
            "--scan", "balanced",
            "--quick-reconnect",
            "--bind", f"127.0.0.1:{self.socks_port}",
            "--http-proxy", f"127.0.0.1:{self.http_port}",
            "--masque-config",
            os.path.join(self.identity_dir(), "aether-masque.toml"),
            "--wg-config",
            os.path.join(self.identity_dir(), "aether.toml"),
        ]
        return args

    def _spawn_attempt(self, attempt, sni=None):
        os.makedirs(self.identity_dir(), exist_ok=True)
        args = self.build_args(attempt, sni)
        # cwd همان پوشهٔ هویت حل‌شده است (3.5.10): هر فایل نسبی
        # دیگری هم که اتر بسازد در جایگزین کاربر می‌نشیند، نه
        # کنار فایل‌های قفل‌شدهٔ اصلی.
        kwargs = {"cwd": self.identity_dir(),
                  "stdin": subprocess.DEVNULL,
                  "stdout": subprocess.PIPE,
                  "stderr": subprocess.STDOUT,
                  "env": self._aether_env()}
        # 3.6.11: اتر معلق ساخته می‌شود، اول عضو Job می‌شود، بعد
        # ادامه پیدا می‌کند — هیچ پنجره‌ای نیست که اتر زنده و بی‌پیوند
        # باشد و مرگ برنامه در همان لحظه یتیمش کند. اگر Job ساخته
        # نشود، اسپاون مثل قبل (بدون تعلیق) ادامه پیدا می‌کند و
        # پاک‌سازی یتیم 3.6.10 پشتیبان می‌ماند.
        job = self._ensure_job()
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW | (
                _CREATE_SUSPENDED if job else 0)
        proc = subprocess.Popen([self.bin_path] + args, **kwargs)
        # 3.4.15: همان‌جا مالک شو — stop() از روی self.proc می‌فهمد
        # چه چیزی زنده است؛ اگر set کردن به بعد از return موکول
        # می‌شد، اسپاونی که وسط خاموش شدن درز کند از چشم stop()
        # می‌افتاد.
        self.proc = proc
        self._last_aether_pid = proc.pid
        self._job_bound_pid = 0
        if job:
            bound = _assign_pid_to_job(job, proc.pid)
            if not _resume_suspended_pid(proc.pid):
                # فرزند معلق اگر ادامه پیدا نکند تا ابد یخ می‌زند و
                # نردبان روی پروسس مردهٔ ظاهری می‌چرخد؛ بکش و همین
                # اسپاون را مثل خطای Popen شکست‌خورده اعلام کن.
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                except Exception:
                    pass
                self.proc = None
                raise OSError(
                    "could not resume the tunnel helper process")
            if bound:
                self._job_bound_pid = proc.pid
            else:
                # پیوند برقرار نشد ولی اتر سالم بالا می‌آید؛ اتصال
                # امن را به‌خاطر گارد عمر نمی‌کشیم و یتیم احتمالی را
                # پاک‌سازی 3.6.10 در اجرای بعد جمع می‌کند.
                try:
                    self._log(
                        "Tunnel helper could not be bound to the "
                        "app lifetime; stale-helper cleanup "
                        "remains as backstop.")
                except Exception:
                    pass
        self._output_lines = []
        reader = threading.Thread(
            target=self._drain_output, args=(proc,), daemon=True)
        reader.start()
        return proc

    def _drain_output(self, proc):
        try:
            for raw in proc.stdout:
                line = raw.decode("utf-8", "replace")
                self._output_lines.append(line)
                if "no longer accepts the saved identity" in line:
                    self._rejecting = True
                    self._log("Cloudflare refused the stored WARP key - "
                              "getting a fresh one…")
        except Exception:
            pass

    def _archive_identity(self):
        folder = self.identity_dir()
        stamp = time.strftime("%Y-%m-%dT%H-%M-%S", time.gmtime())
        dead = os.path.join(folder, f".dead-{stamp}")
        try:
            os.makedirs(dead, exist_ok=True)
            for name in os.listdir(folder):
                if re.match(r"^aether.*\.toml$", name):
                    try:
                        os.replace(os.path.join(folder, name),
                                   os.path.join(dead, name))
                    except OSError:
                        pass
            archives = sorted(n for n in os.listdir(folder)
                              if n.startswith(".dead-"))
            for old in archives[:-3]:
                try:
                    import shutil
                    shutil.rmtree(os.path.join(folder, old),
                                  ignore_errors=True)
                except OSError:
                    pass
        except OSError:
            pass

    def _pinned_http_port(self):
        """پورت ثابت پروکسی HTTP وقتی «تونل برای لوکال‌هاست» روشن است؛
        ۰ یعنی پین نیست (پورت از بازه آزاد برداشته می‌شود). اگر پورت
        ثابت گرفته شده باشد (aether کهنه از اجرای قبلی)، ۰ برمی‌گردد تا
        نردبان با پورت آزاد ادامه بدهد و لایهٔ UI سرویس لوکال را به
        نشانی تازه وصل کند."""
        if not self._settings.get("local_tunnel"):
            return 0
        if self._port_in_use(LOCAL_HTTP_PORT):
            return 0
        return LOCAL_HTTP_PORT

    def run_attempt(self, attempt, timeout_s, sni, targets):
        if not self.bin_path:
            self.bin_path = self.find_binary()
        if not self.bin_path:
            return {"ok": False, "error": "aether-missing"}
        # 3.4.17: وقتی «تونل برای لوکال‌هاست» روشن است، پروکسی HTTP
        # روی پورت ثابت می‌نشیند تا سرویس لوکال با یک نشانیِ پایدار به
        # تونل وصل شود: برای تلاش‌های معمولی همان پورتِ اصلی، برای
        # سایفون پورتِ HTTP سایفون (که موقع موفقیت http_port می‌شود)؛
        # بقیهٔ پورت‌ها از بازهٔ آزاد برداشته می‌شوند.
        # 3.6.10: اتر یتیم ران قبلی پورت‌ها (از جمله پورت ثابت
        # لوکال) را گرفته باشد، اول پاکش کن تا تخصیص پورت واقعی شود.
        self._maybe_reap_stale_aether()
        pinned = self._pinned_http_port()
        reserved = {pinned} if pinned else set()
        self.socks_port = self.free_port(exclude=reserved)
        if pinned and attempt["id"] != "psiphon":
            self.http_port = pinned
        else:
            # 3.4.19: در تلاش سایفونِ زنجیره‌ای با پورت ثابت، پروکسی
            # اصلی WARP نباید روی همان پورت ثابت بنشیند — شنوندهٔ HTTP
            # سایفون همان پورت را می‌خواهد و اتر با «address in use»
            # می‌میرد (پروب گیت: هر سه تلاش سایفون همین‌طور مردند).
            # پورت ثابت مال سایفون است و موقع موفقیت http_port می‌شود.
            self.http_port = self.free_port(
                exclude={self.socks_port} | reserved)
        if attempt["id"] == "psiphon":
            # The chained Psiphon egress gets its own ports (see
            # build_args); the verify below waits on the Psiphon HTTP
            # port, not the main WARP port.
            self._psiphon_socks_port = self.free_port(
                exclude={self.socks_port, self.http_port} | reserved)
            if pinned:
                self._psiphon_http_port = pinned
            else:
                self._psiphon_http_port = self.free_port(
                    exclude={self.socks_port, self.http_port,
                             self._psiphon_socks_port} | reserved)
        else:
            self._psiphon_socks_port = 0
            self._psiphon_http_port = 0
        if attempt["id"] in ("psiphon", "psiphon-only"):
            # یتیمِ رانِ قبل قفل datastore را گرفته باشد، این تلاش هم
            # مثل پروب 3.4.10 با tryDatastoreOpenDB timeout می‌میرد.
            self._reap_stale_psiphon()
        # 3.4.15: وسط خاموش شدن، اصلاً اسپاون نکن — stop() پروسس را
        # کشته و نردبان نباید یکی تازه بسازد (همان مسابقه‌ای که
        # aether را بعد از بستن زنده می‌گذاشت و bootloader موقع پاک
        # کردن _MEI هشدار می‌داد).
        if self._stop_event.is_set() or self._shutting_down:
            return {"ok": False, "error": "cancelled"}
        proc = self._spawn_attempt(attempt, sni)
        self.proc = proc
        current = proc
        saw_port = False
        deadline = time.time() + timeout_s
        verify_port = (self._psiphon_http_port
                       if attempt["id"] == "psiphon" else self.http_port)
        # Psiphon's handshake is slow (child spawns ~13s in, then it must
        # find a server): let it use the full budget instead of giving up
        # after a few slow verifications.
        # Cold country exit is slower still: first gool run registers
        # its identity inside WARP (221 s in the probe) while the
        # proxy port is already open but carries no traffic yet.
        # Live probe 2026-12-12: the dead-round / slow-try fail-fast
        # killed the cold attempt at ~50 s, identity never landed,
        # and the ladder fell through to Psiphon. The cold step is
        # governed by its own 300 s cap instead.
        cold_country = bool(attempt.get("country_exit")
                            and not self._gool_identity_ready())
        if attempt["id"] == "psiphon":
            max_slow = 10
        elif cold_country:
            max_slow = 25
        else:
            max_slow = MAX_SLOW_TRIES
        slow_tries = 0
        dead_rounds = 0
        fail_error = "timeout"
        while time.time() < deadline:
            if self._stop_event.is_set():
                self._kill_proc()
                return {"ok": False, "error": "cancelled"}
            # 3.5.8: مرگ فوری (خطای محلی) در نیم ثانیه دیده شود،
            # نه بعد از ۱٫۵ ثانیه + کشتن؛ هر اسلات مرده ارزان‌تر.
            time.sleep(0.5)
            if current.poll() is not None:
                # پروسس مرده (مثلاً سایفون با datastore timeout بیرون
                # رفت): verify را روی پروسس مرده شروع نکن.
                self._kill_proc()
                time.sleep(0.3)  # ترد drain خط خطا را برساند
                return {"ok": False, "error": "process exited",
                        "detail": self._last_error_line()}
            if not saw_port:
                saw_port = self._port_open(verify_port)
                if saw_port:
                    proxy = f"http://127.0.0.1:{verify_port}"
                    if self.verify_proxy(
                            proxy, VERIFY_TIMEOUT_S, targets,
                            alive=lambda: current.poll() is None):
                        self.using_tunnel = True
                        self.protocol_label = attempt["label"]
                        self.recipe_key = attempt["id"]
                        if attempt["id"] == "psiphon":
                            # Route provider traffic via the Psiphon egress,
                            # not the WARP egress on the main port.
                            self.http_port = self._psiphon_http_port
                        self._save_recipe(attempt["id"])
                        return {"ok": True, "proc": proc, "attempt": attempt}
                    # رد قطعی: خروجی برای این ارائه‌دهنده مسدود است
                    # (403/451) یا مسیر داده کاملاً مرده است (در چند
                    # دور پیاپی هیچ مقصدی هیچ پاسخی نداد) — تکرار
                    # همان پروکسی خروجی را عوض نمی‌کند؛ نردبان باید
                    # جلو برود، نه اینکه دورهای کند را بسوزاند.
                    # (سایفون از سقف دور مرده مستثناست: دست‌دهی‌اش
                    # کند است و پورتش وقتی باز می‌شود که فرزندش
                    # آماده است.)
                    if getattr(self, "_last_verify_geo_blocked",
                               False):
                        self._log(f"{attempt['label']}: provider "
                                  "rejects this egress, trying "
                                  "next option...")
                        fail_error = "geo-blocked"
                        break
                    if not getattr(self, "_last_verify_any_response",
                                   False):
                        dead_rounds += 1
                        if (dead_rounds >= MAX_DEAD_VERIFY_ROUNDS
                                and attempt["id"] != "psiphon"
                                and not attempt.get("country_exit")):
                            self._log(f"{attempt['label']}: no "
                                      "traffic through this route, "
                                      "trying next option...")
                            break
                    else:
                        dead_rounds = 0
                    saw_port = False
                    slow_tries += 1
                    if slow_tries >= max_slow:
                        self._log(f"{attempt['label']}: route slow, "
                                  "trying next option...")
                        break
            if self._rejecting:
                self._kill_proc()
                self._archive_identity()
                self._rejecting = False
                dead_rounds = 0
                self._log(f"Retrying {attempt['label']} with a fresh "
                          "WARP key…")
                proc2 = self._spawn_attempt(attempt, sni)
                self.proc = proc2
                current = proc2
                saw_port = False
            elif current.poll() is not None:
                self._kill_proc()
                time.sleep(0.3)
                return {"ok": False, "error": "process exited",
                        "detail": self._last_error_line()}
        self._kill_proc()
        return {"ok": False, "error": fail_error}

    # -------------------------------------------------------------- مسیر

    def ensure(self, mode="auto", provider="gemini", base_url="",
               tunnel_cfg=None, force=False, budget_s=None,
               on_attempt=None, lock_timeout_s=None):
        """مسیر را برای ارائه‌دهنده حل کن؛ برمی‌گرداند dict مسیر.

        حالت‌ها دقیقاً مثل کمند: auto (اول اتصال خود کاربر، تونل فقط
        وقتی لازم است)، tunnel (همیشه تونل)، direct (همیشه مستقیم).
        budget_s سقف کلی ثانیه برای کل نردبان است (None یعنی سقف
        پیش‌فرض 3.5.8: LADDER_BUDGET_S، یا سقف سرد وقتی هویت gool
        هنوز نیست)؛ on_attempt(label, index, total) بعد از هر
        تلاش ناموفق صدا زده می‌شود تا UI پیشرفت را نشان بدهد.
        """
        # 3.5.24: lock_timeout_s سقف انتظار برای قفل نردبان است.
        # تست اتصال پشت نردبان مانیتور (تا ۴۲۰ ثانیه) بی‌سقف می‌ایستاد
        # و بعد نردبان خودش را هم می‌رفت؛ برنامه قفل به نظر می‌رسید.
        # مسیر ترجمه بدون این سقف می‌ماند (رفتار قبلی).
        if lock_timeout_s is None:
            acquired = self._lock.acquire()
        else:
            acquired = self._lock.acquire(timeout=max(0, lock_timeout_s))
        if not acquired:
            raise TimeoutError("tunnel-busy")
        try:
            return self._ensure_locked(mode, provider, base_url,
                                       tunnel_cfg, force, budget_s,
                                       on_attempt)
        finally:
            self._lock.release()

    def _ensure_locked(self, mode, provider, base_url, tunnel_cfg, force,
                       budget_s=None, on_attempt=None):
        # 3.4.15: وسط خاموش شدن، نردبان تازه شروع نکن — وگرنه
        # _clear_stop پایین پرچم توقفِ stop() را پاک می‌کرد و ensure
        # یک aether تازه می‌ساخت که بعد از خروج پایتون یتیم می‌ماند.
        if self._shutting_down:
            self.last_error = "cancelled"
            return self._emit({"state": "error"})
        self._clear_stop()
        budget_was_default = budget_s is None
        if budget_s is None:
            # 3.5.8: هیچ ensureای بدون سقف نمی‌ماند (مانیتور و تست
            # اتصال بودجه نمی‌دادند و نردبان شکست‌خورده ~۸٫۵ دقیقه
            # «در حال بررسی» نگه می‌داشت).
            budget_s = (LADDER_BUDGET_S if self._gool_identity_ready()
                        else LADDER_COLD_BUDGET_S)
        deadline = time.monotonic() + max(0, budget_s)
        if tunnel_cfg is not None:
            self._settings = normalize_tunnel(tunnel_cfg)
        # 3.6.12: اینجا «در حال بررسی» منتشر نمی‌شود. مسیرهای
        # سریع (همان مسیر، تونلِ بالا برای ارائه‌دهندهٔ تازه،
        # لوکال، مستقیم) فقط وضعیت واقعی نهایی را یک بار منتشر
        # می‌کنند و حین سنجش مستقیم برچسب روی وضعیت واقعی
        # فعلی می‌ماند؛ «در حال بررسی» فقط وقتی می‌آید که
        # نردبان واقعاً بالا می‌رود (انتشار پیش از حلقهٔ تلاش).
        endpoint, is_local = provider_endpoint(provider, base_url)
        targets = [endpoint,
                   "https://www.google.com/generate_204",
                   "https://cloudflare.com/cdn-cgi/trace"]
        # 3.4.17 («تونل برای لوکال‌هاست»): با موتور لوکال و این گزینهٔ
        # روشن، تونلِ خود برنامه بالا می‌ماند تا سرویس لوکال از آن
        # بگذرد. ریشهٔ لوکال از راه پروکسیِ راه‌دور قابل سنجش نیست
        # (127.0.0.1 از خروجی تونل به خود کاربر برنمی‌گردد).
        # 3.4.19: هدف سنجش ریشهٔ یک API هوش مصنوعی است، نه مقصد عمومی:
        # خروجی WARP ایرانی (104.28.214.161) از همهٔ APIهای هوش
        # مصنوعی 403 می‌گیرد ولی google/cloudflare را رد می‌کند، پس با
        # مقصد عمومی نردبان روی همان خروجی بی‌مصرف می‌ایستاد و بالادست
        # سرویس لوکال (9Router) وسط استریم می‌مرد («upstream connection
        # lost» در پروب گیت). ریشهٔ Gemini از خروجی خارجی 404 و از
        # خروجی ایرانی 403 می‌دهد — مکانیزم strict موجود خروجی مسدود
        # را رد می‌کند و نردبان به سایفون (خروجی خارجی) می‌رسد.
        local_tunnel = bool(is_local
                            and self._settings.get("local_tunnel"))
        if local_tunnel:
            targets = [PROVIDER_ENDPOINTS["gemini"]] + targets[1:]

        # direct یعنی تونل کاملاً خاموش.
        if mode == "direct":
            self._log("Tunnel disabled by user (direct mode)")
            self._set_route(provider, base_url, mode)
            return self._teardown_locked()

        # 3.4.16 (pill وابسته به ارائه‌دهنده): تونلِ بالا مالِ تصمیمِ
        # ارائه‌دهندهٔ قبلی است، نه «وضعیت کلی». اگر ارائه‌دهنده (یا
        # آدرس/حالتش) همان قبلی است، همان مسیر می‌ماند و مستقیمِ او
        # دوباره سنجیده نمی‌شود؛ وگرنه دسترسی مستقیم ارائه‌دهندهٔ
        # تازه سنجیده می‌شود: اگر مستقیم وصل است تونل تخریب و pill
        # «مستقیم» می‌شود، وگرنه همان تونلِ بالا می‌ماند (نردبانِ
        # تازه ساخته نمی‌شود) و pill «اتصال امن». برای ارائه‌دهندهٔ
        # سخت‌گیر از کشور مسدود، پاسخ ریشه ملاک نیست (3.6.12).
        if self.using_tunnel and self.http_port:
            same_route = (
                provider == self._route_provider
                and base_url == self._route_base_url
                and mode == self._route_mode
            )
            if is_local and not local_tunnel:
                self._set_route(provider, base_url, mode)
                return self._teardown_locked()
            if force:
                # تلاش دوباره / صفحهٔ کلید با تونلِ بالا: اگر
                # پروکسی زنده است همان تونل می‌ماند و فقط وضعیت
                # نهایی یک بار می‌رسد؛ بازسازیِ تونل سالم هم
                # نوسان می‌ساخت هم فرزند قبلی را بی‌صاحب می‌کرد.
                # مرده باشد، بدون سنجش مستقیم سراغ نردبان پایین
                # می‌رویم تا بازسازی شود.
                if self.verify_proxy(self.http_proxy_url(), 12,
                                     targets):
                    self._set_route(provider, base_url, mode)
                    self._direct_ok_route = None
                    self.last_check = time.strftime("%H:%M:%S")
                    return self._emit()
            elif same_route or mode == "tunnel" or is_local:
                # همان مسیر، حالت همیشه‌تونل، یا موتور لوکال با
                # «تونل برای لوکال‌هاست»: همان تونلِ بالا می‌ماند.
                self._set_route(provider, base_url, mode)
                self.last_check = time.strftime("%H:%M:%S")
                return self._emit()
            if not force:
                info = self.detect_ip()
                if info is not None and _strict_geo_blocked(
                        endpoint, info.get("country")):
                    # 3.6.12: ریشهٔ Gemini/Anthropic از کشور مسدود
                    # مستقیم 404 می‌دهد ولی API مسدود است؛ این پاسخ
                    # «مستقیم کار می‌کند» نیست. همان تونلِ بالا برای
                    # ارائه‌دهندهٔ تازه می‌ماند و direct_ok هم ثبت
                    # نمی‌شود تا مانیتور تونل را نگه دارد.
                    self._set_route(provider, base_url, mode)
                    self._direct_ok_route = None
                    self.last_ip = info.get("ip")
                    self.last_country = info.get("country")
                    self.last_check = time.strftime("%H:%M:%S")
                    return self._emit()
                if info is not None and self.verify_direct(endpoint):
                    if self.status_hold_active():
                        return self._direct_route_status()
                    # ارائه‌دهندهٔ تازه با اینترنت خود کاربر وصل است.
                    self._set_route(provider, base_url, mode)
                    self._direct_ok_route = (provider, base_url,
                                             info.get("ip"))
                    return self._teardown_locked()
                # مستقیم نشد (یا IP خوانده نشد): همان تونلِ بالا برای
                # ارائه‌دهندهٔ تازه هم کار می‌کند؛ تصمیم به او منتقل می‌شود.
                self._set_route(provider, base_url, mode)
                self.last_check = time.strftime("%H:%M:%S")
                return self._emit()

        # سرور لوکال هرگز به تونل نیاز ندارد — مگر وقتی «تونل برای
        # لوکال‌هاست» روشن است (3.4.17).
        if is_local and not local_tunnel:
            self._set_route(provider, base_url, mode)
            if self.proc is not None or self.using_tunnel:
                return self._teardown_locked()
            if self.status_hold_active():
                return self._direct_route_status()
            self.using_tunnel = False
            self.protocol_label = None
            self.is_active = True
            self.last_check = time.strftime("%H:%M:%S")
            return self._emit()

        # آیا شبکه اصلاً به کمک نیاز دارد؟
        needs_tunnel = bool(force) or mode == "tunnel" or local_tunnel
        if not needs_tunnel:
            info = self.detect_ip()
            if info is None:
                self.is_active = False
                self.last_error = "offline"
                return self._emit({"state": "offline"})
            self.last_ip = info.get("ip")
            self.last_country = info.get("country")
            self.is_active = True
            # نردبان، پلهٔ اول — مسیر عادی: ارائه‌دهنده اول با
            # اینترنت خود کاربر آزموده می‌شود؛ قرص «اتصال امن» مال
            # ارائه‌دهندهٔ فعلی است و اگر همین ارائه‌دهنده مستقیم
            # وصل است هیچ تونلی بالا نمی‌آید. فقط وقتی مستقیم
            # بسته/رد شد (403/451/429/قطعی) نردبان به پلهٔ خروجی
            # کشوری می‌رود.
            # استثنا: ارائه‌دهندهٔ شناخته‌شدهٔ سخت‌گیر (Gemini/
            # Anthropic) از کشور مسدود — ریشهٔ API مستقیم جواب
            # می‌دهد (پروب زنده 2026-12-12: ریشهٔ Gemini از IR
            # ‏404 داد) ولی خود API از آن کشور مسدود است، پس پروب
            # ریشه «مستقیم کار می‌کند» را ثابت نمی‌کند و نردبان
            # همان‌جا بالا می‌رود؛ وگرنه قرص «مستقیم» می‌ماند و
            # اولین فراخوانی API با خطای مکانی می‌مرد.
            strict_geo = _strict_geo_blocked(endpoint,
                                             self.last_country)
            if strict_geo:
                self._log(
                    "Provider is geo-blocked from "
                    f"{self.last_country} - climbing the route "
                    "ladder: GB exit, then Psiphon if needed…")
                self._direct_ok_route = None
                needs_tunnel = True
            elif self.verify_direct(endpoint):
                if self.status_hold_active():
                    return self._direct_route_status()
                self._set_route(provider, base_url, mode)
                self._direct_ok_route = (provider, base_url,
                                         self.last_ip)
                self.last_ladder = []
                self.using_tunnel = False
                self.protocol_label = None
                self.last_check = time.strftime("%H:%M:%S")
                return self._emit()
            else:
                status = self._last_direct_status
                self._log(
                    "Normal route did not reach the provider"
                    + (f" (HTTP {status})" if status
                       else " (no answer)")
                    + " - climbing the route ladder: GB exit, "
                      "then Psiphon if needed…")
                self._direct_ok_route = None
                needs_tunnel = True

        # تونل لازم است — مترجم همیشه نمونهٔ اتر خودش را spawn
        # می‌کند و مدیریت می‌کند؛ تونل هیچ برنامهٔ دیگری (از جمله کمند،
        # حتی وقتی باز است و تونلش بالاست) adopt نمی‌شود. دو برنامه
        # کاملاً مستقل‌اند: هویت WARP، پورت و چرخهٔ حیات جدا.
        # اسکن پورت آزاد، پورتی را که برنامهٔ دیگر گرفته رد می‌کند، پس
        # نمونهٔ مترجم روی پورت دیگری بالا می‌آید.
        self.bin_path = self.find_binary()
        if not self.bin_path:
            self.last_error = "aether-missing"
            self._log("Aether core missing - cannot open alternate route.")
            return self._emit({"state": "error"})

        # 3.5.8: هویت غیرقابل‌دسترسی (مالک Administrators از اجرای
        # elevated قبلی) پیش از اولین تلاش کنار برود تا اتر هویت
        # تازه بسازد؛ وگرنه هر تلاش MASQUE با Access is denied
        # می‌میرد و نردبان بیهوده کل اسلات‌ها را می‌سوزاند.
        # 3.5.10: اگر کنار هم نرفت، پوشهٔ هویت جایگزین کاربر
        # انتخاب می‌شود و همهٔ تلاش‌ها از همان‌جا می‌روند.
        self._repair_identity_access()
        if budget_was_default:
            # بودجهٔ پیش‌فرض با هویت حل‌شده دوباره سنجیده شود:
            # هویت اصلی قفل و جایگزین خالی یعنی ثبت سرد gool و
            # سقف سرد، نه سقف گرمِ هویت غیرقابل‌دسترس.
            budget_s = (LADDER_BUDGET_S if self._gool_identity_ready()
                        else LADDER_COLD_BUDGET_S)
            deadline = time.monotonic() + max(0, budget_s)
        # 3.6.12: نردبان یعنی تونل تازه جای قبلی را می‌گیرد؛
        # فرزند قبلی (بازسازی اجباری روی تونل بالا) پیش از اسپاون
        # کشته می‌شود تا یتیمِ نگه‌دارندهٔ پورت نماند.
        if self.proc is not None:
            self._kill_proc(reap_psiphon=True)
        self.using_tunnel = False
        self._direct_ok_route = None
        self.last_ladder = []
        self._emit({"state": "checking"})
        info = self.detect_ip()
        if info:
            self.last_ip = info.get("ip")
            self.last_country = info.get("country")
        ladder = self.attempts()
        # رزرو سایفون فقط وقتی بودجه از خود رزرو بزرگ‌تر است؛ با
        # بودجهٔ کوچک‌تر، رفتار قبلی (سقف به‌ازای باقی‌مانده) می‌ماند.
        reserve_total = (PSIPHON_RESERVE_S
                       if (budget_s is not None
                           and budget_s > PSIPHON_RESERVE_S
                           and any(a["id"] == "psiphon"
                                   for a in ladder))
                       else 0)
        local_errors = 0
        for idx, attempt in enumerate(ladder, start=1):
            if self._stop_event.is_set():
                self.last_error = "cancelled"
                return self._emit({"state": "error"})
            if deadline is not None and time.monotonic() >= deadline:
                break
            snis = (self.masque_snis_for(self.last_ip)
                    if attempt.get("masque") else [None])
            connected = False
            for sni in snis:
                if self._stop_event.is_set():
                    self.last_error = "cancelled"
                    return self._emit({"state": "error"})
                if deadline is not None:
                    remain = deadline - time.monotonic()
                    if remain <= 0:
                        break
                    # رزرو سایفون: تا وقتی fallback زنجیره‌ای سایفون
                    # جلوتر در نردبان است، تلاش‌های معمولی حق ندارند
                    # سهم آن را بسوزانند؛ وگرنه نردبان (۱۷ اسلات
                    # SNI) در بودجهٔ ۲۴۰ ثانیه‌ای هرگز به سایفون
                    # نمی‌رسد (علت ریشه‌ای auto در ۲۰۲۶-۱۲-۰۹: ۴
                    # اسلات اول ۲۴۵٫۹ ثانیه سوزاندند).
                    reserve = (reserve_total
                             if any(a["id"] == "psiphon"
                                    for a in ladder[idx:])
                             else 0)
                    if remain <= reserve:
                        # فقط رزرو مانده: تلاش معمولی را رد کن تا
                        # نوبت سایفون برسد.
                        break
                    attempt_timeout = min(
                        self._attempt_timeout(attempt),
                        max(5, int(remain - reserve)))
                else:
                    attempt_timeout = self._attempt_timeout(attempt)
                tag = f" ({sni})" if sni else ""
                if (attempt.get("country_exit")
                        and not self._gool_identity_ready()):
                    self._log("Preparing the foreign exit (GB) for "
                              "the first time - this can take a "
                              "few minutes…")
                self._log(f"Trying {attempt['label']}{tag}…")
                result = self.run_attempt(attempt, attempt_timeout,
                                          sni, targets)
                self.last_ladder.append(
                    (attempt["id"],
                     "ok" if result.get("ok")
                     else (result.get("error") or "failed")))
                if result.get("ok"):
                    self._fetch_exit_ip()
                    self.last_check = time.strftime("%H:%M:%S")
                    self._last_failure_at = None
                    # 3.6.12: وضعیت نهایی فقط یک بار، بعد از ثبت
                    # مسیر در پایان نردبان منتشر می‌شود.
                    self._log(f"Connected via {attempt['label']}")
                    connected = True
                    break
                if result.get("error") == "cancelled":
                    self.last_error = "cancelled"
                    return self._emit({"state": "error"})
                err_tail = (result.get("detail")
                            or self._last_error_line())
                self._log(f"{attempt['label']}{tag} did not work"
                          + (f" ({result.get('error')})"
                             if result.get("error") else "")
                          + (f" — {err_tail}" if err_tail else ""))
                if on_attempt is not None:
                    try:
                        on_attempt(attempt["label"], idx, len(ladder))
                    except Exception:
                        pass
                # 3.5.8 توقف سریع: مرگ پیاپی با همان خطای محلی
                # (Access is denied) یعنی فایل/مجوز محلی خراب است،
                # نه شبکه؛ گونه‌های دیگر هم همان را می‌خواهند.
                # نردبان همین‌جا با خطای روشن تمام می‌شود تا نشان
                # از «در حال بررسی» بیرون بیاید.
                if (result.get("error") == "process exited"
                        and any(m in err_tail.lower()
                                for m in LOCAL_ERROR_MARKERS)):
                    local_errors += 1
                    if local_errors >= LOCAL_ERROR_FAIL_FAST:
                        self._log(
                            "Stopping the route ladder: repeated "
                            "local error (Access is denied) - the "
                            "tunnel identity files are not "
                            "accessible to this user.")
                        self.last_error = "tunnel-access-denied"
                        self._last_failure_at = time.monotonic()
                        return self._emit({"state": "error"})
                else:
                    local_errors = 0
                if result.get("error") == "geo-blocked":
                    # خروجی این تلاش برای ارائه‌دهنده مسدود است؛
                    # چرخش SNI همان تلاش، خروجیِ WARP را عوض
                    # نمی‌کند (peer و هویت ثابت‌اند) — سراغ تلاش
                    # بعدی با مسیر خروجی دیگر می‌رویم.
                    break
            if connected:
                self._set_route(provider, base_url, mode)
                return self._emit()
        if self._stop_event.is_set():
            self.last_error = "cancelled"
        else:
            self.last_error = "tunnel-failed"
            self._last_failure_at = time.monotonic()
        return self._emit({"state": "error"})

    def ensure_forced(self, provider="gemini", base_url="",
                      tunnel_cfg=None, budget_s=None,
                      lock_timeout_s=None):
        """تونل را بالا بیاور حتی وقتی حالت auto مستقیم را انتخاب کرده
        بود — برای وقتی که فراخوانی API با خطای مکانی رد شد (مسیر
        مستقیم برای این ارائه‌دهنده دیوار است ولی خروجی تونل نیست).
        در حالت direct همیشه False (انتخاب صریح کاربر)."""
        if (tunnel_cfg or {}).get("mode") == "direct":
            return False
        if self.using_tunnel and self.http_port:
            return True
        self._forced = True
        self.ensure(mode="tunnel", provider=provider, base_url=base_url,
                    tunnel_cfg=tunnel_cfg, force=True, budget_s=budget_s,
                    lock_timeout_s=lock_timeout_s)
        up = bool(self.using_tunnel and self.http_port)
        if not up:
            self._forced = False
        return up

    def rebuild_forced(self, provider="gemini", base_url="",
                       tunnel_cfg=None, budget_s=None,
                       lock_timeout_s=None):
        """تونل افتاده را از نو بساز (3.6.18، وسط ترجمه).

        ensure_forced وقتی پرچم using_tunnel و پورت کهنه مانده
        ولی پروسس مرده است، «بالاست» برمی‌گرداند و هیچ بازسازی‌ای
        نمی‌شد؛ ترجمه با همان پروکسی مرده ادامه پیدا می‌کرد و
        می‌مرد. این‌جا اول مرده بودن پروسس/پورت سنجیده می‌شود،
        فرزند مرده و سایفون یتیمش کشته می‌شوند، پرچم‌ها پاک
        می‌شوند و بعد نردبان اجباری تونل تازه می‌سازد — برای
        موتور لوکال روی همان پورت ثابت 1844 تا سرویس لوکال
        (FreeLLMAPI) دوباره از همان نشانی به تونل وصل شود.
        حالت direct صریح کاربر هرگز تونل نمی‌سازد.
        """
        if (tunnel_cfg or {}).get("mode") == "direct":
            return False
        with self._lock:
            proc = self.proc
            proc_dead = proc is None
            if proc is not None:
                try:
                    proc_dead = proc.poll() is not None
                except Exception:
                    proc_dead = True
            port_dead = bool(self.http_port) and not self._port_open(
                self.http_port)
            if proc_dead or port_dead or not self.using_tunnel:
                self._kill_proc(reap_psiphon=True)
                self.using_tunnel = False
                self.http_port = 0
                self.socks_port = 0
                self.protocol_label = None
                self.exit_ip = None
                self.exit_country = None
                self.last_error = "tunnel-down"
                self._last_failure_at = None
        self._forced = True
        self.ensure(mode="tunnel", provider=provider,
                    base_url=base_url, tunnel_cfg=tunnel_cfg,
                    force=True, budget_s=budget_s,
                    lock_timeout_s=lock_timeout_s)
        up = bool(self.using_tunnel and self.http_port)
        if not up:
            self._forced = False
        return up

    def refresh(self, tunnel_cfg=None, provider=None, base_url=None):
        """ارزیابی دوبارهٔ مسیر (مانیتور دوره‌ای): شبکه عوض شده؟ تونل
        هنوز لازم است؟ مسیر زنده است؟ tunnel_cfg (وقتی داده شود)
        کپیِ تنظیمات مدیر را همگام می‌کند — وگرنه refresh فقط همان
        mode کهنه‌ای را می‌دید که آخرین ensure() گذاشته بود (علت
        ریشه‌ای PILL-TEARDOWN در 3.4.8: ذخیرهٔ direct هرگز به
        _settings نمی‌رسید). provider/base_url (وقتی داده شوند)
        ارائه‌دهنده‌ای‌اند که ensure() مانیتور برایشان سنجیده می‌شود؛
        وگرنه ارائه‌دهندهٔ تصمیمِ فعلی (3.4.16: pill وابسته به
        ارائه‌دهنده) و در نبودِ آن gemini استفاده می‌شود — پیش از این
        مانیتور همیشه gemini را می‌سنجید، حتی وقتی موتور فعال چیز
        دیگری بود."""
        if tunnel_cfg is not None:
            self._settings = normalize_tunnel(tunnel_cfg)
        # 3.6.4: حین تست اتصال (نگه‌داری وضعیت) مانیتور تونل را
        # بازسازی نمی‌کند؛ بازسازی وسط تست وضعیت‌های میانی
        # می‌ساخت و برچسب نوسان می‌کرد. تیک بعدی بعد از تست
        # مسیر را دوباره می‌سنجد.
        if self.status_hold_active():
            self._log("refresh: connection test in progress, "
                      "skipping tick")
            return self.last_status
        # 3.4.19: تشخیص IP بیرون قفل — سه درخواست شبکه (هرکدام تا ۵
        # ثانیه) نباید قفل مدیر را نگه دارد و note_direct/ensure را
        # پشت خودش نگه دارد.
        info = self.detect_ip()
        if not self._lock.acquire(blocking=False):
            # 3.4.18 (مورد ۲): پیش از این بی‌صدا برمی‌گشت و تیک
            # هیچ انتشاری نمی‌داد — مانیتورِ گیرکرده نامرئی بود.
            self._log("refresh: tunnel lock busy, skipping tick")
            return None
        try:
            return self._refresh_locked(provider=provider,
                                        base_url=base_url, info=info)
        finally:
            self._lock.release()

    def _refresh_locked(self, provider=None, base_url=None, info=None):
        route_provider = provider or self._route_provider or "gemini"
        route_base_url = (
            base_url if base_url is not None
            else (self._route_base_url or "")
        )
        if info is None:
            info = self.detect_ip()
        if not info:
            # 3.6.12: فقط یک وضعیت نهایی. تونل بالا یعنی مسیر
            # واقعی هنوز اتصال امن است و شکست پروب شبکهٔ مستقیم
            # آن را «آفلاین» نمی‌کند (پیش از این آفلاین و بلافاصله
            # اتصال امن/در حال بررسی پشت سر هم می‌آمد)؛ زنده‌بودن
            # خود تونل در تیک موفق بعدی سنجیده می‌شود.
            if self.using_tunnel and self.http_port:
                return self._emit()
            self.is_active = False
            self.last_error = "offline"
            return self._emit({"state": "offline"})
        changed = (info.get("ip") != self.last_ip
                   or (info.get("country") or None)
                   != (self.last_country or None))
        was_active = self.is_active
        self.last_ip = info.get("ip")
        self.last_country = info.get("country")
        self.is_active = True
        mode = self._settings.get("mode", "auto")
        # 3.4.17: مسیر لوکال با «تونل برای لوکال‌هاست» هم تونل لازم
        # دارد — وگرنه مانیتور تونلِ موتور لوکال را تخریب می‌کرد.
        _route_ep, route_is_local = provider_endpoint(
            route_provider, route_base_url)
        # نردبان (3.5.0): در auto اگر ارائه‌دهندهٔ فعلی با همین IP
        # مستقیم وصل بوده، مانیتور تونل بالا نمی‌آورد و پروب مستقیم
        # را هر تیک تکرار نمی‌کند؛ IP یا ارائه‌دهنده عوض شود،
        # ensure() تصمیم تازه می‌گیرد.
        direct_ok = (
            mode == "auto" and not self._forced
            and not _strict_geo_blocked(_route_ep, self.last_country)
            and self._direct_ok_route == (route_provider,
                                          route_base_url,
                                          self.last_ip))
        needs_tunnel = (
            mode != "direct" and not direct_ok
            and ((self.last_country or "") in BLOCKED_COUNTRIES
                 or mode == "tunnel" or self._forced
                 or (route_is_local
                     and self._settings.get("local_tunnel")))
        )
        if not needs_tunnel:
            if self.proc is not None or self.using_tunnel:
                return self._teardown_locked()
            if changed or not was_active:
                self.using_tunnel = False
                self.protocol_label = None
                self.exit_ip = None
                self.exit_country = None
                self.http_port = 0
                self._emit()
            return self._emit()
        if not self.using_tunnel:
            if (self._last_failure_at is not None
                    and time.monotonic() - self._last_failure_at
                    < TUNNEL_FAILURE_COOLDOWN_S):
                # نردبان تازه شکست خورده: مانیتور دوره‌ای مکث می‌کند
                # تا pill روی «اتصال امن نشد» بماند؛ تلاشِ صریحِ
                # کاربر (صفحهٔ کلید، دکمهٔ تلاش دوباره، ترجمه) از
                # ensure() مستقیم می‌رود و این مکث را نمی‌بیند
                # (3.4.12، OPS-14 روی 3.4.11).
                self.last_error = "tunnel-failed"
                return self._emit({"state": "error"})
            return self.ensure(mode=mode, provider=route_provider,
                               base_url=route_base_url)
        # 3.4.18: تونلِ بالا در هر تیک زنده‌سنجی می‌شود — نه فقط وقتی
        # IP سیستم عوض شده باشد. پیش از این، تیک فقط IP سیستم را
        # می‌سنجید و وقتی عوض نشده بود همان وضعیتِ کهنه را دوباره
        # emit می‌کرد؛ پروکسیِ مرده (پروسس مرده یا مسیر دادهٔ
        # سیاه‌چاله) تا ~۱۳ دقیقه «اتصال امن» می‌ماند و ترجمهٔ در
        # حال اجرا ۹٫۵+ دقیقه بی‌خطا آویزان می‌ماند (3.4.17).
        # پروکسیِ مرده همان‌جا خطا می‌شود (pill «اتصال امن نشد» +
        # دکمهٔ «تلاش دوباره») و بعد یک بار بازسازی می‌شود: موفق →
        # pill برمی‌گردد؛ ناموفق → خطا می‌ماند و مکث ۱۲۰ ثانیه‌ای
        # جلوی حلقهٔ بازسازی را می‌گیرد. برگشت بی‌صدا به مستقیم
        # هرگز اتفاق نمی‌افتد.
        if changed:
            alive = bool(self.http_port and self.verify_proxy(
                self.http_proxy_url(), 12,
                ["https://www.google.com/generate_204",
                 "https://cloudflare.com/cdn-cgi/trace"]))
        else:
            alive = bool(self.http_port and self.verify_proxy(
                self.http_proxy_url(), 12,
                ["https://www.google.com/generate_204"]))
        if not alive and self.translation_active():
            # 3.6.18: ترجمه در جریان است؛ پروب ناموفق مانیتور
            # تونل را زیر درخواست در حال انجام نمی‌کشد. اگر
            # تونل واقعاً مرده باشد نگهبان ترجمه خطا را می‌بیند،
            # تونل بازسازی می‌شود و همان صفحه ادامه پیدا می‌کند؛
            # اگر پروب گذرا بوده، ترجمه اصلاً قطع نمی‌شود.
            self._log("refresh: proxy probe failed during "
                      "translation; not killing the tunnel under "
                      "the in-flight request")
            return self._emit()
        if not alive:
            # 3.6.4: بازسازی زیر نگه‌داری وضعیت می‌رود تا برچسب
            # وسط بازسازی خطا/در حال بررسی/اتصال امن نوسان نکند؛
            # فقط نتیجهٔ نهایی یک بار می‌رسد.
            with self.hold_status():
                return self._rebuild_dead_proxy_locked(mode, route_provider,
                                                       route_base_url)
        if changed:
            self._fetch_exit_ip()
            self._emit()
        return self._emit()

    def _rebuild_dead_proxy_locked(self, mode, route_provider,
                                   route_base_url):
        if True:
            # 3.4.18 (مورد ۲، پروب زنده): فرزندِ یتیمِ سایفون را
            # هم بکش — بعد از مرگ aether زنده می‌ماند و روی درگاهِ
            # پروکسی گوش می‌دهد ولی جواب نمی‌دهد؛ verifyِ بعدی به
            # سیاه‌چاله‌اش گیر می‌کند و تردِ مانیتور را دقیقه‌ها
            # نگه می‌دارد (پروب: ۵٫۵ دقیقه، قفلِ مدیر هم قفل بود).
            self._kill_proc(reap_psiphon=True)
            self.using_tunnel = False
            self.last_error = "tunnel-down"
            self._last_failure_at = time.monotonic()
            self._emit({"state": "error"})
            return self.ensure(mode=mode, provider=route_provider,
                               base_url=route_base_url)
        if changed:
            self._fetch_exit_ip()
            self._emit()
        return self._emit()

    def _fetch_exit_ip(self):
        if not self.http_port:
            return
        got = _http_get("https://cloudflare.com/cdn-cgi/trace", 12,
                        proxy=self.http_proxy_url())
        if got:
            _status, body = got
            info = _parse_trace(body)
            self.exit_ip = info.get("ip")
            self.exit_country = info.get("country")

    # ------------------------------------------------------------ تک‌نمونه

    _MANAGER = None

    @classmethod
    def configure(cls, vendor_dir=None, data_dir=None,
                  on_status=None, on_log=None):
        cls._MANAGER = TunnelManager(vendor_dir, data_dir,
                                     on_status, on_log)
        return cls._MANAGER

    @classmethod
    def get(cls):
        if cls._MANAGER is None:
            cls._MANAGER = TunnelManager()
        return cls._MANAGER


def resolve_proxy(cfg, manager=None, budget_s=None,
                  lock_timeout_s=None):
    """پروکسی مؤثر برای موتور فعال را حل کن.

    برمی‌گرداند (proxy_url, route): proxy_url خالی یعنی مستقیم.
    قانون تقدم: proxy دستی کاربر > تونل > مستقیم.
    """
    manager = manager or TunnelManager.get()
    provider = (cfg or {}).get("provider", "gemini")
    tunnel_cfg = normalize_tunnel((cfg or {}).get("tunnel"))
    # ۱) proxy دستی کاربر (فیلد Gemini) همیشه اول است.
    if provider == "gemini":
        manual = ((cfg or {}).get("gemini_proxy") or "").strip()
        if manual:
            # 3.4.16: ترافیک از تونل نمی‌رود — pill هم باید
            # «مستقیم» شود، نه اینکه روی «اتصال امن»ِ قبلی بماند.
            manager.note_direct(provider, effective_base_url(cfg),
                                tunnel_cfg["mode"])
            return manual, {"via": "manual", "state": "direct",
                            "using_tunnel": False, "proxy": manual}
    # ۲) سرور لوکال: مستقیم، بدون تونل — مگر وقتی «تونل برای
    # لوکال‌هاست» روشن است (3.4.17): آن‌وقت تونلِ خود برنامه بالا
    # می‌ماند تا سرویس لوکال از آن بگذرد؛ موتورِ خود برنامه همچنان
    # مستقیم به localhost وصل می‌شود (پروکسی خالی) ولی pill «اتصال
    # امن» می‌شود چون ترافیک بالادستیِ سرویس لوکال از تونل می‌رود.
    _endpoint, is_local = provider_endpoint(
        provider, effective_base_url(cfg))
    if is_local:
        if (tunnel_cfg.get("local_tunnel")
                and tunnel_cfg["mode"] != "direct"):
            route = manager.ensure(mode=tunnel_cfg["mode"],
                                   provider=provider,
                                   base_url=effective_base_url(cfg),
                                   tunnel_cfg=tunnel_cfg,
                                   budget_s=budget_s,
                                   lock_timeout_s=lock_timeout_s)
            route = dict(route)
            route["via"] = ("tunnel" if route.get("using_tunnel")
                            else "direct")
            route["proxy"] = ""
            return "", route
        # 3.4.16: مثل بالا — pill مالِ ارائه‌دهندهٔ فعلی است.
        manager.note_direct(provider, effective_base_url(cfg),
                            tunnel_cfg["mode"])
        return "", {"via": "direct", "state": "direct",
                    "using_tunnel": False, "proxy": ""}
    # ۳) حالت مستقیم: هرگز پشت نردبان در حال اجرا نایست — کاربر تونل
    # را خاموش کرده و ترجمهٔ مستقیم نباید تا پایان نردبان (دقایق)
    # بی‌صدا بماند. note_direct قفل را با سقف می‌گیرد و نردبان را
    # برای تیک بعدی می‌گذارد.
    if tunnel_cfg["mode"] == "direct":
        manager.note_direct(provider, effective_base_url(cfg), "direct")
        return "", {"via": "direct", "state": "direct",
                    "using_tunnel": False, "proxy": ""}
    # ۴) تونل طبق حالت تنظیم‌شده.
    route = manager.ensure(mode=tunnel_cfg["mode"], provider=provider,
                           base_url=effective_base_url(cfg),
                           tunnel_cfg=tunnel_cfg, budget_s=budget_s,
                           lock_timeout_s=lock_timeout_s)
    route = dict(route)
    route["via"] = "tunnel" if route.get("using_tunnel") else "direct"
    # 3.6.5: وقتی مسیر مستقیم انتخاب شده ولی تونل برای برچسب
    # زنده نگه داشته شده است (تست اتصال)، ترافیک این فراخوان
    # نباید از پروکسی تونل برود.
    route["proxy"] = (manager.http_proxy_url()
                      if route.get("using_tunnel") else "")
    return route["proxy"], route


def ensure_tunnel_forced(cfg, manager=None, budget_s=None,
                         lock_timeout_s=None):
    """بعد از خطای مکانی API: تونل را بالا بیاور و پروکسی‌اش را بده.

    برمی‌گرداند proxy_url یا "" اگر تونل بالا نیامد.
    """
    manager = manager or TunnelManager.get()
    tunnel_cfg = normalize_tunnel((cfg or {}).get("tunnel"))
    provider = (cfg or {}).get("provider", "gemini")
    if tunnel_cfg["mode"] == "direct":
        return ""
    if provider == "gemini" and ((cfg or {}).get("gemini_proxy") or "").strip():
        return (cfg.get("gemini_proxy") or "").strip()
    if manager.ensure_forced(provider=provider,
                             base_url=effective_base_url(cfg),
                             tunnel_cfg=tunnel_cfg, budget_s=budget_s,
                             lock_timeout_s=lock_timeout_s):
        return manager.http_proxy_url()
    return ""


def rebuild_tunnel_forced(cfg, manager=None, budget_s=None,
                          lock_timeout_s=None):
    """تونل افتاده وسط ترجمه را بازسازی کن (3.6.18).

    True یعنی تونل تازه بالاست. پروکسی دستی Gemini مسیر خودش را
    دارد و بازسازی تونل لازم ندارد؛ حالت direct هم هرگز تونل
    نمی‌سازد. موتور تازه را فراخوان از resolve_proxy می‌سازد تا
    موتور لوکال مستقیم به localhost بماند و فقط بالادستی سرویس
    لوکال از تونل تازه بگذرد.
    """
    manager = manager or TunnelManager.get()
    tunnel_cfg = normalize_tunnel((cfg or {}).get("tunnel"))
    provider = (cfg or {}).get("provider", "gemini")
    if tunnel_cfg["mode"] == "direct":
        return False
    if provider == "gemini" and ((cfg or {}).get("gemini_proxy") or "").strip():
        return True
    return manager.rebuild_forced(
        provider=provider, base_url=effective_base_url(cfg),
        tunnel_cfg=tunnel_cfg, budget_s=budget_s,
        lock_timeout_s=lock_timeout_s)


def key_page_exit_country(proxy_url, timeout_s=8):
    """کشور خروجی پروکسی صفحهٔ کلید (مثلاً GB) یا "" اگر معلوم نشد.

    3.5.11: صفحهٔ کلید فقط وقتی باز می‌شود که خروجی تونل از کشور
    مسدود نباشد؛ وگرنه گوگل/ارائه‌دهنده خطای منطقه می‌دهد."""
    if not proxy_url:
        return ""
    got = _http_get("https://cloudflare.com/cdn-cgi/trace",
                    timeout_s, proxy=proxy_url)
    if not got:
        return ""
    return _parse_trace(got[1]).get("country") or ""


def key_page_proxy(cfg, manager=None):
    """نشانی اتصال برای صفحهٔ دریافت کلید: (proxy_url, via).

    تقدم دقیقاً مثل موتورها (resolve_proxy): نشانی دستی کاربر اول
    است، بعد تونلِ بالاست، وگرنه ('', 'none'). با این تفاوت که
    نشانی دستی اینجا برای هر موتور اعمال می‌شود، نه فقط Gemini:
    صفحهٔ کلید در مرورگر باز می‌شود (نه در موتور ترجمه) و نشانی
    دستی، پراکسی محلی خود کاربر است — OPS-23: با موتور openai و
    gemini_proxy دستی، این شاخه چون فقط gemini را می‌دید رد می‌شد،
    تونل پایین بود و ('', 'none') برمی‌گشت، پس UI به‌جای باز کردن
    مستقیم مرورگر ترد تونل را روشن می‌کرد.
    این تابع تونل را بالا نمی‌آورد؛ اگر تونل پایین است '' برمی‌گرداند
    و بالا آوردن با ترد جدا در لایهٔ UI انجام می‌شود.
    برمی‌گرداند: (str, str) — via در {"manual", "tunnel", "none",
    "bad_manual"} که آخری یعنی نشانی دستی کاربر بی‌معنی است.
    """
    manager = manager or TunnelManager.get()
    # ۱) نشانی دستی کاربر (هر موتور) همیشه اول است — ولی اگر
    # بی‌معنی باشد، به‌جای فرستادن خام آن به مرورگر، «bad_manual»
    # برمی‌گردد تا UI خطا نشان بدهد (K13: مقدار خراب یعنی صفحهٔ
    # کلید بی‌صدا لود نمی‌شود).
    manual = ((cfg or {}).get("gemini_proxy") or "").strip()
    if manual:
        if not is_valid_proxy_url(manual):
            return "", "bad_manual"
        return manual, "manual"
    # ۲) تونلِ بالا (بدون بالا آوردن؛ پایین باشد '' می‌دهد).
    proxy = manager.http_proxy_url()
    if proxy:
        return proxy, "tunnel"
    return "", "none"
