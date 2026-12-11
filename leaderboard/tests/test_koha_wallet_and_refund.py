from contextlib import contextmanager
from datetime import date, datetime, time, timedelta as real_timedelta
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from leaderboard.koha_utils import get_live_member_detail, get_live_members
from leaderboard.models import (
    APIKey,
    LeaderboardConfig,
    Member,
    PointPolicy,
    PointTransaction,
    Reward,
)
from leaderboard.views import get_member_total_points


def daily_scans(date_from, n, hour=9):
    """n scan gate, satu per hari mulai date_from: masing-masing satu Kunjungan."""
    return [datetime.combine(date_from + real_timedelta(days=i), time(hour)) for i in range(n)]


class KohaWalletAndRefundTests(TestCase):
    def setUp(self):
        cache.clear()
        PointPolicy.objects.create(action_type='visit', points=2, is_active=True)
        PointPolicy.objects.create(action_type='borrow', points=5, is_active=True)
        LeaderboardConfig.objects.create(
            reset_mode='manual',
            manual_reset_date=date(2026, 11, 1),
            wallet_reset_mode='manual',
            wallet_manual_reset_date=date(2026, 8, 1),
            wallet_start_date=date(2026, 8, 1),
        )

    @contextmanager
    def _mock_koha_and_sat(self, sat_by_from, borrows_by_from, card='l200220001'):
        cursor = MagicMock()
        cursor._rows = []

        def execute_side_effect(sql, params=None):
            if 'FROM borrowers' in sql:
                cursor._rows = [(1, card, 'Ayu', '', 'STD1', 'CS', None, None, None, None)]
            elif 'FROM statistics' in sql and params:
                d_from = params[0]
                cursor._rows = [
                    (1, datetime.combine(d_from + real_timedelta(days=i), time(10)), 'issue')
                    for i in range(borrows_by_from.get(d_from, 0))
                ]
            else:
                cursor._rows = []

        cursor.execute.side_effect = execute_side_effect
        cursor.fetchall.side_effect = lambda: list(cursor._rows)

        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = cursor
        mock_conn.cursor.return_value.__exit__.return_value = False

        with patch('leaderboard.koha_utils.connections', {'koha': mock_conn}):
            with patch(
                'leaderboard.koha_utils._get_satellite_scans',
                side_effect=lambda df, dt: {
                    c: daily_scans(df, n) for c, n in sat_by_from.get(df, {}).items()
                },
            ):
                yield

    def test_refund_restores_available_p_without_inflating_total_p_and_normalizes_seminar(self):
        PointTransaction.objects.create(cardnumber='L200220001', amount=15, transaction_type='seminar', description='Sem 1')
        PointTransaction.objects.create(cardnumber='L200220001', amount=-50, transaction_type='redeem', description='Redeem')
        PointTransaction.objects.create(cardnumber='L200220001', amount=50, transaction_type='redeem', description='Refund')

        with self._mock_koha_and_sat({date(2026, 8, 1): {'L200220001': 10}}, {date(2026, 8, 1): 0}, card='l200220001'):
            members = get_live_members(date(2026, 8, 1), date.today(), search_q='L200220001')
        m = members[0]
        # 10 visits * 2 + 15 seminar = 35 gross XP; refund must NOT raise total_p above 35
        self.assertEqual(m['total_p'], 35)
        self.assertEqual(m['available_p'], 35)
        self.assertEqual(m['redeemed_p'], 0)
        self.assertEqual(m['s_cnt'], 1)

    def test_partial_refund_and_over_refund_clamped_to_zero(self):
        PointTransaction.objects.create(cardnumber='L200220001', amount=-50, transaction_type='redeem', description='Redeem')
        PointTransaction.objects.create(cardnumber='L200220001', amount=80, transaction_type='redeem', description='Over-refund')

        with self._mock_koha_and_sat({date(2026, 8, 1): {'L200220001': 10}}, {date(2026, 8, 1): 0}):
            members = get_live_members(date(2026, 8, 1), date.today(), search_q='L200220001')
        m = members[0]
        self.assertEqual(m['total_p'], 20)
        self.assertEqual(m['redeemed_p'], 0)
        self.assertEqual(m['available_p'], 20)

    def test_detail_wallet_ignores_dashboard_date_filter_and_adds_metadata(self):
        # 5 visits in Aug..Nov (10 XP), 2 visits in Nov..Dec (4 XP)
        tx = PointTransaction.objects.create(cardnumber='L200220001', amount=20, transaction_type='seminar', description='Aug Sem')
        sept = timezone.make_aware(datetime(2026, 9, 1, 12, 0))
        PointTransaction.objects.filter(pk=tx.pk).update(created_at=sept, occurred_at=sept)
        with self._mock_koha_and_sat(
            {date(2026, 8, 1): {'L200220001': 5}, date(2026, 11, 1): {'L200220001': 2}},
            {date(2026, 8, 1): 0, date(2026, 11, 1): 0},
        ):
            with patch('leaderboard.views.date') as vd, patch('leaderboard.koha_utils.datetime') as kdt:
                vd.today.return_value = date(2026, 12, 1)
                kdt.date.today.return_value = date(2026, 12, 1)
                kdt.timedelta = real_timedelta
                detail = get_live_member_detail('L200220001', date(2026, 11, 1), date(2026, 12, 1))
                wallet_pts = get_member_total_points('L200220001')
                # Verify cached leaderboard dict was not mutated in place by get_live_member_detail
                cached_list = get_live_members(date(2026, 11, 1), date(2026, 12, 1), search_q='L200220001')

        self.assertEqual(detail['total_p'], 4)
        self.assertEqual(detail['available_p'], 30)  # 5*2 + 20 from wallet date 2026-08-01
        self.assertEqual(wallet_pts, 30)
        self.assertEqual(detail['leaderboard_reset_date'], '2026-11-01')
        self.assertEqual(detail['wallet_reset_date'], '2026-08-01')
        self.assertEqual(detail['wallet_reset_mode'], 'manual')
        self.assertNotIn('recent_borrows', cached_list[0])
        self.assertEqual(cached_list[0]['available_p'], 4)

    def test_integration_redeem_stores_points_spent(self):
        Member.objects.create(member_id='L200220001', name='Ayu')
        reward = Reward.objects.create(name='Tumbler', description='x', points_cost=20, stock=3)
        api_key = APIKey.objects.create(name='KioskApp', is_active=True)
        with patch('leaderboard.integration_views.get_member_total_points', return_value=50):
            resp = self.client.post(
                '/api/v1/redeem/',
                data={'member_id': 'L200220001', 'reward_id': reward.id},
                content_type='application/json',
                HTTP_X_API_KEY=str(api_key.key),
            )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(reward.redemptions.first().points_spent, 20)

    # ── Aturan hitung XP (lihat GLOSSARY.md) ─────────────────────────────────

    def test_manual_penalty_reduces_klasemen_xp_and_wallet(self):
        PointTransaction.objects.create(cardnumber='L200220001', amount=15, transaction_type='seminar', description='Sem 1')
        PointTransaction.objects.create(cardnumber='L200220001', amount=-20, transaction_type='manual', description='Penalti')

        with self._mock_koha_and_sat({date(2026, 8, 1): {'L200220001': 10}}, {}):
            m = get_live_members(date(2026, 8, 1), date.today(), search_q='L200220001')[0]
        self.assertEqual(m['total_p'], 15)  # 10*2 + 15 - 20
        self.assertEqual(m['redeemed_p'], 0)
        self.assertEqual(m['available_p'], 15)

    def test_refund_from_previous_wallet_period_adds_to_wallet_only(self):
        PointTransaction.objects.create(cardnumber='L200220001', amount=40, transaction_type='refund', description='Refund klaim lama')

        with self._mock_koha_and_sat({date(2026, 8, 1): {'L200220001': 5}}, {}):
            m = get_live_members(date(2026, 8, 1), date.today(), search_q='L200220001')[0]
        self.assertEqual(m['total_p'], 10)
        self.assertEqual(m['available_p'], 50)

    def test_seminar_only_member_appears_in_klasemen(self):
        Member.objects.create(member_id='L200220099', name='Sinta')
        PointTransaction.objects.create(cardnumber='L200220099', amount=15, transaction_type='seminar', description='Kehadiran Seminar: X')

        with self._mock_koha_and_sat({}, {}):
            members = get_live_members(date(2026, 8, 1), date.today())
        self.assertEqual([m['id'] for m in members], ['L200220099'])
        self.assertEqual(members[0]['total_p'], 15)
        self.assertEqual(members[0]['s_cnt'], 1)

    def test_seminar_only_koha_patron_without_local_member_appears_in_klasemen(self):
        PointTransaction.objects.create(cardnumber='L200220077', amount=15, transaction_type='seminar', description='Kehadiran Seminar: X')

        with self._mock_koha_and_sat({}, {}, card='L200220077'):
            members = get_live_members(date(2026, 8, 1), date.today())
        self.assertEqual([m['id'] for m in members], ['L200220077'])
        self.assertEqual(members[0]['name'], 'Ayu')
        self.assertEqual(members[0]['total_p'], 15)

    def test_same_title_seminars_count_separately_and_follow_seminar_date(self):
        from leaderboard.models import Seminar, SeminarRegistration

        def _seminar(day):
            when = timezone.make_aware(datetime.combine(day, time(9)))
            return Seminar.objects.create(
                title='Literasi Informasi', speaker='Spk', date=when,
                registration_open=when - real_timedelta(days=7), registration_close=when,
            )

        in_season_1 = _seminar(date(2026, 9, 10))
        in_season_2 = _seminar(date(2026, 10, 10))
        previous_season = _seminar(date(2026, 7, 10))
        for sem in (in_season_1, in_season_2, previous_season):
            SeminarRegistration.objects.create(seminar=sem, member_id='L200220001', status='attended')

        # Daftar hadir seminar Juli baru di-upload sekarang: XP tetap milik Musim seminar itu
        PointTransaction.objects.create(
            cardnumber='L200220001', amount=15, transaction_type='seminar',
            description='Peserta Seminar: Literasi Informasi', occurred_at=previous_season.date,
        )

        with self._mock_koha_and_sat({}, {}):
            m = get_live_members(date(2026, 8, 1), date.today(), search_q='L200220001')[0]
        self.assertEqual(m['s_cnt'], 2)
        self.assertEqual(m['total_p'], 0)


class CountVisitsTests(TestCase):
    def _at(self, hhmm, day=1):
        h, mnt = map(int, hhmm.split(':'))
        return datetime(2026, 9, day, h, mnt)

    def test_returning_after_gap_counts_as_new_visit(self):
        from leaderboard.koha_utils import count_visits

        # Pagi ke perpus, keluar-masuk sebentar, kuliah, lalu kembali siang
        scans = [self._at('07:30'), self._at('09:00'), self._at('09:40'), self._at('13:00')]
        self.assertEqual(count_visits(scans), 2)

    def test_gap_is_measured_from_last_counted_visit(self):
        from leaderboard.koha_utils import count_visits

        scans = [self._at('08:00'), self._at('10:00'), self._at('11:00'), self._at('14:30')]
        self.assertEqual(count_visits(scans), 3)  # 08:00, 11:00, 14:30

    def test_gate_corner_and_circulation_merge_into_one_stream(self):
        from leaderboard.koha_utils import count_visits

        gate = [self._at('08:00')]
        corner = [self._at('08:05')]
        circulation = [self._at('08:20')]
        self.assertEqual(count_visits(gate + corner + circulation), 1)

    def test_no_daily_cap(self):
        from leaderboard.koha_utils import count_visits

        scans = [self._at(t) for t in ('08:00', '11:00', '14:00', '17:00', '20:00')]
        self.assertEqual(count_visits(scans), 5)

    def test_aware_and_naive_timestamps_are_comparable(self):
        from leaderboard.koha_utils import count_visits

        aware = timezone.make_aware(self._at('08:00'))
        self.assertEqual(count_visits([aware, self._at('08:30'), self._at('12:00')]), 2)


class DailyVisitsChartTests(TestCase):
    def test_chart_uses_same_visit_rule_and_matches_klasemen_total(self):
        from leaderboard.koha_utils import get_live_daily_visits

        monday = date(2026, 9, 7)
        scans = {
            'L200220001': [
                datetime.combine(monday, time(7, 30)),
                datetime.combine(monday, time(9, 0)),   # < 3 jam: bukan Kunjungan baru
                datetime.combine(monday, time(13, 0)),  # Kunjungan ke-2 hari Senin
            ],
        }
        circ_cursor = MagicMock()
        circ_cursor.fetchall.return_value = [(1, datetime.combine(monday + real_timedelta(days=1), time(10)), 'issue')]
        conn = MagicMock()
        conn.cursor.return_value.__enter__.return_value = circ_cursor

        members = [{'id': 'L200220001', 'borrowernumber': 1, 'v_cnt': 3}]
        with patch('leaderboard.koha_utils._get_satellite_scans', return_value=scans), \
             patch('leaderboard.koha_utils.connections', {'koha': conn}):
            daily = get_live_daily_visits(monday, monday + real_timedelta(days=6), members)

        self.assertEqual(daily, [2, 1, 0, 0, 0, 0, 0])
        self.assertEqual(sum(daily), members[0]['v_cnt'])
