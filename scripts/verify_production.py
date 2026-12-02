"""Local Gunicorn/proxy smoke check; never uses or creates a PostgreSQL database.

Run from this repository with its installed Python environment:
    python scripts/verify_production.py
The only database address is an owned, bound-but-not-listening loopback port.
"""
import http.client
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def main():
    with socket.socket() as unavailable_database, socket.socket() as web_port:
        unavailable_database.bind(('127.0.0.1', 0))  # Reserved, never listening.
        database_port = unavailable_database.getsockname()[1]
        web_port.bind(('127.0.0.1', 0))
        port = web_port.getsockname()[1]
        web_port.close()
        environment = {key: value for key, value in os.environ.items()
                       if not key.startswith(('DJANGO_', 'DATABASE_', 'SQLITE_'))}
        environment.update(
            PATH=str(Path(sys.executable).parent)+os.pathsep+environment.get('PATH', ''),
            DJANGO_ENVIRONMENT='production', DJANGO_TRUST_PROXY_HTTPS='true',
            DJANGO_SECRET_KEY=secrets.token_urlsafe(64), DJANGO_DEBUG='false',
            DJANGO_ALLOWED_HOSTS='127.0.0.1,localhost',
            CORS_ALLOWED_ORIGINS='https://ui.example.invalid',
            DATABASE_URL=f'postgresql://unused:unused@127.0.0.1:{database_port}/unused',
            PORT=str(port),
        )
        checks = subprocess.run([sys.executable, 'manage.py', 'check', '--deploy', '--fail-level', 'WARNING'],
                                cwd=ROOT, env=environment, capture_output=True, text=True, timeout=15)
        assert checks.returncode == 0, checks.stdout+checks.stderr
        with tempfile.TemporaryFile(mode='w+') as log:
            process = subprocess.Popen(['sh', 'scripts/start.sh'], cwd=ROOT, env=environment,
                                       stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            def request(path, headers=None):
                connection = http.client.HTTPConnection('127.0.0.1', port, timeout=8)
                try:
                    connection.request('GET', path, headers=headers or {})
                    response = connection.getresponse()
                    return response.status, dict(response.getheaders()), response.read()
                finally:
                    connection.close()
            try:
                for _ in range(100):
                    if process.poll() is not None:
                        log.seek(0)
                        raise AssertionError('Gunicorn exited: '+log.read())
                    try:
                        if request('/health/')[0] == 200:
                            break
                    except OSError:
                        time.sleep(.05)
                else:
                    raise AssertionError('Gunicorn did not become reachable.')
                status, headers, body = request('/health/')
                assert status == 200 and json.loads(body)['data']['status'] == 'active'
                assert headers.get('Cache-Control') == 'no-store'
                assert headers.get('X-Frame-Options') == 'DENY'
                status, headers, _ = request('/api/auth/me/')
                assert status == 301 and headers['Location'].startswith('https://')
                status, headers, body = request('/api/auth/me/', {'X-Forwarded-Proto': 'https'})
                assert status == 401 and json.loads(body)['error']['code'] == 'not_authenticated'
                assert headers.get('Strict-Transport-Security') == 'max-age=3600'
                status, _, body = request('/ready/')
                assert status == 503 and json.loads(body)['error']['code'] == 'not_ready'
                status, headers, _ = request('/health/', {'X-Forwarded-Proto': 'https', 'Origin': 'https://ui.example.invalid'})
                assert status == 200 and headers.get('access-control-allow-origin') == 'https://ui.example.invalid'
                print('PASS: production deploy checks, real Gunicorn startup/PORT, public health, protected HTTP redirect, trusted HTTPS/401/HSTS, exact CORS, and readiness 503 without redirect against deliberately unavailable owned loopback address. No PostgreSQL database was accessed or provisioned.')
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()


if __name__ == '__main__':
    main()
