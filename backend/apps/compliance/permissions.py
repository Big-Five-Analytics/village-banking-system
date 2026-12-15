from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission

from .services import outstanding_documents


class HasAcceptedCurrentTerms(BasePermission):
    """Blocks API use until the user has accepted the current platform documents (FR-PRIV-002)."""

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return True  # IsAuthenticated decides
        if outstanding_documents(user):
            raise PermissionDenied(
                {"code": "TERMS_ACCEPTANCE_REQUIRED", "message": "Please review and accept the updated legal documents"}
            )
        return True
