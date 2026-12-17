# PulseTech: Pediatric FAERS Pharmacovigilance Dashboard with Heterogeneous GNN Signal Exploration

**Full Title:** PulseTech: Design and implementation of a human-in-the-loop web dashboard for pediatric FAERS pharmacovigilance with heterogeneous graph neural network signal exploration

**Authors:** Telkar A, Telkar A, Javalgikar A, Ruikar D, Madanwale N, Suresh S.

**Journal:** PLOS ONE (submitted)

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.23858299.svg)](https://doi.org/10.5281/zenodo.23858299)
[![Copyright ROC](https://img.shields.io/badge/Copyright_ROC-SW--2026024546-1d4ed8)](https://copyright.gov.in/SearchRoc.aspx)
[![Code License: MIT](https://img.shields.io/badge/Code_License-MIT-green.svg)](LICENSE)
[![Data License: CC BY 4.0](https://img.shields.io/badge/Data_License-CC_BY_4.0-lightgrey.svg)](DATA_LICENSE.md)
[![Changelog](https://img.shields.io/badge/Update_Logs-Dec_2026_(v1.8)-0ea5e9)](CHANGELOG.md)

---

## Overview

This repository contains the code, derived datasets, supplementary information, system architecture blueprints, and copyright/update logs for **PulseTech**, a web-based pharmacovigilance dashboard for pediatric reports in the FDA Adverse Event Reporting System (FAERS), 2021Q1–2025Q4 (with automated archival for `2026+` uploads). PulseTech combines a **strict 6-rule FDA schema validator**, a **13-step ingestion pipeline** with a mandatory **human quality gate**, PostgreSQL storage with **partial active B-tree indexes** (`38,120,470` active clean rows across 7 tables / `3,420,201` deduplicated active cases in the 20-quarter corpus), in-dashboard **four-metric disproportionality analysis** (`PRR`, `ROR`, `IC/BCPNN`, `EBGM`) across ICH E11(R1) pediatric age bands, an interactive **heterogeneous graph attention network (`PediatricADRHAN` / `HANConv`)** view, sub-second zero-loss **Raw vs Cleaned A3/A4 PDF exporters**, and a **Multimodal Agentic RAG Copilot**.

Disproportionality signals are hypothesis-generating reporting associations, not causal findings.

---

## System Architecture (10-Stage Execution Blueprint)

<p align="center">
  <img src="docs/architecture/PulseTech_System_Architecture_A3.png" alt="PulseTech Complete System Architecture (A3 Blueprint)" width="100%">
</p>

- **Vector A3 Landscape Print PDF:** [`docs/architecture/PulseTech_System_Architecture_A3_Print.pdf`](docs/architecture/PulseTech_System_Architecture_A3_Print.pdf)
- **Interactive HTML5 Animated Flow Viewer:** [`docs/architecture/PulseTech_Live_Architecture_Interactive.html`](docs/architecture/PulseTech_Live_Architecture_Interactive.html)
- **Dashboard Modules (10 Protected Tabs + AI Copilot, powered by 13 FastAPI Routers):**
  1. `Upload Hub` (`/upload` · `UploadHub.jsx`) — 7-file `$`-delimited FDA upload, strict 6-rule validator, 13-step preview, Human Approve gate & `2026+` raw archival
  2. `Demographics` (`/demographics` · `Demographics.jsx`) — ICH E11(R1) bands, sex distribution & top reporter countries
  3. `ADR Analysis` (`/adr-analysis` · `ADRAnalysis.jsx`) — MedDRA PT rankings, SOC heatmap & Suspect Drug–ADR co-occurrences
  4. `Signal Detection` (`/signals` · `SignalDetection.jsx`) — 2×2 contingency evaluation (`PRR`, `ROR`, `IC025`, `EBGM`/`EB05`) & CSV export
  5. `GNN Network` (`/gnn` · `GNNNetworkView.jsx`) — Sigma.js WebGL `PediatricADRHAN` tripartite graph & novel (`n11 = 0`) ADR prediction
  6. `Outcomes & Severity` (`/outcomes` · `OutcomesSeverity.jsx`) — 7-tier severity trends (`DE = 7` to `OT = 1`)
  7. `Report Builder` (`/reports` · `ReportBuilder.jsx`) — Automated multi-page regulatory A4 PDF dossiers
  8. `Cleaned Datasets` (`/cleaned-datasets` · `CleanedDatasets.jsx`) — Sub-second (`~0.3s`) 27-col flattened PostgreSQL explorer with A3/A4 PDF, Vol-ZIP, 9-sheet `.xlsx` & CSV exports
  9. `GNN Cleaned Records` (`/gnn-cleaned-records` · `GnnCleanedRecords.jsx`) — `HeteroData` Red Signal vs Indigo edges, `PS/SS/C/I` role counts, `+50%` QoQ emerging hubs & live `HANConv` A3 PDF exports
  10. `Raw Files` (`/raw-files` · `RawFiles.jsx`) — O(1) 50-line byte-offset inspector for all 7 uncleaned `$`-delimited FDA ASCII files (66 raw columns, 0 dropped) paired side-by-side with live PostgreSQL Cleaned cards & inline A3 PDF previews across `ALL` (`20Q`), `YYYY_ALL`, and `YYYYQN`
  11. `PulseTech AI Copilot` (`PulseTechCopilot.jsx` · `backend/app/rag/`) — Draggable floating multimodal RAG assistant (`29`-chunk BM25 KB, live PostgreSQL lineage tools, `Windows.Media.Ocr` + multi-image vision, PDF inspection, zero-cost Groq/Gemini REST providers with no Ollama, plus safe UI action execution)

---

## Repository Structure

```text
.
├── backend/                               # FastAPI Web API (13 routers), ETL, Signal Engine & GNN
│   ├── app/
│   │   ├── analytics/                     # Four-metric disproportionality engine
│   │   │   ├── ebgm.py                    # DuMouchel MGPS EBGM / EB05 prior fit
│   │   │   ├── ic.py                      # WHO-UMC BCPNN IC & IC025 lower bound
│   │   │   ├── prr.py                     # PRR, 95% CI & Yates chi-squared
│   │   │   ├── ror.py                     # Reporting Odds Ratio & 95% CI
│   │   │   └── signal_engine.py           # Vectorized 2x2 tables & strict flagging
│   │   ├── core/                          # Caching, warmup & zero-loss A3/A4/XLSX exporters
│   │   │   ├── cache.py                   # JSONB api_response_cache manager
│   │   │   ├── cleaned_dataset_exporter.py # 27-col keyset (~0.3s) PDF/ZIP/XLSX/CSV exporter
│   │   │   ├── gnn_records_exporter.py    # HeteroData edges, PS/SS/C/I roles & HANConv exporter
│   │   │   ├── raw_files_exporter.py      # O(1) 50-line .off indexer & 7-table Raw/PG PDF exporter
│   │   │   └── warmer.py                  # Startup & post-upload endpoint cache warmer
│   │   ├── gnn/                           # Heterogeneous Graph Attention Network (PyTorch Geometric)
│   │   │   ├── ablation.py                # Component ablation experiments
│   │   │   ├── graph_builder.py           # Drug-ADR-Cohort HeteroData builder
│   │   │   ├── model.py                   # PediatricADRHAN (2-layer HANConv, 4 heads)
│   │   │   ├── predictor.py               # Unreported link (n11=0) scorer & ranker
│   │   │   └── trainer.py                 # RandomLinkSplit (80/10/10) trainer
│   │   ├── models/                        # SQLAlchemy ORM models (13 PostgreSQL tables)
│   │   │   ├── demographics.py            # Patient demographics & ICH E11 age_group
│   │   │   ├── drugs.py                   # Medications, RxCUI & PS/SS/C/I role codes
│   │   │   ├── indications.py             # Drug prescribing indications
│   │   │   ├── outcomes.py                # Clinical outcomes & ordinal severity scores
│   │   │   ├── reactions.py               # MedDRA adverse reaction Preferred Terms
│   │   │   ├── report_sources.py          # Reporter source codes (HP, MD, CN, CSM, etc.)
│   │   │   ├── signal_cache.py            # SignalCache, GnnCheckpoint & ApiResponseCache
│   │   │   ├── therapy.py                 # Drug therapy start/end dates & duration
│   │   │   └── upload.py                  # UploadSession & LoadedQuarter tracking
│   │   ├── pipeline/                      # 13-step ingestion pipeline & strict validator
│   │   │   ├── age_normalizer.py          # Steps 3-5: age units, ICH E11 bands & kg weight
│   │   │   ├── date_handler.py            # Step 7: partial FAERS ISO-8601 date parser
│   │   │   ├── deduplicator.py            # Steps 2/9/13: caseversion & cross-quarter dedup
│   │   │   ├── drug_normalizer.py         # Step 10: NLM RxNorm REST API + RapidFuzz (>=85%)
│   │   │   ├── orchestrator.py            # Steps 0-13 coordinator & PyArrow parallel loader
│   │   │   ├── outcome_scorer.py          # Step 11: ordinal severity DE=7 .. OT=1
│   │   │   ├── pediatric_filter.py        # Step 6: pediatric (<18y) + NULL/UNK retention
│   │   │   └── validator.py               # Strict 6-rule FDA delimiter, schema & linkage gate
│   │   ├── rag/                           # Multimodal Agentic RAG Copilot backend
│   │   │   ├── agent.py                   # Domain guardrail, intent parser & UI action planner
│   │   │   ├── db_tools.py                # Live PostgreSQL lineage & signal query tools
│   │   │   ├── knowledge_base.py          # BM25 knowledge store & PyMuPDF session PDF parser
│   │   │   ├── llm_providers.py           # Zero-cost dual Groq / Gemini REST adapter
│   │   │   └── vision_ocr.py              # Image preprocessing & Windows.Media.Ocr extractor
│   │   ├── routers/                       # 13 FastAPI API routers (/api/*)
│   │   │   ├── auth_router.py             # /api/auth JWT login
│   │   │   ├── chatbot.py                 # /api/chatbot multimodal RAG Q&A & PDF inspect
│   │   │   ├── cleaned_datasets.py        # /api/cleaned-datasets 27-col records & exports
│   │   │   ├── demographics.py            # /api/demographics ICH E11, sex & country breakdowns
│   │   │   ├── gnn.py                     # /api/gnn network nodes, training & predictions
│   │   │   ├── gnn_records.py             # /api/gnn-records edges, QoQ hubs & A3/XLSX exports
│   │   │   ├── outcomes.py                # /api/outcomes severity distributions & top drugs
│   │   │   ├── pdf_export.py              # /api/reports PDF dossier builder
│   │   │   ├── raw_files.py               # /api/raw-files uncleaned ASCII vs PG A3 PDFs
│   │   │   ├── reactions.py               # /api/reactions top PTs & age-band heatmap
│   │   │   ├── reports.py                 # /api/reports executive summary queries
│   │   │   ├── signals.py                 # /api/signals disproportionality table & recompute
│   │   │   ├── upload.py                  # /api/upload 7-file ingest, preview & approve gate
│   │   │   └── utils.py                   # Dynamic quarter-scope helpers
│   │   ├── auth.py                        # JWT HS256, bcrypt, IP binding & fingerprinting
│   │   ├── config.py                      # Environment-driven Settings & RAG config
│   │   ├── database.py                    # Async (asyncpg) & sync (psycopg2) SQLAlchemy engines
│   │   ├── db_init.py                     # Idempotent DDL, metadata check & 7 partial indexes
│   │   ├── main.py                        # FastAPI entrypoint, CORS, security & copyright headers
│   │   └── security.py                    # Rate limiting (100 req/min/IP), IP allowlist & audit log
│   ├── alembic/                           # Database migrations (001..003 multi-quarter)
│   ├── alembic.ini
│   ├── celery_worker.py                   # Background Celery ingestion worker
│   ├── Dockerfile                         # Python 3.11 FastAPI container image
│   ├── requirements.txt                   # Pinned Python dependencies (incl. pyarrow, PyMuPDF)
│   ├── setup_db.py                        # Standalone PostgreSQL schema & stored-proc initializer
│   ├── stored_proc.sql                    # compute_faers_report() PL/pgSQL aggregation proc
│   └── .env.example                       # Environment variable template (zero secrets)
├── frontend/                              # React 18 + Vite + TailwindCSS UI (served via nginx)
│   ├── public/
│   │   └── pulsetech-logo.png
│   ├── src/
│   │   ├── api/
│   │   │   └── client.js                  # Axios client with <1ms cachedGet & auth interceptors
│   │   ├── components/
│   │   │   ├── layout/
│   │   │   │   ├── Sidebar.jsx            # 10-tab navigation sidebar with file/role tooltips
│   │   │   │   └── TopBar.jsx             # Global Year / Quarter selector & search bar
│   │   │   ├── DrugAdrNetworkSigma.jsx    # Sigma.js WebGL interactive GNN graph renderer
│   │   │   ├── NodeDiamondProgram.js      # Custom WebGL diamond node shader for ADR hubs
│   │   │   └── PulseTechCopilot.jsx       # Draggable multimodal RAG chatbot & UI Action Agent
│   │   ├── pages/                         # Protected application views (Login + Tabs 1-10)
│   │   │   ├── LoginPage.jsx              # Authenticated entry screen with copyright notice
│   │   │   ├── UploadHub.jsx              # Tab 1: 7-file FAERS ingest, preview & approve gate
│   │   │   ├── Demographics.jsx           # Tab 2: ICH E11 cohorts, age-sex pyramid & countries
│   │   │   ├── ADRAnalysis.jsx            # Tab 3: MedDRA PTs, SOC heatmap & PS co-occurrences
│   │   │   ├── SignalDetection.jsx        # Tab 4: PRR, ROR, IC025, EBGM disproportionality table
│   │   │   ├── GNNNetworkView.jsx         # Tab 5: PediatricADRHAN WebGL network & predictions
│   │   │   ├── OutcomesSeverity.jsx       # Tab 6: 7-tier severity breakdown & quarterly trends
│   │   │   ├── ReportBuilder.jsx          # Tab 7: Multi-page regulatory A4 PDF compiler
│   │   │   ├── CleanedDatasets.jsx        # Tab 8: Sub-second (~0.3s) 27-col A3/A4/XLSX/CSV view
│   │   │   ├── GnnCleanedRecords.jsx      # Tab 9: GNN edges, PS/SS/C/I roles, +50% QoQ & PDFs
│   │   │   └── RawFiles.jsx               # Tab 10: 7 raw ASCII files vs clean PG cards & A3 PDFs
│   │   ├── store/
│   │   │   ├── authStore.js               # Zustand JWT auth state & error handling
│   │   │   └── uploadStore.js             # Global quarter catalog, year filter & refresh state
│   │   ├── App.jsx                        # Protected routes (10 tabs), Copilot & SW-2026024546 footer
│   │   ├── index.css                      # Tailwind & dark pharmacovigilance theme styles
│   │   └── main.jsx                       # React 18 DOM mount
│   ├── Dockerfile                         # Multi-stage Node 20 build -> nginx:alpine
│   ├── index.html
│   ├── nginx.conf                         # Reverse-proxies /api/ to backend:8000
│   ├── package.json
│   ├── postcss.config.js
│   ├── tailwind.config.js
│   └── vite.config.js
├── docs/
│   └── architecture/                      # System architecture blueprint deliverables
│       ├── PulseTech_System_Architecture_A3.png      # 300-DPI A3 Neon Dark blueprint
│       ├── PulseTech_System_Architecture_A3_Print.pdf # Vector A3 Landscape print sheet
│       └── PulseTech_Live_Architecture_Interactive.html # Interactive HTML5/SVG flow viewer
├── docker-compose.yml                     # Starts PostgreSQL 16, Redis 7, backend & frontend
├── sample_data/
│   └── FAERS_SYNTHETIC_DEMO_2025Q1/       # 7 synthetic $-delimited FAERS files + README (smoke test)
├── code/                                  # Standalone manuscript verification scripts (code/README.md)
│   ├── orchestrator.py                    # 13-step ingestion pipeline
│   ├── validator.py, deduplicator.py, pipeline_*.py
│   ├── analytics_prr.py, _ror.py, _ic.py, _ebgm.py
│   ├── signal_engine.py, graph_builder.py, model.py, gnn_trainer.py, predictor.py
│   ├── evaluate_link_prediction.py, gnn_link_prediction_*.csv
│   ├── score_table13_candidates.py, table13_candidate_scores.csv
│   ├── validate_against_labels.py, drug_name_to_sider.csv, label_validation_summary.csv
│   ├── run_demo_smoke.py                  # Full end-to-end Docker / ASGI smoke test
│   ├── verify_statistics.py, verify_signal_flags.py, verify_reported_counts.py, test_ebgm.py
│   ├── figure_sources/                    # LaTeX/TikZ sources for Fig 3 and S1 Fig
│   ├── requirements.txt
│   └── README.md
├── dataset/                               # Database verification workbooks (dataset/README.md)
├── Submission_Figures/                    # Manuscript Figures 1-9 (TIFF & PNG)
├── Supplementary_Information/             # S1-S10 Tables (Excel) and S1 Fig
├── CHANGELOG.md                           # Complete copyright registration & update logs (through Dec 2026)
├── CITATION.cff
├── .zenodo.json                           # Zenodo metadata (authors, licences, keywords)
├── .gitattributes
├── LICENSE                                # MIT (code)
├── DATA_LICENSE.md                        # CC BY 4.0 (data, tables, architecture diagrams, docs)
└── README.md
```

---

## Key Results

| Quantity | Value |
|---|---|
| FAERS quarters loaded | 20 (2021Q1–2025Q4) |
| Patient records (active deduplicated / raw load sum) | 3,420,201 active (3,875,098 raw minus 454,897 superseded) |
| Records with a resolved pediatric age band | 606,334 (Neonate 23,704 · Infant 29,963 · Child 149,389 · Adolescent 403,278) |
| Records with unresolved age (kept as an explicit Unknown band) | 2,813,867 (82.27%) |
| Drug–ADR–age-band combinations evaluated, four resolved bands (`5YR_POOLED` cache, `n11 ≥ 3`) | 92,546 (2,286 suspect drugs, 5,715 MedDRA terms) |
| Flagged signals, four resolved bands (`5YR_POOLED`) | 66,400 (2,265 flagged suspect drugs, 5,613 flagged MedDRA terms) |
| … of which also meet the Evans criteria (`PRR ≥ 2`, `χ² ≥ 4`) | 62,981 (94.9%) |
| … pairs meeting `EB05 > 2` (of which 7 flagged by `EB05 > 2` alone) | 45,828 (7 unique to `EB05 > 2`) |
| Per-quarter strict signals summed across 20 individual quarter caches | 74,015 |
| CHILD-band display graph (`5YR_POOLED`, top 500 edges) | 104 drug nodes, 265 ADR nodes, 500 edges |
| … signal edges shown in the dashboard (Fig 6) | 423 (84.6%) |
| Flagged pairs that are product-use, exposure, lack-of-effect, device or indication terms (SIDER 4.1) | 13,502 of 66,400 (20.3%) |
| AUC of PRR / ROR lower bound / IC025 / EB05 for label-listed events (clinical-event pairs of covered drugs, `n = 30,628`) | 0.325 / 0.341 / 0.403 / 0.353 (0.414–0.462 including HLT-related terms; no statistic singles out label-listed reactions) |
| Held-out link prediction, CHILD band `5YR_POOLED` (3,337 drugs, 8,172 ADRs, 118,997 edges; 5 seeds) | HANConv ROC-AUC 0.9056 ± 0.0382, AUPR 0.9089 ± 0.0416; common neighbours 0.8904 / 0.8963; Adamic–Adar 0.8942 / 0.9035; preferential attachment 0.9396 / 0.9511 |
| MedDRA 28.1 check (`5,715` terms in `S8_Table`) | 5,669 exact active Preferred Terms + 45 Lowest Level Terms + 1 hyphenation variant (5,714 direct PT/LLT matches) |

**Scope of the signal results:** S8 Table, S9 Table, the CHILD-band display graph, the link-prediction evaluation and manuscript Tables 9, 11, 12 and 13 are all computed on the unified 5-year pooled deduplicated analytical cohort (`5YR_POOLED`, 2021Q1–2025Q4, `is_superseded = FALSE`; band denominators: 23,704 neonates, 29,963 infants, 149,389 children, 403,278 adolescents).

**Important:** most records in the Unknown band (2,813,867 of 3,420,201; 82.27%) are for predominantly adult products, so all-band figures describe the loaded data, not a pediatric population. Every signal metric and graph result in S8 Table and Figs 2, 6–7 comes strictly from the four resolved pediatric bands.

---

## Signal Detection Criteria

A drug–ADR pair (`n11 ≥ 3`) is flagged as a signal if **any** of the following unified strict criteria is met. This single rule is used identically across `code/signal_engine.py`, S8 Table (`is_signal`), and the live dashboard (Signal Detection module and GNN Network View).

| Metric | Criterion |
|---|---|
| PRR | PRR ≥ 2 and Yates-corrected χ² ≥ 4 |
| ROR | ROR ≥ 2 and 95% CI lower bound > 1 |
| IC | IC025 > 0 |
| EBGM | EB05 > 2 |

Under this strict rule, `62,981` of the `66,400` flagged pairs (`94.9%`) satisfy Evans criteria (`PRR ≥ 2`, `χ² ≥ 4`, `n ≥ 3`), zero pairs are flagged on `PRR ≥ 2` with `χ² < 4` (`3,844` low-count leads with `χ² < 4` remain unflagged), and applied to the `CHILD` 500-edge display graph it produces all `423` signal edges (`84.6%`) displayed in Fig 6. `code/verify_signal_flags.py` verifies exact agreement between `is_signal()` in `signal_engine.py`, `S8_Table`, and the CHILD graph.

---

## Reproducibility

| Component | Status |
|---|---|
| Signal-detection results (S8 Table) | Complete output with the counts n11, n1x, nx1, nxx; every PRR, ROR and IC is recomputed exactly, and every EBGM/EB05 is reproduced to within 1% in all four bands, by `code/verify_statistics.py` |
| Signal flags, signal counts and the 423 graph count | Re-checked by `code/verify_signal_flags.py` (runs from this archive) |
| Counts reported in the manuscript | Re-checked by `code/verify_reported_counts.py` against `dataset/` and S8 Table; the script lists the few numbers that rest on the dashboard alone |
| Comparison with drug labels (S9 Table) | Script, drug-name list and aggregate output included; rerunning needs your own SIDER 4.1 and MedDRA 28.1 copies |
| Link-prediction evaluation (Table 12) | Script and per-seed output included (`code/evaluate_link_prediction.py`, `code/gnn_link_prediction_*.csv`); rerunning it needs the loaded database |
| Pipeline, statistics, graph construction, model, training, link ranking | Source included (`code/`); running it needs PostgreSQL and the FAERS quarterly files |
| Fig 3 and S1 Fig | Regenerable from `code/figure_sources/` (Fig 3: xelatex, then converted to TIFF; S1 Fig: pdflatex) |
| Figs 1, 2, 4–9 | Dashboard screenshots |
| Full-stack web dashboard (`backend/` FastAPI API + SQL models + Alembic + Celery + `frontend/` React UI + `docker-compose.yml`) | Included under the MIT licence; run via `docker compose up --build` or manual setup |

### Known issues in this version

<!-- Update or remove each item when it is resolved. -->

1. **EBGM prior.** Only pairs with n11 ≥ 3 are stored, so the MGPS prior is fitted to a truncated sample. Because the unconstrained fit tends towards a zero shape parameter, both Gamma shape parameters in `code/analytics_ebgm.py` are bounded below at 1e-3 (the bound is reached in four of the four bands); with this bound and fixed multi-start optimisation, the fit is deterministic, and `code/verify_statistics.py` reproduces every stored EBGM and EB05 to within 1% in all four bands. EBGM for pairs with very small expected counts is best read as a ranking.
2. **Database initialization.** The PostgreSQL database starts empty (`docker compose up --build` or `backend/setup_db.py`); analysts populate it from public FDA FAERS quarterly ASCII files through the Step 0–13 ingestion pipeline, while the standalone verification scripts in `code/` check every manuscript count and statistic directly from `S8_Table` and `dataset/` without a database.
3. **Graph model.** On held-out 5-year pooled CHILD-band edges (3,337 drugs, 8,172 ADRs, 118,997 edges) the HANConv model beats common neighbours and Adamic–Adar on mean score (0.9056 / 0.9089) while trailing preferential attachment (0.9396 / 0.9511) across every seed; its rankings of unreported pairs remain exploratory prompts for analyst review.
4. **Flags are not adverse reactions by default.** About one fifth (20.3%) of the 66,400 flagged pairs are product-use, exposure, lack-of-effect, device or indication terms, and the statistics do not rank label-listed reactions higher (S9 Table). Review flags by term category.

IC is computed as log2((n11 + 0.5)/(E + 0.5)) (`code/analytics_ic.py`), as stated in the manuscript's Eq 2.

Training parameters in manuscript Table 5 and S4 Table (100 epochs, learning rate 0.01, weight decay 1e-4, 80/10/10 split) match `code/gnn_trainer.py`.

## Running the full dashboard

You need Docker with Docker Compose.

1. Create a file named `.env` next to `docker-compose.yml` and set your own values for `POSTGRES_PASSWORD`, `PULSETECH_ADMIN_USER`, `PULSETECH_ADMIN_PASS` and `PULSETECH_SECRET_KEY`. The defaults written in `docker-compose.yml` are placeholders for a local test only.
2. Run `docker compose up --build`.
3. Open http://localhost and log in with the admin user from step 1. The web API runs on port 8000; nginx forwards `/api/` to it.
4. In the Upload Hub, upload the seven ASCII files of one FAERS quarter (DEMO, DRUG, REAC, OUTC, RPSR, THER, INDI) from https://fis.fda.gov/extensions/FPD-QDE-FAERS/FPD-QDE-FAERS.html, review the Step 0–12 preview, and approve Step 13 to write the quarter to the database.

The database starts empty; the backend creates the schema when it starts (`backend/app/db_init.py`). Without Docker: install Python 3.11 and PostgreSQL, run `pip install -r backend/requirements.txt`, copy `backend/.env.example` to `backend/.env` and fill it in; in `backend/`, set the PostgreSQL connection in the environment variables `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD` and `PGDATABASE` (read by `setup_db.py`), run `python setup_db.py` and then `uvicorn app.main:app --port 8000`; and run `npm install` and `npm run dev` in `frontend/` (the Vite development server forwards `/api` to port 8000).

## Quick End-to-End Verification

`code/run_demo_smoke.py` runs the whole system on the synthetic quarter in `sample_data/FAERS_SYNTHETIC_DEMO_2025Q1/` (66 invented reports): upload and Steps 0–12, the Step 13 approval and database write, signal computation (PRR, ROR, IC, EBGM), the Demographics, Reactions, Outcomes and Report endpoints, the PDF export, and 20 epochs of HANConv training with link scoring. Use an empty PostgreSQL database and Python 3.11 with `backend/requirements.txt` installed:

```
set PULSETECH_ADMIN_USER=analyst
set PULSETECH_ADMIN_PASS=<a password for this test>
set PULSETECH_SECRET_KEY=<any long random string>
python code/run_demo_smoke.py --database-url postgresql+psycopg2://USER:PASSWORD@localhost:5432/pulsetech_smoke --username analyst --password <the same password>
```

(On Linux or macOS use `export` instead of `set`.) To test a running Docker Compose deployment instead, pass `--base-url http://localhost:8000` with the admin user name and password. The script prints each of its seven steps and ends with `ALL END-TO-END SMOKE CHECKS PASSED`. On the synthetic data, the preview reports 66 raw reports, 64 after deduplication and 58 pediatric reports, and the signal step evaluates 30 drug–ADR pairs. The GNN scores on these few synthetic edges only show that training runs; they are not a measure of model quality.

## Running the checks

Python 3.9+ with `pandas`, `openpyxl`, `numpy` and `scipy`:

```
pip install pandas openpyxl numpy scipy
python code/verify_statistics.py      # ~3 seconds (vectorized EBGM)
python code/verify_signal_flags.py
python code/verify_reported_counts.py
python code/test_ebgm.py
```

Each script prints PASS or FAIL for every number it checks and exits with status 0 only if all pass.

---

## Data Availability

- **FAERS data:** publicly available from the [U.S. FDA](https://fis.fda.gov/extensions/FPD-QDE-FAERS/FPD-QDE-FAERS.html)
- **Signal-detection output:** complete results in `Supplementary_Information/S8_Table_Complete_Signal_Detection.xlsx`
- **Verification exports:** `dataset/`
- **MedDRA:** licensed from the MSSO; no MedDRA dictionary files are redistributed

---

## Citation

> Telkar A, Telkar A, Javalgikar A, Ruikar D, Madanwale N, Suresh S. PulseTech: Design and implementation of a human-in-the-loop web dashboard for pediatric FAERS pharmacovigilance with heterogeneous graph neural network signal exploration. *PLOS ONE* (submitted).

**Zenodo DOI:** [10.5281/zenodo.23858299](https://doi.org/10.5281/zenodo.23858299)

---

## License, Copyright Registration & Update Logs

- **Code** (`backend/`, `frontend/`, `code/`, `docker-compose.yml`): MIT License, see [`LICENSE`](LICENSE).
- **Data, tables, architecture diagrams, figures and documents** (`dataset/`, `docs/architecture/`, `Supplementary_Information/`, `Submission_Figures/`, `CHANGELOG.md`, README files): Creative Commons Attribution 4.0 International (CC BY 4.0), see [`DATA_LICENSE.md`](DATA_LICENSE.md).
- **Statutory Copyright Registration (India):** `PulseTech FAERS Pediatric ADR Dashboard`, Certificate / ROC No. **`SW-2026024546`** (Application No. `SW-26162/2026-CO`; created 3 June 2026, filed 4 June 2026, issued 27 November 2026; Registered Authors & Owners: Atherv Deepak Telkar and Amey Deepak Telkar).
  - **Verify in the Official Register:** [Copyright Office, Government of India — Search Register of Copyrights](https://copyright.gov.in/SearchRoc.aspx) (search ROC No. `SW-2026024546` or Application No. `SW-26162/2026-CO`) · [Application Status Portal](https://copyright.gov.in/frmStatusGenUser.aspx) · [Intellectual Property India (`ipindia.gov.in`)](https://ipindia.gov.in/) · [Full Registration Notice](DATA_LICENSE.md#statutory-software-copyright-registration-india)
  - **Complete Copyright & Software Changelog (through Dec 2026):** See [`CHANGELOG.md`](CHANGELOG.md) covering Copyright Application `SW-26162/2026-CO` → ROC Certificate `SW-2026024546` → `v1.6`–`v1.8` releases (architecture diagrams, Tabs 8–10, 6-rule FDA validator, and Multimodal RAG Copilot).

FAERS data are a public FDA resource; MedDRA is licensed from the MSSO and no MedDRA dictionary files are included.
