from datetime import timedelta

from django.conf import settings
from django.db.models import Count, Q
from django.utils import timezone

from .models import VisitorVisit


def visitor_stats(request):
    if request.path == "/admin" or request.path.startswith("/admin/"):
        return {}

    today = timezone.localdate()
    now = timezone.now()
    stats = VisitorVisit.objects.aggregate(
        today=Count("ip_address", filter=Q(visited_on=today), distinct=True),
        yesterday=Count(
            "ip_address",
            filter=Q(visited_on=today - timedelta(days=1)),
            distinct=True,
        ),
        month=Count(
            "ip_address",
            filter=Q(visited_on__year=today.year, visited_on__month=today.month),
            distinct=True,
        ),
        year=Count("ip_address", filter=Q(visited_on__year=today.year), distinct=True),
        total=Count("ip_address", distinct=True),
        online=Count(
            "ip_address",
            filter=Q(
                last_seen__gte=now - timedelta(minutes=settings.VISITOR_ONLINE_MINUTES)
            ),
            distinct=True,
        ),
    )
    return {"visitor_stats": stats}
