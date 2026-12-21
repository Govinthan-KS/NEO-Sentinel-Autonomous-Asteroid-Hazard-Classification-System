-- =============================================================================
-- Rollback : 0002_rollback.sql
-- Reverts  : 0002_add_user_id_and_rls.sql
-- Warning  : Removing RLS policies and indexes is safe and reversible.
--            Dropping `user_id` permanently destroys user attribution on any
--            rows written after 0002 was applied — verify/back up before
--            uncommenting the DROP COLUMN statement below.
-- =============================================================================

DROP POLICY IF EXISTS predictions_select_own ON public.predictions;
DROP POLICY IF EXISTS predictions_insert_own ON public.predictions;

DROP INDEX IF EXISTS public.idx_predictions_user_created_at;

-- SAFETY CHECK BEFORE DROPPING `user_id`:
-- 1. Confirm zero rows need user attribution preserved:
--      SELECT COUNT(*) FROM public.predictions WHERE user_id IS NOT NULL;
-- 2. Take a table backup / snapshot before proceeding.
-- 3. Only after owner approval, uncomment and execute:
--
-- ALTER TABLE public.predictions DROP COLUMN IF EXISTS user_id;
