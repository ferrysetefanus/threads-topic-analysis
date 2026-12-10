"""Scraper pencarian Threads: multi-kata kunci, deduplikasi, dan rate-limit.

Modul ini membuka halaman pencarian Threads untuk setiap kata kunci, melakukan
auto-scroll dengan jeda acak (human-like), mengekstrak metadata post utama, lalu
menggabungkan hasil semua kata kunci tanpa duplikat (berdasarkan ``post_id``).

Pemakaian dari terminal::

    python -m scraper.threads_scraper --keywords "bbm, subsidi bbm" --target 150

Pemakaian dari Python::

    from scraper.config import load_config
    from scraper.threads_scraper import ThreadsScraper

    scraper = ThreadsScraper(load_config(keywords="bbm, subsidi bbm"))
    posts = scraper.scrape()

Autentikasi ditangani oleh :mod:`scraper.auth`; login manual hanya perlu sekali.
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import re
import sys
import time
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from .auth import AuthError, authenticated_context, has_session_cookie
from .config import ConfigError, ScraperConfig, load_config

logger = logging.getLogger(__name__)

THREADS_ORIGIN = "https://www.threads.com"
SEARCH_PATH = "/search"
NAVIGATION_TIMEOUT_MS = 60_000
RESULTS_TIMEOUT_MS = 25_000
POLL_INTERVAL_MS = 500

POST_ID_RE = re.compile(r"/post/([A-Za-z0-9_-]+)")

# Teks UI yang ikut terbaca di dalam kartu post dan perlu dibuang.
NOISE_LINES = frozenset(
    {
        "translate",
        "terjemahkan",
        "see more",
        "lihat selengkapnya",
        "follow",
        "ikuti",
        "following",
        "mengikuti",
        "more",
        "selengkapnya",
    }
)
# Penanda waktu relatif, mis. "2h", "1 j", "3 hari".
RELATIVE_TIME_RE = re.compile(
    r"^\d+\s*(s|m|h|d|j|mnt|m|jam|hr|hari|minggu|w|bln|bulan)$",
    re.IGNORECASE,
)
# Angka ringkas, mis. "12", "1,2 rb", "3K".
COUNT_LINE_RE = re.compile(r"^\d+(?:[.,]\d+)?\s*(?:k|rb|m|jt)?$", re.IGNORECASE)
# Baris berisi beberapa angka metrik, mis. "12 3 2".
MULTI_COUNT_LINE_RE = re.compile(
    r"^(?:\d+(?:[.,]\d+)?\s*(?:k|rb|m|jt)?)"
    r"(?:\s+\d+(?:[.,]\d+)?\s*(?:k|rb|m|jt)?)+$",
    re.IGNORECASE,
)
# Metadata yang menempel di akhir baris teks, mis. "... resah. 2h 12 3 2".
TRAILING_METADATA_RE = re.compile(
    r"\s+\d+\s*(?:s|m|h|d|j|mnt|jam|hr|hari|minggu|w|bln|bulan)\b"
    r"(?:\s+\d+(?:[.,]\d+)?\s*(?:k|rb|m|jt)?\b)*\s*$",
    re.IGNORECASE,
)
# Baris yang isinya hanya metadata, mis. "2h 12 3 2".
METADATA_ONLY_LINE_RE = re.compile(
    r"^\d+\s*(?:s|m|h|d|j|mnt|jam|hr|hari|minggu|w|bln|bulan)\b"
    r"(?:\s+\d+(?:[.,]\d+)?\s*(?:k|rb|m|jt)?\b)*$",
    re.IGNORECASE,
)

_EXTRACT_JS = r"""
() => {
  const POST_RE = /\/post\/([A-Za-z0-9_-]+)/;

  const idOf = (node) => {
    const href = (node.getAttribute && node.getAttribute('href')) || '';
    const match = href.match(POST_RE);
    return match ? match[1] : null;
  };

  const distinctIds = (node) => {
    const ids = new Set();
    node.querySelectorAll('a[href*="/post/"]').forEach((anchor) => {
      const id = idOf(anchor);
      if (id) ids.add(id);
    });
    return ids;
  };

  const parseCount = (text) => {
    const value = (text || '').trim();
    if (!value) return null;
    const compact = /(\d+(?:[.,]\d+)?)\s*(k|rb|m|jt)\b/i.exec(value);
    if (compact) {
      const number = parseFloat(compact[1].replace(',', '.'));
      const unit = compact[2].toLowerCase();
      const multiplier = (unit === 'm' || unit === 'jt') ? 1000000 : 1000;
      return Math.round(number * multiplier);
    }
    const digits = value.replace(/[^\d]/g, '');
    return digits ? parseInt(digits, 10) : null;
  };

  const metricFromTitles = (container, labels) => {
    // Tombol aksi Threads memakai <svg><title>Suka/Komentar/Repost</title></svg>
    // dan angka di dalam tombol yang sama.
    for (const svg of container.querySelectorAll('svg')) {
      const titleElement = svg.querySelector('title');
      const title = (titleElement ? titleElement.textContent : '').toLowerCase();
      if (!labels.some((needle) => title.includes(needle))) continue;
      const button =
        svg.closest('[role="button"]') ||
        svg.closest('button') ||
        svg.parentElement;
      if (!button) continue;
      const value = parseCount(button.innerText || button.textContent || '');
      if (value !== null) return value;
    }
    return null;
  };

  const metric = (container, labels) => {
    const fromTitle = metricFromTitles(container, labels);
    if (fromTitle !== null) return fromTitle;
    for (const element of container.querySelectorAll('[aria-label]')) {
      const label = (element.getAttribute('aria-label') || '').toLowerCase();
      if (!labels.some((needle) => label.includes(needle))) continue;
      const visible = parseCount(element.innerText || element.textContent || '');
      if (visible !== null) return visible;
      const fromLabel = parseCount(label);
      if (fromLabel !== null) return fromLabel;
    }
    return null;
  };

  const results = [];
  for (const anchor of document.querySelectorAll('a[href*="/post/"]')) {
    const postId = idOf(anchor);
    if (!postId) continue;

    // Naik ke ancestor terkecil yang hanya memuat satu post (kartu post),
    // tanpa bergantung pada nama class yang mudah berubah.
    let container = anchor;
    let depth = 0;
    while (container.parentElement && depth < 30) {
      const parent = container.parentElement;
      if (distinctIds(parent).size > 1) break;
      container = parent;
      depth += 1;
    }

    const href = anchor.getAttribute('href') || '';
    const authorMatch = href.match(/\/@([^/]+)\/post\//);
    const timeElement = container.querySelector('time[datetime]');

    results.push({
      post_id: postId,
      href: href,
      author: authorMatch ? authorMatch[1] : null,
      text: (container.innerText || '').trim(),
      created_at: timeElement ? timeElement.getAttribute('datetime') : null,
      likes: metric(container, ['like', 'suka']),
      replies: metric(container, ['repl', 'balas', 'komentar', 'comment']),
      reposts: metric(container, ['repost', 'posting ulang']),
    });
  }
  return results;
}
"""


@dataclass(frozen=True, slots=True)
class Post:
    """Satu post utama hasil pencarian Threads."""

    post_id: str
    url: str
    author: str | None
    text: str
    created_at: str | None
    likes: int | None
    replies: int | None
    reposts: int | None
    keyword: str
    scraped_at: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def extract_post_id(href: str | None) -> str | None:
    """Ambil ``post_id`` dari URL/path post Threads."""
    if not href:
        return None
    match = POST_ID_RE.search(href)
    return match.group(1) if match else None


def normalize_post_url(href: str | None) -> str | None:
    """Normalisasi URL post menjadi bentuk kanonik tanpa query/fragment."""
    if not href:
        return None

    absolute = href if "://" in href else f"{THREADS_ORIGIN}{href}"
    parts = urlsplit(absolute)
    match = POST_ID_RE.search(parts.path)
    if not match:
        return None

    return f"{THREADS_ORIGIN}{parts.path[: match.end()]}"


def build_search_url(keyword: str, serp_type: str = "default") -> str:
    """Susun URL halaman pencarian Threads untuk satu kata kunci."""
    return (
        f"{THREADS_ORIGIN}{SEARCH_PATH}"
        f"?q={quote(keyword, safe='')}&serp_type={quote(serp_type, safe='')}"
    )


def _is_noise_line(line: str, author: str | None) -> bool:
    lowered = line.casefold()
    if lowered in NOISE_LINES:
        return True
    if author and lowered in {author.casefold(), f"@{author.casefold()}"}:
        return True
    if RELATIVE_TIME_RE.match(line):
        return True
    if METADATA_ONLY_LINE_RE.match(line):
        return True
    if len(line) <= 6 and COUNT_LINE_RE.match(line):
        return True
    return bool(len(line) <= 12 and MULTI_COUNT_LINE_RE.match(line))


def clean_post_text(raw_text: str, author: str | None = None) -> str:
    """Buang baris metadata (username, waktu relatif, jumlah) dari kartu post."""
    lines = []
    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line or _is_noise_line(line, author):
            continue
        line = TRAILING_METADATA_RE.sub("", line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def save_posts_jsonl(posts: Iterable[Post], path: str | Path) -> Path:
    """Simpan post ke file JSONL (satu objek JSON per baris)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as handle:
        for post in posts:
            handle.write(json.dumps(post.as_dict(), ensure_ascii=False) + "\n")
    return target


class ThreadsScraper:
    """Orkestrasi scraping pencarian Threads untuk banyak kata kunci."""

    def __init__(
        self,
        config: ScraperConfig,
        *,
        headless: bool = False,
        rng: random.Random | None = None,
    ) -> None:
        self.config = config
        self.headless = headless
        self._rng = rng or random.Random()
        self._posts: dict[str, Post] = {}
        self._duplicates = 0

    @property
    def posts(self) -> tuple[Post, ...]:
        """Post unik yang sudah terkumpul (urutan sesuai penemuan)."""
        return tuple(self._posts.values())

    def search_url(self, keyword: str) -> str:
        """URL halaman pencarian untuk satu kata kunci (bisa di-override tes)."""
        return build_search_url(keyword, self.config.serp_type)

    def scrape(self) -> list[Post]:
        """Jalankan scraping memakai sesi Threads yang sudah login."""
        with authenticated_context(headless=self.headless) as (_context, page):
            self.scrape_page(page)
        return list(self.posts)

    def scrape_page(self, page: Page) -> None:
        """Scrape semua kata kunci memakai ``page`` yang sudah login."""
        total_keywords = len(self.config.keywords)
        for index, keyword in enumerate(self.config.keywords, start=1):
            if len(self._posts) >= self.config.target_posts:
                logger.info(
                    "Target %d post tercapai; sisa kata kunci dilewati.",
                    self.config.target_posts,
                )
                break
            if index > 1:
                # Jeda antar kata kunci agar tidak terlihat seperti bot.
                self._sleep_between_actions()
            self._scrape_keyword(page, keyword, index, total_keywords)

        total = len(self._posts)
        if total < self.config.target_posts:
            logger.warning(
                "Scraping selesai dengan %d post (target %d). Coba tambah/shuffle "
                "kata kunci atau naikkan THREADS_MAX_SCROLLS.",
                total,
                self.config.target_posts,
            )
        else:
            logger.info("Scraping selesai: %d post unik.", total)
        logger.info("Duplikat antar/post yang sama dilewati: %d.", self._duplicates)

    def add_posts(
        self, items: Iterable[dict[str, Any]], keyword: str
    ) -> tuple[int, int]:
        """Tambahkan hasil ekstraksi mentah; kembalikan (baru, duplikat)."""
        added = 0
        duplicates = 0
        for item in items:
            post = self._to_post(item, keyword)
            if post is None:
                continue
            if post.post_id in self._posts:
                duplicates += 1
                continue
            self._posts[post.post_id] = post
            added += 1
            if len(self._posts) >= self.config.target_posts:
                break
        self._duplicates += duplicates
        return added, duplicates

    def _to_post(self, item: dict[str, Any], keyword: str) -> Post | None:
        post_id = str(item.get("post_id") or "").strip()
        if not post_id:
            return None

        author = item.get("author") or None
        url = normalize_post_url(item.get("href")) or f"{THREADS_ORIGIN}/post/{post_id}"

        return Post(
            post_id=post_id,
            url=url,
            author=author,
            text=clean_post_text(item.get("text") or "", author),
            created_at=item.get("created_at") or None,
            likes=item.get("likes"),
            replies=item.get("replies"),
            reposts=item.get("reposts"),
            keyword=keyword,
            scraped_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        )

    def _scrape_keyword(
        self, page: Page, keyword: str, index: int, total_keywords: int
    ) -> None:
        prefix = f"[{index}/{total_keywords}]"
        logger.info('%s Cari "%s" ...', prefix, keyword)

        page.goto(
            self.search_url(keyword),
            wait_until="domcontentloaded",
            timeout=NAVIGATION_TIMEOUT_MS,
        )
        self._ensure_logged_in(page)

        if not self._wait_for_results(page):
            logger.warning('%s Tidak ada hasil untuk "%s"; lanjut.', prefix, keyword)
            return

        rounds = 0
        stagnant = 0
        keyword_added = 0
        keyword_duplicates = 0
        seen_in_page: set[str] = set()

        while (
            len(self._posts) < self.config.target_posts
            and rounds < self.config.max_scrolls_per_keyword
            and stagnant < self.config.stagnant_rounds
        ):
            rounds += 1
            items = page.evaluate(_EXTRACT_JS)

            # Setiap ronde membaca ulang seluruh DOM. Hanya entri yang belum
            # terlihat pada ronde sebelumnya yang dihitung, agar jumlah
            # "duplikat" tidak membengkak oleh pembacaan berulang.
            current_ids = {
                str(item["post_id"]) for item in items if item.get("post_id")
            }
            fresh_items = [
                item for item in items if str(item.get("post_id")) not in seen_in_page
            ]
            seen_in_page = current_ids

            added, duplicates = self.add_posts(fresh_items, keyword)
            keyword_added += added
            keyword_duplicates += duplicates

            if added:
                stagnant = 0
                logger.info(
                    '%s "%s" ronde %d: +%d baru, total %d/%d.',
                    prefix,
                    keyword,
                    rounds,
                    added,
                    len(self._posts),
                    self.config.target_posts,
                )
            else:
                stagnant += 1
                logger.debug(
                    '%s "%s" ronde %d: belum ada post baru (%d/%d stagnant).',
                    prefix,
                    keyword,
                    rounds,
                    stagnant,
                    self.config.stagnant_rounds,
                )

            if len(self._posts) >= self.config.target_posts:
                break

            self._scroll(page)
            self._sleep_between_actions()

        logger.info(
            '%s Selesai "%s": +%d post unik, %d duplikat, total %d/%d.',
            prefix,
            keyword,
            keyword_added,
            keyword_duplicates,
            len(self._posts),
            self.config.target_posts,
        )

    @staticmethod
    def _ensure_logged_in(page: Page) -> None:
        url = (page.url or "").lower()
        if "/login" in url or "accounts.instagram.com" in url:
            raise AuthError(
                "Threads meminta login ulang (sesi expired). Jalankan "
                "`python -m scraper.auth` lalu ulangi scraping."
            )
        if not has_session_cookie(page.context):
            raise AuthError(
                "Sesi Threads tidak aktif (cookie sesi tidak ditemukan) saat "
                "scraping. Jalankan `python -m scraper.auth` untuk login ulang."
            )

    @staticmethod
    def _wait_for_results(page: Page, timeout_ms: int = RESULTS_TIMEOUT_MS) -> bool:
        deadline = time.monotonic() + timeout_ms / 1000
        while time.monotonic() < deadline:
            if page.is_closed():
                raise AuthError("Jendela browser ditutup saat scraping.")
            try:
                if page.locator('a[href*="/post/"]').count() > 0:
                    return True
            except PlaywrightError:
                pass
            page.wait_for_timeout(POLL_INTERVAL_MS)
        return False

    def _scroll(self, page: Page) -> None:
        """Scroll seperti manusia: jarak acak, sesekali berhenti sejenak."""
        if page.is_closed():
            raise AuthError("Jendela browser ditutup saat scraping.")

        delta = self._rng.randint(900, 1800)
        page.mouse.wheel(0, delta)

        # Sesekali berhenti lebih lama seolah membaca post.
        if self._rng.random() < 0.2:
            page.wait_for_timeout(self._rng.randint(800, 2000))

    def _sleep_between_actions(self) -> None:
        delay = self._rng.uniform(self.config.min_delay, self.config.max_delay)
        logger.debug("Jeda %.1f detik.", delay)
        time.sleep(delay)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m scraper.threads_scraper",
        description=(
            "Cari post Threads untuk beberapa kata kunci, scroll dengan jeda "
            "aman, lalu simpan hasil unik ke JSONL."
        ),
    )
    parser.add_argument(
        "--keywords",
        default=None,
        help='Kata kunci dipisahkan koma, mis. "bbm, subsidi bbm".',
    )
    parser.add_argument(
        "--target",
        type=int,
        default=None,
        help="Target jumlah post unik (default dari config/env).",
    )
    parser.add_argument("--min-delay", type=float, default=None)
    parser.add_argument("--max-delay", type=float, default=None)
    parser.add_argument(
        "--max-scrolls",
        type=int,
        default=None,
        help="Batas scroll per kata kunci.",
    )
    parser.add_argument(
        "--serp-type",
        choices=("default", "recent"),
        default=None,
        help="Tab hasil pencarian Threads.",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Jalankan browser tanpa jendela (sesi harus sudah login).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Path file JSONL tujuan (default: data/threads_posts_<waktu>.jsonl).",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="Jangan simpan hasil ke file.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Tampilkan log debug (setiap ronde scroll).",
    )
    return parser


def _summary(posts: Sequence[Post], keywords: Sequence[str]) -> str:
    by_keyword: dict[str, int] = {keyword: 0 for keyword in keywords}
    for post in posts:
        by_keyword[post.keyword] = by_keyword.get(post.keyword, 0) + 1
    lines = [f"Total post unik: {len(posts)}"]
    for keyword in keywords:
        lines.append(f"  - {keyword}: {by_keyword.get(keyword, 0)}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point CLI. Mengembalikan exit code."""
    args = _build_parser().parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    try:
        config = load_config(
            keywords=args.keywords,
            target_posts=args.target,
            min_delay=args.min_delay,
            max_delay=args.max_delay,
            max_scrolls=args.max_scrolls,
            serp_type=args.serp_type,
        )
        scraper = ThreadsScraper(config, headless=args.headless)
        posts = scraper.scrape()

        if not posts:
            logger.warning("Tidak ada post yang berhasil dikumpulkan.")
            return 1

        if not args.no_save:
            if args.output is not None:
                output = args.output
            else:
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                output = config.output_dir / f"threads_posts_{stamp}.jsonl"
            saved = save_posts_jsonl(posts, output)
            logger.info("Dataset tersimpan: %s", saved)

        print(_summary(posts, config.keywords))
        return 0

    except ConfigError as exc:
        print(f"[config] {exc}", file=sys.stderr)
        return 2
    except AuthError as exc:
        print(f"[auth] {exc}", file=sys.stderr)
        return 2
    except PlaywrightError as exc:
        print(f"[scraper] Gagal menjalankan browser: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n[scraper] Dibatalkan oleh user.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
