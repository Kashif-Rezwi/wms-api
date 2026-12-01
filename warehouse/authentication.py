from datetime import timedelta
import re

from django.utils import timezone
from rest_framework.authentication import TokenAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

from .models import Profile

TOKEN_LIFETIME = timedelta(hours=8)


def token_expires_at(token):
    return token.created + TOKEN_LIFETIME


def presented_token_key(request):
    """Logout ignores malformed/missing keys and never looks up by account."""
    try:
        parts = get_authorization_header(request).split()
        if len(parts) != 2 or parts[0].lower() != b"token":
            return None
        key = parts[1].decode("ascii")
    except UnicodeError:
        return None
    return key if re.fullmatch(r"[0-9a-f]{40}", key) else None


class ExpiringTokenAuthentication(TokenAuthentication):
    def authenticate(self, request):
        try:
            return super().authenticate(request)
        except UnicodeError:
            raise AuthenticationFailed("Invalid token.", code="invalid_token") from None

    def authenticate_credentials(self, key):
        model = self.get_model()
        if not re.fullmatch(r"[0-9a-f]{40}", key):
            raise AuthenticationFailed("Invalid token.", code="invalid_token")
        try:
            token = model.objects.select_related("user", "user__profile").get(key=key)
        except model.DoesNotExist:
            raise AuthenticationFailed("Invalid token.", code="invalid_token") from None
        if timezone.now() >= token_expires_at(token):
            raise AuthenticationFailed("Token has expired.", code="token_expired")
        user = token.user
        try:
            valid = user.is_active and user.profile.role in Profile.Role.values
        except Profile.DoesNotExist:
            valid = False
        if not valid:
            raise AuthenticationFailed("Invalid token.", code="invalid_token")
        return user, token
