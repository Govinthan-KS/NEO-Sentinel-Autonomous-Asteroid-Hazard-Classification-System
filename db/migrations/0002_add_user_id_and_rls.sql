-- =============================================================================
-- Migration: 0002_add_user_id_and_rls.sql
-- Purpose  : Add nullable `user_id` attribution column, partial index for
--            per-user history queries, and idempotent Supabase RLS policies
--            for role `authenticated`.
-- Safety   : Non-destructive and idempotent.
--            CRITICAL: Existing unattributed rows (e.g., 70 legacy rows) MUST
--            remain `user_id IS NULL`. NEVER backfill or assign legacy rows
--            to any user account.
-- =============================================================================

ALTER TABLE public.predictions
    ADD COLUMN IF NOT EXISTS user_id uuid NULL;

CREATE INDEX IF NOT EXISTS idx_predictions_user_created_at
    ON public.predictions (user_id, created_at DESC)
    WHERE user_id IS NOT NULL;

ALTER TABLE public.predictions ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'predictions'
          AND policyname = 'predictions_select_own'
    ) THEN
        CREATE POLICY predictions_select_own
            ON public.predictions
            FOR SELECT
            TO authenticated
            USING (auth.uid() = user_id);
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'predictions'
          AND policyname = 'predictions_insert_own'
    ) THEN
        CREATE POLICY predictions_insert_own
            ON public.predictions
            FOR INSERT
            TO authenticated
            WITH CHECK (auth.uid() = user_id);
    END IF;
END
$$;
