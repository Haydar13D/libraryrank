from django.db import migrations


def setup_rbac_roles(apps, schema_editor):
    from leaderboard.rbac import ensure_librarian_admin_group, get_superadmin_usernames

    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')
    User = apps.get_model('auth', 'User')

    librarian_group = ensure_librarian_admin_group(
        group_model=Group,
        permission_model=Permission,
        sync=True,
    )

    keep_superadmins = get_superadmin_usernames() | {'admin'}

    for user in User.objects.all():
        uname = (user.username or '').strip().lower()
        if uname in keep_superadmins:
            if not user.is_staff or not user.is_superuser:
                user.is_staff = True
                user.is_superuser = True
                user.save(update_fields=['is_staff', 'is_superuser'])
        elif user.is_staff:
            if user.is_superuser:
                user.is_superuser = False
                user.save(update_fields=['is_superuser'])
            if not user.groups.exists():
                user.groups.add(librarian_group)


class Migration(migrations.Migration):

    dependencies = [
        ('leaderboard', '0038_alter_apikey_options_alter_badgerule_options_and_more'),
        ('auth', '__latest__'),
    ]

    operations = [
        migrations.RunPython(setup_rbac_roles, migrations.RunPython.noop),
    ]
