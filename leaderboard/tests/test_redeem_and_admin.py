import json
import re
import tempfile
from contextlib import contextmanager
from datetime import date, datetime, timedelta as real_timedelta
from io import BytesIO
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, RequestFactory, TestCase, override_settings
from PIL import Image
from django.urls import reverse
from django.utils import timezone

from leaderboard.context_processors import cas_settings
from leaderboard.models import (
    Faculty,
    LeaderboardConfig,
    Member,
    PointPolicy,
    PointTransaction,
    RedemptionClaim,
    Reward,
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
            if 'FROM borrowers' in sql and 'GROUP BY' in sql and params:
                d_from = params[0]
                borrow_cnt = borrows_by_from.get(d_from, 0)
                cursor._rows = [
                    (1, card, 'Ayu', '', 'STD1', 'CS', None, 0, borrow_cnt, None, None, None)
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
                'leaderboard.koha_utils._get_satellite_visits',
                side_effect=lambda df, dt: visits_by_from.get(df, {}),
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
            created_at=timezone.make_aware(datetime(2026, 11, 5, 10, 0))
        )
        # 10 XP on Nov 20 (AFTER wallet Nov 15)
        tx_new = PointTransaction.objects.create(
            cardnumber='L200220001', amount=10, transaction_type='seminar', description='After wallet reset'
        )
        PointTransaction.objects.filter(pk=tx_new.pk).update(
            created_at=timezone.make_aware(datetime(2026, 11, 20, 10, 0))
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
            created_at=timezone.make_aware(datetime(2026, 11, 20, 10, 0))
        )
        self.client.force_login(user)

        koha_conn, _ = _mock_koha_single_row(('',))
        orig_member_sfu = Member.objects.select_for_update
        with self._mock_koha_and_sat_for_points(card='L200220030'):
            with patch('leaderboard.views.connections', {'koha': koha_conn}):
                with patch('leaderboard.views.date') as vd, patch('leaderboard.koha_utils.datetime') as kdt:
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
        resp = self.client.get(url)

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
        resp = self.client.get(url)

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
        resp = self.client.get(url)

        self.assertEqual(resp.status_code, 302)
        config.refresh_from_db()
        self.assertEqual(config.reset_mode, 'manual')
        self.assertEqual(config.manual_reset_date, date(2026, 9, 15))
        self.assertEqual(config.wallet_reset_mode, 'manual')
        self.assertEqual(config.wallet_manual_reset_date, date.today())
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
        resp = self.client.get(url)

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

        self.client.get(reject_url)
        self.client.get(reject_url)
        self.client.get(process_url)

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

