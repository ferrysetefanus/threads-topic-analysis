"""Validasi notebook Colab: sintaks sel, utilitas teks, dan komponen wajib."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

try:
    import pandas as pd
except ImportError:  # pragma: no cover - pandas ada di requirements scraper
    pd = None

try:
    from sklearn.feature_extraction.text import CountVectorizer
except ImportError:  # pragma: no cover - sklearn hanya untuk tes vectorizer
    CountVectorizer = None

NOTEBOOK = (
    Path(__file__).resolve().parent.parent
    / "notebooks"
    / "threads_bertopic_analysis.ipynb"
)


def load_notebook() -> dict:
    return json.loads(NOTEBOOK.read_text(encoding="utf-8"))


def cell_source(cell: dict) -> str:
    source = cell.get("source", "")
    return "".join(source) if isinstance(source, list) else source


def python_source(source: str) -> str:
    """Ganti magic IPython (%pip, !cmd) agar bisa dikompilasi sebagai Python."""
    lines = []
    for line in source.splitlines():
        if line.lstrip().startswith(("%", "!")):
            lines.append("pass")
        else:
            lines.append(line)
    return "\n".join(lines)


class NotebookStructureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.notebook = load_notebook()
        cls.cells = cls.notebook["cells"]

    def test_nbformat_and_cells(self) -> None:
        self.assertEqual(self.notebook["nbformat"], 4)
        self.assertGreaterEqual(len(self.cells), 10)
        self.assertTrue(any(cell["cell_type"] == "markdown" for cell in self.cells))
        self.assertTrue(any(cell["cell_type"] == "code" for cell in self.cells))

    def test_every_code_cell_compiles(self) -> None:
        for index, cell in enumerate(self.cells):
            if cell["cell_type"] != "code":
                continue
            source = python_source(cell_source(cell))
            with self.subTest(cell=index):
                compile(source, f"notebook-cell-{index}", "exec")

    def test_required_components_present(self) -> None:
        joined = "\n".join(cell_source(cell) for cell in self.cells)
        required = [
            'EMBEDDING_MODEL_NAME = "BAAI/bge-m3"',
            "KeyBERTInspired",
            "MaximalMarginalRelevance",
            "reduce_outliers",
            "UMAP",
            "HDBSCAN",
            "CountVectorizer",
            "min_cluster_size",
            "filter_records",
            "threads_labeled_topics.csv",
        ]
        for needle in required:
            with self.subTest(needle=needle):
                self.assertIn(needle, joined)

    def test_no_unfilled_placeholder(self) -> None:
        joined = "\n".join(cell_source(cell) for cell in self.cells)
        for marker in ("TODO", "FIXME", "<isi", "pass  #"):
            self.assertNotIn(marker, joined)


_UTILS_NS: dict | None = None


def utils_namespace() -> dict:
    """Exec sel bertag ``utils`` sekali, lalu kembalikan namespace-nya."""
    global _UTILS_NS
    if _UTILS_NS is None:
        cells = load_notebook()["cells"]
        sources = [
            cell_source(cell)
            for cell in cells
            if cell["cell_type"] == "code"
            and "utils" in (cell.get("metadata", {}).get("tags") or [])
        ]
        if not sources:
            raise unittest.SkipTest("Sel utils tidak ditemukan di notebook.")
        namespace: dict = {}
        source = "\n\n".join(sources)
        exec(compile(source, "notebook-utils", "exec"), namespace)  # noqa: S102
        _UTILS_NS = namespace
    return _UTILS_NS


def cell_with_markers(*markers: str) -> str:
    """Kembalikan source sel (tanpa magic) yang memuat semua marker."""
    for cell in load_notebook()["cells"]:
        if cell["cell_type"] != "code":
            continue
        source = cell_source(cell)
        if all(marker in source for marker in markers):
            return python_source(source)
    raise AssertionError(f"Sel dengan marker {markers} tidak ditemukan.")


class NotebookUtilsTest(unittest.TestCase):
    """Jalankan sel bertag ``utils`` (hanya stdlib) dan uji fungsinya."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.ns = utils_namespace()

    def test_light_clean(self) -> None:
        cleaned = self.ns["light_clean"]("Halo @user https://x.com/a #Kuliner  banget")
        self.assertEqual(cleaned, "Halo Kuliner banget")

    def test_normalize_slang(self) -> None:
        normalized = self.ns["normalize_slang"]("yg gak bgt bangettt")
        tokens = normalized.split()
        self.assertIn("yang", tokens)
        self.assertIn("tidak", tokens)
        self.assertIn("sangat", tokens)
        self.assertNotIn("yg", tokens)
        self.assertNotIn("bangettt", tokens)

    def test_word_count(self) -> None:
        self.assertEqual(self.ns["word_count"]("dua kata!"), 2)
        self.assertEqual(self.ns["word_count"](""), 0)

    def test_spam_link(self) -> None:
        is_spam = self.ns["is_spam_link"]
        self.assertTrue(is_spam("Klik https://a.com https://b.com sekarang"))
        self.assertFalse(
            is_spam("Menurut saya ini menarik https://a.com/penjelasan ya")
        )
        self.assertFalse(is_spam("Tidak ada link sama sekali di sini"))

    def test_extract_post_id(self) -> None:
        self.assertEqual(
            self.ns["extract_post_id"](
                "https://www.threads.com/@user/post/DgudTYTAAnk"
            ),
            "DgudTYTAAnk",
        )
        self.assertEqual(self.ns["extract_post_id"](""), "")

    def test_build_stopwords(self) -> None:
        stopwords = self.ns["build_stopwords"]()
        self.assertIn("yang", stopwords)
        self.assertIn("the", stopwords)
        self.assertIn("wkwk", stopwords)
        self.assertTrue(all(len(word) > 1 for word in stopwords))
        self.assertEqual(stopwords, sorted(stopwords))

    def test_filter_records(self) -> None:
        records = [
            {"text": "mantap", "post_id": "1"},
            {"text": "Harga BBM naik lagi dan warga resah", "post_id": "2"},
            {"text": "Harga BBM naik lagi dan warga resah", "post_id": "3"},
            {
                "text": "Klik https://a.com https://b.com sekarang juga ya teman",
                "post_id": "4",
            },
            {"text": "", "post_id": "5"},
        ]
        kept, stats = self.ns["filter_records"](records, min_words=4)
        self.assertEqual(stats["total"], 5)
        self.assertEqual(stats["empty"], 1)
        self.assertEqual(stats["too_short"], 1)
        self.assertEqual(stats["duplicate"], 1)
        self.assertEqual(stats["spam_link"], 1)
        self.assertEqual(stats["kept"], 1)

        doc = kept[0]
        self.assertEqual(doc["post_id"], "2")
        self.assertEqual(doc["word_count"], 7)
        self.assertIn("embed_text", doc)
        self.assertEqual(doc["embed_text"], doc["embed_text"].lower())
        self.assertIn("harga", doc["topic_text"])

    def test_count_vectorizer_with_stopwords(self) -> None:
        if CountVectorizer is None:
            self.skipTest("scikit-learn tidak terpasang.")
        texts = [
            "harga bbm naik yg bikin warga resah",
            "harga bbm naik terus warga resah",
            "bbm naik warga resah dan gak kuat",
        ]
        normalized = [self.ns["normalize_slang"](text) for text in texts]
        vectorizer = CountVectorizer(
            ngram_range=(1, 2),
            min_df=2,
            max_df=1.0,
            stop_words=self.ns["build_stopwords"](),
            token_pattern=r"(?u)\b\w\w+\b",
        )
        vectorizer.fit(normalized)
        terms = set(vectorizer.get_feature_names_out())

        self.assertTrue({"harga", "naik", "warga", "resah"} <= terms)
        for junk in ("yg", "gak", "yang", "tidak", "dan"):
            self.assertNotIn(junk, terms)


class NotebookPipelineTest(unittest.TestCase):
    """Jalankan cell load + filter notebook pada CSV sintetis."""

    @classmethod
    def setUpClass(cls) -> None:
        if pd is None:
            raise unittest.SkipTest("pandas tidak terpasang.")

    def test_load_and_filter_dataset(self) -> None:
        rows = pd.DataFrame(
            [
                {
                    "keyword": "bbm",
                    "post_id": "P1",
                    "parent_id": None,
                    "doc_type": "post",
                    "author": "alice",
                    "timestamp": "2026-12-01T10:00:00Z",
                    "text": "Harga BBM naik lagi dan warga resah",
                    "likes": 10,
                    "replies_count": 2,
                    "url": "https://www.threads.com/@alice/post/P1",
                },
                {
                    "keyword": "bbm",
                    "post_id": "R1",
                    "parent_id": "P1",
                    "doc_type": "reply",
                    "author": "bob",
                    "timestamp": "2026-12-01T10:05:00Z",
                    "text": "Setuju sekali harga memang mahal sekarang",
                    "likes": 1,
                    "replies_count": None,
                    "url": "https://www.threads.com/@bob/post/R1",
                },
                {
                    "keyword": "bbm",
                    "post_id": "P2",
                    "parent_id": None,
                    "doc_type": "post",
                    "author": "carol",
                    "timestamp": "2026-12-01T10:10:00Z",
                    "text": "mantap",
                    "likes": 0,
                    "replies_count": 0,
                    "url": "https://www.threads.com/@carol/post/P2",
                },
                {
                    "keyword": "bbm",
                    "post_id": "R2",
                    "parent_id": "P1",
                    "doc_type": "reply",
                    "author": "dave",
                    "timestamp": "2026-12-01T10:15:00Z",
                    "text": "Harga BBM naik lagi dan warga resah",
                    "likes": 0,
                    "replies_count": 0,
                    "url": "https://www.threads.com/@dave/post/R2",
                },
                {
                    "keyword": "bbm",
                    "post_id": "P3",
                    "parent_id": None,
                    "doc_type": "post",
                    "author": "eve",
                    "timestamp": "2026-12-01T10:20:00Z",
                    "text": "Klik https://a.com https://b.com sekarang juga ya teman",
                    "likes": 0,
                    "replies_count": 0,
                    "url": "https://www.threads.com/@eve/post/P3",
                },
            ]
        )

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "threads_dataset_test.csv"
            rows.to_csv(csv_path, index=False)

            ns = dict(utils_namespace())
            ns.update(
                {
                    "pd": pd,
                    "Path": Path,
                    "DATA_DIR": Path(tmp),
                    "DATA_PATH": "",
                    "OUTPUT_DIR": Path(tmp),
                    "MIN_WORDS": 4,
                    "display": lambda *args, **kwargs: None,
                }
            )
            exec(  # noqa: S102
                compile(
                    cell_with_markers("find_dataset_files", "read_table"),
                    "notebook-load",
                    "exec",
                ),
                ns,
            )
            exec(  # noqa: S102
                compile(
                    cell_with_markers("kept_records, filter_stats"),
                    "notebook-filter",
                    "exec",
                ),
                ns,
            )

        stats = ns["filter_stats"]
        docs = ns["docs_df"]
        self.assertEqual(stats["total"], 5)
        self.assertEqual(stats["too_short"], 1)
        self.assertEqual(stats["duplicate"], 1)
        self.assertEqual(stats["spam_link"], 1)
        self.assertEqual(stats["kept"], 2)
        self.assertEqual(len(docs), 2)
        self.assertEqual(set(docs["doc_id"]), {"P1", "R1"})
        self.assertEqual(
            dict(zip(docs["doc_id"], docs["doc_type"], strict=True)),
            {"P1": "post", "R1": "reply"},
        )
        self.assertTrue(docs["embed_text"].str.len().gt(0).all())
        self.assertTrue(docs["topic_text"].str.len().gt(0).all())


if __name__ == "__main__":
    unittest.main()
