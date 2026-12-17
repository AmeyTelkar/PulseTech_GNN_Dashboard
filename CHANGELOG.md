# PulseTech Copyright Registration & Software Update Log

This document records the complete statutory Indian copyright registration timeline and verified software, architecture, database, and UI update history of the **PulseTech FAERS Pediatric ADR Dashboard** through **17 December 2026**.

---

## 1. Statutory Software Copyright Registration Log (India)

| Date | Milestone | Reference / Details | Verification / Scope |
|---|---|---|---|
| **2026-06-03** | Source Code Deposit Snapshot & NOC | Software work **`PulseTech FAERS Pediatric ADR Dashboard`** prepared (Python 3.11, JavaScript, SQL, HTML5, CSS3) | Co-authors & Owners: Atherv Deepak Telkar & Amey Deepak Telkar |
| **2026-06-04** | Copyright Application Filed | Application / Diary No. **`SW-26162/2026-CO`** (Form-XIV, Copyright Office, Government of India, Delhi) | Filing receipt recorded for computer software / literary work |
| **2026-06-10** | Initial Repository Copyright Notice | Added statutory copyright registration notice to `README.md` (`adee2c5`) | Documented Team ANC-031 authorship & IP filing |
| **2026-11-27** | **Official ROC Certificate Granted** | Certificate / ROC No. **`SW-2026024546`** issued by Registrar of Copyrights, Govt. of India under Rule 70, Copyright Act, 1957 | Public lookup at [copyright.gov.in/SearchRoc.aspx](https://copyright.gov.in/SearchRoc.aspx) (`SW-2026024546` / `SW-26162/2026-CO`) |
| **2026-11-28** | UI Watermark & Submission Figures Sync | Embedded `SW-2026024546` in React dashboard footer, `Submission_Figures` (Figs 1, 2, 4–9), `README.md`, `DATA_LICENSE.md`, and `.zenodo.json` (`4afa119`, `a293ea7`, `98a61a9`) | Synchronized copyright notice across Zenodo & GitHub metadata |
| **2026-11-30** | Open-Source Dual License Publication (`v1.6`) | Published full-stack FastAPI + React + Docker Compose codebase under **MIT License** (`LICENSE`) alongside **CC BY 4.0** data/figures (`DATA_LICENSE.md`) (`5c75f5f`, `9e28695`) | `SW-2026024546` statutory authorship retained with MIT runtime openness |
| **2026-12-04** | 6-Author Citation & ORCID Update (`v1.7`) | Added 6th contributor **Shilpa Suresh** (`0000-0003-1796-5995`) across `CITATION.cff`, `.zenodo.json`, `DATA_LICENSE.md`, and `README.md` (`bc474e7`, `f3e0612`) | Updated Zenodo / PLOS ONE author metadata |
| **2026-12-17** | **Architecture, Audit Exporters & AI Copilot Update (`v1.8`)** | Updated `App.jsx` bottom copyright/license bar (`SW-2026024546 (SW-26162/2026-CO)` + `MIT / CC BY 4.0`), API `X-Copyright` / `X-Powered-By` headers (`main.py`), full 10-stage architecture diagrams in [`docs/architecture/`](docs/architecture/), Tabs 8–10, 6-rule strict validator, and Multimodal RAG Copilot | Full end-to-end architecture & copyright log synchronized to GitHub |

---

## 2. Chronological Software & Architecture Release History

### `v1.8` (2026-12-17) — 10-Tab Dashboard, Raw Files & PG Exporters, Strict 6-Rule Validator, Multimodal Agentic RAG Copilot & Updated Architecture
- **Updated System Architecture Deliverables ([`docs/architecture/`](docs/architecture/)):**
  - `PulseTech_System_Architecture_A3.png` (300-DPI A3 Landscape Neon Dark Blueprint covering Steps `00`–`10`, `13` FastAPI routers, `10` React tabs + `PulseTechCopilot.jsx`)
  - `PulseTech_System_Architecture_A3_Print.pdf` (Vector A3 Landscape Light Print Sheet)
  - `PulseTech_Live_Architecture_Interactive.html` (Interactive HTML5/SVG 11-tile execution viewer)
- **Strict 6-Rule FDA FAERS Validator (`backend/app/pipeline/validator.py`, `orchestrator.py`):**
  - Enforces raw `$`-delimiter integrity (`validate_raw_faers_delimiter`), header-signature file detection ignoring filename spoofing (`detect_file_type`), duplicate table rejection, non-empty/integer `primaryid`/`caseid` checks, official FDA code domains (`i_f_code`, `sex`, `age_cod`, `role_cod`, `outc_cod`, `rpsr_cod`), and cross-file DEMO `primaryid` linkage (`validate_cross_file_linkage`).
  - Archives newly uploaded `2026+` raw quarterly files cleanly via `save_uploaded_raw_quarter_files()` (`backend/app/routers/upload.py`).
- **PostgreSQL Schema & Partial Active Indexes (`backend/app/db_init.py`, `models/*.py`):**
  - Expanded column types cleanly (`VARCHAR(50)`/`VARCHAR(100)`) matching multi-quarter FAERS values and added metadata-checked DDL + 7 partial active quarter/PK B-tree indexes (`idx_demo_q_act_pid`, `idx_drugs_q_act_id`, `idx_reac_q_act_id`, `idx_outc_q_act_id`, `idx_indi_q_act_id`, `idx_ther_q_act_id`, `idx_rpsr_q_act_id` with `WHERE is_superseded = FALSE`).
- **Tab 8 — Cleaned Datasets (`cleaned_datasets.py`, `cleaned_dataset_exporter.py`, `CleanedDatasets.jsx`):**
  - Two-phase `ANY(:pids)` CTE keyset pagination flattening 27 unified relational columns across all 7 tables (`~0.3s` latency) with single-quarter, full-year, and pooled `5YR` A3/A4 Landscape PDFs, Volume-ZIP, 9-sheet `.xlsx`, and UTF-8 CSV exports.
- **Tab 9 — GNN Cleaned Records (`gnn_records.py`, `gnn_records_exporter.py`, `GnnCleanedRecords.jsx`):**
  - Audits `HeteroData` Red Signal vs Indigo Normal edges, `PS/SS/C/I` drug role counts, `+50%` QoQ Emerging Drug hubs, live `PediatricADRHAN` (`HANConv`) predictions, and A3/A4 PDF / Excel / CSV exports.
- **Tab 10 — Raw Files Explorer & Raw-vs-Clean Comparison (`raw_files.py`, `raw_files_exporter.py`, `RawFiles.jsx`):**
  - O(1) 50-line stride `.off` byte-offset indexing across all 7 original uncleaned `$`-delimited FDA ASCII tables (66 raw fields total with zero columns dropped), paired live Raw vs Cleaned PostgreSQL count cards, inline A3 PDF viewer, and multi-quarter/year (`ALL`, `YYYY_ALL`, `YYYYQN`) A3/A4 PDF exports.
- **Multimodal Agentic RAG Copilot (`backend/app/rag/`, `chatbot.py`, `PulseTechCopilot.jsx`):**
  - Draggable circular FAB & ChatGPT-style multimodal assistant combining a 29-chunk BM25 knowledge base (`knowledge_base.py`), live PostgreSQL lineage & signal tools (`db_tools.py`), uploaded PDF indexing, `Windows.Media.Ocr` + multi-image vision extraction (`vision_ocr.py`), zero-cost dual Groq/Gemini REST providers (`llm_providers.py`, no Ollama), and safe frontend UI action planning (tab navigation, global quarter sync, report downloads).
- **Copyright & Security Header Sync (`backend/app/main.py`, `frontend/src/App.jsx`):**
  - Added `X-Powered-By: PulseTech ANC-031` and `X-Copyright: 2026 MIT Vishwaprayag University | Indian Copyright Reg. SW-2026024546` headers plus synchronized footer notices.

### `v1.7` (2026-12-04 · `bc474e7`, `f3e0612`) — Contributor & Publication Alignment
- Added 6th co-author **Shilpa Suresh** (ORCID `0000-0003-1796-5995`, Manipal Institute of Technology) across `CITATION.cff`, `.zenodo.json`, `DATA_LICENSE.md`, and `README.md`.
- Updated Table 4 / `S3_Table_Pipeline_Specification.xlsx`, Fig 3 TIFF/PNG/TikZ (`Submission_Figures/Fig3.*`), and `S1`/`S2`/`S4`/`S9`/`S10` supplementary workbooks.

### `v1.6` / `V12.5`–`V12.6` (2026-11-29 – 2026-11-30 · `e3701a0`, `5c75f5f`, `9e28695`) — Open-Source Full-Stack & Smoke Verification
- Released complete runnable FastAPI + React 18 + Docker Compose stack under MIT License (`LICENSE`).
- Added idempotent schema initializer (`backend/app/db_init.py`), `setup_db.py`, synthetic 2025Q1 7-file fixture (`sample_data/FAERS_SYNTHETIC_DEMO_2025Q1/`), and 7-step end-to-end smoke check (`code/run_demo_smoke.py`).
- Aligned `IC025 = IC - 3.3 * SD` conservative lower bound and `S5_Table` `EB05 > 2` count (`45,828`).

### `V12.1`–`V12.4` (2026-11-15 – 2026-11-28 · `476d153`, `4afa119`, `a293ea7`, `8b22902`) — `5YR_POOLED` Sync, ROC Links & Verification Suite
- Synchronized `5YR_POOLED` (`2021Q1–2025Q4`, `3,420,201` active cases, `92,546` evaluated combinations, `66,400` flagged signals) across `S8_Table`, `dataset/`, Sigma WebGL graph, and bounded L-BFGS-B MGPS (`alpha >= 1e-3`).
- Added standalone verification scripts (`verify_statistics.py`, `verify_signal_flags.py`, `verify_reported_counts.py`, `test_ebgm.py`, `score_table13_candidates.py`).
- Integrated Indian Copyright ROC **`SW-2026024546`** badges, links, and UI footer attribution.

### `V10`–`V12` (2026-10-25 – 2026-10-30 · `44d8a2e` – `36749da`) — Initial Public Research Archive
- Initialized repository structure (`code/`, `dataset/`, `Submission_Figures/`, `Supplementary_Information/`), Zenodo metadata (DOI `10.5281/zenodo.23858299`), SIDER 4.1 label comparison (`S9_Table`), and READUS-PV checklist (`S10_Table`).
