"""
Remove data which is not required any more
"""
import time
from datetime import timedelta
from importlib import import_module

from django.conf import settings
from django.utils import timezone

from .models import FailedLogin, Poll

INTERVAL = 24 * 60 * 60
_last_run = None


def cleanup():
    """
    Returns the number of votes whose address was removed
    """
    now = timezone.now()
    FailedLogin.objects.filter(
        date__lt=now - timedelta(seconds=settings.LOGIN_LIMIT_SECONDS)).delete()
    import_module(settings.SESSION_ENGINE).SessionStore.clear_expired()
    # The votes of one address can still be found using poll_source
    return Poll.objects.filter(
        poll_ip__isnull=False,
        poll_date__lt=now - timedelta(days=settings.IP_RETENTION_DAYS)).update(poll_ip=None)


def cleanup_if_due():
    """
    Called for every vote, so there is no need to set up a cron job
    """
    global _last_run
    if _last_run is None or time.monotonic() - _last_run > INTERVAL:
        _last_run = time.monotonic()
        cleanup()
