from django.shortcuts import render, get_object_or_404
from django.http import FileResponse, HttpResponse, HttpResponseForbidden, HttpResponseNotFound, JsonResponse
from django.core.cache import cache, caches
from django.conf import settings
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie, csrf_exempt
from django.views.static import serve as static_serve
from datetime import date, timedelta, datetime, timezone as dt_timezone
import hashlib
import json
import logging
import os
import posixpath
from .models import Member, Reward, PointPolicy, PointTransaction, RedemptionClaim, Seminar, SeminarRegistration, LeaderboardConfig, LevelTier
from .koha_utils import get_live_members, get_live_member_detail, get_live_faculties_stats, get_live_books_stats, get_live_daily_visits, get_patron_category, _find_cached_live_member
from .exports import export_excel_response, export_pdf_response
from django.db import connections
from django.db.models import Count, Q, Sum

logger = logging.getLogger(__name__)


def _parse_request_data(request):
    """Parse JSON object body or fall back to form POST QueryDict."""
    if not request.body:
        return request.POST
    content_type = (request.content_type or '').lower()
    if 'application/json' in content_type or request.body.lstrip()[:1] in (b'{', b'[', b'"'):
        try:
            parsed = json.loads(request.body)
        except Exception:
            return None
        return parsed if isinstance(parsed, dict) else None
    return request.POST


def _safe_str(val):
    return val.strip() if isinstance(val, str) else ''

def clamp_to_season(date_from, date_to):
    """Filter tanggal apa pun tidak boleh mundur melewati awal Musim berjalan: setelah reset, semua mulai dari nol."""
    season_start = LeaderboardConfig.get_active_reset_date()
    return max(date_from, season_start), date_to


def get_date_range(request):
    today = date.today()
    first = LeaderboardConfig.get_active_reset_date()
    try:
        date_from = date.fromisoformat(request.GET.get('date_from', first.isoformat()))
        date_to   = date.fromisoformat(request.GET.get('date_to',   today.isoformat()))
    except ValueError:
        date_from, date_to = first, today
    return clamp_to_season(date_from, date_to)

def api_admin_badges(request):
    if not request.user.is_staff:
        return JsonResponse({'success': False, 'message': 'Unauthorized'}, status=403)
    return JsonResponse({
        'success': True,
        'pending_claims': RedemptionClaim.objects.filter(status='pending').count(),
        'pending_registrations': SeminarRegistration.objects.filter(status='registered').count()
    })


def api_admin_job_status(request, job_id):
    if not request.user.is_authenticated or not request.user.is_staff:
        return JsonResponse({'success': False, 'error': 'Unauthorized'}, status=403)
    from .admin_jobs import get_job
    job = get_job(job_id)
    if not job:
        return JsonResponse({'success': False, 'error': 'Job tidak ditemukan atau sudah kedaluwarsa.'}, status=404)
    if job.get('owner_id') not in (None, request.user.pk) and not request.user.is_superuser:
        return JsonResponse({'success': False, 'error': 'Forbidden'}, status=403)
    return JsonResponse({'success': True, 'job': job})


def api_admin_job_cancel(request, job_id):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Method not allowed'}, status=405)
    if not request.user.is_authenticated or not request.user.is_staff:
        return JsonResponse({'success': False, 'error': 'Unauthorized'}, status=403)
    from .admin_jobs import cancel_job, get_job
    job = get_job(job_id)
    if not job:
        return JsonResponse({'success': False, 'error': 'Job tidak ditemukan.'}, status=404)
    if job.get('owner_id') not in (None, request.user.pk) and not request.user.is_superuser:
        return JsonResponse({'success': False, 'error': 'Forbidden'}, status=403)
    updated = cancel_job(job_id)
    return JsonResponse({'success': True, 'job': updated})


def _rate_store():
    try:
        return caches['admin_jobs']
    except Exception:
        return cache


def _get_client_ip(request):
    remote_addr = (request.META.get('REMOTE_ADDR') or '').strip() or '0.0.0.0'
    trusted_proxies = set(getattr(settings, 'TRUSTED_PROXY_IPS', ['127.0.0.1', '::1']))
    if remote_addr in trusted_proxies:
        xff = request.META.get('HTTP_X_FORWARDED_FOR', '')
        if xff:
            parts = [p.strip() for p in xff.split(',') if p.strip()]
            for candidate in reversed(parts):
                if candidate not in trusted_proxies:
                    return candidate
            if parts:
                return parts[0]
    return remote_addr


def _rate_key(scope, identifier):
    digest = hashlib.sha256(f"{scope}:{identifier}".encode('utf-8')).hexdigest()[:24]
    return f"rl_{scope}_{digest}"


def _is_rate_limited(scope, identifier, limit=5):
    return int(_rate_store().get(_rate_key(scope, identifier)) or 0) >= limit


def _record_rate_failure(scope, identifier, window_seconds=600):
    store = _rate_store()
    key = _rate_key(scope, identifier)
    count = int(store.get(key) or 0) + 1
    store.set(key, count, window_seconds)
    return count


def _clear_rate_limit(scope, identifier):
    _rate_store().delete(_rate_key(scope, identifier))


def health_check(request):
    """Lightweight readiness endpoint verifying DB connection and cache round-trip."""
    checks = {'status': 'ok', 'db': 'ok', 'cache': 'ok'}
    http_status = 200
    try:
        with connections['default'].cursor() as cursor:
            cursor.execute('SELECT 1')
            cursor.fetchone()
    except Exception:
        checks['db'] = 'error'
        checks['status'] = 'degraded'
        http_status = 503

    try:
        cache.set('_health_ping', '1', 10)
        if cache.get('_health_ping') != '1':
            raise RuntimeError('Cache read mismatch')
    except Exception:
        checks['cache'] = 'error'
        checks['status'] = 'degraded'
        http_status = 503

    return JsonResponse(checks, status=http_status)


def certificate_verify_page(request):
    """Public verification page checking seminar certificate authenticity by number."""
    query = (request.GET.get('nomor') or '').strip()
    reg = None
    recipient_name = ''
    if query:
        reg = (
            SeminarRegistration.objects.select_related('seminar')
            .filter(certificate_number__iexact=query, status='attended')
            .order_by('-attended_at')
            .first()
        )
        if reg:
            from .cert_utils import _resolve_participant_contact
            recipient_name, _ = _resolve_participant_contact(reg)
            recipient_name = recipient_name or reg.member_id

    return render(request, 'leaderboard/certificate_verify.html', {
        'query': query,
        'checked': bool(query),
        'registration': reg,
        'recipient_name': recipient_name,
    })


def api_seminar_calendar_ics(request, seminar_id):
    """Export a seminar event as an iCalendar (.ics) file."""
    from .cert_utils import build_seminar_ics_payload

    sem = get_object_or_404(Seminar, pk=seminar_id)
    payload = build_seminar_ics_payload(sem, portal_url=request.build_absolute_uri('/seminar/'))
    resp = HttpResponse(payload, content_type='text/calendar; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="seminar-{sem.id}.ics"'
    return resp

def cache_page_server_only(timeout):
    def decorator(view_func):
        def _wrapped(request, *args, **kwargs):
            skip_cache = request.GET.get('include_kiosk') == '1'
            key = "srv_cache_" + hashlib.md5(f"{request.path}:{request.GET.urlencode()}".encode()).hexdigest()
            if not skip_cache:
                cached = cache.get(key)
                if cached is not None:
                    res = JsonResponse(cached)
                    res['Cache-Control'] = 'no-cache, no-store, must-revalidate'
                    return res
            res = view_func(request, *args, **kwargs)
            if not skip_cache and isinstance(res, JsonResponse) and res.status_code == 200:
                try:
                    cache.set(key, json.loads(res.content), timeout)
                except Exception:
                    pass
            res['Cache-Control'] = 'no-cache, no-store, must-revalidate'
            return res
        return _wrapped
    return decorator

def index(request):
    date_from, date_to = get_date_range(request)
    rewards_qs = Reward.objects.filter(is_active=True).order_by('points_cost')
    coupon_count = 0
    if request.user.is_authenticated:
        member_id = None
        try:
            member_id = request.user.member.member_id
        except Exception:
            member_id = request.user.username
        if member_id:
            coupon_count = RedemptionClaim.objects.filter(
                member__member_id__iexact=member_id
            ).exclude(status='rejected').count()

    return render(request, 'leaderboard/index.html', {
        'date_from': date_from.isoformat(),
        'date_to':   date_to.isoformat(),
        'search_q':  request.GET.get('q', ''),
        'rewards':   rewards_qs,
        'quick_rewards': rewards_qs.filter(stock__gt=0)[:3],
        'coupon_count': coupon_count,
        'leaderboard_reset_date': LeaderboardConfig.get_active_reset_date().isoformat(),
        'wallet_reset_date': LeaderboardConfig.get_active_wallet_reset_date().isoformat(),
        'today_iso': date.today().isoformat(),
    })

@cache_page_server_only(60 * 10)
def api_overview(request):
    date_from, date_to = get_date_range(request)
    q = request.GET.get('q', '').strip()
    
    # Keep global stats overall by querying all members in this range
    all_live_members = get_live_members(date_from, date_to)
    
    # Filter for leaderboard & nominations in memory first when full list is already loaded
    if q:
        q_low = q.lower()
        live_members = [
            m for m in all_live_members
            if q_low in (m.get('name') or '').lower() or q_low in (m.get('id') or '').lower()
        ]
        if not live_members:
            live_members = get_live_members(date_from, date_to, search_q=q)
    else:
        live_members = all_live_members
        
    leaderboard = live_members[:15]
    
    nominations = {}
    for role in ['student', 'lecturer', 'staff']:
        top = next((m for m in live_members if m['role'] == role and (m.get('total_p') or 0) > 0), None)
        if top:
            nominations[role] = top

    # Global stats (do not shrink when searching)
    total_visited = sum(m['v_cnt'] for m in all_live_members)
    total_books = sum(m['b_cnt'] for m in all_live_members)
    active_members_count = len(all_live_members)
    total_faculties = len(set(m['faculty'] for m in all_live_members if m.get('faculty')))

    # Get real daily visits for the chart
    daily_visits = get_live_daily_visits(date_from, date_to, live_members, is_filtered=bool(q))

    payload = {
        'leaderboard': leaderboard,
        'nominations': nominations,
        'daily_visits': daily_visits,
        'stats': {
            'total_visitors': total_visited,
            'total_books': total_books,
            'active_members': active_members_count,
            'total_faculties': total_faculties
        }
    }
    if request.GET.get('include_kiosk') == '1':
        payload['kiosk'] = _build_kiosk_live_payload()
    return JsonResponse(payload)

@cache_page_server_only(60 * 10)
def api_role_leaderboard(request, role):
    date_from, date_to = get_date_range(request)
    q = request.GET.get('q', '').strip()
    
    members = get_live_members(date_from, date_to, search_q=q)
    role_members = [m for m in members if m['role'] == role][:20]
    
    for i, m in enumerate(role_members):
        m['rank'] = i + 1
        
    return JsonResponse({'leaderboard': role_members})

@cache_page_server_only(60 * 10)
def api_books(request):
    date_from, date_to = get_date_range(request)

    # Kedua fungsi ini share cache key yang sama — get_live_members tidak query ulang
    books = get_live_books_stats(date_from, date_to)
    members = get_live_members(date_from, date_to)  # dari cache jika sudah dipanggil

    borrowers = sorted(members, key=lambda x: x['b_cnt'], reverse=True)[:8]
    for i, m in enumerate(borrowers):
        m['rank'] = i + 1
        m['visits'] = m['b_cnt']

    return JsonResponse({'books': books, 'borrowers': borrowers})

@cache_page_server_only(60 * 10)
def api_faculties(request):
    date_from, date_to = get_date_range(request)

    faculties = get_live_faculties_stats(date_from, date_to)
    members = get_live_members(date_from, date_to)  # dari cache, tidak query ulang

    # Top students per faculty
    top_per_faculty = []
    fac_names = set(m['faculty'] for m in members if m['role'] == 'student')

    for fac in fac_names:
        top = next((m for m in members if m['faculty'] == fac and m['role'] == 'student'), None)
        if top:
            top_per_faculty.append({
                'faculty': fac, 'faculty_color': top['faculty_color'],
                'name': top['name'], 'initials': top['initials'],
                'visits': top['v_cnt'], 'role': 'student'
            })

    top_per_faculty.sort(key=lambda x: x['visits'], reverse=True)
    return JsonResponse({'faculties': faculties, 'top_per_faculty': top_per_faculty})

@cache_page_server_only(60)
def api_member_detail(request, member_id):
    rewards_qs = Reward.objects.filter(is_active=True).order_by('points_cost')
    rewards_list = []
    for r in rewards_qs:
        img_url = r.image.url if r.image else f'/static/img/merch/{r.id}.png'
        rewards_list.append({
            'id': r.id,
            'name': r.name,
            'points_cost': r.points_cost,
            'stock': r.stock,
            'image_url': img_url
        })

    date_from, date_to = get_date_range(request)
    detail = get_live_member_detail(member_id, date_from, date_to)
    if not detail:
        return JsonResponse({'error': 'Not found'}, status=404)
    detail['rewards'] = rewards_list
    detail['coupon_count'] = (
        RedemptionClaim.objects
        .filter(member__member_id__iexact=str(member_id or '').strip().upper())
        .exclude(status='rejected')
        .count()
    )
    return JsonResponse(detail)

@cache_page_server_only(60 * 10)
def api_pemustaka_teraktif(request):
    date_from, date_to = get_date_range(request)
    if 'year' in request.GET:
        try:
            year = int(request.GET['year'])
            date_from, date_to = clamp_to_season(date(year, 1, 1), date(year, 12, 31))
        except ValueError:
            pass

    members = get_live_members(date_from, date_to)
    
    role_param = request.GET.get('role', 'all').lower()
    role_map = {
        'mahasiswa': 'student', 'dosen': 'lecturer', 'tendik': 'staff',
        'student': 'student', 'lecturer': 'lecturer', 'staff': 'staff'
    }
    target_role = role_map.get(role_param, 'all')
    
    if target_role != 'all':
        members = [m for m in members if m['role'] == target_role]
        
    top_xp = sorted(members, key=lambda x: x['total_p'], reverse=True)[:10]
    top_pengunjung = sorted(members, key=lambda x: x['v_cnt'], reverse=True)[:10]
    top_peminjam = sorted(members, key=lambda x: x['b_cnt'], reverse=True)[:10]
    top_seminar = sorted(members, key=lambda x: x.get('s_cnt', 0), reverse=True)[:10]
    
    for i, m in enumerate(top_xp): m['rank'] = i + 1
    
    for i, m in enumerate(top_pengunjung): 
        mp = dict(m)
        mp['rank'] = i + 1
        mp['visits'] = m['v_cnt'] # Render as visits count
        top_pengunjung[i] = mp
        
    for i, m in enumerate(top_peminjam): 
        mp = dict(m)
        mp['rank'] = i + 1
        mp['visits'] = m['b_cnt'] # Render as books count
        top_peminjam[i] = mp

    for i, m in enumerate(top_seminar): 
        mp = dict(m)
        mp['rank'] = i + 1
        mp['visits'] = m.get('s_cnt', 0) # Render as seminar count
        top_seminar[i] = mp
        
    return JsonResponse({
        'top_xp': top_xp,
        'top_pengunjung': top_pengunjung,
        'top_peminjam': top_peminjam,
        'top_seminar': top_seminar
    })

def export_excel(request):
    date_from, date_to = get_date_range(request)
    return export_excel_response(date_from, date_to)

def export_pdf(request):
    date_from, date_to = get_date_range(request)
    return export_pdf_response(date_from, date_to)


from django.views.decorators.csrf import csrf_exempt
from django.core.cache import cache
from django.core.exceptions import ObjectDoesNotExist
from django.core.mail import send_mail
from django.conf import settings
from django.utils import timezone
from django.db import models, transaction
import logging
import uuid

logger = logging.getLogger(__name__)

def get_member_total_points(cardnumber):
    """Mengembalikan saldo poin yang siap ditukarkan (Available XP / Net Poin)."""
    today = date.today()
    first = LeaderboardConfig.get_active_wallet_reset_date()
    card_clean = str(cardnumber).strip().upper()

    cached_member = _find_cached_live_member(first, today, card_clean)
    if cached_member is not None:
        return cached_member.get('available_p', cached_member['total_p'])

    from .koha_utils import get_live_members
    members = get_live_members(first, today, search_q=cardnumber)
    if members:
        for m in members:
            if m['id'].strip().upper() == card_clean:
                return m.get('available_p', m['total_p'])
    return 0

def get_member_gross_points(cardnumber):
    """Mengembalikan total akumulasi poin semester ini (Gross XP untuk Klasemen)."""
    today = date.today()
    first = LeaderboardConfig.get_active_reset_date()
    
    from .koha_utils import get_live_members
    members = get_live_members(first, today, search_q=cardnumber)
    if members:
        card_clean = str(cardnumber).strip().upper()
        for m in members:
            if m['id'].strip().upper() == card_clean:
                return m.get('total_p', 0)
    return 0


def _sync_single_member_from_koha(member_id):
    key = str(member_id or '').strip()
    if not key:
        return None
    existing = Member.objects.filter(member_id__iexact=key).first()
    if existing:
        return existing

    try:
        from .models import Faculty
        from .koha_utils import _get_role_from_category
        with connections['koha'].cursor() as cursor:
            where_clause = "UPPER(cardnumber) = %s OR UPPER(userid) = %s"
            params = [key.upper(), key.upper()]
            if key.isdigit():
                where_clause += " OR borrowernumber = %s"
                params.append(int(key))
            cursor.execute(
                f"""
                SELECT cardnumber, surname, firstname, categorycode, branchcode, email
                FROM borrowers
                WHERE {where_clause}
                LIMIT 1
                """,
                params,
            )
            row = cursor.fetchone()
            if row:
                cnum, sur, first, cat, branch, mail = row
                canonical_id = str(cnum or key).strip().upper()[:20]
                existing = Member.objects.filter(member_id__iexact=canonical_id).first()
                if existing:
                    return existing
                name = f"{(first or '').strip()} {(sur or '').strip()}".strip() or canonical_id
                role = _get_role_from_category(cat)
                email_clean = (mail or '').strip()[:254] or None
                faculty = Faculty.objects.filter(code=(branch or '').strip()).first()
                return Member.objects.create(
                    member_id=canonical_id,
                    name=name[:150],
                    role=role if role != 'unknown' else 'student',
                    faculty=faculty,
                    email=email_clean,
                    is_active=True,
                )
    except Exception as e:
        logger.warning("Koha single member sync error for %s: %s", key, e)
    return None


def _resolve_authenticated_member(user):
    if not user or not user.is_authenticated:
        return None
    try:
        member = user.member
    except ObjectDoesNotExist:
        member = None
    if member:
        return member

    member = (
        Member.objects.filter(member_id__iexact=user.username).first()
        or _sync_single_member_from_koha(user.username)
    )
    if member is None:
        return None
    if member.user_id is not None and member.user_id != user.id:
        return None
    if member.user_id is None:
        member.user = user
        member.save(update_fields=['user'])
    return member


def _get_koha_primary_email(member_id, fallback_member=None, fallback_user=None):
    key = str(member_id or '').strip().upper()
    if not key:
        return None

    try:
        with connections['koha'].cursor() as cursor:
            cursor.execute(
                """
                SELECT email
                FROM borrowers
                WHERE UPPER(cardnumber) = %s OR UPPER(userid) = %s
                LIMIT 1
                """,
                [key, key],
            )
            row = cursor.fetchone()
    except Exception as e:
        logger.warning("Koha primary email lookup failed for %s: %s", key, e)
    else:
        if row is not None:
            email = str(row[0] or '').strip()
            return email or None

    fabricated = f"{key.lower()}@student.ums.ac.id"
    for obj in (fallback_user, fallback_member):
        candidate = (getattr(obj, 'email', None) or '').strip()
        if candidate and candidate.lower() != fabricated:
            return candidate
    return None


def api_redeem_submit(request):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Method not allowed'}, status=405)

    if not request.user.is_authenticated:
        return JsonResponse({
            'success': False,
            'login_required': True,
            'error': 'Silakan login dengan akun UMS terlebih dahulu.',
        }, status=401)

    member = _resolve_authenticated_member(request.user)
    if not member:
        return JsonResponse({'success': False, 'error': 'Profil anggota tidak ditemukan.'}, status=404)

    try:
        data = json.loads(request.body) if request.body else request.POST
    except Exception:
        data = request.POST

    raw_reward_id = data.get('reward_id') if isinstance(data, dict) else request.POST.get('reward_id')
    try:
        if isinstance(raw_reward_id, bool):
            raise ValueError()
        reward_id = int(raw_reward_id)
        if reward_id <= 0:
            raise ValueError()
    except (TypeError, ValueError):
        return JsonResponse({'success': False, 'error': 'ID Hadiah tidak valid.'}, status=400)

    config = LeaderboardConfig.get_config()
    if not config.allow_librarians_to_redeem:
        librarian_cats = [c.upper() for c in getattr(settings, 'KOHA_LIBRARIAN_CATEGORIES', ['LIBRARIAN'])]
        cat_code = get_patron_category(member.member_id)
        is_librarian = (cat_code in librarian_cats) if cat_code else bool(request.user.is_staff)
        if is_librarian:
            return JsonResponse({
                'success': False,
                'error': 'Penukaran merchandise saat ini diprioritaskan untuk mahasiswa dan sivitas akademika umum.'
            }, status=403)

    claim_code = f"UMS-REDEEM-{uuid.uuid4().hex[:6].upper()}"

    try:
        with transaction.atomic():
            try:
                locked_member = Member.objects.select_for_update().get(pk=member.pk)
            except Member.DoesNotExist:
                return JsonResponse({'success': False, 'error': 'Profil anggota tidak ditemukan.'}, status=404)

            locked_reward = Reward.objects.select_for_update().filter(id=reward_id, is_active=True).first()
            if not locked_reward:
                return JsonResponse({'success': False, 'error': 'Hadiah tidak ditemukan atau tidak aktif.'}, status=404)
            if locked_reward.stock <= 0:
                return JsonResponse({'success': False, 'error': 'Stok hadiah sudah habis.'}, status=400)

            wallet_from = LeaderboardConfig.get_active_wallet_reset_date()
            today = date.today()
            show_librarians = config.show_librarians_in_leaderboard
            for q_val in {locked_member.member_id, locked_member.member_id.strip().upper(), ''}:
                lm_key = "lm_" + hashlib.md5(
                    f"{wallet_from}|{today}|{q_val}|{show_librarians}|{config.excluded_cardnumbers}".encode()
                ).hexdigest()
                cache.delete(lm_key)

            points = get_member_total_points(locked_member.member_id)
            if points < locked_reward.points_cost:
                return JsonResponse({
                    'success': False,
                    'error': f'Poin Anda tidak cukup. Poin Anda: {points} XP, Butuh: {locked_reward.points_cost} XP.'
                }, status=400)

            cost = locked_reward.points_cost
            reward_name = locked_reward.name

            PointTransaction.objects.create(
                cardnumber=locked_member.member_id.strip().upper(),
                amount=-cost,
                transaction_type='redeem',
                description=f"Redeem Poin: {reward_name}",
            )

            locked_reward.stock = models.F('stock') - 1
            locked_reward.save(update_fields=['stock'])
            locked_reward.refresh_from_db()

            RedemptionClaim.objects.create(
                code=claim_code,
                member=locked_member,
                reward=locked_reward,
                points_spent=cost,
                status='pending',
            )
    except Exception:
        logger.exception("Error processing point redemption for member_id=%s reward_id=%s", member.member_id, reward_id)
        return JsonResponse({'success': False, 'error': 'Terjadi kesalahan saat memproses penukaran poin.'}, status=500)

    cache.clear()

    email = _get_koha_primary_email(member.member_id, fallback_member=member, fallback_user=request.user)
    if email:
        subject = f"[UMSLibrary] Konfirmasi Penukaran Poin Berhasil - {claim_code}"
        message = f"""Halo {member.name},

Selamat! Penukaran poin Anda telah berhasil diproses.

Detail Penukaran:
-----------------------------------------------
• NIM/ID           : {member.member_id}
• Merchandise      : {reward_name}
• Poin Terpotong   : {cost} XP
• Kode Unik Kupon  : {claim_code}
• Tanggal Penukaran: {timezone.localtime().strftime('%d %B %Y %H:%M')} WIB
-----------------------------------------------

Silakan tunjukkan email ini atau tunjukkan Kode Unik di atas kepada petugas di Meja Sirkulasi Perpustakaan untuk mengambil merchandise fisik Anda.

Terima kasih telah aktif mengunjungi dan membaca di UMSLibrary!

Salam Hangat,
Team UMSLibrary
"""
        try:
            send_mail(
                subject,
                message,
                settings.DEFAULT_FROM_EMAIL or 'noreply@ums.ac.id',
                [email],
                fail_silently=False,
            )
        except Exception as e:
            logger.warning("SMTP error delivering redeem confirmation to %s: %s", email, e)

    return JsonResponse({
        'success': True,
        'message': 'Penukaran poin berhasil!',
        'code': claim_code,
        'reward_name': reward_name,
        'points_cost': cost,
        'remaining_points': points - cost,
    })


def api_my_claims(request):
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'Method not allowed'}, status=405)

    if not request.user.is_authenticated:
        return JsonResponse({
            'success': False,
            'login_required': True,
            'error': 'Silakan login terlebih dahulu.',
        }, status=401)

    member = _resolve_authenticated_member(request.user)
    if not member:
        return JsonResponse({'success': True, 'claims': []})

    claims_qs = RedemptionClaim.objects.filter(member=member).select_related('reward').order_by('-created_at')
    claims = [
        {
            'code': c.code,
            'reward_name': c.reward.name,
            'points_spent': c.points_spent,
            'status': c.status,
            'status_display': c.get_status_display(),
            'created_at': c.created_at.isoformat() if c.created_at else None,
            'claimed_at': c.claimed_at.isoformat() if c.claimed_at else None,
        }
        for c in claims_qs
    ]
    return JsonResponse({'success': True, 'claims': claims})


@csrf_exempt
def api_request_otp(request):
    return JsonResponse({
        'success': False,
        'error': 'Penukaran poin sekarang menggunakan Login CAS SSO UMS.',
    }, status=410)


@csrf_exempt
def api_verify_otp_and_redeem(request):
    return JsonResponse({
        'success': False,
        'error': 'Penukaran poin sekarang menggunakan Login CAS SSO UMS.',
    }, status=410)


@ensure_csrf_cookie
def seminar_page(request):
    """
    Renders the main seminar page template.
    """
    return render(request, 'leaderboard/seminar.html')


def _get_verified_seminar_nims(request):
    raw = request.session.get('verified_seminar_nims', [])
    if not isinstance(raw, list):
        return set()
    return {str(item).strip().upper() for item in raw if str(item).strip()}


def _mark_seminar_nim_verified(request, member_id):
    mid = str(member_id or '').strip().upper()
    if not mid:
        return
    current = [str(item).strip().upper() for item in request.session.get('verified_seminar_nims', []) if str(item).strip()]
    if mid in current:
        current.remove(mid)
    current.append(mid)
    request.session['verified_seminar_nims'] = current[-20:]
    request.session.modified = True


def _is_seminar_member_verified(request, member_id):
    """Return True when the session user owns member_id (via CAS/login, staff, or email check)."""
    mid = str(member_id or '').strip().upper()
    if not mid:
        return False
    if request.user.is_authenticated:
        if request.user.is_staff or request.user.is_superuser:
            return True
        if request.user.username.strip().upper() == mid:
            return True
        linked_member = Member.objects.filter(user=request.user).only('member_id').first()
        if linked_member and linked_member.member_id.strip().upper() == mid:
            return True
    return mid in _get_verified_seminar_nims(request)


def _get_owner_verification_emails(member_id):
    """Collect known valid lowercase emails for member_id from Koha, Member, and registrations."""
    from .cert_utils import resolve_koha_borrower_contact

    mid = str(member_id or '').strip().upper()
    emails = set()

    _, koha_email = resolve_koha_borrower_contact(mid)
    if koha_email and koha_email.strip():
        emails.add(koha_email.strip().lower())

    member_obj = Member.objects.filter(member_id__iexact=mid).only('email').first()
    if member_obj and member_obj.email and member_obj.email.strip():
        emails.add(member_obj.email.strip().lower())

    for reg_email in SeminarRegistration.objects.filter(member_id__iexact=mid).exclude(email='').values_list('email', flat=True):
        if reg_email and reg_email.strip():
            emails.add(reg_email.strip().lower())

    return emails


def serve_protected_media(request, path):
    """Serve media files while gating seminar certificate PDFs behind NIM owner verification or staff auth."""
    raw = str(path or '').replace('\\', '/').lstrip('/')
    norm_path = posixpath.normpath(raw).lstrip('/')
    if norm_path in ('', '.') or norm_path == '..' or norm_path.startswith('../') or '/../' in f'/{norm_path}/':
        return HttpResponseForbidden('Akses berkas ditolak.')
    if norm_path.startswith('certificates/'):
        is_staff = request.user.is_authenticated and (request.user.is_staff or request.user.is_superuser)
        if not is_staff:
            reg = SeminarRegistration.objects.filter(certificate_pdf=norm_path).first()
            if not reg or not _is_seminar_member_verified(request, reg.member_id):
                return HttpResponseForbidden('Verifikasi pemilik NIM diperlukan untuk mengunduh e-sertifikat.')
    if norm_path.startswith('seminar_materials/'):
        is_staff = request.user.is_authenticated and (request.user.is_staff or request.user.is_superuser)
        if not is_staff:
            return HttpResponseForbidden('Akses materi seminar melalui portal seminar atau tautan resmi email.')
    return static_serve(request, norm_path, document_root=settings.MEDIA_ROOT)


def download_seminar_material(request, seminar_id):
    """Serve seminar presentation material to staff, valid email token holders, or verified attended participants."""
    from .cert_utils import verify_seminar_material_token

    seminar = get_object_or_404(Seminar, pk=seminar_id)
    if not seminar.material_file or not seminar.material_file.name or not seminar.material_file.storage.exists(seminar.material_file.name):
        return HttpResponseNotFound('File materi seminar tidak tersedia.')

    is_staff = request.user.is_authenticated and (request.user.is_staff or request.user.is_superuser)
    token = (request.GET.get('token') or '').strip()
    authorized = is_staff or verify_seminar_material_token(seminar.id, token)

    if not authorized:
        verified_nims = set(_get_verified_seminar_nims(request))
        if request.user.is_authenticated:
            uname = (request.user.username or '').strip().upper()
            if uname:
                verified_nims.add(uname)
            linked = Member.objects.filter(user=request.user).only('member_id').first()
            if linked and linked.member_id:
                verified_nims.add(linked.member_id.strip().upper())
        if verified_nims:
            authorized = SeminarRegistration.objects.filter(
                seminar_id=seminar.id,
                status='attended',
                member_id__in=verified_nims,
            ).exists()

    if not authorized:
        return HttpResponseForbidden('Verifikasi kehadiran peserta diperlukan untuk mengunduh materi seminar.')

    filename = os.path.basename(seminar.material_file.name)
    return FileResponse(seminar.material_file.open('rb'), as_attachment=True, filename=filename)


def _mask_email(email):
    """Mask local part of an email address (e.g. 'budi@ums.ac.id' -> 'bu***@ums.ac.id')."""
    raw = str(email or '').strip().lower()
    if '@' not in raw:
        return ''
    local, domain = raw.split('@', 1)
    if len(local) <= 2:
        masked_local = (local[:1] or '*') + '*' * max(1, len(local) - 1)
    else:
        masked_local = local[:2] + '***'
    return f"{masked_local}@{domain}"


def _resolve_koha_or_local_member(member_id, create_if_missing=False):
    """Return (member_obj, koha_name, koha_email) checking local Member then Koha borrowers."""
    from .cert_utils import resolve_koha_borrower_contact

    mid = str(member_id or '').strip().upper()
    if not mid:
        return None, None, None

    member_obj = Member.objects.filter(member_id__iexact=mid).first()
    koha_name, koha_email = resolve_koha_borrower_contact(mid)

    if not member_obj and create_if_missing and (koha_name or koha_email):
        member_obj, _ = Member.objects.get_or_create(
            member_id=mid,
            defaults={
                'name': koha_name or mid,
                'email': (koha_email or '').strip().lower() or None,
            },
        )
    return member_obj, koha_name, (koha_email.strip().lower() if koha_email and koha_email.strip() else None)


def api_seminar_lookup_email(request):
    """Return full Koha email for verified sessions, or masked hint for anonymous registration."""
    member_id = str(request.GET.get('member_id', '')).strip().upper()
    if not member_id:
        return JsonResponse({
            'success': True,
            'member_id': '',
            'verified': False,
            'email': '',
            'has_default_email': False,
            'masked_email': '',
        })

    is_verified = _is_seminar_member_verified(request, member_id)
    member_obj, _, koha_email = _resolve_koha_or_local_member(member_id, create_if_missing=False)
    local_email = (member_obj.email or '').strip().lower() if member_obj and member_obj.email else ''
    default_email = koha_email or local_email

    return JsonResponse({
        'success': True,
        'member_id': member_id,
        'verified': is_verified,
        'email': default_email if is_verified else '',
        'has_default_email': bool(default_email),
        'masked_email': _mask_email(default_email),
    })


def api_seminar_verify_owner(request):
    """Verify NIM ownership via email matching (Koha primary / registered email) for the current session."""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Method not allowed'}, status=405)

    data = _parse_request_data(request)
    if data is None:
        return JsonResponse({'success': False, 'error': 'Format JSON tidak valid.'}, status=400)

    member_id = _safe_str(data.get('member_id')).upper()
    email_input = _safe_str(data.get('email')).lower()
    if not member_id or not email_input:
        return JsonResponse({'success': False, 'error': 'NIM dan Email wajib diisi.'}, status=400)

    rl_id = f"{_get_client_ip(request)}:{member_id}"
    if _is_rate_limited('verify_owner', rl_id, limit=5):
        return JsonResponse({
            'success': False,
            'error': 'Terlalu banyak percobaan verifikasi gagal. Coba lagi dalam beberapa menit.',
        }, status=429)

    valid_emails = _get_owner_verification_emails(member_id)
    if not valid_emails:
        return JsonResponse({
            'success': False,
            'error': 'Email resmi untuk NIM ini belum tercatat di Koha atau sistem. Hubungi admin perpustakaan.'
        }, status=404)

    if email_input not in valid_emails:
        _record_rate_failure('verify_owner', rl_id, window_seconds=600)
        return JsonResponse({
            'success': False,
            'error': 'Email tidak cocok dengan data pemilik NIM di perpustakaan.'
        }, status=403)

    _clear_rate_limit('verify_owner', rl_id)
    _mark_seminar_nim_verified(request, member_id)
    return JsonResponse({
        'success': True,
        'member_id': member_id,
        'verified': True,
        'message': 'Verifikasi berhasil. Akses E-Sertifikat & link pertemuan telah dibuka untuk sesi ini.'
    })


def api_seminar_update_email(request):
    """Allow a verified NIM owner to replace an inactive Koha/registration email for seminars."""
    from django.core.exceptions import ValidationError
    from django.core.validators import validate_email

    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Method not allowed'}, status=405)

    data = _parse_request_data(request)
    if data is None:
        return JsonResponse({'success': False, 'error': 'Format JSON tidak valid.'}, status=400)

    member_id = _safe_str(data.get('member_id')).upper()
    new_email = _safe_str(data.get('email')).lower()
    if not member_id or not new_email:
        return JsonResponse({'success': False, 'error': 'NIM dan Email baru wajib diisi.'}, status=400)

    if not _is_seminar_member_verified(request, member_id):
        return JsonResponse({'success': False, 'error': 'Verifikasi pemilik NIM diperlukan sebelum mengubah email.'}, status=403)

    try:
        validate_email(new_email)
    except ValidationError:
        return JsonResponse({'success': False, 'error': 'Format email tidak valid.'}, status=400)

    regs = SeminarRegistration.objects.filter(member_id__iexact=member_id)
    if not regs.exists():
        return JsonResponse({'success': False, 'error': 'Belum ada pendaftaran seminar untuk NIM ini.'}, status=404)

    updated = regs.update(email=new_email, email_manual=True)
    return JsonResponse({
        'success': True,
        'member_id': member_id,
        'email': new_email,
        'updated_count': updated,
        'message': f'Email seminar berhasil diperbarui ke {new_email}.',
    })


def api_seminar_list(request):
    """
    Returns a list of active seminars, formatted for the UI.
    Includes student registration & claim status if member_id is provided.
    """
    now = timezone.now()
    member_id = request.GET.get('member_id', '').strip().upper()
    identity_verified = _is_seminar_member_verified(request, member_id) if member_id else False

    # Show all seminars ordered by date (newest first) with registration counts
    seminars = Seminar.objects.annotate(registered_total=Count('registrations')).order_by('-date')

    registration_map = {}
    member_info = None
    if member_id:
        regs = SeminarRegistration.objects.filter(member_id=member_id)
        for r in regs:
            registration_map[r.seminar_id] = r
        manual_reg_email = next(
            (r.email.strip() for r in regs if r.email_manual and (r.email or '').strip()),
            None,
        )
        member_obj, koha_name, koha_email = _resolve_koha_or_local_member(member_id, create_if_missing=False)
        if member_obj:
            fac_label = (member_obj.faculty.name if member_obj.faculty_id else '') or (member_obj.department or '')
            member_info = {
                'member_id': member_obj.member_id,
                'name': koha_name or member_obj.name,
                'faculty': fac_label,
            }
            if identity_verified:
                active_email = manual_reg_email or koha_email or (member_obj.email or '').strip()
                if active_email:
                    member_info['email'] = active_email
        elif koha_name or koha_email or registration_map:
            member_info = {
                'member_id': member_id,
                'name': koha_name or member_id,
                'faculty': '',
            }
            if identity_verified:
                active_email = manual_reg_email or koha_email
                if active_email:
                    member_info['email'] = active_email

    seminar_list = []
    for sem in seminars:
        is_open = sem.registration_open <= now <= sem.registration_close
        is_upcoming = now < sem.registration_open
        is_closed = now > sem.registration_close

        cert_url = None
        has_certificate_file = False
        reg_status = 'not_registered'
        if sem.id in registration_map:
            reg_obj = registration_map[sem.id]
            reg_status = reg_obj.status  # 'registered' or 'attended'
            has_certificate_file = (reg_obj.status == 'attended' and bool(reg_obj.certificate_pdf))
            if has_certificate_file and identity_verified:
                cert_url = reg_obj.certificate_pdf.url

        meeting_accessible_url = None
        has_meeting_link_locked = False
        if reg_status in ['registered', 'attended'] and sem.meeting_url:
            if identity_verified:
                meeting_accessible_url = sem.meeting_url
            else:
                has_meeting_link_locked = True

        has_mat_file = bool(
            sem.material_file
            and sem.material_file.name
            and sem.material_file.storage.exists(sem.material_file.name)
        )
        mat_ext_url = (sem.material_url or '').strip() or None
        has_material = bool(has_mat_file or mat_ext_url)
        material_download_url = None
        accessible_material_url = None
        has_material_locked = False
        if reg_status == 'attended' and has_material:
            if identity_verified:
                if has_mat_file:
                    material_download_url = f'/seminar/{sem.id}/materi/'
                accessible_material_url = mat_ext_url
            else:
                has_material_locked = True

        reg_count = int(getattr(sem, 'registered_total', 0) or 0)
        max_participants = int(getattr(sem, 'max_participants', 0) or 0)
        remaining_quota = max(0, max_participants - reg_count) if max_participants > 0 else None
        is_full = bool(max_participants > 0 and reg_count >= max_participants)

        seminar_list.append({
            'id': sem.id,
            'title': sem.title,
            'category': sem.category,
            'category_display': sem.get_category_display(),
            'event_mode': getattr(sem, 'event_mode', 'offline'),
            'event_mode_display': sem.get_event_mode_display() if hasattr(sem, 'get_event_mode_display') else 'Tatap Muka (Offline)',
            'location': sem.location or 'Ruang Seminar Perpustakaan UMS',
            'meeting_url': meeting_accessible_url,
            'has_meeting_url': bool(sem.meeting_url),
            'has_meeting_link_locked': has_meeting_link_locked,
            'speaker': sem.speaker,
            'description': sem.description,
            'image_url': sem.image.url if sem.image else None,
            'has_certificate': bool(sem.cert_template),
            'has_certificate_file': has_certificate_file,
            'certificate_url': cert_url,
            'has_material': has_material,
            'has_material_file': has_mat_file,
            'has_material_locked': has_material_locked,
            'material_download_url': material_download_url,
            'material_url': accessible_material_url,
            'date': sem.date.isoformat(),
            'date_formatted': timezone.localtime(sem.date).strftime('%d %B %Y %H:%M'),
            'points_register': sem.points_register,
            'points_attend': sem.points_attend,
            'max_participants': max_participants,
            'registered_count': reg_count,
            'remaining_quota': remaining_quota,
            'is_full': is_full,
            'calendar_url': f'/api/seminar/{sem.id}/calendar.ics',
            'is_open': is_open,
            'is_upcoming': is_upcoming,
            'is_closed': is_closed,
            'claim_code_active': sem.claim_code_active,
            'reg_status': reg_status,
        })

    return JsonResponse({
        'success': True,
        'seminars': seminar_list,
        'member': member_info,
        'member_found': bool(member_info) if member_id else None,
        'identity_verified': identity_verified,
    })


def api_register_seminar(request):
    """
    Registers a student to a seminar immediately without OTP,
    giving the points_register instantly.
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Method not allowed'}, status=405)
        
    data = _parse_request_data(request)
    if data is None:
        return JsonResponse({'success': False, 'error': 'Format JSON tidak valid.'}, status=400)

    member_id = _safe_str(data.get('member_id')).upper()
    email_input = _safe_str(data.get('email')).lower()
    raw_seminar_id = data.get('seminar_id')

    if not member_id or raw_seminar_id is None or isinstance(raw_seminar_id, bool):
        return JsonResponse({'success': False, 'error': 'NIM dan ID Seminar harus diisi.'}, status=400)
    try:
        seminar_id = int(raw_seminar_id)
    except (TypeError, ValueError):
        return JsonResponse({'success': False, 'error': 'ID Seminar tidak valid.'}, status=400)
        
    # Validate member exists in local Member table or Koha borrowers (auto-syncing Koha patron if missing locally)
    member, _, koha_email = _resolve_koha_or_local_member(member_id, create_if_missing=True)
    if not member:
        return JsonResponse({'success': False, 'error': 'NIM Anda tidak terdaftar di Koha maupun database perpustakaan.'}, status=404)

    from django.core.exceptions import ValidationError
    from django.core.validators import validate_email

    default_email = (
        (koha_email or '').strip().lower()
        or ((member.email or '').strip().lower() if member and member.email else '')
    )

    if email_input:
        try:
            validate_email(email_input)
        except ValidationError:
            return JsonResponse({'success': False, 'error': 'Format email tidak valid.'}, status=400)
        effective_email = email_input
        is_manual_email = bool(not default_email or email_input != default_email)
    elif default_email:
        effective_email = default_email
        is_manual_email = False
    else:
        return JsonResponse({'success': False, 'error': 'Email aktif wajib diisi.'}, status=400)

    # Check verification emails BEFORE creating registration so changing email on open signup cannot bypass verification for other seminars
    preexisting_valid_emails = _get_owner_verification_emails(member_id)
        
    # Find seminar
    seminar = Seminar.objects.filter(id=seminar_id).first()
    if not seminar:
        return JsonResponse({'success': False, 'error': 'Seminar tidak ditemukan.'}, status=404)
        
    now = timezone.now()
    if now < seminar.registration_open:
        open_local = timezone.localtime(seminar.registration_open).strftime('%d %B %Y %H:%M')
        return JsonResponse({'success': False, 'error': f"Pendaftaran belum dibuka. Dibuka tanggal {open_local} WIB."}, status=400)
    if now > seminar.registration_close:
        return JsonResponse({'success': False, 'error': 'Pendaftaran seminar sudah ditutup.'}, status=400)
        
    # Process registration with atomic seminar row lock for accurate quota enforcement
    from django.db import transaction
    try:
        with transaction.atomic():
            locked_seminar = Seminar.objects.select_for_update().get(pk=seminar.pk)
            if SeminarRegistration.objects.filter(seminar=locked_seminar, member_id=member_id).exists():
                return JsonResponse({'success': False, 'error': 'Anda sudah terdaftar untuk seminar ini.'}, status=400)
            if locked_seminar.max_participants > 0 and locked_seminar.registrations.count() >= locked_seminar.max_participants:
                return JsonResponse({'success': False, 'error': 'Kuota peserta untuk seminar ini sudah penuh.'}, status=400)

            SeminarRegistration.objects.create(
                seminar=locked_seminar,
                member_id=member_id,
                email=effective_email,
                email_manual=is_manual_email,
                status='registered'
            )
            if locked_seminar.points_register > 0:
                PointTransaction.objects.create(
                    cardnumber=member_id,
                    amount=locked_seminar.points_register,
                    transaction_type='seminar',
                    description=f"Pendaftaran Seminar: {locked_seminar.title}"
                )

        if email_input and email_input in preexisting_valid_emails:
            _mark_seminar_nim_verified(request, member_id)
            
        # Send confirmation email (fails silently)
        try:
            from django.core.mail import send_mail
            from django.conf import settings
            
            # Additional details for online / offline
            location_info = ""
            mode_display = seminar.get_event_mode_display() if hasattr(seminar, 'get_event_mode_display') else 'Tatap Muka'
            if seminar.event_mode in ['online', 'hybrid'] and seminar.meeting_url:
                location_info = f"• Metode Pelaksanaan: {mode_display}\n• Link Ruang Virtual  : {seminar.meeting_url}"
            else:
                location_info = f"• Metode Pelaksanaan: {mode_display}\n• Lokasi Pelaksanaan : {seminar.location or 'Ruang Seminar Perpustakaan UMS'}"
                
            subject = f"[UMSLibrary] Konfirmasi Pendaftaran Seminar - {seminar.title}"
            message = f"""Halo {member.name},

Pendaftaran Anda untuk seminar berikut telah berhasil diproses:

• Judul Seminar     : {seminar.title}
• Pembicara         : {seminar.speaker}
• Tanggal/Waktu     : {timezone.localtime(seminar.date).strftime('%d %B %Y %H:%M')} WIB
{location_info}
• Poin Pendaftaran  : +{seminar.points_register} XP

Jangan lupa hadir pada waktu yang ditentukan. Di akhir sesi seminar, Anda dapat mengklaim kehadiran (+{seminar.points_attend} XP) dan mengunduh E-Sertifikat dengan memasukkan Kode Unik yang dibagikan oleh panitia.

Salam Hangat,
Perpustakaan Universitas Muhammadiyah Surakarta
"""
            send_mail(
                subject,
                message,
                settings.DEFAULT_FROM_EMAIL or 'noreply@ums.ac.id',
                [effective_email],
                fail_silently=True
            )
        except Exception:
            pass
            
        # Clear cache
        from django.core.cache import cache
        cache.clear()
        
        return JsonResponse({
            'success': True,
            'message': f"Pendaftaran berhasil! Anda mendapatkan +{seminar.points_register} XP.",
            'points_earned': seminar.points_register
        })
    except Exception:
        logger.exception("Error registering member=%s to seminar=%s", member_id, seminar_id)
        return JsonResponse({'success': False, 'error': 'Terjadi kesalahan saat memproses pendaftaran. Silakan coba lagi.'}, status=500)


def api_claim_seminar_attendance(request):
    """
    Claims attendance for a seminar using the claim code,
    giving the points_attend instantly.
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Method not allowed'}, status=405)
        
    data = _parse_request_data(request)
    if data is None:
        return JsonResponse({'success': False, 'error': 'Format JSON tidak valid.'}, status=400)

    member_id = _safe_str(data.get('member_id')).upper()
    raw_seminar_id = data.get('seminar_id')
    claim_code = _safe_str(data.get('claim_code')).upper()

    if not member_id or raw_seminar_id is None or isinstance(raw_seminar_id, bool) or not claim_code:
        return JsonResponse({'success': False, 'error': 'NIM, ID Seminar, dan Kode Klaim harus diisi.'}, status=400)
    try:
        seminar_id = int(raw_seminar_id)
    except (TypeError, ValueError):
        return JsonResponse({'success': False, 'error': 'ID Seminar tidak valid.'}, status=400)

    # Check active & code with brute-force rate limiting first
    rl_id = f"{_get_client_ip(request)}:{seminar_id}:{member_id}"
    if _is_rate_limited('seminar_claim', rl_id, limit=5):
        return JsonResponse({
            'success': False,
            'error': 'Terlalu banyak percobaan kode klaim salah. Coba lagi dalam beberapa menit.',
        }, status=429)

    from django.db import transaction
    try:
        with transaction.atomic():
            reg = (
                SeminarRegistration.objects
                .select_for_update()
                .select_related('seminar')
                .filter(seminar_id=seminar_id, member_id=member_id)
                .first()
            )
            if not reg:
                return JsonResponse({'success': False, 'error': 'Anda belum terdaftar untuk seminar ini. Anda harus mendaftar terlebih dahulu.'}, status=400)

            if reg.status == 'attended':
                return JsonResponse({'success': False, 'error': 'Anda sudah mengklaim poin kehadiran untuk seminar ini.'}, status=400)

            seminar = reg.seminar
            if not seminar.claim_code_active:
                return JsonResponse({'success': False, 'error': 'Klaim kehadiran untuk seminar ini belum diaktifkan oleh panitia.'}, status=400)

            if seminar.claim_code.upper() != claim_code:
                _record_rate_failure('seminar_claim', rl_id, window_seconds=600)
                return JsonResponse({'success': False, 'error': 'Kode klaim yang dimasukkan salah.'}, status=400)

            _clear_rate_limit('seminar_claim', rl_id)

            reg.status = 'attended'
            reg.attended_at = timezone.now()
            member = Member.objects.filter(member_id__iexact=member_id).first()
            if not reg.email_manual and member and member.email and member.email.strip():
                reg.email = member.email.strip().lower()
            reg.save()

            if seminar.points_attend > 0:
                PointTransaction.objects.create(
                    cardnumber=member_id,
                    amount=seminar.points_attend,
                    transaction_type='seminar',
                    description=f"Kehadiran Seminar: {seminar.title}",
                    occurred_at=seminar.date or timezone.now(),
                )

        # Generate PDF sertifikat (pengiriman email dilakukan manual oleh admin di tabel Seminar)
        cert_url = None
        if seminar.cert_template:
            try:
                from .cert_utils import generate_certificate_pdf
                generate_certificate_pdf(reg)
                if reg.certificate_pdf:
                    cert_url = reg.certificate_pdf.url
            except Exception as e:
                logger.error("Error generating certificate for member=%s seminar=%s: %s", member_id, seminar_id, e)

        from django.core.cache import cache
        cache.clear()

        is_verified = _is_seminar_member_verified(request, member_id)
        has_mat_file = bool(
            seminar.material_file
            and seminar.material_file.name
            and seminar.material_file.storage.exists(seminar.material_file.name)
        )
        mat_ext_url = (seminar.material_url or '').strip() or None
        has_material = bool(has_mat_file or mat_ext_url)
        return JsonResponse({
            'success': True,
            'message': f"Klaim kehadiran berhasil! Anda mendapatkan +{seminar.points_attend} XP.",
            'points_earned': seminar.points_attend,
            'certificate_url': cert_url if is_verified else None,
            'has_certificate': bool(seminar.cert_template),
            'has_material': has_material,
            'material_download_url': f'/seminar/{seminar.id}/materi/' if (has_mat_file and is_verified) else None,
            'material_url': mat_ext_url if is_verified else None,
            'identity_verified': is_verified,
        })
    except Exception:
        logger.exception("Error claiming seminar attendance member=%s seminar=%s", member_id, seminar_id)
        return JsonResponse({'success': False, 'error': 'Terjadi kesalahan saat mengklaim kehadiran. Silakan coba lagi.'}, status=500)


def _get_kiosk_point_policies():
    """Return active XP values from PointPolicy with safe defaults."""
    policies = {
        p.action_type: p.points
        for p in PointPolicy.objects.filter(is_active=True, action_type__in=['visit', 'borrow', 'seminar', 'seminar_attend'])
    }
    return {
        'visit_xp': policies.get('visit', 2),
        'borrow_xp': policies.get('borrow', 5),
        'seminar_xp': policies.get('seminar_attend', policies.get('seminar', 15)),
    }


def _get_kiosk_active_seminars():
    """Return upcoming or still-open seminars ordered soonest first with registration counts."""
    now = timezone.now()
    return list(
        Seminar.objects.annotate(registered_total=Count('registrations'))
        .filter(Q(registration_close__gte=now) | Q(date__gte=now))
        .order_by('date')[:6]
    )


def _build_kiosk_live_payload():
    """Serialize active/upcoming seminars and dynamic PointPolicy for Kiosk polling."""
    now = timezone.now()
    seminars_data = []
    for sem in _get_kiosk_active_seminars():
        reg_count = int(getattr(sem, 'registered_total', 0) or 0)
        max_participants = int(getattr(sem, 'max_participants', 0) or 0)
        remaining_quota = max(0, max_participants - reg_count) if max_participants > 0 else None
        is_full = bool(max_participants > 0 and reg_count >= max_participants)

        if is_full and now <= sem.registration_close:
            reg_status = 'Kuota Penuh'
            reg_state = 'closed'
        elif now < sem.registration_open:
            reg_status = 'Segera Dibuka'
            reg_state = 'upcoming'
        elif now <= sem.registration_close:
            reg_status = 'Pendaftaran Dibuka'
            reg_state = 'open'
        else:
            reg_status = 'Berlangsung'
            reg_state = 'closed'

        seminars_data.append({
            'id': sem.id,
            'title': sem.title,
            'category_display': sem.get_category_display(),
            'event_mode_display': sem.get_event_mode_display() if hasattr(sem, 'get_event_mode_display') else 'Tatap Muka',
            'location': sem.location or 'Ruang Seminar Perpustakaan UMS',
            'speaker': sem.speaker,
            'description': sem.description,
            'image_url': sem.image.url if sem.image else None,
            'points_attend': sem.points_attend,
            'max_participants': max_participants,
            'registered_count': reg_count,
            'remaining_quota': remaining_quota,
            'is_full': is_full,
            'date_label': timezone.localtime(sem.date).strftime('%d %b %Y'),
            'time_label': timezone.localtime(sem.date).strftime('%H:%M WIB'),
            'reg_window': f"{timezone.localtime(sem.registration_open).strftime('%d %b')} - {timezone.localtime(sem.registration_close).strftime('%d %b %Y')}",
            'reg_status': reg_status,
            'reg_state': reg_state,
        })
    return {
        'seminars': seminars_data,
        'policies': _get_kiosk_point_policies(),
    }


def _generate_qr_svg(target_url, size=104):
    """Render a compact inline SVG QR code using ReportLab without external dependencies."""
    try:
        from reportlab.graphics import renderSVG
        from reportlab.graphics.barcode import qr
        from reportlab.graphics.shapes import Drawing

        drawing = Drawing(size, size)
        drawing.add(qr.QrCodeWidget(target_url, barWidth=size, barHeight=size))
        svg_str = renderSVG.drawToString(drawing)
        if '<?xml' in svg_str:
            svg_str = svg_str.split('?>', 1)[-1].strip()
        return svg_str
    except Exception:
        return ''


def kiosk_view(request):
    date_from, date_to = get_date_range(request)
    seminars = _get_kiosk_active_seminars()
    policies = _get_kiosk_point_policies()
    seminar_portal_url = request.build_absolute_uri('/seminar/')
    return render(request, 'leaderboard/kiosk.html', {
        'date_from': date_from.isoformat(),
        'date_to': date_to.isoformat(),
        'seminars': seminars,
        'visit_xp': policies['visit_xp'],
        'borrow_xp': policies['borrow_xp'],
        'seminar_xp': policies['seminar_xp'],
        'kiosk_qr_svg': _generate_qr_svg(seminar_portal_url, size=104),
        'kiosk_portal_url': seminar_portal_url,
    })

