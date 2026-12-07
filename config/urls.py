from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.contrib.auth import views as auth_views
import django_cas_ng.views as cas_views

from leaderboard.cas_views import CASLogoutView
from leaderboard.views import serve_protected_media

from django.http import Http404
from django.views.generic.base import RedirectView
from django.contrib.staticfiles.storage import staticfiles_storage
from django.urls import re_path


def _local_dev_only(view_func):
    def _wrapped(request, *args, **kwargs):
        if not getattr(settings, 'CAS_LOCAL_DEV', False):
            raise Http404("Not found")
        return view_func(request, *args, **kwargs)
    return _wrapped

urlpatterns = [
    # ── Favicon Direct Route ──
    path('favicon.ico', RedirectView.as_view(url=staticfiles_storage.url('img/logo4.png')), name='favicon'),

    # ── Override Admin Logout for CAS Single Sign-Out (Supports GET & POST) ──
    path('admin/logout/',      CASLogoutView.as_view(),        name='admin_logout'),
    path('admin/', admin.site.urls),

    # ── CAS SSO ──
    # Note: django-cas-ng does NOT have a urls module — routes are added manually
    path('accounts/login/',    cas_views.LoginView.as_view(),  name='cas_ng_login'),
    path('accounts/logout/',   CASLogoutView.as_view(),        name='cas_ng_logout'),
    path('accounts/callback/', cas_views.CallbackView.as_view(), name='cas_ng_callback'),

    # ── Local dev login (only active when CAS_LOCAL_DEV=True) ──
    path('accounts/dev-login/',  _local_dev_only(auth_views.LoginView.as_view(
        template_name='leaderboard/dev_login.html'
    )), name='dev_login'),
    path('accounts/dev-logout/', _local_dev_only(auth_views.LogoutView.as_view(
        next_page='/'
    )), name='dev_logout'),

    # ── App ──
    path('', include('leaderboard.urls')),

    # ── Media files (certificate PDFs protected by NIM verification or staff login) ──
    re_path(r'^media/(?P<path>.*)$', serve_protected_media),
]
