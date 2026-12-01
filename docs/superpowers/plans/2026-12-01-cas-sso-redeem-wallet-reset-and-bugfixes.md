# CAS SSO Redeem, Separate Wallet Reset, & Critical Bugfixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Migrate merchandise redemption to UMS CAS SSO authentication (removing OTP and reading primary email live from Koha), separate Leaderboard XP reset from Shopping Wallet reset in `LeaderboardConfig`, and resolve critical double-deduction, refund, catalog image, and seminar count bugs.

**Architecture:** Extend `LeaderboardConfig` and `RedemptionClaim` in one Django migration; update `koha_utils.py` to separate wallet reset calculation and handle signed `redeem` refund aggregation without inflating leaderboard XP; open `LibrarianCASBackend` to valid Koha patrons while locking admin access to `LIBRARIAN`; replace OTP views/UI with session-authenticated 1-click redeem and "Kupon Saya"; and fix `RedemptionClaimAdmin` + dual-reset quick controls.

**Tech Stack:** Django 5, Django Unfold Admin, `django-cas-ng`, MySQL 8.0 / Koha Read-Only (`koha` & `koha_satellite` via `pymysql`), Vanilla JS.

**Specs:**
- `docs/superpowers/specs/2026-12-01-cas-sso-redeem-and-bugfixes-design.md`
- `docs/superpowers/specs/2026-12-01-separate-wallet-reset-design.md`

## Global Constraints
- Public leaderboard (`/`) and TV Kiosk (`/tv/`, `/kiosk/`) remain completely accessible without login.
- `koha` and `satellite` databases remain strictly read-only; never execute write SQL against Koha.
- `Member.level` continues to follow `total_p` (Skor Klasemen); `available_p` (Saldo Belanja) always follows `LeaderboardConfig.get_active_wallet_reset_date()` regardless of dashboard date filters.
- Default `wallet_reset_mode` is `'auto_yearly'` (month `8` = August) with `wallet_start_date` floor defaulting to `date(2026, 8, 1)`.
- Never fabricate `@student.ums.ac.id` emails for merchandise redemption or CAS member sync.
- Run test suite inside Docker against test DBs (`koha` and `satellite` mocked/patched in unit tests since `'TEST': {'NAME': None}` is configured).

## Review Focus
1. Non-`LIBRARIAN` patron (`student`/`lecturer`/`staff`) logs in via CAS SSO and tries to visit `/admin/`: login succeeds on `/` (`is_staff=False`), `/admin/` denies access. -> Pinned in Task 3.
2. Lecturer/Staff whose CAS `userid` differs from Koha `cardnumber` logs in via CAS SSO: `Member.member_id` stores canonical `cardnumber` and matches Koha points. -> Pinned in Task 3.
3. Admin changes `Reward.points_cost` after a user submits a claim, then rejects that claim: refund restores `RedemptionClaim.points_spent` (original cost), not new cost. -> Pinned in Task 5.
4. Patron has empty/NULL `borrowers.email` in Koha during redeem: `api_redeem_submit` still succeeds (`status='pending'`, QR generated) without SMTP error or `@student.ums.ac.id` fallback. -> Pinned in Task 4.
5. User selects *"Bulan Ini"* or *"Sepanjang Masa (`2020-01-01`)"* filter pill on dashboard and views detail/redeems: `total_p` reflects filter, while `available_p` and redeem balance strictly use `get_active_wallet_reset_date()` (floored at `wallet_start_date`). -> Pinned in Task 2 & Task 4.

---

### File Structure Map
- `leaderboard/models.py` — `LeaderboardConfig` wallet fields + `get_active_wallet_reset_date()`, `RedemptionClaim.points_spent`, `Reward.image_url` property.
- `leaderboard/migrations/0026_*.py` — Combined schema migration for `LeaderboardConfig` and `RedemptionClaim`.
- `leaderboard/koha_utils.py` — Signed `redeem` refund aggregation, normalized `seminar_counts` lookup, `get_live_member_detail()` dual-date `available_p` + date metadata.
- `leaderboard/cas_backend.py` — Unified CAS backend allowing all active Koha patrons (`is_staff=False` unless `LIBRARIAN`), syncing `Member` & `cardnumber`.
- `leaderboard/cas_views.py` — Prioritize `?next=` on `CASLogoutView`.
- `leaderboard/views.py` & `leaderboard/urls.py` — `get_member_total_points()` using wallet reset date, `_resolve_authenticated_member()`, `_get_koha_primary_email()`, `api_redeem_submit`, `api_my_claims`, `410` deprecation for OTP endpoints.
- `leaderboard/integration_views.py` — Populate `points_spent` on `integration_redeem`.
- `leaderboard/context_processors.py` — Expose `auth_member_data` JSON context safely to templates.
- `leaderboard/admin.py` & `leaderboard/templates/leaderboard/admin/leaderboard_config_banner.html` — Separate Klasemen vs Wallet fieldsets & quick-reset buttons; remove duplicate point deduction in `process_claim_view`; add stock + point refund + `cache.clear()` in `reject_claim_view` & `mark_as_claimed`.
- `leaderboard/templates/leaderboard/base.html` & `static/js/main.js` — Header SSO login/logout & "Kupon Saya", 1-click SSO redeem modal, "Aktif sejak ..." subtitles in profile modal.
- `leaderboard/tests/` — Isolated unit test modules per component.

---

### Task 1: Model Extensions & Database Migration

**Files:**
- Modify: `leaderboard/models.py:113-150`, `leaderboard/models.py:374-392`, `leaderboard/models.py:749-840`
- Create: `leaderboard/tests/__init__.py`, `leaderboard/tests/test_models_reset.py`
- Create: `leaderboard/migrations/0026_*.py` (generated via `makemigrations`)

**Interfaces:**
- Produces on `LeaderboardConfig`:
  - Fields: `wallet_reset_mode: CharField`, `wallet_yearly_reset_month: IntegerField`, `wallet_manual_reset_date: DateField | None`, `wallet_start_date: DateField` (default `date(2026, 8, 1)`)
  - `@classmethod get_active_wallet_reset_date(cls) -> datetime.date`
- Produces on `RedemptionClaim`:
  - Field: `points_spent: IntegerField` (default `0`)
- Produces on `Reward`:
  - `@property image_url(self) -> str | None`

- [ ] **Step 1: Write failing tests for wallet reset date rules, `RedemptionClaim.points_spent`, and `Reward.image_url`**

Create `leaderboard/tests/__init__.py` (empty) and `leaderboard/tests/test_models_reset.py`:
```python
from datetime import date
from unittest.mock import patch
from django.test import TestCase
from leaderboard.models import LeaderboardConfig, Reward, Member, RedemptionClaim


class WalletResetConfigTests(TestCase):
    def test_auto_yearly_respects_wallet_start_date_floor(self):
        cfg = LeaderboardConfig.objects.create(
            reset_mode='auto_semester',
            wallet_reset_mode='auto_yearly',
            wallet_yearly_reset_month=8,
            wallet_start_date=date(2026, 8, 1),
        )
        with patch('leaderboard.models.date') as mock_date:
            mock_date.today.return_value = date(2026, 12, 1)
            mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
            self.assertEqual(LeaderboardConfig.get_active_reset_date(), date(2026, 7, 1))
            self.assertEqual(LeaderboardConfig.get_active_wallet_reset_date(), date(2026, 8, 1))

        cfg.wallet_start_date = date(2026, 10, 1)
        cfg.save()
        with patch('leaderboard.models.date') as mock_date:
            mock_date.today.return_value = date(2026, 12, 1)
            mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
            self.assertEqual(LeaderboardConfig.get_active_wallet_reset_date(), date(2026, 10, 1))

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

    def test_reward_image_url_and_claim_points_spent(self):
        reward = Reward.objects.create(name='Mug UMS', description='x', points_cost=50, stock=5)
        self.assertIsNone(reward.image_url)
        member = Member.objects.create(member_id='L200220001', name='Budi')
        claim = RedemptionClaim.objects.create(code='UMS-REDEEM-TEST01', member=member, reward=reward, points_spent=50)
        self.assertEqual(claim.points_spent, 50)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `docker-compose exec -T web python manage.py test leaderboard.tests.test_models_reset`
Expected: FAIL (`TypeError` on unknown kwargs `wallet_reset_mode` / `points_spent`).

- [ ] **Step 3: Implement model additions in `leaderboard/models.py`**

- Import `date` at top-level of `leaderboard/models.py` (`from datetime import timedelta, date`) and remove local `from datetime import date` inside `get_active_reset_date()` so module-level `date` is used consistently.
- On `Reward` (around line 148): add `@property def image_url(self)` returning `self.image.url if self.image else None`.
- On `RedemptionClaim` (around line 385): add `points_spent = models.IntegerField(default=0, help_text="Jumlah poin yang dipotong saat penukaran")`.
- On `LeaderboardConfig` (lines 750-840): add `WALLET_RESET_MODE_CHOICES = [('never', 'Akumulasi Terus (Sejak Tanggal Mulai Program)'), ('auto_yearly', 'Otomatis Tahunan'), ('auto_semester', 'Otomatis Tiap Semester (Jan & Jul)'), ('manual', 'Manual (Reset Kapan Saja)')]`, fields `wallet_reset_mode` (default `'auto_yearly'`), `wallet_yearly_reset_month` (default `8`), `wallet_manual_reset_date` (`null=True, blank=True`), `wallet_start_date` (`default=date(2026, 8, 1)`), and `@classmethod def get_active_wallet_reset_date(cls)` enforcing `max(schedule_date, floor)` for `auto_yearly` / `auto_semester`, `floor` for `never`, and `wallet_manual_reset_date or floor` for `manual`.

- [ ] **Step 4: Generate and apply migration, then run tests**

Run:
`docker-compose exec -T web python manage.py makemigrations leaderboard`
`docker-compose exec -T web python manage.py migrate`
`docker-compose exec -T web python manage.py test leaderboard.tests.test_models_reset`
Expected: Migration created & applied; all 3 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add leaderboard/models.py leaderboard/migrations/ leaderboard/tests/
git commit -m "feat: add independent wallet reset config, claim points_spent, and Reward.image_url"
```

---

### Task 2: Dual-Date Wallet Calculation, Signed Refund Aggregation, & Seminar Fix

**Files:**
- Modify: `leaderboard/koha_utils.py:248-490`
- Modify: `leaderboard/views.py:248-275`
- Modify: `leaderboard/integration_views.py:156-163`
- Create: `leaderboard/tests/test_koha_wallet_and_refund.py`

**Interfaces:**
- Consumes: `LeaderboardConfig.get_active_wallet_reset_date()`, `LeaderboardConfig.get_active_reset_date()`, `RedemptionClaim.points_spent`
- Produces:
  - `koha_utils.get_live_member_detail(cardnumber: str, date_from: date, date_to: date) -> dict | None` returning `total_p`, `available_p`, `redeemed_p`, `leaderboard_reset_date`, `wallet_reset_date`, `wallet_reset_mode`
  - `views.get_member_total_points(cardnumber: str) -> int` (wallet balance using `get_active_wallet_reset_date()`)

- [ ] **Step 1: Write failing tests for signed redeem/refund math, seminar uppercase lookup, dual-date isolation from dashboard filter, and integration claim `points_spent`**

Create `leaderboard/tests/test_koha_wallet_and_refund.py` mocking `connections['koha']` cursor rows and `_get_satellite_visits`:
```python
from datetime import date, timedelta
from unittest.mock import patch, MagicMock
from django.core.cache import cache
from django.test import TestCase
from leaderboard.models import LeaderboardConfig, PointTransaction, PointPolicy, Reward, Member, APIKey
from leaderboard.koha_utils import get_live_members, get_live_member_detail
from leaderboard.views import get_member_total_points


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

    def _mock_koha_and_sat(self, sat_by_from, borrows_by_from, card='l200220001'):
        # Helper configures MagicMock cursor returning row (1, card, 'Ayu', '', 'STD1', 'CS', None, 0, borrow_cnt, None, None, None)
        ...

    def test_refund_restores_available_p_without_inflating_total_p_and_normalizes_seminar(self):
        PointTransaction.objects.create(cardnumber='L200220001', amount=15, transaction_type='seminar', description='Sem 1')
        PointTransaction.objects.create(cardnumber='L200220001', amount=-50, transaction_type='redeem', description='Redeem')
        PointTransaction.objects.create(cardnumber='L200220001', amount=50, transaction_type='redeem', description='Refund')

        with self._mock_koha_and_sat({date(2026, 8, 1): {'L200220001': 10}}, {date(2026, 8, 1): 0}, card='l200220001'):
            members = get_live_members(date(2026, 8, 1), date(2026, 12, 1), search_q='L200220001')
        m = members[0]
        # 10 visits * 2 + 15 seminar = 35 gross XP; refund must NOT raise total_p above 35
        self.assertEqual(m['total_p'], 35)
        self.assertEqual(m['available_p'], 35)
        self.assertEqual(m['s_cnt'], 1)

    def test_detail_wallet_ignores_dashboard_date_filter_and_adds_metadata(self):
        from datetime import datetime, timedelta as real_timedelta
        from django.utils import timezone
        # 5 visits in Aug..Nov (10 XP), 2 visits in Nov..Dec (4 XP)
        tx = PointTransaction.objects.create(cardnumber='L200220001', amount=20, transaction_type='seminar', description='Aug Sem')
        PointTransaction.objects.filter(pk=tx.pk).update(created_at=timezone.make_aware(datetime(2026, 9, 1, 12, 0)))
        with self._mock_koha_and_sat({date(2026, 8, 1): {'L200220001': 5}, date(2026, 11, 1): {'L200220001': 2}}, {date(2026, 8, 1): 0, date(2026, 11, 1): 0}):
            with patch('leaderboard.views.date') as vd, patch('leaderboard.koha_utils.datetime') as kdt:
                vd.today.return_value = date(2026, 12, 1)
                kdt.date.today.return_value = date(2026, 12, 1)
                kdt.timedelta = real_timedelta
                detail = get_live_member_detail('L200220001', date(2026, 11, 1), date(2026, 12, 1))
                wallet_pts = get_member_total_points('L200220001')

        self.assertEqual(detail['total_p'], 4)
        self.assertEqual(detail['available_p'], 30)  # 5*2 + 20 from wallet date 2026-08-01
        self.assertEqual(wallet_pts, 30)
        self.assertEqual(detail['leaderboard_reset_date'], '2026-11-01')
        self.assertEqual(detail['wallet_reset_date'], '2026-08-01')
        self.assertEqual(detail['wallet_reset_mode'], 'manual')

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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `docker-compose exec -T web python manage.py test leaderboard.tests.test_koha_wallet_and_refund`
Expected: FAIL (`total_p` includes refund or `available_p == 4` instead of `30`, `s_cnt == 0`, `points_spent == 0`).

- [ ] **Step 3: Update `koha_utils.py`, `views.py`, and `integration_views.py`**

- In `leaderboard/koha_utils.py`:
  - Refactor lines 250-275: track signed redeem balance:
    - Annotate/iterate `PointTransaction.objects.filter(created_at__date__gte=date_from)` or `created_at__gte=date_from`.
    - For `ttype == 'redeem'`: `local_redeemed[cnum] += -amt` (negative deduction adds positive spent; positive refund subtracts spent!). After the loop, clamp `local_redeemed[cnum] = max(0, local_redeemed[cnum])`.
    - For `ttype != 'redeem'` and `amt < 0`: `local_redeemed[cnum] += abs(amt)`.
    - For `ttype != 'redeem'` and `amt > 0`: `local_earned[cnum] += amt`.
  - Include `'redeemed_p': redeemed_pt` in each member dictionary returned by `get_live_members`!
  - Fix line 367: `s_cnt = seminar_counts.get(card_str, 0)`.
  - In `get_live_member_detail(cardnumber, date_from, date_to)` (lines 433-486):
    - Determine `config = LeaderboardConfig.get_config()`, `wallet_from = LeaderboardConfig.get_active_wallet_reset_date()`, `today = datetime.date.today()`.
    - Match exact member (`next((m for m in members if m['id'].upper() == cardnumber.strip().upper()), members[0])`).
    - If `date_from != wallet_from or date_to != today`: fetch `wallet_members = get_live_members(wallet_from, today, search_q=cardnumber)` and copy `available_p` and `redeemed_p` from the matching member dict into a shallow copy `member = dict(member)`.
    - Attach `member['leaderboard_reset_date'] = date_from.isoformat()`, `member['wallet_reset_date'] = wallet_from.isoformat()`, `member['wallet_reset_mode'] = config.wallet_reset_mode`.
- In `leaderboard/views.py`:
  - Update `get_member_total_points(cardnumber)` (line 251) to use `first = LeaderboardConfig.get_active_wallet_reset_date()`.
  - Keep `get_member_gross_points(cardnumber)` using `LeaderboardConfig.get_active_reset_date()`.
- In `leaderboard/integration_views.py`:
  - Pass `points_spent=locked_reward.points_cost` to `RedemptionClaim.objects.create(...)` at line 157.

- [ ] **Step 4: Run tests to verify pass**

Run: `docker-compose exec -T web python manage.py test leaderboard.tests.test_koha_wallet_and_refund`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add leaderboard/koha_utils.py leaderboard/views.py leaderboard/integration_views.py leaderboard/tests/test_koha_wallet_and_refund.py
git commit -m "fix: separate wallet calculation, handle signed redeem refunds, and normalize seminar lookup"
```

---

### Task 3: CAS SSO Authentication Expansion & Public Logout Redirect Fix

**Files:**
- Modify: `leaderboard/cas_backend.py:10-105`
- Modify: `leaderboard/cas_views.py:27-40`
- Create: `leaderboard/tests/test_cas_auth.py`

**Interfaces:**
- Produces:
  - `LibrarianCASBackend.authenticate(request, ticket=None, service=None) -> User | None` (grants `is_staff=is_superuser=True` only for `LIBRARIAN`; creates/links `Member` with canonical `cardnumber` and Koha primary `email` for all valid Koha patrons)
  - `CASLogoutView` honoring `request.GET['next']` / `request.POST['next']` before `CAS_LOGOUT_NEXT_PAGE`

- [ ] **Step 1: Write failing tests for student/lecturer CAS login + admin denial + canonical `cardnumber` linking + public `?next=/` logout**

Create `leaderboard/tests/test_cas_auth.py`:
- `test_student_cas_login_succeeds_without_admin_and_links_member`: mocks `CASBackend.authenticate` returning `User(username='L200220001')` and `connections['koha']` returning `('L200220001', 'STD1', 'CS', 'Pratama', 'Dina', 'dina@ums.ac.id')`; asserts returned `user.is_staff is False`, `user.is_superuser is False`, `user.member.member_id == 'L200220001'`, `user.member.email == 'dina@ums.ac.id'`, and `self.client.force_login(user); self.client.get('/admin/').status_code == 302`.
- `test_lecturer_userid_maps_to_canonical_cardnumber`: mocks `User(username='budi.dosen')` matching Koha `('06123456', 'TC1', 'ENG', 'Santoso', 'Budi', 'budi@ums.ac.id')`; asserts `user.member.member_id == '06123456'`, `user.member.role == 'lecturer'`, and `user.email == 'budi@ums.ac.id'`.
- `test_librarian_gets_staff_and_unknown_rejected`: verifies `LIBRARIAN` gets `is_staff=True`, while user absent from Koha & without CAS library attributes returns `None`.
- `test_cas_logout_prefers_query_next_over_setting`: requests `/accounts/logout/?next=/` with `CAS_LOGOUT_COMPLETELY=False` (or mocking `get_cas_client`) and asserts redirect target ends at `/` rather than `/admin/login/`.

- [ ] **Step 2: Run test to verify it fails**

Run: `docker-compose exec -T web python manage.py test leaderboard.tests.test_cas_auth`
Expected: FAIL (`student` returns `None`, `next` redirects to `/admin/login/`).

- [ ] **Step 3: Implement `cas_backend.py` and `cas_views.py`**

- In `leaderboard/cas_backend.py`:
  - Rename helper method or extend `resolve_koha_patron(username, attributes)`:
    - Query Koha: `SELECT cardnumber, categorycode, branchcode, surname, firstname, email FROM borrowers WHERE UPPER(userid) = %s OR UPPER(cardnumber) = %s LIMIT 1`.
    - Check `_get_role_from_category(cat) != 'unknown'` and not `STAT` in `cat` or `STATISTICAL`/`ADMIN` in full name.
    - Check `is_librarian = cat in librarian_cats` (or fallback CAS attribute library keywords).
    - Return `(allowed: bool, is_librarian: bool, info: dict)`.
  - In `authenticate()`:
    - When `allowed` is `True`: update `user.is_staff = is_librarian`, `user.is_superuser = is_librarian`, update `first_name`, `last_name`, `email` (using primary email from Koha if present), `user.save()`.
    - If `info.get('cardnumber')`: `Member.objects.update_or_create` (matching existing `member_id=cardnumber` cleanly, linking `user=user`, setting `name`, `role`, `faculty` via `Faculty.objects.filter(code=branch).first()`, and `email = info['email'] or None` — never writing `@student.ums.ac.id` fallback).
    - When `allowed` is `False`: revoke `is_staff=False, is_superuser=False`, add user-friendly error message, `return None`.
- In `leaderboard/cas_views.py:28-32`:
  - Change `next_url` order to `request.GET.get("next") or request.POST.get("next") or getattr(settings, "CAS_LOGOUT_NEXT_PAGE", None) or "/admin/login/"`.

- [ ] **Step 4: Run test to verify it passes**

Run: `docker-compose exec -T web python manage.py test leaderboard.tests.test_cas_auth`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add leaderboard/cas_backend.py leaderboard/cas_views.py leaderboard/tests/test_cas_auth.py
git commit -m "feat: allow valid Koha patrons to sign in via CAS SSO while keeping admin restricted to librarians"
```

---

### Task 4: SSO Redeem Endpoints, My Claims API, Live Koha Primary Email, & Auth Context

**Files:**
- Modify: `leaderboard/views.py:299-528`
- Modify: `leaderboard/urls.py:20-25`
- Modify: `leaderboard/context_processors.py:1-9`
- Create: `leaderboard/tests/test_redeem_and_admin.py` (Part 1: redeem & auth API tests)

**Interfaces:**
- Produces:
  - `POST /api/redeem/submit/` (`api_redeem_submit`) -> JSON `{success, message, code, reward_name, points_cost, remaining_points}` (`401` with `login_required: True` if anonymous)
  - `GET /api/redeem/my-claims/` (`api_my_claims`) -> JSON `{success, claims: [{code, reward_name, points_spent, status, status_display, created_at, claimed_at}]}`
  - `cas_settings(request)` context includes `auth_member_data` dict (`isAuthenticated`, `memberId`, `name`, `role`, `isLibrarian`, `loginUrl`, `logoutUrl`)

- [ ] **Step 1: Write failing tests for SSO-only redeem, primary email lookup (including empty email), `select_for_update` stock protection, wallet date enforcement under filter, `api_my_claims`, and `410` on old OTP endpoints**

Add test class `RedeemFlowTests` in `leaderboard/tests/test_redeem_and_admin.py`:
- `test_anonymous_redeem_returns_401_login_required`: `POST /api/redeem/submit/` anonymous -> `401`, `login_required=True`.
- `test_authenticated_redeem_deducts_once_records_points_spent_and_handles_empty_koha_email`: logs in user linked to `Member('L200220001', email='')`, mocks `get_member_total_points=100` & Koha primary email `None`, `POST /api/redeem/submit/` with `reward_id` (`points_cost=40, stock=2`) -> `200`, `RedemptionClaim.count() == 1`, `claim.points_spent == 40`, `PointTransaction.filter(transaction_type='redeem').count() == 1`, `amount == -40`, `reward.stock == 1`, no `@student.ums.ac.id` mail sent.
- `test_authenticated_redeem_sends_confirmation_to_live_koha_primary_email`: mocks Koha returning `'real.user@ums.ac.id'`, checks `len(mail.outbox) == 1` and `mail.outbox[0].to == ['real.user@ums.ac.id']`.
- `test_my_claims_returns_only_logged_in_members_claims`: verifies user A only sees user A's claims.
- `test_old_otp_endpoints_return_410`: `/api/redeem/request-otp/` and `/api/redeem/confirm/` return `410`.

- [ ] **Step 2: Run test to verify it fails**

Run: `docker-compose exec -T web python manage.py test leaderboard.tests.test_redeem_and_admin.RedeemFlowTests`
Expected: FAIL (`404` for `/api/redeem/submit/` and `/api/redeem/my-claims/`).

- [ ] **Step 3: Implement `views.py`, `urls.py`, and `context_processors.py`**

- In `leaderboard/views.py`:
  - Add `_resolve_authenticated_member(user)`: uses `getattr(user, 'member', None)` first, else looks up `Member.objects.filter(member_id__iexact=user.username).first() or _sync_single_member_from_koha(user.username)` (update `_sync_single_member_from_koha` so it does NOT fabricate `@student.ums.ac.id` when Koha email is blank — keep `None`), linking `member.user = user` if unlinked.
  - Add `_get_koha_primary_email(member_id, fallback_member=None, fallback_user=None)`: queries `SELECT email FROM borrowers WHERE UPPER(cardnumber) = %s OR UPPER(userid) = %s LIMIT 1`; returns first non-empty email that is not `@student.ums.ac.id` auto-fallback unless it came genuinely from Koha `borrowers.email` or `user.email`.
  - Implement `api_redeem_submit(request)`: `@require_POST` / POST check, require `request.user.is_authenticated` (else `401`), resolve `member` (else `404`), enforce `allow_librarians_to_redeem`, check `points = get_member_total_points(member.member_id) >= reward.points_cost`, `transaction.atomic()` with `Reward.objects.select_for_update()`, create `-locked_reward.points_cost` `PointTransaction`, decrement `stock`, create `RedemptionClaim(..., points_spent=locked_reward.points_cost, status='pending')`, `cache.clear()`, send confirmation email to live primary Koha email if present (catch/log SMTP error cleanly so redeem never fails on email), return `JsonResponse`.
  - Implement `api_my_claims(request)`: require `request.user.is_authenticated` (`401`), return `RedemptionClaim.objects.filter(member=member).select_related('reward')` serialized.
  - Update `api_request_otp` and `api_verify_otp_and_redeem` to return `JsonResponse({'success': False, 'error': 'Penukaran poin sekarang menggunakan Login CAS SSO UMS.'}, status=410)`.
- In `leaderboard/urls.py`: add `path('api/redeem/submit/', views.api_redeem_submit, name='api_redeem_submit')` and `path('api/redeem/my-claims/', views.api_my_claims, name='api_my_claims')`.
- In `leaderboard/context_processors.py`: expose `auth_member_data` (resolving linked `Member` safely with `try/except`) and `AUTH_LOGIN_URL` (`/accounts/dev-login/?next=/` when `CAS_LOCAL_DEV` else `/accounts/login/?next=/`).

- [ ] **Step 4: Run test to verify it passes**

Run: `docker-compose exec -T web python manage.py test leaderboard.tests.test_redeem_and_admin.RedeemFlowTests`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add leaderboard/views.py leaderboard/urls.py leaderboard/context_processors.py leaderboard/tests/test_redeem_and_admin.py
git commit -m "feat: add CAS SSO 1-click redeem, my-claims API, and live Koha primary email lookup"
```

---

### Task 5: Admin Panel Dual-Reset Controls & Claim Processing Bugfixes

**Files:**
- Modify: `leaderboard/admin.py:22-113`, `leaderboard/admin.py:348-440`
- Modify: `leaderboard/templates/leaderboard/admin/leaderboard_config_banner.html:1-37`
- Modify: `leaderboard/tests/test_redeem_and_admin.py` (Part 2: admin claim & dual-reset quick views)

**Interfaces:**
- Consumes: `LeaderboardConfig` wallet fields + `get_active_wallet_reset_date()`, `RedemptionClaim.points_spent`
- Produces:
  - Admin URLs `leaderboard_config_reset_wallet_today` and `leaderboard_config_auto_yearly_wallet`
  - Fixed `RedemptionClaimAdmin.process_claim_view`, `reject_claim_view`, `mark_as_claimed`

- [ ] **Step 1: Write failing tests for admin claim approve/reject bugfixes and dual-reset quick actions**

Append `AdminClaimAndConfigTests` to `leaderboard/tests/test_redeem_and_admin.py`:
- `test_process_claim_does_not_deduct_points_twice_and_clears_cache`: creates claim (`points_spent=50`) + initial `-50` `PointTransaction`, calls `process-claim/` as staff user -> `claim.status == 'claimed'`, `PointTransaction.filter(transaction_type='redeem').count() == 1` (no second deduction!), cache cleared.
- `test_reject_claim_refunds_original_points_spent_even_if_reward_price_changed`: creates claim with `points_spent=50` + `-50` tx, updates `reward.points_cost = 90` and `stock = 4`, calls `reject-claim/` -> `claim.status == 'rejected'`, `reward.stock == 5`, refund `PointTransaction` created with `amount == 50`, `transaction_type == 'redeem'` (NOT `90`), cache cleared.
- `test_mark_as_claimed_bulk_action_ignores_rejected_claims`: runs `mark_as_claimed` on 1 pending and 1 rejected claim -> rejected claim stays `'rejected'`.
- `test_admin_quick_reset_wallet_does_not_overwrite_leaderboard_reset`: posts/gets `quick-reset-wallet-today/` and verifies `config.reset_mode` / `manual_reset_date` untouched while `wallet_reset_mode == 'manual'` and `wallet_manual_reset_date == date.today()`.

- [ ] **Step 2: Run test to verify it fails**

Run: `docker-compose exec -T web python manage.py test leaderboard.tests.test_redeem_and_admin.AdminClaimAndConfigTests`
Expected: FAIL (`PointTransaction` count is `2` on process, missing refund transaction on reject, missing wallet reset URL).

- [ ] **Step 3: Update `leaderboard/admin.py` and `leaderboard_config_banner.html`**

- In `LeaderboardConfigAdmin` (`leaderboard/admin.py:22-113`):
  - Update `list_display` to show both `get_active_reset_date` and `get_active_wallet_reset_date`.
  - Update `conditional_fields` for both Klasemen and Wallet fields (`wallet_yearly_reset_month: 'wallet_reset_mode === "auto_yearly"'`, `wallet_manual_reset_date: 'wallet_reset_mode === "manual"'`, `wallet_start_date: 'wallet_reset_mode !== "manual"'`).
  - Split `fieldsets` into 3 sections per spec: *Pengaturan Siklus Klasemen (XP Kompetisi & Level)*, *Pengaturan Siklus Poin Belanja (Saldo Tukar Merchandise)*, *Visibilitas Staf Perpustakaan & Patron Tertentu*.
  - Add `active_wallet_reset_date_formatted` to `changeform_view` context.
  - Add `quick_reset_wallet_today_view` and `quick_auto_yearly_wallet_view` (both calling `cache.clear()`).
- In `leaderboard_config_banner.html`:
  - Render 2 side-by-side cards (`grid grid-cols-1 lg:grid-cols-2 gap-4`): Left card = Klasemen (`active_reset_date_formatted`, quick buttons *Reset Klasemen Hari Ini*, *Otomatis Semester*); Right card = Poin Belanja (`active_wallet_reset_date_formatted`, quick buttons *Reset Poin Belanja Hari Ini*, *Otomatis Tahunan*).
- In `RedemptionClaimAdmin` (`leaderboard/admin.py:367-440`):
  - `process_claim_view`: remove `PointTransaction.objects.create(...)`; update `status='claimed'`, `claimed_at=timezone.now()`, call `cache.clear()`.
  - `reject_claim_view`: inside `transaction.atomic()`, set `status='rejected'`, increment `Reward.stock`, create refund `PointTransaction(cardnumber=obj.member.member_id, amount=(obj.points_spent or obj.reward.points_cost), transaction_type='redeem', description=f"Refund Klaim Ditolak ({obj.code}): {obj.reward.name}")`, call `cache.clear()`.
  - `mark_as_claimed`: update only `queryset.filter(status='pending')`, call `cache.clear()`.

- [ ] **Step 4: Run test to verify it passes**

Run: `docker-compose exec -T web python manage.py test leaderboard.tests.test_redeem_and_admin.AdminClaimAndConfigTests`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add leaderboard/admin.py leaderboard/templates/leaderboard/admin/leaderboard_config_banner.html leaderboard/tests/test_redeem_and_admin.py
git commit -m "fix: eliminate double point deduction, add accurate claim refund, and add dual-reset admin UI"
```

---

### Task 6: Frontend Header Auth Controls, 1-Click SSO Redeem, "Kupon Saya", & Verification

**Files:**
- Modify: `leaderboard/templates/leaderboard/base.html:65-100`
- Modify: `static/js/main.js:215-225`, `static/js/main.js:740-792`, `static/js/main.js:1038-1244`
- Modify: `leaderboard/tests/test_redeem_and_admin.py` (smoke check template rendering & static catalog URL)

**Interfaces:**
- Consumes: `auth_member_data` from `context_processors.py`, `Reward.image_url`, `/api/redeem/submit/`, `/api/redeem/my-claims/`, `data.leaderboard_reset_date`, `data.wallet_reset_date`, `data.wallet_reset_mode`

- [ ] **Step 1: Write failing template/UI contract test verifying header SSO buttons, `AUTH_USER` payload, and `reward.image_url` rendering**

Add `PublicAuthUITests` to `leaderboard/tests/test_redeem_and_admin.py`:
- Requests `GET /` anonymously: response contains `Masuk SSO UMS` and `/accounts/login/` (or `dev-login`), and JSON script `auth-user-data` has `isAuthenticated: false`.
- Logs in member via `force_login`, requests `GET /`: response contains `Kupon Saya`, `Keluar`, `/accounts/logout/?next=/`, and `auth-user-data` contains `memberId` and `isAuthenticated: true`.

- [ ] **Step 2: Run test to verify it fails**

Run: `docker-compose exec -T web python manage.py test leaderboard.tests.test_redeem_and_admin.PublicAuthUITests`
Expected: FAIL (`Masuk SSO UMS` / `auth-user-data` missing).

- [ ] **Step 3: Update `base.html` and `static/js/main.js`**

- In `leaderboard/templates/leaderboard/base.html`:
  - Render `{{ auth_member_data|json_script:"auth-user-data" }}` and initialize `const AUTH_USER = JSON.parse(document.getElementById('auth-user-data')?.textContent || '{}');`.
  - In `.header-right` (before theme toggle): render compact SSO buttons (`Masuk SSO UMS` when logged out; user name + `Kupon Saya` button triggering `openMyClaimsModal()` + `Keluar` link when logged in), ensuring mobile responsiveness.
- In `static/js/main.js`:
  - Add small Indonesian date formatter helper `formatIndoDateShort(isoStr)` (e.g., `2026-08-01` -> `1 Agu 2026`).
  - In `renderModal(data, role)` lines 776-784: append `<div style="font-size:0.68rem; color:var(--muted); margin-top:2px;">...</div>` showing `Aktif sejak ...` using `data.leaderboard_reset_date` under **Skor Klasemen** and `data.wallet_reset_mode === 'never' ? 'Akumulasi sejak ...' : 'Aktif sejak ...'` using `data.wallet_reset_date` under **Saldo Belanja**.
  - Update catalog slider click & modal reward button handlers: call `openRedeemModal(id, name, cost, stock)`.
  - Rewrite `openRedeemModal(rewardId, rewardName, rewardCost, rewardStock)` removing NIM & OTP forms:
    - If `!AUTH_USER.isAuthenticated`: show clean prompt *"Untuk keamanan poin Anda, silakan masuk menggunakan Akun SSO UMS"* with `<a href="${AUTH_USER.loginUrl}">Masuk dengan SSO UMS</a>`.
    - If `AUTH_USER.isAuthenticated`: fetch `/api/member/${AUTH_USER.memberId}/` (or show current user name + NIM + loading/live `Saldo Belanja`) and 1-click button **Konfirmasi & Tukar Sekarang** -> `POST /api/redeem/submit/` with `{ reward_id: rewardId }` -> `renderRedeemSuccessStep(...)` showing QR code, claim code, remaining points, and reminder to bring KTM/ID card to Circulation Desk.
  - Add `openMyClaimsModal()` fetching `GET /api/redeem/my-claims/`, rendering claim list with status pills (`Pending`, `Claimed`, `Rejected`) and inline QR toggle/preview.

- [ ] **Step 4: Collectstatic, run full test suite, and verify container boot**

Run:
`docker-compose exec -T web python manage.py collectstatic --noinput`
`docker-compose exec -T web python manage.py test leaderboard`
`docker-compose restart web`
Expected: `collectstatic` succeeds without error, all tests in `leaderboard` PASS, container `libraryrank-web-1` restarts cleanly.

- [ ] **Step 5: Commit**

```bash
git add leaderboard/templates/leaderboard/base.html static/js/main.js staticfiles/ leaderboard/tests/test_redeem_and_admin.py
git commit -m "feat: add CAS SSO header controls, 1-click redeem, my-claims modal, and period labels"
```
