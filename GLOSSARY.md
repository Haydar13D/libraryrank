# LibraryRank

Sistem gamifikasi perpustakaan universitas: aktivitas Pemustaka di perpustakaan dihargai dengan XP, diperingkat dalam Klasemen per Musim, dan dapat ditukar dengan merchandise.

## Bahasa

### Pelaku

**Pemustaka**:
Anggota perpustakaan (mahasiswa, dosen, atau tendik) yang aktivitasnya dapat menghasilkan XP.
_Hindari_: Member, Peminjam, Patron, User

### Aktivitas

**Kunjungan**:
Kehadiran seorang Pemustaka di perpustakaan, tercatat lewat gate mana pun atau lewat transaksi sirkulasi. Kehadiran baru dihitung sebagai Kunjungan berikutnya hanya jika sudah lewat 3 jam sejak Kunjungan terakhir yang dihitung. Tidak ada batas jumlah Kunjungan per hari.
_Hindari_: Scan, Visit, Check-in

**Peminjaman**:
Satu transaksi pinjam satu eksemplar oleh seorang Pemustaka. Perpanjangan bukan Peminjaman baru.
_Hindari_: Issue, Sirkulasi, Borrow

**Seminar**:
Satu acara terjadwal yang diselenggarakan perpustakaan. Dua Seminar dengan judul sama tetap acara yang berbeda.
_Hindari_: Event, Kegiatan (untuk acara non-seminar)

**Pendaftaran Seminar**:
Pernyataan seorang Pemustaka bahwa ia akan mengikuti sebuah Seminar. Pendaftaran sudah memberi XP, meskipun Pemustaka tidak hadir.
_Hindari_: Registrasi

**Kehadiran Seminar**:
Kehadiran seorang Pemustaka yang sudah terkonfirmasi di sebuah Seminar, dihitung sekali per Seminar. Memberi XP Kehadiran. Jika Pemustaka hadir tanpa Pendaftaran Seminar, ia hanya mendapat XP Kehadiran.
_Hindari_: Absensi, Attendance

**Penyesuaian Manual**:
Penambahan atau pengurangan XP oleh admin di luar aktivitas otomatis. Penyesuaian negatif (penalti) mengurangi XP Klasemen dan Saldo Dompet.
_Hindari_: Koreksi, Adjustment

**Penukaran**:
Penggunaan Saldo Dompet untuk mendapatkan merchandise. Hanya mengurangi Saldo Dompet, tidak mengurangi XP Klasemen. Penukaran yang ditolak mengembalikan XP ke Saldo Dompet periode yang sedang berjalan.
_Hindari_: Redeem, Klaim, Belanja

**Bobot Poin**:
Jumlah XP yang diberikan untuk satu Kunjungan atau satu Peminjaman. Perubahan Bobot Poin berlaku untuk seluruh Musim berjalan, termasuk aktivitas yang sudah terjadi.
_Hindari_: Kebijakan Poin, Multiplier

### Periode & Saldo

**Musim**:
Rentang waktu kompetisi Klasemen, sama dengan satu semester: Musim Gasal mulai 1 September, Musim Genap mulai 1 Februari dan mencakup libur Agustus. Di awal Musim baru, XP Klasemen dan Level semua Pemustaka kembali ke nol. XP masuk ke Musim tempat aktivitasnya terjadi, bukan ke Musim saat aktivitas itu dicatat. Klasemen tidak pernah menampilkan XP dari sebelum awal Musim berjalan, apa pun filter tanggalnya.
_Hindari_: Semester, Periode Klasemen, Season

**XP Klasemen**:
Total XP seorang Pemustaka dalam Musim berjalan: dari Kunjungan, Peminjaman, Seminar, dan kegiatan lain, dikurangi penalti dari Penyesuaian Manual. Menjadi dasar peringkat di Klasemen. Penukaran tidak mengurangi XP Klasemen.
_Hindari_: Poin, Skor, Total Poin

**Level**:
Tingkatan Pemustaka yang ditentukan oleh XP Klasemen-nya. Level bersifat musiman dan ikut kembali ke awal setiap Musim baru.
_Hindari_: Tier, Rank

**Periode Dompet**:
Rentang waktu berlakunya Saldo Dompet: satu tahun akademik, mulai 1 September. Jadwalnya sengaja terpisah dari Musim.
_Hindari_: Musim Dompet

**Saldo Dompet**:
XP yang diperoleh dalam Periode Dompet berjalan, dikurangi Penukaran dan penalti. Hanya Saldo Dompet yang dapat dipakai untuk Penukaran.
_Hindari_: Available XP, Poin Belanja, Saldo

### Klasemen

**Klasemen**:
Peringkat Pemustaka berdasarkan XP Klasemen dalam Musim berjalan. Semua Pemustaka yang memiliki XP Klasemen lebih dari nol ikut tampil, termasuk yang XP-nya hanya dari seminar atau kegiatan, kecuali staf perpustakaan (bila disembunyikan) dan kartu yang dikecualikan.
_Hindari_: Leaderboard, Ranking

**Klasemen Peran**:
Irisan Klasemen yang hanya berisi satu peran (Mahasiswa, Dosen, atau Tendik). Bobot Poin-nya sama dengan Klasemen utama, jadi Klasemen Peran bukan kompetisi terpisah.
_Hindari_: Leaderboard Role, Kategori

**Lencana**:
Penghargaan yang diperoleh Pemustaka karena mencapai target aktivitas dalam Musim berjalan, atau karena masuk sepuluh besar Klasemen. Lencana bersifat musiman.
_Hindari_: Badge, Penghargaan
