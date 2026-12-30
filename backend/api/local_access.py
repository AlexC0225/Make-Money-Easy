"""Authenticate a personal workspace by its local transport on every request."""
from ipaddress import ip_address
from re import fullmatch
from secrets import compare_digest, token_urlsafe
from tempfile import NamedTemporaryFile
from pathlib import Path

from fastapi import FastAPI, Request

from backend.config import get_settings


def initialize_local_proxy(app: FastAPI, key_file: Path | None):
    # Compose uses a dedicated volume, writable only by the API and read-only
    # in the frontend. Replace the secret atomically on each API startup.
    if key_file is None:
        return
    key = token_urlsafe(32)
    with NamedTemporaryFile(dir=key_file.parent, delete=False) as temporary:
        temporary.write(key.encode('ascii'))
    try:
        Path(temporary.name).replace(key_file)
    finally:
        Path(temporary.name).unlink(missing_ok=True)
    app.state.local_proxy_key = key


def local_personal_request(request: Request) -> bool:
    settings = get_settings()
    headers = request.headers
    if not settings.personal_access_enabled or headers.getlist('x-mme-request') != ['1']:
        return False
    # A loopback peer alone also includes local reverse proxies. Never trust
    # caller-supplied forwarding information or arbitrary Host values.
    if any(name in ('forwarded', 'x-real-ip', 'x-mme-remote') or name.startswith('x-forwarded-')
           for name in headers):
        return False
    hosts = headers.getlist('host')
    if len(hosts) != 1 or not fullmatch(r'(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?', hosts[0].lower()):
        return False
    if headers.getlist('origin') not in ([], [f'{request.url.scheme}://{hosts[0]}']):
        return False
    if headers.getlist('sec-fetch-site') not in ([], ['same-origin']):
        return False
    keys = headers.getlist('x-mme-local-proxy')
    if settings.local_proxy_key_file is not None:
        key = getattr(request.app.state, 'local_proxy_key', None)
        return bool(key and len(keys) == 1 and compare_digest(keys[0].encode(), key.encode()))
    if keys or request.client is None:
        return False
    try:
        peer = ip_address(request.client.host)
    except ValueError:
        return False
    return peer.is_loopback
