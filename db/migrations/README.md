# NEO-Sentinel database migration runbook

Use a disposable Supabase-shaped PostgreSQL database first. The production command requires owner approval, a verified private snapshot, and a maintenance connection using the direct endpoint or session pooler with verified TLS. Keep the existing public API paused during the ownership cutover if it exposes legacy history.

## Provision and apply

1. Record the existing prediction count and current grants and policies. The Phase 0 observation was 70 rows. Use the observed cutover count as the preservation baseline. Keep an owner-private backup of the table, ACLs and schema.
2. Provision the dedicated, non-inheriting `neo_telemetry` login using the Supabase administrative connection. Set its password interactively with `\password neo_telemetry` or the owner's secret-management tooling. The database login must have no role memberships, schema creation rights, or `BYPASSRLS`.

   ```sql
   CREATE ROLE neo_telemetry LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
   ```

3. Run the regression on an empty disposable PostgreSQL database as a database administrator. It creates Supabase-shaped roles and fixtures inside one transaction and rolls them back.

   ```bash
   psql -X "$DISPOSABLE_DB_URL" -v ON_ERROR_STOP=1 -f tests/integration/phase1_migrations.sql
   ```

4. Apply the baseline and ownership migrations atomically with the administrative connection. `0001` creates the baseline when absent. `0002` adds nullable UUID attribution and a partial history index, narrows API grants, and gives the dedicated writer only table read and attributed insert. Legacy rows keep NULL ownership.

   ```bash
   psql -X "service=neo_admin" -v ON_ERROR_STOP=1 --single-transaction \
     -f db/migrations/0001_initial_predictions_baseline.sql \
     -f db/migrations/0002_add_user_id_and_rls.sql
   ```

   Confirm that the legacy count is preserved, RLS is on, and the dedicated role can connect on the transaction pooler at port `6543` using `sslmode=verify-full`. Use two controlled accounts to verify that user A can read only A's rows, user B can read only B's rows, and neither can read legacy rows. Confirm that PostgREST rejects anonymous access and authenticated writes. Confirm that the backend action is using the dedicated role.

   ```sql
   SELECT count(*) AS total, count(*) FILTER (WHERE user_id IS NULL) AS unattributed
   FROM public.predictions;

   SELECT relrowsecurity FROM pg_class WHERE oid = 'public.predictions'::regclass;
   SELECT policyname, roles, cmd, qual, with_check
   FROM pg_policies WHERE schemaname = 'public' AND tablename = 'predictions';

   SELECT has_any_column_privilege('anon', 'public.predictions', 'SELECT') AS anon_can_read,
          has_any_column_privilege('authenticated', 'public.predictions', 'INSERT') AS browser_can_insert,
          has_any_column_privilege('service_role', 'public.predictions', 'SELECT') AS service_role_can_read,
          has_table_privilege('neo_telemetry', 'public.predictions', 'INSERT') AS writer_can_insert;
   ```

## Optional 30-day retention

Leave migration `0003` and scheduling pending explicit owner approval. After approval, apply `0003` in one transaction. It defines an invoker-security function with a fixed 30-day cutoff for attributable rows and no scheduled job. Have the owner configure a once-daily scheduler separately under the authorized maintenance identity with DELETE privilege and appropriate RLS access. Confirm that `anon`, `authenticated`, `service_role`, and `neo_telemetry` cannot invoke it. Scheduling is independent of deployment. Deletions already committed require separate backup recovery.

## Recovery

An error during the single forward transaction rolls back both migrations. After a successful cutover, preserve the UUID column, its index, RLS and the preserved rows during backend recovery. The `rollback/0002_rollback.sql` containment script disables browser table reads while preserving ownership and backend access. Run it with `--single-transaction` only if an owner authorizes containment. Reapply `0002` to restore the reviewed ACLs and policies.

If retention has been enabled, unschedule its job first and verify it is absent. Then run `rollback/0003_rollback.sql` with `--single-transaction`. A baseline teardown would lose history. Keep the baseline and verify recovery using the private backup.

[Supabase TLS guidance](https://supabase.com/docs/guides/platform/ssl-enforcement) · [Connection modes](https://supabase.com/docs/guides/database/connecting-to-postgres)
