# threads-topic-analysis

Analisis topik & sentimen opini publik Threads dengan arsitektur **hybrid**:

1. **Scraper lokal** (Playwright + Python di Windows) mengumpulkan post & reply.
2. **Notebook Google Colab** (GPU) melakukan topic modeling (BERTopic) dan
   analisis sentimen atas dataset hasil scraper.

Dengan pendekatan ini, proses scraping berjalan di mesin lokal (memakai sesi
login browser sendiri), sedangkan beban komputasi berat dijalankan gratis di
Colab.

## Struktur Project

```
threads-topic-analysis/
├── scraper/                  # Kode scraper Playwright (lokal)
│   ├── __init__.py
│   ├── auth.py               # Sesi login persisten (login manual sekali)
│   ├── config.py             # Kata kunci, target post, dan parameter delay
│   └── threads_scraper.py    # Pencarian multi-keyword + dedup + auto-scroll
├── tests/                    # Tes unit (tanpa login/jaringan)
│   ├── test_threads_scraper.py
│   └── test_notebook.py
├── notebooks/                # Notebook analisis untuk Google Colab
│   ├── threads_bertopic_analysis.ipynb
│   └── requirements-colab.txt
├── data/                     # Dataset hasil scraping (TIDAK di-commit)
│   └── .gitkeep
├── .gitignore
├── requirements-scraper.txt
└── README.md
```

| Folder / File | Keterangan |
| --- | --- |
| `scraper/` | Modul autentikasi, konfigurasi keyword, dan scraper Threads. |
| `notebooks/` | Notebook BERTopic + sentimen yang dijalankan di Colab. |
| `data/` | Output CSV/JSONL hasil scraping. Diabaikan oleh Git. |
| `.playwright-profile/` | Profil browser persisten (sesi login). Diabaikan oleh Git. |

## Prasyarat

- **Python 3.10+** (disarankan 3.11/3.12)
- Koneksi internet
- Akun Threads (untuk login manual pada run pertama)

## Instalasi

1. Clone repositori lalu masuk ke foldernya:

   ```bash
   git clone https://github.com/ferrysetefanus/threads-topic-analysis.git
   cd threads-topic-analysis
   ```

2. (Disarankan) Buat virtual environment:

   ```bash
   python -m venv .venv
   # Windows (PowerShell)
   .venv\Scripts\Activate.ps1
   # macOS / Linux
   source .venv/bin/activate
   ```

3. Install dependencies scraper:

   ```bash
   pip install -r requirements-scraper.txt
   ```

4. Install browser Chromium untuk Playwright:

   ```bash
   playwright install chromium
   ```

5. Salin template environment (opsional) dan sesuaikan bila perlu:

   ```bash
   copy .env.example .env   # Windows
   cp .env.example .env     # macOS / Linux
   ```

## Autentikasi Threads (sekali saja)

Halaman Threads membatasi akses tanpa login, jadi scraper memakai **persistent
browser profile**: sesi login disimpan di `.playwright-profile/`.

1. Login manual pada run pertama (jendela browser akan terbuka):

   ```bash
   python -m scraper.auth
   ```

   Login di jendela tersebut, lalu kembali ke terminal. Sesi tersimpan otomatis.

2. Cek apakah sesi masih aktif (tanpa membuka jendela):

   ```bash
   python -m scraper.auth --check
   ```

   - Exit code `0` → sesi aktif, scraper siap dijalankan.
   - Exit code `1` → belum login / sesi expired; jalankan langkah 1 lagi.

Sesi hanya perlu diperbarui bila expired atau setelah logout. Folder profil
dapat diganti lewat `--profile-dir` atau env `THREADS_PROFILE_DIR`.

> Catatan teknis: Chromium tidak menyimpan cookie "session" (tanpa expiry) ke
> folder profil. `scraper/auth.py` memberi masa berlaku pada cookie sesi
> Threads/Instagram sebelum browser ditutup agar sesi benar-benar bertahan
> antar run. Nilai cookie tidak diubah.

Dari kode Python, gunakan context manager berikut agar sesi dijamin aktif:

```python
from scraper.auth import authenticated_context

with authenticated_context(headless=True) as (context, page):
    # page siap dipakai untuk scraping
    ...
```

## Scraping Post & Balasan (multi-kata kunci)

1. Atur daftar kata kunci/sinonim di `scraper/config.py` (`KEYWORDS`) **atau**
   lewat `.env`:

   ```dotenv
   THREADS_KEYWORDS="bbm bersubsidi, subsidi bbm, bahan bakar murah"
   THREADS_TARGET_POSTS=150
   THREADS_MIN_DELAY=2.0
   THREADS_MAX_DELAY=5.0
   THREADS_REPLIES_PER_POST=15
   ```

2. Jalankan scraper (sesi login harus sudah aktif):

   ```bash
   python -m scraper.threads_scraper --headless
   ```

   Tanpa `--headless`, jendela browser tetap terbuka sehingga login manual
   pertama bisa langsung dilakukan.

   Opsi yang sering dipakai:

   | Opsi | Keterangan |
   | --- | --- |
   | `--keywords "a, b"` | Menimpa daftar kata kunci dari config/env. |
   | `--target 250` | Target jumlah post unik untuk seluruh sesi. |
   | `--max-scrolls 40` | Batas scroll per kata kunci. |
   | `--replies-per-post 15` | Balasan per post (10–20 disarankan; `0` = tanpa balasan). |
   | `--max-reply-scrolls 6` | Batas scroll saat memuat balasan satu thread. |
   | `--no-replies` | Hanya post utama, tanpa membuka thread. |
   | `--serp-type recent` | Memakai tab "Recent" (default: `default`). |
   | `--output data/hasil` | Path dasar dataset → `data/hasil.csv` + `data/hasil.jsonl`. |
   | `--no-save` | Jalankan tanpa menyimpan file. |
   | `--verbose` | Tampilkan log setiap ronde scroll. |

3. Hasil disimpan ke **dua file** di `data/` (default
   `threads_dataset_<waktu>.csv` dan `.jsonl`) dengan skema kolom yang sama:

   `keyword`, `post_id`, `parent_id`, `doc_type` (`post`/`reply`), `author`,
   `timestamp`, `text`, `likes`, `replies_count`, `url`.

   Baris post utama memiliki `parent_id` kosong; setiap balasan memiliki
   `parent_id` = `post_id` post utamanya.

Hasil semua kata kunci digabung dan dideduplikasi berdasarkan `post_id`.
Auto-scroll memakai jarak & jeda acak (`THREADS_MIN_DELAY` s.d.
`THREADS_MAX_DELAY`) dan berhenti saat target tercapai, batas scroll habis, atau
beberapa ronde berturut-turut tanpa post baru. Setiap thread dibuka satu per
satu untuk mengambil balasan, juga dengan jeda acak.

> Angka `likes`/`replies_count` bersifat *best-effort* karena dibaca dari ikon
> tombol aksi Threads yang dapat berubah; nilainya `null` bila tidak dirender.

## Analisis Topik di Google Colab

Notebook `notebooks/threads_bertopic_analysis.ipynb` mengelompokkan opini publik
menjadi topik dengan **BERTopic** + embedding **BAAI/bge-m3** di GPU T4.

1. Buka notebook di Colab (upload file, atau buka langsung dari repo).
2. **Runtime → Change runtime type → T4 GPU**.
3. Upload dataset hasil scraper (`threads_dataset_*.csv` / `.jsonl`) ke
   `/content` lewat panel Files. Jika tidak ada, notebook akan meminta upload.
4. **Runtime → Run all**.

Yang dilakukan notebook:

- Filter teks < 4 kata, duplikat persis, dan spam link.
- Pembersihan ringan untuk embedding (konteks kalimat dipertahankan) +
  normalisasi slang & stopword campuran ID+EN untuk c-TF-IDF.
- UMAP + HDBSCAN dengan beberapa konfigurasi; dipilih rasio outlier terendah
  (target ≤ 30%), lalu `reduce_outliers`.
- Representasi kata kunci: c-TF-IDF + `KeyBERTInspired` +
  `MaximalMarginalRelevance`.
- Bag-of-Words ringan dari teks ternormalisasi: 50 kata global teratas, 10 kata
  per topik, bar chart HTML, dan word cloud (global + per topik).
- Label sentimen lokal (`cardiffnlp/twitter-xlm-roberta-base-sentiment`) untuk
  Positive/Neutral/Negative beserta skor keyakinan.
- Export ke `/content/outputs/`: `topics_info.csv`, `topic_summary.csv/.xlsx`
  (ringkasan topik + distribusi sentimen + representative posts),
  `posts_labeled.csv/.xlsx/.jsonl`, `threads_labeled_topics.csv/.jsonl`,
  `bow_global_terms.csv`, `bow_topic_terms.csv`, `bow_terms_per_topic.html`,
  word cloud PNG, dan HTML visualisasi (barchart, intertopic map, heatmap,
  sentiment per topik), lalu diunduh sebagai `threads_analysis_outputs.zip`.

> Instalasi dependensi ±3–5 menit pada run pertama. Embedding di-cache sehingga
> rerun tanpa perubahan data lebih cepat. Tanpa GPU tetap bisa jalan (lebih lambat).

## Cara Pakai (ringkas)

> Detail alur end-to-end akan dilengkapi pada issue dokumentasi.

1. Selesaikan autentikasi (lihat bagian di atas).
2. Atur daftar kata kunci pada `scraper/config.py` atau `.env`.
3. Jalankan `python -m scraper.threads_scraper --headless` hingga dataset
   tersimpan di `data/`.
4. Upload dataset ke Google Colab dan jalankan
   `notebooks/threads_bertopic_analysis.ipynb`.

## Menjalankan Tes

Tes tidak memerlukan login maupun jaringan (memakai fixture HTML lokal):

```bash
python -m unittest discover -s tests -v
```

## Keamanan

- **Jangan pernah** meng-commit `.env`, `.playwright-profile/`, atau isi `data/`.
  Ketiganya sudah dikecualikan di `.gitignore`.
- Tidak ada password/kredensial yang di-hardcode di dalam kode.

## Status Pengembangan

| Issue | Status |
| --- | --- |
| #1 Setup struktur project, dependencies & `.gitignore` | ✅ Selesai |
| #2 Autentikasi persistent browser session | ✅ Selesai |
| #3 Keyword search multi-keyword & rate-limit | ✅ Selesai |
| #4 Ekstraksi top replies & export dataset | ✅ Selesai |
| #5 Notebook Colab BERTopic | ✅ Selesai |
| #6 Dokumentasi end-to-end & troubleshooting | ⬜ Belum |
| #7 Sentimen lokal & paket output lengkap | ✅ Selesai |
