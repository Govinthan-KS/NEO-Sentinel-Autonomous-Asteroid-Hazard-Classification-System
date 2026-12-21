-- Unschedule any owner-approved job before running this file. Deletions already
-- committed by the retention job require separate approved backup recovery.
DROP FUNCTION IF EXISTS public.purge_expired_identifiable_predictions();
