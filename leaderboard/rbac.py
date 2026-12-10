from django.apps import apps as django_apps
from django.conf import settings
from django.contrib.auth.management import create_permissions

LIBRARIAN_GROUP_NAME = 'Admin Perpustakaan'
LIBRARIAN_ALLOWED_MODELS = (
    'member',
    'seminar',
    'seminarregistration',
    'seminarupload',
    'pointtransaction',
    'reward',
    'redemptionclaim',
)
DEFAULT_SUPERADMIN_USERNAMES = ('mam708',)


def get_superadmin_usernames():
    """Return lowercase usernames configured as bootstrap Superadmins."""
    configured = getattr(settings, 'SUPERADMIN_USERNAMES', DEFAULT_SUPERADMIN_USERNAMES)
    return {str(u).strip().lower() for u in configured if str(u).strip()}


def get_librarian_permission_codenames():
    """Return Django permission codenames granted by default to Librarian admins."""
    return [
        f'{action}_{model_name}'
        for model_name in LIBRARIAN_ALLOWED_MODELS
        for action in ('view', 'add', 'change', 'delete')
    ]


def ensure_librarian_admin_group(*, group_model=None, permission_model=None, sync=False):
    """Ensure the default 'Admin Perpustakaan' RBAC group exists with operational permissions."""
    if group_model is None:
        from django.contrib.auth.models import Group
        group_model = Group
    if permission_model is None:
        from django.contrib.auth.models import Permission
        permission_model = Permission

    group, created = group_model.objects.get_or_create(name=LIBRARIAN_GROUP_NAME)
    if not created and not sync and group.permissions.exists():
        return group

    codenames = get_librarian_permission_codenames()
    perms = list(
        permission_model.objects.filter(
            content_type__app_label='leaderboard',
            codename__in=codenames,
        )
    )
    if len(perms) < len(codenames):
        app_config = django_apps.get_app_config('leaderboard')
        create_permissions(app_config, verbosity=0)
        perms = list(
            permission_model.objects.filter(
                content_type__app_label='leaderboard',
                codename__in=codenames,
            )
        )

    if perms:
        group.permissions.set(perms)
    return group
