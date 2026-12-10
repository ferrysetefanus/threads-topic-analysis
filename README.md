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
│   └── __init__.py
├── notebooks/                # Notebook analisis untuk Google Colab
│   └── .gitkeep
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

## Cara Pakai (ringkas)

> Detail alur end-to-end akan dilengkapi pada issue dokumentasi.

1. Jalankan scraper sekali untuk login manual ke Threads; sesi disimpan di
   `.playwright-profile/` sehingga run berikutnya tidak perlu login ulang.
2. Atur daftar kata kunci pada `scraper/config.py`.
3. Jalankan scraper hingga dataset tersimpan di `data/`.
4. Upload dataset ke Google Colab dan jalankan notebook di `notebooks/`.

## Keamanan

- **Jangan pernah** meng-commit `.env`, `.playwright-profile/`, atau isi `data/`.
  Ketiganya sudah dikecualikan di `.gitignore`.
- Tidak ada password/kredensial yang di-hardcode di dalam kode.

## Status Pengembangan

| Issue | Status |
| --- | --- |
| #1 Setup struktur project, dependencies & `.gitignore` | ✅ Selesai |
| #2 Autentikasi persistent browser session | ⬜ Belum |
| #3 Keyword search multi-keyword & rate-limit | ⬜ Belum |
| #4 Ekstraksi top replies & export dataset | ⬜ Belum |
| #5 Notebook Colab BERTopic | ⬜ Belum |
| #6 Dokumentasi end-to-end & troubleshooting | ⬜ Belum |
| #7 Sentimen lokal & paket output lengkap | ⬜ Belum |
