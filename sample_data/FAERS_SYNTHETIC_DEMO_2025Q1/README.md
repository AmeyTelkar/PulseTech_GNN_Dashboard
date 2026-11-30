# Synthetic FAERS Smoke-Test Dataset (`2025Q1` Fixture)

> **Important:** Every record in this directory is **100% synthetic test data** generated specifically for automated verification and reviewer demonstrations of the PulseTech ingestion pipeline, four-metric disproportionality engine, PDF report generator, and `PediatricADRHAN` GNN module. None of the rows represent real patients, FDA FAERS submissions, or licensed MedDRA/SIDER dictionaries.

## Included FAERS ASCII (`$`-delimited) Files

| File | Rows | Synthetic coverage |
|---|---:|---|
| `DEMO25Q1_SYNTH.txt` | 66 | 2 superseded `caseversion=1` duplicates, 6 adult controls (`ADL`), 43 `CHILD`, 4 `NEONATE`, 4 `INFANT`, 5 `ADOLESCENT`, 2 unresolved-age controls, partial dates, and `LBS` weight conversion |
| `DRUG25Q1_SYNTH.txt` | 68 | Primary suspect (`PS`), concomitant (`C`), definitively-not-suspect (`DN`, filtered out), and `val_vbm=2` unvalidated row (filtered out) |
| `REAC25Q1_SYNTH.txt` | 137 | Co-occurring synthetic symptom PTs across cohorts (`CHILD` contains >20 distinct drug-PT pairs with `n11 >= 3` for signal fitting and 80/10/10 GNN link splitting) |
| `OUTC25Q1_SYNTH.txt` | 66 | Ordinal outcome codes (`DE`, `DS`, `HO`, `LT`, `OT`, `RI`) |
| `RPSR25Q1_SYNTH.txt` | 66 | Report source codes (`HP`) |
| `THER25Q1_SYNTH.txt` | 66 | Therapy start/end dates and duration normalization |
| `INDI25Q1_SYNTH.txt` | 66 | Indications including unknown-indication strings nulled by Step 12 |

## Running End-to-End Smoke Verification

See `../../code/run_demo_smoke.py` and the **Quick End-to-End Verification** section in the repository root `README.md`.
