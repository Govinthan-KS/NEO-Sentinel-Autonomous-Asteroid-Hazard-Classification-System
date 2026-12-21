\set ON_ERROR_STOP on
BEGIN;
CREATE ROLE anon;
CREATE ROLE authenticated;
CREATE ROLE service_role BYPASSRLS;
CREATE ROLE neo_telemetry LOGIN;
CREATE SCHEMA auth;
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE
    AS $$ SELECT nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
GRANT USAGE ON SCHEMA auth TO authenticated;

\ir ../../db/migrations/0001_initial_predictions_baseline.sql
INSERT INTO public.predictions (created_at, model_run_id, confidence)
SELECT now() - interval '120 days', 'legacy-test', n / 70.0 FROM generate_series(1, 70) AS g(n);
CREATE TEMP TABLE old_rows AS SELECT * FROM public.predictions;

-- Simulate permissive default grants and a previously installed broad policy.
GRANT ALL ON public.predictions TO anon, authenticated, service_role;
GRANT SELECT (id) ON public.predictions TO anon, service_role;
CREATE POLICY old_public_read ON public.predictions FOR SELECT TO PUBLIC USING (true);

\ir ../../db/migrations/0001_initial_predictions_baseline.sql
\ir ../../db/migrations/0002_add_user_id_and_rls.sql
\ir ../../db/migrations/0002_add_user_id_and_rls.sql

DO $$
BEGIN
    IF (SELECT count(*) FROM predictions WHERE user_id IS NULL) <> 70
        OR EXISTS (
            SELECT * FROM old_rows
            EXCEPT SELECT id, created_at, absolute_magnitude_h, estimated_diameter_min_km,
                          estimated_diameter_max_km, relative_velocity_kmph, miss_distance_km,
                          orbiting_body, is_hazardous, confidence, is_anomaly, anomaly_score, model_run_id
                   FROM predictions
        )
        OR has_any_column_privilege('anon', 'public.predictions', 'SELECT')
        OR has_table_privilege('authenticated', 'public.predictions', 'INSERT')
        OR has_any_column_privilege('service_role', 'public.predictions', 'SELECT')
        OR has_table_privilege('neo_telemetry', 'public.predictions', 'DELETE')
    THEN
        RAISE EXCEPTION 'Legacy preservation or ACL check failed';
    END IF;
END
$$;

SET LOCAL ROLE neo_telemetry;
INSERT INTO public.predictions (created_at, user_id) VALUES
    (now() - interval '31 days', '00000000-0000-0000-0000-000000000001'),
    (now(), '00000000-0000-0000-0000-000000000002');
DO $$
BEGIN
    IF (SELECT count(*) FROM predictions) <> 72 THEN
        RAISE EXCEPTION 'Backend cannot read legacy and attributed aggregate rows';
    END IF;
    BEGIN
        INSERT INTO predictions (user_id) VALUES (NULL);
        RAISE EXCEPTION 'Backend inserted a row without ownership';
    EXCEPTION WHEN insufficient_privilege THEN
        NULL;
    END;
END
$$;
RESET ROLE;

SET LOCAL ROLE authenticated;
SET LOCAL request.jwt.claim.sub = '00000000-0000-0000-0000-000000000001';
DO $$
BEGIN
    IF (SELECT count(*) FROM predictions) <> 1
        OR EXISTS (SELECT FROM predictions WHERE user_id IS DISTINCT FROM auth.uid())
    THEN
        RAISE EXCEPTION 'RLS disclosed another user or a legacy record';
    END IF;
END
$$;
SET LOCAL request.jwt.claim.sub = '00000000-0000-0000-0000-000000000002';
DO $$
BEGIN
    IF (SELECT count(*) FROM predictions WHERE user_id = auth.uid()) <> 1
        OR EXISTS (SELECT FROM predictions WHERE user_id IS DISTINCT FROM auth.uid())
    THEN
        RAISE EXCEPTION 'RLS did not isolate history after a user change';
    END IF;
END
$$;
RESET ROLE;

\ir ../../db/migrations/0003_retention_30d_identifiable_history.sql
\ir ../../db/migrations/0003_retention_30d_identifiable_history.sql
DO $$
DECLARE
    purged bigint;
BEGIN
    IF EXISTS (
        SELECT FROM unnest(ARRAY['anon', 'authenticated', 'service_role', 'neo_telemetry']) AS role_name
        WHERE has_function_privilege(role_name, 'public.purge_expired_identifiable_predictions()', 'EXECUTE')
    ) THEN
        RAISE EXCEPTION 'An application role can execute maintenance retention';
    END IF;
    purged := purge_expired_identifiable_predictions();
    IF purged <> 1
        OR (SELECT count(*) FROM predictions WHERE user_id IS NULL) <> 70
        OR (SELECT count(*) FROM predictions WHERE user_id IS NOT NULL) <> 1
    THEN
        RAISE EXCEPTION '30-day retention deleted the wrong records';
    END IF;
END
$$;
\ir ../../db/migrations/rollback/0003_rollback.sql
\ir ../../db/migrations/rollback/0002_rollback.sql
DO $$
BEGIN
    IF to_regprocedure('public.purge_expired_identifiable_predictions()') IS NOT NULL
        OR has_table_privilege('authenticated', 'public.predictions', 'SELECT')
        OR (SELECT count(*) FROM predictions WHERE user_id IS NOT NULL) <> 1
    THEN
        RAISE EXCEPTION 'Rollback did not preserve privacy and attribution';
    END IF;
END
$$;
ROLLBACK;
