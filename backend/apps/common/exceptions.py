"""Stable error contract (SDD 10.4):

{"error": {"code": "LOAN_CAPACITY_EXCEEDED", "message": "...", "request_id": "...", "details": {...}}}
"""

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework import exceptions as drf
from rest_framework.response import Response

from .models import ImmutableRecordError


class DomainError(Exception):
    """A business rule refused the request."""

    status_code = 400

    def __init__(self, code: str, message: str, *, status: int | None = None, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}
        if status is not None:
            self.status_code = status


class Conflict(DomainError):
    status_code = 409


class NotFound(DomainError):
    status_code = 404

    def __init__(self, what: str = "Resource"):
        super().__init__("NOT_FOUND", f"{what} not found")


class Forbidden(DomainError):
    status_code = 403

    def __init__(self, message: str = "You do not have permission to do this", code: str = "FORBIDDEN"):
        super().__init__(code, message)


_DRF_CODES = {
    drf.NotAuthenticated: "NOT_AUTHENTICATED",
    drf.AuthenticationFailed: "AUTHENTICATION_FAILED",
    drf.PermissionDenied: "FORBIDDEN",
    drf.NotFound: "NOT_FOUND",
    drf.MethodNotAllowed: "METHOD_NOT_ALLOWED",
    drf.Throttled: "RATE_LIMITED",
    drf.ValidationError: "VALIDATION_ERROR",
    drf.ParseError: "MALFORMED_REQUEST",
    drf.UnsupportedMediaType: "UNSUPPORTED_MEDIA_TYPE",
}


def _body(request, code: str, message: str, details=None) -> dict:
    return {
        "error": {
            "code": code,
            "message": message,
            "request_id": getattr(request, "request_id", None),
            "details": details or {},
        }
    }


def exception_handler(exc, context):
    from rest_framework.views import exception_handler as drf_exception_handler  # avoid import cycle

    request = context.get("request")
    if isinstance(exc, DomainError):
        return Response(_body(request, exc.code, exc.message, exc.details), status=exc.status_code)
    if isinstance(exc, ImmutableRecordError):
        return Response(_body(request, "IMMUTABLE_RECORD", str(exc)), status=409)
    if isinstance(exc, Http404):
        exc = drf.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = drf.PermissionDenied()

    response = drf_exception_handler(exc, context)
    if response is None:
        return None
    code = next((c for cls, c in _DRF_CODES.items() if isinstance(exc, cls)), "ERROR")
    if code == "FORBIDDEN" and isinstance(getattr(exc, "detail", None), dict) and "code" in exc.detail:
        # Permission classes may attach their own code, e.g. TERMS_ACCEPTANCE_REQUIRED.
        return Response(
            _body(request, str(exc.detail["code"]), str(exc.detail.get("message", ""))), status=response.status_code
        )
    if isinstance(exc, drf.ValidationError):
        message = "Some fields need attention"
        details = {"fields": response.data}
    else:
        message = str(getattr(exc, "detail", "Request failed"))
        details = {}
    response.data = _body(request, code, message, details)
    return response
