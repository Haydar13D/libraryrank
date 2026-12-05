from django.db import models
from django.contrib.auth.models import User
from django.core.validators import MaxValueValidator, MinValueValidator
from django.utils import timezone
from django.utils.crypto import get_random_string
from datetime import timedelta, date
import uuid
import csv
import io
import os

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
    name = models.CharField(max_length=50)
    level_num = models.IntegerField(unique=True)
    min_xp = models.IntegerField()
    max_xp = models.IntegerField(null=True, blank=True)
    color = models.CharField(max_length=7, default='#95a5a6')

    class Meta:
        ordering = ['min_xp']

    def __str__(self):
        return f"Level {self.level_num}: {self.name}"


class BadgeRule(models.Model):
    CRITERIA_CHOICES = [
        ('visits_week', 'Visits in last 7 days'),
        ('visits_month_top10', 'Top 10 Visits this month'),
        ('borrows_semester', 'Borrows in last 6 months'),
        ('custom', 'Custom / Manual'),
    ]
    id_code = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=50)
    icon = models.CharField(max_length=10)
    image_url = models.CharField(max_length=200)
    color = models.CharField(max_length=7)
    desc = models.CharField(max_length=200)
    criteria_type = models.CharField(max_length=50, choices=CRITERIA_CHOICES)
    min_value = models.IntegerField(default=0)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class PointPolicy(models.Model):
    action_type = models.CharField(max_length=50, unique=True, help_text="Contoh: visit, borrow, return_on_time, review_book")
    points = models.IntegerField(default=10)
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = 'Point Policies'

    def __str__(self):
        return f"{self.action_type.capitalize()} = {self.points} XP"


import os
from io import BytesIO
from django.core.files import File

class Reward(models.Model):
    name = models.CharField(max_length=150)
    description = models.TextField()
    points_cost = models.IntegerField(default=100)
    stock = models.IntegerField(default=10)
    image = models.ImageField(upload_to='rewards/', blank=True, null=True, help_text="Gambar akan otomatis dikompres menjadi PNG maksimal 500px.")
    is_active = models.BooleanField(default=True)
    
    class Meta:
        ordering = ['points_cost']
        
    def __str__(self):
        return f"{self.name} ({self.points_cost} XP)"

    @property
    def image_url(self):
        return self.image.url if self.image else None

    def save(self, *args, **kwargs):
        if self.image and not getattr(self.image, '_committed', True):
            try:
                from PIL import Image
                img = Image.open(self.image)
                if img.mode in ("RGBA", "P"):
                    img = img.convert("RGBA")
                else:
                    img = img.convert("RGB")
                
                img.thumbnail((500, 500), Image.Resampling.LANCZOS)
                
                output = BytesIO()
                img.save(output, format='PNG', optimize=True)
                output.seek(0)
                
                filename = os.path.splitext(self.image.name)[0] + '.png'
                self.image = File(output, name=filename)
            except Exception:
                pass
                
        super().save(*args, **kwargs)


# ==========================================
# 3. USERS / MEMBERS
# ==========================================

class Member(models.Model):
    ROLE_CHOICES = [
        ('student', 'Student'),
        ('lecturer', 'Lecturer'),
        ('staff', 'Staff'),
    ]

    user = models.OneToOneField(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='member')
    member_id = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=150)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='student')
    faculty = models.ForeignKey(Faculty, on_delete=models.SET_NULL, null=True, blank=True, related_name='members')

    # Student specific
    year_enrolled = models.IntegerField(null=True, blank=True)

    # Lecturer/Staff specific
    title = models.CharField(max_length=100, blank=True)
    department = models.CharField(max_length=100, blank=True)
    email = models.EmailField(max_length=254, null=True, blank=True)

    photo = models.ImageField(upload_to='members/', null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']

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
        for rule in BadgeRule.objects.all():
            earned = False
            if rule.criteria_type == 'visits_week':
                week_ago = now - timedelta(days=7)
                if self.visits.filter(visited_at__gte=week_ago).count() >= rule.min_value:
                    earned = True
            elif rule.criteria_type == 'borrows_semester':
                semester_ago = now - timedelta(days=180)
                if self.borrow_records.filter(borrowed_at__gte=semester_ago).count() >= rule.min_value:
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


class PointTransaction(models.Model):
    TYPE_CHOICES = [
        ('event', 'Event Participation'),
        ('seminar', 'Seminar Attendance'),
        ('redeem', 'Redeem Reward'),
        ('manual', 'Manual Adjustment'),
    ]
    cardnumber = models.CharField(max_length=50, db_index=True)
    amount = models.IntegerField(help_text="Format: + for event, - for redemption")
    transaction_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default='manual')
    description = models.CharField(max_length=250)
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-created_at']
        
    def __str__(self):
        return f"{self.cardnumber} | {self.amount} ({self.transaction_type})"


class RedemptionClaim(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending / Belum Diambil'),
        ('claimed', 'Claimed / Sudah Diambil'),
        ('rejected', 'Rejected / Ditolak'),
    ]
    code = models.CharField(max_length=50, unique=True, db_index=True)
    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name='redemptions')
    reward = models.ForeignKey(Reward, on_delete=models.CASCADE, related_name='redemptions')
    points_spent = models.IntegerField(default=0, help_text="Jumlah poin yang dipotong saat penukaran")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)
    claimed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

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

    title = models.CharField(max_length=200, help_text="Judul Acara / Seminar")
    category = models.CharField(
        max_length=50,
        choices=CATEGORY_CHOICES,
        default='seminar',
        help_text="Kategori Acara (Seminar, Workshop, Pelatihan, Webinar/Zoom, Bedah Buku, dll)"
    )
    event_mode = models.CharField(
        max_length=20,
        choices=EVENT_MODE_CHOICES,
        default='offline',
        help_text="Metode Pelaksanaan: Tatap Muka (Offline), Daring (Online / Zoom), atau Hybrid"
    )
    speaker = models.CharField(max_length=100, help_text="Pembicara / Narasumber / Trainer")
    description = models.TextField(blank=True, null=True, help_text="Deskripsi Singkat Acara")
    location = models.CharField(
        max_length=200,
        blank=True,
        null=True,
        default="Ruang Seminar Perpustakaan UMS",
        help_text="Lokasi Acara Fisik (misal: Ruang Seminar Lt. 2 Perpustakaan UMS)"
    )
    meeting_url = models.URLField(
        max_length=500,
        blank=True,
        null=True,
        help_text="Link Ruang Virtual (Zoom / Google Meet / Teams) jika acara diselenggarakan daring / hybrid"
    )
    image = models.ImageField(
        upload_to='seminars/',
        blank=True,
        null=True,
        help_text="Poster / Banner Acara (Disarankan aspek rasio 16:9 atau 4:3, resolusi ideal 1200x675px, format JPG/PNG/WebP)"
    )
    date = models.DateTimeField(help_text="Tanggal & Waktu Acara")
    registration_open = models.DateTimeField(help_text="Tanggal Dibuka Pendaftaran")
    registration_close = models.DateTimeField(help_text="Tanggal Ditutup Pendaftaran")
    points_register = models.IntegerField(default=2, help_text="Poin untuk mendaftar")
    points_attend = models.IntegerField(default=15, help_text="Poin untuk kehadiran")
    max_participants = models.PositiveIntegerField(
        default=0,
        help_text="Kuota maksimal peserta (0 = tanpa batas)"
    )
    claim_code = models.CharField(
        max_length=50,
        unique=True,
        blank=True,
        help_text="Kode klaim kehadiran (dibuat acak otomatis 6 karakter saat seminar dibuat)",
    )
    claim_code_active = models.BooleanField(default=False, help_text="Apakah klaim kehadiran sedang aktif")
    # --- E-CERTIFICATE SETTINGS ---
    cert_template = models.ImageField(
        upload_to='cert_templates/',
        blank=True,
        null=True,
        help_text="Template Desain Sertifikat Kosong (Format PNG/JPG/WebP, disarankan A4 Landscape resolusi 1920x1080 atau lebih besar)"
    )
    cert_name_pos_x = models.IntegerField(
        default=50,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Posisi horizontal X Nama Peserta (0-100%, 50% = tengah)"
    )
    cert_name_pos_y = models.IntegerField(default=560, help_text="Posisi vertikal Y untuk Nama Peserta (dalam pixel)")
    cert_name_font_size = models.IntegerField(default=52, help_text="Ukuran Font Nama Peserta (pt/px)")
    cert_name_color = models.CharField(max_length=20, default="#1e293b", help_text="Warna teks Nama Peserta (Hex: misal #000000 atau #1e293b)")
    cert_show_nim = models.BooleanField(default=True, help_text="Tampilkan teks NIM di bawah nama peserta")
    cert_nim_pos_x = models.IntegerField(
        default=50,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Posisi horizontal X NIM Peserta (0-100%, 50% = tengah)"
    )
    cert_nim_pos_y = models.IntegerField(default=630, help_text="Posisi vertikal Y untuk NIM Peserta (dalam pixel)")
    cert_show_number = models.BooleanField(default=True, help_text="Tampilkan teks Nomor Sertifikat pada e-sertifikat")
    cert_number_template = models.CharField(max_length=150, blank=True, null=True, help_text="Format Nomor Sertifikat (Contoh: UMS/LIB-SEM/2026/{num:03d} atau nomor statis panitia)")
    cert_number_pos_x = models.IntegerField(
        default=50,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Posisi horizontal X Nomor Sertifikat (0-100%, 50% = tengah)"
    )
    cert_number_pos_y = models.IntegerField(default=320, help_text="Posisi vertikal Y untuk Nomor Sertifikat (dalam pixel)")
    cert_show_qr = models.BooleanField(default=False, help_text="Tempel QR verifikasi keaslian pada e-sertifikat")
    cert_qr_pos_x = models.IntegerField(
        default=85,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Posisi horizontal X QR Verifikasi (0-100%)"
    )
    cert_qr_pos_y = models.IntegerField(default=780, help_text="Posisi vertikal Y QR Verifikasi (dalam pixel)")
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
        help_text="Pilihan Font untuk Nama Peserta"
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date']

    def __str__(self):
        return f"{self.title} ({self.date.strftime('%d %b %Y')})"

    def save(self, *args, **kwargs):
        self.claim_code = (self.claim_code or '').strip().upper()
        if not self.claim_code:
            self.claim_code = generate_unique_seminar_claim_code()

        if self.image and not getattr(self.image, '_committed', True):
            try:
                from PIL import Image
                img = Image.open(self.image)
                if img.mode in ("RGBA", "P"):
                    img = img.convert("RGBA")
                else:
                    img = img.convert("RGB")
                
                # Resize if overly large (max 1280px width)
                if img.width > 1280:
                    ratio = 1280 / float(img.width)
                    new_height = int(float(img.height) * float(ratio))
                    img = img.resize((1280, new_height), Image.Resampling.LANCZOS)
                
                output = io.BytesIO()
                if img.mode == "RGBA":
                    img.save(output, format='PNG', optimize=True)
                else:
                    img.save(output, format='JPEG', quality=88, optimize=True)
                output.seek(0)
                
                filename = os.path.basename(self.image.name)
                self.image = File(output, name=filename)
            except Exception as e:
                pass
        super().save(*args, **kwargs)


class SeminarRegistration(models.Model):
    STATUS_CHOICES = [
        ('registered', 'Terdaftar'),
        ('attended', 'Hadir / Diklaim'),
    ]
    seminar = models.ForeignKey(Seminar, on_delete=models.CASCADE, related_name='registrations')
    member_id = models.CharField(max_length=50, db_index=True, help_text="NIM / Cardnumber")
    email = models.EmailField(max_length=254, blank=True, default='', help_text="Email peserta (kosongkan untuk memakai email utama Koha; isi email baru jika email Koha tidak aktif)")
    email_manual = models.BooleanField(default=False, help_text="Aktif jika email diubah manual oleh admin atau peserta (menggantikan email Koha)")
    registered_at = models.DateTimeField(auto_now_add=True)
    attended_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='registered')
    
    # E-Certificate fields
    certificate_number = models.CharField(max_length=150, blank=True, null=True, help_text="Nomor Sertifikat Peserta")
    certificate_pdf = models.FileField(upload_to='certificates/', blank=True, null=True, help_text="File PDF E-Sertifikat Peserta")
    certificate_sent_at = models.DateTimeField(null=True, blank=True, help_text="Waktu e-sertifikat dikirim ke email peserta")

    class Meta:
        ordering = ['-registered_at']
        unique_together = ('seminar', 'member_id')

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
    title = models.CharField(max_length=200, blank=True, help_text="Opsional: Judul/Catatan tambahan")
    points = models.IntegerField(
        null=True,
        blank=True,
        help_text="Opsional: Poin per peserta (jika dikosongkan, otomatis mengambil dari Event / Kebijakan Poin XP)"
    )
    csv_file = models.FileField(upload_to='seminars/', help_text="Upload file CSV berisi satu kolom NIM/Cardnumber", blank=True, null=True)
    manual_input = models.TextField(blank=True, help_text="Atau input NIM/Cardnumber mahasiswa di sini (satu NIM per baris)")
    send_certificates_after = models.BooleanField(
        default=False,
        verbose_name='Langsung Kirim E-Sertifikat',
        help_text="Jika Mode Input = Presensi Hadir dan seminar memiliki template sertifikat, langsung kirim email e-sertifikat ke peserta yang diproses."
    )
    processed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Daftar & Presensi Peserta (NIM/CSV)'
        verbose_name_plural = 'Daftar & Presensi Peserta (NIM/CSV)'

    def __str__(self):
        sem_title = self.seminar.title if self.seminar else (self.title or "Upload Seminar")
        return f"{sem_title} ({self.created_at.strftime('%Y-%m-%d')})"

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
                print(f"Error processing Seminar Input: {e}")

    def extract_unique_cardnumbers(self):
        """Parse unique uppercase NIMs from uploaded CSV file and/or manual textbox."""
        cardnumbers = []
        if self.csv_file:
            try:
                self.csv_file.open('r')
                file_content = self.csv_file.read()
                if isinstance(file_content, bytes):
                    file_content = file_content.decode('utf-8-sig')
                csv_reader = csv.reader(io.StringIO(file_content))
                for row in csv_reader:
                    if row and row[0].strip():
                        cardnumber = row[0].strip()
                        if cardnumber.lower() not in ['nim', 'cardnumber', 'id', 'npm', 'username', 'no']:
                            cardnumbers.append(cardnumber.upper())
            finally:
                self.csv_file.close()

        if self.manual_input:
            for line in self.manual_input.splitlines():
                for part in line.replace(',', ' ').split():
                    cnum = part.strip()
                    if cnum and cnum.lower() not in ['nim', 'cardnumber', 'id', 'npm', 'username', 'no']:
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
                                    description=f"Peserta Seminar: {event_title}"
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
                        succeeded=sent,
                        skipped=len(skipped_no_email),
                        failed_items=failed,
                        skipped_items=skipped_no_email,
                        message=f"Mengirim e-sertifikat ({processed}/{total}): {current_nim or '...'}",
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
    timestamp = models.DateTimeField(auto_now_add=True)
    action = models.CharField(max_length=100)
    duration_ms = models.FloatField(default=0)
    details = models.TextField(blank=True)
    
    class Meta:
        ordering = ['-timestamp']
        verbose_name = 'System Log'
        verbose_name_plural = 'System Logs'
        
    def __str__(self):
        return f"[{self.timestamp.strftime('%Y-%m-%d %H:%M:%S')}] {self.action} ({self.duration_ms}ms)"

# ==========================================
# PUBLIC API INTEGRATION
# ==========================================

import uuid

class APIKey(models.Model):
    name = models.CharField(max_length=100, help_text="Nama aplikasi/layanan yang menggunakan API ini")
    key = models.CharField(max_length=100, unique=True, default=uuid.uuid4, editable=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'API Key'
        verbose_name_plural = 'API Keys'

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
        default=1,
        verbose_name="Bulan Awal Semester 1",
        help_text="Bulan dimulainya semester pertama dalam setahun pada mode Otomatis Semester (misal: Januari atau Februari)."
    )
    semester_2_month = models.IntegerField(
        choices=MONTH_CHOICES,
        default=7,
        verbose_name="Bulan Awal Semester 2",
        help_text="Bulan dimulainya semester kedua dalam setahun pada mode Otomatis Semester (misal: Juli atau Agustus)."
    )
    yearly_reset_month = models.IntegerField(choices=MONTH_CHOICES, default=8, help_text="Jika memilih 'Otomatis Tahunan', pada tanggal 1 bulan apa reset dilakukan? (Default: Agustus)")
    manual_reset_date = models.DateField(null=True, blank=True, help_text="Jika memilih 'Manual', masukkan tanggal mulainya musim ini. Semua poin sebelum tanggal ini akan diabaikan.")

    wallet_reset_mode = models.CharField(
        max_length=20,
        choices=WALLET_RESET_MODE_CHOICES,
        default='auto_yearly',
        help_text="Pilih sistem kapan saldo poin penukaran merchandise (Shopping Wallet) di-reset menjadi 0."
    )
    wallet_yearly_reset_month = models.IntegerField(
        choices=MONTH_CHOICES,
        default=8,
        help_text="Jika memilih 'Otomatis Tahunan', pada tanggal 1 bulan apa saldo dompet di-reset? (Default: Agustus)"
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
    def _scheduled_reset_date(today, mode, yearly_month, semester_1_month=1, semester_2_month=7):
        """Compute scheduled period start date for auto_semester / auto_yearly modes."""
        if mode == 'auto_semester':
            m1, m2 = sorted([semester_1_month or 1, semester_2_month or 7])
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
            return cls._scheduled_reset_date(today, 'auto_semester', 8)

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
            return max(cls._scheduled_reset_date(today, 'auto_yearly', 8), default_floor)

        floor = config.wallet_start_date or default_floor
        mode = config.wallet_reset_mode

        if mode == 'never':
            return floor
        if mode == 'manual':
            return config.wallet_manual_reset_date or floor

        scheduled = cls._scheduled_reset_date(
            today,
            mode,
            config.wallet_yearly_reset_month or 8,
            config.semester_1_month,
            config.semester_2_month,
        )
        return max(scheduled, floor) if scheduled else floor

