"""Coherent stock snapshots and serialized immediate pallet transfers."""
import uuid

from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response

from .authentication import ExpiringTokenAuthentication
from .auth_views import AuthAPIView
from .errors import ContractError
from .models import LOCATION_CODES, Location, Pallet, Profile, Shuttle, WarehouseState
from .permissions import CanMutateStock


def snapshot():
    """One statement observes revision, positions, and pallets at one DB instant."""
    rows = list(Location.objects.order_by("code").values(
        "code", "version", "warehouse_state__revision",
        "warehouse_state__initial_stock_initialized", "pallet__id", "pallet__pallet_number",
        "pallet__barcode", "pallet__item_name", "pallet__quantity", "pallet__loaded_at"))
    if ({row["code"] for row in rows} != set(LOCATION_CODES)
            or any(not row["warehouse_state__initial_stock_initialized"] for row in rows)):
        raise ContractError("not_ready", "Warehouse initialization is incomplete.", 503)
    by_code = {row["code"]: row for row in rows}
    locations = []
    occupied = 0
    for code in LOCATION_CODES:
        row = by_code[code]
        pallet = None
        if row["pallet__id"] is not None:
            occupied += 1
            pallet = {name: row[f"pallet__{name}"] for name in (
                "id", "pallet_number", "barcode", "item_name", "quantity", "loaded_at")}
        locations.append({"code": code, "version": row["version"], "pallet": pallet})
    return {"revision": rows[0]["warehouse_state__revision"], "server_time": timezone.now(),
            "counts": {"occupied": occupied, "free": 24 - occupied, "capacity": 24},
            "locations": locations}


def validated(data, fields):
    if not isinstance(data, dict):
        raise ValidationError({"non_field_errors": ["Expected a JSON object."]})
    errors = {name: ["Unknown field."] for name in data if name not in fields}
    result = {}
    for name, rule in fields.items():
        value = data.get(name)
        if name not in data:
            errors[name] = ["This field is required."]
            continue
        try:
            if isinstance(rule, tuple):
                if type(value) is not int or not rule[0] <= value <= rule[1]:
                    raise ValueError
            elif rule == "uuid":
                if not isinstance(value, str):
                    raise ValueError
                value = uuid.UUID(value.strip())
            else:
                if not isinstance(value, str):
                    raise ValueError
                value = value.strip()
                if rule == "location":
                    value = value.upper()
                    if value not in LOCATION_CODES or value == "A1":
                        raise ValueError
                elif not 1 <= len(value) <= rule:
                    raise ValueError
            result[name] = value
        except (ValueError, AttributeError):
            errors[name] = ["Provide a valid value." if rule != "location"
                            else "Choose a storage location A2–E5; A1 is transfer-only."]
    if errors:
        raise ValidationError(errors)
    return result


def lock_and_recheck(request):
    # The first data statement within atomic is a write, including on SQLite.
    if WarehouseState.objects.filter(pk=1).update(revision=F("revision") + 1) != 1:
        raise ContractError("not_ready", "Warehouse initialization is incomplete.", 503)
    # A disable/reset/replacement while this request waited must take effect.
    user, _ = ExpiringTokenAuthentication().authenticate_credentials(request.auth.key)
    if user.profile.role not in (Profile.Role.ADMIN, Profile.Role.TECHNICIAN):
        raise PermissionDenied()


def stock_changed():
    return ContractError("stock_changed", "This location changed. Refresh before a new operation.", 409)


class WarehouseView(AuthAPIView):
    def get(self, request):
        return Response({"data": snapshot()})


class LoadView(AuthAPIView):
    permission_classes = [CanMutateStock]

    def post(self, request):
        data = validated(request.data, {
            "destination": "location", "location_version": (0, 9_223_372_036_854_775_807),
            "pallet_number": 100, "barcode": 100, "item_name": 200,
            "quantity": (1, 1_000_000_000)})
        try:
            with transaction.atomic():
                lock_and_recheck(request)
                try:
                    location = Location.objects.get(pk=data["destination"])
                except Location.DoesNotExist:
                    raise NotFound() from None
                if (location.version != data["location_version"]
                        or Pallet.objects.filter(location=location).exists()):
                    raise stock_changed()
                if Pallet.objects.filter(Q(pallet_number=data["pallet_number"])
                                         | Q(barcode=data["barcode"])).exists():
                    raise ContractError("identifier_in_use", "Pallet number or barcode is already in use.", 409)
                Pallet.objects.create(location=location, **{name: data[name] for name in (
                    "pallet_number", "barcode", "item_name", "quantity")})
                location.version += 1
                location.save(update_fields=["version"])
                result = snapshot()
        except IntegrityError:
            # This handler runs only after atomic has rolled back both counters.
            raise ContractError("identifier_in_use", "Pallet number or barcode is already in use.", 409) from None
        return Response({"data": result}, status=201)


class UnloadView(AuthAPIView):
    permission_classes = [CanMutateStock]

    def post(self, request):
        data = validated(request.data, {"location": "location", "pallet_id": "uuid",
                                      "location_version": (0, 9_223_372_036_854_775_807)})
        with transaction.atomic():
            lock_and_recheck(request)
            try:
                location = Location.objects.get(pk=data["location"])
            except Location.DoesNotExist:
                raise NotFound() from None
            pallet = Pallet.objects.filter(location=location).first()
            if (location.version != data["location_version"] or pallet is None
                    or pallet.pk != data["pallet_id"]):
                raise stock_changed()
            pallet.delete()
            location.version += 1
            location.save(update_fields=["version"])
            result = snapshot()
        return Response({"data": result})


class ShuttleView(AuthAPIView):
    def get(self, request):
        try:
            shuttle = Shuttle.objects.get(pk=1)
        except Shuttle.DoesNotExist:
            raise ContractError("not_ready", "Shuttle initialization is incomplete.", 503) from None
        return Response({"data": {"identifier": shuttle.identifier, "status": shuttle.status,
                                  "battery_percent": shuttle.battery_percent}})
