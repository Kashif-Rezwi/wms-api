"""Reusable capability checks; authentication loads current account/profile data."""
from rest_framework.permissions import BasePermission

from .models import Profile


class CurrentRolePermission(BasePermission):
    allowed_roles = ()

    def has_permission(self, request, view):
        user = request.user
        if not user.is_authenticated or not user.is_active:
            return False
        try:
            return user.profile.role in self.allowed_roles
        except Profile.DoesNotExist:
            return False


class CanMutateStock(CurrentRolePermission):
    allowed_roles = (Profile.Role.ADMIN, Profile.Role.TECHNICIAN)


class CanViewDashboard(CurrentRolePermission):
    allowed_roles = (Profile.Role.ADMIN, Profile.Role.AUDITOR)


class CanManageUsers(CurrentRolePermission):
    allowed_roles = (Profile.Role.ADMIN,)
