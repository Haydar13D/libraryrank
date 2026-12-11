import json
import re
import tempfile
from contextlib import contextmanager
from datetime import date, datetime, time as dt_time, timedelta as real_timedelta
from io import BytesIO
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, RequestFactory, TestCase, TransactionTestCase, override_settings
from PIL import Image
from django.urls import reverse
from django.utils import timezone

from leaderboard.context_processors import cas_settings
from leaderboard.models import (
    APIKey,
    SEMINAR_CLAIM_CODE_CHARS,
    Faculty,
    LeaderboardConfig,
    Member,
    PointPolicy,
    PointTransaction,
    RedemptionClaim,
    Reward,
    Seminar,
    SeminarRegistration,
    SeminarUpload,
)
from leaderboard.views import (
    _get_koha_primary_email,
    _resolve_authenticated_member,
    _sync_single_member_from_koha,
)

User = get_user_model()


def _mock_koha_single_row(row):
    cursor = MagicMock()
    cursor.fetchone.return_value = row
    mock_conn = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = cursor
    mock_conn.cursor.return_value.__exit__.return_value = False
    return mock_conn, cursor


class RedeemFlowTests(TestCase):
    def setUp(self):
        cache.clear()
        mail.outbox = []
        PointPolicy.objects.create(action_type='visit', points=2, is_active=True)
        PointPolicy.objects.create(action_type='borrow', points=5, is_active=True)
        LeaderboardConfig.objects.create(
            reset_mode='manual',
            manual_reset_date=date(2026, 11, 1),
            wallet_reset_mode='manual',
            wallet_manual_reset_date=date(2026, 8, 1),
            wallet_start_date=date(2026, 8, 1),
            allow_librarians_to_redeem=True,
        )

    @contextmanager
    def _mock_koha_and_sat_for_points(self, card='L200220001', visits_by_from=None, borrows_by_from=None):
        visits_by_from = visits_by_from or {}
        borrows_by_from = borrows_by_from or {}
        cursor = MagicMock()
        cursor._rows = []

        def execute_side_effect(sql, params=None):
            if 'FROM borrowers' in sql:
                cursor._rows = [(1, card, 'Ayu', '', 'STD1', 'CS', None, None, None, None)]
            elif 'FROM statistics' in sql and params:
                d_from = params[0]
                cursor._rows = [
                    (1, datetime.combine(d_from + real_timedelta(days=i), dt_time(10)), 'issue')
                    for i in range(borrows_by_from.get(d_from, 0))
                ]
            else:
                cursor._rows = []

        cursor.execute.side_effect = execute_side_effect
        cursor.fetchall.side_effect = lambda: list(cursor._rows)
        cursor.fetchone.return_value = None

        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = cursor
        mock_conn.cursor.return_value.__exit__.return_value = False

        with patch('leaderboard.koha_utils.connections', {'koha': mock_conn}):
            with patch(
                'leaderboard.koha_utils._get_satellite_scans',
                side_effect=lambda df, dt: {
                    c: [datetime.combine(df + real_timedelta(days=i), dt_time(9)) for i in range(n)]
                    for c, n in visits_by_from.get(df, {}).items()
                },
            ):
                yield

    def test_anonymous_redeem_returns_401_login_required(self):
        reward = Reward.objects.create(name='Tumbler', description='x', points_cost=40, stock=2)
        resp = self.client.post(
            '/api/redeem/submit/',
            data={'reward_id': reward.id},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 401)
        data = resp.json()
        self.assertFalse(data['success'])
        self.assertTrue(data.get('login_required'))

        claims_resp = self.client.get('/api/redeem/my-claims/')
        self.assertEqual(claims_resp.status_code, 401)

    def test_authenticated_redeem_deducts_once_records_points_spent_and_handles_empty_koha_email(self):
        user = User.objects.create_user(username='L200220001', email='')
        member = Member.objects.create(member_id='L200220001', name='Ayu', email='', user=user)
        reward = Reward.objects.create(name='Tumbler UMS', description='x', points_cost=40, stock=2)
        self.client.force_login(user)

        koha_conn, _ = _mock_koha_single_row(('',))
        with patch('leaderboard.views.get_member_total_points', return_value=100):
            with patch('leaderboard.views.connections', {'koha': koha_conn}):
                resp = self.client.post(
                    '/api/redeem/submit/',
                    data={'reward_id': reward.id},
                    content_type='application/json',
                )

        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertTrue(payload['success'])
        self.assertEqual(payload['reward_name'], 'Tumbler UMS')
        self.assertEqual(payload['points_cost'], 40)
        self.assertEqual(payload['remaining_points'], 60)
        self.assertTrue(payload['code'].startswith('UMS-REDEEM-'))

        self.assertEqual(RedemptionClaim.objects.count(), 1)
        claim = RedemptionClaim.objects.first()
        self.assertEqual(claim.member, member)
        self.assertEqual(claim.points_spent, 40)
        self.assertEqual(claim.status, 'pending')

        redeem_txs = PointTransaction.objects.filter(transaction_type='redeem')
        self.assertEqual(redeem_txs.count(), 1)
        self.assertEqual(redeem_txs.first().amount, -40)

        reward.refresh_from_db()
        self.assertEqual(reward.stock, 1)
        self.assertEqual(len(mail.outbox), 0)

    def test_authenticated_redeem_sends_confirmation_to_live_koha_primary_email(self):
        user = User.objects.create_user(username='L200220002', email='')
        Member.objects.create(
            member_id='L200220002',
            name='Budi',
            email='l200220002@student.ums.ac.id',
            user=user,
        )
        reward = Reward.objects.create(name='Totebag UMS', description='x', points_cost=30, stock=5)
        self.client.force_login(user)

        koha_conn, _ = _mock_koha_single_row((' real.user@ums.ac.id ',))
        with patch('leaderboard.views.get_member_total_points', return_value=100):
            with patch('leaderboard.views.connections', {'koha': koha_conn}):
                resp = self.client.post(
                    '/api/redeem/submit/',
                    data={'reward_id': reward.id},
                    content_type='application/json',
                )

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['real.user@ums.ac.id'])

    def test_redeem_succeeds_even_if_smtp_send_fails(self):
        user = User.objects.create_user(username='L200220020', email='')
        Member.objects.create(member_id='L200220020', name='Sari', email='', user=user)
        reward = Reward.objects.create(name='Sticker', description='x', points_cost=10, stock=3)
        self.client.force_login(user)

        koha_conn, _ = _mock_koha_single_row(('sari@ums.ac.id',))
        with patch('leaderboard.views.get_member_total_points', return_value=50):
            with patch('leaderboard.views.connections', {'koha': koha_conn}):
                with patch('leaderboard.views.send_mail', side_effect=RuntimeError('SMTP down')):
                    resp = self.client.post(
                        '/api/redeem/submit/',
                        data={'reward_id': reward.id},
                        content_type='application/json',
                    )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()['success'])
        self.assertEqual(RedemptionClaim.objects.count(), 1)

    def test_my_claims_returns_only_logged_in_members_claims(self):
        user_a = User.objects.create_user(username='L200220010')
        user_b = User.objects.create_user(username='L200220011')
        member_a = Member.objects.create(member_id='L200220010', name='User A', user=user_a)
        member_b = Member.objects.create(member_id='L200220011', name='User B', user=user_b)
        reward = Reward.objects.create(name='Mug', description='x', points_cost=25, stock=10)

        claim_a = RedemptionClaim.objects.create(
            code='UMS-REDEEM-AAAA01',
            member=member_a,
            reward=reward,
            points_spent=25,
            status='pending',
        )
        RedemptionClaim.objects.create(
            code='UMS-REDEEM-BBBB01',
            member=member_b,
            reward=reward,
            points_spent=25,
            status='claimed',
            claimed_at=timezone.now(),
        )

        self.client.force_login(user_a)
        resp = self.client.get('/api/redeem/my-claims/')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['success'])
        self.assertEqual(len(data['claims']), 1)
        c = data['claims'][0]
        self.assertEqual(c['code'], claim_a.code)
        self.assertEqual(c['reward_name'], 'Mug')
        self.assertEqual(c['points_spent'], 25)
        self.assertEqual(c['status'], 'pending')
        self.assertIn('status_display', c)
        self.assertIsNotNone(c['created_at'])
        self.assertIsNone(c['claimed_at'])

    def test_old_otp_endpoints_return_410(self):
        resp_req = self.client.post('/api/redeem/request-otp/', data={'member_id': 'L200220001', 'reward_id': 1})
        self.assertEqual(resp_req.status_code, 410)
        self.assertFalse(resp_req.json()['success'])

        resp_conf = self.client.post('/api/redeem/confirm/', data={'member_id': 'L200220001', 'otp': '123456'})
        self.assertEqual(resp_conf.status_code, 410)
        self.assertFalse(resp_conf.json()['success'])

    def test_wallet_date_enforcement_and_insufficient_balance(self):
        cfg = LeaderboardConfig.get_config()
        cfg.manual_reset_date = date(2026, 11, 1)
        cfg.wallet_manual_reset_date = date(2026, 11, 15)
        cfg.save()

        user = User.objects.create_user(username='L200220001')
        Member.objects.create(member_id='L200220001', name='Ayu', user=user)
        reward = Reward.objects.create(name='Hoodie', description='x', points_cost=50, stock=2)
        self.client.force_login(user)

        # 100 XP on Nov 5 (within leaderboard Nov 1, BEFORE wallet Nov 15)
        tx_old = PointTransaction.objects.create(
            cardnumber='L200220001', amount=100, transaction_type='seminar', description='Before wallet reset'
        )
        PointTransaction.objects.filter(pk=tx_old.pk).update(
            created_at=timezone.make_aware(datetime(2026, 11, 5, 10, 0)), occurred_at=timezone.make_aware(datetime(2026, 11, 5, 10, 0))
        )
        # 10 XP on Nov 20 (AFTER wallet Nov 15)
        tx_new = PointTransaction.objects.create(
            cardnumber='L200220001', amount=10, transaction_type='seminar', description='After wallet reset'
        )
        PointTransaction.objects.filter(pk=tx_new.pk).update(
            created_at=timezone.make_aware(datetime(2026, 11, 20, 10, 0)), occurred_at=timezone.make_aware(datetime(2026, 11, 20, 10, 0))
        )

        koha_conn, _ = _mock_koha_single_row(('',))
        with self._mock_koha_and_sat_for_points(card='L200220001'):
            with patch('leaderboard.views.connections', {'koha': koha_conn}):
                with patch('leaderboard.views.date') as vd, patch('leaderboard.koha_utils.datetime') as kdt:
                    vd.today.return_value = date(2026, 12, 1)
                    kdt.date.today.return_value = date(2026, 12, 1)
                    kdt.timedelta = real_timedelta

                    # Querying with a custom leaderboard filter must NOT bypass wallet_manual_reset_date
                    resp_fail = self.client.post(
                        '/api/redeem/submit/?date_from=2026-11-01&date_to=2026-12-01',
                        data={'reward_id': reward.id},
                        content_type='application/json',
                    )
                    self.assertEqual(resp_fail.status_code, 400)
                    self.assertEqual(RedemptionClaim.objects.count(), 0)

                    # Moving wallet_manual_reset_date to Nov 1 makes the 110 XP redeemable
                    cfg.wallet_manual_reset_date = date(2026, 11, 1)
                    cfg.save()
                    cache.clear()

                    resp_ok = self.client.post(
                        '/api/redeem/submit/',
                        data={'reward_id': reward.id},
                        content_type='application/json',
                    )
                    self.assertEqual(resp_ok.status_code, 200)
                    self.assertEqual(resp_ok.json()['remaining_points'], 60)
                    self.assertEqual(RedemptionClaim.objects.count(), 1)

    def test_allow_librarians_to_redeem_false_blocks_librarian(self):
        cfg = LeaderboardConfig.get_config()
        cfg.allow_librarians_to_redeem = False
        cfg.save()

        user = User.objects.create_user(username='LIB001', is_staff=True)
        Member.objects.create(member_id='LIB001', name='Ani Pustakawan', role='staff', user=user)
        reward = Reward.objects.create(name='Mug', description='x', points_cost=10, stock=2)
        self.client.force_login(user)

        with patch('leaderboard.views.get_patron_category', return_value='LIBRARIAN'):
            resp = self.client.post(
                '/api/redeem/submit/',
                data={'reward_id': reward.id},
                content_type='application/json',
            )
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(resp.json()['success'])
        self.assertEqual(RedemptionClaim.objects.count(), 0)

    def test_invalid_reward_id_and_stock_race_protection(self):
        user = User.objects.create_user(username='L200220003')
        Member.objects.create(member_id='L200220003', name='Citra', user=user)
        reward = Reward.objects.create(name='Pin', description='x', points_cost=10, stock=1)
        self.client.force_login(user)

        # Invalid reward_id inputs -> 400
        for bad_payload in [{}, {'reward_id': 'abc'}, {'reward_id': True}, {'reward_id': -1}]:
            resp_bad = self.client.post(
                '/api/redeem/submit/',
                data=bad_payload,
                content_type='application/json',
            )
            self.assertEqual(resp_bad.status_code, 400)

        # Simulate concurrent stock depletion inside select_for_update
        empty_locked = Reward(id=reward.id, name='Pin', description='x', points_cost=10, stock=0, is_active=True)
        mock_qs = MagicMock()
        mock_qs.filter.return_value.first.return_value = empty_locked

        with patch('leaderboard.views.get_member_total_points', return_value=100):
            with patch('leaderboard.views.Reward.objects.select_for_update', return_value=mock_qs):
                resp_race = self.client.post(
                    '/api/redeem/submit/',
                    data={'reward_id': reward.id},
                    content_type='application/json',
                )
        self.assertEqual(resp_race.status_code, 400)
        self.assertEqual(RedemptionClaim.objects.count(), 0)
        self.assertEqual(PointTransaction.objects.filter(transaction_type='redeem').count(), 0)

    def test_csrf_is_enforced_on_redeem_submit(self):
        user = User.objects.create_user(username='L200220004')
        Member.objects.create(member_id='L200220004', name='Dani', user=user)
        reward = Reward.objects.create(name='Pin', description='x', points_cost=10, stock=1)

        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(user)
        resp = csrf_client.post(
            '/api/redeem/submit/',
            data={'reward_id': reward.id},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 403)

    def test_sync_and_resolve_member_and_ignore_fabricated_email(self):
        Faculty.objects.create(name='Fakultas Teknik', code='ENG')
        user = User.objects.create_user(username='budi.dosen', email='')
        koha_conn, _ = _mock_koha_single_row(('06123456', 'Santoso', 'Budi', 'TC1', 'ENG', ''))

        with patch('leaderboard.views.connections', {'koha': koha_conn}):
            member = _resolve_authenticated_member(user)

        self.assertIsNotNone(member)
        self.assertEqual(member.member_id, '06123456')
        self.assertEqual(member.user, user)
        self.assertIsNone(member.email)

        # Calling sync again safely returns existing member without duplicate IntegrityError
        with patch('leaderboard.views.connections', {'koha': koha_conn}):
            existing = _sync_single_member_from_koha('budi.dosen')
        self.assertEqual(existing.pk, member.pk)

        # Legacy fabricated email is ignored when Koha returns empty email
        legacy_member = Member.objects.create(
            member_id='L200220099',
            name='Legacy',
            email='l200220099@student.ums.ac.id',
        )
        empty_koha, _ = _mock_koha_single_row(('',))
        with patch('leaderboard.views.connections', {'koha': empty_koha}):
            resolved_email = _get_koha_primary_email('L200220099', fallback_member=legacy_member)
        self.assertIsNone(resolved_email)

        # Authoritative empty Koha email does not fall back to stale user/member email
        stale_user = User.objects.create_user(username='L200220098', email='stale@ums.ac.id')
        stale_member = Member.objects.create(
            member_id='L200220098',
            name='Stale',
            email='stale@ums.ac.id',
            user=stale_user,
        )
        with patch('leaderboard.views.connections', {'koha': empty_koha}):
            cleared_email = _get_koha_primary_email(
                'L200220098',
                fallback_member=stale_member,
                fallback_user=stale_user,
            )
        self.assertIsNone(cleared_email)

        # Unreachable Koha DB falls back to non-fabricated user/member email
        err_koha = MagicMock()
        err_koha.cursor.return_value.__enter__.side_effect = RuntimeError('Koha DB unreachable')
        with patch('leaderboard.views.connections', {'koha': err_koha}):
            fallback_email = _get_koha_primary_email(
                'L200220098',
                fallback_member=stale_member,
                fallback_user=stale_user,
            )
        self.assertEqual(fallback_email, 'stale@ums.ac.id')

    def test_context_processor_exposes_auth_member_data_and_login_url(self):
        factory = RequestFactory()
        user = User.objects.create_user(username='L200220001')
        Member.objects.create(member_id='L200220001', name='Ayu Pratama', role='student', user=user)

        with override_settings(CAS_LOCAL_DEV=True):
            req = factory.get('/')
            req.user = user
            ctx = cas_settings(req)
            self.assertEqual(ctx['AUTH_LOGIN_URL'], '/accounts/dev-login/?next=/')
            self.assertTrue(ctx['auth_member_data']['isAuthenticated'])
            self.assertEqual(ctx['auth_member_data']['memberId'], 'L200220001')
            self.assertEqual(ctx['auth_member_data']['name'], 'Ayu Pratama')
            self.assertEqual(ctx['auth_member_data']['role'], 'student')
            self.assertFalse(ctx['auth_member_data']['isLibrarian'])
            self.assertEqual(ctx['auth_member_data']['loginUrl'], '/accounts/dev-login/?next=/')
            self.assertEqual(ctx['auth_member_data']['logoutUrl'], '/accounts/dev-logout/')

        with override_settings(CAS_LOCAL_DEV=False):
            from django.contrib.auth.models import AnonymousUser

            req_anon = factory.get('/')
            req_anon.user = AnonymousUser()
            ctx_anon = cas_settings(req_anon)
            self.assertEqual(ctx_anon['AUTH_LOGIN_URL'], '/accounts/login/?next=/')
            self.assertFalse(ctx_anon['auth_member_data']['isAuthenticated'])
            self.assertEqual(ctx_anon['auth_member_data']['memberId'], '')
            self.assertEqual(ctx_anon['auth_member_data']['loginUrl'], '/accounts/login/?next=/')
            self.assertEqual(ctx_anon['auth_member_data']['logoutUrl'], '/accounts/logout/?next=/')

    def test_sequential_redeem_prevents_negative_balance_and_locks_member(self):
        user = User.objects.create_user(username='L200220030')
        member = Member.objects.create(member_id='L200220030', name='Rani', user=user)
        reward = Reward.objects.create(name='Backpack', description='x', points_cost=60, stock=5)
        tx = PointTransaction.objects.create(
            cardnumber='L200220030', amount=100, transaction_type='seminar', description='Earned 100'
        )
        PointTransaction.objects.filter(pk=tx.pk).update(
            created_at=timezone.make_aware(datetime(2026, 11, 20, 10, 0)), occurred_at=timezone.make_aware(datetime(2026, 11, 20, 10, 0))
        )
        self.client.force_login(user)

        koha_conn, _ = _mock_koha_single_row(('',))
        orig_member_sfu = Member.objects.select_for_update
        with self._mock_koha_and_sat_for_points(card='L200220030'):
            with patch('leaderboard.views.connections', {'koha': koha_conn}):
                fixed_now = timezone.make_aware(datetime(2026, 11, 25, 10, 0))
                with patch('leaderboard.views.date') as vd, \
                     patch('leaderboard.koha_utils.datetime') as kdt, \
                     patch('django.utils.timezone.now', return_value=fixed_now):
                    vd.today.return_value = date(2026, 12, 1)
                    kdt.date.today.return_value = date(2026, 12, 1)
                    kdt.timedelta = real_timedelta

                    with patch('leaderboard.views.Member.objects.select_for_update', wraps=orig_member_sfu) as mock_sfu:
                        resp1 = self.client.post(
                            '/api/redeem/submit/',
                            data={'reward_id': reward.id},
                            content_type='application/json',
                        )
                        self.assertEqual(resp1.status_code, 200)
                        self.assertEqual(resp1.json()['remaining_points'], 40)
                        mock_sfu.assert_called_once()

                    # Warm a stale lm_* cache with an outdated 100 balance to confirm atomic lock invalidates it
                    import hashlib
                    from leaderboard.views import get_member_total_points
                    cfg = LeaderboardConfig.get_config()
                    stale_key = "lm_" + hashlib.md5(
                        f"{date(2026, 8, 1)}|{date(2026, 12, 1)}|L200220030|{cfg.show_librarians_in_leaderboard}|{cfg.excluded_cardnumbers}".encode()
                    ).hexdigest()
                    cache.set(stale_key, [{'id': 'L200220030', 'available_p': 100, 'total_p': 100}], 300)

                    resp2 = self.client.post(
                        '/api/redeem/submit/',
                        data={'reward_id': reward.id},
                        content_type='application/json',
                    )
                    self.assertEqual(resp2.status_code, 400)
                    self.assertFalse(resp2.json()['success'])
                    self.assertEqual(RedemptionClaim.objects.filter(member=member).count(), 1)
                    self.assertEqual(PointTransaction.objects.filter(cardnumber='L200220030', transaction_type='redeem').count(), 1)
                    self.assertEqual(get_member_total_points('L200220030'), 40)

    def test_resolve_authenticated_member_refuses_cross_user_member(self):
        owner = User.objects.create_user(username='owner_cas')
        attacker = User.objects.create_user(username='L200220040')
        Member.objects.create(member_id='L200220040', name='Real Owner', user=owner)

        self.assertIsNone(_resolve_authenticated_member(attacker))

    def test_sync_single_member_skips_borrowernumber_for_non_numeric_keys(self):
        koha_conn, cursor = _mock_koha_single_row(None)
        with patch('leaderboard.views.connections', {'koha': koha_conn}):
            _sync_single_member_from_koha('budi.dosen')
        sql_alpha, params_alpha = cursor.execute.call_args[0]
        self.assertNotIn('borrowernumber', sql_alpha)
        self.assertEqual(params_alpha, ['BUDI.DOSEN', 'BUDI.DOSEN'])

        koha_conn_num, cursor_num = _mock_koha_single_row(None)
        with patch('leaderboard.views.connections', {'koha': koha_conn_num}):
            _sync_single_member_from_koha('12345')
        sql_num, params_num = cursor_num.execute.call_args[0]
        self.assertIn('OR borrowernumber = %s', sql_num)
        self.assertEqual(params_num, ['12345', '12345', 12345])

    def test_internal_error_during_redeem_returns_generic_500(self):
        user = User.objects.create_user(username='L200220050')
        Member.objects.create(member_id='L200220050', name='Eka', user=user)
        reward = Reward.objects.create(name='Sticker', description='x', points_cost=10, stock=2)
        self.client.force_login(user)

        with patch('leaderboard.views.get_member_total_points', side_effect=RuntimeError('secret internal DB details')):
            resp = self.client.post(
                '/api/redeem/submit/',
                data={'reward_id': reward.id},
                content_type='application/json',
            )
        self.assertEqual(resp.status_code, 500)
        body = resp.json()
        self.assertFalse(body['success'])
        self.assertNotIn('secret internal DB details', body['error'])


class AdminClaimAndConfigTests(TestCase):
    def setUp(self):
        cache.clear()
        self.staff_user = User.objects.create_user(
            username='admin_lib',
            password='pw',
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(self.staff_user)

    def test_process_claim_does_not_deduct_points_twice_and_clears_cache(self):
        member = Member.objects.create(member_id='L200220101', name='Sinta')
        reward = Reward.objects.create(name='Tumbler', description='x', points_cost=50, stock=3)
        PointTransaction.objects.create(
            cardnumber=member.member_id,
            amount=-50,
            transaction_type='redeem',
            description='Redeem Poin: Tumbler',
        )
        claim = RedemptionClaim.objects.create(
            code='UMS-REDEEM-PROC01',
            member=member,
            reward=reward,
            points_spent=50,
            status='pending',
        )

        cache.set('admin_test_cache_key', 'warm', 300)
        url = reverse('admin:process_redemption_claim', args=[claim.id])
        self.assertEqual(self.client.get(url).status_code, 405)
        resp = self.client.post(url)

        self.assertEqual(resp.status_code, 302)
        claim.refresh_from_db()
        self.assertEqual(claim.status, 'claimed')
        self.assertIsNotNone(claim.claimed_at)
        self.assertEqual(PointTransaction.objects.filter(transaction_type='redeem').count(), 1)
        self.assertIsNone(cache.get('admin_test_cache_key'))

    def test_reject_claim_refunds_original_points_spent_even_if_reward_price_changed(self):
        member = Member.objects.create(member_id='L200220102', name='Bima')
        reward = Reward.objects.create(name='Hoodie', description='x', points_cost=50, stock=4)
        PointTransaction.objects.create(
            cardnumber=member.member_id,
            amount=-50,
            transaction_type='redeem',
            description='Redeem Poin: Hoodie',
        )
        claim = RedemptionClaim.objects.create(
            code='UMS-REDEEM-REJ001',
            member=member,
            reward=reward,
            points_spent=50,
            status='pending',
        )

        # Admin raises reward price after claim submission
        reward.points_cost = 90
        reward.save()

        cache.set('admin_reject_cache_key', 'warm', 300)
        url = reverse('admin:reject_redemption_claim', args=[claim.id])
        self.assertEqual(self.client.get(url).status_code, 405)
        resp = self.client.post(url)

        self.assertEqual(resp.status_code, 302)
        claim.refresh_from_db()
        reward.refresh_from_db()
        self.assertEqual(claim.status, 'rejected')
        self.assertEqual(reward.stock, 5)

        refund_txs = PointTransaction.objects.filter(transaction_type='redeem', amount__gt=0)
        self.assertEqual(refund_txs.count(), 1)
        refund_tx = refund_txs.first()
        self.assertEqual(refund_tx.amount, 50)
        self.assertEqual(refund_tx.cardnumber, member.member_id)
        self.assertIsNone(cache.get('admin_reject_cache_key'))

    def test_reject_claim_from_previous_wallet_period_refunds_into_current_wallet(self):
        member = Member.objects.create(member_id='L200220103', name='Citra')
        reward = Reward.objects.create(name='Mug', description='x', points_cost=40, stock=1)
        claim = RedemptionClaim.objects.create(
            code='UMS-REDEEM-REJ002', member=member, reward=reward, points_spent=40, status='pending',
        )
        # Klaim dibuat sebelum Periode Dompet berjalan (2026-08-01 di setUp)
        RedemptionClaim.objects.filter(pk=claim.pk).update(
            created_at=timezone.make_aware(datetime(2026, 7, 30, 10, 0))
        )

        resp = self.client.post(reverse('admin:reject_redemption_claim', args=[claim.id]))

        self.assertEqual(resp.status_code, 302)
        refund = PointTransaction.objects.get(cardnumber=member.member_id)
        self.assertEqual(refund.transaction_type, 'refund')
        self.assertEqual(refund.amount, 40)

    def test_mark_as_claimed_bulk_action_ignores_rejected_claims(self):
        member = Member.objects.create(member_id='L200220103', name='Nadia')
        reward = Reward.objects.create(name='Pin', description='x', points_cost=10, stock=5)
        pending_claim = RedemptionClaim.objects.create(
            code='UMS-REDEEM-BULK01',
            member=member,
            reward=reward,
            points_spent=10,
            status='pending',
        )
        rejected_claim = RedemptionClaim.objects.create(
            code='UMS-REDEEM-BULK02',
            member=member,
            reward=reward,
            points_spent=10,
            status='rejected',
        )

        cache.set('admin_bulk_cache_key', 'warm', 300)
        changelist_url = reverse('admin:leaderboard_redemptionclaim_changelist')
        resp = self.client.post(
            changelist_url,
            {
                'action': 'mark_as_claimed',
                '_selected_action': [str(pending_claim.id), str(rejected_claim.id)],
            },
        )

        self.assertEqual(resp.status_code, 302)
        pending_claim.refresh_from_db()
        rejected_claim.refresh_from_db()
        self.assertEqual(pending_claim.status, 'claimed')
        self.assertIsNotNone(pending_claim.claimed_at)
        self.assertEqual(rejected_claim.status, 'rejected')
        self.assertIsNone(cache.get('admin_bulk_cache_key'))

    def test_admin_quick_reset_wallet_does_not_overwrite_leaderboard_reset(self):
        config = LeaderboardConfig.objects.create(
            reset_mode='manual',
            manual_reset_date=date(2026, 9, 15),
            wallet_reset_mode='auto_yearly',
            wallet_yearly_reset_month=8,
            wallet_manual_reset_date=None,
            wallet_start_date=date(2026, 8, 1),
        )

        cache.set('admin_wallet_reset_cache_key', 'warm', 300)
        url = reverse('admin:leaderboard_config_reset_wallet_today')
        self.assertEqual(self.client.get(url).status_code, 405)
        resp = self.client.post(url)

        self.assertEqual(resp.status_code, 302)
        config.refresh_from_db()
        self.assertEqual(config.reset_mode, 'manual')
        self.assertEqual(config.manual_reset_date, date(2026, 9, 15))
        self.assertEqual(config.wallet_reset_mode, 'manual')
        self.assertEqual(config.wallet_manual_reset_date, timezone.localdate())
        self.assertIsNone(cache.get('admin_wallet_reset_cache_key'))

    def test_admin_quick_auto_yearly_wallet_and_changeform_dual_cards(self):
        config = LeaderboardConfig.objects.create(
            reset_mode='auto_semester',
            wallet_reset_mode='manual',
            wallet_manual_reset_date=date(2026, 10, 1),
            wallet_start_date=date(2026, 8, 1),
        )

        cache.set('admin_wallet_auto_cache_key', 'warm', 300)
        url = reverse('admin:leaderboard_config_auto_yearly_wallet')
        self.assertEqual(self.client.get(url).status_code, 405)
        resp = self.client.post(url)

        self.assertEqual(resp.status_code, 302)
        config.refresh_from_db()
        self.assertEqual(config.reset_mode, 'auto_semester')
        self.assertEqual(config.wallet_reset_mode, 'auto_yearly')
        self.assertIsNone(cache.get('admin_wallet_auto_cache_key'))

        change_url = reverse('admin:leaderboard_leaderboardconfig_change', args=[config.id])
        page = self.client.get(change_url)
        self.assertEqual(page.status_code, 200)
        content = page.content.decode('utf-8')
        self.assertIn('Reset Klasemen Hari Ini', content)
        self.assertIn('Reset Poin Belanja Hari Ini', content)
        self.assertIn(reverse('admin:leaderboard_config_reset_wallet_today'), content)
        self.assertIn(reverse('admin:leaderboard_config_auto_yearly_wallet'), content)

    def test_reprocessing_already_rejected_or_claimed_claim_is_noop(self):
        member = Member.objects.create(member_id='L200220104', name='Tono')
        reward = Reward.objects.create(name='Sticker', description='x', points_cost=20, stock=2)
        claim = RedemptionClaim.objects.create(
            code='UMS-REDEEM-NOOP01',
            member=member,
            reward=reward,
            points_spent=20,
            status='pending',
        )

        reject_url = reverse('admin:reject_redemption_claim', args=[claim.id])
        process_url = reverse('admin:process_redemption_claim', args=[claim.id])

        self.client.post(reject_url)
        self.client.post(reject_url)
        self.client.post(process_url)

        claim.refresh_from_db()
        reward.refresh_from_db()
        self.assertEqual(claim.status, 'rejected')
        self.assertEqual(reward.stock, 3)
        self.assertEqual(PointTransaction.objects.filter(transaction_type='redeem', amount__gt=0).count(), 1)


class PublicAuthUITests(TestCase):
    def _extract_auth_user_data(self, html):
        match = re.search(
            r'<script[^>]*id="auth-user-data"[^>]*>(.*?)</script>',
            html,
            re.DOTALL,
        )
        self.assertIsNotNone(match, 'auth-user-data json_script not found in response HTML')
        return json.loads(match.group(1))

    @override_settings(CAS_LOCAL_DEV=False)
    def test_anonymous_home_shows_sso_login_and_unauthenticated_auth_user_data(self):
        resp = self.client.get('/')
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertIn('Masuk SSO UMS', html)
        self.assertIn('/accounts/login/', html)
        self.assertNotIn('verifikasi OTP email', html)
        auth_data = self._extract_auth_user_data(html)
        self.assertFalse(auth_data['isAuthenticated'])
        self.assertEqual(auth_data['loginUrl'], '/accounts/login/?next=/')

    @override_settings(CAS_LOCAL_DEV=False)
    def test_authenticated_home_shows_my_claims_logout_and_member_auth_user_data(self):
        user = User.objects.create_user(username='L200220901')
        Member.objects.create(member_id='L200220901', name='Rina Putri', role='student', user=user)
        self.client.force_login(user)

        resp = self.client.get('/')
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertIn('id="authDropdownTrigger"', html)
        self.assertIn('id="authDropdownMenu"', html)
        self.assertIn('id="btnMyProfile"', html)
        self.assertIn('Kupon Saya', html)
        self.assertIn('Keluar', html)
        self.assertIn('/accounts/logout/?next=/', html)
        self.assertIn('Rina Putri', html)
        self.assertNotIn('Panel Admin', html)

        auth_data = self._extract_auth_user_data(html)
        self.assertTrue(auth_data['isAuthenticated'])
        self.assertEqual(auth_data['memberId'], 'L200220901')
        self.assertEqual(auth_data['name'], 'Rina Putri')

        user.is_staff = True
        user.save()
        staff_resp = self.client.get('/')
        self.assertIn('Panel Admin', staff_resp.content.decode('utf-8'))

    @override_settings(CAS_LOCAL_DEV=True)
    def test_local_dev_logout_uses_post_form_with_csrf_and_succeeds(self):
        user = User.objects.create_user(username='L200220902')
        Member.objects.create(member_id='L200220902', name='Bagus Pratama', role='student', user=user)
        self.client.force_login(user)

        resp = self.client.get('/')
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        form_match = re.search(
            r'<form[^>]*method="post"[^>]*action="/accounts/dev-logout/"[^>]*>(.*?)</form>',
            html,
            re.DOTALL,
        )
        self.assertIsNotNone(form_match, 'POST logout form for /accounts/dev-logout/ not found')
        self.assertIn('csrfmiddlewaretoken', form_match.group(1))
        self.assertIn('Keluar', form_match.group(1))

        # Django 5 LogoutView rejects GET with 405
        get_logout = self.client.get('/accounts/dev-logout/')
        self.assertEqual(get_logout.status_code, 405)

        # POST logs out cleanly and redirects to / (both form action and explicit ?next=/)
        post_logout = self.client.post('/accounts/dev-logout/')
        self.assertEqual(post_logout.status_code, 302)
        self.assertEqual(post_logout['Location'], '/')
        self.assertNotIn('_auth_user_id', self.client.session)

        self.client.force_login(user)
        post_logout_next = self.client.post('/accounts/dev-logout/?next=/')
        self.assertEqual(post_logout_next.status_code, 302)
        self.assertEqual(post_logout_next['Location'], '/')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_reward_image_url_renders_in_catalog_slider(self):
        buf = BytesIO()
        Image.new('RGB', (16, 16), color=(47, 49, 133)).save(buf, format='PNG')
        uploaded = SimpleUploadedFile('tumbler.png', buf.getvalue(), content_type='image/png')

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                reward = Reward.objects.create(
                    name='Tumbler Eksklusif',
                    description='x',
                    points_cost=50,
                    stock=3,
                    image=uploaded,
                    is_active=True,
                )
                self.assertTrue(reward.image_url)
                resp = self.client.get('/')
                self.assertEqual(resp.status_code, 200)
                html = resp.content.decode('utf-8')
                self.assertIn(reward.image_url, html)
                self.assertIn('Tumbler Eksklusif', html)


class SeminarClaimCodeTests(TestCase):
    def _seminar_kwargs(self, title='Workshop Literasi'):
        now = timezone.now()
        return {
            'title': title,
            'speaker': 'Tim Perpustakaan',
            'date': now + real_timedelta(days=2),
            'registration_open': now - real_timedelta(days=1),
            'registration_close': now + real_timedelta(days=1),
        }

    def test_seminar_auto_generates_6_char_safe_claim_code(self):
        sem = Seminar.objects.create(**self._seminar_kwargs())
        self.assertEqual(len(sem.claim_code), 6)
        self.assertTrue(all(ch in SEMINAR_CLAIM_CODE_CHARS for ch in sem.claim_code))

    def test_admin_add_omits_claim_code_and_regenerate_updates_it(self):
        admin_user = User.objects.create_superuser(
            username='admin_sem', email='admin@ums.ac.id', password='pass'
        )
        self.client.force_login(admin_user)

        add_get = self.client.get(reverse('admin:leaderboard_seminar_add'))
        self.assertEqual(add_get.status_code, 200)
        self.assertNotIn('name="claim_code"', add_get.content.decode('utf-8'))

        now = timezone.now()
        local_now = timezone.localtime(now)
        dt_ev = local_now + real_timedelta(days=3)
        dt_open = local_now - real_timedelta(days=1)
        dt_close = local_now + real_timedelta(days=2)

        add_post = self.client.post(
            reverse('admin:leaderboard_seminar_add'),
            data={
                'title': 'Seminar Auto Code',
                'category': 'seminar',
                'event_mode': 'offline',
                'description': 'Deskripsi',
                'speaker': 'Narasumber',
                'date_0': dt_ev.strftime('%Y-%m-%d'),
                'date_1': dt_ev.strftime('%H:%M:%S'),
                'registration_open_0': dt_open.strftime('%Y-%m-%d'),
                'registration_open_1': dt_open.strftime('%H:%M:%S'),
                'registration_close_0': dt_close.strftime('%Y-%m-%d'),
                'registration_close_1': dt_close.strftime('%H:%M:%S'),
                'points_register': '2',
                'points_attend': '15',
                'cert_font_family': 'arialbd.ttf',
                'cert_name_font_size': '52',
                'cert_name_color': '#1e293b',
                'cert_name_pos_x': '50',
                'cert_name_pos_y': '560',
                'cert_nim_pos_x': '50',
                'cert_nim_pos_y': '630',
                'cert_number_pos_x': '50',
                'cert_number_pos_y': '320',
            },
        )
        self.assertEqual(add_post.status_code, 302)
        sem = Seminar.objects.get(title='Seminar Auto Code')
        old_code = sem.claim_code
        self.assertEqual(len(old_code), 6)
        self.assertTrue(all(ch in SEMINAR_CLAIM_CODE_CHARS for ch in old_code))

        change_get = self.client.get(reverse('admin:leaderboard_seminar_change', args=[sem.pk]))
        self.assertEqual(change_get.status_code, 200)
        change_html = change_get.content.decode('utf-8')
        self.assertIn(old_code, change_html)
        self.assertNotIn('name="claim_code"', change_html)
        self.assertIn('name="cert_name_pos_x"', change_html)
        self.assertIn('modal-slider-name-x', change_html)

        # Regenerate via detail action URL
        regen_url = reverse('admin:leaderboard_seminar_regenerate_claim_code_detail', args=[sem.pk])
        regen_resp = self.client.get(regen_url)
        self.assertEqual(regen_resp.status_code, 302)
        sem.refresh_from_db()
        self.assertEqual(len(sem.claim_code), 6)
        self.assertTrue(all(ch in SEMINAR_CLAIM_CODE_CHARS for ch in sem.claim_code))
        self.assertNotEqual(sem.claim_code, old_code)

        # Toggle claim_code_active directly from changelist switch endpoint
        changelist = self.client.get(reverse('admin:leaderboard_seminar_changelist'))
        self.assertEqual(changelist.status_code, 200)
        toggle_url = reverse('admin:toggle_seminar_claim_code', args=[sem.pk])
        self.assertIn(toggle_url, changelist.content.decode('utf-8'))
        self.assertFalse(sem.claim_code_active)

        self.assertEqual(self.client.get(toggle_url).status_code, 405)
        toggle_resp = self.client.post(toggle_url)
        self.assertEqual(toggle_resp.status_code, 302)
        sem.refresh_from_db()
        self.assertTrue(sem.claim_code_active)

    def test_certificate_horizontal_x_positioning(self):
        from leaderboard.cert_utils import _calc_centered_x
        self.assertEqual(_calc_centered_x(1000, 200, 50), 400)
        self.assertEqual(_calc_centered_x(1000, 200, 25), 150)
        self.assertEqual(_calc_centered_x(1000, 200, 80), 700)
        self.assertEqual(_calc_centered_x(1000, 200, 0), 0)
        self.assertEqual(_calc_centered_x(1000, 200, 100), 800)

    def test_admin_form_native_time_widget_poster_preview_and_detailed_errors(self):
        admin_user = User.objects.create_superuser(
            username='admin_ux', email='admin_ux@ums.ac.id', password='pass'
        )
        self.client.force_login(admin_user)

        add_get = self.client.get(reverse('admin:leaderboard_seminar_add'))
        self.assertEqual(add_get.status_code, 200)
        add_html = add_get.content.decode('utf-8')
        self.assertIn('type="date"', add_html)
        self.assertIn('type="time"', add_html)
        self.assertNotIn('DateTimeShortcuts.js', add_html)
        self.assertIn('id="seminar-poster-preview-img"', add_html)

        invalid_post = self.client.post(
            reverse('admin:leaderboard_seminar_add'),
            data={'title': 'Incomplete Seminar'},
        )
        self.assertEqual(invalid_post.status_code, 200)
        err_html = invalid_post.content.decode('utf-8')
        self.assertIn('Harap perbaiki kesalahan dibawah.', err_html)
        self.assertIn('href="#id_speaker"', err_html)
        self.assertIn('href="#id_date"', err_html)

    def test_certificate_not_auto_emailed_and_quick_action_uses_koha_firstname_email(self):
        buf = BytesIO()
        Image.new('RGB', (400, 250), color=(255, 255, 255)).save(buf, format='PNG')
        tpl = SimpleUploadedFile('cert_tpl.png', buf.getvalue(), content_type='image/png')

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend'):
                now = timezone.now()
                sem = Seminar.objects.create(
                    title='Seminar Uji Koha',
                    speaker='Pembicara',
                    date=now + real_timedelta(days=2),
                    registration_open=now - real_timedelta(days=1),
                    registration_close=now + real_timedelta(days=1),
                    claim_code_active=True,
                    cert_template=tpl,
                )
                reg1 = SeminarRegistration.objects.create(
                    seminar=sem,
                    member_id='L200230001',
                    email='l200230001@student.ums.ac.id',
                    status='registered',
                )
                reg2 = SeminarRegistration.objects.create(
                    seminar=sem,
                    member_id='L200230002',
                    email='',
                    status='attended',
                    attended_at=now,
                )

                # 1. Claim attendance via API generates PDF but sends NO automatic email
                koha_rows = {
                    'L200230001': ('Budi', 'Santoso', 'budi.koha@ums.ac.id'),
                    'L200230002': ('Siti', 'Rahma', ''),
                }
                koha_conn = MagicMock()
                koha_cursor = MagicMock()
                last_lookup = {'key': None}

                def _exec(sql, params=None):
                    last_lookup['key'] = params[0] if params else None

                koha_cursor.execute.side_effect = _exec
                koha_cursor.fetchone.side_effect = lambda: koha_rows.get(last_lookup['key'])
                koha_conn.cursor.return_value.__enter__.return_value = koha_cursor

                with patch('leaderboard.cert_utils.connections', {'koha': koha_conn}), \
                     patch('leaderboard.views.cache.clear'):
                    claim_resp = self.client.post(
                        '/api/seminar/claim/',
                        data={'member_id': 'L200230001', 'seminar_id': sem.id, 'claim_code': sem.claim_code},
                        content_type='application/json',
                    )
                    self.assertEqual(claim_resp.status_code, 200)
                    reg1.refresh_from_db()
                    self.assertTrue(bool(reg1.certificate_pdf))
                    self.assertIsNone(reg1.certificate_sent_at)
                    self.assertEqual(len(mail.outbox), 0)

                    # 2. Admin changelist shows Kirim Sertifikat (2) quick action
                    admin_user = User.objects.create_superuser(
                        username='admin_cert', email='admin_cert@ums.ac.id', password='pass'
                    )
                    self.client.force_login(admin_user)
                    changelist = self.client.get(reverse('admin:leaderboard_seminar_changelist'))
                    self.assertEqual(changelist.status_code, 200)
                    send_url = reverse('admin:send_seminar_certificates', args=[sem.pk])
                    self.assertIn(send_url, changelist.content.decode('utf-8'))
                    self.assertIn('Kirim Sertifikat (2)', changelist.content.decode('utf-8'))

                    # 3. Clicking Kirim Sertifikat sends email via POST to Koha primary email, skips reg2
                    self.assertEqual(self.client.get(send_url).status_code, 405)
                    send_resp = self.client.post(send_url, follow=True)
                    self.assertEqual(send_resp.status_code, 200)
                    self.assertEqual(len(mail.outbox), 1)
                    self.assertEqual(mail.outbox[0].to, ['budi.koha@ums.ac.id'])
                    self.assertIn('Halo Budi Santoso,', mail.outbox[0].body)
                    self.assertEqual(len(mail.outbox[0].attachments), 1)

                    reg1.refresh_from_db()
                    reg2.refresh_from_db()
                    self.assertIsNotNone(reg1.certificate_sent_at)
                    self.assertEqual(reg1.email, 'budi.koha@ums.ac.id')
                    self.assertIsNone(reg2.certificate_sent_at)
                    self.assertIn('L200230002', send_resp.content.decode('utf-8'))

    def test_registration_changelist_displays_koha_name_and_email_without_local_member(self):
        now = timezone.now()
        sem = Seminar.objects.create(
            title='Seminar Batch Lookup',
            speaker='Pembicara',
            date=now + real_timedelta(days=1),
            registration_open=now - real_timedelta(days=1),
            registration_close=now + real_timedelta(days=1),
        )
        SeminarRegistration.objects.create(
            seminar=sem,
            member_id='TNS95550',
            email='',
            status='registered',
        )

        admin_user = User.objects.create_superuser(
            username='admin_reg_list', email='admin_reg@ums.ac.id', password='pass'
        )
        self.client.force_login(admin_user)

        koha_conn = MagicMock()
        koha_cursor = MagicMock()
        koha_cursor.fetchall.return_value = [
            ('202695550', 'TNS95550', 'Ahmad', 'Fauzi', 'tns95550@ums.ac.id'),
        ]
        koha_conn.cursor.return_value.__enter__.return_value = koha_cursor

        with patch('leaderboard.cert_utils.connections', {'koha': koha_conn}):
            resp = self.client.get(reverse('admin:leaderboard_seminarregistration_changelist'))
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertIn('Ahmad Fauzi', html)
        self.assertIn('tns95550@ums.ac.id', html)
        self.assertNotIn('Tidak Terdaftar', html)

    def test_seminar_upload_edit_appends_new_nims_without_duplicate_points(self):
        now = timezone.now()
        sem = Seminar.objects.create(
            title='Seminar Edit Manual',
            speaker='Pembicara',
            date=now + real_timedelta(days=1),
            registration_open=now - real_timedelta(days=1),
            registration_close=now + real_timedelta(days=1),
            points_attend=15,
        )

        koha_conn = MagicMock()
        koha_cursor = MagicMock()
        koha_cursor.fetchall.return_value = [
            ('L200230010', 'l200230010', 'Andi', 'Wijaya', 'andi@ums.ac.id'),
            ('L200230011', 'l200230011', 'Rina', 'Kusuma', 'rina@ums.ac.id'),
        ]
        koha_conn.cursor.return_value.__enter__.return_value = koha_cursor

        with patch('leaderboard.cert_utils.connections', {'koha': koha_conn}), \
             patch('django.core.cache.cache.clear'):
            upload = SeminarUpload.objects.create(
                seminar=sem,
                target_status='attended',
                manual_input='L200230010',
            )
            self.assertTrue(upload.processed)
            self.assertEqual(SeminarRegistration.objects.filter(seminar=sem).count(), 1)
            self.assertEqual(PointTransaction.objects.filter(cardnumber='L200230010').count(), 1)

            # Edit the existing SeminarUpload row to add another NIM
            upload.manual_input = 'L200230010\nL200230011'
            upload.save()

        self.assertEqual(SeminarRegistration.objects.filter(seminar=sem).count(), 2)
        self.assertTrue(SeminarRegistration.objects.filter(seminar=sem, member_id='L200230011', status='attended').exists())
        self.assertEqual(PointTransaction.objects.filter(cardnumber='L200230010').count(), 1)
        self.assertEqual(PointTransaction.objects.filter(cardnumber='L200230011').count(), 1)

    @override_settings(DEBUG=False)
    def test_generated_certificate_pdf_served_when_debug_false(self):
        from io import BytesIO
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile

        buf = BytesIO()
        Image.new('RGB', (1200, 850), color='white').save(buf, format='PNG')
        template_file = SimpleUploadedFile('cert_tpl.png', buf.getvalue(), content_type='image/png')

        now = timezone.now()
        sem = Seminar.objects.create(
            title='Seminar Unduh PDF',
            speaker='Pembicara',
            event_mode='online',
            meeting_url='https://zoom.us/j/123456789',
            date=now + real_timedelta(days=1),
            registration_open=now - real_timedelta(days=1),
            registration_close=now + real_timedelta(days=1),
            cert_template=template_file,
        )
        reg = SeminarRegistration.objects.create(
            seminar=sem,
            member_id='MAM708',
            email='mam708.real@ums.ac.id',
            status='attended',
        )

        from leaderboard.cert_utils import generate_certificate_pdf
        generate_certificate_pdf(reg, member_name='Mahasiswa Uji')
        reg.refresh_from_db()
        expected_media_url = reg.certificate_pdf.url

        koha_conn = MagicMock()
        koha_cursor = MagicMock()
        koha_cursor.fetchone.return_value = ('Mahasiswa', 'Uji', 'mam708.koha@ums.ac.id')
        koha_conn.cursor.return_value.__enter__.return_value = koha_cursor

        with patch('leaderboard.cert_utils.connections', {'koha': koha_conn}):
            # 1. Unverified session: URLs locked and direct PDF returns 403
            locked_list = self.client.get('/api/seminar/list/?member_id=MAM708').json()
            self.assertFalse(locked_list['identity_verified'])
            locked_sem = next(s for s in locked_list['seminars'] if s['id'] == sem.id)
            self.assertIsNone(locked_sem['certificate_url'])
            self.assertIsNone(locked_sem['meeting_url'])
            self.assertTrue(locked_sem['has_certificate_file'])
            self.assertTrue(locked_sem['has_meeting_link_locked'])
            self.assertEqual(self.client.get(expected_media_url).status_code, 403)

            # 2. Wrong email rejected
            bad_verify = self.client.post(
                '/api/seminar/verify-owner/',
                data=json.dumps({'member_id': 'MAM708', 'email': 'penipu@example.com'}),
                content_type='application/json',
            )
            self.assertEqual(bad_verify.status_code, 403)

            # 3. Matching Koha email unlocks session & serves PDF with DEBUG=False
            ok_verify = self.client.post(
                '/api/seminar/verify-owner/',
                data=json.dumps({'member_id': 'MAM708', 'email': 'MAM708.KOHA@ums.ac.id'}),
                content_type='application/json',
            )
            self.assertEqual(ok_verify.status_code, 200)

            list_resp = self.client.get('/api/seminar/list/?member_id=MAM708')
            self.assertEqual(list_resp.status_code, 200)
            payload = list_resp.json()
            self.assertTrue(payload['identity_verified'])
            sem_row = next(s for s in payload['seminars'] if s['id'] == sem.id)
            cert_url = sem_row['certificate_url']
            self.assertEqual(cert_url, expected_media_url)
            self.assertEqual(sem_row['meeting_url'], 'https://zoom.us/j/123456789')

            pdf_resp = self.client.get(cert_url)
            self.assertEqual(pdf_resp.status_code, 200)
            self.assertEqual(pdf_resp['Content-Type'], 'application/pdf')
            pdf_bytes = b''.join(pdf_resp.streaming_content) if getattr(pdf_resp, 'streaming', False) else pdf_resp.content
            self.assertTrue(pdf_bytes.startswith(b'%PDF-'))

            # 4. Authenticated owner user (CAS/login) automatically verified in fresh session
            owner_client = self.client_class()
            owner_user = User.objects.create_user(username='MAM708')
            owner_client.force_login(owner_user)
            auth_list = owner_client.get('/api/seminar/list/?member_id=MAM708').json()
            self.assertTrue(auth_list['identity_verified'])
            self.assertEqual(owner_client.get(expected_media_url).status_code, 200)

        reg.certificate_pdf.delete(save=False)
        sem.cert_template.delete(save=False)

    def test_manual_email_override_in_admin_and_seminar_api(self):
        buf = BytesIO()
        Image.new('RGB', (400, 250), color=(255, 255, 255)).save(buf, format='PNG')
        tpl = SimpleUploadedFile('cert_tpl_edit.png', buf.getvalue(), content_type='image/png')

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend'):
                now = timezone.now()
                sem = Seminar.objects.create(
                    title='Seminar Edit Email',
                    speaker='Pembicara',
                    date=now + real_timedelta(days=1),
                    registration_open=now - real_timedelta(days=1),
                    registration_close=now + real_timedelta(days=1),
                    cert_template=tpl,
                )
                reg = SeminarRegistration.objects.create(
                    seminar=sem,
                    member_id='L200230077',
                    email='mati.koha@student.ums.ac.id',
                    status='attended',
                    attended_at=now,
                )

                koha_conn = MagicMock()
                koha_cursor = MagicMock()
                koha_cursor.fetchone.return_value = ('Dewi', 'Lestari', 'mati.koha@student.ums.ac.id')
                koha_cursor.fetchall.return_value = [
                    ('L200230077', 'l200230077', 'Dewi', 'Lestari', 'mati.koha@student.ums.ac.id'),
                ]
                koha_conn.cursor.return_value.__enter__.return_value = koha_cursor

                admin_user = User.objects.create_superuser(
                    username='admin_email_edit', email='admin_ee@ums.ac.id', password='pass'
                )

                with patch('leaderboard.cert_utils.connections', {'koha': koha_conn}):
                    # 1. Unverified public client cannot edit email
                    unauth_edit = self.client.post(
                        '/api/seminar/update-email/',
                        data=json.dumps({'member_id': 'L200230077', 'email': 'aktif.baru@gmail.com'}),
                        content_type='application/json',
                    )
                    self.assertEqual(unauth_edit.status_code, 403)

                    # 2. Admin edits email via SeminarRegistration change form
                    admin_client = self.client_class()
                    admin_client.force_login(admin_user)
                    change_url = reverse('admin:leaderboard_seminarregistration_change', args=[reg.pk])
                    resp_edit = admin_client.post(change_url, {
                        'seminar': sem.pk,
                        'member_id': 'L200230077',
                        'email': 'dewi.aktif@gmail.com',
                        'status': 'attended',
                    })
                    self.assertEqual(resp_edit.status_code, 302)
                    reg.refresh_from_db()
                    self.assertTrue(reg.email_manual)
                    self.assertEqual(reg.email, 'dewi.aktif@gmail.com')

                    # 3. Changelist shows edited email with Manual badge and Edit link
                    reg_list = admin_client.get(reverse('admin:leaderboard_seminarregistration_changelist'))
                    self.assertEqual(reg_list.status_code, 200)
                    reg_html = reg_list.content.decode('utf-8')
                    self.assertIn('dewi.aktif@gmail.com', reg_html)
                    self.assertIn('Manual', reg_html)
                    self.assertIn('#id_email', reg_html)

                    # 4. Sending certificate delivers via POST to edited manual email instead of inactive Koha email
                    send_url = reverse('admin:send_seminar_certificates', args=[sem.pk])
                    admin_client.post(send_url, follow=True)
                    self.assertEqual(len(mail.outbox), 1)
                    self.assertEqual(mail.outbox[0].to, ['dewi.aktif@gmail.com'])

                    # 5. Verified student on /seminar/ can also update email via API
                    verify_resp = self.client.post(
                        '/api/seminar/verify-owner/',
                        data=json.dumps({'member_id': 'L200230077', 'email': 'dewi.aktif@gmail.com'}),
                        content_type='application/json',
                    )
                    self.assertEqual(verify_resp.status_code, 200)
                    api_edit = self.client.post(
                        '/api/seminar/update-email/',
                        data=json.dumps({'member_id': 'L200230077', 'email': 'dewi.cadangan@gmail.com'}),
                        content_type='application/json',
                    )
                    self.assertEqual(api_edit.status_code, 200)
                    reg.refresh_from_db()
                    self.assertEqual(reg.email, 'dewi.cadangan@gmail.com')
                    self.assertTrue(reg.email_manual)

                    list_after = self.client.get('/api/seminar/list/?member_id=L200230077').json()
                    self.assertEqual(list_after['member']['email'], 'dewi.cadangan@gmail.com')

                reg.certificate_pdf.delete(save=False)

    def test_student_registration_allows_replacing_koha_default_email(self):
        with override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend'):
            Member.objects.create(
                member_id='L200230088',
                name='Rudi Hartono',
                email='rudi.lama@student.ums.ac.id',
            )
            now = timezone.now()
            sem = Seminar.objects.create(
                title='Seminar Ganti Email Saat Daftar',
                speaker='Pembicara',
                date=now + real_timedelta(days=2),
                registration_open=now - real_timedelta(days=1),
                registration_close=now + real_timedelta(days=1),
            )

            koha_conn = MagicMock()
            koha_cursor = MagicMock()
            koha_cursor.fetchone.return_value = ('Rudi', 'Hartono', 'rudi.lama@student.ums.ac.id')
            koha_conn.cursor.return_value.__enter__.return_value = koha_cursor

            with patch('leaderboard.cert_utils.connections', {'koha': koha_conn}), \
                 patch('leaderboard.views.cache.clear'):
                lookup_resp = self.client.get('/api/seminar/lookup-email/?member_id=L200230088')
                self.assertEqual(lookup_resp.status_code, 200)
                lookup_json = lookup_resp.json()
                self.assertFalse(lookup_json['verified'])
                self.assertEqual(lookup_json['email'], '')
                self.assertTrue(lookup_json['has_default_email'])
                self.assertEqual(lookup_json['masked_email'], 'ru***@student.ums.ac.id')

                reg_resp = self.client.post(
                    '/api/seminar/register/',
                    data=json.dumps({
                        'member_id': 'L200230088',
                        'email': 'rudi.baru.aktif@gmail.com',
                        'seminar_id': sem.id,
                    }),
                    content_type='application/json',
                )
                self.assertEqual(reg_resp.status_code, 200)

                reg = SeminarRegistration.objects.get(seminar=sem, member_id='L200230088')
                self.assertEqual(reg.email, 'rudi.baru.aktif@gmail.com')
                self.assertTrue(reg.email_manual)
                self.assertEqual(len(mail.outbox), 1)
                self.assertEqual(mail.outbox[0].to, ['rudi.baru.aktif@gmail.com'])

                # Koha-only patron (not in local Member) is recognized in list and can register using Koha default
                koha_cursor.fetchone.return_value = ('Sari', 'Putri', 'sari.koha@student.ums.ac.id')
                koha_list = self.client.get('/api/seminar/list/?member_id=L200230099').json()
                self.assertTrue(koha_list['member_found'])
                self.assertEqual(koha_list['member']['name'], 'Sari Putri')

                koha_reg = self.client.post(
                    '/api/seminar/register/',
                    data=json.dumps({
                        'member_id': 'L200230099',
                        'email': '',
                        'seminar_id': sem.id,
                    }),
                    content_type='application/json',
                )
                self.assertEqual(koha_reg.status_code, 200)
                self.assertTrue(Member.objects.filter(member_id='L200230099').exists())
                reg_koha = SeminarRegistration.objects.get(seminar=sem, member_id='L200230099')
                self.assertEqual(reg_koha.email, 'sari.koha@student.ums.ac.id')
                self.assertFalse(reg_koha.email_manual)

                # Unknown NIM reports member_found=False cleanly
                koha_cursor.fetchone.return_value = None
                unknown_list = self.client.get('/api/seminar/list/?member_id=TIDAKADA99').json()
                self.assertFalse(unknown_list['member_found'])

    def test_registration_changelist_groups_and_filters_by_seminar(self):
        now = timezone.now()
        sem_old = Seminar.objects.create(
            title='Workshop Lama',
            speaker='Pembicara A',
            date=now + real_timedelta(days=1),
            registration_open=now - real_timedelta(days=1),
            registration_close=now + real_timedelta(days=1),
        )
        sem_new = Seminar.objects.create(
            title='Seminar Terbaru',
            speaker='Pembicara B',
            date=now + real_timedelta(days=5),
            registration_open=now - real_timedelta(days=1),
            registration_close=now + real_timedelta(days=4),
        )
        SeminarRegistration.objects.create(seminar=sem_old, member_id='NIM001', status='registered')
        SeminarRegistration.objects.create(seminar=sem_new, member_id='NIM002', status='attended', attended_at=now)

        admin_user = User.objects.create_superuser(
            username='admin_grp', email='admin_grp@ums.ac.id', password='pass'
        )
        self.client.force_login(admin_user)

        koha_conn = MagicMock()
        koha_cursor = MagicMock()
        koha_cursor.fetchall.return_value = []
        koha_conn.cursor.return_value.__enter__.return_value = koha_cursor

        with patch('leaderboard.cert_utils.connections', {'koha': koha_conn}):
            resp_all = self.client.get(reverse('admin:leaderboard_seminarregistration_changelist'))
            self.assertEqual(resp_all.status_code, 200)
            html_all = resp_all.content.decode('utf-8')
            self.assertIn('srEventTabsBar', html_all)
            self.assertIn('Semua Kegiatan', html_all)
            self.assertIn(f'seminar__id__exact={sem_new.id}', html_all)
            self.assertIn(f'seminar__id__exact={sem_old.id}', html_all)
            self.assertIn('sr-seminar-cell', html_all)
            # Default ordering puts newest seminar first
            self.assertLess(html_all.index('NIM002'), html_all.index('NIM001'))

            resp_filtered = self.client.get(
                reverse('admin:leaderboard_seminarregistration_changelist') + f'?seminar__id__exact={sem_old.id}'
            )
            self.assertEqual(resp_filtered.status_code, 200)
            html_filtered = resp_filtered.content.decode('utf-8')
            self.assertIn('NIM001', html_filtered)
            self.assertNotIn('NIM002', html_filtered)

    def test_batch_certificate_generation_assigns_unique_sequential_numbers(self):
        from io import BytesIO
        import openpyxl

        buf = BytesIO()
        Image.new('RGB', (600, 400), color='white').save(buf, format='PNG')
        tpl = SimpleUploadedFile('batch_tpl.png', buf.getvalue(), content_type='image/png')

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                now = timezone.now()
                sem = Seminar.objects.create(
                    title='Seminar Nomor Unik',
                    speaker='Pembicara',
                    date=now + real_timedelta(days=1),
                    registration_open=now - real_timedelta(days=1),
                    registration_close=now + real_timedelta(days=1),
                    cert_template=tpl,
                    cert_number_template='UMS/LIB/{year}/{num:03d}',
                )

                koha_conn = MagicMock()
                koha_cursor = MagicMock()
                koha_cursor.fetchall.return_value = [
                    ('N101', 'n101', 'Peserta', 'Satu', 'satu@ums.ac.id'),
                    ('N102', 'n102', 'Peserta', 'Dua', 'dua@ums.ac.id'),
                    ('N103', 'n103', 'Peserta', 'Tiga', 'tiga@ums.ac.id'),
                ]
                koha_conn.cursor.return_value.__enter__.return_value = koha_cursor

                with patch('leaderboard.cert_utils.connections', {'koha': koha_conn}), \
                     patch('django.core.cache.cache.clear'):
                    upload = SeminarUpload.objects.create(
                        seminar=sem,
                        target_status='attended',
                        manual_input='N101\nN102\nN103',
                    )
                    nums = list(
                        SeminarRegistration.objects.filter(seminar=sem)
                        .order_by('certificate_number')
                        .values_list('certificate_number', flat=True)
                    )
                    expected_year = sem.date.strftime('%Y')
                    self.assertEqual(
                        nums,
                        [
                            f'UMS/LIB/{expected_year}/001',
                            f'UMS/LIB/{expected_year}/002',
                            f'UMS/LIB/{expected_year}/003',
                        ],
                    )

                    # Delete middle certificate (002) and add 4th participant -> gets 004 without colliding with 003
                    SeminarRegistration.objects.filter(seminar=sem, member_id='N102').delete()
                    upload.manual_input = 'N101\nN103\nN104'
                    koha_cursor.fetchall.return_value = [
                        ('N104', 'n104', 'Peserta', 'Empat', 'empat@ums.ac.id'),
                    ]
                    upload.save()
                    reg4 = SeminarRegistration.objects.get(seminar=sem, member_id='N104')
                    self.assertEqual(reg4.certificate_number, f'UMS/LIB/{expected_year}/004')

                # Admin Export Excel per seminar returns valid .xlsx containing certificate numbers
                admin_user = User.objects.create_superuser(username='admin_exp', email='exp@ums.ac.id', password='pass')
                self.client.force_login(admin_user)
                with patch('leaderboard.cert_utils.connections', {'koha': koha_conn}):
                    exp_resp = self.client.get(reverse('admin:export_seminar_registrations', args=[sem.id]))
                self.assertEqual(exp_resp.status_code, 200)
                self.assertEqual(
                    exp_resp['Content-Type'],
                    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                )
                wb = openpyxl.load_workbook(BytesIO(exp_resp.content))
                ws = wb.active
                sheet_text = ' '.join(
                    str(cell.value) for row in ws.iter_rows() for cell in row if cell.value is not None
                )
                self.assertIn(f'UMS/LIB/{expected_year}/004', sheet_text)
                self.assertIn('N104', sheet_text)

                for reg in SeminarRegistration.objects.filter(seminar=sem):
                    if reg.certificate_pdf:
                        reg.certificate_pdf.delete(save=False)
                sem.cert_template.delete(save=False)

    def test_seminar_register_and_claim_enforce_csrf(self):
        csrf_client = self.client_class(enforce_csrf_checks=True)
        resp_reg = csrf_client.post(
            '/api/seminar/register/',
            data=json.dumps({'member_id': 'L200230001', 'seminar_id': 1}),
            content_type='application/json',
        )
        self.assertEqual(resp_reg.status_code, 403)

        resp_claim = csrf_client.post(
            '/api/seminar/claim/',
            data=json.dumps({'member_id': 'L200230001', 'seminar_id': 1, 'claim_code': 'ABC123'}),
            content_type='application/json',
        )
        self.assertEqual(resp_claim.status_code, 403)

    def test_cert_show_number_toggle_controls_pdf_and_studio_ui(self):
        buf = BytesIO()
        Image.new('RGB', (400, 250), color='white').save(buf, format='PNG')
        tpl = SimpleUploadedFile('cert_toggle.png', buf.getvalue(), content_type='image/png')

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                now = timezone.now()
                sem = Seminar.objects.create(
                    title='Seminar Toggle Nomor',
                    speaker='Pembicara',
                    date=now + real_timedelta(days=1),
                    registration_open=now - real_timedelta(days=1),
                    registration_close=now + real_timedelta(days=1),
                    cert_template=tpl,
                    cert_show_number=False,
                    cert_number_template='UMS/LIB/2026/{num:03d}',
                )
                reg = SeminarRegistration.objects.create(
                    seminar=sem, member_id='TGL001', status='attended', attended_at=now
                )

                from leaderboard.cert_utils import generate_certificate_pdf, render_certificate_pdf_bytes
                drawn_hidden = []
                with patch('leaderboard.cert_utils.ImageDraw.Draw') as mock_draw_cls:
                    mock_draw = mock_draw_cls.return_value
                    mock_draw.textbbox.return_value = (0, 0, 120, 30)
                    mock_draw.text.side_effect = lambda pos, text, **kw: drawn_hidden.append(text)
                    render_certificate_pdf_bytes(sem, member_name='Peserta Tersembunyi', member_id='TGL001', cert_number='UMS/LIB/2026/001')
                self.assertNotIn('UMS/LIB/2026/001', drawn_hidden)

                # System still generates and stores certificate_number from template even when hidden on PDF
                generate_certificate_pdf(reg, member_name='Peserta Tersembunyi')
                reg.refresh_from_db()
                self.assertEqual(reg.certificate_number, 'UMS/LIB/2026/001')

                verify_resp = self.client.get('/sertifikat/cek/?nomor=UMS/LIB/2026/001')
                self.assertEqual(verify_resp.status_code, 200)
                self.assertIn('Sertifikat Terverifikasi Valid', verify_resp.content.decode('utf-8'))

                # Enabling cert_show_number also draws the number onto PDF
                sem.cert_show_number = True
                sem.save(update_fields=['cert_show_number'])
                drawn_shown = []
                with patch('leaderboard.cert_utils.ImageDraw.Draw') as mock_draw_cls:
                    mock_draw = mock_draw_cls.return_value
                    mock_draw.textbbox.return_value = (0, 0, 120, 30)
                    mock_draw.text.side_effect = lambda pos, text, **kw: drawn_shown.append(text)
                    render_certificate_pdf_bytes(sem, member_name='Peserta Dengan Nomor', member_id='TGL001', cert_number='UMS/LIB/2026/001')
                self.assertIn('UMS/LIB/2026/001', drawn_shown)

                # Admin change page includes modal-chk-show-number and id_cert_show_number
                admin_user = User.objects.create_superuser(username='admin_tgl', email='tgl@ums.ac.id', password='pass')
                self.client.force_login(admin_user)
                resp = self.client.get(reverse('admin:leaderboard_seminar_change', args=[sem.pk]))
                self.assertEqual(resp.status_code, 200)
                html = resp.content.decode('utf-8')
                self.assertIn('id_cert_show_number', html)
                self.assertIn('modal-chk-show-number', html)

                reg.certificate_pdf.delete(save=False)
                sem.cert_template.delete(save=False)

    def test_kiosk_view_and_api_use_dynamic_policies_active_seminars_and_qr(self):
        cache.clear()
        PointPolicy.objects.create(action_type='visit', points=3, is_active=True)
        PointPolicy.objects.create(action_type='borrow', points=7, is_active=True)
        PointPolicy.objects.create(action_type='seminar_attend', points=20, is_active=True)

        now = timezone.now()
        past_sem = Seminar.objects.create(
            title='Seminar Sudah Lewat',
            speaker='Pembicara Lama',
            date=now - real_timedelta(days=5),
            registration_open=now - real_timedelta(days=10),
            registration_close=now - real_timedelta(days=6),
        )
        upcoming_sem = Seminar.objects.create(
            title='Seminar Mendatang Aktif',
            speaker='Pembicara Baru',
            category='workshop',
            date=now + real_timedelta(days=3),
            registration_open=now - real_timedelta(days=1),
            registration_close=now + real_timedelta(days=2),
            points_attend=25,
        )

        resp = self.client.get('/kiosk/')
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertIn('+3 XP', html)
        self.assertIn('+7 XP', html)
        self.assertIn('+20 XP', html)
        self.assertNotIn('+10 XP', html)
        self.assertIn(upcoming_sem.title, html)
        self.assertNotIn(past_sem.title, html)
        self.assertIn('kioskLiveBadge', html)
        self.assertIn('<svg', html)

        # Test cached overview with include_kiosk=1 & warm cache lookup in get_live_member_detail
        from leaderboard.koha_utils import get_live_member_detail, get_live_members

        koha_cursor = MagicMock()
        koha_cursor._rows = []

        def _koha_exec(sql, params=None):
            if 'FROM borrowers' in sql:
                koha_cursor._rows = [(10, 'L200230555', 'Nadia', 'Putri', 'STD1', 'CS', None, None, None, None)]
            elif 'FROM statistics' in sql:
                yesterday = datetime.combine(date.today() - real_timedelta(days=1), dt_time(9))
                koha_cursor._rows = [(10, yesterday, 'issue'), (10, yesterday - real_timedelta(days=1), 'localuse')]
            else:
                koha_cursor._rows = []

        koha_cursor.execute.side_effect = _koha_exec
        koha_cursor.fetchall.side_effect = lambda: list(koha_cursor._rows)
        koha_conn = MagicMock()
        koha_conn.cursor.return_value.__enter__.return_value = koha_cursor

        with patch('leaderboard.koha_utils.connections', {'koha': koha_conn}), \
             patch('leaderboard.koha_utils._get_satellite_scans', return_value={}), \
             patch('leaderboard.koha_utils.get_live_daily_visits', return_value=[1, 2, 3, 4, 5, 0, 0]):
            ov_resp = self.client.get('/api/overview/?include_kiosk=1')
            self.assertEqual(ov_resp.status_code, 200)
            ov_json = ov_resp.json()
            self.assertEqual(ov_json['kiosk']['policies']['visit_xp'], 3)
            self.assertEqual(len(ov_json['kiosk']['seminars']), 1)
            self.assertEqual(ov_json['kiosk']['seminars'][0]['title'], 'Seminar Mendatang Aktif')

            # Warm caches for both leaderboard and wallet periods -> get_live_member_detail skips full scans
            today = date.today()
            first = LeaderboardConfig.get_active_reset_date()
            wallet_from = LeaderboardConfig.get_active_wallet_reset_date()
            get_live_members(first, today)
            if wallet_from != first:
                get_live_members(wallet_from, today)
            call_count_before = koha_cursor.execute.call_count
            detail = get_live_member_detail('L200230555', first, today)
            self.assertIsNotNone(detail)
            self.assertEqual(detail['name'], 'Nadia Putri')
            # Only recent_borrows SQL ran inside get_live_member_detail when caches were warm
            self.assertEqual(koha_cursor.execute.call_count, call_count_before + 1)


class AdminBatchProgressJobTests(TestCase):
    def setUp(self):
        tmp_media = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_media.cleanup)
        self.enterContext(override_settings(MEDIA_ROOT=tmp_media.name))
        self.admin = User.objects.create_superuser('admin_prog', 'adminprog@test.com', 'pass1234')
        self.staff_other = User.objects.create_user('staff_other', 'staffother@test.com', 'pass1234', is_staff=True)
        self.normal_user = User.objects.create_user('normal_prog', 'normal@test.com', 'pass1234')

        img_buf = BytesIO()
        Image.new('RGB', (800, 600), color='white').save(img_buf, format='PNG')
        self.cert_file = SimpleUploadedFile('cert_tpl.png', img_buf.getvalue(), content_type='image/png')

        now = timezone.now()
        self.seminar = Seminar.objects.create(
            title='Workshop Progress UI',
            speaker='Narasumber Uji',
            date=now,
            registration_open=now - real_timedelta(days=1),
            registration_close=now + real_timedelta(days=1),
            cert_template=self.cert_file,
        )

    @staticmethod
    def _run_inline(job_id, target_fn):
        from leaderboard.admin_jobs import update_job
        try:
            target_fn()
        except Exception as exc:
            update_job(job_id, status='error', message=str(exc))

    def test_job_api_auth_and_error_codes(self):
        from leaderboard.admin_jobs import create_job

        job_id = create_job('Uji Akses', total=2, owner_id=self.admin.pk)

        self.assertEqual(self.client.get(f'/api/admin/jobs/{job_id}/').status_code, 403)
        self.assertEqual(self.client.post(f'/api/admin/jobs/{job_id}/cancel/').status_code, 403)

        self.client.force_login(self.normal_user)
        self.assertEqual(self.client.get(f'/api/admin/jobs/{job_id}/').status_code, 403)
        self.assertEqual(self.client.post(f'/api/admin/jobs/{job_id}/cancel/').status_code, 403)

        self.client.force_login(self.staff_other)
        self.assertEqual(self.client.get(f'/api/admin/jobs/{job_id}/').status_code, 403)
        self.assertEqual(self.client.post(f'/api/admin/jobs/{job_id}/cancel/').status_code, 403)

        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(f'/api/admin/jobs/{job_id}/cancel/').status_code, 405)
        self.assertEqual(self.client.get('/api/admin/jobs/does_not_exist/').status_code, 404)

    def test_send_certificates_view_async_job_and_cache_isolation(self):
        SeminarRegistration.objects.create(
            seminar=self.seminar,
            member_id='L200230701',
            email='satu@student.ums.ac.id',
            email_manual=True,
            status='attended',
        )
        SeminarRegistration.objects.create(
            seminar=self.seminar,
            member_id='L200230702',
            email='L200230702@student.ums.ac.id',
            email_manual=False,
            status='attended',
        )

        self.client.force_login(self.admin)
        url = reverse('admin:send_seminar_certificates', args=[self.seminar.pk])

        with patch('leaderboard.admin.launch_job_thread', side_effect=self._run_inline), \
             patch('leaderboard.cert_utils.resolve_koha_borrower_contact', side_effect=lambda nim: ('Peserta', 'satu@ums.ac.id' if nim == 'L200230701' else '')), \
             patch('leaderboard.cert_utils.send_certificate_email', return_value=True):
            resp = self.client.post(url, HTTP_X_REQUESTED_WITH='XMLHttpRequest')

        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertTrue(payload['success'])
        job_id = payload['job_id']

        # Default cache clear must NOT erase admin_jobs tracking
        cache.clear()

        status_resp = self.client.get(f'/api/admin/jobs/{job_id}/')
        self.assertEqual(status_resp.status_code, 200)
        job = status_resp.json()['job']
        self.assertEqual(job['status'], 'done')
        self.assertEqual(job['total'], 2)
        self.assertEqual(job['processed'], 2)
        self.assertEqual(job['succeeded'], 1)
        self.assertEqual(job['skipped'], 1)
        self.assertEqual(job['skipped_items'], ['L200230702'])

    def test_seminar_upload_admin_async_formdata(self):
        self.client.force_login(self.admin)
        add_url = reverse('admin:leaderboard_seminarupload_add')

        with patch('leaderboard.admin.launch_job_thread', side_effect=self._run_inline), \
             patch('leaderboard.cert_utils.resolve_koha_borrowers_bulk', return_value={
                 'L200230801': ('Mhs Satu', 'mhs1@ums.ac.id'),
                 'L200230802': ('Mhs Dua', 'mhs2@ums.ac.id'),
             }), \
             patch('leaderboard.cert_utils.generate_certificate_pdf'):
            resp = self.client.post(
                add_url,
                data={
                    'seminar': self.seminar.pk,
                    'target_status': 'attended',
                    'manual_input': 'L200230801\nL200230802',
                    '_save': 'Save',
                },
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertTrue(payload['success'])

        job = self.client.get(f'/api/admin/jobs/{payload["job_id"]}/').json()['job']
        self.assertEqual(job['status'], 'done')
        self.assertEqual(job['total'], 2)
        self.assertEqual(job['processed'], 2)
        self.assertEqual(
            SeminarRegistration.objects.filter(seminar=self.seminar, status='attended').count(),
            2,
        )

    def test_registration_bulk_actions_async_and_cancel(self):
        r1 = SeminarRegistration.objects.create(
            seminar=self.seminar,
            member_id='L200230901',
            email='r1@ums.ac.id',
            email_manual=True,
            status='attended',
        )
        r2 = SeminarRegistration.objects.create(
            seminar=self.seminar,
            member_id='L200230902',
            email='r2@ums.ac.id',
            email_manual=True,
            status='attended',
        )
        self.client.force_login(self.admin)
        cl_url = reverse('admin:leaderboard_seminarregistration_changelist')

        with patch('leaderboard.admin.launch_job_thread', side_effect=self._run_inline), \
             patch('leaderboard.cert_utils.generate_certificate_pdf') as mock_gen:
            resp_gen = self.client.post(
                cl_url,
                data={
                    'action': 'generate_certificates_action',
                    '_selected_action': [str(r1.pk), str(r2.pk)],
                    'index': '0',
                },
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )
        self.assertEqual(resp_gen.status_code, 200)
        self.assertEqual(mock_gen.call_count, 2)
        gen_job = self.client.get(f'/api/admin/jobs/{resp_gen.json()["job_id"]}/').json()['job']
        self.assertEqual(gen_job['status'], 'done')
        self.assertEqual(gen_job['succeeded'], 2)

        with patch('leaderboard.admin.launch_job_thread', side_effect=self._run_inline), \
             patch('leaderboard.cert_utils.send_certificate_email', return_value=True) as mock_send:
            resp_send = self.client.post(
                cl_url,
                data={
                    'action': 'send_certificates_action',
                    '_selected_action': [str(r1.pk), str(r2.pk)],
                    'index': '0',
                },
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )
        self.assertEqual(resp_send.status_code, 200)
        self.assertEqual(mock_send.call_count, 2)
        send_job = self.client.get(f'/api/admin/jobs/{resp_send.json()["job_id"]}/').json()['job']
        self.assertEqual(send_job['status'], 'done')
        self.assertEqual(send_job['succeeded'], 2)

        # Verify cancel endpoint halts remaining batch items mid-flight
        from leaderboard.admin_jobs import create_job, is_job_cancelled
        from leaderboard.cert_utils import send_seminar_certificates_batch

        cancel_job_id = create_job('Uji Batal', total=2, owner_id=self.admin.pk)
        sent_nims = []

        def _send_and_cancel(reg, **kwargs):
            sent_nims.append(reg.member_id)
            self.client.post(f'/api/admin/jobs/{cancel_job_id}/cancel/')
            return True

        with patch('leaderboard.cert_utils.send_certificate_email', side_effect=_send_and_cancel):
            res = send_seminar_certificates_batch(
                self.seminar,
                only_unsent=False,
                should_cancel=lambda: is_job_cancelled(cancel_job_id),
            )
        self.assertTrue(res['cancelled'])
        self.assertEqual(len(sent_nims), 1)


class SeminarUploadRealThreadTests(TransactionTestCase):
    def test_upload_add_real_thread_waits_for_transaction_commit(self):
        import time

        admin = User.objects.create_superuser('admin_tx', 'admintx@test.com', 'pass1234')
        now = timezone.now()
        seminar = Seminar.objects.create(
            title='Bedah Buku Real Thread',
            speaker='Narasumber Tx',
            date=now,
            registration_open=now - real_timedelta(days=1),
            registration_close=now + real_timedelta(days=1),
        )
        self.client.force_login(admin)
        add_url = reverse('admin:leaderboard_seminarupload_add')

        with patch('leaderboard.cert_utils.resolve_koha_borrowers_bulk', return_value={}):
            resp = self.client.post(
                add_url,
                data={
                    'seminar': seminar.pk,
                    'target_status': 'registered',
                    'manual_input': 'L200230991\nL200230992',
                    '_save': 'Save',
                },
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(resp.status_code, 200)
        job_id = resp.json()['job_id']

        job = None
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            job = self.client.get(f'/api/admin/jobs/{job_id}/').json()['job']
            if job['status'] != 'running':
                break
            time.sleep(0.05)

        self.assertIsNotNone(job)
        self.assertEqual(job['status'], 'done', msg=f"Unexpected job state: {job}")
        self.assertEqual(job['processed'], 2)
        self.assertEqual(
            SeminarRegistration.objects.filter(seminar=seminar, status='registered').count(),
            2,
        )


class SeminarSecurityQuotaAndVerifyTests(TestCase):
    def setUp(self):
        from django.core.cache import caches
        caches['admin_jobs'].clear()
        cache.clear()
        tmp_media = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_media.cleanup)
        self.enterContext(override_settings(MEDIA_ROOT=tmp_media.name))
        self.admin = User.objects.create_superuser('admin_sec', 'adminsec@test.com', 'pass1234')
        img_buf = BytesIO()
        Image.new('RGB', (1200, 800), color='white').save(img_buf, format='PNG')
        self.cert_file = SimpleUploadedFile('cert_qr.png', img_buf.getvalue(), content_type='image/png')

        now = timezone.now()
        self.seminar = Seminar.objects.create(
            title='Workshop Literasi & SKPI',
            speaker='Dr. Pustakawan',
            date=now + real_timedelta(days=2),
            registration_open=now - real_timedelta(days=1),
            registration_close=now + real_timedelta(days=1),
            max_participants=1,
            claim_code_active=True,
            cert_template=self.cert_file,
            cert_number_template='UMS/LIB-TEST/2026/{num:03d}',
            cert_show_qr=True,
        )

    def tearDown(self):
        from django.core.cache import caches
        caches['admin_jobs'].clear()

    def test_certificate_verify_page_and_qr_pdf_preview(self):
        from leaderboard.cert_utils import generate_certificate_pdf

        reg = SeminarRegistration.objects.create(
            seminar=self.seminar,
            member_id='L200231001',
            email='alumni@ums.ac.id',
            email_manual=True,
            status='attended',
            attended_at=timezone.now(),
        )
        with patch('leaderboard.cert_utils.resolve_koha_borrower_contact', return_value=('Budi Santoso', 'alumni@ums.ac.id')):
            pdf_bytes = generate_certificate_pdf(reg)

        self.assertTrue(pdf_bytes.startswith(b'%PDF'))
        reg.refresh_from_db()
        self.assertEqual(reg.certificate_number, 'UMS/LIB-TEST/2026/001')

        with patch('leaderboard.cert_utils.resolve_koha_borrower_contact', return_value=('Budi Santoso', 'alumni@ums.ac.id')):
            valid_resp = self.client.get(f'/sertifikat/cek/?nomor={reg.certificate_number}')
        self.assertEqual(valid_resp.status_code, 200)
        html = valid_resp.content.decode('utf-8')
        self.assertIn('Sertifikat Terverifikasi Valid', html)
        self.assertIn('Budi Santoso', html)
        self.assertIn('L200231001', html)
        self.assertNotIn('alumni@ums.ac.id', html)

        invalid_resp = self.client.get('/sertifikat/cek/?nomor=TIDAK-ADA-999')
        self.assertEqual(invalid_resp.status_code, 200)
        self.assertIn('Nomor Sertifikat Tidak Ditemukan', invalid_resp.content.decode('utf-8'))

        preview_url = reverse('admin:preview_seminar_certificate', args=[self.seminar.pk])
        self.assertIn(self.client.get(preview_url).status_code, (302, 403))

        self.client.force_login(self.admin)
        prev_resp = self.client.get(f'{preview_url}?show_qr=1&qr_x=80&qr_y=600&name_x=50&name_y=400')
        self.assertEqual(prev_resp.status_code, 200)
        self.assertEqual(prev_resp['Content-Type'], 'application/pdf')
        self.assertTrue(prev_resp.content.startswith(b'%PDF'))

    def test_seminar_material_access_control_and_api_visibility(self):
        from leaderboard.cert_utils import build_seminar_material_token

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                sem = Seminar.objects.create(
                    title='Sem Materi Akses',
                    speaker='Pemateri Akses',
                    date=timezone.now() + real_timedelta(days=1),
                    registration_open=timezone.now() - real_timedelta(days=1),
                    registration_close=timezone.now() + real_timedelta(days=1),
                    material_file=SimpleUploadedFile('modul_literasi.pdf', b'%PDF-1.4\nModul OK', content_type='application/pdf'),
                    material_url='https://drive.google.com/drive/folders/modul-ok',
                )
                Member.objects.create(member_id='REG001', name='Peserta Terdaftar', role='student', email='reg001@ums.ac.id')
                Member.objects.create(member_id='ATT001', name='Peserta Hadir', role='student', email='att001@ums.ac.id')
                SeminarRegistration.objects.create(
                    seminar=sem, member_id='REG001', email='reg001@ums.ac.id', email_manual=True, status='registered'
                )
                SeminarRegistration.objects.create(
                    seminar=sem, member_id='ATT001', email='att001@ums.ac.id', email_manual=True, status='attended', attended_at=timezone.now()
                )

                mat_url = reverse('leaderboard:seminar_material_download', args=[sem.pk])
                media_direct_url = f'/media/{sem.material_file.name}'

                # 1. Anonymous blocked from direct media and download route and bad token
                self.assertEqual(self.client.get(media_direct_url).status_code, 403)
                self.assertEqual(self.client.get(mat_url).status_code, 403)
                self.assertEqual(self.client.get(f'{mat_url}?token=tampered').status_code, 403)

                # 2. Signed email token succeeds even without login session
                tok = build_seminar_material_token(sem.pk)
                tok_resp = self.client.get(f'{mat_url}?token={tok}')
                self.assertEqual(tok_resp.status_code, 200)
                self.assertEqual(b''.join(tok_resp.streaming_content), b'%PDF-1.4\nModul OK')

                # 3. Registered-only verified user cannot access attended-only material
                sess_reg = self.client.session
                sess_reg['verified_seminar_nims'] = ['REG001']
                sess_reg.save()
                self.assertEqual(self.client.get(mat_url).status_code, 403)
                list_reg = self.client.get('/api/seminar/list/?member_id=REG001').json()
                row_reg = next(s for s in list_reg['seminars'] if s['id'] == sem.pk)
                self.assertTrue(row_reg['has_material'])
                self.assertIsNone(row_reg['material_download_url'])
                self.assertIsNone(row_reg['material_url'])

                # 4. Attended + unverified hides URLs and sets has_material_locked=True
                anon_client = self.client.__class__()
                list_unverified = anon_client.get('/api/seminar/list/?member_id=ATT001').json()
                row_unv = next(s for s in list_unverified['seminars'] if s['id'] == sem.pk)
                self.assertTrue(row_unv['has_material'])
                self.assertTrue(row_unv['has_material_locked'])
                self.assertIsNone(row_unv['material_download_url'])
                self.assertIsNone(row_unv['material_url'])

                # 5. Attended + verified exposes material_download_url & material_url and serves 200
                sess_att = self.client.session
                sess_att['verified_seminar_nims'] = ['ATT001']
                sess_att.save()
                list_ver = self.client.get('/api/seminar/list/?member_id=ATT001').json()
                row_ver = next(s for s in list_ver['seminars'] if s['id'] == sem.pk)
                self.assertEqual(row_ver['material_download_url'], mat_url)
                self.assertEqual(row_ver['material_url'], 'https://drive.google.com/drive/folders/modul-ok')
                self.assertFalse(row_ver['has_material_locked'])

                dl_resp = self.client.get(mat_url)
                self.assertEqual(dl_resp.status_code, 200)
                self.assertEqual(b''.join(dl_resp.streaming_content), b'%PDF-1.4\nModul OK')

                # 6. Staff user can access both route and /media/seminar_materials/
                self.client.force_login(self.admin)
                self.assertEqual(self.client.get(media_direct_url).status_code, 200)
                staff_dl = self.client.get(mat_url)
                self.assertEqual(staff_dl.status_code, 200)
                b''.join(staff_dl.streaming_content)


    def test_quota_enforcement_ics_and_health(self):
        Member.objects.create(member_id='L200231011', name='Peserta Satu', role='student', email='p1@student.ums.ac.id')
        Member.objects.create(member_id='L200231012', name='Peserta Dua', role='student', email='p2@student.ums.ac.id')

        with patch('leaderboard.views._resolve_koha_or_local_member', side_effect=[
            (Member.objects.get(member_id='L200231011'), 'Peserta Satu', 'p1@student.ums.ac.id'),
            (Member.objects.get(member_id='L200231012'), 'Peserta Dua', 'p2@student.ums.ac.id'),
        ]):
            r1 = self.client.post(
                '/api/seminar/register/',
                data=json.dumps({'member_id': 'L200231011', 'seminar_id': self.seminar.pk}),
                content_type='application/json',
            )
            self.assertEqual(r1.status_code, 200)

            r2 = self.client.post(
                '/api/seminar/register/',
                data=json.dumps({'member_id': 'L200231012', 'seminar_id': self.seminar.pk}),
                content_type='application/json',
            )
            self.assertEqual(r2.status_code, 400)
            self.assertIn('penuh', r2.json()['error'].lower())

        list_resp = self.client.get('/api/seminar/list/').json()
        sem_item = next(s for s in list_resp['seminars'] if s['id'] == self.seminar.pk)
        self.assertTrue(sem_item['is_full'])
        self.assertEqual(sem_item['remaining_quota'], 0)
        self.assertEqual(sem_item['registered_count'], 1)

        with patch('leaderboard.views.get_live_members', return_value=[]), \
             patch('leaderboard.views.get_live_daily_visits', return_value=[]):
            ov = self.client.get('/api/overview/?include_kiosk=1').json()
        kiosk_sem = next(s for s in ov['kiosk']['seminars'] if s['id'] == self.seminar.pk)
        self.assertTrue(kiosk_sem['is_full'])
        self.assertEqual(kiosk_sem['reg_status'], 'Kuota Penuh')

        ics_resp = self.client.get(f'/api/seminar/{self.seminar.pk}/calendar.ics')
        self.assertEqual(ics_resp.status_code, 200)
        self.assertIn('text/calendar', ics_resp['Content-Type'])
        ics_body = ics_resp.content.decode('utf-8')
        self.assertIn('BEGIN:VCALENDAR', ics_body)
        self.assertIn('SUMMARY:Workshop Literasi & SKPI', ics_body)

        health_resp = self.client.get('/health/')
        self.assertEqual(health_resp.status_code, 200)
        self.assertEqual(health_resp.json()['status'], 'ok')

    def test_rate_limiting_on_claim_and_verify_owner(self):
        SeminarRegistration.objects.create(
            seminar=self.seminar,
            member_id='L200231020',
            email='owner@ums.ac.id',
            email_manual=True,
            status='registered',
        )

        for _ in range(5):
            r = self.client.post(
                '/api/seminar/claim/',
                data=json.dumps({'member_id': 'L200231020', 'seminar_id': self.seminar.pk, 'claim_code': 'WRONG1'}),
                content_type='application/json',
            )
            self.assertEqual(r.status_code, 400)

        r6 = self.client.post(
            '/api/seminar/claim/',
            data=json.dumps({'member_id': 'L200231020', 'seminar_id': self.seminar.pk, 'claim_code': self.seminar.claim_code}),
            content_type='application/json',
        )
        self.assertEqual(r6.status_code, 429)

        with patch('leaderboard.views._get_owner_verification_emails', return_value={'owner@ums.ac.id'}):
            for _ in range(5):
                rv = self.client.post(
                    '/api/seminar/verify-owner/',
                    data=json.dumps({'member_id': 'L200231020', 'email': 'wrong@ums.ac.id'}),
                    content_type='application/json',
                )
                self.assertEqual(rv.status_code, 403)

            rv6 = self.client.post(
                '/api/seminar/verify-owner/',
                data=json.dumps({'member_id': 'L200231020', 'email': 'owner@ums.ac.id'}),
                content_type='application/json',
            )
            self.assertEqual(rv6.status_code, 429)

    def test_seminar_upload_skipped_items_and_send_certificates_after(self):
        SeminarRegistration.objects.create(
            seminar=self.seminar,
            member_id='L200231031',
            email='lama@ums.ac.id',
            email_manual=True,
            status='attended',
            attended_at=timezone.now(),
            certificate_pdf=SimpleUploadedFile('existing.pdf', b'%PDF-1.4\n', content_type='application/pdf'),
        )
        upload = SeminarUpload(
            seminar=self.seminar,
            target_status='attended',
            manual_input='L200231031\nL200231032',
            send_certificates_after=True,
        )
        upload._skip_processing = True
        upload.save()

        with patch('leaderboard.cert_utils.resolve_koha_borrowers_bulk', return_value={
            'L200231031': ('Peserta Lama', 'lama@ums.ac.id'),
            'L200231032': ('Peserta Baru', 'baru@ums.ac.id'),
        }), \
             patch('leaderboard.cert_utils.resolve_koha_borrower_contact', return_value=('Peserta', 'test@ums.ac.id')), \
             patch('leaderboard.cert_utils.generate_certificate_pdf'), \
             patch('leaderboard.cert_utils.send_certificate_email', return_value=True) as mock_email:
            res = upload.process_upload()

        self.assertEqual(res['skipped'], 1)
        self.assertEqual(res['skipped_items'], ['L200231031'])
        self.assertGreaterEqual(res['email_sent'], 1)
        self.assertGreaterEqual(mock_email.call_count, 1)

    def test_leaderboard_config_changelist_redirects_to_settings_form(self):
        cfg = LeaderboardConfig.get_config()
        self.client.force_login(self.admin)

        cl_url = reverse('admin:leaderboard_leaderboardconfig_changelist')
        resp = self.client.get(cl_url)
        self.assertRedirects(
            resp,
            reverse('admin:leaderboard_leaderboardconfig_change', args=[cfg.pk]),
        )

        # Unprivileged / non-staff cannot access or bypass changelist redirect
        self.client.logout()
        anon_resp = self.client.get(cl_url)
        self.assertEqual(anon_resp.status_code, 302)
        self.assertIn('/login', anon_resp['Location'])

    def test_seminar_projector_view_json_and_toggle_redirect(self):
        SeminarRegistration.objects.create(seminar=self.seminar, member_id='L200231051', status='registered')
        SeminarRegistration.objects.create(seminar=self.seminar, member_id='L200231052', status='attended')

        proj_url = reverse('admin:seminar_projector', args=[self.seminar.pk])
        anon = self.client.get(proj_url)
        self.assertEqual(anon.status_code, 302)

        self.client.force_login(self.admin)
        resp = self.client.get(proj_url)
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertIn(self.seminar.claim_code, html)
        self.assertIn('<svg', html)
        self.assertIn(f'/seminar/?klaim={self.seminar.pk}', html)

        json_resp = self.client.get(f'{proj_url}?format=json').json()
        self.assertEqual(json_resp['registered_count'], 2)
        self.assertEqual(json_resp['attended_count'], 1)
        self.assertEqual(json_resp['claim_code'], self.seminar.claim_code)

        toggle_url = reverse('admin:toggle_seminar_claim_code', args=[self.seminar.pk]) + '?next=projector'
        t_resp = self.client.post(toggle_url, {'next': 'projector'})
        self.assertRedirects(t_resp, proj_url)
        self.seminar.refresh_from_db()
        self.assertFalse(self.seminar.claim_code_active)

        masked_resp = self.client.get(proj_url)
        self.assertEqual(masked_resp.status_code, 200)
        masked_html = masked_resp.content.decode('utf-8')
        self.assertNotIn(self.seminar.claim_code, masked_html)
        self.assertIn('id="projQrAside" data-active="false"', masked_html)
        self.assertIn('id="projQrActiveWrap" class="proj-qr-active-wrap"', masked_html)
        self.assertNotIn('id="projQrActiveWrap" style="display:flex', masked_html)

    def test_seminar_broadcast_reminder_get_and_async_post(self):
        SeminarRegistration.objects.create(
            seminar=self.seminar,
            member_id='L200231061',
            email='pendaftar@ums.ac.id',
            email_manual=True,
            status='registered',
        )
        SeminarRegistration.objects.create(
            seminar=self.seminar,
            member_id='L200231062',
            email='hadir@ums.ac.id',
            email_manual=True,
            status='attended',
        )

        bc_url = reverse('admin:seminar_broadcast', args=[self.seminar.pk])
        self.client.force_login(self.admin)

        get_resp = self.client.get(bc_url)
        self.assertEqual(get_resp.status_code, 200)
        self.assertIn('seminarBroadcastForm', get_resp.content.decode('utf-8'))

        mail.outbox.clear()
        with patch('leaderboard.admin.launch_job_thread', side_effect=AdminBatchProgressJobTests._run_inline), \
             patch('leaderboard.cert_utils.resolve_koha_borrower_contact', return_value=('Budi', None)):
            post_resp = self.client.post(
                bc_url,
                data={
                    'target': 'registered',
                    'subject': 'Pengingat Besok',
                    'message': 'Jangan lupa hadir tepat waktu.',
                    'attach_ics': '1',
                },
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(post_resp.status_code, 200)
        job_id = post_resp.json()['job_id']
        job = self.client.get(f'/api/admin/jobs/{job_id}/').json()['job']
        self.assertEqual(job['status'], 'done')
        self.assertEqual(job['succeeded'], 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['pendaftar@ums.ac.id'])
        self.assertEqual(mail.outbox[0].attachments[0][0], f'seminar-{self.seminar.pk}.ics')

    def test_seminar_broadcast_attended_with_material_without_cert_template(self):
        from leaderboard.cert_utils import build_seminar_material_download_url

        now = timezone.now()
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                sem = Seminar.objects.create(
                    title='Diskusi Tanpa Sertifikat',
                    speaker='Pemateri Diskusi',
                    date=now + real_timedelta(days=1),
                    registration_open=now - real_timedelta(days=1),
                    registration_close=now + real_timedelta(days=1),
                    material_file=SimpleUploadedFile('handout.pdf', b'%PDF-1.4\nHandout', content_type='application/pdf'),
                    material_url='https://drive.google.com/drive/folders/handout',
                )
                SeminarRegistration.objects.create(
                    seminar=sem, member_id='BC001', email='bc1@ums.ac.id', email_manual=True, status='registered'
                )
                SeminarRegistration.objects.create(
                    seminar=sem, member_id='BC002', email='bc2@ums.ac.id', email_manual=True, status='attended', attended_at=now
                )

                bc_url = reverse('admin:seminar_broadcast', args=[sem.pk])
                self.client.force_login(self.admin)
                html = self.client.get(bc_url).content.decode('utf-8')
                self.assertIn('name="target" value="attended"', html)
                self.assertIn('id="id_attach_material"', html)

                mail.outbox.clear()
                with patch('leaderboard.admin.launch_job_thread', side_effect=AdminBatchProgressJobTests._run_inline), \
                     patch('leaderboard.cert_utils.resolve_koha_borrower_contact', return_value=('Peserta Diskusi', None)):
                    resp = self.client.post(
                        bc_url,
                        data={
                            'target': 'attended',
                            'subject': 'Materi Diskusi',
                            'message': 'Terima kasih sudah mengikuti diskusi.',
                            'attach_material': '1',
                        },
                        HTTP_X_REQUESTED_WITH='XMLHttpRequest',
                    )
                self.assertEqual(resp.status_code, 200)
                job_id = resp.json()['job_id']
                job = self.client.get(f'/api/admin/jobs/{job_id}/').json()['job']
                self.assertEqual(job['status'], 'done')
                self.assertEqual(job['succeeded'], 1)
                self.assertEqual(len(mail.outbox), 1)
                self.assertEqual(mail.outbox[0].to, ['bc2@ums.ac.id'])
                self.assertEqual(mail.outbox[0].attachments[0][0], 'handout.pdf')
                self.assertIn(build_seminar_material_download_url(sem.pk), mail.outbox[0].body)
                self.assertIn('https://drive.google.com/drive/folders/handout', mail.outbox[0].body)


class PointTransactionAdminGroupingTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser('admin_pt_grp', 'admin_pt_grp@test.local', 'pass1234')

    def test_changelist_grouping_and_filters(self):
        t1 = PointTransaction.objects.create(
            cardnumber='L200231101', amount=25, transaction_type='seminar', description='Kehadiran Seminar: AI'
        )
        t2 = PointTransaction.objects.create(
            cardnumber='L200231102', amount=-50, transaction_type='redeem', description='Redeem Poin: Tumbler'
        )
        t3 = PointTransaction.objects.create(
            cardnumber='L200231103', amount=25, transaction_type='seminar', description='Kehadiran Seminar: AI'
        )
        PointTransaction.objects.filter(pk=t1.pk).update(created_at=timezone.make_aware(datetime(2026, 12, 1, 9, 0)))
        PointTransaction.objects.filter(pk=t2.pk).update(created_at=timezone.make_aware(datetime(2026, 12, 1, 10, 0)))
        PointTransaction.objects.filter(pk=t3.pk).update(created_at=timezone.make_aware(datetime(2026, 12, 1, 11, 0)))

        url = reverse('admin:leaderboard_pointtransaction_changelist')
        self.client.force_login(self.admin)

        with patch('leaderboard.cert_utils.resolve_koha_borrowers_bulk', return_value={}):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200)
            html = resp.content.decode('utf-8')
            self.assertIn('ptGroupTabsBar', html)
            self.assertIn('ptGroupPicker', html)
            self.assertTrue(resp.context['pt_group_rows'])

            ordered_pks = [obj.pk for obj in resp.context['cl'].result_list]
            # Seminar: AI has the newest tx (11:00), so both AI rows sit together before Redeem (10:00)
            self.assertEqual(ordered_pks, [t3.pk, t1.pk, t2.pk])

            desc_resp = self.client.get(url, {'tx_desc': 'Kehadiran Seminar: AI'})
            self.assertEqual(desc_resp.status_code, 200)
            self.assertFalse(desc_resp.context['pt_group_rows'])
            self.assertEqual([obj.pk for obj in desc_resp.context['cl'].result_list], [t3.pk, t1.pk])

            type_resp = self.client.get(url, {'transaction_type__exact': 'redeem'})
            self.assertEqual(type_resp.status_code, 200)
            self.assertEqual([obj.pk for obj in type_resp.context['cl'].result_list], [t2.pk])

            sort_resp = self.client.get(url, {'o': '1'})
            self.assertEqual(sort_resp.status_code, 200)
            self.assertFalse(sort_resp.context['pt_group_rows'])


class SecurityAndIntegrityRegressionTests(TestCase):
    def setUp(self):
        self.staff_ro = User.objects.create_user('staff_ro', 'staff_ro@test.local', 'pw123456')
        self.staff_ro.is_staff = True
        self.staff_ro.save()
        self.api_key = APIKey.objects.create(name='IntegrationTestKey')

    def test_protected_media_blocks_path_traversal_variants(self):
        now = timezone.now()
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                sem = Seminar.objects.create(
                    title='Sem Traversal',
                    speaker='Spk',
                    date=now,
                    registration_open=now - real_timedelta(days=1),
                    registration_close=now + real_timedelta(days=1),
                )
                reg = SeminarRegistration.objects.create(seminar=sem, member_id='L200239991', status='attended')
                reg.certificate_pdf.save('Sertifikat_L200239991_test.pdf', SimpleUploadedFile('c.pdf', b'%PDF-1.4\n', content_type='application/pdf'))

                rel = reg.certificate_pdf.name
                for attempt in (f'/media/{rel}', f'/media/./{rel}', f'/media/other/../{rel}'):
                    resp = self.client.get(attempt)
                    self.assertEqual(resp.status_code, 403, f"Expected 403 on {attempt}, got {resp.status_code}")

    @override_settings(CAS_LOCAL_DEV=False)
    def test_dev_login_returns_404_when_cas_local_dev_false(self):
        resp = self.client.get(reverse('dev_login'))
        self.assertEqual(resp.status_code, 404)

    def test_integration_add_points_validation_and_redeem_lock(self):
        Member.objects.create(member_id='L200239992', name='Santi')
        headers = {'HTTP_X_API_KEY': str(self.api_key.key)}

        bad_bool = self.client.post(
            '/api/v1/member/L200239992/add_points/',
            data=json.dumps({'amount': True}),
            content_type='application/json',
            **headers,
        )
        self.assertEqual(bad_bool.status_code, 400)

        bad_float = self.client.post(
            '/api/v1/member/L200239992/add_points/',
            data=json.dumps({'amount': 0.5}),
            content_type='application/json',
            **headers,
        )
        self.assertEqual(bad_float.status_code, 400)

        with patch('leaderboard.integration_views.get_member_total_points', return_value=10):
            ok = self.client.post(
                '/api/v1/member/l200239992/add_points/',
                data=json.dumps({'amount': 10, 'description': 'Quiz'}),
                content_type='application/json',
                **headers,
            )
        self.assertEqual(ok.status_code, 200)
        tx = PointTransaction.objects.get(cardnumber='L200239992')
        self.assertEqual(tx.transaction_type, 'other')
        self.assertEqual(tx.amount, 10)

    def test_staff_without_permissions_forbidden_on_mutating_and_export_admin_endpoints(self):
        self.client.force_login(self.staff_ro)
        resp_reset = self.client.post(reverse('admin:leaderboard_config_reset_today'))
        self.assertEqual(resp_reset.status_code, 403)

        resp_csv = self.client.get(reverse('admin:leaderboard_pointtransaction_export_filtered_csv'))
        self.assertEqual(resp_csv.status_code, 403)

        reward = Reward.objects.create(name='Mug', description='x', points_cost=10, stock=1)
        resp_toggle = self.client.post(reverse('admin:toggle_reward_active', args=[reward.pk]))
        self.assertEqual(resp_toggle.status_code, 403)

    def test_seminar_count_excludes_registration_and_counts_attendance_once(self):
        from leaderboard.koha_utils import get_live_members

        now = timezone.now()
        sem1 = Seminar.objects.create(
            title='Sem Hadir 1',
            speaker='Spk',
            date=now,
            registration_open=now - real_timedelta(days=1),
            registration_close=now + real_timedelta(days=1),
        )
        sem2 = Seminar.objects.create(
            title='Sem Daftar Saja',
            speaker='Spk',
            date=now,
            registration_open=now - real_timedelta(days=1),
            registration_close=now + real_timedelta(days=1),
        )
        SeminarRegistration.objects.create(
            seminar=sem1, member_id='L200239993', status='attended', attended_at=now
        )
        SeminarRegistration.objects.create(
            seminar=sem2, member_id='L200239993', status='registered'
        )
        PointTransaction.objects.create(
            cardnumber='L200239993', amount=2, transaction_type='seminar', description='Pendaftaran Seminar: Sem Hadir 1'
        )
        PointTransaction.objects.create(
            cardnumber='L200239993', amount=15, transaction_type='seminar', description='Kehadiran Seminar: Sem Hadir 1'
        )
        PointTransaction.objects.create(
            cardnumber='L200239993', amount=0, transaction_type='seminar', description='Pendaftaran Seminar: Sem Daftar Saja'
        )

        koha_conn = MagicMock()
        cur = MagicMock()
        cur._rows = []

        def _exec(sql, params=None):
            if 'FROM borrowers' in sql:
                cur._rows = [(1, 'L200239993', 'Dani', 'Pratama', 'S', 'FTI', None, 'TI', '', 'FTI')]
            else:
                cur._rows = []

        cur.execute.side_effect = _exec
        cur.fetchall.side_effect = lambda: list(cur._rows)
        koha_conn.cursor.return_value.__enter__.return_value = cur

        with patch('leaderboard.koha_utils.connections', {'koha': koha_conn}), \
             patch('leaderboard.koha_utils._get_satellite_scans', return_value={}):
            cache.clear()
            members = get_live_members(timezone.localdate() - real_timedelta(days=7), timezone.localdate(), search_q='L200239993')

        self.assertEqual(len(members), 1)
        self.assertEqual(members[0]['s_cnt'], 1)


class SeminarMediaCompressionAndCleanupTests(TestCase):
    def _make_png(self, size, name='upload.png', mode='RGB'):
        buf = BytesIO()
        color = (47, 49, 133, 200) if mode == 'RGBA' else (47, 49, 133)
        Image.new(mode, size, color=color).save(buf, format='PNG')
        return SimpleUploadedFile(name, buf.getvalue(), content_type='image/png')

    def test_seminar_and_reward_uploads_compress_to_webp_and_cleanup_orphans(self):
        from django.core.files.storage import default_storage

        now = timezone.now()
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                sem = Seminar.objects.create(
                    title='Sem Media Compress',
                    speaker='Spk',
                    date=now,
                    registration_open=now - real_timedelta(days=1),
                    registration_close=now + real_timedelta(days=1),
                    image=self._make_png((2400, 1600), 'poster_big.png'),
                    cert_template=self._make_png((3508, 2480), 'tpl_huge.png', mode='RGBA'),
                )
                self.assertTrue(sem.image.name.endswith('.webp'))
                self.assertTrue(sem.cert_template.name.endswith('.webp'))

                with default_storage.open(sem.image.name, 'rb') as f_img:
                    with Image.open(f_img) as im:
                        self.assertEqual(im.width, 1280)
                        self.assertEqual(im.format, 'WEBP')

                with default_storage.open(sem.cert_template.name, 'rb') as f_tpl:
                    with Image.open(f_tpl) as tpl_im:
                        self.assertEqual(tpl_im.width, 2480)
                        self.assertEqual(tpl_im.format, 'WEBP')

                old_poster_name = sem.image.name
                old_tpl_name = sem.cert_template.name
                self.assertTrue(default_storage.exists(old_poster_name))

                sem.image = self._make_png((1600, 900), 'poster_v2.png')
                sem.save()
                self.assertNotEqual(sem.image.name, old_poster_name)
                self.assertFalse(default_storage.exists(old_poster_name))
                new_poster_name = sem.image.name

                sem.delete()
                self.assertFalse(default_storage.exists(new_poster_name))
                self.assertFalse(default_storage.exists(old_tpl_name))

                reward = Reward.objects.create(
                    name='Merch Test',
                    description='x',
                    points_cost=50,
                    stock=2,
                    image=self._make_png((1000, 1000), 'merch_big.png'),
                )
                self.assertTrue(reward.image.name.endswith('.webp'))
                with default_storage.open(reward.image.name, 'rb') as f_rw:
                    with Image.open(f_rw) as rw_im:
                        self.assertLessEqual(max(rw_im.size), 500)
                        self.assertEqual(rw_im.format, 'WEBP')
                rw_path = reward.image.name
                reward.delete()
                self.assertFalse(default_storage.exists(rw_path))

    def test_preview_certificate_handles_missing_template_file_cleanly(self):
        from django.core.files.storage import default_storage

        admin_user = User.objects.create_superuser('admin_cert_miss', 'acm@test.local', 'pass1234')
        self.client.force_login(admin_user)
        now = timezone.now()
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                sem = Seminar.objects.create(
                    title='Sem Cert Preview Guard',
                    speaker='Spk',
                    date=now,
                    registration_open=now - real_timedelta(days=1),
                    registration_close=now + real_timedelta(days=1),
                    cert_template=self._make_png((2000, 1414), 'tpl_guard.png'),
                )
                preview_url = reverse('admin:preview_seminar_certificate', args=[sem.pk])
                ok_resp = self.client.get(
                    f'{preview_url}?name_x=46&name_y=369&nim_x=50&nim_y=630&number_x=52&number_y=221'
                    '&font_size=52&color=%231e293b&font_family=arialbd.ttf&show_nim=0&show_number=1'
                    '&number_tpl=UMS%2FLIB-SEM%2F2026%2F%7Bnum%3A03d%7D&show_qr=0&qr_x=85&qr_y=780'
                )
                self.assertEqual(ok_resp.status_code, 200)
                self.assertEqual(ok_resp['Content-Type'], 'application/pdf')

                default_storage.delete(sem.cert_template.name)
                miss_resp = self.client.get(preview_url)
                self.assertEqual(miss_resp.status_code, 404)
                self.assertIn('tidak ditemukan di server', miss_resp.content.decode('utf-8'))

                change_resp = self.client.get(reverse('admin:leaderboard_seminar_change', args=[sem.pk]))
                self.assertEqual(change_resp.status_code, 200)
                html = change_resp.content.decode('utf-8')
                self.assertIn('File template sertifikat tidak ditemukan di server.', html)
                self.assertNotIn('id="btn-preview-real-pdf"', html)

    def test_manual_certificate_number_preserved_in_email_verify_and_list_editable(self):
        from django.conf import settings
        from django.core import mail
        from urllib.parse import quote
        from leaderboard.cert_utils import generate_certificate_pdf, send_certificate_email

        admin_user = User.objects.create_superuser('admin_manual_cert', 'amc@test.local', 'pass1234')
        self.client.force_login(admin_user)
        now = timezone.now()
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(
                MEDIA_ROOT=tmp_media,
                EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
            ):
                sem = Seminar.objects.create(
                    title='Sem Nomor Manual',
                    speaker='Spk Manual',
                    date=now,
                    registration_open=now - real_timedelta(days=1),
                    registration_close=now + real_timedelta(days=1),
                    cert_template=self._make_png((2000, 1414), 'tpl_manual.png'),
                    cert_show_number=False,
                    cert_number_template='UMS/AUTO/{num:03d}',
                )
                Member.objects.create(member_id='MNL001', name='Peserta Manual', role='student', email='mnl@ums.ac.id')
                reg = SeminarRegistration.objects.create(
                    seminar=sem,
                    member_id='MNL001',
                    email='mnl@ums.ac.id',
                    email_manual=True,
                    status='attended',
                    attended_at=now,
                    certificate_number='042/PERPUS/UMS/2026',
                )

                with patch('leaderboard.cert_utils.resolve_koha_borrower_contact', return_value=('Peserta Manual', 'mnl@ums.ac.id')):
                    generate_certificate_pdf(reg, member_name='Peserta Manual')
                    reg.refresh_from_db()
                    self.assertEqual(reg.certificate_number, '042/PERPUS/UMS/2026')
                    first_pdf_size = reg.certificate_pdf.size

                    mail.outbox.clear()
                    sent_ok = send_certificate_email(reg, member_name='Peserta Manual', target_email='mnl@ums.ac.id')
                    self.assertTrue(sent_ok)
                    self.assertEqual(len(mail.outbox), 1)
                    self.assertIn('Nomor Sertifikat: 042/PERPUS/UMS/2026', mail.outbox[0].body)
                    expected_verify_url = f"{settings.SITE_BASE_URL}/sertifikat/cek/?nomor={quote('042/PERPUS/UMS/2026', safe='')}"
                    self.assertIn(expected_verify_url, mail.outbox[0].body)

                    v_resp = self.client.get(f"/sertifikat/cek/?nomor={quote('042/PERPUS/UMS/2026', safe='')}")
                    self.assertEqual(v_resp.status_code, 200)
                    self.assertIn('Sertifikat Terverifikasi Valid', v_resp.content.decode('utf-8'))

                    changelist_url = reverse('admin:leaderboard_seminarregistration_changelist') + f'?seminar__id__exact={sem.pk}'
                    cl_get = self.client.get(changelist_url)
                    self.assertEqual(cl_get.status_code, 200)
                    cl_html = cl_get.content.decode('utf-8')
                    self.assertIn('form-0-certificate_number', cl_html)
                    self.assertIn('Waktu (Daftar / Hadir)', cl_html)
                    self.assertIn('Nomor Sertifikat', cl_html)

                    cl_post = self.client.post(changelist_url, {
                        'action': '',
                        'index': '0',
                        '_save': 'Save',
                        'form-TOTAL_FORMS': '1',
                        'form-INITIAL_FORMS': '1',
                        'form-MIN_NUM_FORMS': '0',
                        'form-MAX_NUM_FORMS': '1000',
                        'form-0-id': str(reg.pk),
                        'form-0-certificate_number': '099/REV/UMS/2026',
                    })
                    self.assertIn(cl_post.status_code, (200, 302))
                    reg.refresh_from_db()
                    self.assertEqual(reg.certificate_number, '099/REV/UMS/2026')
                    self.assertTrue(bool(reg.certificate_pdf))
                    self.assertGreater(first_pdf_size, 0)

    def test_seminar_material_upload_validation_and_orphan_cleanup(self):
        from django.core.files.storage import default_storage
        from leaderboard.admin import SeminarAdminForm

        now = timezone.now()
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                pdf_v1 = SimpleUploadedFile('materi_v1.pdf', b'%PDF-1.4\nSlide 1', content_type='application/pdf')
                sem = Seminar.objects.create(
                    title='Sem Materi Cleanup',
                    speaker='Pemateri',
                    date=now,
                    registration_open=now - real_timedelta(days=1),
                    registration_close=now + real_timedelta(days=1),
                    material_file=pdf_v1,
                    material_url='https://drive.google.com/drive/folders/abc123',
                )
                self.assertTrue(sem.material_file.name.startswith('seminar_materials/'))
                old_mat_name = sem.material_file.name
                self.assertTrue(default_storage.exists(old_mat_name))

                pdf_v2 = SimpleUploadedFile('materi_v2.pptx', b'PK\x03\x04slide2', content_type='application/vnd.openxmlformats-officedocument.presentationml.presentation')
                sem.material_file = pdf_v2
                sem.save()
                self.assertNotEqual(sem.material_file.name, old_mat_name)
                self.assertFalse(default_storage.exists(old_mat_name))
                new_mat_name = sem.material_file.name
                self.assertTrue(default_storage.exists(new_mat_name))

                # Admin form validation rejects disallowed extension and >25MB
                base_data = {
                    'title': 'Form Materi Test',
                    'category': 'seminar',
                    'event_mode': 'offline',
                    'speaker': 'Pembicara',
                    'location': 'Ruang Seminar',
                    'date_0': timezone.localtime(now).strftime('%Y-%m-%d'),
                    'date_1': '09:00',
                    'registration_open_0': timezone.localtime(now - real_timedelta(days=1)).strftime('%Y-%m-%d'),
                    'registration_open_1': '08:00',
                    'registration_close_0': timezone.localtime(now + real_timedelta(days=1)).strftime('%Y-%m-%d'),
                    'registration_close_1': '17:00',
                    'points_register': 2,
                    'points_attend': 15,
                    'cert_font_family': 'arialbd.ttf',
                    'cert_name_font_size': 52,
                    'cert_name_color': '#1e293b',
                    'cert_name_pos_x': 50,
                    'cert_name_pos_y': 560,
                    'cert_nim_pos_x': 50,
                    'cert_nim_pos_y': 630,
                    'cert_number_pos_x': 50,
                    'cert_number_pos_y': 320,
                }
                bad_ext_form = SeminarAdminForm(
                    data=base_data,
                    files={'material_file': SimpleUploadedFile('malware.html', b'<script>alert(1)</script>', content_type='text/html')},
                )
                self.assertFalse(bad_ext_form.is_valid())
                self.assertIn('material_file', bad_ext_form.errors)

                big_file = SimpleUploadedFile('giant.pdf', b'%PDF-1.4\n', content_type='application/pdf')
                big_file.size = 26 * 1024 * 1024
                big_form = SeminarAdminForm(data=base_data, files={'material_file': big_file})
                self.assertFalse(big_form.is_valid())
                self.assertIn('material_file', big_form.errors)

                sem.delete()
                self.assertFalse(default_storage.exists(new_mat_name))

    def test_send_certificate_email_attaches_small_material_and_links_large(self):
        from django.conf import settings
        from django.core import mail
        from leaderboard.cert_utils import (
            build_seminar_material_download_url,
            send_certificate_email,
        )

        now = timezone.now()
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(
                MEDIA_ROOT=tmp_media,
                EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
            ):
                sem = Seminar.objects.create(
                    title='Sem Materi Email',
                    speaker='Pemateri Uji',
                    date=now,
                    registration_open=now - real_timedelta(days=1),
                    registration_close=now + real_timedelta(days=1),
                    cert_template=self._make_png((2000, 1414), 'tpl_mat.png'),
                    cert_number_template='UMS/MAT/2026/{num:03d}',
                    material_file=SimpleUploadedFile('slide_kecil.pdf', b'%PDF-1.4\nSmall slide', content_type='application/pdf'),
                    material_url='https://drive.google.com/drive/folders/materi-ums',
                )
                Member.objects.create(member_id='MAT001', name='Peserta Materi', role='student', email='mat@ums.ac.id')
                reg = SeminarRegistration.objects.create(
                    seminar=sem,
                    member_id='MAT001',
                    email='mat@ums.ac.id',
                    email_manual=True,
                    status='attended',
                    attended_at=now,
                )

                with patch('leaderboard.cert_utils.resolve_koha_borrower_contact', return_value=('Peserta Materi', 'mat@ums.ac.id')):
                    mail.outbox.clear()
                    ok = send_certificate_email(reg, member_name='Peserta Materi', target_email='mat@ums.ac.id')
                    self.assertTrue(ok)
                    self.assertEqual(len(mail.outbox), 1)
                    msg = mail.outbox[0]
                    # 2 attachments: certificate PDF + small material file
                    self.assertEqual(len(msg.attachments), 2)
                    att_names = [a[0] for a in msg.attachments]
                    self.assertTrue(any(n.startswith('Sertifikat_MAT001') for n in att_names))
                    self.assertIn('slide_kecil.pdf', att_names)
                    expected_url = build_seminar_material_download_url(sem.pk)
                    self.assertTrue(expected_url.startswith(settings.SITE_BASE_URL))
                    self.assertIn(expected_url, msg.body)
                    self.assertIn('https://drive.google.com/drive/folders/materi-ums', msg.body)

                    # > 5 MB material should NOT attach to email, only link in body
                    mail.outbox.clear()
                    large_bytes = b'%PDF-1.4\n' + (b'A' * (5 * 1024 * 1024 + 100))
                    sem.material_file = SimpleUploadedFile('slide_besar.pdf', large_bytes, content_type='application/pdf')
                    sem.save()
                    reg.refresh_from_db()
                    ok2 = send_certificate_email(reg, member_name='Peserta Materi', target_email='mat@ums.ac.id')
                    self.assertTrue(ok2)
                    self.assertEqual(len(mail.outbox), 1)
                    msg2 = mail.outbox[0]
                    self.assertEqual(len(msg2.attachments), 1)
                    self.assertTrue(msg2.attachments[0][0].startswith('Sertifikat_MAT001'))
                    self.assertIn(build_seminar_material_download_url(sem.pk), msg2.body)


class AdminRBACAndUserAdminTests(TestCase):
    def setUp(self):
        from leaderboard.rbac import ensure_librarian_admin_group

        self.group = ensure_librarian_admin_group(sync=True)
        self.superadmin = User.objects.create_user(
            username='mam708',
            email='mam708@ums.ac.id',
            password='pw123456',
            is_staff=True,
            is_superuser=True,
        )
        self.librarian = User.objects.create_user(
            username='librarian1',
            email='lib1@ums.ac.id',
            password='pw123456',
            is_staff=True,
            is_superuser=False,
        )
        self.librarian.groups.add(self.group)

    def test_librarian_operational_access_and_restricted_system_menus(self):
        self.client.force_login(self.librarian)

        for allowed_url in (
            '/admin/',
            '/admin/leaderboard/seminar/',
            '/admin/leaderboard/seminarregistration/',
            '/admin/leaderboard/reward/',
            '/admin/leaderboard/redemptionclaim/',
            '/admin/leaderboard/pointtransaction/',
            '/admin/leaderboard/member/',
        ):
            resp = self.client.get(allowed_url)
            self.assertEqual(resp.status_code, 200, f"Expected 200 for librarian on {allowed_url}")

        dash_html = self.client.get('/admin/').content.decode('utf-8', errors='ignore')
        self.assertNotIn('/admin/leaderboard/apikey/', dash_html)
        self.assertNotIn('/admin/auth/user/', dash_html)
        self.assertNotIn('/admin/leaderboard/systemlog/', dash_html)

        for forbidden_url in (
            '/admin/leaderboard/apikey/',
            '/admin/leaderboard/systemlog/',
            '/admin/leaderboard/leaderboardconfig/',
            '/admin/leaderboard/pointpolicy/',
            '/admin/auth/user/',
            '/admin/auth/group/',
        ):
            resp = self.client.get(forbidden_url)
            self.assertEqual(resp.status_code, 403, f"Expected 403 for librarian on {forbidden_url}")

    def test_superadmin_can_manage_unfold_user_group_and_api_keys(self):
        self.client.force_login(self.superadmin)

        for url in (
            '/admin/auth/user/',
            f'/admin/auth/user/{self.librarian.pk}/change/',
            '/admin/auth/user/add/',
            f'/admin/auth/user/{self.librarian.pk}/password/',
            '/admin/auth/group/',
            f'/admin/auth/group/{self.group.pk}/change/',
            '/admin/leaderboard/apikey/',
        ):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f"Expected 200 for superadmin on {url}")

        list_html = self.client.get('/admin/auth/user/').content.decode('utf-8', errors='ignore')
        self.assertIn('Superadmin', list_html)
        self.assertIn('Admin Perpustakaan', list_html)





