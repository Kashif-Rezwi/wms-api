# WMS API

Django REST Framework backend for a Warehouse Management System take-home
project.

- API repository: <https://github.com/Kashif-Rezwi/wms-api>
- [UI repository](https://github.com/Kashif-Rezwi/wms-ui)

## Status and setup contract

**Core API implemented and deployed:** Django/DRF foundation, constrained
models/migrations, repeatable seed, public probes, login/me/logout with
eight-hour opaque tokens, coherent warehouse snapshots, transactional Load/Unload
and persisted shuttle status plus the live-count/sample dashboard. Versioned
user creation, role/access changes and password reset are also implemented. The UI's sessionStorage/restoration policy is
preserved below. Hosted checks and remaining release limits are recorded below.

Tested with Python **3.13.7**, Django **5.2.19** and DRF **3.18.3**.
[requirements.txt](requirements.txt) pins the resolved runtime dependencies.
Use Python 3.13; other Python versions/platforms have not been exercised.
[Django compatibility](https://docs.djangoproject.com/en/5.2/faq/install/),
[DRF requirements](https://www.django-rest-framework.org/#requirements)

These commands now run at this repository root after installing requirements
and configuring the environment:

- `python manage.py migrate --noinput`
- `python manage.py seed_demo` — atomic, non-destructive repeatable setup.
- `python manage.py runserver 127.0.0.1:<port> --noreload`

Local evaluation uses SQLite at `SQLITE_PATH`; a configured `DATABASE_URL`
selects hosted PostgreSQL only when no evaluator `SQLITE_PATH` is supplied. No hosted service
is required for local setup or tests.

Read `EVAL_ADMIN_USERNAME`, `EVAL_ADMIN_PASSWORD`, `EVAL_AUDITOR_USERNAME`,
`EVAL_AUDITOR_PASSWORD`, `EVAL_TECHNICIAN_USERNAME` and
`EVAL_TECHNICIAN_PASSWORD` from the environment. All six must be present and
nonempty. Also configure `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS` and an
explicit `CORS_ALLOWED_ORIGINS` allowlist; no secrets belong in source or logs.
[.env.example](.env.example) contains local placeholders, not hosted credentials.
[evaluation.json](evaluation.json) selects `/ready/` and runs the seed command
after migrations, before either server starts. It preserves
evaluator-supplied URLs/ports/database paths and does not define protected `EVAL_*`,
`GIT_*` or system-variable overrides.

Hosted direction: Render Django web service plus managed PostgreSQL, with
HTTPS and production serving configuration. Local SQLite files cannot supply
durable hosted data on an ephemeral filesystem. The existing **Free** Render API
service in **Singapore** tracks `main` at
[the API URL](https://wms-api-ymqz.onrender.com). Its initial deployment
of `fbd9c8b` failed with missing `requirements.txt`; the reviewed implementation
subsequently deployed successfully. Production/debug/host/proxy
and exact UI CORS settings, Python 3.13.7, build/start scripts and `/ready/` health
checks are verified in the existing setup. Its Free PostgreSQL **18** database
is also in Singapore and reports expiry **31 December 2026, 18:24:01 UTC**.
Actual hosted checks, current quota observations and remaining limits are
recorded below.

## Local setup and focused checks

From this application root:

```sh
python3.13 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Replace the placeholders in `.env`, including a random local `DJANGO_SECRET_KEY`
and your own disposable credentials. The file is ignored and is **not loaded
automatically**. Export it in a POSIX shell, then migrate and seed only the
database you selected:

```sh
set -a
. ./.env
set +a
python manage.py migrate --noinput
python manage.py seed_demo
python manage.py runserver 127.0.0.1:8000 --noreload
```

The example uses an ignored `local.sqlite3` at this application root. Absolute
`SQLITE_PATH` values are honoured; relative values resolve from this root, and
the containing directory must already exist. A supplied path overrides even
a configured hosted URL; an empty supplied path fails rather than falling
through to a remote database. Without either variable, local `db.sqlite3` is
used. Hosted configuration requires unsetting `SQLITE_PATH` and supplying a
PostgreSQL `DATABASE_URL`; SSL is required. Local production Gunicorn/proxy
smoke checks passed; hosted migrations/seed and restart persistence also passed.

`GET /health/` and `GET /ready/` are public. Health returns active without
reading the database, including before migration/seed. Readiness returns
`503 not_ready` until the database is reachable, initialization has committed,
all 25 locations exist and the shuttle exists. Both probes are public,
uncached JSON and bypass stale Authorization headers. Authentication routes
are also implemented as described below; warehouse/shuttle endpoints are available.
The dashboard and account administration are available.

Run the focused suite against a separate in-memory SQLite test database,
regardless of any hosted URL in your environment:

```sh
SQLITE_PATH=:memory: python manage.py test warehouse --noinput
SQLITE_PATH=:memory: python manage.py check
SQLITE_PATH=:memory: python manage.py makemigrations --check --dry-run
python -m pip check
```

Slice 1 initially passed **23 backend tests**: database selection, fresh and
repeat seed, six required credential values, ownership collisions/rollback,
non-demo/live-data preservation, unchanged matching password hashes, database
constraints and probe/CORS behavior. Unit tests use disposable credentials
and a faster test-only password hasher; application settings retain Django's
normal password hashing.

An additional isolated CLI/HTTP rehearsal used three temporary SQLite files
and normal password hashing: fresh migrations/seed produced 25 locations,
eight pallets, one shuttle and three usable accounts; repeat setup preserved
modified stock and unrelated users/stock. Missing credentials and a collision
on the last demo account caused no partial seed. Two concurrent seed processes
both completed with one initialized dataset. Stopping and restarting the
ordinary Django server preserved the full account/warehouse snapshot and
readiness. The temporary files were removed after the checks; no local default
or hosted database was used. System checks, applied migrations, migration
drift and installed dependency consistency also passed.

On 1 December 2026, the combined suite passed **51 backend tests**, including
28 authentication/permission/error checks. They cover generic invalid credentials,
strict login fields, exact controlled expiry, reads without renewal, replacement,
delayed old logout, current roles/activation/missing profiles, the capability
matrix (including no staff/superuser bypass), unchanged-password seed/token
preservation, login rollback, retryable database errors and the 60/minute throttle
with Retry-After. Capability-only test views do not expose business endpoints.

A separate real-HTTP rehearsal used an isolated temporary SQLite file and normal
password hashing. Login/me/logout, generic errors, replacement and delayed
logout, changed roles/inactive accounts, seed/token preservation, controlled
expiry and expired-key logout passed. Two concurrent HTTP logins both completed,
leaving exactly one valid token. System checks and migration-drift checks passed;
no schema migration or dependency change was needed for authentication.

Slice 5 passed **63 backend tests** in an explicitly isolated in-memory test
database, including 12 stock checks: one-query snapshots/counts, Load/Unload,
strict validation, duplicate rollback, current permissions after locking,
stale versions/replacement UUIDs, response-materialization rollback, shuttle
values and reseeding after unload without resurrecting stock. A separate
fresh file-backed SQLite contention check released two authenticated loads
together: one returned 201, one 409, with exactly one new pallet, one location
version increment and one revision increment. No schema change was needed.

Slice 7 brought the suite to **64 passing backend tests**, adding dashboard
role denial, matching live counts, exact deterministic samples and UTC midnight
rollover with overlapping dates unchanged. No history table or write was added.

Slice 8 brought the suite to **71 passing backend tests**, including admin
creation/listing, strict password/type validation, current-role effects,
role-token preservation, disable/reset revocation, re-enable login, stale
versions, self-admin protection and self reset, post-lock actor recheck and
rollback of account/version/token changes after a simulated database failure.
An isolated file-SQLite race rehearsal verified both reset/login orderings:
a delayed old-password login returned 401 after reset; reset revoked a prior
successful login. Concurrent same-version admin edits returned one 200 and one
409 stale_user, with one version increment, no losing partial update and no
warehouse revision change.

Fresh standalone dependency/setup rehearsals passed on 1 December 2026:
Python 3.13 virtualenv plus pinned install/pip check, migrations/seed, readiness,
all three role logins, admin HTTP workflow, repeat seed preserving changed stock,
unloaded fixtures, non-demo records and tokens, then an ordinary API restart
preserving the exact persisted state. No shared/default database was used.
Those SQLite checks did not verify PostgreSQL or hosting; current PostgreSQL
evidence is recorded below. `evaluation.json`
supplies a public **local-evaluation-only** signing-key value using the runner's
workspace placeholder; it is not a private or hosted key. A hosted deployment
must supply its own random secret and separately verified configuration.

## Models and invariants

- **User:** Django's built-in account/password handling and `is_active`.
  A one-to-one **Profile** stores `role` (`admin`, `auditor`, `technician`)
  and a nonnegative `version` for account edits. A nullable, unique `demo_key`
  (`admin`, `auditor`, `technician`) identifies seed-owned accounts and is not
  exposed by the API. Profile role is authoritative;
  Django staff/superuser flags do not bypass application permissions.
- **Token:** one opaque DRF token per user, with its creation timestamp used
  for absolute expiry. No JWT or refresh-token subsystem.
- **WarehouseState:** singleton `id=1`, nonnegative `revision` and
  `initial_stock_initialized`. It provides a common short write lock.
- **Location:** primary key `code` from A1–E5, a foreign key to WarehouseState
  and nonnegative `version`. Seed all 25 locations; A1 is transfer-only.
- **Pallet:** a new UUID per load, one-to-one storage location, pallet number,
  barcode, item name, quantity and UTC `loaded_at`. Only current stock is kept;
  Unload deletes that pallet. Numbers/barcodes are unique, case-sensitive,
  among current pallets and may be reused after unloading. UUIDs are not reused.
  Database constraints enforce one pallet per location, exclude A1 and bound
  quantities. Location codes, state references and counters are also constrained.
- **Shuttle:** singleton `id=1`, identifier, status (`idle`, `charging`, `fault`)
  and integer battery percentage 0–100. API access is read-only.

There is no movement log or historical occupancy table. History is explicitly
reproducible synthetic data, described under Dashboard below.

## Shared HTTP conventions

All routes have trailing slashes. Requests use JSON. Successful JSON
responses wrap the payload in `{"data": ...}`; `204` has no body. Errors use
`{"error":{"code":"validation_error","message":"...","fields":{"quantity":["..."]}}}`.
`fields` is optional. Never expose passwords, token keys outside login,
database details or tracebacks. Timestamps are ISO 8601 UTC strings.

Protected requests send `Authorization: Token <opaque-token>`. Hosted access
requires HTTPS; evaluator loopback HTTP is supported. CORS permits only
configured UI origins and required headers/methods; public health probes
also work cross-origin. Business responses and probes are uncached.

- `400 validation_error`: missing/unknown fields or invalid types/values.
- `401 invalid_credentials`, `invalid_token`, `token_expired` or
  `not_authenticated`: authentication failure; login uses the same generic
  message for bad passwords, unknown users and inactive users.
- `403 forbidden`: authenticated role lacks the capability.
- `404 not_found`: unknown account/resource, after permission checking.
- `409 stock_changed`, `identifier_in_use`, `stale_user` or `protected_admin`:
  conflict; no partial write is committed.
- `429 rate_limited`: login attempts exceeded; include Retry-After.
- `503 db_busy`, `not_ready` or `service_unavailable`: a handled database or
  readiness failure, returned after rollback. Unexpected failures return a
  sanitized `500 internal_error`; proxy/network failures may not be JSON.

Validate input types explicitly: integers exclude booleans/fractions/strings;
versions are nonnegative integers. Trim text except passwords. Pallet number
and barcode each contain 1–100 characters, item name 1–200, quantity is
1–1,000,000,000. Normalize location input by trimming and uppercasing, then
require an existing A1–E5 code and reject A1 for stock operations. Empty,
malformed or unexpected fields fail rather than being silently ignored.

## Authentication and current permissions

These three routes are implemented; their local checks are recorded above.
Capability permission classes are ready for later business views, which must
also perform the agreed access rechecks inside their mutation transactions.

- `POST /api/auth/login/` accepts `{username,password}`. A successful `200`
  contains `data:{token,expires_at,user}`. The token expires eight hours after
  issue, without sliding renewal. Login replaces that user's previous token;
  another login invalidates its other sessions. The React UI stores the token
  in `sessionStorage` and restores it after a page reload in the same tab.
- `GET /api/auth/me/` returns a UserSummary. Expired/revoked tokens return
  `401`; ordinary requests never renew them. Check the current database
  account/profile on every protected request. Inactive/missing profiles are
  denied; role changes affect the next permission check without trusting UI
  state or token claims.
- `POST /api/auth/logout/` returns `204` for valid, expired, missing or unknown
  tokens. It bypasses normal expiry rejection solely to delete the presented
  token key; a delayed old logout cannot delete a newer login token. The UI
  clears its token from `sessionStorage` and memory, plus current user state,
  even if logout's response is lost.

Before showing protected content after restoration, the UI must send the
restored token to `GET /api/auth/me/` and use the returned current user and
permissions. Stored credentials alone do not establish a valid session.
A `401` response clears the stored/in-memory token and current user state,
requiring login again. Temporary network failures, timeouts or server errors
retain the token and show a retryable state instead of signing the user out;
protected content stays hidden while initial session validation is unresolved.
Retrying validation uses the same token. Restoring it or calling `/me/` never
extends its original eight-hour expiry. Browser storage is a frontend
responsibility; no new backend persistence, JWT or refresh-token system is
needed.

Login permits sixty attempts/minute/IP, with no username enumeration. This is
a small per-process throttle, not distributed abuse protection. Use Django
password verification, including its invalid-user handling. Verify normally
and capture the password hash; then inside a short transaction first lock
the target Profile with a no-op write, reload the account and require it to
remain active with the same hash before replacing its token. Account reset
and login share that lock, preventing a reset race from issuing a fresh token
after an old-password check. Tokens and credentials never enter URLs/logs.

The local throttle identifies the direct peer IP and ignores untrusted
`X-Forwarded-For` values (`NUM_PROXIES=0`). Hosted client-IP/proxy trust must
be verified before configuring it; behind an unconfigured proxy, clients share
that proxy's limit. The in-process lock/cache does not coordinate separate
workers and resets with the process. Admin/reset endpoints now use the same Profile → User → Token lock order;
login's hash recheck prevents an old-password login surviving a completed reset.
File-SQLite and isolated PostgreSQL ordering checks are recorded below; hosted
workflow and persistence evidence is recorded under release checks.

All active roles can read warehouse/pallet/shuttle data. Only admin/technician
can mutate stock; only admin/auditor can read the dashboard; only admin can
administer accounts. Login/health/readiness/logout are the stated exceptions.
Login and public probes bypass token authentication, including expired
Authorization headers; logout handles only the presented key as described.
Current permission checks cover direct API calls as well as the UI.

## Warehouse and shuttle contracts

`GET /api/warehouse/` returns a WarehouseSnapshot:

- `revision`: current WarehouseState revision; `server_time`: UTC timestamp.
- `counts:{occupied,free,capacity:24}`, excluding A1.
- `locations`: all 25 in row order, each `{code,version,pallet}`; A1 and empty
  locations have `pallet:null`. A pallet contains
  `{id,pallet_number,barcode,item_name,quantity,loaded_at}`.

Materialize locations, their optional pallet and joined WarehouseState in
one SQL query; derive counts and revision from that same result. Separate
count/revision queries could mix states under PostgreSQL Read Committed.
Missing initialization returns `503 not_ready`, not a misleading partial map.

`POST /api/warehouse/load/` accepts
`{destination,location_version,pallet_number,barcode,item_name,quantity}`.
Require the expected location version and an empty storage position. Return
`201` with the snapshot prepared inside the transaction and sent after commit.
A successful load adds
one occupied position; uniqueness or a changed position returns `409`.

`POST /api/warehouse/unload/` accepts
`{location,pallet_id,location_version}`. Require the expected UUID and version
to match current stock. Return `200` with the snapshot prepared inside the
transaction and sent after commit. The pallet leaves stock through A1;
no persisted A1 occupancy or clear
step exists. An empty, changed or reloaded location returns `409 stock_changed`.

For either mutation: validate syntax without database uniqueness queries,
then begin a short transaction whose first SQL statement increments the
singleton revision. That write serializes SQLite writers and locks the row
on PostgreSQL. Re-read the actor's activation/current role, location version and current
database constraints after obtaining the lock. Mutate stock and increment
that location's version; rollback restores both counters on any failure.
Materialize the response snapshot before releasing the lock, then send it
after commit; a post-commit read must not produce a rollback-labelled failure.
All stock writers use this path. Catch database errors after leaving the
transaction; `select_for_update()` alone is not a SQLite safeguard.

The client never automatically retries writes. A timeout, lost response,
network failure or untrusted 5xx has an uncertain outcome: refresh first.
Compare a load's details/destination or an unload's original UUID/version
with current stock. If reconciliation is inconclusive, state that clearly
and require deliberate user action; do not claim the operation failed or
resubmit an old request. Location versions also stop an old request from
applying to a later reuse of the same position. There is no idempotency ledger.

`GET /api/shuttle/` returns `{identifier,status,battery_percent}` from the
database. Loading/unloading is immediate and does not simulate shuttle motion,
status transitions or battery consumption.
Shuttle status/battery are informational and do not gate stock operations.

## Dashboard contract and history meaning

`GET /api/dashboard/` is admin/auditor-only. Its data contains:

- `current:{occupied,free,capacity:24,revision}` from one current snapshot.
- `server_time`, fixing the UTC date used for the entire response.
- `history:{source:"synthetic_samples_v1",timezone:"UTC",period:{start,end},samples}`.
  `samples` contains seven ascending completed UTC dates, yesterday minus six
  through yesterday, each `{date,occupied,free}`. For each date,
  `occupied=(date.toordinal()*7+3)%25` and `free=24-occupied`.

The chart is labelled **reproducible samples**, not observed activity.
Completed-date values are deterministic and stable; live stock operations
never change them. Live counts remain separate and need not equal the last
sample. Dates roll forward on reads with no history writes, cron, midnight
job or stock-change tracking. This deliberately trades real historical
analytics for the permitted reproducible sample history.

## User administration contract

UserSummary is `{id,username,role,is_active,version}`. Usernames contain 3–150
ASCII letters/digits or `_.@+-`, are trimmed and case-sensitive. New/reset
passwords contain 12–128 characters without whitespace and pass Django's
password validators; never trim them or return their value. Login only
verifies credentials. Organizer seed passwords are treated separately below.

- `GET /api/users/` returns `data:{users:[UserSummary]}`, ordered by ID;
  no pagination is needed for this small exercise.
- `POST /api/users/` accepts `{username,password,role}` with role `auditor` or
  `technician`; return `201` and UserSummary with `is_active:true,version:0`.
  Duplicate username returns `409`; no public registration or admin promotion.
- `PATCH /api/users/{id}/` accepts `{expected_version,role?,is_active?}` with
  at least one change. Username is immutable. Role may be auditor/technician;
  omitting it preserves an existing admin role. Return `200` and UserSummary.
  Role changes keep the token but immediately change current permissions;
  disabling deletes it, so re-enabling requires login again.
- `POST /api/users/{id}/reset-password/` accepts `{expected_version,password}`;
  return `200` and UserSummary. Reset preserves role/active state and revokes
  the target token. Self reset is allowed with explicit UI confirmation and
  immediate sign-out; the old password/token cannot be reused.

Admin changes first acquire the global state lock using a no-op write, then
recheck the actor's activation/admin role, lock the target Profile, reload and compare
`expected_version`. Apply each change and increment that profile version in
the same transaction. Never disable/demote yourself or remove the last active
admin (`409 protected_admin`). Concurrent admin changes therefore cannot
remove every admin. Lock order is global state (where needed), Profile, User,
then Token; admin changes do not increment warehouse revision.

## Seed and verification obligations

Seed only from the six nonempty evaluator variables; require three distinct
usernames and fail invalid setup clearly. Use Django password
helpers without imposing the new/reset-user password policy on organizer
values. Use explicit demo ownership; unrelated username collisions fail
clearly. Update only designated demo accounts. Do not rehash or revoke a
token when its supplied password already matches; revoke when it changes.
Use the same account lock order as login/reset. The complete seed is atomic.
Its first SQL statement inserts WarehouseState `id=1` with `revision=0` and
`initial_stock_initialized=false`, using `ON CONFLICT (id) DO NOTHING` so an
existing singleton is never overwritten. Then acquire its write lock with a
no-op update of `id=1`, requiring one matched row, before reading seed state,
validating ownership or preparing accounts/warehouse. This creates the row
before relying on its lock and avoids a read-to-write upgrade on SQLite.
Concurrent seed attempts must serialize or fail cleanly on lock contention;
handle database errors outside the transaction. Failure rolls back singleton
creation and all other seed changes together.
[SQLite conflict handling](https://www.sqlite.org/lang_upsert.html),
[PostgreSQL conflict handling](https://www.postgresql.org/docs/current/sql-insert.html#SQL-ON-CONFLICT)

Prepare all 25 locations, singleton state and shuttle `SH-01` (`idle`, 82%).
Warehouse bootstrap is one atomic transaction: structural rows, initial stock
and the initialization flag succeed together or all roll back.
On first initialization only, place eight deterministic synthetic pallets
at A2,A3,B1,B2,C3,D4,E1,E5, numbered DEMO-01 through DEMO-08 in that order.
Use barcodes DEMO-BC-01 through DEMO-BC-08, names Synthetic item 01 through 08
and quantities 10 through 80 in steps of ten. Fixture UUIDs are predefined;
initial loaded_at is the captured setup time, preserved on repeat setup.
Initialization collisions fail without replacing unrelated stock. Set
`initial_stock_initialized` only after successful initialization. Repeat
setup must not resurrect unloaded fixtures, wipe ordinary stock or duplicate
accounts; add missing structural rows without resetting existing ones. Sample
history needs no database seed because its date function is reproducible.

`GET /health/` returns `200` with `data:{status:"active"}` without checking the
database; the later server-active indicator reports only process reachability.
`GET /ready/` returns `200` with `data:{status:"ready"}` only when the database
is reachable, all 25 locations and one shuttle exist and initialization is
complete; otherwise return `503 not_ready`. Neither reveals private details.

Later verification must cover fresh singleton creation, concurrent bootstrap
without partial setup, fresh SQLite setup and repeated seeding,
expiry/logout/reset/role changes, allowed/denied direct API calls, concurrent
same-location writes on SQLite/PostgreSQL, uncertain outcomes and independent
live/sample counts. UI integration uses the real running API; no reset
endpoint, mock business backend or destructive default setup is proposed.

Session verification must also demonstrate:

- Login saves the token in `sessionStorage`; reload restores it and waits for
  a successful `/api/auth/me/` response before showing protected content,
  using current permissions rather than cached role data.
- Reload and repeated `/me/` calls leave the original expiry unchanged.
  At eight hours, including after reload, `401` clears storage and user state.
- Logout clears the token even with a lost response. Tokens revoked by logout,
  password reset, deactivation or a newer login cannot restore a session;
  their `401` clears storage. Role changes retain the token but `/me/` and
  direct API requests use the changed database permissions.
- Network interruption, timeout or temporary `5xx` during restoration keeps
  the stored token, withholds protected content and offers validation retry.
  Recovery restores access only after `/me/` succeeds; if the token expired
  or was revoked meanwhile, the resulting `401` clears it instead.

## Production preparation and local verification

Production serving was first verified locally and is now deployed through the
existing Render setup; hosted evidence and remaining gates are recorded below.
[requirements.txt](requirements.txt) pins **Gunicorn 27.0.1**, exercised on Python
3.13.7; [.python-version](.python-version) pins that runtime for Render.
There are no Django static pages/assets, so no static middleware/build step was
added. The UI is a separate static deployment.

Use a **fresh production environment**, not the local `.env` export:

- `DJANGO_ENVIRONMENT=production`, `DJANGO_DEBUG=false`.
- `DJANGO_SECRET_KEY`: private random value, at least 50 characters; evaluator
  keys, known placeholders and weak keys are rejected.
- `DJANGO_ALLOWED_HOSTS`: exact API hostname, without wildcard, URL or port.
- `DATABASE_URL`: approved dedicated PostgreSQL URL. `SQLITE_PATH` must be
  **absent**, including no empty override. Production refuses a missing/non-PG
  database; TLS is required and connect timeout is fixed to five seconds.
- `DJANGO_TRUST_PROXY_HTTPS=true`: only behind Render's trusted edge (or an
  equivalent proxy that strips/sets `X-Forwarded-Proto`). Never use this trust
  setting for an unprotected directly exposed process.
- `CORS_ALLOWED_ORIGINS`: eventual exact UI HTTPS origin; no wildcard. It may
  remain empty during an API-only probe, until that UI origin is known.
- All six `EVAL_*` variables supplied privately, using hosted `demo_admin`,
  `demo_auditor`, `demo_technician` and distinct disposable hosted passwords.
- `PORT`: supplied by Render; start rejects missing/invalid values.

At each explicitly authorized deployment, use repository-root commands:

```sh
sh scripts/build.sh
sh scripts/start.sh
```

The fail-fast build installs pinned requirements, runs production deployment
checks, migrates and seeds. Start binds `0.0.0.0:$PORT` using one Gunicorn worker,
two threads and a 30-second request timeout; it does not migrate or seed again
on a restart/cold wake. One worker preserves the scope of the process-local
login throttle; multiple instances/workers still require a shared limiter.
A build can commit migrations/seed before a later deployment fails; deployment
failure does not imply database rollback.

Production enables trusted HTTPS detection, HTTPS redirects for business
routes, secure cookie defaults, frame protection and a one-hour initial HSTS
policy. HSTS subdomains/preload warnings are explicitly silenced because this
API hostname does not claim ownership of every child hostname or preload entry.
The token API still uses authorization headers, not cookie sessions. Local
mode retains evaluator SQLite and loopback HTTP without trusting proxy headers.

**Readiness caveat:** Render accepts redirects as healthy. `/ready/` and
`/health/` therefore bypass the application HTTPS redirect so an internal HTTP
probe returns its actual readiness status. Configure the provider health path
as **`/ready/`**, not `/health/`; the latter proves only process reachability.
Public HTTP→HTTPS handling remains at Render's edge. Hosted probes return real
200 JSON and protected HTTPS responses carry HSTS, as checked below.

Repeatable local configuration/serving checks that do not contact a PostgreSQL
database:

```sh
SQLITE_PATH=:memory: python manage.py test warehouse.tests.test_production --noinput
python scripts/verify_production.py
```

The seven configuration tests pass; the portable smoke check passes actual
Gunicorn startup/port, public health, business-route redirect, trusted HTTPS
401/HSTS, exact CORS, and `/ready/` **503 without redirect**. Its database address
is an owned, bound-but-not-listening loopback port. No existing database is used
or created. Production deployment checks pass with two documented HSTS-policy
warnings silenced. This verifies configuration and serving, **not** PostgreSQL
migrations, durability or provider behavior. Shell syntax and dependency
consistency checks also passed. Hosted HTTPS is checked separately below.

Primary references: [Gunicorn release](https://pypi.org/project/gunicorn/27.0.1/),
[Gunicorn proxy/settings](https://gunicorn.org/reference/settings/),
[Django deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/),
[Render TLS/proxy](https://render.com/tutorials/web-service-vs-static-site/web-services),
[Render health checks](https://render.com/docs/health-checks),
[Render deploy phases](https://render.com/docs/deploys),
[Render Python version](https://render.com/docs/python-version).

## Hosted verification and remaining release gates

On **2 December 2026**, the reviewed source deployed to the existing Free Render
service with production checks, migrations and seed successful on PostgreSQL 18.
`/health/` and `/ready/` returned 200 JSON. All three demo roles logged in and
received the expected warehouse, dashboard and administration permissions;
HTTPS/HSTS and exact UI-origin CORS passed, with no CORS grant to an untrusted
origin. Hosted passwords were privately verified as distinct and valid; they
are absent from source and reports.

An ordinary Render API restart preserved the **same opaque token**, every
warehouse revision/location version/pallet UUID/value, and all account
IDs/roles/activation/versions. The check included a uniquely owned non-demo
account and pallet. Cleanup used the original observed UUID/version, disabled
only confirmed test-owned accounts and preserved all eight original pallets.
Disabled test account records remain; no database reset or demo password change
was used. Local PostgreSQL 15 race tests remain distinct from this hosted
PostgreSQL 18 workflow/persistence proof; no destructive test suite ran on it.

Hosted Chromium results and failure details are in the
[UI README](https://github.com/Kashif-Rezwi/wms-ui#hosted-verification--2-december-2026).
The retained earlier full report has 21 passes/2 failures/1 skip. A later
unchanged hosted run (`npm test -- --timeout=90000`) has 23 passes, no failures
and the same local-only self-reset skip; historical failures remain disclosed.
The default 25-second hosted test allowance and transport root cause remain
limitations; no backend change was justified by the targeted investigation.

Render warns that sleeping Free instances can take **50 seconds or more** to
wake. The UI's 12-second request limit can expire first; wait and retry session
validation. Refresh stock before retrying any potentially completed operation.
The optional availability indicator remains deferred. Free database expiry
covers the calendar requirement through 15 December. Authenticated Billing at
07:41 UTC showed 0.92/750 free hours, 13 MB/5 GB bandwidth and 1/500 pipeline
minutes used, with a $0 pipeline spend limit. These shared, potentially delayed
quotas have headroom at that snapshot; future availability is not guaranteed.
The owner confirms this hosting is card-free; the existing account payment
method was not required for this project.
No payment method, paid resource or new provider resource was added.

Supply exact published full UI/API SHAs with the hosted URLs for delivery.
The 1 December 23:59 IST deadline has passed. The assessment was not submitted
and submission is closed; work continues independently to complete the project.
Future demonstration availability still requires sustainment.

## Current local acceptance checks — 2 December 2026

The current suite passes **82 backend tests**: the earlier 71 plus four portable
separate-connection concurrency cases and seven production configuration cases.
`warehouse.tests.runner.IsolatedDatabaseTestRunner` creates an owned temporary
file-backed SQLite test database, then removes it; it never migrates/resets the
selected working database. This avoids shared in-memory SQLite causing both
competing writers to fail. Mutation assertions still require exactly one winner
and a controlled conflict/busy loser, with no automatic retry or partial change.
The ordinary command includes these races:

```sh
DJANGO_SECRET_KEY=local-test-only SQLITE_PATH=:memory: python manage.py test warehouse --noinput
```

Portable tests cover reset-before-delayed-login, reset revoking a successful
login, simultaneous same-version admin edits and competing loads. They have also
been exercised on an owned temporary **PostgreSQL 15.14** cluster using loopback
TLS: all **82 tests passed in 1.345s**, and the four concurrency cases separately
passed in **0.187s**. Only its owned test databases/cluster were destroyed afterward;
the existing hosted PostgreSQL 18 database was not used for these checks.

For the UI's optional **portable self-reset** test, use only a newly selected
isolated local SQLite file and extra disposable credentials. Keep all six
`EVAL_*` values unchanged. Set a unique `SELF_RESET_ADMIN_USERNAME` beginning
`pw_self_reset_` and a disposable `SELF_RESET_ADMIN_PASSWORD`, then run from this
API root after migration/seed:

```sh
python manage.py shell -c "exec(open('warehouse/tests/create_self_reset_fixture.py').read())"
```

The fixture refuses production, an absent/in-memory SQLite path, evaluator
usernames and existing accounts. Supply the same two `SELF_RESET_ADMIN_*` values
to the UI test shell. The browser test resets only this non-demo admin, verifies
confirmed/lost-response sign-out and old-password/token rejection, then restores
and verifies its original disposable password so it can run again. Without the
extra fixture variables, that test explicitly skips with its safety reason;
the recorded full acceptance runs supplied the fixture and skipped nothing.

The final current-candidate standalone rehearsal passed all **82 backend tests**,
fresh pinned installs, migrations/seed, repeat seed/non-demo preservation and an
ordinary restart. Its connected UI suite passed **24/24 twice**, with no skips,
against the same changed isolated SQLite file and optional self-reset fixture.
This is local candidate evidence, including the isolated PostgreSQL results
above. Hosted PostgreSQL 18 persistence was checked separately as recorded above;
future provider availability and quota headroom remain open.
