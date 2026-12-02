import os
import re
import uuid

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection, transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.authtoken.models import Token

from warehouse.models import LOCATION_CODES, Location, Pallet, Profile, Shuttle, WarehouseState

INITIAL_LOCATIONS = ("A2", "A3", "B1", "B2", "C3", "D4", "E1", "E5")


def credentials_from_environment():
    credentials = []
    for role in Profile.Role.values:
        prefix = f"EVAL_{role.upper()}"
        username = os.environ.get(f"{prefix}_USERNAME", "").strip()
        password = os.environ.get(f"{prefix}_PASSWORD", "")
        if not username or not password:
            raise CommandError(f"Set nonempty {prefix}_USERNAME and {prefix}_PASSWORD.")
        if not re.fullmatch(r"[A-Za-z0-9_.@+-]{3,150}", username):
            raise CommandError(f"{prefix}_USERNAME must follow the documented username policy.")
        credentials.append((role, username, password))
    if len({username for _, username, _ in credentials}) != 3:
        raise CommandError("The three EVAL usernames must be distinct.")
    return credentials


def prepare_account(role, username, password):
    User = get_user_model()
    profile = Profile.objects.filter(demo_key=role).only("pk", "user_id").first()
    if profile is None:
        if User.objects.filter(username=username).exists():
            raise CommandError("A supplied demo username belongs to an unrelated account.")
        user = User(username=username)
        user.set_password(password)
        user.save()
        Profile.objects.create(user=user, role=role, demo_key=role)
        return

    # The global state lock is held. Match the account lock order used by
    # later login/reset handlers: Profile, then User, then Token.
    Profile.objects.filter(pk=profile.pk).update(version=F("version"))
    profile.refresh_from_db()
    user = User.objects.get(pk=profile.user_id)
    if User.objects.filter(username=username).exclude(pk=user.pk).exists():
        raise CommandError("A supplied demo username belongs to another account.")
    # No upgrade setter here: matching seed passwords must not rehash accounts.
    password_changed = not check_password(password, user.password)
    changed = (password_changed or user.username != username or not user.is_active
               or profile.role != role)
    if changed:
        user.username = username
        user.is_active = True
        if password_changed:
            user.set_password(password)
        user.save(update_fields=["username", "is_active", "password"])
        profile.role = role
        profile.version += 1
        profile.save(update_fields=["role", "version"])
        if password_changed:
            Token.objects.filter(user=user).delete()


def seed(credentials):
    # This is the first data statement, before any reads. An absent singleton
    # cannot be locked; the insert is conflict-safe and rolls back with setup.
    table = connection.ops.quote_name(WarehouseState._meta.db_table)
    with connection.cursor() as cursor:
        cursor.execute(
            f"INSERT INTO {table} (id, revision, initial_stock_initialized) "
            "VALUES (%s, %s, %s) ON CONFLICT (id) DO NOTHING",
            [1, 0, False],
        )
    if WarehouseState.objects.filter(pk=1).update(revision=F("revision")) != 1:
        raise CommandError("Warehouse singleton could not be locked.")
    state = WarehouseState.objects.get(pk=1)
    for role, username, password in credentials:
        prepare_account(role, username, password)
    for code in LOCATION_CODES:
        Location.objects.get_or_create(code=code, defaults={"warehouse_state": state})
    Shuttle.objects.get_or_create(pk=1, defaults={
        "identifier": "SH-01", "status": Shuttle.Status.IDLE, "battery_percent": 82,
    })
    if not state.initial_stock_initialized:
        if Pallet.objects.exists():
            raise CommandError("Initial stock requires an empty warehouse; no data was replaced.")
        loaded_at = timezone.now()
        Pallet.objects.bulk_create([
            Pallet(id=uuid.UUID(f"00000000-0000-4000-8000-{index:012d}"),
                   location_id=code, pallet_number=f"DEMO-{index:02d}",
                   barcode=f"DEMO-BC-{index:02d}", item_name=f"Synthetic item {index:02d}",
                   quantity=index * 10, loaded_at=loaded_at)
            for index, code in enumerate(INITIAL_LOCATIONS, 1)
        ])
        state.initial_stock_initialized = True
        state.save(update_fields=["initial_stock_initialized"])


class Command(BaseCommand):
    help = "Atomically prepare demo-owned accounts and initialize warehouse data once."

    def handle(self, *args, **options):
        credentials = credentials_from_environment()
        try:
            with transaction.atomic():
                seed(credentials)
        except DatabaseError as exc:
            raise CommandError(
                "Demo setup failed and was rolled back; check migrations or retry after lock contention."
            ) from exc
        self.stdout.write(self.style.SUCCESS("Demo setup complete; existing live data preserved."))
