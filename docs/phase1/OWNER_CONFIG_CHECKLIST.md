# Phase 1 owner rollout checklist

**Status: NO-GO for production until the acceptance gates below pass.** The independent review is on `phase-1/independent-review`. Use the [independent report](PHASE_1_INDEPENDENT_REVIEW.md) for evidence and the [migration runbook](../../db/migrations/README.md) for exact SQL order and recovery.

## 1. Before merge or release

- Confirm the private Google Drive cold backup has been uploaded. Verify the historical ZIP against its SHA-256 sidecar after retrieval. DagsHub remains the primary DVC remote. Preserve the historical cache and all local research and backup files. DVC garbage collection is prohibited.
- Review the branch against the latest `main`. Require the backend, frontend, PostgreSQL and Docker CI jobs on the actual merge candidate, and configure branch protection for human source changes. GitHub's `data-lineage` branch and its DagsHub mirror receive automated DVC pointers. Allow the pipeline to create and fast-forward that ref without granting bypass on `main`. Existing consumers who need the latest scheduled dataset must pull the pointer from `data-lineage`.
- Configure the GitHub `production` environment to limit deployments to `main` and use an owner approval gate where available. Keep `HF_ROLLOUT_ENABLED` unset or false until the owner-controlled rollout. Leave `LEGACY_AUTO_PROMOTION_ENABLED` unset or false while the legacy scientific promotion criteria remain unaccepted. Scheduled ingestion and lineage publishing have their own gates.
- Record the previous known-good Space commit and previous Vercel deployment. Confirm the Hugging Face source is a Docker Space and the Vercel project root is `frontend`. Confirm Vercel's `main` automatic deployment is disabled before the merge. The reviewed Vercel manifest enforces this for `main`.

## 2. Database and service configuration

- In the maintenance window, contain the old Space's public prediction-history endpoint before running the schema change. Pausing the old Space is the recovery baseline if no secure release exists.
- Provision the dedicated database login and privately snapshot production. Apply `0001` then `0002` in the single transaction documented in the migration runbook. Validate row preservation and ACLs. Leave `0003` and its schedule pending written owner approval.
- Set the Space's `DATABASE_URL` to the Supabase transaction-pooler DSN for `neo_telemetry.<PROJECT_REF>` at port `6543`. Percent-encode the password and use `sslmode=verify-full`. If the project requires a separate CA, use `DATABASE_SSL_ROOT_CERT_PEM` to supply the verified CA bundle. Check hostname and chain verification from the container.
- Confirm `SUPABASE_URL`, a Supabase asymmetric signing key and `authenticated` access tokens. Set `CORS_ALLOWED_ORIGINS` to the exact staged/production Vercel origins. The reviewed entrypoint ignores forwarded headers. Keep that setting until an enforceable Hugging Face proxy boundary is established. Guests behind a shared proxy share a contact quota.
- Confirm Space `MLFLOW_TRACKING_URI`, `DAGSHUB_REPO_OWNER`, `DAGSHUB_TOKEN`, `RESEND_API_KEY` and `CONTACT_DESTINATION_EMAIL`. Confirm GitHub Actions `HF_SPACE_ID`, `HF_SPACE_HOST`, `DAGSHUB_REPO_OWNER`, `DAGSHUB_REPO_NAME`, `HUGGINGFACE_TOKEN`, `MLFLOW_TRACKING_URI`, `DAGSHUB_TOKEN` and `NASA_API_KEY`. `DISCORD_WEBHOOK_URL` is optional for monitor alerts. Scope the Hugging Face token to the target Space.
- Confirm Vercel `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, the publishable/anon `VITE_SUPABASE_ANON_KEY`, and allowed OAuth return URLs for the staged and production domains.

## 3. Controlled deployment and acceptance

1. Merge after approval with the HF rollout variable disabled. Confirm CI is green on the landed SHA. Confirm the selected existing registry version and run are owner-approved for legacy serving.
2. Enable `HF_ROLLOUT_ENABLED=true` and dispatch the deployment workflow on current `main`. Grant the environment approval after checking the selected SHA. Coordinate restarting/resuming the Space with the new build if the Space was paused. The workflow must attest the tested source SHA, the pinned in-memory model version and run, SHAP availability, the ownership schema and healthy DB and registry dependencies.
3. On the deployed backend, verify a healthy `/ready`, expected aggregate count and valid public leaderboard. Confirm unauthenticated `/dashboard/recent` returns 401, two controlled accounts see only their own new predictions, and neither can read legacy rows. Verify committed telemetry and two-account ownership in Supabase with aggregate-only diagnostics. Check Resend using an authorized test message. Exercise a real cold start during an approved window and verify that liveness comes up before model readiness and the Space recovers.
4. From a clean checkout of the attested SHA and the linked frontend project, run `vercel pull --yes --environment=production`, `vercel build --prod`, and `vercel deploy --prebuilt --prod --skip-domain`. Test the staged Vercel URL, including Google OAuth, recent history isolation, signed SHAP bars, an unavailable dashboard panel and CSV/XLSX exports. Promote the staged URL with `vercel promote <deployment-url>` once both services pass. Recheck production CORS and OAuth after promotion.
5. Check that the scheduled monitor reads Hub state without contacting the application. If the Space is already running, the owner may dispatch the monitor with `probe_app` for active dependency checks. Review GitHub failure notifications and optional Discord alerts. Check the first scheduled dataset publication on both `data-lineage` branches.

## 4. Rollback and recovery

- Disable `HF_ROLLOUT_ENABLED` and `LEGACY_AUTO_PROMOTION_ENABLED` to stop new rollout and promotion attempts. Investigate the reviewed workflow's release metadata and previous Space commit. A failed deployment attestation leaves the production gate closed.
- Restore a previously privacy-safe backend by publishing a reviewed forward release and attesting its source and pinned model. If the first secure release fails and there is no privacy-safe fallback, keep the Space paused. An older backend that exposes shared recent history is unsuitable for rollback.
- Reassign Vercel production to a previously verified deployment if it remains API-compatible, or keep it staged while recovering the backend. Preserve the ownership schema during application recovery. Use the SQL containment and optional retention rollback in the [migration runbook](../../db/migrations/README.md) only under the owner's approval.
- A Git, DagsHub mirror or lineage ref race stops the workflow. DVC blobs already uploaded remain in DagsHub. Reconcile diverged lineage refs without rewriting either history. A retry must start from current `main` and pass its gates.

[Vercel staged production deployment](https://vercel.com/docs/cli/deploying-from-cli) · [Hugging Face runtime states](https://huggingface.co/docs/huggingface_hub/main/package_reference/space_runtime)
