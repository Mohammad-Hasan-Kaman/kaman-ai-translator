# -*- coding: utf-8 -*-
"""Fetch the Aether tunnel core (v2.5.0) into ./vendor for packaging.

Downloads the official Windows release zip from CluvexStudio/Aether and
extracts only what the translator ships:

  vendor/aether/aether.exe                 (Aether core, AGPL-3.0)
  vendor/aether/pt/psiphon-tunnel-core.exe (Psiphon core, GPL-3.0, via Aether)
  vendor/aether/LICENSES/*                 (upstream license texts)

The lyrebird.exe transport in pt/ is Tor-only and is NOT shipped.

Verification (a download that is not the real binary never reaches
vendor/): the zip SHA-256 is checked against the release's SHA256SUMS,
then aether.exe is checked against its pinned SHA-256. Nothing here is
modified; the distributed executables are the official release binaries.

Run from the repository root:  python scripts/fetch_aether.py
Requires: Python 3.8+ (standard library only), internet access.
"""

import hashlib
import os
import shutil
import sys
import tempfile
import ssl
import urllib.request
import zipfile

AETHER_VERSION = "2.5.0"
ASSET_NAME = "aether-windows-x86_64.zip"
BASE_URL = (
    f"https://github.com/CluvexStudio/Aether/releases/download/"
    f"v{AETHER_VERSION}/{ASSET_NAME}"
)
ZIP_SHA256 = "5e1200abf0c4ad0ed26677d4af8622b08aa4adb8005abd9bd28ed1e03102ed0e"
AETHER_EXE_SHA256 = (
    "c6d9c4d02a753360213726d200104216079729b46751f512c52559c131cd8cd0"
)
PSIPHON_EXE_SIZE = 22662656  # bytes, as shipped in the v2.5.0 zip

# (path inside the zip, path inside vendor/aether)
WANTED = (
    ("aether.exe", "aether.exe"),
    ("pt/psiphon-tunnel-core.exe", "pt/psiphon-tunnel-core.exe"),
    ("LICENSES/aether-LICENSE.txt", "LICENSES/aether-LICENSE.txt"),
    ("LICENSES/psiphon-tunnel-core-LICENSE.txt",
     "LICENSES/psiphon-tunnel-core-LICENSE.txt"),
    ("LICENSES/psiphon-tunnel-core-THIRD-PARTY-NOTICES.txt",
     "LICENSES/psiphon-tunnel-core-THIRD-PARTY-NOTICES.txt"),
    ("LICENSES/THIRD-PARTY-NOTICES.txt", "LICENSES/THIRD-PARTY-NOTICES.txt"),
)


def _secure_ctx():
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


def _sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _vendor_ok(vendor_dir):
    """True when every shipped file is already present and verifies."""
    exe = os.path.join(vendor_dir, "aether.exe")
    if not os.path.isfile(exe) or _sha256_of(exe) != AETHER_EXE_SHA256:
        return False
    psiphon = os.path.join(vendor_dir, "pt", "psiphon-tunnel-core.exe")
    if (
        not os.path.isfile(psiphon)
        or os.path.getsize(psiphon) != PSIPHON_EXE_SIZE
    ):
        return False
    for _src, dst in WANTED:
        if not os.path.isfile(os.path.join(vendor_dir, dst)):
            return False
    return True


def main():
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    vendor_dir = os.path.join(repo_root, "vendor", "aether")
    if _vendor_ok(vendor_dir):
        print("vendor/aether already verified, nothing to download.")
        return 0

    tmp_dir = tempfile.mkdtemp(prefix="aether-fetch-")
    try:
        zip_path = os.path.join(tmp_dir, ASSET_NAME)
        print(f"downloading {BASE_URL}")
        req = urllib.request.Request(
            BASE_URL, headers={"User-Agent": "kaman-ai-translator"}
        )
        with urllib.request.urlopen(req, timeout=900, context=_secure_ctx()) as resp, \
                open(zip_path, "wb") as fh:
            shutil.copyfileobj(resp, fh)
        actual = _sha256_of(zip_path)
        if actual != ZIP_SHA256:
            print(
                f"ERROR: zip SHA-256 mismatch\n"
                f"  expected {ZIP_SHA256}\n  actual   {actual}"
            )
            return 1
        print("zip SHA-256 ok")
        with zipfile.ZipFile(zip_path) as zf:
            names = set(zf.namelist())
            for src, _dst in WANTED:
                if src not in names:
                    print(f"ERROR: {src} missing from the release zip")
                    return 1
            for src, dst in WANTED:
                target = os.path.join(vendor_dir, dst)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with zf.open(src) as src_fh, open(target, "wb") as dst_fh:
                    shutil.copyfileobj(src_fh, dst_fh)
        if not _vendor_ok(vendor_dir):
            print("ERROR: extracted files failed verification")
            return 1
        print("vendor/aether verified:")
        print(f"  aether.exe {AETHER_EXE_SHA256}")
        print(f"  pt/psiphon-tunnel-core.exe ({PSIPHON_EXE_SIZE} bytes)")
        print("  LICENSES/ (aether + psiphon texts)")
        return 0
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
