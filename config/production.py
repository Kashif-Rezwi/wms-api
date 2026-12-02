"""Fail closed before selecting any hosted database or trusting proxy headers."""
import re

from django.core.exceptions import ImproperlyConfigured


def production_mode(environment):
    mode = environment.get('DJANGO_ENVIRONMENT', 'local')
    if mode not in ('local', 'production'):
        raise ImproperlyConfigured('DJANGO_ENVIRONMENT must be local or production.')
    return mode == 'production'


def production_security(environment, secret_key, debug, allowed_hosts):
    if debug:
        raise ImproperlyConfigured('Production requires DJANGO_DEBUG=false.')
    if (len(secret_key) < 50 or len(set(secret_key)) < 5
            or secret_key.startswith('django-insecure-')
            or 'local-evaluation-only' in secret_key or 'replace-with' in secret_key):
        raise ImproperlyConfigured('Production requires a private random DJANGO_SECRET_KEY of at least 50 characters.')
    if (not environment.get('DJANGO_ALLOWED_HOSTS') or not allowed_hosts
            or any(not re.fullmatch(r'[A-Za-z0-9.-]+', host) for host in allowed_hosts)):
        raise ImproperlyConfigured('Production requires explicit exact DJANGO_ALLOWED_HOSTS without wildcards or URLs.')
    if environment.get('DJANGO_TRUST_PROXY_HTTPS') != 'true':
        raise ImproperlyConfigured('Production requires DJANGO_TRUST_PROXY_HTTPS=true behind a trusted HTTPS proxy that sets X-Forwarded-Proto.')
    return {
        'SECURE_PROXY_SSL_HEADER': ('HTTP_X_FORWARDED_PROTO', 'https'),
        'SECURE_SSL_REDIRECT': True,
        # Render health checks accept redirects as healthy. Keep real probe status.
        'SECURE_REDIRECT_EXEMPT': [r'^health/$', r'^ready/$'],
        'SESSION_COOKIE_SECURE': True,
        'CSRF_COOKIE_SECURE': True,
        # Short initial HSTS; no subdomains/preload ownership is assumed.
        'SECURE_HSTS_SECONDS': 3600,
        'SECURE_HSTS_INCLUDE_SUBDOMAINS': False,
        'SECURE_HSTS_PRELOAD': False,
    }
