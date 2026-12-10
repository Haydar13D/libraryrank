from .models import RedemptionClaim, SeminarRegistration

def get_pending_claims(request):
    if not request.user.has_perm('leaderboard.view_redemptionclaim'):
        return None
    count = RedemptionClaim.objects.filter(status='pending').count()
    return count if count > 0 else None

def get_pending_registrations(request):
    if not request.user.has_perm('leaderboard.view_seminarregistration'):
        return None
    count = SeminarRegistration.objects.filter(status='registered').count()
    return count if count > 0 else None
