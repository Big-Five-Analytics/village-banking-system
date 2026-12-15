from django.urls import path

from . import views

G = "groups/<uuid:group_id>/"
C = G + "cycles/<uuid:cycle_id>/"

urlpatterns = [
    path(C + "lending-capacity/", views.CapacityView.as_view()),
    path(C + "loan-applications/", views.ApplicationListView.as_view()),
    path(C + "loans/", views.LoanListView.as_view()),
    path(G + "loan-applications/<uuid:application_id>/approve/", views.DecideApplicationView.as_view(decision="approve")),
    path(G + "loan-applications/<uuid:application_id>/reject/", views.DecideApplicationView.as_view(decision="reject")),
    path(G + "loan-applications/<uuid:application_id>/withdraw/", views.WithdrawApplicationView.as_view()),
    path(G + "loans/<uuid:loan_id>/", views.LoanDetailView.as_view()),
    path(G + "loans/<uuid:loan_id>/disburse/", views.DisburseLoanView.as_view()),
    path(G + "loans/<uuid:loan_id>/cancel/", views.CancelLoanView.as_view()),
]
