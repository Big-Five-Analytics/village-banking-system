from django.urls import path

from . import views

G = "groups/<uuid:group_id>/"

urlpatterns = [
    path(G + "cycles/<uuid:cycle_id>/payments/", views.PaymentListView.as_view()),
    path(G + "payments/<uuid:payment_id>/verify/", views.VerifyPaymentView.as_view()),
    path(G + "payments/<uuid:payment_id>/reject/", views.RejectPaymentView.as_view()),
    path(G + "payments/<uuid:payment_id>/reverse/", views.ReversePaymentView.as_view()),
    path(G + "payments/<uuid:payment_id>/evidence/", views.PaymentEvidenceView.as_view()),
]
