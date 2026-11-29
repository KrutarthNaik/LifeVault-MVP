# Security notes and production checklist

The current MVP hashes passwords with Argon2 and encrypts stored file bytes using AES-256-GCM. It uses JWT bearer tokens and checks ownership on every account-scoped device and backup operation.

This is a learning prototype, not a security-audited backup service. The server holds the storage encryption key, and therefore can decrypt customer files. Network transport must be HTTPS outside local development.

Before production:

- [ ] Implement client-side end-to-end encryption with a threat model and independent review.
- [ ] Design account recovery that cannot silently expose encrypted user data.
- [ ] Store keys in a KMS/HSM or managed secret service; define rotation and recovery procedures.
- [ ] Enforce TLS, HSTS and secure CORS policy.
- [ ] Add MFA, email verification, rate limits, abuse detection and session revocation.
- [ ] Replace browser session token storage with a hardened session/cookie design.
- [ ] Add upload streaming, resumable multipart uploads, quotas and throttling.
- [ ] Add content-type validation, malware scanning and safe file-download headers.
- [ ] Encrypt database backups and test restoration of database, objects and keys together.
- [ ] Add audit logs, security alerts, deletion/retention policy and incident response.
- [ ] Conduct dependency scanning, penetration testing and privacy/legal review.
