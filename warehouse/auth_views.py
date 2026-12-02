import re

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.authtoken.models import Token

from .authentication import presented_token_key, token_expires_at
from .errors import ContractError
from .models import Profile
from .throttling import LoginThrottle


def user_summary(user, profile):
    return {"id": user.pk, "username": user.username, "role": profile.role,
            "is_active": user.is_active, "version": profile.version}


def login_credentials(data):
    if not isinstance(data, dict):
        raise ValidationError({"non_field_errors": ["Expected a JSON object."]})
    errors = {key: ["Unknown field."] for key in data if key not in ("username", "password")}
    for name in ("username", "password"):
        if name not in data:
            errors[name] = ["This field is required."]
        elif not isinstance(data[name], str) or data[name] == "":
            errors[name] = ["Provide a nonempty string."]
    if not errors and not re.fullmatch(r"[A-Za-z0-9_.@+-]{3,150}", data["username"].strip()):
        errors["username"] = ["Provide a valid username."]
    if errors:
        raise ValidationError(errors)
    return data["username"].strip(), data["password"]


def invalid_credentials():
    return ContractError("invalid_credentials", "Invalid username or password.", 401)


class AuthAPIView(APIView):
    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response


class LoginView(AuthAPIView):
    authentication_classes = []  # A stale token cannot prevent a new login.
    permission_classes = [AllowAny]
    throttle_classes = [LoginThrottle]

    def post(self, request):
        username, password = login_credentials(request.data)
        User = get_user_model()
        try:
            user = User.objects.get(username=username)
        except User.DoesNotExist:
            # Match Django's dummy hash work for an unknown username.
            User().set_password(password)
            raise invalid_credentials() from None
        captured_hash = user.password
        # No upgrade setter: verification must not write before the Profile lock.
        password_valid = check_password(password, captured_hash)
        if not password_valid or not user.is_active:
            raise invalid_credentials()
        with transaction.atomic():
            # First data statement is a write: safe on SQLite and PostgreSQL.
            if Profile.objects.filter(user_id=user.pk).update(version=F("version")) != 1:
                raise invalid_credentials()
            profile = Profile.objects.get(user_id=user.pk)
            current = User.objects.get(pk=user.pk)
            if (not current.is_active or current.password != captured_hash
                    or profile.role not in Profile.Role.values):
                raise invalid_credentials()
            current.last_login = timezone.now()
            current.save(update_fields=["last_login"])
            Token.objects.filter(user=current).delete()
            token = Token.objects.create(user=current)
            data = {"token": token.key, "expires_at": token_expires_at(token),
                    "user": user_summary(current, profile)}
        return Response({"data": data})


class MeView(AuthAPIView):
    def get(self, request):
        return Response({"data": user_summary(request.user, request.user.profile)})


class LogoutView(AuthAPIView):
    authentication_classes = []  # Expired/revoked/missing keys still yield 204.
    permission_classes = [AllowAny]

    def post(self, request):
        key = presented_token_key(request)
        if key is not None:
            # Only this key, never the user: an old logout cannot revoke a new login.
            with transaction.atomic():
                Token.objects.filter(key=key).delete()
        return Response(status=204)
