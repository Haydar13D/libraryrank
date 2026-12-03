from datetime import timedelta

from django.core.cache import cache
from django.core.management.base import BaseCommand
from django.utils import timezone

from leaderboard.models import (
    BadgeRule,
    LevelTier,
    Member,
    PointPolicy,
    PointTransaction,
    Reward,
    Seminar,
)


class Command(BaseCommand):
    help = "Seed idempotent dummy data for PointPolicy, LevelTier, BadgeRule, PointTransaction, Seminars, and Rewards."

    def handle(self, *args, **options):
        now = timezone.now()

        # 1. Point Policies (Kunjungan, Peminjaman, Seminar)
        policies = [
            ('visit', 10, True),
            ('borrow', 15, True),
            ('return_on_time', 5, True),
            ('seminar_register', 2, True),
            ('seminar_attend', 25, True),
        ]
        policy_count = 0
        for action_type, points, is_active in policies:
            _, created = PointPolicy.objects.update_or_create(
                action_type=action_type,
                defaults={'points': points, 'is_active': is_active},
            )
            if created:
                policy_count += 1

        # 2. Level Tiers (6 tingkatan literasi)
        tiers = [
            (1, 'Pemustaka Baru', 0, 99, '#64748B'),
            (2, 'Pembaca Aktif', 100, 249, '#2563EB'),
            (3, 'Penjelajah Pustaka', 250, 499, '#059669'),
            (4, 'Cendekia Literasi', 500, 899, '#2F3185'),
            (5, 'Duta Perpustakaan', 900, 1499, '#D97706'),
            (6, 'Maestro Literasi UMS', 1500, None, '#7C3AED'),
        ]
        tier_count = 0
        for level_num, name, min_xp, max_xp, color in tiers:
            _, created = LevelTier.objects.update_or_create(
                level_num=level_num,
                defaults={
                    'name': name,
                    'min_xp': min_xp,
                    'max_xp': max_xp,
                    'color': color,
                },
            )
            if created:
                tier_count += 1

        # 3. Badge Rules (6 lencana prestasi)
        badges = [
            (
                'WEEKLY_EXPLORER',
                'Pengunjung Mingguan',
                '🥇',
                '/static/img/ums-lib-light.png',
                '#2563EB',
                'Berkunjung ke perpustakaan minimal 3 kali dalam 7 hari terakhir.',
                'visits_week',
                3,
            ),
            (
                'MONTHLY_TOP10',
                'Top 10 Bulanan',
                '🥈',
                '/static/img/ums-lib-light.png',
                '#D97706',
                'Masuk jajaran 10 besar pengunjung teraktif bulan berjalan.',
                'visits_month_top10',
                10,
            ),
            (
                'BOOKWORM_SEMESTER',
                'Kutu Buku Semester',
                '📚',
                '/static/img/ums-lib-light.png',
                '#059669',
                'Meminjam minimal 5 buku sirkulasi dalam satu semester aktif.',
                'borrows_semester',
                5,
            ),
            (
                'REFERENCE_MASTER',
                'Kolektor Referensi',
                '📚',
                '/static/img/ums-lib-light.png',
                '#2F3185',
                'Meminjam minimal 15 buku referensi akademik dalam satu semester.',
                'borrows_semester',
                15,
            ),
            (
                'SEMINAR_PIONEER',
                'Pegiat Seminar Ilmiah',
                '🥉',
                '/static/img/ums-lib-light.png',
                '#7C3AED',
                'Hadir dan menyelesaikan minimal 2 agenda seminar atau workshop perpustakaan.',
                'custom',
                2,
            ),
            (
                'LITERACY_AMBASSADOR',
                'Pionir Literasi UMS',
                '🥇',
                '/static/img/ums-lib-light.png',
                '#0D9488',
                'Pemustaka teladan yang aktif berpartisipasi dalam program literasi kampus.',
                'custom',
                1,
            ),
        ]
        badge_count = 0
        for id_code, name, icon, image_url, color, desc, criteria_type, min_value in badges:
            _, created = BadgeRule.objects.update_or_create(
                id_code=id_code,
                defaults={
                    'name': name,
                    'icon': icon,
                    'image_url': image_url,
                    'color': color,
                    'desc': desc,
                    'criteria_type': criteria_type,
                    'min_value': min_value,
                },
            )
            if created:
                badge_count += 1

        # 4. Dummy Point Transactions (Kunjungan, Peminjaman, Seminar) for existing members
        sample_students = list(Member.objects.filter(role='student')[:6])
        sample_lecturers = list(Member.objects.filter(role='lecturer')[:3])
        sample_staff = list(Member.objects.filter(role='staff')[:3])
        target_members = sample_students + sample_lecturers + sample_staff

        tx_templates = [
            ('manual', 20, '[DUMMY] Poin XP Kunjungan Fisik Perpustakaan (2x Gate Scan)'),
            ('event', 30, '[DUMMY] Poin XP Peminjaman Koleksi Buku Akademik (2 Buku)'),
            ('seminar', 25, '[DUMMY] Poin XP Kehadiran Workshop Literasi & Sitasi'),
        ]
        tx_created = 0
        for idx, member in enumerate(target_members):
            for t_idx, (tx_type, base_amount, desc) in enumerate(tx_templates):
                amount = base_amount + ((len(target_members) - idx) * 5 if t_idx == 0 else 0)
                _, created = PointTransaction.objects.get_or_create(
                    cardnumber=member.member_id,
                    transaction_type=tx_type,
                    description=desc,
                    defaults={'amount': amount},
                )
                if created:
                    tx_created += 1

        # 5. Active Dummy Seminars (Upcoming & Open for Registration)
        seminars = [
            {
                'claim_code': 'UMS-SEM-DUMMY-01',
                'title': 'Klinik Penulisan Skripsi & Publikasi Jurnal Scopus',
                'category': 'workshop',
                'event_mode': 'hybrid',
                'speaker': 'Dr. Hendra Kusuma, M.Kom. & Tim Pustakawan UMS',
                'location': 'Auditorium Moh. Djazman Lt. 2 & Zoom Meeting',
                'description': 'Pendampingan praktis pencarian literatur Q1/Q2, manajemen sitasi Zotero/Mendeley, dan tata cara submit artikel ilmiah.',
                'date': now + timedelta(days=7),
                'registration_open': now - timedelta(days=2),
                'registration_close': now + timedelta(days=6),
                'points_register': 2,
                'points_attend': 30,
                'claim_code_active': True,
            },
            {
                'claim_code': 'UMS-SEM-DUMMY-02',
                'title': 'Bedah Buku & Literasi AI Produktif untuk Mahasiswa',
                'category': 'seminar',
                'event_mode': 'offline',
                'speaker': 'Nadia Rahmawati, M.I.Kom.',
                'location': 'Ruang Seminar Utama UPT Perpustakaan UMS',
                'description': 'Diskusi interaktif pemanfaatan riset berbasis AI secara etis dan efektif untuk tugas akhir dan riset kampus.',
                'date': now + timedelta(days=14),
                'registration_open': now - timedelta(days=1),
                'registration_close': now + timedelta(days=13),
                'points_register': 2,
                'points_attend': 25,
                'claim_code_active': False,
            },
        ]
        sem_created = 0
        for sem_data in seminars:
            code = sem_data.pop('claim_code')
            _, created = Seminar.objects.update_or_create(
                claim_code=code,
                defaults=sem_data,
            )
            if created:
                sem_created += 1

        # 6. Extra Dummy Rewards so the rail carousel (>2 items) can be tested live
        rewards = [
            ('Tumbler Stainless UMSLib', 'Tumbler insulasi panas/dingin edisi resmi UPT Perpustakaan UMS.', 150, 14),
            ('Totebag Kanvas Eksklusif', 'Totebag kanvas tebal bertema literasi kampus UMS.', 100, 28),
            ('Notebook Hardcover UMS', 'Buku catatan A5 hardcover dengan emboss logo UMS Library.', 75, 40),
        ]
        reward_created = 0
        for name, desc, cost, stock in rewards:
            _, created = Reward.objects.get_or_create(
                name=name,
                defaults={
                    'description': desc,
                    'points_cost': cost,
                    'stock': stock,
                    'is_active': True,
                },
            )
            if created:
                reward_created += 1

        cache.clear()
        self.stdout.write(
            self.style.SUCCESS(
                f"Seed selesai! "
                f"PointPolicy baru: {policy_count} (total {PointPolicy.objects.count()}), "
                f"LevelTier baru: {tier_count} (total {LevelTier.objects.count()}), "
                f"BadgeRule baru: {badge_count} (total {BadgeRule.objects.count()}), "
                f"PointTransaction baru: {tx_created} (total {PointTransaction.objects.count()}), "
                f"Seminar baru: {sem_created} (total {Seminar.objects.count()}), "
                f"Reward baru: {reward_created} (total {Reward.objects.count()})."
            )
        )
