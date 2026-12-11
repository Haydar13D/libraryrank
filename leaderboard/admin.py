from django import forms
from django.contrib import admin, messages
from django.contrib.admin.views.main import ChangeList
from django.contrib.auth.admin import GroupAdmin as BaseGroupAdmin, UserAdmin as BaseUserAdmin
from django.contrib.auth.models import Group, User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import models, transaction
from django.db.models import Count, F, Max, OuterRef, Q, Subquery, Sum
from urllib.parse import urlencode
from unfold.admin import ModelAdmin
from unfold.decorators import display, action
from unfold.forms import AdminPasswordChangeForm, UserChangeForm, UserCreationForm
from unfold.widgets import DATETIME_CLASSES
from django.core.management import call_command
import io
import logging
import os
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.template.loader import render_to_string
from django.urls import path, reverse
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse, HttpResponseNotAllowed, JsonResponse
from django.utils import timezone
from .admin_jobs import create_job, update_job, is_job_cancelled, launch_job_thread
from .models import (
    Member, Faculty, LevelTier, BadgeRule, PointPolicy, SystemLog, Reward,
    PointTransaction, RedemptionClaim, Seminar, SeminarRegistration,
    LeaderboardConfig, generate_unique_seminar_claim_code,
)

# Visit and BorrowRecord models are no longer managed by Django ORM!
# The entire architecture has shifted to Live Koha Read-Only via koha_utils.py
# Therefore, registering them will show zero local data and cause confusion.

from datetime import date
from django.core.cache import cache


def _is_ajax_request(request):
    return (
        request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        or request.GET.get('async_job') == '1'
    )

@admin.register(LeaderboardConfig)
class LeaderboardConfigAdmin(ModelAdmin):
    list_display = [
        'reset_mode',
        'get_active_reset_date',
        'wallet_reset_mode',
        'get_active_wallet_reset_date',
        'show_librarians_in_leaderboard',
        'allow_librarians_to_redeem',
    ]
    change_form_before_template = 'leaderboard/admin/leaderboard_config_banner.html'
    
    conditional_fields = {
        'semester_1_month': 'reset_mode === "auto_semester" || wallet_reset_mode === "auto_semester"',
        'semester_2_month': 'reset_mode === "auto_semester" || wallet_reset_mode === "auto_semester"',
        'yearly_reset_month': 'reset_mode === "auto_yearly"',
        'manual_reset_date': 'reset_mode === "manual"',
        'wallet_yearly_reset_month': 'wallet_reset_mode === "auto_yearly"',
        'wallet_manual_reset_date': 'wallet_reset_mode === "manual"',
    }

    fieldsets = (
        ('Pengaturan Siklus Klasemen (XP Kompetisi & Level)', {
            'fields': (
                'reset_mode',
                'semester_1_month',
                'semester_2_month',
                'yearly_reset_month',
                'manual_reset_date',
            ),
            'description': 'Pilih sistem reset klasemen dan level musiman yang Anda inginkan. Pada mode Otomatis Semester, Anda bebas mengatur bulan awal Semester 1 & Semester 2 (misal: Februari & Agustus, atau Maret & September).'
        }),
        ('Pengaturan Siklus Poin Belanja (Saldo Tukar Merchandise)', {
            'fields': (
                'wallet_reset_mode',
                'wallet_yearly_reset_month',
                'wallet_manual_reset_date',
                'wallet_start_date',
            ),
            'description': 'Pilih sistem kapan saldo poin penukaran merchandise (Shopping Wallet) di-reset menjadi 0. Jadwal ini terpisah penuh dari reset klasemen.'
        }),
        ('Visibilitas Staf Perpustakaan & Patron Tertentu', {
            'fields': (
                'show_librarians_in_leaderboard',
                'allow_librarians_to_redeem',
                'excluded_cardnumbers',
            ),
            'description': 'Atur visibilitas staf perpustakaan (kategori LIBRARIAN di Koha). Jika OFF, staf perpus otomatis disembunyikan agar klasemen pemustaka adil.'
        }),
    )

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        cache.clear()
    
    def has_add_permission(self, request):
        return not LeaderboardConfig.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        if not self.has_view_or_change_permission(request):
            return super().changelist_view(request, extra_context=extra_context)
        config = LeaderboardConfig.get_config()
        return redirect('admin:leaderboard_leaderboardconfig_change', config.pk)

    def response_add(self, request, obj, post_url_continue=None):
        super().response_add(request, obj, post_url_continue=post_url_continue)
        return redirect('admin:leaderboard_leaderboardconfig_change', obj.pk)

    def response_change(self, request, obj):
        super().response_change(request, obj)
        return redirect('admin:leaderboard_leaderboardconfig_change', obj.pk)

    @display(description='Reset Klasemen Aktif')
    def get_active_reset_date(self, obj):
        return LeaderboardConfig.get_active_reset_date()

    @display(description='Reset Poin Belanja Aktif')
    def get_active_wallet_reset_date(self, obj):
        return LeaderboardConfig.get_active_wallet_reset_date()

    def changeform_view(self, request, object_id=None, form_url='', extra_context=None):
        extra_context = extra_context or {}
        active_date = LeaderboardConfig.get_active_reset_date()
        active_wallet_date = LeaderboardConfig.get_active_wallet_reset_date()
        try:
            extra_context['active_reset_date_formatted'] = active_date.strftime('%d %B %Y')
        except Exception:
            extra_context['active_reset_date_formatted'] = str(active_date)
        try:
            extra_context['active_wallet_reset_date_formatted'] = active_wallet_date.strftime('%d %B %Y')
        except Exception:
            extra_context['active_wallet_reset_date_formatted'] = str(active_wallet_date)
        return super().changeform_view(request, object_id, form_url, extra_context=extra_context)

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path('quick-reset-today/', self.admin_site.admin_view(self.quick_reset_today_view), name='leaderboard_config_reset_today'),
            path('quick-auto-semester/', self.admin_site.admin_view(self.quick_auto_semester_view), name='leaderboard_config_auto_semester'),
            path('quick-reset-wallet-today/', self.admin_site.admin_view(self.quick_reset_wallet_today_view), name='leaderboard_config_reset_wallet_today'),
            path('quick-auto-yearly-wallet/', self.admin_site.admin_view(self.quick_auto_yearly_wallet_view), name='leaderboard_config_auto_yearly_wallet'),
        ]
        return custom_urls + urls

    def quick_reset_today_view(self, request):
        if request.method != 'POST':
            return HttpResponseNotAllowed(['POST'])
        config = LeaderboardConfig.get_config()
        if not self.has_change_permission(request, config):
            raise PermissionDenied

        today = timezone.localdate()
        config.reset_mode = 'manual'
        config.manual_reset_date = today
        config.save()

        cache.clear()
        self.message_user(
            request,
            f"✅ Klasemen berhasil di-reset! Sistem XP kompetisi sekarang dimulai dari 0 per hari ini ({today.strftime('%d %B %Y')}).",
            level=messages.SUCCESS
        )
        return redirect('admin:leaderboard_leaderboardconfig_change', config.id)

    def quick_auto_semester_view(self, request):
        if request.method != 'POST':
            return HttpResponseNotAllowed(['POST'])
        config = LeaderboardConfig.get_config()
        if not self.has_change_permission(request, config):
            raise PermissionDenied

        config.reset_mode = 'auto_semester'
        config.save()

        cache.clear()
        active_date = LeaderboardConfig.get_active_reset_date()
        self.message_user(
            request,
            f"✅ Sistem reset klasemen dikembalikan ke 'Otomatis Tiap Semester'. Tanggal aktif saat ini: {active_date.strftime('%d %B %Y')}.",
            level=messages.SUCCESS
        )
        return redirect('admin:leaderboard_leaderboardconfig_change', config.id)

    def quick_reset_wallet_today_view(self, request):
        if request.method != 'POST':
            return HttpResponseNotAllowed(['POST'])
        config = LeaderboardConfig.get_config()
        if not self.has_change_permission(request, config):
            raise PermissionDenied

        today = timezone.localdate()
        config.wallet_reset_mode = 'manual'
        config.wallet_manual_reset_date = today
        config.save()

        cache.clear()
        self.message_user(
            request,
            f"✅ Saldo poin belanja berhasil di-reset! Periode dompet baru dimulai per hari ini ({today.strftime('%d %B %Y')}).",
            level=messages.SUCCESS,
        )
        return redirect('admin:leaderboard_leaderboardconfig_change', config.id)

    def quick_auto_yearly_wallet_view(self, request):
        if request.method != 'POST':
            return HttpResponseNotAllowed(['POST'])
        config = LeaderboardConfig.get_config()
        if not self.has_change_permission(request, config):
            raise PermissionDenied

        config.wallet_reset_mode = 'auto_yearly'
        config.save()

        cache.clear()
        active_wallet_date = LeaderboardConfig.get_active_wallet_reset_date()
        self.message_user(
            request,
            f"✅ Sistem reset poin belanja dikembalikan ke 'Otomatis Tahunan'. Tanggal aktif saat ini: {active_wallet_date.strftime('%d %B %Y')}.",
            level=messages.SUCCESS,
        )
        return redirect('admin:leaderboard_leaderboardconfig_change', config.id)

@admin.register(LevelTier)
class LevelTierAdmin(ModelAdmin):
    list_display = ['name', 'level_num', 'min_xp', 'max_xp', 'color_badge']
    ordering = ['min_xp']
    fieldsets = (
        ('Informasi Level', {'fields': ('name', 'level_num')}),
        ('Kriteria XP', {'fields': ('min_xp', 'max_xp')}),
        ('Visual', {'fields': ('color',)}),
    )

    @display(description='Warna')
    def color_badge(self, obj):
        return format_html(
            '<span class="adm-chip" style="background-color: {}; border-color: {}; color: #fff;">{}</span>',
            obj.color,
            obj.color,
            obj.color,
        )

@admin.register(BadgeRule)
class BadgeRuleAdmin(ModelAdmin):
    list_display = ['id_code', 'name', 'criteria_type', 'min_value', 'icon']

@admin.register(PointPolicy)
class PointPolicyAdmin(ModelAdmin):
    list_display = ['action_type', 'points', 'is_active']
    list_editable = ['points', 'is_active']

def _render_status_switch(url_toggle, is_active, active_title, inactive_title, aria_label):
    state_cls = ' is-on' if is_active else ''
    title = active_title if is_active else inactive_title
    return format_html(
        '<button type="button" data-post-url="{}" aria-label="{}" title="{}" '
        'class="adm-switch{}">'
        '<span class="adm-switch-thumb"></span>'
        '</button>',
        url_toggle,
        aria_label,
        title,
        state_cls,
    )


@admin.register(Reward)
class RewardAdmin(ModelAdmin):
    list_display = ['name', 'points_cost', 'stock', 'status_label', 'action_buttons']
    list_editable = ['stock', 'points_cost']
    search_fields = ['name']
    fieldsets = (
        ('Informasi Barang', {'fields': ('name', 'description', 'image')}),
        ('Pengaturan Stok & Harga', {'fields': ('points_cost', 'stock', 'is_active')}),
    )

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path('<path:object_id>/toggle-active/', self.admin_site.admin_view(self.toggle_active_view), name='toggle_reward_active'),
        ]
        return custom_urls + urls

    def toggle_active_view(self, request, object_id):
        if request.method != 'POST':
            return HttpResponseNotAllowed(['POST'])
        obj = self.get_object(request, object_id)
        if obj:
            if not self.has_change_permission(request, obj):
                raise PermissionDenied
            obj.is_active = not obj.is_active
            obj.save(update_fields=['is_active'])
            cache.clear()
            status = "Aktif" if obj.is_active else "Nonaktif"
            self.message_user(request, f"Status merchandise {obj.name} diubah menjadi {status}.")
        return redirect('admin:leaderboard_reward_changelist')

    @display(description='Aksi')
    def action_buttons(self, obj):
        url_edit = reverse('admin:leaderboard_reward_change', args=[obj.id])
        btn_edit = format_html('<a href="{}" class="adm-btn adm-btn--sm adm-btn--neutral">Edit</a>', url_edit)

        url_toggle = reverse('admin:toggle_reward_active', args=[obj.id])
        btn_toggle = _render_status_switch(
            url_toggle,
            obj.is_active,
            'Matikan',
            'Sediakan',
            f'{"Nonaktifkan" if obj.is_active else "Aktifkan"} {obj.name}',
        )

        return format_html('<div class="adm-action-row">{} {}</div>', btn_edit, btn_toggle)

    @display(description='Status', label=True)
    def status_label(self, obj):
        if not obj.is_active:
            return "Tidak Tersedia"
        return "Tersedia" if obj.stock > 0 else "Habis"


def _attach_member_contacts(rows, attr_name):
    """Batch-resolves Koha/local names and primary emails onto changelist rows."""
    ids = [str(getattr(r, attr_name, '') or '').strip().upper() for r in rows]
    ids = [i for i in ids if i]
    if not ids:
        return
    local_map = {
        m.member_id.strip().upper(): m.name
        for m in Member.objects.filter(member_id__in=ids)
    }
    from leaderboard.cert_utils import resolve_koha_borrowers_bulk
    koha_map = resolve_koha_borrowers_bulk(ids)
    for row in rows:
        key = str(getattr(row, attr_name, '') or '').strip().upper()
        koha_name, koha_email = koha_map.get(key, (None, None))
        row._resolved_name = koha_name or local_map.get(key) or None
        row._resolved_email = koha_email or None
        row._contacts_prefetched = True


def _format_resolved_member_name(obj, raw_member_id, fallback='-'):
    if getattr(obj, '_contacts_prefetched', False):
        return getattr(obj, '_resolved_name', None) or fallback
    cached = getattr(obj, '_resolved_name', None)
    if cached:
        return cached
    member_id = str(raw_member_id or '').strip()
    if not member_id:
        return fallback
    from leaderboard.cert_utils import resolve_koha_borrower_contact
    koha_name, _ = resolve_koha_borrower_contact(member_id)
    if koha_name:
        return koha_name
    member = Member.objects.filter(member_id__iexact=member_id).first()
    return member.name if member else fallback


class PointTransactionGroupFilter(admin.SimpleListFilter):
    title = 'Kelompok / Sumber'
    parameter_name = 'tx_desc'

    def lookups(self, request, model_admin):
        rows = (
            PointTransaction.objects.values('description')
            .annotate(tx_count=Count('id'), latest_at=Max('created_at'))
            .order_by('-latest_at')[:200]
        )
        return [
            (r['description'], f"{r['description'][:48]} ({r['tx_count']})")
            for r in rows if r['description']
        ]

    def queryset(self, request, queryset):
        val = self.value()
        if val:
            return queryset.filter(description=val)
        return queryset


class PointTransactionChangeList(ChangeList):
    """Groups point transactions by source and batch-resolves member names."""

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if not request.GET.get('tx_desc') and not request.GET.get('o'):
            inner = PointTransaction.objects.filter(description=OuterRef('description'))
            active_type = (request.GET.get('transaction_type__exact') or '').strip()
            if active_type:
                inner = inner.filter(transaction_type=active_type)
            latest_sq = inner.order_by('-created_at').values('created_at')[:1]
            qs = qs.annotate(_group_latest=Subquery(latest_sq)).order_by(
                '-_group_latest', 'description', '-created_at'
            )
        return qs

    def get_results(self, request):
        super().get_results(request)
        _attach_member_contacts(self.result_list, 'cardnumber')


@admin.register(PointTransaction)
class PointTransactionAdmin(ModelAdmin):
    list_display = [
        'cardnumber',
        'get_member_name',
        'amount_badge',
        'transaction_type_display',
        'description_display',
        'created_at',
    ]
    list_filter = ['transaction_type', PointTransactionGroupFilter, 'created_at']
    ordering = ('-created_at',)
    list_before_template = "admin/leaderboard/pointtransaction_group_tabs.html"
    search_fields = ['cardnumber', 'description']
    actions_list = ['export_filtered_csv']

    def get_changelist(self, request, **kwargs):
        return PointTransactionChangeList

    def changelist_view(self, request, extra_context=None):
        extra = dict(extra_context or {})
        active_type = (request.GET.get('transaction_type__exact') or '').strip()
        active_desc = (request.GET.get('tx_desc') or '').strip()

        type_labels = dict(PointTransaction.TYPE_CHOICES)
        type_rows = (
            PointTransaction.objects
            .values('transaction_type')
            .annotate(total=Count('id'))
            .order_by('-total')
        )

        base_params = request.GET.copy()
        base_params.pop('p', None)

        all_params = base_params.copy()
        all_params.pop('transaction_type__exact', None)
        all_params.pop('tx_desc', None)
        all_q = all_params.urlencode()
        all_url = f"?{all_q}" if all_q else "?"

        clear_desc_params = base_params.copy()
        clear_desc_params.pop('tx_desc', None)
        clear_desc_q = clear_desc_params.urlencode()
        clear_desc_url = f"?{clear_desc_q}" if clear_desc_q else "?"

        type_tabs = []
        total_tx = 0
        for row in type_rows:
            tx_type = row['transaction_type'] or ''
            cnt = row['total'] or 0
            total_tx += cnt
            if not tx_type:
                continue
            t_params = base_params.copy()
            t_params.pop('tx_desc', None)
            t_params['transaction_type__exact'] = tx_type
            type_tabs.append({
                'value': tx_type,
                'label': type_labels.get(tx_type, tx_type.title()),
                'count': cnt,
                'url': f"?{t_params.urlencode()}",
                'is_active': active_type == tx_type,
            })

        group_qs = PointTransaction.objects.all()
        if active_type:
            group_qs = group_qs.filter(transaction_type=active_type)

        group_rows = (
            group_qs
            .values('description', 'transaction_type')
            .annotate(
                tx_count=Count('id'),
                net_points=Sum('amount'),
                latest_at=Max('created_at'),
            )
            .order_by('-latest_at')
        )

        group_options = []
        for g in group_rows:
            desc = g['description'] or ''
            if not desc:
                continue
            g_params = base_params.copy()
            g_params['tx_desc'] = desc
            net_p = g['net_points'] or 0
            latest_at = g['latest_at']
            group_options.append({
                'description': desc,
                'type_label': type_labels.get(g['transaction_type'], str(g['transaction_type'] or '').title()),
                'tx_count': g['tx_count'] or 0,
                'net_label': f"+{net_p} XP" if net_p > 0 else f"{net_p} XP",
                'is_positive': net_p >= 0,
                'date_label': timezone.localtime(latest_at).strftime('%d %b %Y') if latest_at else '',
                'url': f"?{g_params.urlencode()}",
                'is_active': active_desc == desc,
            })

        extra.update({
            'pt_type_tabs': type_tabs,
            'pt_group_options': group_options,
            'pt_all_url': all_url,
            'pt_clear_desc_url': clear_desc_url,
            'pt_total_count': total_tx,
            'pt_active_type': active_type,
            'pt_active_desc': active_desc,
            'pt_group_rows': not active_desc and not request.GET.get('o'),
        })
        return super().changelist_view(request, extra_context=extra)

    @display(description='Nama Anggota')
    def get_member_name(self, obj):
        return _format_resolved_member_name(obj, obj.cardnumber, fallback='-')

    @display(description='Jumlah Poin', ordering='amount')
    def amount_badge(self, obj):
        val = obj.amount or 0
        if val >= 0:
            return format_html(
                '<span class="font-mono font-bold text-emerald-700 dark:text-emerald-400">+{} XP</span>',
                val,
            )
        return format_html(
            '<span class="font-mono font-bold text-rose-700 dark:text-rose-400">{} XP</span>',
            val,
        )

    @display(description='Tipe', ordering='transaction_type')
    def transaction_type_display(self, obj):
        type_labels = dict(PointTransaction.TYPE_CHOICES)
        return type_labels.get(obj.transaction_type, str(obj.transaction_type or '').title())

    @display(description='Deskripsi / Sumber', ordering='description')
    def description_display(self, obj):
        type_labels = dict(PointTransaction.TYPE_CHOICES)
        type_label = type_labels.get(obj.transaction_type, str(obj.transaction_type or '').title())
        date_str = timezone.localtime(obj.created_at).strftime('%d %b %Y') if obj.created_at else ''
        desc = (obj.description or '').strip()
        filter_url = ('?' + urlencode({'tx_desc': obj.description})) if desc else ''
        return format_html(
            '<span class="pt-group-cell" data-group-title="{}" data-group-type="{}" data-group-date="{}" data-amount="{}" data-filter-url="{}">{}</span>',
            desc or 'Transaksi Lainnya',
            type_label,
            date_str,
            obj.amount or 0,
            filter_url,
            obj.description or '-',
        )

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        cache.clear()

    def delete_model(self, request, obj):
        super().delete_model(request, obj)
        cache.clear()

    def delete_queryset(self, request, queryset):
        super().delete_queryset(request, queryset)
        cache.clear()

    @action(description="Export Data CSV", permissions=["view"])
    def export_filtered_csv(self, request):
        if not self.has_view_permission(request):
            raise PermissionDenied
        import csv

        cl = self.get_changelist_instance(request)
        queryset = cl.get_queryset(request)

        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="riwayat_transaksi.csv"'
        response.write(b'\xef\xbb\xbf')

        writer = csv.writer(response, delimiter=';')
        writer.writerow(['Cardnumber/NIM', 'Jumlah Poin', 'Tipe Transaksi', 'Deskripsi', 'Tanggal'])

        for obj in queryset:
            tipe = getattr(obj, 'get_transaction_type_display', lambda: obj.transaction_type)()
            dt_local = timezone.localtime(obj.created_at) if obj.created_at and timezone.is_aware(obj.created_at) else obj.created_at
            tanggal = dt_local.strftime('%Y-%m-%d %H:%M:%S') if dt_local else ''
            writer.writerow([obj.cardnumber, obj.amount, tipe, obj.description, tanggal])

        return response

from .models import SeminarUpload
from django.forms import Textarea
@admin.register(SeminarUpload)
class SeminarUploadAdmin(ModelAdmin):
    list_display = ['get_seminar_title', 'target_status_badge', 'get_points_display', 'input_method', 'processed', 'created_at']
    list_filter = ['target_status', 'processed', 'seminar']
    search_fields = ['seminar__title', 'title']
    readonly_fields = ['processed']
    fieldsets = (
        ('Target Event & Mode Input', {
            'fields': ('seminar', 'title', 'target_status', 'points'),
            'description': 'Pilih seminar tujuan (atau isi Judul Manual bila kegiatan di luar daftar) dan Mode Input: "Daftarkan Peserta Baru" atau "Presensi & Peserta Susulan".'
        }),
        ('Input Daftar NIM / CSV', {
            'fields': ('manual_input', 'csv_file', 'send_certificates_after', 'processed'),
            'description': 'Ketik/paste daftar NIM (satu NIM per baris), atau unggah file CSV berisi kolom NIM. Cocok untuk pendaftaran massal maupun peserta walk-in / on-the-spot.'
        }),
    )

    def get_changeform_initial_data(self, request):
        initial = super().get_changeform_initial_data(request)
        seminar_id = request.GET.get('seminar')
        if seminar_id:
            initial['seminar'] = seminar_id
        target_status = request.GET.get('target_status')
        if target_status in ('registered', 'attended'):
            initial['target_status'] = target_status
        return initial

    @display(description='Mode Input')
    def target_status_badge(self, obj):
        if obj.target_status == 'registered':
            return format_html(
                '<span class="text-xs font-semibold text-primary-700 dark:text-primary-300 whitespace-nowrap">Daftarkan Peserta</span>'
            )
        return format_html(
            '<span class="text-xs font-semibold text-emerald-700 dark:text-emerald-400 whitespace-nowrap">Presensi Hadir</span>'
        )

    formfield_overrides = {
        models.TextField: {'widget': Textarea(attrs={
            'placeholder': 'Contoh cara input data:\nL200230051\nL200230052\nL200230053\n\n* Ketik atau paste satu NIM per baris.\n* Tekan tombol ENTER untuk NIM selanjutnya.\n* NIM huruf besar atau kecil otomatis dikenali.',
            'rows': 8
        })},
    }

    @display(description='Event / Seminar')
    def get_seminar_title(self, obj):
        if obj.seminar:
            return obj.seminar.title
        return obj.title or '-'

    @display(description='Poin XP')
    def get_points_display(self, obj):
        if obj.points is not None:
            return f"{obj.points} XP"
        if obj.target_status == 'registered':
            if obj.seminar and obj.seminar.points_register is not None:
                val = obj.seminar.points_register
            else:
                policy = PointPolicy.objects.filter(action_type='seminar_register', is_active=True).first()
                val = policy.points if policy else 2
        else:
            if obj.seminar and obj.seminar.points_attend is not None:
                val = obj.seminar.points_attend
            else:
                policy = (
                    PointPolicy.objects.filter(action_type='seminar_attend', is_active=True).first()
                    or PointPolicy.objects.filter(action_type='seminar', is_active=True).first()
                )
                val = policy.points if policy else 15
        return f"{val} XP (Auto Kebijakan)"

    def input_method(self, obj):
        parts = []
        if obj.csv_file: parts.append("CSV File")
        if obj.manual_input: parts.append("Manual Textbox")
        return " + ".join(parts) if parts else "-"
    input_method.short_description = "Metode Input"

    def save_model(self, request, obj, form, change):
        if _is_ajax_request(request) and (obj.csv_file or obj.manual_input):
            obj._skip_processing = True
            request._pending_upload_obj = obj
        super().save_model(request, obj, form, change)

    def _maybe_start_upload_job(self, request, obj, fallback_response):
        if not getattr(request, '_pending_upload_obj', None):
            return fallback_response

        redirect_url = getattr(fallback_response, 'url', reverse('admin:leaderboard_seminarupload_changelist'))
        try:
            unique_nims = obj.extract_unique_cardnumbers()
        except Exception:
            unique_nims = []

        event_label = obj.seminar.title if obj.seminar else (obj.title or 'Seminar')
        mode_label = 'Daftarkan Peserta' if obj.target_status == 'registered' else 'Presensi & Sertifikat'
        job_id = create_job(
            title=f'{mode_label}: {event_label}',
            total=len(unique_nims),
            owner_id=request.user.pk,
            redirect_url=redirect_url,
        )
        upload_pk = obj.pk

        def _run():
            upload_obj = SeminarUpload.objects.select_related('seminar').get(pk=upload_pk)

            def _on_progress(processed, total, current_nim, succeeded, skipped, failed_items, skipped_items=None, message=''):
                fields = {
                    'total': total,
                    'processed': processed,
                    'current_item': current_nim,
                    'succeeded': succeeded,
                    'skipped': skipped,
                    'failed': len(failed_items),
                    'failed_items': failed_items,
                }
                if skipped_items is not None:
                    fields['skipped_items'] = skipped_items
                if message:
                    fields['message'] = message
                update_job(job_id, **fields)

            res = upload_obj.process_upload(
                progress_callback=_on_progress,
                should_cancel=lambda: is_job_cancelled(job_id),
            )
            status = 'cancelled' if res.get('cancelled') else 'done'
            prefix = 'Dihentikan' if status == 'cancelled' else 'Selesai'
            skipped_all = list(dict.fromkeys((res.get('skipped_items') or []) + (res.get('email_skipped') or [])))
            failed_all = list(dict.fromkeys((res.get('failed') or []) + (res.get('email_failed') or [])))
            summary = (
                f"{prefix}: {res.get('succeeded', 0)} diproses, "
                f"{res.get('skipped', 0)} dilewati, {len(res.get('failed', []))} gagal."
            )
            if upload_obj.send_certificates_after and upload_obj.target_status == 'attended':
                summary += f" Email sertifikat: {res.get('email_sent', 0)} terkirim."
            update_job(
                job_id,
                status=status,
                current_item='',
                message=summary,
                succeeded=res.get('succeeded', 0),
                skipped=len(skipped_all) if skipped_all else res.get('skipped', 0),
                skipped_items=skipped_all,
                failed=len(failed_all),
                failed_items=failed_all,
            )

        launch_job_thread(job_id, _run)
        return JsonResponse({'success': True, 'job_id': job_id})

    def response_add(self, request, obj, post_url_continue=None):
        resp = super().response_add(request, obj, post_url_continue)
        return self._maybe_start_upload_job(request, obj, resp)

    def response_change(self, request, obj):
        resp = super().response_change(request, obj)
        return self._maybe_start_upload_job(request, obj, resp)


@admin.register(SystemLog)
class SystemLogAdmin(ModelAdmin):
    list_display = ['timestamp', 'action', 'duration_ms', 'details']
    list_filter = ['action']
    search_fields = ['details']
    # Make it read-only
    def has_add_permission(self, request):
        return False
    def has_change_permission(self, request, obj=None):
        return False


# Faculty is now read live directly from Koha borrower_attributes & authorised_values (koha_utils.py).
# Unregistered from Django Admin to avoid confusing admins, keeping the model intact in models.py.
# @admin.register(Faculty)
# class FacultyAdmin(ModelAdmin):
#     list_display = ('code', 'name', 'color_badge')
#     search_fields = ('code', 'name')
#     @display(description='Warna Tema')
#     def color_badge(self, obj):
#         if not obj.color: return '-'
#         return format_html('<span style="background-color: {}; padding: 4px 8px; border-radius: 4px; color: #fff; font-weight: bold;">{}</span>', obj.color, obj.color)


@admin.register(Member)
class MemberAdmin(ModelAdmin):
    list_display = ('member_id', 'name', 'role', 'department', 'is_active', 'has_user_link')
    list_filter = ('role', 'is_active')
    search_fields = ('member_id', 'name', 'department')
    actions_list = ["refresh_koha_cache_action"]

    @display(description='Akun SSO', boolean=True)
    def has_user_link(self, obj):
        return bool(obj.user_id)

    @action(
        description="Segarkan Cache Koha",
        url_path="refresh-koha-cache",
        icon="refresh",
        permissions=["change"],
    )
    def refresh_koha_cache_action(self, request):
        if not self.has_change_permission(request):
            raise PermissionDenied
        cache.clear()
        self.message_user(
            request,
            "Cache klasemen & data Live Koha berhasil dibersihkan. Halaman publik akan memuat ulang data terbaru.",
            level=messages.SUCCESS,
        )
        return redirect('admin:leaderboard_member_changelist')


@admin.register(RedemptionClaim)
class RedemptionClaimAdmin(ModelAdmin):
    list_display = ['code', 'member', 'reward', 'points_spent', 'status_badge', 'created_at', 'action_button']
    list_filter = ['status']
    search_fields = ['code', 'member__member_id', 'member__name', 'reward__name']
    actions = ['mark_as_claimed']
    readonly_fields = ('code', 'member', 'reward', 'points_spent', 'created_at', 'claimed_at')
    fieldsets = (
        ('Informasi Penukaran', {'fields': ('code', 'member', 'reward', 'points_spent')}),
        ('Status', {'fields': ('status', 'claimed_at')}),
        ('Catatan Audit', {'fields': ('created_at',)}),
    )

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        if obj is not None and 'status' not in fields:
            fields.append('status')
        return fields

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        cache.clear()

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path('<path:object_id>/process-claim/', self.admin_site.admin_view(self.process_claim_view), name='process_redemption_claim'),
            path('<path:object_id>/reject-claim/', self.admin_site.admin_view(self.reject_claim_view), name='reject_redemption_claim'),
        ]
        return custom_urls + urls

    def _parse_claim_pk(self, object_id):
        try:
            return self.model._meta.pk.to_python(object_id)
        except (ValueError, TypeError, ValidationError):
            return None

    def process_claim_view(self, request, object_id):
        if request.method != 'POST':
            return HttpResponseNotAllowed(['POST'])
        if not self.has_change_permission(request):
            raise PermissionDenied
        pk = self._parse_claim_pk(object_id)
        if pk is not None:
            processed_code = None
            with transaction.atomic():
                obj = RedemptionClaim.objects.select_for_update().filter(pk=pk).first()
                if obj and obj.status == 'pending':
                    obj.status = 'claimed'
                    obj.claimed_at = timezone.now()
                    obj.save(update_fields=['status', 'claimed_at'])
                    processed_code = obj.code

            if processed_code:
                cache.clear()
                self.message_user(
                    request,
                    f"Klaim {processed_code} berhasil ditandai selesai.",
                    level=messages.SUCCESS,
                )
        return redirect('admin:leaderboard_redemptionclaim_changelist')

    def reject_claim_view(self, request, object_id):
        if request.method != 'POST':
            return HttpResponseNotAllowed(['POST'])
        if not self.has_change_permission(request):
            raise PermissionDenied
        pk = self._parse_claim_pk(object_id)
        if pk is not None:
            rejected_code = None
            with transaction.atomic():
                obj = (
                    RedemptionClaim.objects.select_for_update()
                    .select_related('member', 'reward')
                    .filter(pk=pk)
                    .first()
                )
                if obj and obj.status == 'pending':
                    obj.status = 'rejected'
                    obj.save(update_fields=['status'])

                    # Kembalikan stok barang secara atomik
                    Reward.objects.filter(pk=obj.reward_id).update(stock=F('stock') + 1)

                    # Kembalikan saldo poin belanja sesuai nominal saat klaim dibuat (0 untuk hadiah gratis)
                    refund_amount = obj.points_spent if obj.points_spent is not None else obj.reward.points_cost
                    if refund_amount > 0:
                        # Klaim dari Periode Dompet lama: potongannya sudah tidak ada di periode berjalan,
                        # jadi pengembaliannya dicatat sebagai 'refund' agar menambah Saldo Dompet saat ini.
                        wallet_from = LeaderboardConfig.get_active_wallet_reset_date()
                        claim_day = timezone.localtime(obj.created_at).date() if obj.created_at else None
                        refund_type = 'refund' if claim_day and claim_day < wallet_from else 'redeem'
                        PointTransaction.objects.create(
                            cardnumber=obj.member.member_id.strip().upper(),
                            amount=refund_amount,
                            transaction_type=refund_type,
                            description=f"Refund Klaim Ditolak ({obj.code}): {obj.reward.name}",
                        )
                    rejected_code = obj.code

            if rejected_code:
                cache.clear()
                self.message_user(
                    request,
                    f"Klaim {rejected_code} berhasil ditolak. Stok barang dan saldo poin mahasiswa telah dikembalikan.",
                    level=messages.WARNING,
                )
        return redirect('admin:leaderboard_redemptionclaim_changelist')

    @display(description='Aksi')
    def action_button(self, obj):
        url_edit = reverse('admin:leaderboard_redemptionclaim_change', args=[obj.id])
        local_dt = timezone.localtime(obj.created_at) if obj.created_at and timezone.is_aware(obj.created_at) else obj.created_at
        created_str = local_dt.strftime('%d %b %Y, %H:%M') if local_dt else '-'

        btn_detail = format_html(
            '<button type="button" class="show-detail-modal-btn adm-btn adm-btn--sm adm-btn--neutral" '
            'data-code="{}" data-member="{}" data-reward="{}" data-date="{}" data-edit-url="{}">Detail</button>',
            obj.code, obj.member.name if obj.member else '-', obj.reward.name if obj.reward else '-', created_str, url_edit
        )

        if obj.status == 'pending':
            url_process = reverse('admin:process_redemption_claim', args=[obj.id])
            btn_process = format_html(
                '<button type="button" class="adm-btn adm-btn--sm adm-btn--navy" '
                'data-confirm-href="{}" data-confirm-method="POST" data-confirm-title="Tandai Klaim Selesai?" '
                'data-confirm-message="Pastikan pemustaka sudah menerima merchandise fisik sebelum menyelesaikan klaim ini." '
                'data-confirm-variant="primary" data-confirm-cta="Ya, Tandai Selesai">Tandai Selesai</button>',
                url_process,
            )

            url_reject = reverse('admin:reject_redemption_claim', args=[obj.id])
            btn_reject = format_html(
                '<button type="button" class="adm-btn adm-btn--sm adm-btn--danger" '
                'data-confirm-href="{}" data-confirm-method="POST" data-confirm-title="Tolak Klaim Merchandise?" '
                'data-confirm-message="Stok barang dan poin mahasiswa akan dikembalikan otomatis ke sistem." '
                'data-confirm-variant="danger" data-confirm-cta="Ya, Tolak Klaim">Tolak</button>',
                url_reject,
            )

            return format_html('<div class="adm-action-row">{} {} {}</div>', btn_detail, btn_process, btn_reject)

        elif obj.status == 'claimed':
            btn_process = format_html(
                '<span class="adm-status-text adm-status-text--success">'
                '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"></polyline></svg>'
                'Selesai</span>'
            )
        else:
            btn_process = format_html(
                '<span class="adm-status-text adm-status-text--danger">'
                '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>'
                'Ditolak</span>'
            )

        return format_html('<div class="adm-action-row">{} {}</div>', btn_detail, btn_process)

    @display(description='Status', label=True)
    def status_badge(self, obj):
        if obj.status == 'claimed':
            return "Sudah Diambil"
        elif obj.status == 'rejected':
            return "Ditolak"
        return "Menunggu"

    @admin.action(description="Tandai klaim terpilih sebagai Sudah Diambil", permissions=["change"])
    def mark_as_claimed(self, request, queryset):
        updated = queryset.filter(status='pending').update(status='claimed', claimed_at=timezone.now())
        cache.clear()
        self.message_user(request, f"{updated} kupon pending berhasil ditandai sebagai sudah diambil.")


class ModernSplitDateTimeWidget(forms.SplitDateTimeWidget):
    """Native HTML5 date + time split widget avoiding Django's 5-preset time modal."""

    template_name = "unfold/widgets/split_datetime.html"

    def __init__(self, attrs=None):
        input_classes = " ".join(DATETIME_CLASSES)
        widgets = (
            forms.DateInput(
                attrs={**(attrs or {}), "type": "date", "class": input_classes},
                format="%Y-%m-%d",
            ),
            forms.TimeInput(
                attrs={**(attrs or {}), "type": "time", "step": "60", "class": input_classes},
                format="%H:%M",
            ),
        )
        forms.MultiWidget.__init__(self, widgets, attrs)


class SeminarAdminForm(forms.ModelForm):
    class Meta:
        model = Seminar
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name in ('max_participants', 'cert_qr_pos_x', 'cert_qr_pos_y'):
            if field_name in self.fields:
                self.fields[field_name].required = False

    def clean_max_participants(self):
        val = self.cleaned_data.get('max_participants')
        return 0 if val is None else val

    def clean_cert_qr_pos_x(self):
        val = self.cleaned_data.get('cert_qr_pos_x')
        return 85 if val is None else val

    def clean_cert_qr_pos_y(self):
        val = self.cleaned_data.get('cert_qr_pos_y')
        return 780 if val is None else val

    ALLOWED_MATERIAL_EXTS = {'.pdf', '.ppt', '.pptx', '.doc', '.docx', '.xls', '.xlsx', '.zip'}
    MAX_MATERIAL_SIZE_BYTES = 25 * 1024 * 1024

    def clean_material_file(self):
        mat = self.cleaned_data.get('material_file')
        if not mat or 'material_file' not in getattr(self, 'changed_data', ()):
            return mat
        ext = os.path.splitext(getattr(mat, 'name', '') or '')[1].lower()
        if ext not in self.ALLOWED_MATERIAL_EXTS:
            raise ValidationError(
                'Format file materi tidak didukung. Gunakan PDF, PPT/PPTX, DOC/DOCX, XLS/XLSX, atau ZIP.'
            )
        if getattr(mat, 'size', 0) > self.MAX_MATERIAL_SIZE_BYTES:
            raise ValidationError('Ukuran file materi maksimal 25 MB. Untuk file lebih besar, gunakan kolom Link Materi.')
        return mat


@admin.register(Seminar)
class SeminarAdmin(ModelAdmin):
    form = SeminarAdminForm
    list_display = ('title', 'category_badge', 'mode_badge', 'date', 'peserta_stats', 'claim_code_badge', 'code_status', 'quick_actions')
    list_filter = ('category', 'event_mode', 'claim_code_active', 'date')
    search_fields = ('title', 'speaker', 'claim_code', 'location')
    save_as = True
    actions = ['activate_claim_code', 'deactivate_claim_code', 'regenerate_claim_code']
    actions_detail = ['regenerate_claim_code_detail', 'open_projector_detail', 'broadcast_reminder_detail']
    readonly_fields = ('image_preview', 'cert_template_preview')
    formfield_overrides = {
        models.DateTimeField: {'widget': ModernSplitDateTimeWidget},
    }

    def get_readonly_fields(self, request, obj=None):
        base = ('image_preview', 'cert_template_preview')
        if obj is not None:
            return ('claim_code',) + base
        return base

    def get_fieldsets(self, request, obj=None):
        claim_fields = ('claim_code', 'claim_code_active') if obj is not None else ('claim_code_active',)
        claim_desc = (
            'Kode dibuat acak otomatis dan bersifat read-only. Gunakan tombol "Acak Ulang Kode Klaim" di kanan atas jika perlu menggantinya.'
            if obj is not None
            else 'Kode klaim acak 6 karakter dibuat otomatis saat seminar disimpan.'
        )
        return (
            ('Informasi Acara & Kategori', {
                'fields': (
                    'title',
                    ('category', 'event_mode'),
                    'description',
                    ('speaker', 'date'),
                    ('location', 'meeting_url'),
                ),
                'description': 'Pilih jenis kegiatan dan format pelaksanaan (Tatap Muka, Daring/Zoom, atau Hybrid). Jika Daring/Hybrid, pastikan menyertakan Link Virtual Meeting.'
            }),
            ('Poster / Banner Acara', {
                'fields': (
                    ('image', 'image_preview'),
                ),
                'description': 'Disarankan mengunggah gambar dengan rasio 16:9 (misal 1200x675px) atau 4:3 agar tampilan di TV Kiosk dan Portal optimal.'
            }),
            ('Waktu Pendaftaran, Poin XP & Kuota', {
                'fields': (
                    ('registration_open', 'registration_close'),
                    ('points_register', 'points_attend'),
                    'max_participants',
                ),
            }),
            ('Kode Klaim Kehadiran', {
                'fields': (claim_fields,),
                'description': claim_desc,
            }),
            ('Desain & Template E-Sertifikat', {
                'fields': (
                    'cert_template',
                    'cert_number_template',
                    'cert_template_preview',
                ),
                'description': 'Unggah file background sertifikat (PNG/JPG, disarankan A4 Landscape), lalu atur posisi X, Y, warna, dan font melalui Studio Kanvas.'
            }),
            ('Materi / Bahan Presentasi', {
                'fields': (
                    'material_file',
                    'material_url',
                ),
                'description': 'Unggah file slide/materi dan/atau tautan materi dari pemateri. Materi otomatis ikut dikirim saat pengiriman email E-Sertifikat dan tersedia bagi peserta hadir di portal.'
            }),
            ('Pengaturan Lanjutan Koordinat & Tipografi (Otomatis dari Studio)', {
                'classes': ('collapse',),
                'fields': (
                    ('cert_font_family', 'cert_name_font_size', 'cert_name_color'),
                    ('cert_name_pos_x', 'cert_name_pos_y'),
                    ('cert_show_nim', 'cert_nim_pos_x', 'cert_nim_pos_y'),
                    ('cert_show_number', 'cert_number_pos_x', 'cert_number_pos_y'),
                    ('cert_show_qr', 'cert_qr_pos_x', 'cert_qr_pos_y'),
                ),
                'description': 'Nilai ini otomatis diperbarui saat menggeser atau mengatur slider di Studio Kanvas di atas.'
            }),
        )

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path('<path:object_id>/toggle-claim-code/', self.admin_site.admin_view(self.toggle_claim_code_view), name='toggle_seminar_claim_code'),
            path('<path:object_id>/send-certificates/', self.admin_site.admin_view(self.send_certificates_view), name='send_seminar_certificates'),
            path('<path:object_id>/export-registrations/', self.admin_site.admin_view(self.export_registrations_view), name='export_seminar_registrations'),
            path('<path:object_id>/preview-certificate/', self.admin_site.admin_view(self.preview_certificate_view), name='preview_seminar_certificate'),
            path('<path:object_id>/projector/', self.admin_site.admin_view(self.projector_view), name='seminar_projector'),
            path('<path:object_id>/broadcast/', self.admin_site.admin_view(self.broadcast_reminder_view), name='seminar_broadcast'),
        ]
        return custom_urls + urls

    def save_model(self, request, obj, form, change):
        if '_saveasnew' in request.POST:
            obj.claim_code = ''
        super().save_model(request, obj, form, change)

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.annotate(
            _reg_total=Count('registrations'),
            _att_total=Count('registrations', filter=Q(registrations__status='attended')),
            _unsent_cert_total=Count(
                'registrations',
                filter=Q(registrations__status='attended', registrations__certificate_sent_at__isnull=True),
            ),
        )

    def preview_certificate_view(self, request, object_id):
        from leaderboard.cert_utils import build_certificate_verify_url, render_certificate_pdf_bytes

        seminar = get_object_or_404(Seminar, pk=object_id)
        if not self.has_view_or_change_permission(request, seminar):
            raise PermissionDenied
        if not seminar.cert_template:
            return HttpResponse('Template e-sertifikat belum diunggah.', status=404)
        if not seminar.cert_template.storage.exists(seminar.cert_template.name):
            return HttpResponse(
                'File template e-sertifikat tidak ditemukan di server. Silakan unggah ulang gambar template.',
                status=404,
            )

        def _q_int(param, default, min_v=None, max_v=None):
            raw = request.GET.get(param)
            if raw is None or raw == '':
                return default
            try:
                val = int(float(raw))
                if min_v is not None:
                    val = max(min_v, val)
                if max_v is not None:
                    val = min(max_v, val)
                return val
            except (TypeError, ValueError):
                return default

        def _q_bool(param, default):
            raw = request.GET.get(param)
            if raw is None:
                return default
            return raw.lower() in ('1', 'true', 'yes', 'on')

        preview_sem = Seminar(
            id=seminar.id,
            title=seminar.title,
            date=seminar.date,
            cert_template=seminar.cert_template,
            cert_font_family=request.GET.get('font_family') or seminar.cert_font_family,
            cert_name_font_size=_q_int('font_size', seminar.cert_name_font_size, 12, 200),
            cert_name_color=request.GET.get('color') or seminar.cert_name_color,
            cert_name_pos_x=_q_int('name_x', seminar.cert_name_pos_x, 0, 100),
            cert_name_pos_y=_q_int('name_y', seminar.cert_name_pos_y, 0),
            cert_show_nim=_q_bool('show_nim', seminar.cert_show_nim),
            cert_nim_pos_x=_q_int('nim_x', seminar.cert_nim_pos_x, 0, 100),
            cert_nim_pos_y=_q_int('nim_y', seminar.cert_nim_pos_y, 0),
            cert_show_number=_q_bool('show_number', seminar.cert_show_number),
            cert_number_template=request.GET['number_tpl'] if 'number_tpl' in request.GET else seminar.cert_number_template,
            cert_number_pos_x=_q_int('number_x', seminar.cert_number_pos_x, 0, 100),
            cert_number_pos_y=_q_int('number_y', seminar.cert_number_pos_y, 0),
            cert_show_qr=_q_bool('show_qr', seminar.cert_show_qr),
            cert_qr_pos_x=_q_int('qr_x', seminar.cert_qr_pos_x, 0, 100),
            cert_qr_pos_y=_q_int('qr_y', seminar.cert_qr_pos_y, 0),
        )

        tpl = (preview_sem.cert_number_template or '').strip()
        local_sem_dt = timezone.localtime(seminar.date) if seminar.date and timezone.is_aware(seminar.date) else seminar.date
        if tpl:
            try:
                sample_number = tpl.format(
                    num=1,
                    year=local_sem_dt.strftime('%Y') if local_sem_dt else '',
                    month=local_sem_dt.strftime('%m') if local_sem_dt else '',
                    day=local_sem_dt.strftime('%d') if local_sem_dt else '',
                    nim='L200210001',
                )
            except Exception:
                sample_number = tpl
        else:
            sample_number = ''

        origin = f"{request.scheme}://{request.get_host()}"
        pdf_bytes = render_certificate_pdf_bytes(
            preview_sem,
            member_name='MUHAMMAD FULAN AL-FARISI',
            member_id='L200210001',
            cert_number=sample_number,
            verify_url=build_certificate_verify_url(sample_number or 'L200210001', base_url=origin),
        )
        if not pdf_bytes:
            return HttpResponse('Gagal membuat preview PDF sertifikat.', status=500)
        resp = HttpResponse(pdf_bytes, content_type='application/pdf')
        resp['Content-Disposition'] = f'inline; filename="Preview_Sertifikat_{seminar.pk}.pdf"'
        return resp

    def toggle_claim_code_view(self, request, object_id):
        if request.method != 'POST':
            return HttpResponseNotAllowed(['POST'])
        obj = self.get_object(request, object_id)
        if obj and not self.has_change_permission(request, obj):
            raise PermissionDenied
        if obj:
            obj.claim_code_active = not obj.claim_code_active
            obj.save(update_fields=['claim_code_active'])
            status = "Aktif" if obj.claim_code_active else "Nonaktif"
            self.message_user(request, f'Status kode klaim "{obj.title}" diubah menjadi {status}.', level=messages.SUCCESS)
        if obj and (request.POST.get('next') == 'projector' or request.GET.get('next') == 'projector'):
            return redirect('admin:seminar_projector', obj.pk)
        return redirect('admin:leaderboard_seminar_changelist')

    def projector_view(self, request, object_id):
        seminar = get_object_or_404(Seminar, pk=object_id)
        if not self.has_view_or_change_permission(request, seminar):
            return redirect('admin:leaderboard_seminar_changelist')

        registered_count = seminar.registrations.count()
        attended_count = seminar.registrations.filter(status='attended').count()
        if request.GET.get('format') == 'json':
            return JsonResponse({
                'registered_count': registered_count,
                'attended_count': attended_count,
                'claim_code': seminar.claim_code,
                'claim_code_active': seminar.claim_code_active,
                'points_attend': seminar.points_attend,
                'max_participants': seminar.max_participants,
            })

        from leaderboard.views import _generate_qr_svg
        claim_portal_url = request.build_absolute_uri(f'/seminar/?klaim={seminar.id}')
        return render(request, 'admin/leaderboard/seminar_projector.html', {
            'seminar': seminar,
            'registered_count': registered_count,
            'attended_count': attended_count,
            'claim_portal_url': claim_portal_url,
            'qr_svg': _generate_qr_svg(claim_portal_url, size=260),
        })

    def broadcast_reminder_view(self, request, object_id):
        seminar = get_object_or_404(Seminar, pk=object_id)
        if not self.has_change_permission(request, seminar):
            if _is_ajax_request(request):
                return JsonResponse({'success': False, 'error': 'Akses ditolak.'}, status=403)
            return redirect('admin:leaderboard_seminar_changelist')

        portal_url = request.build_absolute_uri('/seminar/')
        if request.method == 'POST':
            from leaderboard.cert_utils import send_seminar_broadcast_batch

            target = (request.POST.get('target') or 'registered').strip()
            subject = (request.POST.get('subject') or '').strip() or f'[UMSLibrary] Pengingat Seminar: {seminar.title}'
            message_body = (request.POST.get('message') or '').strip()
            if not message_body:
                if _is_ajax_request(request):
                    return JsonResponse({'success': False, 'error': 'Isi pesan pengingat tidak boleh kosong.'}, status=400)
                self.message_user(request, 'Isi pesan tidak boleh kosong.', level=messages.ERROR)
                return redirect('admin:seminar_broadcast', seminar.pk)

            attach_ics = request.POST.get('attach_ics') in ('1', 'true', 'on')
            attach_material = request.POST.get('attach_material') in ('1', 'true', 'on')
            if target == 'registered':
                qs = seminar.registrations.filter(status='registered')
            elif target == 'attended':
                qs = seminar.registrations.filter(status='attended')
            else:
                qs = seminar.registrations.all()
            target_ids = list(qs.values_list('pk', flat=True))
            change_url = reverse('admin:leaderboard_seminar_change', args=[seminar.pk])

            if _is_ajax_request(request):
                job_id = create_job(
                    title=f'Kirim Pengingat: {seminar.title}',
                    total=len(target_ids),
                    owner_id=request.user.pk,
                    redirect_url=change_url,
                )
                seminar_pk = seminar.pk

                def _run():
                    sem_obj = Seminar.objects.get(pk=seminar_pk)
                    batch_qs = SeminarRegistration.objects.select_related('seminar').filter(pk__in=target_ids)

                    def _on_progress(processed, total, current_nim, sent, skipped_no_email, failed):
                        update_job(
                            job_id,
                            total=total,
                            processed=processed,
                            current_item=current_nim,
                            succeeded=sent,
                            skipped=len(skipped_no_email),
                            failed=len(failed),
                            skipped_items=skipped_no_email,
                            failed_items=failed,
                        )

                    res = send_seminar_broadcast_batch(
                        sem_obj,
                        batch_qs,
                        subject=subject,
                        message_body=message_body,
                        attach_ics=attach_ics,
                        attach_material=attach_material,
                        portal_url=portal_url,
                        progress_callback=_on_progress,
                        should_cancel=lambda: is_job_cancelled(job_id),
                    )
                    status = 'cancelled' if res.get('cancelled') else 'done'
                    if res.get('total', 0) == 0:
                        summary = 'Belum ada peserta pada target yang dipilih.'
                    else:
                        prefix = 'Dihentikan' if status == 'cancelled' else 'Selesai'
                        summary = (
                            f"{prefix}: {res.get('sent', 0)} email pengingat terkirim, "
                            f"{len(res.get('skipped_no_email', []))} tanpa email, "
                            f"{len(res.get('failed', []))} gagal."
                        )
                    update_job(
                        job_id,
                        status=status,
                        current_item='',
                        message=summary,
                        skipped_items=res.get('skipped_no_email', []),
                        failed_items=res.get('failed', []),
                    )

                launch_job_thread(job_id, _run)
                return JsonResponse({'success': True, 'job_id': job_id})

            res = send_seminar_broadcast_batch(
                seminar,
                SeminarRegistration.objects.select_related('seminar').filter(pk__in=target_ids),
                subject=subject,
                message_body=message_body,
                attach_ics=attach_ics,
                attach_material=attach_material,
                portal_url=portal_url,
            )
            self.message_user(
                request,
                f"Pengingat dikirim: {res['sent']} berhasil, {len(res['skipped_no_email'])} tanpa email, {len(res['failed'])} gagal.",
                level=messages.SUCCESS if res['sent'] else messages.INFO,
            )
            return redirect(change_url)

        local_dt = timezone.localtime(seminar.date).strftime('%d %B %Y, %H:%M WIB')
        loc_line = f"Link Virtual Room : {seminar.meeting_url}" if seminar.event_mode in ('online', 'hybrid') and seminar.meeting_url else f"Lokasi Acara      : {seminar.location or 'Ruang Seminar Perpustakaan UMS'}"
        default_subject = f"[UMSLibrary] Pengingat Seminar: {seminar.title}"
        default_message = (
            f"Kami mengingatkan bahwa kegiatan berikut akan segera dilaksanakan:\n\n"
            f"• Judul Acara       : {seminar.title}\n"
            f"• Narasumber        : {seminar.speaker}\n"
            f"• Waktu             : {local_dt}\n"
            f"• {loc_line}\n\n"
            f"Di akhir sesi, silakan buka portal {portal_url} dan masukkan Kode Klaim dari panitia untuk mendapatkan +{seminar.points_attend} XP serta e-sertifikat.\n\n"
            f"Salam hangat,\nPanitia Perpustakaan UMS"
        )
        registered_only_count = seminar.registrations.filter(status='registered').count()
        attended_count = seminar.registrations.filter(status='attended').count()
        total_count = seminar.registrations.count()
        has_material = bool(
            (seminar.material_file and seminar.material_file.name and seminar.material_file.storage.exists(seminar.material_file.name))
            or (seminar.material_url or '').strip()
        )
        context = {
            **self.admin_site.each_context(request),
            'seminar': seminar,
            'opts': self.model._meta,
            'registered_only_count': registered_only_count,
            'attended_count': attended_count,
            'total_count': total_count,
            'has_material': has_material,
            'default_subject': default_subject,
            'default_message': default_message,
        }
        return render(request, 'admin/leaderboard/seminar_broadcast.html', context)

    def export_registrations_view(self, request, object_id):
        from leaderboard.exports import export_seminar_registrations_excel

        seminar = get_object_or_404(Seminar, pk=object_id)
        if not self.has_view_or_change_permission(request, seminar):
            raise PermissionDenied
        qs = seminar.registrations.order_by('-attended_at', '-registered_at')
        date_str = timezone.localtime(seminar.date).strftime('%d %b %Y %H:%M') if seminar.date else '-'
        return export_seminar_registrations_excel(
            qs,
            filename_label=seminar.title,
            sheet_subtitle=f"Acara: {date_str} | Total {qs.count()} peserta",
        )

    def send_certificates_view(self, request, object_id):
        if request.method != 'POST':
            return HttpResponseNotAllowed(['POST'])
        obj = self.get_object(request, object_id)
        if not obj or not self.has_change_permission(request, obj):
            if _is_ajax_request(request):
                return JsonResponse({'success': False, 'error': 'Akses ditolak atau seminar tidak ditemukan.'}, status=403)
            raise PermissionDenied

        from leaderboard.cert_utils import send_seminar_certificates_batch

        if _is_ajax_request(request):
            if not obj.cert_template:
                return JsonResponse({
                    'success': False,
                    'error': f'Template e-sertifikat untuk "{obj.title}" belum diunggah.',
                }, status=400)

            unsent_count = obj.registrations.filter(status='attended', certificate_sent_at__isnull=True).count()
            job_id = create_job(
                title=f'Kirim E-Sertifikat: {obj.title}',
                total=unsent_count,
                owner_id=request.user.pk,
                redirect_url=reverse('admin:leaderboard_seminar_changelist'),
            )
            seminar_pk = obj.pk

            def _run():
                seminar_obj = Seminar.objects.get(pk=seminar_pk)

                def _on_progress(processed, total, current_nim, sent, skipped_no_email, failed):
                    update_job(
                        job_id,
                        total=total,
                        processed=processed,
                        current_item=current_nim,
                        succeeded=sent,
                        skipped=len(skipped_no_email),
                        failed=len(failed),
                        skipped_items=skipped_no_email,
                        failed_items=failed,
                    )

                res = send_seminar_certificates_batch(
                    seminar_obj,
                    only_unsent=True,
                    progress_callback=_on_progress,
                    should_cancel=lambda: is_job_cancelled(job_id),
                )
                status = 'cancelled' if res.get('cancelled') else 'done'
                if status == 'cancelled':
                    summary = (
                        f"Dihentikan: {res.get('sent', 0)} terkirim, "
                        f"{len(res.get('skipped_no_email', []))} dilewati (tanpa email), "
                        f"{len(res.get('failed', []))} gagal."
                    )
                elif res.get('total', 0) == 0 and res.get('already_sent'):
                    summary = f'Semua peserta hadir ({res["already_sent"]}) sudah dikirimi e-sertifikat sebelumnya.'
                elif res.get('total', 0) == 0:
                    summary = f'Belum ada peserta hadir yang menunggu pengiriman pada "{seminar_obj.title}".'
                else:
                    summary = (
                        f"Selesai: {res.get('sent', 0)} terkirim, "
                        f"{len(res.get('skipped_no_email', []))} dilewati (tanpa email), "
                        f"{len(res.get('failed', []))} gagal."
                    )
                update_job(
                    job_id,
                    status=status,
                    current_item='',
                    message=summary,
                    skipped_items=res.get('skipped_no_email', []),
                    failed_items=res.get('failed', []),
                )

            launch_job_thread(job_id, _run)
            return JsonResponse({'success': True, 'job_id': job_id})

        result = send_seminar_certificates_batch(obj, only_unsent=True)

        if result['no_template']:
            self.message_user(
                request,
                f'Template e-sertifikat untuk "{obj.title}" belum diunggah.',
                level=messages.WARNING,
            )
            return redirect('admin:leaderboard_seminar_changelist')

        if result['sent']:
            self.message_user(
                request,
                f'Berhasil mengirim {result["sent"]} e-sertifikat untuk "{obj.title}" melalui email Koha.',
                level=messages.SUCCESS,
            )
        elif result['already_sent'] and not result['skipped_no_email'] and not result['failed']:
            self.message_user(
                request,
                f'Semua peserta hadir ({result["already_sent"]}) pada "{obj.title}" sudah dikirimi e-sertifikat sebelumnya.',
                level=messages.INFO,
            )
        elif not result['skipped_no_email'] and not result['failed']:
            self.message_user(
                request,
                f'Belum ada peserta berstatus Hadir pada "{obj.title}".',
                level=messages.INFO,
            )

        if result['skipped_no_email']:
            nims = ', '.join(result['skipped_no_email'][:10])
            suffix = ' ...' if len(result['skipped_no_email']) > 10 else ''
            self.message_user(
                request,
                f'{len(result["skipped_no_email"])} peserta dilewati karena email tidak ditemukan di Koha: {nims}{suffix}',
                level=messages.WARNING,
            )
        if result['failed']:
            nims = ', '.join(result['failed'][:10])
            self.message_user(
                request,
                f'{len(result["failed"])} pengiriman email gagal (cek log SMTP): {nims}',
                level=messages.ERROR,
            )
        return redirect('admin:leaderboard_seminar_changelist')

    def response_add(self, request, obj, post_url_continue=None):
        self.message_user(
            request,
            f'Kode klaim kehadiran "{obj.title}" dibuat otomatis: {obj.claim_code}',
            level=messages.INFO,
        )
        return super().response_add(request, obj, post_url_continue)

    @display(description='Kategori')
    def category_badge(self, obj):
        return format_html(
            '<span class="text-xs font-semibold text-base-800 dark:text-base-100 whitespace-nowrap">{}</span>',
            obj.get_category_display()
        )

    @display(description='Format')
    def mode_badge(self, obj):
        mode_labels = {
            'offline': 'Tatap Muka',
            'online': 'Daring',
            'hybrid': 'Hybrid',
        }
        label = mode_labels.get(obj.event_mode, obj.get_event_mode_display())
        return format_html(
            '<span class="text-xs font-medium text-base-500 dark:text-base-400 whitespace-nowrap">{}</span>',
            label
        )

    @display(description='Kode Klaim', ordering='claim_code')
    def claim_code_badge(self, obj):
        proj_url = reverse('admin:seminar_projector', args=[obj.id])
        return format_html(
            '<div class="adm-action-row">'
            '<span class="adm-chip">{}</span>'
            '<a href="{}" target="_blank" title="Buka Layar Proyektor QR &amp; Kode Klaim" '
            'class="adm-btn adm-btn--sm adm-btn--neutral" style="width:26px; height:26px; padding:0;">'
            '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
            '<rect x="3" y="3" width="7" height="7"></rect><rect x="14" y="3" width="7" height="7"></rect>'
            '<rect x="3" y="14" width="7" height="7"></rect><path d="M14 14h3v3h-3z"></path><path d="M17 17h4v4h-4z"></path></svg>'
            '</a></div>',
            obj.claim_code,
            proj_url,
        )

    @display(description='Preview Poster Saat Ini')
    def image_preview(self, obj):
        if obj and obj.image:
            return format_html(
                '<div id="seminar-poster-preview-wrap">'
                '<img id="seminar-poster-preview-img" src="{}" alt="Preview Poster Seminar" '
                'style="max-width:320px; max-height:180px; object-fit:cover; border-radius:8px; border:1px solid #cbd5e1;" />'
                '</div>',
                obj.image.url,
            )
        return mark_safe(
            '<div id="seminar-poster-preview-wrap">'
            '<img id="seminar-poster-preview-img" src="" alt="Preview Poster Seminar" '
            'style="display:none; max-width:320px; max-height:180px; object-fit:cover; border-radius:8px; border:1px solid #cbd5e1;" />'
            '<span id="seminar-poster-preview-empty" class="text-xs text-base-500 dark:text-base-400">Belum ada poster diunggah.</span>'
            '</div>'
        )

    @display(description='Visual Designer & Live Preview Template')
    def cert_template_preview(self, obj):
        has_cert_file = bool(
            obj and obj.cert_template and obj.cert_template.storage.exists(obj.cert_template.name)
        )
        img_url = obj.cert_template.url if has_cert_file else ''
        missing_cert_file = bool(obj and obj.cert_template and not has_cert_file)
        html = render_to_string('leaderboard/admin/cert_designer.html', {
            'obj': obj,
            'img_url': img_url,
            'missing_cert_file': missing_cert_file,
        })
        return mark_safe(html)

    @display(description='Status Kode')
    def code_status(self, obj):
        url_toggle = reverse('admin:toggle_seminar_claim_code', args=[obj.id])
        return _render_status_switch(
            url_toggle,
            obj.claim_code_active,
            'Aktif - klik untuk nonaktifkan',
            'Nonaktif - klik untuk aktifkan',
            f'{"Nonaktifkan" if obj.claim_code_active else "Aktifkan"} kode klaim {obj.title}',
        )

    @display(description='Peserta & Kehadiran')
    def peserta_stats(self, obj):
        total = getattr(obj, '_reg_total', None)
        if total is None:
            total = obj.registrations.count()
        hadir = getattr(obj, '_att_total', None)
        if hadir is None:
            hadir = obj.registrations.filter(status='attended').count()
        quota_label = f' / {obj.max_participants}' if obj.max_participants else ''
        if total == 0 and hadir == 0:
            if obj.max_participants:
                return format_html('<span style="color:#6b7280; font-size:11px;">0 / {} Kuota</span>', obj.max_participants)
            return format_html('<span style="color:#9ca3af; font-size:11px;">Belum ada peserta</span>')
        return format_html(
            '<div style="font-size:12px; font-weight:600; line-height:1.4;">'
            '<span style="color:#3b82f6;">{}{} Terdaftar</span><br>'
            '<span style="color:#10b981;">{} Hadir</span>'
            '</div>',
            total, quota_label, hadir
        )

    @display(description='Aksi Cepat')
    def quick_actions(self, obj):
        url_peserta = reverse('admin:leaderboard_seminarregistration_changelist') + f'?seminar__id__exact={obj.id}'
        url_register = reverse('admin:leaderboard_seminarupload_add') + f'?seminar={obj.id}&target_status=registered'
        url_upload = reverse('admin:leaderboard_seminarupload_add') + f'?seminar={obj.id}&target_status=attended'
        url_send_cert = reverse('admin:send_seminar_certificates', args=[obj.id])
        url_export = reverse('admin:export_seminar_registrations', args=[obj.id])

        attended_count = getattr(obj, '_att_total', None)
        unsent_count = getattr(obj, '_unsent_cert_total', None)
        if attended_count is None or unsent_count is None:
            attended_qs = obj.registrations.filter(status='attended')
            attended_count = attended_qs.count()
            unsent_count = attended_qs.filter(certificate_sent_at__isnull=True).count()

        if not obj.cert_template:
            cert_action_html = format_html(
                '<span title="Unggah template e-sertifikat di halaman edit untuk mengaktifkan pengiriman" '
                'class="adm-btn adm-btn--sm adm-btn--muted" style="cursor:default;">'
                'Tanpa Template</span>'
            )
        elif unsent_count > 0:
            cert_action_html = format_html(
                '<button type="button" data-confirm-href="{}" data-confirm-method="POST" data-confirm-title="Kirim E-Sertifikat Seminar" '
                'data-confirm-message="Kirim e-sertifikat PDF via email aktif (Koha / manual) ke {} peserta hadir yang belum dikirimi pada acara \'{}\'?" '
                'data-confirm-variant="primary" data-confirm-cta="Kirim Sekarang" data-async-job="1" '
                'class="adm-btn adm-btn--sm adm-btn--emerald">'
                '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"></line><polygon points="22 2 15 22 11 13 2 9 22 2"></polygon></svg>'
                'Kirim Sertifikat ({})</button>',
                url_send_cert, unsent_count, obj.title, unsent_count
            )
        elif attended_count > 0:
            cert_action_html = format_html(
                '<span title="Seluruh peserta hadir sudah dikirimi sertifikat" '
                'class="adm-btn adm-btn--sm adm-btn--emerald-soft" style="cursor:default;">'
                'Terkirim ({})</span>',
                attended_count
            )
        else:
            cert_action_html = format_html(
                '<button type="button" data-confirm-href="{}" data-confirm-method="POST" data-confirm-title="Kirim E-Sertifikat Seminar" '
                'data-confirm-message="Belum ada peserta berstatus Hadir pada acara \'{}\'. Tetap periksa pengiriman?" '
                'data-confirm-variant="primary" data-confirm-cta="Periksa Sekarang" data-async-job="1" '
                'class="adm-btn adm-btn--sm adm-btn--muted">'
                'Kirim Sertifikat</button>',
                url_send_cert, obj.title
            )

        return format_html(
            '<div class="adm-action-stack">'
            '<div class="adm-action-row">'
            '<a href="{}" class="adm-btn adm-btn--sm adm-btn--neutral">'
            '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path><circle cx="9" cy="7" r="4"></circle><path d="M23 21v-2a4 4 0 0 0-3-3.87"></path><path d="M16 3.13a4 4 0 0 1 0 7.75"></path></svg>'
            'Peserta</a>'
            '<a href="{}" class="adm-btn adm-btn--sm adm-btn--soft">'
            '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path><circle cx="8.5" cy="7" r="4"></circle><line x1="20" y1="8" x2="20" y2="14"></line><line x1="23" y1="11" x2="17" y2="11"></line></svg>'
            'Daftar</a>'
            '<a href="{}" class="adm-btn adm-btn--sm adm-btn--navy">'
            '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="17 8 12 3 7 8"></polyline><line x1="12" y1="3" x2="12" y2="15"></line></svg>'
            'Presensi</a>'
            '</div>'
            '<div class="adm-action-row">'
            '<a href="{}" title="Unduh rekap peserta & kehadiran dalam format Excel (.xlsx)" class="adm-btn adm-btn--sm adm-btn--emerald-soft">'
            '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><polyline points="14 2 14 8 20 8"></polyline><line x1="8" y1="13" x2="16" y2="13"></line><line x1="8" y1="17" x2="16" y2="17"></line></svg>'
            'Excel</a>'
            '{}'
            '</div>'
            '</div>',
            url_peserta, url_register, url_upload, url_export, cert_action_html
        )

    @admin.action(description="Aktifkan Klaim Kode Kehadiran", permissions=["change"])
    def activate_claim_code(self, request, queryset):
        updated = queryset.update(claim_code_active=True)
        self.message_user(request, f"{updated} seminar berhasil diaktifkan klaim kodenya.")

    @admin.action(description="Nonaktifkan Klaim Kode Kehadiran", permissions=["change"])
    def deactivate_claim_code(self, request, queryset):
        updated = queryset.update(claim_code_active=False)
        self.message_user(request, f"{updated} seminar berhasil dinonaktifkan klaim kodenya.")

    @admin.action(description="Acak Ulang Kode Klaim", permissions=["change"])
    def regenerate_claim_code(self, request, queryset):
        updated = 0
        for seminar in queryset:
            seminar.claim_code = generate_unique_seminar_claim_code()
            seminar.save(update_fields=['claim_code'])
            updated += 1
        self.message_user(request, f"Kode klaim untuk {updated} seminar berhasil diacak ulang.", level=messages.SUCCESS)

    @action(
        description="Acak Ulang Kode Klaim",
        url_path="regenerate-claim-code",
        icon="refresh",
        permissions=["change"],
    )
    def regenerate_claim_code_detail(self, request, object_id):
        seminar = get_object_or_404(Seminar, pk=object_id)
        seminar.claim_code = generate_unique_seminar_claim_code()
        seminar.save(update_fields=['claim_code'])
        self.message_user(
            request,
            f'Kode klaim untuk "{seminar.title}" diperbarui menjadi {seminar.claim_code}.',
            level=messages.SUCCESS,
        )
        return redirect(reverse('admin:leaderboard_seminar_change', args=[seminar.pk]))

    @action(
        description="Layar Proyektor QR",
        url_path="projector-action",
        icon="qr_code_2",
        permissions=["view"],
    )
    def open_projector_detail(self, request, object_id):
        return redirect(reverse('admin:seminar_projector', args=[object_id]))

    @action(
        description="Kirim Pengingat",
        url_path="broadcast-action",
        icon="campaign",
        permissions=["change"],
    )
    def broadcast_reminder_detail(self, request, object_id):
        return redirect(reverse('admin:seminar_broadcast', args=[object_id]))


class SeminarRegistrationChangeList(ChangeList):
    """Batch-resolves Koha borrower full names and primary emails for displayed rows."""

    def get_results(self, request):
        super().get_results(request)
        _attach_member_contacts(self.result_list, 'member_id')


class SeminarRegistrationAdminForm(forms.ModelForm):
    class Meta:
        model = SeminarRegistration
        fields = '__all__'

    def clean_member_id(self):
        return (self.cleaned_data.get('member_id') or '').strip().upper()

    def clean_certificate_number(self):
        return (self.cleaned_data.get('certificate_number') or '').strip() or None


@admin.register(SeminarRegistration)
class SeminarRegistrationAdmin(ModelAdmin):
    form = SeminarRegistrationAdminForm
    list_display = ('peserta_compact', 'seminar_display', 'email_display', 'waktu_daftar_hadir', 'status_badge', 'certificate_number', 'sertifikat_ringkas')
    list_display_links = ('peserta_compact',)
    list_editable = ('certificate_number',)
    list_filter = ('status', 'seminar', 'email_manual')
    list_select_related = ('seminar',)
    ordering = ('-seminar__date', '-seminar_id', '-registered_at')
    list_before_template = "admin/leaderboard/seminarregistration_event_tabs.html"
    search_fields = ('member_id', 'email', 'seminar__title', 'certificate_number')
    readonly_fields = ('koha_name_info', 'koha_email_info', 'registered_at', 'certificate_sent_at')
    actions = ['mark_as_attended', 'generate_certificates_action', 'send_certificates_action', 'export_registrations_excel_action']
    actions_detail = ['send_single_certificate_detail']
    fieldsets = (
        ('Data Peserta & Email Sertifikat', {
            'fields': ('seminar', 'member_id', 'koha_name_info', 'koha_email_info', 'email', 'email_manual', 'status'),
            'description': 'Jika email Koha tidak aktif / bounce, isi kolom Email di bawah lalu simpan (Mode Manual aktif otomatis). Kosongkan Email untuk kembali memakai email utama Koha.',
        }),
        ('E-Sertifikat & Waktu', {
            'fields': ('certificate_number', 'certificate_pdf', 'attended_at', 'registered_at', 'certificate_sent_at'),
        }),
    )

    def get_changelist(self, request, **kwargs):
        return SeminarRegistrationChangeList

    def changelist_view(self, request, extra_context=None):
        extra = dict(extra_context or {})
        active_sem_id = (request.GET.get('seminar__id__exact') or '').strip()

        seminars_qs = Seminar.objects.annotate(
            reg_total=Count('registrations'),
            attended_total=Count('registrations', filter=Q(registrations__status='attended')),
        ).order_by('-date')

        base_params = request.GET.copy()
        base_params.pop('p', None)

        all_params = base_params.copy()
        all_params.pop('seminar__id__exact', None)
        all_q = all_params.urlencode()
        all_url = f"?{all_q}" if all_q else "?"

        tabs = []
        total_count = 0
        for sem in seminars_qs:
            if sem.reg_total == 0 and active_sem_id != str(sem.id):
                continue
            total_count += sem.reg_total
            sem_params = base_params.copy()
            sem_params['seminar__id__exact'] = str(sem.id)
            tabs.append({
                'id': sem.id,
                'title': sem.title,
                'date_label': timezone.localtime(sem.date).strftime('%d %b %Y') if sem.date else '',
                'reg_total': sem.reg_total,
                'attended_total': sem.attended_total,
                'url': f"?{sem_params.urlencode()}",
                'is_active': active_sem_id == str(sem.id),
            })

        extra.update({
            'seminar_event_tabs': tabs,
            'seminar_tabs_all_url': all_url,
            'seminar_tabs_total_count': total_count,
            'active_seminar_filter_id': active_sem_id,
            'group_rows_by_seminar': not active_sem_id and not request.GET.get('o'),
        })
        return super().changelist_view(request, extra_context=extra)

    def get_list_display(self, request):
        active_sem_id = (request.GET.get('seminar__id__exact') or '').strip()
        if active_sem_id:
            return ('peserta_compact', 'email_display', 'waktu_daftar_hadir', 'status_badge', 'certificate_number', 'sertifikat_ringkas')
        return self.list_display

    @display(description='Peserta', ordering='member_id')
    def peserta_compact(self, obj):
        name = _format_resolved_member_name(obj, obj.member_id, fallback='Tidak Ditemukan di Koha')
        return format_html(
            '<div class="sr-peserta-cell" title="{} ({})">'
            '<div class="sr-peserta-name">{}</div>'
            '<div class="sr-peserta-nim">{}</div>'
            '</div>',
            name, obj.member_id, name, obj.member_id,
        )

    @display(description='Seminar', ordering='seminar__date')
    def seminar_display(self, obj):
        sem = obj.seminar
        date_str = timezone.localtime(sem.date).strftime('%d %b %Y') if sem.date else ''
        filter_url = f"?seminar__id__exact={sem.id}"
        return format_html(
            '<span class="sr-seminar-cell sr-seminar-chip" data-seminar-id="{}" data-seminar-title="{}" data-seminar-date="{}" data-filter-url="{}" title="{} ({})">{}</span>',
            sem.id, sem.title, date_str, filter_url, sem.title, date_str, sem.title,
        )

    def save_model(self, request, obj, form, change):
        obj.member_id = (obj.member_id or '').strip().upper()
        cleaned_email = (obj.email or '').strip().lower()
        obj.email = cleaned_email
        obj.certificate_number = (obj.certificate_number or '').strip() or None
        if not cleaned_email:
            obj.email_manual = False
        elif 'email' in form.changed_data and 'email_manual' not in form.changed_data:
            obj.email_manual = True
        cert_num_changed = change and 'certificate_number' in getattr(form, 'changed_data', ())
        super().save_model(request, obj, form, change)
        if cert_num_changed and obj.status == 'attended' and obj.seminar.cert_template:
            try:
                from leaderboard.cert_utils import generate_certificate_pdf
                generate_certificate_pdf(obj)
            except Exception as exc:
                logging.getLogger(__name__).warning(
                    "Auto-regenerate PDF failed for registration %s: %s", obj.pk, exc
                )
                self.message_user(
                    request,
                    f"Nomor sertifikat {obj.member_id} tersimpan, namun regenerate PDF gagal ({exc}).",
                    level=messages.WARNING,
                )

    @display(description='Nama Koha')
    def koha_name_info(self, obj):
        if not obj.pk:
            return '-'
        return self.get_member_name(obj)

    @display(description='Email Utama Koha')
    def koha_email_info(self, obj):
        if not obj.pk:
            return '-'
        from leaderboard.cert_utils import resolve_koha_borrower_contact
        _, koha_email = resolve_koha_borrower_contact(obj.member_id)
        return koha_email or 'Belum ada email di Koha'

    @display(description='Email', ordering='email')
    def email_display(self, obj):
        edit_url = reverse('admin:leaderboard_seminarregistration_change', args=[obj.pk]) + '#id_email'
        key = str(obj.member_id or '').strip().lower()
        raw_email = (obj.email or '').strip()
        resolved_email = getattr(obj, '_resolved_email', None)

        if obj.email_manual and raw_email:
            shown = raw_email
            source_badge = '<span class="adm-pill adm-pill--manual">Manual</span>'
        elif resolved_email:
            shown = resolved_email
            source_badge = '<span class="adm-pill adm-pill--koha">Koha</span>'
        elif raw_email and raw_email.lower() != f"{key}@student.ums.ac.id":
            shown = raw_email
            source_badge = ''
        else:
            shown = '-'
            source_badge = ''

        edit_btn = format_html(
            '<a href="{}" title="Edit / ganti email peserta ini" '
            'class="adm-btn adm-btn--sm adm-btn--neutral" style="padding:1px 6px; font-size:10.5px; border-radius:5px;">Edit</a>',
            edit_url,
        )
        return format_html(
            '<div style="display:inline-flex; align-items:center; gap:5px; flex-wrap:nowrap; max-width:265px;">'
            '<span style="overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:12px;" title="{}">{}</span>{}{}</div>',
            shown,
            shown,
            mark_safe(source_badge) if source_badge else '',
            edit_btn,
        )

    @display(description='Email Sertifikat')
    def email_sent_status(self, obj):
        if obj.certificate_sent_at:
            return format_html(
                '<span class="text-xs font-semibold text-emerald-700 dark:text-emerald-400 whitespace-nowrap">Terkirim ({})</span>',
                timezone.localtime(obj.certificate_sent_at).strftime('%d/%m %H:%M'),
            )
        return format_html('<span class="text-xs text-base-500 dark:text-base-400">Belum Dikirim</span>')

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        formfield = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name == 'certificate_number' and formfield:
            existing_style = formfield.widget.attrs.get('style', '')
            formfield.widget.attrs['style'] = f'{existing_style} width: 155px; min-width: 140px; padding: 4px 8px; font-size: 12px; line-height: 1.3;'.strip()
            formfield.widget.attrs.setdefault('placeholder', 'Nomor sertifikat')
        return formfield

    @display(description='Waktu (Daftar / Hadir)', ordering='registered_at')
    def waktu_daftar_hadir(self, obj):
        reg_str = timezone.localtime(obj.registered_at).strftime('%d/%m/%y %H:%M') if obj.registered_at else '-'
        att_str = timezone.localtime(obj.attended_at).strftime('%d/%m/%y %H:%M') if obj.attended_at else '-'
        return format_html(
            '<div style="font-size:11px; line-height:1.35; white-space:nowrap;" title="Daftar: {} | Hadir: {}">'
            '<div><span style="color:#6b7280;">D:</span> {}</div>'
            '<div><span style="color:#059669; font-weight:600;">H:</span> {}</div>'
            '</div>',
            reg_str,
            att_str,
            reg_str,
            att_str,
        )

    @display(description='Status', label=True)
    def status_badge(self, obj):
        return "Hadir" if obj.status == 'attended' else "Terdaftar"

    @display(description='Sertifikat & Email')
    def sertifikat_ringkas(self, obj):
        if obj.certificate_pdf:
            pdf_html = format_html(
                '<a href="{}" target="_blank" class="adm-btn adm-btn--sm adm-btn--emerald" style="padding:2px 7px; font-size:10.5px; border-radius:5px;">'
                '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>PDF</a>',
                obj.certificate_pdf.url,
            )
        elif obj.status == 'attended' and obj.seminar.cert_template:
            pdf_html = format_html('<span class="adm-pill adm-pill--amber">Belum PDF</span>')
        else:
            pdf_html = format_html('<span class="text-xs text-base-400">-</span>')

        if obj.certificate_sent_at:
            mail_html = format_html(
                '<span class="text-[11px] font-semibold text-emerald-700 dark:text-emerald-400 whitespace-nowrap">Terkirim {}</span>',
                timezone.localtime(obj.certificate_sent_at).strftime('%d/%m %H:%M'),
            )
        elif obj.status == 'attended':
            mail_html = format_html('<span class="text-[11px] text-base-500 dark:text-base-400 whitespace-nowrap">Belum dikirim</span>')
        else:
            mail_html = ''

        return format_html(
            '<div style="display:inline-flex; flex-direction:column; align-items:flex-start; gap:2px; line-height:1.25;">{}{}</div>',
            pdf_html,
            mail_html,
        )

    @display(description='Sertifikat PDF')
    def certificate_download(self, obj):
        if obj.certificate_pdf:
            return format_html(
                '<a href="{}" target="_blank" style="display:inline-flex; align-items:center; gap:5px; background:#10b981; color:#fff; padding:3px 8px; border-radius:4px; text-decoration:none; font-size:11px; font-weight:700;">'
                '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>Unduh PDF</a>',
                obj.certificate_pdf.url
            )
        if obj.status == 'attended' and obj.seminar.cert_template:
            return format_html('<span style="color:#f59e0b; font-size:11px;">Belum Di-generate</span>')
        return "-"

    @display(description='Nama Anggota')
    def get_member_name(self, obj):
        return _format_resolved_member_name(obj, obj.member_id, fallback='Tidak Ditemukan di Koha')

    @admin.action(description="Tandai peserta terpilih sebagai Hadir (tanpa kirim email otomatis)", permissions=["change"])
    def mark_as_attended(self, request, queryset):
        from leaderboard.cert_utils import generate_certificate_pdf

        count = 0
        pdf_errors = []
        for reg in queryset.select_related('seminar').filter(status='registered'):
            with transaction.atomic():
                reg.status = 'attended'
                reg.attended_at = timezone.now()
                reg.save(update_fields=['status', 'attended_at'])

                if reg.seminar.points_attend > 0:
                    PointTransaction.objects.create(
                        cardnumber=reg.member_id.strip().upper(),
                        amount=reg.seminar.points_attend,
                        transaction_type='seminar',
                        description=f"Kehadiran Seminar (Admin): {reg.seminar.title}",
                        occurred_at=reg.seminar.date or timezone.now(),
                    )

            if reg.seminar.cert_template:
                try:
                    generate_certificate_pdf(reg)
                except Exception:
                    pdf_errors.append(reg.member_id)

            count += 1

        if count:
            cache.clear()
        self.message_user(request, f"{count} peserta ditandai Hadir (email sertifikat tidak dikirim otomatis).")
        if pdf_errors:
            self.message_user(
                request,
                f"Gagal generate PDF untuk {len(pdf_errors)} peserta: {', '.join(pdf_errors[:10])}",
                level=messages.WARNING,
            )

    @admin.action(description="Generate / Regenerate Ulang Sertifikat PDF Peserta", permissions=["change"])
    def generate_certificates_action(self, request, queryset):
        from leaderboard.cert_utils import generate_certificate_pdf

        if _is_ajax_request(request):
            target_rows = [
                (reg.pk, reg.member_id)
                for reg in queryset.filter(status='attended').select_related('seminar')
                if reg.seminar.cert_template
            ]
            total = len(target_rows)
            job_id = create_job(
                title='Generate Sertifikat PDF Peserta',
                total=total,
                owner_id=request.user.pk,
                redirect_url=request.get_full_path(),
            )

            def _run():
                regs_by_pk = {
                    r.pk: r
                    for r in SeminarRegistration.objects.select_related('seminar').filter(
                        pk__in=[pk for pk, _ in target_rows]
                    )
                }
                succeeded = 0
                failed_items = []
                cancelled = False
                for idx, (reg_pk, member_id) in enumerate(target_rows, 1):
                    if is_job_cancelled(job_id):
                        cancelled = True
                        break
                    reg = regs_by_pk.get(reg_pk)
                    if reg and reg.seminar.cert_template:
                        try:
                            generate_certificate_pdf(reg)
                            succeeded += 1
                        except Exception:
                            failed_items.append(member_id)
                    update_job(
                        job_id,
                        processed=idx,
                        current_item=member_id,
                        succeeded=succeeded,
                        failed=len(failed_items),
                        failed_items=failed_items,
                    )
                status = 'cancelled' if cancelled else 'done'
                if total == 0:
                    msg = 'Tidak ada peserta berstatus Hadir dengan template sertifikat pada pilihan ini.'
                else:
                    prefix = 'Dihentikan' if cancelled else 'Selesai'
                    msg = f'{prefix}: {succeeded} sertifikat PDF di-generate, {len(failed_items)} gagal.'
                update_job(job_id, status=status, current_item='', message=msg, failed_items=failed_items)

            launch_job_thread(job_id, _run)
            return JsonResponse({'success': True, 'job_id': job_id})

        generated = 0
        for reg in queryset.filter(status='attended'):
            if reg.seminar.cert_template:
                generate_certificate_pdf(reg)
                generated += 1
        self.message_user(request, f"{generated} sertifikat PDF berhasil di-generate ulang.")

    @action(
        description="Kirim / Kirim Ulang E-Sertifikat",
        url_path="send-certificate",
        icon="send",
        permissions=["change"],
    )
    def send_single_certificate_detail(self, request, object_id):
        from leaderboard.cert_utils import send_certificate_email, _resolve_participant_contact

        reg = get_object_or_404(SeminarRegistration, pk=object_id)
        change_url = reverse('admin:leaderboard_seminarregistration_change', args=[reg.pk])
        if reg.status != 'attended':
            self.message_user(request, "Peserta belum berstatus Hadir.", level=messages.WARNING)
            return redirect(change_url)
        if not reg.seminar.cert_template:
            self.message_user(request, "Seminar ini belum memiliki template E-Sertifikat.", level=messages.WARNING)
            return redirect(change_url)

        name, target_email = _resolve_participant_contact(reg)
        if not target_email:
            self.message_user(request, "Email belum tersedia di Koha maupun kolom Email manual.", level=messages.WARNING)
            return redirect(change_url)

        if send_certificate_email(reg, member_name=name, target_email=target_email):
            self.message_user(request, f"E-Sertifikat berhasil dikirim ke {target_email}.", level=messages.SUCCESS)
        else:
            self.message_user(request, f"Gagal mengirim email ke {target_email}.", level=messages.ERROR)
        return redirect(change_url)

    @admin.action(description="Export Excel (.xlsx) Peserta Terpilih", permissions=["view"])
    def export_registrations_excel_action(self, request, queryset):
        from leaderboard.exports import export_seminar_registrations_excel

        return export_seminar_registrations_excel(
            queryset.order_by('-seminar__date', '-seminar_id', '-registered_at'),
            filename_label='Peserta_Terpilih',
        )

    @admin.action(description="Kirim / Kirim Ulang Email E-Sertifikat (Email Aktif/Koha)", permissions=["change"])
    def send_certificates_action(self, request, queryset):
        from leaderboard.cert_utils import send_certificate_email, _resolve_participant_contact

        if _is_ajax_request(request):
            target_rows = [
                (reg.pk, reg.member_id)
                for reg in queryset.filter(status='attended').select_related('seminar')
                if reg.seminar.cert_template
            ]
            total = len(target_rows)
            job_id = create_job(
                title='Kirim E-Sertifikat Peserta Terpilih',
                total=total,
                owner_id=request.user.pk,
                redirect_url=request.get_full_path(),
            )

            def _run():
                from django.core.mail import get_connection
                regs_by_pk = {
                    r.pk: r
                    for r in SeminarRegistration.objects.select_related('seminar').filter(
                        pk__in=[pk for pk, _ in target_rows]
                    )
                }
                sent = 0
                skipped_items = []
                failed_items = []
                cancelled = False
                mail_conn = None
                try:
                    if target_rows:
                        try:
                            mail_conn = get_connection(fail_silently=False)
                            mail_conn.open()
                        except Exception:
                            mail_conn = None

                    for idx, (reg_pk, member_id) in enumerate(target_rows, 1):
                        if is_job_cancelled(job_id):
                            cancelled = True
                            break
                        reg = regs_by_pk.get(reg_pk)
                        if reg and reg.seminar.cert_template:
                            resolved_name, email = _resolve_participant_contact(reg)
                            if not email:
                                skipped_items.append(reg.member_id)
                            elif send_certificate_email(reg, member_name=resolved_name, target_email=email, connection=mail_conn):
                                sent += 1
                            else:
                                failed_items.append(reg.member_id)
                        update_job(
                            job_id,
                            processed=idx,
                            current_item=member_id,
                            succeeded=sent,
                            skipped=len(skipped_items),
                            failed=len(failed_items),
                            skipped_items=skipped_items,
                            failed_items=failed_items,
                        )
                finally:
                    if mail_conn is not None:
                        try:
                            mail_conn.close()
                        except Exception:
                            pass

                status = 'cancelled' if cancelled else 'done'
                if total == 0:
                    msg = 'Tidak ada peserta berstatus Hadir dengan template sertifikat pada pilihan ini.'
                else:
                    prefix = 'Dihentikan' if cancelled else 'Selesai'
                    msg = (
                        f'{prefix}: {sent} terkirim, {len(skipped_items)} dilewati (tanpa email), '
                        f'{len(failed_items)} gagal.'
                    )
                update_job(
                    job_id,
                    status=status,
                    current_item='',
                    message=msg,
                    skipped_items=skipped_items,
                    failed_items=failed_items,
                )

            launch_job_thread(job_id, _run)
            return JsonResponse({'success': True, 'job_id': job_id})

        from django.core.mail import get_connection
        sent = 0
        skipped = []
        failed = []
        mail_conn = None
        eligible_regs = [
            reg for reg in queryset.select_related('seminar').filter(status='attended')
            if reg.seminar.cert_template
        ]
        try:
            if eligible_regs:
                try:
                    mail_conn = get_connection(fail_silently=False)
                    mail_conn.open()
                except Exception:
                    mail_conn = None

            for reg in eligible_regs:
                resolved_name, email = _resolve_participant_contact(reg)
                if not email:
                    skipped.append(reg.member_id)
                    continue
                if send_certificate_email(reg, member_name=resolved_name, target_email=email, connection=mail_conn):
                    sent += 1
                else:
                    failed.append(reg.member_id)
        finally:
            if mail_conn is not None:
                try:
                    mail_conn.close()
                except Exception:
                    pass

        if sent:
            self.message_user(request, f"Berhasil mengirim {sent} email e-sertifikat.", level=messages.SUCCESS)
        elif not skipped and not failed:
            self.message_user(request, "Tidak ada peserta berstatus Hadir dengan template sertifikat pada pilihan ini.", level=messages.INFO)
        if skipped:
            self.message_user(
                request,
                f"{len(skipped)} peserta dilewati karena tidak ada email di Koha/manual: {', '.join(skipped[:10])}",
                level=messages.WARNING,
            )
        if failed:
            self.message_user(
                request,
                f"{len(failed)} pengiriman email gagal: {', '.join(failed[:10])}",
                level=messages.ERROR,
            )

from .models import APIKey

@admin.register(APIKey)
class APIKeyAdmin(ModelAdmin):
    list_display = ['name', 'key_badge', 'is_active', 'created_at', 'last_used']
    list_filter = ['is_active']
    search_fields = ['name', 'key']

    @display(description='Kunci API')
    def key_badge(self, obj):
        return format_html('<code class="adm-chip">{}</code>', obj.key)


if admin.site.is_registered(User):
    admin.site.unregister(User)
if admin.site.is_registered(Group):
    admin.site.unregister(Group)


@admin.register(User)
class UserAdmin(BaseUserAdmin, ModelAdmin):
    form = UserChangeForm
    add_form = UserCreationForm
    change_password_form = AdminPasswordChangeForm
    list_display = ['username', 'full_name_display', 'email', 'role_badge', 'groups_badge', 'is_active', 'last_login']
    list_filter = ['is_superuser', 'is_staff', 'is_active', 'groups']
    search_fields = ['username', 'first_name', 'last_name', 'email']
    ordering = ['-is_superuser', '-is_staff', 'username']
    fieldsets = (
        (None, {'fields': ('username', 'password')}),
        ('Informasi Pribadi', {'fields': ('first_name', 'last_name', 'email')}),
        ('Hak Akses & Grup RBAC', {'fields': ('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions')}),
        ('Riwayat Waktu', {'fields': ('last_login', 'date_joined')}),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('groups')

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.pk == request.user.pk:
            return False
        return super().has_delete_permission(request, obj)

    @display(description='Nama Lengkap')
    def full_name_display(self, obj):
        full = obj.get_full_name().strip()
        return full or '-'

    @display(description='Peran')
    def role_badge(self, obj):
        if obj.is_superuser:
            return mark_safe('<span class="adm-pill adm-pill--koha">Superadmin</span>')
        if obj.is_staff:
            return mark_safe('<span class="adm-pill adm-pill--emerald">Admin</span>')
        return mark_safe('<span class="adm-pill adm-pill--manual">Pemustaka</span>')

    @display(description='Grup RBAC')
    def groups_badge(self, obj):
        names = [g.name for g in obj.groups.all()]
        if not names:
            return mark_safe('<span class="text-xs text-base-400">-</span>')
        chips = ''.join(format_html('<span class="adm-chip">{}</span>', name) for name in names)
        return mark_safe(f'<div class="adm-action-row">{chips}</div>')


@admin.register(Group)
class GroupAdmin(BaseGroupAdmin, ModelAdmin):
    list_display = ['name', 'member_count']
    search_fields = ['name']

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_member_count=Count('user', distinct=True))

    @display(description='Jumlah Pengguna', ordering='_member_count')
    def member_count(self, obj):
        return getattr(obj, '_member_count', obj.user_set.count())
