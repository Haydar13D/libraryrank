from django.db import models
from django.db.models.signals import post_delete
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files import File
from django.core.files.storage import default_storage
from django.core.validators import MaxValueValidator, MinValueValidator
from django.dispatch import receiver
from django.utils import timezone
from django.utils.crypto import get_random_string
from datetime import timedelta, date
from io import BytesIO
import logging
import uuid
import csv
import io
import os

logger = logging.getLogger(__name__)


def _compress_uploaded_image(image_field, max_width=1280, max_height=None, quality=85):
    """Resize oversized uploads and transcode to space-efficient WebP while keeping alpha when present."""
    from PIL import Image, ImageOps

    img = Image.open(image_field)
    img = ImageOps.exif_transpose(img)
    orig_size = img.size

    has_alpha = img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info)
    img = img.convert('RGBA' if has_alpha else 'RGB')

    if max_height is not None:
        img.thumbnail((max_width, max_height), Image.Resampling.LANCZOS)
    elif img.width > max_width:
        ratio = max_width / float(img.width)
        new_height = max(1, int(round(img.height * ratio)))
        img = img.resize((max_width, new_height), Image.Resampling.LANCZOS)

    output = BytesIO()
    img.save(output, format='WEBP', quality=quality, method=6)
    output.seek(0)

    base_name = os.path.splitext(os.path.basename(image_field.name))[0] or 'upload'
    return File(output, name=f'{base_name}.webp'), orig_size, img.size


def _delete_field_file_if_unused(model_cls, field_name, old_name, exclude_pk=None):
    """Delete an orphaned media file from storage when no DB row still references it."""
    if not old_name:
        return
    try:
        qs = model_cls.objects.filter(**{field_name: old_name})
        if exclude_pk is not None:
            qs = qs.exclude(pk=exclude_pk)
        if not qs.exists() and default_storage.exists(old_name):
            default_storage.delete(old_name)
    except Exception as exc:
        logger.warning("Failed deleting old media %s (%s.%s): %s", old_name, model_cls.__name__, field_name, exc)

# ==========================================
# 1. CORE / MASTER DATA
# ==========================================

class Faculty(models.Model):
    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=20, unique=True)
    color = models.CharField(max_length=7, default='#4da6ff')  # hex color

    class Meta:
        verbose_name_plural = 'Faculties'
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def total_visitors(self):
        return Visit.objects.filter(member__faculty=self).count()

    @property
    def total_books_borrowed(self):
        return BorrowRecord.objects.filter(member__faculty=self).count()


class Book(models.Model):
    isbn = models.CharField(max_length=20, unique=True)
    title = models.CharField(max_length=300)
    author = models.CharField(max_length=200)
    category = models.CharField(max_length=100)
    faculty = models.ForeignKey(Faculty, on_delete=models.SET_NULL, null=True, blank=True, related_name='books')
    stock = models.IntegerField(default=1)
    cover = models.ImageField(upload_to='books/', null=True, blank=True)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['title']

    def __str__(self):
        return self.title

    @property
    def borrow_count(self):
        return self.borrow_records.count()


# ==========================================
# 2. GAMIFICATION POLICIES (RULES, LEVELS, REWARDS)
# ==========================================

class LevelTier(models.Model):
    name = models.CharField(max_length=50, verbose_name="Nama Level")
    level_num = models.IntegerField(unique=True, verbose_name="Tingkat")
    min_xp = models.IntegerField(verbose_name="XP Minimal")
    max_xp = models.IntegerField(null=True, blank=True, verbose_name="XP Maksimal")
    color = models.CharField(max_length=7, default='#95a5a6', verbose_name="Kode Warna")

    class Meta:
        ordering = ['min_xp']
        verbose_name = 'Tier Level'
        verbose_name_plural = 'Tier Level'

    def __str__(self):
        return f"Level {self.level_num}: {self.name}"


class BadgeRule(models.Model):
    CRITERIA_CHOICES = [
        ('visits_week', 'Kunjungan dalam Musim Ini'),
        ('visits_month_top10', 'Top 10 Kunjungan Bulan Ini'),
        ('borrows_semester', 'Peminjaman dalam Musim Ini'),
        ('custom', 'Kustom / Manual'),
    ]
    id_code = models.CharField(max_length=50, unique=True, verbose_name="Kode ID")
    name = models.CharField(max_length=50, verbose_name="Nama Lencana")
    icon = models.CharField(max_length=10, verbose_name="Ikon")
    image_url = models.CharField(max_length=200, verbose_name="URL Gambar")
    color = models.CharField(max_length=7, verbose_name="Warna")
    desc = models.CharField(max_length=200, verbose_name="Deskripsi")
    criteria_type = models.CharField(max_length=50, choices=CRITERIA_CHOICES, verbose_name="Kriteria")
    min_value = models.IntegerField(default=0, verbose_name="Nilai Minimal")

    class Meta:
        ordering = ['name']
        verbose_name = 'Aturan Badge'
        verbose_name_plural = 'Badge & Penghargaan'

    def __str__(self):
        return self.name


class PointPolicy(models.Model):
    action_type = models.CharField(max_length=50, unique=True, verbose_name="Jenis Aktivitas", help_text="Contoh: visit, borrow, return_on_time, review_book")
    points = models.IntegerField(default=10, verbose_name="Jumlah Poin")
    is_active = models.BooleanField(default=True, verbose_name="Aktif")

    class Meta:
        verbose_name = 'Kebijakan Poin XP'
        verbose_name_plural = 'Pengaturan Poin XP'

    def __str__(self):
        return f"{self.action_type.capitalize()} = {self.points} XP"


class Reward(models.Model):
    name = models.CharField(max_length=150, verbose_name="Nama Merchandise")
    description = models.TextField(verbose_name="Deskripsi")
    points_cost = models.IntegerField(default=100, verbose_name="Harga Poin (XP)")
    stock = models.IntegerField(default=10, verbose_name="Stok")
    image = models.ImageField(
        upload_to='rewards/',
        blank=True,
        null=True,
        verbose_name="Gambar",
        help_text="Gambar akan otomatis dikompres menjadi WebP (maks. 500x500 px)."
    )
    is_active = models.BooleanField(default=True, verbose_name="Aktif")
    
    class Meta:
        ordering = ['points_cost']
        verbose_name = 'Merchandise'
        verbose_name_plural = 'Daftar Merchandise'
        
    def __str__(self):
        return f"{self.name} ({self.points_cost} XP)"

    @property
    def image_url(self):
        return self.image.url if self.image else None

    def save(self, *args, **kwargs):
        old_name = ''
        if self.pk:
            old_name = Reward.objects.filter(pk=self.pk).values_list('image', flat=True).first() or ''

        if self.image and not getattr(self.image, '_committed', True):
            try:
                compressed, _, _ = _compress_uploaded_image(
                    self.image, max_width=500, max_height=500, quality=85
                )
                self.image = compressed
            except Exception as exc:
                logger.warning("Reward image compression skipped (%s): %s", getattr(self.image, 'name', ''), exc)

        super().save(*args, **kwargs)
        new_name = self.image.name if self.image else ''
        if old_name and old_name != new_name:
            _delete_field_file_if_unused(Reward, 'image', old_name, exclude_pk=self.pk)


# ==========================================
# 3. USERS / MEMBERS
# ==========================================

class Member(models.Model):
    ROLE_CHOICES = [
        ('student', 'Mahasiswa'),
        ('lecturer', 'Dosen'),
        ('staff', 'Tendik / Staff'),
    ]

    user = models.OneToOneField(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='member')
    member_id = models.CharField(max_length=20, unique=True, verbose_name="NIM / ID Anggota")
    name = models.CharField(max_length=150, verbose_name="Nama Lengkap")
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='student', verbose_name="Peran")
    faculty = models.ForeignKey(Faculty, on_delete=models.SET_NULL, null=True, blank=True, related_name='members', verbose_name="Fakultas")

    # Student specific
    year_enrolled = models.IntegerField(null=True, blank=True)

    # Lecturer/Staff specific
    title = models.CharField(max_length=100, blank=True)
    department = models.CharField(max_length=100, blank=True, verbose_name="Prodi / Unit")
    email = models.EmailField(max_length=254, null=True, blank=True)

    photo = models.ImageField(upload_to='members/', null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True, verbose_name="Aktif")

    class Meta:
        ordering = ['name']
        verbose_name = 'Pemustaka'
        verbose_name_plural = 'Data Pemustaka'

    def __str__(self):
        return f"{self.member_id} — {self.name}"

    @property
    def initials(self):
        parts = self.name.split()
        if len(parts) >= 2:
            return (parts[0][0] + parts[-1][0]).upper()
        return self.name[:2].upper()

    @property
    def visit_count(self):
        return self.visits.count()

    @property
    def borrow_count(self):
        return self.borrow_records.count()

    @property
    def streak_days(self):
        """Calculate consecutive visit days up to today."""
        visits = self.visits.order_by('-visited_at').values_list('visited_at__date', flat=True)
        unique_days = sorted(set(visits), reverse=True)
        if not unique_days:
            return 0
        streak = 0
        today = timezone.now().date()
        for i, day in enumerate(unique_days):
            expected = today - timezone.timedelta(days=i)
            if day == expected:
                streak += 1
            else:
                break
        return streak

    def visit_count_in_range(self, date_from, date_to):
        return self.visits.filter(visited_at__gte=date_from, visited_at__lt=date_to + timedelta(days=1)).count()

    def borrow_count_in_range(self, date_from, date_to):
        return self.borrow_records.filter(borrowed_at__gte=date_from, borrowed_at__lt=date_to + timedelta(days=1)).count()

    @property
    def badges(self):
        """Dynamic badge calculation based on visits and borrows."""
        result = []
        now = timezone.now()
        season_start = LeaderboardConfig.get_active_reset_date()
        for rule in BadgeRule.objects.all():
            earned = False
            if rule.criteria_type == 'visits_week':
                if self.visits.filter(visited_at__date__gte=season_start).count() >= rule.min_value:
                    earned = True
            elif rule.criteria_type == 'borrows_semester':
                if self.borrow_records.filter(borrowed_at__date__gte=season_start).count() >= rule.min_value:
                    earned = True
            elif rule.criteria_type == 'visits_month_top10':
                start_of_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
                my_month_visits = self.visits.filter(visited_at__gte=start_of_month).count()
                if my_month_visits > 0:
                    from django.db.models import Count, Q
                    top_10 = Member.objects.annotate(
                        m_visits=Count('visits', filter=Q(visits__visited_at__gte=start_of_month))
                    ).filter(m_visits__gt=0).order_by('-m_visits')[:max(1, rule.min_value)]
                    if self in top_10:
                        earned = True
            
            if earned:
                result.append({
                    'id': rule.id_code,
                    'name': rule.name,
                    'icon': rule.icon,
                    'image_url': rule.image_url,
                    'color': rule.color,
                    'desc': rule.desc
                })
        return result

    @property
    def total_points_all_time(self):
        v = self.visits.aggregate(total=models.Sum('earned_points'))['total'] or 0
        b = self.borrow_records.aggregate(total=models.Sum('earned_points'))['total'] or 0
        return v + b

    @property
    def level_info(self):
        xp = self.total_points_all_time
        tiers = list(LevelTier.objects.all().order_by('min_xp'))
        if not tiers:
            return {'name': 'Visitor', 'level_num': 1, 'current_xp': xp, 'min_xp': 0, 'max_xp': 100, 'progress_perc': 0, 'color': '#95a5a6'}
            
        for tier in tiers:
            if tier.max_xp is None or xp <= tier.max_xp:
                progress = 100
                if tier.max_xp is not None:
                    denom = max(1, tier.max_xp - tier.min_xp)
                    progress = int(((xp - tier.min_xp) / denom) * 100)
                return {
                    'name': tier.name,
                    'level_num': tier.level_num,
                    'current_xp': xp,
                    'min_xp': tier.min_xp,
                    'max_xp': tier.max_xp if tier.max_xp is not None else xp,
                    'progress_perc': min(100, progress),
                    'color': tier.color
                }
        highest = tiers[-1]
        return {
            'name': highest.name, 'level_num': highest.level_num, 'current_xp': xp, 
            'min_xp': highest.min_xp, 'max_xp': xp, 'progress_perc': 100, 'color': highest.color
        }


# ==========================================
# 4. TRANSACTIONS & ACTIVITIES
# ==========================================

class Visit(models.Model):
    """Usang (ADR-0001): Klasemen menghitung Kunjungan live dari Koha, bukan dari tabel ini."""
    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name='visits')
    visited_at = models.DateTimeField(default=timezone.now)
    purpose = models.CharField(max_length=200, blank=True)
    notes = models.TextField(blank=True)
    earned_points = models.IntegerField(default=0)

    class Meta:
        ordering = ['-visited_at']

    def __str__(self):
        return f"{self.member.name} — {self.visited_at.strftime('%Y-%m-%d %H:%M')}"

    def save(self, *args, **kwargs):
        if not self.pk and self.earned_points == 0:
            policy = PointPolicy.objects.filter(action_type='visit', is_active=True).first()
            if policy:
                self.earned_points = policy.points
        super().save(*args, **kwargs)


class BorrowRecord(models.Model):
    """Usang (ADR-0001): Klasemen menghitung Peminjaman live dari Koha, bukan dari tabel ini."""
    STATUS_CHOICES = [
        ('borrowed', 'Borrowed'),
        ('returned', 'Returned'),
        ('overdue', 'Overdue'),
    ]

    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name='borrow_records')
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name='borrow_records')
    borrowed_at = models.DateTimeField(default=timezone.now)
    due_date = models.DateField()
    returned_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='borrowed')
    earned_points = models.IntegerField(default=0)

    class Meta:
        ordering = ['-borrowed_at']

    def __str__(self):
        return f"{self.member.name} ← {self.book.title}"

    def save(self, *args, **kwargs):
        if not self.pk and self.earned_points == 0:
            policy = PointPolicy.objects.filter(action_type='borrow', is_active=True).first()
            if policy:
                self.earned_points = policy.points
        if not self.due_date:
            self.due_date = (timezone.now() + timezone.timedelta(days=14)).date()
        if self.returned_at and self.status == 'borrowed':
            self.status = 'returned'
        super().save(*args, **kwargs)


def point_occurred_now():
    """Default occurred_at; resolves timezone.now at call time."""
    return timezone.now()


class PointTransaction(models.Model):
    TYPE_CHOICES = [
        ('event', 'Partisipasi Kegiatan'),
        ('seminar', 'Kehadiran Seminar'),
        ('redeem', 'Penukaran Hadiah'),
        ('refund', 'Pengembalian Penukaran (Periode Dompet Lama)'),
        ('manual', 'Penyesuaian Manual'),
        ('other', 'Integrasi API Eksternal'),
    ]
    cardnumber = models.CharField(max_length=50, db_index=True, verbose_name="NIM / Cardnumber")
    amount = models.IntegerField(verbose_name="Jumlah Poin", help_text="Format: + untuk masuk, - untuk penukaran atau penalti")
    transaction_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default='manual', verbose_name="Tipe Transaksi")
    description = models.CharField(max_length=250, db_index=True, verbose_name="Deskripsi")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Waktu Dibuat")
    occurred_at = models.DateTimeField(
        default=point_occurred_now,
        db_index=True,
        verbose_name="Waktu Aktivitas",
        help_text="Menentukan Musim dan Periode Dompet tempat XP ini dihitung (mis. tanggal Seminar), bukan waktu pencatatan.",
    )
    
    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Transaksi Poin'
        verbose_name_plural = 'Riwayat Transaksi Poin'
        
    def __str__(self):
        return f"{self.cardnumber} | {self.amount} ({self.transaction_type})"


class RedemptionClaim(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Menunggu Diambil'),
        ('claimed', 'Sudah Diambil'),
        ('rejected', 'Ditolak'),
    ]
    code = models.CharField(max_length=50, unique=True, db_index=True, verbose_name="Kode Kupon")
    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name='redemptions', verbose_name="Pemustaka")
    reward = models.ForeignKey(Reward, on_delete=models.CASCADE, related_name='redemptions', verbose_name="Merchandise")
    points_spent = models.IntegerField(default=0, verbose_name="Poin Terpakai", help_text="Jumlah poin yang dipotong saat penukaran")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending', verbose_name="Status")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Waktu Klaim")
    claimed_at = models.DateTimeField(null=True, blank=True, verbose_name="Waktu Diambil")

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Klaim Hadiah'
        verbose_name_plural = 'Klaim Hadiah (Redeem)'

    def __str__(self):
        return f"{self.code} — {self.member.name} ({self.status})"


# ==========================================
# 5. SEMINAR MODULE
# ==========================================

SEMINAR_CLAIM_CODE_CHARS = '23456789ABCDEFGHJKLMNPQRSTUVWXYZ'


def generate_unique_seminar_claim_code(length=6):
    """Generate a readable uppercase code omitting visually ambiguous glyphs (0/O, 1/I)."""
    for _ in range(25):
        candidate = get_random_string(length, allowed_chars=SEMINAR_CLAIM_CODE_CHARS)
        if not Seminar.objects.filter(claim_code=candidate).exists():
            return candidate
    raise RuntimeError("Unable to generate a unique seminar claim code.")


class Seminar(models.Model):
    CATEGORY_CHOICES = [
        ('seminar', 'Seminar'),
        ('workshop', 'Workshop'),
        ('training', 'Pelatihan / Training'),
        ('webinar', 'Webinar / Zoom'),
        ('book_review', 'Bedah Buku'),
        ('other', 'Lainnya'),
    ]

    EVENT_MODE_CHOICES = [
        ('offline', 'Tatap Muka (Offline)'),
        ('online', 'Daring (Online / Zoom)'),
        ('hybrid', 'Hybrid (Offline & Online)'),
    ]

    title = models.CharField(max_length=200, verbose_name="Judul Kegiatan", help_text="Judul Acara / Seminar")
    category = models.CharField(
        max_length=50,
        choices=CATEGORY_CHOICES,
        default='seminar',
        verbose_name="Kategori",
        help_text="Kategori Acara (Seminar, Workshop, Pelatihan, Webinar/Zoom, Bedah Buku, dll)"
    )
    event_mode = models.CharField(
        max_length=20,
        choices=EVENT_MODE_CHOICES,
        default='offline',
        verbose_name="Metode Pelaksanaan",
        help_text="Metode Pelaksanaan: Tatap Muka (Offline), Daring (Online / Zoom), atau Hybrid"
    )
    speaker = models.CharField(max_length=100, verbose_name="Pembicara / Narasumber", help_text="Pembicara / Narasumber / Trainer")
    description = models.TextField(blank=True, null=True, verbose_name="Deskripsi", help_text="Deskripsi Singkat Acara")
    location = models.CharField(
        max_length=200,
        blank=True,
        null=True,
        default="Ruang Seminar Perpustakaan UMS",
        verbose_name="Lokasi Acara",
        help_text="Lokasi Acara Fisik (misal: Ruang Seminar Lt. 2 Perpustakaan UMS)"
    )
    meeting_url = models.URLField(
        max_length=500,
        blank=True,
        null=True,
        verbose_name="Link Virtual Meeting",
        help_text="Link Ruang Virtual (Zoom / Google Meet / Teams) jika acara diselenggarakan daring / hybrid"
    )
    image = models.ImageField(
        upload_to='seminars/',
        blank=True,
        null=True,
        verbose_name="Poster / Banner",
        help_text="Poster / Banner Acara (Disarankan aspek rasio 16:9 atau 4:3, otomatis dikompres ke WebP)"
    )
    date = models.DateTimeField(verbose_name="Tanggal & Waktu Acara", help_text="Tanggal & Waktu Acara")
    registration_open = models.DateTimeField(verbose_name="Pendaftaran Dibuka", help_text="Tanggal Dibuka Pendaftaran")
    registration_close = models.DateTimeField(verbose_name="Pendaftaran Ditutup", help_text="Tanggal Ditutup Pendaftaran")
    points_register = models.IntegerField(default=2, verbose_name="Poin Pendaftaran (XP)", help_text="Poin untuk mendaftar")
    points_attend = models.IntegerField(default=15, verbose_name="Poin Kehadiran (XP)", help_text="Poin untuk kehadiran")
    max_participants = models.PositiveIntegerField(
        default=0,
        verbose_name="Kuota Maksimal",
        help_text="Kuota maksimal peserta (0 = tanpa batas)"
    )
    claim_code = models.CharField(
        max_length=50,
        unique=True,
        blank=True,
        verbose_name="Kode Klaim",
        help_text="Kode klaim kehadiran (dibuat acak otomatis 6 karakter saat seminar dibuat)",
    )
    claim_code_active = models.BooleanField(default=False, verbose_name="Aktifkan Kode Klaim", help_text="Apakah klaim kehadiran sedang aktif")
    # --- E-CERTIFICATE SETTINGS ---
    cert_template = models.ImageField(
        upload_to='cert_templates/',
        blank=True,
        null=True,
        verbose_name="Template Sertifikat",
        help_text="Template Desain Sertifikat Kosong (Format PNG/JPG/WebP, otomatis dikompres ke WebP)"
    )
    cert_name_pos_x = models.IntegerField(
        default=50,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        verbose_name="Posisi X Nama (%)",
        help_text="Posisi horizontal X Nama Peserta (0-100%, 50% = tengah)"
    )
    cert_name_pos_y = models.IntegerField(default=560, verbose_name="Posisi Y Nama (px)", help_text="Posisi vertikal Y untuk Nama Peserta (dalam pixel)")
    cert_name_font_size = models.IntegerField(default=52, verbose_name="Ukuran Font Nama", help_text="Ukuran Font Nama Peserta (pt/px)")
    cert_name_color = models.CharField(max_length=20, default="#1e293b", verbose_name="Warna Teks Nama", help_text="Warna teks Nama Peserta (Hex: misal #000000 atau #1e293b)")
    cert_show_nim = models.BooleanField(default=True, verbose_name="Tampilkan NIM", help_text="Tampilkan teks NIM di bawah nama peserta")
    cert_nim_pos_x = models.IntegerField(
        default=50,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        verbose_name="Posisi X NIM (%)",
        help_text="Posisi horizontal X NIM Peserta (0-100%, 50% = tengah)"
    )
    cert_nim_pos_y = models.IntegerField(default=630, verbose_name="Posisi Y NIM (px)", help_text="Posisi vertikal Y untuk NIM Peserta (dalam pixel)")
    cert_show_number = models.BooleanField(
        default=True,
        verbose_name="Tampilkan Nomor di PDF",
        help_text="Centang untuk mencetak teks Nomor Sertifikat pada gambar PDF (nomor dari Format Nomor atau input manual tetap tersimpan & bisa dicek di /sertifikat/cek/)"
    )
    cert_number_template = models.CharField(
        max_length=150,
        blank=True,
        null=True,
        verbose_name="Nomor Sertifikat",
        help_text="Format Nomor Sertifikat (Contoh: UMS/LIB-SEM/2026/{num:03d} atau nomor statis panitia)"
    )
    cert_number_pos_x = models.IntegerField(
        default=50,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        verbose_name="Posisi X Nomor (%)",
        help_text="Posisi horizontal X Nomor Sertifikat (0-100%, 50% = tengah)"
    )
    cert_number_pos_y = models.IntegerField(default=320, verbose_name="Posisi Y Nomor (px)", help_text="Posisi vertikal Y untuk Nomor Sertifikat (dalam pixel)")
    cert_show_qr = models.BooleanField(default=False, verbose_name="Tampilkan QR Verifikasi", help_text="Tempel QR verifikasi keaslian pada e-sertifikat")
    cert_qr_pos_x = models.IntegerField(
        default=85,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        verbose_name="Posisi X QR (%)",
        help_text="Posisi horizontal X QR Verifikasi (0-100%)"
    )
    cert_qr_pos_y = models.IntegerField(default=780, verbose_name="Posisi Y QR (px)", help_text="Posisi vertikal Y QR Verifikasi (dalam pixel)")
    cert_font_family = models.CharField(
        max_length=50,
        default="arialbd.ttf",
        choices=[
            ("arialbd.ttf", "Arial Bold"),
            ("arial.ttf", "Arial Regular"),
            ("timesbd.ttf", "Times New Roman Bold"),
            ("times.ttf", "Times New Roman Regular"),
            ("calibrib.ttf", "Calibri Bold"),
            ("calibri.ttf", "Calibri Regular"),
        ],
        verbose_name="Font Nama",
        help_text="Pilihan Font untuk Nama Peserta"
    )
    material_file = models.FileField(
        upload_to='seminar_materials/',
        blank=True,
        null=True,
        verbose_name="File Materi",
        help_text="Unggah file materi presentasi (PDF, PPT/PPTX, DOC/DOCX, XLS/XLSX, atau ZIP; maks. 25 MB). Otomatis ikut dikirim bersama email E-Sertifikat (lampiran langsung jika <= 5 MB, atau tautan unduh aman)."
    )
    material_url = models.URLField(
        max_length=500,
        blank=True,
        null=True,
        verbose_name="Link Materi (Drive / Eksternal)",
        help_text="Opsional: tautan Google Drive / folder materi dari pemateri untuk ikut dikirim bersama email E-Sertifikat dan portal peserta."
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date']
        verbose_name = 'Event / Seminar'
        verbose_name_plural = 'Event & Seminar'

    def __str__(self):
        dt = timezone.localtime(self.date) if self.date and timezone.is_aware(self.date) else self.date
        return f"{self.title} ({dt.strftime('%d %b %Y')})" if dt else self.title

    def clean(self):
        super().clean()
        errors = {}
        if self.registration_open and self.registration_close and self.registration_close < self.registration_open:
            errors['registration_close'] = 'Tanggal tutup pendaftaran harus setelah tanggal buka pendaftaran.'
        if self.event_mode in ('online', 'hybrid') and not (self.meeting_url or '').strip():
            errors['meeting_url'] = 'Link ruang virtual wajib diisi untuk acara daring / hybrid.'
        if self.cert_name_font_size is not None and self.cert_name_font_size <= 0:
            errors['cert_name_font_size'] = 'Ukuran font harus lebih besar dari 0.'
        for y_field in ('cert_name_pos_y', 'cert_nim_pos_y', 'cert_number_pos_y', 'cert_qr_pos_y'):
            val = getattr(self, y_field, None)
            if val is not None and val < 0:
                errors[y_field] = 'Posisi vertikal Y tidak boleh bernilai negatif.'
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.claim_code = (self.claim_code or '').strip().upper()
        if not self.claim_code:
            self.claim_code = generate_unique_seminar_claim_code()

        old_image = ''
        old_tpl = ''
        old_material = ''
        if self.pk:
            prev = Seminar.objects.filter(pk=self.pk).values('image', 'cert_template', 'material_file').first()
            if prev:
                old_image = prev.get('image') or ''
                old_tpl = prev.get('cert_template') or ''
                old_material = prev.get('material_file') or ''

        if self.image and not getattr(self.image, '_committed', True):
            try:
                compressed, _, _ = _compress_uploaded_image(self.image, max_width=1280, quality=84)
                self.image = compressed
            except Exception as exc:
                logger.warning("Seminar poster compression skipped (%s): %s", getattr(self.image, 'name', ''), exc)

        if self.cert_template and not getattr(self.cert_template, '_committed', True):
            try:
                compressed_tpl, _, _ = _compress_uploaded_image(self.cert_template, max_width=2480, quality=90)
                self.cert_template = compressed_tpl
            except Exception as exc:
                logger.warning("Certificate template compression skipped (%s): %s", getattr(self.cert_template, 'name', ''), exc)

        super().save(*args, **kwargs)

        new_image = self.image.name if self.image else ''
        new_tpl = self.cert_template.name if self.cert_template else ''
        new_material = self.material_file.name if self.material_file else ''
        if old_image and old_image != new_image:
            _delete_field_file_if_unused(Seminar, 'image', old_image, exclude_pk=self.pk)
        if old_tpl and old_tpl != new_tpl:
            _delete_field_file_if_unused(Seminar, 'cert_template', old_tpl, exclude_pk=self.pk)
        if old_material and old_material != new_material:
            _delete_field_file_if_unused(Seminar, 'material_file', old_material, exclude_pk=self.pk)


class SeminarRegistration(models.Model):
    STATUS_CHOICES = [
        ('registered', 'Terdaftar'),
        ('attended', 'Hadir / Diklaim'),
    ]
    seminar = models.ForeignKey(Seminar, on_delete=models.CASCADE, related_name='registrations')
    member_id = models.CharField(max_length=50, db_index=True, verbose_name="NIM / ID Anggota", help_text="NIM / Cardnumber")
    email = models.EmailField(max_length=254, blank=True, default='', verbose_name="Email Peserta", help_text="Email peserta (kosongkan untuk memakai email utama Koha; isi email baru jika email Koha tidak aktif)")
    email_manual = models.BooleanField(default=False, verbose_name="Gunakan Email Manual", help_text="Aktif jika email diubah manual oleh admin atau peserta (menggantikan email Koha)")
    registered_at = models.DateTimeField(auto_now_add=True, verbose_name="Waktu Daftar")
    attended_at = models.DateTimeField(null=True, blank=True, verbose_name="Waktu Hadir")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='registered', verbose_name="Status Kehadiran")
    
    # E-Certificate fields
    certificate_number = models.CharField(max_length=150, blank=True, null=True, verbose_name="Nomor Sertifikat", help_text="Nomor Sertifikat Peserta")
    certificate_pdf = models.FileField(upload_to='certificates/', blank=True, null=True, verbose_name="File PDF E-Sertifikat", help_text="File PDF E-Sertifikat Peserta")
    certificate_sent_at = models.DateTimeField(null=True, blank=True, verbose_name="Waktu Email Terkirim", help_text="Waktu e-sertifikat dikirim ke email peserta")

    class Meta:
        ordering = ['-registered_at']
        unique_together = ('seminar', 'member_id')
        verbose_name = 'Peserta Kegiatan'
        verbose_name_plural = 'Daftar Peserta Kegiatan'

    def __str__(self):
        return f"{self.member_id} - {self.seminar.title} ({self.status})"


class SeminarUpload(models.Model):
    TARGET_STATUS_CHOICES = [
        ('registered', 'Daftarkan Peserta Baru (Terdaftar)'),
        ('attended', 'Presensi & Peserta Susulan (Hadir)'),
    ]

    seminar = models.ForeignKey(
        'Seminar',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='uploads',
        help_text="Pilih Event / Seminar yang diselenggarakan"
    )
    target_status = models.CharField(
        max_length=20,
        choices=TARGET_STATUS_CHOICES,
        default='attended',
        verbose_name='Mode Input',
        help_text='Pilih "Daftarkan Peserta Baru" untuk mencatat pendaftar di meja perpus (status Terdaftar + poin daftar), atau "Presensi & Peserta Susulan" untuk langsung menandai Hadir + poin kehadiran & e-sertifikat.'
    )
    title = models.CharField(max_length=200, blank=True, verbose_name="Judul / Catatan", help_text="Opsional: Judul/Catatan tambahan")
    points = models.IntegerField(
        null=True,
        blank=True,
        verbose_name="Poin XP",
        help_text="Opsional: Poin per peserta (jika dikosongkan, otomatis mengambil dari Event / Kebijakan Poin XP)"
    )
    csv_file = models.FileField(upload_to='seminars/', verbose_name="File CSV", help_text="Upload file CSV berisi satu kolom NIM/Cardnumber", blank=True, null=True)
    manual_input = models.TextField(blank=True, verbose_name="Input Manual NIM", help_text="Atau input NIM/Cardnumber mahasiswa di sini (satu NIM per baris)")
    send_certificates_after = models.BooleanField(
        default=False,
        verbose_name='Langsung Kirim E-Sertifikat',
        help_text="Jika Mode Input = Presensi Hadir dan seminar memiliki template sertifikat, langsung kirim email e-sertifikat ke peserta yang diproses."
    )
    processed = models.BooleanField(default=False, verbose_name="Sudah Diproses")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Waktu Upload")

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Daftar & Presensi Peserta (NIM/CSV)'
        verbose_name_plural = 'Daftar & Presensi Peserta (NIM/CSV)'

    def __str__(self):
        sem_title = self.seminar.title if self.seminar else (self.title or "Upload Seminar")
        dt = timezone.localtime(self.created_at) if self.created_at and timezone.is_aware(self.created_at) else self.created_at
        return f"{sem_title} ({dt.strftime('%Y-%m-%d')})" if dt else sem_title

    def save(self, *args, **kwargs):
        is_new = self.pk is None
        
        # Otomatis ambil kebijakan poin sesuai mode input jika tidak diisi manual
        if self.points is None:
            if self.target_status == 'registered':
                if self.seminar and self.seminar.points_register is not None:
                    self.points = self.seminar.points_register
                else:
                    policy = PointPolicy.objects.filter(action_type='seminar_register', is_active=True).first()
                    self.points = policy.points if policy else 2
            else:
                if self.seminar and self.seminar.points_attend is not None:
                    self.points = self.seminar.points_attend
                else:
                    policy = (
                        PointPolicy.objects.filter(action_type='seminar_attend', is_active=True).first()
                        or PointPolicy.objects.filter(action_type='seminar', is_active=True).first()
                    )
                    self.points = policy.points if policy else 15

        if self.seminar and not self.title:
            self.title = self.seminar.title

        super().save(*args, **kwargs)

        if not getattr(self, '_skip_processing', False) and (self.csv_file or self.manual_input):
            try:
                self.process_upload()
            except Exception as e:
                logger.exception("Error processing Seminar Input (upload_id=%s): %s", self.pk, e)
                raise

    def extract_unique_cardnumbers(self):
        """Parse unique uppercase NIMs from uploaded CSV file and/or manual textbox."""
        cardnumbers = []
        if self.csv_file:
            try:
                self.csv_file.open('rb')
                raw_content = self.csv_file.read()
                if isinstance(raw_content, bytes):
                    try:
                        file_content = raw_content.decode('utf-8-sig')
                    except UnicodeDecodeError:
                        file_content = raw_content.decode('latin-1', errors='replace')
                else:
                    file_content = str(raw_content).lstrip('\ufeff')
                csv_reader = csv.reader(io.StringIO(file_content))
                for row in csv_reader:
                    if row and row[0].strip():
                        cardnumber = row[0].strip()
                        if cardnumber.lower() not in ['nim', 'cardnumber', 'id', 'npm', 'username', 'no'] and any(ch.isalnum() for ch in cardnumber):
                            cardnumbers.append(cardnumber.upper())
            finally:
                self.csv_file.close()

        if self.manual_input:
            for line in self.manual_input.splitlines():
                for part in line.replace(',', ' ').replace(';', ' ').split():
                    cnum = part.strip()
                    if cnum and cnum.lower() not in ['nim', 'cardnumber', 'id', 'npm', 'username', 'no'] and any(ch.isalnum() for ch in cnum):
                        cardnumbers.append(cnum.upper())

        return list(dict.fromkeys(cardnumbers))

    def process_upload(self, progress_callback=None, should_cancel=None):
        """Process uploaded NIMs, award points, and generate certificates with optional progress reporting."""
        if not (self.csv_file or self.manual_input):
            return {
                'total': 0,
                'succeeded': 0,
                'skipped': 0,
                'skipped_items': [],
                'failed': [],
                'cancelled': False,
                'email_sent': 0,
                'email_skipped': [],
                'email_failed': [],
            }

        succeeded = 0
        skipped = 0
        skipped_items = []
        failed_items = []
        cancelled = False

        try:
            points = self.points if self.points is not None else (2 if self.target_status == 'registered' else 15)
            event_title = self.seminar.title if self.seminar else (self.title or "Seminar")
            unique_cardnumbers = self.extract_unique_cardnumbers()
            total = len(unique_cardnumbers)

            if progress_callback:
                progress_callback(
                    processed=0,
                    total=total,
                    current_nim='',
                    succeeded=0,
                    skipped=0,
                    failed_items=[],
                    skipped_items=[],
                )

            if unique_cardnumbers and (self.seminar or not self.processed):
                from .cert_utils import generate_certificate_pdf, resolve_koha_borrowers_bulk

                koha_map = resolve_koha_borrowers_bulk(unique_cardnumbers)
                local_members = {
                    m.member_id.strip().upper(): m
                    for m in Member.objects.filter(member_id__in=unique_cardnumbers)
                }

                transactions = []
                now = timezone.now()
                for idx, cardnumber in enumerate(unique_cardnumbers, 1):
                    if should_cancel and should_cancel():
                        cancelled = True
                        break

                    member = local_members.get(cardnumber)
                    koha_name, koha_email = koha_map.get(cardnumber, (None, None))
                    member_name = koha_name or (member.name if member else cardnumber)
                    member_email = koha_email or (member.email.strip() if member and member.email else '')

                    if self.target_status == 'registered':
                        if self.seminar:
                            reg, created = SeminarRegistration.objects.get_or_create(
                                seminar=self.seminar,
                                member_id=cardnumber,
                                defaults={
                                    'status': 'registered',
                                    'email': member_email,
                                }
                            )
                            if not created and member_email and not reg.email and not reg.email_manual:
                                reg.email = member_email
                                reg.save(update_fields=['email'])
                            if created:
                                succeeded += 1
                                if points > 0:
                                    transactions.append(PointTransaction(
                                        cardnumber=cardnumber,
                                        amount=points,
                                        transaction_type='seminar',
                                        description=f"Pendaftaran Seminar (Admin): {event_title}"
                                    ))
                            else:
                                skipped += 1
                                skipped_items.append(cardnumber)
                        elif not self.processed and points > 0:
                            succeeded += 1
                            transactions.append(PointTransaction(
                                cardnumber=cardnumber,
                                amount=points,
                                transaction_type='seminar',
                                description=f"Pendaftaran Seminar (Admin): {event_title}"
                            ))
                    else:
                        if self.seminar:
                            existing = SeminarRegistration.objects.filter(
                                seminar=self.seminar,
                                member_id=cardnumber,
                            ).first()
                            needs_attend_points = existing is None or existing.status != 'attended'

                            defaults = {
                                'status': 'attended',
                                'attended_at': existing.attended_at if (existing and existing.attended_at) else now,
                            }
                            if member_email and not (existing and existing.email_manual and existing.email):
                                defaults['email'] = member_email

                            reg, _ = SeminarRegistration.objects.update_or_create(
                                seminar=self.seminar,
                                member_id=cardnumber,
                                defaults=defaults,
                            )

                            if needs_attend_points and points > 0:
                                transactions.append(PointTransaction(
                                    cardnumber=cardnumber,
                                    amount=points,
                                    transaction_type='seminar',
                                    description=f"Peserta Seminar: {event_title}",
                                    occurred_at=self.seminar.date or now,
                                ))

                            if self.seminar.cert_template and not reg.certificate_pdf:
                                try:
                                    generate_certificate_pdf(reg, member_name=member_name)
                                    succeeded += 1
                                except Exception as cert_err:
                                    failed_items.append(cardnumber)
                                    print(f"Error auto-generating certificate for {cardnumber}: {cert_err}")
                            elif needs_attend_points:
                                succeeded += 1
                            else:
                                skipped += 1
                                skipped_items.append(cardnumber)
                        elif not self.processed and points > 0:
                            succeeded += 1
                            transactions.append(PointTransaction(
                                cardnumber=cardnumber,
                                amount=points,
                                transaction_type='seminar',
                                description=f"Peserta Seminar: {event_title}"
                            ))

                    if progress_callback:
                        progress_callback(
                            processed=idx,
                            total=total,
                            current_nim=cardnumber,
                            succeeded=succeeded,
                            skipped=skipped,
                            failed_items=failed_items,
                            skipped_items=skipped_items,
                        )

                if transactions:
                    PointTransaction.objects.bulk_create(transactions)

            email_sent = 0
            email_skipped = []
            email_failed = []
            if (
                not cancelled
                and self.send_certificates_after
                and self.target_status == 'attended'
                and self.seminar
                and self.seminar.cert_template
                and unique_cardnumbers
            ):
                from .cert_utils import send_seminar_certificates_batch

                def _email_progress(processed, total, current_nim, sent, skipped_no_email, failed):
                    if not progress_callback:
                        return
                    progress_callback(
                        processed=processed,
                        total=total,
                        current_nim=current_nim,
                        succeeded=succeeded,
                        skipped=skipped,
                        failed_items=failed,
                        skipped_items=skipped_items,
                        message=f"Mengirim e-sertifikat ({processed}/{total}): {current_nim or '...'} (terkirim {sent})",
                    )

                email_res = send_seminar_certificates_batch(
                    self.seminar,
                    registrations_queryset=self.seminar.registrations.filter(member_id__in=unique_cardnumbers),
                    only_unsent=True,
                    progress_callback=_email_progress,
                    should_cancel=should_cancel,
                )
                email_sent = email_res.get('sent', 0)
                email_skipped = email_res.get('skipped_no_email', [])
                email_failed = email_res.get('failed', [])
                if email_res.get('cancelled'):
                    cancelled = True

            if not cancelled:
                self.processed = True
                super().save(update_fields=['processed', 'points', 'title'])

            from django.core.cache import cache
            cache.clear()
            return {
                'total': total,
                'succeeded': succeeded,
                'skipped': skipped,
                'skipped_items': skipped_items,
                'failed': failed_items,
                'cancelled': cancelled,
                'email_sent': email_sent,
                'email_skipped': email_skipped,
                'email_failed': email_failed,
            }
        except Exception as e:
            print(f"Error processing Seminar Input: {e}")
            raise


# ==========================================
# 6. SYSTEM LOGS
# ==========================================

class SystemLog(models.Model):
    timestamp = models.DateTimeField(auto_now_add=True, verbose_name="Waktu")
    action = models.CharField(max_length=100, verbose_name="Aksi")
    duration_ms = models.FloatField(default=0, verbose_name="Durasi (ms)")
    details = models.TextField(blank=True, verbose_name="Detail")
    
    class Meta:
        ordering = ['-timestamp']
        verbose_name = 'Log Sistem'
        verbose_name_plural = 'Log Sistem'
        
    def __str__(self):
        dt = timezone.localtime(self.timestamp) if self.timestamp and timezone.is_aware(self.timestamp) else self.timestamp
        return f"[{dt.strftime('%Y-%m-%d %H:%M:%S')}] {self.action} ({self.duration_ms}ms)" if dt else self.action

# ==========================================
# PUBLIC API INTEGRATION
# ==========================================

class APIKey(models.Model):
    name = models.CharField(max_length=100, verbose_name="Nama Layanan / Aplikasi", help_text="Nama aplikasi/layanan yang menggunakan API ini")
    key = models.CharField(max_length=100, unique=True, default=uuid.uuid4, editable=False, verbose_name="Kunci API")
    is_active = models.BooleanField(default=True, verbose_name="Aktif")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Dibuat")
    last_used = models.DateTimeField(null=True, blank=True, verbose_name="Terakhir Dipakai")

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Kunci API'
        verbose_name_plural = 'Kunci API'

    def __str__(self):
        return f"{self.name} ({str(self.key)[:8]}...)"


# ==========================================
# SYSTEM CONFIGURATION
# ==========================================

class LeaderboardConfig(models.Model):
    RESET_MODE_CHOICES = [
        ('manual', 'Manual (Reset Kapan Saja)'),
        ('auto_semester', 'Otomatis Tiap Semester (Sesuai Bulan Semester)'),
        ('auto_yearly', 'Otomatis Tahunan'),
    ]
    WALLET_RESET_MODE_CHOICES = [
        ('never', 'Akumulasi Terus (Sejak Tanggal Mulai Program)'),
        ('auto_yearly', 'Otomatis Tahunan'),
        ('auto_semester', 'Otomatis Tiap Semester (Sesuai Bulan Semester)'),
        ('manual', 'Manual (Reset Kapan Saja)'),
    ]
    MONTH_CHOICES = [
        (1, 'Januari'), (2, 'Februari'), (3, 'Maret'), (4, 'April'),
        (5, 'Mei'), (6, 'Juni'), (7, 'Juli'), (8, 'Agustus'),
        (9, 'September'), (10, 'Oktober'), (11, 'November'), (12, 'Desember')
    ]
    
    reset_mode = models.CharField(max_length=20, choices=RESET_MODE_CHOICES, default='auto_semester', help_text="Pilih sistem kapan poin & klasemen akan di-reset menjadi 0.")
    semester_1_month = models.IntegerField(
        choices=MONTH_CHOICES,
        default=2,
        verbose_name="Bulan Awal Semester 1",
        help_text="Bulan dimulainya Musim Semester Genap pada mode Otomatis Semester (UMS: Februari)."
    )
    semester_2_month = models.IntegerField(
        choices=MONTH_CHOICES,
        default=9,
        verbose_name="Bulan Awal Semester 2",
        help_text="Bulan dimulainya Musim Semester Gasal pada mode Otomatis Semester (UMS: September). Agustus ikut Musim Genap."
    )
    yearly_reset_month = models.IntegerField(choices=MONTH_CHOICES, default=9, help_text="Jika memilih 'Otomatis Tahunan', pada tanggal 1 bulan apa reset dilakukan? (Default: September, awal tahun akademik)")
    manual_reset_date = models.DateField(null=True, blank=True, help_text="Jika memilih 'Manual', masukkan tanggal mulainya musim ini. Semua poin sebelum tanggal ini akan diabaikan.")

    wallet_reset_mode = models.CharField(
        max_length=20,
        choices=WALLET_RESET_MODE_CHOICES,
        default='auto_yearly',
        help_text="Pilih sistem kapan saldo poin penukaran merchandise (Shopping Wallet) di-reset menjadi 0."
    )
    wallet_yearly_reset_month = models.IntegerField(
        choices=MONTH_CHOICES,
        default=9,
        help_text="Jika memilih 'Otomatis Tahunan', pada tanggal 1 bulan apa saldo dompet di-reset? (Default: September, awal tahun akademik)"
    )
    wallet_manual_reset_date = models.DateField(
        null=True,
        blank=True,
        help_text="Jika memilih 'Manual', masukkan tanggal mulai periode saldo dompet aktif saat ini."
    )
    wallet_start_date = models.DateField(
        default=date(2026, 8, 1),
        help_text="Tanggal batas minimum (floor) mulai berlakunya sistem saldo dompet."
    )

    # Visibilitas Staf Perpustakaan & Patron Tertentu
    show_librarians_in_leaderboard = models.BooleanField(
        default=False,
        verbose_name="Tampilkan Staf Perpustakaan di Leaderboard",
        help_text="Default: OFF (staf perpustakaan disembunyikan dari podium & ranking publik Web/TV). Aktifkan (ON) jika ingin menampilkan staf perpus di klasemen."
    )
    allow_librarians_to_redeem = models.BooleanField(
        default=True,
        verbose_name="Izinkan Staf Perpustakaan Menukar Merchandise",
        help_text="Jika aktif, staf perpustakaan tetap dapat menggunakan saldo poinnya untuk menukarkan merchandise."
    )
    excluded_cardnumbers = models.TextField(
        blank=True,
        default="",
        verbose_name="NIM / Cardnumber Dikecualikan Tambahan",
        help_text="Daftar nomor kartu yang ingin disembunyikan dari leaderboard secara manual (pisahkan dengan koma atau baris baru)."
    )

    @property
    def exclude_librarians_from_leaderboard(self):
        return not self.show_librarians_in_leaderboard

    class Meta:
        verbose_name = 'Pengaturan Sistem & Klasemen'
        verbose_name_plural = 'Pengaturan Sistem & Klasemen'

    def __str__(self):
        return "Pengaturan Klasemen"

    def clean(self):
        super().clean()
        if self.semester_1_month and self.semester_2_month and self.semester_1_month == self.semester_2_month:
            raise ValidationError({
                'semester_2_month': 'Bulan Awal Semester Gasal harus berbeda dari Semester Genap.'
            })

    def get_excluded_cardnumbers_set(self):
        """Mengembalikan himpunan kartu yang dikecualikan dalam huruf besar."""
        if not self.excluded_cardnumbers:
            return set()
        import re
        items = re.split(r'[\r\n,]+', self.excluded_cardnumbers)
        return {item.strip().upper() for item in items if item.strip()}

    @classmethod
    def get_config(cls):
        """Mengambil konfigurasi aktif atau membuat default jika belum ada."""
        config = cls.objects.first()
        if not config:
            config = cls.objects.create()
        return config

    @staticmethod
    def _scheduled_reset_date(today, mode, yearly_month, semester_1_month=2, semester_2_month=9):
        """Compute scheduled period start date for auto_semester / auto_yearly modes."""
        if mode == 'auto_semester':
            m1, m2 = sorted([semester_1_month or 2, semester_2_month or 9])
            if today.month >= m2:
                return date(today.year, m2, 1)
            if today.month >= m1:
                return date(today.year, m1, 1)
            return date(today.year - 1, m2, 1)
        if mode == 'auto_yearly':
            if today.month >= yearly_month:
                return today.replace(month=yearly_month, day=1)
            return today.replace(year=today.year - 1, month=yearly_month, day=1)
        return None

    @classmethod
    def get_active_reset_date(cls):
        """Returns the active point calculation start date based on config."""
        config = cls.objects.first()
        today = date.today()

        if not config:
            return cls._scheduled_reset_date(today, 'auto_semester', 9)

        if config.reset_mode == 'manual':
            return config.manual_reset_date or today.replace(year=2000, month=1, day=1)

        scheduled = cls._scheduled_reset_date(
            today,
            config.reset_mode,
            config.yearly_reset_month,
            config.semester_1_month,
            config.semester_2_month,
        )
        return scheduled or today.replace(year=2000, month=1, day=1)

    @classmethod
    def get_active_wallet_reset_date(cls):
        """Returns the active shopping wallet balance start date based on config."""
        config = cls.objects.first()
        today = date.today()
        default_floor = date(2026, 8, 1)

        if not config:
            return max(cls._scheduled_reset_date(today, 'auto_yearly', 9), default_floor)

        floor = config.wallet_start_date or default_floor
        mode = config.wallet_reset_mode

        if mode == 'never':
            return floor
        if mode == 'manual':
            return config.wallet_manual_reset_date or floor

        scheduled = cls._scheduled_reset_date(
            today,
            mode,
            config.wallet_yearly_reset_month or 9,
            config.semester_1_month,
            config.semester_2_month,
        )
        return max(scheduled, floor) if scheduled else floor


@receiver(post_delete, sender=Reward)
def _cleanup_reward_files(sender, instance, **kwargs):
    if instance.image:
        _delete_field_file_if_unused(Reward, 'image', instance.image.name)


@receiver(post_delete, sender=Seminar)
def _cleanup_seminar_files(sender, instance, **kwargs):
    if instance.image:
        _delete_field_file_if_unused(Seminar, 'image', instance.image.name)
    if instance.cert_template:
        _delete_field_file_if_unused(Seminar, 'cert_template', instance.cert_template.name)
    if instance.material_file:
        _delete_field_file_if_unused(Seminar, 'material_file', instance.material_file.name)


@receiver(post_delete, sender=SeminarRegistration)
def _cleanup_registration_files(sender, instance, **kwargs):
    if instance.certificate_pdf:
        _delete_field_file_if_unused(SeminarRegistration, 'certificate_pdf', instance.certificate_pdf.name)


@receiver(post_delete, sender=SeminarUpload)
def _cleanup_upload_files(sender, instance, **kwargs):
    if instance.csv_file:
        _delete_field_file_if_unused(SeminarUpload, 'csv_file', instance.csv_file.name)

