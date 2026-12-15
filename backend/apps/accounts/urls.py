from django.urls import path

from . import views

urlpatterns = [
    path("auth/csrf/", views.CsrfView.as_view()),
    path("auth/register/", views.RegisterView.as_view()),
    path("auth/login/", views.LoginView.as_view()),
    path("auth/logout/", views.LogoutView.as_view()),
    path("auth/logout-everywhere/", views.LogoutEverywhereView.as_view()),
    path("auth/phone/send-code/", views.SendPhoneCodeView.as_view()),
    path("auth/phone/verify/", views.VerifyPhoneView.as_view()),
    path("auth/password-reset/request/", views.PasswordResetRequestView.as_view()),
    path("auth/password-reset/confirm/", views.PasswordResetConfirmView.as_view()),
    path("users/me/", views.MeView.as_view()),
]
