import logging
from datetime import timedelta
from ipaddress import ip_address

from django.conf import settings
from django.db import DatabaseError
from django.utils import timezone

from .models import VisitorVisit

logger = logging.getLogger(__name__)


class VisitorTrackingMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
        self._last_cleanup_date = None

    def __call__(self, request):
        if self._should_track(request):
            visitor_ip = self._get_client_ip(request)
            if visitor_ip:
                try:
                    self._record_visit(visitor_ip)
                except DatabaseError:
                    logger.exception("Could not save visitor tracking data.")
        return self.get_response(request)

    def _should_track(self, request):
        if request.method != "GET":
            return False
        if request.path == "/admin" or request.path.startswith("/admin/"):
            return False
        if request.path in ("/favicon.ico", "/robots.txt"):
            return False
        return not any(
            request.path.startswith(prefix)
            for prefix in (settings.STATIC_URL, settings.MEDIA_URL)
        )

    @staticmethod
    def _get_client_ip(request):
        candidate = request.META.get("REMOTE_ADDR", "")
        if settings.VISITOR_TRUST_X_FORWARDED_FOR:
            forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR", "")
            if forwarded_for:
                candidate = forwarded_for.split(",", 1)[0].strip()
        try:
            return str(ip_address(candidate))
        except ValueError:
            return None

    def _record_visit(self, visitor_ip):
        now = timezone.now()
        today = timezone.localdate()
        VisitorVisit.objects.update_or_create(
            ip_address=visitor_ip,
            visited_on=today,
            defaults={"last_seen": now},
        )

        retention_days = settings.VISITOR_LOG_RETENTION_DAYS
        if retention_days and self._last_cleanup_date != today:
            cutoff_date = today - timedelta(days=retention_days - 1)
            VisitorVisit.objects.filter(visited_on__lt=cutoff_date).delete()
            self._last_cleanup_date = today
