#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
: "${PORT:?Set PORT for the production web server}"
case "$PORT" in *[!0-9]*|'') echo 'PORT must be an integer from 1 to 65535.' >&2; exit 1 ;; esac
if [ "${#PORT}" -gt 5 ] || [ "$PORT" -lt 1 ] || [ "$PORT" -gt 65535 ]; then
    echo 'PORT must be an integer from 1 to 65535.' >&2
    exit 1
fi
if [ "${DJANGO_ENVIRONMENT:-}" != production ]; then
    echo 'Production start requires DJANGO_ENVIRONMENT=production.' >&2
    exit 1
fi
exec python -m gunicorn config.wsgi:application --bind "0.0.0.0:$PORT" --workers 1 --threads 2 --timeout 30 --graceful-timeout 15 --access-logfile - --error-logfile -
