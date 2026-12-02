"""Real separate-connection races in Django's isolated test database.

The SQLite in-memory test backend may reject a competing writer immediately;
its controlled db_busy response is valid alongside a stale-version conflict.
Neither response is retried. File-backed SQLite can exercise the same tests by
selecting a temporary TEST database name before creating the Django test runner.
"""
from concurrent.futures import ThreadPoolExecutor
import os
import threading
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import close_old_connections, connections
from django.test import TransactionTestCase, override_settings
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from warehouse.auth_views import check_password as actual_check_password
from warehouse.models import Location, Pallet, Profile, WarehouseState
from .test_foundation import CREDENTIALS, run_seed


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ConcurrentRequestTests(TransactionTestCase):
    def setUp(self):
        environment = patch.dict(os.environ, CREDENTIALS)
        environment.start()
        self.addCleanup(environment.stop)
        cache.clear()
        self.addCleanup(cache.clear)
        run_seed()
        self.admin = Profile.objects.get(demo_key='admin').user
        self.admin_key = Token.objects.create(user=self.admin).key
        self.target = get_user_model().objects.create_user(
            username='concurrency_target', password='Original-Copper-Horse!73')
        self.target_profile = Profile.objects.create(user=self.target, role='auditor')

    @staticmethod
    def api_client(token=None):
        client = APIClient()
        if token:
            client.credentials(HTTP_AUTHORIZATION='Token ' + token)
        return client

    @staticmethod
    def in_connection(operation):
        close_old_connections()
        try:
            return operation()
        finally:
            connections.close_all()

    def login(self, password):
        return self.api_client().post('/api/auth/login/', {
            'username': self.target.username, 'password': password,
        }, format='json')

    def reset(self, expected_version=0):
        return self.api_client(self.admin_key).post(
            f'/api/users/{self.target.pk}/reset-password/', {
                'expected_version': expected_version,
                'password': 'Replacement-Silver-Horse!94',
            }, format='json')

    def test_reset_finishes_before_delayed_old_password_login_gets_lock(self):
        verified, resume = threading.Event(), threading.Event()

        def pause_after_verifying(raw, encoded):
            valid = actual_check_password(raw, encoded)
            if raw == 'Original-Copper-Horse!73':
                verified.set()
                if not resume.wait(10):
                    raise AssertionError('Reset did not release the delayed login.')
            return valid

        with patch('warehouse.auth_views.check_password', side_effect=pause_after_verifying):
            with ThreadPoolExecutor(max_workers=1) as pool:
                pending_login = pool.submit(self.in_connection,
                                            lambda: self.login('Original-Copper-Horse!73'))
                try:
                    self.assertTrue(verified.wait(10), 'Old password verification was not reached.')
                    reset = self.reset()
                    self.assertEqual(reset.status_code, 200, reset.content)
                finally:
                    resume.set()
                old_login = pending_login.result(timeout=10)
        self.assertEqual(old_login.status_code, 401, old_login.content)
        self.assertFalse(Token.objects.filter(user=self.target).exists())
        self.assertEqual(self.login('Replacement-Silver-Horse!94').status_code, 200)
        self.assertEqual(WarehouseState.objects.get().revision, 0)

    def test_reset_after_login_revokes_the_successfully_issued_token(self):
        with ThreadPoolExecutor(max_workers=1) as pool:
            login = pool.submit(self.in_connection,
                                lambda: self.login('Original-Copper-Horse!73')).result(timeout=10)
            self.assertEqual(login.status_code, 200, login.content)
            token = login.json()['data']['token']
            reset = pool.submit(self.in_connection, self.reset).result(timeout=10)
        self.assertEqual(reset.status_code, 200, reset.content)
        self.assertEqual(self.api_client(token).get('/api/auth/me/').status_code, 401)
        self.assertEqual(self.login('Original-Copper-Horse!73').status_code, 401)
        self.assertEqual(self.login('Replacement-Silver-Horse!94').status_code, 200)
        self.assertEqual(WarehouseState.objects.get().revision, 0)

    def race(self, operations):
        barrier = threading.Barrier(len(operations))

        def compete(operation):
            def start():
                barrier.wait(timeout=10)
                response = operation()
                return response.status_code, response.json()
            return self.in_connection(start)

        with ThreadPoolExecutor(max_workers=len(operations)) as pool:
            futures = [pool.submit(compete, operation) for operation in operations]
            return [future.result(timeout=15) for future in futures]

    def assert_one_controlled_loser(self, results, success_status, conflict_code):
        winners = [index for index, (status, _) in enumerate(results) if status == success_status]
        self.assertEqual(len(winners), 1, results)
        losers = [(status, data.get('error', {}).get('code'))
                  for status, data in results if status != success_status]
        self.assertEqual(len(losers), 1, results)
        self.assertIn(losers[0], [(409, conflict_code), (503, 'db_busy')], results)
        return winners[0]

    def test_competing_admin_edits_commit_only_one_version_and_no_losing_field(self):
        changes = [{'role': 'technician'}, {'is_active': False}]
        results = self.race([
            lambda change=change: self.api_client(self.admin_key).patch(
                f'/api/users/{self.target.pk}/', {'expected_version': 0, **change}, format='json')
            for change in changes
        ])
        winner = changes[self.assert_one_controlled_loser(results, 200, 'stale_user')]
        self.target.refresh_from_db()
        self.target_profile.refresh_from_db()
        self.assertEqual(self.target_profile.version, 1)
        self.assertEqual(self.target_profile.role, winner.get('role', 'auditor'))
        self.assertEqual(self.target.is_active, winner.get('is_active', True))
        self.assertEqual(WarehouseState.objects.get().revision, 0)

    def test_competing_loads_create_exactly_one_pallet_and_revision(self):
        technician = Profile.objects.get(demo_key='technician').user
        keys = [self.admin_key, Token.objects.create(user=technician).key]
        results = self.race([
            lambda index=index: self.api_client(keys[index]).post('/api/warehouse/load/', {
                'destination': 'B3', 'location_version': 0,
                'pallet_number': f'RACE-{index}', 'barcode': f'RACE-BC-{index}',
                'item_name': 'Concurrency test stock', 'quantity': 1,
            }, format='json')
            for index in range(2)
        ])
        winner = self.assert_one_controlled_loser(results, 201, 'stock_changed')
        self.assertEqual(Pallet.objects.count(), 9)
        self.assertEqual(Pallet.objects.get(location_id='B3').pallet_number, f'RACE-{winner}')
        self.assertEqual(Location.objects.get(pk='B3').version, 1)
        self.assertEqual(WarehouseState.objects.get().revision, 1)
