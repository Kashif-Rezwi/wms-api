"""Use an owned disposable SQLite file so separate-connection race tests are real."""
from pathlib import Path
from tempfile import TemporaryDirectory

from django.db import connections
from django.test.runner import DiscoverRunner


class IsolatedDatabaseTestRunner(DiscoverRunner):
    def setup_databases(self, **kwargs):
        self._sqlite_directory = None
        self._original_test_names = {}
        sqlite = [connection for connection in connections.all()
                  if connection.vendor == 'sqlite']
        if sqlite:
            self._sqlite_directory = TemporaryDirectory(prefix='wms-django-tests-')
            for connection in sqlite:
                options = connection.settings_dict.setdefault('TEST', {})
                self._original_test_names[connection.alias] = options.get('NAME')
                options['NAME'] = str(Path(self._sqlite_directory.name) / f'{connection.alias}.sqlite3')
        try:
            return super().setup_databases(**kwargs)
        except BaseException:
            self._clean_sqlite()
            raise

    def _clean_sqlite(self):
        for alias, name in self._original_test_names.items():
            connections[alias].close()
            connections[alias].settings_dict['TEST']['NAME'] = name
        if self._sqlite_directory is not None:
            self._sqlite_directory.cleanup()
            self._sqlite_directory = None

    def teardown_databases(self, old_config, **kwargs):
        try:
            return super().teardown_databases(old_config, **kwargs)
        finally:
            self._clean_sqlite()
