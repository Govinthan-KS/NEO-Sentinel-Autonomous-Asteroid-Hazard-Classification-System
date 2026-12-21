-- Optional, only after owner approval. Apply in an explicit transaction.
-- The scheduler, if approved separately, must use a maintenance role with
-- table DELETE privilege and suitable RLS. No API role can execute this function.
CREATE OR REPLACE FUNCTION public.purge_expired_identifiable_predictions()
RETURNS bigint
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog
AS $$
DECLARE
    deleted_count bigint;
BEGIN
    DELETE FROM public.predictions
    WHERE user_id IS NOT NULL AND created_at < now() - interval '30 days';
    GET DIAGNOSTICS deleted_count = ROW_COUNT;
    RETURN deleted_count;
END;
$$;

DROP FUNCTION IF EXISTS public.purge_expired_identifiable_predictions(integer);
REVOKE ALL ON FUNCTION public.purge_expired_identifiable_predictions()
    FROM PUBLIC, anon, authenticated, service_role;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'neo_telemetry') THEN
        REVOKE ALL ON FUNCTION public.purge_expired_identifiable_predictions() FROM neo_telemetry;
    END IF;
END
$$;
