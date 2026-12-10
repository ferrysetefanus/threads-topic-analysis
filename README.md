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
│   └── auth.py               # Sesi login persisten (login manual sekali)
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

## Cara Pakai (ringkas)

> Detail alur end-to-end akan dilengkapi pada issue dokumentasi.

1. Selesaikan autentikasi (lihat bagian di atas).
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
| #2 Autentikasi persistent browser session | ✅ Selesai |
| #3 Keyword search multi-keyword & rate-limit | ⬜ Belum |
| #4 Ekstraksi top replies & export dataset | ⬜ Belum |
| #5 Notebook Colab BERTopic | ⬜ Belum |
| #6 Dokumentasi end-to-end & troubleshooting | ⬜ Belum |
| #7 Sentimen lokal & paket output lengkap | ⬜ Belum |
