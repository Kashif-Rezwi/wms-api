from datetime import datetime, timedelta, timezone as datetime_timezone
import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.db import OperationalError
from django.http import Http404
from django.test import TestCase, SimpleTestCase, override_settings
from django.urls import include, path
from django.utils.dateparse import parse_datetime
from rest_framework.authtoken.models import Token
from rest_framework.response import Response
from rest_framework.test import APIClient
from rest_framework.views import APIView

from warehouse.errors import exception_handler
from warehouse.models import Profile
from warehouse.permissions import CanManageUsers, CanMutateStock, CanViewDashboard
from warehouse.throttling import LoginThrottle
from .test_foundation import CREDENTIALS, run_seed


# Test-only capability views, not implementations of later business endpoints.
class StockCapability(APIView):
    permission_classes = [CanMutateStock]

    def get(self, request):
        return Response({"data": {"allowed": True}})


class DashboardCapability(StockCapability):
    permission_classes = [CanViewDashboard]


class UsersCapability(StockCapability):
    permission_classes = [CanManageUsers]


urlpatterns = [
    path("", include("config.urls")),
    path("test-capabilities/stock/", StockCapability.as_view()),
    path("test-capabilities/dashboard/", DashboardCapability.as_view()),
    path("test-capabilities/users/", UsersCapability.as_view()),
]

ISSUED = datetime(2026, 12, 1, 12, tzinfo=datetime_timezone.utc)


@override_settings(
    ROOT_URLCONF=__name__,
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
)
class AuthenticationTests(TestCase):
    def setUp(self):
        cache.clear()
        environment = patch.dict(os.environ, CREDENTIALS)
        environment.start()
        self.addCleanup(environment.stop)
        self.addCleanup(cache.clear)
        run_seed()
        self.client = APIClient()
        self.profile = Profile.objects.get(demo_key="admin")
        self.user = self.profile.user

    def login(self, **overrides):
        values = {"username": CREDENTIALS["EVAL_ADMIN_USERNAME"],
                  "password": CREDENTIALS["EVAL_ADMIN_PASSWORD"]}
        values.update(overrides)
        return self.client.post("/api/auth/login/", values, format="json")

    def token(self):
        response = self.login()
        self.assertEqual(response.status_code, 200)
        return response.json()["data"]["token"]

    def me(self, key):
        return self.client.get("/api/auth/me/", HTTP_AUTHORIZATION=f"Token {key}")

    def capability(self, key, capability):
        return self.client.get(f"/test-capabilities/{capability}/",
                               HTTP_AUTHORIZATION=f"Token {key}")

    def test_login_returns_only_the_contract_and_records_last_login(self):
        with patch("django.utils.timezone.now", return_value=ISSUED):
            response = self.login()
        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(set(data), {"token", "expires_at", "user"})
        self.assertEqual(set(data["user"]), {"id", "username", "role", "is_active", "version"})
        self.assertEqual(data["user"]["role"], "admin")
        self.assertEqual(parse_datetime(data["expires_at"]), ISSUED + timedelta(hours=8))
        token = Token.objects.get(user=self.user)
        self.assertEqual(token.key, data["token"])
        self.assertEqual(token.created, ISSUED)
        self.user.refresh_from_db()
        self.assertEqual(self.user.last_login, ISSUED)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.version, 0)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertFalse(response.cookies)

    def test_bad_password_unknown_and_inactive_users_share_one_error(self):
        bad = self.login(password="incorrect")
        unknown = self.login(username="missing_user")
        get_user_model().objects.filter(pk=self.user.pk).update(is_active=False)
        inactive = self.login()
        for response in (bad, unknown, inactive):
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json(), bad.json())
            self.assertEqual(response.json()["error"]["code"], "invalid_credentials")
            self.assertEqual(response["WWW-Authenticate"], "Token")
        self.assertEqual(Token.objects.count(), 0)

    def test_missing_profile_cannot_login(self):
        self.profile.delete()
        response = self.login()
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"]["code"], "invalid_credentials")
        self.assertEqual(Token.objects.count(), 0)

    def test_login_rejects_missing_unknown_and_incorrect_field_types(self):
        good = {"username": self.user.username, "password": CREDENTIALS["EVAL_ADMIN_PASSWORD"]}
        for data in ({}, [], {"username": self.user.username}, good | {"role": "admin"},
                     good | {"username": True}, good | {"password": 123},
                     good | {"password": ""}, good | {"username": "  "}):
            with self.subTest(data_type=type(data).__name__):
                response = self.client.post("/api/auth/login/", data, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["error"]["code"], "validation_error")
                self.assertIn("fields", response.json()["error"])
        self.assertEqual(Token.objects.count(), 0)

    def test_malformed_json_has_a_sanitized_validation_error(self):
        response = self.client.post("/api/auth/login/", '{"username":', content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "validation_error")

    def test_username_is_trimmed_but_case_sensitive(self):
        self.assertEqual(self.login(username=f"  {self.user.username}  ").status_code, 200)
        self.assertEqual(self.login(username=self.user.username.upper()).status_code, 401)

    def test_password_is_not_trimmed_and_seed_password_policy_is_preserved(self):
        self.user.set_password(" x ")
        self.user.save(update_fields=["password"])
        self.assertEqual(self.login(password=" x ").status_code, 200)
        self.assertEqual(self.login(password="x").status_code, 401)

    def test_login_bypasses_a_stale_authorization_header(self):
        response = self.client.post("/api/auth/login/", {
            "username": self.user.username, "password": CREDENTIALS["EVAL_ADMIN_PASSWORD"]},
            format="json", HTTP_AUTHORIZATION="Token " + "f" * 40)
        self.assertEqual(response.status_code, 200)

    def test_me_requires_authentication(self):
        response = self.client.get("/api/auth/me/")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"]["code"], "not_authenticated")
        self.assertEqual(response["WWW-Authenticate"], "Token")

    def test_me_returns_current_user_without_token_or_password(self):
        response = self.me(self.token())
        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(data, {"id": self.user.pk, "username": self.user.username,
                                "role": "admin", "is_active": True, "version": 0})
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_reads_never_extend_absolute_expiry(self):
        with patch("django.utils.timezone.now", return_value=ISSUED):
            key = self.token()
        for elapsed in (timedelta(hours=1), timedelta(hours=7, minutes=59)):
            with patch("django.utils.timezone.now", return_value=ISSUED + elapsed):
                self.assertEqual(self.me(key).status_code, 200)
            self.assertEqual(Token.objects.get(key=key).created, ISSUED)

    def test_expiry_boundary_is_eight_hours_including_restored_tokens(self):
        with patch("django.utils.timezone.now", return_value=ISSUED):
            key = self.token()
        with patch("django.utils.timezone.now", return_value=ISSUED + timedelta(hours=8) - timedelta(microseconds=1)):
            self.assertEqual(self.me(key).status_code, 200)
        with patch("django.utils.timezone.now", return_value=ISSUED + timedelta(hours=8)):
            response = self.me(key)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"]["code"], "token_expired")
        self.assertEqual(Token.objects.get(key=key).created, ISSUED)

    def test_invalid_and_malformed_tokens_return_401(self):
        for header in ("Token", "Token invalid", "Token a b", "Token " + "f" * 40,
                       "Token " + "\x00" * 40):
            with self.subTest(header_kind=header.split()[0]):
                response = self.client.get("/api/auth/me/", HTTP_AUTHORIZATION=header)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json()["error"]["code"], "invalid_token")

    def test_new_login_replaces_the_single_account_token(self):
        old = self.token()
        new = self.token()
        self.assertNotEqual(old, new)
        self.assertEqual(Token.objects.filter(user=self.user).count(), 1)
        self.assertEqual(self.me(old).status_code, 401)
        self.assertEqual(self.me(new).status_code, 200)

    def test_delayed_old_logout_cannot_delete_new_login_token(self):
        old = self.token()
        new = self.token()
        response = self.client.post("/api/auth/logout/", HTTP_AUTHORIZATION=f"Token {old}")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(self.me(new).status_code, 200)

    def test_logout_deletes_presented_key_and_has_no_body(self):
        key = self.token()
        response = self.client.post("/api/auth/logout/", HTTP_AUTHORIZATION=f"Token {key}")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        self.assertFalse(Token.objects.filter(key=key).exists())
        self.assertEqual(self.me(key).status_code, 401)
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_logout_is_idempotent_for_missing_unknown_and_malformed_keys(self):
        for header in ("", "Token " + "f" * 40, "Token", "Basic ignored", "Token a b"):
            response = self.client.post("/api/auth/logout/", HTTP_AUTHORIZATION=header)
            self.assertEqual(response.status_code, 204)

    def test_expired_or_inactive_token_can_still_be_logged_out(self):
        with patch("django.utils.timezone.now", return_value=ISSUED):
            key = self.token()
        get_user_model().objects.filter(pk=self.user.pk).update(is_active=False)
        with patch("django.utils.timezone.now", return_value=ISSUED + timedelta(hours=9)):
            response = self.client.post("/api/auth/logout/", HTTP_AUTHORIZATION=f"Token {key}")
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Token.objects.filter(key=key).exists())

    def test_logout_ignores_another_token_in_the_body(self):
        key = self.token()
        other = Token.objects.create(user=Profile.objects.get(demo_key="auditor").user)
        response = self.client.post("/api/auth/logout/", {"token": other.key}, format="json",
                                    HTTP_AUTHORIZATION=f"Token {key}")
        self.assertEqual(response.status_code, 204)
        self.assertTrue(Token.objects.filter(key=other.key).exists())

    def test_current_roles_are_enforced_with_no_staff_or_superuser_bypass(self):
        expected = {"admin": (200, 200, 200), "auditor": (403, 200, 403),
                    "technician": (200, 403, 403)}
        for role in Profile.Role.values:
            user = Profile.objects.get(demo_key=role).user
            get_user_model().objects.filter(pk=user.pk).update(is_staff=True, is_superuser=True)
            key = Token.objects.create(user=user).key
            for name, status in zip(("stock", "dashboard", "users"), expected[role]):
                with self.subTest(role=role, capability=name):
                    response = self.capability(key, name)
                    self.assertEqual(response.status_code, status)
                    if status == 403:
                        self.assertEqual(response.json()["error"]["code"], "forbidden")

    def test_role_change_uses_same_token_with_current_permissions(self):
        key = self.token()
        Profile.objects.filter(pk=self.profile.pk).update(role="auditor", version=1)
        response = self.me(key)
        self.assertEqual(response.json()["data"]["role"], "auditor")
        self.assertEqual(response.json()["data"]["version"], 1)
        self.assertEqual(self.capability(key, "stock").status_code, 403)
        self.assertEqual(self.capability(key, "dashboard").status_code, 200)
        self.assertTrue(Token.objects.filter(key=key).exists())

    def test_activation_and_profile_are_checked_on_each_protected_request(self):
        key = self.token()
        get_user_model().objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertEqual(self.me(key).status_code, 401)
        get_user_model().objects.filter(pk=self.user.pk).update(is_active=True)
        self.profile.delete()
        self.assertEqual(self.me(key).status_code, 401)

    def test_unchanged_password_seed_preserves_token_creation_and_validity(self):
        key = self.token()
        created = Token.objects.get(key=key).created
        self.user.refresh_from_db()
        original_password = self.user.password
        run_seed()
        token = Token.objects.get(user=self.user)
        self.assertEqual((token.key, token.created), (key, created))
        self.user.refresh_from_db()
        self.assertEqual(self.user.password, original_password)
        self.assertEqual(self.me(key).status_code, 200)

    def test_database_failure_is_retryable_and_does_not_invalidate_token(self):
        key = self.token()
        with patch("rest_framework.authtoken.models.Token.objects.select_related",
                   side_effect=OperationalError("unavailable")):
            response = self.me(key)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "service_unavailable")
        self.assertTrue(Token.objects.filter(key=key).exists())
        self.assertEqual(self.me(key).status_code, 200)

    def test_failed_login_write_rolls_back_replacement_and_last_login(self):
        key = self.token()
        self.user.refresh_from_db()
        previous_login = self.user.last_login
        with patch("warehouse.auth_views.Token.objects.create", side_effect=OperationalError("database is locked")):
            response = self.login()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "db_busy")
        self.assertTrue(Token.objects.filter(key=key).exists())
        self.user.refresh_from_db()
        self.assertEqual(self.user.last_login, previous_login)
        self.assertEqual(self.me(key).status_code, 200)

    def test_sixty_attempts_per_peer_ip_and_retry_after_without_header_spoofing(self):
        with patch.object(LoginThrottle, "timer", staticmethod(lambda: 1000)):
            for attempt in range(60):
                response = self.client.post("/api/auth/login/", {"username": "missing_user", "password": "x"},
                                            format="json", REMOTE_ADDR="192.0.2.1",
                                            HTTP_X_FORWARDED_FOR=f"198.51.100.{attempt}")
                self.assertEqual(response.status_code, 401)
            blocked = self.client.post("/api/auth/login/", {}, format="json", REMOTE_ADDR="192.0.2.1")
            self.assertEqual(blocked.status_code, 429)
            self.assertEqual(blocked.json()["error"]["code"], "rate_limited")
            self.assertEqual(blocked["Retry-After"], "60")
            other = self.client.post("/api/auth/login/", {"username": "missing_user", "password": "x"},
                                     format="json", REMOTE_ADDR="192.0.2.2")
            self.assertEqual(other.status_code, 401)
        with patch.object(LoginThrottle, "timer", staticmethod(lambda: 1061)):
            self.assertEqual(self.client.post("/api/auth/login/", {}, format="json",
                                             REMOTE_ADDR="192.0.2.1").status_code, 400)


class ErrorEnvelopeTests(SimpleTestCase):
    def test_standard_django_exceptions_keep_contract_codes(self):
        for exception, status, code in ((Http404("private"), 404, "not_found"),
                                        (DjangoPermissionDenied("private"), 403, "forbidden")):
            response = exception_handler(exception, {})
            self.assertEqual(response.status_code, status)
            self.assertEqual(response.data["error"]["code"], code)
            self.assertNotIn("private", str(response.data))

    def test_unexpected_failure_is_sanitized(self):
        response = exception_handler(RuntimeError("private"), {})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.data["error"]["code"], "internal_error")
        self.assertNotIn("private", str(response.data))
