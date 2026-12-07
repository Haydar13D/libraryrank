
from django.urls import path
from django.views.generic import TemplateView
from . import views
from . import integration_views

app_name = 'leaderboard'

urlpatterns = [
    # Main page
    path('', views.index, name='index'),
    path('tv/', views.kiosk_view, name='tv_display'),
    path('kiosk/', views.kiosk_view, name='kiosk_display'),

    # JSON API endpoints
    path('api/overview/', views.api_overview, name='api_overview'),
    path('api/role/<str:role>/', views.api_role_leaderboard, name='api_role'),
    path('api/books/', views.api_books, name='api_books'),
    path('api/faculties/', views.api_faculties, name='api_faculties'),
    path('api/member/<str:member_id>/', views.api_member_detail, name='api_member'),
    path('api/pemustaka-teraktif/', views.api_pemustaka_teraktif, name='api_pemustaka_teraktif'),
    path('api/redeem/submit/', views.api_redeem_submit, name='api_redeem_submit'),
    path('api/redeem/my-claims/', views.api_my_claims, name='api_my_claims'),
    path('api/redeem/request-otp/', views.api_request_otp, name='api_request_otp'),
    path('api/redeem/confirm/', views.api_verify_otp_and_redeem, name='api_verify_otp_and_redeem'),

    # Seminar & Certificate routes
    path('seminar/', views.seminar_page, name='seminar_page'),
    path('seminar/<int:seminar_id>/materi/', views.download_seminar_material, name='seminar_material_download'),
    path('sertifikat/cek/', views.certificate_verify_page, name='certificate_verify_page'),
    path('health/', views.health_check, name='health_check'),
    path('api/seminar/list/', views.api_seminar_list, name='api_seminar_list'),
    path('api/seminar/<int:seminar_id>/calendar.ics', views.api_seminar_calendar_ics, name='api_seminar_calendar_ics'),
    path('api/seminar/lookup-email/', views.api_seminar_lookup_email, name='api_seminar_lookup_email'),
    path('api/seminar/verify-owner/', views.api_seminar_verify_owner, name='api_seminar_verify_owner'),
    path('api/seminar/update-email/', views.api_seminar_update_email, name='api_seminar_update_email'),
    path('api/seminar/register/', views.api_register_seminar, name='api_register_seminar'),
    path('api/seminar/claim/', views.api_claim_seminar_attendance, name='api_claim_seminar_attendance'),
    path('api/admin/badges/', views.api_admin_badges, name='api_admin_badges'),
    path('api/admin/jobs/<str:job_id>/', views.api_admin_job_status, name='api_admin_job_status'),
    path('api/admin/jobs/<str:job_id>/cancel/', views.api_admin_job_cancel, name='api_admin_job_cancel'),

    # Public Integration API (Secured by API Key)
    path('api/docs/', TemplateView.as_view(template_name='leaderboard/swagger.html'), name='swagger_ui'),
    path('api/v1/member/<str:member_id>/', integration_views.integration_member_detail, name='integration_member_detail'),
    path('api/v1/member/<str:member_id>/add_points/', integration_views.integration_add_points, name='integration_add_points'),
    path('api/v1/rewards/', integration_views.integration_rewards, name='integration_rewards'),
    path('api/v1/redeem/', integration_views.integration_redeem, name='integration_redeem'),

    # Exports
    path('export/excel/', views.export_excel, name='export_excel'),
    path('export/pdf/', views.export_pdf, name='export_pdf'),
]
