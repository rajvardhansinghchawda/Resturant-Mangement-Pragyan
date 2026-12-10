"""Auth routes. ``auth_urlpatterns`` serve tenant hosts and the admin host;
``tenant_only_urlpatterns`` exist only on tenant hosts."""

from django.urls import path

from apps.shared.identity import views

auth_urlpatterns = [
    path("api/v1/auth/csrf", views.CsrfView.as_view(), name="auth-csrf"),
    path("api/v1/auth/login", views.LoginView.as_view(), name="auth-login"),
    path("api/v1/auth/logout", views.LogoutView.as_view(), name="auth-logout"),
    path("api/v1/auth/me", views.MeView.as_view(), name="auth-me"),
    path(
        "api/v1/auth/password/reset",
        views.PasswordResetRequestView.as_view(),
        name="auth-password-reset",
    ),
    path(
        "api/v1/auth/password/reset/confirm",
        views.PasswordResetConfirmView.as_view(),
        name="auth-password-reset-confirm",
    ),
    path(
        "api/v1/auth/password/change",
        views.PasswordChangeView.as_view(),
        name="auth-password-change",
    ),
]

tenant_only_urlpatterns = [
    path("api/v1/auth/pin", views.PinView.as_view(), name="auth-pin"),
    path("api/v1/tenant/context", views.TenantContextView.as_view(), name="tenant-context"),
]
