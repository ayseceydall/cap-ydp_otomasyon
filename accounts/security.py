"""Giriş denemesi sınırı (hesap kilidi)."""

from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .models import LoginAttempt


def client_ip(request):
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")

    if forwarded:
        return forwarded.split(",")[0].strip() or None

    return request.META.get("REMOTE_ADDR") or None


def _window_start():
    return timezone.now() - timedelta(
        minutes=settings.LOGIN_LOCKOUT_MINUTES
    )


def _recent_failures(**filters):
    """Pencere içindeki, son başarılı girişten sonraki hatalı denemeler."""
    attempts = LoginAttempt.objects.filter(
        created_at__gte=_window_start(),
        **filters,
    )
    last_success = (
        attempts.filter(successful=True)
        .order_by("-created_at")
        .values_list("created_at", flat=True)
        .first()
    )
    failures = attempts.filter(successful=False)

    if last_success:
        failures = failures.filter(created_at__gt=last_success)

    return failures.count()


def is_locked_out(username, ip_address):
    username = (username or "").strip().lower()

    if username and _recent_failures(
        username=username
    ) >= settings.LOGIN_MAX_FAILURES_PER_USER:
        return True

    if ip_address and _recent_failures(
        ip_address=ip_address
    ) >= settings.LOGIN_MAX_FAILURES_PER_IP:
        return True

    return False


def record_attempt(username, ip_address, successful):
    LoginAttempt.objects.create(
        username=(username or "").strip().lower()[:150],
        ip_address=ip_address,
        successful=successful,
    )
