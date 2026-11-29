# LifeVault build checklist

## Get the starter running
- [ ] Install Python 3.11+, Node 20+ and Flutter stable.
- [ ] Configure `backend/.env` with strong JWT and storage-encryption secrets.
- [ ] Start FastAPI and confirm `/health` reports `ok`.
- [ ] Open `/docs` and inspect the API.
- [ ] Start the React web app and create a test account.
- [ ] Upload a non-sensitive sample image and PDF.
- [ ] Verify both files and download them again.
- [ ] Start the Flutter app against the local API.
- [ ] Upload and restore a sample file from Android.
- [ ] Sign in from a second browser/device and check the same account's files are visible.
- [ ] Run `python -m pytest -q` from `backend/`.

## Before adding real personal data
- [ ] Complete a threat model and independent security review.
- [ ] Add end-to-end encryption and test account recovery/key loss scenarios.
- [ ] Configure HTTPS and production CORS origins.
- [ ] Add MFA, email verification, throttling and suspicious-login monitoring.
- [ ] Add backup and restore procedures for both metadata database and encrypted objects.
- [ ] Test recovery after deleting/recreating a server instance.
- [ ] Add storage quotas, retention rules and user data export/deletion flows.

## Product features still to build
- [x] File-based VCF contact preview, validation, selected-record export and encrypted backup.
- [x] File-based ICS calendar preview, validation, selected-event export and encrypted backup.
- [x] Android/iOS native contacts backup and restore with permission prompts, selective preview, VCF interchange and duplicate review.
- [x] Android/iOS native calendar backup and restore with permission prompts, selective preview, ICS interchange and duplicate review.
- [ ] Cross-device duplicate merging and automated destination synchronization.
- [ ] Resumable/background uploads with retries.
- [ ] Incremental sync, deduplication and snapshot/version history.
- [ ] iOS/iPadOS client and device-specific restore compatibility report.
- [ ] Windows/macOS desktop sync client.
- [ ] Local network backup to computer/NAS/external drive.
- [ ] App-specific data integrations only where official APIs permit them.
