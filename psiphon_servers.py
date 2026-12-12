"""لیست امضاشدهٔ سرورهای سایفون (psiphon_servers) — 3.4.19.

همان مکانیزمی که کمند در 6.1.45 دارد: لیست امضاشده و فشردهٔ خود سایفون
همراه برنامه باندل می‌شود تا اولین اتصال سایفون به دانلود لیست وابسته
نباشد (بوت‌استرپ: اجرای اول، دیتااستور پاک‌شده، یا شبکه‌ای که دانلود
لیست را پیش از هر تونلی می‌بندد). قالب منتشرشدهٔ سایفون: JSON فشرده با
zlib شامل data (ورودی‌های hex، هر خط یک سرور)، signingPublicKeyDigest
(SHA-256 متن base64 کلید امضا) و signature (RSA PKCS#1 v1.5 / SHA-256
روی متن ورودی‌ها). لیستی که امضایش بررسی نشود یا کمتر از ۵۰ ورودی
داشته باشد هرگز به هسته داده نمی‌شود؛ بدون لیست سالم، پرچم
--psiphon-server-entries حذف می‌شود و کلاینت سایفون خودش لیست می‌گیرد
(رفتار قبل از این نسخه).

چیدمان:
  vendor/psiphon_servers.dat    لیست باندل‌شده (داخل نصب‌کننده)
  vendor/psiphon_servers.stamp  زمان انتشارش، ثانیهٔ epoch
  <data>/aether/psiphon_servers.dat  لیست فعال (باندل یا دانلود
                                آپدیت‌کننده، هرکدام تازه‌تر منتشر شده)؛
                                mtime آن زمان انتشار است
  <data>/aether/psiphon-servers.txt  ورودی‌های بازشده برای اتر
"""

import base64
import hashlib
import json
import os
import time
import zlib

LIST_URL = ("https://s3.amazonaws.com/psiphon/web/mjr4-p23r-puwl/"
            "server_list_compressed")
LIST_FILE = "psiphon_servers.dat"
STAMP_FILE = "psiphon_servers.stamp"
ENTRIES_FILE = "psiphon-servers.txt"
ENTRIES_MARK_FILE = "psiphon-servers.txt.source"
MINIMUM_ENTRIES = 50

# کلید عمومی سایفون برای لیست سرورها، همان که کلاینتش دانلودها را با آن
# بررسی می‌کند؛ هستهٔ تونل هم همان کلید را دارد. SubjectPublicKeyInfo
# به‌صورت base64، همان‌طور که در پیکربندی کلاینت سایفون منتشر شده.
SIGNING_KEY = (
    "MIICIDANBgkqhkiG9w0BAQEFAAOCAg0AMIICCAKCAgEAt7Ls+/39r+T6zNW7GiVpJfzq/xvL9SBH"
    "5rIFnk0RXYEYavax3WS6HOD35eTAqn8AniOwiH+DOkvgSKF2caqk/y1dfq47Pdymtwzp9ikpB1C5"
    "OfAysXzBiwVJlCdajBKvBZDerV1cMvRzCKvKwRmvDmHgphQQ7WfXIGbRbmmk6opMBh3roE42Kcot"
    "LFtqp0RRwLtcBRNtCdsrVsjiI1Lqz/lH+T61sGjSjQ3CHMuZYSQJZo/KrvzgQXpkaCTdbObxHqb6"
    "/+i1qaVOfEsvjoiyzTxJADvSytVtcTjijhPEV6XskJVHE1Zgl+7rATr/pDQkw6DPCNBS1+Y6fy7G"
    "stZALQXwEDN/qhQI9kWkHijT8ns+i1vGg00Mk/6J75arLhqcodWsdeG/M/moWgqQAnlZAGVtJI1O"
    "geF5fsPpXu4kctOfuZlGjVZXQNW34aOzm8r8S0eVZitPlbhcPiR4gT/aSMz/wd8lZlzZYsje/Jr8"
    "u/YtlwjjreZrGRmG8KMOzukV3lLmMppXFMvl4bxv6YFEmIuTsOhbLTwFgh7KYNjodLj/LsqRVfwz"
    "31PgWQFTEPICV7GCvgVlPRxnofqKSjgTWI4mxDhBpVcATvaoBl1L/6WLbFvBsoAUBItWwctO2xal"
    "KxF5szhGm8lccoc5MZr8kfE0uxMgsxz4er68iCID+rsCAQM="
)

_SHA256_DIGEST_INFO = bytes.fromhex(
    "3031300d060960864801650304020105000420")


class PsiphonListError(Exception):
    """لیست سایفون قابل استفاده نیست؛ دلیل کوتاه و ماشینی در پیام است."""


def entry_count(entries_text):
    return sum(1 for line in (entries_text or "").split("\n") if line.strip())


# ------------------------------------------------------------ RSA verify
# کتابخانهٔ رمزنگاری در وابستگی‌های برنامه نیست؛ بررسی امضا (فقط verify)
# با pow داخلی پایتون انجام می‌شود: تجزیهٔ DER کلید عمومی + PKCS#1 v1.5.

def _der_read(data, pos):
    """یک TLV از DER می‌خواند؛ (tag, محتوا, pos بعدی)."""
    if pos + 2 > len(data):
        raise PsiphonListError("psiphon-list-key-unparsable")
    tag = data[pos]
    pos += 1
    first = data[pos]
    pos += 1
    if first & 0x80:
        n = first & 0x7F
        if n == 0 or n > 4 or pos + n > len(data):
            raise PsiphonListError("psiphon-list-key-unparsable")
        length = int.from_bytes(data[pos:pos + n], "big")
        pos += n
    else:
        length = first
    if pos + length > len(data):
        raise PsiphonListError("psiphon-list-key-unparsable")
    return tag, data[pos:pos + length], pos + length


def _rsa_public_numbers(spki_der):
    tag, outer, _ = _der_read(spki_der, 0)
    if tag != 0x30:
        raise PsiphonListError("psiphon-list-key-unparsable")
    _tag, _alg, pos = _der_read(outer, 0)
    tag, bitstring, _ = _der_read(outer, pos)
    if tag != 0x03 or not bitstring or bitstring[0] != 0:
        raise PsiphonListError("psiphon-list-key-unparsable")
    tag, rsa_seq, _ = _der_read(bitstring, 1)
    if tag != 0x30:
        raise PsiphonListError("psiphon-list-key-unparsable")
    tag, modulus, pos = _der_read(rsa_seq, 0)
    if tag != 0x02:
        raise PsiphonListError("psiphon-list-key-unparsable")
    tag, exponent, _ = _der_read(rsa_seq, pos)
    if tag != 0x02:
        raise PsiphonListError("psiphon-list-key-unparsable")
    return (int.from_bytes(modulus, "big"),
            int.from_bytes(exponent, "big"))


def _rsa_sha256_verify(signing_key_b64, data_bytes, signature_bytes):
    try:
        spki = base64.b64decode(signing_key_b64)
    except (ValueError, TypeError) as exc:
        raise PsiphonListError("psiphon-list-key-unparsable") from exc
    n, e = _rsa_public_numbers(spki)
    k = (n.bit_length() + 7) // 8
    if len(signature_bytes) != k:
        return False
    em = pow(int.from_bytes(signature_bytes, "big"), e, n).to_bytes(k, "big")
    digest = hashlib.sha256(data_bytes).digest()
    tail = _SHA256_DIGEST_INFO + digest
    if len(em) < len(tail) + 11:
        return False
    if em[0] != 0x00 or em[1] != 0x01:
        return False
    sep = len(em) - len(tail) - 1
    if em[sep] != 0x00:
        return False
    if any(b != 0xFF for b in em[2:sep]):
        return False
    return em[sep + 1:] == tail


def unpack(packed, signing_key=SIGNING_KEY):
    """لیست فشرده را باز و امضایش را بررسی می‌کند؛ متن ورودی‌ها را
    برمی‌گرداند و اگر لیست امضاشدهٔ سایفون نباشد PsiphonListError می‌دهد."""
    try:
        text = zlib.decompress(packed).decode("utf-8")
    except (zlib.error, UnicodeDecodeError) as exc:
        raise PsiphonListError("psiphon-list-not-compressed") from exc
    try:
        doc = json.loads(text)
    except ValueError as exc:
        raise PsiphonListError("psiphon-list-not-json") from exc
    if not isinstance(doc, dict):
        raise PsiphonListError("psiphon-list-not-json")
    data = doc.get("data") if isinstance(doc.get("data"), str) else None
    key_digest = (doc.get("signingPublicKeyDigest")
                  if isinstance(doc.get("signingPublicKeyDigest"), str) else None)
    signature = (doc.get("signature")
                 if isinstance(doc.get("signature"), str) else None)
    if not data:
        raise PsiphonListError("psiphon-list-no-entries")
    if not key_digest:
        raise PsiphonListError("psiphon-list-no-key")
    if not signature:
        raise PsiphonListError("psiphon-list-not-signed")
    expected = hashlib.sha256(signing_key.encode("ascii")).digest()
    try:
        named = base64.b64decode(key_digest)
    except (ValueError, TypeError):
        named = None
    if named != expected:
        raise PsiphonListError("psiphon-list-other-key")
    try:
        sig_bytes = base64.b64decode(signature)
    except (ValueError, TypeError) as exc:
        raise PsiphonListError("psiphon-list-signature-uncheckable") from exc
    if not _rsa_sha256_verify(signing_key, data.encode("utf-8"), sig_bytes):
        raise PsiphonListError("psiphon-list-signature-mismatch")
    if not data.strip():
        raise PsiphonListError("psiphon-list-empty")
    return data


def verify(packed, signing_key=SIGNING_KEY):
    """بررسی کامل: امضا + حداقل ورودی. (متن ورودی‌ها، تعداد)."""
    entries = unpack(packed, signing_key)
    count = entry_count(entries)
    if count < MINIMUM_ENTRIES:
        raise PsiphonListError(f"psiphon-list-only-{count}-entries")
    return entries, count


def published_at_from_stamp(stamp_text):
    """زمان انتشار (ثانیهٔ epoch) از متن فایل stamp؛ ۰ اگر بی‌استفاده."""
    try:
        seconds = float(str(stamp_text or "").strip())
    except ValueError:
        return 0
    if seconds <= 0 or seconds > 253402300799:  # پایان سال ۹۹۹۹
        return 0
    return int(seconds)


def _read_text_or_none(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return None


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0


def _atomic_write(path, data_bytes):
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    staged = f"{path}.{os.getpid()}-{int(time.time() * 1000)}.new"
    try:
        with open(staged, "wb") as fh:
            fh.write(data_bytes)
        os.replace(staged, path)
    except OSError:
        try:
            os.remove(staged)
        except OSError:
            pass
        # ویندوز: جایگزینی روی فایل باز ممکن است شکست بخورد؛ کپی مستقیم
        with open(path, "wb") as fh:
            fh.write(data_bytes)


def install_list(packed_bytes, active_path, published_at):
    """لیست بررسی‌شده را جای لیست فعال می‌گذارد و mtime را زمان انتشار
    می‌کند؛ خوانندهٔ هم‌زمان همیشه یک لیست کامل می‌بیند."""
    _atomic_write(active_path, packed_bytes)
    when = published_at if published_at > 0 else time.time()
    try:
        os.utime(active_path, (when, when))
    except OSError:
        pass


def install_bundled(bundled_dir, active_dir, signing_key=SIGNING_KEY):
    """نسخهٔ باندل‌شده هنگام شروع: اگر لیست فعالی نیست یا باندل تازه‌تر
    منتشر شده، جایش را می‌گیرد. اول امضا بررسی می‌شود — باندل خراب هرگز
    لیست سالم فعال را عوض نمی‌کند. True اگر باندل نصب شد. هرگز خطا نمی‌دهد."""
    try:
        bundled = os.path.join(bundled_dir, LIST_FILE)
        if not os.path.isfile(bundled):
            return False
        active = os.path.join(active_dir, LIST_FILE)
        published_at = published_at_from_stamp(
            _read_text_or_none(os.path.join(bundled_dir, STAMP_FILE)))
        active_at = _mtime(active)
        if active_at and not published_at > active_at:
            # لیست فعالِ تازه‌تر ولی خراب نباید جلوی بوت‌استرپ را بگیرد.
            try:
                with open(active, "rb") as fh:
                    verify(fh.read(), signing_key)
                return False
            except Exception:
                pass
        with open(bundled, "rb") as fh:
            packed = fh.read()
        verify(packed, signing_key)
        install_list(packed, active, published_at)
        return True
    except Exception:
        return False


def entries_file(active_dir, signing_key=SIGNING_KEY):
    """فایل ورودی‌های لیست فعال؛ وقتی لیست عوض شده باشد دوباره باز و
    بررسی می‌شود. اگر لیست فعال قابل استفاده نباشد، ورودی‌های قبلی
    برگردانده می‌شود؛ اگر هیچ لیست سالمی نیست None. هرگز خطا نمی‌دهد."""
    active = os.path.join(active_dir, LIST_FILE)
    entries = os.path.join(active_dir, ENTRIES_FILE)
    mark = os.path.join(active_dir, ENTRIES_MARK_FILE)
    try:
        if not os.path.isfile(active):
            return entries if os.path.isfile(entries) else None
        st = os.stat(active)
        stamp = f"{st.st_size}:{int(st.st_mtime * 1000)}"
        if os.path.isfile(entries) and _read_text_or_none(mark) == stamp:
            return entries
        with open(active, "rb") as fh:
            text, _count = verify(fh.read(), signing_key)
        _atomic_write(entries, text.encode("utf-8"))
        try:
            with open(mark, "w", encoding="utf-8") as fh:
                fh.write(stamp)
        except OSError:
            pass
        return entries
    except Exception:
        return entries if os.path.isfile(entries) else None


def ensure_entries(bundled_dir, active_dir, signing_key=SIGNING_KEY):
    """یک فراخوانی برای اسپاون تونل: باندل تازه‌تر را نصب کن، بعد مسیر
    فایل ورودی‌های بررسی‌شده را بده (یا None — پرچم حذف می‌شود و سایفون
    خودش لیست می‌گیرد)."""
    install_bundled(bundled_dir, active_dir, signing_key)
    return entries_file(active_dir, signing_key)


def list_state(bundled_dir, active_dir, signing_key=SIGNING_KEY):
    """وضعیت لیست در حال استفاده برای کارت آپدیت‌کننده: فعال اگر بررسی
    شود، وگرنه باندل. published_at ثانیهٔ epoch یا None."""
    for where, folder in (("active", active_dir), ("bundled", bundled_dir)):
        path = os.path.join(folder, LIST_FILE)
        try:
            with open(path, "rb") as fh:
                _entries, count = verify(fh.read(), signing_key)
        except Exception:
            continue
        if where == "bundled":
            at = (published_at_from_stamp(
                _read_text_or_none(os.path.join(folder, STAMP_FILE)))
                or _mtime(path))
        else:
            at = _mtime(path)
        return {"present": True, "where": where, "entries": count,
                "published_at": at or None}
    return {"present": False, "where": None, "entries": 0,
            "published_at": None}
