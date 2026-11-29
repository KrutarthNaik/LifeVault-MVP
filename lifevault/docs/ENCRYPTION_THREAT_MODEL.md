# LifeVault Encryption Threat Model and Compatibility Notes

**Scope:** Static analysis of the specified web, mobile, backend security, vault and backup paths. No encrypted artifacts were opened and no runtime cryptographic tests were run. Claims below describe code paths, not an independent cryptographic review.

## Security objectives

- Preserve confidentiality and integrity of client-encrypted backup contents from the API/storage operator, assuming the client and vault key remain trustworthy.
- Preserve confidentiality and integrity of stored objects against parties lacking the configured server storage key.
- Make wrong-key, malformed-envelope and modified-ciphertext restoration fail closed.
- Keep recovery behavior explicit: account/password recovery must not imply vault-key recovery.
- Avoid losing decryptability of existing client-encrypted or server-only backups when changing formats or keys.

## Assets and trust boundaries

**Assets:** plaintext files and native contact/calendar exports; 32-byte vault keys; recovery passphrases and wrapped vault-key envelopes; server `STORAGE_ENCRYPTION_KEY`; encrypted object bytes; backup metadata and checksums; authentication tokens and device-local key/queue state.

**Trust boundaries:** browser/mobile device to API over the network; API process to database and object storage; browser/mobile secure/local storage; server configuration/secret boundary; exported local archive and its recipient. HTTPS is required outside local development per `docs/SECURITY.md`; TLS deployment is not established by the inspected crypto code.

**Potential attackers:** network attacker if transport is misconfigured; compromised API host or storage operator; database/object-store reader; stolen/unlocked client device; malware or malicious browser extensions; account attacker able to call authenticated APIs; accidental key loss or operator key rotation; malicious or corrupted stored-object writer.

## Encryption flows traced

### Web client file encryption and decryption

- `web/src/api.ts` `encryptFile`: computes SHA-256 over plaintext, imports a raw 32-byte vault key, uses WebCrypto AES-GCM with a random 12-byte IV, and emits `IV || ciphertext || authentication-tag` (WebCrypto appends the tag). `uploadEncrypted` sends those bytes and the **plaintext** digest with `client_encrypted=true`.
- `restoreBytes` and `downloadVersion` split the first 12 bytes as IV and pass the remaining bytes to AES-GCM; WebCrypto validates the tag. Restore then checks plaintext SHA-256. `restoreBytes` also compares plaintext length to `item.size_bytes`; the API stores the received encrypted length as `size_bytes`, so client-encrypted files appear to have a 28-byte length discrepancy. This is a code-level compatibility concern requiring a focused test.
- `createVaultEnvelope` creates a random 32-byte vault key and 16-byte salt, derives an AES-256-GCM wrapping key using PBKDF2-HMAC-SHA-256 with 600,000 iterations, generates a 12-byte IV and returns `base64(IV) + "." + base64(ciphertext || tag)` plus base64 salt. `App.tsx` computes SHA-256 fingerprint and saves envelope metadata. `unlockVaultEnvelope` authenticates/decrypts and checks 32-byte key length and optional fingerprint.
- Key lifetime/storage in browser: the inspected API returns key bytes to the app; App keeps it in React state. Persistent browser storage behavior for this key is not indicated in these inspected paths. Recovery passphrase strength beyond a 12-character UI minimum is not verified here.

### Mobile client file encryption and decryption

- `mobile/lib/main.dart` uses `AesGcm.with256bits()` with a 32-byte vault key and 12-byte nonce. Upload framing is `nonce || cipherText || 16-byte MAC`; the nonce may be held in the resumable queue and reused for a retry of the same queued source. The queue checks that the source plaintext hash has not changed before reusing the queued upload.
- `_downloadPlaintext` and restore paths parse the same 12-byte nonce / trailing 16-byte tag framing and authenticate/decrypt with AES-GCM. Wrong key or modified bytes are expected to fail in the crypto library; runtime tests were not run.
- `_ensureVaultKey` first reads raw key bytes from `flutter_secure_storage`. When no local key exists, it uses the latest server envelope, derives the wrapping key with the local PBKDF2-HMAC-SHA-256 implementation (600,000 rounds), unwraps and checks optional fingerprint; when no envelope exists it creates a random key and envelope. The raw key is then stored locally. Actual OS secure-storage guarantees depend on generated host/platform configuration and were not verified.
- Mobile emits unpadded base64url envelope parts and salt. Web emits standard padded base64. The crypto parameters are intended to match, but encoding/interoperability has not been demonstrated with shared vectors.

### Backend encryption and decryption

- `backend/app/security.py`: server-side AES-256-GCM; `_encryption_key` requires configured base64 that decodes to 32 bytes. `encrypt_at_rest` makes a random 12-byte nonce and stores `b"LV1" || nonce || ciphertext || 16-byte tag`; item ID bytes are associated data. `decrypt_at_rest` checks the `LV1` header/length and AES-GCM authenticates using the same associated data.
- `backend/app/routers/backups.py` wraps all upload bytes in this server layer. Download decrypts that layer and returns its plaintext to the authorized client. For client-encrypted items, this “plaintext” is still the client's encrypted file payload. For server-only items it is the original file. Client-encrypted verification checks existence and server-layer decryption, then skips a plaintext checksum because the server cannot validate the supplied plaintext digest.
- Backend does not unwrap the vault envelope or receive the vault key in the inspected routes. It stores envelope, salt, algorithm, version and optional fingerprint. It does possess the server storage key and can decrypt the outer storage wrapper.

### Vault key generation, storage, wrapping and recovery

- Web and mobile each generate 32-byte random vault keys; each wraps a key under a passphrase-derived AES-GCM key and stores the envelope through `/vault/key-envelope`. The database model stores envelope/salt/algorithm/version/fingerprint and optional device association. The API can read these wrapped bytes and metadata, not derive the vault key without the passphrase.
- Recovery in the inspected clients requires the vault passphrase and a usable envelope unless a local mobile key remains. No server-side passphrase reset or recovery of a lost vault key is shown. A password/account reset therefore must not be represented as vault recovery.
- `POST /vault/key-rotation` deletes existing envelope rows and saves a replacement envelope; it does not re-encrypt stored client ciphertext in the inspected code. Replacing the key without re-encrypting or retaining old envelope/key material can make older client-encrypted backups unrecoverable. No safe rotation workflow is established.

### Upload, download and legacy server-only paths

- Direct `/backups` upload defaults `client_encrypted=false`. Web `api.upload` sends file bytes directly; backend hashes those bytes, encrypts at rest, and records metadata. Backend can decrypt and return original content. This is server-side encryption at rest, **not end-to-end encryption**.
- Web `uploadEncrypted` and mobile encrypted upload send AES-GCM client ciphertext, marked with a client-provided boolean. The backend stores it inside the `LV1` at-rest wrapper. Server can access filename, category, MIME type, sizes, timestamps, owner/device associations, client-encryption flag, envelope metadata, and supplied plaintext SHA-256; hashes can reveal equality and permit guesses for low-entropy content. It cannot decrypt the inner file without the vault key, assuming correct client encryption and no key disclosure.
- Mobile resumable upload stores raw chunks in object storage during an incomplete session, then wraps the assembled bytes at completion. This means incomplete chunks are not protected by the `LV1` wrapper in the inspected flow; client-encrypted chunks remain client ciphertext, while legacy/plain uploads are temporarily stored as raw bytes. Temporary-storage access/cleanup controls need separate review.
- `GET /backups/{id}/download` removes the server wrapper. Legacy/server-only payload becomes plaintext at the API and is returned. Client-encrypted payload remains encrypted and is decrypted by client. The local encrypted export packages the stored `LV1` blobs plus filename/category/size/hash manifest; the inspected export does not include vault envelopes or a documented standalone restore procedure, so portability/recovery is not established.

## Threat scenarios and risks

1. **Server compromise / operator access:** server-only uploads are decryptable with the configured storage key. Client-encrypted uploads limit content access only if the vault key/passphrase are not exposed to the server or compromised client.
2. **Weak/lost recovery passphrase:** an attacker with an envelope can attempt offline guesses; the 600,000-round PBKDF2 setting increases cost but does not establish passphrase entropy. A lost passphrase plus lost local key can permanently lose client-encrypted backups.
3. **Envelope format drift:** web standard Base64 and mobile base64url encodings may produce incompatible serialized envelopes for some byte values. The algorithm field is stored but clients shown do not validate supported algorithm/version before interpreting the envelope. Cross-client recovery is unverified.
4. **Wrong key or tampering:** AES-GCM should reject wrong key, nonce/tag corruption or ciphertext modification. Client tests are absent; backend verification cannot authenticate the inner client ciphertext.
5. **Nonce misuse / retry:** AES-GCM requires nonce uniqueness per key. Mobile persists a nonce for a queued source and may reuse it to resume/retry the same content; source hash guard limits accidental changed-plaintext reuse. Uniqueness across independent files/sessions and crash/requeue behavior need tests. Web creates a random nonce per encryption call.
6. **Integrity metadata mismatch:** client plaintext digest is supplied by client and stored as backup hash; server does not independently prove it. Encrypted byte size is stored in `size_bytes`, while web restore compares decrypted length to that field. Client-encrypted content integrity can only be fully verified after client decryption and digest comparison.
7. **Key rotation / envelope deletion:** the current rotation route replaces envelope rows without migrating ciphertext. A new key cannot restore old blobs, and deletion of the previous envelope removes a recovery path.
8. **Incomplete resumable upload exposure:** server-only chunks are written raw before completion, outside the at-rest AES-GCM wrapper. Abandoned-session retention and cleanup behavior are outside this trace and remain unknown.
9. **Metadata leakage:** even with client encryption, names, categories, content types, encrypted sizes, timing, account/device association, envelope parameters and plaintext digests can expose sensitive facts.
10. **Documentation overclaim:** `docs/SECURITY.md` says the server can decrypt customer files and describes client-side end-to-end encryption as future work, while actual web/mobile client-encryption code exists. This is accurate for legacy uploads but overbroad for flagged client-encrypted uploads. Other README claims also need reconciliation; README was not edited in this docs-only scope.

## Compatibility matrix

| Format/path | Client format | Backend can decrypt to | Web/mobile compatibility | Existing-backup concern |
|---|---|---|---|---|
| Client-encrypted file v1 (web) | AES-256-GCM; `12-byte IV || ciphertext || 16-byte tag`; raw 32-byte vault key | Inner ciphertext only; backend unwraps `LV1` storage layer | Mobile uses the same intended nonce/cipher/tag layout; cross-client test vectors absent | Web restore length check compares decrypted length with encrypted `size_bytes` (+28 bytes), likely rejecting valid client-encrypted backup |
| Client-encrypted file v1 (mobile) | AES-256-GCM; `12-byte nonce || ciphertext || 16-byte MAC`; raw 32-byte vault key | Inner ciphertext only | Same intended file framing as web; cross-client proof absent | Local queued nonce and format metadata are not versioned in backup record |
| Vault envelope v1 (web) | PBKDF2-HMAC-SHA-256, 600,000 rounds, 16-byte salt; AES-256-GCM with 12-byte IV; standard Base64 | Wrapped key only | Mobile uses same intended crypto parameters but unpadded base64url serialization; compatibility unknown pending vectors | Existing envelopes rely on implicit v1 format; no independent format negotiation shown |
| Vault envelope v1 (mobile) | Same intended KDF/cipher parameters; unpadded base64url | Wrapped key only | Web decoder accepts URL-safe conversion; mobile decoder compatibility with standard Base64 needs test | Mobile local raw key can mask envelope recovery path until device key is lost |
| Legacy direct/server-only upload | Raw original bytes submitted; server AES-GCM at rest `LV1 || nonce || ciphertext || tag`, AAD item ID | Original plaintext | Web/mobile download returns plaintext; no vault key needed | Compatibility preserved by `client_encrypted=false`; confidentiality depends on server key and host |
| Resumable legacy upload, incomplete session | Raw chunks in storage before completion | Raw plaintext bytes in incomplete chunks | Client does not encrypt in legacy path | At-rest guarantee does not cover pre-completion chunks in inspected code |
| Encrypted local export | Stored `LV1` blob plus manifest | API creates archive; recipient still needs server key for outer layer | No documented independent importer or bundled key/envelope | Export alone is not proven restorable outside the service |

**Compatibility verdict:** web AES-GCM file framing matched the deterministic vector and decrypted the mobile framing in Node WebCrypto. The web envelope parser also recovered the key from both serialized vector variants. Flutter-side confirmation remains unexecuted, so full cross-client compatibility is not established. The envelope strings differ because web uses standard Base64 and mobile uses unpadded Base64URL; preserve both formats. The web restore size check is inconsistent with backend stored size for client-encrypted objects and the focused test confirms rejection. Legacy server-only backup behavior is distinct and must remain distinguishable by metadata. Do not change formats or rotate keys until existing blobs and envelope migration behavior are assessed.

## Client/server responsibilities

- **Clients:** generate and protect the vault key; derive/wrap it from recovery passphrase; encrypt/decrypt client-encrypted content; validate AES-GCM authentication and plaintext digest; fail closed on wrong key or invalid frame; protect local key storage and avoid nonce reuse.
- **Server:** authenticate/authorize account operations; protect `STORAGE_ENCRYPTION_KEY` and database/object storage; identify the client-encrypted flag accurately; preserve opaque ciphertext and required envelope metadata; document visible metadata; avoid claiming inner ciphertext has been verified when only the outer layer was checked.
- **Operators/users:** maintain offline recovery material and server-key backups separately; understand that account recovery is not vault recovery; avoid key replacement without a complete old-object migration/retention plan.

## Required verification before P0.4 can be marked complete

1. Publish fixed shared test vectors (key, passphrase, salt, IV/nonce, plaintext, envelope, ciphertext, digest) and have web and mobile both encrypt/decrypt each other's vectors.
2. Verify envelope round-trip on web→mobile and mobile→web including Base64/Base64URL edge bytes, supported algorithm/version validation, fingerprint match, malformed envelope and wrong passphrase.
3. Verify wrong vault key and tampered ciphertext/tag/nonce fail without producing/restoring plaintext; cover truncation and boundary lengths.
4. Verify server receives client ciphertext, can remove only the outer `LV1` wrapper, cannot decrypt inner content without the vault key, and reports the limits of verification accurately.
5. Test legacy server-only upload, verification, download and restore with key present, wrong/missing key, and historical metadata; preserve existing backup bytes.
6. Test recovery with local mobile key, envelope-only recovery on a second client, wrong passphrase, missing envelope and lost local key; confirm account password reset does not silently reset vault key.
7. Resolve/verify client-encrypted size semantics, resumable raw-chunk exposure, and key-rotation behavior using disposable test fixtures before any code or format change.
8. Test nonce uniqueness for independent files and retry/resume of the same source, without reusing a nonce for different plaintext under the same key.

### Compatibility verification progress (2026-11-29)

- Added synthetic shared vectors in `test-vectors/encryption_vectors.json`; key, passphrase, salts, nonces and contents are test-only and must never be reused in production.
- `web/tests/encryption_compat.test.mjs`: 3/3 passed in the previous verification session; not rerun because web source and test dependencies have not changed. Tests exercise existing API functions for deterministic file framing/decryption, wrong-key/nonce/tag/tamper/truncation rejection, both envelope strings with web recovery, and the restore-size mismatch using a mocked response.
- `mobile/test/encryption_compat_test.dart` contains matching AES-GCM and envelope vectors, both envelope encodings, wrong-key/passphrase and nonce/tag/ciphertext tamper cases. NOT RUN: Flutter SDK is unavailable in the environment.
- Existing `backend/.venv` provides pytest 9.2.0. Five focused API tests PASSED: client-encrypted upload, resumable client-encrypted upload, envelope save/list, incomplete legacy chunk raw-before/wrapped-after completion, and client ciphertext preserved through server download/verification. The test fixture uses temporary storage. A separate in-process synthetic AES-GCM check PASSED round-trip/framing, wrong storage key, AAD mismatch, altered tag and malformed header. Only the existing Starlette/httpx deprecation warning was emitted.
- Mobile test file `mobile/test/encryption_compat_test.dart` was not run: Flutter and Dart commands are unavailable on PATH. No dependencies were installed.
- **28-byte issue confirmed:** web `encryptFile` emits 12-byte nonce + ciphertext + 16-byte tag; direct backend upload sets `BackupItem.size_bytes = len(data)` for received bytes; resumable completion also sets it to `len(data)`. Thus client-encrypted records store encrypted payload size (plaintext + 28), while `restoreBytes` decrypts and then compares plaintext byte length to `item.size_bytes`. The web test rejects with backend-style encrypted size and succeeds with plaintext size. For legacy uploads, backend receives plaintext and stores its length; server download returns plaintext, so legacy length comparison is consistent. The issue is specific to client-encrypted size semantics. No production behavior changed.
- **Smallest backward-compatible fix proposal:** Keep stored metadata/schema unchanged. Compare downloaded bytes with `size_bytes` before client decryption; then authenticate/decrypt and verify plaintext SHA-256. For legacy non-client-encrypted downloads, compare downloaded/plaintext length with the same field as today. Regression tests should cover encrypted success with `plaintext_size + 28`, incorrect downloaded encrypted length, wrong key/tag/digest rejection, and legacy plaintext success.
- Full cross-client verification, mobile recovery, both-envelope parsing on mobile, nonce lifecycle, wrong-passphrase recovery and existing-backup restoration remain outstanding. P0.4 remains **PARTIALLY IMPLEMENTED**.
