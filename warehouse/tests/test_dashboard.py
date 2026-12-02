from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from django.test import TestCase, override_settings
from .test_stock import StockTests


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class DashboardTests(TestCase):
    setUp = StockTests.setUp
    def test_dashboard_permissions_counts_and_stable_utc_dates(self):
        self.assertEqual(self.client.get('/api/dashboard/').status_code, 403)
        from warehouse.models import Profile
        Profile.objects.filter(pk=self.profile.pk).update(role='auditor')
        frozen = datetime(2026, 12, 1, 23, 59, 59, tzinfo=timezone.utc)
        with patch('warehouse.stock_views.timezone.now', return_value=frozen):
            response = self.client.get('/api/dashboard/')
        self.assertEqual(response.status_code, 200)
        first = response.json()['data']
        self.assertEqual(first['current'], dict(occupied=8, free=16, capacity=24, revision=0))
        history = first['history']
        self.assertEqual(history['source'], 'synthetic_samples_v1')
        self.assertEqual(history['timezone'], 'UTC')
        self.assertEqual(history['period'], dict(start='2026-11-24', end='2026-11-30'))
        self.assertEqual(len(history['samples']), 7)
        for sample in history['samples']:
            day = datetime.fromisoformat(sample['date']).date()
            self.assertEqual(sample['occupied'], (day.toordinal()*7+3)%25)
            self.assertEqual(sample['occupied']+sample['free'], 24)
        with patch('warehouse.stock_views.timezone.now', return_value=frozen+timedelta(seconds=1)):
            second = self.client.get('/api/dashboard/').json()['data']
        self.assertEqual(second['history']['samples'][:-1], history['samples'][1:])
        self.assertEqual(second['history']['period']['end'], '2026-12-01')
