#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
if [ "${DJANGO_ENVIRONMENT:-}" != production ]; then
    echo 'Production build requires DJANGO_ENVIRONMENT=production.' >&2
    exit 1
fi
python -m pip install -r requirements.txt
python manage.py check --deploy --fail-level WARNING
python manage.py migrate --noinput
python manage.py seed_demo
