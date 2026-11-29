# Data model

## User
- `id`: primary key
- `email`: unique login identifier
- `password_hash`: Argon2 encoded password hash
- `created_at`: account creation timestamp

## Device
- `id`: primary key
- `owner_id`: account foreign key
- `name`: user-provided label, e.g. "Pixel 8"
- `platform`: Android, iOS, Windows, macOS, iPadOS or unknown
- `device_identifier`: optional app-generated identifier; do not store hardware identifiers without a clear privacy need
- `created_at`, `last_seen_at`

## BackupItem
- `id`: primary key
- `owner_id`: account foreign key
- `device_id`: optional registered source device
- `original_filename`: display/restore filename
- `category`: photos, videos, documents, audio or other
- `content_type`: media type supplied by client or inferred by server
- `size_bytes`: plaintext size
- `sha256`: checksum of plaintext content
- `storage_key`: opaque location of encrypted blob
- `encrypted_at_rest`: flag indicating server-side encryption
- `created_at`: successful upload timestamp

## Production additions

Add backup sets/snapshots, chunk manifests, file hashes per chunk, object version IDs, retention policies, upload sessions, device health, audit events, storage quotas, recovery-key metadata and idempotency keys. Do not store plaintext encryption keys in the database.
