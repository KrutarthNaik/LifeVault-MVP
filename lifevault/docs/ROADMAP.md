# Product roadmap

## Phase 1 — current MVP
- Account creation and sign-in
- User-selected photo, video, audio and document upload
- Encrypted-at-rest local storage
- Backup list, category filters, integrity verification and download/restore
- Basic device registry
- React web dashboard and Flutter Android-first app

## Phase 2 — reliable backup engine
- S3-compatible object storage
- Resumable multipart upload and a durable retry queue
- Background incremental file discovery (requires a mobile/desktop agent; browser uploads require user action)
- Content-hash deduplication for identical files per account (implemented for current whole-file uploads)
- Backup snapshots and retention/version history
- Background scheduling with OS-compliant constraints
- Notifications for stale, incomplete or failed backups
- Per-user storage quota and usage controls

The web dashboard also supports retrying failed uploads during the current session, skipping duplicate selected files, bulk verification/deletion, device removal, and storage quota display. These do not replace resumable uploads or background scheduling.

## Phase 3 — personal data integrations
- [x] Native contacts backup and selected-contact restoration on Android/iOS through explicit permissions; VCF interchange remains supported
- [x] Native calendar event backup and selected-event restoration on Android/iOS through explicit permissions; ICS interchange remains supported
- Local folders and external storage support where the platform permits
- Export formats such as VCF, ICS and ZIP for portability
- App-specific integration only through official backup/export mechanisms

File-based VCF and ICS preview, validation, selected-record export and encrypted vault backup are available in the web dashboard and mobile app. Native Android/iOS contacts and calendar workflows are implemented in the mobile app; host project permissions and platform device testing remain deployment tasks.

## Phase 4 — cross-platform recovery
- iOS/iPadOS app and permission adapters
- Windows/macOS sync agent
- Recovery assistant that maps source data to destination capabilities
- Clear report of what can and cannot be restored on the destination device
- Direct local-network transfer for supported file categories

## Phase 5 — security and operations
- Client-side end-to-end encryption and recovery-key design
- MFA, device revocation, audit trail and abuse controls
- Managed KMS, key rotation and tested disaster recovery
- Monitoring, backups, alerting, penetration tests and privacy review

## Explicitly not promised
No normal third-party application can universally copy every app's private data or restore the exact full system state across iOS and Android. Feature support must be implemented and described separately for each OS, API and data category.
