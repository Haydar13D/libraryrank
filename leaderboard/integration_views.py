import hashlib
import json
import logging
import uuid
from datetime import date
from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django.db import transaction
from django.db import models

from .models import Member, Reward, PointTransaction, RedemptionClaim, LeaderboardConfig
from .decorators import require_api_key
from .views import get_date_range, get_member_total_points
from .koha_utils import get_live_member_detail, get_patron_category

logger = logging.getLogger(__name__)


def _parse_json_dict(request):
    try:
        data = json.loads(request.body)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _invalidate_member_wallet_cache(member_id, config):
    wallet_from = LeaderboardConfig.get_active_wallet_reset_date()
    today = date.today()
    show_librarians = config.show_librarians_in_leaderboard
    norm = str(member_id or '').strip().upper()
    for q_val in {str(member_id or ''), norm, ''}:
        lm_key = "lm_" + hashlib.md5(
            f"{wallet_from}|{today}|{q_val}|{show_librarians}|{config.excluded_cardnumbers}".encode()
        ).hexdigest()
        cache.delete(lm_key)


@csrf_exempt
@require_api_key
@require_http_methods(["GET"])
def integration_member_detail(request, member_id):
    date_from, date_to = get_date_range(request)
    detail = get_live_member_detail(member_id, date_from, date_to)

    if not detail:
        return JsonResponse({'success': False, 'error': 'Member not found.'}, status=404)

    return JsonResponse({
        'success': True,
        'data': {
            'member_id': detail['id'],
            'name': detail['name'],
            'role': detail['role'],
            'faculty': detail.get('faculty', ''),
            'department': detail.get('department', ''),
            'total_xp': detail.get('total_p', detail.get('visits_total', 0)),
            'available_xp': detail.get('available_p', detail.get('total_p', 0)),
            'redeemed_xp': detail.get('redeemed_p', 0),
            'total_books': detail.get('books_total', detail.get('b_cnt', 0)),
            'level': detail.get('level', {}).get('name', ''),
            'badges_count': len(detail.get('badges', [])),
            'badges': [{'name': b['name'], 'desc': b['desc']} for b in detail.get('badges', [])]
        }
    })


@csrf_exempt
@require_api_key
@require_http_methods(["POST"])
def integration_add_points(request, member_id):
    data = _parse_json_dict(request)
    if data is None:
        return JsonResponse({'success': False, 'error': 'Invalid JSON object body.'}, status=400)

    amount = data.get('amount')
    raw_desc = data.get('description', 'Manual API Add')
    description = str(raw_desc if raw_desc is not None else 'Manual API Add').strip()[:200] or 'Manual API Add'

    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
        return JsonResponse({'success': False, 'error': 'Amount must be a positive integer.'}, status=400)

    member_id_norm = str(member_id or '').strip().upper()
    member = Member.objects.filter(member_id__iexact=member_id_norm).first()
    if not member:
        return JsonResponse({'success': False, 'error': 'Member not found in local DB. Cannot add local points to unknown member.'}, status=404)

    canon_id = member.member_id.strip().upper()
    PointTransaction.objects.create(
        cardnumber=canon_id,
        amount=amount,
        transaction_type='other',
        description=f"[API {request.api_key.name}] {description}"[:250],
    )

    cache.clear()

    return JsonResponse({
        'success': True,
        'message': f'Successfully added {amount} XP to {canon_id}.',
        'new_total_xp': get_member_total_points(canon_id)
    })


@csrf_exempt
@require_api_key
@require_http_methods(["GET"])
def integration_rewards(request):
    rewards = Reward.objects.filter(is_active=True).order_by('points_cost', 'id')
    data = []
    for r in rewards:
        data.append({
            'id': r.id,
            'name': r.name,
            'description': r.description,
            'points_cost': r.points_cost,
            'stock': r.stock,
            'image_url': request.build_absolute_uri(r.image.url) if r.image else None,
            'is_available': r.stock > 0
        })
    return JsonResponse({'success': True, 'data': data})


@csrf_exempt
@require_api_key
@require_http_methods(["POST"])
def integration_redeem(request):
    data = _parse_json_dict(request)
    if data is None:
        return JsonResponse({'success': False, 'error': 'Invalid JSON object body.'}, status=400)

    raw_member_id = data.get('member_id')
    raw_reward_id = data.get('reward_id')
    member_id = raw_member_id.strip().upper() if isinstance(raw_member_id, str) else ''

    if not member_id or raw_reward_id is None or isinstance(raw_reward_id, bool):
        return JsonResponse({'success': False, 'error': 'member_id and reward_id are required.'}, status=400)

    try:
        reward_id = int(raw_reward_id)
    except (TypeError, ValueError):
        return JsonResponse({'success': False, 'error': 'Invalid reward_id.'}, status=400)

    member = Member.objects.filter(member_id__iexact=member_id).first()
    if not member:
        return JsonResponse({'success': False, 'error': 'Member not found.'}, status=404)

    canon_id = member.member_id.strip().upper()
    config = LeaderboardConfig.get_config()
    if not config.allow_librarians_to_redeem:
        librarian_cats = [c.upper() for c in getattr(settings, 'KOHA_LIBRARIAN_CATEGORIES', ['LIBRARIAN'])]
        cat_code = get_patron_category(canon_id)
        if cat_code and cat_code.upper() in librarian_cats:
            return JsonResponse({'success': False, 'error': 'Librarians are currently not permitted to redeem merchandise.'}, status=403)

    claim_code = f"API-REDEEM-{uuid.uuid4().hex[:6].upper()}"

    try:
        with transaction.atomic():
            locked_member = Member.objects.select_for_update().filter(pk=member.pk).first()
            if not locked_member:
                return JsonResponse({'success': False, 'error': 'Member not found.'}, status=404)

            locked_reward = Reward.objects.select_for_update().filter(id=reward_id, is_active=True).first()
            if not locked_reward:
                return JsonResponse({'success': False, 'error': 'Reward not found or inactive.'}, status=404)
            if locked_reward.stock <= 0:
                return JsonResponse({'success': False, 'error': 'Reward is out of stock.'}, status=400)

            _invalidate_member_wallet_cache(canon_id, config)
            points = get_member_total_points(canon_id)
            cost = locked_reward.points_cost
            if points < cost:
                return JsonResponse({
                    'success': False,
                    'error': f'Insufficient points. Has {points}, needs {cost}.',
                }, status=400)

            PointTransaction.objects.create(
                cardnumber=canon_id,
                amount=-cost,
                transaction_type='redeem',
                description=f"[API {request.api_key.name}] Redeem Poin: {locked_reward.name}"[:250],
            )

            locked_reward.stock = models.F('stock') - 1
            locked_reward.save(update_fields=['stock'])

            RedemptionClaim.objects.create(
                code=claim_code,
                member=locked_member,
                reward=locked_reward,
                points_spent=cost,
                status='pending',
            )

        cache.clear()

        return JsonResponse({
            'success': True,
            'message': 'Redemption successful.',
            'claim_code': claim_code,
            'remaining_points': points - cost,
        })
    except Exception:
        logger.exception("Integration redeem failed for member_id=%s reward_id=%s", canon_id, reward_id)
        return JsonResponse({'success': False, 'error': 'Internal server error during redemption.'}, status=500)
