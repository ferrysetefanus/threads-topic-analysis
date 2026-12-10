"""Konfigurasi scraper Threads: kata kunci, target post, dan jeda antar aksi.

Nilai dapat diatur dari tiga sumber, dengan prioritas berikut:

1. Argumen CLI / parameter Python (mis. ``--target 200``)
2. Environment / file ``.env`` (lihat ``.env.example``)
3. Nilai default di file ini

Contoh mengubah daftar kata kunci langsung di sini::

    KEYWORDS = (
        "bbm bersubsidi",
        "subsidi bbm",
        "bahan bakar murah",
    )
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "data"

# ==========================================================================
# EDIT DI SINI: daftar kata kunci / sinonim untuk satu isu yang sama.
# Jika kosong, isi lewat env THREADS_KEYWORDS atau argumen --keywords.
# ==========================================================================
KEYWORDS: tuple[str, ...] = ()

DEFAULT_TARGET_POSTS = 150
DEFAULT_MIN_DELAY = 2.0
DEFAULT_MAX_DELAY = 5.0
DEFAULT_MAX_SCROLLS_PER_KEYWORD = 60
DEFAULT_STAGNANT_ROUNDS = 4
DEFAULT_REPLIES_PER_POST = 15
DEFAULT_MAX_REPLY_SCROLLS = 6
DEFAULT_SERP_TYPE = "default"

KEYWORD_SEPARATORS = re.compile(r"[,;\n]+")

ENV_KEYWORDS = "THREADS_KEYWORDS"
ENV_TARGET_POSTS = "THREADS_TARGET_POSTS"
ENV_MIN_DELAY = "THREADS_MIN_DELAY"
ENV_MAX_DELAY = "THREADS_MAX_DELAY"
ENV_MAX_SCROLLS = "THREADS_MAX_SCROLLS"
ENV_REPLIES_PER_POST = "THREADS_REPLIES_PER_POST"
ENV_MAX_REPLY_SCROLLS = "THREADS_MAX_REPLY_SCROLLS"
ENV_SERP_TYPE = "THREADS_SERP_TYPE"


class ConfigError(ValueError):
    """Konfigurasi scraper tidak valid atau tidak lengkap."""


def parse_keywords(value: str | None) -> tuple[str, ...]:
    """Ubah string ``"a, b; c"`` menjadi tuple kata kunci unik.

    Pemisah yang didukung: koma, titik koma, dan baris baru. Urutan
    kemunculan dipertahankan dan duplikasi (tanpa membedakan huruf besar/kecil)
    dibuang.
    """
    if not value:
        return ()
    return _normalize_keywords(KEYWORD_SEPARATORS.split(value))


def _normalize_keywords(chunks: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    keywords: list[str] = []
    seen: set[str] = set()

    for chunk in chunks:
        keyword = " ".join(str(chunk).split())
        if not keyword:
            continue
        key = keyword.casefold()
        if key in seen:
            continue
        seen.add(key)
        keywords.append(keyword)

    return tuple(keywords)


def _env_text(name: str) -> str | None:
    value = os.getenv(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def _env_int(name: str) -> int | None:
    value = _env_text(name)
    if value is None:
        return None
    try:
        return int(value)
    except ValueError as exc:
        raise ConfigError(
            f"{name} harus berupa bilangan bulat, bukan {value!r}."
        ) from exc


def _env_float(name: str) -> float | None:
    value = _env_text(name)
    if value is None:
        return None
    try:
        return float(value.replace(",", "."))
    except ValueError as exc:
        raise ConfigError(
            f"{name} harus berupa angka desimal, bukan {value!r}."
        ) from exc


@dataclass(frozen=True, slots=True)
class ScraperConfig:
    """Parameter satu sesi scraping.

    Attributes:
        keywords: Daftar kata kunci/sinonim yang dicari.
        target_posts: Target jumlah post unik untuk seluruh sesi.
        min_delay: Jeda minimum antar aksi (detik).
        max_delay: Jeda maksimum antar aksi (detik).
        max_scrolls_per_keyword: Batas jumlah scroll per kata kunci.
        stagnant_rounds: Berhenti scroll setelah sekian ronde tanpa post baru.
        replies_per_post: Jumlah balasan yang diambil per post (0 = tanpa balasan).
        max_reply_scrolls: Batas scroll saat memuat balasan di halaman thread.
        serp_type: Tab hasil pencarian Threads (``default`` atau ``recent``).
        output_dir: Folder tujuan penyimpanan hasil scraping.
    """

    keywords: tuple[str, ...]
    target_posts: int = DEFAULT_TARGET_POSTS
    min_delay: float = DEFAULT_MIN_DELAY
    max_delay: float = DEFAULT_MAX_DELAY
    max_scrolls_per_keyword: int = DEFAULT_MAX_SCROLLS_PER_KEYWORD
    stagnant_rounds: int = DEFAULT_STAGNANT_ROUNDS
    replies_per_post: int = DEFAULT_REPLIES_PER_POST
    max_reply_scrolls: int = DEFAULT_MAX_REPLY_SCROLLS
    serp_type: str = DEFAULT_SERP_TYPE
    output_dir: Path = DEFAULT_OUTPUT_DIR

    def __post_init__(self) -> None:
        object.__setattr__(self, "keywords", _normalize_keywords(self.keywords))
        object.__setattr__(self, "output_dir", Path(self.output_dir).expanduser())

        if not self.keywords:
            raise ConfigError(
                "Daftar kata kunci kosong. Isi KEYWORDS di scraper/config.py, "
                f"env {ENV_KEYWORDS}, atau argumen --keywords."
            )
        if self.target_posts < 1:
            raise ConfigError("target_posts harus >= 1.")
        if self.min_delay < 0 or self.max_delay < 0:
            raise ConfigError("Delay tidak boleh negatif.")
        if self.min_delay > self.max_delay:
            raise ConfigError(
                f"min_delay ({self.min_delay}) tidak boleh lebih besar dari "
                f"max_delay ({self.max_delay})."
            )
        if self.max_scrolls_per_keyword < 1:
            raise ConfigError("max_scrolls_per_keyword harus >= 1.")
        if self.stagnant_rounds < 1:
            raise ConfigError("stagnant_rounds harus >= 1.")
        if not 0 <= self.replies_per_post <= 100:
            raise ConfigError(
                "replies_per_post harus antara 0 dan 100 (0 = tanpa balasan)."
            )
        if self.max_reply_scrolls < 1:
            raise ConfigError("max_reply_scrolls harus >= 1.")
        if not self.serp_type.strip():
            raise ConfigError("serp_type tidak boleh kosong.")


def load_config(
    *,
    keywords: str | tuple[str, ...] | None = None,
    target_posts: int | None = None,
    min_delay: float | None = None,
    max_delay: float | None = None,
    max_scrolls: int | None = None,
    replies_per_post: int | None = None,
    max_reply_scrolls: int | None = None,
    serp_type: str | None = None,
    output_dir: str | Path | None = None,
    env_file: str | Path | None = PROJECT_ROOT / ".env",
) -> ScraperConfig:
    """Muat konfigurasi dari argumen, ``.env``, lalu default.

    ``.env`` bersifat opsional; bila ``python-dotenv`` belum terpasang atau file
    tidak ada, proses tetap berjalan memakai environment OS dan default.
    """
    if env_file is not None:
        _load_dotenv(env_file)

    env_keywords = _env_text(ENV_KEYWORDS)

    if keywords is None:
        keyword_list = parse_keywords(env_keywords) if env_keywords else KEYWORDS
    elif isinstance(keywords, str):
        keyword_list = parse_keywords(keywords)
    else:
        keyword_list = tuple(keywords)

    resolved_target = (
        target_posts if target_posts is not None else _env_int(ENV_TARGET_POSTS)
    )
    resolved_min_delay = (
        min_delay if min_delay is not None else _env_float(ENV_MIN_DELAY)
    )
    resolved_max_delay = (
        max_delay if max_delay is not None else _env_float(ENV_MAX_DELAY)
    )
    resolved_scrolls = (
        max_scrolls if max_scrolls is not None else _env_int(ENV_MAX_SCROLLS)
    )
    resolved_replies = (
        replies_per_post
        if replies_per_post is not None
        else _env_int(ENV_REPLIES_PER_POST)
    )
    resolved_reply_scrolls = (
        max_reply_scrolls
        if max_reply_scrolls is not None
        else _env_int(ENV_MAX_REPLY_SCROLLS)
    )

    return ScraperConfig(
        keywords=keyword_list,
        target_posts=(
            DEFAULT_TARGET_POSTS if resolved_target is None else resolved_target
        ),
        min_delay=(
            DEFAULT_MIN_DELAY if resolved_min_delay is None else resolved_min_delay
        ),
        max_delay=(
            DEFAULT_MAX_DELAY if resolved_max_delay is None else resolved_max_delay
        ),
        max_scrolls_per_keyword=(
            DEFAULT_MAX_SCROLLS_PER_KEYWORD
            if resolved_scrolls is None
            else resolved_scrolls
        ),
        replies_per_post=(
            DEFAULT_REPLIES_PER_POST if resolved_replies is None else resolved_replies
        ),
        max_reply_scrolls=(
            DEFAULT_MAX_REPLY_SCROLLS
            if resolved_reply_scrolls is None
            else resolved_reply_scrolls
        ),
        serp_type=serp_type or _env_text(ENV_SERP_TYPE) or DEFAULT_SERP_TYPE,
        output_dir=output_dir or DEFAULT_OUTPUT_DIR,
    )


def _load_dotenv(env_file: str | Path) -> None:
    path = Path(env_file)
    if not path.exists():
        return
    try:
        from dotenv import load_dotenv
    except ImportError:  # pragma: no cover - dependency opsional
        return
    load_dotenv(path, override=False)
