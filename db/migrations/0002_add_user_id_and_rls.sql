-- Run in the same transaction as 0001. Legacy ownership remains NULL.
SET LOCAL lock_timeout = '5s';

ALTER TABLE public.predictions ADD COLUMN IF NOT EXISTS user_id uuid;
CREATE INDEX IF NOT EXISTS idx_predictions_user_created_at
    ON public.predictions (user_id, created_at DESC) WHERE user_id IS NOT NULL;
ALTER TABLE public.predictions ENABLE ROW LEVEL SECURITY;

-- Override Supabase default table grants. The browser may read its own history
-- through RLS, but all writes originate from the backend.
REVOKE ALL ON public.predictions FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.predictions TO authenticated;

DROP POLICY IF EXISTS predictions_insert_own ON public.predictions;
DROP POLICY IF EXISTS predictions_select_own ON public.predictions;
CREATE POLICY predictions_select_own ON public.predictions
    FOR SELECT TO authenticated USING ((SELECT auth.uid()) = user_id);

-- Older or project-specific permissive policies cannot widen authenticated reads.
DROP POLICY IF EXISTS predictions_require_owner ON public.predictions;
CREATE POLICY predictions_require_owner ON public.predictions AS RESTRICTIVE
    FOR SELECT TO authenticated USING ((SELECT auth.uid()) = user_id);

-- Provision the dedicated login role before rollout. Its name is static and it
-- must not inherit Supabase API roles or have BYPASSRLS.
DO $$
DECLARE
    identity_sequence regclass;
    columns text;
BEGIN
    SELECT string_agg(quote_ident(attname), ', ') INTO columns
        FROM pg_attribute
        WHERE attrelid = 'public.predictions'::regclass AND attnum > 0 AND NOT attisdropped;
    EXECUTE format(
        'REVOKE ALL (%s) ON public.predictions FROM PUBLIC, anon, authenticated, service_role', columns
    );
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'neo_telemetry') THEN
        GRANT USAGE ON SCHEMA public TO neo_telemetry;
        GRANT SELECT, INSERT ON public.predictions TO neo_telemetry;
        identity_sequence := pg_get_serial_sequence('public.predictions', 'id')::regclass;
        IF identity_sequence IS NOT NULL THEN
            EXECUTE format('GRANT USAGE ON SEQUENCE %s TO neo_telemetry', identity_sequence);
        END IF;
        DROP POLICY IF EXISTS predictions_backend_read ON public.predictions;
        CREATE POLICY predictions_backend_read ON public.predictions
            FOR SELECT TO neo_telemetry USING (true);
        DROP POLICY IF EXISTS predictions_backend_insert ON public.predictions;
        CREATE POLICY predictions_backend_insert ON public.predictions
            FOR INSERT TO neo_telemetry WITH CHECK (user_id IS NOT NULL);
    END IF;
END
$$;
