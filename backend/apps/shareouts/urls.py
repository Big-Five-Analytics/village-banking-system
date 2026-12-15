from django.urls import path

from . import views

G = "groups/<uuid:group_id>/"
C = G + "cycles/<uuid:cycle_id>/"

urlpatterns = [
    path(C + "shareout/", views.ShareOutView.as_view()),
    path(C + "shareout/prepare/", views.PrepareShareOutView.as_view()),
    path(C + "complete/", views.CompleteCycleView.as_view()),
    path(G + "shareouts/<uuid:batch_id>/approve/", views.ApproveShareOutView.as_view()),
    path(G + "shareout-statements/<uuid:statement_id>/payout/", views.RecordPayoutView.as_view()),
    path(G + "shareout-statements/<uuid:statement_id>/confirm/", views.ConfirmPayoutView.as_view()),
]
