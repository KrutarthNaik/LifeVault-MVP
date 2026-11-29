# LifeVault deployment

## PostgreSQL

Set `DATABASE_URL` to a PostgreSQL URL:

```text
postgresql+psycopg://lifevault:PASSWORD@HOST:5432/lifevault
```

Run migrations before startup:

```powershell
cd backend
.\.venv\Scripts\python.exe -m alembic upgrade head
```

The container runs this migration command automatically before starting Uvicorn.

## AWS S3

Set:

```text
STORAGE_BACKEND=s3
AWS_REGION=us-east-1
AWS_S3_BUCKET=lifevault-production
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
REPORT_SIGNING_PRIVATE_KEY=...
REPORT_SIGNING_PUBLIC_KEY=...
```

Use an EC2 task role or workload identity instead of static keys when possible.

The S3 identity needs:

- `s3:HeadBucket`
- `s3:GetObject`
- `s3:PutObject`
- `s3:DeleteObject`

Enable bucket versioning, Block Public Access, TLS-only access, server-side encryption, and lifecycle rules.

Optional:

```text
AWS_S3_KMS_KEY_ID=alias/lifevault
```

## Docker Compose

Set the required shell or root `.env` values:

```text
POSTGRES_PASSWORD=
AWS_REGION=us-east-1
AWS_S3_BUCKET=
AWS_ACCESS_KEY_ID=
AWS_SECRET_ACCESS_KEY=
AWS_S3_KMS_KEY_ID=
```

Start:

```powershell
docker compose up --build
```

## Production configuration

Set `ENVIRONMENT=production`. Startup rejects:

- Development JWT secrets
- Missing storage encryption keys
- Local storage
- SQLite databases
- Missing S3 configuration
- Missing report signing key pairs

The `/health` endpoint confirms process availability. `/ready` verifies database and storage connectivity.

## Backup and restore

Test restoration of all three components together:

1. PostgreSQL database
2. S3 objects
3. Storage and report signing keys

A database or object restore without the encryption and signing keys is incomplete. Schedule PostgreSQL backups and S3 versioned backups, and run a restore test before relying on production recovery.
