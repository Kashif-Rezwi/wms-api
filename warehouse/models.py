import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

LOCATION_CODES = tuple(f"{column}{row}" for row in range(1, 6) for column in "ABCDE")


class Profile(models.Model):
    class Role(models.TextChoices):
        ADMIN = "admin", "Admin"
        AUDITOR = "auditor", "Auditor"
        TECHNICIAN = "technician", "Technician"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    role = models.CharField(max_length=10, choices=Role.choices)
    version = models.PositiveBigIntegerField(default=0)
    demo_key = models.CharField(max_length=10, null=True, blank=True, unique=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(role__in=("admin", "auditor", "technician")),
                                   name="profile_valid_role"),
            models.CheckConstraint(condition=Q(demo_key__isnull=True) | Q(
                demo_key__in=("admin", "auditor", "technician")), name="profile_valid_demo_key"),
        ]


class WarehouseState(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    revision = models.PositiveBigIntegerField(default=0)
    initial_stock_initialized = models.BooleanField(default=False)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(id=1), name="state_singleton")]


class Location(models.Model):
    code = models.CharField(max_length=2, primary_key=True)
    warehouse_state = models.ForeignKey(WarehouseState, on_delete=models.PROTECT, default=1)
    version = models.PositiveBigIntegerField(default=0)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.CheckConstraint(condition=Q(code__in=LOCATION_CODES), name="location_valid_code"),
            models.CheckConstraint(condition=Q(warehouse_state_id=1), name="location_single_state"),
        ]


class Pallet(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    location = models.OneToOneField(Location, on_delete=models.PROTECT, related_name="pallet")
    pallet_number = models.CharField(max_length=100, unique=True)
    barcode = models.CharField(max_length=100, unique=True)
    item_name = models.CharField(max_length=200)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1),
                                                     MaxValueValidator(1_000_000_000)])
    loaded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=~Q(location_id="A1"), name="pallet_not_at_transfer"),
            models.CheckConstraint(condition=Q(quantity__gte=1, quantity__lte=1_000_000_000),
                                   name="pallet_quantity_range"),
            models.CheckConstraint(condition=~Q(pallet_number="") & ~Q(barcode="") & ~Q(item_name=""),
                                   name="pallet_required_text"),
        ]


class Shuttle(models.Model):
    class Status(models.TextChoices):
        IDLE = "idle", "Idle"
        CHARGING = "charging", "Charging"
        FAULT = "fault", "Fault"

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    identifier = models.CharField(max_length=100)
    status = models.CharField(max_length=8, choices=Status.choices)
    battery_percent = models.PositiveSmallIntegerField(validators=[MaxValueValidator(100)])

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="shuttle_singleton"),
            models.CheckConstraint(condition=Q(status__in=("idle", "charging", "fault")),
                                   name="shuttle_valid_status"),
            models.CheckConstraint(condition=Q(battery_percent__gte=0, battery_percent__lte=100),
                                   name="shuttle_battery_range"),
        ]
