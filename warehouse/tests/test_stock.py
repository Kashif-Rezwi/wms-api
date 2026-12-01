import os
from unittest.mock import patch

from django.db import connection, DatabaseError
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from warehouse.models import Location, Pallet, Profile, Shuttle, WarehouseState
from .test_foundation import CREDENTIALS, run_seed


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class StockTests(TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, CREDENTIALS)
        environment.start()
        self.addCleanup(environment.stop)
        run_seed()
        self.client = APIClient()
        self.profile = Profile.objects.get(demo_key='technician')
        self.client.credentials(HTTP_AUTHORIZATION='Token ' + Token.objects.create(user=self.profile.user).key)

    def load(self, **changes):
        values = dict(destination='B3', location_version=0, pallet_number='NEW-01',
                      barcode='NEW-BC', item_name='New product', quantity=7)
        values.update(changes)
        return self.client.post('/api/warehouse/load/', values, format='json')

    def unload(self, pallet, version=0):
        return self.client.post('/api/warehouse/unload/', dict(location=pallet.location_id,
                                pallet_id=str(pallet.pk), location_version=version), format='json')

    def assert_unchanged(self, revision=0, count=8):
        self.assertEqual(WarehouseState.objects.get().revision, revision)
        self.assertEqual(Pallet.objects.count(), count)
        self.assertEqual(Location.objects.get(pk='B3').version, 0)

    def test_snapshot_single_join_and_counts(self):
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get('/api/warehouse/')
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()['data']
        self.assertEqual(data['counts'], dict(occupied=8, free=16, capacity=24))
        self.assertEqual([row['code'] for row in data['locations']],
                         [f'{column}{row}' for row in range(1, 6) for column in 'ABCDE'])
        self.assertIsNone(data['locations'][0]['pallet'])
        location_reads = [q['sql'] for q in queries if 'FROM "warehouse_location"' in q['sql']]
        self.assertEqual(len(location_reads), 1)
        self.assertIn('JOIN "warehouse_warehousestate"', location_reads[0])
        self.assertIn('JOIN "warehouse_pallet"', location_reads[0])

    def test_load_unload_persist_and_reseed_never_resurrects(self):
        response = self.load(destination=' b3 ', item_name=' New product ')
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()['data']
        self.assertEqual(data['revision'], 1)
        self.assertEqual(data['counts']['occupied'], 9)
        pallet = Pallet.objects.get(location_id='B3')
        self.assertEqual(pallet.item_name, 'New product')
        response = self.unload(pallet, version=1)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['data']['revision'], 2)
        self.assertFalse(Pallet.objects.filter(pk=pallet.pk).exists())
        demo = Pallet.objects.get(location_id='B2')
        self.assertEqual(self.unload(demo).status_code, 200)
        run_seed()
        self.assertFalse(Pallet.objects.filter(pk=demo.pk).exists())
        self.assertEqual(Pallet.objects.count(), 7)
        self.assertFalse(Pallet.objects.filter(location_id='A1').exists())

    def test_stale_load_only_changes_stock_once(self):
        self.assertEqual(self.load().status_code, 201)
        response = self.load(pallet_number='OTHER', barcode='OTHER')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['error']['code'], 'stock_changed')
        self.assertEqual(Pallet.objects.count(), 9)
        self.assertEqual(WarehouseState.objects.get().revision, 1)
        self.assertEqual(Location.objects.get(pk='B3').version, 1)

    def test_old_unload_cannot_remove_replacement(self):
        original = Pallet.objects.get(location_id='B2')
        self.assertEqual(self.unload(original).status_code, 200)
        self.assertEqual(self.load(destination='B2', location_version=1).status_code, 201)
        response = self.unload(original, version=2)
        self.assertEqual(response.status_code, 409)
        self.assertTrue(Pallet.objects.filter(location_id='B2').exists())
        self.assertEqual(WarehouseState.objects.get().revision, 2)

    def test_duplicate_identifiers_rollback_revision_and_slot(self):
        existing = Pallet.objects.first()
        for changes in ({'pallet_number': existing.pallet_number}, {'barcode': existing.barcode}):
            response = self.load(**changes)
            self.assertEqual(response.status_code, 409, response.content)
            self.assertEqual(response.json()['error']['code'], 'identifier_in_use')
            self.assert_unchanged()

    def test_strict_validation(self):
        for changes in ({'destination': 'A1'}, {'quantity': True}, {'quantity': '2'},
                        {'quantity': 1.2}, {'quantity': 0}, {'quantity': 1000000001},
                        {'location_version': False}, {'location_version': -1},
                        {'pallet_number': ' '}, {'barcode': 'x'*101}, {'extra': 'value'}):
            with self.subTest(changes=changes):
                self.assertEqual(self.load(**changes).status_code, 400)
                self.assert_unchanged()

    def test_permissions_are_current_and_precede_location_lookup(self):
        Profile.objects.filter(pk=self.profile.pk).update(role='auditor')
        response = self.load(destination='E4')
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.get('/api/warehouse/').status_code, 200)
        self.assert_unchanged()
        self.profile.user.is_active = False
        self.profile.user.save(update_fields=['is_active'])
        self.assertEqual(self.client.get('/api/warehouse/').status_code, 401)

    def test_shuttle_reads_database_and_is_not_operation_gate(self):
        Shuttle.objects.update(status='fault', battery_percent=0)
        response = self.client.get('/api/shuttle/')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['data'], dict(identifier='SH-01', status='fault', battery_percent=0))
        self.assertEqual(self.load().status_code, 201)

    def test_first_stock_data_statement_is_revision_write(self):
        with CaptureQueriesContext(connection) as queries:
            response = self.load()
        self.assertEqual(response.status_code, 201, response.content)
        statements = [q['sql'] for q in queries]
        first_write = next(i for i, sql in enumerate(statements) if sql.startswith('UPDATE "warehouse_warehousestate"'))
        self.assertFalse(any('warehouse_location' in sql or 'warehouse_pallet' in sql for sql in statements[:first_write]))

    def test_missing_initialization_is_503(self):
        WarehouseState.objects.update(initial_stock_initialized=False)
        self.assertEqual(self.client.get('/api/warehouse/').status_code, 503)
        self.assertEqual(self.load().status_code, 503)
        self.assert_unchanged()

    def test_failure_while_materializing_response_rolls_back_every_write(self):
        with patch('warehouse.stock_views.snapshot', side_effect=DatabaseError('simulated unavailable')):
            response = self.load()
        self.assertEqual(response.status_code, 503)
        self.assert_unchanged()
        self.assertFalse(Pallet.objects.filter(pallet_number='NEW-01').exists())

    def test_current_role_rechecked_after_obtaining_write_lock(self):
        from warehouse.stock_views import lock_and_recheck
        def change_role_before_recheck(request):
            Profile.objects.filter(pk=self.profile.pk).update(role='auditor')
            return lock_and_recheck(request)
        with patch('warehouse.stock_views.lock_and_recheck', side_effect=change_role_before_recheck):
            response = self.load()
        self.assertEqual(response.status_code, 403)
        self.assert_unchanged()
