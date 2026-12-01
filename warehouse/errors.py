"""Shared JSON errors; never turn an unavailable database into a sign-out."""
from django.db import DatabaseError
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework import exceptions
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler


class ContractError(exceptions.APIException):
    def __init__(self, code, message, status):
        self.status_code = status
        self.contract_code = code
        super().__init__(message, code=code)


def exception_handler(exc, context):
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()
    if isinstance(exc, DatabaseError):
        code = "db_busy" if "locked" in str(exc).lower() else "service_unavailable"
        return Response({"error": {"code": code, "message": "Service temporarily unavailable."}},
                        status=503, headers={"Cache-Control": "no-store"})
    response = drf_exception_handler(exc, context)
    if response is None:
        return Response({"error": {"code": "internal_error", "message": "An internal error occurred."}},
                        status=500, headers={"Cache-Control": "no-store"})
    fields = None
    if isinstance(exc, ContractError):
        code, message = exc.contract_code, str(exc.detail)
    elif isinstance(exc, exceptions.ValidationError):
        code, message, fields = "validation_error", "Check the supplied fields.", exc.detail
    elif isinstance(exc, exceptions.ParseError):
        code, message = "validation_error", "Request must contain valid JSON."
    elif isinstance(exc, exceptions.NotAuthenticated):
        code, message = "not_authenticated", "Authentication is required."
    elif isinstance(exc, exceptions.AuthenticationFailed):
        code = "token_expired" if exc.get_codes() == "token_expired" else "invalid_token"
        message = "Token has expired." if code == "token_expired" else "Invalid token."
    elif isinstance(exc, exceptions.PermissionDenied):
        code, message = "forbidden", "Permission denied."
    elif isinstance(exc, exceptions.Throttled):
        code, message = "rate_limited", "Too many login attempts. Try again later."
    elif isinstance(exc, exceptions.NotFound):
        code, message = "not_found", "Resource not found."
    else:
        code, message = getattr(exc, "default_code", "request_error"), str(exc.detail)
    error = {"code": code, "message": message}
    if fields is not None:
        error["fields"] = fields
    response.data = {"error": error}
    response["Cache-Control"] = "no-store"
    if response.status_code == 401:
        response["WWW-Authenticate"] = "Token"
    return response
