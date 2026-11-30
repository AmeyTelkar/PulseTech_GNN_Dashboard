"""
Signal Detection Engine — builds contingency tables and computes all 4 metrics.
Uses role_cod = 'PS' (Primary Suspect) only.
VECTORIZED: Computes contingency tables, PRR, ROR, IC, and MGPS EBGM/EB05 in C-speed NumPy/SciPy arrays.
"""
from typing import Any
import numpy as np
import pandas as pd
from app.analytics.prr import compute_prr
from app.analytics.ror import compute_ror
from app.analytics.ic import compute_ic
from app.analytics.ebgm import compute_ebgm, compute_ebgm_batch, fit_prior


def is_signal(row: dict) -> bool:
    """True if ANY of the four methods flags a signal."""
    prr_ok = (row.get("prr") or 0) >= 2 and (row.get("prr_chi2") or 0) >= 4
    ror_ok = (row.get("ror") or 0) >= 2 and (row.get("ror_ci_lower") or 0) > 1
    ic_ok = row.get("ic025") is not None and row["ic025"] > 0
    eb_ok = row.get("eb05") is not None and row["eb05"] > 2
    return prr_ok or ror_ok or ic_ok or eb_ok


def compute_signals_for_age_group(
    drug_df: pd.DataFrame,
    reac_df: pd.DataFrame,
    demo_df: pd.DataFrame,
    age_group: str,
    min_n: int = 3,
) -> list[dict]:
    """
    Vectorized signal detection for all drug-ADR pairs in an age group.
    Builds contingency tables using pandas groupby and computes PRR, ROR, IC, and EBGM
    across C-level NumPy/SciPy arrays with zero Python row loops during metric computation.
    """
    pids = set(demo_df[demo_df["age_group"] == age_group]["primaryid"].astype(str))
    nxx = len(pids)

    if nxx == 0:
        return []

    ps_drugs = drug_df[
        (drug_df["role_cod"] == "PS")
        & (drug_df["primaryid"].astype(str).isin(pids))
    ][["primaryid", "drugname_normalized"]].copy()
    ps_drugs["primaryid"] = ps_drugs["primaryid"].astype(str)

    reac = reac_df[reac_df["primaryid"].astype(str).isin(pids)][["primaryid", "pt_term"]].copy()
    reac["primaryid"] = reac["primaryid"].astype(str)

    if ps_drugs.empty or reac.empty:
        return []

    n1x_map = ps_drugs.groupby("drugname_normalized")["primaryid"].nunique()
    nx1_map = reac.groupby("pt_term")["primaryid"].nunique()

    merged = pd.merge(ps_drugs, reac, on="primaryid")

    pair_counts = (
        merged.groupby(["drugname_normalized", "pt_term"])["primaryid"]
        .nunique()
        .reset_index(name="n11")
    )
    pair_counts = pair_counts[pair_counts["n11"] >= min_n]

    if pair_counts.empty:
        return []

    print(f"    [{age_group}] Computing {len(pair_counts)} pairs (nxx={nxx:,})...")

    pair_counts["n1x"] = pair_counts["drugname_normalized"].map(n1x_map).fillna(0).astype(int)
    pair_counts["nx1"] = pair_counts["pt_term"].map(nx1_map).fillna(0).astype(int)
    pair_counts["nxx"] = nxx
    pair_counts["n10"] = pair_counts["n1x"] - pair_counts["n11"]
    pair_counts["n01"] = pair_counts["nx1"] - pair_counts["n11"]
    pair_counts["n00"] = (nxx - pair_counts["n11"] - pair_counts["n10"] - pair_counts["n01"]).clip(lower=0)

    n11_arr = pair_counts["n11"].to_numpy(dtype=np.float64)
    n1x_arr = pair_counts["n1x"].to_numpy(dtype=np.float64)
    nx1_arr = pair_counts["nx1"].to_numpy(dtype=np.float64)
    n10_arr = pair_counts["n10"].to_numpy(dtype=np.float64)
    n01_arr = pair_counts["n01"].to_numpy(dtype=np.float64)
    n00_arr = pair_counts["n00"].to_numpy(dtype=np.float64)
    nxx_f = float(nxx)

    # EBGM prior fitted once per age band (DuMouchel 1999, truncated at min_n)
    expected_arr = n1x_arr * nx1_arr / nxx_f
    ebgm_prior = fit_prior(n11_arr, expected_arr, min_n=min_n)
    print(f"    [{age_group}] EBGM prior (a1, b1, a2, b2, w) = {tuple(round(v, 4) for v in ebgm_prior)}")

    ebgm_arr, eb05_arr = compute_ebgm_batch(
        n11_arr, n1x_arr, nx1_arr, nxx, prior=ebgm_prior,
    )

    # Vectorized PRR (exact match with compute_prr)
    n = len(pair_counts)
    prr_arr = np.full(n, np.nan, dtype=np.float64)
    prr_ci_arr = np.full(n, np.nan, dtype=np.float64)
    prr_chi2_arr = np.full(n, np.nan, dtype=np.float64)

    ab = n11_arr + n10_arr
    cd = n01_arr + n00_arr
    ac = n11_arr + n01_arr
    bd = n10_arr + n00_arr
    prr_valid = (n11_arr > 0) & (ab > 0) & (cd > 0) & (n01_arr > 0) & (bd > 0) & (ac > 0)
    if np.any(prr_valid):
        a, b, c, d = n11_arr[prr_valid], n10_arr[prr_valid], n01_arr[prr_valid], n00_arr[prr_valid]
        ab_v, cd_v, ac_v, bd_v = ab[prr_valid], cd[prr_valid], ac[prr_valid], bd[prr_valid]
        prr_v = (a / ab_v) / (c / cd_v)
        se_prr = np.sqrt(1.0 / a - 1.0 / ab_v + 1.0 / c - 1.0 / cd_v)
        ci_prr = np.exp(np.log(prr_v) - 1.96 * se_prr)
        total = a + b + c + d
        denom = ab_v * cd_v * ac_v * bd_v
        chi2_v = np.where(denom > 0, ((np.abs(a * d - b * c) - total / 2.0) ** 2) * total / np.where(denom > 0, denom, 1.0), 0.0)
        prr_arr[prr_valid] = np.round(prr_v, 4)
        prr_ci_arr[prr_valid] = np.round(ci_prr, 4)
        prr_chi2_arr[prr_valid] = np.round(chi2_v, 4)

    # Vectorized ROR (exact match with compute_ror)
    ror_arr = np.full(n, np.nan, dtype=np.float64)
    ror_ci_lo_arr = np.full(n, np.nan, dtype=np.float64)
    ror_ci_hi_arr = np.full(n, np.nan, dtype=np.float64)
    ror_valid = (n11_arr > 0) & (n10_arr > 0) & (n01_arr > 0) & (n00_arr > 0)
    if np.any(ror_valid):
        a, b, c, d = n11_arr[ror_valid], n10_arr[ror_valid], n01_arr[ror_valid], n00_arr[ror_valid]
        ror_v = (a * d) / (b * c)
        se_ror = np.sqrt(1.0 / a + 1.0 / b + 1.0 / c + 1.0 / d)
        log_ror = np.log(ror_v)
        ror_arr[ror_valid] = np.round(ror_v, 4)
        ror_ci_lo_arr[ror_valid] = np.round(np.exp(log_ror - 1.96 * se_ror), 4)
        ror_ci_hi_arr[ror_valid] = np.round(np.exp(log_ror + 1.96 * se_ror), 4)

    # Vectorized IC (exact match with compute_ic)
    ic_arr = np.full(n, np.nan, dtype=np.float64)
    ic025_arr = np.full(n, np.nan, dtype=np.float64)
    ic_valid = (nxx > 0) & (n1x_arr > 0) & (nx1_arr > 0)
    if np.any(ic_valid):
        ic_v = np.log2((n11_arr[ic_valid] + 0.5) / (expected_arr[ic_valid] + 0.5))
        var_ic = 1.0 / ((n11_arr[ic_valid] + 0.5) * (np.log(2.0) ** 2))
        ic025_v = ic_v - 3.3 * np.sqrt(var_ic)
        ic_arr[ic_valid] = np.round(ic_v, 4)
        ic025_arr[ic_valid] = np.round(ic025_v, 4)

    # Unified signal flag rule
    sig_mask = (
        ((~np.isnan(prr_arr)) & (prr_arr >= 2) & (~np.isnan(prr_chi2_arr)) & (prr_chi2_arr >= 4))
        | ((~np.isnan(ror_arr)) & (ror_arr >= 2) & (~np.isnan(ror_ci_lo_arr)) & (ror_ci_lo_arr > 1))
        | ((~np.isnan(ic025_arr)) & (ic025_arr > 0))
        | ((~np.isnan(eb05_arr)) & (eb05_arr > 2))
    )

    drugs_list = pair_counts["drugname_normalized"].tolist()
    pts_list = pair_counts["pt_term"].tolist()
    n11_l = pair_counts["n11"].astype(int).tolist()
    n1x_l = pair_counts["n1x"].astype(int).tolist()
    nx1_l = pair_counts["nx1"].astype(int).tolist()
    n10_l = pair_counts["n10"].astype(int).tolist()
    n01_l = pair_counts["n01"].astype(int).tolist()
    n00_l = pair_counts["n00"].astype(int).tolist()

    def _opt(arr):
        return [None if np.isnan(v) else float(v) for v in arr]

    prr_l = _opt(prr_arr)
    prr_ci_l = _opt(prr_ci_arr)
    prr_chi2_l = _opt(prr_chi2_arr)
    ror_l = _opt(ror_arr)
    ror_lo_l = _opt(ror_ci_lo_arr)
    ror_hi_l = _opt(ror_ci_hi_arr)
    ic_l = _opt(ic_arr)
    ic025_l = _opt(ic025_arr)
    ebgm_l = _opt(ebgm_arr)
    eb05_l = _opt(eb05_arr)
    sig_l = sig_mask.tolist()

    results = [
        {
            "n11": n11_l[i],
            "n1x": n1x_l[i],
            "nx1": nx1_l[i],
            "nxx": nxx,
            "n10": n10_l[i],
            "n01": n01_l[i],
            "n00": n00_l[i],
            "prr": prr_l[i],
            "prr_ci_lower": prr_ci_l[i],
            "prr_chi2": prr_chi2_l[i],
            "ror": ror_l[i],
            "ror_ci_lower": ror_lo_l[i],
            "ror_ci_upper": ror_hi_l[i],
            "ic": ic_l[i],
            "ic025": ic025_l[i],
            "ebgm": ebgm_l[i],
            "eb05": eb05_l[i],
            "is_signal": sig_l[i],
            "drugname_normalized": drugs_list[i],
            "pt_term": pts_list[i],
            "age_group": age_group,
        }
        for i in range(n)
    ]

    flagged = int(sig_mask.sum())
    print(f"    [{age_group}] {len(results)} pairs, {flagged} flagged as signals")
    return results
