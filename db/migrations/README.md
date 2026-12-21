# NEO-Sentinel Database Migrations

> **Governance Notice:** Live database execution **requires explicit owner approval**. Never apply migrations or rollbacks against production Supabase automatically without owner sign-off and a verified backup/snapshot.

## Migration Order

Apply forward migrations strictly in numerical order:

1. [`0001_initial_predictions_baseline.sql`](0001_initial_predictions_baseline.sql) — Idempotent baseline DDL for `public.predictions` (13 columns, 5 indexes including `predictions_pkey`, RLS enabled).
2. [`0002_add_user_id_and_rls.sql`](0002_add_user_id_and_rls.sql) — Adds nullable `user_id uuid NULL` (preserving all existing unattributed rows as `NULL`), partial index `idx_predictions_user_created_at`, and `authenticated` RLS policies (`SELECT` and `INSERT` scoped to `auth.uid() = user_id`).
3. [`0003_retention_30d_identifiable_history.sql`](0003_retention_30d_identifiable_history.sql) — Adds `public.purge_expired_identifiable_predictions(retention_days integer DEFAULT 30)` to delete only expired `user_id IS NOT NULL` rows while preserving anonymous rows. The `cron.schedule(...)` block remains commented out pending owner sign-off.

## Dry-Run Procedure

Before running against a live database, validate syntax and transactional behavior in a rolled-back transaction (using a local/staging PostgreSQL instance or read-only dry-run session):

```bash
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 --single-transaction <<'SQL'
\i db/migrations/0001_initial_predictions_baseline.sql
\i db/migrations/0002_add_user_id_and_rls.sql
\i db/migrations/0003_retention_30d_identifiable_history.sql
ROLLBACK;
SQL
```

> Note: Running `psql` against Supabase requires your direct/session connection or pooler credentials and should only be performed by the project owner. Note that `ROLLBACK;` at the end cancels the transaction only when executed inside an explicit transaction block (avoid `\i` auto-commit without `BEGIN`). Equivalently:

```bash
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -c "BEGIN;" \
  -f db/migrations/0001_initial_predictions_baseline.sql \
  -f db/migrations/0002_add_user_id_and_rls.sql \
  -f db/migrations/0003_retention_30d_identifiable_history.sql \
  -c "ROLLBACK;"
```

## Applying Migrations (Owner-Approved)

```bash
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f db/migrations/0001_initial_predictions_baseline.sql
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f db/migrations/0002_add_user_id_and_rls.sql
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f db/migrations/0003_retention_30d_identifiable_history.sql
```

## Post-Apply Verification Queries

```sql
-- 1. Verify columns on public.predictions (14 columns after 0002)
SELECT ordinal_position, column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_schema = 'public' AND table_name = 'predictions'
ORDER BY ordinal_position;

-- 2. Verify indexes (5 baseline + idx_predictions_user_created_at = 6)
SELECT indexname, indexdef
FROM pg_indexes
WHERE schemaname = 'public' AND tablename = 'predictions'
ORDER BY indexname;

-- 3. Verify RLS enabled and policies active
SELECT relname, relrowsecurity
FROM pg_class
WHERE oid = 'public.predictions'::regclass;

SELECT policyname, cmd, roles, qual, with_check
FROM pg_policies
WHERE schemaname = 'public' AND tablename = 'predictions'
ORDER BY policyname;

-- 4. Verify legacy unattributed rows remain NULL
SELECT
    COUNT(*) AS total_rows,
    COUNT(*) FILTER (WHERE user_id IS NULL) AS unattributed_rows,
    COUNT(*) FILTER (WHERE user_id IS NOT NULL) AS attributed_rows
FROM public.predictions;

-- 5. Verify retention purge function signature
SELECT proname, pg_get_function_arguments(oid), pg_get_function_result(oid)
FROM pg_proc
WHERE pronamespace = 'public'::regnamespace
  AND proname = 'purge_expired_identifiable_predictions';
```

## Rollback Guide (Owner-Approved)

Rollbacks live under [`rollback/`](rollback/) and must be applied in reverse order:

1. [`rollback/0003_rollback.sql`](rollback/0003_rollback.sql) — Drops `public.purge_expired_identifiable_predictions(integer)` (and reminds to unschedule `pg_cron` if previously enabled).
2. [`rollback/0002_rollback.sql`](rollback/0002_rollback.sql) — Drops RLS policies and `idx_predictions_user_created_at`. Dropping the `user_id` column is intentionally commented out and guarded by a safety check so user attribution data cannot be lost inadvertently.
