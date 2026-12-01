"""Keep evaluator SQLite selection independent of hosted PostgreSQL."""
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured


def database_config(environment, base_dir):
    if "SQLITE_PATH" in environment:
        value = environment["SQLITE_PATH"]
        if not value.strip():
            raise ImproperlyConfigured("SQLITE_PATH must not be empty.")
        path = Path(value).expanduser()
        name = value if value == ":memory:" else str(
            path if path.is_absolute() else base_dir / path
        )
        return {"ENGINE": "django.db.backends.sqlite3", "NAME": name,
                "OPTIONS": {"timeout": 10}}
    if environment.get("DATABASE_URL"):
        try:
            config = dj_database_url.parse(
                environment["DATABASE_URL"], conn_max_age=60, ssl_require=True
            )
        except (ValueError, KeyError) as exc:
            raise ImproperlyConfigured("DATABASE_URL must be a PostgreSQL URL.") from exc
        if config["ENGINE"] != "django.db.backends.postgresql":
            raise ImproperlyConfigured("DATABASE_URL must select PostgreSQL.")
        return config
    return {"ENGINE": "django.db.backends.sqlite3",
            "NAME": str(base_dir / "db.sqlite3"), "OPTIONS": {"timeout": 10}}
