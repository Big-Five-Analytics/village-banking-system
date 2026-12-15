from django.urls import path

from . import views

G = "groups/<uuid:group_id>/"
C = G + "cycles/<uuid:cycle_id>/"
P = C + "periods/<uuid:period_id>/"

urlpatterns = [
    path(G + "rules/", views.RuleVersionListView.as_view()),
    path(G + "rules/defaults/", views.RuleDefaultsView.as_view()),
    path(G + "rules/<uuid:version_id>/", views.RuleVersionDetailView.as_view()),
    path(G + "rules/<uuid:version_id>/publish/", views.PublishRuleVersionView.as_view()),
    path(G + "cycles/", views.CycleListView.as_view()),
    path(C, views.CycleDetailView.as_view()),
    path(C + "accept-rules/", views.AcceptCycleRulesView.as_view()),
    path(C + "activate/", views.ActivateCycleView.as_view()),
    path(C + "start-closing/", views.StartClosingView.as_view()),
    path(C + "obligations/", views.ObligationsView.as_view()),
    path(C + "my-summary/", views.MyCycleSummaryView.as_view()),
    path(P + "close/", views.ClosePeriodView.as_view()),
    path(P + "declaration/", views.MyDeclarationView.as_view()),
    path(P + "declarations/", views.PeriodDeclarationsView.as_view()),
]
