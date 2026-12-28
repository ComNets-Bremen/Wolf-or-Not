"""
Slow down password guessing for all login forms
"""
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.signals import user_login_failed
from django.core.exceptions import PermissionDenied
from django.dispatch import receiver
from django.utils import timezone

from .sources import client_ip, source_hash


def _is_locked(source):
    from .models import FailedLogin
    since = timezone.now() - timedelta(seconds=settings.LOGIN_LIMIT_SECONDS)
    return FailedLogin.objects.filter(
        source=source, date__gt=since).count() >= settings.LOGIN_LIMIT_COUNT


class ThrottledModelBackend(ModelBackend):
    """
    Refuses every login from an address with too many failures, even if the password is
    correct
    """
    def authenticate(self, request, username=None, password=None, **kwargs):
        if request is not None and _is_locked(source_hash(client_ip(request))):
            raise PermissionDenied()
        return super().authenticate(request, username=username, password=password, **kwargs)


@receiver(user_login_failed)
def remember_failed_login(sender, request=None, **kwargs):
    from .models import FailedLogin
    if request is None:
        return
    source = source_hash(client_ip(request))
    # Attempts during the lock do not extend it
    if not _is_locked(source):
        FailedLogin.objects.create(source=source)
