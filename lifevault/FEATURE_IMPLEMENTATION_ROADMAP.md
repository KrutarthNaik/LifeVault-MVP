# LifeVault Feature Implementation Roadmap

**Prepared:** 2026-11-29. **Source:** Full review of IMPLEMENTATION_STATUS.md (25 partially implemented, 12 not implemented, 5 needing verification). This is planning only; no application changes are included.

## Use and safety rules

Work one phase per session. Keep each change behind the stated acceptance criteria. Use disposable database, storage and cloud resources. Never test migrations or deletion against backend/data, backend/storage or backend/.test-storage. Preserve compatibility with existing backups, upload sessions and encrypted blobs. Do not rebuild existing modules when a route, adapter, UI flow or test can be extended. Items explicitly out of scope require a product/platform decision, not routine implementation.

**Risk gates:** Highest data-loss risks are migrations, key rotation/recovery, snapshot identity, deletion/tombstones, retention, restore conflicts, background retry and sync deletion propagation. Highest security risks are auth/OTP abuse, token handling, agent credentials, public file intake and secret configuration. Require isolated data, backup/rollback plan and tests before merge.

## Dependency map

- P0.1 test isolation -> all backend verification and migration work.
- P0.2 explicit migrations -> P0.6 staging disaster-recovery drill and P2.8 S3/Postgres verification.
- P0.3 abuse controls -> P0.5 session/account work and P0.8 email verification.
- P0.4 encryption threat model -> P0.5 sessions, P1.2 mobile history, P2.4 web resumability, P2.12 key rotation, P3.2 block sync.
- P0.7 production secret policy -> P0.6 recovery and P2.3 desktop OS verification.
- P1.2 stable mobile paths -> P1.3 deletion detection, P1.4 sync design and P1.5 restore conflicts.
- P1.7 transfer states -> P1.10 mobile background and P2.4 web resumability.
- P2.1 generated hosts -> P2.2 native verification and P1.10 mobile scheduler.
- P1.4 sync/conflict protocol -> P3.2 delta synchronization.
- P1.9 production deploy -> P2.6 notifications/monitoring.
- P2.8 storage validation and P2.10 streaming -> P2.9 scanning.
- P2.3 verified agent protocol -> P3.1 Linux agent.

## Work-item format

Every item gives current status, reusable code, files/modules, dependencies, implementation steps, tests/acceptance criteria, complexity and priority. The exact audit status is retained; where an audit row combines an existing partial workflow with a missing subfeature, both are stated.

## P0 — Critical security issues and blockers

### P0.1 Safe backend test isolation
- **Status:** COMPLETED — 2026-11-29 (test storage isolation; see implementation note in IMPLEMENTATION_STATUS.md).
- **Reuse/files:** Existing in-memory SQLite API fixture; backend/tests/test_api.py, backend/tests/test_desktop_agent.py, test configuration.
- **Depends on:** None; prerequisite for backend test execution.
- **Steps:** Move blob/signing artifacts to unique temp directories; ensure cleanup only touches generated paths; document isolated invocation.
- **Tests/acceptance:** SATISFIED. API and agent suites passed twice with isolated temp storage; before/after hashes of backend/data, backend/storage and pre-existing .test-storage matched. Temp test storage was removed at process exit.
- **Complexity:** Low. **Priority:** P0.

### P0.2 Explicit versioned database migrations
- **Status:** PARTIALLY IMPLEMENTED — BLOCKED after disposable inventory (2026-11-29). No schema or migration changes made; see P0.2 findings in IMPLEMENTATION_STATUS.md.
- **Reuse/files:** SQLAlchemy models and Alembic history; backend/alembic/versions, env.py, backend/app/models.py, database.py, deployment startup.
- **Depends on:** P0.1 (complete); still requires representative legacy SQLite/PostgreSQL schema inventory and a decision on how to preserve the existing revision IDs while making their behavior reliable.
- **Inventory evidence:** Fresh SQLite upgraded sequentially through all four revisions; 18 tables and columns match model metadata; one Alembic head; `alembic check` reports no drift. `downgrade base` fails on SQLite at 20261123 because `run_status` is dropped while its index exists. Existing startup also runs `create_all` and SQLite-only ALTERs outside Alembic.
- **Remaining steps:** First design a safe, forward-only path for known unversioned legacy schemas; correct/document rollback only where safe without silently invalidating applied history; replace startup schema mutation with migration enforcement only after compatibility is demonstrated; add disposable row-preservation and PostgreSQL tests.
- **Tests/acceptance:** Fresh upgrade and model comparison pass. Existing-row upgrade, PostgreSQL behavior, repeat-forward upgrade and safe rollback are NOT VERIFIED; package remains blocked until those criteria are satisfied. Never test on project data directories.
- **Complexity:** High. **Priority:** P0. **Risk:** Schema/data loss.

### P0.3 Rate limiting and abuse controls
- **Status:** IMPLEMENTED (2026-11-29) for the enforced single-worker/single-instance deployment model. P0.2 remains BLOCKED and is not a dependency of this work package.
- **Reuse/files:** Existing recovery lockout, auth/MFA dependencies, Settings and rate-limit middleware; safeguards in backend/app/startup.py, backend/app/main.py, backend/Dockerfile and docker-compose.yml; focused tests in backend/tests/test_rate_limit.py and tests/test_api.py.
- **Depends on:** No database/schema dependency or external service. The supported deployment explicitly uses one API worker and one API instance.
- **Implemented:** Existing thread-safe bounded fixed-window counters expire/reset; configurable global and route-group limits; valid bearer requests key by JWT subject; anonymous clients key by peer IP; trusted proxy CIDRs gate X-Forwarded-For; login/register/recovery/MFA and expensive backup operations have tighter buckets; generic 429 includes Retry-After. Startup rejects common worker environment settings above one. Docker pins Uvicorn to one worker and Compose's fixed container name prevents service scaling.
- **Tests/acceptance:** PASSED nine focused middleware/worker-guard/API tests: within/above limit, expiry/reset and login cooldown recovery, different identity/user isolation, trusted/untrusted proxy chain, actual login 429/Retry-After, rejection of multi-worker environment settings at helper and application startup, acceptance of one worker, and existing register/upload/verify/download behavior. No credentials/codes are logged.
- **Limitations:** Counters are process-local and reset on restart. Horizontal scaling is unsupported until a shared counter store is introduced. Custom launchers must honor the single-worker/single-instance requirement; startup checks common environment settings but cannot inspect every external supervisor's CLI flags. Agent-authenticated requests use IP identity because middleware cannot safely derive account ownership from an opaque credential. Compose YAML parsed successfully, but Docker CLI was unavailable for runtime scaling validation.
- **Complexity:** Medium. **Priority:** P0. **Risk:** Misconfiguration can lock users out or enable denial of service.

### P0.4 Encryption claims and vault recovery assurance
- **Status:** PARTIALLY IMPLEMENTED — threat model and compatibility trace documented 2026-11-29; verification criteria remain open (see `docs/ENCRYPTION_THREAT_MODEL.md` and P0.4 findings in `IMPLEMENTATION_STATUS.md`).
- **Reuse/files:** WebCrypto in web/src/api.ts; Flutter crypto in mobile/lib/main.dart; AES-GCM in backend/app/security.py; envelope backend/app/routers/vault.py; README.md and docs/SECURITY.md.
- **Depends on:** Threat model and legacy/server-only vs client-encrypted matrix are complete. Shared vector fixtures now exist; full acceptance still requires Flutter and isolated backend execution. No P0.2 schema change is required.
- **Completed analysis:** Traced web, mobile, backend at-rest, envelope, legacy direct upload, client-encrypted upload/download and resumable paths; documented metadata visibility and key recovery/rotation limitations. No crypto behavior or artifacts changed.
- **Verification results:** Existing backend `.venv` pytest 9.2.0 ran five focused API tests successfully (client-encrypted upload, resumable upload, envelope save/list, server-layer opacity and legacy chunk lifecycle); an in-process synthetic AES-GCM check passed round-trip, wrong key, AAD mismatch, tag tamper and malformed header cases. The test fixture uses disposable storage. Flutter/Dart are unavailable on PATH, so the mobile test was not run. The already-passing three web tests were not rerun because no web code/dependency changed. No production crypto behavior changed.
- **Confirmed issue:** Client-encrypted direct and resumable uploads store encrypted byte length (`plaintext + 28`) in `size_bytes`, then web restore compares decrypted plaintext length to that field. Legacy server-only uploads store plaintext length and remain consistent. No fix was made.
- **Remaining steps:** Execute mobile vectors/recovery and envelope decoding in Flutter; verify real web↔mobile round-trips, nonce lifecycle, account-vs-vault recovery and existing-backup behavior. When addressing size validation, keep the schema and old records: compare downloaded bytes to stored size before client decryption, then verify GCM and plaintext digest; keep the current plaintext-size check for legacy downloads. Test valid encrypted size (+28), wrong encrypted size, bad tag/key/hash and legacy plaintext restoration. Reconcile broad security claims after full verification.
- **Tests/acceptance:** NOT SATISFIED. Need executed cross-client file/envelope round-trips, wrong-key/tamper failure on both clients, nonce/tag validation, server opacity, legacy restoration and vault recovery evidence. The web restore mismatch and incomplete legacy chunk exposure are confirmed and require separately scoped remediation. Mark IMPLEMENTED only after acceptance passes and existing backup compatibility is evidenced.
- **Complexity:** High. **Priority:** P0. **Risk:** Key errors can make backups unrecoverable.

### P0.5 Session and account recovery controls
- **Status:** PARTIALLY IMPLEMENTED.
- **Reuse/files:** security_version, token decoding, password recovery; backend/app/security.py, dependencies.py, routers/auth.py, routers/security.py; web/src/App.tsx; mobile/lib/main.dart.
- **Depends on:** P0.3, P0.4; choose session model before changing token storage.
- **Steps:** Define lifetime/revocation; harden browser token persistence; add revoke controls; review MFA recovery and recovery-code rotation.
- **Tests/acceptance:** Expired/revoked/recovered tokens fail on every protected route; MFA cannot be bypassed; session actions accurately reflect revocation.
- **Complexity:** High. **Priority:** P0. **Risk:** Lockout or auth regression.

### P0.6 Coordinated disaster recovery
- **Status:** NOT IMPLEMENTED (automation); recovery path also NEEDS VERIFICATION.
- **Reuse/files:** /ready, storage adapter, Alembic, recovery drills/report signing; backend/app/startup.py, main.py, routers/launch.py, storage.py; DEPLOYMENT.md.
- **Depends on:** P0.2, P0.4, P0.7; isolated PostgreSQL/S3-compatible staging and separate keys.
- **Steps:** Set RPO/RTO and key custody; back up DB, objects and keys; manually restore to isolated environment; automate only after repeatable manual drill.
- **Tests/acceptance:** Sample client-encrypted and server-only files restore and verify; missing/wrong key fails clearly; production data untouched.
- **Complexity:** High. **Priority:** P0. **Risk:** Catastrophic data loss.

### P0.7 Production secrets/configuration boundaries
- **Status:** PARTIALLY IMPLEMENTED.
- **Reuse/files:** startup validators and environment settings; backend/app/config.py, startup.py, backend/.env.example, docker-compose.yml, DEPLOYMENT.md.
- **Depends on:** Deployment target and P0.4 key policy.
- **Steps:** Inventory secrets; separate dev/staging/prod; reject weak defaults; define injection/rotation; verify origins/CORS and storage mode.
- **Tests/acceptance:** Production config rejects unsafe/missing secrets and local defaults; no secret in logs or committed config; staging readiness succeeds.
- **Complexity:** Medium. **Priority:** P0.

### P0.8 Email identity verification
- **Status:** NOT IMPLEMENTED (signup verification); OTP login is PARTIALLY IMPLEMENTED.
- **Reuse/files:** SMTP and OTP challenge logic; backend/app/routers/security.py, auth.py, models.py only after schema review, config.py; web auth UI.
- **Depends on:** P0.3; SMTP staging and recovery policy.
- **Steps:** Separate signup verification from email MFA; define expiring one-use challenge, resend and recovery behavior; expose status in UI.
- **Tests/acceptance:** Expiry, replay, wrong-code, resend-limit and delivery-failure tests; SMTP failure never marks account verified.
- **Complexity:** Medium. **Priority:** P0 if email is trusted for recovery, else P1. **Risk:** Takeover or lockout.

### P0.9 Signed report key lifecycle
- **Status:** NEEDS VERIFICATION.
- **Reuse/files:** backend/app/report_signing.py, routers/launch.py, startup.py, tests/test_api.py.
- **Depends on:** P0.6, P0.7.
- **Steps:** Verify provisioning, trust distribution, canonical serialization, key rotation and historical verification.
- **Tests/acceptance:** Tampered report fails; valid historical signature verifies with correct key; missing/mismatched production key blocks startup; drill report verifies independently.
- **Complexity:** Medium. **Priority:** P0.

## P1 — Essential backup, restore and synchronization

### P1.1 Accurate platform capability matrix
- **Status:** PARTIALLY IMPLEMENTED.
- **Reuse/files:** Existing native/desktop code and migration-plan API; backend/app/routers/backups.py, web/src/App.tsx, docs/LifeVault_API.http, README.md.
- **Depends on:** P2.2/P2.3 before claiming device-verified support.
- **Steps:** Distinguish code-present from device-verified capabilities; make API and UI use one matrix; synchronize route docs.
- **Tests/acceptance:** API tests assert advertised support; UI displays API values; unsupported categories stay explicit.
- **Complexity:** Low. **Priority:** P1.

### P1.2 Mobile uploads in snapshots/history
- **Status:** PARTIALLY IMPLEMENTED.
- **Reuse/files:** Snapshot helpers, upload sessions and snapshot_item_id; mobile/lib/main.dart, api_client.dart, snapshot_manifest.dart; backend/app/routers/file_history.py and backups.py.
- **Depends on:** P0.1, P0.4; choose stable logical paths per source category.
- **Steps:** Trace each picker; compare manifest; bind chunk completion to pending item; ensure retry/failure and duplicate reuse preserve item state.
- **Tests/acceptance:** New file creates version; unchanged file skips content; modified same path creates restorable version; restart resumes same session; failed upload is not completed.
- **Complexity:** Medium. **Priority:** P1. **Risk:** Bad path identity merges unrelated data.

### P1.3 Automatic source deletion detection
- **Status:** PARTIALLY IMPLEMENTED (manual tombstones); automatic detection NOT IMPLEMENTED.
- **Reuse/files:** Snapshots, tombstone route, retention; backend/app/routers/file_history.py, desktop_agent/runner.py, routers/launch.py, web history UI, backend tests.
- **Depends on:** P1.2; complete-scan marker and grace/confirmation policy.
- **Steps:** Compare only successful complete scans for same root/device; exclude ignored paths; preview missing items; create tombstones with undo/restore.
- **Tests/acceptance:** Partial/failed scans never tombstone; changed root/exclusions do not mass-delete; retained versions restore.
- **Complexity:** High. **Priority:** P1. **Risk:** Mass false deletion.

### P1.4 Cross-device synchronization design and implementation
- **Status:** PARTIALLY IMPLEMENTED (shared listing); automatic sync NOT IMPLEMENTED.
- **Reuse/files:** Device registry, snapshots, versions, migration workflows; backend/app/models.py and routers/devices.py, file_history.py, restore_workflows.py; web/mobile/desktop clients.
- **Depends on:** P1.2/P1.3 and explicit product decision between backup-and-restore and bidirectional sync.
- **Steps:** Design source identity, cursors, conflict copies, offline replay and delete semantics first; prototype user-confirmed one-way flow before automation.
- **Tests/acceptance:** Concurrent edits, offline changes, rename/delete and retry preserve every version; conflicts visible; replay is idempotent.
- **Complexity:** High. **Priority:** P1. **Risk:** Highest synchronization/data-loss risk; design gate before coding.

### P1.5 Restore conflict and repeat behavior
- **Status:** PARTIALLY IMPLEMENTED.
- **Reuse/files:** Checksummed migration items, native duplicate review, verified downloads/history restore; backend/app/routers/restore_workflows.py and file_history.py; web/src/App.tsx/api.ts; mobile/lib/main.dart.
- **Depends on:** P1.2 stable identity and P2.2 device verification.
- **Steps:** Define overwrite/keep-both/skip per file/contact/event; make retry idempotent; report only verified writes/import confirmation.
- **Tests/acceptance:** Repeated restore does not duplicate; checksum mismatch blocks completion; conflict choice honored; partial failures remain retryable.
- **Complexity:** High. **Priority:** P1. **Risk:** Overwrite or duplicate user data.

### P1.6 Honest readiness for encrypted content
- **Status:** PARTIALLY IMPLEMENTED.
- **Reuse/files:** Server blob checks and client SHA/decryption; backend/app/routers/backups.py, web/src/api.ts and App.tsx, mobile/lib/main.dart.
- **Depends on:** P0.4 crypto format.
- **Steps:** Separate server-object readable from client-content verified; require client unlock/decrypt/check for end-to-end readiness; revise labels.
- **Tests/acceptance:** Corrupt object, wrong vault key and wrong plaintext hash have different failures; server never claims full client recovery alone.
- **Complexity:** Medium. **Priority:** P1. **Risk:** False recovery confidence.

### P1.7 Unified transfer progress/retry
- **Status:** PARTIALLY IMPLEMENTED.
- **Reuse/files:** Web retry, mobile queue/session state, backend chunks/status, desktop run counts; backend/app/routers/backups.py, web/src/api.ts/App.tsx, mobile/lib/api_client.dart/main.dart.
- **Depends on:** P1.2; P2.4 for web chunking.
- **Steps:** Define common states and error classes; expose bytes/chunks; persist resumable metadata; acknowledge only after server completion.
- **Tests/acceptance:** Interrupt/reopen/retry/cancel tests; monotonic progress; checksum verified; retry creates no duplicate.
- **Complexity:** Medium. **Priority:** P1.

### P1.8 Account/profile, deletion/export and revocation
- **Status:** PARTIALLY IMPLEMENTED.
- **Reuse/files:** /auth/me, owner cascades, backup export, device removal, token security_version; backend/app/routers/auth.py, devices.py, backups.py, models.py; web/mobile settings.
- **Depends on:** P0.5 and explicit retention/object-erasure policy.
- **Steps:** Define editable profile; confirmation/export-before-delete; object cleanup/retry; revoke sessions/devices; report progress.
- **Tests/acceptance:** Export precedes deletion; deleted/revoked user has no access; partial object removal retries; other owners remain unchanged.
- **Complexity:** High. **Priority:** P1. **Risk:** Irreversible account-wide deletion.

### P1.9 Production web/API deployment
- **Status:** PARTIALLY IMPLEMENTED.
- **Reuse/files:** Dockerfile, Compose, web build script, /health, /ready and production validators; docker-compose.yml, backend/Dockerfile, backend/app/startup.py/main.py, web/package.json, DEPLOYMENT.md.
- **Depends on:** P0.2, P0.7 and hosting/TLS choice.
- **Steps:** Build immutable web assets; route API securely; separate dev/prod compose; strict CORS, secrets and probes.
- **Tests/acceptance:** Clean staging deploy; no Vite dev server in production; HTTPS; readiness catches DB/storage failure; rollback documented.
- **Complexity:** Medium. **Priority:** P1.

### P1.10 Mobile OS background scheduling
- **Status:** NOT IMPLEMENTED; foreground persisted retry is PARTIALLY IMPLEMENTED.
- **Reuse/files:** Existing queue/chunk API and file/media adapters; mobile/lib/main.dart, api_client.dart, integrations/, generated hosts, mobile/test/.
- **Depends on:** P1.7 and P2.1.
- **Steps:** Define eligible tasks/constraints; add platform scheduling and cancellation; preserve foreground fallback; never remove source before verification.
- **Tests/acceptance:** Queue survives restart; Android/iOS tests cover suspension, reboot, offline, cancel and eventual resume; pause/status visible.
- **Complexity:** High. **Priority:** P1. **Risk:** Duplicate transfers and battery/data use.

### P1.11 Whole-file dedup semantics
- **Status:** PARTIALLY IMPLEMENTED.
- **Reuse/files:** Owner-scoped hash/size dedup in backend/app/routers/backups.py; web/mobile upload flows and docs.
- **Depends on:** None for clarification; P3.2 for block sync.
- **Steps:** Preserve existing reuse; define client-encrypted plaintext hash semantics; label as whole-file dedup only.
- **Tests/acceptance:** Same content reuses safely; different content never aliases; no UI/docs claim block dedup.
- **Complexity:** Low. **Priority:** P1.

## P2 — Platform integration and user experience

### P2.1 Generate/configure Android and iOS hosts
- **Status:** PARTIALLY IMPLEMENTED (Flutter sources present, host projects absent).
- **Reuse/files:** pubspec and platform notes; mobile/ pubspec.yaml, ANDROID_MANIFEST_NOTES.md, IOS_MIGRATION_NOTES.md, generated platform hosts.
- **Depends on:** Flutter/Android SDK; Xcode for iOS; P0.7 HTTPS/API setup.
- **Steps:** Generate hosts; set permissions, SDK floors and iOS usage descriptions; secure transport; document builds.
- **Tests/acceptance:** Clean Android build and iOS build on macOS; denied/limited permissions fail safely; no broad permission prompts.
- **Complexity:** Medium. **Priority:** P2.

### P2.2 Verify native contacts/calendar/media/file adapters
- **Status:** NEEDS VERIFICATION (adapters); implementations PARTIALLY IMPLEMENTED.
- **Reuse/files:** mobile/lib/integrations/native_contacts.dart, native_calendar.dart, media_library.dart, file_access.dart; mobile/test/, main.dart and host permissions.
- **Depends on:** P2.1.
- **Steps:** Test permission-denied/limited/granted paths, selection, round-trip, timezone/recurrence and provider errors; record field loss by OS.
- **Tests/acceptance:** Android/iOS device matrix passes documented versions; no unintended reads/writes; results reflect actual successful/skipped records.
- **Complexity:** High. **Priority:** P2. **Risk:** Duplicate or lossy personal records.

### P2.3 Verify Windows/macOS scheduled agent lifecycle
- **Status:** NEEDS VERIFICATION (real OS); scheduler PARTIALLY IMPLEMENTED.
- **Reuse/files:** backend/app/desktop_agent/__main__.py and runner.py, routers/launch.py, backend/tests/test_desktop_agent.py, README.
- **Depends on:** P0.7 and staging API.
- **Steps:** Test install/restart/pause/revoke/uninstall, session/logged-out behavior, sleep/wake, permissions and credential removal.
- **Tests/acceptance:** Real scheduled run only reads chosen root; revocation blocks; OS job and secret removed on uninstall; run counts match.
- **Complexity:** Medium. **Priority:** P2. **Risk:** Stale credential or unexpected file access.

### P2.4 Web resumable upload
- **Status:** PARTIALLY IMPLEMENTED (retry); resumable web flow NOT IMPLEMENTED.
- **Reuse/files:** Existing chunk/session API and mobile client; web/src/api.ts, App.tsx, backend/app/routers/backups.py.
- **Depends on:** P1.7 and P0.4.
- **Steps:** Use existing session endpoints; persist only safe resumable metadata; implement progress/cancel/resume without storing plaintext key/content.
- **Tests/acceptance:** Interrupted multi-chunk transfer resumes; cancel clears session; final digest/decrypt works; legacy direct endpoint remains compatible.
- **Complexity:** High. **Priority:** P2.

### P2.5 Dashboard responsive/error/accessibility coverage
- **Status:** PARTIALLY IMPLEMENTED.
- **Reuse/files:** Current handlers and error mapping; web/src/App.tsx, api.ts, styles.css.
- **Depends on:** P1.1 capability and P1.7 transfer states.
- **Steps:** Audit every control; improve loading/error/empty states; test narrow screens, keyboard and accessible labels.
- **Tests/acceptance:** Every action has a result/error path; core interactions browser-tested; agreed breakpoints and keyboard navigation work.
- **Complexity:** Medium. **Priority:** P2.

### P2.6 Backup notifications and monitoring
- **Status:** NOT IMPLEMENTED (notifications); existing error surfaces PARTIALLY IMPLEMENTED.
- **Reuse/files:** Runner statuses, timestamps, readiness, SMTP settings; backend/app/desktop_agent/runner.py, routers/launch.py, config.py; web/mobile and deployment monitoring.
- **Depends on:** P1.9; consent, threshold and delivery-provider decision.
- **Steps:** Emit lifecycle events; compute stale/failure conditions; add opt-in alerts and service/storage monitoring; deduplicate alerts.
- **Tests/acceptance:** Simulated failure/staleness creates actionable alert; recovery resolves it; delivery outage does not block backup; filenames/secrets not leaked.
- **Complexity:** Medium. **Priority:** P2.

### P2.7 Isolated cross-platform E2E/integration tests
- **Status:** PARTIALLY IMPLEMENTED (narrow suites); broad E2E NOT IMPLEMENTED.
- **Reuse/files:** backend/tests/, web/tests/, mobile/test/, CI configuration and isolated fixtures.
- **Depends on:** P0.1, P0.2, P2.1.
- **Steps:** Cover register-upload-verify-restore, crypto vectors, interrupted uploads, reports and migrations; run CI with ephemeral services and no prod credentials.
- **Tests/acceptance:** Repeatable CI on clean checkout; core journeys pass; no test touches user data or real cloud account.
- **Complexity:** High. **Priority:** P2.

### P2.8 Verify AWS S3/Postgres production configuration
- **Status:** NEEDS VERIFICATION.
- **Reuse/files:** backend/app/storage.py, startup.py, config.py, docker-compose.yml, DEPLOYMENT.md and integration tests.
- **Depends on:** P0.2, P0.6, P0.7; isolated bucket/database.
- **Steps:** Test least-privilege IAM/KMS, object lifecycle, network faults, migrations and full restore.
- **Tests/acceptance:** Staging read/write/delete/restore passes; denied permissions fail safely; no broad destructive operation; production data untouched.
- **Complexity:** Medium. **Priority:** P2. **Risk:** Backup unavailability from config errors.

### P2.9 Malware scanning/intake policy
- **Status:** NOT IMPLEMENTED.
- **Reuse/files:** Upload validation and storage adapter; backend/app/routers/backups.py, storage.py, config.py, deployment and UI status.
- **Depends on:** P2.8; scanner choice and decision on opaque client ciphertext.
- **Steps:** Define quarantine states; scan readable content before release; state clearly that server cannot scan E2E ciphertext; set outage policy.
- **Tests/acceptance:** Safe and test-malware fixtures in isolation; quarantine blocks clean download state; scanner outage follows policy; opaque data never falsely marked scanned.
- **Complexity:** High. **Priority:** P2. **Risk:** Scanner/privacy tradeoff and security exposure.

### P2.10 Streaming large-file transfer
- **Status:** PARTIALLY IMPLEMENTED (chunk transport); bounded streaming NOT IMPLEMENTED.
- **Reuse/files:** Upload sessions, StorageAdapter, limits; backend/app/routers/backups.py, storage.py, clients and config.
- **Depends on:** P0.4, P2.8; coordinate P2.9.
- **Steps:** Profile memory; implement bounded streams/object multipart; cap concurrency/temp disk; commit metadata only after hash; clean expired partials safely.
- **Tests/acceptance:** Large file within resource budget; interruptions never create complete record; verified restore succeeds; cleanup never deletes referenced object.
- **Complexity:** High. **Priority:** P2. **Risk:** Resource exhaustion/orphaned data.

### P2.11 File metadata/search and consistent browsing
- **Status:** PARTIALLY IMPLEMENTED.
- **Reuse/files:** Existing metadata/categories/logical paths; backend/app/routers/backups.py, web/src/api.ts/App.tsx, mobile/lib/main.dart; model only if indispensable.
- **Depends on:** P1.2 stable paths; P0.2 before schema changes.
- **Steps:** Specify actual folder/search need; prefer query/UI changes before schema; align mobile/web and distinguish hard delete from tombstone.
- **Tests/acceptance:** Queries owner-scoped; category/search accurate; history-managed records cannot bypass retention; deletion labels honest.
- **Complexity:** Medium. **Priority:** P2.

### P2.12 Key rotation and existing content migration
- **Status:** PARTIALLY IMPLEMENTED (route exists; content re-encryption unproven).
- **Reuse/files:** Envelope fingerprints/versions and vault route; backend/app/routers/vault.py, models.py, web/src/api.ts, mobile/lib/main.dart.
- **Depends on:** P0.4 and P0.6.
- **Steps:** Clarify envelope rewrap vs data-key rotation; design client-side migration; retain old key and rollback until every object verifies.
- **Tests/acceptance:** Disposable encrypted objects remain restorable; interrupted rotation resumes/rolls back; old backup readable throughout.
- **Complexity:** High. **Priority:** P2. **Risk:** Permanent loss if key mismatch.

### P2.13 Synchronize docs/API examples with verified code
- **Status:** PARTIALLY IMPLEMENTED.
- **Reuse/files:** FastAPI OpenAPI and existing documentation; README.md, DEPLOYMENT.md, docs/*.md, docs/LifeVault_API.http, in-app copy.
- **Depends on:** P0.4, P1.1, P2.2/P2.3 for platform claims.
- **Steps:** Reconcile encryption claims; mark implemented vs device-verified; update route/env/restore behavior and retire stale checklist statements.
- **Tests/acceptance:** Examples match OpenAPI; each advertised feature links to evidence; capability/encryption/background statements agree everywhere.
- **Complexity:** Low. **Priority:** P2.

### P2.14 Scope and rotate desktop agent credentials
- **Status:** PARTIALLY IMPLEMENTED.
- **Reuse/files:** Random credential, hash-at-rest, revocation and OS keyring; backend/app/dependencies.py, routers/launch.py, desktop_agent/__main__.py and runner.py.
- **Depends on:** P0.3/P0.7, P2.3.
- **Steps:** Define lifetime/rotation; constrain owner/agent operations; hide one-time secret; review local folder boundary.
- **Tests/acceptance:** Cross-owner/revoked calls fail; logs/config omit secret; rotated credential invalidates prior; agent only accesses assigned schedules.
- **Complexity:** Medium. **Priority:** P2. **Risk:** Stolen credential permits vault access.

### P2.15 Make restore scope and unsupported categories explicit
- **Status:** PARTIALLY IMPLEMENTED (selective restore); full-device/private-data restore NOT IMPLEMENTED.
- **Reuse/files:** Migration statuses, VCF/ICS and native adapters; backend/app/routers/restore_workflows.py and backups.py; web/src/App.tsx; mobile/lib/main.dart; README.
- **Depends on:** P1.1, P2.2.
- **Steps:** Keep actions category-specific; report unsupported rather than migrated; clarify manual import/confirmation and field loss.
- **Tests/acceptance:** Unsupported data cannot be marked restored; reports distinguish exported/confirmed/failed/unsupported; failed restore leaves source backup intact.
- **Complexity:** Low. **Priority:** P2.

## P3 — Optional extensions / separate product decisions

### P3.1 Linux desktop agent
- **Status:** NOT IMPLEMENTED.
- **Reuse/files:** Python runner, schedule API, scanner, credential abstraction; backend/app/desktop_agent/, routers/launch.py, tests and platform UI/docs.
- **Depends on:** P2.3 OS-independent protocol; Linux user service and secret-store design.
- **Steps:** Add least-privilege systemd user service or foreground runner; install/revoke/uninstall and permission checks.
- **Tests/acceptance:** Linux VM covers reboot, permission denial, symlinks, retries and revoke; no root required.
- **Complexity:** High. **Priority:** P3.

### P3.2 Chunk-level delta sync
- **Status:** NOT IMPLEMENTED.
- **Reuse/files:** Whole-file SHA dedup, resumable chunks, snapshot manifests; backend/app/routers/backups.py, storage.py, clients; schema only after migration design.
- **Depends on:** P1.2, P1.4, P2.10 and crypto/privacy decision.
- **Steps:** Prototype chunk hashes and encrypted identity; define atomic manifests and per-account reuse; reference-safe GC after retention.
- **Tests/acceptance:** Small edit uploads changed blocks only; corruption/concurrent restore exact; GC never removes referenced chunks; privacy review approves leakage.
- **Complexity:** High. **Priority:** P3. **Risk:** Data loss and content-fingerprint leakage.

### P3.3 NAS/local network destination
- **Status:** NOT IMPLEMENTED.
- **Reuse/files:** StorageAdapter/LocalStorage; backend/app/storage.py, config/startup, desktop agent and docs.
- **Depends on:** Decide server mount vs client agent target; P2.3/P2.8 and credential/path policy.
- **Steps:** Specify offline semantics and key ownership; add isolated destination with root/path restrictions; reconnect/resume behavior.
- **Tests/acceptance:** Disconnect/reconnect preserves verified data; traversal/unauthorized mount fails; restore hashes match.
- **Complexity:** High. **Priority:** P3.

### P3.4 Additional personal-data integrations
- **Status:** NOT IMPLEMENTED for SMS, call logs, passwords, app-private/WhatsApp data and full-device images; audit explicitly says these are out of scope.
- **Reuse/files:** Native adapter pattern and capability reporting; only add adapters after policy review, likely mobile/lib/integrations/, backend/API and docs.
- **Depends on:** Official platform APIs, product/privacy/legal review, consent and feasible restore API.
- **Steps:** Evaluate each category independently; reject undocumented/private extraction; prototype supported export mechanisms only.
- **Tests/acceptance:** No marketing until real supported-device test passes; unsupported stays unsupported; consent and restore limitation are explicit.
- **Complexity:** High. **Priority:** P3. **Risk:** Privacy, policy and corruption. Full-device restore requires separate feasibility decision.

## NEEDS VERIFICATION items

These same five items are scheduled in the phases above; retain NEEDS VERIFICATION status until evidence is recorded.

### V1 Native platform adapters
- **Status:** NEEDS VERIFICATION.
- **Reuse/files:** mobile/lib/integrations/, mobile/test/, generated hosts and main.dart.
- **Depends on:** P2.1.
- **Steps/tests/acceptance:** Android+iOS matrix for permissions, limited access, round-trip, timezone/recurrence and field mapping; documented OS versions pass and no unintended reads/writes.
- **Complexity:** High. **Priority:** P2.

### V2 Windows/macOS scheduled runner
- **Status:** NEEDS VERIFICATION.
- **Reuse/files:** backend/app/desktop_agent/, routers/launch.py and backend/tests/test_desktop_agent.py.
- **Depends on:** P0.7, P2.3.
- **Steps/tests/acceptance:** Real install/run/pause/revoke/uninstall and sleep/wake on each OS; only selected root scanned; OS job and key removed on uninstall.
- **Complexity:** Medium. **Priority:** P2.

### V3 AWS S3 and production configuration
- **Status:** NEEDS VERIFICATION.
- **Reuse/files:** backend/app/storage.py, startup.py, config.py, docker-compose.yml, DEPLOYMENT.md.
- **Depends on:** P0.2/P0.6/P0.7 and P2.8.
- **Steps/tests/acceptance:** Isolated least-privilege S3/Postgres upload-download-delete and full restore; denied permissions fail safe; no production objects changed.
- **Complexity:** Medium. **Priority:** P2.

### V4 MFA email delivery
- **Status:** NEEDS VERIFICATION.
- **Reuse/files:** SMTP/OTP code in backend/app/routers/security.py and config.py.
- **Depends on:** P0.3/P0.8.
- **Steps/tests/acceptance:** Staging SMTP/TLS, expiry, replay, throttling and delivery outage tests pass; failed delivery does not authenticate.
- **Complexity:** Medium. **Priority:** P0.

### V5 Signed reports and recovery drill
- **Status:** NEEDS VERIFICATION.
- **Reuse/files:** backend/app/report_signing.py, routers/launch.py and backend/tests/test_api.py.
- **Depends on:** P0.6/P0.9.
- **Steps/tests/acceptance:** Independently validate signature and full isolated restore drill; tampered report rejected and valid historic report verifies.
- **Complexity:** Medium. **Priority:** P0.

## Recommended sequence: small Codex sessions

1. **Safety gate:** P0.1 isolate test artifacts. Do not run current backend suite until this passes.
2. **Schema and signing evidence:** inspect actual schema states; test migration and report signing only in disposable environments (P0.2/P0.9).
3. **Security design:** threat model, upload encryption matrix and secret boundaries (P0.4/P0.7); documentation can be its own small change.
4. **Auth controls:** P0.3 rate limiting is complete for the enforced single-worker/single-instance deployment; continue with token/session policy and email verification as separate packages (P0.5/P0.8).
5. **Migration foundation:** explicit migrations after fresh/upgrade preservation tests (P0.2).
6. **Recovery proof:** manual DB+objects+keys staging restore, then automate (P0.6, V3, V5).
7. **Truthful capability/readiness:** align migration-plan API, readiness UI and docs (P1.1/P1.6/P2.13).
8. **Core mobile upload continuity:** stable snapshot paths, progress, retries and whole-file dedup semantics (P1.2/P1.7/P1.11).
9. **Safe deletion and restore:** full-scan tombstones, conflict choice and idempotent restore (P1.3/P1.5).
10. **Account/deployment:** deletion/session revocation and production web/API path as separate changes (P1.8/P1.9).
11. **Platform verification:** generate hosts; test native data and real desktop lifecycle (P2.1–P2.3/V1/V2).
12. **Sync decision:** design review for backup-only vs two-way sync; no automatic sync until conflicts/deletes are specified (P1.4).
13. **UX and operation:** dashboard, notifications, file browsing and unsupported restore scope (P2.5/P2.6/P2.11/P2.15).
14. **Scale/security:** web resumability, E2E tests, scanning, streaming, key rotation and agent scoping (P2.4/P2.7/P2.9/P2.10/P2.12/P2.14).
15. **Optional extensions:** mobile background, Linux, NAS and delta blocks only after all dependency gates (P1.10/P3.1–P3.3). Evaluate P3.4 separately; unsupported private data is not ordinary backlog.

## Reuse first: avoid duplicate implementations

- Auth: existing JWT dependencies, security-version revocation, recovery and TOTP/email OTP.
- Backup: upload/chunk sessions, mobile queue, web retry, quota and whole-file dedup.
- History: snapshot manifest, logical path, versions, retention and tombstones.
- Restore: migration status/checksum, signed reports, native duplicate review.
- Platform: existing mobile adapters/notes and desktop runner/schedules/keyring.
- Storage/ops: StorageAdapter Local/S3, startup checks, Compose, health/readiness.
- Tests: API, desktop agent, VCF/ICS and native adapter suites; isolate all storage/database artifacts before expanding them.

## Explicit deferrals

Full system images, SMS/call logs, passwords, app-private/WhatsApp data and unrestricted device storage remain NOT IMPLEMENTED and explicitly out of scope in the audit. Do not begin them without product, official API, privacy, policy and restore feasibility review. Two-way sync and block dedup likewise need separate design approval because they introduce deletion, conflict, retention and privacy risks absent from whole-file backup.

