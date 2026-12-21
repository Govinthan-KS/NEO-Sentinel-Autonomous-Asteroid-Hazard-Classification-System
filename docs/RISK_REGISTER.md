# NEO-Sentinel canonical risk register

**Current decision: NO-GO for production.** Local evidence is in the [independent Phase 1 review](phase1/PHASE_1_INDEPENDENT_REVIEW.md). Owner acceptance and recovery steps are in the [rollout checklist](phase1/OWNER_CONFIG_CHECKLIST.md).

| ID | Status | Risk and acceptance gate |
|---|---|---|
| P0-01, P0-06, BLK-01 | Verified locally. Live pooler unverified | Transaction-scoped SQL, failure recovery, strict URI handling and migration checks ran locally. Verify the dedicated role at port 6543 from the deployed Space with TLS peer and hostname verification. Verify actual committed telemetry and legacy count. |
| P0-02 | Verified locally. Off-site storage unverified | Historical manifests, recovered blobs, local files and the cold-backup ZIP were checked. Verify the private Google Drive copy. Retain DagsHub as primary and preserve MLflow-only snapshots. |
| P0-03 | Confirmed legacy risk. Corrected locally | Old public history must be contained until release. Verify both ownership migrations, API/PostgREST role isolation and two real OAuth accounts. Activate retention only after owner approval. |
| P0-04 | Verified locally | Contact HTML and headers are validated. Verify one authorized Resend delivery during rollout. Shared guest quota remains below. |
| P0-05 | Verified locally | Spreadsheet formula prefixes are neutralized, exports use typed XLSX cells, and npm production audit reported zero vulnerabilities. Verify Vercel promotion separately. |
| P1-01, P1-02 | Confirmed and deferred to Phases 2–3 | Legacy rolling validation and stale champion metrics cannot support new scientific performance claims. Keep automatic promotion disabled pending an explicit owner decision. |
| P1-03, BLK-02 | Implemented. Hugging Face unverified | Verify a real cold start, runtime attestation and recovery. Scheduled monitoring checks Hub state without a data-plane wake request. Dependency checking takes place during deployment and explicit on-demand monitoring. |
| P1-04 | Verified locally for legacy RF | Signed SHAP is reported in an explicit output space with an honest unavailable state. Confirm behavior for the actual pinned artifact. Scientific model integration remains Phase 3. |
| P1-05, P2-01, BLK-04 | Implemented. GitHub execution unverified | Require backend, frontend, DB and Docker jobs on reviewed source. Confirm environment settings, branch rules, exact release verification, GitHub notifications and the first DagsHub lineage mirror. |
| P1-06 | Verified locally | Startup model retry, bounded DB connections, single-flight registry cache and liveness/readiness separation were exercised. Docker smoke is configured in CI. Assess deployed contention and MLflow artifact timeouts. |
| P1-07 | Verified locally for headers and signed tokens. Supabase OAuth unverified | Require matching issuer/audience, role, expiration, UUID and asymmetric keys. Forwarded headers remain off. Guest contact quota is shared behind the platform proxy. Verify real asymmetric OAuth tokens after deployed cutover. |
| P1-08, P2-06 | Deferred to Phase 2 | Great Expectations rules and NeoWs rolling ingestion limits remain. |
| P2-02, BLK-03 | Implemented. Vercel promotion unverified | Public dashboard with independent panels and private history requests verified locally. Confirm staged Vercel OAuth/CORS and promotion for the exact tested source. |
| P2-03, P2-04 | Corrected locally | API logs and validation responses omit request credentials and inputs. Historical private diagnostic files stay in the owner workspace. Live Docker and sanitized platform logs await acceptance. |
| P2-05 | Deferred to Phase 4 | Drift monitoring and the validation ledger remain future work. |
| P2-07 | Owner configuration outstanding | Verify production credentials, allowlists and secret scopes using the checklist. |
| P3-01, P3-02 | Baseline cleanup retained | Dead integrations were removed by the original implementation. Existing lint and bundle warnings are tracked in the independent review. |
