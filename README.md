# Process Mining Studio

**Process Mining Studio** adalah aplikasi desktop *general-purpose* berbasis Python, **PM4Py**, Pandas, NumPy, Graphviz, dan **PySide6** untuk analisis *event log* berformat XES (`.xes` dan `.xes.gz`). Aplikasi ini dirancang untuk eksplorasi proses interaktif—mulai dari pemetaan **Directly-Follows Graph (DFG)** ala Fluxicon Disco, penyaringan sublog bertumpuk, inspeksi jejak kasus (*trace*), hingga **Process Discovery** (*Alpha Miner*, *Heuristics Miner*, dan *Inductive Miner*), verifikasi **Soundness**, evaluasi **4 Dimensi Kualitas Model**, dan **Perbandingan 3 Algoritma**.

---

## Gambaran Umum & Kemampuan Utama

* **Mendukung Event Log XES Umum:** Dapat membuka berkas `.xes` maupun `.xes.gz` dari berbagai domain proses. Saat impor, aplikasi memvalidasi kolom wajib (`case:concept:name`, `concept:name`, `time:timestamp`), mendeteksi atribut opsional (`org:resource`, `lifecycle:transition`, serta atribut kasus/event kustom lainnya), menyimpan informasi zona waktu asli *event log*, dan menjaga urutan kronologis *event* secara deterministik.
* **Proses Latar Belakang Responsif:** Impor dataset, pembuatan DFG awal, *process discovery*, dan evaluasi kualitas dijalankan di *background thread* sehingga antarmuka tetap responsif serta dilengkapi bilah status dan progres.
* **Tema Terang Kontras Tinggi:** Antarmuka menggunakan tampilan terang berkontras tinggi yang konsisten di macOS, Windows, dan Linux, sehingga tabel, grafik, dan kontrol tetap terbaca meskipun sistem operasi menggunakan *dark mode*.
* **Diagnostik Lingkungan (About):** Tombol **About** di bilah atas menampilkan informasi versi Python, PM4Py, Pandas, NumPy, PySide6, serta status deteksi Graphviz (`dot`) beserta tombol untuk menyalin informasi lingkungan.

---

## Penjelasan Fitur & Halaman Aplikasi

Setelah mengimpor berkas melalui tombol **Import XES** di header atas, seluruh menu di sidebar kiri dapat digunakan untuk mengeksplorasi dan memodelkan *event log* aktif.

### 1. Overview & Status Log

Halaman pertama menyajikan ringkasan statistik menyeluruh dan peta proses visual otomatis begitu dataset selesai dimuat:

* **6 Kartu Metrik Ringkasan:** Menampilkan *Total cases*, *Total events*, *Unique activities*, *Time range* (UTC), *Mean cycle time*, serta status ketersediaan atribut (`lifecycle:transition` dan `org:resource`).
* **Kartu Skema & Pemetaan Atribut:** Menampilkan pemetaan atribut kunci (`Case ID`, `Activity`, `Timestamp`) beserta seluruh atribut yang terdeteksi di dalam *event log*.
* **Tab Process Map (DFG):**
  * Secara otomatis membangun **Directly-Follows Graph (DFG)** bergaya Fluxicon Disco.
  * **4 Mode Metrik Peta:**
    1. *Frekuensi Absolut (Events)* — jumlah kemunculan aktivitas dan transisi antaraktivitas.
    2. *Frekuensi Kasus (Cases)* — jumlah kasus unik yang melewati aktivitas/jalur.
    3. *Performa · Rata-rata Durasi* — rata-rata waktu tunggu/transisi antaraktivitas.
    4. *Performa · Median Durasi* — nilai tengah waktu transisi antaraktivitas.
  * **Kontrol Detail (Sliders & Presets):** Slider **Activities (0–100%)** dan **Paths (0–100%)** untuk menyederhanakan atau menampilkan detail proses, dilengkapi tombol preset **Utama (0%)**, **Detail (30%)**, dan **Semua (100%)**.
  * **Arah & Visual Peta:** Pilihan orientasi **Atas → Bawah** atau **Kiri → Kanan**, penanda awal kasus (`▶`) dan akhir kasus (`■`) dengan garis putus-putus, ketebalan dan skala warna simpul/panah sesuai frekuensi atau durasi, serta kotak **Ringkasan DFG**.
  * **Kanvas Interaktif & Ekspor:** Mendukung *drag* untuk menggeser, *scroll* / *trackpad pinch* untuk zoom, tombol **Zoom In / Zoom Out / Reset 100% / Fit**, serta ekspor diagram ke **SVG** maupun **PNG**.
* **Tab Statistik Aktivitas & Daftar Kasus:**
  * Menampilkan tabel distribusi frekuensi aktivitas (terurut menurun) dan tabel ringkasan per kasus.
  * Dilengkapi kolom pencarian `Case ID` dan fitur *double-click* pada baris kasus untuk langsung membuka jejak lengkapnya di **Case Explorer**.

### 2. Process Discovery

Halaman untuk membangun model proses dalam bentuk **Petri Net** dan mengevaluasi kualitas model tunggal secara mendalam:

* **3 Algoritma Process Discovery (PM4Py):**
  1. **Alpha Miner** (konfigurasi standar PM4Py).
  2. **Inductive Miner** (dengan pengaturan *Noise Threshold*, default PM4Py `0.00`).
  3. **Heuristics Miner** (dengan pengaturan *Dependency Threshold* default `0.50`, *AND Threshold* default `0.65`, *Loop-2 Threshold* default `0.50`, serta tombol **Reset Default PM4Py**).
* **Indikator Parameter & Opsi Subset Case:** Menampilkan status apakah parameter yang dipakai merupakan default PM4Py atau kustom. Tersedia pula opsi **Subset Case** deterministik jika ingin menguji sebagian kasus dengan cakupan yang identik antaralgoritma.
* **Eksekusi Tunggal & Batch:**
  * **Run Discovery** untuk menjalankan algoritma yang sedang dipilih.
  * **Run All 3 Miners** untuk menjalankan Alpha, Heuristics, dan Inductive Miner secara berurutan pada konfigurasi log yang sama.
  * **Evaluate Soundness & Quality** untuk mengevaluasi model aktif, atau **Evaluate All Models** untuk mengevaluasi seluruh model yang telah ditemukan.
  * **Export Report JSON** untuk menyimpan metadata *discovery*, ringkasan struktur Petri net, hasil *soundness*, dan seluruh metrik evaluasi ke file `.json`.
* **Visualisasi Petri Net Interaktif:** Menampilkan *places*, *transitions*, *silent transitions* ($\tau$), *arcs*, *initial marking* (IM), dan *final marking* (FM), lengkap dengan kontrol zoom/pan/fit serta ekspor **SVG / PNG** (menggunakan Graphviz `dot`, atau *renderer SVG fallback* bawaan jika `dot` tidak tersedia).
* **Evaluasi Correctness (Soundness) & 4 Dimensi Kualitas:**
  * **Soundness:** Menggunakan `pm4py.check_soundness(net, im, fm)` di dalam *subprocess* terisolasi dengan batas waktu yang dapat diatur (**Timeout**), menghasilkan status `Sound`, `Not Sound`, atau `N/A` beserta rincian diagnostik (*dead tasks*, *uncovered places*, dan pesan diagnostik).
  * **4 Metrik Kualitas PM4Py:**
    * **Fitness** (`fitness_token_based_replay` → `log_fitness`)
    * **Precision** (`precision_token_based_replay`)
    * **Generalization** (`generalization_tbr`)
    * **Simplicity** (`simplicity_petri_net`)
  * Apabila salah satu metrik gagal atau melewati batas waktu, aplikasi menampilkan `N/A` beserta penyebabnya (tidak diganti dengan `0`).

### 3. Perbandingan 3 Algoritma

Halaman khusus untuk membandingkan model hasil **Alpha Miner**, **Heuristics Miner**, dan **Inductive Miner** secara berdampingan:

* **Tabel Perbandingan Menyeluruh:** Membandingkan *Parameter*, *Places*, *Total Transitions*, *Visible Transitions*, *Silent Transitions ($\tau$)*, *Arcs*, *Initial Marking (IM)*, *Final Marking (FM)*, *Waktu Discovery*, *Soundness*, *Fitness*, *Precision*, *Generalization*, dan *Simplicity*.
* **Banner Konsistensi Scope:** Memastikan dan memberi tahu apakah ketiga model dievaluasi pada dataset dan cakupan kasus/event yang sama.
* **Navigasi & Aksi Cepat:** Tombol untuk langsung membuka visualisasi Petri net masing-masing algoritma di halaman **Process Discovery**, tombol **Evaluate All Models**, panel keterangan status *Soundness* & metrik `N/A`, serta **Export Tabel CSV**.

### 4. Case Explorer

Halaman untuk mengaudit jejak peristiwa (*trace*) suatu kasus secara kronologis dari awal hingga akhir:

* Menampilkan tabel urutan *event* lengkap (`Step #`, `XES Row Index`, `Timestamp (UTC)`, `Activity`, `Lifecycle`, `Resource`, `Badge`) beserta ringkasan total *event*, durasi kasus (*cycle time*), waktu mulai, dan waktu selesai.
* Mendukung pencarian manual berdasarkan `Case ID` maupun penelusuran otomatis dari halaman **Overview** dan **Filter Builder**.
* Jika berasal dari penelusuran yang menandai *event* tertentu, baris terkait diberi sorotan kuning dan badge `[EVIDENCE]`, lengkap dengan tombol **Hapus Sorotan**.

### 5. Filter Builder (Disco)

Halaman penyaringan sublog bertumpuk (*Filter Stack*) bergaya Fluxicon Disco untuk mengeksplorasi segmen data tertentu dan mengekspornya kembali:

* **Manajemen Filter Stack:** Tambah filter secara berjenjang (`+ Tambah Filter Baru`), aktif/nonaktifkan filter per kartu, hapus filter tertentu, atau **Reset Semua**, disertai ringkasan retensi kasus dan *event* pada setiap langkah filter.
* **6 Tipe Filter (masing-masing mendukung mode *Keep* atau *Drop*):**
  1. **Attribute:** Menyaring berdasarkan nilai atribut (`concept:name`, `org:resource`, `lifecycle:transition`, serta atribut kustom kasus/event lain) pada cakupan **Case-Level** maupun **Event-Level**, dengan 3 metode pencocokan: *Pilih Nilai Spesifik (Checklist)*, *Awalan Teks (Prefix)*, dan *Rentang Angka (Min–Max Inklusif)*.
  2. **Endpoints:** Menyaring kasus berdasarkan aktivitas awal dan/atau aktivitas akhir kasus.
  3. **Performance:** Menyaring kasus berdasarkan rentang durasi (*cycle time* dalam hari), dengan opsi tanpa batas maksimum.
  4. **Follower:** Menyaring kasus berdasarkan relasi urutan dua aktivitas (*Eventually Follows* atau *Directly Follows*).
  5. **Timeframe:** Menyaring berdasarkan jendela waktu kejadian (*Active in timeframe*, *Started in timeframe*, atau *Completed in timeframe*), dengan pilihan basis **Zona Waktu Asli Event Log** maupun **UTC (+00:00)**.
  6. **Variant:** Menyaring berdasarkan **Top N Process Variant** (frekuensi tertinggi) atau memilih **Process Variant Tertentu (Checklist)**.
* **6 KPI Real-Time & 4 Tab Tinjauan Sublog:**
  * Menampilkan *Cases Lolos*, *Events*, *Aktivitas Unik*, *Process Variants*, *Retensi Data*, dan *Rata-rata Durasi*.
  * Tersedia 4 tab hasil: **Data Kasus (Summary)**, **Data Event Log**, **Aktivitas & Perubahan** (termasuk informasi aktivitas yang tereliminasi oleh filter), serta **Process Variants**.
* **Ekspor & Penelusuran:** Mendukung pencarian `Case ID`, tombol **Lihat di Case Explorer**, **Export Kasus CSV**, serta **Export Sublog XES** untuk menyimpan hasil filter menjadi berkas `.xes` atau `.xes.gz` baru.

---

## Persyaratan Sistem

* **Python:** Versi **3.10**, **3.11**, atau **3.12** (64-bit; direkomendasikan **Python 3.12**).
* **Sistem Operasi:** macOS, Windows, atau Linux (64-bit).
* **RAM:** Minimal **4 GB** (disarankan **8 GB** atau lebih untuk *event log* XES berukuran besar).
* **Graphviz (`dot`) — Opsional tetapi Disarankan:**
  * Digunakan oleh PM4Py dan renderer DFG untuk tata letak diagram Petri Net dan Process Map yang optimal.
  * Jika Graphviz tidak terpasang, aplikasi tetap berjalan normal menggunakan *renderer SVG fallback* bawaan.

---

## Cara Instalasi

### Langkah 1: Pasang Graphviz (Disarankan)

Pilih perintah sesuai sistem operasi Anda agar executable `dot` tersedia di `PATH`:

* **macOS (Homebrew):**
  ```bash
  brew install graphviz
  ```
* **Ubuntu / Debian:**
  ```bash
  sudo apt-get update && sudo apt-get install -y graphviz
  ```
* **Windows:**
  * Menggunakan `winget`:
    ```cmd
    winget install Graphviz.Graphviz
    ```
  * Atau unduh installer resmi dari [graphviz.org/download](https://graphviz.org/download/) dan pastikan opsi **"Add Graphviz to the system PATH"** dicentang saat instalasi.

Verifikasi Graphviz terpasang (opsional):
```bash
dot -V
```

### Langkah 2: Unduh Repositori

Clone repositori ini lalu masuk ke direktori proyek:

```bash
git clone https://github.com/Josh682/ProcessMiningApp.git
cd ProcessMiningApp
```

### Langkah 3: Buat dan Aktifkan Virtual Environment

* **macOS / Linux:**
  ```bash
  python3 -m venv .venv
  source .venv/bin/activate
  ```
* **Windows (Command Prompt):**
  ```cmd
  python -m venv .venv
  .venv\Scripts\activate.bat
  ```
* **Windows (PowerShell):**
  ```powershell
  python -m venv .venv
  .venv\Scripts\Activate.ps1
  ```

### Langkah 4: Instal Dependensi Python

Perbarui `pip` lalu instal seluruh paket yang dibutuhkan (`pm4py`, `pandas`, `numpy`, `PySide6`, `graphviz`, dan dependensi pendukungnya) dari `requirements.txt`:

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

---

## Cara Menjalankan Aplikasi

Pastikan *virtual environment* `.venv` masih aktif, lalu jalankan:

```bash
python main.py
```

Setelah jendela **Process Mining Studio** terbuka:
1. Klik **Import XES** di pojok kiri atas untuk memilih berkas `.xes` atau `.xes.gz`.
2. Tinjau **Process Map (DFG)** dan statistik kasus pada halaman **Overview & Status Log**.
3. Gunakan **Filter Builder (Disco)** untuk menyaring sublog atau mengekspor berkas XES baru, **Case Explorer** untuk mengaudit jejak kasus, serta **Process Discovery** dan **Perbandingan 3 Algoritma** untuk membuat serta mengevaluasi model Petri Net.
