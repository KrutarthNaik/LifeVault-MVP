# LifeVault — Universal Backup & Recovery MVP

LifeVault is an **early, runnable MVP** for backing up user-selected media/files and supported native contacts/calendar records to a central server, then browsing, verifying and restoring those backups.

It contains three parts:

- `backend/` — FastAPI REST API, account authentication, device registry, encrypted file storage, integrity verification and restore/download endpoints.
- `web/` — React + TypeScript browser dashboard. Use it from a laptop, desktop, tablet or phone browser.
- `mobile/` — Flutter companion app with Android/iOS native contacts/calendar integration and user-selected file/media backup.

> **Scope and honest limitations:** This is not a complete phone-cloning product. On Android/iOS it supports permission-based selection and restore of native contacts and calendar events, plus VCF/ICS interchange. Provider fields that the platform does not expose may not round-trip. It does not back up SMS, call logs, passwords, system settings, app-private data, WhatsApp data or an entire iPhone/Android image. Mobile support is explicit, user-selected backup, not unrestricted access to phone storage. See `docs/ROADMAP.md`.

## 1. Feature status

### Implemented

- Account registration, sign-in, password recovery, device registration and backup metadata APIs.
- User-selected file and media backup, category browsing, duplicate-content avoidance, integrity checks, deletion and download/restore.
- Web and mobile backup content is encrypted on the client with AES-GCM before upload; the server also encrypts stored blobs at rest. Vault recovery envelopes are passphrase-protected.
- Android/iOS photo and video selection; permission-based native contacts and calendar read/restore with selective previews, duplicate review and destination calendar selection. VCF/ICS picker workflows remain available.
- Web migration jobs with per-item progress, retry, integrity checks, destination confirmation and signed reports. Web restores export VCF/ICS for the user to import in the destination app; mobile can restore supported records directly into native contacts/calendar providers.
- File-level snapshots and incremental change detection using hashes and metadata, version history, historical download/restore, recoverable deletion tombstones and configurable retention.
- Scheduled Windows/macOS desktop folder backups through an installed local agent, including configured exclusions, file-level change detection, retries, status and pause/resume/delete controls.
- Upload/download verification, recovery readiness, storage summaries, web ZIP export and web-based backup browsing.

### Not implemented

- Chunk-level delta synchronization or cross-device synchronization of changed file blocks.
- Mobile OS background scheduling or a mobile background agent; mobile actions require the app to be opened. The desktop scheduler currently supports Windows and macOS, not Linux.
- Snapshot/version history for files uploaded through the Flutter mobile upload flow. Snapshots are managed through the web dashboard and supported desktop-agent runs.
- Automatic deletion detection when a source file disappears from a later folder scan. Mark a current file removed explicitly to create a recoverable tombstone.
- Direct web-browser writes into another app's private contacts or calendar database; web restore downloads VCF/ICS and the user completes the import.
- Full-device/system images, SMS, call history, passwords, app-private data (including WhatsApp), or unrestricted access to device storage.
- S3-compatible object storage, MFA/email verification and production-grade operations/security controls.

The Flutter Android/iOS host projects are not checked in. Generate and configure them before building the mobile app; required permissions and platform constraints are in `mobile/ANDROID_MANIFEST_NOTES.md` and `mobile/IOS_MIGRATION_NOTES.md`. Android calendar support requires minSdk 24; iOS calendar support requires iOS 13 or later. Some native contact/calendar fields vary by platform and may not round-trip.

## 2. Architecture

```text
 Flutter Android app ──────┐
                           │ HTTPS / REST + JWT
 React web dashboard ──────┼──────────────> FastAPI backend
                           │                 ├── Argon2 password hashes
 Browser on other device ──┘                 ├── SQLite metadata database
                                             └── AES-GCM encrypted file storage
```

The API uses a local filesystem storage adapter for the starter version. For production, replace it with S3-compatible object storage and use managed database infrastructure, HTTPS, monitoring and tested disaster-recovery procedures.

On mobile, the scoped gallery integration requests photo/video access only when invoked and allows the OS-selected or limited library set. Android/iOS also offer permission-based native contacts and calendar backup, with per-record selection, duplicate review during restore, and import into a selected writable destination. Native records use the existing client-side encrypted backup path and VCF/ICS remain available through the system document picker. Mobile upload retries resume saved file chunk sessions when the app opens or when the user retries the saved queue, while the queued source remains available. Scheduled background backup is available through the Windows/macOS desktop agent; mobile OS background scheduling is not implemented. The mobile Flutter host projects are not checked into this repository, so native manifest and iOS usage-description configuration is documented in `mobile/ANDROID_MANIFEST_NOTES.md` and `mobile/IOS_MIGRATION_NOTES.md`. Mobile now requires Dart 3.8 or later for the supported native providers.

The web restore flow downloads selected backups after decryption (when client-encrypted) and SHA-256 plus size verification. It records export and destination-confirmation outcomes per file; a job cannot complete until every item is confirmed. VCF contacts and ICS events are validated and downloaded for import in the destination contacts/calendar application. Browser-based restore cannot directly write into native app databases, so users must complete that import and confirm it. The signed migration report distinguishes exported files awaiting user import from confirmed destination restorations.

Snapshots are managed through the web dashboard and scheduled desktop-agent runs. A missing path in a later folder selection is not considered a deletion; use the current-file list's remove action to create a tombstone. Restoring a historical version downloads the verified file for the user to place or import. Snapshot history currently does not track uploads made through the Flutter mobile upload flow.

## 3. Requirements

- Python 3.11 or newer (Python 3.12 recommended)
- Node.js 20 or newer and npm
- Flutter stable SDK (only needed for the mobile app)
- Android Studio / Android SDK for Android builds

## 4. Run the backend (Windows PowerShell)

Open a terminal in the `lifevault` folder:

```powershell
cd backend
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `backend/.env` and set two strong secrets. Generate them with:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
python -c "import base64,secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())"
```

Use the first value for `JWT_SECRET` and the second value for `STORAGE_ENCRYPTION_KEY`. Keep these values private. **If you lose the storage encryption key, files already encrypted with it cannot be decrypted.** Back up the key separately in a secure password manager or secret manager. Do not commit `.env` to Git.

Start the API:

```powershell
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

API health check: <http://localhost:8000/health>

Interactive API documentation: <http://localhost:8000/docs>

The database and encrypted files are created under `backend/data/` and `backend/storage/` (relative to the backend working directory).

### Scheduled desktop folder backups

Scheduled scans run on a local Windows or macOS desktop agent; keeping the browser open is not required. Install backend requirements, sign in to the web dashboard, enroll the target desktop, then run the one-time install command shown there from the `backend/` folder on that desktop. The agent stores its revocable credential in Windows Credential Manager or macOS Keychain and registers a five-minute runner with Windows Task Scheduler or `launchd`. The agent must be installed and the desktop user session must be available for local folders to be read. Create schedules in the dashboard with the folder path as seen by that desktop and optional glob exclusions, one per line. The runner hashes files, uploads only new/modified paths, retries failed uploads, and records counts and errors. Paused schedules stop on their next poll; an already-running backup may finish. Use `python -m app.desktop_agent uninstall` from `backend/` to remove the OS job and revoke the agent.

## 5. Run the web dashboard

Open a second terminal in the repository root:

```powershell
cd web
Copy-Item .env.example .env
npm install
npm run dev
```

Open <http://localhost:5173>.

The default API address is `http://localhost:8000/api/v1`. If you change the API address, update `web/.env` and restart Vite. The backend `CORS_ORIGINS` must include the web origin.

## 6. Run the Android app

The `mobile/` folder contains the Flutter app source. From a terminal:

```powershell
cd mobile
flutter create --platforms=android,ios .
flutter pub get
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000/api/v1
```

For an Android emulator, `10.0.2.2` points to the development computer. For a physical Android phone, use your computer's LAN IP address instead, for example:

```powershell
flutter run --dart-define=API_BASE_URL=http://192.168.1.10:8000/api/v1
```

The phone and computer must be on the same network, and the computer firewall must allow the API port. See `mobile/ANDROID_MANIFEST_NOTES.md` for the Android internet permission and local HTTP development setting. Use HTTPS and remove cleartext HTTP access in production.

The app uses the system file picker. Users choose which files LifeVault can upload; this is intentional and respects platform permissions.

## 7. Run tests

From `backend/` with the virtual environment active:

```powershell
python -m pytest -q
```

The included API test covers registration, upload, listing, integrity verification and download.

## 8. API overview

All routes are prefixed with `/api/v1`.

| Method | Route | Purpose | Auth |
|---|---|---|---|
| POST | `/auth/register` | Create account | No |
| POST | `/auth/login` | Sign in | No |
| GET | `/auth/me` | Current account | Yes |
| POST | `/devices` | Register a device | Yes |
| GET | `/devices` | List devices | Yes |
| DELETE | `/devices/{id}` | Remove a device record | Yes |
| POST | `/backups` | Upload one file as multipart form data | Yes |
| GET | `/backups` | List files; optional `?category=photos` | Yes |
| GET | `/backups/summary` | Counts, storage and latest backup time | Yes |
| GET | `/backups/{id}/download` | Decrypt and download/restore a file | Yes |
| POST | `/backups/{id}/verify` | Verify decryptability and SHA-256 checksum | Yes |
| DELETE | `/backups/{id}` | Delete a backup file and its metadata | Yes |
| POST | `/backups/readiness` | Verify the account backup set and report recovery readiness | Yes |
| GET | `/backups/migration-plan` | Return the cross-platform migration status and guidance | Yes |
| GET | `/backups/export` | Download verified files as a local ZIP backup | Yes |
| POST | `/auth/recover` | Reset a password using an emergency recovery code | No |

Example upload form fields: `file` (binary), `category` (`photos`, `videos`, `documents`, `audio`, `other`), optional `device_id`.

Authentication uses `Authorization: Bearer <access_token>`.

## 9. Security model — read this before real use

Web and Flutter clients encrypt backup content with AES-GCM before upload. The server stores that ciphertext with an additional at-rest encryption layer. The vault key is wrapped by a recovery passphrase and is not sent to the API in plaintext. The API can decrypt the at-rest storage layer, but it cannot decrypt client-encrypted backup content without the client-held vault key. Legacy/direct API uploads that omit `client_encrypted` use server-side encryption only.

This does not hide all metadata (such as filenames, categories, sizes and timestamps), and a compromised client or lost recovery passphrase can expose or make content unrecoverable. Use HTTPS. Before production, review the key-recovery model, secure session/token handling, rate limiting, MFA, audit logs, malware scanning, quotas, key rotation, encrypted database backups, secure deletion/retention, penetration testing and incident response.

Additional current limitations:

- The browser demo keeps the access token in `sessionStorage`; use secure, short-lived sessions or hardened cookies in a production web app.
- The mobile client stores the token using `flutter_secure_storage`.
- The vault recovery passphrase is separate from the account recovery code; losing it makes client-encrypted files unrecoverable.
- The server reads each upload into memory and has a configurable 100 MB per-file limit by default. Use streaming/multipart object-storage uploads for large production backups.
- The local SQLite database and `storage/` folder are not a redundant backup. The operator must back up both, and preserve the encryption key separately.
- Chunk-level delta sync and cross-device delta synchronization are not implemented. File-level incremental backup and scheduled desktop-agent jobs are available as listed in [Feature status](#1-feature-status).
- Add rate limiting and email verification before exposing the API publicly.
- The web app cannot run unattended scheduled backups or scan local folders in the background. Browser file access requires a user action; scheduled local-folder backups use the Windows/macOS desktop agent. Mobile background scheduling is not implemented.
- File-level snapshots and version history do not include Flutter mobile uploads. Chunk-level incremental uploads are not implemented.

**Do not upload highly sensitive or irreplaceable personal data to this learning MVP.** Test with sample files until the security and operations model has been reviewed.

The registration response contains an emergency recovery code once. Store it outside the original device, preferably in a password manager or offline secure location. Anyone holding both the account email and recovery code can reset the password; rotate or redesign this mechanism before public production use. A local ZIP export contains decrypted files and should be stored in an encrypted, protected local volume.

## 10. Suggested implementation order

1. Run the backend and web client locally.
2. Create a test account and upload sample images/documents.
3. Verify and download a sample backup.
4. Run the Flutter app and upload from an Android emulator or test phone.
5. Test from another browser/device using the same account.
6. Build the generated Android/iOS host apps and test native contacts/calendar permissions and restores on physical devices.
7. Add mobile uploads to snapshot/version history and evaluate S3-compatible storage and production security controls.
8. Consider chunk-level synchronization only as a separately scoped feature; it is not currently implemented.

## 11. Repository structure

```text
lifevault/
├── README.md
├── .gitignore
├── docker-compose.yml
├── docs/
│   ├── ARCHITECTURE.md
│   ├── DATA_MODEL.md
│   ├── SECURITY.md
│   └── ROADMAP.md
├── backend/
│   ├── .env.example
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── database.py
│   │   ├── models.py
│   │   ├── schemas.py
│   │   ├── security.py
│   │   ├── dependencies.py
│   │   └── routers/
│   │       ├── auth.py
│   │       ├── devices.py
│   │       └── backups.py
│   └── tests/test_api.py
├── web/
│   ├── package.json
│   ├── index.html
│   └── src/ (React dashboard)
└── mobile/
    ├── pubspec.yaml
    ├── lib/
    │   ├── main.dart
    │   └── api_client.dart
    └── ANDROID_MANIFEST_NOTES.md
```
