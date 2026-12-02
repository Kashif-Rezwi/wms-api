"""Production policy checks without accessing a database or provider account."""
import os
from pathlib import Path
import secrets
import subprocess
import sys

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from config.database import database_config
from config.production import production_mode, production_security


class ProductionConfigurationTests(SimpleTestCase):
    def setUp(self):
        self.environment = {
            'DJANGO_ENVIRONMENT': 'production',
            'DJANGO_TRUST_PROXY_HTTPS': 'true',
            'DJANGO_SECRET_KEY': secrets.token_urlsafe(64),
            'DJANGO_ALLOWED_HOSTS': 'api.example.invalid',
            'DATABASE_URL': 'postgresql://unused:unused@127.0.0.1:59998/unused',
        }

    def security(self, **changes):
        values = {**self.environment, **changes}
        return production_security(values, values['DJANGO_SECRET_KEY'],
                                   values.get('DJANGO_DEBUG') == 'true',
                                   values['DJANGO_ALLOWED_HOSTS'].split(','))

    def test_local_mode_preserves_evaluator_sqlite_and_untrusted_headers(self):
        self.assertFalse(production_mode({}))
        database = database_config({'SQLITE_PATH': ':memory:'}, Path('/independent-api'))
        self.assertEqual(database['ENGINE'], 'django.db.backends.sqlite3')
        self.assertEqual(database['NAME'], ':memory:')
        with self.assertRaises(ImproperlyConfigured):
            production_mode({'DJANGO_ENVIRONMENT': 'prodution'})

    def test_production_requires_postgres_and_rejects_any_sqlite_override(self):
        for changes in ({'DATABASE_URL': ''}, {'SQLITE_PATH': ':memory:'},
                        {'SQLITE_PATH': ''}, {'DATABASE_URL': 'sqlite:///local.sqlite3'}):
            with self.subTest(changes=changes), self.assertRaises(ImproperlyConfigured):
                database_config({**self.environment, **changes}, Path('/independent-api'))

    def test_tls_and_connection_deadline_cannot_be_weakened_by_url_options(self):
        values = {**self.environment,
                  'DATABASE_URL': self.environment['DATABASE_URL']+'?sslmode=disable&connect_timeout=999'}
        config = database_config(values, Path('/independent-api'))
        self.assertEqual(config['ENGINE'], 'django.db.backends.postgresql')
        self.assertEqual(config['OPTIONS']['sslmode'], 'require')
        self.assertEqual(config['OPTIONS']['connect_timeout'], 5)

    def test_production_rejects_debug_placeholder_secret_wildcard_and_untrusted_proxy(self):
        for changes in ({'DJANGO_DEBUG': 'true'}, {'DJANGO_SECRET_KEY': 'short'},
                        {'DJANGO_SECRET_KEY': 'x'*80},
                        {'DJANGO_SECRET_KEY': 'local-evaluation-only-'+'random'*20},
                        {'DJANGO_ALLOWED_HOSTS': '*'}, {'DJANGO_ALLOWED_HOSTS': ''},
                        {'DJANGO_ALLOWED_HOSTS': 'https://api.example.invalid'},
                        {'DJANGO_TRUST_PROXY_HTTPS': 'false'}):
            with self.subTest(changes=changes), self.assertRaises(ImproperlyConfigured):
                self.security(**changes)

    def test_proxy_redirect_and_probe_exemptions_are_scoped_to_production(self):
        settings = self.security()
        self.assertEqual(settings['SECURE_PROXY_SSL_HEADER'], ('HTTP_X_FORWARDED_PROTO', 'https'))
        self.assertTrue(settings['SECURE_SSL_REDIRECT'])
        self.assertEqual(settings['SECURE_REDIRECT_EXEMPT'], [r'^health/$', r'^ready/$'])
        self.assertFalse(settings['SECURE_HSTS_INCLUDE_SUBDOMAINS'])
        self.assertFalse(settings['SECURE_HSTS_PRELOAD'])

    def test_actual_production_settings_pass_deploy_checks_without_database_access(self):
        environment = {key: value for key, value in os.environ.items()
                       if not key.startswith(('DJANGO_', 'DATABASE_', 'SQLITE_'))}
        environment.update(self.environment)
        result = subprocess.run([sys.executable, 'manage.py', 'check', '--deploy', '--fail-level', 'WARNING'],
                                cwd=Path(__file__).resolve().parents[2], env=environment,
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertIn('no issues', result.stdout)

    def test_start_script_rejects_invalid_ports_before_launching_server(self):
        root = Path(__file__).resolve().parents[2]
        for port in ('', '0', '-1', '65536', 'not-a-port', '12.5', '9'*40):
            with self.subTest(port=port):
                environment = {**os.environ, 'PORT': port, 'DJANGO_ENVIRONMENT': 'production'}
                result = subprocess.run(['sh', 'scripts/start.sh'], cwd=root, env=environment,
                                        capture_output=True, text=True, timeout=5)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('PORT', result.stderr)
