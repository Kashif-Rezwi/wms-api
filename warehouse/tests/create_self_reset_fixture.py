"""Explicit local-only fixture for portable UI self-reset tests; never called by seed."""
import os
import re

from django.conf import settings

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.management.base import CommandError
from django.db import transaction

from warehouse.models import Profile

path = os.environ.get('SQLITE_PATH', '')
if not path or path == ':memory:' or getattr(settings, 'PRODUCTION', False):
    raise CommandError('Select an isolated local SQLite file with SQLITE_PATH; production is forbidden.')
username = os.environ.get('SELF_RESET_ADMIN_USERNAME', '')
password = os.environ.get('SELF_RESET_ADMIN_PASSWORD', '')
if not username.startswith('pw_self_reset_') or not re.fullmatch(r'[A-Za-z0-9_.@+-]{3,150}', username):
    raise CommandError('SELF_RESET_ADMIN_USERNAME must start with pw_self_reset_ and be at most 150 characters.')
if username in {os.environ.get(f'EVAL_{role}_USERNAME') for role in ('ADMIN', 'AUDITOR', 'TECHNICIAN')}:
    raise CommandError('Never use an evaluator demo account for this fixture.')
if not 12 <= len(password) <= 128 or any(character.isspace() for character in password):
    raise CommandError('Supply a disposable SELF_RESET_ADMIN_PASSWORD: 12–128 characters, no whitespace.')
User = get_user_model()
with transaction.atomic():
    if User.objects.filter(username=username).exists():
        raise CommandError('Fixture username already exists; choose a new unique test username.')
    user = User(username=username, is_active=True)
    validate_password(password, user)
    user.set_password(password)
    user.save()
    Profile.objects.create(user=user, role=Profile.Role.ADMIN)
print('Created one non-demo self-reset test admin in the explicitly selected local database.')
