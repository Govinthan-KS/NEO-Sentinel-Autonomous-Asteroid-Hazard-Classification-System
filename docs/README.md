# NEO-Sentinel — Master Documentation Index

**Platform Identity Target:** *NEO-Sentinel | Autonomous Asteroid Risk Intelligence & Monitoring Platform*  
**Last Updated:** `2026-12-21`  
**Active Engineering Phase:** **Phase 1 Implementation Complete Locally (`phase-1/production-foundation-repair`)** → Ready for Owner Configuration & Rollout Approval  
**Research Program Status:** **FROZEN** (`Stages 1–5` + Final Scientific Verification complete & checksum-verified; zero modifications in Phase 1)

> **Single-Index Governance Rule:** This file is the **sole master documentation index** for NEO-Sentinel. The single active risk register is [`docs/RISK_REGISTER.md`](RISK_REGISTER.md). Historical/superseded audits and execution plans live under `docs/archive/`.

---

## 1. Phase 1 — Production Foundation Repair (`docs/phase1/` & Root Risk Register)

| Document | Role |
|---|---|
| [PHASE_1_COMPLETION_REPORT.md](phase1/PHASE_1_COMPLETION_REPORT.md) | **Canonical Phase 1 completion report:** implemented security, Supabase telemetry, FastAPI reliability, frontend UX, dead-code cleanup, CI/CD gates, exact test/build/checksum outputs, changed-file inventory, and unresolved external blockers. |
| [OWNER_CONFIG_CHECKLIST.md](phase1/OWNER_CONFIG_CHECKLIST.md) | **Step-by-step owner rollout checklist:** Google Drive backup upload (`NEO-Sentinel_Historical_DVC_GoogleDrive_Backup_2026-12-21.zip`), Supabase password/port `6543` cutover, SQL migration dry-run & apply (`0001`–`0003` + rollbacks), HF Spaces secrets, GitHub `HF_SPACE_HOST` & Vercel checks. |
| [RISK_REGISTER.md](RISK_REGISTER.md) | **Single active Risk & Blocker Register:** reconciled post-Phase 1 (`P0`–`P3` + external rollout blockers). |
| [db/migrations/README.md](../db/migrations/README.md) | **Database migration runbook:** forward migrations `0001`–`0003`, verification queries, and rollback SQL under `db/migrations/rollback/`. |

---

## 2. Phase 0 — Foundational Recovery & Archive Provenance (`docs/phase0/`)

| Document | Role |
|---|---|
| [PHASE_0_COMPLETION_REPORT.md](phase0/PHASE_0_COMPLETION_REPORT.md) | **Phase 0 forensic recovery report:** Dec 14 audit reconciliation, safe Git sync (`51110a8` → `8fc04cf`), DVC/MLflow recovery, Supabase port `6543` (`70` rows) & HF Spaces root-cause diagnoses. |
| [HISTORICAL_ARCHIVE_MANIFEST.md](phase0/HISTORICAL_ARCHIVE_MANIFEST.md) | **Historical dataset archive summary:** `232/232` DVC manifests/blobs + `8/8` local workspace backups (`229/244` calendar days, `1,582` unique NEOs). |
| [HISTORICAL_ARCHIVE_MANIFEST.json](phase0/HISTORICAL_ARCHIVE_MANIFEST.json) | **Machine-readable checksummed manifest** (`md5`, `sha256`, byte sizes, provenance, gap spans). |
| [phase0_artifact_index.json](phase0/phase0_artifact_index.json) | **SHA-256 index** for Phase 0 deliverables and the recovery script. |

---

## 3. Frozen Research Program (`docs/research/` & `research/`)

The conference-paper research program (`Arch 3` Physics-Gated Mondrian Selective Classifier + Missing-Critical-Feature Guard, extending Mondal et al., *SN Computer Science* 2026 / `arXiv:2503.15901`) is **FROZEN** and verified untouched (`59/59` tests, `32/32` Stage 5 checksums):
- Master Research Index: [docs/research/README.md](research/README.md)
- Consolidated Manuscript Handover: [docs/research/MANUSCRIPT_HANDOVER.md](research/MANUSCRIPT_HANDOVER.md)
- Pre-Manuscript Scientific Verification: [docs/research/FINAL_SCIENTIFIC_VERIFICATION.md](research/FINAL_SCIENTIFIC_VERIFICATION.md)
- Literature & Novelty Assessment: [docs/research/NOVELTY_ASSESSMENT.md](research/NOVELTY_ASSESSMENT.md) · [VERIFIED_REFERENCES.bib](research/VERIFIED_REFERENCES.bib) · [CLAIM_EVIDENCE_MATRIX.md](research/CLAIM_EVIDENCE_MATRIX.md)
- Frozen Methodology & Protocol (`v1.4`): [docs/research/PC_UASC_METHODOLOGY.md](research/PC_UASC_METHODOLOGY.md) · [docs/research/EXPERIMENT_PROTOCOL.md](research/EXPERIMENT_PROTOCOL.md)

---

## 4. Archived Superseded Audits & Plans (`docs/archive/`)

Preserved read-only for historical traceability; do **not** treat archived files as active status:
- [`docs/archive/phase0_plans/PHASE_1_IMPLEMENTATION_PLAN.md`](archive/phase0_plans/PHASE_1_IMPLEMENTATION_PLAN.md) — Pre-implementation Phase 1 blueprint (executed with approved architectural updates in Phase 1).
- [`docs/archive/phase0_plans/RISK_REGISTER_phase0.md`](archive/phase0_plans/RISK_REGISTER_phase0.md) — Pre-Phase-1 risk snapshot, superseded by [docs/RISK_REGISTER.md](RISK_REGISTER.md).
- [`docs/archive/audit_2026-12-14/README.md`](archive/audit_2026-12-14/README.md) — Pre-recovery December 14 technical audit reports.
