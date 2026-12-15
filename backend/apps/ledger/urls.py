from django.urls import path

from . import views

G = "groups/<uuid:group_id>/"

urlpatterns = [
    path(G + "ledger/trial-balance/", views.TrialBalanceView.as_view()),
    path(G + "ledger/journal/", views.JournalView.as_view()),
    path(G + "cycles/<uuid:cycle_id>/expenses/", views.ExpenseListView.as_view()),
    path(G + "audit/", views.GroupAuditView.as_view()),
]
