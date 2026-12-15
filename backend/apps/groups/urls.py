from django.urls import path

from . import views

G = "groups/<uuid:group_id>/"

urlpatterns = [
    path("groups/", views.GroupListView.as_view()),
    path(G, views.GroupDetailView.as_view()),
    path(G + "members/", views.MemberListView.as_view()),
    path(G + "members/<uuid:membership_id>/roles/", views.MemberRolesView.as_view()),
    path(G + "members/<uuid:membership_id>/roles/<str:role>/", views.MemberRolesView.as_view()),
    path(G + "members/<uuid:membership_id>/remove/", views.RemoveMemberView.as_view()),
    path(G + "leave/", views.LeaveGroupView.as_view()),
    path(G + "invitations/", views.InvitationListView.as_view()),
    path(G + "invitations/<uuid:invitation_id>/revoke/", views.RevokeInvitationView.as_view()),
    path("invitations/validate/", views.ValidateInvitationView.as_view()),
    path(G + "membership-requests/", views.GroupMembershipRequestsView.as_view()),
    path(G + "membership-requests/submit/", views.SubmitMembershipRequestView.as_view()),
    path(G + "membership-requests/<uuid:request_id>/approve/", views.DecideMembershipRequestView.as_view(decision="approve")),
    path(G + "membership-requests/<uuid:request_id>/reject/", views.DecideMembershipRequestView.as_view(decision="reject")),
    path("membership-requests/mine/", views.MyMembershipRequestsView.as_view()),
    path("membership-requests/<uuid:request_id>/withdraw/", views.WithdrawMembershipRequestView.as_view()),
]
