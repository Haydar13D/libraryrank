# 📚 Dokumentasi Aplikasi LibraryRank (UMS Library)

Dokumentasi ini merangkum arsitektur, alur kerja pengguna dan admin, aturan perhitungan poin, endpoint, serta catatan teknis aplikasi **LibraryRank** berdasarkan kondisi kode saat ini.

---

## Daftar Isi
1. [Ringkasan Aplikasi](#1-ringkasan-aplikasi)
2. [Arsitektur Data & Integrasi Koha](#2-arsitektur-data--integrasi-koha)
3. [Klasifikasi Pemustaka & Filter Akses](#3-klasifikasi-pemustaka--filter-akses)
4. [Sistem Poin XP, Level, Badge, & Siklus Reset](#4-sistem-poin-xp-level-badge--siklus-reset)
5. [Alur Pengguna (Pemustaka)](#5-alur-pengguna-pemustaka)
6. [Alur Seminar & E-Sertifikat](#6-alur-seminar--e-sertifikat)
7. [Panel Admin & Autentikasi SSO](#7-panel-admin--autentikasi-sso)
8. [API Publik & Integrasi Eksternal](#8-api-publik--integrasi-eksternal)
9. [Struktur Kode & Menjalankan Aplikasi](#9-struktur-kode--menjalankan-aplikasi)
10. [Catatan Kondisi Kode & Rencana Perbaikan Berikutnya](#10-catatan-kondisi-kode--rencana-perbaikan-berikutnya)

---

## 1. Ringkasan Aplikasi

**LibraryRank** adalah sistem gamifikasi dan papan peringkat (*leaderboard*) perpustakaan Universitas Muhammadiyah Surakarta (UMS) yang dibangun di atas Django + Django Unfold Admin. Aplikasi ini mengapresiasi keaktifan sivitas akademika (Mahasiswa, Dosen, dan Tendik/Staff) berdasarkan:
- **Kunjungan fisik** (tap gate scanner perpustakaan),
- **Sirkulasi peminjaman buku** di Koha ILS,
- **Partisipasi seminar/workshop** literasi.

Poin yang terkumpul dipakai untuk dua hal:
1. **Kompetisi Peringkat & Level** pada dashboard publik (`/`) dan layar TV perpustakaan (`/tv/` atau `/kiosk/`).
2. **Penukaran Merchandise** melalui verifikasi OTP email kampus dengan bukti kupon QR Code untuk diambil di Meja Sirkulasi.

---

## 2. Arsitektur Data & Integrasi Koha

LibraryRank beroperasi secara **Live Read-Only** terhadap database Koha (tidak pernah menulis atau mengubah data di Koha).

```mermaid
flowchart LR
    SAT["koha_satellite\n(visitorhistory & visitorcorner)"] -->|pymysql Read-Only| KU["koha_utils.py"]
    KOHA["koha ILS\n(borrowers, issues, old_issues, statistics)"] -->|Django DB Read-Only| KU
    LDB[("libraryrank_db (default)\nReward, PointTransaction, Claim,\nSeminar, Config, Member")] <-->|Django ORM Read/Write| APP["Django App\n(views.py, admin.py)"]
    KU --> APP
    APP --> WEB["Dashboard Web /\n& Portal Seminar /seminar/"]
    APP --> TV["TV Kiosk /tv/"]
    APP --> ADM["Admin Unfold /admin/"]
```

### Tiga Koneksi Database (`libraryrank/settings.py`)
| Alias DB | Sumber | Fungsi |
|---|---|---|
| `default` | MySQL / MariaDB lokal (container `db`) | Menyimpan seluruh tabel aplikasi LibraryRank: `Member`, `Reward`, `PointTransaction`, `RedemptionClaim`, `Seminar`, `SeminarRegistration`, `SeminarUpload`, `LevelTier`, `BadgeRule`, `PointPolicy`, `LeaderboardConfig`, `APIKey`, `SystemLog`, serta akun admin. |
| `koha` | Database Koha ILS *(Read-Only)* | Mengambil profil anggota (`borrowers`, `borrower_attributes` untuk `PRODI`/`UNIT`/`FAKULTAS`, `authorised_values`, `categories`), data peminjaman aktif & lama (`issues`, `old_issues`, `items`, `biblio`, `biblioitems`), serta fallback statistik sirkulasi (`statistics`). |
| `satellite` | `koha_satellite` *(Read-Only via `pymysql`)* | Sumber utama data kunjungan gate fisik (`visitorhistory` dan `visitorcorner`). Jika jumlah tap gate di `satellite` bernilai `0`, sistem memakai jumlah hari transaksi sirkulasi unik di `koha.statistics` sebagai fallback. |

> **Caching:** Hasil query ke Koha dan Satellite disimpan sementara di `LocMemCache` selama **5 menit** (`koha_utils.py`), sedangkan response API leaderboard di-cache **10 menit** (`api_overview`, `api_role_leaderboard`, `api_books`, `api_faculties`, `api_pemustaka_teraktif`) dan detail member **1 menit** (`api_member_detail`). Perubahan konfigurasi admin atau transaksi redeem memanggil `cache.clear()`.

---

## 3. Klasifikasi Pemustaka & Filter Akses

Pengelompokan peran dilakukan di `leaderboard/koha_utils.py` (`_get_role_from_category`):

| Role | Contoh Kategori Koha (`categorycode`) | Perilaku di Leaderboard |
|---|---|---|
| **Mahasiswa (`student`)** | `STD1`, `STD2`, `S`, `ST`, `STUDENT`, `MAHASISWA`, atau mengandung `STD`/`MHS` | Ditampilkan jika memiliki minimal 1 aktivitas/poin pada periode aktif (atau saat dicari). |
| **Dosen (`lecturer`)** | `TC1`, `TC2`, `TC3`, `L`, `LEC`, `DOSEN`, atau mengandung `TC`/`DSN` | Selalu dimunculkan pada tab Dosen meskipun poin masih 0. |
| **Tendik / Staff (`staff`)** | `STAF1`, `STAF2`, `STAFF`, `STF`, `KARYAWAN`, `PEGAWAI`, `LIBRARIAN` | Selalu dimunculkan pada tab Tendik/Staff meskipun poin masih 0. |
| **Dikecualikan (`unknown`)** | Awalan `XLB` (Anggota Luar Biasa), awalan `XJSPT`, `XALMN`, `GUEST`, `CH`, `KELUAR`, `STAF3`, serta kategori `STAT` atau nama mengandung `STATISTICAL`/`ADMIN` | Otomatis tidak dihitung dan disembunyikan dari klasemen. |

### Pengaturan Visibilitas Staf Perpustakaan (`LeaderboardConfig`)
- **Tampilkan Staf Perpustakaan di Leaderboard (`show_librarians_in_leaderboard`):** Default **OFF** (`False`). Ketika OFF, patron berkategori `LIBRARIAN` disembunyikan dari ranking publik Web & TV Display agar klasemen adil bagi pemustaka (tetap dapat ditemukan via pencarian `search_q`).
- **Izinkan Staf Perpustakaan Menukar Merchandise (`allow_librarians_to_redeem`):** Default **ON** (`True`). Mengontrol apakah kategori `LIBRARIAN` diizinkan menukar poin di modal maupun API integrasi.
- **NIM / Cardnumber Dikecualikan Tambahan (`excluded_cardnumbers`):** Daftar nomor kartu manual (dipisahkan koma/baris baru) untuk menyembunyikan akun tertentu dari papan klasemen.

---

## 4. Sistem Poin XP, Level, Badge, & Siklus Reset

### A. Rumus Perhitungan (Model B1)
Perhitungan dilakukan secara dinamis di `leaderboard/koha_utils.py` (`get_live_members`):

1. **Poin Kunjungan:** $\text{jumlah kunjungan} \times \text{bobot visit}$ (default `PointPolicy` `visit` = `2`).
2. **Poin Peminjaman:** $\text{jumlah pinjaman} \times \text{bobot borrow}$ (default `PointPolicy` `borrow` = `5`).
3. **Poin Lokal Tambahan (`earned_pt`):** Total `PointTransaction` positif (`seminar`, `event`, `manual`) sejak tanggal reset aktif.
4. **Poin Ditukarkan (`redeemed_pt`):** Total absolut `PointTransaction` bertipe `redeem` atau bernilai negatif sejak tanggal reset aktif.

Dari komponen di atas dihasilkan dua angka:
- **Skor Klasemen (`total_p` / Gross XP):**
  $$\text{total\_p} = \text{poin kunjungan} + \text{poin peminjaman} + \text{earned\_pt}$$
  Dipakai untuk menentukan peringkat klasemen, podium, serta tingkatan **Level (`LevelTier`)**. Menukarkan hadiah **tidak mengurangi** Skor Klasemen.
- **Saldo Belanja (`available_p` / Net XP):**
  $$\text{available\_p} = \max(0,\ \text{total\_p} - \text{redeemed\_pt})$$
  Dipakai sebagai saldo untuk menukarkan merchandise di web dan API integrasi.

### B. Badge Otomatis (`BadgeRule`)
- **Library Legend:** Diberikan otomatis kepada peserta dengan `total_p > 0` yang masuk peringkat Top 10 pada query berjalan.
- **Kriteria `visits_week` / `borrows_semester`:** Dihitung terhadap `v_cnt` dan `b_cnt` dengan ambang `min_value` masing-masing aturan `BadgeRule`.

### C. Siklus Reset Saat Ini (`LeaderboardConfig`)
Admin dapat memilih mode reset di menu **Pengaturan Sistem & Klasemen**:
- **Otomatis Tiap Semester (`auto_semester` — default):** Reset otomatis setiap **1 Januari** dan **1 Juli**.
- **Otomatis Tahunan (`auto_yearly`):** Reset setiap tanggal 1 pada bulan pilihan (default **Agustus**).
- **Manual (`manual`):** Mulai dari tanggal pilihan (`manual_reset_date`) atau tombol cepat **Reset Mulai Hari Ini (0 XP)**.

> *(Catatan: Desain untuk memisahkan jadwal reset **Klasemen** dan **Poin Belanja** secara independen telah disusun di [2026-12-01-separate-wallet-reset-design.md](file:///d:/Code/libraryrank/docs/superpowers/specs/2026-12-01-separate-wallet-reset-design.md).)*

---

## 5. Alur Pengguna (Pemustaka)

### A. Dashboard Publik (`/`)
1. **Pencarian Cepat & Profil:** Pemustaka mengetik NIM, NIDN, atau Nama pada kolom pencarian di bagian atas. Hasil cepat muncul dan dapat diklik untuk membuka **Modal Profil**.
2. **Tab Peringkat:** Tersedia tab **Overview**, **Mahasiswa**, **Dosen**, **Tendik / Staff**, dan **Buku Terpopuler**. Tab per peran menampilkan Podium Top 3, daftar Top XP Keseluruhan, serta 3 kartu sub-ranking (*Top Kunjungan*, *Top Peminjam Buku*, *Top Peserta Seminar*).
3. **Filter Periode & Ekspor:** Tersedia preset *Semester Ini*, *Bulan Ini*, *Sepanjang Masa*, filter tanggal kustom, serta ekspor **Excel** (`/export/excel/`) dan **PDF** (`/export/pdf/`).
4. **Modal Profil Pemustaka:** Menampilkan avatar, badge pencapaian, progress bar **Level (`LevelTier`)**, **Skor Klasemen**, **Saldo Belanja**, riwayat 5 buku terakhir, katalog tukar hadiah, tombol share media sosial, serta unduh gambar kartu prestasi (`html2canvas`).

### B. Alur Penukaran Merchandise (`Redeem`)
1. Pemustaka memilih hadiah dari katalog slider di halaman utama atau langsung dari dalam **Modal Profil** (saldo otomatis dicek terhadap harga poin hadiah).
2. Masukkan **NIM / ID Anggota** dan klik **Kirim Kode OTP Verifikasi** (`POST /api/redeem/request-otp/`):
   - Sistem memastikan anggota ada di database lokal (atau sinkronisasi otomatis 1 anggota dari Koha via `_sync_single_member_from_koha`).
   - Memeriksa `allow_librarians_to_redeem`, ketersediaan stok, dan kecukupan `available_p`.
   - Menghasilkan OTP 6 digit (berlaku 3 menit, cooldown 60 detik, salah 3x dikunci 10 menit) dan mengirimkannya ke email anggota (`member.email`, fallback `<id>@student.ums.ac.id`).
3. Pemustaka memasukkan 6 digit OTP (`POST /api/redeem/confirm/`):
   - Sistem membuat `PointTransaction` bernilai `-points_cost` (`transaction_type='redeem'`), mengurangi `Reward.stock` sebanyak 1, dan membuat `RedemptionClaim` berstatus `pending` dengan kode kupon `UMS-REDEEM-XXXXXX`.
   - Mengirim email konfirmasi dan menampilkan **QR Code + Kode Kupon** di layar untuk ditunjukkan ke pustakawan di Meja Sirkulasi.

### C. Layar TV / Kiosk (`/tv/` dan `/kiosk/`)
Tampilan layar penuh (*ambient display*) dengan rotasi otomatis 3 slide: Peringkat & Top Pemustaka, Agenda & Seminar Mendatang, serta Statistik Kunjungan & Info check-in, lengkap dengan kontrol tema gelap/terang dan fullscreen (`F11`).

---

## 6. Alur Seminar & E-Sertifikat

Halaman portal peserta berada di `/seminar/` ([seminar.html](file:///d:/Code/libraryrank/leaderboard/templates/leaderboard/seminar.html)):

```mermaid
flowchart TD
    A["Peserta input NIM di /seminar/"] --> B{"Pendaftaran dibuka?"}
    B -->|Ya| C["Daftar Seminar\n(POST /api/seminar/register/)"]
    C --> D["Status: Terdaftar\nDapat +points_register XP\nLink meeting & email terkirim"]
    D --> E["Saat acara: Panitia aktifkan Kode Klaim"]
    E --> F["Peserta input Kode Unik\n(POST /api/seminar/claim/)"]
    F --> G["Status: Hadir / Diklaim\nDapat +points_attend XP\nGenerate PDF E-Sertifikat & kirim email"]
    B -->|Tutup / Walk-in| H["Panitia input via Admin\nMenu: Presensi & Peserta Susulan"]
    H --> G
```

- **Peserta Terdaftar Mandiri:** Mendaftar lewat portal tanpa OTP, langsung mendapat `points_register` (default 2 XP). Jika acara bertipe `online` atau `hybrid`, link ruang virtual (`meeting_url`) baru tampil bagi peserta yang sudah terdaftar/hadir. Di akhir sesi, peserta memasukkan `claim_code` (saat `claim_code_active=True` diaktifkan panitia) untuk memperoleh `points_attend` (default 15 XP) dan mengunduh E-Sertifikat PDF yang di-generate oleh `cert_utils.py`.
- **Peserta Susulan / Presensi Manual (Admin `SeminarUpload`):** Di panel admin tersedia menu **Presensi & Peserta Susulan (NIM/CSV)** untuk memproses peserta yang hadir langsung (*walk-in*) dengan paste daftar NIM atau upload file CSV, sekaligus menerbitkan poin kehadiran dan E-Sertifikat.

---

## 7. Panel Admin & Autentikasi SSO

Panel admin (`/admin/`) menggunakan tema **Django Unfold** dengan pengelompokan menu berikut (`libraryrank/settings.py`):
- **Pangkalan Data:** `Members (Anggota)`.
- **Aturan Main & Gamifikasi:** `Level & Tiers`, `Badge & Penghargaan`, `Kebijakan Poin XP`, `Pengaturan Sistem & Klasemen`.
- **Event & Riwayat Poin:** `Event & Seminar`, `Daftar Peserta & E-Sertifikat` (dengan badge notif jumlah pendaftar belum klaim), `Presensi & Peserta Susulan (NIM/CSV)`, `Riwayat Transaksi Poin` (mendukung ekspor CSV).
- **Merchandise & Redeem:** `Daftar Merchandise` (dengan tombol cepat aktif/nonaktif), `Klaim Hadiah (Redeem)` (dengan badge notif jumlah klaim `pending`, modal detail, tombol *Tandai Selesai* dan *Tolak*).
- **Sistem & Integrasi API:** `API Keys`, `Log Sistem (Error)`, `Pengguna Admin`, `Grup & Hak Akses`.

### Keamanan Login Admin (`LibrarianCASBackend`)
Login standar mengarah ke **CAS SSO UMS** (`auth.ums.ac.id`). `LibrarianCASBackend` di [cas_backend.py](file:///d:/Code/libraryrank/leaderboard/cas_backend.py) memverifikasi ke database Koha bahwa akun yang login memiliki kategori **`LIBRARIAN`** (atau atribut CAS mengandung kata kunci perpustakaan/pustakawan). Mahasiswa, dosen, dan staf non-perpustakaan otomatis ditolak akses adminnya. Untuk pengembangan lokal tanpa CAS, tersedia `CAS_LOCAL_DEV=True` via `/accounts/dev-login/`.

---

## 8. API Publik & Integrasi Eksternal

Dokumentasi interaktif Swagger tersedia di `/api/docs/` ([static/swagger.yaml](file:///d:/Code/libraryrank/static/swagger.yaml)). Semua endpoint `/api/v1/...` dilindungi decorator `@require_api_key` (`APIKey` dari Admin).

| Endpoint | Method | Fungsi |
|---|---|---|
| `/api/v1/member/<member_id>/` | `GET` | Mengambil profil anggota, `total_xp`, `available_xp`, `redeemed_xp`, `level`, dan daftar `badges`. |
| `/api/v1/member/<member_id>/add_points/` | `POST` | Menambahkan `PointTransaction` manual dari sistem eksternal (`{"amount": 10, "description": "..."}`). |
| `/api/v1/rewards/` | `GET` | Daftar merchandise aktif beserta stok dan biaya poinnya. |
| `/api/v1/redeem/` | `POST` | Melakukan penukaran hadiah langsung via API untuk `member_id` & `reward_id` (dengan row lock `select_for_update`), mengembalikan kode `API-REDEEM-XXXXXX`. |

---

## 9. Struktur Kode & Menjalankan Aplikasi

### File Utama Aplikasi
- [libraryrank/settings.py](file:///d:/Code/libraryrank/libraryrank/settings.py) — Konfigurasi database, CAS SSO, mapping kategori Koha, cache, Unfold sidebar, dan SMTP.
- [leaderboard/models.py](file:///d:/Code/libraryrank/leaderboard/models.py) — Definisi model gamifikasi, redeem, seminar, serta logika `LeaderboardConfig.get_active_reset_date()`.
- [leaderboard/koha_utils.py](file:///d:/Code/libraryrank/leaderboard/koha_utils.py) — Query live ke `koha` dan `koha_satellite`, pengelompokan prodi/fakultas/role, dan agregasi poin.
- [leaderboard/views.py](file:///d:/Code/libraryrank/leaderboard/views.py) — Endpoint dashboard, OTP redeem, seminar, dan tampilan kiosk TV.
- [leaderboard/admin.py](file:///d:/Code/libraryrank/leaderboard/admin.py) — Kustomisasi Django Unfold Admin (reset cepat, proses klaim hadiah, upload presensi seminar).
- [leaderboard/integration_views.py](file:///d:/Code/libraryrank/leaderboard/integration_views.py) — Public Integration API `/api/v1/...`.
- [leaderboard/cert_utils.py](file:///d:/Code/libraryrank/leaderboard/cert_utils.py) & [leaderboard/exports.py](file:///d:/Code/libraryrank/leaderboard/exports.py) — Generator PDF E-Sertifikat dan ekspor laporan Excel/PDF.
- [static/js/main.js](file:///d:/Code/libraryrank/static/js/main.js) & [static/js/seminar.js](file:///d:/Code/libraryrank/static/js/seminar.js) — Logika antarmuka dashboard, modal profil/redeem, dan portal seminar.

### Menjalankan dengan Docker (`docker-compose.yml`)
- Service `db`: `mysql:8.0` (port `3306`, volume `db_data`).
- Service `web`: Gunicorn HTTPS (`--certfile /app/cert.pem --keyfile /app/key.pem`, port host `8002` → container `8000`, membaca `.env`).
- Perintah umum:
  - Sinkronisasi file statis setelah ubah CSS/JS: `docker-compose exec -T web python manage.py collectstatic --noinput`
  - Restart aplikasi web: `docker-compose restart web`

---

## 10. Catatan Kondisi Kode & Rencana Perbaikan Berikutnya

Dari audit kode saat ini, berikut hal-hal yang perlu diperhatikan dan siap ditindaklanjuti:

1. **Bug Potong Poin 2x & Refund Klaim Ditolak:**
   - Saat ini `api_verify_otp_and_redeem` ([views.py:461](file:///d:/Code/libraryrank/leaderboard/views.py#L461)) sudah memotong saldo saat OTP diverifikasi, namun `process_claim_view` ([admin.py:376](file:///d:/Code/libraryrank/leaderboard/admin.py#L376)) memotong lagi saat admin klik *Tandai Selesai*. Sebaliknya, `reject_claim_view` ([admin.py:386](file:///d:/Code/libraryrank/leaderboard/admin.py#L386)) hanya mengembalikan stok tanpa mengembalikan poin yang sudah terpotong. Kedua handler admin tersebut juga perlu memanggil `cache.clear()`.
2. **Error Palsu Saat SMTP OTP Gagal:**
   - Di `api_request_otp` ([views.py:380-399](file:///d:/Code/libraryrank/leaderboard/views.py#L380-L399)), kegagalan kirim email masih mengembalikan `success: True`, sehingga modal tetap lanjut meminta kode OTP.
3. **Sinkronisasi Gambar Katalog Depan & Lookup Seminar:**
   - Slider katalog depan ([index.html:84](file:///d:/Code/libraryrank/leaderboard/templates/leaderboard/index.html#L84)) memeriksa `reward.image_url` alih-alih `reward.image.url`.
   - Lookup `seminar_counts.get(str(card), 0)` ([koha_utils.py:367](file:///d:/Code/libraryrank/leaderboard/koha_utils.py#L367)) perlu dinormalisasi `.strip().upper()`.
4. **Pemisahan Jadwal Reset Klasemen & Poin Belanja:**
   - Spesifikasi desain sudah disepakati dan siap masuk tahap implementasi di [2026-12-01-separate-wallet-reset-design.md](file:///d:/Code/libraryrank/docs/superpowers/specs/2026-12-01-separate-wallet-reset-design.md).
