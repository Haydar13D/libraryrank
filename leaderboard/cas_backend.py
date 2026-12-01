import logging
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connections
from django_cas_ng.backends import CASBackend

from .koha_utils import _get_role_from_category
from .models import Faculty, Member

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
        Resolve the given username against Koha borrowers and CAS attributes.
        Returns (allowed: bool, is_librarian: bool, info: dict).
        """
        attributes = attributes or {}
        user_clean = (username or '').strip().upper()
        if not user_clean:
            return False, False, {}

        librarian_cats = [c.upper() for c in getattr(settings, 'KOHA_LIBRARIAN_CATEGORIES', ['LIBRARIAN'])]

        # 1. Query Koha database for patron identity and category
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
                if row:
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
        except Exception as e:
            logger.warning(f"Koha DB check error during CAS auth: {e}")

        # 2. Fallback: Check CAS attributes specifically for library staff/librarians
        librarian_keywords = ['perpustakaan', 'library', 'pustakawan', 'librarian']
        for key, val in attributes.items():
            val_str = str(val).lower()
            if any(kw in val_str for kw in librarian_keywords):
                first_name = str(attributes.get('givenName') or attributes.get('cn') or '').strip()
                last_name = str(attributes.get('sn') or '').strip()
                email_clean = str(attributes.get('mail') or attributes.get('email') or '').strip()
                return True, True, {
                    'cardnumber': '',
                    'category': 'CAS_LIBRARIAN',
                    'role': 'staff',
                    'branch': '',
                    'first_name': first_name,
                    'last_name': last_name,
                    'full_name': f"{first_name} {last_name}".strip() or user_clean,
                    'email': email_clean,
                }

        return False, False, {}

    def authenticate(self, request, ticket=None, service=None):
        user = super().authenticate(request, ticket=ticket, service=service)
        if not user:
            return None

        attributes = getattr(request, 'session', {}).get('attributes', {}) if request else {}
        allowed, is_librarian, info = self.resolve_koha_patron(user.username, attributes)

        if allowed:
            user.is_staff = is_librarian
            user.is_superuser = is_librarian

            if info.get('first_name'):
                user.first_name = str(info['first_name'])[:150]
            if info.get('last_name'):
                user.last_name = str(info['last_name'])[:150]
            if info.get('email'):
                user.email = str(info['email'])[:254]

            user.save()

            cardnumber = info.get('cardnumber')
            if cardnumber:
                # Detach user from any different Member row before linking to avoid OneToOne IntegrityError
                Member.objects.filter(user=user).exclude(member_id=cardnumber).update(user=None)
                branch = info.get('branch')
                faculty = Faculty.objects.filter(code=branch).first() if branch else None
                member_name = (info.get('full_name') or cardnumber)[:150]
                member_email = info.get('email') or None
                Member.objects.update_or_create(
                    member_id=cardnumber,
                    defaults={
                        'user': user,
                        'name': member_name,
                        'role': info.get('role') or 'student',
                        'faculty': faculty,
                        'email': member_email,
                        'is_active': True,
                    },
                )

            return user

        logger.warning(
            f"Rejected CAS login for unauthorized user: {user.username} (Category: {info.get('category')})"
        )
        user.is_staff = False
        user.is_superuser = False
        user.save()

        if request:
            from django.contrib import messages
            messages.error(
                request,
                f"Akses Ditolak: Akun '{user.username}' tidak terdaftar sebagai anggota perpustakaan aktif di sistem Koha ({info.get('category', 'Tidak Dikenal')})."
            )
        return None
