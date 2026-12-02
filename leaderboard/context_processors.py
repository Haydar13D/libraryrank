from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist

from .models import Member


def cas_settings(request):
    """Expose CAS config and authenticated member auth context to all templates."""
    cas_local_dev = bool(getattr(settings, 'CAS_LOCAL_DEV', False))
    login_url = '/accounts/dev-login/?next=/' if cas_local_dev else '/accounts/login/?next=/'
    logout_url = '/accounts/dev-logout/' if cas_local_dev else '/accounts/logout/?next=/'

    user = getattr(request, 'user', None)
    if user and user.is_authenticated:
        try:
            member = user.member
        except ObjectDoesNotExist:
            member = None
        if member is None:
            member = Member.objects.filter(member_id__iexact=user.username).first()

        auth_member_data = {
            'isAuthenticated': True,
            'memberId': member.member_id if member else user.username,
            'name': member.name if member else (user.get_full_name() or user.username),
            'role': member.role if member else ('staff' if user.is_staff else 'student'),
            'isLibrarian': bool(user.is_staff),
            'loginUrl': login_url,
            'logoutUrl': logout_url,
        }
    else:
        auth_member_data = {
            'isAuthenticated': False,
            'memberId': '',
            'name': '',
            'role': '',
            'isLibrarian': False,
            'loginUrl': login_url,
            'logoutUrl': logout_url,
        }

    return {
        'CAS_LOCAL_DEV': cas_local_dev,
        'CAS_SERVER_URL': getattr(settings, 'CAS_SERVER_URL', ''),
        'AUTH_LOGIN_URL': login_url,
        'auth_member_data': auth_member_data,
    }
