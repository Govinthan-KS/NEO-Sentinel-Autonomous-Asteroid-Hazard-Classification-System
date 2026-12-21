-- Privacy-safe containment. Keep ownership, the index, and RLS in place.
-- Execute in an explicit transaction only after routing traffic away.
REVOKE ALL ON public.predictions FROM PUBLIC, anon, authenticated, service_role;
DROP POLICY IF EXISTS predictions_select_own ON public.predictions;
DROP POLICY IF EXISTS predictions_insert_own ON public.predictions;
-- Keep the restrictive owner policy and backend access for a reviewed release.
