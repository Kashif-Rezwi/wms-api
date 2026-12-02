import os
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient
from warehouse.models import Profile, WarehouseState
from .test_foundation import CREDENTIALS, run_seed

PASSWORD = 'Disposable-Test!account-784'
REPLACEMENT = 'Replacement-Test!account-932'


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class AdministrationTests(TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, CREDENTIALS); environment.start()
        self.addCleanup(environment.stop); self.addCleanup(cache.clear); cache.clear()
        run_seed()
        self.admin = Profile.objects.get(demo_key='admin')
        self.client = APIClient()
        self.admin_key = Token.objects.create(user=self.admin.user).key
        self.client.credentials(HTTP_AUTHORIZATION='Token '+self.admin_key)

    def create(self, **changes):
        data = dict(username='ordinary_test_user', password=PASSWORD, role='technician')
        data.update(changes)
        return self.client.post('/api/users/', data, format='json')

    def patch_user(self, user_id, **changes):
        return self.client.patch(f'/api/users/{user_id}/', changes, format='json')

    def reset(self, user_id, version=0, password=REPLACEMENT):
        return self.client.post(f'/api/users/{user_id}/reset-password/',
                                dict(expected_version=version, password=password), format='json')

    def login(self, username, password):
        return APIClient().post('/api/auth/login/', dict(username=username, password=password), format='json')

    def test_create_list_and_strict_password_policy(self):
        response = self.create()
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()['data']
        self.assertEqual(data['version'], 0)
        self.assertTrue(data['is_active'])
        self.assertNotIn('password', data)
        self.assertNotIn('token', data)
        self.assertEqual(self.create().status_code, 409)
        users = self.client.get('/api/users/').json()['data']['users']
        self.assertEqual([u['id'] for u in users], sorted(u['id'] for u in users))
        self.assertEqual(len(users), 4)
        for changes in ({'password': 'short'}, {'password': 'contains whitespace here'},
                        {'password': '1234567890123456'}, {'role': 'admin'},
                        {'username': 'bad name'}, {'extra': True}):
            with self.subTest(changes=changes):self.assertEqual(self.create(**changes).status_code, 400)
        self.assertEqual(WarehouseState.objects.get().revision, 0)

    def test_role_current_permission_disable_reenable_reset_and_stale_versions(self):
        user = self.create().json()['data']; user_id = user['id']
        token = self.login(user['username'], PASSWORD).json()['data']['token']
        other = APIClient(); other.credentials(HTTP_AUTHORIZATION='Token '+token)
        self.assertEqual(other.get('/api/dashboard/').status_code, 403)
        changed = self.patch_user(user_id, expected_version=0, role='auditor')
        self.assertEqual(changed.status_code, 200, changed.content)
        self.assertTrue(Token.objects.filter(key=token).exists())
        self.assertEqual(other.get('/api/dashboard/').status_code, 200)
        self.assertEqual(other.get('/api/auth/me/').json()['data']['role'], 'auditor')
        self.assertEqual(self.patch_user(user_id, expected_version=0, is_active=False).status_code, 409)
        self.assertEqual(self.patch_user(user_id, expected_version=1, is_active=False).status_code, 200)
        self.assertEqual(other.get('/api/auth/me/').status_code, 401)
        self.assertEqual(self.login(user['username'], PASSWORD).status_code, 401)
        self.assertEqual(self.patch_user(user_id, expected_version=2, is_active=True).status_code, 200)
        self.assertEqual(other.get('/api/auth/me/').status_code, 401)
        new_token = self.login(user['username'], PASSWORD).json()['data']['token']
        self.assertEqual(self.reset(user_id, version=3).status_code, 200)
        self.assertFalse(Token.objects.filter(key=new_token).exists())
        self.assertEqual(self.login(user['username'], PASSWORD).status_code, 401)
        self.assertEqual(self.login(user['username'], REPLACEMENT).status_code, 200)
        self.assertEqual(WarehouseState.objects.get().revision, 0)

    def test_self_admin_safety_and_self_reset(self):
        for changes in ({'is_active':False}, {'role':'auditor'}):
            response = self.patch_user(self.admin.user_id, expected_version=0, **changes)
            self.assertEqual(response.status_code, 409, response.content)
            self.assertEqual(response.json()['error']['code'], 'protected_admin')
        self.assertEqual(self.reset(self.admin.user_id).status_code, 200)
        self.assertEqual(self.client.get('/api/auth/me/').status_code, 401)
        self.assertEqual(self.login(self.admin.user.username, CREDENTIALS['EVAL_ADMIN_PASSWORD']).status_code, 401)
        self.assertEqual(self.login(self.admin.user.username, REPLACEMENT).status_code, 200)

    def test_non_admin_denied_and_types_are_strict(self):
        user = self.create().json()['data']
        for body in ({'expected_version':False,'is_active':False},
                     {'expected_version':0,'is_active':'false'},
                     {'expected_version':0}, {'expected_version':0,'role':'admin'}):
            self.assertEqual(self.patch_user(user['id'], **body).status_code, 400)
        Profile.objects.filter(pk=self.admin.pk).update(role='auditor')
        self.assertEqual(self.client.get('/api/users/').status_code, 403)
        self.assertEqual(self.create(username='another_user').status_code, 403)
        self.assertEqual(self.patch_user(999999, expected_version=0, is_active=False).status_code, 403)
        self.assertEqual(self.reset(user['id']).status_code, 403)

    def test_pending_old_password_login_cannot_survive_completed_reset(self):
        user = self.create().json()['data']
        from warehouse.auth_views import check_password as actual_check
        triggered = False
        def reset_after_hash_check(raw, encoded):
            nonlocal triggered
            result = actual_check(raw, encoded)
            if raw == PASSWORD and not triggered:
                triggered = True
                self.assertEqual(self.reset(user['id']).status_code, 200)
            return result
        with patch('warehouse.auth_views.check_password', side_effect=reset_after_hash_check):
            old_login = self.login(user['username'], PASSWORD)
        self.assertEqual(old_login.status_code, 401)
        self.assertFalse(Token.objects.filter(user_id=user['id']).exists())
        self.assertEqual(self.login(user['username'], REPLACEMENT).status_code, 200)

    def test_database_failure_rolls_back_account_change_and_revocation(self):
        from django.db import DatabaseError
        user = self.create().json()['data']
        token = self.login(user['username'], PASSWORD).json()['data']['token']
        with patch('warehouse.admin_views.user_summary', side_effect=DatabaseError('simulated unavailable')):
            response = self.patch_user(user['id'], expected_version=0, is_active=False)
        self.assertEqual(response.status_code, 503)
        current = Profile.objects.select_related('user').get(user_id=user['id'])
        self.assertEqual(current.version, 0)
        self.assertTrue(current.user.is_active)
        self.assertTrue(Token.objects.filter(key=token).exists())

    def test_current_admin_access_rechecked_after_global_lock(self):
        from warehouse.admin_views import lock_actor
        def revoke_before_recheck(request):
            Profile.objects.filter(pk=self.admin.pk).update(role='auditor')
            return lock_actor(request)
        with patch('warehouse.admin_views.lock_actor', side_effect=revoke_before_recheck):
            response = self.create()
        self.assertEqual(response.status_code, 403)
        self.assertFalse(get_user_model().objects.filter(username='ordinary_test_user').exists())
        self.assertEqual(WarehouseState.objects.get().revision, 0)
