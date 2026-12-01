# Design Document: Klaim Merchandise Berbasis CAS SSO UMS & Perbaikan Bug Kritis

**Tanggal:** 2026-12-01  
**Status:** Menunggu Persetujuan  
**Target:** LibraryRank (`leaderboard` app, autentikasi CAS, admin Unfold, & frontend)  
**Terkait (1 Batch Implementasi):** [2026-12-01-separate-wallet-reset-design.md](file:///d:/Code/libraryrank/docs/superpowers/specs/2026-12-01-separate-wallet-reset-design.md)

---

## 1. Latar Belakang & Tujuan

Saat ini penukaran merchandise di LibraryRank menggunakan input NIM manual + verifikasi OTP ke email (`member.email`, dengan fallback tebakan `<nim>@student.ums.ac.id`), sementara integrasi CAS SSO UMS (`auth.ums.ac.id`) sudah terpasang tetapi dibatasi hanya untuk login pustakawan (`/admin/`). Di sisi lain, ditemukan beberapa bug kritis pada pemotongan poin ganda dan pengembalian klaim di panel admin.

Pembaruan ini menyatukan perbaikan bug kritis tersebut bersama migrasi alur klaim merchandise menjadi berbasis **Login CAS SSO UMS**, dalam satu batch implementasi bersama pemisahan jadwal reset Klasemen dan Poin Belanja ([2026-12-01-separate-wallet-reset-design.md](file:///d:/Code/libraryrank/docs/superpowers/specs/2026-12-01-separate-wallet-reset-design.md)).

### Goals
- Mengganti verifikasi input NIM + OTP email pada penukaran merchandise di web dengan **Login CAS SSO UMS** terverifikasi.
- Memungkinkan seluruh civitas akademika (Mahasiswa, Dosen, Tendik) login via CAS SSO sebagai user publik (`is_staff=False`) tanpa membuka akses `/admin/` (tetap khusus `LIBRARIAN`).
- Mengambil *primary email* resmi langsung dari `koha.borrowers.email` saat sinkronisasi CAS / konfirmasi penukaran (tanpa menebak `@student.ums.ac.id`).
- Menyediakan tampilan **Kupon Saya** bagi user yang sudah login untuk melihat kode kupon QR & status klaimnya (`Pending`, `Claimed`, `Rejected`).
- Membereskan seluruh bug kritis pada siklus penukaran, admin, katalog gambar, dan lookup jumlah seminar.

### Non-Goals & Anti-Goals
- **Non-Goal:** Mengubah halaman `/seminar/` agar wajib login CAS (alur seminar tetap seperti sekarang agar peserta walk-in/pendaftar cepat tidak terhambat; boleh ditingkatkan terpisah nanti).
- **Non-Goal:** Menghapus API integrasi `/api/v1/redeem/` yang memakai `X-API-Key`.
- **Anti-Goal:** Mengunci halaman leaderboard publik (`/`) atau TV Kiosk (`/tv/`) di balik login SSO. Papan peringkat publik harus tetap dapat dilihat bebas tanpa login.

---

## 2. Pendekatan yang Dipilih

Hanya ada satu pendekatan yang sehat untuk arsitektur ini: memperluas `LibrarianCASBackend` menjadi backend CAS terpadu untuk seluruh civitas terdaftar di Koha, menghubungkan akun Django `User` dengan `Member.user` (`OneToOneField` yang sudah tersedia di [models.py:162](file:///d:/Code/libraryrank/leaderboard/models.py#L162)), dan membungkus penukaran web dengan `@login_required` / pengecekan sesi Django terautentikasi.

Pendekatan membuat sistem akun/password terpisah atau mempertahankan OTP email publik ditolak karena menduplikasi kredensial kampus UMS serta tetap rawan gagal SMTP dan email kosong untuk Dosen/Tendik.

---

## 3. Spesifikasi Perubahan

### A. Autentikasi CAS SSO & Sinkronisasi Member (`cas_backend.py`, `cas_views.py`)
1. **Perluasan `LibrarianCASBackend` (`leaderboard/cas_backend.py`):**
   - Query ke `koha.borrowers` harus mengambil `cardnumber, categorycode, branchcode, surname, firstname, email` menggunakan kondisi `WHERE UPPER(userid) = %s OR UPPER(cardnumber) = %s LIMIT 1`.
   - Jika ditemukan di Koha (dan bukan kategori non-aktif/eksternal seperti `XLB`, `XJSPT`, `XALMN`, `GUEST`, `CH`, `KELUAR`, `STAF3`, atau `STAT`):
     - Buat / perbarui `Member` lokal (`member_id = cardnumber` huruf besar, `name`, `role` dari `_get_role_from_category`, `faculty` dari `branchcode` bila tersedia, `email = borrowers.email` yang di-trim apa adanya — biarkan kosong/`None` jika di Koha kosong, serta tautkan `member.user = user`).
     - Jika kategori termasuk `KOHA_LIBRARIAN_CATEGORIES` (`LIBRARIAN`): set `user.is_staff = True` dan `user.is_superuser = True`.
     - Jika bukan `LIBRARIAN` (Mahasiswa, Dosen, Tendik): set `user.is_staff = False` dan `user.is_superuser = False`, **namun tetap kembalikan `user`** (jangan `return None`!).
     - Sinkronkan `user.first_name`, `user.last_name`, dan `user.email` dari Koha/atribut CAS.
   - Jika user tidak ditemukan di `koha.borrowers` maupun tidak memiliki atribut perpustakaan pada CAS: tolak login (`return None`) dan beri pesan error yang jelas.
   - Jika non-librarian mencoba membuka `/admin/`: Django Admin otomatis menolak karena `is_staff=False` (tidak berubah).
2. **Perbaikan Redirect Logout (`leaderboard/cas_views.py`):**
   - Di `CASLogoutView.handle_logout`, prioritaskan parameter `request.GET.get("next")` / `request.POST.get("next")` terlebih dahulu sebelum jatuh ke `settings.CAS_LOGOUT_NEXT_PAGE` (`/admin/login/`), sehingga logout dari dashboard publik (`/accounts/logout/?next=/`) kembali ke `/`, sedangkan logout dari admin tetap menuju `/admin/login/`.
3. **Dukungan `CAS_LOCAL_DEV` (`settings.py` / helper resolver member):**
   - Buat helper `_resolve_authenticated_member(user)` yang mengembalikan `Member` dari `user.member` (jika sudah tertaut), atau fallback lookup `Member.objects.filter(member_id__iexact=user.username).first()` / sinkronisasi 1 patron dari Koha berdasarkan `user.username` dan menautkannya ke `user`. Helper ini juga mencegah error saat testing via `/accounts/dev-login/`.

### B. Alur Penukaran Merchandise Berbasis SSO (`views.py`, `urls.py`, `models.py`)
1. **Model `RedemptionClaim` (`leaderboard/models.py`):**
   - Tambahkan field `points_spent = models.IntegerField(default=0, help_text="Jumlah poin yang dipotong saat penukaran")` agar refund jika klaim ditolak selalu akurat sesuai biaya saat transaksi dibuat, meskipun admin kelak mengubah harga `Reward.points_cost`.
2. **Endpoint Baru & Penghentian OTP Publik (`leaderboard/views.py`, `urls.py`):**
   - **`POST /api/redeem/submit/`** (`api_redeem_submit`):
     - Wajib `request.user.is_authenticated` (jika belum login: `401` JSON `{'success': False, 'login_required': True, ...}`).
     - Mengambil `member` dari `_resolve_authenticated_member(request.user)` — tidak menerima `member_id` dari input body/client.
     - Memeriksa `allow_librarians_to_redeem` (dari kategori patron Koha).
     - Memeriksa saldo via `get_member_total_points(member.member_id)` *(yang memakai `get_active_wallet_reset_date()` sesuai spec pemisahan reset)*.
     - Di dalam `transaction.atomic()`, mengunci baris reward dengan `Reward.objects.select_for_update().filter(id=reward_id, is_active=True).first()`, mengecek `stock > 0`, membuat `PointTransaction(cardnumber=member.member_id, amount=-locked_reward.points_cost, transaction_type='redeem', description=f"Redeem Poin: {locked_reward.name}")`, mengurangi `stock`, dan membuat `RedemptionClaim(code=claim_code, member=member, reward=locked_reward, points_spent=locked_reward.points_cost, status='pending')`.
     - Ambil email *primary* live dari `koha.borrowers.email` (helper `_get_koha_primary_email(member.member_id)` atau hasil sync saat login; jika masih kosong cek `member.email` yang bukan fallback tebakan, atau `request.user.email`). **Jangan** menebak `@student.ums.ac.id`. Jika email tersedia, kirim email konfirmasi kupon QR (`fail_silently=True`/logged, tidak menggagalkan penukaran yang sudah sukses).
     - Panggil `cache.clear()` setelah transaksi sukses.
   - **`GET /api/redeem/my-claims/`** (`api_my_claims`):
     - Wajib `request.user.is_authenticated`. Mengembalikan daftar `RedemptionClaim` milik `member` terautentikasi (kode, nama reward, `points_spent`, status, tanggal dibuat/diambil) untuk ditampilkan pada modal **"Kupon Saya"**.
   - **Endpoint OTP lama (`/api/redeem/request-otp/`, `/api/redeem/confirm/`):**
     - Nonaktifkan fungsi OTP lama dengan mengembalikan `410 Gone` / pesan arahkan ke Login CAS SSO (atau hapus route publiknya di `urls.py` & `views.py` karena form OTP di frontend juga dihapus).
3. **API Integrasi (`leaderboard/integration_views.py`):**
   - Di `integration_redeem`, isi `points_spent=locked_reward.points_cost` saat membuat `RedemptionClaim`.

### C. Perbaikan Bug Kritis (`admin.py`, `koha_utils.py`, `index.html`, `models.py`)
1. **Hapus Potong Poin Ganda (`leaderboard/admin.py` `process_claim_view`):**
   - Saat admin klik **"Tandai Selesai"**, hanya ubah `status = 'claimed'` dan `claimed_at = timezone.now()`, lalu panggil `cache.clear()`. **Hapus** pembuatan `PointTransaction` minus kedua di sini.
   - Pada bulk action `mark_as_claimed`, filter hanya baris berstatus `'pending'`: `queryset.filter(status='pending').update(status='claimed', claimed_at=timezone.now())` dan panggil `cache.clear()`.
2. **Perbaiki Refund Klaim Ditolak (`leaderboard/admin.py` `reject_claim_view` & `koha_utils.py`):**
   - Saat admin klik **"Tolak"** pada klaim `'pending'` di dalam `transaction.atomic()`:
     - Ubah `status = 'rejected'`,
     - Kembalikan stok: `Reward.objects.filter(id=obj.reward_id).update(stock=models.F('stock') + 1)`,
     - Buat transaksi pengembalian: `PointTransaction.objects.create(cardnumber=obj.member.member_id, amount=refund_amt, transaction_type='redeem', description=f"Refund Klaim Ditolak ({obj.code}): {obj.reward.name}")` dengan `refund_amt = obj.points_spent or obj.reward.points_cost`.
     - Panggil `cache.clear()`.
   - Di `leaderboard/koha_utils.py` (saat mengagregasi `PointTransaction`):
     - Hitung `local_redeemed` menggunakan jumlah bertanda khusus tipe `'redeem'`: transaksi negatif menambah `local_redeemed`, sedangkan transaksi positif bertipe `'redeem'` (refund) **mengurangi** `local_redeemed` (di-clamp `max(0, ...)`), dan **tidak** masuk ke `local_earned`. Transaksi negatif non-redeem tetap menambah `local_redeemed`.
     - Dengan ini, refund mengembalikan **Saldo Belanja** secara akurat tanpa menaikkan **Skor Klasemen (`total_p`)**.
3. **Normalisasi Lookup Seminar (`leaderboard/koha_utils.py:367`):**
   - Ubah `seminar_counts.get(str(card), 0)` menjadi `seminar_counts.get(card_str, 0)` agar cardnumber yang memakai huruf kecil atau spasi tetap terhitung konsisten dengan key `cnum = str(...).strip().upper()`.
4. **Sinkronisasi Gambar Katalog Halaman Depan (`leaderboard/models.py` & `index.html`):**
   - Tambahkan `@property def image_url(self)` pada `Reward` yang mengembalikan `self.image.url if self.image else None`, sehingga slider katalog di [index.html:84](file:///d:/Code/libraryrank/leaderboard/templates/leaderboard/index.html#L84) otomatis menampilkan gambar upload admin sama seperti modal JS.

### D. Antarmuka Header & Modal Frontend (`base.html`, `main.js`, `views.py`)
1. **State Autentikasi di Halaman (`context_processors.py` / `base.html`):**
   - Ekspos status login user publik ke template (`user.is_authenticated`, `member` yang tertaut bila ada) serta URL login/logout di header kanan `base.html`:
     - Belum login: tombol **Masuk SSO UMS**.
     - Sudah login: chip nama + tombol **Kupon Saya** + tombol **Keluar** (`/accounts/logout/?next=/`).
   - Pastikan link di navbar (`LEADERBOARD`, `SEMINAR`, `PANDUAN`) dan kontrol header tetap bersih di mobile maupun desktop.
2. **Modal Tukar Hadiah & Kupon Saya (`static/js/main.js`):**
   - Hapus form input NIM dan langkah verifikasi OTP.
   - Ketika user klik hadiah dari slider katalog atau dari Modal Profil:
     - Jika belum login (`!AUTH_USER.isAuthenticated`): tampilkan modal konfirmasi login SSO dengan tombol menuju `/accounts/login/?next=/`.
     - Jika sudah login: langsung tampilkan ringkasan hadiah, identitas pemustaka aktif (`name` & `member_id`), **Saldo Belanja** terkini, dan tombol **Konfirmasi & Tukar Sekarang** -> memanggil `POST /api/redeem/submit/`.
     - Jika berhasil: tampilkan layar sukses dengan **QR Code**, **Kode Kupon**, dan info sisa saldo + pengingat untuk menunjukkan kupon & KTM/kartu identitas di Meja Sirkulasi.
   - Modal **Kupon Saya** memanggil `GET /api/redeem/my-claims/` dan merender daftar penukaran user lengkap dengan status badge dan tombol lihat QR Code.

---

## 4. Yang Diserahkan ke Implementer / Builder
- Menggabungkan migrasi model untuk `LeaderboardConfig` (dari spec pemisahan reset) dan `RedemptionClaim.points_spent` secara rapi.
- Menjaga backward-compatibility pada `RedemptionClaim` lama (`points_spent == 0`) saat di-reject agar jatuh memakai `obj.reward.points_cost`.
- Menjalankan `collectstatic --noinput` dan menulis automated unit test yang menguji:
  1. CAS auth mengizinkan Mahasiswa/Dosen/Tendik login sebagai non-staff dan tetap memblokir `/admin/`, sementara `LIBRARIAN` mendapat akses admin.
  2. Logout publik mengarahkan ke `?next=/`, bukan ke `/admin/login/`.
  3. Penukaran merchandise via `api_redeem_submit`: hanya memotong poin 1x, `process_claim_view` di admin tidak memotong poin lagi, dan `reject_claim_view` mengembalikan stok + `available_p` tanpa menambah `total_p` (Skor Klasemen).
  4. Pengiriman email konfirmasi memakai `borrowers.email` dari Koha tanpa gagal jika email kosong/SMTP mati.
  5. Seluruh skenario pemisahan reset Klasemen vs Poin Belanja dari [2026-12-01-separate-wallet-reset-design.md](file:///d:/Code/libraryrank/docs/superpowers/specs/2026-12-01-separate-wallet-reset-design.md).
