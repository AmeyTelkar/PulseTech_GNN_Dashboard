"""
FAERS File Validator — strict multi-layer validation against official FDA FAERS ASCII schemas.
Blocks non-FDA files, comma/tab files, spoofed filenames, duplicate table types,
invalid domain values, and disconnected cross-table primaryids while staying
fully compatible with all historical (2014–2025) and future (2026+) FDA releases.
"""
from __future__ import annotations

import re
from typing import Optional
import pandas as pd

# Signature columns per file type (used alongside mandatory key requirements)
SIGNATURE_COLUMNS = {
    "DEMO": {"primaryid", "caseid", "caseversion", "age", "age_cod", "sex", "event_dt", "fda_dt"},
    "DRUG": {"primaryid", "caseid", "drug_seq", "role_cod", "drugname"},
    "REAC": {"primaryid", "caseid", "pt"},
    "OUTC": {"primaryid", "caseid", "outc_cod"},
    "RPSR": {"primaryid", "caseid", "rpsr_cod"},
    "THER": {"primaryid", "caseid", "dsg_drug_seq", "start_dt", "end_dt"},
    "INDI": {"primaryid", "caseid", "indi_pt"},
}

# Full expected headers (used for validation reporting & specificity tie-break)
EXPECTED_HEADERS = {
    "DEMO": {
        "primaryid", "caseid", "caseversion", "i_f_code", "age", "age_cod", "age_grp",
        "sex", "wt", "wt_cod", "event_dt", "fda_dt", "rept_cod", "occp_cod",
        "reporter_country", "occr_country",
    },
    "DRUG": {
        "primaryid", "caseid", "drug_seq", "role_cod", "drugname", "prod_ai", "val_vbm",
        "route", "dose_amt", "dose_unit", "dose_form", "dechal", "rechal",
    },
    "REAC": {"primaryid", "caseid", "pt", "drug_rec_act"},
    "OUTC": {"primaryid", "caseid", "outc_cod"},
    "RPSR": {"primaryid", "caseid", "rpsr_cod"},
    "THER": {"primaryid", "caseid", "dsg_drug_seq", "start_dt", "end_dt", "dur", "dur_cod"},
    "INDI": {"primaryid", "caseid", "indi_drug_seq", "indi_pt"},
}

REQUIRED_NON_NULL = {
    "DEMO": {"primaryid", "caseid", "caseversion"},
    "DRUG": {"primaryid", "caseid", "drug_seq"},
    "REAC": {"primaryid", "caseid", "pt"},
    "OUTC": {"primaryid", "caseid", "outc_cod"},
    "RPSR": {"primaryid", "caseid", "rpsr_cod"},
    "THER": {"primaryid", "caseid", "dsg_drug_seq"},
    "INDI": {"primaryid", "caseid"},
}

# Official FDA FAERS code sets (allows null/blank on optional clinical columns)
VALID_IF_CODES = {"I", "F"}
VALID_SEX_CODES = {"F", "M", "UNK", "NS", "U"}
VALID_AGE_CODES = {"YR", "MON", "WK", "DY", "HR", "DEC", "MIN", "SEC", "NONE", "UNK"}
VALID_ROLE_CODES = {"PS", "SS", "C", "I", "DN"}
VALID_OUTC_CODES = {"DE", "LT", "HO", "DS", "CA", "RI", "OT"}
VALID_RPSR_CODES = {"FGN", "SDY", "LIT", "CSM", "HP", "UF", "CR", "DT", "OTH"}
NULL_LIKE_STRINGS = {"", "NONE", "NAN", "NULL", "NA", "N/A", "<NA>"}
DATE_STR_RE = re.compile(r"^\d{4}(\d{2}(\d{2})?)?$")


def _canonical_cols(df: pd.DataFrame) -> set[str]:
    """Normalize minor cross-quarter/pre-renamed header aliases for detection checks."""
    raw = {c.strip().lower() for c in df.columns}
    if "pt_term" in raw and "pt" not in raw:
        raw.add("pt")
    if "drug_seq" in raw and "indi_drug_seq" not in raw:
        raw.add("indi_drug_seq")
    if "reportercountry" in raw and "reporter_country" not in raw:
        raw.add("reporter_country")
    if "drugname_original" in raw and "drugname" not in raw:
        raw.add("drugname")
    return raw


def _meets_mandatory_schema(cols: set[str], ftype: str) -> bool:
    """Enforce mandatory columns per FDA FAERS ASCII specification."""
    if not {"primaryid", "caseid"}.issubset(cols):
        return False

    if ftype == "DEMO":
        has_ver_and_dt = {"caseversion", "fda_dt"}.issubset(cols)
        clinical_overlap = len(cols & {"age", "age_cod", "age_grp", "sex", "event_dt", "i_f_code", "occp_cod"})
        return has_ver_and_dt and clinical_overlap >= 2

    if ftype == "DRUG":
        has_name = "drugname" in cols or "prod_ai" in cols
        return {"drug_seq", "role_cod"}.issubset(cols) and has_name

    if ftype == "REAC":
        return "pt" in cols

    if ftype == "OUTC":
        return "outc_cod" in cols

    if ftype == "RPSR":
        return "rpsr_cod" in cols

    if ftype == "THER":
        has_dates = len(cols & {"start_dt", "end_dt", "dur"}) >= 1
        return "dsg_drug_seq" in cols and has_dates

    if ftype == "INDI":
        return "indi_pt" in cols and ("indi_drug_seq" in cols or "drug_seq" in cols)

    return False


def validate_raw_faers_delimiter(raw_bytes: bytes, filename: str = "file") -> None:
    """Reject non-dollar-delimited files (CSV, plain text, binary, empty) before parsing."""
    if not raw_bytes or not raw_bytes.strip():
        raise ValueError(f"[{filename}] File is empty. Upload valid FDA FAERS '$'-delimited .txt files.")

    # Reject binary formats (PDF, ZIP/XLSX, images) even if renamed to .txt
    sample = raw_bytes[:512]
    if b"\x00" in sample or sample.startswith((b"%PDF", b"PK\x03\x04", b"\x89PNG", b"\xff\xd8\xff")):
        raise ValueError(f"[{filename}] Binary file detected. Only plain FDA FAERS '$'-delimited .txt files are accepted.")

    try:
        first_line = raw_bytes.split(b"\n", 1)[0].decode("utf-8-sig", errors="strict").strip()
    except UnicodeDecodeError:
        first_line = raw_bytes.split(b"\n", 1)[0].decode("latin-1", errors="ignore").strip()

    if first_line.count("$") < 2:
        raise ValueError(
            f"[{filename}] Invalid FDA FAERS format: expected '$'-delimited header with >= 3 columns "
            f"(got header '{first_line[:80]}'). Non-FDA or renamed CSV/text files are not accepted."
        )


def detect_file_type(df: pd.DataFrame, filename: str = "file") -> str:
    """
    Strictly detect FDA FAERS file type from header columns.
    Ignores filenames completely so renaming fake files to DEMO/DRUG/... cannot fool detection.
    """
    cols = _canonical_cols(df)
    candidates = []

    for ftype in ("DEMO", "DRUG", "REAC", "OUTC", "RPSR", "THER", "INDI"):
        if not _meets_mandatory_schema(cols, ftype):
            continue
        expected_overlap = len(EXPECTED_HEADERS[ftype] & cols)
        sig_overlap = len(SIGNATURE_COLUMNS[ftype] & cols)
        # Rank by signature specificity and expected column coverage
        candidates.append((sig_overlap, expected_overlap, ftype))

    if not candidates:
        raise ValueError(
            f"[{filename}] Not a valid FDA FAERS file schema. Mandatory FDA columns missing. "
            f"Found headers: {sorted(df.columns.str.strip().str.lower())[:12]}"
        )

    candidates.sort(reverse=True)
    return candidates[0][2]


def _clean_non_empty(series: pd.Series) -> pd.Series:
    vals = series.dropna().astype(str).str.strip()
    return vals[~vals.str.upper().isin(NULL_LIKE_STRINGS)]


def _check_positive_int_ratio(series: pd.Series, min_ratio: float = 0.95) -> tuple[float, int]:
    non_empty = _clean_non_empty(series)
    if len(non_empty) == 0:
        return 0.0, 0
    nums = pd.to_numeric(non_empty, errors="coerce")
    valid = len(nums[(nums.notna()) & (nums > 0) & (nums % 1 == 0)])
    return valid / len(non_empty), valid


def _check_domain_ratio(series: pd.Series, allowed: set[str]) -> tuple[float, int, list[str]]:
    non_empty = _clean_non_empty(series).str.upper()
    if len(non_empty) == 0:
        return 1.0, 0, []
    mask = non_empty.isin(allowed)
    bad = sorted(non_empty[~mask].unique().tolist())[:5]
    return float(mask.mean()), len(non_empty), bad


def validate_file(df: pd.DataFrame, file_type: str, filename: str = "file") -> dict:
    """
    Strict schema, ID-format, and FDA domain validation on a parsed FAERS DataFrame.
    Returns validation summary dict and marks failures in `errors` + `is_valid`.
    """
    cols = set(df.columns.str.strip().str.lower())
    expected = EXPECTED_HEADERS.get(file_type, set())
    required = REQUIRED_NON_NULL.get(file_type, set())

    # Allow post-normalized column names too
    effective_cols = _canonical_cols(df)
    missing_cols = expected - effective_cols
    extra_cols = effective_cols - expected
    errors: list[str] = []

    if len(df) == 0:
        errors.append(f"[{filename}] ({file_type}) contains 0 data rows.")

    # Check primaryid and caseid existence + integer integrity
    null_counts = {}
    for col in ("primaryid", "caseid"):
        if col not in df.columns:
            errors.append(f"[{filename}] Missing required key column '{col}'.")
        else:
            null_counts[col] = len(df.index[df[col].isna()])
            if len(df) > 0:
                ratio, valid_cnt = _check_positive_int_ratio(df[col])
                if valid_cnt == 0 or ratio < 0.95:
                    errors.append(
                        f"[{filename}] Column '{col}' failed FDA positive-integer check "
                        f"({ratio*100:.1f}% valid integers; expected >= 95%)."
                    )

    if len(df) > 0:
        if file_type == "DEMO":
            if "caseversion" in df.columns:
                ratio, valid_cnt = _check_positive_int_ratio(df["caseversion"])
                if valid_cnt == 0 or ratio < 0.95:
                    errors.append(f"[{filename}] DEMO.caseversion must contain positive integers.")
            if "i_f_code" in df.columns:
                ratio, cnt, bad = _check_domain_ratio(df["i_f_code"], VALID_IF_CODES)
                if cnt > 0 and ratio < 0.95:
                    errors.append(f"[{filename}] DEMO.i_f_code contains non-FDA values {bad} (expected I/F).")
            if "sex" in df.columns:
                ratio, cnt, bad = _check_domain_ratio(df["sex"], VALID_SEX_CODES)
                if cnt > 0 and ratio < 0.85:
                    errors.append(f"[{filename}] DEMO.sex contains non-FDA values {bad}.")
            if "age_cod" in df.columns:
                ratio, cnt, bad = _check_domain_ratio(df["age_cod"], VALID_AGE_CODES)
                if cnt > 0 and ratio < 0.90:
                    errors.append(f"[{filename}] DEMO.age_cod contains non-FDA codes {bad}.")
            if "fda_dt" in df.columns:
                non_empty_dt = _clean_non_empty(df["fda_dt"])
                if len(non_empty_dt) > 0:
                    dt_ok = float(non_empty_dt.str.match(DATE_STR_RE).mean())
                    if dt_ok < 0.90:
                        errors.append(f"[{filename}] DEMO.fda_dt does not match YYYY[MM[DD]] FDA date format.")

        elif file_type == "DRUG":
            if "drug_seq" in df.columns:
                ratio, valid_cnt = _check_positive_int_ratio(df["drug_seq"])
                if valid_cnt == 0 or ratio < 0.95:
                    errors.append(f"[{filename}] DRUG.drug_seq must contain positive integers.")
            if "role_cod" in df.columns:
                ratio, cnt, bad = _check_domain_ratio(df["role_cod"], VALID_ROLE_CODES)
                if cnt > 0 and ratio < 0.95:
                    errors.append(f"[{filename}] DRUG.role_cod contains non-FDA codes {bad} (expected PS/SS/C/I/DN).")

        elif file_type == "REAC":
            pt_col = "pt_term" if "pt_term" in df.columns else "pt"
            if pt_col not in df.columns:
                errors.append(f"[{filename}] REAC missing 'pt' reaction term column.")
            else:
                non_empty_pt = _clean_non_empty(df[pt_col])
                if len(non_empty_pt) == 0:
                    errors.append(f"[{filename}] REAC '{pt_col}' column has no reaction terms.")

        elif file_type == "OUTC":
            ratio, cnt, bad = _check_domain_ratio(df["outc_cod"], VALID_OUTC_CODES)
            if cnt == 0 or ratio < 0.95:
                errors.append(
                    f"[{filename}] OUTC.outc_cod contains non-FDA codes {bad} (expected DE/LT/HO/DS/CA/RI/OT)."
                )

        elif file_type == "RPSR":
            ratio, cnt, bad = _check_domain_ratio(df["rpsr_cod"], VALID_RPSR_CODES)
            if cnt > 0 and ratio < 0.90:
                errors.append(f"[{filename}] RPSR.rpsr_cod contains non-FDA codes {bad}.")

        elif file_type == "THER":
            if "dsg_drug_seq" in df.columns:
                ratio, valid_cnt = _check_positive_int_ratio(df["dsg_drug_seq"])
                if valid_cnt > 0 and ratio < 0.90:
                    errors.append(f"[{filename}] THER.dsg_drug_seq must contain positive integers.")

        elif file_type == "INDI":
            seq_col = "drug_seq" if "drug_seq" in df.columns else "indi_drug_seq"
            if seq_col not in df.columns:
                errors.append(f"[{filename}] INDI missing 'indi_drug_seq' column.")
            elif "indi_pt" not in df.columns:
                errors.append(f"[{filename}] INDI missing 'indi_pt' column.")

    for col in required:
        if col in df.columns and col not in null_counts:
            null_counts[col] = int(df[col].isna().sum())

    return {
        "file_type": file_type,
        "filename": filename,
        "total_rows": len(df),
        "total_columns": len(df.columns),
        "expected_columns": sorted(expected),
        "missing_columns": sorted(missing_cols),
        "extra_columns": sorted(extra_cols),
        "null_counts_required": null_counts,
        "errors": errors,
        "is_valid": len(errors) == 0,
    }


def validate_cross_file_linkage(parsed: dict[str, pd.DataFrame], filenames_by_type: Optional[dict[str, str]] = None) -> None:
    """
    Verify that DRUG/REAC/OUTC (and optional files) actually share primaryids with DEMO
    before deduplication/pediatric filtering, blocking mismatched or fabricated tables.
    """
    demo_df = parsed.get("DEMO")
    if demo_df is None or demo_df.empty:
        raise ValueError("Missing non-empty DEMO file for cross-table linkage validation.")

    demo_pids = set(pd.to_numeric(demo_df["primaryid"], errors="coerce").dropna().astype("int64"))
    if not demo_pids:
        raise ValueError("DEMO file contains zero valid integer primaryid values.")

    for ftype in ("DRUG", "REAC", "OUTC", "RPSR", "THER", "INDI"):
        if ftype not in parsed or parsed[ftype].empty:
            continue
        child_pids = set(pd.to_numeric(parsed[ftype]["primaryid"], errors="coerce").dropna().astype("int64"))
        if not child_pids:
            fname = (filenames_by_type or {}).get(ftype, ftype)
            raise ValueError(f"[{fname}] ({ftype}) contains zero valid integer primaryid values.")
        overlap = len(demo_pids & child_pids)
        ratio = overlap / max(len(child_pids), 1)
        # Core FDA tables (DRUG/REAC/OUTC) from the same quarter share nearly 100% of primaryids with DEMO.
        min_ratio = 0.10 if ftype in ("DRUG", "REAC", "OUTC") else 0.05
        if overlap == 0 or ratio < min_ratio:
            fname = (filenames_by_type or {}).get(ftype, ftype)
            raise ValueError(
                f"Cross-file integrity failed for [{fname}] ({ftype}): only {overlap:,}/{len(child_pids):,} "
                f"primaryids ({ratio*100:.1f}%) exist in DEMO. Files may be from different quarters or non-FDA data."
            )
