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

```
.
├── backend/                       # FastAPI web API (13 routers), SQLAlchemy models, Alembic migrations,
│   │                              #   6-rule validator, 13-step pipeline, signal engine, GNN modules,
│   │                              #   dual A3/A4/XLSX exporters & Multimodal Agentic RAG engine
│   ├── app/core/                  # warmer, cache, cleaned_dataset_exporter, gnn_records_exporter, raw_files_exporter
│   ├── app/rag/                   # Multimodal RAG: agent, db_tools, knowledge_base, llm_providers, vision_ocr
│   ├── app/routers/               # 13 FastAPI routers (/api/{auth, upload, demographics, signals, reactions,
│   │                              #   outcomes, gnn, reports, cleaned-datasets, gnn-records, raw-files, chatbot})
│   ├── app/db_init.py             # Creates schema, metadata checks & 7 partial active B-tree indexes
│   ├── setup_db.py                # Same, for a manual (non-Docker) setup
│   ├── .env.example               # Settings template (no real values or secrets)
│   └── requirements.txt           # Pinned Python 3.11 dependencies of the web API
├── frontend/                      # React 18 user interface (10 tabs + PulseTechCopilot.jsx); served by nginx
├── docs/
│   └── architecture/              # 300-DPI A3 PNG blueprint, Vector A3 Print PDF & Interactive HTML viewer
├── docker-compose.yml             # Starts PostgreSQL 16, Redis 7, the backend and the frontend
├── sample_data/                   # Synthetic FAERS-format test dataset (no real reports)
├── code/                          # Standalone manuscript reproduction & verification scripts (see code/README.md)
│   ├── orchestrator.py            # 13-step ingestion pipeline
│   ├── validator.py, deduplicator.py, pipeline_*.py   # pipeline steps
│   ├── analytics_prr.py, _ror.py, _ic.py, _ebgm.py    # disproportionality statistics
│   ├── signal_engine.py           # 2x2 tables and four-metric signal flagging
│   ├── graph_builder.py           # Heterogeneous drug–ADR–cohort graph construction
│   ├── model.py                   # PediatricADRHAN (HANConv) model definition
│   ├── gnn_trainer.py, gnn_ablation.py  # Training and ablation
│   ├── evaluate_link_prediction.py # Held-out link-prediction evaluation (Table 12)
│   ├── gnn_link_prediction_*.csv  # Its per-seed results and summary
│   ├── score_table13_candidates.py # Seed-4 scoring of Dupixent and idursulfase (Table 13 provenance)
│   ├── table13_candidate_scores.csv # All 16,344 scored CHILD-band pairs for those two drugs
│   ├── validate_against_labels.py # Comparison of the signals with drug labels (S9 Table)
│   ├── drug_name_to_sider.csv, label_validation_summary.csv  # Its drug-name list and aggregate output
│   ├── predictor.py               # Candidate drug–ADR link ranking
│   ├── config.py, database.py, .env.example  # Settings (secrets only via .env)
│   ├── verify_statistics.py       # Recomputes every PRR, ROR, IC and EBGM in S8 Table from its counts
│   ├── verify_signal_flags.py     # Re-checks the S8 Table flags and the 423 graph count
│   ├── test_ebgm.py               # Tests the EBGM estimator against numerical integration
│   ├── verify_reported_counts.py  # Re-checks manuscript counts against dataset/ and S8 Table
│   ├── figure_sources/            # LaTeX/TikZ sources for Fig 3 and S1 Fig
│   ├── requirements.txt
│   └── README.md                  # Code documentation and reproducibility status
├── dataset/                       # Database exports used to verify the manuscript
│   └── README.md                  # What each workbook supports
├── Submission_Figures/            # Figures as submitted (TIFF) + PNG previews
├── Supplementary_Information/     # S1–S10 Tables (Excel) and S1 Fig
├── CHANGELOG.md                   # Complete copyright registration & software update logs (through Dec 2026)
├── CITATION.cff
├── .zenodo.json                   # Zenodo metadata (authors, licence, keywords)
├── .gitattributes                 # keeps files byte-identical (no line-ending conversion)
├── LICENSE                        # MIT (code)
├── DATA_LICENSE.md                # CC BY 4.0 (data, tables, architecture figures, documents)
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
