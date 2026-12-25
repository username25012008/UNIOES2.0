from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView
from .views import ChangePasswordView, GetUserInfoView, LoginView, LogoutView
from .views_reset import PasswordResetConfirm, PasswordResetRequest, TelegramWebhook


class RefreshView(TokenRefreshView):
    throttle_scope = "refresh"


urlpatterns = [
    path("login/", LoginView.as_view()),
    path("logout/", LogoutView.as_view()),
    path("refresh/", RefreshView.as_view()),
    path("change-password/", ChangePasswordView.as_view()),
    path("getUserInfo/", GetUserInfoView.as_view()),
    path("password-reset/request/", PasswordResetRequest.as_view()),
    path("password-reset/confirm/", PasswordResetConfirm.as_view()),
    path("telegram/webhook/", TelegramWebhook.as_view()),
]