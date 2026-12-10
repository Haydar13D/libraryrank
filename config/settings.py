"""
LibraryRank — Settings
Main DB  : MySQL / MariaDB  (LibraryRank app tables)
Koha DB  : MySQL / MariaDB  (Koha ILS — read-only, same server different database)
SSO      : CAS (university single sign-on)
"""
import os
import tempfile
from pathlib import Path
import environ

BASE_DIR = Path(__file__).resolve().parent.parent
env = environ.Env(DEBUG=(bool, False))
environ.Env.read_env(BASE_DIR / '.env')

DEBUG = env.bool('DEBUG', default=False)
SECRET_KEY = env('SECRET_KEY', default='django-insecure-change-me')
ALLOWED_HOSTS = env.list('ALLOWED_HOSTS', default=['libraryrank.ums.ac.id', '127.0.0.1', 'localhost', 'testserver'])
SITE_BASE_URL = env('SITE_BASE_URL', default='https://libraryrank.ums.ac.id:8002').rstrip('/')

CSRF_TRUSTED_ORIGINS = [
    'https://libraryrank.ums.ac.id:8002',
    'http://libraryrank.ums.ac.id:8002',
    'https://libraryrank.ums.ac.id',
    'http://libraryrank.ums.ac.id',
    'https://localhost:8002',
    'https://127.0.0.1:8002',
    'http://localhost:8002',
    'http://127.0.0.1:8002',
    'http://localhost:8000',
    'http://127.0.0.1:8000',
    'https://auth.ums.ac.id',
    'https://*.ums.ac.id',
    'http://*.ums.ac.id',
]

INSTALLED_APPS = [
    'unfold',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django_cas_ng',
    'leaderboard',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    # 'django_cas_ng.middleware.CASMiddleware',  # Nonaktifkan SSO sementara
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'leaderboard.context_processors.cas_settings',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

# ─────────────────────────────────────────────────────────────
# DATABASES
#
# 'default'  →  LibraryRank's OWN tables (Django writes here)
#               MySQL/MariaDB, separate database from Koha
#
# 'koha'     →  Koha ILS database (READ-ONLY)
#               Usually on the same MySQL/MariaDB server, just a
#               different database name (e.g. "koha" or "koha_library")
#               Django never migrates or writes to this database.
# ─────────────────────────────────────────────────────────────
DATABASES = {
    'default': {
        'ENGINE':   'django.db.backends.mysql',
        'NAME':     env('DB_NAME',     default='libraryrank_db'),
        'USER':     env('DB_USER',     default='libraryrank_user'),
        'PASSWORD': env('DB_PASSWORD', default=''),
        'HOST':     env('DB_HOST',     default='127.0.0.1'),
        'PORT':     env('DB_PORT',     default='3306'),
        'OPTIONS': {
            'charset': 'utf8mb4',
            'init_command': "SET sql_mode='STRICT_TRANS_TABLES'",
        },
    },
    'koha': {
        'ENGINE':   'django.db.backends.mysql',
        'NAME':     env('KOHA_DB_NAME',     default='koha'),
        'USER':     env('KOHA_DB_USER',     default='koha'),
        'PASSWORD': env('KOHA_DB_PASSWORD', default=''),
        'HOST':     env('KOHA_DB_HOST',     default='127.0.0.1'),
        'PORT':     env('KOHA_DB_PORT',     default='3306'),
        'OPTIONS': {
            'charset': 'utf8mb4',
            'init_command': "SET sql_mode='STRICT_TRANS_TABLES'",
            'connect_timeout': 2,  # fallback cepat ke demo jika Koha tidak bisa diakses
        },
        'TEST': {'NAME': None},  # never create test DB from Koha connection
    },
    'satellite': {
        'ENGINE':   'django.db.backends.mysql',
        'NAME':     env('SATELLITE_DB_NAME',     default='koha_satellite'),
        'USER':     env('SATELLITE_DB_USER',     default='pilot_satellite'),
        'PASSWORD': env('SATELLITE_DB_PASSWORD', default=''),
        'HOST':     env('SATELLITE_DB_HOST',     default='10.12.0.7'),
        'PORT':     env('SATELLITE_DB_PORT',     default='3306'),
        'OPTIONS': {
            'charset': 'utf8mb4',
            'connect_timeout': 2,  # fallback cepat ke demo jika satellite tidak bisa diakses
        },
        'TEST': {'NAME': None},  # never create test DB from satellite connection
    },
}

# Route all Django ORM operations to 'default'.
# 'koha' is only accessed via raw SQL in the sync command / koha_utils.

# ─────────────────────────────────────────────────────────────
# CAS SSO (UMS)
# ─────────────────────────────────────────────────────────────
CAS_HOST                   = env('CAS_HOST', default='auth.ums.ac.id')
CAS_PORT                   = env.int('CAS_PORT', default=443)
CAS_CONTEXT                = env('CAS_CONTEXT', default='/cas')
cas_ver_raw = str(env('CAS_VERSION', default='2')).strip()
if cas_ver_raw.startswith('2'):
    CAS_VERSION = '2'
elif cas_ver_raw.startswith('3'):
    CAS_VERSION = '3'
else:
    CAS_VERSION = cas_ver_raw

CAS_DISABLE_SSL_VALIDATION = env.bool('CAS_DISABLE_SSL_VALIDATION', default=False)

if CAS_PORT == 443:
    CAS_SERVER_URL = f"https://{CAS_HOST}{CAS_CONTEXT}/"
else:
    CAS_SERVER_URL = f"https://{CAS_HOST}:{CAS_PORT}{CAS_CONTEXT}/"

CAS_VERIFY_SSL_CERTIFICATE   = not CAS_DISABLE_SSL_VALIDATION
CAS_CREATE_USER              = True
CAS_APPLY_ATTRIBUTES_TO_USER = True
CAS_RENAME_ATTRIBUTES        = {
    'cn':   'first_name',
    'sn':   'last_name',
    'mail': 'email',
}
CAS_LOCAL_DEV       = env.bool('CAS_LOCAL_DEV', default=False)
CAS_ADMIN_REDIRECT  = False
CAS_RENEW           = env.bool('CAS_RENEW', default=True)
CAS_LOGOUT_COMPLETELY = True
CAS_LOGOUT_NEXT_PAGE = '/admin/login/'

AUTHENTICATION_BACKENDS = [
    'django.contrib.auth.backends.ModelBackend',
    'leaderboard.cas_backend.LibrarianCASBackend',
]

LOGIN_URL           = 'cas_ng_login'
LOGOUT_URL          = 'cas_ng_logout'
LOGIN_REDIRECT_URL  = '/admin/'
LOGOUT_REDIRECT_URL = '/admin/login/'

# Nonaktifkan header COOP agar tidak memunculkan warning di console browser saat berjalan via HTTP (non-HTTPS)
SECURE_CROSS_ORIGIN_OPENER_POLICY = None
TRUSTED_PROXY_IPS = env.list('TRUSTED_PROXY_IPS', default=['127.0.0.1', '::1', '172.17.0.1', '172.18.0.1', '172.19.0.1'])

# ─────────────────────────────────────────────────────────────
# KOHA SYNC — patron category → role mapping
# Adjust to match your university's Koha categorycode values.
# Run: python manage.py sync_from_koha
# ─────────────────────────────────────────────────────────────
KOHA_STUDENT_CATEGORIES   = env.list('KOHA_STUDENT_CATEGORIES',   default=['S', 'ST', 'STUDENT', 'MAHASISWA', 'STD1', 'STD2'])
KOHA_LECTURER_CATEGORIES  = env.list('KOHA_LECTURER_CATEGORIES',  default=['L', 'LEC', 'DOSEN', 'FACULTY', 'TC1', 'TC2', 'TC3'])
KOHA_STAFF_CATEGORIES     = env.list('KOHA_STAFF_CATEGORIES',     default=['STAFF', 'STF', 'KARYAWAN', 'PEGAWAI', 'STAF1', 'STAF2', 'STAF3'])
KOHA_LIBRARIAN_CATEGORIES = env.list('KOHA_LIBRARIAN_CATEGORIES', default=['LIBRARIAN'])
SUPERADMIN_USERNAMES = [
    u.strip().lower()
    for u in env.list('SUPERADMIN_USERNAMES', default=['mam708'])
    if u.strip()
]

# Koha branchcode → faculty display name
KOHA_BRANCH_FACULTY_MAP = {
    'CS':  'Computer Science',
    'ENG': 'Engineering',
    'MED': 'Medicine',
    'ECO': 'Economics',
    'LAW': 'Law',
    'PSY': 'Psychology',
    'ARC': 'Architecture',
    'BIO': 'Biology',
}

# ─────────────────────────────────────────────────────────────
# CACHING
# FileBasedCache agar seluruh worker Gunicorn berbagi cache yang sama
# untuk hasil query Koha & agregasi leaderboard (5-10 menit).
# ─────────────────────────────────────────────────────────────
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.filebased.FileBasedCache',
        'LOCATION': os.path.join(tempfile.gettempdir(), 'libraryrank_cache'),
        'OPTIONS': {
            'MAX_ENTRIES': 5000,
        },
    },
    'admin_jobs': {
        'BACKEND': 'django.core.cache.backends.filebased.FileBasedCache',
        'LOCATION': os.path.join(tempfile.gettempdir(), 'libraryrank_jobs_cache'),
        'OPTIONS': {
            'MAX_ENTRIES': 5000,
        },
    },
}

# ─────────────────────────────────────────────────────────────
LANGUAGE_CODE = 'id'
TIME_ZONE     = 'Asia/Jakarta'
USE_I18N      = True
USE_TZ        = True

STATIC_URL       = '/static/'
STATIC_ROOT      = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [BASE_DIR / 'static']
STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage',
    },
}

MEDIA_URL  = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# UNFOLD ADMIN SETTINGS
from django.templatetags.static import static
from django.urls import reverse_lazy

UNFOLD_LOGO_LIGHT = lambda request: static('img/ums-lib-light.png')
UNFOLD_LOGO_DARK = lambda request: static('img/logo4.png')

UNFOLD = {
    'SITE_TITLE': 'UMSLibrary Admin',
    'SITE_HEADER': 'UMSLibrary Admin',
    'SITE_SUBHEADER': 'UPT Perpustakaan UMS',
    'SITE_URL': '/',
    'DASHBOARD_CALLBACK': 'leaderboard.dashboard.dashboard_callback',
    'SITE_FAVICONS': [
        {'rel': 'icon', 'sizes': '32x32', 'type': 'image/png', 'href': UNFOLD_LOGO_DARK},
        {'rel': 'apple-touch-icon', 'sizes': '180x180', 'type': 'image/png', 'href': UNFOLD_LOGO_DARK},
    ],
    'SITE_ICON': {'light': UNFOLD_LOGO_LIGHT, 'dark': UNFOLD_LOGO_DARK},
    'SITE_LOGO': {'light': UNFOLD_LOGO_LIGHT, 'dark': UNFOLD_LOGO_DARK},
    'COLORS': {
        'base': {
            '50': '#f7f7f4',   # Editorial Ivory
            '100': '#f3f4f6',
            '200': '#e5e7eb',
            '300': '#d1d5db',
            '400': '#94a3b8',
            '500': '#64748b',
            '600': '#475569',
            '700': '#23283b',
            '800': '#151824',
            '900': '#11131c',  # Dark Matte Surface
            '950': '#090a0f',  # Dark Matte Canvas
        },
        'primary': {
            '50': '#eef2ff',
            '100': '#e0e7ff',
            '200': '#c7d2fe',
            '300': '#a5b4fc',
            '400': '#818cf8',
            '500': '#4338ca',  # Dark Mode Primary
            '600': '#2f3185',  # UMS Navy Primary
            '700': '#23256b',
            '800': '#1c1e57',
            '900': '#161845',
            '950': '#0f102e',
        },
    },
    "STYLES": [
        lambda request: static("css/tokens.css"),
        lambda request: static("css/admin/theme.css"),
        lambda request: static("css/admin/modal.css"),
    ],
    "SCRIPTS": [
        lambda request: static("js/admin/realtime_badges.js"),
        lambda request: static("js/admin/modal.js"),
    ],
    "SIDEBAR": {
        "show_search": True,
        "show_all_applications": False,
        "navigation": [
            {
                "title": "Pangkalan Data",
                "separator": True,
                "permission": lambda request: request.user.has_perm("leaderboard.view_member"),
                "items": [
                    {
                        "title": "Data Pemustaka",
                        "icon": "people",
                        "link": reverse_lazy("admin:leaderboard_member_changelist"),
                        "permission": lambda request: request.user.has_perm("leaderboard.view_member"),
                    },
                ],
            },
            {
                "title": "Aturan Main & Gamifikasi",
                "separator": True,
                "permission": lambda request: any(
                    request.user.has_perm(p)
                    for p in (
                        "leaderboard.view_leveltier",
                        "leaderboard.view_badgerule",
                        "leaderboard.view_pointpolicy",
                        "leaderboard.view_leaderboardconfig",
                    )
                ),
                "items": [
                    {
                        "title": "Tier Level",
                        "icon": "leaderboard",
                        "link": reverse_lazy("admin:leaderboard_leveltier_changelist"),
                        "permission": lambda request: request.user.has_perm("leaderboard.view_leveltier"),
                    },
                    {
                        "title": "Badge & Penghargaan",
                        "icon": "military_tech",
                        "link": reverse_lazy("admin:leaderboard_badgerule_changelist"),
                        "permission": lambda request: request.user.has_perm("leaderboard.view_badgerule"),
                    },
                    {
                        "title": "Pengaturan Poin XP",
                        "icon": "rule",
                        "link": reverse_lazy("admin:leaderboard_pointpolicy_changelist"),
                        "permission": lambda request: request.user.has_perm("leaderboard.view_pointpolicy"),
                    },
                    {
                        "title": "Pengaturan Sistem & Klasemen",
                        "icon": "tune",
                        "link": reverse_lazy("admin:leaderboard_leaderboardconfig_changelist"),
                        "permission": lambda request: request.user.has_perm("leaderboard.view_leaderboardconfig"),
                    },
                ],
            },
            {
                "title": "Event & Riwayat Poin",
                "separator": True,
                "permission": lambda request: any(
                    request.user.has_perm(p)
                    for p in (
                        "leaderboard.view_seminar",
                        "leaderboard.view_seminarregistration",
                        "leaderboard.view_seminarupload",
                        "leaderboard.view_pointtransaction",
                    )
                ),
                "items": [
                    {
                        "title": "Event & Seminar",
                        "icon": "event",
                        "link": reverse_lazy("admin:leaderboard_seminar_changelist"),
                        "permission": lambda request: request.user.has_perm("leaderboard.view_seminar"),
                    },
                    {
                        "title": "Daftar Peserta Kegiatan",
                        "icon": "how_to_reg",
                        "link": reverse_lazy("admin:leaderboard_seminarregistration_changelist"),
                        "badge": "leaderboard.badges.get_pending_registrations",
                        "permission": lambda request: request.user.has_perm("leaderboard.view_seminarregistration"),
                    },
                    {
                        "title": "Daftar & Presensi Peserta Manual",
                        "icon": "upload_file",
                        "link": reverse_lazy("admin:leaderboard_seminarupload_changelist"),
                        "permission": lambda request: request.user.has_perm("leaderboard.view_seminarupload"),
                    },
                    {
                        "title": "Riwayat Transaksi Poin",
                        "icon": "receipt_long",
                        "link": reverse_lazy("admin:leaderboard_pointtransaction_changelist"),
                        "permission": lambda request: request.user.has_perm("leaderboard.view_pointtransaction"),
                    },
                ],
            },
            {
                "title": "Merchandise & Redeem",
                "separator": True,
                "permission": lambda request: any(
                    request.user.has_perm(p)
                    for p in ("leaderboard.view_reward", "leaderboard.view_redemptionclaim")
                ),
                "items": [
                    {
                        "title": "Daftar Merchandise",
                        "icon": "card_giftcard",
                        "link": reverse_lazy("admin:leaderboard_reward_changelist"),
                        "permission": lambda request: request.user.has_perm("leaderboard.view_reward"),
                    },
                    {
                        "title": "Klaim Hadiah (Redeem)",
                        "icon": "redeem",
                        "link": reverse_lazy("admin:leaderboard_redemptionclaim_changelist"),
                        "badge": "leaderboard.badges.get_pending_claims",
                        "permission": lambda request: request.user.has_perm("leaderboard.view_redemptionclaim"),
                    },
                ],
            },
            {
                "title": "Sistem & Integrasi API",
                "separator": True,
                "permission": lambda request: any(
                    request.user.has_perm(p)
                    for p in (
                        "leaderboard.view_apikey",
                        "leaderboard.view_systemlog",
                        "auth.view_user",
                        "auth.view_group",
                    )
                ),
                "items": [
                    {
                        "title": "Kunci API",
                        "icon": "vpn_key",
                        "link": reverse_lazy("admin:leaderboard_apikey_changelist"),
                        "permission": lambda request: request.user.has_perm("leaderboard.view_apikey"),
                    },
                    {
                        "title": "Log Sistem (Error)",
                        "icon": "bug_report",
                        "link": reverse_lazy("admin:leaderboard_systemlog_changelist"),
                        "permission": lambda request: request.user.has_perm("leaderboard.view_systemlog"),
                    },
                    {
                        "title": "Pengguna Admin",
                        "icon": "admin_panel_settings",
                        "link": reverse_lazy("admin:auth_user_changelist"),
                        "permission": lambda request: request.user.has_perm("auth.view_user"),
                    },
                    {
                        "title": "Grup & Hak Akses",
                        "icon": "group",
                        "link": reverse_lazy("admin:auth_group_changelist"),
                        "permission": lambda request: request.user.has_perm("auth.view_group"),
                    },
                ],
            },
        ],
    },

}

# -----------------------------------------------------------------------------
# MONKEY PATCH FOR DJANGO 5.0 + UNFOLD NESTED CONTEXT BUG
# Fixes "ValueError: dictionary update sequence element #0 has length 8; 2 is required"
# -----------------------------------------------------------------------------
from django.template.context import BaseContext

_original_flatten = BaseContext.flatten

def _patched_flatten(self):
    flat = {}
    for d in self.dicts:
        if hasattr(d, 'flatten') and callable(d.flatten):
            flat.update(d.flatten())
        elif isinstance(d, dict):
            flat.update(d)
        elif hasattr(d, 'dicts'):
            for inner_d in d.dicts:
                if isinstance(inner_d, dict):
                    flat.update(inner_d)
    return flat

BaseContext.flatten = _patched_flatten


# ─────────────────────────────────────────────────────────────
# EMAIL CONFIGURATION (SMTP)
# ─────────────────────────────────────────────────────────────
EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST = 'smtp.gmail.com'
EMAIL_PORT = 587
EMAIL_USE_TLS = True
EMAIL_HOST_USER = env('EMAIL_HOST_USER', default='')
EMAIL_HOST_PASSWORD = env('EMAIL_HOST_PASSWORD', default='')
DEFAULT_FROM_EMAIL = env('DEFAULT_FROM_EMAIL', default='UMSLibrary <noreply@ums.ac.id>')