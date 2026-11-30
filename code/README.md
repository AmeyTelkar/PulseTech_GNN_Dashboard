# code/ — PulseTech backend source

Backend source of the PulseTech dashboard (MIT License, see `../LICENSE`): the 13-step ingestion pipeline, the four disproportionality statistics, signal flagging, graph construction, the PediatricADRHAN (HANConv) model, its training and link ranking. Each file was taken from the `app/` package of the full system; the original module path is given in its first line. Imports try the `app.*` package path first and fall back to the flat file names used here.

| File | Purpose | Runs from this archive? |
|---|---|---|
| `orchestrator.py` | 13-step ingestion pipeline (manuscript Table 4) | No — needs FAERS quarterly files and PostgreSQL |
| `validator.py` | Step 0: file-type detection and schema validation | Library functions |
| `deduplicator.py` | Step 2: case deduplication; cross-quarter deduplication; drug role-code cleaning | Library functions |
| `pipeline_age_normalizer.py` | Steps 3–4: age units to decimal years; ICH E11(R1) bands | Library functions |
| `pipeline_pediatric_filter.py` | Step 6: age filter (Step 8, the primary-ID restriction, is in `orchestrator.py`) | Library functions |
| `pipeline_date_handler.py` | Step 7: dates to ISO 8601 | Library functions |
| `pipeline_drug_normalizer.py` | Step 10: RxNorm normalisation (API, fuzzy fallback) | Needs the RxNorm API |
| `pipeline_outcome_scorer.py` | Step 11: ordinal outcome severity | Library functions |
| `analytics_prr.py` | PRR, Woolf 95% CI, Yates-corrected χ² | Library function |
| `analytics_ror.py` | ROR and 95% CI | Library function |
| `analytics_ic.py` | IC = log2((n11 + 0.5)/(E + 0.5)) and IC025 | Library function |
| `analytics_ebgm.py` | EBGM (geometric mean of the posterior) and EB05; `fit_prior()` estimates the five MGPS hyperparameters per age band | Library function; needs scipy |
| `test_ebgm.py` | Checks `analytics_ebgm.py` against numerical integration, MGPS behaviour and prior recovery on simulated data | **Yes** — numpy, scipy |
| `signal_engine.py` | Builds 2×2 tables per age band, fits the EBGM prior for the band, and applies `is_signal()` | Needs the pipeline output |
| `graph_builder.py` | Heterogeneous drug–ADR–cohort graph | Needs torch_geometric and the pipeline output |
| `model.py` | PediatricADRHAN: two HANConv layers and a dot-product decoder | Defines the model |
| `gnn_trainer.py` | Training: 100 epochs, Adam, learning rate 0.01, weight decay 1e-4, 80/10/10 edge split, validation ROC-AUC every 5 epochs | Needs the pipeline output |
| `evaluate_link_prediction.py` | Held-out link-prediction evaluation (manuscript Table 12): trains PediatricADRHAN with the Table 5 settings on the 5-year pooled CHILD band (`quarter='ALL'`, `5YR_POOLED`) for seeds 0–4 and scores the same test pairs with common neighbours, Adamic–Adar and preferential attachment | Needs the loaded PostgreSQL database, torch_geometric and scikit-learn |
| `gnn_link_prediction_results.csv` | Output of the evaluation: test ROC-AUC and AUPR for every seed and method, with the graph size (3,337 drugs, 8,172 ADRs, 118,997 edges) and test-set size (11,899 + 11,899) | Data |
| `gnn_link_prediction_summary.csv` | Mean and SD over the five seeds; these are the values in Table 12 | Data |
| `score_table13_candidates.py` | Trains `PediatricADRHAN` (seed 4, Table 5 settings) on `CHILD` `5YR_POOLED` and scores Dupixent and idursulfase across all 8,172 ADRs | Needs the loaded PostgreSQL database |
| `table13_candidate_scores.csv` | Output of `score_table13_candidates.py` (`16,344` rows: `drug`, `adr`, `score`, `is_existing_edge`, `n11`, `best_val_auc`) | Data |
| `validate_against_labels.py` | Comparison of the S8 Table signals with drug labels (manuscript: Comparison with drug labels; S9 Table): coverage by SIDER 4.1, term categories of the flagged pairs, AUC of each statistic for label-listed events | Needs your own copies of SIDER 4.1 (github.com/dhimmel/SIDER4) and MedDRA 28.1; neither is redistributed |
| `drug_name_to_sider.csv` | The 73 brand names and spelling variants matched to SIDER drug names | Data |
| `label_validation_summary.csv` | Aggregate output of `validate_against_labels.py` (no SIDER content); these are the numbers in S9 Table and the manuscript | Data |
| `gnn_ablation.py` | Ablation of graph components (not used for any reported result) | Needs `gnn_trainer.py` |
| `predictor.py` | Ranks candidate drug–ADR links with a trained model | Needs a trained model |
| `config.py`, `database.py` | Settings and database sessions; every secret is read from a local `.env` (template: `.env.example`) | — |
| `verify_statistics.py` | Recomputes every PRR, χ², ROR, IC, IC025, EBGM and EB05 in S8 Table (`92,546` pairs) using `compute_ebgm_batch` and checks the strict Signal flag | **Yes** — pandas, openpyxl, numpy, scipy |
| `verify_signal_flags.py` | Reproduces the S8 Table strict Signal flags (92,546/92,546 pairs, 66,400 flagged), Evans overlap (62,981), and the 423 CHILD-band signal edges | **Yes** — pandas, openpyxl |
| `verify_reported_counts.py` | Checks the counts reported in the manuscript against `../dataset/` and S8 Table | **Yes** — pandas, openpyxl |
| `figure_sources/` | LaTeX/TikZ sources of Fig 3 (model) and S1 Fig (system) | **Yes** — Fig 3: `xelatex` (Liberation Sans, an Arial-metric font), then converted to TIFF as the file header describes; S1 Fig: `pdflatex` |
| `requirements.txt` | Python dependencies, pinned to the versions of the development environment (Python 3.11) | — |

Full-stack web application: see `../backend/` (FastAPI routers, SQLAlchemy models, Alembic migrations, PostgreSQL stored procedures), `../frontend/` (React + Vite + Cytoscape/Recharts UI), and `../docker-compose.yml`. Raw FDA FAERS files and licensed third-party dictionaries (MedDRA, SIDER 4.1) are not included.

## Installing

```
python -m venv .venv
.venv/bin/pip install -r requirements.txt      # Windows: .venv\Scripts\pip
cp .env.example .env                            # then fill in the database URL and secrets
```

Python 3.11 and PostgreSQL 18.3 are used in the live environment (`requirements.txt` pins `torch==2.15.0`, `numpy==1.26.4`, `scikit-learn==1.9.0`). The four check scripts need only pandas, openpyxl, numpy and scipy and run from this archive alone:

```
python code/verify_statistics.py
python code/verify_signal_flags.py
python code/verify_reported_counts.py
python code/test_ebgm.py
```

## Link-prediction evaluation

With the database loaded and `DATABASE_URL_SYNC` set in the environment (see `.env.example`):

```
python code/evaluate_link_prediction.py --quarter ALL --age-group CHILD --seeds 0 1 2 3 4
```

It writes `gnn_link_prediction_results.csv` and `gnn_link_prediction_summary.csv` (3,337 drugs, 8,172 ADRs, 118,997 edges; 11,899 held-out positives and 11,899 negatives per seed). The heuristics use only the training and validation edges.

| Method | Test ROC-AUC | Test AUPR |
|---|---|---|
| PediatricADRHAN (HANConv) | 0.9056 ± 0.0382 | 0.9089 ± 0.0416 |
| Common neighbours | 0.8904 ± 0.0012 | 0.8963 ± 0.0010 |
| Adamic–Adar | 0.8942 ± 0.0014 | 0.9035 ± 0.0010 |
| Preferential attachment | 0.9396 ± 0.0014 | 0.9511 ± 0.0009 |

## Comparison with drug labels

```
git clone https://github.com/dhimmel/SIDER4 ../SIDER4
python code/validate_against_labels.py --sider ../SIDER4/data --meddra /path/to/MedDRA_28_1/MedAscii
```

SIDER 4.1 is licensed CC BY-NC-SA 4.0 and MedDRA by the MSSO, so neither is included here. The script writes only aggregate counts (`label_validation_summary.csv`); `--pairs-out` writes per-pair flags for local use, which must not be published. Without `--meddra` it matches terms by name and skips the term categories.

Result (S9 Table): SIDER 4.1 covers 534 of 2,286 drugs and 39,607 (42.8%) of 92,546 pairs. Of the 66,400 flagged pairs, 13,502 (20.3%) are product-use, exposure, lack-of-effect, device or indication terms. Among 30,628 clinical-event pairs of covered drugs, larger PRR, ROR, IC025 and EB05 values do not go with label-listed events (AUC 0.325–0.403; 0.414–0.462 counting HLT-related terms).

## Model

`model.py` defines PediatricADRHAN:

- node types `drug`, `adr`, `cohort` (ICH E11 age band), each with one-hot identity features
- edge types `drug–reported_with–adr` (and reverse), `cohort–received–drug`, `cohort–experienced–adr`, optional `drug–co_administered–drug`
- layer 1: HANConv, 4 attention heads, dropout 0.3, ELU; layer 2: HANConv, 1 head, dropout 0.1
- hidden 64, output 32 (`gnn_trainer.py` defaults)
- link scoring: sigmoid of the dot product of drug and ADR embeddings

## Signal rule

A drug–ADR pair (`n11 ≥ 3`) is flagged if any unified strict criterion is met. This single rule reproduces the stored Signal flag for all 92,546 pairs in S8 Table (`66,400` flagged) and in `signal_engine.py`:

- PRR ≥ 2 and Yates-corrected χ² ≥ 4
- ROR ≥ 2 and 95% CI lower bound > 1
- IC025 > 0
- EB05 > 2

Applied to S8 Table (`5YR_POOLED`), 62,981 of 66,400 flagged pairs (94.9%) meet the Evans criteria, 0 pairs are flagged on the PRR point estimate alone when χ² < 4 (`3,844` low-count leads with `PRR ≥ 2` and `χ² < 4` remain unflagged), and applied to the 500 CHILD-band display edges it gives all 423 signal edges shown by the dashboard's GNN Network View (Fig 6). `verify_signal_flags.py` reads `is_signal()` from `signal_engine.py` unchanged and verifies exact agreement.

## Known issues

1. **EBGM prior** — only pairs with `n11 ≥ 3` are stored, so `fit_prior()` works on a truncated sample. Because the unconstrained fit tends towards a zero shape parameter, both Gamma shape parameters are bounded below at `1e-3` (the bound is reached in four of the four bands); with this bound and fixed multi-start L-BFGS-B optimisation, the fit is deterministic and `verify_statistics.py` reproduces every stored EBGM and EB05 to within 1% in all four bands. EBGM is not a model input.
2. **Link prediction** — on held-out 5-year pooled CHILD-band edges, the model beats common neighbours and Adamic–Adar on average across 5 seeds but trails preferential attachment (table above). With one-hot identity features it remains sensitive to reporting volume and degree bias, so its rankings of unreported pairs are exploratory.
