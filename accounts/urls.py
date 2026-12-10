from django.urls import path
from .views import OwnPasswordChangeView, RoleBasedLoginView
from django.contrib.auth.views import LogoutView

urlpatterns = [
    path(
        "giris/",
        RoleBasedLoginView.as_view(),
        name="login",
    ),
    path(
        "sifre-degistir/",
        OwnPasswordChangeView.as_view(),
        name="password_change",
    ),
    path(
        "cikis/",
        LogoutView.as_view(next_page="login"),
        name="logout",
    ),
]