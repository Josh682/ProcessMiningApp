# Process Mining Studio (Tahap 1 & Tahap 2 · PM4Py)

Aplikasi desktop *general-purpose* berbasis Python, **PM4Py**, Pandas, dan PySide6 untuk analitik event log XES, **Process Discovery** (*Alpha Miner* & *Inductive Miner*), visualisasi interaktif **Petri Net**, pemeriksaan **Correctness (Soundness)**, serta evaluasi **4 Dimensi Kualitas Model** (*Fitness, Precision, Generalization, Simplicity*).

Aplikasi ini melanjutkan dan menggeneralisasi aplikasi **Tahap 1 (BPIC17 Event Log Analyzer)** sehingga seluruh fitur analitik Bab 11 (`11.7 A–E`, `11.15`, `11.18`, `11.22`), **Case Explorer**, dan **Filter Builder (Disco)** tetap berfungsi penuh sekaligus mendukung berkas event log XES umum seperti **Sepsis Cases — Event Log (Exercise 11.10)**.

---

## 1. Fitur Utama & Keunggulan

* **General-Purpose XES Support (F08):** Mendukung berkas `.xes` maupun `.xes.gz` umum (seperti *BPIC17* dan *Sepsis Cases*) dengan tampilan ringkasan log, jumlah aktivitas unik, pemetaan atribut kunci (`case:concept:name`, `concept:name`, `time:timestamp`), atribut terdeteksi, serta peringatan kompatibilitas.
* **Process Discovery Terintegrasi (F09):** Menjalankan **Alpha Miner (Default)** dan **Inductive Miner (Baseline `noise_threshold = 0.0`)** melalui PM4Py dari GUI pada event log dan urutan event yang identik, lengkap dengan pencatatan versi PM4Py, parameter, scope kasus/event, dan waktu discovery murni.
* **Visualisasi Petri Net Interaktif (F10):** Menampilkan place, transition (termasuk *silent transition* $\tau$), arc, dan *initial/final marking* dengan kontrol **Zoom In/Out, Fit, Reset 100%, Pan**, serta ekspor atomik **PNG** dan **SVG** (menggunakan PM4Py + Graphviz `dot`, dilengkapi *Built-in SVG Fallback* bila `dot` belum terpasang).
* **Correctness · Soundness (F11):** Memanggil `pm4py.check_soundness(net, im, fm)`, mengekstrak pasangan tuple `(bool, diagnostics)` secara akurat menjadi status `Sound`, `Not Sound`, atau `N/A`, serta melindungi GUI dengan *timeout guard* subprocess.
* **4 Dimensi Kualitas Model (F12):** Menghitung **Fitness** (`fitness_token_based_replay` $\rightarrow$ `log_fitness`), **Precision** (`precision_token_based_replay`), **Generalization** (`generalization_tbr`), dan **Simplicity** (`simplicity_petri_net`) dengan parameter default PM4Py. Kegagalan per metrik diisolasi sebagai `N/A` beserta penyebabnya—tidak pernah diganti nilai `0` dan hasil model sebelumnya selalu dibersihkan.
* **Fitur Tahap 1 Terjaga:** *Exercise 11.7 A–E, 11.15, 11.18, 11.22*, *Case Explorer* dengan sorotan `[EVIDENCE]`, *Filter Builder ala Disco* (dinamis untuk semua atribut log), *Reset / Re-run All*, ekspor CSV atomik, dan CLI verification.
* **Zero Hard-Coding & Strict Two-Layer Architecture:** `core/` murni Python (nol import `PySide6`); `ui/` menggunakan PySide6 dengan `QThread` background workers agar antarmuka tetap responsif.

---

## 2. Persyaratan Sistem & Instalasi

### Persyaratan
* Python 3.10, 3.11, atau 3.12 (64-bit)
* RAM minimum: 4 GB (disarankan 8 GB untuk memuat dataset besar seperti BPIC17)
* Sistem Operasi: macOS, Linux, atau Windows
* *(Disarankan)* Binary sistem **Graphviz** (`dot`) agar PM4Py merender diagram Petri net secara penuh (tersedia fallback SVG bawaan jika `dot` tidak terpasang)

### Langkah Instalasi

1. **Clone atau buka repositori:**
   ```bash
   cd /path/to/bpic17-analyzer
   ```

2. **Buat dan aktifkan virtual environment:**
   * Di macOS / Linux:
     ```bash
     python3 -m venv .venv
     source .venv/bin/activate
     ```
   * Di Windows (Command Prompt / PowerShell):
     ```cmd
     python -m venv .venv
     .venv\Scripts\activate
     ```

3. **Install dependensi:**
   ```bash
   pip install --upgrade pip
   pip install -r requirements.txt
   ```

---

## 3. Cara Menjalankan Aplikasi Desktop (GUI)

Jalankan perintah berikut dari terminal:

```bash
python main.py
```

### Panduan Alur Kerja GUI (Tahap 1 & Tahap 2):
1. **Import XES (F08):** Klik **Import XES** dan pilih berkas `.xes` / `.xes.gz` (misalnya `Sepsis Cases - Event Log.xes.gz` atau `BPI Challenge 2017.xes.gz`).
2. **Overview & Status Log:** Tinjau jumlah case, event, aktivitas unik, rentang waktu UTC, pemetaan atribut kunci (`case:concept:name`, `concept:name`, `time:timestamp`), atribut terdeteksi, serta distribusi aktivitas dan tabel kasus.
3. **Process Discovery & Quality (F09–F12):** Buka tab **(2) Discovery & Quality**:
   * Pilih **Alpha Miner (Default)** atau **Inductive Miner (`noise_threshold = 0.00`)**.
   * Klik **Run Discovery** untuk menghasilkan Petri net dan menampilkannya dengan kontrol Zoom/Fit serta **Export PNG / SVG**.
   * Klik **Evaluate Soundness & Quality** untuk menjalankan `pm4py.check_soundness` dan keempat metrik kualitas PM4Py (Fitness, Precision, Generalization, Simplicity).
   * Gunakan **Export Report JSON** bila perlu menyimpan konfigurasi eksperimen dan hasil metrik.
4. **Fitur Tahap 1 (BPIC17 & Eksplorasi Umum):** Gunakan **(3) Case Explorer**, **(4) Filter Builder (Disco)**, atau tombol **Run Analysis** untuk meninjau Exercise `11.7 A–E`, `11.15`, `11.18`, `11.22`, dan **Export Summary CSV**.

---

## 4. Cara Menjalankan CLI Verification Tool (Disco Benchmark)

Untuk keperluan verifikasi cepat, benchmarking headless, atau pencocokan hasil terhadap *Fluxicon Disco*, gunakan utilitas CLI `main_cli.py`:

```bash
# Menjalankan verifikasi analitis lengkap terhadap file XES
python main_cli.py /path/to/BPI_Challenge_2017.xes.gz

# Menampilkan 10 sampel Case ID per soal untuk dicocokkan di Disco
python main_cli.py /path/to/BPI_Challenge_2017.xes.gz --samples 10

# Mengeksekusi analisis sekaligus mengekspor seluruh CSV ke folder output
python main_cli.py /path/to/BPI_Challenge_2017.xes.gz --export-dir ./exports

# Melihat opsi bantuan CLI
python main_cli.py --help
```

Output CLI mencakup:
* Log Overview & Frekuensi Aktivitas Teratas.
* Tabel Ringkasan Jawaban 8 Soal Bab 11 (Matched Cases, Denominator, Persentase, Mean Cycle Time).
* Sampel Case ID per soal (lengkap dengan metrik durasi dan event) untuk verifikasi silang cepat pada filter *Fluxicon Disco*.

---

## 5. Menjalankan Pengujian Otomatis & Verifikasi Mutu

Proyek ini menerapkan standar mutu ketat dengan 100% test passing dan static analysis tanpa celah:

```bash
# 1. Menjalankan seluruh unit & integration test (58 test)
pytest -v

# 2. Pemeriksaan tipe data statis ketat (Strict Mypy)
python -m mypy core ui tests

# 3. Pemeriksaan standar kode dan linter (Ruff)
python -m ruff check core ui tests
```

---

## 6. Struktur Direktori Proyek

```text
Datmin/
├── README.md                           # Dokumentasi teknis & panduan penggunaan
├── requirements.txt                    # Daftar dependensi Python (pm4py, PySide6, graphviz, dll.)
├── pyproject.toml                      # Konfigurasi pytest, ruff, dan mypy
├── main.py                             # Entry point aplikasi GUI desktop (PySide6)
├── main_cli.py                         # Utilitas CLI headless untuk verifikasi Tahap 1
├── core/                               # Pure Domain Engine (Zero PySide6 imports!)
│   ├── __init__.py
│   ├── models.py                       # Kontrak data Tahap 1 & Tahap 2 + taksonomi error
│   ├── loader.py                       # F01: Pembacaan XES/XES.GZ via PM4Py & _orig_idx
│   ├── metrics.py                      # F02/F08: CaseSummary, ActivityFreq, LogOverview
│   ├── analyzers.py                    # F03–F06: Kalkulasi Bab 11 (11.7, 11.15, 11.18, 11.22)
│   ├── filters.py                      # Mesin filter bertumpuk ala Fluxicon Disco
│   ├── discovery.py                    # F09: Process Discovery (Alpha & Inductive Miner)
│   ├── petri_net_renderer.py           # F10: Renderer SVG/PNG (PM4Py Graphviz + Fallback)
│   ├── evaluator.py                    # F11–F12: Soundness & 4 Dimensi Kualitas PM4Py
│   ├── _soundness_subprocess.py        # Subprocess isolasi untuk timeout check_soundness
│   └── exporter.py                     # Ekspor atomik CSV & Discovery JSON Report
├── ui/                                 # Lapisan Antarmuka & Konkurensi PySide6
│   ├── __init__.py
│   ├── main_window.py                  # MainWindow, Sidebar, State Machine, About
│   ├── workers.py                      # QThread workers (Import, Analysis, Discovery, Eval)
│   ├── table_models.py                 # PandasTableModel virtualized
│   ├── theme.py                        # High-contrast light theme
│   ├── dialogs/
│   │   └── filter_dialog.py            # Dialog konfigurasi 5 jenis filter Disco
│   ├── widgets/
│   │   └── petri_net_viewer.py         # F10: Canvas zoom/pan/fit & export PNG/SVG
│   └── pages/
│       ├── overview_page.py            # F08: Status log, atribut kunci & tabel eksplorasi
│       ├── discovery_page.py           # F09–F12: Panel discovery, Petri net & evaluasi
│       ├── case_explorer_page.py       # Audit kronologis kasus & sorotan [EVIDENCE]
│       ├── filter_page.py              # Filter Builder interaktif
│       ├── ex11_7_page.py              # Tahap 1: Exercise 11.7 (A–E)
│       ├── ex11_15_18_page.py          # Tahap 1: Exercise 11.15 & 11.18
│       └── ex11_22_page.py             # Tahap 1: Exercise 11.22
├── docs/
│   └── REVISI_TAHAP_1.md               # Catatan revisi Tahap 1 & generalisasi
└── tests/                              # Suite Pengujian Otomatis
    ├── conftest.py
    ├── test_stage1_loader_metrics.py
    ├── test_analyzers.py
    ├── test_filters.py
    ├── test_stage3_ui.py
    ├── test_stage4_exporter.py
    ├── test_stage5_cli.py
    ├── test_theme.py
    ├── test_discovery_and_eval.py      # Uji F09–F12 domain logic & soundness
    └── test_discovery_ui.py            # Uji F08–F12 GUI, zoom/export & anti-stale state
```

---

## 7. Prinsip Invarian Sistem (*System Invariants*)

1. **Zero Hard-Coding:** Angka jawaban tidak pernah di-*hardcode*; seluruh hasil dihitung murni dari dataset aktif di RAM.
2. **Determinisme Urutan (`_orig_idx`):** Urutan *event* dalam satu *trace* diurutkan menggunakan *stable sort* (`mergesort`) berdasarkan `(time:timestamp, _orig_idx)` untuk menjamin hasil 100% konsisten lintas-platform.
3. **Integritas Cycle Time:** Durasi kasus (`cycle_time_days`) selalu dihitung dari selisih *timestamp* akhir dan awal pada ***trace* utuh** sebelum filter soal diterapkan.
4. **Semantik Non-Eksklusif (11.7):** Kategori 11.7 C (`contains` `O_Accepted`) dan 11.7 D (`contains` `O_Refused`) dievaluasi secara independen (satu kasus dapat masuk keduanya).
5. **Semantik Lifecycle Ketat (11.15 & 11.18):** Hanya aktivitas `W_Assess Potential Fraud` dengan `lifecycle:transition == "complete"` (dinormalisasi *lowercase*) yang dihitung. Untuk 11.18, nilai `org:resource` kosong dieliminasi dan tidak dianggap sebagai satu resource yang sama.
6. **Eventually Follows (11.22):** Pola `O_Cancelled` diikuti `O_Accepted` dievaluasi pada level *trace* terurut deterministik berdasarkan indeks $i < j$.
