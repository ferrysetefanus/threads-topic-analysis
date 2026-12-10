"""Autentikasi Threads memakai Playwright persistent browser context.

Sesi login (cookies + localStorage) disimpan pada folder profil lokal
``.playwright-profile/`` sehingga user hanya perlu login manual **sekali**.
Run berikutnya akan otomatis memakai sesi tersimpan selama belum expired.

Pemakaian sebagai library::

    from scraper.auth import authenticated_context

    with authenticated_context(headless=True) as (context, page):
        # page sudah dalam keadaan login, siap dipakai scraper
        ...

Pemakaian dari terminal::

    python -m scraper.auth             # cek sesi; login manual bila perlu
    python -m scraper.auth --check     # hanya cek status (exit code 0/1)
    python -m scraper.auth --headless  # tanpa jendela browser

Tidak ada kredensial/password yang disimpan di dalam kode. Login dilakukan
manual oleh user di jendela browser, lalu Playwright menyimpan sesinya ke
folder profil.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from playwright.sync_api import (
    BrowserContext,
    Page,
    Playwright,
    sync_playwright,
)
from playwright.sync_api import (
    Error as PlaywrightError,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROFILE_DIR = PROJECT_ROOT / ".playwright-profile"
THREADS_HOME = "https://www.threads.com/"

DEFAULT_LOGIN_TIMEOUT_S = 300
POLL_INTERVAL_S = 2.0
NAVIGATION_TIMEOUT_MS = 60_000

# Chromium tidak menyimpan cookie "session" (tanpa expiry) ke folder profil,
# sehingga cookie sesi Threads/Instagram perlu diberi masa berlaku agar sesi
# bertahan antar run.
SESSION_COOKIE_LIFETIME_DAYS = 30

# Selector yang menandakan user BELUM login.
LOGIN_REQUIRED_SELECTORS: Sequence[str] = (
    'a[href*="/login"]',
    'a[href*="accounts.instagram.com"]',
    'div[role="button"]:text-is("Log in")',
    'div[role="button"]:text-is("Masuk")',
)

# Selector yang menandakan user SUDAH login (fallback bila cookie tidak terbaca).
LOGGED_IN_SELECTORS: Sequence[str] = (
    'a[href="/settings"]',
    'a[href^="/settings/"]',
    'a[aria-label="Profile"]',
    'a[aria-label="Profil"]',
    'div[role="button"]:text-is("Create")',
    'div[role="button"]:text-is("Buat")',
    'svg[aria-label="Create"]',
    'svg[aria-label="Buat"]',
)

# Cookie sesi Threads/Instagram. Tidak berisi nilai rahasia di kode; hanya nama.
SESSION_COOKIE_NAMES = frozenset({"sessionid", "sessionid_ss", "ds_user_id"})

LoginState = Literal["logged_in", "logged_out", "unknown"]


class AuthError(RuntimeError):
    """Dilempar ketika sesi Threads tidak aktif atau login gagal."""


def get_profile_dir(profile_dir: str | Path | None = None) -> Path:
    """Kembalikan path folder profil browser yang dipakai.

    Urutan prioritas: argumen ``profile_dir`` -> env ``THREADS_PROFILE_DIR``
    -> ``.playwright-profile/`` di root project.
    """
    if profile_dir is not None:
        path = Path(profile_dir)
    else:
        path = Path(os.getenv("THREADS_PROFILE_DIR", str(DEFAULT_PROFILE_DIR)))
    return path.expanduser().resolve()


def launch_persistent_context(
    playwright: Playwright,
    *,
    headless: bool = False,
    profile_dir: str | Path | None = None,
) -> BrowserContext:
    """Buka Chromium dengan profil persisten di ``profile_dir``.

    Profil inilah yang menyimpan cookies sehingga sesi login bertahan antar run.
    """
    directory = get_profile_dir(profile_dir)
    directory.mkdir(parents=True, exist_ok=True)

    return playwright.chromium.launch_persistent_context(
        user_data_dir=str(directory),
        headless=headless,
        viewport={"width": 1366, "height": 900},
        locale="id-ID",
        timezone_id="Asia/Jakarta",
        # Mengurangi jejak otomasi agar halaman Threads tidak langsung menolak.
        ignore_default_args=["--enable-automation"],
        args=["--disable-blink-features=AutomationControlled"],
    )


def has_session_cookie(context: BrowserContext) -> bool:
    """True bila ada cookie sesi Threads/Instagram yang tidak kosong."""
    for cookie in context.cookies():
        name = cookie.get("name", "")
        domain = cookie.get("domain", "").lower()
        value = cookie.get("value", "")
        if (
            name in SESSION_COOKIE_NAMES
            and value
            and ("threads" in domain or "instagram" in domain)
        ):
            return True
    return False


def persist_session_cookies(
    context: BrowserContext,
    *,
    lifetime_days: int = SESSION_COOKIE_LIFETIME_DAYS,
) -> int:
    """Beri masa berlaku pada cookie sesi Threads/Instagram.

    Chromium hanya menulis cookie yang punya ``expires`` ke folder profil.
    Cookie sesi biasa (``expires == -1``) hilang saat browser ditutup, sehingga
    sesi login tidak bertahan antar run. Fungsi ini hanya mengubah masa berlaku
    cookie (nilainya tetap sama), lalu menyimpannya kembali ke context.

    Returns:
        Jumlah cookie yang diubah.
    """
    expires_at = time.time() + lifetime_days * 86_400
    patched = []

    for cookie in context.cookies():
        domain = cookie.get("domain", "").lower()
        if "threads" not in domain and "instagram" not in domain:
            continue
        if cookie.get("expires", -1) not in (-1, 0, None):
            continue

        patched.append(
            {
                "name": cookie["name"],
                "value": cookie["value"],
                "domain": cookie["domain"],
                "path": cookie.get("path", "/"),
                "expires": expires_at,
                "httpOnly": cookie.get("httpOnly", False),
                "secure": cookie.get("secure", False),
                "sameSite": cookie.get("sameSite", "Lax"),
            }
        )

    if patched:
        context.add_cookies(patched)
    return len(patched)


def _is_visible_any(page: Page, selectors: Sequence[str]) -> bool:
    """True bila salah satu selector ada dan terlihat di halaman."""
    for selector in selectors:
        try:
            locator = page.locator(selector)
            if locator.count() > 0 and locator.first.is_visible():
                return True
        except PlaywrightError:
            # Selector tidak valid / halaman berubah saat dicek: abaikan.
            continue
    return False


def check_login_status(context: BrowserContext, page: Page) -> LoginState:
    """Periksa status login berdasarkan URL, elemen UI, dan cookie sesi."""
    url = (page.url or "").lower()
    if "/login" in url or "accounts.instagram.com" in url:
        return "logged_out"

    # Elemen login dicek lebih dulu: cookie lama bisa tertinggal saat sesi expired.
    if _is_visible_any(page, LOGIN_REQUIRED_SELECTORS):
        return "logged_out"

    if has_session_cookie(context):
        return "logged_in"

    if _is_visible_any(page, LOGGED_IN_SELECTORS):
        return "logged_in"

    return "unknown"


def open_threads(
    context: BrowserContext, *, timeout_ms: int = NAVIGATION_TIMEOUT_MS
) -> Page:
    """Buka halaman utama Threads dan kembalikan halaman aktif."""
    page = context.pages[0] if context.pages else context.new_page()
    page.set_default_timeout(30_000)
    page.goto(THREADS_HOME, wait_until="domcontentloaded", timeout=timeout_ms)
    _wait_for_login_ui(context, page)
    return page


def _wait_for_login_ui(
    context: BrowserContext,
    page: Page,
    *,
    timeout_ms: int = 15_000,
) -> None:
    """Tunggu sebentar sampai UI login/non-login ter-render."""
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        if check_login_status(context, page) != "unknown":
            return
        page.wait_for_timeout(500)


def wait_for_manual_login(
    context: BrowserContext,
    page: Page,
    *,
    timeout_s: int = DEFAULT_LOGIN_TIMEOUT_S,
) -> None:
    """Tunggu user login manual, lalu biarkan sesi tersimpan ke profil."""
    print("=" * 68)
    print("Sesi Threads belum aktif.")
    print("Silakan login pada jendela browser yang terbuka (jangan ditutup),")
    print("lalu kembali ke terminal ini. Login cukup dilakukan sekali.")
    print(f"Menunggu login... (timeout {timeout_s} detik, Ctrl+C untuk batal)")
    print("=" * 68)

    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if page.is_closed():
            raise AuthError("Jendela browser ditutup sebelum proses login selesai.")

        if check_login_status(context, page) == "logged_in":
            # Beri waktu agar cookies ter-flush ke folder profil.
            page.wait_for_timeout(2_000)
            print("Login terdeteksi. Sesi disimpan otomatis.")
            return

        page.wait_for_timeout(int(POLL_INTERVAL_S * 1000))

    raise AuthError(
        f"Login tidak terdeteksi dalam {timeout_s} detik. "
        "Jalankan ulang `python -m scraper.auth` dan selesaikan login."
    )


@contextmanager
def authenticated_context(
    *,
    headless: bool = False,
    timeout_s: int = DEFAULT_LOGIN_TIMEOUT_S,
    profile_dir: str | Path | None = None,
) -> Iterator[tuple[BrowserContext, Page]]:
    """Context manager yang menjamin sesi Threads sudah login.

    Pada run pertama (belum ada sesi) browser dibuka non-headless agar user
    dapat login manual. Setelah itu sesi tersimpan di folder profil dan run
    berikutnya tidak perlu login lagi selama sesi belum expired.

    Raises:
        AuthError: bila sesi tidak aktif dan mode headless dipakai (login manual
            tidak mungkin dilakukan).
    """
    directory = get_profile_dir(profile_dir)

    with sync_playwright() as playwright:
        context = launch_persistent_context(
            playwright,
            headless=headless,
            profile_dir=directory,
        )
        try:
            page = open_threads(context)
            state = check_login_status(context, page)

            if state != "logged_in":
                if headless:
                    raise AuthError(
                        "Sesi Threads tidak aktif. Jalankan sekali tanpa mode "
                        "headless untuk login manual: python -m scraper.auth"
                    )
                wait_for_manual_login(context, page, timeout_s=timeout_s)

            yield context, page
        finally:
            # Pastikan cookie sesi ikut tersimpan ke folder profil sebelum ditutup.
            try:
                persist_session_cookies(context)
            except PlaywrightError:
                # Context mungkin sudah ditutup user; tidak menghalangi cleanup.
                pass
            context.close()


def is_session_valid(
    *,
    profile_dir: str | Path | None = None,
    headless: bool = True,
) -> bool:
    """Cek cepat apakah sesi login Threads masih aktif (tanpa membuka jendela)."""
    directory = get_profile_dir(profile_dir)

    with sync_playwright() as playwright:
        context = launch_persistent_context(
            playwright,
            headless=headless,
            profile_dir=directory,
        )
        try:
            page = open_threads(context)
            return check_login_status(context, page) == "logged_in"
        finally:
            context.close()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m scraper.auth",
        description=(
            "Kelola sesi login Threads (persistent browser profile). "
            "Run pertama: login manual sekali. Run berikutnya: otomatis."
        ),
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Hanya cek status sesi (exit code 0 = aktif, 1 = tidak aktif).",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Jalankan browser tanpa jendela (hanya berguna bila sesi sudah ada).",
    )
    parser.add_argument(
        "--profile-dir",
        type=Path,
        default=None,
        help=f"Folder profil browser (default: {DEFAULT_PROFILE_DIR}).",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_LOGIN_TIMEOUT_S,
        help=f"Batas waktu menunggu login manual dalam detik (default: {DEFAULT_LOGIN_TIMEOUT_S}).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point CLI. Mengembalikan exit code."""
    args = _build_parser().parse_args(argv)
    profile_dir = get_profile_dir(args.profile_dir)

    try:
        if args.check:
            valid = is_session_valid(profile_dir=profile_dir, headless=True)
            if valid:
                print(f"Sesi login AKTIF. Profil: {profile_dir}")
                return 0
            print(
                "Sesi login TIDAK aktif / belum login.\n"
                "Jalankan `python -m scraper.auth` untuk login manual."
            )
            return 1

        with authenticated_context(
            headless=args.headless,
            timeout_s=args.timeout,
            profile_dir=profile_dir,
        ):
            print(f"Login terverifikasi. Sesi tersimpan di: {profile_dir}")
        return 0

    except AuthError as exc:
        print(f"[auth] {exc}", file=sys.stderr)
        return 2
    except PlaywrightError as exc:
        print(f"[auth] Gagal menjalankan browser: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n[auth] Dibatalkan oleh user.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
