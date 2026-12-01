# Design Document: Pemisahan Penuh Reset Klasemen & Poin Belanja

**Tanggal:** 2026-12-01  
**Status:** Menunggu Persetujuan  
**Target:** LibraryRank (`leaderboard` app & frontend modal)

---

## 1. Latar Belakang & Tujuan

Pada desain sebelumnya ([2026-11-09-seasonal-points-and-leaderboard-design.md](2026-11-09-seasonal-points-and-leaderboard-design.md)), **Skor Klasemen (`total_p`)** dan **Poin Belanja (`available_p`)** menggunakan satu tanggal patokan reset yang sama (`LeaderboardConfig.get_active_reset_date()`). Akibatnya, saat pergantian semester atau admin menekan tombol reset klasemen, saldo poin belanja pemustaka yang belum ditukarkan ikut hangus menjadi `0`.

Pembaruan ini memisahkan penuh siklus hidup **Klasemen (XP Kompetisi & Level)** dan **Poin Belanja (Saldo Merchandise)** agar admin perpustakaan dapat mengatur jadwal reset masing-masing secara independen.

### Goals
- Memisahkan konfigurasi dan jadwal reset **Klasemen** dan **Poin Belanja** di `LeaderboardConfig`.
- Memberi 4 mode fleksibel untuk Poin Belanja (`Akumulasi Terus`, `Tahunan` default Agustus, `Semesteran`, `Manual`) dengan default awal **Tahunan (Agustus)** dan batas awal program (`wallet_start_date`, default `2026-08-01`) agar data historis Koha bertahun-tahun lalu tidak berubah menjadi saldo.
- Memastikan `Saldo Belanja` (`available_p`) selalu konsisten mengikuti jadwal reset dompet resmi (termasuk saat pengguna mengubah filter periode tampilan klasemen di dashboard).
- Mempertahankan **Level Pemustaka** agar tetap mengikuti **Skor Klasemen** (reset tiap musim agar kompetisi tetap segar), serta menampilkan keterangan *"Aktif sejak ..."* pada modal profil.

### Non-Goals & Anti-Goals
- **Non-Goal:** Mengubah arsitektur *Live Koha Read-Only* menjadi sinkronisasi cron/ledger lokal di PostgreSQL.
- **Anti-Goal:** Menjalankan query Koha/Satellite ganda untuk seluruh pemustaka pada setiap load tabel klasemen utama (yang dapat memperlambat halaman publik).

---

## 2. Pendekatan yang Dipertimbangkan

| Pendekatan | Cara Kerja | Alasan Dipilih / Ditolak |
|---|---|---|
| **Pendekatan A: Dual-Date Live Koha (Hemat Query)** | `LeaderboardConfig` menyimpan dua konfigurasi reset. Tabel klasemen utama hanya memakai `date_from` klasemen; perhitungan `Saldo Belanja` menggunakan `get_active_wallet_reset_date()` secara terpisah hanya pada endpoint profil/redeem/integrasi (dengan cache 5 menit). | **DIPILIH.** Real-time langsung dari Koha & Satellite tanpa cron tambahan, hemat beban database saat load dashboard, dan perubahan tanggal reset oleh admin langsung berlaku seketika. |
| **Pendekatan B: Ledger Saldo Lokal di PostgreSQL (Sync Berkala)** | Kunjungan & peminjaman Koha ditarik berkala via worker/cron dan disimpan ke `PointTransaction`. | Ditolak karena menambah kompleksitas scheduler, butuh migrasi backfill, dan berisiko selisih data jika sync tertunda. |

*Catatan trade-off Pendekatan A:* Karena poin aktivitas Koha dihitung dinamis dari `PointPolicy` aktif, perubahan tarif poin (misal poin per kunjungan) di tengah periode berjalan akan ikut menghitung ulang aktivitas pada periode tersebut.

---

## 3. Spesifikasi Desain

### A. Model & Konfigurasi (`leaderboard/models.py`)
Tambahkan field dompet poin pada `LeaderboardConfig`:
- `WALLET_RESET_MODE_CHOICES`:
  - `'never'` — Akumulasi Terus (Sejak Tanggal Mulai Program)
  - `'auto_yearly'` — Otomatis Tahunan *(default)*
  - `'auto_semester'` — Otomatis Tiap Semester (Jan & Jul)
  - `'manual'` — Manual (Reset Kapan Saja)
- `wallet_reset_mode`: `CharField(max_length=20, choices=WALLET_RESET_MODE_CHOICES, default='auto_yearly')`
- `wallet_yearly_reset_month`: `IntegerField(choices=MONTH_CHOICES, default=8)` *(Agustus)*
- `wallet_manual_reset_date`: `DateField(null=True, blank=True)`
- `wallet_start_date`: `DateField(default=date(2026, 8, 1))` — *"Tanggal Awal Berlaku Program Poin Belanja"* sebagai batas minimum histori Koha.

Tambahkan method `LeaderboardConfig.get_active_wallet_reset_date()`:
- Jika `wallet_reset_mode == 'never'`: kembalikan `wallet_start_date` (fallback `date(2026, 8, 1)`).
- Jika `wallet_reset_mode == 'auto_yearly'`: hitung tanggal 1 pada `wallet_yearly_reset_month` (tahun ini jika `today.month >= wallet_yearly_reset_month`, selainnya tahun lalu), lalu terapkan batas minimum `max(schedule_date, wallet_start_date)`.
- Jika `wallet_reset_mode == 'auto_semester'`: hitung 1 Jan atau 1 Jul periode berjalan, lalu terapkan `max(schedule_date, wallet_start_date)`.
- Jika `wallet_reset_mode == 'manual'`: kembalikan `wallet_manual_reset_date` jika diisi, selainnya `wallet_start_date`.

### B. Perhitungan & API (`leaderboard/koha_utils.py`, `views.py`, `integration_views.py`)
1. **`get_live_members(date_from, date_to, search_q=None)`**:
   - Tetap menghitung klasemen dari `date_from` s.d. `date_to` tanpa query tambahan untuk seluruh list.
2. **Perhitungan Dompet Poin (`get_live_member_detail` & `get_member_total_points`)**:
   - `get_member_total_points(cardnumber)` wajib memakai `wallet_from = LeaderboardConfig.get_active_wallet_reset_date()` dan `today = date.today()`, lalu mengembalikan `available_p` (`max(0, total_wallet_earned - redeemed_since_wallet_from)`).
   - `get_member_gross_points(cardnumber)` tetap memakai `LeaderboardConfig.get_active_reset_date()`.
   - Pada `get_live_member_detail(cardnumber, date_from, date_to)`:
     - Data klasemen (`total_p`, `level`, `badges`, `v_cnt`, `b_cnt`) dihitung dari `(date_from, date_to)`.
     - Data dompet belanja (`available_p`, `redeemed_p`) **selalu** dihitung dari `(wallet_from, today)` — terlepas dari filter `date_from` yang dipilih pengguna di UI dashboard. (Jika `date_from == wallet_from` dan `date_to == today`, cukup 1x query `get_live_members` tanpa duplikasi.)
     - Sertakan metadata tanggal pada response JSON detail member:
       - `leaderboard_reset_date`: `date_from.isoformat()`
       - `wallet_reset_date`: `wallet_from.isoformat()`
       - `wallet_reset_mode`: nilai `config.wallet_reset_mode`
   - Endpoint `integration_member_detail` di `integration_views.py` otomatis mewarisi `available_p` yang benar karena memanggil `get_live_member_detail`, dan `integration_redeem` / `api_request_otp` / `api_verify_otp_and_redeem` memanggil `get_member_total_points`.

### C. Halaman Admin (`leaderboard/admin.py` & `leaderboard_config_banner.html`)
1. **Fieldsets di `LeaderboardConfigAdmin`**:
   - Pisahkan menjadi 3 bagian jelas:
     1. *Pengaturan Siklus Klasemen (XP Kompetisi & Level)*: `reset_mode`, `yearly_reset_month`, `manual_reset_date`.
     2. *Pengaturan Siklus Poin Belanja (Saldo Tukar Merchandise)*: `wallet_reset_mode`, `wallet_yearly_reset_month`, `wallet_manual_reset_date`, `wallet_start_date`.
     3. *Visibilitas Staf Perpustakaan & Patron Tertentu*: `show_librarians_in_leaderboard`, `allow_librarians_to_redeem`, `excluded_cardnumbers`.
   - `conditional_fields` disesuaikan agar field tahunan/manual hanya muncul saat mode terkait aktif, dan `wallet_start_date` tampil saat `wallet_reset_mode !== "manual"`.
2. **Banner Status & Aksi Cepat (`leaderboard_config_banner.html`)**:
   - Tampilkan 2 kartu status berdampingan:
     - **Klasemen (XP & Level):** tanggal aktif klasemen + tombol `Reset Klasemen Hari Ini (0 XP)` dan `Kembalikan Otomatis Semester`.
     - **Poin Belanja (Saldo Merchandise):** tanggal aktif dompet poin + tombol `Reset Poin Belanja Hari Ini (0 Saldo)` dan `Kembalikan Otomatis Tahunan`.
   - Semua aksi cepat & `save_model` wajib memanggil `cache.clear()`.

### D. Pop-up Profil Pemustaka (`static/js/main.js`)
- Di `renderModal(data, role)`:
  - Kartu **Skor Klasemen** menampilkan angka `totalXP` (`total_p`) dan teks kecil di bawahnya: `Aktif sejak <tgl leaderboard_reset_date>`.
  - Kartu **Saldo Belanja** menampilkan angka `userXP` (`available_p`) dan teks kecil di bawahnya: `Aktif sejak <tgl wallet_reset_date>` (atau `Akumulasi sejak <tgl>` jika mode `never`).
  - Level badge & progress bar tetap membaca `data.level` (berbasis `total_p` Klasemen).

---

## 4. Yang Diserahkan ke Implementer / Builder
- Pembuatan file migrasi Django baru untuk field `LeaderboardConfig`.
- Pemecahan helper format tanggal Indonesia di frontend/admin bila diperlukan serta `collectstatic`.
- Penambahan unit test yang memverifikasi:
  1. Reset klasemen tidak menghapus saldo poin belanja ketika jadwal berbeda.
  2. `wallet_start_date` membatasi mode `never`, `auto_yearly`, dan `auto_semester`.
  3. Filter tanggal dashboard (misal *Bulan Ini* atau *Sepanjang Masa*) tidak mengubah `available_p` pada detail member / proses redeem.
  4. Aksi cepat admin reset klasemen dan reset poin belanja bekerja terpisah tanpa saling menimpa.
