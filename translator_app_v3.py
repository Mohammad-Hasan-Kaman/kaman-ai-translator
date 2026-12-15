# -*- coding: utf-8 -*-
"""
kaman ai translator v3 — ترجمهٔ کتاب‌های PDF/EPUB با هوش مصنوعی.

نسخهٔ ۳ شامل:
  - ترجمه بین سه زبان (انگلیسی، فارسی، عربی) در همهٔ جهت‌ها
  - رابط کاربری دوزبانه (فارسی / English) با چیدمان RTL/LTR خودکار
  - تکه‌تکه‌سازی خودکار + کنترل هوشمند کانتکست بین تکه‌ها و صفحات
  - ترجمهٔ خودکار کل کتاب با صف، توقف/ادامه و Resume از صفحهٔ ناتمام
  - تحلیل ساختار کتاب و Template اختصاصی هر کتاب (محلی و رایگان)
  - بازبینی و اصلاح خودکار کیفیت (QC loop) + علامت «بازبینی شد» انسانی
  - نمایش موازی متن مبدأ / تصویر صفحه در کنار ترجمه
  - ذخیرهٔ صفحه (TXT)، کل کتاب (Markdown)، خروجی کامل با تصاویر (HTML)
  - تنظیمات گرافیکی: API Key رمزنگاری‌شده (DPAPI)، موتور Gemini یا سرور
    سازگار با OpenAI (Ollama/LM Studio/…)، تم سیستم/دارک/لایت
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import copy
import ctypes
import threading
import traceback
import faulthandler
import time
import socket
import urllib.parse

try:
    import winreg  # فقط ویندوز؛ برای خواندن مرورگر پیش‌فرض از رجیستری
except ImportError:  # Linux/macOS: رجیستری نیست
    winreg = None

# In PyInstaller one-file builds, make the bundled Qt DLL directory explicit
# before importing any Qt extension module. Keep the handle alive for the
# process lifetime so Windows continues searching this directory first.
_QT_DLL_DIRECTORY_HANDLE = None
_QT_SYSTEM_ICU_HANDLES = []
if sys.platform == "win32" and getattr(sys, "frozen", False):
    _qt_dll_dir = os.path.join(sys._MEIPASS, "PyQt6", "Qt6", "bin")
    if os.path.isdir(_qt_dll_dir):
        os.environ["PATH"] = _qt_dll_dir + os.pathsep + os.environ.get("PATH", "")
        _QT_DLL_DIRECTORY_HANDLE = os.add_dll_directory(_qt_dll_dir)
    # QtCore imports the Windows ICU API. Preload the OS copies by absolute
    # path so unrelated ICU DLLs earlier on PATH cannot shadow those APIs.
    _system_dll_dir = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
    for _icu_name in ("icuuc.dll", "icuin.dll"):
        _icu_path = os.path.join(_system_dll_dir, _icu_name)
        if os.path.isfile(_icu_path):
            try:
                _QT_SYSTEM_ICU_HANDLES.append(ctypes.WinDLL(_icu_path))
            except OSError:
                pass

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
    QLabel, QTextEdit, QFileDialog, QProgressBar, QFrame, QMessageBox,
    QScrollArea, QDialog, QComboBox, QLineEdit, QCheckBox, QSpinBox,
    QRadioButton, QMenu, QTabWidget, QButtonGroup, QToolButton,
)
from PyQt6.QtCore import (Qt, QThread, pyqtSignal, QEvent, QObject, QTimer,
                           QUrl, qInstallMessageHandler, QtMsgType)
from PyQt6.QtGui import (
    QFont, QPixmap, QIcon, QTextCursor, QGuiApplication, QDesktopServices,
    QColor, QPalette, QCursor,
)
import pymupdf  # PyMuPDF (نام جدید؛ بدون هشدار قدیمی fitz)

import kaman_core as core
import local_router
import tunnel
import updater as updater_mod
from kaman_core import (
    APP_VERSION, DIRECTIONS, CONFIG_DEFAULTS,
    TranslationError, CancelledError, QuotaExhaustedError,
    load_config, save_config, validate_config, make_engine, resource_path,
    translate_page, review_translation, analyze_structure, structure_prompt_block,
    ai_structure_pass, ensure_indicator_assets, extract_page_text,
    JobStore, export_page_text, export_markdown, export_html,
)



# ============================== نگهبان کرش 3.6.14 ==============================
# شاهد 2026-12-15: کرش 17:52:11 نسخهٔ 3.6.13 (و شش کرش همان روز از
# 3.6.2 تا 3.6.9) همه یک امضا داشتند: Qt6Core.dll+0x1ce68، کد
# 0xc0000409. تحلیل دامپ 3.6.9 نشان داد QMessageLogger::fatal از داخل
# اسلات پایتون صدا زده شده؛ یعنی استثنای مهارنشده در اسلات/هندلر Qt.
# PyQt بدون excepthook سفارشی، بعد از چاپ traceback روی stderr (در
# اجرای پنجره‌ای نامرئی) با qFatal کل برنامه را می‌کشد. هوک زیر خطا را
# در crash.log پوشهٔ کانفیگ ثبت می‌کند و برنامه زنده می‌ماند؛ پیام‌های
# Qt و faulthandler هم همان‌جا می‌روند تا کرش بعدی بی‌رد نماند.
_CRASH_LOG_LOCK = threading.Lock()
_FAULT_LOG_HANDLE = None


def _crash_log_path():
    try:
        return os.path.join(core.config_dir(), "crash.log")
    except Exception:
        return None


def _log_crash(text):
    try:
        path = _crash_log_path()
        if not path:
            return
        with _CRASH_LOG_LOCK:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")
    except Exception:
        pass


def _excepthook(exc_type, exc_value, exc_tb):
    try:
        _log_crash("unhandled exception (app kept alive):\n" + "".join(
            traceback.format_exception(exc_type, exc_value, exc_tb)))
    except Exception:
        pass


def _thread_excepthook(args):
    try:
        _log_crash(f"unhandled thread exception in {args.thread.name}:\n"
                   + "".join(traceback.format_exception(
                       args.exc_type, args.exc_value, args.exc_traceback)))
    except Exception:
        pass


def _qt_message_handler(mode, context, message):
    try:
        if mode in (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg,
                    QtMsgType.QtFatalMsg):
            _log_crash(f"Qt message ({mode}): {message}")
    except Exception:
        pass


def install_crash_guard():
    """هوک‌های ضدکرش را نصب کن؛ چند بار صدا زدن بی‌ضرر است."""
    global _FAULT_LOG_HANDLE
    sys.excepthook = _excepthook
    threading.excepthook = _thread_excepthook
    try:
        qInstallMessageHandler(_qt_message_handler)
    except Exception:
        pass
    try:
        path = _crash_log_path()
        if path and _FAULT_LOG_HANDLE is None:
            _FAULT_LOG_HANDLE = open(path, "a", encoding="utf-8")
            faulthandler.enable(file=_FAULT_LOG_HANDLE, all_threads=True)
    except Exception:
        pass


install_crash_guard()


def refresh_cursor_under_mouse(expected=None):
    """Force Qt to recompute the OS cursor for the widget under the mouse.

    3.6.16: when a modal dialog closes (or a panel appears) under a
    stationary mouse, Qt/Windows can leave the previous window's cursor
    shape on screen until the mouse crosses a widget boundary - the
    stored widget cursors are right, the visible one is stale. Pushing
    and immediately popping an override cursor makes Qt recompute the
    platform cursor from the widget actually under the mouse. One-shot
    at dialog close; no timer, no sweep, no event fighting. A real
    wait-cursor override in progress is left untouched.

    3.6.18: the shape pushed must be the shape that belongs under the
    mouse, not always Arrow. The owner reported the cursor problem
    back after saving settings: the settings dialog closes under a
    stationary mouse that is usually over a text panel, and pushing /
    popping Arrow left the visible OS cursor as Arrow even over the
    translation box (the one place the I-beam belongs) until the
    mouse crossed a widget boundary - the stored shapes were right,
    the visible one was wrong, exactly after a settings save. The
    expected shape is taken from the widget actually under the mouse
    (its stored cursor), so the recompute lands on the right shape
    whichever panel is underneath.
    """
    if QApplication.overrideCursor() is not None:
        return
    if expected is None:
        expected = Qt.CursorShape.ArrowCursor
        try:
            under = QApplication.widgetAt(QCursor.pos())
            if under is not None:
                expected = under.cursor().shape()
        except Exception:
            pass
    QApplication.setOverrideCursor(expected)
    QApplication.restoreOverrideCursor()


# ============================== تم برنامه ==============================
# زبان بصری: «کاغذ و جوهر» — خنثی‌های گرمِ کاغذی/جوهری، یک لهجهٔ واحد
# (آبیِ جوهرِ نوشتار) فقط برای کنش اصلی، پیشرفت و انتخاب. ردیف‌های ابزار
# کارتِ شناور نیستند؛ با خط مویی (hairline) از هم جدا می‌شوند و دو پنلِ
# متن، مثل دو صفحهٔ روبه‌روی کتاب، تنها سطوحِ برجستهٔ پنجره‌اند.
# چند مقدار قدیمی عمداً نگه داشته شده‌اند چون تست‌های رگرسیون مالک آن‌ها
# را قفل کرده‌اند: #64748b راهنماهای تنظیمات در تم روشن، #cbd5e1 خط زیر
# عنوان بخش در تم روشن، #e2e8f0 شیار نوار پیشرفت در تم روشن، و
# قانون‌های وضعیت‌دارِ دکمهٔ کپی (QPushButton#btnCopy) در هر دو تم.

DARK_STYLESHEET = """
    QMainWindow { background-color: #171713; }
    QFrame { background: transparent; border: none; }
    QFrame#bar { border-bottom: 1px solid #37362c; padding: 2px 2px 10px; }
    QLabel { color: #ede9df; font-family: 'Segoe UI', 'Tahoma', sans-serif; font-size: 11pt; }
    QPushButton { background-color: #26261f; color: #ede9df; border: 1px solid #37362c; border-radius: 6px; padding: 8px 16px; font-family: 'Segoe UI', 'Tahoma', sans-serif; font-size: 10pt; }
    QPushButton:hover { background-color: #2e2d24; border-color: #4a493c; }
    QPushButton:pressed { background-color: #201f1a; }
    QPushButton:disabled { background-color: #1c1b16; color: #6f6c60; border-color: #2b2a22; }
    QPushButton#btnCopy { background-color: #26261f; color: #ede9df; border: 1px solid #37362c; }
    QPushButton#btnCopy:hover { background-color: #2e2d24; border-color: #4a493c; }
    QPushButton#btnCopy:disabled { background-color: #1c1b16; color: #6f6c60; border-color: #2b2a22; }
    QTextEdit { background-color: #201f1a; color: #f0ece1; border: 1px solid #37362c; border-radius: 8px; padding: 14px; selection-background-color: #1e40af; selection-color: white; }
    QProgressBar { border: none; background-color: #2b2b22; height: 6px; border-radius: 3px; }
    QProgressBar::chunk { background-color: #5b8def; border-radius: 3px; }
    QScrollArea { border: 1px solid #37362c; border-radius: 8px; background-color: #201f1a; }
    QComboBox { background-color: #201f1a; color: #ede9df; border: 1px solid #37362c; border-radius: 6px; padding: 7px 12px; font-family: 'Segoe UI', 'Tahoma', sans-serif; font-size: 10pt; }
    QComboBox:hover { background-color: #26261f; border-color: #4a493c; }
    QComboBox::drop-down { border: none; width: 22px; }
    QComboBox QAbstractItemView { background-color: #201f1a; color: #ede9df; border: 1px solid #37362c; selection-background-color: #1e40af; selection-color: white; }
    QLineEdit { background-color: #201f1a; color: #f0ece1; border: 1px solid #37362c; border-radius: 6px; padding: 8px 12px; font-size: 10pt; selection-background-color: #1e40af; selection-color: white; }
    QSpinBox { background-color: #201f1a; color: #f0ece1; border: 1px solid #37362c; border-radius: 6px; padding: 5px 8px 5px 26px; font-size: 10pt; }
    QSpinBox:disabled { background-color: #26261f; color: #a09c8f; border-color: #37362c; }
    QDialog { background-color: #171713; }
    QCheckBox, QRadioButton { color: #ede9df; font-family: 'Segoe UI', 'Tahoma', sans-serif; font-size: 10pt; background: transparent; spacing: 8px; }
    QCheckBox::indicator { width: 16px; height: 16px; border-radius: 4px; border: 1px solid #6f6c60; background-color: #201f1a; }
    QCheckBox::indicator:checked { background-color: #2563eb; border-color: #2563eb; }
    QRadioButton::indicator { width: 14px; height: 14px; border-radius: 7px; border: 1px solid #6f6c60; background-color: #201f1a; }
    QRadioButton::indicator:checked { background-color: #2563eb; border-color: #2563eb; }
    QMenu { background-color: #201f1a; color: #ede9df; border: 1px solid #37362c; }
    QMenu::item:selected { background-color: #1e40af; color: white; }
    QMessageBox { background-color: #201f1a; }
    QDialog#settingsDialog { background-color: #171713; color: #ede9df; }
    QWidget#settingsContent { background-color: #171713; color: #ede9df; }
    QScrollArea#settingsScroll, QScrollArea#settingsScroll QWidget#settingsContent { background-color: #171713; border: none; }
    QTabWidget::pane { background-color: #171713; border: 1px solid #37362c; border-radius: 8px; top: -1px; }
    QTabWidget QWidget { background-color: #171713; }
    QTabBar::tab { background-color: #201f1a; color: #a09c8f; border: 1px solid #37362c; border-bottom: none; border-top-left-radius: 6px; border-top-right-radius: 6px; padding: 7px 18px; font-family: 'Segoe UI', 'Tahoma', sans-serif; font-size: 10pt; }
    QTabBar::tab:selected { background-color: #171713; color: #ede9df; font-weight: bold; }
    QTabBar::tab:hover:!selected { background-color: #26261f; color: #ede9df; }
    QFrame#advGroup { background-color: #1c1b16; border: 1px solid #37362c; border-radius: 8px; }
    QWidget#advHeader { background: transparent; border-radius: 8px; }
    QWidget#advHeader:hover { background-color: #26261f; }
    QWidget#advHeader:focus { border: 1px solid #5b8def; }
    QLabel#advHeaderText { background: transparent; font-weight: bold; font-size: 11pt; color: #ede9df; }
    QToolButton#advArrow { background: transparent; border: none; color: #a09c8f; }
"""

LIGHT_STYLESHEET = """
    QMainWindow { background-color: #f3f0e8; }
    QFrame { background: transparent; border: none; }
    QFrame#bar { border-bottom: 1px solid #c4b998; padding: 2px 2px 10px; }
    QLabel { color: #2b2723; font-family: 'Segoe UI', 'Tahoma', sans-serif; font-size: 11pt; }
    QPushButton { background-color: #fdfcf8; color: #2b2723; border: 1px solid #b3a888; border-radius: 6px; padding: 8px 16px; font-family: 'Segoe UI', 'Tahoma', sans-serif; font-size: 10pt; }
    QPushButton:hover { background-color: #f7f1de; border-color: #978a68; }
    QPushButton:pressed { background-color: #ece2c8; }
    QPushButton:disabled { background-color: #e7dfc9; color: #7d7462; border-color: #c9bda0; }
    QPushButton#btnCopy { background-color: #fdfcf8; color: #2b2723; border: 1px solid #b3a888; }
    QPushButton#btnCopy:hover { background-color: #f7f1de; border-color: #978a68; }
    QPushButton#btnCopy:disabled { background-color: #e7dfc9; color: #7d7462; border-color: #c9bda0; }
    QTextEdit { background-color: #fdfcf8; color: #2b2723; border: 1px solid #b3a888; border-radius: 8px; padding: 14px; selection-background-color: #1e40af; selection-color: white; }
    QProgressBar { border: none; background-color: #e2e8f0; height: 6px; border-radius: 3px; }
    QProgressBar::chunk { background-color: #1e40af; border-radius: 3px; }
    QScrollArea { border: 1px solid #b3a888; border-radius: 8px; background-color: #fdfcf8; }
    QComboBox { background-color: #fdfcf8; color: #2b2723; border: 1px solid #b3a888; border-radius: 6px; padding: 7px 12px; font-family: 'Segoe UI', 'Tahoma', sans-serif; font-size: 10pt; }
    QComboBox:hover { background-color: #f7f1de; border-color: #978a68; }
    QComboBox::drop-down { border: none; width: 22px; }
    QComboBox QAbstractItemView { background-color: #fdfcf8; color: #2b2723; border: 1px solid #b3a888; selection-background-color: #1e40af; selection-color: white; }
    QLineEdit { background-color: #fdfcf8; color: #2b2723; border: 1px solid #b3a888; border-radius: 6px; padding: 8px 12px; font-size: 10pt; selection-background-color: #1e40af; selection-color: white; }
    QSpinBox { background-color: #fdfcf8; color: #2b2723; border: 1px solid #b3a888; border-radius: 6px; padding: 5px 8px 5px 26px; font-size: 10pt; }
    QSpinBox:disabled { background-color: #e7dfc9; color: #57534a; border-color: #c9bda0; }
    QDialog { background-color: #f3f0e8; }
    QCheckBox, QRadioButton { color: #2b2723; font-family: 'Segoe UI', 'Tahoma', sans-serif; font-size: 10pt; background: transparent; spacing: 8px; }
    QCheckBox::indicator { width: 16px; height: 16px; border-radius: 4px; border: 1px solid #8a7f66; background-color: #fdfcf8; }
    QCheckBox::indicator:checked { background-color: #2563eb; border-color: #2563eb; }
    QRadioButton::indicator { width: 14px; height: 14px; border-radius: 7px; border: 1px solid #8a7f66; background-color: #fdfcf8; }
    QRadioButton::indicator:checked { background-color: #2563eb; border-color: #2563eb; }
    QMenu { background-color: #fdfcf8; color: #2b2723; border: 1px solid #b3a888; }
    QMenu::item:selected { background-color: #1e40af; color: white; }
    QMessageBox { background-color: #fdfcf8; }
    QDialog#settingsDialog { background-color: #f3f0e8; color: #2b2723; }
    QWidget#settingsContent { background-color: #f3f0e8; color: #2b2723; }
    QScrollArea#settingsScroll, QScrollArea#settingsScroll QWidget#settingsContent { background-color: #f3f0e8; border: none; }
    QTabWidget::pane { background-color: #f3f0e8; border: 1px solid #b3a888; border-radius: 8px; top: -1px; }
    QTabWidget QWidget { background-color: #f3f0e8; }
    QTabBar::tab { background-color: #e7dfc9; color: #7d7462; border: 1px solid #b3a888; border-bottom: none; border-top-left-radius: 6px; border-top-right-radius: 6px; padding: 7px 18px; font-family: 'Segoe UI', 'Tahoma', sans-serif; font-size: 10pt; }
    QTabBar::tab:selected { background-color: #f3f0e8; color: #2b2723; font-weight: bold; }
    QTabBar::tab:hover:!selected { background-color: #f7f1de; color: #2b2723; }
    QFrame#advGroup { background-color: #fdfcf8; border: 1px solid #b3a888; border-radius: 8px; }
    QWidget#advHeader { background: transparent; border-radius: 8px; }
    QWidget#advHeader:hover { background-color: #f7f1de; }
    QWidget#advHeader:focus { border: 1px solid #2563eb; }
    QLabel#advHeaderText { background: transparent; font-weight: bold; font-size: 11pt; color: #2b2723; }
    QToolButton#advArrow { background: transparent; border: none; color: #7d7462; }
"""


_SCHEME_CACHE = {"dark": None, "at": 0.0}


def system_scheme_is_dark():
    # colorScheme() در اولین فراخوانی روی ویندوز کند است و باز شدن
    # تنظیمات را با سکته همراه می‌کرد؛ نتیجه ۱۲۰ ثانیه کش می‌شود و
    # با تغییر تم سیستم (colorSchemeChanged) بی‌اعتبار می‌شود.
    now = time.monotonic()
    if _SCHEME_CACHE["dark"] is not None and now - _SCHEME_CACHE["at"] < 120:
        return _SCHEME_CACHE["dark"]
    dark = _system_scheme_is_dark_uncached()
    _SCHEME_CACHE["dark"] = dark
    _SCHEME_CACHE["at"] = now
    return dark


def _system_scheme_is_dark_uncached():
    try:
        scheme = QApplication.styleHints().colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return True
        if scheme == Qt.ColorScheme.Light:
            return False
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            )
            use_light, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return not bool(use_light)
        except (OSError, ImportError):
            pass
    app = QApplication.instance()
    if app is not None:
        try:
            return app.palette().color(app.palette().ColorRole.Window).lightness() < 128
        except Exception:
            pass
    return False


def effective_theme(cfg):
    theme = cfg.get("theme", "system")
    if theme == "system":
        return "dark" if system_scheme_is_dark() else "light"
    return "light" if theme == "light" else "dark"


# رنگ پس‌زمینهٔ پنجره در هر تم؛ با استایل‌شیت‌ها یکی است تا قاب و
# حاشیهٔ پنجره هیچ‌وقت از بدنه جدا نیفتد.
WINDOW_BG = {"dark": "#171713", "light": "#f3f0e8"}
WINDOW_FG = {"dark": "#ede9df", "light": "#2b2723"}


def apply_native_frame_theme(widget, mode, disable_transitions=False):
    """قاب بومی ویندوز (نوار عنوان و حاشیه) را با تم برنامه هماهنگ
    می‌کند؛ وگرنه در تم روشن برنامه و تم تیرهٔ ویندوز، دور پنجره
    حاشیهٔ سیاه می‌ماند (گزارش 3.5.2). روی ویندوز ۱۰ فقط حالت
    تیره/روشن نوار عنوان اعمال می‌شود و رنگ‌ها بی‌اثر می‌مانند."""
    if sys.platform != "win32":
        return
    try:
        hwnd = int(widget.winId())
        dwm = ctypes.windll.dwmapi

        def _set(attr, value):
            dwm.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(ctypes.c_int(value)), 4)

        def _colorref(hex_color):
            r = int(hex_color[1:3], 16)
            g = int(hex_color[3:5], 16)
            b = int(hex_color[5:7], 16)
            return r | (g << 8) | (b << 16)

        _set(20, 1 if mode == "dark" else 0)   # DWMWA_USE_IMMERSIVE_DARK_MODE
        _set(34, _colorref(WINDOW_BG[mode]))   # DWMWA_BORDER_COLOR
        _set(35, _colorref(WINDOW_BG[mode]))   # DWMWA_CAPTION_COLOR
        _set(36, _colorref(WINDOW_FG[mode]))   # DWMWA_TEXT_COLOR
        if disable_transitions:
            # انیمیشن باز شدن ویندوز پنجره را اول کوچک و خالی نشان
            # می‌دهد و بعد به اندازهٔ نهایی می‌رساند؛ همان «یه چیزی
            # قبلش باز میشه» (ویدیوی کاربر، 3.5.3). برای دیالوگ
            # تنظیمات خاموشش می‌کنیم تا یک‌باره باز شود.
            _set(3, 1)   # DWMWA_TRANSITIONS_FORCEDISABLED
    except Exception:
        pass


def section_label(text, dark=True):
    """عنوان بخش با خط جداکننده — برای گروه‌بندی منظم دیالوگ‌ها."""
    lbl = QLabel(text)
    if dark:
        lbl.setStyleSheet(
            "font-weight: bold; font-size: 11pt; color: #d8d2c2;"
            "border-bottom: 1px solid #37362c; padding-bottom: 5px;"
        )
    else:
        lbl.setStyleSheet(
            "font-weight: bold; font-size: 11pt; color: #2b2723;"
            "border-bottom: 1px solid #cbd5e1; padding-bottom: 5px;"
        )
    return lbl


_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


def fa_number(value):
    """عدد را با ارقام فارسی نمایش می‌دهد."""
    return str(value).translate(_FA_DIGITS)


# ============================== زبان رابط کاربری ==============================

_UI_LANG = "fa"

STRINGS = {
    "fa": {
        "no_file": "هیچ فایلی انتخاب نشده است",
        "settings": "⚙️ تنظیمات",
        "settings_title": "تنظیمات",
        "settings_tab_general": "ترجمه",
        "settings_tab_connection": "اتصال",
        "settings_tab_keys": "کلید",
        "settings_tab_advanced": "پیشرفته",
        "engine_section": "موتور و مدل",
        "key_section": "کلید دسترسی",
        "service_section": "نشانی سرویس",
        "appearance_section": "ظاهر برنامه",
        "adv_connection_section": "اتصال پیشرفته",
        "data_section": "داده‌های برنامه",
        "adv_hint": "گزینه‌های کم‌کاربرد اینجاست؛ برای کار روزمره لازم نیست بازشان کنید.",
        "open_book": "انتخاب کتاب (PDF / EPUB)",
        "next_page": "◀ صفحه بعد",
        "prev_page": "صفحه قبل ▶",
        "page_label": "صفحه: {cur} / {total}",
        "translate_page": "ترجمهٔ این صفحه",
        "translate_book": "ترجمهٔ کل کتاب",
        "copy": "کپی",
        "copy_tip": "کل متن ترجمهٔ صفحهٔ فعلی را کپی می‌کند.\nفقط وقتی این صفحه ترجمه شده باشد فعال می‌شود؛ حالت خاکستری = غیرفعال.",
        "save": "ذخیره",
        "save_page_act": "ترجمهٔ صفحهٔ فعلی (TXT)…",
        "save_md_act": "کل کتاب (Markdown)…",
        "save_html_act": "کل کتاب با تصاویر (HTML)…",
        "src_lang": "🌐 زبان مبدأ:",
        "tgt_lang": "زبان مقصد:",
        "lang_en": "انگلیسی",
        "lang_fa": "فارسی",
        "lang_ar": "عربی",
        "lang_fr": "فرانسوی",
        "lang_hint": "اگر مبدأ و مقصد یکی شود، دیگری خودکار جابه‌جا می‌شود و انتخابتان در همهٔ کتاب‌ها می‌ماند.",
        "view_source": "نمایش متن مبدأ",
        "view_image": "نمایش تصویر صفحه",
        "reviewed": "✓ بازبینی شد (تأیید انسانی)",
        "reviewed_tip": "✓ وقتی ترجمهٔ این صفحه را خودتان خواندید و تأیید کردید تیک بزنید.\nدر آمار (بازبینی‌شده) و خروجی نهایی کتاب لحاظ می‌شود.",
        "ready": "آماده",
        "legacy_job_archived": "{n} ترجمهٔ ذخیره‌شده از نسخهٔ قدیمی زبان مقصد مشخصی نداشت؛ برای جلوگیری از نمایش ترجمه با زبان اشتباه، نگه‌داری شد اما برای این زبان دوباره ترجمه می‌شود.",
        "pause": "⏸ توقف",
        "resume_btn": "▶ ادامه",
        "cancel_btn": "■ لغو",
        "cancel_plain": "انصراف",
        "page_image_title": "تصویر صفحه فعلی کتاب",
        "page_text_title": "متن مبدأ صفحهٔ فعلی",
        "image_placeholder": "تصویر صفحهٔ کتاب به محض بارگذاری اینجا رندر می‌شود.",
        "source_placeholder": "متن استخراج‌شدهٔ مبدأ این صفحه اینجا نمایش داده می‌شود.",
        "output_title": "📝 ترجمه",
        "output_placeholder": "پس از شروع ترجمه، متن ترجمه‌شده در این بخش ظاهر می‌شود.",
        "preparing": "در حال آماده‌سازی…",
        "page_done": "ترجمهٔ این صفحه تمام شد ✅",
        "page_failed": "ترجمه ناتمام ماند ❌",
        "unexpected": "خطای غیرمنتظره رخ داد:\n{detail}",
        "file_error": "خطا در باز کردن فایل:\n{detail}",
        "file_error_title": "خطا در باز کردن فایل",
        "file_no_pages": "این فایل صفحه‌ای ندارد و باز نشد؛ ممکن است فایل خراب یا خالی باشد.",
        "extract_error": "خطا در استخراج متن:\n{detail}",
        "render_error": "خطا در رندر تصویری صفحه:\n{detail}",
        "no_text_page": "(این صفحه متن استخراج‌پذیری ندارد — تصویر اسکن‌شده است)",
        "click_translate": "برای ترجمهٔ این صفحه روی «ترجمهٔ این صفحه» کلیک کنید.",
        "stats": "ترجمه‌شده: {done} از {total} | بازبینی‌شده: {rev}",
        "resume_hint": "🔄 {n} صفحه قبلاً ترجمه شده — برای ادامه «ترجمهٔ کل کتاب» را بزنید.",
        "structure_ai_running": "🧩 در حال تحلیل عمیق ساختار با هوش مصنوعی…",
        "structure_ai_done": "🧩 ساختار عمیق AI ذخیره شد ✅",
        "structure_ai_failed": "⚠️ تحلیل عمیق AI ناموفق بود (در تنظیمات قابل قطع است)",
        "open_title": "انتخاب کتاب",
        "settings_applied": "⚙️ تنظیمات جدید در ادامهٔ ترجمه اعمال می‌شود",
        "lang_changed_note": "زبان رابط برنامه تغییر کرد.",
        "restart_cleared": "🗑 ذخیرهٔ قبلی حذف شد — ترجمه از اول شروع می‌شود",
        "batch_header": "📚 ترجمهٔ خودکار — صفحهٔ {a} تا {b}",
        "qc_on": " | QC: روشن",
        "batch_starting": "شروع ترجمهٔ خودکار…",
        "copied": "📋 کپی شد",
        "percent": "{n}٪",
        "page_sep": "── صفحهٔ {p} ──",
        "paused_status": "⏸ توقف — ترجمه متوقف شد (ذخیره‌شده)",
        "resumed_status": "▶ ادامهٔ ترجمه…",
        "quota_status": "⏳ سهمیه پر شد — با «ادامه» دوباره شروع کنید",
        "quota_title": "سهمیهٔ API",
        "batch_done_title": "ترجمهٔ کل کتاب",
        "batch_failed_status": "❌ ترجمه ناتمام ماند",
        "error_title": "خطا در ترجمه",
        "resume_from_missing": "ادامهٔ ترجمه از صفحهٔ ناتمام…",
        "cancelling": "در حال لغو…",
        "cancelled_status": "ترجمه لغو شد",
        "wk_chunk": "تکهٔ {i} از {n}…",
        "wk_page": "در حال ترجمهٔ صفحه…",
        "wk_page_chunk": "صفحهٔ {p} — تکهٔ {i} از {n}",
        "wk_page_working": "صفحهٔ {p} — در حال ترجمه…",
        "wk_page_streaming": "صفحهٔ {p} — در حال ترجمه… ({n} نویسه رسیده)",
        "wk_requests": "درخواست‌های این صفحه: {n}",
        "wk_qc": "صفحهٔ {p} — بازبینی و اصلاح کیفیت (QC)…",
        "wk_all_done": "همهٔ صفحات این محدوده قبلاً ترجمه شده‌اند.",
        "wk_done": "ترجمهٔ {n} صفحه با موفقیت تمام شد.",
        "wk_remaining": "\n{n} صفحه باقی مانده است.",
        "wk_cancelled": "ترجمه لغو شد — {n} صفحه در این اجرا ترجمه شد.",
        "wk_quota_suffix": "\nترجمه‌های انجام‌شده ذخیره شد؛ با دکمهٔ «ادامه» از همان‌جا ادامه دهید.",
        "save_title": "ذخیره",
        "save_error": "ذخیره‌سازی انجام نشد:\n{detail}",
        "save_first_page": "ابتدا این صفحه را ترجمه کنید.",
        "save_page_title": "ذخیرهٔ ترجمهٔ صفحه",
        "saved_msg": "ذخیره شد:\n{path}",
        "save_none": "هنوز صفحه‌ای ترجمه نشده است.",
        "save_book_title": "ذخیرهٔ کل کتاب",
        "html_title": "خروجی HTML",
        "html_busy": "حین ترجمهٔ کل کتاب در دسترس نیست (همزمانی با PDF). می‌توانید Markdown را همین حالا ذخیره کنید.",
        "export_busy": "حین ترجمه در دسترس نیست؛ بعد از پایان یا توقف ترجمه دوباره تلاش کنید.",
        "html_dir_title": "پوشهٔ خروجی کتاب HTML",
        "html_done": "کتاب کامل با تصاویر ساخته شد:\n{path}\n\nهمهٔ تصاویر داخل همین یک فایل هستند و فایل پوشهٔ جانبی ندارد؛ می‌توانید آن را به‌تنهایی جابه‌جا یا ارسال کنید.\nبرای تبدیل به PDF: فایل را در مرورگر باز کنید و Print → Save as PDF.",
        "engine_label": "موتور ترجمه:",
        "provider_gemini": "Google Gemini",
        "provider_openai": "سرور سازگار با OpenAI (لوکال/ابری)",
        "provider_anthropic": "Anthropic Claude",
        "base_label": "آدرس سرور:",
        "gemini_endpoint_label": "درگاه Gemini (اختیاری):",
        "gemini_endpoint_ph": "خالی = اتصال مستقیم به Google؛ یا آدرس درگاه Gemini-native",
        "gemini_endpoint_hint": "اگر اتصال مستقیم Google از شبکهٔ شما کار نمی‌کند، آدرس یک درگاه Gemini را اینجا وارد کنید.",
        "gemini_proxy_label": "آدرس پراکسی شبکه (اختیاری):",
        "gemini_proxy_ph": "مثلاً http://127.0.0.1:7890",
        "gemini_proxy_hint": "اگر پراکسی/VPN شما آدرس محلی دارد، اینجا وارد کنید. اگر خالی بماند، برنامه متغیر سیستم HTTPS_PROXY را استفاده می‌کند.",
        "tunnel_section": "اتصال امن",
        "tunnel_toggle": "اتصال امن خودکار",
        "tunnel_toggle_hint": "اگر هوش مصنوعی از اینترنت شما در دسترس نباشد، برنامه خودش به‌صورت امن وصل می‌شود؛ نیازی به وی‌پی‌ان ندارید.",
        "tunnel_advanced": "تنظیمات پیشرفتهٔ اتصال",
        "tunnel_mode_label": "حالت اتصال:",
        "tunnel_mode_auto": "خودکار (پیشنهادی)",
        "tunnel_mode_tunnel": "همیشه امن",
        "tunnel_mode_direct": "همیشه مستقیم (خاموش)",
        "tunnel_psiphon": "استفاده از سایفون برای خروجی خارجی",
        "tunnel_local": "تونل برای لوکال‌هاست",
        "tunnel_local_hint": "وقتی روشن است، تونل حتی با موتور لوکال هم بالا می‌ماند و سرویس‌های لوکال (مثل 9Router) از همان تونل می‌گذرند؛ نشان هم «اتصال امن» می‌شود. پیش‌فرض خاموش است.",
        "tunnel_local_router_missing": "9Router پیدا نشد؛ تونل بالا آمد ولی سرویس لوکال جابه‌جا نشد.",
        "tunnel_local_router_switched": "سرویس لوکال به تونل وصل شد.",
        "tunnel_local_router_direct": "سرویس لوکال به اتصال مستقیم برگشت.",
        "tunnel_psiphon_hint": "اگر خروجی معمول تونل برای ارائه‌دهنده مسدود باشد، از سایفون استفاده می‌شود تا آی‌پی یک کشور خارجی بگیرد.",
        "tunnel_region_label": "کشور خروجی سایفون (اختیاری):",
        "tunnel_region_ph": "مثلاً DE — خالی یعنی خودکار",
        "tunnel_reset": "بازگردانی پیش‌فرض",
        "tunnel_browser_addr_label": "نشانی اتصال امن:",
        "tunnel_browser_addr_copy": "کپی نشانی",
        "tunnel_browser_addr_copied": "نشانی کپی شد.",
        "tunnel_browser_addr_none": "—",
        "browser_profile_clear": "پاک کردن ورودهای پنجرهٔ امن",
        "browser_profile_cleared": "ورودهای پنجرهٔ امن پاک شد.",
        "browser_profile_clear_busy": "پوشهٔ ورودها پاک نشد؛ اول پنجرهٔ امن مرورگر را ببندید و دوباره تلاش کنید.",
        "browser_profile_clear_nothing": "پوشهٔ ورودها خالی است؛ چیزی برای پاک کردن نیست.",
        "browser_profile_clear_confirm": "ورودهای ذخیره‌شدهٔ پنجرهٔ امن (از جمله ورود گوگل) پاک شود؟",
        "tunnel_retry": "تلاش دوباره",
        "tunnel_status_direct": "مستقیم",
        "tunnel_status_tunnel": "اتصال امن",
        "tunnel_status_connecting": "در حال اتصال امن…",
        "tunnel_status_checking": "در حال بررسی",
        "tunnel_status_error": "اتصال امن نشد",
        "tunnel_status_offline": "آفلاین",
        "tunnel_status_tip_direct": "ترافیک بدون تونل می‌رود؛ اگر ارائه‌دهنده از شبکهٔ شما در دسترس نباشد، برنامه خودش اتصال امن را روشن می‌کند.",
        "tunnel_status_tip_tunnel": "ترافیک از راه اتصال امن (تونل) می‌رود.",
        "tunnel_status_tip_connecting": "در حال برقراری اتصال امن…",
        "tunnel_status_tip_checking": "در حال بررسی وضعیت اتصال…",
        "tunnel_status_tip_error": "اتصال امن برقرار نشد؛ با «تلاش دوباره» دوباره امتحان کنید.",
        "tunnel_status_tip_access_denied": "فایل‌های هویت اتصال امن برای این کاربر قابل دسترس نیستند؛ برنامه را ببندید و دوباره باز کنید، اگر ماند با «تلاش دوباره» امتحان کنید.",
        "tunnel_status_tip_offline": "به اینترنت وصل نیستید.",
        "tunnel_down": "تونل قطع شد؛ ترجمه متوقف شد — با «تلاش دوباره» تونل را دوباره بسازید.",
        "tunnel_recovering": "اتصال امن وسط ترجمه قطع شد؛ خودش در حال برگشتن است و ترجمهٔ همین صفحه ادامه پیدا می‌کند…",
        "cursor_restart_title": "نشانگر موس",
        "cursor_restart_body": "نشانگر موس درست نشد. لطفاً برنامه را ببندید و دوباره باز کنید.",
        "tunnel_last_check": "آخرین بررسی: {time}",
        "tunnel_fallback_notice": "اتصال امن برقرار نشد؛ با اتصال مستقیم ادامه می‌دهیم.",
        "api_label": "کلید:",
        "show_key": "نمایش",
        "model_label": "مدل:",
        "key_ph_gemini": "کلید Google AI Studio",
        "key_ph_local": "کلید (برای سرور لوکال معمولاً دلخواه است)",
        "key_ph_anthropic": "کلید Anthropic (sk-ant-...)",
        "get_key_gemini": "دریافت کلید گوگل",
        "get_key_anthropic": "دریافت کلید کلاد",
        "get_key_custom": "دریافت کلید",
        "get_key_hint": "صفحهٔ ساخت کلید در مرورگر، از راه اتصال امن همین برنامه باز می‌شود؛ بعد کلید را اینجا بچسبانید.",
        "get_key_connecting": "در حال برقراری اتصال امن…",
        "get_key_trying": "تلاش {i} از {n}: {label} جواب نداد؛ تلاش بعدی…",
        "get_key_cancel": "لغو اتصال",
        "get_key_cancelling": "در حال لغو اتصال…",
        "get_key_cancelled": "اتصال لغو شد.",
        "get_key_closing_wait": "اتصال در حال پایان است؛ پنجره بعد از آن بسته می‌شود…",
        "get_key_bad_proxy": "نشانی دستی اتصال درست نیست؛ آن را بررسی کنید.",
        "get_key_tunnel_off": "اتصال امن خاموش است. برای باز کردن صفحه از راه امن، اول آن را روشن کنید.",
        "get_key_enable_tunnel": "روشن کردن اتصال امن",
        "get_key_tunnel_failed": "اتصال امن برقرار نشد. می‌توانید صفحه را بدون اتصال امن باز کنید یا بعداً دوباره تلاش کنید.",
        "get_key_open_direct": "باز کردن بدون اتصال امن",
        "get_key_browser_unknown": "مرورگر شما شناخته نشد. نشانی زیر را در تنظیمات شبکهٔ مرورگرتان وارد کنید.",
        "get_key_firefox": "فایرفاکس نشانی را خودش نمی‌گیرد. نشانی زیر را در تنظیمات شبکهٔ فایرفاکس وارد کنید: تنظیمات ← عمومی ← تنظیمات شبکه.",
        "get_key_opened": "صفحهٔ ساخت کلید در مرورگر باز شد؛ کلید را اینجا بچسبانید.",
        "get_key_browser_stale": "پنجرهٔ قبلی صفحهٔ کلید هنوز باز است و اتصالش قدیمی است؛ آن پنجره را ببندید و دوباره روی دریافت کلید بزنید تا صفحه از اتصال امن تازه باز شود.",
        "get_key_bad_url": "نشانی صفحهٔ دریافت کلید درست نیست؛ نشانی باید با https شروع شود.",
        "get_key_launch_failed": "مرورگر باز نشد؛ دوباره تلاش کنید.",
        "key_page_url_label": "نشانی صفحهٔ دریافت کلید:",
        "key_page_url_ph": "مثلاً https://example.com/keys",
        "key_page_url_hint": "نشانی صفحه‌ای که کلید را از آن می‌گیرید؛ یک بار وارد کنید تا دکمهٔ «دریافت کلید» آن را باز کند.",
        "model_ph_openai": "خالی بگذارید تا برنامه از سرور مدل پیدا کند؛ مثلاً qwen2.5:14b",
        "model_ph_gemini": "gemini-4-hydrogen",
        "model_ph_anthropic": "claude-sonnet-5-5",
        "encrypt_note": "کلید شما رمزنگاری‌شده ذخیره می‌شود. تنظیمات و ترجمه‌های شما فقط در این پوشهٔ رایانهٔ شماست:",
        "open_folder": "باز کردن پوشه",
        "open_folder_tip": "پوشهٔ ذخیرهٔ تنظیمات، کلید رمزنگاری‌شده و ترجمه‌های شما را در ویندوز باز می‌کند.",
        "theme_label": "تم برنامه:",
        "theme_system": "سیستم (خودکار)",
        "theme_dark": "دارک",
        "theme_light": "لایت",
        "ui_lang_label": "زبان برنامه:",
        "ui_lang_hint": "زبان رابط پس از ذخیره فوراً اعمال می‌شود.",
        "local_hint": "سرور لوکال: مدل پیشنهادی qwen2.5:14b یا قوی‌تر است. در Ollama پنجرهٔ کانتکست پیش‌فرض کوچک است؛ برای کتاب‌های طولانی num_ctx را بالا ببرید (مثلاً 16384) وگرنه پاسخ‌ها نصفه قطع می‌شوند.",
        "anthropic_base_label": "آدرس سرور Anthropic:",
        "anthropic_base_mode_label": "سرور Anthropic:",
        "anthropic_base_default": "Anthropic (پیش‌فرض)",
        "anthropic_base_custom": "آدرس دلخواه",
        "anthropic_base_ph": "https://api.anthropic.com",
        "anthropic_hint": "Claude یک سرویس پولی است؛ ترجمهٔ کتاب کامل با آن هزینهٔ واقعی دارد. پیش از شروع ترجمهٔ طولانی، برآورد هزینه نشان داده می‌شود. اگر نمی‌خواهید مستقیم به Anthropic وصل شوید، آدرس سرور را روی یک درگاه سازگار با Anthropic بگذارید.",
        "anthropic_cost_title": "برآورد هزینهٔ Claude",
        "anthropic_cost_body": "ترجمهٔ صفحات {a} تا {b} با مدل {model} حدود {tokens} توکن ({in_tokens} ورودی و {out_tokens} خروجی) و حدود ${usd} هزینه دارد.{unknown}\n\nاین برآورد تقریبی است؛ هزینهٔ واقعی به مصرف واقعی بستگی دارد. ادامه می‌دهید؟",
        "anthropic_cost_unknown": "\nمدل در جدول قیمت‌ها نیست؛ برآورد با نرخ Sonnet انجام شد.",
        "structure_section": "ساختار کتاب و تمپلیت",
        "quality_section": "کیفیت ترجمه",
        "quality_label": "حالت کیفیت:",
        "quality_max": "حداکثری — استخراج ساخت‌یافته + واژه‌نامه + بازبینی هدفمند (پیش‌فرض)",
        "quality_fast": "سریع — تک‌گذر (سریع‌تر، سهمیهٔ کمتر)",
        "quality_hint": "حالت حداکثری با همان مدل فعلی کار می‌کند و مدل گران‌تر نمی‌خواهد: اول راستی‌آزمایی قطعی و ارزان انجام می‌شود و فقط پاراگراف‌های مشکوک با پرامپت فشرده بازبینی می‌شوند؛ صفحهٔ تمیز درخواست دوم ندارد. واژه‌نامه و ساختار کتاب یک بار ساخته و کش می‌شوند.",
        "gemini_fallback_chk": "اگر مدل پیش‌فرض جمینای شلوغ بود، با مدل جایگزین ادامه بده (همیشه به شما گزارش می‌شود)",
        "quality_max_on": " | کیفیت حداکثری",
        "quality_fast_on": " | کیفیت سریع",
        "upd_section": "هسته‌های متصل و آپدیت آن‌ها",
        "upd_aether": "هستهٔ اتر (Aether)",
        "upd_psiphon": "لیست سرورهای سایفون",
        "upd_current": "نسخهٔ فعلی: {v}",
        "upd_latest": "آخرین نسخه: {v}",
        "upd_entries": "{n} سرور",
        "upd_check": "بررسی آپدیت",
        "upd_update": "آپدیت",
        "upd_up_to_date": "به‌روز است",
        "upd_available": "آپدیت موجود است",
        "upd_checking": "در حال بررسی…",
        "upd_updating": "در حال آپدیت…",
        "upd_done": "آپدیت انجام شد",
        "upd_stage_checking": "در حال بررسی آخرین نسخه…",
        "upd_stage_downloading": "در حال دانلود…",
        "upd_stage_verifying": "در حال بررسی درستی فایل…",
        "upd_stage_installing": "در حال نصب…",
        "upd_stage_health": "در حال تست سلامت…",
        "upd_failed": "آپدیت انجام نشد: {detail}",
        "upd_disruption_title": "اختلال در آپدیت هسته",
        "upd_disruption": "آپدیت هسته باعث اختلال در برنامه شد و نسخهٔ قبلی برگردانده شد. لطفاً آخرین نسخهٔ برنامه را دانلود و نصب کنید.",
        "upd_failure_banner": "آپدیت قبلی هسته با اختلال روبه‌رو شد و نسخهٔ قبلی برگشت. لطفاً آخرین نسخهٔ برنامه را دانلود و نصب کنید.",
        "struct_auto": "تحلیل خودکار ساختار هنگام باز شدن فایل (محلی و رایگان)",
        "struct_ai": "تشخیص عمیق ساختار با هوش مصنوعی (۱ درخواست برای هر فایل)",
        "struct_editor": "نمایش ویرایشگر تمپلیت (ویرایش دستی سرفصل‌ها و برچسب‌ها)",
        "headings_label": "سرفصل‌ها (هر خط یک مورد):",
        "headings_ph": "مثلاً: فصل اول: مقدمه / Chapter 1: Introduction",
        "labels_label": "برچسب‌های تکرارشونده (هر خط یک مورد):",
        "labels_ph": "مثلاً: بیشتر بدانید / فعالیت کنید / تمرین کنید / Key Terms",
        "editor_hint_job": "این فهرست‌ها در پرامپت ترجمه استفاده می‌شوند تا هر سرفصل/برچسبِ تکرارشوندهٔ همین کتاب همیشه یک‌جور ترجمه شود. پس از باز کردن فایل به‌صورت خودکار پر می‌شوند (رایگان و محلی)؛ اینجا می‌توانید اصلاح یا افزایششان کنید و با «ذخیرهٔ تنظیمات» برای همین فایل ثبت کنید.",
        "editor_hint_nojob": "این فهرست‌ها بعد از باز کردن یک فایل به‌صورت خودکار تحلیل و پر می‌شوند (رایگان و محلی). برای ویرایش دستی، ابتدا فایلی باز کنید.",
        "testing": "در حال تست اتصال…",
        "testing_elapsed": "در حال تست اتصال… ({n} ثانیه از {m} ثانیه)",
        "test_btn": "تست اتصال",
        "test_cancel_btn": "لغو تست",
        "test_cancelled": "تست اتصال لغو شد.",
        "test_failed_simple": "تست اتصال انجام نشد؛ اتصال و تنظیمات را بررسی کنید و کمی بعد دوباره امتحان کنید.",
        "test_timeout": "تست اتصال در {n} ثانیه تمام نشد؛ اتصال یا تونل پاسخ نمی‌دهد. دوباره امتحان کنید.",
        "test_busy": "اتصال امن هنوز در حال بررسی است؛ کمی صبر کنید و دوباره تست کنید.",
        "save_btn": "ذخیره",
        "reset_settings_btn": "بازنشانی به تنظیمات پیش‌فرض",
        "reset_settings_title": "بازنشانی تنظیمات",
        "reset_settings_confirm": "همهٔ تنظیمات به حالت پیش‌فرض برگردد؟\n\nکلیدهای API، آدرس‌های سرور و پروفایل موتورها حفظ می‌شوند. تم و زبان هم به پیش‌فرض برمی‌گردند و مدل Gemini روی gemini-4-hydrogen می‌نشیند.",
        "reset_settings_done": "تنظیمات به پیش‌فرض برگشت؛ کلیدها و آدرس‌های سرور حفظ شدند.",
        "batch_title": "ترجمهٔ خودکار کل کتاب",
        "range_section": "۱. محدودهٔ ترجمه",
        "all_pages": "کل کتاب ({n} صفحه) — فقط صفحات ترجمه‌نشده ترجمه می‌شوند ({m} صفحه)",
        "range_radio": "محدودهٔ خاصی از صفحات",
        "from_page": "از صفحهٔ:",
        "to_page": "تا صفحهٔ:",
        "resume_text": "{n} صفحه قبلاً ترجمه و ذخیره شده است — انتخاب کنید:",
        "keep_radio": "ادامه از اولین صفحهٔ ناتمام (ذخیرهٔ قبلی حفظ می‌شود — سریع‌تر)",
        "restart_radio": "شروع از اول (ذخیرهٔ قبلی حذف می‌شود و از نو ترجمه می‌شود)",
        "options_section": "۲. گزینه‌ها",
        "structure_chk": "تحلیل ساختار کتاب و Template اختصاصی آن (محلی و رایگان)",
        "qc_chk": "بازبینی و اصلاح خودکار ترجمه (QC loop) — پیشنهادی؛ هزینهٔ API دو برابر",
        "delay_label": "تاخیر بین درخواست‌ها:",
        "delay_suffix": " ثانیه",
        "estimate": "صفحات این اجرا: {count} | ترجمه‌نشده: {remaining}",
        "start_btn": "▶ شروع ترجمه",
    },
    "en": {
        "no_file": "No file selected",
        "settings": "⚙️ Settings",
        "settings_title": "Settings",
        "settings_tab_general": "Translation",
        "settings_tab_connection": "Connection",
        "settings_tab_keys": "Key",
        "settings_tab_advanced": "Advanced",
        "engine_section": "Engine & model",
        "key_section": "Access key",
        "service_section": "Service address",
        "appearance_section": "Appearance",
        "adv_connection_section": "Advanced connection",
        "data_section": "App data",
        "adv_hint": "Rarely used options live here; you do not need them for everyday work.",
        "open_book": "Open book (PDF / EPUB)",
        "next_page": "Next page ▶",
        "prev_page": "◀ Previous page",
        "page_label": "Page: {cur} / {total}",
        "translate_page": "Translate this page",
        "translate_book": "Translate whole book",
        "copy": "Copy",
        "copy_tip": "Copies the full translation of the current page.\nIt is enabled only when this page is translated; grey = disabled.",
        "save": "Save",
        "save_page_act": "Current page translation (TXT)…",
        "save_md_act": "Whole book (Markdown)…",
        "save_html_act": "Whole book with images (HTML)…",
        "src_lang": "🌐 Source language:",
        "tgt_lang": "Target language:",
        "lang_en": "English",
        "lang_fa": "Persian",
        "lang_ar": "Arabic",
        "lang_fr": "French",
        "lang_hint": "If source and target collide, the other one swaps automatically; your choice persists across all books.",
        "view_source": "Show source text",
        "view_image": "Show page image",
        "reviewed": "✓ Reviewed (human-approved)",
        "reviewed_tip": "✓ Tick this once you have read and approved this page's translation yourself.\nIt counts in the stats (reviewed) and in the final book output.",
        "ready": "Ready",
        "legacy_job_archived": "{n} saved page translations from an older version had no target-language metadata. They were preserved, but this language will be translated again to prevent mixing languages.",
        "pause": "⏸ Pause",
        "resume_btn": "▶ Resume",
        "cancel_btn": "■ Cancel",
        "cancel_plain": "Cancel",
        "page_image_title": "Current page image",
        "page_text_title": "Current page source text",
        "image_placeholder": "The page image will be rendered here once a book is loaded.",
        "source_placeholder": "The extracted source text of this page will appear here.",
        "output_title": "📝 Translation",
        "output_placeholder": "The translation will appear here once translation starts.",
        "preparing": "Preparing…",
        "page_done": "This page is translated ✅",
        "page_failed": "Translation stopped ❌",
        "unexpected": "Unexpected error:\n{detail}",
        "file_error": "Error opening the file:\n{detail}",
        "file_error_title": "Error opening file",
        "file_no_pages": "This file has no pages and was not opened; it may be corrupt or empty.",
        "extract_error": "Error extracting text:\n{detail}",
        "render_error": "Error rendering the page image:\n{detail}",
        "no_text_page": "(This page has no extractable text — it is a scanned image)",
        "click_translate": "Click “Translate this page” to translate this page.",
        "stats": "Translated: {done} of {total} | Reviewed: {rev}",
        "resume_hint": "🔄 {n} pages already translated — press “Translate whole book” to continue.",
        "structure_ai_running": "🧩 Running deep AI structure analysis…",
        "structure_ai_done": "🧩 Deep AI structure saved ✅",
        "structure_ai_failed": "⚠️ Deep AI structure analysis failed (can be turned off in Settings)",
        "open_title": "Open book",
        "settings_applied": "⚙️ New settings will apply to the rest of the translation",
        "lang_changed_note": "App interface language changed.",
        "restart_cleared": "🗑 Previous progress cleared — translation restarts from the beginning",
        "batch_header": "📚 Auto translation — pages {a} to {b}",
        "qc_on": " | QC: on",
        "batch_starting": "Starting auto translation…",
        "copied": "📋 Copied",
        "percent": "{n}%",
        "page_sep": "── Page {p} ──",
        "paused_status": "⏸ Paused — translation stopped (saved)",
        "resumed_status": "▶ Resuming translation…",
        "quota_status": "⏳ Quota exhausted — press “Resume” to continue",
        "quota_title": "API quota",
        "batch_done_title": "Whole-book translation",
        "batch_failed_status": "❌ Translation stopped",
        "error_title": "Translation error",
        "resume_from_missing": "Resuming from the unfinished page…",
        "cancelling": "Cancelling…",
        "cancelled_status": "Translation cancelled",
        "wk_chunk": "Chunk {i} of {n}…",
        "wk_page": "Translating page…",
        "wk_page_chunk": "Page {p} — chunk {i} of {n}",
        "wk_page_working": "Page {p} — translating…",
        "wk_page_streaming": "Page {p} — translating… ({n} chars received)",
        "wk_requests": "Requests for this page: {n}",
        "wk_qc": "Page {p} — quality review (QC)…",
        "wk_all_done": "All pages in this range are already translated.",
        "wk_done": "Translated {n} pages successfully.",
        "wk_remaining": "\n{n} pages remaining.",
        "wk_cancelled": "Translation cancelled — {n} pages were translated in this run.",
        "wk_quota_suffix": "\nCompleted translations were saved; press “Resume” to continue from the same place.",
        "save_title": "Save",
        "save_error": "Saving failed:\n{detail}",
        "save_first_page": "Translate this page first.",
        "save_page_title": "Save page translation",
        "saved_msg": "Saved:\n{path}",
        "save_none": "No page has been translated yet.",
        "save_book_title": "Save whole book",
        "html_title": "HTML export",
        "html_busy": "Not available during whole-book translation (concurrent PDF access). You can save Markdown right now.",
        "export_busy": "Not available while translating; try again after it finishes or is paused.",
        "html_dir_title": "HTML book output folder",
        "html_done": "Full book with images created:\n{path}\n\nAll images are embedded in this single file — there is no side folder, so you can move or send the file on its own.\nTo make a PDF: open the file in a browser and use Print → Save as PDF.",
        "engine_label": "Translation engine:",
        "provider_gemini": "Google Gemini",
        "provider_openai": "OpenAI-compatible server (local/cloud)",
        "provider_anthropic": "Anthropic Claude",
        "base_label": "Server address:",
        "gemini_endpoint_label": "Gemini gateway (optional):",
        "gemini_endpoint_ph": "Blank = direct Google connection; or enter a Gemini-native gateway URL",
        "gemini_endpoint_hint": "If direct Google access fails on your network, enter a Gemini gateway URL here.",
        "gemini_proxy_label": "Network proxy URL (optional):",
        "gemini_proxy_ph": "e.g. http://127.0.0.1:7890",
        "gemini_proxy_hint": "If your proxy/VPN exposes a local address, enter it here. If blank, the app uses the system HTTPS_PROXY variable.",
        "tunnel_section": "Secure connection",
        "tunnel_toggle": "Automatic secure connection",
        "tunnel_toggle_hint": "If the AI is unreachable from your connection, the app connects securely by itself — no VPN needed.",
        "tunnel_advanced": "Advanced connection settings",
        "tunnel_mode_label": "Connection mode:",
        "tunnel_mode_auto": "Automatic (recommended)",
        "tunnel_mode_tunnel": "Always secure",
        "tunnel_mode_direct": "Always direct (off)",
        "tunnel_psiphon": "Use Psiphon for a foreign exit",
        "tunnel_local": "Tunnel for localhost",
        "tunnel_local_hint": "When on, the tunnel stays up even with a local engine, and local services (like 9Router) go through it; the pill shows a secure connection too. Off by default.",
        "tunnel_local_router_missing": "9Router was not found; the tunnel is up but no local service was switched.",
        "tunnel_local_router_switched": "Local service switched to the tunnel.",
        "tunnel_local_router_direct": "Local service is back on a direct connection.",
        "tunnel_psiphon_hint": "If the tunnel's usual exit is blocked for the provider, Psiphon is used to get an exit IP from another country.",
        "tunnel_region_label": "Psiphon exit country (optional):",
        "tunnel_region_ph": "e.g. DE — blank means automatic",
        "tunnel_reset": "Restore defaults",
        "tunnel_retry": "Retry",
        "tunnel_status_direct": "Direct",
        "tunnel_status_tunnel": "Secure connection",
        "tunnel_status_connecting": "Establishing a secure connection…",
        "tunnel_status_checking": "Checking…",
        "tunnel_status_error": "Secure connection failed",
        "tunnel_status_offline": "Offline",
        "tunnel_status_tip_direct": "Traffic goes direct; if the provider is unreachable from your network, the app turns the secure connection on by itself.",
        "tunnel_status_tip_tunnel": "Traffic goes through the secure connection (tunnel).",
        "tunnel_status_tip_connecting": "Establishing the secure connection…",
        "tunnel_status_tip_checking": "Checking the connection status…",
        "tunnel_status_tip_error": "The secure connection failed; press Retry to try again.",
        "tunnel_status_tip_access_denied": "The secure-connection identity files are not accessible to this user; close and reopen the app, then press Retry if it persists.",
        "tunnel_status_tip_offline": "You are offline.",
        "tunnel_down": "The tunnel went down; translation stopped — press Retry to rebuild the tunnel.",
        "tunnel_recovering": "The secure connection dropped during translation; it is rebuilding itself and this page will continue…",
        "cursor_restart_title": "Mouse cursor",
        "cursor_restart_body": "The mouse cursor did not recover. Please close the app and open it again.",
        "tunnel_last_check": "Last check: {time}",
        "tunnel_fallback_notice": "Secure connection failed; continuing directly.",
        "tunnel_browser_addr_label": "Secure connection address:",
        "tunnel_browser_addr_copy": "Copy address",
        "tunnel_browser_addr_copied": "Address copied.",
        "tunnel_browser_addr_none": "—",
        "browser_profile_clear": "Clear secure-window sign-ins",
        "browser_profile_cleared": "Secure-window sign-ins cleared.",
        "browser_profile_clear_busy": "Could not clear the sign-ins; close the secure browser window first and try again.",
        "browser_profile_clear_nothing": "The sign-ins folder is empty; there is nothing to clear.",
        "browser_profile_clear_confirm": "Clear the secure window’s saved sign-ins (including your Google sign-in)?",
        "api_label": "Key:",
        "show_key": "Show",
        "model_label": "Model:",
        "key_ph_gemini": "Google AI Studio key",
        "key_ph_local": "Key (for local servers, usually arbitrary)",
        "key_ph_anthropic": "Anthropic API key (sk-ant-...)",
        "get_key_gemini": "Get Google key",
        "get_key_anthropic": "Get Claude key",
        "get_key_custom": "Get key",
        "get_key_hint": "The key page opens in your browser through this app’s secure connection; then paste the key here.",
        "get_key_connecting": "Establishing the secure connection…",
        "get_key_trying": "Attempt {i} of {n}: {label} did not answer; trying the next one…",
        "get_key_cancel": "Cancel connection",
        "get_key_cancelling": "Cancelling the connection…",
        "get_key_cancelled": "Connection cancelled.",
        "get_key_closing_wait": "The connection is finishing; the window will close after that…",
        "get_key_bad_proxy": "The manual connection address is not valid; check it.",
        "get_key_tunnel_off": "The secure connection is off. Turn it on first to open the page securely.",
        "get_key_enable_tunnel": "Turn on secure connection",
        "get_key_tunnel_failed": "The secure connection could not be established. You can open the page without it or try again later.",
        "get_key_open_direct": "Open without secure connection",
        "get_key_browser_unknown": "Your browser was not recognised. Enter the address below in your browser’s network settings.",
        "get_key_firefox": "Firefox cannot take the address itself. Enter the address below in Firefox’s network settings: Settings → General → Network Settings.",
        "get_key_opened": "The key page opened in your browser; paste the key here.",
        "get_key_browser_stale": "The previous key-page window is still open with an old connection; close that window and click Get key again so the page opens through the fresh secure connection.",
        "get_key_bad_url": "The key page address is not valid; it must start with https.",
        "get_key_launch_failed": "The browser did not open; try again.",
        "key_page_url_label": "Key page address:",
        "key_page_url_ph": "e.g. https://example.com/keys",
        "key_page_url_hint": "The address of the page where you get your key; enter it once so the “Get key” button can open it.",
        "model_ph_openai": "Leave blank to discover a server model; e.g. qwen2.5:14b",
        "model_ph_gemini": "gemini-4-hydrogen",
        "model_ph_anthropic": "claude-sonnet-5-5",
        "encrypt_note": "Your key is stored encrypted. Your settings and translations live only in this folder on your computer:",
        "open_folder": "Open folder",
        "open_folder_tip": "Opens the folder holding your settings, encrypted key and translations in Windows Explorer.",
        "theme_label": "App theme:",
        "theme_system": "System (auto)",
        "theme_dark": "Dark",
        "theme_light": "Light",
        "ui_lang_label": "App language:",
        "ui_lang_hint": "The interface language takes effect as soon as you save.",
        "local_hint": "Local server: a recommended model is qwen2.5:14b or stronger. Ollama's default context window is small; for long books raise num_ctx (e.g. 16384) or replies will be cut off.",
        "anthropic_base_label": "Anthropic server address:",
        "anthropic_base_mode_label": "Anthropic server:",
        "anthropic_base_default": "Anthropic (default)",
        "anthropic_base_custom": "Custom Base URL",
        "anthropic_base_ph": "https://api.anthropic.com",
        "anthropic_hint": "Claude is a paid API; translating a whole book with it costs real money. A cost estimate is shown before a long translation starts. If you do not want to reach Anthropic directly, point the Base URL at an Anthropic-compatible gateway.",
        "anthropic_cost_title": "Claude cost estimate",
        "anthropic_cost_body": "Translating pages {a} to {b} with model {model} will use about {tokens} tokens ({in_tokens} in, {out_tokens} out) and cost about ${usd}.{unknown}\n\nThis is a rough estimate; the real cost depends on actual usage. Continue?",
        "anthropic_cost_unknown": "\nThe model is not in the price table; the estimate uses Sonnet rates.",
        "structure_section": "Book structure & template",
        "quality_section": "Translation quality",
        "quality_label": "Quality mode:",
        "quality_max": "Maximum — structured extraction + glossary + targeted review (default)",
        "quality_fast": "Fast — single pass (quicker, less quota)",
        "quality_hint": "Maximum mode uses your current model — no pricier model: cheap deterministic verification runs first and only suspicious paragraphs get a compact review prompt; a clean page needs no second request. The book glossary/structure is built once and cached.",
        "gemini_fallback_chk": "If the default Gemini model is busy, continue with a fallback model (always reported to you)",
        "quality_max_on": " | maximum quality",
        "quality_fast_on": " | fast quality",
        "upd_section": "Attached cores & updates",
        "upd_aether": "Aether core",
        "upd_psiphon": "Psiphon server list",
        "upd_current": "Current: {v}",
        "upd_latest": "Latest: {v}",
        "upd_entries": "{n} servers",
        "upd_check": "Check for updates",
        "upd_update": "Update",
        "upd_up_to_date": "Up to date",
        "upd_available": "Update available",
        "upd_checking": "Checking…",
        "upd_updating": "Updating…",
        "upd_done": "Update complete",
        "upd_stage_checking": "Checking for the latest version…",
        "upd_stage_downloading": "Downloading…",
        "upd_stage_verifying": "Verifying the download…",
        "upd_stage_installing": "Installing…",
        "upd_stage_health": "Running health check…",
        "upd_failed": "Update failed: {detail}",
        "upd_disruption_title": "Core update disruption",
        "upd_disruption": "Updating the core disrupted the program and the previous version was restored. Please download and install the latest version of the program.",
        "upd_failure_banner": "A previous core update was disrupted and the previous version was restored. Please download and install the latest version of the program.",
        "struct_auto": "Automatic structure analysis when a file opens (local & free)",
        "struct_ai": "Deep structure detection with AI (1 request per file)",
        "struct_editor": "Show template editor (manual heading/label editing)",
        "headings_label": "Headings (one per line):",
        "headings_ph": "e.g. Chapter 1: Introduction",
        "labels_label": "Repeated labels (one per line):",
        "labels_ph": "e.g. Key Terms / Did you know",
        "editor_hint_job": "These lists are used in the translation prompt so every repeated heading/label in this book is always translated the same way. They are filled automatically after opening a file (free & local); you can edit or extend them here and press “Save settings” to store them for this file.",
        "editor_hint_nojob": "These lists are analysed and filled automatically after you open a file (free & local). To edit them manually, open a file first.",
        "testing": "Testing connection…",
        "testing_elapsed": "Testing connection… ({n}s of {m}s)",
        "test_btn": "Test connection",
        "test_cancel_btn": "Cancel test",
        "test_cancelled": "Connection test cancelled.",
        "test_failed_simple": "The connection test could not be completed; check the connection and settings, then try again in a little while.",
        "test_timeout": "The connection test did not finish within {n} seconds; the connection or tunnel is not responding. Try again.",
        "test_busy": "The secure connection is still being checked; wait a moment and test again.",
        "save_btn": "Save",
        "reset_settings_btn": "Reset to default settings",
        "reset_settings_title": "Reset settings",
        "reset_settings_confirm": "Reset every setting to its default?\n\nAPI keys, server addresses and engine profiles are kept. Theme and language also return to their defaults, and the Gemini model is set to gemini-4-hydrogen.",
        "reset_settings_done": "Settings were reset to defaults; keys and server addresses were kept.",
        "batch_title": "Whole-book auto translation",
        "range_section": "1. Translation range",
        "all_pages": "Whole book ({n} pages) — only untranslated pages will be translated ({m} left)",
        "range_radio": "A specific page range",
        "from_page": "From page:",
        "to_page": "To page:",
        "resume_text": "{n} pages are already translated and saved — choose:",
        "keep_radio": "Continue from the first unfinished page (previous progress kept — faster)",
        "restart_radio": "Restart from the beginning (saved progress deleted, range translated again)",
        "options_section": "2. Options",
        "structure_chk": "Book structure analysis & its custom Template (local & free)",
        "qc_chk": "Automatic review & correction (QC loop) — recommended; doubles API cost",
        "delay_label": "Delay between requests:",
        "delay_suffix": " s",
        "estimate": "Pages in this run: {count} | Untranslated: {remaining}",
        "start_btn": "▶ Start translation",
    },
    "ar": {
        'adv_connection_section': 'الاتصال المتقدم',
        'adv_hint': 'الخيارات قليلة الاستخدام موجودة هنا؛ لا تحتاجها في العمل اليومي.',
        'all_pages': 'الكتاب كاملاً ({n} صفحة) — ستُترجم الصفحات غير المترجمة فقط (تبقى {m})',
        'anthropic_base_custom': 'عنوان أساسي مخصص',
        'anthropic_base_default': 'Anthropic (الافتراضي)',
        'anthropic_base_label': 'عنوان خادم Anthropic:',
        'anthropic_base_mode_label': 'خادم Anthropic:',
        'anthropic_base_ph': 'https://api.anthropic.com',
        'anthropic_cost_body': 'ترجمة الصفحات {a} إلى {b} بالنموذج {model} ستستخدم نحو {tokens} رمزاً ({in_tokens} إدخال، {out_tokens} إخراج) وتكلف نحو ${usd}.{unknown}\n\nهذا تقدير تقريبي؛ التكلفة الحقيقية تعتمد على الاستخدام الفعلي. متابعة؟',
        'anthropic_cost_title': 'تقدير تكلفة Claude',
        'anthropic_cost_unknown': '\nالنموذج غير موجود في جدول الأسعار؛ يستخدم التقدير أسعار Sonnet.',
        'anthropic_hint': 'Claude واجهة مدفوعة؛ ترجمة كتاب كامل به تكلف مالاً حقيقياً. يظهر تقدير للتكلفة قبل بدء ترجمة طويلة. وإذا لم ترد الوصول إلى Anthropic مباشرة، وجّه العنوان الأساسي إلى بوابة متوافقة مع Anthropic.',
        'api_label': 'المفتاح:',
        'appearance_section': 'مظهر التطبيق',
        'base_label': 'عنوان الخادم:',
        'batch_done_title': 'ترجمة الكتاب كاملاً',
        'batch_failed_status': '❌ توقفت الترجمة',
        'batch_header': '📚 ترجمة تلقائية — الصفحات {a} إلى {b}',
        'batch_starting': 'جارٍ بدء الترجمة التلقائية…',
        'batch_title': 'الترجمة التلقائية للكتاب كاملاً',
        'browser_profile_clear': 'مسح تسجيلات دخول النافذة الآمنة',
        'browser_profile_clear_busy': 'تعذر مسح تسجيلات الدخول؛ أغلق نافذة المتصفح الآمن أولاً ثم حاول من جديد.',
        'browser_profile_clear_confirm': 'مسح تسجيلات الدخول المحفوظة في النافذة الآمنة (بما فيها تسجيل دخول Google)؟',
        'browser_profile_clear_nothing': 'مجلد تسجيلات الدخول فارغ؛ لا شيء لمسحه.',
        'browser_profile_cleared': 'مُسحت تسجيلات دخول النافذة الآمنة.',
        'cancel_btn': '■ إلغاء',
        'cancel_plain': 'إلغاء',
        'cancelled_status': 'أُلغيت الترجمة',
        'cancelling': 'جارٍ الإلغاء…',
        'click_translate': 'انقر «ترجمة هذه الصفحة» لترجمة هذه الصفحة.',
        'copied': '📋 تم النسخ',
        'copy': 'نسخ',
        'copy_tip': 'ينسخ ترجمة الصفحة الحالية كاملة.\nيُفعَّل فقط عندما تكون هذه الصفحة مترجمة؛ الرمادي يعني معطّلاً.',
        'data_section': 'بيانات التطبيق',
        'delay_label': 'التأخير بين الطلبات:',
        'delay_suffix': ' ثانية',
        'editor_hint_job': 'تُستخدم هذه القوائم في مطالبة الترجمة ليُترجم كل عنوان/ملصق متكرر في هذا الكتاب دائماً بالطريقة نفسها. تُملأ تلقائياً بعد فتح ملف (مجاني ومحلي)؛ يمكنك تحريرها أو توسيعها هنا ثم الضغط على «حفظ الإعدادات» لتخزينها لهذا الملف.',
        'editor_hint_nojob': 'تُحلَّل هذه القوائم وتُملأ تلقائياً بعد فتح ملف (مجاني ومحلي). لتحريرها يدوياً، افتح ملفاً أولاً.',
        'encrypt_note': 'مفتاحك محفوظ مشفراً. إعداداتك وترجماتك تعيش فقط في هذا المجلد على حاسوبك:',
        'engine_label': 'محرك الترجمة:',
        'engine_section': 'المحرك والنموذج',
        'error_title': 'خطأ في الترجمة',
        'estimate': 'صفحات هذه الجولة: {count} | غير المترجمة: {remaining}',
        'export_busy': 'غير متاح أثناء الترجمة؛ حاول بعد انتهائها أو إيقافها مؤقتاً.',
        'extract_error': 'خطأ في استخراج النص:\n{detail}',
        'file_error': 'خطأ في فتح الملف:\n{detail}',
        'file_error_title': 'خطأ في فتح الملف',
        'file_no_pages': 'هذا الملف بلا صفحات ولم يُفتح؛ ربما تالف أو فارغ.',
        'from_page': 'من الصفحة:',
        'gemini_endpoint_hint': 'إذا فشل الوصول المباشر إلى Google على شبكتك، أدخل عنوان بوابة Gemini هنا.',
        'gemini_endpoint_label': 'بوابة Gemini (اختياري):',
        'gemini_endpoint_ph': 'فارغ = اتصال مباشر بـ Google؛ أو أدخل عنوان بوابة Gemini',
        'gemini_fallback_chk': 'إذا كان نموذج Gemini الافتراضي مشغولاً، المتابعة بنموذج بديل (يُبلَّغ لك دائماً)',
        'gemini_proxy_hint': 'إذا كان للوكيل/VPN لديك عنوان محلي، أدخله هنا. وإذا تُرك فارغاً يستخدم التطبيق متغير HTTPS_PROXY في النظام.',
        'gemini_proxy_label': 'عنوان وكيل الشبكة (اختياري):',
        'gemini_proxy_ph': 'مثال: http://127.0.0.1:7890',
        'get_key_anthropic': 'الحصول على مفتاح Claude',
        'get_key_bad_proxy': 'عنوان الاتصال اليدوي غير صالح؛ تحقق منه.',
        'get_key_bad_url': 'عنوان صفحة المفتاح غير صالح؛ يجب أن يبدأ بـ https.',
        'get_key_browser_stale': 'نافذة صفحة المفتاح السابقة ما تزال مفتوحة باتصال قديم؛ أغلق تلك النافذة وانقر الحصول على المفتاح من جديد لتُفتح الصفحة عبر الاتصال الآمن الجديد.',
        'get_key_browser_unknown': 'لم يُتعرف على متصفحك. أدخل العنوان أدناه في إعدادات شبكة المتصفح.',
        'get_key_cancel': 'إلغاء الاتصال',
        'get_key_cancelled': 'أُلغي الاتصال.',
        'get_key_cancelling': 'جارٍ إلغاء الاتصال…',
        'get_key_closing_wait': 'الاتصال في مراحله الأخيرة؛ ستُغلق النافذة بعد ذلك…',
        'get_key_connecting': 'جارٍ إنشاء الاتصال الآمن…',
        'get_key_custom': 'الحصول على المفتاح',
        'get_key_enable_tunnel': 'تشغيل الاتصال الآمن',
        'get_key_firefox': 'لا يستطيع Firefox أخذ العنوان بنفسه. أدخل العنوان أدناه في إعدادات شبكة Firefox: الإعدادات ← عام ← إعدادات الشبكة.',
        'get_key_gemini': 'الحصول على مفتاح Google',
        'get_key_hint': 'تُفتح صفحة المفتاح في متصفحك عبر الاتصال الآمن لهذا التطبيق؛ ثم الصق المفتاح هنا.',
        'get_key_launch_failed': 'لم يُفتح المتصفح؛ حاول من جديد.',
        'get_key_open_direct': 'الفتح دون اتصال آمن',
        'get_key_opened': 'فُتحت صفحة المفتاح في متصفحك؛ الصق المفتاح هنا.',
        'get_key_trying': 'المحاولة {i} من {n}: لم يجب {label}؛ جارٍ تجربة التالي…',
        'get_key_tunnel_failed': 'تعذر إنشاء الاتصال الآمن. يمكنك فتح الصفحة بدونه أو المحاولة لاحقاً.',
        'get_key_tunnel_off': 'الاتصال الآمن متوقف. شغّله أولاً لفتح الصفحة بأمان.',
        'headings_label': 'العناوين (واحد في كل سطر):',
        'headings_ph': 'مثال: الفصل 1: مقدمة',
        'html_busy': 'غير متاح أثناء ترجمة الكتاب كاملاً (وصول متزامن إلى PDF). يمكنك حفظ Markdown الآن.',
        'html_dir_title': 'مجلد مخرجات كتاب HTML',
        'html_done': 'تم إنشاء الكتاب كاملاً مع الصور:\n{path}\n\nكل الصور مضمّنة في هذا الملف الواحد — لا يوجد مجلد جانبي، فيمكنك نقل الملف أو إرساله وحده.\nلصنع PDF: افتح الملف في المتصفح واستخدم الطباعة ← حفظ بصيغة PDF.',
        'html_title': 'تصدير HTML',
        'image_placeholder': 'ستظهر صورة الصفحة هنا بعد تحميل كتاب.',
        'keep_radio': 'المتابعة من أول صفحة غير مكتملة (يبقى التقدم السابق — أسرع)',
        'key_page_url_hint': 'عنوان الصفحة التي تحصل منها على مفتاحك؛ أدخله مرة واحدة ليتمكن زر «الحصول على المفتاح» من فتحه.',
        'key_page_url_label': 'عنوان صفحة المفتاح:',
        'key_page_url_ph': 'مثال: https://example.com/keys',
        'key_ph_anthropic': 'مفتاح Anthropic (sk-ant-...)',
        'key_ph_gemini': 'مفتاح Google AI Studio',
        'key_ph_local': 'المفتاح (للخوادم المحلية عادة أي قيمة)',
        'key_section': 'مفتاح الوصول',
        'labels_label': 'الملصقات المتكررة (واحد في كل سطر):',
        'labels_ph': 'مثال: مصطلحات أساسية / هل تعلم',
        'lang_ar': 'العربية',
        'lang_changed_note': 'تغيّرت لغة واجهة التطبيق.',
        'lang_en': 'الإنجليزية',
        'lang_fa': 'الفارسية',
        'lang_fr': 'الفرنسية',
        'lang_hint': 'إذا تطابقت لغة المصدر والهدف، تتبدل الأخرى تلقائياً؛ ويبقى اختيارك محفوظاً لكل الكتب.',
        'legacy_job_archived': '{n} من ترجمات الصفحات المحفوظة من إصدار أقدم لم تكن لها بيانات لغة الهدف. تم الاحتفاظ بها، لكن هذه اللغة ستُترجم من جديد لمنع اختلاط اللغات.',
        'local_hint': 'خادم محلي: النموذج الموصى به qwen2.5:14b أو أقوى. نافذة سياق Ollama الافتراضية صغيرة؛ للكتب الطويلة ارفع num_ctx (مثال: 16384) وإلا ستُقطع الردود.',
        'model_label': 'النموذج:',
        'model_ph_anthropic': 'claude-sonnet-5-5',
        'model_ph_gemini': 'gemini-4-hydrogen',
        'model_ph_openai': 'اتركه فارغاً لاكتشاف نموذج من الخادم؛ مثال: qwen2.5:14b',
        'next_page': '◀ الصفحة التالية',
        'no_file': 'لم يتم اختيار أي ملف',
        'no_text_page': '(هذه الصفحة بلا نص قابل للاستخراج — إنها صورة ممسوحة)',
        'open_book': 'فتح كتاب (PDF / EPUB)',
        'open_folder': 'فتح المجلد',
        'open_folder_tip': 'يفتح المجلد الذي يحوي إعداداتك ومفتاحك المشفر وترجماتك في مستكشف Windows.',
        'open_title': 'فتح كتاب',
        'options_section': '٢. الخيارات',
        'output_placeholder': 'ستظهر الترجمة هنا بعد بدء الترجمة.',
        'output_title': '📝 الترجمة',
        'page_done': 'تمت ترجمة هذه الصفحة ✅',
        'page_failed': 'توقفت الترجمة ❌',
        'page_image_title': 'صورة الصفحة الحالية',
        'page_label': 'الصفحة: {cur} / {total}',
        'page_sep': '── الصفحة {p} ──',
        'page_text_title': 'نص مصدر الصفحة الحالية',
        'pause': '⏸ إيقاف مؤقت',
        'paused_status': '⏸ متوقف مؤقتاً — توقفت الترجمة (محفوظة)',
        'percent': '{n}%',
        'preparing': 'جارٍ التحضير…',
        'prev_page': 'الصفحة السابقة ▶',
        'provider_anthropic': 'Anthropic Claude',
        'provider_gemini': 'Google Gemini',
        'provider_openai': 'خادم متوافق مع OpenAI (محلي/سحابي)',
        'qc_chk': 'مراجعة وتصحيح تلقائي للترجمة (حلقة ضبط الجودة) — موصى به؛ يضاعف تكلفة الواجهة',
        'qc_on': ' | ضبط الجودة: مفعّل',
        'quality_fast': 'سريع — مرور واحد (أسرع، حصة أقل)',
        'quality_fast_on': ' | الجودة السريعة',
        'quality_hint': 'يستخدم الوضع الأقصى نموذجك الحالي — لا نموذج أغلى: يجري تحقق حتمي رخيص أولاً ولا تحصل إلا الفقرات المشبوهة على مطالبة مراجعة مدمجة؛ الصفحة النظيفة لا تحتاج طلباً ثانياً. يُبنى مسرد/بنية الكتاب مرة واحدة ويُخزَّن.',
        'quality_label': 'وضع الجودة:',
        'quality_max': 'القصوى — استخراج منظم + مسرد + مراجعة موجهة (الافتراضي)',
        'quality_max_on': ' | الجودة القصوى',
        'quality_section': 'جودة الترجمة',
        'quota_status': '⏳ نفدت الحصة — اضغط «استئناف» للمتابعة',
        'quota_title': 'حصة واجهة البرمجة',
        'range_radio': 'نطاق صفحات محدد',
        'range_section': '١. نطاق الترجمة',
        'ready': 'جاهز',
        'render_error': 'خطأ في عرض صورة الصفحة:\n{detail}',
        'reset_settings_btn': 'إعادة تعيين الإعدادات الافتراضية',
        'reset_settings_confirm': 'إعادة كل إعداد إلى افتراضيه؟\n\nتُحفظ مفاتيح واجهة البرمجة وعناوين الخوادم وملفات المحركات. تعود السمة واللغة أيضاً إلى افتراضيهما، ويُضبط نموذج Gemini على gemini-4-hydrogen.',
        'reset_settings_done': 'أُعيد تعيين الإعدادات إلى الافتراضي؛ وحُفظت المفاتيح وعناوين الخوادم.',
        'reset_settings_title': 'إعادة تعيين الإعدادات',
        'restart_cleared': '🗑 تم مسح التقدم السابق — تبدأ الترجمة من البداية',
        'restart_radio': 'البدء من البداية (يُحذف التقدم المحفوظ وتُترجم من جديد)',
        'resume_btn': '▶ استئناف',
        'resume_from_missing': 'جارٍ الاستئناف من الصفحة غير المكتملة…',
        'resume_hint': '🔄 {n} صفحة مترجمة مسبقاً — اضغط «ترجمة الكتاب كاملاً» للمتابعة.',
        'resume_text': '{n} صفحة مترجمة ومحفوظة مسبقاً — اختر:',
        'resumed_status': '▶ جارٍ استئناف الترجمة…',
        'reviewed': '✓ تمت مراجعته (معتمد بشرياً)',
        'reviewed_tip': '✓ ضع علامة هنا بعد أن تقرأ ترجمة هذه الصفحة وتعتمدها بنفسك.\nيُحتسب في الإحصاءات (تمت مراجعته) وفي مخرجات الكتاب النهائية.',
        'save': 'حفظ',
        'save_book_title': 'حفظ الكتاب كاملاً',
        'save_btn': 'حفظ',
        'save_error': 'فشل الحفظ:\n{detail}',
        'save_first_page': 'ترجم هذه الصفحة أولاً.',
        'save_html_act': 'الكتاب كاملاً مع الصور (HTML)…',
        'save_md_act': 'الكتاب كاملاً (Markdown)…',
        'save_none': 'لم تُترجم أي صفحة بعد.',
        'save_page_act': 'ترجمة الصفحة الحالية (TXT)…',
        'save_page_title': 'حفظ ترجمة الصفحة',
        'save_title': 'حفظ',
        'saved_msg': 'تم الحفظ:\n{path}',
        'service_section': 'عنوان الخدمة',
        'settings': '⚙️ الإعدادات',
        'settings_applied': '⚙️ ستُطبَّق الإعدادات الجديدة على بقية الترجمة',
        'settings_tab_advanced': 'متقدم',
        'settings_tab_connection': 'الاتصال',
        'settings_tab_general': 'الترجمة',
        'settings_tab_keys': 'المفتاح',
        'settings_title': 'الإعدادات',
        'show_key': 'إظهار',
        'source_placeholder': 'سيظهر نص المصدر المستخرج من هذه الصفحة هنا.',
        'src_lang': '🌐 لغة المصدر:',
        'start_btn': '▶ بدء الترجمة',
        'stats': 'المترجم: {done} من {total} | تمت مراجعته: {rev}',
        'struct_ai': 'كشف البنية العميق بالذكاء الاصطناعي (طلب واحد لكل ملف)',
        'struct_auto': 'تحليل البنية تلقائياً عند فتح ملف (محلي ومجاني)',
        'struct_editor': 'إظهار محرر القالب (تحرير العناوين/الملصقات يدوياً)',
        'structure_ai_done': '🧩 تم حفظ البنية العميقة بالذكاء الاصطناعي ✅',
        'structure_ai_failed': '⚠️ فشل تحليل البنية العميق بالذكاء الاصطناعي (يمكن إيقافه من الإعدادات)',
        'structure_ai_running': '🧩 جارٍ تحليل البنية العميق بالذكاء الاصطناعي…',
        'structure_chk': 'تحليل بنية الكتاب وقالب خاص به (محلي ومجاني)',
        'structure_section': 'بنية الكتاب والقالب',
        'test_btn': 'اختبار الاتصال',
        'test_busy': 'ما يزال الاتصال الآمن قيد الفحص؛ انتظر قليلاً ثم اختبر مجدداً.',
        'test_cancel_btn': 'إلغاء الاختبار',
        'test_cancelled': 'أُلغي اختبار الاتصال.',
        "test_failed_simple": "تعذر إكمال اختبار الاتصال؛ تحقق من الاتصال والإعدادات ثم حاول مرة أخرى بعد قليل.",
        'test_timeout': 'لم ينتهِ اختبار الاتصال خلال {n} ثانية؛ الاتصال أو النفق لا يستجيب. حاول مجدداً.',
        'testing': 'جارٍ اختبار الاتصال…',
        'testing_elapsed': 'جارٍ اختبار الاتصال… ({n} من {m} ثانية)',
        'tgt_lang': 'لغة الهدف:',
        'theme_dark': 'داكن',
        'theme_label': 'سمة التطبيق:',
        'theme_light': 'فاتح',
        'theme_system': 'النظام (تلقائي)',
        'to_page': 'إلى الصفحة:',
        'translate_book': 'ترجمة الكتاب كاملاً',
        'translate_page': 'ترجمة هذه الصفحة',
        'tunnel_advanced': 'إعدادات الاتصال المتقدمة',
        'tunnel_browser_addr_copied': 'تم نسخ العنوان.',
        'tunnel_browser_addr_copy': 'نسخ العنوان',
        'tunnel_browser_addr_label': 'عنوان الاتصال الآمن:',
        'tunnel_browser_addr_none': '—',
        'tunnel_down': 'سقط النفق؛ توقفت الترجمة — اضغط إعادة المحاولة لإعادة بناء النفق.',
        'tunnel_recovering': 'انقطع الاتصال الآمن أثناء الترجمة؛ يعيد بناء نفسه وستستمر ترجمة هذه الصفحة…',
        'cursor_restart_title': 'مؤشر الفأرة',
        'cursor_restart_body': 'لم يتعافَ مؤشر الفأرة. أغلق التطبيق وافتحه من جديد.',
        'tunnel_fallback_notice': 'فشل الاتصال الآمن؛ المتابعة مباشرة.',
        'tunnel_last_check': 'آخر تحقق: {time}',
        'tunnel_local': 'نفق للخادم المحلي',
        'tunnel_local_hint': 'عند التفعيل يبقى النفق قائماً حتى مع محرك محلي، وتمر الخدمات المحلية (مثل 9Router) عبره؛ وتظهر شارة الاتصال الآمن أيضاً. متوقف افتراضياً.',
        'tunnel_local_router_direct': 'عادت الخدمة المحلية إلى الاتصال المباشر.',
        'tunnel_local_router_missing': 'لم يُعثر على 9Router؛ النفق قائم لكن لم تُبدَّل أي خدمة محلية.',
        'tunnel_local_router_switched': 'بُدّلت الخدمة المحلية إلى النفق.',
        'tunnel_mode_auto': 'تلقائي (موصى به)',
        'tunnel_mode_direct': 'مباشر دائماً (إيقاف)',
        'tunnel_mode_label': 'وضع الاتصال:',
        'tunnel_mode_tunnel': 'آمن دائماً',
        'tunnel_psiphon': 'استخدام Psiphon لخروج أجنبي',
        'tunnel_psiphon_hint': 'إذا كان مخرج النفق المعتاد محجوباً لدى المزوّد، يُستخدم Psiphon للحصول على عنوان خروج من بلد آخر.',
        'tunnel_region_label': 'بلد خروج Psiphon (اختياري):',
        'tunnel_region_ph': 'مثال: DE — فارغ يعني تلقائي',
        'tunnel_reset': 'استعادة الافتراضي',
        'tunnel_retry': 'إعادة المحاولة',
        'tunnel_section': 'الاتصال الآمن',
        'tunnel_status_checking': 'جارٍ التحقق…',
        'tunnel_status_connecting': 'جارٍ إنشاء اتصال آمن…',
        'tunnel_status_direct': 'مباشر',
        'tunnel_status_error': 'فشل الاتصال الآمن',
        'tunnel_status_offline': 'غير متصل',
        'tunnel_status_tip_access_denied': 'ملفات هوية الاتصال الآمن غير متاحة لهذا المستخدم؛ أغلق التطبيق وأعد فتحه، ثم اضغط إعادة المحاولة إن استمر.',
        'tunnel_status_tip_checking': 'جارٍ التحقق من حالة الاتصال…',
        'tunnel_status_tip_connecting': 'جارٍ إنشاء الاتصال الآمن…',
        'tunnel_status_tip_direct': 'تمر الحركة مباشرة؛ وإذا تعذر الوصول إلى المزوّد من شبكتك، يشغّل التطبيق الاتصال الآمن بنفسه.',
        'tunnel_status_tip_error': 'فشل الاتصال الآمن؛ اضغط إعادة المحاولة للمحاولة من جديد.',
        'tunnel_status_tip_offline': 'أنت غير متصل بالإنترنت.',
        'tunnel_status_tip_tunnel': 'تمر الحركة عبر الاتصال الآمن (النفق).',
        'tunnel_status_tunnel': 'اتصال آمن',
        'tunnel_toggle': 'الاتصال الآمن التلقائي',
        'tunnel_toggle_hint': 'إذا تعذر الوصول إلى الذكاء الاصطناعي من اتصالك، يتصل التطبيق بأمان بنفسه — دون حاجة إلى VPN.',
        'ui_lang_hint': 'تُطبَّق لغة الواجهة فور الحفظ.',
        'ui_lang_label': 'لغة التطبيق:',
        'unexpected': 'خطأ غير متوقع:\n{detail}',
        'upd_aether': 'نواة Aether',
        'upd_available': 'يتوفر تحديث',
        'upd_check': 'التحقق من التحديثات',
        'upd_checking': 'جارٍ التحقق…',
        'upd_current': 'الحالي: {v}',
        'upd_disruption': 'عطّل تحديث النواة البرنامج واستُعيد الإصدار السابق. يرجى تنزيل أحدث إصدار من البرنامج وتثبيته.',
        'upd_disruption_title': 'اضطراب تحديث النواة',
        'upd_done': 'اكتمل التحديث',
        'upd_entries': '{n} خادماً',
        'upd_failed': 'فشل التحديث: {detail}',
        'upd_failure_banner': 'عطّل تحديث نواة سابق البرنامج واستُعيد الإصدار السابق. يرجى تنزيل أحدث إصدار من البرنامج وتثبيته.',
        'upd_latest': 'الأحدث: {v}',
        'upd_psiphon': 'قائمة خوادم Psiphon',
        'upd_section': 'النوى المرفقة والتحديثات',
        'upd_stage_checking': 'جارٍ التحقق من أحدث إصدار…',
        'upd_stage_downloading': 'جارٍ التنزيل…',
        'upd_stage_health': 'جارٍ فحص السلامة…',
        'upd_stage_installing': 'جارٍ التثبيت…',
        'upd_stage_verifying': 'جارٍ التحقق من سلامة التنزيل…',
        'upd_up_to_date': 'محدّث',
        'upd_update': 'تحديث',
        'upd_updating': 'جارٍ التحديث…',
        'view_image': 'عرض صورة الصفحة',
        'view_source': 'عرض نص المصدر',
        'wk_all_done': 'كل صفحات هذا النطاق مترجمة مسبقاً.',
        'wk_cancelled': 'أُلغيت الترجمة — تُرجمت {n} صفحة في هذه الجولة.',
        'wk_chunk': 'الجزء {i} من {n}…',
        'wk_done': 'تمت ترجمة {n} صفحة بنجاح.',
        'wk_page': 'جارٍ ترجمة الصفحة…',
        'wk_page_chunk': 'الصفحة {p} — الجزء {i} من {n}',
        'wk_page_streaming': 'الصفحة {p} — جارٍ الترجمة… (وصل {n} حرفاً)',
        'wk_page_working': 'الصفحة {p} — جارٍ الترجمة…',
        'wk_qc': 'الصفحة {p} — مراجعة الجودة…',
        'wk_quota_suffix': '\nحُفظت الترجمات المكتملة؛ اضغط «استئناف» للمتابعة من المكان نفسه.',
        'wk_remaining': '\nتبقى {n} صفحة.',
        'wk_requests': 'طلبات هذه الصفحة: {n}',
    },
}


def set_ui_lang(lang):
    """زبان رابط کاربری + جهت چیدمان و زبان پیام‌های هسته را تنظیم می‌کند."""
    global _UI_LANG
    _UI_LANG = lang if lang in ("en", "ar") else "fa"
    core.set_language(_UI_LANG)


def S(key, **kwargs):
    table = STRINGS.get(_UI_LANG, STRINGS["fa"])
    text = table.get(key) or STRINGS["fa"][key]
    return text.format(**kwargs) if kwargs else text


def num(value):
    """عدد با ارقام متناسب با زبان رابط (فارسی → ارقام فارسی)."""
    if _UI_LANG == "fa":
        return fa_number(value)
    if _UI_LANG == "ar":
        return str(value).translate(_AR_DIGITS)
    return str(value)


class _SpinAlignFilter(QObject):
    """فیلتر رویداد: تراز عدد اسپینر را بعد از نمایش/تعویض استایل دوباره اعمال می‌کند."""

    def __init__(self, apply_fn):
        super().__init__()
        self._apply = apply_fn

    def eventFilter(self, obj, event):
        if event.type() in (
            QEvent.Type.Show,
            QEvent.Type.StyleChange,
            QEvent.Type.Polish,
            QEvent.Type.FontChange,
            QEvent.Type.ApplicationPaletteChange,
        ):
            self._apply()
        return False


def align_spin_value_right(spin):
    """مقدار عددی اسپینر را سمت راست فیلد می‌گذارد (شروع سطر RTL).

    بدون این تراز صریح، عدد سمت چپ می‌افتد و زیر فلش‌های اسپینر
    (که در RTL سمت چپ هستند) گم و نامرئی می‌شود.
    لایه‌های ایمنی: اعمال فوری + تکرار هنگام تغییر مقدار، نمایش
    و تعویض استایل (تا هیچ‌وقت به حالت چپ برنگردد).
    """
    def _apply(*_args):
        try:
            for edit in spin.findChildren(QLineEdit):
                edit.setAlignment(
                    Qt.AlignmentFlag.AlignRight
                    | Qt.AlignmentFlag.AlignVCenter
                )
        except RuntimeError:
            pass  # اسپین حذف شده؛ فیلتر نباید کرش بسازد (3.6.14)

    _apply()
    if not getattr(spin, "_kaman_align_hooked", False):
        spin.valueChanged.connect(_apply)
        filt = _SpinAlignFilter(_apply)
        spin.installEventFilter(filt)
        spin._kaman_align_filter = filt  # نگه‌داشتن مرجع تا GC نزند
        spin._kaman_align_hooked = True


# ============================== تردها ==============================

def _make_engine_with_route(cfg, budget_s=None, lock_timeout_s=None):
    """ساخت موتور با پروکسی مؤثر (دستی > تونل > مستقیم).

    budget_s/lock_timeout_s فقط برای تست اتصال‌اند (3.5.24) تا حل
    مسیر سقف داشته باشد؛ ترجمه بدون سقف تازه می‌ماند."""
    proxy_url, _route = tunnel.resolve_proxy(
        cfg, budget_s=budget_s, lock_timeout_s=lock_timeout_s)
    return make_engine(cfg, proxy_url=proxy_url)


_monitor_log_lock = threading.Lock()


def _log_monitor(msg):
    """یک خط به گزارشِ عیب‌یابی مانیتور تونل اضافه کن.

    3.4.18 (مورد ۲، پروب زنده): ترد مانیتور هر خطایی را بی‌صدا
    می‌بلعید، پس مانیتورِ گیرکرده هیچ ردی نمی‌گذاشت. این گزارش
    (در پوشهٔ کانفیگ، tunnel-monitor.log) تیک، شروع/پایانِ ترد و
    خطاها را ثبت می‌کند تا گیر کردن از روی فایل قابل تشخیص باشد.
    """
    try:
        path = os.path.join(core.config_dir(), "tunnel-monitor.log")
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n"
        with _monitor_log_lock:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(line)
    except Exception:
        pass


def _tunnel_proc_dead(manager):
    """True وقتی تونلِ در حال استفاده دیگر زنده نیست — پروسس aether
    مرده یا درگاه پروکسی بسته است.

    3.4.18 (مورد ۲، پروب زنده): نگهبان ترجمه فقط وضعیتِ مانیتور
    (last_status) را می‌پایید؛ وقتی مانیتور خودش گیر کرد و وضعیت
    «error» نشد، نگهبان هم کور ماند و ترجمه با خطای عمومیِ
    «connection refused» تمام شد، نه با «تونل قطع شد». این سنجشِ
    مستقیم (پروسس + درگاه) به مانیتور وابسته نیست.
    """
    proc = getattr(manager, "proc", None)
    if proc is None:
        return True
    try:
        if proc.poll() is not None:
            return True
    except Exception:
        return True
    port = getattr(manager, "http_port", 0)
    if port:
        try:
            sock = socket.create_connection(("127.0.0.1", port),
                                            timeout=0.5)
            sock.close()
        except OSError:
            return True
    return False


def _tunnel_dead_now(manager):
    """True وقتی مانیتور، مرگ تونل را اعلام کرده است."""
    status = getattr(manager, "last_status", None) or {}
    return status.get("state") == "error"


def _run_with_tunnel_watch(cfg, engine, action, manager,
                           should_continue=None):
    """action را در ترد دیمن اجرا کن و هم‌زمان مرگ تونل را بپا.

    3.4.18: وقتی تونل وسط یک درخواست می‌میرد (مسیر دادهٔ
    سیاه‌چاله)، سوکتِ درخواست تا سقف ۶۰۰ ثانیه‌ای خودش آویزان
    می‌ماند — در 3.4.17 ترجمه ۹٫۵+ دقیقه بی‌خطا ماند. مانیتور
    مرگ را در تیک بعدی می‌بیند و وضعیت «error» می‌دهد؛ این نگهبان
    همان‌جا درخواست را با خطای واضح «تونل قطع شد» تمام می‌کند،
    به‌جای انتظار تا سقف. تردِ گیرکرده دیمن است و با بسته‌شدن
    برنامه می‌میرد؛ سوکتِ رهاشده را سیستم‌عامل جمع می‌کند.
    """
    was_tunnel = bool(manager.using_tunnel and manager.http_port)
    if was_tunnel and (_tunnel_dead_now(manager)
                       or _tunnel_proc_dead(manager)):
        raise TranslationError(S("tunnel_down"))
    box = {}

    def _target():
        try:
            box["result"] = action(engine)
        except BaseException as exc:  # noqa: BLE001
            box["error"] = exc

    worker = threading.Thread(target=_target, daemon=True)
    worker.start()
    while worker.is_alive():
        worker.join(timeout=0.1)
        if should_continue is not None and not should_continue():
            # 3.5.20: لغو فوری — درخواست در جریان در ترد دیمن رها
            # می‌شود و رابط همان لحظه آزاد می‌شود؛ ترد رهاشده به
            # چک لغوی هسته می‌خورد و تلاش تازه‌ای شروع نمی‌کند.
            raise CancelledError()
        if was_tunnel and (_tunnel_dead_now(manager)
                           or _tunnel_proc_dead(manager)):
            raise TranslationError(S("tunnel_down"))
    if "error" in box:
        raise box["error"]
    if "result" not in box:
        raise TranslationError(S("unexpected", detail="tunnel watch"))
    return box["result"]


# 3.6.18: سقف برگرداندن تونل برای یک فراخوان (یک صفحه). بی‌سقف
# نمی‌شود: تونلی که مدام می‌افتد نباید درخواست‌ها را بی‌نهایت
# تکرار و سهمیه را بسوزاند؛ بعد از این سقف همان خطای روشن
# «تونل قطع شد» برمی‌گردد و صفحه‌های تمام‌شده ذخیره مانده‌اند.
MAX_TUNNEL_RECOVERIES = 3


def _tunnel_recovery_needed(cfg, manager, exc):
    """True وقتی خطا از افتادن تونل وسط کار است و برگرداندنش ممکن است.

    سه درگاه (OpenAI و Claude و Gemini) و موتور لوکال با «تونل برای
    لوکال‌هاست» همه از همین مسیر می‌گذرند: نگهبان مرگ تونل خطای
    tunnel_down می‌دهد، یا خود موتور با خطای اتصال می‌میرد در حالی
    که پروسس تونل مرده است. حالت direct صریح کاربر هرگز تونل
    نمی‌سازد و خطای سهمیه/مکانی این‌جا نمی‌آید.
    """
    if isinstance(exc, QuotaExhaustedError):
        return False
    tunnel_cfg = tunnel.normalize_tunnel((cfg or {}).get("tunnel"))
    if tunnel_cfg.get("mode") == "direct":
        return False
    if str(exc) == S("tunnel_down"):
        return True
    connection_msgs = {
        core.msg("server_connect_failed"),
        core.msg("gemini_network_error"),
        core.msg("anthropic_network_error"),
        core.msg("server_timeout"),
        core.msg("engine_error"),
    }
    if str(exc) not in connection_msgs:
        return False
    return bool(manager.using_tunnel or manager.http_port) and (
        _tunnel_dead_now(manager) or _tunnel_proc_dead(manager))


def _call_with_location_retry(cfg, engine, action,
                              should_continue=None, budget_s=None,
                              lock_timeout_s=None, on_status=None):
    """action(engine) را اجرا کن؛ اگر خطای مکانی آمد، تونل را اجباری
    بالا بیاور و یک بار با موتور تازه تلاش کن. برمی‌گرداند
    (نتیجه، موتورِ استفاده‌شده) تا فراخوانِ بعدی با موتور تازه ادامه دهد.

    3.4.18: اجرا زیر نگهبانِ مرگِ تونل می‌دود — اگر تونل وسط
    درخواست بمیرد، درخواست همان‌جا با خطای واضح تمام می‌شود، نه
    پس از سقف ۶۰۰ ثانیه‌ای.

    3.6.18: افتادن تونل وسط ترجمه دیگر ترجمه را نمی‌کشد. تونل
    خودش بازسازی می‌شود (حتی وقتی پرچم using_tunnel کهنه مانده و
    پروسس مرده است)، موتور از مسیر درست تازه ساخته می‌شود — برای
    موتور لوکال مستقیم به localhost و تونل فقط برای بالادستی
    سرویس لوکال، برای بقیه از پروکسی تونل — و همان صفحه از اول
    ادامه پیدا می‌کند؛ صفحهٔ بعدی شروع نمی‌شود و صفحه‌های
    تمام‌شده ذخیره مانده‌اند. سقف MAX_TUNNEL_RECOVERIES برای هر
    صفحه است تا سهمیه بی‌دلیل خرج نشود.
    """
    manager = tunnel.TunnelManager.get()
    manager.note_translation_started()
    try:
        return _call_with_location_retry_inner(
            cfg, engine, action, manager,
            should_continue=should_continue, budget_s=budget_s,
            lock_timeout_s=lock_timeout_s, on_status=on_status)
    finally:
        manager.note_translation_finished()


def _call_with_location_retry_inner(cfg, engine, action, manager,
                                    should_continue=None,
                                    budget_s=None,
                                    lock_timeout_s=None,
                                    on_status=None):
    location_retried = False
    recoveries = 0
    current = engine
    while True:
        try:
            return _run_with_tunnel_watch(
                cfg, current, action, manager,
                should_continue=should_continue), current
        except TranslationError as exc:
            if should_continue is not None and not should_continue():
                raise CancelledError() from exc
            if (not location_retried
                    and str(exc) == core.msg("gemini_location")):
                location_retried = True
                proxy = tunnel.ensure_tunnel_forced(
                    cfg, budget_s=budget_s,
                    lock_timeout_s=lock_timeout_s)
                if not proxy:
                    raise
                new_engine = make_engine(cfg, proxy_url=proxy)
                # 3.6.6: موتور تازه همان لغو و حالت تست را می‌گیرد؛
                # وگرنه لغو/سقف تست روی موتور دوم اثر نمی‌کرد.
                new_engine.should_continue = should_continue
                new_engine.test_mode = getattr(
                    current, "test_mode", False)
                current = new_engine
                continue
            if (recoveries >= MAX_TUNNEL_RECOVERIES
                    or not _tunnel_recovery_needed(cfg, manager, exc)):
                raise
            recoveries += 1
            if on_status is not None:
                try:
                    on_status(S("tunnel_recovering"))
                except Exception:
                    pass
            rebuilt = tunnel.rebuild_tunnel_forced(
                cfg, manager=manager, budget_s=budget_s,
                lock_timeout_s=lock_timeout_s)
            if not rebuilt:
                raise
            if should_continue is not None and not should_continue():
                raise CancelledError() from exc
            # موتور از مسیر حل‌شدهٔ تازه: لوکال مستقیم + تونل
            # بالادستی، غیرلوکال از پروکسی تونل تازه.
            new_engine = _make_engine_with_route(
                cfg, budget_s=budget_s,
                lock_timeout_s=lock_timeout_s)
            new_engine.should_continue = should_continue
            new_engine.test_mode = getattr(current, "test_mode", False)
            current = new_engine


class _TunnelRefreshWorker(QThread):
    """مانیتور دوره‌ای تونل در ترد جدا (تا رابط کاربری قفل نشود).

    وضعیت تازه از طریق callback مدیر تونل → سیگنال به پنجرهٔ اصلی می‌رسد.
    """

    def __init__(self, cfg, force=False, reevaluate=False):
        super().__init__()
        self.cfg = dict(cfg)
        self.force = force
        self.reevaluate = reevaluate

    def run(self):
        kind = ("force" if self.force else
                "reevaluate" if self.reevaluate else "tick")
        _log_monitor(f"worker start {kind}")
        try:
            manager = tunnel.TunnelManager.get()
            if self.force or self.reevaluate:
                # 3.6.12: ذخیرهٔ تنظیمات یا تلاش دوباره حین تست
                # اتصال (نگه‌داری وضعیت) نباید مثل سنجش تست حل
                # شود و گم شود؛ صبر می‌کند تا تست تمام شود، بعد
                # مسیر تازه را حل می‌کند و وضعیت واقعی نهایی را
                # یک بار به برچسب می‌رساند.
                deadline = time.monotonic() + 180
                while (manager.status_hold_active()
                       and time.monotonic() < deadline):
                    time.sleep(0.2)
            if self.force:
                tunnel_cfg = tunnel.normalize_tunnel(self.cfg.get("tunnel"))
                manager.ensure(
                    mode=tunnel_cfg["mode"],
                    provider=self.cfg.get("provider", "gemini"),
                    base_url=tunnel.effective_base_url(self.cfg),
                    tunnel_cfg=tunnel_cfg, force=True)
            elif self.reevaluate:
                # 3.4.16 (pill وابسته به ارائه‌دهنده): ارائه‌دهنده
                # (یا آدرسش) عوض شده — مسیر را برای ارائه‌دهندهٔ
                # تازه حل کن تا pill همان‌جا به‌روز شود، نه تا تیک
                # ۴۵ ثانیه‌ای یا ترجمهٔ بعدی. resolve_proxy همان
                # ensure() است و وضعیت تازه از راه on_status به pill
                # می‌رسد؛ وقتی ارائه‌دهنده همان قبلی است، ensure()
                # بی‌سنجشِ تازه همان مسیر را برمی‌گرداند.
                tunnel.resolve_proxy(self.cfg)
            else:
                # تنظیمات جاری را هم به refresh بده تا کپیِ مدیر
                # همگام بماند (PILL-TEARDOWN 3.4.8: بدون این، تیک
                # فقط mode کهنهٔ آخرین ensure را می‌دید).
                # 3.4.16: ارائه‌دهندهٔ فعلی را هم بده تا مانیتور
                # geminiِ ثابت را نسنجد — pill مالِ موتور فعال است.
                manager.refresh(
                    tunnel_cfg=self.cfg.get("tunnel"),
                    provider=self.cfg.get("provider", "gemini"),
                    base_url=tunnel.effective_base_url(self.cfg))
        except Exception as exc:
            # 3.4.18 (مورد ۲): پیش از این خطا بی‌صدا بلعیده می‌شد و
            # مانیتورِ گیرکرده هیچ ردی نمی‌گذاشت؛ حالا در گزارش
            # ثبت می‌شود.
            _log_monitor(f"worker {kind} exception "
                         f"{type(exc).__name__}: {exc}")
        finally:
            _log_monitor(f"worker finish {kind}")


def _local_router_disabled():
    """True زیر test-runner (pytest/unittest) یا KAMAN_TEST_MODE=1 —
    تا تست‌های UI سرویس واقعی 9Router را لمس نکنند (مهاجرت sidecar و
    همگام‌سازی فقط در اجرای واقعی برنامه انجام می‌شود)."""
    return (os.environ.get("KAMAN_TEST_MODE") == "1"
            or "pytest" in sys.modules or "unittest" in sys.modules)


class _LocalRouterWorker(QThread):
    """9Router را در ترد جدا به وضعیت خواسته‌شده می‌رساند (توقف +
    اجرای دوباره چند ثانیه طول می‌کشد؛ رابط کاربری قفل نشود).

    mode: "sync" (با پروکسی/مستقیمِ داده‌شده همگام شود)، "startup"
    (مهاجرت sidecar قبلی + شروع مستقیمِ 9Router).
    """

    done = pyqtSignal(dict)

    def __init__(self, mode, proxy_url=None, current_proxy=None,
                 parent=None):
        super().__init__(parent)
        self.mode = mode
        self.proxy_url = proxy_url
        self.current_proxy = current_proxy

    def run(self):
        try:
            if self.mode == "startup":
                res = local_router.migrate_sidecar()
                if res.get("migrated"):
                    res["router_started"] = local_router.start_router(None)
                self.done.emit(res)
            else:
                res = local_router.sync_router(
                    self.proxy_url, current_proxy=self.current_proxy)
                self.done.emit(res)
        except Exception as exc:
            self.done.emit({"ok": False, "action": "error",
                            "error": str(exc)})


class _KeyPageTunnelWorker(QThread):
    """تونل را برای صفحهٔ دریافت کلید در ترد جدا بالا می‌آورد
    (تا رابط کاربری قفل نشود) و نشانی اتصال را برمی‌گرداند.

    سقف کلی KEY_PAGE_TUNNEL_BUDGET_S ثانیه است و بعد از هر تلاش
    ناموفق، سیگنال progress می‌گوید کدام تلاش جواب نداد؛ لغو با
    request_stop است. parent دیالوگ تنظیمات است تا ترد هیچ‌وقت
    بی‌صاحب نماند (K1).
    """

    done = pyqtSignal(str)
    progress = pyqtSignal(int, int, str)

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = dict(cfg)
        self._manager = None
        self._stop_requested = False

    def request_stop(self):
        # اگر run هنوز شروع نشده، پرچم می‌ماند تا run همان اول
        # آن را به مدیر تونل برساند.
        self._stop_requested = True
        if self._manager is not None:
            self._manager.request_stop()

    def run(self):
        proxy = ""
        try:
            if self._stop_requested:
                # لغو پیش از شروع ensure: اصلاً تلاش نمی‌کنیم.
                self.done.emit("")
                return
            manager = tunnel.TunnelManager.get()
            self._manager = manager
            tunnel_cfg = tunnel.normalize_tunnel(self.cfg.get("tunnel"))
            budget = tunnel.KEY_PAGE_TUNNEL_BUDGET_S
            # نگهبان: ensure() می‌تواند وسط یک فراخوانی شبکهٔ مسدود
            # (مثلاً DNS بدون تایم‌اوت) از سقف ۱۲۰ ثانیه هم بگذرد و
            # پرچم توقف را نبیند؛ دیالوگ نباید گروگان آن بماند.
            # ensure را در ترد دیمن جدا می‌دویم و حداکثر سقف+۳۰ ثانیه
            # صبر می‌کنیم؛ اگر تمام نشد، توقف می‌خواهیم و با شکست
            # برمی‌گردیم (تردِ گیرکرده دیمن است و قفل مدیر را وقتی
            # فراخوانی‌اش برگشت آزاد می‌کند).
            result = {}

            def _ensure():
                try:
                    # صفحهٔ کلید راه‌دور است؛ اگر موتور لوکال باشد
                    # تونل با Gemini (راه‌دور) ساخته می‌شود (3.4.13).
                    kp_provider, kp_base = tunnel.key_page_tunnel_provider(
                        self.cfg.get("provider", "gemini"),
                        tunnel.effective_base_url(self.cfg))
                    manager.ensure(
                        mode=tunnel_cfg["mode"],
                        provider=kp_provider,
                        base_url=kp_base,
                        tunnel_cfg=tunnel_cfg, force=True,
                        budget_s=budget,
                        on_attempt=lambda label, i, n: self.progress.emit(
                            i, n, label))
                    proxy = manager.http_proxy_url()
                    # 3.5.11: خروجی مسدود (مثلاً IR) یعنی خطای
                    # منطقه در صفحهٔ کلید؛ یک بار نردبان را مجبور
                    # به صعود می‌کنیم و دوباره می‌سنجیم.
                    if proxy and tunnel.key_page_exit_country(proxy) \
                            in tunnel.BLOCKED_COUNTRIES:
                        manager.ensure_forced(
                            provider=kp_provider, base_url=kp_base,
                            tunnel_cfg=tunnel_cfg)
                        proxy = manager.http_proxy_url()
                        if proxy and tunnel.key_page_exit_country(proxy) \
                                in tunnel.BLOCKED_COUNTRIES:
                            proxy = ""
                    result["proxy"] = proxy
                except Exception:
                    result["proxy"] = ""

            worker = threading.Thread(target=_ensure, daemon=True)
            worker.start()
            worker.join(timeout=budget + 30)
            if worker.is_alive():
                try:
                    manager.request_stop()
                except Exception:
                    pass
                proxy = ""
            else:
                proxy = result.get("proxy", "")
        except Exception:
            proxy = ""
        self._manager = None
        self.done.emit(proxy)


# ====================== صفحهٔ دریافت کلید از راه اتصال امن ======================
# خالص و بدون وابستگی به Qt، تا بدون پنجره هم قابل تست باشند.

KEY_PAGE_URLS = {
    "gemini": "https://aistudio.google.com/app/apikey",
    "anthropic": "https://console.anthropic.com/settings/keys",
}

_BROWSER_EXE_NAMES = {
    "chrome": "chrome.exe",
    "edge": "msedge.exe",
    "firefox": "firefox.exe",
    "brave": "brave.exe",
    "opera": "opera.exe",
    "vivaldi": "vivaldi.exe",
}

_BROWSER_KNOWN_PATHS = {
    "chrome": (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ),
    "edge": (
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ),
    "firefox": (
        r"C:\Program Files\Mozilla Firefox\firefox.exe",
        r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe",
    ),
    "brave": (
        r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
    ),
    "opera": (
        os.path.expandvars(
            r"%LOCALAPPDATA%\Programs\Opera\opera.exe"),
        r"C:\Program Files\Opera\opera.exe",
    ),
    "vivaldi": (
        os.path.expandvars(
            r"%LOCALAPPDATA%\Vivaldi\Application\vivaldi.exe"),
        r"C:\Program Files\Vivaldi\Application\vivaldi.exe",
    ),
}

_PROG_ID_TO_KIND = {
    "ChromeHTML": "chrome",
    "MSEdgeHTM": "edge",
    "FirefoxURL": "firefox",
    "FirefoxHTML": "firefox",
    # کرومیوم‌های دیگر همان argv کروم را می‌گیرند (K3).
    "BraveHTML": "brave",
    "OperaStable": "opera",
    "VivaldiHTM": "vivaldi",
}


def tunnel_browser_profile_dir():
    """پوشهٔ پایدار پروفایل پنجرهٔ امن: config_dir()/browser-profile.

    پایدار است تا ورود گوگل کاربر فقط بار اول لازم باشد؛ با بستن
    مترجم پاک نمی‌شود (پاک کردن دستی با دکمهٔ بخش پیشرفته).
    """
    return os.path.join(core.config_dir(), "browser-profile")


def browser_exe(kind):
    """مسیر exe مرورگر: اول App Paths رجیستری، بعد مسیرهای شناخته‌شده."""
    name = _BROWSER_EXE_NAMES.get(kind or "")
    if not name or sys.platform != "win32":
        return None
    if winreg is not None:
        try:
            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\\"
                + name,
            )
            path, _ = winreg.QueryValueEx(key, "")
            winreg.CloseKey(key)
            if path and os.path.isfile(path):
                return path
        except OSError:
            pass
    for cand in _BROWSER_KNOWN_PATHS.get(kind, ()):  # noqa: S108 - Windows paths
        if os.path.isfile(cand):
            return cand
    return None


def detect_default_browser():
    """مرورگر پیش‌فرض ویندوز را فقط از روی رجیستری می‌خواند.

    برمی‌گرداند {"kind": "chrome"|"edge"|"firefox"|"other"|"unknown",
                  "exe": str | None, "prog_id": str | None}.
    روی غیرویندوز همیشه {"kind": "unknown", ...} است.
    """
    if sys.platform != "win32":
        return {"kind": "unknown", "exe": None, "prog_id": None}
    prog_id = None
    if winreg is not None:
        # اول https، بعد http: اگر دو پیش‌فرض متفاوت باشند، صفحهٔ
        # کلید همیشه https است، پس همان خوانده می‌شود (K12).
        for sub in (
            r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice",
            r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice",
        ):
            try:
                key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub)
                try:
                    value, _ = winreg.QueryValueEx(key, "ProgId")
                finally:
                    winreg.CloseKey(key)
                if value:
                    prog_id = value
                    break
            except OSError:
                continue
    if not prog_id:
        return {"kind": "unknown", "exe": None, "prog_id": None}
    kind = _PROG_ID_TO_KIND.get(prog_id, "other")
    return {"kind": kind, "exe": browser_exe(kind), "prog_id": prog_id}


def key_page_url_for(cfg):
    """نشانی صفحهٔ دریافت کلید موتور فعال؛ برای openai از پروفایل،
    وگرنه از جدول ثابت KEY_PAGE_URLS."""
    provider = (cfg or {}).get("provider", "gemini")
    if provider == "openai":
        slot = ((cfg or {}).get("profiles") or {}).get("openai") or {}
        return (slot.get("key_url") or (cfg or {}).get("key_url") or "").strip()
    return KEY_PAGE_URLS.get(provider, "")


def is_valid_key_page_url(url):
    """نشانی صفحهٔ کلید معتبر است؟ فقط https؛ http فقط برای لوکالِ تست."""
    parsed = urllib.parse.urlparse((url or "").strip())
    if parsed.scheme == "https" and parsed.hostname:
        return True
    if parsed.scheme == "http" and parsed.hostname in (
        "localhost", "127.0.0.1", "::1",
    ):
        return True
    return False


def _chromium_launch_argv(exe, proxy_url, url, profile_dir):
    """[exe, --proxy-server=<proxy>, --user-data-dir=<profile_dir>, url]
    (خالص و بدون وابستگی به Qt؛ برای کروم و اج مشترک است).
    --no-first-run و --no-default-browser-check یعنی در اولین باز شدن
    در پروفایل تازه، صفحهٔ خوش‌آمد کروم جلوی صفحهٔ کلید را نمی‌گیرد."""
    return [
        exe,
        "--no-first-run",
        "--no-default-browser-check",
        # 3.5.11: QUIC روی UDP از پروکسی HTTP رد نمی‌شود و می‌تواند
        # صفحهٔ کلید را با آی‌پی مستقیم به گوگل برساند (خطای منطقه).
        "--disable-quic",
        f"--proxy-server={proxy_url}",
        f"--user-data-dir={profile_dir}",
        url,
    ]



def _proxy_from_cmdline(cmdline):
    """نشانی --proxy-server از خط فرمان مرورگر؛ None یعنی پروکسی ندارد."""
    m = re.search(r"--proxy-server=(\S+)", cmdline or "")
    return m.group(1).strip('"') if m else None


def _running_key_browser_proxy(profile_dir):
    """پروکسی مرورگرِ در حال اجرای پروفایل صفحهٔ کلید، یا None.

    3.5.11: اگر پنجرهٔ قبلی صفحهٔ کلید با همان پروفایل باز مانده
    باشد، اجرای تازهٔ کروم فقط تب تازه‌ای در همان پروسس باز می‌کند
    و --proxy-server تازه را نادیده می‌گیرد؛ صفحه با اتصال قدیمی
    (یا مستقیم) باز می‌شود و گوگل خطای منطقه می‌دهد. پس پیش از
    اجرا، پروکسی پروسس موجود خوانده می‌شود. خطا یعنی None
    (fail-open: باز کردن صفحه متوقف نمی‌شود)."""
    if sys.platform != "win32":
        return None
    try:
        ps = (
            "Get-CimInstance Win32_Process | Where-Object { "
            "$_.CommandLine -match 'browser-profile' -and "
            "$_.CommandLine -notmatch '--type=' } | "
            "ForEach-Object { $_.CommandLine }"
        )
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, timeout=25,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout or ""
    except Exception:
        return None
    for line in out.splitlines():
        if profile_dir.lower() in line.lower():
            return _proxy_from_cmdline(line) or ""
    return None


def launch_key_page(provider, proxy_url, custom_url=""):
    """مرورگر را برای صفحهٔ دریافت کلید باز می‌کند.

    برمی‌گرداند (True, "ok") یا (False, <message_key>) که message_key یکی
    از "firefox" / "browser_unknown" / "launch_failed" / "bad_proxy" /
    "key_page_url_missing" است. برای فایرفاکس/ناشناخته False برمی‌گرداند
    تا UI به نمایش نشانی دستی برود؛ هیچ‌وقت با shell=True اجرا نمی‌کند.
    """
    if provider == "openai":
        url = (custom_url or "").strip()
        # OPS-27 (3.4.9): دفاع دوم — نشانی نامعتبر کاستوم هرگز به
        # مرورگر نمی‌رسد، حتی اگر صداکننده‌ای اعتبارسنجی نکرده باشد.
        # _on_get_key_clicked این دلیل را به پیام get_key_bad_url
        # ترجمه می‌کند.
        if not is_valid_key_page_url(url):
            return False, "key_page_url_missing"
    else:
        url = KEY_PAGE_URLS.get(provider, "")
    if not url:
        return False, "key_page_url_missing"
    if proxy_url and not tunnel.is_valid_proxy_url(proxy_url):
        return False, "bad_proxy"
    info = detect_default_browser()
    kind = info["kind"]
    if kind == "firefox":
        return False, "firefox"
    if kind not in ("chrome", "edge", "brave", "opera", "vivaldi"):
        return False, "browser_unknown"
    exe = info["exe"]
    if not exe:
        return False, "browser_unknown"
    profile_dir = tunnel_browser_profile_dir()
    running_proxy = _running_key_browser_proxy(profile_dir)
    if running_proxy is not None and running_proxy != (proxy_url or ""):
        return False, "browser_stale"
    argv = _chromium_launch_argv(exe, proxy_url, url, profile_dir)
    try:
        kwargs = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **kwargs,
        )
    except OSError:
        return False, "launch_failed"
    return True, "ok"


# 3.5.24: سقف سخت تست اتصال. پیش از این تست هیچ سقفی نداشت: انتظار
# قفل نردبان (تا ۴۲۰ ثانیه) + نردبان خودش + تلاش‌های دوبارهٔ موتور
# (هر درخواست تا ۹۰ ثانیه) روی هم دقیقه‌ها می‌شد، دکمه خاموش بود و
# نه لغو بود نه شمارش؛ برنامه قفل به نظر می‌رسید.
TEST_TIMEOUT_S = 120


class ApiTestWorker(QThread):
    done = pyqtSignal(bool, str)

    def __init__(self, cfg, timeout_s=TEST_TIMEOUT_S):
        super().__init__()
        self.cfg = dict(cfg)
        self.timeout_s = max(1, int(timeout_s))
        self._cancel_event = threading.Event()
        self._deadline = None
        # 3.6.4: نگه‌داری وضعیت از همین لحظه (زدن دکمهٔ تست روی
        # ترد رابط) گرفته می‌شود، نه وقتی ترد دیمن تست شروع شد؛
        # در فاصلهٔ شروع ترد، تیک مانیتور و تصمیم مسیر به برچسب
        # می‌رسیدند و نوسان دیده می‌شد. آزاد شدن در پایان واقعی
        # ترد تست است (لغو/سقف هم وضعیت میانی آزاد نمی‌کند).
        self._release_status_hold = \
            tunnel.TunnelManager.get().acquire_status_hold()

    def cancel(self):
        self._cancel_event.set()

    def _continue(self):
        return (not self._cancel_event.is_set()
                and (self._deadline is None
                     or time.monotonic() < self._deadline))

    def _run_test(self, box):
        # 3.6.3: برچسب اتصال حین تست نوسان نمی‌کند. حل مسیر و تلاش
        # اجباری تونل وضعیت‌های میانی می‌سازند (در حال بررسی،
        # مستقیم، دوباره در حال بررسی، اتصال امن) و تیک مانیتور هم
        # وسطشان منتشر می‌شد؛ نگه‌داری از لحظهٔ ساخت کارگر گرفته
        # شده و فقط وضعیت واقعی نهایی در پایان تست یک بار به
        # برچسب می‌رسد. لغو/سقف هم وضعیت میانی آزاد نمی‌کند.
        try:
            # 3.6.6: لغو/سقف پیش از شروع حل مسیر هم همان‌جا تمام
            # می‌شود؛ وگرنه ترد دیرشروع‌شده بعد از آزاد شدن
            # نگه‌داری، وضعیت میانی به برچسب می‌رساند.
            if not self._continue():
                raise CancelledError()
            # 3.6.6: بودجهٔ هر مرحله باقی‌ماندهٔ سقف کلی است، نه
            # سقف کامل برای هر مرحله؛ وگرنه حل مسیر + تست روی هم
            # از ۱۲۰ ثانیه می‌گذشتند و ترد رهاشده نگه‌داری برچسب
            # را دقیقه‌ها نگه می‌داشت.
            def _remaining():
                if self._deadline is None:
                    return self.timeout_s
                return max(1, int(self._deadline - time.monotonic()))
            engine = _make_engine_with_route(
                self.cfg, budget_s=_remaining(),
                lock_timeout_s=min(_remaining(), 30))
            engine.should_continue = self._continue
            engine.test_mode = True
            (ok, msg), _engine = _call_with_location_retry(
                self.cfg, engine, lambda e: e.test(),
                should_continue=self._continue,
                budget_s=_remaining(),
                lock_timeout_s=min(_remaining(), 30))
            box["result"] = (ok, msg)
        except BaseException as exc:  # noqa: BLE001
            box["error"] = exc
        finally:
            self._release_status_hold()

    def run(self):
        self._deadline = time.monotonic() + self.timeout_s
        box = {}
        # مثل لغو فوری ترجمه (3.5.20): کار واقعی در ترد دیمن است تا
        # لغو/سقف همان لحظه رابط را آزاد کند؛ ترد رهاشده به چک لغوی
        # موتور می‌خورد و تلاش تازه‌ای شروع نمی‌کند.
        worker = threading.Thread(target=self._run_test, args=(box,),
                                  daemon=True)
        worker.start()
        while worker.is_alive():
            worker.join(timeout=0.1)
            if self._cancel_event.is_set():
                self.done.emit(False, S("test_cancelled"))
                return
            if time.monotonic() >= self._deadline:
                self.done.emit(False, S(
                    "test_timeout", n=num(self.timeout_s)))
                return
        if "error" in box:
            exc = box["error"]
            if isinstance(exc, CancelledError) \
                    or self._cancel_event.is_set():
                self.done.emit(False, S("test_cancelled"))
            elif isinstance(exc, TimeoutError) \
                    and str(exc) == "tunnel-busy":
                self.done.emit(False, S("test_busy"))
            elif isinstance(exc, core.TranslationError):
                self.done.emit(False, str(exc))
            else:
                self.done.emit(False, S("test_failed_simple"))
            return
        ok, msg = box.get("result", (False, S("test_busy")))
        self.done.emit(ok, msg)



_DETACHED_WORKERS = []


class UpdaterWorker(QThread):
    """بررسی/آپدیت هسته‌های متصل در ترد جدا (3.4.19) — دانلود و تست
    سلامت تونل نباید رابط کاربری را قفل کند."""

    done = pyqtSignal(object)          # نتیجهٔ check یا update
    failed = pyqtSignal(str, bool)     # پیام، اختلال؟
    progress = pyqtSignal(str)         # مرحلهٔ جاری نصب (3.5.4)

    def __init__(self, action, engine_id=None):
        super().__init__()
        self.action = action
        self.engine_id = engine_id

    def run(self):
        try:
            manager = tunnel.TunnelManager.get()
            updater = updater_mod.CoreUpdater(
                vendor_dir=manager.updater_vendor_dir(),
                data_dir=core.config_dir(),
                tunnel_manager=manager,
                on_log=_log_monitor,
                on_progress=lambda stage: self.progress.emit(stage),
            )
            if self.action == "status":
                self.done.emit({"action": "status",
                                "rows": updater.status(),
                                "failure": updater.stored_failure() is not None})
            elif self.action == "check":
                self.done.emit({"action": "check", "rows": updater.check()})
            else:
                result = updater.update(self.engine_id)
                self.done.emit({"action": "update", "result": result,
                                "rows": updater.status()})
        except updater_mod.UpdateDisruption as exc:
            self.failed.emit(str(exc), True)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc), False)


class AiStructureWorker(QThread):
    """پاس اختیاری AI برای شناسایی عمیق‌تر ساختار کتاب (۱ درخواست)."""

    done = pyqtSignal(object, dict)   # job صاحب نمونه، ساختار ادغام‌شده
    failed = pyqtSignal(str)

    def __init__(self, cfg, sample, local_structure=None, job=None):
        super().__init__()
        self.cfg = dict(cfg)
        self.sample = sample
        self.local = local_structure
        self.job = job   # کتابی که این پاس برای آن است (ضد نشت بین کتاب‌ها)

    def run(self):
        try:
            merged, _engine = _call_with_location_retry(
                self.cfg, _make_engine_with_route(self.cfg),
                lambda engine: ai_structure_pass(
                    engine, self.sample, self.local,
                    direction=self.cfg.get("direction", "en2fa")))
            if merged:
                self.done.emit(self.job, merged)
            else:
                self.failed.emit("پاس AI چیزی برای افزودن برنگرداند.")
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"تشخیص ساختار با AI ناموفق بود:\n{exc}")


class SinglePageWorker(QThread):
    status = pyqtSignal(str)
    progress = pyqtSignal(int, int)
    partial = pyqtSignal(str)
    result_ready = pyqtSignal(str, str)   # متن ترجمه، دنبالهٔ کانتکست جدید
    failed = pyqtSignal(str)
    cancelled = pyqtSignal()

    def __init__(self, doc, page, cfg, direction, structure_block=None,
                 source_path=None, rich_context="", context_tail=""):
        super().__init__()
        self.doc = doc
        self.page = page
        self.cfg = dict(cfg)
        self.direction = direction
        self.structure_block = structure_block
        self.source_path = source_path
        self.rich_context = rich_context
        self.context_tail = context_tail
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def _continue(self):
        return not self._cancel

    def run(self):
        try:
            err = validate_config(self.cfg)
            if err:
                self.failed.emit(err)
                return
            engine = _make_engine_with_route(self.cfg)
            page_obj = self.doc.load_page(self.page)

            req_count = {"n": 0}

            def req_suffix():
                return (" — " + S("wk_requests", n=num(req_count["n"]))) \
                    if req_count["n"] else ""

            def on_prog(i, n):
                self.status.emit(
                    (S("wk_chunk", i=i, n=n) if n > 1 else S("wk_page"))
                    + req_suffix()
                )

            def on_requests(n):
                req_count["n"] = n
                self.status.emit(S("wk_page") + req_suffix())

            (text, tail, _source), engine = _call_with_location_retry(
                self.cfg, engine,
                lambda eng: translate_page(
                    eng, page_obj, self.cfg, self.direction,
                    context_tail=self.context_tail,
                    structure_block=self.structure_block,
                    on_progress=on_prog, on_partial=self.partial.emit,
                    on_requests=on_requests,
                    should_continue=self._continue,
                    source_path=self.source_path,
                    rich_context=self.rich_context,
                ),
                should_continue=self._continue,
                on_status=self.status.emit,
            )
            notice = core.pop_fallback_notice(engine)
            if notice:
                self.status.emit("⚠️ " + notice)
            self.result_ready.emit(text, tail)
        except CancelledError:
            self.cancelled.emit()
        except QuotaExhaustedError as exc:
            self.failed.emit(str(exc))
        except TranslationError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(S("unexpected", detail=exc))


class BatchWorker(QThread):
    page_status = pyqtSignal(str)
    page_progress = pyqtSignal(int, int)
    page_done = pyqtSignal(int, str)
    page_started = pyqtSignal(int)   # شروع هر صفحه — برای دنبال‌کردن زنده در نما
    paused = pyqtSignal()
    resumed = pyqtSignal()
    quota_paused = pyqtSignal(str)
    finished_batch = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, doc, cfg, job, start, end, direction, structure_block,
                 qc, delay, source_path=None, rich_context=""):
        super().__init__()
        self.doc = doc
        self.cfg = dict(cfg)
        self.cfg["request_delay_sec"] = float(delay or 0)  # تاخیر بین تکه‌ها هم اعمال شود
        self.job = job
        self.job.switch_direction(direction)
        self.start_page = start      # 0-based شامل
        self.end_page = end          # 0-based شامل
        self.direction = direction
        self.structure_block = structure_block
        self.qc = qc
        self.source_path = source_path
        self.rich_context = rich_context
        self.delay = float(delay or 0)
        self._run = threading.Event()
        self._run.set()
        self._cancel = False
        self._paused = False
        self._cfg_dirty = False   # تنظیمات ویرایش‌شده حین توقف
        self._stop_event = threading.Event()  # 3.5.21: سهمیه/خطا در حالت موازی

    # --- کنترل ---
    def is_paused(self):
        return self._paused

    def pause(self):
        self._run.clear()
        self._paused = True
        self.paused.emit()

    def resume(self):
        self._paused = False
        self._run.set()
        self.resumed.emit()

    def update_settings(self, cfg):
        """اعمال تنظیمات جدید حین توقف — موتور در صفحهٔ بعد بازساخته می‌شود."""
        self.cfg = dict(cfg)
        self.cfg["request_delay_sec"] = self.delay
        self._cfg_dirty = True

    def cancel(self):
        self._cancel = True
        self._run.set()

    def _continue(self):
        """ایست بین تکه‌ها هنگام توقف؛ لغو را فوراً اعمال می‌کند."""
        while not self._run.is_set():
            if self._cancel:
                return False
            time.sleep(0.1)
        return not self._cancel

    def _sleep(self, seconds):
        end_at = time.time() + seconds
        while time.time() < end_at:
            if not self._continue():
                raise CancelledError()
            time.sleep(0.1)

    def _page_continue(self):
        return self._continue() and not self._stop_event.is_set()

    def _one_page(self, page, engine, doc, context):
        """ترجمهٔ یک صفحه؛ (متن، دنبالهٔ کانتکست) برمی‌گرداند."""
        page_obj = doc.load_page(page)
        self.page_started.emit(page)
        req_count = {"n": 0}
        req_lock = threading.Lock()

        def req_suffix():
            return (" — " + S("wk_requests", n=num(req_count["n"]))) \
                if req_count["n"] else ""

        def on_prog(i, n, page=page):
            self.page_status.emit(
                S("wk_page_chunk", p=page + 1, i=i, n=n) + req_suffix())

        def on_requests(n, page=page):
            with req_lock:
                req_count["n"] = n
            self.page_status.emit(
                S("wk_page_working", p=page + 1) + req_suffix())

        streamed_chars = {"n": 0}

        def on_partial(text, page=page):
            with req_lock:
                streamed_chars["n"] += len(text or "")
                count = streamed_chars["n"]
            self.page_status.emit(S(
                "wk_page_streaming", p=page + 1,
                n=num(count)) + req_suffix())

        (text, tail, source), engine = _call_with_location_retry(
            self.cfg, engine,
            lambda eng: translate_page(
                eng, page_obj, self.cfg, self.direction,
                context_tail=context,
                structure_block=self.structure_block,
                on_progress=on_prog, on_partial=on_partial,
                on_requests=on_requests,
                should_continue=self._page_continue,
                source_path=self.source_path,
                rich_context=self.rich_context,
            ),
            should_continue=self._page_continue,
            on_status=self.page_status.emit,
        )
        notice = core.pop_fallback_notice(engine)
        if notice:
            self.page_status.emit("⚠️ " + notice)
        # در حالت حداکثری بازبینی داخل translate_page انجام شده؛
        # QC جدا فقط برای حالت سریع است تا درخواست سوم ساخته نشود.
        if (self.qc and source
                and core.quality_mode_of(self.cfg) == "fast"):
            if not self._page_continue():
                raise CancelledError()
            self.page_status.emit(S("wk_qc", p=page + 1))
            text = review_translation(
                engine, source, text, self.direction, self.cfg)
        return text, tail, engine

    def run(self):
        done_this_run = 0
        try:
            todo = self.job.missing_pages(self.start_page, self.end_page)
            total_todo = len(todo)
            if total_todo == 0:
                self.finished_batch.emit(S("wk_all_done"))
                return
            initial_context = self.job.context_tail
            self.page_progress.emit(0, total_todo)

            # 3.6.18 (دستور مالک): ترجمهٔ کل کتاب صفحه‌به‌صفحه و
            # به ترتیب است، برای هر سه درگاه OpenAI و Claude و
            # Gemini و موتور لوکال. صفحهٔ بعد فقط وقتی شروع
            # می‌شود که صفحهٔ فعلی کامل ترجمه، ذخیره و تحویل شده
            # باشد؛ برنامه وسط ترجمهٔ یک صفحه آن را ول نمی‌کند و
            # سراغ صفحهٔ دیگر نمی‌رود. دنبالهٔ کانتکست هم از همان
            # صفحهٔ قبلی می‌آید، نه از ابتدای اجرا. (موازی‌سازی
            # 3.5.21 صفحه‌ها را با هم شروع می‌کرد و صفحهٔ ۹۵ پیش
            # از کامل شدن ۹۳ و ۹۴ دیده می‌شد.)
            engine = _make_engine_with_route(self.cfg)
            context = initial_context
            for page in todo:
                if not self._continue():
                    raise CancelledError()
                if self._cfg_dirty:
                    engine = _make_engine_with_route(self.cfg)
                    self._cfg_dirty = False
                # موتور برگشتی همان موتور زنده است؛ اگر تونل وسط
                # صفحه افتاده و بازسازی شده باشد، صفحهٔ بعد با
                # موتور تازه ادامه پیدا می‌کند نه پروکسی مرده.
                text, context, engine = self._one_page(
                    page, engine, self.doc, context)
                # ذخیره پیش از تحویل و پیش از شروع صفحهٔ بعد؛ اگر
                # تونل وسط صفحهٔ بعد بیفتد، این صفحه سر جایش است.
                self.job.set(page, text)
                self.job.context_tail = context
                self.job.save()
                self.page_done.emit(page, text)
                done_this_run += 1
                self.page_progress.emit(done_this_run, total_todo)
                if self.delay > 0:
                    self._sleep(self.delay)

            remaining = len(self.job.missing_pages(
                self.start_page, self.end_page))
            msg = S("wk_done", n=done_this_run)
            if remaining:
                msg += S("wk_remaining", n=remaining)
            self.finished_batch.emit(msg)

        except CancelledError:
            self.finished_batch.emit(S("wk_cancelled", n=done_this_run))
        except QuotaExhaustedError as exc:
            self.quota_paused.emit(f"{exc}" + S("wk_quota_suffix"))
        except TranslationError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(S("unexpected", detail=exc))

# ============================== دیالوگ تنظیمات ==============================

class _AdvGroupHeader(QWidget):
    """سرگروه تاشوی تب پیشرفته (3.5.2).

    قبلاً یک QToolButton با متن و فلش بود؛ در چیدمان راست‌به‌چپ فلش
    روی متن می‌افتاد و جهتش هم برعکس بود. حالا فلش و عنوان دو ویجت
    جدا در یک ردیف‌اند: فلش در خانهٔ ثابت خودش، عنوان کنارش، بدون
    هیچ هم‌پوشانی در هر دو جهت. کل ردیف قابل کلیک و با صفحه‌کلید
    (Space/Enter) قابل باز و بسته کردن است.
    """

    toggled = pyqtSignal(bool)

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setObjectName("advHeader")
        self.setAccessibleName(title)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._checked = False
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 10, 12, 10)
        row.setSpacing(8)
        self._arrow = QToolButton()
        self._arrow.setObjectName("advArrow")
        self._arrow.setFixedSize(20, 20)
        self._arrow.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._arrow.clicked.connect(lambda: self.setChecked(not self._checked))
        self._title = QLabel(title)
        self._title.setObjectName("advHeaderText")
        row.addWidget(self._arrow)
        row.addWidget(self._title)
        row.addStretch(1)
        self._sync_arrow()

    def _sync_arrow(self):
        if self._checked:
            self._arrow.setArrowType(Qt.ArrowType.DownArrow)
        elif QApplication.layoutDirection() == Qt.LayoutDirection.RightToLeft:
            self._arrow.setArrowType(Qt.ArrowType.LeftArrow)
        else:
            self._arrow.setArrowType(Qt.ArrowType.RightArrow)

    def isChecked(self):
        return self._checked

    def setChecked(self, on):
        on = bool(on)
        if on == self._checked:
            return
        self._checked = on
        self._sync_arrow()
        self.toggled.emit(on)

    def text(self):
        return self._title.text()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setChecked(not self._checked)
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return,
                           Qt.Key.Key_Enter):
            self.setChecked(not self._checked)
            event.accept()
            return
        super().keyPressEvent(event)


class SettingsDialog(QDialog):
    saved = pyqtSignal(dict)

    def __init__(self, cfg, parent=None, job=None):
        super().__init__(parent)
        self.setObjectName("settingsDialog")
        self.setWindowTitle(S("settings"))
        self.setMinimumWidth(560)
        self.cfg = core.switch_provider(
            dict(cfg), cfg.get("provider", "gemini")
        )
        self.job = job   # فایلِ باز جاری (برای ویرایشگر تمپلیت)
        self._test_worker = None
        self._key_page_worker = None
        # موتورِ لحظهٔ کلیک «دریافت کلید» (K6: اگر کاربر وسط اتصال
        # موتور را عوض کند، صفحهٔ موتورِ لحظهٔ کلیک باز می‌شود)؛
        # _close_pending یعنی کاربر وسط اتصال پنجره را بست و بسته‌شدن
        # تا پایان ترد به تعویق افتاده است (K1).
        self._key_page_provider = None
        self._key_page_cancelled = False
        self._close_pending = False
        self._upd_close_pending = False
        self._provider = self.cfg.get("provider", "gemini")
        # آدرس دلخواه Anthropic که موقع برگشت از حالت پیش‌فرض حفظ می‌شود.
        self._anthropic_custom_url = ""
        self._theme_mode = effective_theme(cfg)

        # پنجره نباید از صفحه بزرگ‌تر شود (گزارش کاربران: رفتن زیر تسک‌بار):
        # ارتفاع سقف‌دار + محتوای اسکرول‌دار، با دکمه‌های ثابت در پایین.
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail_h = screen.availableGeometry().height()
            self.setMaximumHeight(max(420, avail_h - 30))
            self.resize(720, min(840, max(420, avail_h - 30)))

        outer = QVBoxLayout(self)
        # --- تب‌های تنظیمات (3.4.3): عمومی / اتصال / کلیدها / پیشرفته ---
        self._tabs = QTabWidget()
        self._tab_general = QWidget()
        self._lay_general = QVBoxLayout(self._tab_general)
        self._lay_general.setContentsMargins(4, 4, 4, 4)
        self._lay_general.setSpacing(12)
        self._tab_connection = QWidget()
        self._lay_conn = QVBoxLayout(self._tab_connection)
        self._lay_conn.setContentsMargins(4, 4, 4, 4)
        self._lay_conn.setSpacing(12)
        self._tab_keys = QWidget()
        self._lay_keys = QVBoxLayout(self._tab_keys)
        self._lay_keys.setContentsMargins(4, 4, 4, 4)
        self._lay_keys.setSpacing(12)
        self._tab_advanced = QWidget()
        self._lay_adv = QVBoxLayout(self._tab_advanced)
        self._lay_adv.setContentsMargins(8, 8, 8, 8)
        self._lay_adv.setSpacing(10)
        # ترتیب تب‌ها از پرکاربرد به کم‌کاربرد: ترجمه، کلید، اتصال، پیشرفته
        self._tabs.addTab(self._tab_general, S("settings_tab_general"))
        self._tabs.addTab(self._tab_keys, S("settings_tab_keys"))
        self._tabs.addTab(self._tab_connection, S("settings_tab_connection"))
        self._tabs.addTab(self._tab_advanced, S("settings_tab_advanced"))

        # چیدمان بخش‌ها از پیش و با ترتیب ثابت ساخته می‌شود تا هر بلوک
        # در جای منطقی خودش بنشیند، هرچند کد ساختش جای دیگری است.
        def _section(parent_layout):
            lay = QVBoxLayout()
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(8)
            parent_layout.addLayout(lay)
            return lay

        self._sec_engine = _section(self._lay_general)
        self._sec_quality = _section(self._lay_general)
        self._sec_structure = _section(self._lay_general)
        self._sec_key = _section(self._lay_keys)
        self._sec_service = _section(self._lay_keys)
        self._conn_top = _section(self._lay_conn)
        self._conn_local = _section(self._lay_conn)

        # تب پیشرفته: گروه‌های جمع‌شده؛ کاربر فقط وقتی لازم دارد بازشان می‌کند.
        self._adv_groups = {}

        def _adv_group(name, title_key):
            # هر گروه یک قاب جدا با سرگروه تمام‌عرض است؛ بدنه زیر
            # عنوان و با تورفتگی از سمت شروع (راست در فارسی) می‌نشیند.
            frame = QFrame()
            frame.setObjectName("advGroup")
            frame_lay = QVBoxLayout(frame)
            frame_lay.setContentsMargins(0, 0, 0, 0)
            frame_lay.setSpacing(0)
            header = _AdvGroupHeader(S(title_key))
            body = QWidget()
            body_lay = QVBoxLayout(body)
            rtl = (QApplication.layoutDirection()
                   == Qt.LayoutDirection.RightToLeft)
            body_lay.setContentsMargins(
                14, 2, 40, 14) if rtl else body_lay.setContentsMargins(
                40, 2, 14, 14)
            body_lay.setSpacing(8)
            body.setVisible(False)
            header.toggled.connect(body.setVisible)
            frame_lay.addWidget(header)
            frame_lay.addWidget(body)
            self._lay_adv.addWidget(frame)
            self._adv_groups[name] = header
            return body_lay

        hint_color_adv = "#a39e93" if self._theme_mode == "dark" else "#64748b"
        lbl_adv_hint = QLabel(S("adv_hint"))
        lbl_adv_hint.setWordWrap(True)
        lbl_adv_hint.setStyleSheet(
            f"color: {hint_color_adv}; font-size: 9pt;")
        self._lay_adv.addWidget(lbl_adv_hint)
        self._grp_appearance = _adv_group("appearance", "appearance_section")
        self._grp_advconn = _adv_group("advconn", "adv_connection_section")
        self._advconn_main = _section(self._grp_advconn)
        self._advconn_proxy = _section(self._grp_advconn)
        self._advconn_tail = _section(self._grp_advconn)
        self._advconn_reset = _section(self._grp_advconn)
        self._grp_updater = _adv_group("updater", "upd_section")
        self._grp_data = _adv_group("data", "data_section")
        content = QWidget()
        content.setObjectName("settingsContent")
        content.setAutoFillBackground(True)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(12)
        layout.addWidget(self._tabs)
        layout.addStretch(1)
        self._content_layout = layout

        # --- موتور و مدل ---
        self._sec_engine.addWidget(section_label(
            S("engine_section"), dark=(self._theme_mode == "dark")
        ))
        row = QHBoxLayout()
        row.addWidget(QLabel(S("engine_label")))
        self.combo_provider = QComboBox()
        # 3.4.18: نام یکتا برای اتوماسیون (agent-desktop در 3.4.17
        # سه کرکرهٔ بی‌نامِ یکسان دید و AMBIGUOUS_TARGET داد؛ انتخاب
        # Gemini از راه GUI ممکن نشد).
        self.combo_provider.setObjectName("comboProvider")
        self.combo_provider.setAccessibleName("provider")
        self.combo_provider.addItem(S("provider_gemini"), "gemini")
        self.combo_provider.addItem(S("provider_openai"), "openai")
        self.combo_provider.addItem(S("provider_anthropic"), "anthropic")
        provider = self.cfg.get("provider", "gemini")
        for i in range(self.combo_provider.count()):
            if self.combo_provider.itemData(i) == provider:
                self.combo_provider.setCurrentIndex(i)
                break
        self.combo_provider.currentIndexChanged.connect(self._on_provider_changed)
        row.addWidget(self.combo_provider, 1)
        self._sec_engine.addLayout(row)

        # --- آدرس endpoint: پروفایل جدا برای OpenAI-compatible و Gemini ---
        hint_color = "#a39e93" if self._theme_mode == "dark" else "#64748b"
        self.row_base = QHBoxLayout()
        self.lbl_base = QLabel(S("base_label"))
        self.txt_base = QLineEdit(self.cfg.get("base_url", ""))
        self.txt_base.setPlaceholderText("http://localhost:11434/v1")
        # کرکرهٔ سرور Anthropic: پیش‌فرض (مستقیم) یا آدرس دلخواه؛ فقط در
        # حالت دلخواه فیلد آدرس قابل ویرایش است.
        self.combo_anthropic_base = QComboBox()
        self.combo_anthropic_base.setObjectName("comboAnthropicBase")
        self.combo_anthropic_base.setAccessibleName("anthropic-base")
        self.combo_anthropic_base.addItem(S("anthropic_base_default"), "default")
        self.combo_anthropic_base.addItem(S("anthropic_base_custom"), "custom")
        self.combo_anthropic_base.currentIndexChanged.connect(
            self._on_anthropic_base_mode_changed)
        self.row_base.addWidget(self.lbl_base)
        self.row_base.addWidget(self.combo_anthropic_base)
        self.row_base.addWidget(self.txt_base, 1)
        self._sec_service.addWidget(section_label(
            S("service_section"), dark=(self._theme_mode == "dark")
        ))
        self._sec_service.addLayout(self.row_base)
        self.lbl_gemini_hint = QLabel(S("gemini_endpoint_hint"))
        self.lbl_gemini_hint.setWordWrap(True)
        self.lbl_gemini_hint.setStyleSheet(f"color: {hint_color}; font-size: 9pt;")
        self._sec_service.addWidget(self.lbl_gemini_hint)
        proxy_row = QHBoxLayout()
        self.lbl_gemini_proxy = QLabel(S("gemini_proxy_label"))
        self.txt_gemini_proxy = QLineEdit(self.cfg.get("gemini_proxy", ""))
        self.txt_gemini_proxy.setPlaceholderText(S("gemini_proxy_ph"))
        proxy_row.addWidget(self.lbl_gemini_proxy)
        proxy_row.addWidget(self.txt_gemini_proxy, 1)
        self._advconn_proxy.addLayout(proxy_row)
        self.lbl_gemini_proxy_hint = QLabel(S("gemini_proxy_hint"))
        self.lbl_gemini_proxy_hint.setWordWrap(True)
        self.lbl_gemini_proxy_hint.setStyleSheet(f"color: {hint_color}; font-size: 9pt;")
        self._advconn_proxy.addWidget(self.lbl_gemini_proxy_hint)

        # --- اتصال امن (تونل Aether؛ بدون هیچ فیلد فنی در جریان اصلی) ---
        self._conn_top.addWidget(section_label(
            S("tunnel_section"), dark=(self._theme_mode == "dark")
        ))
        tunnel_cfg = tunnel.normalize_tunnel(self.cfg.get("tunnel"))
        self.chk_tunnel = QCheckBox(S("tunnel_toggle"))
        self.chk_tunnel.setObjectName("chkTunnel")
        self.chk_tunnel.setAccessibleName("tunnel-toggle")
        self.chk_tunnel.setChecked(tunnel_cfg["mode"] != "direct")
        self.chk_tunnel.toggled.connect(self._on_tunnel_toggle_changed)
        self._conn_top.addWidget(self.chk_tunnel)
        self.lbl_tunnel_hint = QLabel(S("tunnel_toggle_hint"))
        self.lbl_tunnel_hint.setWordWrap(True)
        self.lbl_tunnel_hint.setStyleSheet(f"color: {hint_color}; font-size: 9pt;")
        self._conn_top.addWidget(self.lbl_tunnel_hint)

        # 3.4.17: «تونل برای لوکال‌هاست» — گزینهٔ عمومی و اختیاری؛
        # پیش‌فرض خاموش. با حالت direct تناقض دارد، پس با خاموش بودن
        # تاگل اصلی غیرفعال می‌شود (_apply_tunnel_advanced_enabled).
        self.chk_tunnel_local = QCheckBox(S("tunnel_local"))
        self.chk_tunnel_local.setObjectName("chkTunnelLocal")
        self.chk_tunnel_local.setAccessibleName("tunnel-for-localhost")
        self.chk_tunnel_local.setChecked(bool(tunnel_cfg["local_tunnel"]))
        self._conn_local.addWidget(self.chk_tunnel_local)
        self.lbl_tunnel_local_hint = QLabel(S("tunnel_local_hint"))
        self.lbl_tunnel_local_hint.setWordWrap(True)
        self.lbl_tunnel_local_hint.setStyleSheet(
            f"color: {hint_color}; font-size: 9pt;")
        self._conn_local.addWidget(self.lbl_tunnel_local_hint)

        # پیشرفته: حالت‌ها + سایفون + کشور خروجی + بازگردانی پیش‌فرض
        self.lbl_tunnel_adv = QLabel(S("tunnel_advanced"))
        self.lbl_tunnel_adv.setStyleSheet(f"color: {hint_color}; font-size: 9pt;")
        self._advconn_main.addWidget(self.lbl_tunnel_adv)
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel(S("tunnel_mode_label")))
        self.combo_tunnel_mode = QComboBox()
        self.combo_tunnel_mode.setObjectName("comboTunnelMode")
        self.combo_tunnel_mode.setAccessibleName("tunnel-mode")
        self.combo_tunnel_mode.addItem(S("tunnel_mode_auto"), "auto")
        self.combo_tunnel_mode.addItem(S("tunnel_mode_tunnel"), "tunnel")
        self.combo_tunnel_mode.addItem(S("tunnel_mode_direct"), "direct")
        for i in range(self.combo_tunnel_mode.count()):
            if self.combo_tunnel_mode.itemData(i) == tunnel_cfg["mode"]:
                self.combo_tunnel_mode.setCurrentIndex(i)
                break
        mode_row.addWidget(self.combo_tunnel_mode, 1)
        self._conn_top.addLayout(mode_row)
        self.chk_tunnel_psiphon = QCheckBox(S("tunnel_psiphon"))
        self.chk_tunnel_psiphon.setObjectName("chkTunnelPsiphon")
        self.chk_tunnel_psiphon.setAccessibleName("tunnel-psiphon")
        self.chk_tunnel_psiphon.setChecked(bool(tunnel_cfg["psiphon"]))
        self.chk_tunnel_psiphon.toggled.connect(
            self._on_tunnel_psiphon_changed)
        self._advconn_main.addWidget(self.chk_tunnel_psiphon)
        self.lbl_tunnel_psiphon_hint = QLabel(S("tunnel_psiphon_hint"))
        self.lbl_tunnel_psiphon_hint.setWordWrap(True)
        self.lbl_tunnel_psiphon_hint.setStyleSheet(
            f"color: {hint_color}; font-size: 9pt;")
        self._advconn_main.addWidget(self.lbl_tunnel_psiphon_hint)
        region_row = QHBoxLayout()
        self.lbl_tunnel_region = QLabel(S("tunnel_region_label"))
        self.txt_tunnel_region = QLineEdit(tunnel_cfg["region"])
        self.txt_tunnel_region.setPlaceholderText(S("tunnel_region_ph"))
        self.txt_tunnel_region.setMaxLength(2)
        region_row.addWidget(self.lbl_tunnel_region)
        region_row.addWidget(self.txt_tunnel_region, 1)
        self._advconn_main.addLayout(region_row)
        self.btn_tunnel_reset = QPushButton(S("tunnel_reset"))
        self.btn_tunnel_reset.clicked.connect(self._on_tunnel_reset)
        self._advconn_reset.addWidget(self.btn_tunnel_reset)
        # نشانی اتصال امن برای تنظیم دستی مرورگر — همیشه دیده می‌شود
        # (فایرفاکس/مرورگر ناشناخته فقط از همین راه می‌رسند).
        addr_row = QHBoxLayout()
        addr_row.addWidget(QLabel(S("tunnel_browser_addr_label")))
        self.lbl_tunnel_browser_addr = QLabel(S("tunnel_browser_addr_none"))
        self.lbl_tunnel_browser_addr.setWordWrap(True)
        self.lbl_tunnel_browser_addr.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        # 3.6.16 cursor contract: selectable labels are not text inputs,
        # so they keep the normal arrow (selection still works).
        self.lbl_tunnel_browser_addr.setCursor(Qt.CursorShape.ArrowCursor)
        addr_row.addWidget(self.lbl_tunnel_browser_addr, 1)
        self.btn_copy_browser_addr = QPushButton(S("tunnel_browser_addr_copy"))
        # تا وقتی نشانی واقعی نیامده دکمه خاموش است؛ تازه‌سازی بعد از
        # نمایش (3.5.2: با تأخیر) اگر تونل بالا بود روشنش می‌کند.
        self.btn_copy_browser_addr.setEnabled(False)
        self.btn_copy_browser_addr.clicked.connect(self._on_copy_browser_address)
        addr_row.addWidget(self.btn_copy_browser_addr)
        self._advconn_tail.addLayout(addr_row)
        self.lbl_browser_manual_hint = QLabel("")
        self.lbl_browser_manual_hint.setWordWrap(True)
        self.lbl_browser_manual_hint.setStyleSheet(
            f"color: {hint_color}; font-size: 9pt;")
        self.lbl_browser_manual_hint.setVisible(False)
        self._advconn_tail.addWidget(self.lbl_browser_manual_hint)
        self.btn_clear_browser_profile = QPushButton(S("browser_profile_clear"))
        self.btn_clear_browser_profile.clicked.connect(
            self._on_clear_browser_profile)
        self._advconn_tail.addWidget(self.btn_clear_browser_profile)
        self._apply_tunnel_advanced_enabled()

        # --- کلید دسترسی ---
        self._sec_key.addWidget(section_label(
            S("key_section"), dark=(self._theme_mode == "dark")
        ))
        self.row_api = QHBoxLayout()
        self.row_api.addWidget(QLabel(S("api_label")))
        self.txt_api = QLineEdit(self.cfg.get("api_key", ""))
        self.txt_api.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_api.setPlaceholderText(S("key_ph_gemini"))
        self.chk_show = QCheckBox(S("show_key"))
        self.chk_show.toggled.connect(
            lambda on: self.txt_api.setEchoMode(
                QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password
            )
        )
        self.row_api.addWidget(self.txt_api, 1)
        self.row_api.addWidget(self.chk_show)
        self._sec_key.addLayout(self.row_api)

        # --- نشانی صفحهٔ دریافت کلید (فقط موتور سازگار با OpenAI) ---
        self.row_key_url = QHBoxLayout()
        self.lbl_key_url = QLabel(S("key_page_url_label"))
        self.row_key_url.addWidget(self.lbl_key_url)
        self.txt_key_url = QLineEdit(self.cfg.get("key_url", ""))
        self.txt_key_url.setPlaceholderText(S("key_page_url_ph"))
        self.txt_key_url.textChanged.connect(self._on_key_url_changed)
        self.row_key_url.addWidget(self.txt_key_url, 1)
        self._sec_service.addLayout(self.row_key_url)
        self.lbl_key_url_hint = QLabel(S("key_page_url_hint"))
        self.lbl_key_url_hint.setWordWrap(True)
        self.lbl_key_url_hint.setStyleSheet(
            f"color: {hint_color}; font-size: 9pt;")
        self._sec_service.addWidget(self.lbl_key_url_hint)

        # --- دریافت کلید (صفحهٔ ساخت کلید از راه اتصال امن) ---
        self.row_get_key = QHBoxLayout()
        self.btn_get_key = QPushButton(S("get_key_gemini"))
        self.btn_get_key.clicked.connect(self._on_get_key_clicked)
        self.row_get_key.addWidget(self.btn_get_key)
        self.lbl_key_hint = QLabel(S("get_key_hint"))
        self.lbl_key_hint.setWordWrap(True)
        self.lbl_key_hint.setStyleSheet(f"color: {hint_color}; font-size: 9pt;")
        self.row_get_key.addWidget(self.lbl_key_hint, 1)
        self.btn_enable_tunnel = QPushButton(S("get_key_enable_tunnel"))
        self.btn_enable_tunnel.clicked.connect(
            self._on_enable_tunnel_for_key_page)
        self.btn_enable_tunnel.setVisible(False)
        self.row_get_key.addWidget(self.btn_enable_tunnel)
        self.btn_open_direct = QPushButton(S("get_key_open_direct"))
        self.btn_open_direct.clicked.connect(self._on_open_key_page_direct)
        self.btn_open_direct.setVisible(False)
        self.row_get_key.addWidget(self.btn_open_direct)
        self.btn_cancel_key_page = QPushButton(S("get_key_cancel"))
        self.btn_cancel_key_page.clicked.connect(self._on_cancel_key_page)
        self.btn_cancel_key_page.setVisible(False)
        self.row_get_key.addWidget(self.btn_cancel_key_page)
        self._sec_key.addLayout(self.row_get_key)

        # --- مدل ---
        self.row_model = QHBoxLayout()
        self.row_model.addWidget(QLabel(S("model_label")))
        self.txt_model = QLineEdit(self.cfg.get("model", ""))
        self.row_model.addWidget(self.txt_model, 1)
        self._sec_engine.addLayout(self.row_model)

        # راهنمای سرور لوکال (فقط برای موتور سازگار با OpenAI دیده می‌شود)
        self.lbl_local_hint = QLabel(S("local_hint"))
        self.lbl_local_hint.setWordWrap(True)
        hint_color = "#a39e93" if self._theme_mode == "dark" else "#64748b"
        self.lbl_local_hint.setStyleSheet(f"color: {hint_color}; font-size: 9pt;")
        self._sec_service.addWidget(self.lbl_local_hint)

        self.lbl_anthropic_hint = QLabel(S("anthropic_hint"))
        self.lbl_anthropic_hint.setWordWrap(True)
        self.lbl_anthropic_hint.setStyleSheet(f"color: {hint_color}; font-size: 9pt;")
        self._sec_service.addWidget(self.lbl_anthropic_hint)

        self.lbl_encrypt = QLabel(S("encrypt_note"))
        self.lbl_encrypt.setStyleSheet(f"color: {hint_color}; font-size: 9pt;")
        self._lay_keys.addWidget(self.lbl_encrypt)

        data_row = QHBoxLayout()
        self.lbl_data_dir = QLabel(core.config_dir())
        # مسیر طولانی نباید عرض تب پیشرفته را از پنجره بزرگ‌تر کند.
        self.lbl_data_dir.setWordWrap(True)
        dir_color = "#b3aea0" if self._theme_mode == "dark" else "#57534a"
        self.lbl_data_dir.setStyleSheet(
            f"color: {dir_color}; font-size: 9pt; font-family: Consolas, monospace;"
        )
        self.lbl_data_dir.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.lbl_data_dir.setCursor(Qt.CursorShape.ArrowCursor)
        data_row.addWidget(self.lbl_data_dir, 1)
        self.btn_open_data = QPushButton(S("open_folder"))
        self.btn_open_data.setToolTip(S("open_folder_tip"))
        self.btn_open_data.clicked.connect(self.open_data_folder)
        data_row.addWidget(self.btn_open_data)
        self._grp_data.addLayout(data_row)

        # --- تم ---
        theme_row = QHBoxLayout()
        theme_row.addWidget(QLabel(S("theme_label")))
        self.combo_theme = QComboBox()
        self.combo_theme.setObjectName("comboTheme")
        self.combo_theme.setAccessibleName("theme")
        self.combo_theme.addItem(S("theme_system"), "system")
        self.combo_theme.addItem(S("theme_dark"), "dark")
        self.combo_theme.addItem(S("theme_light"), "light")
        wanted = self.cfg.get("theme", "system")
        for i in range(self.combo_theme.count()):
            if self.combo_theme.itemData(i) == wanted:
                self.combo_theme.setCurrentIndex(i)
                break
        theme_row.addWidget(self.combo_theme, 1)
        self._grp_appearance.addLayout(theme_row)

        # --- زبان رابط کاربری ---
        lang_row = QHBoxLayout()
        lang_row.addWidget(QLabel(S("ui_lang_label")))
        self.combo_ui_lang = QComboBox()
        self.combo_ui_lang.setObjectName("comboUiLang")
        self.combo_ui_lang.setAccessibleName("ui-language")
        self.combo_ui_lang.addItem("فارسی", "fa")
        self.combo_ui_lang.addItem("English", "en")
        self.combo_ui_lang.addItem("العربية", "ar")
        wanted_lang = self.cfg.get("ui_lang", "fa")
        for i in range(self.combo_ui_lang.count()):
            if self.combo_ui_lang.itemData(i) == wanted_lang:
                self.combo_ui_lang.setCurrentIndex(i)
                break
        lang_row.addWidget(self.combo_ui_lang, 1)
        self._grp_appearance.addLayout(lang_row)
        lbl_lang_hint = QLabel(S("ui_lang_hint"))
        lbl_lang_hint.setWordWrap(True)
        lbl_lang_hint.setStyleSheet(f"color: {hint_color}; font-size: 9pt;")
        self._grp_appearance.addWidget(lbl_lang_hint)

        # --- کیفیت ترجمه (3.5.0) ---
        self._sec_quality.addWidget(section_label(
            S("quality_section"), dark=(self._theme_mode == "dark")
        ))
        quality_row = QHBoxLayout()
        quality_row.addWidget(QLabel(S("quality_label")))
        self.combo_quality = QComboBox()
        self.combo_quality.setObjectName("comboQuality")
        self.combo_quality.setAccessibleName("quality-mode")
        self.combo_quality.addItem(S("quality_max"), "max")
        self.combo_quality.addItem(S("quality_fast"), "fast")
        wanted_quality = core.quality_mode_of(self.cfg)
        for i in range(self.combo_quality.count()):
            if self.combo_quality.itemData(i) == wanted_quality:
                self.combo_quality.setCurrentIndex(i)
                break
        quality_row.addWidget(self.combo_quality, 1)
        self._sec_quality.addLayout(quality_row)
        lbl_quality_hint = QLabel(S("quality_hint"))
        lbl_quality_hint.setWordWrap(True)
        lbl_quality_hint.setStyleSheet(f"color: {hint_color}; font-size: 9pt;")
        self._sec_quality.addWidget(lbl_quality_hint)
        self.chk_gemini_fallback = QCheckBox(S("gemini_fallback_chk"))
        self.chk_gemini_fallback.setObjectName("chkGeminiFallback")
        self.chk_gemini_fallback.setChecked(
            bool(self.cfg.get("gemini_fallback", True)))
        self._sec_quality.addWidget(self.chk_gemini_fallback)

        # --- ساختار کتاب / تمپلیت (سه سوییچ جداگانه) ---
        self._sec_structure.addWidget(section_label(
            S("structure_section"), dark=(self._theme_mode == "dark")
        ))

        self.chk_struct_auto = QCheckBox(S("struct_auto"))
        self.chk_struct_auto.setChecked(bool(self.cfg.get("structure_auto", True)))
        self._sec_structure.addWidget(self.chk_struct_auto)

        self.chk_struct_ai = QCheckBox(S("struct_ai"))
        self.chk_struct_ai.setChecked(bool(self.cfg.get("structure_ai", True)))
        self._sec_structure.addWidget(self.chk_struct_ai)

        self.chk_struct_editor = QCheckBox(S("struct_editor"))
        self.chk_struct_editor.setChecked(bool(self.cfg.get("structure_editor", True)))
        self._sec_structure.addWidget(self.chk_struct_editor)

        self.editor_widget = QWidget()
        ev = QVBoxLayout(self.editor_widget)
        ev.setContentsMargins(4, 8, 4, 0)
        ev.setSpacing(6)
        ev.addWidget(QLabel(S("headings_label")))
        self.txt_headings = QTextEdit()
        self.txt_headings.setFixedHeight(84)
        self.txt_headings.setPlaceholderText(S("headings_ph"))
        ev.addWidget(self.txt_headings)
        ev.addWidget(QLabel(S("labels_label")))
        self.txt_labels = QTextEdit()
        self.txt_labels.setFixedHeight(64)
        self.txt_labels.setPlaceholderText(S("labels_ph"))
        ev.addWidget(self.txt_labels)
        self.lbl_editor_hint = QLabel("")
        self.lbl_editor_hint.setWordWrap(True)
        self.lbl_editor_hint.setStyleSheet(f"color: {hint_color}; font-size: 9pt;")
        ev.addWidget(self.lbl_editor_hint)

        if self.job and self.job.structure:
            self.txt_headings.setPlainText(
                "\n".join(self.job.structure.get("headings", []))
            )
            self.txt_labels.setPlainText(
                "\n".join(self.job.structure.get("labels", []))
            )
        if self.job:
            self.lbl_editor_hint.setText(S("editor_hint_job"))
        else:
            self.lbl_editor_hint.setText(S("editor_hint_nojob"))
            self.txt_headings.setEnabled(False)
            self.txt_labels.setEnabled(False)
        self.chk_struct_editor.toggled.connect(self.editor_widget.setVisible)
        self.editor_widget.setVisible(self.chk_struct_editor.isChecked())
        self._sec_structure.addWidget(self.editor_widget)

        # --- هسته‌های متصل و آپدیت آن‌ها (3.4.19) ---
        pass  # عنوان گروه جمع‌شدهٔ آپدیت همان upd_section است
        self.lbl_upd_failure = QLabel(S("upd_failure_banner"))
        self.lbl_upd_failure.setWordWrap(True)
        self.lbl_upd_failure.setStyleSheet(
            "color: #b91c1c; font-size: 9pt; font-weight: bold;")
        self.lbl_upd_failure.setVisible(False)
        self._grp_updater.addWidget(self.lbl_upd_failure)
        self._upd_rows = {}
        for engine_id, label_key in (("aether", "upd_aether"),
                                     ("psiphon_servers", "upd_psiphon")):
            row = QHBoxLayout()
            lbl_name = QLabel(S(label_key))
            lbl_state = QLabel("")
            lbl_state.setStyleSheet(f"color: {hint_color}; font-size: 9pt;")
            btn_update = QPushButton(S("upd_update"))
            btn_update.setEnabled(False)
            btn_update.clicked.connect(
                lambda _checked=False, eid=engine_id: self._upd_update(eid))
            row.addWidget(lbl_name)
            row.addWidget(lbl_state, 1)
            row.addWidget(btn_update)
            self._grp_updater.addLayout(row)
            self._upd_rows[engine_id] = (lbl_state, btn_update)
        upd_btn_row = QHBoxLayout()
        self.btn_upd_check = QPushButton(S("upd_check"))
        self.btn_upd_check.clicked.connect(self._upd_check)
        self.lbl_upd_status = QLabel("")
        self.lbl_upd_status.setWordWrap(True)
        self.lbl_upd_status.setStyleSheet(
            f"color: {hint_color}; font-size: 9pt;")
        upd_btn_row.addWidget(self.btn_upd_check)
        upd_btn_row.addWidget(self.lbl_upd_status, 1)
        self._grp_updater.addLayout(upd_btn_row)
        self._upd_worker = None
        self._upd_stage = None
        self._deferred_done = False
        # وضعیت هسته‌ها (اجرای aether --version و خواندن لیست سایفون)
        # دیگر در سازنده نیست؛ بعد از نمایش پنجره و در ترد جدا می‌آید
        # تا باز شدن تنظیمات فوری و بدون سکته باشد.

        self._lay_general.addStretch(1)
        self._lay_conn.addStretch(1)
        self._lay_keys.addStretch(1)
        self._lay_adv.addStretch(1)

        # --- مونتاژ نهایی: محتوای اسکرول‌دار + وضعیت و دکمه‌های ثابت ---
        scroll = QScrollArea()
        self._scroll = scroll
        scroll.setObjectName("settingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        self.lbl_status = QLabel("")
        self.lbl_status.setWordWrap(True)
        outer.addWidget(self.lbl_status)

        btn_row = QHBoxLayout()
        self.btn_test = QPushButton(S("test_btn"))
        self.btn_test.clicked.connect(self.test_connection)
        # 3.5.7: بازنشانی به تنظیمات پیش‌فرض، هم‌تراز با کمند؛ در
        # ردیف ثابت پایین تا همیشه پیدا باشد، نه داخل گروه جمع‌شده.
        self.btn_reset_settings = QPushButton(S("reset_settings_btn"))
        self.btn_reset_settings.setObjectName("btnResetSettings")
        self.btn_reset_settings.setAccessibleName("reset-settings")
        self.btn_reset_settings.clicked.connect(self._on_reset_settings)
        btn_save = QPushButton(S("save_btn"))
        btn_save.clicked.connect(self.save)
        btn_cancel = QPushButton(S("cancel_plain"))
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_test)
        btn_row.addWidget(self.btn_reset_settings)
        btn_row.addStretch()
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_save)
        outer.addLayout(btn_row)

        self._on_provider_changed()
        # پس‌زمینهٔ خود پنجره از پالت می‌آید، نه فقط استایل‌شیت:
        # حاشیهٔ دور محتوا را هیچ ویجتی نقاشی نمی‌کند و با
        # WA_OpaquePaintEvent همان حاشیه سیاه می‌ماند (در تم روشن
        # قاب سیاه دور تنظیمات، گزارش 3.5.2). پالت + پرکردن خودکار
        # یعنی هر پیکسل پنجره از اول رنگ تم را دارد.
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window,
                         QColor(WINDOW_BG[self._theme_mode]))
        palette.setColor(QPalette.ColorRole.WindowText,
                         QColor(WINDOW_FG[self._theme_mode]))
        self.setPalette(palette)
        self.setAutoFillBackground(True)
        # چیدمان و استایل پیش از نمایش نهایی می‌شود تا پنجره یک‌باره
        # و کامل باز شود، نه اول قاب خالی و بعد محتوا.
        self.ensurePolished()
        if self.layout() is not None:
            self.layout().activate()


    def refresh_from_config(self, cfg, job=None):
        """3.5.5: نمونهٔ آمادهٔ دیالوگ هنگام هر نمایش از تنظیمات
        فعلی تازه می‌شود تا هیچ مقدار کهنه یا ویرایش ذخیره‌نشده‌ای
        از نمایش قبلی نماند. تم و زبان در برچسب‌ها و رنگ‌های
        ساخته‌شده پخته‌اند؛ عوض‌شدن آن‌ها را پنجرهٔ اصلی با ساخت
        نمونهٔ تازه پاسخ می‌دهد، نه اینجا."""
        self.cfg = core.switch_provider(
            dict(cfg), cfg.get("provider", "gemini"))
        self.job = job
        self._provider = self.cfg.get("provider", "gemini")
        self._anthropic_custom_url = ""
        if self._provider == "anthropic":
            stored = (self.cfg.get("base_url") or "").strip()
            if stored and stored.rstrip("/") != core.ANTHROPIC_API_BASE_URL:
                self._anthropic_custom_url = stored
        self._close_pending = False
        self._upd_close_pending = False
        self._key_page_cancelled = False
        self._key_page_provider = None

        def _set_combo(combo, value):
            combo.blockSignals(True)
            for i in range(combo.count()):
                if combo.itemData(i) == value:
                    combo.setCurrentIndex(i)
                    break
            combo.blockSignals(False)

        _set_combo(self.combo_provider, self._provider)
        _set_combo(self.combo_anthropic_base,
                   self.cfg.get("anthropic_base_mode", "default"))
        self.txt_base.setText(self.cfg.get("base_url", ""))
        self.txt_api.setText(self.cfg.get("api_key", ""))
        self.txt_model.setText(self.cfg.get("model", ""))
        self.txt_gemini_proxy.setText(self.cfg.get("gemini_proxy", ""))
        self.txt_key_url.setText(self.cfg.get("key_url", ""))
        self.chk_show.setChecked(False)
        self.txt_api.setEchoMode(QLineEdit.EchoMode.Password)

        tunnel_cfg = tunnel.normalize_tunnel(self.cfg.get("tunnel"))
        self.chk_tunnel.setChecked(tunnel_cfg["mode"] != "direct")
        _set_combo(self.combo_tunnel_mode, tunnel_cfg["mode"])
        self.chk_tunnel_psiphon.setChecked(bool(tunnel_cfg["psiphon"]))
        self.txt_tunnel_region.setText(tunnel_cfg["region"])
        self.chk_tunnel_local.setChecked(bool(tunnel_cfg["local_tunnel"]))
        self._apply_tunnel_advanced_enabled()

        _set_combo(self.combo_theme, self.cfg.get("theme", "system"))
        _set_combo(self.combo_ui_lang, self.cfg.get("ui_lang", "fa"))
        _set_combo(self.combo_quality, core.quality_mode_of(self.cfg))
        self.chk_gemini_fallback.setChecked(
            bool(self.cfg.get("gemini_fallback", True)))
        self.chk_struct_auto.setChecked(
            bool(self.cfg.get("structure_auto", True)))
        self.chk_struct_ai.setChecked(
            bool(self.cfg.get("structure_ai", True)))
        self.chk_struct_editor.setChecked(
            bool(self.cfg.get("structure_editor", True)))
        if self.job and self.job.structure:
            self.txt_headings.setPlainText(
                "\n".join(self.job.structure.get("headings", [])))
            self.txt_labels.setPlainText(
                "\n".join(self.job.structure.get("labels", [])))
        else:
            self.txt_headings.setPlainText("")
            self.txt_labels.setPlainText("")
        if self.job:
            self.lbl_editor_hint.setText(S("editor_hint_job"))
            self.txt_headings.setEnabled(True)
            self.txt_labels.setEnabled(True)
        else:
            self.lbl_editor_hint.setText(S("editor_hint_nojob"))
            self.txt_headings.setEnabled(False)
            self.txt_labels.setEnabled(False)
        self.editor_widget.setVisible(self.chk_struct_editor.isChecked())

        # وضعیت‌های گذرای نمایش قبلی پاک می‌شوند؛ آپدیتر و نشانی
        # اتصال امن در showEvent دوباره تازه می‌شوند.
        self.lbl_status.setText("")
        self.btn_test.setEnabled(True)
        self.btn_get_key.setEnabled(True)
        self.btn_cancel_key_page.setVisible(False)
        self.btn_cancel_key_page.setEnabled(True)
        for header in self._adv_groups.values():
            if header.isChecked():
                header.setChecked(False)
        self._tabs.setCurrentIndex(0)
        if getattr(self, "_scroll", None) is not None:
            self._scroll.verticalScrollBar().setValue(0)
            self._scroll.horizontalScrollBar().setValue(0)
        self._on_provider_changed()

    # ------------------------------------------------ آپدیت هسته‌های متصل

    def _upd_make(self):
        manager = tunnel.TunnelManager.get()
        return updater_mod.CoreUpdater(
            vendor_dir=manager.updater_vendor_dir(),
            data_dir=core.config_dir(),
            tunnel_manager=manager,
            on_log=_log_monitor,
        )

    def _upd_refresh_status(self, rows=None):
        if rows is None:
            # وضعیت تازه از ترد جدا می‌آید، نه همگام روی ترد رابط.
            self._start_upd_status()
            return
        for row in rows:
            widgets = self._upd_rows.get(row["id"])
            if not widgets:
                continue
            lbl_state, btn_update = widgets
            parts = []
            if row.get("current"):
                parts.append(S("upd_current", v=num(row["current"])))
            if row.get("entries"):
                parts.append(S("upd_entries", n=num(row["entries"])))
            if row.get("latest"):
                parts.append(S("upd_latest", v=num(row["latest"])))
            if row.get("update_available") is True:
                parts.append(S("upd_available"))
            elif row.get("update_available") is False:
                parts.append(S("upd_up_to_date"))
            if row.get("error"):
                parts.append(str(row["error"]))
            lbl_state.setText(" — ".join(parts))
            btn_update.setEnabled(row.get("update_available") is True)

    def _upd_set_busy(self, busy, status_text=""):
        self.btn_upd_check.setEnabled(not busy)
        for _lbl, btn in self._upd_rows.values():
            btn.setEnabled(False if busy else btn.isEnabled())
        if status_text:
            self.lbl_upd_status.setText(status_text)

    def _upd_start(self, action, engine_id=None):
        if self._upd_worker is not None and self._upd_worker.isRunning():
            return
        self._upd_set_busy(
            True, S("upd_checking") if action == "check" else S("upd_updating"))
        worker = UpdaterWorker(action, engine_id)
        worker.progress.connect(self._upd_progress)
        worker.done.connect(self._upd_done)
        worker.failed.connect(self._upd_failed)
        worker.finished.connect(self._upd_worker_finished)
        self._upd_worker = worker
        worker.start()

    def _upd_check(self):
        self._upd_start("check")

    def _upd_update(self, engine_id):
        self._upd_start("update", engine_id)

    def _upd_progress(self, stage):
        # پیشرفت نصب همان‌جا و زنده دیده می‌شود و با تعویض تب هم
        # می‌ماند، چون وضعیت در خود دیالوگ نگه داشته می‌شود (3.5.4).
        self._upd_stage = stage
        self.lbl_upd_status.setText(S(f"upd_stage_{stage}"))

    def _upd_done(self, payload):
        self._upd_set_busy(False)
        self._upd_stage = None
        if payload.get("action") == "update":
            self.lbl_upd_status.setText(S("upd_done"))
        else:
            self.lbl_upd_status.setText("")
        if "failure" in payload:
            self.lbl_upd_failure.setVisible(bool(payload["failure"]))
            if payload["failure"]:
                self._expand_adv_group("updater")
        rows = payload.get("rows")
        if payload.get("action") == "update" and rows:
            # بعد از نصب موفق همان لحظه «به‌روز است» و نسخهٔ تازه
            # نشان داده می‌شود؛ status() به‌تنهایی update_available
            # را نامعلوم می‌گذارد و کاربر مجبور به بررسی دستی می‌شد.
            result = payload.get("result") or {}
            for row in rows:
                if row.get("id") == result.get("id"):
                    row["update_available"] = False
                    if result.get("to"):
                        row["current"] = result["to"]
                        row["latest"] = result["to"]
        self._upd_refresh_status(rows)

    def _upd_failed(self, message, disruption):
        self._upd_set_busy(False)
        self.lbl_upd_status.setText(S("upd_failed", detail=message))
        # تازه‌سازی وضعیت بعد از پایان همین ترد، در ترد جدا
        QTimer.singleShot(0, self._upd_refresh_status)
        if disruption:
            QMessageBox.critical(
                self, S("upd_disruption_title"), S("upd_disruption"))

    def open_data_folder(self):
        """باز کردن پوشهٔ داده‌ها (%APPDATA%) در اکسپلورر ویندوز."""
        path = core.config_dir()
        os.makedirs(path, exist_ok=True)
        os.startfile(path)

    def _on_provider_changed(self, *_args):
        new_provider = self.combo_provider.currentData()
        if new_provider != self._provider:
            # حافظهٔ جدا برای هر موتور: مقادیر فعلی فیلدها در پروفایل موتور
            # قبلی ذخیره و مقادیر ذخیره‌شدهٔ موتور جدید بارگذاری می‌شود —
            # هیچ کلید/آدرس/مدلی از یک موتور به دیگری نمی‌رسد و با برگشتن
            # به موتور قبلی، اطلاعاتش دقیقاً همان قبلی است.
            self.cfg["api_key"] = self.txt_api.text().strip()
            self.cfg["base_url"] = self.txt_base.text().strip()
            self.cfg["model"] = self.txt_model.text().strip()
            self.cfg["gemini_proxy"] = self.txt_gemini_proxy.text().strip()
            self.cfg["key_url"] = self.txt_key_url.text().strip()
            if self._provider == "anthropic":
                self.cfg["anthropic_base_mode"] = (
                    self.combo_anthropic_base.currentData())
                if self.combo_anthropic_base.currentData() == "custom":
                    self._anthropic_custom_url = self.txt_base.text().strip()
            if self._provider == "gemini":
                self.cfg["gemini_endpoint_version"] = 1
            core.switch_provider(self.cfg, new_provider)
            self.txt_base.setText(self.cfg.get("base_url", ""))
            self.txt_api.setText(self.cfg.get("api_key", ""))
            self.txt_model.setText(self.cfg.get("model", ""))
            self.txt_gemini_proxy.setText(self.cfg.get("gemini_proxy", ""))
            self.txt_key_url.setText(self.cfg.get("key_url", ""))
            if new_provider == "anthropic":
                stored = (self.cfg.get("base_url") or "").strip()
                if stored and stored.rstrip("/") != core.ANTHROPIC_API_BASE_URL:
                    self._anthropic_custom_url = stored
            self._provider = new_provider
        is_openai = new_provider == "openai"
        is_anthropic = new_provider == "anthropic"
        is_gemini = new_provider == "gemini"
        if is_openai:
            self.lbl_base.setText(S("base_label"))
            self.txt_base.setPlaceholderText("http://localhost:11434/v1")
        elif is_anthropic:
            self.lbl_base.setText(S("anthropic_base_mode_label"))
            self.txt_base.setPlaceholderText(S("anthropic_base_ph"))
        else:
            self.lbl_base.setText(S("gemini_endpoint_label"))
            self.txt_base.setPlaceholderText(S("gemini_endpoint_ph"))
        self.lbl_base.setVisible(True)
        self.txt_base.setVisible(True)
        self.combo_anthropic_base.setVisible(is_anthropic)
        self.lbl_local_hint.setVisible(is_openai)
        self.lbl_anthropic_hint.setVisible(is_anthropic)
        self.lbl_gemini_hint.setVisible(is_gemini)
        self.lbl_gemini_proxy.setVisible(is_gemini)
        self.txt_gemini_proxy.setVisible(is_gemini)
        self.lbl_gemini_proxy_hint.setVisible(is_gemini)
        if is_anthropic:
            self._apply_anthropic_base_mode(
                self.cfg.get("anthropic_base_mode", "default"))
        if not is_anthropic:
            # _apply_anthropic_base_mode("default") locks the Base URL
            # field; leaving Anthropic must unlock it again, or the
            # field stays uneditable in the OpenAI/Gemini views until
            # the dialog is reopened.
            self.txt_base.setEnabled(True)
        if is_openai:
            self.txt_api.setPlaceholderText(S("key_ph_local"))
            self.txt_model.setPlaceholderText(S("model_ph_openai"))
        elif is_anthropic:
            self.txt_api.setPlaceholderText(S("key_ph_anthropic"))
            self.txt_model.setPlaceholderText(S("model_ph_anthropic"))
        else:
            self.txt_api.setPlaceholderText(S("key_ph_gemini"))
            self.txt_model.setPlaceholderText(S("model_ph_gemini"))
        self._update_get_key_visibility()

    def _update_get_key_visibility(self):
        """دکمهٔ «دریافت کلید» و فیلد نشانی صفحهٔ کلید بر اساس موتور:
        gemini/anthropic همیشه دکمه؛ openai فقط وقتی نشانی ذخیره شده است."""
        provider = self.combo_provider.currentData()
        is_openai = provider == "openai"
        self.lbl_key_url.setVisible(is_openai)
        self.txt_key_url.setVisible(is_openai)
        self.lbl_key_url_hint.setVisible(is_openai)
        if provider == "gemini":
            self.btn_get_key.setText(S("get_key_gemini"))
            self.btn_get_key.setVisible(True)
        elif provider == "anthropic":
            self.btn_get_key.setText(S("get_key_anthropic"))
            self.btn_get_key.setVisible(True)
        else:  # openai: دکمه فقط وقتی نشانی صفحهٔ کلید هست
            self.btn_get_key.setText(S("get_key_custom"))
            self.btn_get_key.setVisible(
                bool(self.txt_key_url.text().strip()))
        self.btn_enable_tunnel.setVisible(False)
        self.btn_open_direct.setVisible(False)
        self.lbl_browser_manual_hint.setVisible(False)

    def _on_key_url_changed(self, *_args):
        self._update_get_key_visibility()

    def _refresh_browser_address(self):
        """نشانی اتصال امن را در بخش پیشرفته تازه می‌کند
        (فقط خواندن؛ تونل را بالا نمی‌آورد)."""
        proxy = tunnel.TunnelManager.get().http_proxy_url()
        if proxy:
            self.lbl_tunnel_browser_addr.setText(proxy)
            self.btn_copy_browser_addr.setEnabled(True)
        else:
            self.lbl_tunnel_browser_addr.setText(
                S("tunnel_browser_addr_none"))
            self.btn_copy_browser_addr.setEnabled(False)
        return proxy

    def showEvent(self, event):
        # K14: نشانی اتصال امن با هر بار دیده‌شدن دیالوگ تازه می‌شود
        # (بدون بالا آوردن تونل). کار سنگین (وضعیت هسته‌ها) فقط یک بار
        # و بعد از نمایش، در ترد جدا انجام می‌شود تا باز شدن سکته نکند.
        super().showEvent(event)
        # کارهای معوق بعد از اولین نقاشی کامل پنجره شروع می‌شوند؛
        # اجرای فوری‌شان وسط باز شدن، چیدمان را دوباره می‌چید و
        # پنجره را دو مرحله‌ای نشان می‌داد (گزارش 3.5.1).
        QTimer.singleShot(300, self._refresh_browser_address)
        # 3.5.5: نمونهٔ دیالوگ نگه داشته می‌شود، پس وضعیت هسته‌ها
        # با هر نمایش (در ترد جدا و بعد از اولین نقاشی) تازه می‌شود.
        self._deferred_done = True
        QTimer.singleShot(300, self._start_upd_status)

    def _start_upd_status(self):
        if self._upd_worker is not None and self._upd_worker.isRunning():
            return
        worker = UpdaterWorker("status")
        worker.done.connect(self._upd_done)
        worker.failed.connect(self._upd_failed)
        worker.finished.connect(self._upd_worker_finished)
        self._upd_worker = worker
        worker.start()

    def _upd_worker_finished(self):
        if self.sender() is not None and \
                self.sender() is not self._upd_worker:
            return
        self._upd_worker = None
        if getattr(self, "_upd_close_pending", False):
            self._upd_close_pending = False
            self.close()

    def _expand_adv_group(self, name):
        header = self._adv_groups.get(name)
        if header is not None and not header.isChecked():
            header.setChecked(True)

    def _detach_running_workers(self):
        # 3.6.8: بستن دیالوگ هرگز به پایان ترد گره نمی‌خورد؛ ترد
        # در حال اجرا از دیالوگ جدا می‌شود تا نابودی دیالوگ Qt را
        # با «Destroyed while thread is still running» نکشد و خودش
        # با deleteLater تمام شود. پیش از این اگر ترد گیر می‌کرد،
        # دیالوگ اصلاً بسته نمی‌شد.
        for attr in ("_key_page_worker", "_upd_worker", "_test_worker"):
            # __dict__ مستقیم: getattr روی دیالوگ نیمه‌ساخته RuntimeError می‌دهد
            worker = self.__dict__.get(attr)
            if worker is not None and worker.isRunning():
                if hasattr(worker, "request_stop"):
                    try:
                        worker.request_stop()
                    except Exception:
                        pass
                if hasattr(worker, "done"):
                    try:
                        worker.done.disconnect()
                    except Exception:
                        pass
                worker.setParent(None)
                worker.finished.connect(worker.deleteLater)
                _DETACHED_WORKERS.append(worker)
                worker.finished.connect(
                    lambda w=worker: _DETACHED_WORKERS.remove(w)
                    if w in _DETACHED_WORKERS else None)
            setattr(self, attr, None)
        self._close_pending = False
        self._upd_close_pending = False

    def closeEvent(self, event):
        self._detach_running_workers()
        super().closeEvent(event)

    def reject(self):
        self._detach_running_workers()
        super().reject()

    def _on_get_key_clicked(self):
        """فلو باز کردن صفحهٔ دریافت کلید؛ هرگز ترد UI را قفل نمی‌کند
        و save() را صدا نمی‌زند (تنظیمات ذخیره‌نشده دور ریخته نمی‌شود)."""
        cfg = self._collect()
        url = key_page_url_for(cfg)
        if not is_valid_key_page_url(url):
            self.lbl_status.setText(S("get_key_bad_url"))
            if cfg.get("provider") == "openai":
                self.txt_key_url.setFocus()
            return
        proxy, via = tunnel.key_page_proxy(cfg)
        if via == "bad_manual":
            self.lbl_status.setText(S("get_key_bad_proxy"))
            self._tabs.setCurrentWidget(self._tab_advanced)
            self._expand_adv_group("advconn")
            self.txt_gemini_proxy.setFocus()
            return
        if proxy:
            self._launch_key_page_with_proxy(proxy)
            return
        mode = tunnel.normalize_tunnel(cfg.get("tunnel"))["mode"]
        if mode == "direct":
            self.lbl_status.setText(S("get_key_tunnel_off"))
            self.btn_enable_tunnel.setVisible(True)
            self.btn_open_direct.setVisible(False)
            return
        self._key_page_cancelled = False
        self.btn_get_key.setEnabled(False)
        self.btn_cancel_key_page.setVisible(True)
        self.lbl_status.setText(S("get_key_connecting"))
        self._start_tunnel_for_key_page(cfg)

    def _start_tunnel_for_key_page(self, cfg):
        """_KeyPageTunnelWorker با force=True و سقف ۱۲۰ ثانیه؛ روی
        پایان، _on_key_page_tunnel_ready صدا زده می‌شود. موتورِ
        لحظهٔ کلیک اسنپ‌شات می‌شود تا عوض کردن موتور وسط اتصال،
        صفحهٔ موتور تازه را باز نکند (K6)."""
        self._key_page_provider = cfg.get("provider", "gemini")
        self._key_page_worker = _KeyPageTunnelWorker(cfg, parent=self)
        self._key_page_worker.done.connect(self._on_key_page_tunnel_ready)
        self._key_page_worker.progress.connect(
            self._on_key_page_tunnel_progress)
        self._key_page_worker.start()

    def _on_key_page_tunnel_progress(self, i, n, label):
        self.lbl_status.setText(
            S("get_key_trying", i=i, n=n, label=label))

    def _on_cancel_key_page(self):
        """لغو اتصال: ترد را متوقف می‌کند؛ پایانِ ترد (done) وضعیت
        را به «لغو شد» برمی‌گرداند."""
        self._key_page_cancelled = True
        self.btn_cancel_key_page.setEnabled(False)
        self.lbl_status.setText(S("get_key_cancelling"))
        if self._key_page_worker is not None:
            self._key_page_worker.request_stop()

    def _on_key_page_tunnel_ready(self, proxy_url):
        worker = self._key_page_worker
        self._key_page_worker = None
        self.btn_get_key.setEnabled(True)
        self.btn_cancel_key_page.setVisible(False)
        self.btn_cancel_key_page.setEnabled(True)
        if self._close_pending:
            # کاربر وسط اتصال پنجره را بسته بود؛ ترد تمام شد،
            # حالا بدون باز کردن مرورگر بسته می‌شود (K1).
            self._close_pending = False
            self.close()
            return
        if self._key_page_cancelled:
            self._key_page_cancelled = False
            self.lbl_status.setText(S("get_key_cancelled"))
            return
        if proxy_url:
            self._refresh_browser_address()
            self._launch_key_page_with_proxy(proxy_url)
            return
        self.lbl_status.setText(S("get_key_tunnel_failed"))
        self.btn_open_direct.setVisible(True)

    def _launch_key_page_with_proxy(self, proxy_url):
        """مرورگر را با نشانی اتصال باز می‌کند؛ فایرفاکس/ناشناخته
        به نمایش نشانی دستی می‌روند. موتور، موتورِ لحظهٔ کلیک
        «دریافت کلید» است، نه موتورِ فعلی دیالوگ (K6)."""
        cfg = self._collect()
        provider = self._key_page_provider or cfg.get("provider", "gemini")
        ok, reason = launch_key_page(
            provider, proxy_url, custom_url=cfg.get("key_url", ""))
        if ok:
            self.lbl_status.setText(S("get_key_opened"))
            self.txt_api.setFocus()
            return
        if reason == "firefox":
            self.lbl_browser_manual_hint.setText(S("get_key_firefox"))
            self._show_manual_key_address(proxy_url)
            self.lbl_status.setText(S("get_key_firefox"))
        elif reason == "browser_unknown":
            self.lbl_browser_manual_hint.setText(S("get_key_browser_unknown"))
            self._show_manual_key_address(proxy_url)
            self.lbl_status.setText(S("get_key_browser_unknown"))
        elif reason == "key_page_url_missing":
            self.lbl_status.setText(S("get_key_bad_url"))
        elif reason == "bad_proxy":
            self.lbl_status.setText(S("get_key_bad_proxy"))
        elif reason == "browser_stale":
            self.lbl_status.setText(S("get_key_browser_stale"))
        else:  # launch_failed
            self.lbl_status.setText(S("get_key_launch_failed"))

    def _on_enable_tunnel_for_key_page(self):
        """chk_tunnel را تیک می‌زند (حالت auto) و تونل را بالا می‌آورد."""
        self.btn_enable_tunnel.setVisible(False)
        self.chk_tunnel.setChecked(True)
        for i in range(self.combo_tunnel_mode.count()):
            if self.combo_tunnel_mode.itemData(i) == "auto":
                self.combo_tunnel_mode.setCurrentIndex(i)
                break
        self._key_page_cancelled = False
        self.btn_get_key.setEnabled(False)
        self.btn_cancel_key_page.setVisible(True)
        self.lbl_status.setText(S("get_key_connecting"))
        self._start_tunnel_for_key_page(self._collect())

    def _on_open_key_page_direct(self):
        """صفحهٔ کلید را بدون اتصال امن، با مرورگر پیش‌فرض باز می‌کند.
        نشانی دوباره اعتبارسنجی می‌شود: اگر کاربر بعد از خطای تونل
        آن را به متن بی‌معنی تغییر داده باشد، بی‌صدا هیچ کاری
        نمی‌شود — خطا نشان داده می‌شود و دکمه می‌ماند (K6)."""
        url = key_page_url_for(self._collect())
        if not is_valid_key_page_url(url):
            self.lbl_status.setText(S("get_key_bad_url"))
            return
        QDesktopServices.openUrl(QUrl(url))
        self.btn_open_direct.setVisible(False)

    def _show_manual_key_address(self, proxy_url):
        """نشانی را در بخش پیشرفته می‌گذارد و راهنمای دستی را نشان می‌دهد."""
        self.lbl_tunnel_browser_addr.setText(proxy_url)
        self.btn_copy_browser_addr.setEnabled(True)
        self.lbl_browser_manual_hint.setVisible(True)
        self._tabs.setCurrentWidget(self._tab_advanced)
        self._expand_adv_group("advconn")

    def _on_copy_browser_address(self):
        """نشانی اتصال امن را در کلیپ‌بورد می‌گذارد."""
        addr = self.lbl_tunnel_browser_addr.text().strip()
        if not addr or addr == S("tunnel_browser_addr_none"):
            return
        QApplication.clipboard().setText(addr)
        self.lbl_status.setText(S("tunnel_browser_addr_copied"))

    def _on_clear_browser_profile(self):
        """پوشهٔ پروفایل پنجرهٔ امن را حذف می‌کند
        (وقتی مرورگر بسته است؛ اگر باز باشد، پاک نمی‌شود).
        پیش از حذفِ بی‌بازگشتِ ورودها تأیید گرفته می‌شود، و اگر
        پوشه‌ای نیست، «پاک شد» دروغ گفته نمی‌شود (K5)."""
        folder = tunnel_browser_profile_dir()
        if not os.path.isdir(folder):
            self.lbl_status.setText(S("browser_profile_clear_nothing"))
            return
        answer = QMessageBox.question(
            self, S("settings"),
            S("browser_profile_clear_confirm"),
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            shutil.rmtree(folder)
        except FileNotFoundError:
            pass
        except OSError:
            self.lbl_status.setText(S("browser_profile_clear_busy"))
            return
        if os.path.isdir(folder):
            self.lbl_status.setText(S("browser_profile_clear_busy"))
            return
        self.lbl_status.setText(S("browser_profile_cleared"))

    def _on_tunnel_toggle_changed(self, on):
        # خاموش یعنی حالت direct؛ روشن یعنی همان حالتی که در کرکره است
        # (اگر کرکره روی direct بود، به auto برمی‌گردد).
        if not on:
            for i in range(self.combo_tunnel_mode.count()):
                if self.combo_tunnel_mode.itemData(i) == "direct":
                    self.combo_tunnel_mode.setCurrentIndex(i)
                    break
        elif self.combo_tunnel_mode.currentData() == "direct":
            for i in range(self.combo_tunnel_mode.count()):
                if self.combo_tunnel_mode.itemData(i) == "auto":
                    self.combo_tunnel_mode.setCurrentIndex(i)
                    break
        self._apply_tunnel_advanced_enabled()

    def _on_tunnel_psiphon_changed(self, on):
        enabled = on and self.chk_tunnel.isChecked()
        self.txt_tunnel_region.setEnabled(enabled)
        self.lbl_tunnel_region.setEnabled(enabled)

    def _apply_tunnel_advanced_enabled(self):
        on = self.chk_tunnel.isChecked()
        self.combo_tunnel_mode.setEnabled(on)
        self.chk_tunnel_psiphon.setEnabled(on)
        self.chk_tunnel_local.setEnabled(on)
        self.lbl_tunnel_local_hint.setEnabled(on)
        self.lbl_tunnel_psiphon_hint.setEnabled(on)
        self.lbl_tunnel_adv.setEnabled(on)
        self._on_tunnel_psiphon_changed(
            self.chk_tunnel_psiphon.isChecked())

    def _on_tunnel_reset(self):
        self.chk_tunnel.setChecked(True)
        self.chk_tunnel_local.setChecked(False)
        for i in range(self.combo_tunnel_mode.count()):
            if self.combo_tunnel_mode.itemData(i) == "auto":
                self.combo_tunnel_mode.setCurrentIndex(i)
                break
        self.chk_tunnel_psiphon.setChecked(True)
        self.txt_tunnel_region.setText("")

    def _on_anthropic_base_mode_changed(self, *_args):
        if self.combo_provider.currentData() != "anthropic":
            return
        self._apply_anthropic_base_mode(
            self.combo_anthropic_base.currentData())

    def _apply_anthropic_base_mode(self, mode):
        """کرکرهٔ سرور Anthropic: در حالت پیش‌فرض آدرس مستقیم نشان داده
        می‌شود و فیلد قفل است؛ فقط در حالت دلخواه قابل ویرایش است و
        آدرسِ تایپ‌شدهٔ قبلی (اگر بود) برمی‌گردد."""
        self.combo_anthropic_base.blockSignals(True)
        for i in range(self.combo_anthropic_base.count()):
            if self.combo_anthropic_base.itemData(i) == mode:
                self.combo_anthropic_base.setCurrentIndex(i)
                break
        self.combo_anthropic_base.blockSignals(False)
        if mode == "custom":
            custom = self._anthropic_custom_url
            if not custom:
                current = self.txt_base.text().strip()
                if current and current.rstrip("/") != core.ANTHROPIC_API_BASE_URL:
                    custom = current
            self.txt_base.setEnabled(True)
            self.txt_base.setText(custom)
        else:
            current = self.txt_base.text().strip()
            if current and current.rstrip("/") != core.ANTHROPIC_API_BASE_URL:
                self._anthropic_custom_url = current
            self.txt_base.setText(core.ANTHROPIC_API_BASE_URL)
            self.txt_base.setEnabled(False)

    def _collect(self):
        cfg = dict(self.cfg)
        # OPS-27 (3.4.9): کپی سطحی، profiles را با self.cfg مشترک
        # می‌گذاشت؛ key_url تایپ‌شده فقط در فیلد تخت می‌نشست و
        # profiles[openai].key_url روی مقدار ذخیره‌شدهٔ قبلی می‌ماند.
        # key_page_url_for() پروفایل را ترجیح می‌دهد، پس اعتبارسنجی
        # نشانیِ کهنهٔ معتبر را می‌دید و مرورگر با نشانی تایپ‌شدهٔ
        # نامعتبر باز می‌شد. پروفایل‌ها جدا کپی می‌شوند و در پایان با
        # همان همگام‌سازی save_config، از روی فیلدهای تخت تازه می‌شوند.
        cfg["profiles"] = copy.deepcopy(self.cfg.get("profiles") or {})
        cfg["provider"] = self.combo_provider.currentData()
        if cfg["provider"] == "anthropic":
            mode = self.combo_anthropic_base.currentData()
            cfg["anthropic_base_mode"] = mode
            cfg["base_url"] = (
                core.ANTHROPIC_API_BASE_URL if mode == "default"
                else self.txt_base.text().strip()
            )
        else:
            cfg["base_url"] = self.txt_base.text().strip()
        cfg["api_key"] = self.txt_api.text().strip()
        cfg["model"] = self.txt_model.text().strip()
        cfg["gemini_proxy"] = self.txt_gemini_proxy.text().strip()
        cfg["key_url"] = self.txt_key_url.text().strip()
        mode = self.combo_tunnel_mode.currentData()
        if self.chk_tunnel.isChecked() and mode == "direct":
            mode = "auto"  # تاگل روشن با حالت direct تناقض دارد
        cfg["tunnel"] = {
            "mode": mode if self.chk_tunnel.isChecked() else "direct",
            "psiphon": bool(self.chk_tunnel_psiphon.isChecked()),
            "region": self.txt_tunnel_region.text().strip().upper()[:2],
            "local_tunnel": bool(self.chk_tunnel_local.isChecked()),
        }
        if cfg["provider"] == "gemini":
            cfg["gemini_endpoint_version"] = 1
        cfg["theme"] = self.combo_theme.currentData()
        cfg["ui_lang"] = self.combo_ui_lang.currentData()
        cfg["quality_mode"] = self.combo_quality.currentData()
        cfg["gemini_fallback"] = self.chk_gemini_fallback.isChecked()
        cfg["structure_auto"] = self.chk_struct_auto.isChecked()
        cfg["structure_ai"] = self.chk_struct_ai.isChecked()
        cfg["structure_editor"] = self.chk_struct_editor.isChecked()
        # OPS-27 (3.4.9): مقدارهای تختِ تازه (از جمله key_url
        # تایپ‌شده) را داخل پروفایل موتور فعال بنویس تا key_page_url_for
        # و launch_key_page همان نشانی‌ای را ببینند که کاربر تایپ کرده،
        # نه مقدار ذخیره‌شدهٔ قبلی را. (self.cfg دست نمی‌خورد: profiles
        # در ابتدای _collect جدا کپی شد؛ save() هم بعداً همین همگام‌سازی
        # را از راه save_config تکرار می‌کند.)
        core._sync_active_profile(cfg)
        return cfg

    def _on_reset_settings(self):
        """3.5.7: بازنشانی همهٔ تنظیمات به پیش‌فرض با تأیید روشن؛
        کلیدها، آدرس‌های سرور و پروفایل موتورها حفظ می‌شوند.
        نتیجه همان لحظه روی دیسک ثبت و در همین پنجره نشان داده
        می‌شود؛ بستن و باز کردن لازم نیست."""
        answer = QMessageBox.question(
            self, S("reset_settings_title"), S("reset_settings_confirm"),
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        # از مقادیر فعلی فرم می‌خوانیم تا کلید/آدرس تازه تایپ‌شده و
        # ذخیره‌نشده هم با ریست از دست نرود.
        fresh = core.reset_settings(self._collect())
        self.cfg = fresh
        save_config(fresh)
        self.saved.emit(dict(fresh))
        self.refresh_from_config(fresh, job=self.job)
        self.lbl_status.setText(S("reset_settings_done"))

    def test_connection(self):
        # 3.5.24: حین تست، همان دکمه لغو است؛ رابط قفل نمی‌شود و
        # ثانیه‌های گذشته زنده دیده می‌شود.
        worker = getattr(self, "_test_worker", None)
        if worker is not None and worker.isRunning():
            worker.cancel()
            return
        cfg = self._collect()
        err = validate_config(cfg)
        if err:
            self.lbl_status.setText(f"❌ {err}")
            return
        self._test_started_at = time.monotonic()
        self.btn_test.setText(S("test_cancel_btn"))
        self.btn_test.setEnabled(True)
        self._update_test_elapsed()
        timer = getattr(self, "_test_elapsed_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setInterval(500)
            timer.timeout.connect(self._update_test_elapsed)
            self._test_elapsed_timer = timer
        timer.start()
        self._test_worker = ApiTestWorker(cfg)
        self._test_worker.done.connect(self._on_test_done)
        # مرجع فقط بعد از finished رها می‌شود (قانون کرش 3.4.17).
        self._test_worker.finished.connect(
            self._test_worker.deleteLater)
        self._test_worker.finished.connect(self._on_test_finished)
        self._test_worker.start()

    def _update_test_elapsed(self):
        started = getattr(self, "_test_started_at", None)
        if started is None:
            return
        elapsed = int(time.monotonic() - started)
        self.lbl_status.setText(S(
            "testing_elapsed", n=num(elapsed), m=num(TEST_TIMEOUT_S)))

    def _on_test_done(self, ok, message):
        timer = getattr(self, "_test_elapsed_timer", None)
        if timer is not None:
            timer.stop()
        self._test_started_at = None
        self.lbl_status.setText(message)
        self.btn_test.setText(S("test_btn"))
        self.btn_test.setEnabled(True)

    def _on_test_finished(self):
        if self.sender() is getattr(self, "_test_worker", None):
            self._test_worker = None

    def save(self):
        cfg = self._collect()
        # 3.4.18: کلیدهایی که این دیالوگ مدیریت می‌کند — بقیهٔ
        # کلیدها موقع ذخیره از روی دیسکِ تازه خوانده می‌شوند تا
        # اسنپ‌شاتِ کهنهٔ دیالوگ (مثلاً وقتی کانفیگ بیرون از برنامه
        # عوض شده) مقدارِ تازه را برنگرداند (3.4.17: ذخیره، مقدار
        # قدیمی را برمی‌گرداند).
        managed = {
            "provider", "base_url", "api_key", "model", "gemini_proxy",
            "key_url", "tunnel", "theme", "ui_lang", "structure_auto",
            "quality_mode", "gemini_fallback",
            "structure_ai", "structure_editor", "anthropic_base_mode",
            "gemini_endpoint_version", "profiles",
        }
        try:
            fresh = core.load_config()
        except Exception:
            fresh = None
        if fresh is not None:
            merged = dict(fresh)
            for key in managed:
                if key in cfg:
                    merged[key] = cfg[key]
            cfg = merged
        self.cfg = cfg
        save_config(cfg)
        # ثبت ویرایشگر تمپلیت برای فایلِ باز جاری
        if self.job is not None and self.chk_struct_editor.isChecked():
            structure = dict(self.job.structure or {})
            structure["headings"] = [
                x.strip() for x in self.txt_headings.toPlainText().splitlines() if x.strip()
            ]
            structure["labels"] = [
                x.strip() for x in self.txt_labels.toPlainText().splitlines() if x.strip()
            ]
            had_template = bool(
                (self.job.structure or {}).get("headings")
                or (self.job.structure or {}).get("labels")
            )
            # خالی کردن هر دو کادر هم باید ثبت شود (حذف تمپلیت) — ولی ذخیرهٔ
            # دست‌نخوردهٔ ویرایشگر خالی، تمپلیت خالیِ بازدارنده نمی‌سازد
            if structure["headings"] or structure["labels"] or had_template:
                self.job.structure = structure
                self.job.save()
        self.saved.emit(dict(cfg))
        self.accept()


# ============================== دیالوگ ترجمهٔ کل کتاب ==============================

class BatchDialog(QDialog):
    """دیالوگ ترجمهٔ کل کتاب — بخش‌بندی منظم با حاشیه و فاصله‌های یکنواخت."""

    def __init__(self, total_pages, job, parent=None, structure_default=True):
        super().__init__(parent)
        self.setWindowTitle(S("batch_title"))
        self.setMinimumWidth(560)
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            self.setMaximumHeight(max(380, screen.availableGeometry().height() - 30))
        self._total = total_pages
        self.job = job
        self._theme_mode = effective_theme(parent.cfg if parent else {})
        # پس‌زمینهٔ پنجره از پالت تم می‌آید تا حاشیهٔ دور محتوا
        # رنگ تم را داشته باشد، مثل دیالوگ تنظیمات (3.5.3).
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window,
                         QColor(WINDOW_BG[self._theme_mode]))
        palette.setColor(QPalette.ColorRole.WindowText,
                         QColor(WINDOW_FG[self._theme_mode]))
        self.setPalette(palette)
        self.setAutoFillBackground(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)

        # --- بخش ۱: محدوده ---
        # 3.4.16: محدوده و «ادامه/شروع از اول» دو انتخاب مستقل‌اند، نه
        # چهار گزینهٔ یک لیست. پیش از این هر چهار رادیو والد یکسان
        # (دیالوگ) داشتند و Qt آن‌ها را یک گروهِ شبه‌انحصاری می‌کرد:
        # هم‌زمان «کل کتاب» و «ادامه…» تیک می‌خوردند، کلیک روی
        # «محدودهٔ خاص» بی‌صدا «ادامه» را برمی‌داشت و «شروع از اول»
        # محدودهٔ انتخاب‌شده را پاک می‌کرد. حالا دو QButtonGroup جدا
        # هر بُعد را مستقل نگه می‌دارد.
        layout.addWidget(section_label(
            S("range_section"), dark=(self._theme_mode == "dark")
        ))
        self._grp_range = QButtonGroup(self)
        _missing_all = (
            len(job.missing_pages(0, total_pages - 1))
            if job is not None and total_pages > 0 else total_pages
        )
        self.radio_all = QRadioButton(S(
            "all_pages", n=num(total_pages), m=num(_missing_all)))
        self.radio_all.setAutoExclusive(False)
        self.radio_all.setChecked(True)
        self._grp_range.addButton(self.radio_all)
        self.radio_range = QRadioButton(S("range_radio"))
        self.radio_range.setAutoExclusive(False)
        self._grp_range.addButton(self.radio_range)
        layout.addWidget(self.radio_all)
        layout.addWidget(self.radio_range)

        range_row = QHBoxLayout()
        range_row.setSpacing(8)
        range_row.addWidget(QLabel(S("from_page")))
        self.spin_start = QSpinBox()
        self.spin_start.setRange(1, max(1, total_pages))
        self.spin_start.setValue(1)
        # حداقل عرض کافی تا عدد تک‌رقمی («۱») هم دیده شود و اسپینر فشرده نشود
        self.spin_start.setMinimumWidth(110)
        align_spin_value_right(self.spin_start)
        range_row.addWidget(self.spin_start)
        range_row.addWidget(QLabel(S("to_page")))
        self.spin_end = QSpinBox()
        self.spin_end.setRange(1, max(1, total_pages))
        self.spin_end.setValue(max(1, total_pages))
        self.spin_end.setMinimumWidth(110)
        align_spin_value_right(self.spin_end)
        range_row.addWidget(self.spin_end)
        range_row.addStretch()
        layout.addLayout(range_row)

        self.radio_all.toggled.connect(self._update_range_enabled)
        self.spin_start.valueChanged.connect(self._update_estimate)
        self.spin_end.valueChanged.connect(self._update_estimate)

        # --- اطلاع ادامه + انتخاب «ادامه یا شروع از اول» ---
        self.radio_keep = None
        self.radio_restart = None
        self.lbl_resume = QLabel("")
        self.lbl_resume.setWordWrap(True)
        resume_color = "#8fb0ea" if self._theme_mode == "dark" else "#1e40af"
        self.lbl_resume.setStyleSheet(f"color: {resume_color}; font-size: 9pt;")
        layout.addWidget(self.lbl_resume)
        completed = job.count() if job else 0
        if completed:
            self.lbl_resume.setText(S("resume_text", n=num(completed)))
            self._grp_resume = QButtonGroup(self)
            self.radio_keep = QRadioButton(S("keep_radio"))
            self.radio_keep.setAutoExclusive(False)
            self.radio_keep.setChecked(True)
            self._grp_resume.addButton(self.radio_keep)
            self.radio_restart = QRadioButton(S("restart_radio"))
            self.radio_restart.setAutoExclusive(False)
            self._grp_resume.addButton(self.radio_restart)
            layout.addWidget(self.radio_keep)
            layout.addWidget(self.radio_restart)
            self.radio_restart.toggled.connect(self._update_estimate)
        else:
            self.lbl_resume.hide()

        # --- بخش ۲: گزینه‌ها ---
        layout.addWidget(section_label(
            S("options_section"), dark=(self._theme_mode == "dark")
        ))
        self.chk_structure = QCheckBox(S("structure_chk"))
        self.chk_structure.setChecked(bool(structure_default))
        layout.addWidget(self.chk_structure)

        self.chk_qc = QCheckBox(S("qc_chk"))
        self.chk_qc.setChecked(True)
        layout.addWidget(self.chk_qc)

        delay_row = QHBoxLayout()
        delay_row.setSpacing(8)
        delay_row.addWidget(QLabel(S("delay_label")))
        self.spin_delay = QSpinBox()
        self.spin_delay.setRange(0, 30)
        self.spin_delay.setValue(int(CONFIG_DEFAULTS["request_delay_sec"]))
        self.spin_delay.setMinimumWidth(110)
        align_spin_value_right(self.spin_delay)
        delay_row.addWidget(self.spin_delay)
        # 3.4.16: واحد («ثانیه») دیگر suffix اسپین‌باکس نیست — با
        # suffix، متن زیر استایل برنامه سمت چپ می‌افتاد و زیر فلش‌ها
        # می‌رفت (تراز راستِ QLineEdit اثر نمی‌کرد؛ پروب پیکسلی
        # 3.4.16). حالا عدد مثل دو اسپین دیگر راست‌چین است و واحد
        # برچسبی جدا کنار آن می‌نشیند.
        delay_row.addWidget(QLabel(S("delay_suffix").strip()))
        delay_row.addStretch()
        layout.addLayout(delay_row)

        # --- جمع‌بندی + دکمه‌ها (تفویق بصری: شروع پررنگ، انصراف خنثی) ---
        self.lbl_estimate = QLabel("")
        estimate_color = "#a39e93" if self._theme_mode == "dark" else "#57534a"
        self.lbl_estimate.setStyleSheet(f"color: {estimate_color}; font-size: 9pt;")
        layout.addWidget(self.lbl_estimate)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_row.addStretch()
        self.btn_cancel = QPushButton(S("cancel_plain"))
        self.btn_cancel.setMinimumWidth(120)
        if self._theme_mode == "dark":
            self.btn_cancel.setStyleSheet(
                "QPushButton { background-color: #26261f; color: #ede9df; border: 1px solid #37362c; border-radius: 6px; padding: 8px 16px; }"
                "QPushButton:hover { background-color: #2e2d24; }"
            )
        else:
            self.btn_cancel.setStyleSheet(
                "QPushButton { background-color: #fdfcf8; color: #2b2723; border: 1px solid #b3a888; border-radius: 6px; padding: 8px 16px; }"
                "QPushButton:hover { background-color: #f7f1de; }"
            )
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_start = QPushButton(S("start_btn"))
        self.btn_start.setMinimumWidth(150)
        if self._theme_mode == "dark":
            self.btn_start.setStyleSheet(
                "QPushButton { background-color: #1e40af; color: #ffffff; font-weight: bold; border: 1px solid #1e40af; border-radius: 6px; padding: 8px 16px; }"
                "QPushButton:hover { background-color: #2a52b8; border-color: #2a52b8; }"
            )
        else:
            self.btn_start.setStyleSheet(
                "QPushButton { background-color: #1e40af; color: #ffffff; font-weight: bold; border: 1px solid #1e40af; border-radius: 6px; padding: 8px 16px; }"
                "QPushButton:hover { background-color: #1e3a8a; border-color: #1e3a8a; }"
            )
        self.btn_start.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_start)
        layout.addLayout(btn_row)

        self._update_range_enabled()

    def showEvent(self, event):
        """آخرین لایهٔ ایمنی: تراز عدد اسپین‌ها درست پیش از نمایش دوباره اعمال می‌شود."""
        super().showEvent(event)
        for spin in (self.spin_start, self.spin_end, self.spin_delay):
            align_spin_value_right(spin)

    def _update_range_enabled(self, *_args):
        enabled = self.radio_range.isChecked()
        self.spin_start.setEnabled(enabled)
        self.spin_end.setEnabled(enabled)
        self._update_estimate()

    def wants_restart(self):
        """آیا کاربر خواسته ترجمه از اول (با حذف ذخیرهٔ قبلی) شروع شود؟"""
        return self.radio_restart is not None and self.radio_restart.isChecked()

    def _update_estimate(self, *_args):
        start, end = self.range_0based()
        count = end - start + 1
        if self.wants_restart():
            remaining = count  # همه از نو ترجمه می‌شوند
        else:
            remaining = count
            if self.job is not None:
                remaining = len(self.job.missing_pages(start, end))
        self.lbl_estimate.setText(
            S("estimate", count=num(count), remaining=num(remaining))
        )

    def range_0based(self):
        if self.radio_range.isChecked():
            a = self.spin_start.value() - 1
            b = self.spin_end.value() - 1
            if a > b:
                a, b = b, a
            return a, b
        return 0, self._total - 1


# ============================== پنجرهٔ اصلی ==============================

class ModernTranslatorApp(QMainWindow):
    tunnel_status = pyqtSignal(dict)

    def __init__(self):
        super().__init__()
        self.doc = None
        self.current_file = None
        self.current_page = 0
        self.total_pages = 0
        self.job = None
        self.structure = None
        self.view_source = False

        self.single_worker = None
        self.batch_worker = None
        self.batch_params = None
        self.structure_worker = None
        self._awaiting_first_chunk = False
        self.view_doc = None      # دستگاه دوم pymupdf برای نمایش (ایمنی ریسمان حین ترجمهٔ کل کتاب)
        self._following_batch = False  # دنبال‌کردن زندهٔ صفحهٔ در حال ترجمه
        self._src_lang = "en"          # زبان مبدأ فعلی (همگام با cfg.direction)
        self._tgt_lang = "fa"          # زبان مقصد فعلی

        self.cfg = load_config()
        set_ui_lang(self.cfg.get("ui_lang", "fa"))

        # اتصال امن: مدیر تونل + مانیتور ۴۵ ثانیه‌ای در ترد جدا.
        tunnel.TunnelManager.configure(
            vendor_dir=core.resource_path("vendor"),
            data_dir=core.config_dir(),
            on_status=self._emit_tunnel_status,
            on_log=_log_monitor,
        )
        self.tunnel_status.connect(self._on_tunnel_status)
        # 3.4.18 (مورد ۲، پروب زنده): پیش از این یک مرجعِ تنها بود
        # و تیک/تلاش دوباره/ارزیابیِ دوباره وقتی تردِ قبلی هنوز
        # isRunning بود هیچ ترد تازه‌ای نمی‌ساخت — یک تردِ گیرکرده
        # (پروب: تیکِ 00:56:31 هرگز تمام نشد) همهٔ مانیتور را برای
        # همیشه قفل می‌کرد. حالا فهرستی از تردهاست: مرجعِ تردِ
        # تمام‌شده فقط بعد از isRunning()==False رها می‌شود (قانون
        # کرش 3.4.17: QThread در حال اجرا نباید GC شود) و تردِ
        # در حال اجرا مرجعش را نگه می‌دارد؛ تیکِ تازه حتی وقتی
        # تردِ قبلی گیر کرده هم ساخته می‌شود و refresh() خودش با
        # قفلِ non-blocking از دسترسیِ هم‌زمان جلوگیری می‌کند.
        self._tunnel_refresh_workers = []
        self._tunnel_last_emit = None
        self._tunnel_last_state = "checking"
        self._tunnel_timer = QTimer(self)
        self._tunnel_timer.setInterval(45000)
        self._tunnel_timer.timeout.connect(self._on_tunnel_refresh_tick)
        self._tunnel_timer.start()

        # 3.4.17 («تونل برای لوکال‌هاست»): مهاجرت sidecar قبلی (اتر
        # جدا + تسک) در ترد جدا؛ 9Router بعد از مهاجرت مستقیم شروع
        # می‌شود و همگام‌سازی با تونل از راه _on_tunnel_status انجام
        # می‌شود. _router_last_proxy یعنی پروکسی‌ای که ما آخرین بار
        # 9Router را با آن اجرا کردیم (None = مستقیم، "unknown" =
        # هنوز نمی‌دانیم).
        self._router_last_proxy = "unknown"
        self._local_router_worker = None
        self._startup_router_worker = None
        self._settings_dlg = None
        self._settings_dlg_key = None
        self._settings_open = False
        if not _local_router_disabled():
            self._startup_router_worker = _LocalRouterWorker("startup")
            self._startup_router_worker.done.connect(
                self._on_startup_router_done)
            # 3.4.17 رفع کرش: مرجع کارگر فقط وقتی رها می‌شود که
            # سیگنال finished رسیده باشد — رها کردن در done (که از
            # run فرستاده می‌شود) QThread را همان‌جا که هنوز در حال
            # خروج است نابود می‌کرد و Qt با qFatal کرش می‌کرد
            # («QThread: Destroyed while thread is still running»؛
            # دو کرش 18:35 و 18:36 در 2026-12-11، هر دو با همین
            # امضا در Qt6Core.dll).
            self._startup_router_worker.finished.connect(
                self._startup_router_worker.deleteLater)
            self._startup_router_worker.finished.connect(
                self._on_startup_router_finished)
            self._startup_router_worker.start()

        # جهت چیدمان سراسری از زبان رابط پیروی می‌کند (فارسی → راست‌چین،
        # انگلیسی → چپ‌چین)؛ همهٔ دیالوگ‌ها، منوها و چیدمان‌های بدون جهتِ
        # صریح از همین‌جا ارث می‌برند.
        app_inst = QApplication.instance()
        if app_inst is not None:
            app_inst.setLayoutDirection(
                Qt.LayoutDirection.RightToLeft if _UI_LANG in ("fa", "ar")
                else Qt.LayoutDirection.LeftToRight
            )

        self.init_ui()
        self.apply_theme()
        # 3.5.5: دیالوگ تنظیمات یک بار در پس‌زمینه و بعد از بالا
        # آمدن برنامه پیش‌ساخته می‌شود تا کلیک روی «تنظیمات» فقط
        # نمایش نمونهٔ آماده باشد، نه ساخت صدها ویجت وسط کلیک —
        # همان سکته‌ای که سه اصلاح قبلی روی دسکتاپ واقعی نگرفتند.
        QTimer.singleShot(1500, self._prebuild_settings)
        try:
            QApplication.styleHints().colorSchemeChanged.connect(
                lambda *_a: _SCHEME_CACHE.update(dark=None))
            QApplication.styleHints().colorSchemeChanged.connect(self._on_system_scheme)
        except Exception:
            pass

    def closeEvent(self, event):
        # 3.6.8: بستن همیشه و سریع است؛ سقف کل حدود سه ثانیه.
        # پیش از این انتظارها پشت سر هم جمع می‌شدند (تردها ۴٫۵ +
        # روتر ۸ + مانیتور ۱۰ + توقف تونل ۸ + دور دوم ۸ ثانیه) و
        # پنجره دقیقه‌ها یخ می‌زد و بسته نمی‌شد. ترجمهٔ ذخیره‌شده
        # روی دیسک است و لغو تردها آن را دست نمی‌زند.
        workers = (self.single_worker, self.batch_worker,
                   self.structure_worker)
        for worker in workers:
            if worker is not None and worker.isRunning() and \
                    hasattr(worker, "cancel"):
                worker.cancel()
        try:
            tunnel.TunnelManager.get().request_stop()
        except Exception:
            pass
        self._tunnel_timer.stop()
        deadline = time.monotonic() + 0.6
        pending = [w for w in workers if w is not None]
        pending += list(getattr(self, "_tunnel_refresh_workers", []))
        for worker in pending:
            if worker.isRunning():
                remain = int((deadline - time.monotonic()) * 1000)
                if remain <= 0:
                    break
                worker.wait(remain)
        try:
            last_router_proxy = getattr(self, "_router_last_proxy", None)
            if last_router_proxy and last_router_proxy != "unknown":
                local_router.sync_router(
                    None, current_proxy=last_router_proxy,
                    timeout_s=1)
                self._router_last_proxy = None
        except Exception:
            pass
        try:
            tunnel.TunnelManager.get().stop(deadline_s=1.5)
        except Exception:
            pass
        dlg = getattr(self, "_settings_dlg", None)
        if dlg is not None:
            try:
                dlg._detach_running_workers()
            except Exception:
                pass
            try:
                dlg.hide()
            except Exception:
                pass
        # 3.6.14: هیچ QThread در حال اجرایی با نابودی پنجره رها
        # نمی‌شود؛ کارگرهای مانیتور/روتر/ترجمه که هنوز تمام نشده‌اند
        # به فهرست جدا شده‌ها می‌روند و با finished پاک می‌شوند.
        # پیش از این فقط سه کارگر ترجمه + مانیتور حداکثر ۰٫۶ ثانیه
        # صبر می‌کردند و بقیه بی‌صاحب می‌ماندند.
        try:
            self._tunnel_timer.stop()
        except Exception:
            pass
        _all_workers = list(pending)
        for _attr in ("_local_router_worker", "_startup_router_worker"):
            _w = getattr(self, _attr, None)
            if _w is not None:
                _all_workers.append(_w)
        for _w in _all_workers:
            try:
                if _w is not None and _w.isRunning():
                    if hasattr(_w, "request_stop"):
                        _w.request_stop()
                    _w.setParent(None)
                    if _w not in _DETACHED_WORKERS:
                        _DETACHED_WORKERS.append(_w)
                    _w.finished.connect(_w.deleteLater)
                    _w.finished.connect(
                        lambda w=_w: _DETACHED_WORKERS.remove(w)
                        if w in _DETACHED_WORKERS else None)
            except Exception:
                pass
        event.accept()
        app_inst = QApplication.instance()
        if app_inst is not None:
            QTimer.singleShot(0, app_inst.quit)

    def _emit_tunnel_status(self, status):
        try:
            self.tunnel_status.emit(status)
        except RuntimeError:
            pass  # پنجره بسته شده؛ وضعیت دیگر شنونده‌ای ندارد

    def _style_tunnel_pill(self):
        # همهٔ رنگ‌های نشان اتصال (پس‌زمینه، حاشیه، نقطه و متن) از
        # تم جاری می‌آید و با هر تغییر تم دوباره اعمال می‌شود؛ پیش
        # از این پس‌زمینه فقط موقع ساخته‌شدن پنجره رنگ می‌گرفت و در
        # تم روشن همان قرص تیره می‌ماند (گزارش 3.5.2). رنگ متن در
        # هر دو تم کنتراست دست‌کم 4.5:1 با پس‌زمینه دارد (WCAG AA).
        dark = effective_theme(self.cfg) == "dark"
        bg = "#26261f" if dark else "#eef2f7"
        border = "#37362c" if dark else "#dbe2ea"
        self._tunnel_pill.setStyleSheet(
            f"background-color: {bg}; "
            f"border: 1px solid {border}; border-radius: 10px;")
        state = getattr(self, "_tunnel_last_state", "checking")
        color = {
            "tunnel": "#16a34a" if dark else "#15803d",
            "direct": "#a39e93" if dark else "#64748b",
            "checking": "#d97706" if dark else "#b45309",
            "error": "#f87171" if dark else "#dc2626",
            "offline": "#a39e93" if dark else "#64748b",
        }.get(state, "#a39e93" if dark else "#64748b")
        self.lbl_tunnel.setStyleSheet(f"color: {color}; font-weight: bold;")
        self.lbl_tunnel_dot.setStyleSheet(
            f"color: {color}; font-size: 10pt;")

    def _on_tunnel_status(self, status):
        # 3.6.4: وضعیت کهنه یا وضعیت میانیِ رسیده از صف سیگنال Qt
        # حین تست اتصال به برچسب نمی‌رسد. وضعیت نهایی تست بعد از
        # آزاد شدن نگه‌داری می‌آید و شماره‌اش از همه تازه‌تر است.
        # 3.6.5: حین تست اتصال هیچ وضعیتی به برچسب نمی‌رسد، با
        # شمارهٔ ترتیب یا بدون آن؛ برچسب کاملاً ثابت می‌ماند و
        # فقط وضعیت واقعی نهایی بعد از آزاد شدن نگه‌داری یک بار
        # می‌آید. پیش از این وضعیت بدون شماره از این نگه‌داری رد
        # می‌شد.
        if tunnel.TunnelManager.get().status_hold_active():
            return
        seq = status.get("_seq")
        if seq is not None:
            if seq <= getattr(self, "_tunnel_last_seq", 0):
                return
            self._tunnel_last_seq = seq
        state = status.get("state", "checking")
        # 3.4.18 (مورد ۲): زمانِ آخرین انتشار را ثبت کن تا نگهبانِ
        # کهنگی (در _on_tunnel_refresh_tick) بفهمد مانیتور گیر کرده
        # است یا نه.
        self._tunnel_last_emit = time.monotonic()
        self._tunnel_last_state = state
        key = {
            "tunnel": "tunnel_status_tunnel",
            "direct": "tunnel_status_direct",
            "checking": "tunnel_status_checking",
            "error": "tunnel_status_error",
            "offline": "tunnel_status_offline",
        }.get(state, "tunnel_status_checking")
        tip_key = {
            "tunnel": "tunnel_status_tip_tunnel",
            "direct": "tunnel_status_tip_direct",
            "checking": "tunnel_status_tip_checking",
            "error": "tunnel_status_tip_error",
            "offline": "tunnel_status_tip_offline",
        }.get(state, "tunnel_status_tip_checking")
        if status.get("error") == "tunnel-access-denied":
            # 3.5.8: خطای محلی روشن، نه «نشد» کلی.
            tip_key = "tunnel_status_tip_access_denied"
        self.lbl_tunnel.setText(S(key))
        self._style_tunnel_pill()
        self.btn_tunnel_retry.setVisible(state == "error")
        self.btn_tunnel_retry.setEnabled(state == "error")
        tip_parts = [S(tip_key)]
        if status.get("protocol"):
            tip_parts.append(str(status["protocol"]))
        if status.get("exit_country"):
            tip_parts.append(str(status["exit_country"]))
        if status.get("last_check"):
            tip_parts.append(
                S("tunnel_last_check", time=status["last_check"]))
        tip = " · ".join(tip_parts)
        self.lbl_tunnel.setToolTip(tip)
        self.lbl_tunnel_dot.setToolTip(tip)
        self._tunnel_pill.setToolTip(tip)
        self._maybe_sync_local_router(status)

    def _on_startup_router_done(self, res):
        # بعد از مهاجرت، 9Router مستقیم است (اگر مهاجرت شده باشد،
        # مستقیم شروع شده؛ اگر نه، مستقیم فرض می‌شود — sidecar نیست
        # که پروکسی بدهد).
        # توجه: مرجع کارگر اینجا رها نمی‌شود — رها کردن در done
        # (پیش از finished) همان کرش QThread در 3.4.17 بود؛ رها
        # کردن فقط در _on_startup_router_finished انجام می‌شود.
        self._router_last_proxy = None
        if res.get("migrated"):
            self.lbl_status.setText(S("tunnel_local_router_direct"))

    def _on_startup_router_finished(self):
        # ترد واقعاً تمام شده — حالا رها کردن مرجع امن است.
        if self.sender() is self._startup_router_worker:
            self._startup_router_worker = None

    def _maybe_sync_local_router(self, status):
        """9Router را با وضعیت تونل همگام کن — فقط وقتی چیزی عوض شده
        است (مقایسه با _router_last_proxy) تا تیک‌های مانیتور 9Router
        را بی‌دلیل از نو اجرا نکنند.

        - گزینه خاموش → مستقیم (فقط وقتی ما آن را با پروکسی اجرا
          کرده‌ایم).
        - گزینه روشن + تونل بالا → پروکسیِ فعلی تونل.
        - گزینه روشن + تونل پایین/در حال بررسی/خطا → دست نمی‌زنیم؛
          9Router روی پروکسیِ مرده خطای واضح می‌دهد، نه اینکه بی‌صدا
          به مستقیم برگردد.
        """
        if _local_router_disabled():
            return
        if (self._local_router_worker is not None
                and self._local_router_worker.isRunning()):
            return
        tunnel_cfg = tunnel.normalize_tunnel(self.cfg.get("tunnel"))
        if not tunnel_cfg.get("local_tunnel"):
            if self._router_last_proxy in (None, "unknown"):
                return
            desired = None
        else:
            if not status.get("using_tunnel") or not status.get("port"):
                return
            desired = f"http://127.0.0.1:{status['port']}"
        if desired == self._router_last_proxy:
            return
        worker = _LocalRouterWorker(
            "sync", proxy_url=desired,
            current_proxy=self._router_last_proxy)
        worker.done.connect(
            lambda res, d=desired: self._on_local_router_done(res, d))
        # رفع کرش 3.4.17 (مثل کارگر startup): رها کردن مرجع فقط
        # در finished، نه در done — وگرنه QThread همان‌جا که هنوز
        # در حال خروج است نابود می‌شود.
        worker.finished.connect(worker.deleteLater)
        worker.finished.connect(self._on_local_router_finished)
        self._local_router_worker = worker
        worker.start()

    def _on_local_router_done(self, res, desired):
        # مرجع کارگر اینجا رها نمی‌شود (رفع کرش 3.4.17) — رها کردن
        # فقط در _on_local_router_finished انجام می‌شود.
        if not res.get("ok"):
            if res.get("error") == "router-missing":
                self.lbl_status.setText(S("tunnel_local_router_missing"))
            return
        if res.get("action") in ("relaunched", "started"):
            # وضعیت تازه را فقط وقتی ثبت می‌کنیم که 9Router واقعاً با
            # آن اجرا شده باشد؛ skipped یعنی هنوز همان قبلی است.
            self._router_last_proxy = desired
            self.lbl_status.setText(
                S("tunnel_local_router_switched")
                if desired
                else S("tunnel_local_router_direct"))

    def _on_local_router_finished(self):
        # ترد واقعاً تمام شده — حالا رها کردن مرجع امن است. بررسی
        # هویت لازم است: ممکن است تا رسیدن finished یک کارگر تازه
        # ساخته شده باشد و نباید مرجع آن را پاک کنیم.
        if self.sender() is self._local_router_worker:
            self._local_router_worker = None

    def _on_tunnel_refresh_tick(self):
        try:
            self._on_tunnel_refresh_tick_inner()
        except RuntimeError:
            pass  # پنجره در حال بسته شدن است (3.6.14)

    def _on_tunnel_refresh_tick_inner(self):
        # 3.4.18 (مورد ۲، پروب زنده): اگر مانیتور گیر کرده باشد
        # (تیک می‌آید ولی هیچ انتشارِ تازه‌ای نمی‌رسد)، pill روی
        # «اتصال امن»ِ کهنه می‌ماند و کاربر فکر می‌کند تونل بالاست.
        # وقتی آخرین انتشار بیش از ~۱۰۰ ثانیه (دو تیک) قدمت دارد و
        # آخرین وضعیتِ شناخته‌شده «اتصال امن» یا «مستقیم» است، pill
        # را به خطا می‌بریم تا دکمهٔ «تلاش دوباره» دیده شود. وضعیت
        # «در حال بررسی» را دست نمی‌زنیم — نردبان ممکن است در حال
        # بالا آوردن تونل باشد.
        # 3.6.4: حین تست اتصال تیک مانیتور نه خطای کهنگی تحمیل
        # می‌کند نه بازسازی شروع می‌کند؛ انتشار وضعیت نگه داشته
        # شده و آخرین انتشار عمداً تازه نمی‌شود.
        if tunnel.TunnelManager.get().status_hold_active():
            return
        last_emit = getattr(self, "_tunnel_last_emit", None)
        last_state = getattr(self, "_tunnel_last_state", "checking")
        if (last_emit is not None
                and last_state in ("tunnel", "direct")
                and time.monotonic() - last_emit > 100):
            _log_monitor(
                f"stale pill: last state {last_state}, last emit "
                f"{time.monotonic() - last_emit:.0f}s ago; "
                "forcing error")
            self._on_tunnel_status({
                "state": "error", "error": "tunnel-stale",
                "last_check": time.strftime("%H:%M:%S"),
            })
            # 3.6.12: همان‌جا وضعیت واقعی دوباره سنجیده می‌شود
            # تا برچسب روی خطای مصنوعی نماند؛ نتیجهٔ نهایی یک
            # بار جای آن را می‌گیرد.
        self._start_refresh_worker()

    def _start_refresh_worker(self, force=False, reevaluate=False):
        """یک تردِ تازهٔ مانیتور بساز و راه بینداز.

        3.4.18 (مورد ۲، پروب زنده): پیش از این تیک/تلاش دوباره/
        ارزیابیِ دوباره وقتی تردِ قبلی isRunning بود هیچ ترد
        تازه‌ای نمی‌ساخت — یک تردِ گیرکرده همهٔ مانیتور را قفل
        می‌کرد. حالا هر فراخوان تردِ تازه می‌سازد؛ مرجعِ تردِ
        تمام‌شده فقط بعد از isRunning()==False رها می‌شود و
        تردِ در حال اجرا در فهرست می‌ماند (قانون کرش 3.4.17).
        دسترسیِ هم‌زمان به مدیر با قفلِ non-blocking در refresh()
        /ensure() کنترل می‌شود، پس تردِ تازهٔ بی‌کار همان‌جا
        برمی‌گردد و تمام می‌شود.
        """
        # 3.6.14: مرجع کارگر تمام‌شده فقط در finished رها می‌شود،
        # نه با هرس isRunning در تیک بعدی؛ isRunning می‌تواند پیش از
        # خروج کامل ترد False شود و رها کردن مرجع در آن لحظه همان
        # الگوی کرش QThread است.
        worker = _TunnelRefreshWorker(self.cfg, force=force,
                                      reevaluate=reevaluate)
        self._tunnel_refresh_workers.append(worker)
        worker.finished.connect(
            lambda w=worker: self._tunnel_refresh_workers.remove(w)
            if w in self._tunnel_refresh_workers else None)
        worker.finished.connect(worker.deleteLater)
        worker.start()
        return worker

    def _on_tunnel_retry(self):
        self.btn_tunnel_retry.setEnabled(False)
        self._start_refresh_worker(force=True)

    # ----------------------------- UI -----------------------------
    def init_ui(self):
        self.setWindowTitle(f"kaman ai translator v{APP_VERSION}")
        self.setWindowIcon(QIcon(resource_path("icon.png")))
        self.resize(1280, 880)

        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        # راست‌چینیِ سراسری از app.setLayoutDirection(RightToLeft) ارث برده می‌شود.
        # هرگز روی لایوت‌ها setDirection(RightToLeft) صریح نگذارید: در ترکیب با
        # RTL سراسری، Qt آن را دوباره می‌چرخاند و خروجی LTR می‌شود (تست شده).
        # همچنین setDirection روی QVBoxLayout لایوت را «افقی» می‌کند.
        main_layout = QVBoxLayout(main_widget)
        main_layout.setContentsMargins(16, 14, 16, 14)
        main_layout.setSpacing(10)

        # هدر
        header_frame = QFrame()
        header_frame.setObjectName("bar")
        header_layout = QHBoxLayout(header_frame)
        self.lbl_file = QLabel(S("no_file"))
        self.btn_settings = QPushButton(S("settings"))
        self.btn_settings.clicked.connect(self.open_settings)
        self.btn_open = QPushButton(S("open_book"))
        self.btn_open.clicked.connect(self.open_file)
        header_layout.addWidget(self.lbl_file)
        header_layout.addStretch()
        header_layout.addWidget(self.btn_settings)
        header_layout.addWidget(self.btn_open)

        # ناوبری
        nav_frame = QFrame()
        nav_frame.setObjectName("bar")
        nav_layout = QHBoxLayout(nav_frame)
        self.btn_next = QPushButton(S("next_page"))
        self.btn_next.setEnabled(False)
        self.btn_next.clicked.connect(self.next_page)
        self.lbl_page = QLabel(S("page_label", cur=num(0), total=num(0)))
        self.btn_prev = QPushButton(S("prev_page"))
        self.btn_prev.setEnabled(False)
        self.btn_prev.clicked.connect(self.prev_page)

        self.btn_translate = QPushButton(S("translate_page"))
        self.btn_translate.setEnabled(False)
        self.btn_translate.clicked.connect(self.translate_current_page)

        self.btn_batch = QPushButton(S("translate_book"))
        self.btn_batch.setEnabled(False)
        self.btn_batch.clicked.connect(self.start_batch)

        self.btn_copy = QPushButton(S("copy"))
        self.btn_copy.setObjectName("btnCopy")  # رنگ فعال/غیرفعال از stylesheet (بدون خاکستری دائمی)
        self.btn_copy.setToolTip(S("copy_tip"))
        self.btn_copy.setEnabled(False)
        self.btn_copy.clicked.connect(self.copy_translation)

        self.btn_save = QPushButton(S("save"))
        self.btn_save.setEnabled(False)
        save_menu = QMenu(self)
        self.act_save_page = save_menu.addAction(
            S("save_page_act"), self.save_current_page
        )
        self.act_save_md = save_menu.addAction(
            S("save_md_act"), self.save_book_markdown
        )
        self.act_save_html = save_menu.addAction(
            S("save_html_act"), self.save_book_html
        )
        self.btn_save.setMenu(save_menu)

        nav_layout.addWidget(self.btn_next)
        nav_layout.addWidget(self.lbl_page)
        nav_layout.addWidget(self.btn_prev)
        nav_layout.addStretch()
        nav_layout.addWidget(self.btn_copy)
        nav_layout.addWidget(self.btn_save)
        nav_layout.addWidget(self.btn_translate)
        nav_layout.addWidget(self.btn_batch)

        # ردیف زبان مبدأ / مقصد (قفل دوگانه: هرگز یکی نمی‌شوند)
        lang_frame = QFrame()
        lang_frame.setObjectName("bar")
        lang_layout = QHBoxLayout(lang_frame)

        self.lbl_src_lang = QLabel(S("src_lang"))
        self.combo_src = QComboBox()
        self.combo_src.setObjectName("comboSrcLang")
        self.combo_src.setAccessibleName("source-language")
        self.combo_src.addItem(S("lang_en"), "en")
        self.combo_src.addItem(S("lang_fa"), "fa")
        self.combo_src.addItem(S("lang_ar"), "ar")
        self.combo_src.addItem(S("lang_fr"), "fr")

        self.lbl_tgt_lang = QLabel(S("tgt_lang"))
        self.combo_tgt = QComboBox()
        self.combo_tgt.setObjectName("comboTgtLang")
        self.combo_tgt.setAccessibleName("target-language")
        self.combo_tgt.addItem(S("lang_en"), "en")
        self.combo_tgt.addItem(S("lang_fa"), "fa")
        self.combo_tgt.addItem(S("lang_ar"), "ar")
        self.combo_tgt.addItem(S("lang_fr"), "fr")

        direction = self.cfg.get("direction", "en2fa")
        parts = direction.split("2")
        if len(parts) == 2 and parts[0] in ("en", "fa", "ar") and parts[1] in ("en", "fa", "ar"):
            self._src_lang, self._tgt_lang = parts
        self._sync_combo(self.combo_src, self._src_lang)
        self._sync_combo(self.combo_tgt, self._tgt_lang)
        self.combo_src.currentIndexChanged.connect(self.on_src_changed)
        self.combo_tgt.currentIndexChanged.connect(self.on_tgt_changed)

        self.lbl_lang_hint = QLabel(S("lang_hint"))
        lang_hint_color = "#a39e93" if effective_theme(self.cfg) == "dark" else "#57534a"
        self.lbl_lang_hint.setStyleSheet(f"color: {lang_hint_color}; font-size: 9pt;")

        lang_layout.addWidget(self.lbl_src_lang)
        lang_layout.addWidget(self.combo_src)
        lang_layout.addSpacing(20)
        lang_layout.addWidget(self.lbl_tgt_lang)
        lang_layout.addWidget(self.combo_tgt)
        lang_layout.addSpacing(20)
        lang_layout.addWidget(self.lbl_lang_hint)
        lang_layout.addStretch()

        # ردیف بازبینی
        review_frame = QFrame()
        review_frame.setObjectName("bar")
        review_layout = QHBoxLayout(review_frame)
        self.btn_view_source = QPushButton(S("view_source"))
        self.btn_view_source.setEnabled(False)
        self.btn_view_source.clicked.connect(self.toggle_view)
        self.chk_reviewed = QCheckBox(S("reviewed"))
        self.chk_reviewed.setToolTip(S("reviewed_tip"))
        self.chk_reviewed.setEnabled(False)
        self.chk_reviewed.toggled.connect(self.on_reviewed_toggled)
        self.lbl_stats = QLabel("")
        review_layout.addWidget(self.btn_view_source)
        review_layout.addWidget(self.chk_reviewed)
        review_layout.addWidget(self.lbl_stats)
        review_layout.addStretch()

        # نوار وضعیت / کنترل ترجمه (مشترک تک‌صفحه و کل کتاب)
        status_frame = QFrame()
        status_frame.setObjectName("bar")
        status_layout = QHBoxLayout(status_frame)
        self.lbl_status = QLabel(S("ready"))
        self.lbl_status.setStyleSheet("font-weight: bold;")
        self.btn_pause = QPushButton(S("pause"))
        self.btn_pause.setEnabled(False)
        self.btn_pause.clicked.connect(self.on_pause_clicked)
        self.btn_cancel_batch = QPushButton(S("cancel_btn"))
        self.btn_cancel_batch.setEnabled(False)
        self.btn_cancel_batch.clicked.connect(self.on_cancel_batch)
        status_layout.addWidget(self.btn_pause)
        status_layout.addWidget(self.btn_cancel_batch)
        status_layout.addWidget(self.lbl_status)
        status_layout.addStretch()
        self._status_controls = (self.btn_pause, self.btn_cancel_batch)
        status_frame.setVisible(False)
        self._status_frame = status_frame
        # نوار وضعیت فقط هنگام فعالیت دیده می‌شود: وقتی کاری در جریان نیست،
        # چند ثانیه بعد از آخرین پیام خودش مخفی می‌شود (قبلاً هر وقت ظاهر
        # می‌شد تا بستن برنامه می‌ماند و صفحه را شلوغ می‌کرد).
        self._status_hide_timer = QTimer(self)
        self._status_hide_timer.setSingleShot(True)
        self._status_hide_timer.timeout.connect(self._hide_status_if_idle)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setTextVisible(False)  # متن داخلی Qt سمت چپ رسم می‌شد؛ حذف شد
        self.progress_bar.setVisible(False)
        # درصد، جداگانه و در سمت راست نوار (شروع سطر RTL)
        self.lbl_percent = QLabel(S("percent", n=num(0)))
        self.lbl_percent.setStyleSheet("font-weight: bold; font-size: 11pt;")
        self.lbl_percent.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.lbl_percent.setMinimumWidth(48)
        self.lbl_percent.setVisible(False)

        # فضای کاری: پنل صفحهٔ مبدأ سمت راست، پنل ترجمه سمت چپ
        # (در RTL اولین آیتمِ لایوت افقی، سمت راست قرار می‌گیرد)
        workspace_layout = QHBoxLayout()
        workspace_layout.setSpacing(12)

        page_column = QVBoxLayout()
        self.lbl_page_title = QLabel(S("page_image_title"))
        self.lbl_page_title.setStyleSheet("font-weight: bold;")

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.lbl_image_viewer = QLabel()
        self.lbl_image_viewer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_image_viewer.setText(S("image_placeholder"))
        self.scroll_area.setWidget(self.lbl_image_viewer)

        self.txt_source = QTextEdit()
        self.txt_source.setReadOnly(True)
        # 3.6.16 cursor contract (root fix, no layered fighting): Qt
        # puts an I-beam on every QTextEdit viewport at construction,
        # which is why the GitHub logic (3.4.15, restored in 3.6.15)
        # shows the typing cursor over the read-only source panel too.
        # The owner contract is I-beam only in the translation box and
        # the normal arrow everywhere else. The shape is declared once,
        # here at construction, on the viewport only - never on the
        # QTextEdit widget itself, so its scrollbars and frame inherit
        # the arrow. Probes on this Qt build show the viewport shape is
        # not re-asserted by Qt on enter/hover/move/press/drag/focus,
        # theme or language change, show/hide or settings open/close,
        # so no subclass, timer, sweep or event filter is needed.
        # Text selection/copy are untouched.
        self.txt_source.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        self.txt_source.setFont(QFont("Georgia", 11))
        self.txt_source.setVisible(False)
        self.txt_source.setPlaceholderText(S("source_placeholder"))

        page_column.addWidget(self.lbl_page_title)
        page_column.addWidget(self.scroll_area)
        page_column.addWidget(self.txt_source)

        translation_column = QVBoxLayout()
        self.lbl_output_title = QLabel(S("output_title"))
        self.lbl_output_title.setStyleSheet("font-weight: bold;")
        self.txt_output = QTextEdit()
        self.txt_output.setReadOnly(True)
        # Translation box: the one place the I-beam belongs. Declared
        # on the viewport only, so the scrollbars/frame stay arrow.
        self.txt_output.viewport().setCursor(Qt.CursorShape.IBeamCursor)
        self.txt_output.setFont(QFont("Georgia", 12))
        self.txt_output.setText(S("output_placeholder"))
        translation_column.addWidget(self.lbl_output_title)
        translation_column.addWidget(self.txt_output)

        workspace_layout.addLayout(page_column, stretch=1)
        workspace_layout.addLayout(translation_column, stretch=1)

        main_layout.addWidget(header_frame)
        main_layout.addWidget(nav_frame)
        main_layout.addWidget(lang_frame)
        main_layout.addWidget(review_frame)
        main_layout.addWidget(status_frame)
        # نوار پیشرفت: درصد سمت راست (شروع RTL)، نوار در امتداد آن به سمت چپ
        progress_row = QHBoxLayout()
        progress_row.setSpacing(8)
        progress_row.addWidget(self.lbl_percent)
        progress_row.addWidget(self.progress_bar, 1)
        main_layout.addLayout(progress_row)
        main_layout.addLayout(workspace_layout)

        # نوار وضعیت پایین (همیشه دیده می‌شود): نشان مسیر اتصال.
        # قبلاً برچسب «مستقیم» در هدر، بین نام فایل و دکمه‌ها بود.
        tunnel_bar = QFrame()
        tunnel_bar.setObjectName("bar")
        tunnel_bar_layout = QHBoxLayout(tunnel_bar)
        tunnel_bar_layout.setContentsMargins(8, 4, 8, 4)
        tunnel_bar_layout.setSpacing(8)
        self._tunnel_pill = QFrame()
        # 3.4.18: نام یکتا برای اتوماسیون — خواندن متن pill از راه
        # GUI باید بدون ابهام باشد (تایید pill جمینای در 3.4.17).
        self._tunnel_pill.setObjectName("tunnelPill")
        self._tunnel_pill.setAccessibleName("tunnel-status")
        _pill_bg = ("#26261f" if effective_theme(self.cfg) == "dark"
                    else "#eef2f7")
        _pill_border = ("#37362c" if effective_theme(self.cfg) == "dark"
                        else "#dbe2ea")
        self._tunnel_pill.setStyleSheet(
            f"background-color: {_pill_bg}; "
            f"border: 1px solid {_pill_border}; border-radius: 10px;")
        pill_layout = QHBoxLayout(self._tunnel_pill)
        pill_layout.setContentsMargins(10, 2, 10, 2)
        pill_layout.setSpacing(6)
        # 3.4.14: حالت اولیه «در حال بررسی» است، نه «مستقیم» — تا
        # اولین تیک مانیتور (۴۵ ثانیه) تشخیص تمام نشده و قرص نباید
        # چیزی را که هنوز نمی‌داند ادعا کند؛ رنگ هم کهرباییِ حالت
        # checking است تا با اولین _on_tunnel_status هم‌خوان باشد.
        _pill_checking = ("#d97706" if effective_theme(self.cfg) == "dark"
                          else "#b45309")
        self.lbl_tunnel_dot = QLabel("●")
        self.lbl_tunnel_dot.setStyleSheet(
            f"color: {_pill_checking}; font-size: 10pt;")
        self.lbl_tunnel = QLabel(S("tunnel_status_checking"))
        self.lbl_tunnel.setObjectName("lblTunnel")
        self.lbl_tunnel.setAccessibleName("tunnel-status-text")
        self.lbl_tunnel.setStyleSheet(
            f"color: {_pill_checking}; font-weight: bold;")
        pill_layout.addWidget(self.lbl_tunnel_dot)
        pill_layout.addWidget(self.lbl_tunnel)
        self.btn_tunnel_retry = QPushButton(S("tunnel_retry"))
        self.btn_tunnel_retry.setObjectName("btnTunnelRetry")
        self.btn_tunnel_retry.setAccessibleName("tunnel-retry")
        self.btn_tunnel_retry.setVisible(False)
        self.btn_tunnel_retry.clicked.connect(self._on_tunnel_retry)
        tunnel_bar_layout.addWidget(self._tunnel_pill)
        tunnel_bar_layout.addWidget(self.btn_tunnel_retry)
        tunnel_bar_layout.addStretch()
        main_layout.addWidget(tunnel_bar)

        self.apply_output_direction()

    # ----------------------------- تم -----------------------------
    def apply_theme(self):
        mode = effective_theme(self.cfg)
        app = QApplication.instance()
        if app is not None:
            sheet = LIGHT_STYLESHEET if mode == "light" else DARK_STYLESHEET
            # تیک واقعی برای چک‌باکس/رادیو + فلش‌های شفاف اسپینر
            check_url, radio_url, up_url, down_url = ensure_indicator_assets()
            extra = ""
            if check_url:
                extra += (
                    f'\nQCheckBox::indicator:checked {{ image: url("{check_url}"); '
                    "border: none; width: 18px; height: 18px; }"
                )
            if radio_url:
                extra += (
                    f'\nQRadioButton::indicator:checked {{ image: url("{radio_url}"); '
                    "border: none; width: 16px; height: 16px; }"
                )
            if up_url and down_url:
                extra += (
                    "\nQSpinBox::up-button, QSpinBox::down-button {"
                    " subcontrol-origin: border; width: 16px; height: 12px;"
                    " background-color: #787165; border: none; border-radius: 3px;"
                    " margin: 2px; }"
                    f'\nQSpinBox::up-button {{ image: url("{up_url}"); }}'
                    f'\nQSpinBox::down-button {{ image: url("{down_url}"); }}'
                )
            app.setStyleSheet(sheet + extra)

        if mode == "light":
            self.lbl_page.setStyleSheet("font-weight: bold; font-size: 11pt; color: #2b2723;")
            self.lbl_status.setStyleSheet("color: #1e40af; font-weight: bold;")
            self.lbl_percent.setStyleSheet("color: #1e40af; font-weight: bold; font-size: 11pt;")
            self.lbl_page_title.setStyleSheet("font-weight: bold; color: #57534a;")
            self.lbl_output_title.setStyleSheet("font-weight: bold; color: #57534a;")
            self.lbl_image_viewer.setStyleSheet("background-color: #fdfcf8; color: #57534a;")
            self.lbl_lang_hint.setStyleSheet("color: #57534a; font-size: 9pt;")
            self.btn_translate.setStyleSheet("")
            self.btn_batch.setStyleSheet(
                "QPushButton { background-color: #1e40af; color: #ffffff; font-weight: bold; border: 1px solid #1e40af; border-radius: 6px; padding: 8px 16px; }"
                "QPushButton:hover { background-color: #1e3a8a; border-color: #1e3a8a; }"
                "QPushButton:disabled { background-color: #e7dfc9; color: #7d7462; border-color: #c9bda0; }"
            )
        else:
            self.lbl_page.setStyleSheet("font-weight: bold; font-size: 11pt; color: #ede9df;")
            self.lbl_status.setStyleSheet("color: #5b8def; font-weight: bold;")
            self.lbl_percent.setStyleSheet("color: #5b8def; font-weight: bold; font-size: 11pt;")
            self.lbl_page_title.setStyleSheet("font-weight: bold; color: #b3aea0;")
            self.lbl_output_title.setStyleSheet("font-weight: bold; color: #b3aea0;")
            self.lbl_image_viewer.setStyleSheet("background-color: #201f1a; color: #a39e93;")
            self.lbl_lang_hint.setStyleSheet("color: #a39e93; font-size: 9pt;")
            self.btn_translate.setStyleSheet("")
            self.btn_batch.setStyleSheet(
                "QPushButton { background-color: #1e40af; color: #ffffff; font-weight: bold; border: 1px solid #1e40af; border-radius: 6px; padding: 8px 16px; }"
                "QPushButton:hover { background-color: #2a52b8; border-color: #2a52b8; }"
                "QPushButton:disabled { background-color: #1c1b16; color: #6f6c60; border-color: #2b2a22; }"
            )

        # نشان اتصال و قاب بومی هم با تم تازه می‌شوند؛ وگرنه قرص
        # اتصال و حاشیهٔ پنجره رنگ تم قبلی را نگه می‌دارند.
        if hasattr(self, "_tunnel_pill"):
            self._style_tunnel_pill()
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window,
                         QColor(WINDOW_BG[mode]))
        palette.setColor(QPalette.ColorRole.WindowText,
                         QColor(WINDOW_FG[mode]))
        self.setPalette(palette)
        self.setAutoFillBackground(True)
        if self.isVisible():
            apply_native_frame_theme(self, mode)
        # 3.6.18: ذخیرهٔ تنظیمات همین‌جا تم را دوباره اعمال
        # می‌کند و app.setStyleSheet همهٔ ویجت‌ها را repolish
        # می‌کند؛ قرارداد نشانگر همان‌جا دوباره اعلام می‌شود تا
        # شکل ذخیره‌شدهٔ پنل‌ها بعد از ذخیره هم همان بماند.
        self._reassert_cursor_contract()

    def _reassert_cursor_contract(self):
        """قرارداد نشانگر را دوباره اعلام و درستی‌اش را برگردان.

        I-beam فقط داخل کادر ترجمه، فلش عادی همه‌جای دیگر.
        اعلام روی viewport پنل‌هاست، نه خود ویجت، تا نوارهای
        پیمایش و قاب فلش بمانند. برمی‌گرداند True اگر بعد از
        اعلام، شکل‌های ذخیره‌شده دقیقاً قرارداد باشند و هیچ
        override گیرکرده‌ای نباشد. تایمر/جارو/فیلتر رویداد نیست؛
        فقط در نقطه‌هایی صدا زده می‌شود که مالک برگشت مشکل را
        دیده است: ذخیره/بستن تنظیمات و اعمال دوبارهٔ تم.
        """
        try:
            self.txt_source.viewport().setCursor(
                Qt.CursorShape.ArrowCursor)
            self.txt_output.viewport().setCursor(
                Qt.CursorShape.IBeamCursor)
        except Exception:
            return False
        return (
            self.txt_source.viewport().cursor().shape()
            == Qt.CursorShape.ArrowCursor
            and self.txt_output.viewport().cursor().shape()
            == Qt.CursorShape.IBeamCursor
            and QApplication.overrideCursor() is None
        )

    def _check_cursor_after_settings(self):
        """بعد از بستن تنظیمات: قرارداد را برگردان؛ اگر برنگشت،
        به کاربر بگو برنامه را ببندد و دوباره باز کند (3.6.18،
        محض احتیاط به دستور مالک) تا با نشانگر خراب ادامه ندهد."""
        ok = self._reassert_cursor_contract()
        refresh_cursor_under_mouse()
        if not ok:
            # override گیرکرده را یک بار بردار و دوباره بسنج؛
            # اگر باز هم قرارداد برقرار نیست، اعلان بده.
            if QApplication.overrideCursor() is not None:
                QApplication.restoreOverrideCursor()
            ok = self._reassert_cursor_contract()
            refresh_cursor_under_mouse()
        if not ok:
            QMessageBox.warning(
                self, S("cursor_restart_title"),
                S("cursor_restart_body"))
        return ok

    def refresh_ui_language(self, previous_language=None):
        """Refresh all main-window labels without discarding the open book."""
        self.lbl_file.setText(
            f"{os.path.basename(self.current_file)}"
            if self.current_file else S("no_file")
        )
        self.btn_settings.setText(S("settings"))
        self.btn_open.setText(S("open_book"))
        self.lbl_page.setText(
            S("page_label", cur=num(self.current_page + 1), total=num(self.total_pages))
        )
        self.lbl_src_lang.setText(S("src_lang"))
        self.lbl_tgt_lang.setText(S("tgt_lang"))
        self.lbl_lang_hint.setText(S("lang_hint"))
        for combo in (self.combo_src, self.combo_tgt):
            for i in range(combo.count()):
                lang = combo.itemData(i)
                label_key = {"en": "lang_en", "fa": "lang_fa", "ar": "lang_ar", "fr": "lang_fr"}.get(lang)
                if label_key:
                    combo.setItemText(i, S(label_key))

        self.btn_next.setText(S("next_page"))
        self.btn_prev.setText(S("prev_page"))
        self.btn_translate.setText(S("translate_page"))
        self.btn_batch.setText(S("translate_book"))
        self.btn_copy.setText(S("copy"))
        self.btn_copy.setToolTip(S("copy_tip"))
        self.btn_save.setText(S("save"))
        self.act_save_page.setText(S("save_page_act"))
        self.act_save_md.setText(S("save_md_act"))
        self.act_save_html.setText(S("save_html_act"))
        self.btn_view_source.setText(S("view_image") if self.view_source else S("view_source"))
        self.chk_reviewed.setText(S("reviewed"))
        self.chk_reviewed.setToolTip(S("reviewed_tip"))
        self.lbl_output_title.setText(S("output_title"))
        self.txt_output.setPlaceholderText(S("output_placeholder"))
        self.txt_source.setPlaceholderText(S("source_placeholder"))
        old_strings = STRINGS.get(previous_language, {})
        current_output = self.txt_output.toPlainText()
        if current_output == old_strings.get("output_placeholder"):
            self.txt_output.setText(S("output_placeholder"))
        elif current_output == old_strings.get("click_translate"):
            self.txt_output.setText(S("click_translate"))
        self.lbl_page_title.setText(
            S("page_text_title") if self.view_source else S("page_image_title")
        )
        if not self.doc:
            self.lbl_image_viewer.setText(S("image_placeholder"))

        paused = self.batch_worker is not None and self.batch_worker.is_paused()
        self.btn_pause.setText(S("resume_btn") if paused else S("pause"))
        self.btn_cancel_batch.setText(S("cancel_btn"))
        # نشان اتصال هم با زبان تازه نوشته می‌شود؛ پیش از این تا
        # انتشار بعدی وضعیت، متن زبان قبلی می‌ماند.
        _state = getattr(self, "_tunnel_last_state", "checking")
        self.lbl_tunnel.setText(S({
            "tunnel": "tunnel_status_tunnel",
            "direct": "tunnel_status_direct",
            "checking": "tunnel_status_checking",
            "error": "tunnel_status_error",
            "offline": "tunnel_status_offline",
        }.get(_state, "tunnel_status_checking")))
        self.btn_tunnel_retry.setText(S("tunnel_retry"))
        if self.job and self.job.count():
            self.lbl_status.setText(S("resume_hint", n=num(self.job.count())))
        else:
            self.lbl_status.setText(S("ready"))
        self.update_stats()

        # درصد حتی وقتی نوار پیشرفت پنهان است هم با زبان تازه نوشته می‌شود
        # تا با ارقام زبان قبلی باقی نماند.
        if self.progress_bar.maximum() > self.progress_bar.minimum():
            pct = round(100 * self.progress_bar.value() / self.progress_bar.maximum())
            self.lbl_percent.setText(S("percent", n=num(pct)))
        elif self.progress_bar.isVisible():
            self.lbl_percent.setText("…")
        else:
            self.lbl_percent.setText(S("percent", n=num(0)))

        app = QApplication.instance()
        if app is not None:
            app.setLayoutDirection(
                Qt.LayoutDirection.RightToLeft if _UI_LANG in ("fa", "ar")
                else Qt.LayoutDirection.LeftToRight
            )

    def _on_system_scheme(self, *_args):
        if self.cfg.get("theme", "system") == "system":
            self.apply_theme()

    # ----------------------------- تنظیمات -----------------------------
    def _settings_cache_key(self):
        # تم و زبان در برچسب‌ها و رنگ‌های دیالوگ پخته‌اند؛ نمونهٔ
        # آماده فقط وقتی معتبر است که هر دو همان باشند.
        return (effective_theme(self.cfg), self.cfg.get("ui_lang", "fa"))

    def _ensure_settings_dialog(self):
        key = self._settings_cache_key()
        dlg = getattr(self, "_settings_dlg", None)
        if dlg is not None and self._settings_dlg_key == key:
            return dlg
        if dlg is not None:
            dlg.deleteLater()
        dlg = SettingsDialog(self.cfg, self, job=self.job)
        dlg.saved.connect(self.on_settings_saved)
        self._settings_dlg = dlg
        self._settings_dlg_key = key
        # پنجرهٔ بومی و نقاشی کامل همین‌جا و در حالت پنهان انجام
        # می‌شود تا هزینه‌اش وسط نمایش نیفتد.
        dlg.winId()
        apply_native_frame_theme(dlg, effective_theme(self.cfg),
                                 disable_transitions=True)
        dlg.ensurePolished()
        if dlg.layout() is not None:
            dlg.layout().activate()
        dlg.grab()
        return dlg

    def _prebuild_settings(self):
        if getattr(self, "_settings_open", False):
            return
        try:
            self._ensure_settings_dialog()
        except Exception:
            # پیش‌ساخت نباید برنامه را بیندازد؛ کلیک روی تنظیمات
            # در آن صورت همان لحظه نمونه را می‌سازد.
            self._settings_dlg = None
            self._settings_dlg_key = None

    def open_settings(self):
        # 3.5.5: نمونهٔ آمادهٔ دیالوگ فقط نمایش داده می‌شود و با
        # بستن پنهان می‌شود، نابود نمی‌شود. وضعیت گزینه‌ها هنگام
        # هر نمایش از کانفیگ تازهٔ روی دیسک تازه می‌شود تا مقدار
        # کهنه یا ویرایش ذخیره‌نشده نماند (3.4.17/3.4.18). دیالوگ
        # بازِ دوم ساخته نمی‌شود؛ اگر باز است همان بالا می‌آید.
        if getattr(self, "_settings_open", False):
            dlg = getattr(self, "_settings_dlg", None)
            if dlg is not None:
                try:
                    dlg.raise_()
                    dlg.activateWindow()
                except Exception:
                    pass
            return
        try:
            self.cfg = load_config()
        except Exception:
            pass
        dlg = self._ensure_settings_dialog()
        dlg.refresh_from_config(self.cfg, job=self.job)
        # جای نهایی پیش از نمایش: QDialog در showEvent خودش را وسط
        # پنجرهٔ اصلی می‌گذارد، یعنی پنجره اول گوشهٔ صفحه باز و بعد
        # جابه‌جا می‌شود. move پیش از نمایش آن را حذف می‌کند.
        center = self.frameGeometry().center()
        geo = dlg.frameGeometry()
        geo.moveCenter(center)
        screen = dlg.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            geo.moveLeft(max(avail.left(),
                             min(geo.left(), avail.right() - geo.width())))
            geo.moveTop(max(avail.top(),
                            min(geo.top(), avail.bottom() - geo.height())))
        dlg.move(geo.topLeft())
        apply_native_frame_theme(dlg, effective_theme(self.cfg),
                                 disable_transitions=True)
        dlg.ensurePolished()
        if dlg.layout() is not None:
            dlg.layout().activate()
        dlg.grab()
        self._settings_open = True
        try:
            dlg.show()
            dlg.repaint()
            dlg.exec()
        finally:
            self._settings_open = False
            # 3.6.18: بستن تنظیمات (ذخیره یا لغو) نقطهٔ برگشت
            # مشکل نشانگر بود؛ قرارداد همان‌جا برگردانده و
            # سنجیده می‌شود و اگر برنگشت اعلان بستن/باز کردن
            # دوباره به کاربر نشان داده می‌شود.
            self._check_cursor_after_settings()

    def on_settings_saved(self, new_cfg):
        self.cfg = new_cfg
        # PILL-TEARDOWN (3.4.8, run2f): ذخیرهٔ direct باید همان‌جا
        # تونل را تخریب کند — پیش از این هیچ مسیری از ذخیرهٔ تنظیمات
        # به مدیر تونل نمی‌رسید و فرزند aether بعد از ذخیرهٔ direct
        # ۳۲۰ ثانیه زنده ماند. apply_settings فرزند را می‌کشد و pill
        # را همان‌جا به «مستقیم» برمی‌گرداند.
        tunnel.TunnelManager.get().apply_settings(new_cfg.get("tunnel"))
        # 3.4.16 (pill وابسته به ارائه‌دهنده): ارائه‌دهنده/آدرس ممکن
        # است عوض شده باشد — مسیر را برای ارائه‌دهندهٔ تازه همان‌جا
        # بسنج تا pill تا تیک ۴۵ ثانیه‌ای روی حالت ارائه‌دهندهٔ قبلی
        # نماند. در ترد جدا می‌دود تا ذخیره قفل نشود.
        self._start_refresh_worker(reevaluate=True)
        self.apply_theme()
        self.apply_output_direction()
        if new_cfg.get("ui_lang", "fa") != _UI_LANG:
            previous_language = _UI_LANG
            set_ui_lang(new_cfg.get("ui_lang", "fa"))
            self.refresh_ui_language(previous_language)
            self.lbl_status.setText(S("lang_changed_note"))
        # اگر ویرایشگر تمپلیت تغییر کرده باشد، ساختار همگام می‌شود
        if self.job is not None:
            self.structure = self.job.structure
        # اعمال فوری به ترجمهٔ کل کتابِ متوقفشده (موتور در صفحهٔ بعد بازساخته می‌شود)
        if self.batch_worker is not None:
            self.batch_worker.update_settings(self.cfg)
            self.lbl_status.setText(S("settings_applied"))
        # 3.6.18: ذخیره (از جمله بازنشانی تنظیمات که دیالوگ را
        # باز نگه می‌دارد) قرارداد نشانگر را همان‌جا برمی‌گرداند.
        self._reassert_cursor_contract()

    # ----------------------------- جهت ترجمه (مبدأ/مقصد) -----------------------------
    def on_src_changed(self, _index):
        src = self.combo_src.currentData()
        if src == self._tgt_lang:
            # قفل دوگانه: مقصد با مبدأ یکی نمی‌شود — مقصد به مبدأ قبلی جابه‌جا می‌شود
            self._sync_combo(self.combo_tgt, self._src_lang)
            self._tgt_lang = self._src_lang
        self._src_lang = src
        self._apply_direction(f"{self._src_lang}2{self._tgt_lang}")

    def on_tgt_changed(self, _index):
        tgt = self.combo_tgt.currentData()
        if tgt == self._src_lang:
            # قفل دوگانه: مبدأ با مقصد یکی نمی‌شود — مبدأ به مقصد قبلی جابه‌جا می‌شود
            self._sync_combo(self.combo_src, self._tgt_lang)
            self._src_lang = self._tgt_lang
        self._tgt_lang = tgt
        self._apply_direction(f"{self._src_lang}2{self._tgt_lang}")

    @staticmethod
    def _sync_combo(combo, lang):
        """تنظیم کومبو بدون شلیک سیگنال (جلوگیری از حلقه و پرش چیدمان)."""
        if combo.currentData() == lang:
            return
        combo.blockSignals(True)
        for i in range(combo.count()):
            if combo.itemData(i) == lang:
                combo.setCurrentIndex(i)
                break
        combo.blockSignals(False)

    def _apply_direction(self, direction):
        parts = direction.split("2")
        if len(parts) == 2:
            self._src_lang, self._tgt_lang = parts
        if self.cfg.get("direction") != direction:
            self.cfg["direction"] = direction
            save_config(self.cfg)
        if self.job is not None:
            self.job.switch_direction(direction)
            self.update_stats()
            if self.doc:
                self.refresh_current_page()
        self.apply_output_direction()

    def apply_output_direction(self):
        d = DIRECTIONS.get(self.cfg.get("direction", "en2fa"), DIRECTIONS["en2fa"])
        # پنل ترجمه: جهت متن از زبانِ مقصد پیروی می‌کند (انگلیسی → چپ‌چین)
        self.txt_output.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if d["rtl"] else Qt.LayoutDirection.LeftToRight
        )
        # پنل متن مبدأ: جهت از زبانِ مبدأ پیروی می‌کند (فارسی/عربی → راست‌چین)
        self.txt_source.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if d.get("source_rtl")
            else Qt.LayoutDirection.LeftToRight
        )
        # عنوان پنل‌ها ثابت می‌ماند تا با تعویض جهت، چیدمان نپرد

    # ----------------------------- فایل و صفحات -----------------------------
    def set_file_label(self, file_path):
        """فقط نام فایل در هدر — بدون تعداد صفحات (به درخواست کاربر)."""
        self.lbl_file.setText(f"{os.path.basename(file_path)}")

    def open_file(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self, S("open_title"), "", "Books (*.pdf *.epub)"
        )
        refresh_cursor_under_mouse()
        if not file_path:
            return
        old_doc, old_view = self.doc, self.view_doc

        def _fail_open(detail):
            # بازگرداندن وضعیت قبلی + پیام خطای واضح (دیالوگ + کادر
            # خروجی)؛ باز شدنِ بی‌صدای فایل خراب/خالی با صفحهٔ ۰/۰ (OPS-17)
            if self.doc is not old_doc:
                try:
                    self.doc.close()
                except Exception:  # noqa: BLE001
                    pass
            if self.view_doc is not old_view:
                try:
                    self.view_doc.close()
                except Exception:  # noqa: BLE001
                    pass
            self.doc, self.view_doc = old_doc, old_view
            message = S("file_error", detail=detail)
            self.txt_output.setText(message)
            QMessageBox.critical(self, S("file_error_title"), message)

        try:
            self.doc = pymupdf.open(file_path)
            self.view_doc = pymupdf.open(file_path)
        except Exception as exc:  # noqa: BLE001
            # بازگرداندن وضعیت قبلی تا سند و job از هم جدا نیفتند
            _fail_open(str(exc))
            return
        # بستن اسناد قبلی (نشت هندل/حافظه در باز کردن‌های پشت‌سرهم)
        # برخی نسخه‌های PyMuPDF فایل خراب را باز می‌کنند ولی شمارش
        # صفحه‌هایش خطا می‌دهد؛ و فایل خالی را بی‌صدا با ۰ صفحه باز
        # می‌کنند. هر دو «باز نشده» حساب می‌شوند، نه کتاب ۰ صفحه‌ای.
        try:
            page_count = len(self.doc)
        except Exception as exc:  # noqa: BLE001
            _fail_open(str(exc))
            return
        if page_count == 0:
            _fail_open(S("file_no_pages"))
            return
        for old in (old_doc, old_view):
            if old is not None:
                try:
                    old.close()
                except Exception:  # noqa: BLE001
                    pass

        self.current_file = file_path
        self.total_pages = len(self.doc)
        self.current_page = 0
        self.job = JobStore(file_path).load()
        self.job.switch_direction(self.cfg.get("direction", "en2fa"))
        self.structure = self.job.structure
        self.view_source = False

        self.set_file_label(file_path)
        self.update_ui_controls()
        self.update_stats()
        self.refresh_current_page()

        legacy_done = len(self.job.data.get("legacy_translations", {}))
        done = self.job.count()
        if legacy_done:
            self.lbl_status.setText(
                S("legacy_job_archived", n=num(legacy_done))
            )
        elif done:
            self.lbl_status.setText(S("resume_hint", n=num(done)))
        else:
            self.lbl_status.setText(S("ready"))

        # (الف) تحلیل محلی ساختار + (ب) پاس عمیق AI — در صورت فعال بودن در تنظیمات
        self.auto_analyze_structure()

    # ----------------------------- ساختار کتاب (الف/ب) -----------------------------
    def _enrich_structure(self, structure):
        """پاک‌سازی ساختار ذخیره‌شده + TOC/عنوان بومی EPUB + نامزدهای واژه‌نامه."""
        if not isinstance(structure, dict):
            structure = {}
        structure = core.clean_structure(structure)
        ctx = core.build_book_context(
            self.doc, self.current_file, structure)
        if ctx.get("toc") and not structure.get("toc"):
            structure["toc"] = ctx["toc"][:40]
        if ctx.get("headings"):
            structure["headings"] = core.clean_structure_items(
                ctx["headings"] + structure.get("headings", []), 20,
                known=(ctx.get("toc") or []) + [ctx.get("title", "")])
        if not structure.get("glossary_candidates"):
            sample = []
            for i in range(min(12, self.total_pages)):
                try:
                    sample.append(extract_page_text(
                        self.doc.load_page(i), self.current_file))
                except Exception:  # noqa: BLE001
                    continue
            structure["glossary_candidates"] = \
                core.extract_glossary_candidates(
                    sample, structure.get("headings", []))
        return structure

    def _rich_context(self, page=None):
        """کانتکست غنی هر صفحه: فصل جاری + واژه‌نامه/نام‌ها + خلاصهٔ کتاب."""
        ctx = core.build_book_context(
            self.doc, self.current_file, self.structure,
            page_number=self.current_page if page is None else page)
        structure = self.structure or {}
        return core.glossary_prompt_block(
            structure.get("glossary") or ctx.get("glossary"),
            structure.get("glossary_candidates"),
            structure.get("names") or ctx.get("names"),
            chapter=ctx.get("chapter", ""),
            summary=structure.get("ai_summary", ""))

    def auto_analyze_structure(self):
        """تحلیل محلی هنگام باز شدن فایل و پاس اختیاری AI (هر دو از تنظیمات قابل قطع)."""
        if not self.doc or not self.job:
            return
        if self.cfg.get("structure_auto", True):
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            QApplication.processEvents()
            try:
                structure = self.job.structure or analyze_structure(self.doc)
                if structure:
                    # ساختار قدیمی آلوده هم همین‌جا پاک و غنی می‌شود
                    structure = self._enrich_structure(structure)
                    if structure != self.job.structure:
                        self.job.structure = structure
                        self.job.save()
                    self.structure = structure
            finally:
                QApplication.restoreOverrideCursor()
        if self.cfg.get("structure_ai", False):
            self.start_ai_structure_pass()

    def start_ai_structure_pass(self):
        """پاس عمیق AI (۱ درخواست برای هر کتاب) — غیرهمزمان؛ نتیجه در job
        ذخیره می‌شود و با نشان ai دوباره اجرا نمی‌شود (3.4.19)."""
        if (not self.doc or not self.job
                or self.structure_worker is not None
                or validate_config(self.cfg)):
            return
        if isinstance(self.job.structure, dict) and self.job.structure.get("ai"):
            return
        parts = []
        ctx = core.build_book_context(
            self.doc, self.current_file, self.job.structure)
        if ctx.get("title"):
            parts.append(f"TITLE: {ctx['title']}  AUTHOR: {ctx.get('author','')}")
        if ctx.get("toc"):
            parts.append("TABLE OF CONTENTS:\n" + "\n".join(ctx["toc"]))
        for i in range(min(8, self.total_pages)):
            try:
                parts.append(extract_page_text(
                    self.doc.load_page(i), self.current_file))
            except Exception:  # noqa: BLE001
                continue
        sample = "\n".join(parts)
        if not sample.strip():
            return
        self.lbl_status.setText(S("structure_ai_running"))
        self.structure_worker = AiStructureWorker(
            self.cfg, sample, self.job.structure, job=self.job
        )
        self.structure_worker.done.connect(self.on_structure_ai_done)
        self.structure_worker.failed.connect(self.on_structure_ai_failed)
        self.structure_worker.finished.connect(self._cleanup_structure_worker)
        self.structure_worker.start()

    def on_structure_ai_done(self, job, merged):
        # نتیجه در job همان کتابی ذخیره می‌شود که نمونه از آن بود — حتی اگر
        # کاربر وسط پاس، کتاب دیگری باز کرده باشد (ضد نشت تمپلیت بین کتاب‌ها)
        target = job if job is not None else self.job
        if target is None:
            return
        target.structure = merged
        target.save()
        if target is self.job:
            self.structure = merged
            self.lbl_status.setText(S("structure_ai_done"))

    def on_structure_ai_failed(self, _message):
        self.lbl_status.setText(S("structure_ai_failed"))

    def _cleanup_structure_worker(self):
        w = self.sender()
        if isinstance(w, QThread):
            w.deleteLater()
            if w is self.structure_worker:
                self.structure_worker = None

    def update_ui_controls(self):
        if self.doc:
            self.lbl_page.setText(S("page_label", cur=num(self.current_page + 1), total=num(self.total_pages)))
            self.btn_prev.setEnabled(self.current_page > 0)
            self.btn_next.setEnabled(self.current_page < self.total_pages - 1)
            self.btn_translate.setEnabled(True)
            self.btn_batch.setEnabled(True)
            self.btn_view_source.setEnabled(True)
            self.btn_save.setEnabled(True)

    def update_stats(self):
        if not self.job:
            self.lbl_stats.setText("")
            return
        self.lbl_stats.setText(
            S("stats", done=num(self.job.count()), total=num(self.total_pages),
              rev=num(self.job.reviewed_count()))
        )

    def refresh_current_page(self, keep_output=False):
        """نمایش تصویر/مبدأ در پنل راست و ترجمهٔ ذخیره‌شده در پنل چپ.

        keep_output=True: متن پنل چپ دست‌نخورده می‌ماند (بعد از ترجمهٔ کل کتاب)."""
        if not self.doc:
            return
        view = self.view_doc or self.doc  # حین ترجمهٔ کل کتاب از دستگاه جدا خوانده می‌شود
        self.lbl_page.setText(S("page_label", cur=num(self.current_page + 1), total=num(self.total_pages)))

        # پنل صفحهٔ مبدأ (راست)
        if self.view_source:
            try:
                text = extract_page_text(view.load_page(self.current_page),
                                     self.current_file)
                self.txt_source.setPlainText(text.strip() or S("no_text_page"))
            except Exception as exc:  # noqa: BLE001
                self.txt_source.setPlainText(S("extract_error", detail=exc))
        else:
            self.render_page_image()

        # پنل ترجمه (چپ)
        cached = self.job.get(self.current_page) if self.job else None
        if cached:
            if not keep_output:
                self.txt_output.setText(cached)
            self.btn_copy.setEnabled(True)
            self.chk_reviewed.setEnabled(True)
            self.chk_reviewed.blockSignals(True)
            self.chk_reviewed.setChecked(self.job.is_reviewed(self.current_page))
            self.chk_reviewed.blockSignals(False)
        else:
            if not keep_output:
                self.txt_output.setText(S("click_translate"))
            self.btn_copy.setEnabled(False)
            self.chk_reviewed.blockSignals(True)
            self.chk_reviewed.setChecked(False)
            self.chk_reviewed.blockSignals(False)
            self.chk_reviewed.setEnabled(False)

    def render_page_image(self):
        if not self.doc:
            return
        view = self.view_doc or self.doc
        try:
            pix = view.load_page(self.current_page).get_pixmap(
                matrix=pymupdf.Matrix(1.5, 1.5)
            )
            pixmap = QPixmap()
            pixmap.loadFromData(pix.tobytes("png"))
            self.lbl_image_viewer.setPixmap(pixmap)
        except Exception as exc:  # noqa: BLE001
            self.lbl_image_viewer.setText(S("render_error", detail=exc))

    def _sync_nav_buttons(self):
        """همگام‌سازی فقط دکمه‌های ناوبری (بدون بیدارکردن دکمه‌های قفل‌شدهٔ حالت اشغال)."""
        has = bool(self.doc)
        self.btn_prev.setEnabled(has and self.current_page > 0)
        self.btn_next.setEnabled(has and self.current_page < self.total_pages - 1)

    def next_page(self):
        if self.doc and self.current_page < self.total_pages - 1:
            self._following_batch = False  # کاربر خودش جابجا شد — دنبال‌کردن متوقف
            self.current_page += 1
            if self.batch_worker is None:
                self.update_ui_controls()
            else:
                self._sync_nav_buttons()
            self.refresh_current_page(keep_output=self.batch_worker is not None)

    def prev_page(self):
        if self.doc and self.current_page > 0:
            self._following_batch = False
            self.current_page -= 1
            if self.batch_worker is None:
                self.update_ui_controls()
            else:
                self._sync_nav_buttons()
            self.refresh_current_page(keep_output=self.batch_worker is not None)

    def toggle_view(self):
        self.view_source = not self.view_source
        self.scroll_area.setVisible(not self.view_source)
        self.txt_source.setVisible(self.view_source)
        self.lbl_page_title.setText(
            S("page_text_title") if self.view_source
            else S("page_image_title")
        )
        self.btn_view_source.setText(
            S("view_image") if self.view_source
            else S("view_source")
        )
        self.refresh_current_page()

    def on_reviewed_toggled(self, checked):
        if not self.job or not self.job.get(self.current_page):
            self.chk_reviewed.setChecked(False)
            return
        self.job.set_reviewed(self.current_page, checked)
        self.job.save()
        self.update_stats()

    # ----------------------------- حالت اشغال -----------------------------
    def set_busy(self, busy, lock_navigation=True):
        widgets = [
            self.btn_translate, self.btn_batch, self.btn_open, self.btn_settings,
            self.btn_save,
            self.combo_src, self.combo_tgt, self.chk_reviewed, self.btn_view_source,
        ]
        if lock_navigation:
            # در ترجمهٔ تک‌صفحه ناوبری قفل است (نتیجه به صفحهٔ جاری نوشته می‌شود)؛
            # در ترجمهٔ کل کتاب آزاد می‌ماند (call با lock_navigation=False).
            widgets += [self.btn_prev, self.btn_next]
        for widget in widgets:
            widget.setEnabled(not busy)
        if busy:
            self.btn_copy.setEnabled(False)

    def _status_bar_busy(self):
        """آیا فعالیتی در جریان است که نوار وضعیت باید برایش بماند؟

        ترجمهٔ تک‌صفحه یا کل کتاب؛ حالت توقفِ موقت هم «در جریان» حساب
        می‌شود، چون دکمه‌های ادامه/لغو داخل همین نوارند."""
        if self.single_worker is not None and self.single_worker.isRunning():
            return True
        w = self.batch_worker
        return w is not None and w.isRunning()

    def _arm_status_hide(self, delay=6000):
        """اگر کاری در جریان نیست، مخفی‌شدن نوار را زمان‌بندی کن؛
        وگرنه تایمر را نگه دار تا نوار وسط کار ناپدید نشود."""
        if self._status_bar_busy():
            self._status_hide_timer.stop()
        else:
            self._status_hide_timer.start(delay)

    def _hide_status_if_idle(self):
        if not self._status_bar_busy():
            self._status_frame.setVisible(False)

    def _show_status(self, text, controls=None):
        self.lbl_status.setText(text)
        self._status_frame.setVisible(True)
        self._arm_status_hide(4000)
        if controls is not None:
            self.btn_pause.setVisible(controls)
            self.btn_cancel_batch.setVisible(controls)

    def _set_batch_controls(self, active):
        """دکمه‌های توقف/لغو فقط هنگام اجرای ترجمهٔ کل کتاب فعال می‌شوند.

        (این دکمه‌ها در سازنده غیرفعال می‌شوند؛ بدون این تابع عملاً
        هیچ‌وقت قابل کلیک نبودند — «کلا خاموش» بودند.)
        """
        self.btn_pause.setVisible(active)
        self.btn_cancel_batch.setVisible(active)
        self.btn_pause.setEnabled(active)
        self.btn_cancel_batch.setEnabled(active)

    # ----------------------------- ترجمهٔ تک‌صفحه -----------------------------
    def translate_current_page(self):
        if not self.doc or self.single_worker or self.batch_worker:
            return
        err = validate_config(self.cfg)
        if err:
            QMessageBox.warning(self, S("settings_title"), err)
            self.open_settings()
            return

        self.set_busy(True)
        self._show_status(S("preparing"))
        self.btn_pause.setVisible(False)
        self.btn_cancel_batch.setVisible(True)
        self.btn_cancel_batch.setEnabled(True)
        self._set_progress_visible(True)
        self.progress_bar.setRange(0, 0)
        self.lbl_percent.setText("…")
        self._awaiting_first_chunk = True
        self.txt_output.clear()

        structure_block = structure_prompt_block(self.structure)
        prev_text = self.job.get(self.current_page - 1) if (
            self.job and self.current_page > 0) else ""
        self.single_worker = SinglePageWorker(
            self.doc, self.current_page, self.cfg,
            self.cfg.get("direction", "en2fa"), structure_block or None,
            source_path=self.current_file,
            rich_context=self._rich_context(),
            context_tail=core.rolling_context(prev_text or "", self.cfg),
        )
        self.single_worker.status.connect(self._show_status)
        self.single_worker.progress.connect(self.on_progress)
        self.single_worker.partial.connect(self.on_single_partial)
        self.single_worker.result_ready.connect(self.on_single_result)
        self.single_worker.failed.connect(self.on_single_failed)
        self.single_worker.cancelled.connect(self.on_single_cancelled)
        self.single_worker.finished.connect(self._cleanup_single)
        self.single_worker.start()

    def _cleanup_single(self):
        w = self.sender()
        if isinstance(w, QThread):
            w.deleteLater()
            if w is self.single_worker:
                self.single_worker = None
                self._arm_status_hide()

    def on_progress(self, done, total):
        if total > 1:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(done)
            pct = int(round(done * 100.0 / total))
            self.lbl_percent.setText(S("percent", n=num(pct)))
        else:
            self.progress_bar.setRange(0, 0)
            self.lbl_percent.setText("…")

    def _set_progress_visible(self, visible):
        """نمایش/پنهان‌سازی هم‌زمان نوار و لیبل درصد."""
        self.progress_bar.setVisible(visible)
        self.lbl_percent.setVisible(visible)
        if not visible:
            self.lbl_percent.setText(S("percent", n=num(0)))

    def on_single_partial(self, text):
        if self._awaiting_first_chunk:
            self.txt_output.clear()
            self._awaiting_first_chunk = False
        self.txt_output.append(text)

    def on_single_result(self, text, tail):
        if self.job:
            self.job.set(self.current_page, text)
            self.job.context_tail = tail
            self.job.save()
        self._end_status(S("page_done"))
        self.set_busy(False)
        self.update_ui_controls()
        self.update_stats()
        self.refresh_current_page()

    def on_single_cancelled(self):
        self._end_status(S("cancelled_status"))
        self.set_busy(False)
        self.update_ui_controls()

    def on_single_failed(self, message):
        self._end_status(S("page_failed"))
        self.set_busy(False)
        self.update_ui_controls()
        self.txt_output.setText(message)

    def _end_status(self, text):
        self._set_progress_visible(False)
        self._status_frame.setVisible(True)
        self._set_batch_controls(False)
        self.lbl_status.setText(text)
        self._arm_status_hide()

    # ----------------------------- ترجمهٔ کل کتاب -----------------------------
    def start_batch(self):
        if not self.doc or self.single_worker or self.batch_worker:
            return
        err = validate_config(self.cfg)
        if err:
            QMessageBox.warning(self, S("settings_title"), err)
            self.open_settings()
            return

        dlg = BatchDialog(
            self.total_pages, self.job, self,
            structure_default=bool(self.cfg.get("structure_auto", True)),
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        if dlg.wants_restart():
            self.job.reset_translations()
            self.update_stats()
            self.lbl_status.setText(S("restart_cleared"))

        start, end = dlg.range_0based()
        use_structure = dlg.chk_structure.isChecked()
        qc = dlg.chk_qc.isChecked()
        delay = dlg.spin_delay.value()

        if self.cfg.get("provider") == "anthropic":
            # Claude is a paid API: show a rough cost estimate for a long
            # translation and let the user back out. Small jobs start
            # without the prompt; the choice itself is never blocked.
            estimate = core.estimate_anthropic_cost_for_pages(
                self.doc, self.cfg.get("model", ""), start, end
            )
            if estimate["usd"] >= 1.0:
                unknown = (
                    S("anthropic_cost_unknown") if not estimate["known_model"] else ""
                )
                body = S(
                    "anthropic_cost_body",
                    a=num(start + 1),
                    b=num(end + 1),
                    model=estimate["model"],
                    tokens=f"{estimate['input_tokens'] + estimate['output_tokens']:,}",
                    in_tokens=f"{estimate['input_tokens']:,}",
                    out_tokens=f"{estimate['output_tokens']:,}",
                    usd=f"{estimate['usd']:.2f}",
                    unknown=unknown,
                )
                answer = QMessageBox.question(
                    self,
                    S("anthropic_cost_title"),
                    body,
                    QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel,
                )
                if answer != QMessageBox.StandardButton.Ok:
                    return

        structure_block = None
        if use_structure:
            if not self.job.structure:
                QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                QApplication.processEvents()
                try:
                    self.job.structure = self._enrich_structure(
                        analyze_structure(self.doc) or {})
                    self.job.save()
                finally:
                    QApplication.restoreOverrideCursor()
                self.structure = self.job.structure
            structure_block = structure_prompt_block(self.job.structure)
            if self.cfg.get("structure_ai", False):
                # پاس عمیق AI به‌صورت غیرهمزمان؛ برای این اجرا و اجراهای بعد ذخیره می‌شود
                self.start_ai_structure_pass()

        self.batch_params = {
            "start": start, "end": end,
            "structure_block": structure_block, "qc": qc, "delay": delay,
        }

        self.txt_output.clear()
        # 3.4.16: سربرگ محدودهٔ واقعیِ این اجرا را نشان می‌دهد، نه
        # محدودهٔ انتخاب‌شده را. با «ادامه»، صفحات ذخیره‌شده رد
        # می‌شوند و اولین صفحهٔ ناتمام اول است: missing_pages
        # 0-based برمی‌گرداند و نمایش 1-based است — با ۵۶ صفحهٔ
        # ذخیره‌شدهٔ پیوسته (۱ تا ۵۶) اولین ناتمام ۵۷ است، نه ۵۶.
        # با «شروع از اول» ذخیره همین بالاتر پاک شده، پس missing
        # کل محدوده است و سربرگ همان «از اول» می‌شود.
        _todo_now = (
            self.job.missing_pages(start, end)
            if self.job is not None else []
        )
        _first_page = (_todo_now[0] + 1) if _todo_now else (start + 1)
        header = S("batch_header", a=num(_first_page), b=num(end + 1))
        header += S("quality_max_on" if core.quality_mode_of(self.cfg) == "max"
                    else "quality_fast_on")
        if qc:
            header += S("qc_on")
        self.txt_output.append(header)
        self.txt_output.append("")

        self.launch_batch_worker()
        self.lbl_status.setText(S("batch_starting"))

    def launch_batch_worker(self):
        p = self.batch_params
        self.batch_worker = BatchWorker(
            self.doc, self.cfg, self.job, p["start"], p["end"],
            self.cfg.get("direction", "en2fa"),
            p["structure_block"], p["qc"], p["delay"],
            source_path=self.current_file,
            rich_context=self._rich_context(p["start"]),
        )
        self.batch_worker.page_status.connect(self._show_status)
        self.batch_worker.page_progress.connect(self.on_progress)
        self.batch_worker.page_started.connect(self.on_batch_page_started)
        self.batch_worker.page_done.connect(self.on_batch_page_done)
        self.batch_worker.paused.connect(self.on_batch_paused)
        self.batch_worker.resumed.connect(self.on_batch_resumed)
        self.batch_worker.quota_paused.connect(self.on_batch_quota)
        self.batch_worker.finished_batch.connect(self.on_batch_finished)
        self.batch_worker.failed.connect(self.on_batch_failed)
        self.batch_worker.finished.connect(self._cleanup_batch)

        self.set_busy(True, lock_navigation=False)  # ناوبری حین ترجمهٔ کل کتاب آزاد می‌ماند
        self._set_progress_visible(True)
        self.progress_bar.setRange(0, 0)
        self.lbl_percent.setText("…")
        self._status_frame.setVisible(True)
        self._status_hide_timer.stop()
        self._set_batch_controls(True)
        self.btn_pause.setText(S("pause"))
        self._batch_started_pages = set()
        self._batch_done_pages = set()
        self._following_batch = True  # نمایش زندهٔ صفحهٔ در حال ترجمه
        self.batch_worker.start()

    def _cleanup_batch(self):
        w = self.sender()
        if isinstance(w, QThread):
            w.deleteLater()
            if w is self.batch_worker:
                self.batch_worker = None
                self._arm_status_hide()

    def on_batch_page_started(self, page):
        """دنبال‌کردن زنده: صفحهٔ در حال ترجمه نمایش داده می‌شود.

        اگر کاربر خودش جابجا شده باشد (_following_batch=False) دیگر مزاحم نمی‌شویم.
        """
        started = getattr(self, "_batch_started_pages", None)
        if started is None:
            started = self._batch_started_pages = set()
            self._batch_done_pages = set()
        started.add(page)
        if not self._following_batch:
            return
        # 3.6.18: pages translate one at a time in order, so the
        # started page is the page being translated; the lowest
        # unfinished page is still followed as a guard.
        pending = started - self._batch_done_pages
        page = min(pending) if pending else page
        if page == self.current_page:
            return
        self.current_page = page
        self._sync_nav_buttons()
        self.refresh_current_page(keep_output=True)

    def on_batch_page_done(self, page, text):
        done_pages = getattr(self, "_batch_done_pages", None)
        if done_pages is not None:
            done_pages.add(page)
        self.txt_output.append(S("page_sep", p=num(page + 1)))
        self.txt_output.append(text)
        self.txt_output.append("")
        self.lbl_page.setText(S("page_label", cur=num(page + 1), total=num(self.total_pages)))
        self.update_stats()
        cursor = self.txt_output.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.txt_output.setTextCursor(cursor)

    def on_batch_paused(self):
        self.btn_pause.setText(S("resume_btn"))
        self.btn_settings.setEnabled(True)  # حین توقف می‌توان تنظیمات را ویرایش کرد
        self.lbl_status.setText(S("paused_status"))

    def on_batch_resumed(self):
        self.btn_pause.setText(S("pause"))
        self.btn_settings.setEnabled(False)
        self.lbl_status.setText(S("resumed_status"))

    def on_batch_quota(self, message):
        self.lbl_status.setText(S("quota_status"))
        self.btn_pause.setText(S("resume_btn"))
        self.btn_settings.setEnabled(True)  # تا تنظیمات را اصلاح کنید
        QMessageBox.warning(self, S("quota_title"), message)

    def on_batch_finished(self, message):
        self._idle_after_batch()
        self.lbl_status.setText(message)
        QMessageBox.information(self, S("batch_done_title"), message)

    def on_batch_failed(self, message):
        self._idle_after_batch()
        self.lbl_status.setText(S("batch_failed_status"))
        QMessageBox.critical(self, S("error_title"), message)

    def _idle_after_batch(self):
        self.batch_params = None
        self._following_batch = False
        self._set_progress_visible(False)
        self._set_batch_controls(False)
        self.set_busy(False)
        self.update_ui_controls()
        self.update_stats()
        # خروجی جریانیِ کل کتاب حفظ می‌شود تا کاربر بتواند آن را مرور/ذخیره کند
        self.refresh_current_page(keep_output=True)

    def on_pause_clicked(self):
        w = self.batch_worker
        if w is not None and w.isRunning():
            if w.is_paused():
                w.resume()
            else:
                w.pause()
            return
        # ترد قبلاً تمام شده (مثلاً سهمیه) — اجرای جدید با همان پارامترها
        if self.batch_params:
            self.lbl_status.setText(S("resume_from_missing"))
            self.launch_batch_worker()

    def on_cancel_batch(self):
        w = self.batch_worker
        if w is not None and w.isRunning():
            self.lbl_status.setText(S("cancelling"))
            self.btn_cancel_batch.setEnabled(False)
            w.cancel()
        elif self.single_worker is not None \
                and self.single_worker.isRunning():
            self.lbl_status.setText(S("cancelling"))
            self.btn_cancel_batch.setEnabled(False)
            self.single_worker.cancel()
        else:
            self._idle_after_batch()
            self.lbl_status.setText(S("cancelled_status"))

    # ----------------------------- ذخیره و خروجی -----------------------------
    def _translation_active(self):
        """آیا ترجمه‌ای در حال اجراست؟ (خروجی گرفتن هم‌زمان با تردها امن نیست:
        job در حال تغییر است و سند pymupdf هم thread-safe نیست.)"""
        if self.single_worker is not None and self.single_worker.isRunning():
            return True
        w = self.batch_worker
        return w is not None and w.isRunning() and not w.is_paused()

    def _source_name(self):
        return os.path.basename(self.current_file or "book")

    def save_current_page(self):
        if not self.job or not self.job.get(self.current_page):
            QMessageBox.information(self, S("save_title"), S("save_first_page"))
            return
        if self._translation_active():
            QMessageBox.information(self, S("save_title"), S("export_busy"))
            return
        stem = os.path.splitext(self._source_name())[0]
        path, _ = QFileDialog.getSaveFileName(
            self, S("save_page_title"),
            f"{stem}_page{self.current_page + 1}.txt", "Text (*.txt)",
        )
        if not path:
            return
        try:
            export_page_text(
                self.job.get(self.current_page), self._source_name(),
                self.current_page, path,
                direction=self.cfg.get("direction", "en2fa"),
            )
        except Exception as exc:  # noqa: BLE001 — خطای نوشتن نباید برنامه را بیندازد
            QMessageBox.critical(
                self, S("save_title"), S("save_error", detail=exc)
            )
            return
        QMessageBox.information(self, S("save_title"), S("saved_msg", path=path))

    def save_book_markdown(self):
        if not self.job or self.job.count() == 0:
            QMessageBox.information(self, S("save_title"), S("save_none"))
            return
        if self._translation_active():
            QMessageBox.information(self, S("save_title"), S("export_busy"))
            return
        stem = os.path.splitext(self._source_name())[0]
        path, _ = QFileDialog.getSaveFileName(
            self, S("save_book_title"), f"{stem}_translated.md",
            "Markdown (*.md)",
        )
        if not path:
            return
        try:
            export_markdown(
                self.job, self._source_name(), path,
                direction=self.cfg.get("direction", "en2fa"),
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(
                self, S("save_title"), S("save_error", detail=exc)
            )
            return
        QMessageBox.information(self, S("save_title"), S("saved_msg", path=path))

    def save_book_html(self):
        if not self.job or self.job.count() == 0:
            QMessageBox.information(self, S("save_title"), S("save_none"))
            return
        if self._translation_active():
            QMessageBox.information(self, S("html_title"), S("export_busy"))
            return
        out_dir = QFileDialog.getExistingDirectory(self, S("html_dir_title"))
        if not out_dir:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        try:
            index_path = export_html(
                self.job, self.doc, self._source_name(), out_dir,
                direction=self.cfg.get("direction", "en2fa"),
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(
                self, S("html_title"), S("save_error", detail=exc)
            )
            return
        finally:
            QApplication.restoreOverrideCursor()
        QMessageBox.information(
            self, S("html_title"), S("html_done", path=index_path)
        )

    def copy_translation(self):
        text = self.txt_output.toPlainText()
        if not text:
            return
        QApplication.clipboard().setText(text)
        # بازخورد باید جلوی چشم کاربر باشد: هم نوار وضعیت (که ممکن است پنهان
        # باشد) نمایش داده می‌شود، هم خود دکمه موقتاً «کپی شد» نشان می‌دهد
        # تا کاربر برای اطمینان چند بار کلیک نکند.
        self._show_status(S("copied"))
        self.btn_copy.setText(S("copied"))
        QTimer.singleShot(1600, self._restore_copy_label)

    def _restore_copy_label(self):
        self.btn_copy.setText(S("copy"))


# ============================== تک‌نمونه‌ای ==============================
# 3.5.10: اجرای دوم برنامه — حتی نسخهٔ دیگری با نام exe متفاوت —
# نباید نمونهٔ دوم با تونل دوم بسازد (اثبات زنده 2026-12-13: نمونهٔ
# 3.5.7 از 17:20 و نمونهٔ 3.5.9 از 18:57 هم‌زمان باز بودند و دومی
# روی فایل‌های هویت قفل‌شده مرد). موتکس نام‌دار ویندوز مستقل از نام
# exe و نسخه است و به پوشهٔ پروفایل (تنظیمات/هویت تونل) گره خورده:
# دو اجرا با یک پروفایل یکی می‌شوند، پروفایل جدا عمداً جداست.
# اجرای دوم پنجرهٔ موجود را جلو می‌آورد؛ اگر پنجره‌ای پیدا نشد با
# پیام روشن بسته می‌شود و هیچ تونلی نمی‌سازد.
_SINGLE_INSTANCE_HANDLE = None
_SINGLE_INSTANCE_PID_FILE = "single-instance.pid"


def _single_instance_mutex_name(profile_dir=None):
    folder = profile_dir or core.config_dir()
    key = os.path.normcase(os.path.abspath(folder))
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    return f"Local\\KamanAITranslator.SingleInstance.{digest}"


def _acquire_single_instance():
    """True یعنی این اجرا نمونهٔ اصلی است و ادامه می‌دهد؛ False
    یعنی نمونه‌ای با همین پروفایل از قبل باز است. روی غیرویندوز
    و وقتی ساخت موتکس خودش شکست بخورد، برنامه قفل نمی‌شود."""
    global _SINGLE_INSTANCE_HANDLE
    if sys.platform != "win32":
        return True
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [
            ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        handle = kernel32.CreateMutexW(
            None, False, _single_instance_mutex_name())
        if not handle:
            return True
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(ctypes.c_void_p(handle))
            return False
        # دسته تا پایان پروسس زنده می‌ماند؛ بستنش موتکس را آزاد
        # می‌کرد و نمونهٔ دوم راه می‌افتاد.
        _SINGLE_INSTANCE_HANDLE = handle
    except Exception:
        return True
    try:
        pid_path = os.path.join(
            core.config_dir(), _SINGLE_INSTANCE_PID_FILE)
        with open(pid_path, "w", encoding="utf-8") as fh:
            fh.write(str(os.getpid()))
    except OSError:
        pass
    return True


def _release_single_instance_pid():
    try:
        pid_path = os.path.join(
            core.config_dir(), _SINGLE_INSTANCE_PID_FILE)
        with open(pid_path, encoding="utf-8") as fh:
            if fh.read().strip() != str(os.getpid()):
                return
        os.remove(pid_path)
    except OSError:
        pass


def _activate_existing_instance():
    """پنجرهٔ نمونهٔ موجود را جلو بیاور؛ True یعنی پیدا و فعال شد.
    اول پنجرهٔ همان پروسسی که pidش ثبت شده، وگرنه هر پنجرهٔ
    مترجم؛ چند ثانیه صبر می‌کند تا نمونه‌ای که تازه در حال بالا
    آمدن است پنجره‌اش را بسازد."""
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        want_pid = 0
        try:
            pid_path = os.path.join(
                core.config_dir(), _SINGLE_INSTANCE_PID_FILE)
            with open(pid_path, encoding="utf-8") as fh:
                want_pid = int(fh.read().strip() or 0)
        except (OSError, ValueError):
            want_pid = 0
        enum_proc = ctypes.WINFUNCTYPE(
            ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def find_window():
            found = []

            def callback(hwnd, _lparam):
                if not user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
                    return True
                pid = ctypes.c_ulong(0)
                user32.GetWindowThreadProcessId(
                    ctypes.c_void_p(hwnd), ctypes.byref(pid))
                if want_pid and pid.value == want_pid:
                    found.append(hwnd)
                    return False
                length = user32.GetWindowTextLengthW(
                    ctypes.c_void_p(hwnd))
                if length:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(
                        ctypes.c_void_p(hwnd), buf, length + 1)
                    if buf.value.lower().startswith(
                            "kaman ai translator v"):
                        found.append(hwnd)
                        return False
                return True

            user32.EnumWindows(enum_proc(callback), None)
            return found[0] if found else None

        for _ in range(30):
            hwnd = find_window()
            if hwnd:
                user32.ShowWindow(ctypes.c_void_p(hwnd), 9)  # SW_RESTORE
                user32.BringWindowToTop(ctypes.c_void_p(hwnd))
                user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
                return True
            time.sleep(0.1)
    except Exception:
        return False
    return False


def _show_already_running_message():
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.MessageBoxW(
            None,
            "مترجم هوش مصنوعی کمن از قبل باز است؛ نمونهٔ دوم "
            "ساخته نشد.\n"
            "Kaman AI Translator is already running; a second "
            "instance was not started.",
            "Kaman AI Translator",
            0x00000040 | 0x00010000,  # MB_ICONINFORMATION | MB_SETFOREGROUND
        )
    except Exception:
        pass


if __name__ == "__main__":
    import atexit
    if not _acquire_single_instance():
        if not _activate_existing_instance():
            _show_already_running_message()
        sys.exit(0)
    atexit.register(_release_single_instance_pid)
    app = QApplication(sys.argv)
    window = ModernTranslatorApp()
    window.show()
    # 3.4.15: اگر پروسس پایتون بدون closeEvent تمام شد (استثنای
    # مهارنشده، خروجی از مسیری دیگر)، فرزندهای تونل یتیم نمانند و
    # bootloader بتواند _MEI را پاک کند. closeEvent که اجرا شده
    # باشد، این stop() دوم بی‌اثر است.
    try:
        atexit.register(lambda: tunnel.TunnelManager.get().stop(deadline_s=2))
    except Exception:
        pass
    sys.exit(app.exec())
