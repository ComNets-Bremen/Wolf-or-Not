"""
Where does a request come from? Used to limit the number of votes and logins and to
find all votes of the same origin.
"""
import hashlib
import hmac
import ipaddress
import os
import secrets
from functools import lru_cache

from django.conf import settings


def parse_ip(value):
    """
    Returns an address object or None
    """
    try:
        ip = ipaddress.ip_address((value or "").strip().strip("[]"))
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


def client_ip(request):
    """
    Address of the client as string or None. Only the entries of X-Forwarded-For which
    were added by our own proxies are trustworthy, those are the last ones.
    """
    count = settings.TRUSTED_PROXY_COUNT
    if count > 0:
        entries = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")
        if len(entries) >= count:
            ip = parse_ip(entries[-count])
            if ip:
                return str(ip)
    ip = parse_ip(request.META.get("REMOTE_ADDR"))
    return str(ip) if ip else None


@lru_cache(maxsize=1)
def _key():
    """
    Key for the hashes. It is stored next to the database, as it has to be kept as long
    as the votes: With another key, old votes cannot be assigned to an address any more.
    """
    path = settings.SOURCE_KEY_FILE
    try:
        handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(handle, "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        key = f.read().strip()
    if len(key) < 32:
        raise RuntimeError(f"{path} does not contain a valid key")
    return key.encode()


def source_hash(ip):
    """
    Pseudonym of an address. IPv6 users usually have a complete /64 network, so all
    addresses of it get the same one.
    """
    if not ip:
        return ""
    address = parse_ip(ip)
    if address and address.version == 6:
        ip = str(ipaddress.ip_network((address, 64), strict=False))
    elif address:
        ip = str(address)
    return hmac.new(_key(), ip.encode(), hashlib.sha256).hexdigest()[:32]
