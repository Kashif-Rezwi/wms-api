from django.db import DatabaseError
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .models import LOCATION_CODES, Location, Shuttle, WarehouseState


def probe_response(payload, status=200):
    return Response(payload, status=status, headers={"Cache-Control": "no-store"})


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def health(request):
    """Process reachability only; deliberately performs no database queries."""
    return probe_response({"data": {"status": "active"}})


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def ready(request):
    try:
        initialized = WarehouseState.objects.filter(
            pk=1, initial_stock_initialized=True
        ).exists()
        complete = initialized and (
            Location.objects.filter(code__in=LOCATION_CODES, warehouse_state_id=1).count() == 25
            and Shuttle.objects.filter(pk=1).exists()
        )
    except DatabaseError:
        complete = False
    if not complete:
        return probe_response({"error": {"code": "not_ready",
                              "message": "Warehouse is not ready."}}, status=503)
    return probe_response({"data": {"status": "ready"}})
