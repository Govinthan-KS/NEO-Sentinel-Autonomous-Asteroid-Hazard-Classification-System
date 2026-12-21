# NEO-Sentinel — Historical DVC, MLflow & Local Dataset Archive Manifest

**Generated (UTC):** `2026-12-21`  
**Phase:** Phase 0 — Foundational Recovery (Safe Local Backup; zero `dvc gc`, zero remote mutations)  
**Machine-Readable Manifest:** [HISTORICAL_ARCHIVE_MANIFEST.json](HISTORICAL_ARCHIVE_MANIFEST.json)  
**Local Backup Root:** `backups/phase0_historical_dvc_archive/`  
**Recovery Script:** [scripts/phase0_recover_dvc_archive.py](../../scripts/phase0_recover_dvc_archive.py)

---

## 1. Executive Recovery Summary

A key breakthrough of Phase 0 was discovering that the **3-month unversioned Git gap (`2026-04-22` to `2026-07-25`)** identified in the December 14 audit was **NOT lost on DagsHub**. Scanning all **`1,012` MLflow runs** in `asteroid-hazard-classification` uncovered **`84` unique DVC `.dir` hashes referenced exclusively in MLflow run parameters (`data_dvc_hash`)** that were never committed to Git `data.dvc`. **100% (`232 / 232`)** of all referenced `.dir` manifests and CSV blobs resolved from DagsHub's DVC remote and passed exact MD5 + SHA-256 verification.

| Metric | Verified Count / Value |
|---|---:|
| **Git commits touching `data.dvc` (`2026-04-21` → `2026-12-20`)** | `148` commits (`148` unique `.dir` hashes) |
| **MLflow runs scanned (`asteroid-hazard-classification`)** | `1,012` runs (`232` unique `.dir` hashes) |
| **Unified unique DVC `.dir` hashes** | **`232`** (`148` Git+MLflow, `0` Git-only, **`84` MLflow-only**) |
| **DVC `.dir` manifests recovered & verified** | **`232 / 232` (`100.0%`)** (`0` missing) |
| **Unique non-empty DVC file blobs referenced** | **`232`** |
| **Unique non-empty DVC file blobs recovered & MD5-verified** | **`232 / 232` (`100.0%`)** (`0` missing, `0` checksum mismatches) |
| **Total recovered DVC blob volume** | `3,528,914 bytes` (`3.37 MiB`) |
| **Local workspace files backed up (`data/raw/*.csv` + Parquet)** | `8` files (`7` local-only CSVs not in DVC remote + `1` 0-row Parquet stub) + `3` `.dvc/cache` files |
| **Schema consistency across all `232` DVC CSVs** | `232 / 232` identical 9-column NeoWs schema |
| **Total deduplicated unique NEO `id`s across all recovered CSVs** | **`1,582` unique NEOs** (`152` unique PHAs) |
| **Calendar span audited (`2026-04-21` → `2026-12-20`)** | `244` calendar days |
| **Calendar days covered (all sources combined)** | **`229 / 244` (`93.9%`)** |
| — Covered via Git + DagsHub DVC | `144` days |
| — **Recovered via MLflow-only + DagsHub DVC (`May 1 – Jul 25` gap)** | **`83` days** |
| — Recovered via local-only workspace (`2026-04-25`, `2026-04-30`) | `2` days |
| **Calendar days missing from ALL sources (unrecoverable exact daily snapshots)** | **`15` days (`6.1%`)** |

---

## 2. Classification of Historical Data Assets

### 2.1 Recovered & Verified in Local Archive (`backups/phase0_historical_dvc_archive/`)
1. **Git-Tracked + MLflow DVC Snapshots (`148` `.dir` manifests / `148` unique CSVs):** Covers `2026-04-21` and `2026-07-26` through `2026-12-20` (including the 75 commits reconciled during Phase 0 and the champion `v18` dataset `2471162dd7183ae93c9dbf7aeeca98ee.dir` from `2026-09-24`).
2. **MLflow-Only DVC Snapshots (`84` `.dir` manifests / `84` unique CSVs):** Recovered directly from DagsHub DVC remote using `params.data_dvc_hash` extracted from MLflow runs between `2026-05-01` and `2026-07-25` (plus duplicate-run snapshots on `2026-05-01`). **Critical warning:** Because these `84` hashes are NOT referenced by any Git commit's `data.dvc`, running `dvc gc -w` or `dvc gc --all-commits` on DagsHub would have permanently destroyed them. They are now safely backed up locally with full SHA-256 checksums.
3. **Local-Only Workspace Datasets (`7` CSVs + `1` Parquet stub):** Backed up byte-for-byte into `backups/phase0_historical_dvc_archive/local_workspace/` without modifying `data/`:

| Local Source File | Size (Bytes) | Rows | Unique PHAs | MD5 | In DagsHub DVC Remote? |
|---|---:|---:|---:|---|---|
| `data/raw/neo_rolling_7d_2026-04-21.csv` | 10,769 | 106 | 6 | `462849ede9ec99ac9b83d0b25c3aadff` | No (local-only) |
| `data/raw/neo_rolling_7d_2026-04-25.csv` | 11,969 | 118 | 8 | `5e12a2f5c3b08802476145bd0389a5ba` | No (local-only) |
| `data/raw/neo_rolling_30d_2026-04-25.csv` | 45,205 | 450 | 19 | `885b5521fe6f4b0517f5d7cda9fe371e` | No (local-only) |
| `data/raw/neo_rolling_30d_2026-04-30.csv` | 12,835 | 127 | 15 | `b4a8a6c7cb3ca74485748d29e279cae6` | No (local-only) |
| `data/raw/neo_rolling_30d_2026-05-01.csv` | 12,836 | 127 | 15 | `9d61eea3b8d1f8aa8367caaa4ce4cce6` | No (local-only) |
| `data/raw/neo_rolling_30d_2026-07-26.csv` | 15,009 | 148 | 16 | `e5484edbd141a769962000fe566131cd` | No (local-only) |
| `data/raw/neo_rolling_30d_2026-07-31.csv` | 14,668 | 145 | 15 | `ffa2f87894691eb7513d57657f6160d4` | No (local-only) |
| `data/production_logs.parquet` | 4,947 | 0 | — | *(in JSON manifest)* | No (empty stub) |

### 2.2 Unrecoverable Exact Daily Snapshots & Calendar Gaps (`15` Calendar Days)

Zero snapshots exist in Git, MLflow, DagsHub DVC, or local storage for the following **`15` dates** (`10` short spans):

| Gap Span (UTC) | Days Missing | Likely Cause | Underlying 30-Day Rolling Coverage Impact |
|---|---:|---|---|
| `2026-04-22` → `2026-04-24` | 3 | Pre-CI manual ingestion phase | Covered by subsequent `30d` snapshot (`2026-04-25`, 450 rows) |
| `2026-04-26` → `2026-04-29` | 4 | Pre-CI manual ingestion phase | Covered by subsequent `30d` snapshot (`2026-04-30`) |
| `2026-05-26` | 1 | Missed scheduled run or validation failure | Covered by `2026-05-27` 30-day rolling window |
| `2026-06-11`, `2026-06-13` | 2 | Missed runs or validation failures | Covered by adjacent 30-day rolling windows |
| `2026-07-30` | 1 | Missed run or validation failure | Covered by `2026-07-31` 30-day rolling window |
| `2026-10-26` | 1 | Confirmed failed GitHub Actions run | Covered by `2026-10-27` 30-day rolling window |
| `2026-12-01`, `2026-12-10`, `2026-12-14` | 3 | GitHub Actions cron drift across UTC midnight (double runs occurred on `2026-12-12` and `2026-12-16`) | Covered by adjacent 30-day rolling windows |

> **Scientific Epistemic Caveat:** While overlapping 30-day rolling windows capture the close-approach dates inside those 15 single/short-day gaps, and future NASA/JPL API backfills can retrieve current orbital catalogs for any historical date, **neither overlapping windows nor external API backfills recreate the exact point-in-time NASA NeoWs response payload that would have been returned on those 15 missing UTC dates** (because JPL continuously refines orbital solutions and magnitudes).

---

## 3. Separate Frozen Research Archive (Untouched)

Completely independent of the legacy NeoWs recovery archive above, the **frozen research dataset archive** (`research/data/`, snapshot `20261217T101739Z`, `43,650` JPL SBDB NEOs / `43,306` labeled / `2,557` PHAs + `151,438` CNEOS CAD approaches + 6 `spkid`-disjoint split Parquets) remains **100% immutable and verified** (`10/10` raw/split SHA-256 match; `32/32` Stage 5 artifact SHA-256 match).

---

## 4. Storage Governance Rules Going Forward

1. **Strict Prohibition on `dvc gc`:** Never run `dvc gc` against DagsHub until the Phase 1/2 append-only archive migration is complete and mirrored off-machine.
2. **Off-Machine Backup Recommendation (Zero Recurring Cost):** Mirror `backups/phase0_historical_dvc_archive/` (only `~3.8 MB` compressed!) to a private GitHub Release asset or Cloudflare R2 free-tier bucket (`10 GB` free, zero egress) after owner approval.
3. **Full Per-Blob Checksums:** Complete per-file `md5`, `sha256`, `size_bytes`, `rows`, `unique_neo_ids`, `unique_hazardous_ids`, `dir_hashes`, and `reference_sources` for all `232` DVC blobs + `8` local files are recorded verbatim in [HISTORICAL_ARCHIVE_MANIFEST.json](HISTORICAL_ARCHIVE_MANIFEST.json).
