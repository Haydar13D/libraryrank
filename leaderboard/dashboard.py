from django.urls import reverse

from .models import (
    LeaderboardConfig,
    Member,
    RedemptionClaim,
    Reward,
    Seminar,
    SeminarRegistration,
)


def dashboard_callback(request, context):
    """Populate live operational KPIs & recent queues for the custom Unfold admin dashboard."""
    pending_claims_qs = RedemptionClaim.objects.filter(status='pending')
    approved_claims_count = RedemptionClaim.objects.filter(status='claimed').count()
    active_rewards_qs = Reward.objects.filter(is_active=True)

    recent_claims = list(
        RedemptionClaim.objects.select_related('member', 'reward')
        .order_by('-created_at')[:5]
    )
    recent_seminars = list(Seminar.objects.order_by('-date')[:4])

    user = request.user
    context.update({
        'adm_perms': {
            'claims': user.has_perm('leaderboard.view_redemptionclaim'),
            'registrations': user.has_perm('leaderboard.view_seminarregistration'),
            'seminars': user.has_perm('leaderboard.view_seminar'),
            'seminar_add': user.has_perm('leaderboard.add_seminar'),
            'rewards': user.has_perm('leaderboard.view_reward'),
            'reward_add': user.has_perm('leaderboard.add_reward'),
            'members': user.has_perm('leaderboard.view_member'),
            'config': user.has_perm('leaderboard.view_leaderboardconfig'),
            'transactions': user.has_perm('leaderboard.view_pointtransaction'),
            'logs': user.has_perm('leaderboard.view_systemlog'),
        },
        'adm_pending_claims': pending_claims_qs.count(),
        'adm_approved_claims': approved_claims_count,
        'adm_pending_registrations': SeminarRegistration.objects.filter(status='registered').count(),
        'adm_active_rewards': active_rewards_qs.count(),
        'adm_low_stock_rewards': active_rewards_qs.filter(stock__lte=5).count(),
        'adm_total_members': Member.objects.count(),
        'adm_total_seminars': Seminar.objects.count(),
        'adm_active_reset_date': LeaderboardConfig.get_active_reset_date(),
        'adm_active_wallet_reset_date': LeaderboardConfig.get_active_wallet_reset_date(),
        'adm_recent_claims': recent_claims,
        'adm_recent_seminars': recent_seminars,
        'adm_links': {
            'claims_pending': f"{reverse('admin:leaderboard_redemptionclaim_changelist')}?status__exact=pending",
            'claims_all': reverse('admin:leaderboard_redemptionclaim_changelist'),
            'registrations': reverse('admin:leaderboard_seminarregistration_changelist'),
            'seminars': reverse('admin:leaderboard_seminar_changelist'),
            'seminar_add': reverse('admin:leaderboard_seminar_add'),
            'rewards': reverse('admin:leaderboard_reward_changelist'),
            'reward_add': reverse('admin:leaderboard_reward_add'),
            'members': reverse('admin:leaderboard_member_changelist'),
            'config': reverse('admin:leaderboard_leaderboardconfig_changelist'),
            'transactions': reverse('admin:leaderboard_pointtransaction_changelist'),
            'logs': reverse('admin:leaderboard_systemlog_changelist'),
        },
    })
    return context
