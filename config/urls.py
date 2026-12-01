from django.urls import path

from warehouse.views import health, ready
from warehouse.auth_views import LoginView, LogoutView, MeView

urlpatterns = [
    path("health/", health, name="health"),
    path("ready/", ready, name="ready"),
    path("api/auth/login/", LoginView.as_view(), name="login"),
    path("api/auth/me/", MeView.as_view(), name="me"),
    path("api/auth/logout/", LogoutView.as_view(), name="logout"),
]
