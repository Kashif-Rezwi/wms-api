from django.urls import path

from warehouse.admin_views import UsersView, UserDetailView, ResetPasswordView

from warehouse.dashboard_views import DashboardView
from warehouse.views import health, ready
from warehouse.auth_views import LoginView, LogoutView, MeView
from warehouse.stock_views import WarehouseView, LoadView, UnloadView, ShuttleView

urlpatterns = [
    path("api/users/", UsersView.as_view(), name="users"),
    path("api/users/<int:user_id>/", UserDetailView.as_view(), name="user-detail"),
    path("api/users/<int:user_id>/reset-password/", ResetPasswordView.as_view(), name="reset-password"),
    path("api/dashboard/", DashboardView.as_view(), name="dashboard"),
    path("api/warehouse/", WarehouseView.as_view(), name="warehouse"),
    path("api/warehouse/load/", LoadView.as_view(), name="load"),
    path("api/warehouse/unload/", UnloadView.as_view(), name="unload"),
    path("api/shuttle/", ShuttleView.as_view(), name="shuttle"),
    path("health/", health, name="health"),
    path("ready/", ready, name="ready"),
    path("api/auth/login/", LoginView.as_view(), name="login"),
    path("api/auth/me/", MeView.as_view(), name="me"),
    path("api/auth/logout/", LogoutView.as_view(), name="logout"),
]
