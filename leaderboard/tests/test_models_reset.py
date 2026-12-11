from datetime import date
from unittest.mock import patch
from django.test import TestCase
from leaderboard.models import LeaderboardConfig, Reward, Member, RedemptionClaim


class WalletResetConfigTests(TestCase):
    def test_auto_yearly_respects_wallet_start_date_floor(self):
        # No config fallback: auto_yearly from 1 September (UMS academic year), above the 2026-08-01 floor
        with patch('leaderboard.models.date') as mock_date:
            mock_date.today.return_value = date(2026, 12, 1)
            mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
            self.assertEqual(LeaderboardConfig.get_active_wallet_reset_date(), date(2026, 9, 1))

        cfg = LeaderboardConfig.objects.create(
            reset_mode='auto_semester',
            wallet_reset_mode='auto_yearly',
            wallet_yearly_reset_month=8,
            wallet_start_date=date(2026, 8, 1),
        )
        with patch('leaderboard.models.date') as mock_date:
            mock_date.today.return_value = date(2026, 12, 1)
            mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
            # UMS default: Musim Gasal starts 1 September
            self.assertEqual(LeaderboardConfig.get_active_reset_date(), date(2026, 9, 1))
            self.assertEqual(LeaderboardConfig.get_active_wallet_reset_date(), date(2026, 8, 1))

        # Before yearly reset month -> uses previous year's reset month
        with patch('leaderboard.models.date') as mock_date:
            mock_date.today.return_value = date(2027, 5, 1)
            mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
            self.assertEqual(LeaderboardConfig.get_active_wallet_reset_date(), date(2026, 8, 1))

        # Floor overrides earlier scheduled date
        cfg.wallet_start_date = date(2026, 10, 1)
        cfg.save()
        with patch('leaderboard.models.date') as mock_date:
            mock_date.today.return_value = date(2026, 12, 1)
            mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
            self.assertEqual(LeaderboardConfig.get_active_wallet_reset_date(), date(2026, 10, 1))

        # auto_semester respects floor when semester start is earlier, and advances after floor
        cfg.wallet_reset_mode = 'auto_semester'
        cfg.wallet_start_date = date(2026, 10, 1)
        cfg.save()
        with patch('leaderboard.models.date') as mock_date:
            mock_date.today.return_value = date(2026, 12, 1)
            mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
            # Musim Gasal starts 2026-09-01, but the floor is later
            self.assertEqual(LeaderboardConfig.get_active_wallet_reset_date(), date(2026, 10, 1))

        with patch('leaderboard.models.date') as mock_date:
            mock_date.today.return_value = date(2027, 2, 15)
            mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
            # UMS default: Musim Genap starts 1 February
            self.assertEqual(LeaderboardConfig.get_active_wallet_reset_date(), date(2027, 2, 1))

    def test_never_mode_uses_wallet_start_date_and_manual_uses_manual_date(self):
        cfg = LeaderboardConfig.objects.create(
            wallet_reset_mode='never',
            wallet_start_date=date(2026, 8, 1),
            wallet_manual_reset_date=date(2026, 6, 15),
        )
        self.assertEqual(LeaderboardConfig.get_active_wallet_reset_date(), date(2026, 8, 1))

        cfg.wallet_reset_mode = 'manual'
        cfg.save()
        self.assertEqual(LeaderboardConfig.get_active_wallet_reset_date(), date(2026, 6, 15))

        cfg.wallet_manual_reset_date = None
        cfg.save()
        self.assertEqual(LeaderboardConfig.get_active_wallet_reset_date(), date(2026, 8, 1))

    def test_reward_image_url_and_claim_points_spent(self):
        reward = Reward.objects.create(name='Mug UMS', description='x', points_cost=50, stock=5)
        self.assertIsNone(reward.image_url)
        reward_with_img = Reward(name='Tumbler UMS', description='x', points_cost=100, stock=3, image='rewards/tumbler.png')
        self.assertEqual(reward_with_img.image_url, '/media/rewards/tumbler.png')

        member = Member.objects.create(member_id='L200220001', name='Budi')
        claim = RedemptionClaim.objects.create(code='UMS-REDEEM-TEST01', member=member, reward=reward, points_spent=50)
        self.assertEqual(claim.points_spent, 50)
        default_claim = RedemptionClaim.objects.create(code='UMS-REDEEM-TEST02', member=member, reward=reward)
        self.assertEqual(default_claim.points_spent, 0)

    def test_custom_semester_months_and_year_wraparound(self):
        cfg = LeaderboardConfig.objects.create(
            reset_mode='auto_semester',
            semester_1_month=2,
            semester_2_month=8,
        )
        with patch('leaderboard.models.date') as mock_date:
            mock_date.side_effect = lambda *a, **kw: date(*a, **kw)

            # Jan 2027 (before Feb) wraps back to Aug 2026
            mock_date.today.return_value = date(2027, 1, 15)
            self.assertEqual(LeaderboardConfig.get_active_reset_date(), date(2026, 8, 1))

            # Apr 2027 falls in Semester 1 (Feb 2027)
            mock_date.today.return_value = date(2027, 4, 10)
            self.assertEqual(LeaderboardConfig.get_active_reset_date(), date(2027, 2, 1))

            # Nov 2027 falls in Semester 2 (Aug 2027)
            mock_date.today.return_value = date(2027, 11, 20)
            self.assertEqual(LeaderboardConfig.get_active_reset_date(), date(2027, 8, 1))


class SeasonClampTests(TestCase):
    def test_filters_cannot_reach_before_season_start(self):
        from django.test import RequestFactory
        from leaderboard.views import get_date_range, clamp_to_season

        LeaderboardConfig.objects.create(reset_mode='manual', manual_reset_date=date(2026, 12, 11))
        rf = RequestFactory()

        # Filter bulan/semester yang mundur sebelum reset dipotong ke awal Musim
        self.assertEqual(
            get_date_range(rf.get('/', {'date_from': '2026-09-01', 'date_to': '2026-12-31'})),
            (date(2026, 12, 11), date(2026, 12, 31)),
        )
        # Filter tahun juga
        self.assertEqual(
            clamp_to_season(date(2026, 1, 1), date(2026, 12, 31)),
            (date(2026, 12, 11), date(2026, 12, 31)),
        )
        # Rentang setelah reset tidak berubah
        self.assertEqual(
            clamp_to_season(date(2026, 12, 15), date(2026, 12, 20)),
            (date(2026, 12, 15), date(2026, 12, 20)),
        )
