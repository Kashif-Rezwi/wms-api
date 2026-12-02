"""Small, versioned account administration with shared writer lock ordering."""
import re

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import F
from rest_framework.authtoken.models import Token
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response

from .authentication import ExpiringTokenAuthentication
from .auth_views import AuthAPIView, user_summary
from .errors import ContractError
from .models import Profile, WarehouseState
from .permissions import CanManageUsers


def fields(data, required, optional=()):
    if not isinstance(data, dict):
        raise ValidationError({'non_field_errors': ['Expected a JSON object.']})
    errors = {key: ['Unknown field.'] for key in data if key not in (*required, *optional)}
    errors.update({key: ['This field is required.'] for key in required if key not in data})
    if errors:
        raise ValidationError(errors)
    return dict(data)


def version(value):
    if type(value) is not int or not 0 <= value <= 9_223_372_036_854_775_807:
        raise ValidationError({'expected_version': ['Provide a nonnegative integer.']})


def role(value):
    if value not in (Profile.Role.AUDITOR, Profile.Role.TECHNICIAN):
        raise ValidationError({'role': ['Choose auditor or technician.']})


def password(value, user=None):
    if (not isinstance(value, str) or not 12 <= len(value) <= 128
            or any(character.isspace() for character in value)):
        raise ValidationError({'password': ['Use 12–128 characters without whitespace.']})
    try:
        validate_password(value, user=user)
    except DjangoValidationError as exc:
        raise ValidationError({'password': exc.messages}) from None


def lock_actor(request):
    # First transaction data SQL is a write, including on a fresh SQLite connection.
    if WarehouseState.objects.filter(pk=1).update(revision=F('revision')) != 1:
        raise ContractError('not_ready', 'Warehouse initialization is incomplete.', 503)
    actor, _ = ExpiringTokenAuthentication().authenticate_credentials(request.auth.key)
    if actor.profile.role != Profile.Role.ADMIN:
        raise PermissionDenied()
    return actor


def lock_target(user_id, expected_version):
    # Match login/seed ordering. The Profile write serializes reset versus login.
    if Profile.objects.filter(user_id=user_id).update(version=F('version')) != 1:
        raise NotFound()
    profile = Profile.objects.select_for_update().get(user_id=user_id)
    user = get_user_model().objects.select_for_update().get(pk=user_id)
    if profile.version != expected_version:
        raise ContractError('stale_user', 'This account changed. Refresh before a new edit.', 409)
    return user, profile


class UsersView(AuthAPIView):
    permission_classes = [CanManageUsers]

    def get(self, request):
        profiles = Profile.objects.select_related('user').order_by('user_id')
        return Response({'data': {'users': [user_summary(profile.user, profile) for profile in profiles]}})

    def post(self, request):
        data = fields(request.data, ('username', 'password', 'role'))
        username = data['username']
        if not isinstance(username, str) or not re.fullmatch(r'[A-Za-z0-9_.@+-]{3,150}', username.strip()):
            raise ValidationError({'username': ['Use 3–150 ASCII letters, digits or _.@+-.']})
        role(data['role'])
        user = get_user_model()(username=username.strip(), is_active=True)
        password(data['password'], user)
        user.set_password(data['password'])
        try:
            with transaction.atomic():
                lock_actor(request)
                if get_user_model().objects.filter(username=user.username).exists():
                    raise ContractError('identifier_in_use', 'Username is already in use.', 409)
                user.save()
                profile = Profile.objects.create(user=user, role=data['role'])
                result = user_summary(user, profile)
        except IntegrityError:
            raise ContractError('identifier_in_use', 'Username is already in use.', 409) from None
        return Response({'data': result}, status=201)


class UserDetailView(AuthAPIView):
    permission_classes = [CanManageUsers]

    def patch(self, request, user_id):
        data = fields(request.data, ('expected_version',), ('role', 'is_active'))
        version(data['expected_version'])
        if not any(key in data for key in ('role', 'is_active')):
            raise ValidationError({'non_field_errors': ['Supply at least one change.']})
        if 'role' in data:
            role(data['role'])
        if 'is_active' in data and type(data['is_active']) is not bool:
            raise ValidationError({'is_active': ['Provide a boolean.']})
        with transaction.atomic():
            actor = lock_actor(request)
            user, profile = lock_target(user_id, data['expected_version'])
            next_role = data.get('role', profile.role)
            next_active = data.get('is_active', user.is_active)
            removes_admin = profile.role == Profile.Role.ADMIN and user.is_active and (
                next_role != Profile.Role.ADMIN or not next_active)
            if (user.pk == actor.pk and (not next_active or next_role != Profile.Role.ADMIN)
                    or removes_admin and Profile.objects.filter(role=Profile.Role.ADMIN, user__is_active=True).count() <= 1):
                raise ContractError('protected_admin', 'You cannot remove your own access or the last active admin.', 409)
            profile.role = next_role
            profile.version += 1
            profile.save(update_fields=['role', 'version'])
            user.is_active = next_active
            user.save(update_fields=['is_active'])
            if not next_active:
                Token.objects.filter(user=user).delete()
            result = user_summary(user, profile)
        return Response({'data': result})


class ResetPasswordView(AuthAPIView):
    permission_classes = [CanManageUsers]

    def post(self, request, user_id):
        data = fields(request.data, ('expected_version', 'password'))
        version(data['expected_version'])
        password(data['password'])
        with transaction.atomic():
            lock_actor(request)
            user, profile = lock_target(user_id, data['expected_version'])
            password(data['password'], user)
            user.set_password(data['password'])
            user.save(update_fields=['password'])
            profile.version += 1
            profile.save(update_fields=['version'])
            Token.objects.filter(user=user).delete()
            result = user_summary(user, profile)
        return Response({'data': result})
