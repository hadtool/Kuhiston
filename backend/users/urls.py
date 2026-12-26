from django.urls import path

from . import views

app_name = "users"

urlpatterns = [
    path("signup/", views.signup, name="signup"),
    path("login/", views.login_view, name="login"),
    path("code/", views.code, name="code"),
    path("security/", views.security, name="security"),
    path("security/password/", views.password, name="password"),
    path("security/code/", views.second_factor_page, name="second_factor"),
    path("security/code/off/", views.second_factor_off, name="second_factor_off"),
    path("security/logout/", views.logout_others, name="logout_others"),
    path("email/", views.email, name="email"),
    path("delete/", views.delete, name="delete"),
    path("password/", views.PasswordReset.as_view(), name="password_reset"),
    path("password/<uidb64>/<token>/", views.PasswordResetConfirm.as_view(), name="password_reset_confirm"),
    path("logout/", views.logout_view, name="logout"),
]