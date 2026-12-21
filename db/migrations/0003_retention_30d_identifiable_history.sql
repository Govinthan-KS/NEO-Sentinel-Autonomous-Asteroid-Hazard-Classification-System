-- =============================================================================
-- Migration: 0003_retention_30d_identifiable_history.sql
-- Purpose  : Create idempotent retention purge function that deletes ONLY
--            expired user-attributed predictions (`user_id IS NOT NULL`),
--            preserving anonymous/unattributed telemetry (`user_id IS NULL`).
-- Safety   : Function definition is non-destructive on apply. Automatic
--            scheduling via pg_cron is intentionally disabled pending owner
--            sign-off.
-- =============================================================================

CREATE OR REPLACE FUNCTION public.purge_expired_identifiable_predictions(
    retention_days integer DEFAULT 30
)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    deleted_count integer := 0;
BEGIN
    IF retention_days IS NULL OR retention_days < 1 THEN
        RAISE EXCEPTION 'retention_days must be >= 1, got %', retention_days;
    END IF;

    DELETE FROM public.predictions
    WHERE user_id IS NOT NULL
      AND created_at < NOW() - make_interval(days => retention_days);

    GET DIAGNOSTICS deleted_count = ROW_COUNT;
    RETURN deleted_count;
END;
$$;

-- Restrict direct invocation of SECURITY DEFINER purge function from unprivileged API roles
REVOKE ALL ON FUNCTION public.purge_expired_identifiable_predictions(integer) FROM PUBLIC;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE EXECUTE ON FUNCTION public.purge_expired_identifiable_predictions(integer) FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE EXECUTE ON FUNCTION public.purge_expired_identifiable_predictions(integer) FROM authenticated;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        GRANT EXECUTE ON FUNCTION public.purge_expired_identifiable_predictions(integer) TO service_role;
    END IF;
END
$$;

-- =============================================================================
-- PENDING OWNER APPROVAL — DO NOT ENABLE AUTOMATICALLY WITHOUT OWNER SIGN-OFF
-- -----------------------------------------------------------------------------
-- Once the project owner explicitly approves automated 30-day identifiable
-- prediction purging and confirms pg_cron is enabled in Supabase:
--
-- SELECT cron.schedule(
--     'purge-expired-identifiable-predictions-daily',
--     '15 3 * * *',
--     $$SELECT public.purge_expired_identifiable_predictions(30);$$
-- );
-- =============================================================================
