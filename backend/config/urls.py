from django.db import connection
from django.http import JsonResponse
from django.urls import include, path

from apps.compliance import views as compliance_views


def health(request):
    """Liveness and database readiness for the load balancer (SDD 15)."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return JsonResponse({"status": "ok"})
    except Exception:
        return JsonResponse({"status": "database_unavailable"}, status=503)


api_v1 = [
    path("", include("apps.accounts.urls")),
    path("legal/current/", compliance_views.CurrentDocumentsView.as_view()),
    path("legal/accept/", compliance_views.AcceptDocumentsView.as_view()),
    path("", include("apps.groups.urls")),
    path("", include("apps.cycles.urls")),
    path("", include("apps.payments.urls")),
    path("", include("apps.loans.urls")),
    path("", include("apps.shareouts.urls")),
    path("", include("apps.ledger.urls")),
    path("", include("apps.chat.urls")),
    path("", include("apps.notifications.urls")),
]

urlpatterns = [
    path("health/", health),
    path("api/v1/", include(api_v1)),
]
