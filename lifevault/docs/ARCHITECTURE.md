# LifeVault architecture

## Components

### Client applications
- React browser dashboard: account login, file upload, category filters, file list, verification, restore/download and device registration.
- Flutter Android client: account login, secure token storage, user-selected file upload, backup list, restore/download, verify and delete.
- Future clients: iOS/iPadOS native permission adapters and desktop sync agent.

### API
- FastAPI routes are grouped by authentication, devices and backup items.
- JWT bearer tokens identify the account.
- Every device and backup query is scoped to the authenticated user.
- Pydantic validates API request and response data.

### Persistence
- SQLite stores accounts, device registrations and backup metadata.
- Local filesystem stores AES-GCM encrypted blobs under per-user directories.
- The database stores the original filename, content type, category, byte size, SHA-256 checksum, storage key and creation time.

## Upload flow

1. A user picks a file from a client.
2. The client sends the file and category to `POST /api/v1/backups` using the account's bearer token.
3. The API validates category, optional device ownership and maximum upload size.
4. The API calculates SHA-256 and encrypts file bytes using AES-256-GCM.
5. Ciphertext is saved under an opaque UUID storage key.
6. Metadata is written to the database.

## Restore flow

1. The client requests `GET /api/v1/backups/{id}/download`.
2. The API verifies that the backup belongs to the authenticated user.
3. The server reads the ciphertext and decrypts it with AES-GCM.
4. The plaintext SHA-256 is compared with the recorded checksum.
5. The file is streamed to the client.

## Future object-storage adapter

Keep `storage_key` opaque. Replace direct filesystem writes with an adapter interface, e.g. `put(key, encrypted_stream)`, `get(key)`, `delete(key)`, and `exists(key)`. An S3-compatible implementation can then be added without changing the public API routes.
