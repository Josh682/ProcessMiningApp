# Catatan Revisi Tahap 1 & Generalisasi Aplikasi

Dokumen ini mencatat penyempurnaan aplikasi dari **Tahap 1** (BPIC17 Event Log Analyzer) menuju **Tahap 2** (*General-Purpose Process Mining Studio* dengan dukungan Process Discovery & Evaluasi Kualitas Model pada Sepsis Log).

---

## 1. Masukan Diskusi Kelas & Temuan Evaluasi Tahap 1

1. **Ketergantungan Label & Asumsi Dataset BPIC17 pada Antarmuka Umum**:
   - Judul aplikasi, dialog pemilih file, placeholder *Case Explorer*, dan panel *Overview* sebelumnya menyebut spesifik `BPIC17` dan hanya menyorot atribut opsional `lifecycle:transition` / `org:resource`.
   - Saat memuat dataset selain BPIC17 (seperti *Sepsis Cases* yang tidak memiliki `org:resource`, tetapi memiliki `org:group`, `Diagnose`, `InfectionSuspected`, `CRP`, `Leucocytes`, `LacticAcid`), pengguna membutuhkan status log dan pemetaan atribut kunci yang lebih eksplisit.
2. **Keterbatasan Filter Attribute pada Fitur Umum**:
   - *Filter Builder (Disco)* sebelumnya hanya menyediakan 3 atribut tetap (`concept:name`, `org:resource`, `lifecycle:transition`) pada dropdown *Attribute Filter*, sehingga atribut tambahan pada log umum tidak dapat disaring.
3. **Transparansi Ringkasan Log & Peringatan Kompatibilitas (F08)**:
   - Pada `OverviewPage`, jumlah **Unique Activities** belum ditampilkan sebagai metrik tersendiri dan `warnings` kompatibilitas atribut baru dicetak di CLI, belum dimunculkan di GUI.

---

## 2. Daftar Perubahan yang Diterapkan

| Komponen | Perubahan yang Dilakukan | Berkas Terkait |
| :--- | :--- | :--- |
| **Generalisasi Identitas & Shell GUI** | Mengubah judul aplikasi menjadi *Process Mining Studio*, memperbarui dialog impor XES menjadi umum (`.xes` / `.xes.gz`), serta menata navigasi sidebar menjadi dua grup: **Fitur Umum (General-Purpose)** dan **Tahap 1 · BPIC17 (Bab 11)**. | [main.py](file:///Users/mac/Docs/Projects/Datmin/main.py), [main_window.py](file:///Users/mac/Docs/Projects/Datmin/ui/main_window.py) |
| **Status Log & Pemetaan Atribut (F08)** | Menambahkan kartu KPI **Unique Activities**, banner **Pemetaan Atribut Kunci** (`Case ID → case:concept:name`, `Activity → concept:name`, `Timestamp → time:timestamp UTC`), daftar atribut terdeteksi, serta banner peringatan bila atribut opsional tidak ada. | [models.py](file:///Users/mac/Docs/Projects/Datmin/core/models.py), [metrics.py](file:///Users/mac/Docs/Projects/Datmin/core/metrics.py), [overview_page.py](file:///Users/mac/Docs/Projects/Datmin/ui/pages/overview_page.py) |
| **Filter Builder Umum & Case Explorer** | Memperluas *Attribute Filter* agar mendeteksi seluruh atribut event log secara dinamis (termasuk tipe numerik/boolean/string), serta menggeneralisasi teks panduan dan placeholder *Case Explorer*. | [filters.py](file:///Users/mac/Docs/Projects/Datmin/core/filters.py), [filter_dialog.py](file:///Users/mac/Docs/Projects/Datmin/ui/dialogs/filter_dialog.py), [case_explorer_page.py](file:///Users/mac/Docs/Projects/Datmin/ui/pages/case_explorer_page.py) |
| **Integrasi Fitur Tahap 2 (F09–F12)** | Menambahkan engine *Process Discovery* (`Alpha Miner` & `Inductive Miner`), renderer Petri net (`PM4Py/Graphviz` + *Built-in SVG Fallback*), pemeriksaan *Soundness* dengan guard tuple & timeout subprocess, serta evaluasi 4 dimensi kualitas model PM4Py pada `DiscoveryPage`. | [discovery.py](file:///Users/mac/Docs/Projects/Datmin/core/discovery.py), [petri_net_renderer.py](file:///Users/mac/Docs/Projects/Datmin/core/petri_net_renderer.py), [evaluator.py](file:///Users/mac/Docs/Projects/Datmin/core/evaluator.py), [discovery_page.py](file:///Users/mac/Docs/Projects/Datmin/ui/pages/discovery_page.py) |

---

## 3. Bukti Uji Ulang (Regresi Tahap 1 + Uji Tahap 2)

- **Seluruh fitur Tahap 1 tetap berfungsi penuh**: `Exercise 11.7 (A–E)`, `Exercise 11.15`, `Exercise 11.18`, `Exercise 11.22`, `Case Explorer` (drill-down 1-klik + sorotan `[EVIDENCE]`), `Filter Builder (Disco)`, `Reset / Re-run All`, ekspor CSV atomik, dan `main_cli.py`.
- **Verifikasi otomatis**:
  - `pytest -v`: **83/83 test lulus** (seluruh 71 test regresi Tahap 1 + 12 test baru Tahap 2).
  - `python -m mypy core ui tests main.py main_cli.py`: **0 error** (41 file terverifikasi strict typing).
  - `python -m ruff check core ui tests main.py main_cli.py`: **0 error**.
  - Uji beban langsung pada dataset `Sepsis Cases - Event Log.xes.gz` (1.050 cases, 15.214 events, 16 aktivitas) dan regresi CLI pada `Penjelasan Tugas/BPI Challenge 2017.xes.gz` (31.509 cases, 1.202.267 events — seluruh 8 soal Bab 11 sukses).
