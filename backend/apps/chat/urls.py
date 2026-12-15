from django.urls import path

from . import views

C = "groups/<uuid:group_id>/chat/"

urlpatterns = [
    path(C + "messages/", views.MessagesView.as_view()),
    path(C + "announcements/", views.AnnouncementsView.as_view()),
    path(C + "read/", views.MarkReadView.as_view()),
    path(C + "messages/<uuid:message_id>/report/", views.ReportMessageView.as_view()),
    path(C + "messages/<uuid:message_id>/hide/", views.ModerateMessageView.as_view(action="hide")),
    path(C + "messages/<uuid:message_id>/restore/", views.ModerateMessageView.as_view(action="restore")),
    path(C + "reports/", views.ReportListView.as_view()),
    path(C + "reports/<uuid:report_id>/dismiss/", views.DismissReportView.as_view()),
]
