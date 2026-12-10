from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.middleware import SessionMiddleware
from django.test import RequestFactory, TestCase, override_settings

from leaderboard.cas_backend import LibrarianCASBackend
from leaderboard.models import Faculty, Member

User = get_user_model()


def _make_request(path='/accounts/callback/'):
    factory = RequestFactory()
    request = factory.get(path)
    middleware = SessionMiddleware(lambda req: None)
    middleware.process_request(request)
    request.session.save()
    request._messages = FallbackStorage(request)
    return request


def _mock_koha_connection(row):
    cursor = MagicMock()
    cursor.fetchone.return_value = row
    mock_conn = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = cursor
    mock_conn.cursor.return_value.__exit__.return_value = False
    return mock_conn, cursor


class CASAuthTests(TestCase):
    def setUp(self):
        self.backend = LibrarianCASBackend()

    def test_student_cas_login_succeeds_without_admin_and_links_member(self):
        user = User.objects.create_user(username='L200220001')
        Faculty.objects.create(name='Fakultas Komunikasi dan Informatika', code='CS')
        request = _make_request()
        mock_conn, cursor = _mock_koha_connection(
            ('L200220001', 'STD1', 'CS', 'Pratama', 'Dina', 'dina@ums.ac.id')
        )

        with patch('django_cas_ng.backends.CASBackend.authenticate', return_value=user):
            with patch('leaderboard.cas_backend.connections', {'koha': mock_conn}):
                auth_user = self.backend.authenticate(
                    request, ticket='ST-STUDENT', service='http://testserver/accounts/callback/'
                )

        self.assertIsNotNone(auth_user)
        self.assertFalse(auth_user.is_staff)
        self.assertFalse(auth_user.is_superuser)
        self.assertEqual(auth_user.email, 'dina@ums.ac.id')
        self.assertEqual(auth_user.member.member_id, 'L200220001')
        self.assertEqual(auth_user.member.role, 'student')
        self.assertEqual(auth_user.member.email, 'dina@ums.ac.id')
        self.assertEqual(auth_user.member.faculty.code, 'CS')

        self.client.force_login(auth_user)
        admin_resp = self.client.get('/admin/')
        self.assertEqual(admin_resp.status_code, 302)

    def test_lecturer_userid_maps_to_canonical_cardnumber(self):
        user = User.objects.create_user(username='budi.dosen')
        Faculty.objects.create(name='Fakultas Teknik', code='ENG')
        request = _make_request()
        mock_conn, _ = _mock_koha_connection(
            ('06123456', 'TC1', 'ENG', 'Santoso', 'Budi', 'budi@ums.ac.id')
        )

        with patch('django_cas_ng.backends.CASBackend.authenticate', return_value=user):
            with patch('leaderboard.cas_backend.connections', {'koha': mock_conn}):
                auth_user = self.backend.authenticate(
                    request, ticket='ST-LECTURER', service='http://testserver/accounts/callback/'
                )

        self.assertIsNotNone(auth_user)
        self.assertFalse(auth_user.is_staff)
        self.assertFalse(auth_user.is_superuser)
        self.assertEqual(auth_user.email, 'budi@ums.ac.id')
        self.assertEqual(auth_user.member.member_id, '06123456')
        self.assertEqual(auth_user.member.role, 'lecturer')
        self.assertEqual(auth_user.member.name, 'Budi Santoso')
        self.assertEqual(auth_user.member.faculty.code, 'ENG')

    def test_librarian_gets_staff_and_unknown_rejected(self):
        lib_user = User.objects.create_user(username='ani.pustakawan')
        request = _make_request()
        lib_conn, _ = _mock_koha_connection(
            ('LIB001', 'LIBRARIAN', 'PUSAT', 'Sari', 'Ani', 'ani@ums.ac.id')
        )

        with patch('django_cas_ng.backends.CASBackend.authenticate', return_value=lib_user):
            with patch('leaderboard.cas_backend.connections', {'koha': lib_conn}):
                auth_lib = self.backend.authenticate(
                    request, ticket='ST-LIB', service='http://testserver/accounts/callback/'
                )

        self.assertIsNotNone(auth_lib)
        self.assertTrue(auth_lib.is_staff)
        self.assertFalse(auth_lib.is_superuser)
        self.assertTrue(auth_lib.groups.filter(name='Admin Perpustakaan').exists())
        self.assertEqual(auth_lib.member.member_id, 'LIB001')
        self.assertEqual(auth_lib.member.role, 'staff')

        unknown_user = User.objects.create_user(username='outsider', is_staff=True, is_superuser=True)
        unknown_req = _make_request()
        unknown_conn, _ = _mock_koha_connection(None)

        with patch('django_cas_ng.backends.CASBackend.authenticate', return_value=unknown_user):
            with patch('leaderboard.cas_backend.connections', {'koha': unknown_conn}):
                auth_unknown = self.backend.authenticate(
                    unknown_req, ticket='ST-UNK', service='http://testserver/accounts/callback/'
                )

        self.assertIsNone(auth_unknown)
        unknown_user.refresh_from_db()
        self.assertFalse(unknown_user.is_staff)
        self.assertFalse(unknown_user.is_superuser)

    @override_settings(CAS_LOGOUT_COMPLETELY=False, CAS_LOGOUT_NEXT_PAGE='/admin/login/')
    def test_cas_logout_prefers_query_next_over_setting(self):
        resp = self.client.get('/accounts/logout/?next=/')
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp['Location'], '/')

    @override_settings(CAS_LOGOUT_COMPLETELY=True, CAS_LOGOUT_NEXT_PAGE='/admin/login/')
    def test_cas_logout_completely_passes_query_next_to_cas_client(self):
        mock_client = MagicMock()
        mock_client.get_logout_url.side_effect = lambda redirect_url: f'https://cas.example.test/logout?service={redirect_url}'

        with patch('leaderboard.cas_views.get_cas_client', return_value=mock_client):
            resp = self.client.get('/accounts/logout/?next=/')

        self.assertEqual(resp.status_code, 302)
        called_redirect_url = mock_client.get_logout_url.call_args[0][0]
        self.assertTrue(called_redirect_url.endswith('/'))
        self.assertNotIn('/admin/login/', called_redirect_url)

    def test_relinking_user_from_previous_member_avoids_integrity_error(self):
        user = User.objects.create_user(username='L200220002')
        old_member = Member.objects.create(member_id='OLD001', name='Old Profile', user=user)
        request = _make_request()
        mock_conn, _ = _mock_koha_connection(
            ('L200220002', 'STD1', 'CS', 'Putri', 'Siti', '')
        )

        with patch('django_cas_ng.backends.CASBackend.authenticate', return_value=user):
            with patch('leaderboard.cas_backend.connections', {'koha': mock_conn}):
                auth_user = self.backend.authenticate(
                    request, ticket='ST-RELINK', service='http://testserver/accounts/callback/'
                )

        self.assertIsNotNone(auth_user)
        old_member.refresh_from_db()
        self.assertIsNone(old_member.user)
        self.assertEqual(auth_user.member.member_id, 'L200220002')
        self.assertIsNone(auth_user.member.email)
        self.assertEqual(auth_user.email, '')

    def test_statistical_or_admin_accounts_rejected(self):
        user = User.objects.create_user(username='stat_bot')
        request = _make_request()
        mock_conn, _ = _mock_koha_connection(
            ('STAT01', 'STAT', 'PUSAT', 'Statistical', 'Account', '')
        )

        with patch('django_cas_ng.backends.CASBackend.authenticate', return_value=user):
            with patch('leaderboard.cas_backend.connections', {'koha': mock_conn}):
                auth_user = self.backend.authenticate(
                    request, ticket='ST-STAT', service='http://testserver/accounts/callback/'
                )

        self.assertIsNone(auth_user)

    def test_existing_faculty_preserved_when_branch_unmapped(self):
        ft = Faculty.objects.create(name='Fakultas Teknik', code='FT')
        Member.objects.create(member_id='L200220004', name='Eko Lama', role='student', faculty=ft)
        user = User.objects.create_user(username='L200220004')
        request = _make_request()
        mock_conn, _ = _mock_koha_connection(
            ('L200220004', 'STD1', 'PUSAT', 'Wijaya', 'Eko', 'eko@ums.ac.id')
        )

        with patch('django_cas_ng.backends.CASBackend.authenticate', return_value=user):
            with patch('leaderboard.cas_backend.connections', {'koha': mock_conn}):
                auth_user = self.backend.authenticate(
                    request, ticket='ST-FACULTY', service='http://testserver/accounts/callback/'
                )

        self.assertIsNotNone(auth_user)
        self.assertEqual(auth_user.member.faculty, ft)

    def test_koha_db_error_and_cas_library_attributes_fail_closed(self):
        # 1. Koha DB outage + CAS attribute mentioning "Ilmu Perpustakaan" must fail closed
        user_err = User.objects.create_user(username='L200220005', is_staff=True, is_superuser=True)
        req_err = _make_request()
        req_err.session['attributes'] = {'prodi': 'Ilmu Perpustakaan', 'department': 'Library Science'}

        err_conn = MagicMock()
        err_conn.cursor.return_value.__enter__.side_effect = RuntimeError('Koha DB unreachable')

        with patch('django_cas_ng.backends.CASBackend.authenticate', return_value=user_err):
            with patch('leaderboard.cas_backend.connections', {'koha': err_conn}):
                auth_err = self.backend.authenticate(
                    req_err, ticket='ST-DBERR', service='http://testserver/accounts/callback/'
                )

        self.assertIsNone(auth_err)
        user_err.refresh_from_db()
        self.assertFalse(user_err.is_staff)
        self.assertFalse(user_err.is_superuser)

        # 2. User absent from Koha + CAS attribute mentioning "Ilmu Perpustakaan" must still be rejected
        user_absent = User.objects.create_user(username='L200220006', is_staff=True, is_superuser=True)
        req_absent = _make_request()
        req_absent.session['attributes'] = {'prodi': 'Ilmu Perpustakaan'}
        absent_conn, _ = _mock_koha_connection(None)

        with patch('django_cas_ng.backends.CASBackend.authenticate', return_value=user_absent):
            with patch('leaderboard.cas_backend.connections', {'koha': absent_conn}):
                auth_absent = self.backend.authenticate(
                    req_absent, ticket='ST-ABSENT', service='http://testserver/accounts/callback/'
                )

        self.assertIsNone(auth_absent)
        user_absent.refresh_from_db()
        self.assertFalse(user_absent.is_staff)
        self.assertFalse(user_absent.is_superuser)

    def test_empty_koha_email_clears_stale_user_and_member_email(self):
        user = User.objects.create_user(username='L200220010', email='stale@ums.ac.id')
        Member.objects.create(
            member_id='L200220010',
            name='Bima Lama',
            role='student',
            email='stale@ums.ac.id',
            user=user,
        )
        request = _make_request()
        mock_conn, _ = _mock_koha_connection(
            ('L200220010', 'STD1', 'CS', 'Pratama', 'Bima', '')
        )

        with patch('django_cas_ng.backends.CASBackend.authenticate', return_value=user):
            with patch('leaderboard.cas_backend.connections', {'koha': mock_conn}):
                auth_user = self.backend.authenticate(
                    request, ticket='ST-CLEAR-EMAIL', service='http://testserver/accounts/callback/'
                )

        self.assertIsNotNone(auth_user)
        auth_user.refresh_from_db()
        self.assertEqual(auth_user.email, '')
        self.assertIsNone(auth_user.member.email)

    def test_bootstrap_superadmin_mam708_gets_superuser_role(self):
        mam_user = User.objects.create_user(username='mam708', is_staff=False, is_superuser=False)
        request = _make_request()
        mam_conn, _ = _mock_koha_connection(
            ('MAM708', 'LIBRARIAN', 'PUSAT', 'Super', 'Mam', 'mam708@ums.ac.id')
        )

        with patch('django_cas_ng.backends.CASBackend.authenticate', return_value=mam_user):
            with patch('leaderboard.cas_backend.connections', {'koha': mam_conn}):
                auth_user = self.backend.authenticate(
                    request, ticket='ST-MAM', service='http://testserver/accounts/callback/'
                )

        self.assertIsNotNone(auth_user)
        self.assertTrue(auth_user.is_staff)
        self.assertTrue(auth_user.is_superuser)

    def test_existing_librarian_manual_role_and_group_preserved_across_relogin(self):
        from django.utils import timezone
        from django.contrib.auth.models import Group

        lib_user = User.objects.create_user(
            username='kry164',
            is_staff=True,
            is_superuser=False,
            last_login=timezone.now(),
        )
        custom_group = Group.objects.create(name='Editor Khusus')
        lib_user.groups.add(custom_group)
        request = _make_request()
        koha_conn, _ = _mock_koha_connection(
            ('KRY164', 'LIBRARIAN', 'PUSAT', 'Karyawan', 'Uji', 'kry164@ums.ac.id')
        )

        with patch('django_cas_ng.backends.CASBackend.authenticate', return_value=lib_user):
            with patch('leaderboard.cas_backend.connections', {'koha': koha_conn}):
                auth_user = self.backend.authenticate(
                    request, ticket='ST-KRY', service='http://testserver/accounts/callback/'
                )

        auth_user.refresh_from_db()
        self.assertTrue(auth_user.is_staff)
        self.assertFalse(auth_user.is_superuser)
        self.assertEqual(list(auth_user.groups.values_list('name', flat=True)), ['Editor Khusus'])

        # Manual promotion to superuser persists across subsequent CAS login
        auth_user.is_superuser = True
        auth_user.save(update_fields=['is_superuser'])
        koha_conn2, _ = _mock_koha_connection(
            ('KRY164', 'LIBRARIAN', 'PUSAT', 'Karyawan', 'Uji', 'kry164@ums.ac.id')
        )
        with patch('django_cas_ng.backends.CASBackend.authenticate', return_value=auth_user):
            with patch('leaderboard.cas_backend.connections', {'koha': koha_conn2}):
                auth_user2 = self.backend.authenticate(
                    _make_request(), ticket='ST-KRY2', service='http://testserver/accounts/callback/'
                )
        auth_user2.refresh_from_db()
        self.assertTrue(auth_user2.is_superuser)
