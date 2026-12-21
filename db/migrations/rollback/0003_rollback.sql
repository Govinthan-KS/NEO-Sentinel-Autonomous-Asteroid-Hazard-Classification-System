-- =============================================================================
-- Rollback : 0003_rollback.sql
-- Reverts  : 0003_retention_30d_identifiable_history.sql
-- =============================================================================

-- If pg_cron scheduling was previously enabled by owner approval, unschedule first:
-- SELECT cron.unschedule('purge-expired-identifiable-predictions-daily');

DROP FUNCTION IF EXISTS public.purge_expired_identifiable_predictions(integer);
