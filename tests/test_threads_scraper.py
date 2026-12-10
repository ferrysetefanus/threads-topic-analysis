"""Tes konfigurasi, ekstraksi DOM, dan deduplikasi scraper Threads.

Jalankan dengan::

    python -m unittest discover -s tests -v

Tes DOM memakai Playwright + fixture HTML lokal (tanpa jaringan/login) sehingga
tidak memerlukan sesi Threads.
"""

from __future__ import annotations

import contextlib
import csv
import json
import os
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from scraper import config as config_module
from scraper import threads_scraper
from scraper.config import ConfigError, ScraperConfig, load_config, parse_keywords
from scraper.threads_scraper import (
    DATASET_FIELDS,
    Document,
    Post,
    ThreadsScraper,
    build_search_url,
    clean_post_text,
    extract_post_id,
    normalize_post_url,
    save_dataset_csv,
    save_dataset_jsonl,
)

FIXTURE_HTML = """
<!DOCTYPE html>
<html lang="id">
  <body>
    <div id="feed">
      <div class="post-card">
        <a href="/@alice/post/AAA111"><img alt="avatar" /></a>
        <div dir="auto"><span>Alice</span></div>
        <div dir="auto"><span>Harga BBM naik lagi, warga resah.</span></div>
        <a href="/@alice/post/AAA111?hl=id">
          <time datetime="2026-12-01T10:00:00.000Z">2h</time>
        </a>
        <div role="button">
          <svg viewBox="0 0 24 24"><title>Suka</title></svg><span>12</span>
        </div>
        <div role="button">
          <svg viewBox="0 0 24 24"><title>Komentar</title></svg><span>3</span>
        </div>
        <div role="button">
          <svg viewBox="0 0 24 24"><title>Repost</title></svg><span>2</span>
        </div>
      </div>
      <div class="post-card">
        <a href="/@bob/post/BBB222"><img alt="avatar" /></a>
        <div dir="auto"><span>Bob</span></div>
        <div dir="auto"><span>Minyak goreng juga mahal sekarang.</span></div>
        <time datetime="2026-12-01T11:30:00.000Z">1h</time>
        <span aria-label="1,2 rb likes">1,2 rb</span>
      </div>
      <div class="post-card">
        <a href="/@carol/post/CCC333"><img alt="avatar" /></a>
        <div dir="auto"><span>Carol</span></div>
        <div dir="auto"><span>Semoga harga turun.</span></div>
        <span aria-label="Translate">Translate</span>
      </div>
    </div>
  </body>
</html>
"""

THREAD_HTML = """
<!DOCTYPE html>
<html lang="id">
  <body>
    <div id="thread">
      <div class="post-card">
        <a href="/@alice/post/MAIN1"><img alt="avatar" /></a>
        <div dir="auto"><span>Alice</span></div>
        <div dir="auto"><span>Post utama tentang BBM.</span></div>
        <time datetime="2026-12-01T10:00:00.000Z">2h</time>
        <div role="button">
          <svg viewBox="0 0 24 24"><title>Suka</title></svg><span>50</span>
        </div>
        <div role="button">
          <svg viewBox="0 0 24 24"><title>Balas</title></svg><span>3</span>
        </div>
      </div>
      <div class="reply-card">
        <a href="/@bob/post/R1"><img alt="avatar" /></a>
        <div dir="auto"><span>Bob</span></div>
        <div dir="auto"><span>Setuju, harga naik terus.</span></div>
        <time datetime="2026-12-01T10:05:00.000Z">1h</time>
        <div role="button">
          <svg viewBox="0 0 24 24"><title>Suka</title></svg><span>7</span>
        </div>
      </div>
      <div class="reply-card">
        <a href="/@carol/post/R2"><img alt="avatar" /></a>
        <div dir="auto"><span>Carol</span></div>
        <div dir="auto"><span>Tapi saya belum beli.</span></div>
      </div>
      <div class="reply-card">
        <a href="/@dave/post/R3"><img alt="avatar" /></a>
        <div dir="auto"><span>Dave</span></div>
        <div dir="auto"><span>Semoga segera turun.</span></div>
      </div>
    </div>
  </body>
</html>
"""


class KeywordConfigTest(unittest.TestCase):
    def test_parse_keywords_splits_and_dedupes(self) -> None:
        self.assertEqual(
            parse_keywords(" bbm , Subsidi BBM;bbm\nbahan bakar "),
            ("bbm", "Subsidi BBM", "bahan bakar"),
        )

    def test_parse_keywords_empty(self) -> None:
        self.assertEqual(parse_keywords(None), ())
        self.assertEqual(parse_keywords("  , ; \n"), ())

    def test_load_config_merges_env_and_overrides(self) -> None:
        env = {
            "THREADS_KEYWORDS": "bbm, subsidi bbm",
            "THREADS_TARGET_POSTS": "220",
            "THREADS_MIN_DELAY": "1,5",
            "THREADS_MAX_DELAY": "4",
            "THREADS_MAX_SCROLLS": "25",
            "THREADS_REPLIES_PER_POST": "12",
            "THREADS_MAX_REPLY_SCROLLS": "4",
            "THREADS_SERP_TYPE": "recent",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            config = load_config(env_file=None)
            self.assertEqual(config.keywords, ("bbm", "subsidi bbm"))
            self.assertEqual(config.target_posts, 220)
            self.assertEqual(config.min_delay, 1.5)
            self.assertEqual(config.max_delay, 4.0)
            self.assertEqual(config.max_scrolls_per_keyword, 25)
            self.assertEqual(config.replies_per_post, 12)
            self.assertEqual(config.max_reply_scrolls, 4)
            self.assertEqual(config.serp_type, "recent")

            override = load_config(env_file=None, target_posts=50, min_delay=0.0)
            self.assertEqual(override.target_posts, 50)
            self.assertEqual(override.min_delay, 0.0)

    def test_load_config_rejects_empty_keywords(self) -> None:
        with (
            mock.patch.dict(os.environ, {"THREADS_KEYWORDS": ""}, clear=False),
            mock.patch.object(config_module, "KEYWORDS", ()),
            self.assertRaises(ConfigError),
        ):
            load_config(env_file=None)

    def test_invalid_delay_order(self) -> None:
        with self.assertRaises(ConfigError):
            ScraperConfig(keywords=("bbm",), min_delay=5.0, max_delay=2.0)

    def test_invalid_target(self) -> None:
        with self.assertRaises(ConfigError):
            ScraperConfig(keywords=("bbm",), target_posts=0)

    def test_invalid_replies_per_post(self) -> None:
        with self.assertRaises(ConfigError):
            ScraperConfig(keywords=("bbm",), replies_per_post=101)
        # 0 berarti tanpa balasan dan tetap valid.
        self.assertEqual(
            ScraperConfig(keywords=("bbm",), replies_per_post=0).replies_per_post, 0
        )


class UrlHelpersTest(unittest.TestCase):
    def test_extract_post_id(self) -> None:
        self.assertEqual(extract_post_id("/@alice/post/AAA111"), "AAA111")
        self.assertEqual(
            extract_post_id("https://www.threads.com/@alice/post/AAA-1_2?x=1"),
            "AAA-1_2",
        )
        self.assertIsNone(extract_post_id("/@alice"))
        self.assertIsNone(extract_post_id(None))

    def test_normalize_post_url(self) -> None:
        self.assertEqual(
            normalize_post_url("/@alice/post/AAA111?hl=id"),
            "https://www.threads.com/@alice/post/AAA111",
        )
        self.assertEqual(
            normalize_post_url("https://www.threads.com/@alice/post/AAA111/"),
            "https://www.threads.com/@alice/post/AAA111",
        )
        self.assertIsNone(normalize_post_url("https://www.threads.com/@alice"))

    def test_build_search_url_encodes_keyword(self) -> None:
        url = build_search_url("subsidi bbm & gas", "recent")
        self.assertEqual(
            url,
            "https://www.threads.com/search?q=subsidi%20bbm%20%26%20gas"
            "&serp_type=recent",
        )


class CleanTextTest(unittest.TestCase):
    def test_removes_metadata_lines(self) -> None:
        raw = "Alice\nHarga BBM naik lagi.\n2h\n12\n1,2 rb\nTranslate"
        self.assertEqual(clean_post_text(raw, author="alice"), "Harga BBM naik lagi.")

    def test_keeps_multiline_body(self) -> None:
        raw = "Bob\nBaris pertama.\nBaris kedua.\n3 j"
        self.assertEqual(clean_post_text(raw, "bob"), "Baris pertama.\nBaris kedua.")


class DeduplicationTest(unittest.TestCase):
    def _item(self, post_id: str, text: str = "isi") -> dict[str, object]:
        return {
            "post_id": post_id,
            "href": f"/@user/post/{post_id}",
            "author": "user",
            "text": f"user\n{text}",
            "created_at": None,
            "likes": None,
            "replies": None,
            "reposts": None,
        }

    def test_dedupes_across_keywords(self) -> None:
        scraper = ThreadsScraper(ScraperConfig(keywords=("a", "b"), target_posts=10))
        added, duplicates = scraper.add_posts(
            [self._item("AAA"), self._item("AAA"), self._item("BBB")], "a"
        )
        self.assertEqual((added, duplicates), (2, 1))

        added, duplicates = scraper.add_posts(
            [self._item("AAA"), self._item("CCC")], "b"
        )
        self.assertEqual((added, duplicates), (1, 1))
        self.assertEqual(
            [post.post_id for post in scraper.posts], ["AAA", "BBB", "CCC"]
        )
        self.assertEqual([post.keyword for post in scraper.posts], ["a", "a", "b"])

    def test_stops_at_target(self) -> None:
        scraper = ThreadsScraper(ScraperConfig(keywords=("a",), target_posts=1))
        added, _ = scraper.add_posts([self._item("AAA"), self._item("BBB")], "a")
        self.assertEqual(added, 1)
        self.assertEqual(len(scraper.posts), 1)

    def test_skips_items_without_post_id(self) -> None:
        scraper = ThreadsScraper(ScraperConfig(keywords=("a",), target_posts=5))
        added, duplicates = scraper.add_posts(
            [{"post_id": "", "text": "x"}, self._item("AAA")], "a"
        )
        self.assertEqual((added, duplicates), (1, 0))


class DatasetExportTest(unittest.TestCase):
    def _documents(self) -> list[Document]:
        return [
            Document(
                keyword="halo",
                post_id="AAA",
                parent_id=None,
                doc_type="post",
                author="alice",
                timestamp=None,
                text="Halo dunia",
                likes=3,
                replies_count=1,
                url="https://www.threads.com/@alice/post/AAA",
            ),
            Document(
                keyword="halo",
                post_id="BBB",
                parent_id="AAA",
                doc_type="reply",
                author="bob",
                timestamp="2026-12-10T01:00:00Z",
                text='Halo juga, koma, dan kutip "ini".',
                likes=1,
                replies_count=None,
                url="https://www.threads.com/@bob/post/BBB",
            ),
        ]

    def test_save_dataset_jsonl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = save_dataset_jsonl(
                self._documents(), Path(tmp) / "out" / "dataset.jsonl"
            )
            rows = [
                json.loads(line)
                for line in path.read_text(encoding="utf-8").splitlines()
            ]
        self.assertEqual(len(rows), 2)
        self.assertEqual(tuple(rows[0]), DATASET_FIELDS)
        self.assertEqual(rows[1]["parent_id"], "AAA")
        self.assertEqual(rows[1]["doc_type"], "reply")

    def test_save_dataset_csv_has_fixed_header(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = save_dataset_csv(
                self._documents(), Path(tmp) / "out" / "dataset.csv"
            )
            with path.open(encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            header = path.read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(header, ",".join(DATASET_FIELDS))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["text"], 'Halo juga, koma, dan kutip "ini".')


class _FixtureScraper(ThreadsScraper):
    """Scraper untuk tes offline: mengganti URL pencarian & cek login."""

    def __init__(
        self, config: ScraperConfig, url: str, thread_url: str | None = None
    ) -> None:
        super().__init__(config, rng=random.Random(0))
        self._url = url
        self._thread_url = thread_url or url

    def search_url(self, keyword: str) -> str:
        return self._url

    def reply_url(self, post: Post) -> str:
        return self._thread_url

    def _ensure_logged_in(self, page) -> None:
        return


class DomExtractionTest(unittest.TestCase):
    """Ekstraksi kartu post memakai browser nyata + HTML fixture lokal."""

    playwright = None
    browser = None

    @classmethod
    def setUpClass(cls) -> None:
        cls._stack = contextlib.ExitStack()
        try:
            cls.playwright = cls._stack.enter_context(sync_playwright())
            cls.browser = cls.playwright.chromium.launch()
        except PlaywrightError as exc:  # pragma: no cover - env tanpa browser
            cls._stack.close()
            raise unittest.SkipTest(f"Chromium Playwright tidak tersedia: {exc}")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._stack.close()

    def setUp(self) -> None:
        assert self.browser is not None
        self.page = self.browser.new_page()
        self.page.set_content(FIXTURE_HTML)

    def tearDown(self) -> None:
        self.page.close()

    def test_extracts_all_posts_with_metadata(self) -> None:
        items = self.page.evaluate(threads_scraper._EXTRACT_JS)
        by_id: dict[str, dict[str, object]] = {}
        for item in items:
            by_id.setdefault(item["post_id"], item)

        self.assertEqual(set(by_id), {"AAA111", "BBB222", "CCC333"})

        alice = by_id["AAA111"]
        self.assertEqual(alice["author"], "alice")
        self.assertEqual(alice["created_at"], "2026-12-01T10:00:00.000Z")
        self.assertEqual(alice["likes"], 12)
        self.assertEqual(alice["replies"], 3)
        self.assertEqual(alice["reposts"], 2)
        self.assertIn("Harga BBM naik lagi", alice["text"])
        self.assertNotIn("Minyak goreng", alice["text"])

        bob = by_id["BBB222"]
        self.assertEqual(bob["likes"], 1200)
        self.assertIn("Minyak goreng", bob["text"])
        self.assertNotIn("Semoga harga turun", bob["text"])

    def test_scraped_posts_are_clean_and_deduped(self) -> None:
        items = self.page.evaluate(threads_scraper._EXTRACT_JS)
        scraper = ThreadsScraper(ScraperConfig(keywords=("bbm",), target_posts=10))
        scraper.add_posts(items, "bbm")

        self.assertEqual(
            [post.post_id for post in scraper.posts],
            ["AAA111", "BBB222", "CCC333"],
        )
        texts = {post.post_id: post.text for post in scraper.posts}
        self.assertEqual(texts["AAA111"], "Harga BBM naik lagi, warga resah.")
        self.assertEqual(texts["BBB222"], "Minyak goreng juga mahal sekarang.")
        self.assertEqual(texts["CCC333"], "Semoga harga turun.")

    def test_scrape_page_collects_until_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "search.html"
            fixture.write_text(FIXTURE_HTML, encoding="utf-8")
            config = ScraperConfig(
                keywords=("bbm", "minyak"),
                target_posts=2,
                min_delay=0.0,
                max_delay=0.0,
            )
            scraper = _FixtureScraper(config, fixture.as_uri())
            scraper.scrape_page(self.page)

        self.assertEqual([post.post_id for post in scraper.posts], ["AAA111", "BBB222"])
        # Target sudah tercapai pada kata kunci pertama.
        self.assertEqual({post.keyword for post in scraper.posts}, {"bbm"})

    def test_fetch_replies_limits_and_sets_parent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "thread.html"
            fixture.write_text(THREAD_HTML, encoding="utf-8")
            config = ScraperConfig(
                keywords=("bbm",),
                target_posts=10,
                replies_per_post=2,
                max_reply_scrolls=2,
                min_delay=0.0,
                max_delay=0.0,
            )
            scraper = _FixtureScraper(
                config, fixture.as_uri(), thread_url=fixture.as_uri()
            )
            scraper.add_posts(
                [
                    {
                        "post_id": "MAIN1",
                        "href": "/@alice/post/MAIN1",
                        "author": "alice",
                        "text": "alice\nPost utama tentang BBM.",
                        "created_at": "2026-12-01T10:00:00.000Z",
                        "likes": 50,
                        "replies": 3,
                        "reposts": None,
                    }
                ],
                "bbm",
            )
            collected = scraper.fetch_replies(self.page)

        documents = scraper.documents()
        self.assertEqual(collected, 2)
        self.assertEqual(
            [document.doc_type for document in documents],
            ["post", "reply", "reply"],
        )
        self.assertEqual(documents[0].parent_id, None)
        self.assertEqual(
            [reply.parent_id for reply in documents[1:]], ["MAIN1", "MAIN1"]
        )
        self.assertEqual([reply.author for reply in documents[1:]], ["bob", "carol"])
        self.assertEqual(documents[1].text, "Setuju, harga naik terus.")
        self.assertEqual(documents[1].likes, 7)
        self.assertEqual(documents[1].timestamp, "2026-12-01T10:05:00.000Z")
        self.assertEqual(documents[1].url, "https://www.threads.com/@bob/post/R1")

    def test_fetch_replies_can_be_disabled(self) -> None:
        config = ScraperConfig(keywords=("bbm",), replies_per_post=0)
        scraper = _FixtureScraper(config, "file:///unused")
        scraper.add_posts(
            [{"post_id": "MAIN1", "href": "/@alice/post/MAIN1", "author": "alice"}],
            "bbm",
        )
        self.assertEqual(scraper.fetch_replies(self.page), 0)
        self.assertEqual(
            [document.doc_type for document in scraper.documents()], ["post"]
        )


if __name__ == "__main__":
    unittest.main()
