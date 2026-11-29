# LifeVault-MVP Implementation Status Audit

**Audit date:** 2026-11-29 (Asia/Calcutta)  
**Scope root:** `lifevault/` inside the workspace  
**Method:** Static inspection of application code, route registrations, frontend API calls and workflows, mobile integrations, models/migrations, tests, configuration, README and docs. No application code or schema was changed.  
**Status vocabulary:** IMPLEMENTED, PARTIALLY IMPLEMENTED, NOT IMPLEMENTED, NEEDS VERIFICATION.

## Section 1: Executive Summary

This repository is a broad MVP with working-looking end-to-end paths for account access, encrypted file backup, mobile native records, file snapshots/history, restore workflows and Windows/macOS desktop scheduled backup. Focused test results from the audit and follow-up implementation sessions are recorded in Section 7. Device/OS integration, deployment configuration and production security need hands-on validation. Documentation is materially stale in places and should not be treated as the implementation source of truth.

**Feature inventory: 60 audited items** (counted as the rows in Sections 2–5): **19 IMPLEMENTED, 25 PARTIALLY IMPLEMENTED, 11 NOT IMPLEMENTED, 5 NEEDS VERIFICATION.** “Implemented” means code and application integration were both found; it is not a production-readiness claim.

Maturity assessment: **feature-rich prototype / early MVP**, with substantial application logic but incomplete platform packaging, operational assurance, integration tests and production hardening. The audit itself was static; targeted follow-up tests are recorded below. No broad runtime or device-level correctness claim is made.

### Repository structure

- `backend/app/`: FastAPI app, SQLAlchemy models, auth/security, storage adapter, routes, desktop agent, startup checks.
- `backend/alembic/`: baseline and incremental migration scripts.
- `backend/tests/`: API/workflow and desktop-agent tests.
- `web/src/`: React/TypeScript dashboard, API client, VCF/ICS parser/export.
- `web/tests/`: VCF/ICS interchange tests.
- `mobile/lib/`: Flutter UI/API, upload queue, encryption and native integration adapters.
- `mobile/test/`: native adapter tests.
- `docs/`: architecture, data model, security, roadmap, checklist and HTTP collection.
- Root app docs/config: `README.md`, `DEPLOYMENT.md`, `docker-compose.yml`.

## Section 2: Implemented Features

| Feature | Description and evidence | Key files |
|---|---|---|
| Account registration and password login | Argon2 password hashing, JWT issuance, current-user endpoint, password schema validation. | `backend/app/routers/auth.py` (`register`, `login`, `me`); `backend/app/security.py` |
| Owner-scoped API authorization | Bearer JWT resolves a user; device and backup operations use owner filters. | `backend/app/dependencies.py`; `backend/app/routers/devices.py`, `backups.py` |
| Password recovery | Emergency recovery-code flow, hashed code, attempt lockout and session security-version bump. | `backend/app/routers/auth.py`; `backend/app/models.py` |
| Device registry | Authenticated create/list/remove; identifier-based upsert and ownership checks. Web/mobile enrollment call paths exist. | `backend/app/routers/devices.py`; `web/src/App.tsx`; `mobile/lib/main.dart` |
| Direct file backup and browsing | Multipart upload, categories, metadata, list/filter, file size limit and quota checks; React and Flutter call API. | `backend/app/routers/backups.py`; `web/src/api.ts`, `App.tsx`; `mobile/lib/api_client.dart` |
| Whole-file deduplication | Account-scoped hash + byte-size match reuses existing backup metadata. This is not chunk deduplication. | `backend/app/routers/backups.py` (`upload_backup`, `complete_upload_session`) |
| Integrity check and recovery readiness | Checks object existence, server-layer decryption and hashes for non-client-encrypted blobs; readiness persists per-item outcome. | `backend/app/routers/backups.py` (`_verify_item`, `verify_backup`, `recovery_readiness`) |
| Download and single-file restore | Authenticated download, storage decrypt, checksum check for server-only-encrypted items; clients save/download, with client decryption where applicable. | `backend/app/routers/backups.py`; `web/src/api.ts`; `mobile/lib/main.dart` |
| AES-GCM encryption at rest | Local/S3 blobs are wrapped using AES-GCM with configured 32-byte key. | `backend/app/security.py`; `backend/app/storage.py` |
| Browser client-side file encryption | Web creates/unlocks vault key envelope and encrypts/decrypts file bytes using WebCrypto AES-GCM; upload marks client encryption and plaintext SHA-256. | `web/src/api.ts` (`createVaultEnvelope`, `unlockVault`, `encryptFile`, `restoreBytes`) |
| Mobile client-side file encryption | Flutter uses cryptography AES-GCM and stores token/queue state using secure storage/shared preferences paths. | `mobile/lib/main.dart`; `mobile/lib/api_client.dart` |
| Vault recovery-key envelope | Backend stores envelopes and key metadata; web/mobile clients derive wrapping key from passphrase and use AES-GCM envelope. | `backend/app/routers/vault.py`; `web/src/api.ts`; `mobile/lib/main.dart` |
| Resumable upload sessions | Backend chunk upload/status/list/cancel/complete routes; mobile queue persists session and nonce to resume on reopening/retry. | `backend/app/routers/backups.py`; `mobile/lib/api_client.dart`, `main.dart` |
| Backup summary and quota | Per-category counts and bytes, latest backup and quota exposed; dashboard displays storage. | `backend/app/routers/backups.py` (`backup_summary`); `web/src/App.tsx` |
| Snapshot/change manifest and file history | Manifests compare logical path, hash, size and mtime; unchanged entries are skipped, changed content becomes version, history and retention routes exist. | `backend/app/routers/file_history.py`; `backend/app/models.py`; `web/src/App.tsx`, `api.ts` |
| Recoverable deletion tombstones | Explicit current-file removal records deletion version; older version download/restore remains possible until retention expiration. | `backend/app/routers/file_history.py` (`tombstone_file`, `restore_file_version`) |
| Selective web restore and signed migration report | Web restore workflow records per-item status, SHA, destination confirmation and report; signing/verification routes exist. | `backend/app/routers/restore_workflows.py`, `launch.py`, `report_signing.py`; `web/src/App.tsx`, `api.ts` |
| Mobile VCF/ICS parsing and export | Parser validates records/events, selects subsets and preserves source properties/timezones/alarms in selected exports. | `web/src/interchange.js`; `mobile/lib/main.dart`; tests in `web/tests/interchange.test.mjs` |
| Rate limiting / abuse prevention | Thread-safe process-local middleware enforces configurable per-user/client and endpoint-group limits; login, registration, recovery, MFA and resource-intensive operations return HTTP 429 with Retry-After when exceeded. The supported Docker deployment is constrained to one API worker and one Compose instance. | Startup rejects common multi-worker environment settings; Docker pins one Uvicorn worker and Compose prevents scaling the named API service. Counters reset on restart; horizontal/custom deployments must enforce the same single-process constraint or add shared storage. | `backend/app/rate_limit.py`; `backend/app/config.py`; `backend/app/startup.py`; `backend/app/main.py`; `backend/Dockerfile`; `docker-compose.yml` |

## Section 3: Partially Implemented Features

| Feature | What works | Missing / limitation | Evidence |
|---|---|---|---|
| User profile/account management | `GET /auth/me`, registration and recovery exist. | No profile editing, account closure/data erasure workflow, email change or user-facing session listing/revocation. | `backend/app/routers/auth.py`; `backend/app/models.py` |
| MFA and email verification | TOTP setup/enable/disable/login and email OTP challenge/login code routes are present. | Email OTP depends on SMTP configuration; no verified-email lifecycle, recovery/backup codes, administrative policy or abuse/rate controls. Not fully proven in external SMTP environment. | `backend/app/routers/security.py`; `backend/app/config.py` |
| Session/token management | Expiring JWT with security version and MFA-pending tokens; password recovery revokes previous versions. | Bearer token persisted in browser `sessionStorage`; no refresh/rotation, per-session revocation UI or device-bound session. | `backend/app/security.py`; `web/src/App.tsx`; `mobile/lib/main.dart` |
| Backup progress/retry | Web session retry and mobile resumable chunk queue/session IDs exist. | No mobile OS background worker; user must reopen/retry. Direct web upload path is whole-file and does not use resumable sessions. Progress/reporting across restarts is limited. | `web/src/App.tsx`, `api.ts`; `mobile/lib/main.dart` |
| Snapshot history scope | Web and desktop flows create snapshots and versions; backend supports retention/history/restore. | Flutter uploads use resumable upload and snapshot helper code, but integration coverage and history inclusion differ by upload path; README explicitly says mobile uploads are not included in history. Treat mobile history as incomplete. | `mobile/lib/snapshot_manifest.dart`, `main.dart`; `backend/app/routers/file_history.py`; README |
| Deduplication | Whole-file owner-level hash/size dedup; identical selected uploads may reuse records. | No chunk/block dedup or cross-device delta transfer. | `backend/app/routers/backups.py`; README; `docs/ROADMAP.md` |
| Scheduled folder backup | Windows/macOS runner polls schedules, scans and hashes files, uploads changed files, reports errors and has install/uninstall logic. | Requires installed agent and logged-in desktop environment; Linux absent. Deletion detection is absent (explicit tombstone required). Need real OS task/launchd validation. | `backend/app/desktop_agent/`; `backend/app/routers/launch.py`; README |
| Device sync | Shared account inventory is visible cross-client; devices can register/remove. | No device-to-device sync protocol, sync state propagation, conflict resolution or automatic change synchronization. | `backend/app/routers/devices.py`; README |
| Selective/full restore | Per-file and selected migration workflows; mobile native contact/calendar restore and desktop folder restore code. | No full device/system restore. Destination writes depend on platform permissions and user confirmation. Restore conflict policy is mostly duplicate review, not general file conflict resolution. | `backend/app/routers/restore_workflows.py`; `mobile/lib/main.dart`; README |
| File history | Version download and restore routes, tombstones and retention. | No automatic discovery of files removed from source scan; upload paths not uniformly history-aware; restore response is a downloadable verified artifact, not a universal in-place overwrite. | `backend/app/routers/file_history.py`; README |
| Storage adapter | Local filesystem and AWS S3 adapter, S3 startup checks, optional KMS server-side encryption. | No local NAS/network destination; operational behavior, permissions, IAM and real S3 compatibility not verified. S3 calls are non-streaming bytes. | `backend/app/storage.py`; `backend/app/startup.py`; `DEPLOYMENT.md` |
| Platform-neutral file management | List, filter, upload, download, delete and storage summary work at API/UI level. | No folder hierarchy in normal backup items; no metadata editing/search backend; deleted direct uploads are hard-deleted; mobile library UI is simpler than web. | `backend/app/routers/backups.py`; `web/src/App.tsx`; `mobile/lib/main.dart` |
| Native contacts | Flutter adapter and UI permission/read/selection/VCF/restore paths; adapter tests exist. | Host Android/iOS projects and permissions are not checked in; plugin/platform field mapping and actual-device restore are unverified. | `mobile/lib/integrations/native_contacts.dart`; `mobile/ANDROID_MANIFEST_NOTES.md`; `mobile/IOS_MIGRATION_NOTES.md` |
| Native calendar | Flutter adapter and UI permission/select/ICS/restore-to-calendar paths; adapter tests exist. | Same missing host manifests; platform availability, event field mapping, time zones and device plugin behavior need device verification. | `mobile/lib/integrations/native_calendar.dart`; platform notes |
| Media/file access | Explicit file picker and photo/video picker flows exist; Android/iOS adapters distinguish capabilities. | App host projects/config not present, and broad platform permission behavior cannot be validated by source-only review. | `mobile/lib/integrations/file_access.dart`, `media_library.dart`; platform notes |
| Mobile background/queue | Queue and retry state are persisted and retried when app is reopened. | No guaranteed OS background transfer or scheduler. | `mobile/lib/main.dart`; README |
| Web dashboard | Dashboard includes backup/status, device, desktop schedule, history, retention and restore controls. | No browser background folder scan; responsive behavior and all controls are not browser/device tested. Some dashboard status labels can be stale from API. | `web/src/App.tsx`, `web/src/styles.css` |
| Recovery readiness | Readiness checks all backups and records status. | Client-encrypted item check can only confirm server-layer decryptability, not the user's vault key or plaintext checksum; so “verified” is not proof of end-to-end recoverability. | `backend/app/routers/backups.py` (`_verify_item`) |
| Encryption/key recovery | Client encryption and passphrase envelope exist; server storage encryption layered beneath it. | Key rotation endpoint/data model does not establish re-encryption of all existing content; no independent key escrow/recovery validation or rotation test. Losing passphrase/key loses client-encrypted content. | `backend/app/routers/vault.py`; `web/src/api.ts`; `docs/SECURITY.md` |
| Production database and migrations | PostgreSQL URL and Alembic scripts/config; Compose provisions Postgres; startup can check connection. | Baseline migration is empty; subsequent migrations call `Base.metadata.create_all` and add columns. Upgrade/downgrade and fresh/existing production data behavior need review and live DB testing. | `backend/alembic/versions/`; `backend/app/database.py`; `DEPLOYMENT.md` |
| Deployment stack | Dockerfile and Compose include API, Postgres, web dev server, S3 configuration and startup migrations. | Compose web runs Vite dev server, CORS is localhost-only, no TLS/reverse proxy, monitoring or production web image. Local production-quality deployment is incomplete. | `docker-compose.yml`; `backend/Dockerfile`; `DEPLOYMENT.md` |
| API documentation | FastAPI generates OpenAPI; `docs/LifeVault_API.http` is present. | HTTP collection and other docs were not verified for every new route. README API overview omits many routes and contradicts actual migration-plan response. | `backend/app/main.py`; `docs/LifeVault_API.http`; README |
| Native platform builds | Flutter application source/dependencies present. | Android and iOS host projects absent; no checked-in desktop Flutter host support. App build/install cannot be completed from repository alone without generating/configuring hosts. | `mobile/`; `mobile/ANDROID_MANIFEST_NOTES.md`; `mobile/IOS_MIGRATION_NOTES.md` |
| Error handling/notifications | UI and API surface errors, runner persists last error/run status. | No push/email notifications for stale or failed backups; error handling is not centrally monitored or user-alerted. | `web/src/App.tsx`; `mobile/lib/main.dart`; `backend/app/desktop_agent/runner.py` |
| Desktop security | Per-agent random credential, hashed server-side, revocation, OS credential storage logic. | Agent token lifecycle, local endpoint TLS, credential theft threat model and Windows/macOS lifecycle unverified; desktop credential has no narrowly scoped per-schedule permission. | `backend/app/routers/launch.py`; `backend/app/desktop_agent/` |

## Section 4: Not Implemented Features

| Feature | Why classified missing | Why it matters |
|---|---|---|
| Chunk-level delta synchronization | Chunks support resumable whole-file transfer only; no block manifest/delta algorithm exists. | Large changed files must be uploaded again; bandwidth and time costs. |
| Cross-device automatic synchronization | Devices share a vault listing but there is no syncing daemon/protocol or conflict engine. | A backup vault is not a continuously synchronized file system. |
| Linux desktop backup agent | Agent and schedule platform choices support Windows/macOS only. | Linux folder scheduling is unavailable. |
| Mobile OS background scheduler | No WorkManager/BGTaskScheduler integration; explicit reopen/retry is required. | Backups can remain pending while app is suspended/closed. |
| Full-device image/system restore | Explicitly out of scope; no OS image or privileged system APIs. | Users cannot recover complete OS/application state. |
| SMS, call logs, app-private/WhatsApp data | No source integrations; product docs explicitly disclaim these categories. | No such data can be backed up through this product. |
| NAS/local network backup target | No local network storage destination or protocol. | Restore/export still depends on client download or configured cloud storage. |
| Push/email backup notifications | No notification service or provider integration for backup-state events. | Users may not know backup has stopped or failed. |
| Malware scanning/content inspection | No scanning service or upload quarantine. | Malicious files can be stored and later downloaded. |
| Email verification lifecycle | OTP challenge exists for login/2FA, but signup email verification and verified address state are absent. | Account identity and recovery address are not validated. |
| Database/object/key coordinated recovery automation | Docs describe operator procedures only; no backup orchestrator or restore automation. | Disaster recovery depends on external operator processes. |

## Section 5: Needs Verification

| Feature | Code evidence | What needs verification |
|---|---|---|
| Native platform adapters | Flutter plugins, tests and UI integrations exist. | Run Flutter tests and builds with generated Android/iOS hosts; verify permissions, provider behavior and data round-trip on physical devices and supported OS versions. |
| Windows/macOS scheduled runner | Agent runner and unit tests exercise scanning/schedule logic; Windows Task Scheduler install test exists. | End-to-end install, credential storage, wake/sleep, session availability, launchd path and real scheduled uploads on each supported OS. |
| AWS S3 storage and production configuration | Adapter/startup validators and Compose wiring exist. | Validate IAM/KMS permissions, object lifecycle, connectivity, error handling and a full restore using a non-production bucket. |
| MFA email delivery | SMTP implementation plus email challenge/login handlers exist. | Validate SMTP/TLS, expiry, replay/rate controls and delivery. No SMTP runtime was exercised in this audit. |
| Signed restore reports and recovery drill | Signing/report and drill endpoints exist; API tests cover workflow. | Verify key provisioning, rotation, signature trust/verification on consumer side and real recovery drill behavior. |

## Section 6: Module-wise Assessment

- **Backend — PARTIALLY IMPLEMENTED:** Extensive FastAPI routes for auth/security, devices, upload, snapshots, restore, migration and agents. Ownership checks and storage abstractions are visible. Rate limiting is implemented for the enforced single-worker/single-instance deployment; memory-based upload/download, broad reliance on dictionary request payloads, and unverified production route behavior remain.
- **Web — PARTIALLY IMPLEMENTED:** React dashboard integrates numerous backend workflows and WebCrypto client-side encryption. Web unit tests cover only VCF/ICS parsing/export; no component, API integration or browser test suite. Browser token is in session storage; browser has no background folder access.
- **Mobile — PARTIALLY IMPLEMENTED:** Flutter app has file/media, client encryption, resumable queue, contacts/calendar, restore and secure token storage. Host projects and manifests absent; no test execution; snapshot history integration caveat and no OS background execution.
- **Desktop agent — PARTIALLY IMPLEMENTED:** Windows/macOS agent and scheduling flows have code and unit tests. No Linux support; installation/runtime conditions and real-machine integration unverified; no automatic source deletion detection.
- **Database — PARTIALLY IMPLEMENTED:** SQLAlchemy models cover accounts, devices, backups, snapshots, history, MFA, agents and restore reports; SQLite and PostgreSQL URLs supported. Migration baseline is a no-op and later create-all migrations warrant proper migration review.
- **Security — PARTIALLY IMPLEMENTED:** Argon2, JWT ownership checks, AES-GCM at rest, client encryption, recovery envelope, MFA, password-recovery lockout, rate limits and signed reports exist. Rate limits rely on a single API process; no independent review, hardened browser session model, malware scanning, key-rotation proof, or full operational controls. README and docs disagree about end-to-end encryption status.
- **Deployment — PARTIALLY IMPLEMENTED:** Docker/Compose/PostgreSQL/S3 and production startup checks exist. Compose serves Vite dev mode and requires secret provisioning; no TLS ingress, monitoring, alerting or verified DR process.

## Section 7: Testing and Code Quality

### Test inventory

- Backend API suite: `backend/tests/test_api.py` with 13 tests covering registration/upload/list/verify/download, device and password recovery, readiness/drills/reports, TOTP, recovery lockout/client encryption, resumable upload, envelope, restore workflow, desktop migration/signed report, snapshots/history/retention/storage failure.
- Desktop agent suite: `backend/tests/test_desktop_agent.py` with 7 tests covering scanning/exclusions, due checks, retries, failures and Windows scheduler installation.
- Web suite: `web/tests/interchange.test.mjs` with 3 tests for VCF parsing, ICS parsing, and selected exports.
- Mobile suite: `mobile/test/native_contacts_test.dart`, `native_calendar_test.dart`; these exist but were not run.
- Missing explicit test suites found: web UI/components/API workflows, mobile upload/encryption/queue/session recovery, cross-platform E2E, S3/production database integration, iOS/macOS agent install and full browser/device matrix.

### Results in this audit

- **Web:** `npm test` — PASS, 3 tests passed, 0 failed.
- **Backend:** `python -m pytest -q tests` — PASS, 18 passed (20.44s). Repeated with cache disabled: `python -m pytest -q -p no:cacheprovider tests` — PASS, 18 passed (9.54s). Both runs used unique temporary storage and removed it at process exit. SHA-256 inventory of `backend/data`, `backend/storage` and the pre-existing `backend/.test-storage` was identical before and after. The first invocation reported an existing pytest-cache permission warning; the second disabled the cache and passed with only the Starlette/httpx deprecation warning.
- **Mobile:** NOT RUN. Flutter tests were not invoked; platform host projects are absent and running Flutter may create build/tool artifacts. No test result is inferred.
- **Web build:** NOT RUN; not required for the safe test run and would write into the existing `web/dist` directory.
- **P0.3 focused rate-limit/API tests:** `python -m pytest -q -p no:cacheprovider tests/test_rate_limit.py tests/test_api.py::test_login_rate_limit_returns_retry_after tests/test_api.py::test_register_upload_list_verify_download` — PASS, 9 passed. One Starlette/httpx TestClient deprecation warning. Test storage used the P0.1 temporary fixture. SHA-256 inventory of `backend/data`, `backend/storage` and `.test-storage` matched before and after.

### Audit follow-up: P0.1 test isolation

- **Status:** COMPLETED. `backend/tests/test_api.py` now assigns a unique `tempfile.TemporaryDirectory` to `STORAGE_DIR` before importing the app and registers cleanup for that generated directory only. The API and desktop-agent suites passed twice, and protected data inventories remained unchanged.
- **Files changed:** `backend/tests/test_api.py` (test fixture only). No application source, database schema, backup data or encrypted artifact was modified.
- **Remaining limitation:** The first test run encountered a write-permission warning for the existing `.pytest_cache`; repeat execution with `-p no:cacheprovider` passed. The Starlette/httpx TestClient deprecation warning remains unrelated to this work package.

### P0.3 rate-limiting implementation

- **Status:** IMPLEMENTED for the supported single-worker/single-instance deployment. Added thread-safe, bounded, expiring fixed-window counters and ASGI middleware. Defaults: anonymous 120/minute, authenticated 300/minute, login 10/minute, registration 5/hour, recovery 5/hour, MFA 10/5 minutes, resource-intensive operations 30/minute. Limits/windows and counter capacity are configurable through Settings environment variables. Over-limit requests receive generic HTTP 429 and `Retry-After`.
- **Identity/proxy behavior:** Valid signed bearer tokens use the token subject for per-user buckets. Unauthenticated requests use the socket peer IP. X-Forwarded-For is ignored unless the peer matches a configured trusted proxy CIDR (`TRUSTED_PROXY_IPS`); the trusted chain is walked from the peer inward. Agent requests remain IP-limited because the credential does not encode a verifiable owner claim at middleware time.
- **Single-process safeguards:** Startup rejects `WEB_CONCURRENCY`, `UVICORN_WORKERS`, or `GUNICORN_CMD_ARGS` values requesting more than one worker. The Docker image explicitly starts Uvicorn with `--workers 1`; Compose assigns a fixed project-scoped container name so the API service cannot be scaled to multiple containers. Custom deployment commands must run one API worker and one instance.
- **Files changed:** `backend/app/startup.py`, `backend/app/main.py`, `backend/Dockerfile`, `docker-compose.yml`, `backend/tests/test_rate_limit.py`, plus this status document and P0.3 in the roadmap. Existing middleware/config and API-focused tests from the first P0.3 session are reused.
- **Verification:** Nine focused middleware/guard/API tests passed. Covered threshold/expiry/reset, identity isolation, trusted/untrusted proxy headers, auth 429/Retry-After and cooldown recovery, single-worker guard rejection/acceptance including application startup, per-user/resource limits and existing registration/upload/verify/download behavior. No credentials or OTPs are logged.
- **Limitations:** Counters are process-local and reset on restart. Horizontal scaling and custom launchers that bypass the documented worker settings are unsupported; use a shared store before scaling. Agent requests remain IP-limited because middleware cannot safely derive the account from an opaque agent credential. Compose YAML parsing passed with the installed YAML parser; Docker CLI was unavailable, so actual Compose startup/scale rejection was not exercised. P0.2 remains BLOCKED and unchanged.

### P0.2 migration inventory and safety result

- **Status:** PARTIALLY IMPLEMENTED; implementation is blocked pending a safe migration-history/rollback plan. No migration, application startup, schema, or existing database files were changed.
- **Disposable fresh SQLite inventory:** Applying `20261121_initial`, `20261122_backup_history`, `20261123_desktop_agent`, and `20261124_restore_workflows` sequentially succeeded. The result has 18 application tables, matching all 18 SQLAlchemy model tables; no missing/extra tables or columns were detected. Final recorded revision is `20261124_restore_workflows` (single Alembic head). `alembic check` reported “No new upgrade operations detected.”
- **Rollback experiment:** `alembic downgrade base` failed on the disposable empty database in `20261123_desktop_agent.py`: SQLite reported `error in index ix_desktop_migration_schedules_run_status after drop column: no such column: run_status`. The downgrade drops an indexed column without first removing/rebuilding its index. No project database or backup storage was involved.
- **Initialization mismatch:** `backend/app/main.py` still calls `Base.metadata.create_all()` and `ensure_sqlite_schema()` at startup. `backend/app/database.py` contains SQLite-only ad hoc ALTERs for user, backup, upload-session and vault-envelope columns. The Alembic scripts do not explicitly represent all those historical ALTERs. In addition, revisions 20261122–20261124 call `Base.metadata.create_all()` using the current model metadata, so their schema effects are not frozen to their revision dates.
- **Upgrade limitation:** A fresh database is verified. A representative existing SQLite/PostgreSQL schema with records was not available for isolated upgrade verification. The recorded baseline revision is empty, and the repository does not identify which unversioned legacy schema shapes must be adopted. Consequently, row-preserving upgrades and a safe rollback path for existing databases are not established. No existing database was inspected or changed.
- **Files inspected:** `backend/alembic.ini`, `backend/alembic/env.py`, `backend/alembic/versions/20261121_initial.py` through `20261124_restore_workflows.py`, `backend/app/models.py`, `backend/app/database.py`, and `backend/app/main.py`.
- **Remaining tasks:** Resolve the SQLite downgrade defect without misrepresenting already-applied revisions; establish supported legacy schema states/adoption rules; move startup schema mutation behind explicit migrations and add a head/schema guard; then verify forward upgrades with preserved sample rows in disposable SQLite and PostgreSQL databases. Until those gates pass, do not deploy a new migration workflow against an existing database.

### P0.4 encryption threat model and compatibility trace

- **Status:** PARTIALLY IMPLEMENTED. Threat model and deterministic compatibility vectors documented 2026-11-29; production encryption behavior, schema, migrations and encrypted artifacts were not changed or accessed.
- **Reviewed:** `web/src/api.ts`, `web/src/App.tsx` vault setup call, crypto sections of `mobile/lib/main.dart`, `backend/app/security.py`, `backend/app/routers/vault.py`, upload/download sections of `backend/app/routers/backups.py`, relevant model fields, and `docs/SECURITY.md`.
- **Artifacts/tests added:** `docs/ENCRYPTION_THREAT_MODEL.md`, `test-vectors/encryption_vectors.json`, `web/tests/encryption_compat.test.mjs`, `mobile/test/encryption_compat_test.dart`, and temporary-storage-only client-opacity and legacy-chunk tests in `backend/tests/test_api.py`.
- **Web result:** 3/3 focused Node tests passed in the previous verification session; not rerun here because neither web source nor its test dependency changed. Existing web API functions produced/decrypted the shared AES-GCM vector, rejected wrong key/tampering, recovered the vault key from both serialized envelope vectors, and reproduced the restore-size failure.
- **28-byte issue:** CONFIRMED. Backend stores the encrypted upload length; client framing adds 12-byte nonce plus 16-byte tag; web compares the decrypted plaintext length to that encrypted length. The actual web restore path rejects when supplied backend size and succeeds with plaintext size. No production code/metadata behavior was changed.
- **Backend results:** Existing `backend/.venv` provides pytest 9.2.0. Five focused API tests PASSED: client-encrypted upload, resumable client-encrypted upload, vault-envelope save/list, incomplete legacy chunk plaintext-to-wrapped lifecycle, and client-ciphertext opacity through server storage/download/verify. A disposable in-process AES-GCM check PASSED for round-trip/framing, wrong storage key, wrong AAD, altered tag and malformed header. TestClient emitted the existing Starlette/httpx deprecation warning. API tests use their disposable `TemporaryDirectory`; project backup directories were not used.
- **Mobile result:** Flutter/Dart are unavailable on PATH (`flutter` command not found); mobile tests were not run. No dependencies were installed.
- **Legacy chunk finding:** Code inspection and the passing isolated API test show incomplete chunks are stored exactly as uploaded. Legacy (non-client-encrypted) chunks therefore contain plaintext before completion; client-encrypted chunks contain client ciphertext. On successful completion the assembled object is wrapped with `LV1` at rest and temporary chunk keys are deleted. Abandoned/incomplete chunk expiry and cleanup are not established by this inspection.
- **Restore-size correction proposal (not implemented):** Preserve existing `size_bytes` semantics and records. In restore clients, compare downloaded byte count to `size_bytes` before client decryption; for client-encrypted content then validate AES-GCM and plaintext SHA-256, without comparing plaintext length to encrypted byte size. For legacy server-only data, the downloaded bytes are already plaintext, so the same byte-count check remains valid. Add tests for client-encrypted success with `size_bytes = plaintext length + 28`, wrong encrypted length rejection, plaintext digest failure, and legacy success. This requires no schema or wire-format change.
- **Remaining verification:** Flutter vector/recovery execution, actual web↔mobile round-trips, mobile parsing of both envelope encodings, nonce lifecycle, wrong-passphrase recovery, and existing-backup behavior remain open. The P0.4 status is PARTIALLY IMPLEMENTED.

### Risks and documentation drift

1. P0.4 trace finds actual WebCrypto and Flutter client-encryption code alongside legacy server-only uploads. `docs/SECURITY.md` and README statements are broader or stale relative to these distinct paths; reconcile claims after interoperability and recovery behavior are verified.
2. Client encryption is not yet a verified blanket end-to-end guarantee: server-only compatibility exists, metadata remains visible, and client-encrypted inner integrity is not checked by the server. Use path-specific claims.
3. `GET /backups/migration-plan` in `backend/app/routers/backups.py` advertises Android supported but iOS/Windows/macOS unsupported/planned, despite native integrations and desktop agent code elsewhere.
4. `docs/ROADMAP.md`, `docs/ARCHITECTURE.md`, `docs/DATA_MODEL.md`, and `docs/IMPLEMENTATION_CHECKLIST.md` describe several features as future or unchecked even though corresponding code exists (snapshots/retention, desktop agent, resumable uploads, MFA, native integrations). Conversely README claims should be verified against actual device integration.
5. README route list is incomplete and does not represent new security, vault, launch, restore-workflow, snapshot/history and agent routes.
6. Test counts show substantial API/agent coverage, but static test presence is not evidence of passing tests. Later P0.1/P0.3 focused results are recorded above; other suites remain unverified here.
7. Migration baseline `20261121_initial.py` has empty upgrade/downgrade. Later migrations use `create_all`; this is a material schema lifecycle risk when upgrading a populated installation.

## Section 8: Prioritized Implementation Roadmap

Complexity estimate is relative to the repository as inspected.

| Priority | Task | Dependencies | Affected modules | Complexity |
|---|---|---|---|---|
| P0 | Reconcile encryption claims and publish precise upload-path/key recovery guarantees; verify envelope recovery end to end. | Agree supported threat model and formats. | README, docs/security, web, mobile, backend/vault | Medium |
| P0 | Establish safe isolated backend test storage/database, then run the existing suite and fix failures. | Test fixture configuration. | backend/tests, backend configuration | Low |
| P0 | Replace empty baseline / create-all migration pattern with explicit versioned schema migrations and test fresh + upgrade paths. | Supported DB versions and migration policy. | backend/alembic, models, deployment | High |
| P0 | Rate limiting for login, recovery, OTP and upload endpoints (completed for single-worker/single-instance deployment; shared store required before scaling). | Single-process safeguards are in place; use a shared store before horizontal scaling. | backend security, deployment | Medium |
| P0 | Verify real production restore of database + objects + encryption/signing keys; automate and document repeatable drill. | Isolated staging PostgreSQL/S3 and key policy. | deployment, backend, operations docs | High |
| P1 | Make migration-plan/platform capability response derive from real supported clients and keep API docs synchronized. | Capability matrix. | backend/backups.py, docs/API, web | Low |
| P1 | Implement genuine background upload/schedule for mobile or explicitly productize foreground retry behavior. | Android/iOS host setup and OS constraints. | mobile, platform hosts, backend upload sessions | High |
| P1 | Add robust cross-device synchronization/conflict semantics or clearly scope the product to backup-and-restore. | Product decision, version model. | backend, web, mobile, desktop | High |
| P1 | Add deletion detection to folder snapshots and configurable tombstone/restore workflow. | Stable logical-path inventory and deletion policy. | desktop agent, snapshot routes, web | Medium |
| P1 | Integrate Flutter uploads into snapshot/version history consistently and add lifecycle tests. | Decide logical paths for media/documents/native records. | mobile, backend file_history | Medium |
| P1 | Add complete account management: profile change, account deletion/export lifecycle and session/device revocation controls. | Retention/deletion policy. | backend auth/devices, web/mobile | Medium |
| P1 | Run native Android/iOS integration and restore testing with generated hosts; check permissions, API levels, data round-trip. | Flutter SDK, Xcode/Android toolchain, devices. | mobile integration adapters/platform config | High |
| P1 | Validate desktop installation and real scheduled runs on Windows and macOS; document supported session/power conditions. | Test machines and OS credentials. | desktop agent, launch API, web | Medium |
| P1 | Add a production web build/container, TLS ingress, production CORS, secrets and health/ready deployment checks. | Deployment target. | Docker/Compose, web, backend | Medium |
| P2 | Add cross-platform end-to-end/UI integration tests and S3/PostgreSQL integration suite with isolated fixtures. | CI services and safe test environment. | backend, web, mobile, CI | High |
| P2 | Add user-facing backup failure/stale notifications and centralized monitoring/audit events. | Notification provider and event policy. | backend, web/mobile, deployment | Medium |
| P2 | Add malware scanning, streaming uploads/downloads and large-file limits compatible with client encryption. | Scanner and object storage design. | backend/storage, deployment | High |
| P2 | Validate S3 adapter, IAM/KMS and key rotation/re-encryption semantics. | Dedicated non-production bucket/KMS. | backend/storage/security, deployment | Medium |
| P2 | Improve recovery conflict handling for file paths, contacts and calendar events; test repeated restore/idempotency. | Destination identity/conflict policy. | web/mobile, restore workflows | Medium |
| P3 | Add Linux agent and optional NAS/local network destinations. | Product/platform choice. | desktop agent, storage adapters, UI | High |
| P3 | Add chunk-level delta sync and cross-device changed-block transfer. | Stable content manifest and conflict model. | backend, web/mobile/desktop | High |
| P3 | Expand platform integrations only where supported APIs permit them; maintain explicit unsupported categories. | Official API and privacy review. | mobile/backend/docs | High |

## Section 9: Final Feature Checklist

### Authentication, security and accounts

- [x] Registration and password login code
- [x] JWT bearer auth and owner-scoped access checks
- [x] Emergency password recovery code
- [x] TOTP MFA code path
- [ ] Email verification at registration
- [x] Configurable rate limiting with single-worker/single-instance safeguards; shared counters required before scaling
- [ ] Profile edits and account deletion lifecycle
- [ ] Browser hardened session and session revocation UI
- [ ] Independently validated key rotation and loss recovery

### Backup, storage and file management

- [x] User-selected file uploads and category listing
- [x] Whole-file hash/size deduplication
- [x] Storage quota summary/enforcement
- [x] AES-GCM server-side at-rest storage
- [x] Web/mobile client-side file encryption code
- [x] Resumable chunk upload API and mobile retry queue
- [ ] Chunk-level delta synchronization
- [ ] Cross-device automatic sync/conflict resolution
- [x] File version history, retention and explicit tombstones
- [ ] Automatic source deletion detection
- [ ] Uniform mobile upload snapshot history
- [x] Download, integrity verification and local ZIP export

### Restore and platform support

- [x] Selective restore/migration workflow and report
- [x] Web VCF/ICS export workflow
- [x] Mobile native contacts and calendar read/restore code
- [x] Windows/macOS desktop agent code and schedules
- [ ] Verify native contact/calendar behavior on real devices
- [ ] Verify desktop agent schedules on real Windows/macOS hosts
- [ ] Linux desktop agent
- [ ] Mobile OS background scheduling
- [ ] Full device/system restore, SMS, call logs or app-private data (out of scope)
- [ ] NAS/local network backup

### Quality, operations and deployment

- [x] Backend API/agent tests present
- [x] Web VCF/ICS tests present and passed in this audit (3/3)
- [ ] Run backend tests after isolating persistent storage fixture
- [ ] Run Flutter tests and platform builds with generated hosts
- [ ] Web UI/API and cross-platform end-to-end tests
- [x] Dockerfile, Compose, PostgreSQL and S3 configuration code
- [ ] Explicit versioned baseline schema migrations
- [ ] Production web server/TLS ingress/monitoring
- [ ] Verified database + object + key disaster recovery
- [ ] Malware scanning and backup failure notifications

---

### Key code references

- Backend route registration and health/readiness: `backend/app/main.py`
- Account/security: `backend/app/routers/auth.py`, `security.py`, `dependencies.py`
- Backups/chunks/summary/export: `backend/app/routers/backups.py`
- Snapshots/history/retention: `backend/app/routers/file_history.py`
- Desktop scheduling and signed reports: `backend/app/routers/launch.py`, `backend/app/desktop_agent/`
- Migration/restore workflow: `backend/app/routers/restore_workflows.py`
- Models and schema: `backend/app/models.py`, `backend/alembic/versions/`
- Client encryption/API: `web/src/api.ts`; `mobile/lib/main.dart`, `api_client.dart`
- Platform integrations: `mobile/lib/integrations/`, platform migration notes
- Tests: `backend/tests/`, `web/tests/`, `mobile/test/`



