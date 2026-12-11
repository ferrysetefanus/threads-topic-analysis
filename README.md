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

## Alur End-to-End (dari nol sampai laporan)

Ikuti urutan ini untuk satu isu/topik. Detail tiap langkah ada di bagian
sebelumnya (Instalasi, Autentikasi, Scraping, Analisis di Colab); bagian ini
merangkumnya sebagai satu checklist beserta hasil yang diharapkan.

1. **Siapkan lingkungan lokal.** Python 3.10+, clone repo, aktifkan venv,
   `pip install -r requirements-scraper.txt`, lalu
   `playwright install chromium` (bagian Instalasi). Selesai bila perintah
   tidak error.
2. **Login Threads sekali.** Jalankan `python -m scraper.auth`, login manual di
   jendela browser yang terbuka, lalu pastikan
   `python -m scraper.auth --check` keluar dengan exit code `0`. Sesi tersimpan
   di `.playwright-profile/` dan dipakai ulang pada run berikutnya.
3. **Tentukan kata kunci.** Isi `KEYWORDS` di `scraper/config.py` **atau**
   `.env` (`THREADS_KEYWORDS="...,..."`): satu isu utama beserta sinonim/frasa
   yang wajar dicari publik. Sesuaikan juga `THREADS_TARGET_POSTS` (jumlah post
   unik, default 150) dan jeda (`THREADS_MIN_DELAY`/`THREADS_MAX_DELAY`,
   default 2–5 detik) bila perlu.
4. **Jalankan scraper.** `python -m scraper.threads_scraper --headless`
   (hapus `--headless` pada run pertama agar bisa memantau browser). Hasil
   diharapkan berupa pasangan `data/threads_dataset_<nama>.csv` dan `.jsonl`
   dengan kolom `keyword`, `post_id`, `parent_id`, `doc_type` (`post`/`reply`),
   `author`, `timestamp`, `text`, `likes`, `replies_count`, `url`. Periksa
   cepat: buka file `.jsonl` dan pastikan `doc_type` berisi campuran post dan
   reply, bukan file kosong. Opsi CLI lain (`--target`, `--replies-per-post`,
   `--serp-type`, dsb.) ada di tabel bagian Scraping.
5. **Siapkan Colab.** Buka `notebooks/threads_bertopic_analysis.ipynb` di
   Colab, pilih **Runtime → Change runtime type → T4 GPU**, lalu upload dataset
   langkah 4 ke `/content` (panel Files), atau abaikan dan biarkan notebook
   meminta upload. Upload pasangan CSV+JSONL dari satu kali scraping tidak
   masalah — notebook menggabungkannya lalu mendeduplikasi berdasarkan
   `post_id`. Sebaliknya, file dari **dua tema berbeda** yang sama-sama ada di
   `/content` akan dianalisis sebagai satu dataset gabungan; untuk laporan
   per tema, upload satu tema saja atau isi `DATA_PATH` di cell pemuatan data.
   Pada sesi Colab yang dipakai ulang, hapus/pindah file
   `threads_dataset_*` tema lama sebelum run tema baru karena file lama tetap
   ada di `/content`.
6. **Jalankan notebook: Runtime → Run all.** Cell pertama menginstal
   dependensi (±3–5 menit; bila Colab meminta restart runtime, restart lalu
   jalankan ulang mulai cell impor). Urutan berikutnya: memuat dataset →
   filter → embedding bge-m3 → UMAP/HDBSCAN + `reduce_outliers` → BoW & word
   cloud → sentimen lokal (model ±1 GB diunduh pada run pertama) → export.
   Selesai bila `threads_analysis_outputs.zip` terunduh otomatis.
7. **Periksa zip hasil.** Simpan zip di komputer lokal dan ekstrak. Pemeriksaan
   awal: total dokumen tercetak notebook (`Tersisa ... dokumen`), rasio
   outlier yang dipilih (target ≤ 30%), dan jumlah topik. Buka
   `topic_summary.xlsx` lebih dulu untuk membaca hasil utama (panduan di bawah).
8. **Tulis laporan dari output.** Gunakan `topic_summary` + visualisasi HTML
   untuk narasi temuan, dan `posts_labeled` untuk contoh kutipan per topik.
   File hasil (`data/`, zip, folder outputs) **tidak di-commit** — ketiganya
   memang dikecualikan `.gitignore` (lihat Keamanan).

Untuk isu berikutnya, ulangi dari langkah 3 dengan kata kunci baru; langkah
1–2 hanya perlu diulang bila environment/sesi login berubah.

## Cara Membaca Output

Mulai dari **`topic_summary.csv` / `.xlsx`** — itu ringkasan utama per topik.
File lain di dalam `threads_analysis_outputs.zip` adalah data pendukungnya:

| File | Isi | Cara membaca |
| --- | --- | --- |
| `topic_summary.csv/.xlsx` | Satu baris per topik: Topic ID, label otomatis, jumlah dokumen, kata kunci utama, persentase Positive/Neutral/Negative, dan 3–5 representative posts. Sheet Excel: *Ringkasan Topik* dan matriks hitungan *Distribusi Sentimen* (topik × sentimen). | Urutkan berdasarkan *Jumlah Dokumen* menurun. Baca label **bersama** kata kunci dan representative posts — label otomatis (mis. `0_000_500_harga_kg`) bisa kikuk karena tersusun dari kata teratas c-TF-IDF, sedangkan contoh post-lah yang menunjukkan makna sebenarnya. Topik dengan dokumen sedikit (mis. < 20) perlakukan sebagai petunjuk lemah, jangan jadikan kesimpulan utama. |
| `threads_labeled_topics.csv/.jsonl` | Snapshot dokumen berlabel topik **sebelum** sentimen: `doc_id`, `parent_id` (reply menunjuk post induknya), `topic`, `topic_label`, `topic_probability`, `topic_keywords`, metadata, `text`. | Gunakan untuk menelusuri isi per topik dan merangkai thread (post + reply-nya lewat `parent_id`). Untuk analisis final pakai `posts_labeled` yang sudah berisi sentimen. |
| `posts_labeled.csv/.xlsx/.jsonl` | Sama seperti di atas **ditambah** `sentiment` dan `sentiment_score` per dokumen. | File induk untuk semua telaah lanjutan. `topic_probability` adalah cosine similarity embedding dokumen vs topiknya (0–1; makin tinggi makin dekat — saring nilainya yang tertinggi untuk contoh paling representatif). `sentiment_score` adalah probabilitas softmax model, **bukan** persentase yang terkalibrasi; skor < 0,5 berarti model kurang yakin, jadi jangan over-interpretasi label dokumen semacam itu. |
| `topics_info.csv` | Informasi mentah BERTopic per topik: `Count`, `Name`, `Representation` (c-TF-IDF), `KeyBERT`, `MMR`, `Representative_Docs`, `Keywords`. | Referensi teknis untuk memvalidasi kata kunci topik dari beberapa sudut representasi. |
| `bow_global_terms.csv` | 50 kata teratas seluruh korpus beserta frekuensinya, dari teks ternormalisasi (slang dinormalisasi, stopword ID+EN dibuang). | Gambaran cepat kosakata dominan. Kata sangat umum akan muncul di sini maupun di banyak topik — ini frekuensi, bukan ciri khas. |
| `bow_topic_terms.csv` / `bow_terms_per_topic.html` | 10 kata teratas **per topik** berdasarkan frekuensi BoW. | Pembanding silang terhadap kata kunci c-TF-IDF di `topic_summary`: jika keduanya sepakat, label topik lebih dapat dipercaya. |
| `wordcloud_global.png`, `wordcloud_topic_<id>.png` | Word cloud global dan per topik terbesar; ukuran kata ∝ frekuensi BoW. Topik outlier (`-1`) tidak divisualisasikan. | Presentasi cepat; warna hanya dekoratif. Jangan menyimpulkan topik hanya dari word cloud. |
| `barchart_topik.html` | Bar chart 8 kata teratas untuk 15 topik terbesar (skor representasi BERTopic). | Melihat kata pembeda antar-topik. |
| `intertopic_distance.html` | Peta 2D (UMAP) posisi centroid tiap topik; ukuran gelembung ∝ jumlah dokumen. | Gelembung yang berdekatan cenderung bertema mirip; yang berjauhan lebih berbeda. Jarak bersifat kualitatif, bukan makna semantik eksak. |
| `heatmap_topik.html` | Matriks jarak antar 20 topik terbesar. | Mengidentifikasi pasangan topik yang paling berdekatan/berpotensi digabung dalam pembahasan naratif. |
| `sentiment_per_topic.html` | Stacked bar persentase sentimen untuk 15 topik terbesar. | Membandingkan nada (positif/netral/negatif) antar-topik besar secara visual. |
| `sentiment_overall.html` | Donut distribusi sentimen keseluruhan. | Angka utama untuk laporan: proporsi Positive/Neutral/Negative seluruh dokumen. |

Alur baca yang disarankan: (1) `sentiment_overall` + `bow_global_terms` untuk
gambaran umum, (2) `topic_summary` urut dokumen terbanyak — label, kata kunci,
representative posts, lalu % sentimennya, (3) validasi kata khas lewat
`bow_topic_terms`/word cloud per topik, (4) turun ke `posts_labeled` untuk
kutipan dan pemeriksaan manual, terutama bila sentimen terasa keliru untuk
slang/sarkasme.

### Contoh hasil run nyata (10–11 Des 2026)

Run Colab pertama terhadap dataset gabungan `gula` + `stok gula` menghasilkan
1.341 dokumen pasca-filter (259 post, 1.082 reply) dalam **33 topik dengan
outlier 0%**. Sentimen keseluruhan: Neutral 50,9%, Negative 35,4%, Positive
13,7%. Topik terbesarnya sejalan dengan isi percakapan: harga gula per kg
(T0, 178 dokumen, dominan netral), stok kosong di Alfamart/Indomaret (T1, 102
dokumen, 64,7% negatif), gula pasir (T2), kopi/susu/stevia (T3, relatif
positif), dan gula langka (T8, 59,0% negatif); kata global teratasnya `gula`,
`kak`, `beli`, `stok`, `kosong`, `harga`. Beberapa topik kecil melenceng dari
tema (mis. macet, olahraga) — sesuai harapan karena balasan thread dapat
melebar dari topik pencarian awal. Angka ini contoh cara membaca, bukan target
yang harus sama pada run lain (data, kata kunci, dan versi library memengaruhi
hasil).

## Troubleshooting

### Sesi login expired

Gejala: `python -m scraper.auth --check` keluar dengan exit code `1`, atau
scraper berjalan tetapi tidak menemukan hasil. Solusi: jalankan
`python -m scraper.auth` lagi, login manual di jendela browser yang terbuka,
lalu ulangi `--check` sampai exit code `0` sebelum scraping. Jangan menghapus
`.playwright-profile/` kecuali profil rusak; sesi memang dirancang bertahan
antar-run (detail teknis cookie ada di bagian Autentikasi).

### Terkena rate-limit / CAPTCHA / hasil kosong mendadak

Threads dapat membatasi pencarian yang terlalu cepat. Hentikan run, tunggu
beberapa menit sampai beberapa jam, lalu:

- naikkan jeda acak, mis. `THREADS_MIN_DELAY=3` dan `THREADS_MAX_DELAY=8`;
- kecilkan beban per run: `--target` lebih kecil, `--max-scrolls` lebih kecil,
  `--replies-per-post` di kisaran bawah yang disarankan (10);
- jalankan tanpa `--headless` untuk melihat halaman secara langsung —
  selesaikan tantangan apa pun secara manual di browser, jangan dijalankan
  otomatis;
- jangan menjalankan dua sesi scraper akun yang sama secara bersamaan.

### Dataset kosong atau terasa terlalu sedikit

Periksa berurutan: kata kunci tidak kosong dan tidak terlalu spesifik (tambah
sinonim di `KEYWORDS`/`.env`), target dan batas scroll belum habis terlalu
cepat, sesi login aktif (poin di atas), dan path output yang dimaksud benar.
Ingat `THREADS_TARGET_POSTS` menghitung **post unik**; total baris dataset
biasanya jauh lebih besar karena balasan ikut disimpan (kecuali
`--no-replies`).

### Notebook tidak menemukan dataset, atau tema ikut tercampur

Cell pemuatan mencari pola `threads_dataset_*.csv/.jsonl` (lalu `*.csv`
lainnya) di `DATA_DIR` (default `/content`), menggabungkannya, lalu
mendeduplikasi berdasarkan `post_id`. Bila notebook meminta upload, berarti
tidak ada file yang cocok di `/content`. Bila hasil terasa mencampur dua tema,
file tema lain masih tertinggal di `/content` — pindahkan/hapus file itu, atau
isi `DATA_PATH` dengan path satu file dataset yang diinginkan. Temuan
`Tersisa ... dokumen` jauh lebih kecil dari total baris CSV berarti banyak
teks terfilter (< 4 kata, duplikat, atau spam link); itu perilaku yang
diharapkan, bukan kehilangan data diam-diam.

### Outlier (-1) terlalu besar, atau topik terlalu banyak/terlalu sedikit

Parameter kuncinya `min_cluster_size` (dan pasangannya `min_samples`) pada
daftar `candidates` di cell HDBSCAN notebook — secara default dicoba
`(15, 5)`, `(10, 3)`, `(8, 2)` dan dipilih rasio outlier terkecil (target
≤ 30%), lalu `reduce_outliers` diterapkan. Aturannya:

- **Outlier masih > 30%**: turunkan `min_cluster_size` (mis. tambah kandidat
  `(5, 2)`), dan/atau tambah data. Cluster yang lebih kecil lebih mudah
  terbentuk sehingga lebih sedikit dokumen yang terbuang sebagai outlier.
- **Terlalu banyak topik kecil yang pecah** (banyak topik berisi belasan
  dokumen): naikkan `min_cluster_size` kandidat (mis. mulai dari `(25, 10)`
  untuk korpus ribuan dokumen) agar tema tergabung menjadi topik yang lebih
  besar dan stabil.
- **Topik terlalu sedikit/gabungan kasar**: turunkan `min_cluster_size`.
- Untuk korpus sangat kecil, UMAP (`n_neighbors=15`) juga bisa gagal karena
  jumlah sampel — kecilkan `n_neighbors` di `build_topic_model` bersamaan
  dengan `min_cluster_size` bila notebook melaporkan error semacam itu.

### Error Protobuf / TikToken saat memuat tokenizer sentimen

Gejala (pernah terjadi pada run Colab dengan transformers 5.24.1):

```text
Detected incompatible Protobuf Gencode/Runtime versions ... gencode 7.36.1 runtime 6.33.6
Falling back to TikToken extractor
ValueError: Error parsing line b'\x0e' in .../sentencepiece.bpe.model
```

Penyebabnya runtime Protobuf bawaan image Colab lebih tua daripada gencode
yang dipakai `sentencepiece` terbaru, sedangkan model
`cardiffnlp/twitter-xlm-roberta-base-sentiment` tidak menyediakan
`tokenizer.json` sehingga tokenizer-nya harus diekstrak dari
`sentencepiece.bpe.model`. Notebook saat ini sudah memasang pin
`protobuf>=7.36.1` di cell `%pip` (dan `requirements-colab.txt`); bila Anda
memakai salinan notebook lama atau sesi yang terlanjur berjalan, perbaiki
dengan `pip install -q -U protobuf` lalu uji tokenizer di proses Python
terpisah (`!python3 -c "from transformers import AutoTokenizer; ..."`) atau
restart runtime dan ulangi dari cell impor. Warning pip
"`ydf ... requires protobuf<7`" setelah upgrade boleh diabaikan — paket itu
tidak dipakai notebook. Bila error ini muncul di tengah sesi yang BERTopic-nya
sudah selesai, inference sentimen dapat dijalankan lewat subprocess Python
baru (yang membaca Protobuf ter-upgrade) untuk menulis file cache
`sentiment_predictions_<signature>.jsonl` ke folder outputs; menjalankan ulang
cell sentimen sesudahnya akan memakai cache tersebut tanpa membuat ulang
pipeline.

### GPU tidak terdeteksi atau install meminta restart

Pastikan **Runtime → Change runtime type → T4 GPU** sebelum Run all; cell
persiapan mencetak `Device: cuda` bila GPU tersedia. Tanpa GPU notebook tetap
jalan di CPU tetapi jauh lebih lambat. Bila cell `%pip` meminta restart
runtime, restart lalu jalankan ulang mulai cell impor — bukan mengulang
seluruh notebook dari instalasi pertama bila dependensi sudah terunduh.

### Sentimen terasa keliru untuk sebagian teks

Model sentimen lokal dapat keliru pada slang, sarkasme, dan teks sangat
pendek. Periksa kolom `sentiment_score` di `posts_labeled`: proporsi dokumen
berskor < 0,5 adalah indikator seberapa besar keraguan model pada run Anda.
Untuk klaim laporan, validasi representative posts secara manual dan hindari
menyimpulkan dari topik kecil yang sentimennya ekstrem.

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
| #6 Dokumentasi end-to-end & troubleshooting | ✅ Selesai |
| #7 Sentimen lokal & paket output lengkap | ✅ Selesai |
