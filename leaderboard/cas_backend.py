import logging
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connections
from django_cas_ng.backends import CASBackend

from .koha_utils import _get_role_from_category
from .models import Faculty, Member
from .rbac import ensure_librarian_admin_group, get_superadmin_usernames

logger = logging.getLogger(__name__)
UserModel = get_user_model()


class LibrarianCASBackend(CASBackend):
    """
    Custom CAS SSO Authentication Backend for LibraryRank.
    Allows all valid Koha patrons (students, lecturers, staff) to authenticate via CAS SSO,
    links their canonical Koha cardnumber to Member.user, and restricts Admin access strictly to Librarians.
    """

    def resolve_koha_patron(self, username, attributes=None):
        """
        Resolve the given username against Koha borrowers.
        Fails closed if Koha is unreachable or the patron is absent.
        Returns (allowed: bool, is_librarian: bool, info: dict).
        """
        user_clean = (username or '').strip().upper()
        if not user_clean:
            return False, False, {}

        librarian_cats = [c.upper() for c in getattr(settings, 'KOHA_LIBRARIAN_CATEGORIES', ['LIBRARIAN'])]

        # Query Koha database for patron identity and category
        try:
            with connections['koha'].cursor() as cursor:
                cursor.execute(
                    """
                    SELECT cardnumber, categorycode, branchcode, surname, firstname, email
                    FROM borrowers
                    WHERE UPPER(userid) = %s OR UPPER(cardnumber) = %s
                    LIMIT 1
                    """,
                    [user_clean, user_clean],
                )
                row = cursor.fetchone()
        except Exception as e:
            logger.warning(f"Koha DB check error during CAS auth: {e}")
            return False, False, {}

        if not row:
            return False, False, {}

        cardnumber, cat_raw, branch_raw, surname, firstname, email = row
        cat = (cat_raw or '').strip().upper()
        branch = (branch_raw or '').strip()
        first_name = (firstname or '').strip()
        last_name = (surname or '').strip()
        full_name = f"{first_name} {last_name}".strip()
        email_clean = (email or '').strip()
        card_clean = str(cardnumber).strip().upper()[:20] if cardnumber else ''

        is_librarian = cat in librarian_cats
        role = _get_role_from_category(cat)
        name_upper = full_name.upper()

        if (
            (not is_librarian and role == 'unknown')
            or 'STAT' in cat
            or 'STATISTICAL' in name_upper
            or 'ADMIN' in name_upper
        ):
            logger.info(
                f"User {user_clean} rejected: Koha category='{cat}', role='{role}'."
            )
            return False, False, {'category': cat}

        effective_role = role if role != 'unknown' else 'staff'
        return True, is_librarian, {
            'cardnumber': card_clean,
            'category': cat,
            'role': effective_role,
            'branch': branch,
            'first_name': first_name,
            'last_name': last_name,
            'full_name': full_name or card_clean,
            'email': email_clean,
        }

    def authenticate(self, request, ticket=None, service=None):
        user = super().authenticate(request, ticket=ticket, service=service)
        if not user:
            return None

        attributes = getattr(request, 'session', {}).get('attributes', {}) if request else {}
        allowed, is_librarian, info = self.resolve_koha_patron(user.username, attributes)

        if allowed:
            superadmin_usernames = get_superadmin_usernames()
            username_lower = (user.username or '').strip().lower()
            is_bootstrap_superadmin = username_lower in superadmin_usernames
            should_assign_librarian_group = False

            if is_bootstrap_superadmin:
                user.is_staff = True
                user.is_superuser = True
            elif is_librarian:
                # Auto-provision new librarians into 'Admin Perpustakaan' (non-superuser) once;
                # preserve manual staff/superuser/group edits made by a Superadmin on subsequent logins.
                has_existing_role = (
                    user.last_login is not None
                    or user.is_superuser
                    or user.groups.exists()
                    or user.user_permissions.exists()
                )
                if not has_existing_role:
                    user.is_staff = True
                    user.is_superuser = False
                    should_assign_librarian_group = True
            else:
                user.is_staff = False
                user.is_superuser = False

            if info.get('first_name'):
                user.first_name = str(info['first_name'])[:150]
            if info.get('last_name'):
                user.last_name = str(info['last_name'])[:150]
            user.email = str(info.get('email') or '')[:254]

            user.save()

            if should_assign_librarian_group:
                user.groups.add(ensure_librarian_admin_group())
            elif not is_librarian and not is_bootstrap_superadmin:
                if user.groups.exists():
                    user.groups.clear()
                if user.user_permissions.exists():
                    user.user_permissions.clear()

            cardnumber = info.get('cardnumber')
            if cardnumber:
                # Detach user from any different Member row before linking to avoid OneToOne IntegrityError
                Member.objects.filter(user=user).exclude(member_id=cardnumber).update(user=None)
                branch = info.get('branch')
                faculty = Faculty.objects.filter(code=branch).first() if branch else None
                member_name = (info.get('full_name') or cardnumber)[:150]
                member_email = info.get('email') or None
                member_defaults = {
                    'user': user,
                    'name': member_name,
                    'role': info.get('role') or 'student',
                    'email': member_email,
                    'is_active': True,
                }
                if faculty is not None:
                    member_defaults['faculty'] = faculty
                Member.objects.update_or_create(
                    member_id=cardnumber,
                    defaults=member_defaults,
                )

            return user

        logger.warning(
            f"Rejected CAS login for unauthorized user: {user.username} (Category: {info.get('category')})"
        )
        user.is_staff = False
        user.is_superuser = False
        user.save()
        if user.groups.exists():
            user.groups.clear()
        if user.user_permissions.exists():
            user.user_permissions.clear()

        if request:
            from django.contrib import messages
            messages.error(
                request,
                f"Akses Ditolak: Akun '{user.username}' tidak terdaftar sebagai anggota perpustakaan aktif di sistem Koha ({info.get('category', 'Tidak Dikenal')})."
            )
        return None
