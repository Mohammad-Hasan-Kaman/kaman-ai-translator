"""آپدیت داخل برنامه برای هسته‌ها/فایل‌های متصل مترجم — 3.4.19.

همان رفتار آپدیت‌کنندهٔ کمند (6.1.43 + psiphon_servers در 6.1.45):
بررسی آخرین نسخهٔ upstream، دانلود، تأیید (SHA-256 برای هستهٔ اتر از
فایل checksum خود ریلیز؛ امضای RSA سایفون + حداقل ۵۰ ورودی برای لیست
سرورها)، پشتیبان قبل از جایگزینی، تست سلامت بعد از جایگزینی (اتر:
--version + بالا آمدن تونل؛ لیست: باز شدن ورودی‌ها)، و در صورت اختلال
بازیابی نسخهٔ قبلی + پیام واضح به کاربر که آخرین نسخهٔ برنامه را دانلود
و نصب کند — نه خرابی خاموش.

موتورها:
  aether          هستهٔ اتر + psiphon-tunnel-core + مجوزها
                  (CluvexStudio/Aether، asset ویندوزی + sha256)
  psiphon_servers لیست امضاشدهٔ سرورهای سایفون (S3 رسمی سایفون)

مسیر دانلود: تونل خود برنامه (اگر بالاست) ← مستقیم.
پروکسی سیستم استفاده نمی‌شود؛ تونل کمند/PattN هرگز قرض گرفته نمی‌شود.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from email.utils import formatdate, parsedate_to_datetime

import psiphon_servers
import tunnel

AETHER_REPO = "CluvexStudio/Aether"
AETHER_ASSET = "aether-windows-x86_64.zip"
AETHER_CHECKSUM_ASSET = "aether-windows-x86_64.zip.sha256"
AETHER_FILES = (
    ("aether.exe", "aether/aether.exe"),
    ("pt/psiphon-tunnel-core.exe", "aether/pt/psiphon-tunnel-core.exe"),
    ("LICENSES/aether-LICENSE.txt", "aether/LICENSES/aether-LICENSE.txt"),
    ("LICENSES/psiphon-tunnel-core-LICENSE.txt",
     "aether/LICENSES/psiphon-tunnel-core-LICENSE.txt"),
    ("LICENSES/psiphon-tunnel-core-THIRD-PARTY-NOTICES.txt",
     "aether/LICENSES/psiphon-tunnel-core-THIRD-PARTY-NOTICES.txt"),
    ("LICENSES/THIRD-PARTY-NOTICES.txt",
     "aether/LICENSES/THIRD-PARTY-NOTICES.txt"),
)
PSIPHON_ID = "psiphon_servers"
FAILURE_FILE = "updater-failure.json"


class UpdateError(Exception):
    """خطای آپدیت که به اختلال نرسیده (دانلود/بررسی) — چیزی عوض نشده."""


class UpdateDisruption(UpdateError):
    """آپدیت باعث اختلال شد و نسخهٔ قبلی برگردانده شد؛ کاربر باید آخرین
    نسخهٔ برنامه را دانلود و نصب کند."""


def parse_version(text):
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    if not match:
        return None
    return tuple(int(g) for g in match.groups())


def version_str(version):
    return ".".join(str(v) for v in version) if version else None


def _no_window_kwargs():
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


class CoreUpdater:
    """vendor_dir: پوشهٔ vendor نصب‌شده (هدف جایگزینی اتر + لیست باندل).
    data_dir: پوشهٔ دادهٔ برنامه (پشتیبان، لیست فعال زیر aether/).
    tunnel_manager: مدیر تونل خود برنامه برای مسیر دانلود و تست سلامت.
    fetcher: برای تست تزریق می‌شود؛ امضا
      fetch(url, headers) -> (status, headers_dict, body_bytes)
    """

    def __init__(self, vendor_dir, data_dir, tunnel_manager=None,
                 fetcher=None, on_log=None, on_progress=None):
        self.vendor_dir = vendor_dir
        self.data_dir = data_dir
        self.manager = tunnel_manager
        self._fetcher = fetcher
        self.on_log = on_log
        self.on_progress = on_progress

    # ------------------------------------------------------------ ابزار

    def _progress(self, stage):
        # مرحلهٔ جاری آپدیت برای نمایش زنده در رابط (3.5.4): کاربر
        # باید همان‌جا ببیند نصب در چه مرحله‌ای است، نه دکمهٔ خاموش.
        if self.on_progress:
            try:
                self.on_progress(stage)
            except Exception:
                pass

    def _log(self, text):
        if self.on_log:
            try:
                self.on_log(text)
            except Exception:
                pass

    @property
    def active_dir(self):
        return os.path.join(self.data_dir, "aether")

    def _routes(self):
        """نردبان مسیر دانلود: تونل خودمان ← مستقیم. پروکسی سیستم
        عمداً نیست: ممکن است مال کمند/PattN باشد و مترجم تونل هیچ
        برنامهٔ دیگری را قرض نمی‌گیرد."""
        routes = []
        if self.manager is not None:
            try:
                proxy = self.manager.http_proxy_url()
            except Exception:
                proxy = ""
            if proxy:
                routes.append(("tunnel", proxy))
        routes.append(("direct", ""))
        return routes

    def _fetch(self, url, headers=None, timeout=60):
        if self._fetcher is not None:
            return self._fetcher(url, headers or {})
        last_error = None
        last_http = None
        for _name, proxy in self._routes():
            https = urllib.request.HTTPSHandler(
                context=tunnel.secure_ssl_context())
            if proxy:
                opener = urllib.request.build_opener(
                    urllib.request.ProxyHandler(
                        {"http": proxy, "https": proxy}), https)
            else:
                opener = urllib.request.build_opener(
                    urllib.request.ProxyHandler({}), https)
            req = urllib.request.Request(
                url, headers={"User-Agent": "kaman-ai-translator-updater",
                              **(headers or {})})
            try:
                with opener.open(req, timeout=timeout) as resp:
                    return (resp.status,
                            {k.lower(): v for k, v in resp.headers.items()},
                            resp.read())
            except urllib.error.HTTPError as exc:
                body = exc.read() if exc.fp else b""
                result = (exc.code,
                          {k.lower(): v
                           for k, v in (exc.headers or {}).items()},
                          body)
                if exc.code < 400:
                    return result
                # خروجی یک مسیر ممکن است از نظر جغرافیایی/نرخ مسدود
                # باشد (403/429) ولی مسیر بعدی جواب بدهد.
                last_http = result
                continue
            except Exception as exc:  # noqa: BLE001 - مسیر بعدی
                last_error = exc
                continue
        if last_http is not None:
            return last_http
        raise UpdateError(f"download-failed: {last_error}")

    def _backup_dir(self, engine_id, from_tag):
        stamp = time.strftime("%Y%m%d-%H%M%S")
        path = os.path.join(
            self.data_dir, "vendor-backup",
            f"{engine_id}-{from_tag or 'unknown'}-{stamp}")
        os.makedirs(path, exist_ok=True)
        return path

    def _store_failure(self, engine_id, detail):
        try:
            os.makedirs(self.data_dir, exist_ok=True)
            with open(os.path.join(self.data_dir, FAILURE_FILE), "w",
                      encoding="utf-8") as fh:
                json.dump({"engine": engine_id, "detail": str(detail),
                           "at": time.time()}, fh, ensure_ascii=False)
        except OSError:
            pass

    def stored_failure(self):
        try:
            with open(os.path.join(self.data_dir, FAILURE_FILE),
                      encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def dismiss_failure(self):
        try:
            os.remove(os.path.join(self.data_dir, FAILURE_FILE))
        except OSError:
            pass

    # ------------------------------------------------------------ وضعیت

    def aether_current_version(self):
        exe = os.path.join(self.vendor_dir, "aether", "aether.exe")
        if os.path.isfile(exe):
            try:
                out = subprocess.run(
                    [exe, "--version"], capture_output=True, text=True,
                    timeout=20, **_no_window_kwargs())
                version = parse_version(out.stdout or out.stderr)
                if version:
                    return version
            except Exception:
                pass
        try:
            import tunnel as tunnel_mod
            return parse_version(tunnel_mod.AETHER_VERSION)
        except Exception:
            return None

    def status(self):
        aether = self.aether_current_version()
        state = psiphon_servers.list_state(self.vendor_dir, self.active_dir)
        return [
            {"id": "aether", "name": "Aether",
             "current": version_str(aether), "latest": None,
             "update_available": None},
            {"id": PSIPHON_ID, "name": PSIPHON_ID,
             "current": (time.strftime(
                 "%Y-%m-%d", time.localtime(state["published_at"]))
                 if state["published_at"] else None),
             "entries": state["entries"],
             "published_at": state["published_at"],
             "latest": None, "update_available": None},
        ]

    # ------------------------------------------------------------ بررسی

    def _aether_latest(self):
        status, _headers, body = self._fetch(
            f"https://api.github.com/repos/{AETHER_REPO}/releases/latest",
            {"Accept": "application/vnd.github+json"})
        if status != 200:
            raise UpdateError(f"github-http-{status}")
        try:
            release = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise UpdateError("github-bad-json") from exc
        tag = release.get("tag_name") or ""
        version = parse_version(tag)
        assets = {a.get("name"): a.get("browser_download_url")
                  for a in release.get("assets", []) if isinstance(a, dict)}
        if not version or AETHER_ASSET not in assets:
            raise UpdateError("github-no-asset")
        return {"tag": tag, "version": version,
                "zip_url": assets[AETHER_ASSET],
                "checksum_url": assets.get(AETHER_CHECKSUM_ASSET)}

    def _psiphon_latest(self):
        state = psiphon_servers.list_state(self.vendor_dir, self.active_dir)
        headers = {}
        if state["published_at"]:
            headers["If-Modified-Since"] = formatdate(
                state["published_at"], usegmt=True)
        status, resp_headers, _body = self._fetch(
            psiphon_servers.LIST_URL, headers)
        if status == 304:
            return {"update_available": False,
                    "published_at": state["published_at"]}
        if status != 200:
            raise UpdateError(f"psiphon-http-{status}")
        published_at = None
        last_modified = resp_headers.get("last-modified")
        if last_modified:
            try:
                published_at = parsedate_to_datetime(
                    last_modified).timestamp()
            except (TypeError, ValueError):
                published_at = None
        if (published_at and state["published_at"]
                and published_at <= state["published_at"]):
            return {"update_available": False,
                    "published_at": state["published_at"]}
        return {"update_available": True, "published_at": published_at}

    def check(self):
        """وضعیت هر دو موتور با آخرین نسخهٔ upstream (شبکه)."""
        result = {row["id"]: row for row in self.status()}
        try:
            latest = self._aether_latest()
            current = parse_version(result["aether"]["current"] or "")
            result["aether"]["latest"] = version_str(latest["version"])
            result["aether"]["update_available"] = bool(
                current and latest["version"] > current)
        except UpdateError as exc:
            result["aether"]["error"] = str(exc)
        try:
            latest = self._psiphon_latest()
            result[PSIPHON_ID]["update_available"] = latest["update_available"]
            if latest.get("published_at"):
                result[PSIPHON_ID]["latest"] = time.strftime(
                    "%Y-%m-%d", time.localtime(latest["published_at"]))
        except UpdateError as exc:
            result[PSIPHON_ID]["error"] = str(exc)
        return [result["aether"], result[PSIPHON_ID]]

    # ------------------------------------------------------------ آپدیت اتر

    def _download_verified_zip(self, latest):
        status, _h, body = self._fetch(latest["zip_url"], timeout=300)
        if status != 200 or not body:
            raise UpdateError(f"aether-download-http-{status}")
        if latest.get("checksum_url"):
            c_status, _ch, c_body = self._fetch(latest["checksum_url"])
            if c_status != 200:
                raise UpdateError(f"aether-checksum-http-{c_status}")
            expected = None
            for line in c_body.decode("utf-8", "replace").splitlines():
                parts = line.split()
                if parts and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
                    expected = parts[0].lower()
                    break
            if not expected:
                raise UpdateError("aether-checksum-unparsable")
            actual = hashlib.sha256(body).hexdigest()
            if actual != expected:
                raise UpdateError("aether-checksum-mismatch")
            verification = "sha256"
        else:
            verification = "none-published"
        return body, verification

    def _extract_aether(self, zip_bytes, staging_dir):
        import io
        os.makedirs(staging_dir, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
            names = set(archive.namelist())
            for archive_path, _dest in AETHER_FILES:
                if archive_path not in names:
                    raise UpdateError(f"aether-zip-missing-{archive_path}")
            for archive_path, dest in AETHER_FILES:
                target = os.path.join(staging_dir, dest)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with archive.open(archive_path) as src, \
                        open(target, "wb") as fh:
                    shutil.copyfileobj(src, fh)

    def _swap_files(self, staging_dir, backup_dir, swapped=None):
        """فایل‌های مرحله‌بندی‌شده را جای فعلی می‌گذارد؛ قبلش از فعلی‌ها
        پشتیبان می‌گیرد. فهرست فایل‌های جابه‌جا‌شده را برمی‌گرداند."""
        if swapped is None:
            swapped = []
        for _archive_path, dest in AETHER_FILES:
            current = os.path.join(self.vendor_dir, dest)
            staged = os.path.join(staging_dir, dest)
            backup = os.path.join(backup_dir, dest)
            if os.path.isfile(current):
                os.makedirs(os.path.dirname(backup), exist_ok=True)
                shutil.copy2(current, backup)
            os.makedirs(os.path.dirname(current), exist_ok=True)
            tmp = current + ".new"
            shutil.copy2(staged, tmp)
            os.replace(tmp, current)
            swapped.append(dest)
        return swapped

    def _restore_files(self, backup_dir, swapped=None):
        dests = swapped if swapped is not None else [
            dest for _archive_path, dest in AETHER_FILES]
        for dest in dests:
            backup = os.path.join(backup_dir, dest)
            current = os.path.join(self.vendor_dir, dest)
            if os.path.isfile(backup):
                os.makedirs(os.path.dirname(current), exist_ok=True)
                tmp = current + ".restore"
                shutil.copy2(backup, tmp)
                os.replace(tmp, current)
            elif os.path.isfile(current):
                # فایل پیش از آپدیت نبوده و در swap ساخته شده است.
                os.remove(current)
            for suffix in (".new", ".restore"):
                try:
                    os.remove(current + suffix)
                except OSError:
                    pass

    def _stop_manager_for_update(self):
        """بستن تونل برای تعویض هسته بدون کشتن مدیر: stop() معمولی
        مدیر را در حالت shutting-down قفل می‌کند و تست سلامت/اتصال
        بعدی هرگز بالا نمی‌آید."""
        if self.manager is None:
            return True
        stop = getattr(self.manager, "stop_for_core_update", None)
        if stop is None:
            return bool(self.manager.stop())
        return bool(stop())

    def _aether_health(self, expected_version, was_tunnel_up):
        version = self.aether_current_version()
        if version != expected_version:
            raise UpdateError(
                f"health-version-{version_str(version)}"
                f"-expected-{version_str(expected_version)}")
        if self.manager is None:
            return
        # تونل باید با هستهٔ تازه بالا بیاید (سقف ۱۸۰ ثانیه)
        route = self.manager.ensure(
            mode="tunnel", provider="gemini", budget_s=180)
        if not route.get("using_tunnel"):
            raise UpdateError("health-tunnel-not-up")
        if not was_tunnel_up:
            self._stop_manager_for_update()

    def update_aether(self, force=False):
        self._progress("checking")
        latest = self._aether_latest()
        current = self.aether_current_version()
        if not force and current and latest["version"] <= current:
            return {"id": "aether", "updated": False,
                    "current": version_str(current),
                    "latest": version_str(latest["version"])}
        if not os.access(self.vendor_dir, os.W_OK):
            raise UpdateError("vendor-not-writable")
        self._progress("downloading")
        zip_bytes, verification = self._download_verified_zip(latest)
        staging = os.path.join(
            self.data_dir, "vendor-staging",
            f"aether-{int(time.time())}")
        backup = self._backup_dir("aether", version_str(current))
        was_tunnel_up = bool(
            self.manager is not None and self.manager.using_tunnel)
        swapped = []
        swap_started = False
        health_started = False
        try:
            # خرابی استخراج/دانلود پیش از swap اختلال نیست؛ چیزی عوض
            # نشده و پیام «آخرین نسخه را دانلود کنید» نباید بیاید.
            try:
                self._extract_aether(zip_bytes, staging)
            except Exception as exc:
                raise UpdateError(str(exc)) from exc
            if was_tunnel_up and not self._stop_manager_for_update():
                raise UpdateError("tunnel-stop-failed")
            swap_started = True
            self._progress("installing")
            self._swap_files(staging, backup, swapped)
            health_started = True
            self._progress("health")
            self._aether_health(latest["version"], was_tunnel_up)
        except Exception as exc:
            if not swap_started:
                raise UpdateError(str(exc)) from exc
            try:
                if self.manager is not None and (
                        self.manager.using_tunnel or health_started):
                    self._stop_manager_for_update()
            except Exception:
                pass
            try:
                self._restore_files(backup, swapped)
            except Exception as restore_exc:
                self._store_failure(
                    "aether", f"{exc}; restore failed: {restore_exc}")
                raise UpdateDisruption(
                    f"aether update disrupted ({exc}) and restore failed "
                    f"({restore_exc})") from exc
            self._store_failure("aether", str(exc))
            raise UpdateDisruption(
                f"aether update disrupted ({exc}); previous version "
                "restored") from exc
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        self.dismiss_failure()
        return {"id": "aether", "updated": True,
                "from": version_str(current),
                "to": version_str(latest["version"]),
                "verification": verification, "backup": backup}

    # ------------------------------------------------- آپدیت لیست سایفون

    def update_psiphon_servers(self, force=False):
        self._progress("downloading")
        state = psiphon_servers.list_state(self.vendor_dir, self.active_dir)
        headers = {}
        if state["published_at"] and not force:
            headers["If-Modified-Since"] = formatdate(
                state["published_at"], usegmt=True)
        status, resp_headers, body = self._fetch(
            psiphon_servers.LIST_URL, headers, timeout=120)
        if status == 304:
            return {"id": PSIPHON_ID, "updated": False,
                    "entries": state["entries"]}
        if status != 200 or not body:
            raise UpdateError(f"psiphon-download-http-{status}")
        # امضا + حداقل ورودی پیش از هر جایگزینی بررسی می‌شود
        self._progress("verifying")
        try:
            _entries, count = psiphon_servers.verify(body)
        except psiphon_servers.PsiphonListError as exc:
            raise UpdateError(str(exc)) from exc
        published_at = None
        last_modified = resp_headers.get("last-modified")
        if last_modified:
            try:
                published_at = parsedate_to_datetime(
                    last_modified).timestamp()
            except (TypeError, ValueError):
                published_at = None
        backup = self._backup_dir(PSIPHON_ID, "list")
        active = os.path.join(self.active_dir, psiphon_servers.LIST_FILE)
        had_active = os.path.isfile(active)
        if had_active:
            shutil.copy2(active, os.path.join(
                backup, psiphon_servers.LIST_FILE))
        try:
            self._progress("installing")
            psiphon_servers.install_list(
                body, active, published_at or time.time())
            # سلامت: ورودی‌ها از لیست تازه باز شوند و کافی باشند
            mark = os.path.join(
                self.active_dir, psiphon_servers.ENTRIES_MARK_FILE)
            try:
                os.remove(mark)
            except OSError:
                pass
            self._progress("health")
            entries_path = psiphon_servers.entries_file(self.active_dir)
            if not entries_path:
                raise UpdateError("health-entries-missing")
            with open(entries_path, encoding="utf-8") as fh:
                health_count = psiphon_servers.entry_count(fh.read())
            if health_count < psiphon_servers.MINIMUM_ENTRIES:
                raise UpdateError("health-entries-too-few")
        except Exception as exc:
            try:
                if had_active:
                    shutil.copy2(
                        os.path.join(backup, psiphon_servers.LIST_FILE),
                        active)
                elif os.path.isfile(active):
                    os.remove(active)
                mark = os.path.join(
                    self.active_dir, psiphon_servers.ENTRIES_MARK_FILE)
                try:
                    os.remove(mark)
                except OSError:
                    pass
                psiphon_servers.entries_file(self.active_dir)
            except Exception as restore_exc:
                self._store_failure(
                    PSIPHON_ID, f"{exc}; restore failed: {restore_exc}")
                raise UpdateDisruption(
                    f"psiphon_servers update disrupted ({exc}) and "
                    f"restore failed ({restore_exc})") from exc
            self._store_failure(PSIPHON_ID, str(exc))
            raise UpdateDisruption(
                f"psiphon_servers update disrupted ({exc}); previous "
                "list restored") from exc
        self.dismiss_failure()
        return {"id": PSIPHON_ID, "updated": True, "entries": count,
                "verification": "psiphon-signature", "backup": backup}

    def update(self, engine_id, force=False):
        if engine_id == "aether":
            return self.update_aether(force=force)
        if engine_id == PSIPHON_ID:
            return self.update_psiphon_servers(force=force)
        raise UpdateError(f"unknown-engine-{engine_id}")
