# dataset/ — database exports used to verify the manuscript

Each workbook is a values-only export from the PulseTech PostgreSQL analytical store (FAERS 2021Q1–2025Q4, deduplicated active records with `is_superseded = FALSE`). Both the signal cache and the CHILD-band graph are pooled across all 20 deduplicated quarters (`5YR_POOLED`). Workbooks contain no formulas. `../code/verify_reported_counts.py` re-checks the manuscript's counts against these files and S8 Table.

| File | Contents | Supports |
|---|---|---|
| `Demographics_AgeBand_Distribution.xlsx` | Records per ICH E11(R1) age band | Table 2: 3,420,201 records = 606,334 in the four resolved bands + 2,813,867 Unknown |
| `Quarterly_Reporting_Volume.xlsx` | Upload Hub ledger: active deduplicated patients, raw load-time rows, superseded follow-ups, strict flagged signals, and candidate pairs per quarter | 20 quarters, 2021Q1–2025Q4; cross-quarter deduplication (3,875,098 raw vs 3,420,201 active) and 2025 trend paragraph |
| `Drug_RoleCode_Distribution.xlsx` | Primary suspect / secondary suspect / concomitant / interacting counts per band | Role-code statements |
| `Top_Suspect_Drugs_By_AgeBand.xlsx` | Top 100 primary-suspect drugs per band (active deduplicated records) | Dupixent CHILD count (35,043); Genotropin CHILD count (11,303); Unknown-band composition in Limitations |
| `RxNorm_Normalization_Summary.xlsx` | Top 500 normalised drug names | RxNorm normalisation (Steps 10–12) |
| `CHILD_Band_104Drugs_265ADRs_Graph.xlsx` | CHILD-band display graph (`5YR_POOLED`, top 500 edges sorted deterministically): node summary, role breakdown, and all 500 edges with PRR, ROR, IC, EBGM, χ², interval bounds and Signal flag | Fig 6, Fig 7, Table 1, Table 11, Table 12 context |
| `MEDDRA_LICENSE_NOTE.txt` | MedDRA licensing note | — |

The complete 5-year pooled signal-detection results (92,546 drug–ADR–age-band combinations, 66,400 flagged, four resolved bands, `5YR_POOLED`) are in `../Supplementary_Information/S8_Table_Complete_Signal_Detection.xlsx`, with the contingency counts from which every statistic can be recomputed.

## Notes

- `Quarterly_Reporting_Volume.xlsx` reports both the raw quarter-load counts (`raw_pediatric_rows`, summing to 3,875,098) and the active deduplicated counts after follow-up superseding (`pediatric_rows`, summing to 3,420,201; 454,897 superseded rows removed by `../code/deduplicator.py`, `run_cross_quarter_dedup`), alongside live quarter-level strict signal counts (`signal_count`, summing to 74,015 across 20 individual quarter caches).
- Both S8 Table and the CHILD-band display graph apply the unified strict rule in `../code/signal_engine.py` (`is_signal()`: `PRR >= 2` and `χ² >= 4`, or `ROR >= 2` and `ROR CI lower > 1`, or `IC025 > 0`, or `EB05 > 2`, with `n11 >= 3`). In the CHILD-band top-500 display graph (`CHILD_Band_104Drugs_265ADRs_Graph.xlsx`), 423 of 500 edges (84.6%) are flagged as signals, matching the live GNN Network View (`Fig 6`). See `../code/verify_signal_flags.py`.
- EBGM and EB05 were computed with the truncated-MLE DuMouchel MGPS module (`../code/analytics_ebgm.py`). Because the unconstrained fit tends towards a zero shape parameter, both Gamma shape parameters are bounded below at `1e-3` (the bound is reached in four of the four bands); with this bound the fit is deterministic, and `../code/verify_statistics.py` reproduces every stored EBGM and EB05 to within 1% in all four bands.
- Adverse-event terms are MedDRA Preferred Terms as reported in FAERS (5,669 exact MedDRA 28.1 active PTs and 5,714 of 5,715 terms matched across MedDRA 28.1 PT/LLT tables). No MedDRA dictionary files are included.
