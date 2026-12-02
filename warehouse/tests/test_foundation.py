import io
import os
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, IntegrityError, transaction
from django.test import SimpleTestCase, TestCase, override_settings

from config.database import database_config
from warehouse.models import Location, Pallet, Profile, Shuttle, WarehouseState

CREDENTIALS = {
    "EVAL_ADMIN_USERNAME": "test_admin",
    "EVAL_ADMIN_PASSWORD": "test-admin-only-password",
    "EVAL_AUDITOR_USERNAME": "test_auditor",
    "EVAL_AUDITOR_PASSWORD": "test-auditor-only-password",
    "EVAL_TECHNICIAN_USERNAME": "test_technician",
    "EVAL_TECHNICIAN_PASSWORD": "test-technician-only-password",
}


def run_seed():
    call_command("seed_demo", stdout=io.StringIO())


class DatabaseSelectionTests(SimpleTestCase):
    def test_explicit_sqlite_wins_over_hosted_url(self):
        config = database_config({"SQLITE_PATH": "/tmp/isolated.sqlite3",
                                  "DATABASE_URL": "not-even-a-valid-url"}, Path("/api"))
        self.assertEqual(config["ENGINE"], "django.db.backends.sqlite3")
        self.assertEqual(config["NAME"], "/tmp/isolated.sqlite3")

    def test_relative_sqlite_is_relative_to_application(self):
        config = database_config({"SQLITE_PATH": "local.sqlite3"}, Path("/api"))
        self.assertEqual(config["NAME"], "/api/local.sqlite3")

    def test_empty_sqlite_does_not_fall_through_to_hosted_database(self):
        with self.assertRaises(ImproperlyConfigured):
            database_config({"SQLITE_PATH": "", "DATABASE_URL": "postgres://ignored/db"}, Path("/api"))

    def test_hosted_configuration_selects_postgres_and_ssl(self):
        config = database_config({"DATABASE_URL": "postgresql://example:placeholder@localhost/wms"},
                                 Path("/api"))
        self.assertEqual(config["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(config["OPTIONS"]["sslmode"], "require")

    def test_hosted_url_cannot_select_sqlite(self):
        with self.assertRaises(ImproperlyConfigured):
            database_config({"DATABASE_URL": "sqlite:///unexpected.sqlite3"}, Path("/api"))


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class SeedTests(TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, CREDENTIALS)
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def test_fresh_seed_and_supplied_credentials(self):
        run_seed()
        self.assertEqual(Location.objects.count(), 25)
        self.assertEqual(Pallet.objects.count(), 8)
        self.assertEqual(Shuttle.objects.count(), 1)
        self.assertEqual(Profile.objects.count(), 3)
        self.assertTrue(WarehouseState.objects.get().initial_stock_initialized)
        self.assertFalse(Pallet.objects.filter(location_id="A1").exists())
        self.assertEqual(Shuttle.objects.get().battery_percent, 82)
        self.assertEqual(list(Pallet.objects.order_by("pallet_number").values_list(
            "location_id", flat=True)), ["A2", "A3", "B1", "B2", "C3", "D4", "E1", "E5"])
        for role in Profile.Role.values:
            profile = Profile.objects.get(demo_key=role)
            self.assertEqual(profile.role, role)
            self.assertEqual(profile.user.username, CREDENTIALS[f"EVAL_{role.upper()}_USERNAME"])
            self.assertTrue(profile.user.check_password(CREDENTIALS[f"EVAL_{role.upper()}_PASSWORD"]))
            self.assertTrue(profile.user.is_active)

    def test_repeat_preserves_live_stock_and_unrelated_records(self):
        run_seed()
        original = Pallet.objects.get(pallet_number="DEMO-01")
        Pallet.objects.filter(pk=original.pk).update(quantity=987, item_name="Changed live item")
        Location.objects.filter(pk="A2").update(version=7)
        WarehouseState.objects.update(revision=11)
        Shuttle.objects.update(battery_percent=13, status="charging")
        outsider = get_user_model().objects.create_user(username="unrelated_user", password="ordinary")
        Profile.objects.create(user=outsider, role="auditor")
        Pallet.objects.create(location_id="B3", pallet_number="ORDINARY", barcode="ORDINARY-BC",
                              item_name="Ordinary stock", quantity=42)
        Location.objects.get(pk="E4").delete()  # Missing empty structural row is repaired.
        before_users = list(get_user_model().objects.order_by("pk").values())
        before_stock = list(Pallet.objects.order_by("pk").values())
        run_seed()
        self.assertEqual(list(get_user_model().objects.order_by("pk").values()), before_users)
        self.assertEqual(list(Pallet.objects.order_by("pk").values()), before_stock)
        self.assertEqual(Location.objects.count(), 25)
        self.assertEqual(Location.objects.get(pk="A2").version, 7)
        self.assertEqual(WarehouseState.objects.get().revision, 11)
        self.assertEqual(Shuttle.objects.get().battery_percent, 13)
        self.assertEqual(Shuttle.objects.get().status, "charging")

    def test_missing_each_required_value_fails_without_writes(self):
        for name in CREDENTIALS:
            with self.subTest(variable=name), patch.dict(os.environ, {name: ""}):
                with self.assertRaises(CommandError):
                    run_seed()
                self.assertFalse(WarehouseState.objects.exists())
                self.assertEqual(get_user_model().objects.count(), 0)

    def test_duplicate_usernames_fail_without_writes(self):
        with patch.dict(os.environ, {"EVAL_AUDITOR_USERNAME": CREDENTIALS["EVAL_ADMIN_USERNAME"]}):
            with self.assertRaisesMessage(CommandError, "distinct"):
                run_seed()
        self.assertEqual(get_user_model().objects.count(), 0)
        self.assertFalse(WarehouseState.objects.exists())

    def test_last_account_collision_rolls_back_earlier_accounts_and_singleton(self):
        outsider = get_user_model().objects.create_user(
            username=CREDENTIALS["EVAL_TECHNICIAN_USERNAME"], password="not-a-demo-account")
        with self.assertRaisesMessage(CommandError, "unrelated account"):
            run_seed()
        self.assertEqual(list(get_user_model().objects.values_list("pk", flat=True)), [outsider.pk])
        self.assertEqual(Profile.objects.count(), 0)
        self.assertFalse(WarehouseState.objects.exists())
        self.assertEqual(Location.objects.count(), 0)
        self.assertEqual(Pallet.objects.count(), 0)
        self.assertEqual(Shuttle.objects.count(), 0)

    def test_stock_collision_rolls_back_setup_and_preserves_existing_data(self):
        state = WarehouseState.objects.create()
        Location.objects.create(code="A2", warehouse_state=state)
        pallet = Pallet.objects.create(location_id="A2", pallet_number="EXISTING",
                                       barcode="EXISTING-BC", item_name="Existing", quantity=1)
        with self.assertRaisesMessage(CommandError, "empty warehouse"):
            run_seed()
        state.refresh_from_db()
        self.assertFalse(state.initial_stock_initialized)
        self.assertEqual(list(Pallet.objects.values_list("pk", flat=True)), [pallet.pk])
        self.assertEqual(Location.objects.count(), 1)
        self.assertEqual(get_user_model().objects.count(), 0)
        self.assertEqual(Shuttle.objects.count(), 0)

    def test_supplied_password_is_not_subject_to_new_user_policy(self):
        with patch.dict(os.environ, {"EVAL_ADMIN_PASSWORD": "x"}):
            run_seed()
        self.assertTrue(Profile.objects.get(demo_key="admin").user.check_password("x"))

    def test_repeat_can_update_owned_account_credentials(self):
        run_seed()
        old_user_id = Profile.objects.get(demo_key="admin").user_id
        with patch.dict(os.environ, {"EVAL_ADMIN_USERNAME": "renamed_admin",
                                     "EVAL_ADMIN_PASSWORD": "changed-password"}):
            run_seed()
        profile = Profile.objects.get(demo_key="admin")
        self.assertEqual(profile.user_id, old_user_id)
        self.assertEqual(profile.user.username, "renamed_admin")
        self.assertTrue(profile.user.check_password("changed-password"))
        self.assertEqual(profile.version, 1)

    def test_matching_seed_password_does_not_upgrade_an_existing_hash(self):
        run_seed()
        before = list(get_user_model().objects.order_by("pk").values_list("password", flat=True))
        with override_settings(PASSWORD_HASHERS=[
            "django.contrib.auth.hashers.PBKDF2PasswordHasher",
            "django.contrib.auth.hashers.MD5PasswordHasher",
        ]):
            run_seed()
        after = list(get_user_model().objects.order_by("pk").values_list("password", flat=True))
        self.assertEqual(after, before)


class ProbeTests(TestCase):
    def seed(self):
        with patch.dict(os.environ, CREDENTIALS), override_settings(
            PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"]
        ):
            run_seed()

    def test_health_is_public_uncached_and_does_not_read_database(self):
        with self.assertNumQueries(0):
            response = self.client.get("/health/", HTTP_AUTHORIZATION="Token stale-token")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"data": {"status": "active"}})
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_readiness_before_and_after_initialization(self):
        response = self.client.get("/ready/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "not_ready")
        self.seed()
        response = self.client.get("/ready/", HTTP_AUTHORIZATION="Token expired")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"data": {"status": "ready"}})
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_readiness_rejects_missing_structure(self):
        self.seed()
        Location.objects.get(pk="E4").delete()
        self.assertEqual(self.client.get("/ready/").status_code, 503)

    def test_readiness_rejects_missing_shuttle(self):
        self.seed()
        Shuttle.objects.all().delete()
        self.assertEqual(self.client.get("/ready/").status_code, 503)

    def test_readiness_handles_database_failure_without_details(self):
        with patch("warehouse.views.WarehouseState.objects.filter", side_effect=DatabaseError("private")):
            response = self.client.get("/ready/")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private", response.content.decode())

    @override_settings(CORS_ALLOWED_ORIGINS=["http://localhost:5173"])
    def test_health_supports_only_configured_cross_origin(self):
        allowed = self.client.get("/health/", HTTP_ORIGIN="http://localhost:5173")
        denied = self.client.get("/health/", HTTP_ORIGIN="http://untrusted.invalid")
        self.assertEqual(allowed["Access-Control-Allow-Origin"], "http://localhost:5173")
        self.assertNotIn("Access-Control-Allow-Origin", denied)


class DatabaseConstraintTests(TestCase):
    def setUp(self):
        self.state = WarehouseState.objects.create()
        for code in ("A1", "A2", "A3"):
            Location.objects.create(code=code, warehouse_state=self.state)

    def assert_rejected(self, operation):
        with self.assertRaises(IntegrityError), transaction.atomic():
            operation()

    def test_location_singletons_and_counters_are_constrained(self):
        self.assert_rejected(lambda: WarehouseState.objects.create(pk=2))
        self.assert_rejected(lambda: Location.objects.create(code="Z9", warehouse_state=self.state))
        self.assert_rejected(lambda: Location.objects.filter(pk="A2").update(version=-1))
        self.assert_rejected(lambda: WarehouseState.objects.update(revision=-1))

    def test_pallet_transfer_quantity_uniqueness_and_required_fields(self):
        values = {"location_id": "A2", "pallet_number": "P-1", "barcode": "BC-1",
                  "item_name": "Test item", "quantity": 1}
        for invalid in ({"location_id": "A1"}, {"quantity": 0},
                        {"quantity": 1_000_000_001}, {"item_name": ""}):
            with self.subTest(invalid=invalid):
                self.assert_rejected(lambda: Pallet.objects.create(**(values | invalid)))
        Pallet.objects.create(**values)
        for duplicate in ({"pallet_number": "P-2", "barcode": "BC-2"},
                          {"location_id": "A3", "barcode": "BC-2"},
                          {"location_id": "A3", "pallet_number": "P-2"}):
            with self.subTest(duplicate=duplicate):
                self.assert_rejected(lambda: Pallet.objects.create(**(values | duplicate)))

    def test_shuttle_and_role_enums_and_battery_are_constrained(self):
        for invalid in ({"id": 2}, {"battery_percent": 101}, {"status": "moving"}):
            with self.subTest(invalid=invalid):
                self.assert_rejected(lambda: Shuttle.objects.create(**(
                    {"identifier": "SH-01", "status": "idle", "battery_percent": 82} | invalid)))
        user = get_user_model().objects.create(username="ordinary")
        self.assert_rejected(lambda: Profile.objects.create(user=user, role="unknown"))
