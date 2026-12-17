"""
PulseTech Agentic RAG Orchestrator:
- Strict domain guardrail (answers ONLY about PulseTech FAERS pediatric pharmacovigilance & PDFs)
- Parses quarters (2021Q1-2025Q4 & any future 2026+), cohorts, patient IDs, signals, GNN, & PDF queries
- Executes exact PostgreSQL tools + BM25 knowledge retrieval BEFORE LLM generation
- Plans safe frontend UI automation actions (navigate tab, sync Year/Quarter, download A3/A4 PDF/XLSX/CSV)
"""
from __future__ import annotations

import json
import re
import threading
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.raw_files_exporter import get_raw_quarter_summary
from app.rag.db_tools import (
    get_system_inventory,
    lookup_patient_lineage,
    query_quarter_overview,
    query_signals_and_gnn,
    search_patient_records,
)
from app.rag.knowledge_base import get_knowledge_base
from app.rag.llm_providers import generate_grounded_reply

ROUTE_GUIDE: dict[str, dict[str, str]] = {
    "/": {"tab": "Tab 1 · Upload Hub", "summary": "Upload 7 quarterly FDA ASCII files ($-delimited), validate against 6 FDA rules, inspect 13-step preview, and view loaded quarters & GNN badges."},
    "/upload": {"tab": "Tab 1 · Upload Hub", "summary": "Upload 7 quarterly FDA ASCII files ($-delimited), run the 13-step ETL pipeline, approve DB commits, and check all loaded quarters."},
    "/demographics": {"tab": "Tab 2 · Demographics Analysis", "summary": "Displays total active patients, average age, Age-Sex Pyramid across ICH E11 bands (NEONATE, INFANT, CHILD, ADOLESCENT), Sex donut, and Top Reporter Countries."},
    "/adr-analysis": {"tab": "Tab 3 · ADR Analysis", "summary": "Ranks Top 20 MedDRA Preferred Terms, shows the ADR x Age Group Heatmap, and Top Drug-ADR Co-occurrences for Primary Suspect (PS) drugs."},
    "/signals": {"tab": "Tab 4 · Signal Detection", "summary": "Interactive filterable table evaluating PRR, ROR, BCPNN IC025, and DuMouchel MGPS EBGM/EB05 with Signal/No-signal flags and CSV export."},
    "/gnn": {"tab": "Tab 5 · GNN Network View", "summary": "Sigma.js WebGL Drug-ADR bipartite network powered by PediatricADRHAN (2-layer HANConv, 4 heads) showing signal edges and n11=0 predicted novel ADR links."},
    "/outcomes": {"tab": "Tab 6 · Outcomes & Severity", "summary": "Tracks 7 outcome severity tiers (Death DE=7 through Other OT=1), quarterly severity stack chart, and highest-severity drugs."},
    "/reports": {"tab": "Tab 7 · Report Builder", "summary": "Builds customizable multi-page regulatory PDF dossiers combining Executive Summary, Demographics, Top Drugs/ADRs, Outcomes, and Signal Detection tables."},
    "/cleaned-datasets": {"tab": "Tab 8 · Cleaned Datasets", "summary": "Sub-second (0.3s) zero-loss explorer displaying all 27 unified relational PostgreSQL columns across all 7 tables with A3/A4 PDF, 9-sheet Excel, and UTF-8 CSV exports."},
    "/gnn-cleaned-records": {"tab": "Tab 9 · GNN Cleaned Records", "summary": "Audits GNN HeteroData graph edges (Red Signal vs Indigo), PS/SS/C/I drug role counts, +50% QoQ Emerging Drug hubs, live HANConv predictions, and A3 PDF/XLSX/CSV export."},
    "/raw-files": {"tab": "Tab 10 · Raw Files", "summary": "Displays original uncleaned $-delimited FDA FAERS .txt files across all 7 tables (25 DEMO, 20 DRUG, 4 REAC, 3 OUTC, 4 INDI, 7 THER, 3 RPSR columns — 0 reduced columns) with inline A3 PDF viewer & A3 PDF export."},
}

PULSETECH_KEYWORDS = {
    "pulsetech", "faers", "fda", "demo", "drug", "reac", "outc", "indi", "ther", "rpsr",
    "raw", "uncleaned", "delimiter", "ascii", "txt", "caseid", "primaryid", "patient", "record", "row",
    "clean", "cleaned", "cleaning", "pipeline", "image", "screenshot", "photo", "pic", "chart", "attach",
    "step", "rxnorm", "rxcui", "rapidfuzz", "dedup", "superseded", "age", "neonate", "infant",
    "child", "adolescent", "unk", "ich", "e11", "weight", "signal", "signals", "prr", "ror",
    "ic025", "ebgm", "eb05", "dumouchel", "gnn", "hanconv", "heterodata", "auc", "emerging",
    "surge", "hub", "pdf", "excel", "xlsx", "csv", "report", "download", "open", "tab", "navigate",
    "page", "screen", "chart", "upload", "validate", "validator", "postgres", "postgresql", "database",
    "table", "column", "col", "adr", "reaction", "outcome", "severity", "death", "hospitalization",
    "dupixent", "zantac", "humira", "oxycontin", "oxycodone", "xolair", "genotropin", "risperdal",
    "quarter", "q1", "q2", "q3", "q4", "2021", "2022", "2023", "2024", "2025", "2026", "2027",
    "system", "architecture", "copyright", "mit", "atherv", "amey", "explain", "help", "what", "how",
}


def _extract_quarter(text_q: str, fallback: str | None) -> str:
    t = text_q.upper()
    # Explicit YYYYQ#
    m = re.search(r"\b(20[2-3]\d)\s*[-]?\s*Q([1-4])\b", t)
    if m:
        return f"{m.group(1)}Q{m.group(2)}"
    # "Q1 2021" or "Q2 of 2022"
    m2 = re.search(r"\bQ([1-4])\s*(?:OF|IN)?\s*(20[2-3]\d)\b", t)
    if m2:
        return f"{m2.group(2)}Q{m2.group(1)}"
    # Full year e.g. "2022 all" or year alone
    m3 = re.search(r"\b(202[1-9]|203\d)\b", t)
    if m3:
        if re.search(r"\bQ([1-4])\b", t):
            mq = re.search(r"\bQ([1-4])\b", t)
            return f"{m3.group(1)}Q{mq.group(1)}"  # type: ignore[union-attr]
        return f"{m3.group(1)}_ALL"
    # Bare Q1..Q4 combined with fallback year if possible
    mq_only = re.search(r"\bQ([1-4])\b", t)
    if mq_only:
        yr = "2021"
        if fallback and re.match(r"^20\d{2}", fallback):
            yr = fallback[:4]
        return f"{yr}Q{mq_only.group(1)}"
    if fallback and fallback not in ("ALL", ""):
        return fallback
    return "ALL"


def _extract_cohort(text_q: str) -> str | None:
    t = text_q.upper()
    for band in ("NEONATE", "INFANT", "CHILD", "ADOLESCENT"):
        if band in t or (band == "CHILD" and "CHILDREN" in t):
            return band
    if "UNK" in t or "UNKNOWN AGE" in t:
        return "UNK"
    return None


def _is_in_scope(text_q: str, has_pdf_ctx: bool, has_images: bool = False) -> bool:
    if has_pdf_ctx or has_images:
        return True
    tl = text_q.lower().strip()
    if re.search(r"\b\d{5,11}\b", tl):  # Patient primaryid/caseid/rxcui/year query
        return True
    tokens = set(re.findall(r"[a-z0-9]+", tl))
    if tokens & PULSETECH_KEYWORDS:
        return True
    # Polite greetings with help intent
    if tl in {"hi", "hello", "hey", "help", "start"}:
        return True
    return False


def _plan_actions(
    query: str,
    quarter: str,
    cohort: str | None,
    inventory: dict[str, Any],
) -> list[dict[str, Any]]:
    ql = query.lower()
    actions: list[dict[str, Any]] = []

    wants_download = any(w in ql for w in ("download", "export", "get me", "save", "generate pdf", "give me pdf", "pull pdf"))
    wants_nav = any(w in ql for w in ("open", "go to", "show tab", "switch to", "take me", "navigate", "click")) or wants_download
    paper = "A4" if "a4" in ql else "A3"
    fmt = "xlsx" if ("excel" in ql or "xlsx" in ql) else ("csv" if "csv" in ql else "pdf")
    loaded_q_set = {q["quarter"] for q in inventory.get("quarters", [])}

    # Resolve valid quarter for single-quarter exporters
    q_for_export = quarter
    if q_for_export == "ALL" and ("gnn" in ql or "cleaned" in ql):
        # Default gracefully to earliest or latest loaded quarter if user simply said "Q1" or "cleaned" without year
        q_for_export = inventory["quarters"][0]["quarter"] if inventory.get("quarters") else "2021Q1"

    # Global topbar sync action if a specific quarter/year is mentioned
    if quarter != "ALL" and not quarter.endswith("_ALL"):
        actions.append({"type": "SET_GLOBAL_FILTER", "year": quarter[:4], "quarter": quarter})
    elif quarter.endswith("_ALL"):
        actions.append({"type": "SET_GLOBAL_FILTER", "year": quarter[:4], "quarter": "ALL"})
    elif "all year" in ql or "5 year" in ql or "five year" in ql or "all quarter" in ql:
        actions.append({"type": "SET_GLOBAL_FILTER", "year": "ALL", "quarter": "ALL"})

    # Identify target tab & download workflow
    if any(k in ql for k in ("raw file", "raw files", "uncleaned", "raw demo", "raw drug", "raw reac", "raw outc", "raw indi", "raw ther", "raw rpsr", "ascii file", "txt file")):
        if wants_nav:
            actions.append({"type": "NAVIGATE", "path": "/raw-files", "label": "Open Tab 10 · Raw Files"})
        if wants_download:
            raw_tbl = "DEMO"
            for t_cand in ("DRUG", "REAC", "OUTC", "INDI", "THER", "RPSR", "DEMO"):
                if t_cand.lower() in ql:
                    raw_tbl = t_cand
                    break
            q_raw = q_for_export if (q_for_export != "ALL" and not q_for_export.endswith("_ALL")) else (inventory["quarters"][0]["quarter"] if inventory.get("quarters") else "2021Q1")
            actions.append({
                "type": "DOWNLOAD_EXPORT",
                "kind": "raw_pdf_view",
                "label": f"Download Raw {q_raw} {raw_tbl} ({paper} PDF)",
                "filename": f"FAERS_Raw_{q_raw}_{raw_tbl}_{paper}.pdf",
                "params": {"quarter": q_raw, "table": raw_tbl, "paper": paper, "limit": 250, "offset": 0},
                "previewable": True,
            })
    elif "gnn" in ql and ("record" in ql or "clean" in ql or "emerging" in ql or "edge" in ql or wants_download):
        if wants_nav:
            actions.append({"type": "NAVIGATE", "path": "/gnn-cleaned-records", "label": "Open Tab 9 · GNN Cleaned Records"})
        if wants_download:
            ag = cohort if cohort in ("NEONATE", "INFANT", "CHILD", "ADOLESCENT") else "CHILD"
            kind = f"gnn_{fmt}"
            actions.append({
                "type": "DOWNLOAD_EXPORT",
                "kind": kind,
                "label": f"Download GNN {q_for_export} {ag} ({paper if fmt=='pdf' else fmt.upper()})",
                "filename": f"FAERS_GNN_Cleaned_Records_{q_for_export}_{ag}_{paper}.{fmt}" if fmt == "pdf" else f"FAERS_GNN_Cleaned_Records_{q_for_export}_{ag}.{fmt}",
                "params": {"quarter": q_for_export, "age_group": ag, "paper": paper, "graph_mode": "visual500"},
                "previewable": fmt == "pdf",
            })
    elif any(k in ql for k in ("cleaned dataset", "cleaned record", "patient pdf", "cleaned pdf", "27 col", "27-col", "child report", "neonate report", "infant report", "adolescent report", "cleaned")):
        if wants_nav:
            actions.append({"type": "NAVIGATE", "path": "/cleaned-datasets", "label": "Open Tab 8 · Cleaned Datasets"})
        if wants_download:
            sc = cohort or "resolved"
            # Full quarter job for pdf/xlsx; quick view option if user specifically says "current page"
            if fmt == "csv":
                kind = "cleaned_csv"
            elif fmt == "xlsx":
                kind = "cleaned_xlsx_full"
            else:
                kind = "cleaned_pdf_view" if "quick" in ql or "page" in ql else "cleaned_pdf_full"
            actions.append({
                "type": "DOWNLOAD_EXPORT",
                "kind": kind,
                "label": f"Download Cleaned {q_for_export} ({sc}) {paper if fmt=='pdf' else fmt.upper()}",
                "filename": f"FAERS_Cleaned_{q_for_export}_{sc}_{paper}.{fmt}" if fmt == "pdf" else f"FAERS_Cleaned_{q_for_export}_{sc}.{fmt}",
                "params": {"quarter": q_for_export, "scope": sc, "paper": paper, "fmt": fmt},
                "previewable": fmt == "pdf",
            })
    elif any(k in ql for k in ("report builder", "executive report", "summary report", "5 year report", "5-year report", "statistical report")) or (wants_download and "report" in ql):
        if wants_nav:
            actions.append({"type": "NAVIGATE", "path": "/reports", "label": "Open Tab 7 · Report Builder"})
        if wants_download:
            q_rep = "" if quarter == "ALL" else quarter
            ag_rep = "" if cohort in (None, "ALL") else cohort
            actions.append({
                "type": "DOWNLOAD_EXPORT",
                "kind": "report_pdf",
                "label": f"Download Executive ADR Report PDF ({q_rep or 'ALL'}, {ag_rep or 'All Cohorts'})",
                "filename": f"FAERS_Pediatric_Report_{q_rep or 'ALL'}_{ag_rep or 'all'}.pdf",
                "params": {"quarter": q_rep, "age_group": ag_rep},
                "previewable": True,
            })
    elif "signal" in ql or "prr" in ql or "ror" in ql or "ebgm" in ql:
        if wants_nav:
            actions.append({"type": "NAVIGATE", "path": "/signals", "label": "Open Tab 4 · Signal Detection"})
        if wants_download and fmt == "csv":
            actions.append({
                "type": "DOWNLOAD_EXPORT",
                "kind": "signals_csv",
                "label": f"Export Signal Detection CSV ({quarter})",
                "filename": f"signal_detection_{quarter}.csv",
                "params": {"quarter": quarter, "age_group": cohort or ""},
                "previewable": False,
            })
    elif wants_nav:
        route_map = [
            (("upload", "ingest"), "/upload", "Open Tab 1 · Upload Hub"),
            (("demographic", "pyramid", "country"), "/demographics", "Open Tab 2 · Demographics"),
            (("adr", "reaction", "heatmap"), "/adr-analysis", "Open Tab 3 · ADR Analysis"),
            (("gnn network", "graph view", "webgl", "sigma"), "/gnn", "Open Tab 5 · GNN Network"),
            (("outcome", "severity", "death"), "/outcomes", "Open Tab 6 · Outcomes"),
        ]
        for keys, path, label in route_map:
            if any(k in ql for k in keys):
                actions.append({"type": "NAVIGATE", "path": path, "label": label})
                break

    if quarter != "ALL" and not quarter.endswith("_ALL") and loaded_q_set and quarter not in loaded_q_set and wants_download:
        # Warn clearly downstream via metadata if user asked for an unloaded future quarter
        actions = [a for a in actions if a["type"] != "DOWNLOAD_EXPORT"]

    return actions


def _deterministic_synthesis(
    query: str,
    inventory: dict[str, Any],
    patient_audit: dict[str, Any] | None,
    quarter_data: dict[str, Any] | None,
    sig_gnn_data: dict[str, Any] | None,
    kb_hits: list[dict[str, Any]],
    pdf_hits: list[dict[str, Any]],
    pdf_meta: dict[str, Any] | None,
    actions: list[dict[str, Any]],
    current_route: str,
    images: list[dict[str, Any]] | None = None,
) -> str:
    """Pure verified grounded synthesizer when Groq/Gemini keys are unset or rate-limited ($0 fallback)."""
    parts: list[str] = []

    if patient_audit:
        r27 = patient_audit["record_27_cols"]
        parts.append(
            f"**Patient Record Found (`primaryid={patient_audit['matched_primaryid']}`, `caseid={patient_audit['matched_caseid']}`)**\n"
            f"- **Quarter / Status:** `{r27.get('source_quarter')}` | `ver={r27.get('caseversion')}` (`{r27.get('i_f_code')}`) | `is_superseded={r27.get('is_superseded')}`\n"
            f"- **Patient Cohort:** `age_group={r27.get('age_group')}` (`age_raw={r27.get('age_raw')} {r27.get('age_cod')}` -> `age_years={r27.get('age_years')}`, `imputed={r27.get('is_age_imputed')}`, `sex={r27.get('sex')}`, `wt={r27.get('weight_kg')} kg`)\n"
            f"- **Primary Suspect Drugs:** {r27.get('cleaned_ps_drugs') or r27.get('raw_ps_drugs') or 'None'}\n"
            f"- **MedDRA Reactions:** {r27.get('cleaned_reactions') or 'None'}\n"
            f"- **Outcomes / Indications:** {r27.get('cleaned_outcomes') or 'None'} | INDI: {r27.get('cleaned_indications') or 'NULL'}\n\n"
            "**How PulseTech Cleaned This Record (Steps 1–13):**\n"
            + "\n".join(f"- **{s['step']}:** {s['detail']}" for s in patient_audit["cleaning_lineage_13_steps"])
        )
    elif pdf_hits and pdf_meta:
        parts.append(
            f"**Live PDF Inspection: `{pdf_meta['filename']}`** (`{pdf_meta['total_pages']}` pages | "
            f"Quarters: {', '.join(pdf_meta['detected_quarters']) or 'N/A'} | Cohorts: {', '.join(pdf_meta['detected_cohorts']) or 'N/A'})\n\n"
            + "\n\n".join(f"**Page {h['page']} excerpt:** {h['text'][:700]}..." for h in pdf_hits[:2])
        )
    elif images:
        img_lines = []
        for idx_i, im in enumerate(images, 1):
            ocr_s = (im.get("ocr_text") or "").strip()
            img_lines.append(
                f"- **Image {idx_i} (`{im.get('filename')}`, {im.get('width')}x{im.get('height')}):** "
                + (f"`{ocr_s[:500]}`" if ocr_s else "Loaded cleanly (configure `GEMINI_API_KEY` for pixel-level diagram inspection).")
            )
        parts.append("### Attached Image Analysis\n" + "\n".join(img_lines))
    elif sig_gnn_data and (sig_gnn_data.get("signals") or sig_gnn_data.get("top_emerging_hubs")):
        sigs = sig_gnn_data.get("signals", [])
        if sigs:
            lines = [
                f"- **{s['drugname_normalized']} -> {s['pt_term']}** (`{s['age_group']}`): "
                f"`N11={s['n11']}`, `PRR={s['prr']}`, `ROR={s['ror']}`, `IC025={s['ic025']}`, `EB05={s['eb05']}` "
                f"({'Signal' if s['is_signal'] else 'Baseline'})"
                for s in sigs[:5]
            ]
            parts.append(f"**Signal Detection Results (`{sig_gnn_data['quarter_filter_used']}`):**\n" + "\n".join(lines))
        emgs = sig_gnn_data.get("top_emerging_hubs", [])
        if emgs:
            elines = [
                f"- **{e.get('drug_node')}** (`RxCUI:{e.get('rxcui') or '-'}`): `{e.get('emerging_category')}` (`QoQ={e.get('qoq_pct_label', e.get('qoq_pct'))}`, Red Signals={e.get('red_signal_count')})"
                for e in emgs[:4]
            ]
            parts.append("**GNN Drug Hubs & Emerging Surges:**\n" + "\n".join(elines))
    elif quarter_data:
        qs = quarter_data["quarter_summary"]
        parts.append(
            f"**PulseTech PostgreSQL Live Summary (`{qs.get('quarter')}`):**\n"
            f"- **Active Clean Patients:** `{qs.get('total_active', 0):,}` (`{qs.get('resolved_pediatric', 0):,}` resolved pediatric: "
            f"NEONATE `{qs.get('neonate', 0):,}`, INFANT `{qs.get('infant', 0):,}`, CHILD `{qs.get('child', 0):,}`, ADOLESCENT `{qs.get('adolescent', 0):,}`; "
            f"UNK retained `{qs.get('unk_age', 0):,}`; Superseded out `{qs.get('superseded_removed', 0):,}`)\n"
            + "- **Top Suspect Drugs (PS):** "
            + (", ".join(f"{d['drug']} ({d['reports']:,})" for d in quarter_data.get("top_suspect_drugs", [])) or "N/A")
            + "\n- **Top Reactions:** "
            + (", ".join(f"{a['adr']} ({a['reports']:,})" for a in quarter_data.get("top_adverse_reactions", [])) or "N/A")
        )
    elif "explain" in query.lower() and current_route in ROUTE_GUIDE and not any(w in query.lower() for w in ("system", "pulsetech", "overview", "project")):
        rg = ROUTE_GUIDE[current_route]
        parts.append(
            f"### {rg['tab']} (`{current_route}`)\n"
            f"{rg['summary']}\n\n"
            f"- **Loaded Quarters:** `{inventory['quarters_loaded_count']}` (`{inventory['quarter_range']}`)\n"
            f"- **Active Patients:** `{inventory['total_active_patients']:,}`\n"
            f"- **Flagged Signals:** `{inventory['pooled_flagged_signals']:,}`"
        )
    elif any(w in query.lower() for w in ("what is this system", "about this system", "system about", "about pulsetech", "overview", "how does pulsetech work", "what is pulsetech")) or query.lower().strip() in ("hi", "hello", "hey", "help"):
        parts.append(
            "### PulseTech (ANC-031) — Pediatric Pharmacovigilance & GNN Platform\n"
            "PulseTech is an end-to-end **pediatric drug safety platform** built at **MIT Vishwaprayag University** "
            "*(Co-Leads: Atherv Deepak Telkar & Amey Deepak Telkar; Guides: Prof. Darshan Ruikar & Prof. Preethi Baligar; Indian Copyright Reg. SW-2026024546)*.\n\n"
            "### Live Dataset Corpus (`PostgreSQL`)\n"
            f"- **Quarters Loaded:** `{inventory['quarters_loaded_count']}` (`{inventory['quarter_range']}` — auto-updates for `2026+` uploads)\n"
            f"- **Active Clean Patients:** `{inventory['total_active_patients']:,}` (`{inventory['total_superseded_removed']:,}` duplicate/superseded versions removed)\n"
            f"- **Flagged Safety Signals:** `{inventory['pooled_flagged_signals']:,}` statistical signals across ICH E11 pediatric bands (`NEONATE`, `INFANT`, `CHILD`, `ADOLESCENT`, `UNK`)\n\n"
            "### Core Pipeline & Capabilities\n"
            "- **7 Raw FDA FAERS Files -> 6-Rule Validator:** Verifies `$` delimiters, schemas (`DEMO`, `DRUG`, `REAC`, `OUTC`, `INDI`, `THER`, `RPSR`), keys & linkage.\n"
            "- **13-Step Cleaning & RxNorm Standardization:** Deduplicates `caseversion`, converts 6 age units & weights (`kg`), retains `UNK` denominators, and maps drugs cleanly via NLM RxNorm + RapidFuzz (`>=85%`).\n"
            "- **4-Gate Signal Engine & HANConv GNN:** Evaluates `PRR`, `ROR`, `IC025`, and DuMouchel `EB05`, plus `PediatricADRHAN` GNN to predict unobserved (`n11=0`) links & QoQ emerging drug surges.\n"
            "- **9 Interactive Tabs & Zero-Loss PDFs:** Export executive PDFs, 27-column A3/A4 Cleaned Datasets PDFs (`~0.3s`), and GNN A3 PDFs — or ask me to open any tab, inspect a `caseid`, or download a report."
        )
    elif kb_hits:
        formatted_blocks = []
        for h in kb_hits[:2]:
            formatted_blocks.append(f"### {h['title']}\n*Source: {h['source']}*\n{h['text']}")
        parts.append("\n\n".join(formatted_blocks))
    else:
        parts.append(
            f"**PulseTech Corpus Overview (`{inventory['quarter_range']}`):**\n"
            f"- `{inventory['quarters_loaded_count']}` loaded quarters · `{inventory['total_active_patients']:,}` active patients · "
            f"`{inventory['total_superseded_removed']:,}` superseded deduplicated · `{inventory['pooled_flagged_signals']:,}` signals.\n"
            f"Ask me about any patient `caseid`/`primaryid`, quarter statistics (`2021Q1–2025Q4+`), 13 cleaning steps, or say **\"Download 2021Q1 Child Cleaned PDF\"**."
        )

    if actions:
        act_desc = ", ".join(str(a.get("label") or a.get("type") or "") for a in actions)
        parts.append(f"**Copilot Actions Dispatched:** {act_desc}")

    return "\n\n".join(parts)


class PulseTechCopilotAgent:
    """Coordinates Strict Scope Guardrail, PostgreSQL Tools, BM25 RAG, Groq/Gemini, and UI Actions."""

    async def answer(
        self,
        db: Session,
        message: str,
        current_route: str = "/upload",
        selected_year: str = "ALL",
        selected_quarter: str = "ALL",
        pdf_context_id: Optional[str] = None,
        history: Optional[list[dict[str, str]]] = None,
        images: Optional[list[dict[str, Any]]] = None,
    ) -> dict[str, Any]:
        kb = get_knowledge_base()
        pdf_meta = kb.get_session_pdf(pdf_context_id) if pdf_context_id else None
        has_images = bool(images)

        if not _is_in_scope(message, has_pdf_ctx=bool(pdf_meta), has_images=has_images):
            return {
                "answer": (
                    "I am the **PulseTech Pediatric Pharmacovigilance Copilot**. I only answer questions strictly grounded in your "
                    "PulseTech system—such as loaded FDA FAERS quarters (`2021Q1–2025Q4` & upcoming uploads), specific patient `caseid` / `primaryid` "
                    "records and how they were cleaned, PRR/ROR/IC025/EBGM signals, `PediatricADRHAN` GNN insights, dashboard navigation, and PDF/Excel/CSV exports."
                ),
                "provider_used": "scope-guardrail",
                "sources": ["PulseTech Guardrail"],
                "actions": [],
                "patient_audit": None,
                "suggested_prompts": [
                    "Explain this current page",
                    "Tell me how caseid 13158340 was cleaned",
                    "Download 2021Q1 CHILD Cleaned A3 PDF",
                    "Show Dupixent signals across all quarters",
                ],
            }

        combined_scan_text = message
        if images:
            combined_scan_text += " " + " ".join(im.get("ocr_text", "") for im in images)

        inventory = get_system_inventory(db)
        fallback_q = selected_quarter if selected_quarter not in ("ALL", "", None) else (
            f"{selected_year}_ALL" if selected_year.isdigit() else "ALL"
        )
        quarter = _extract_quarter(combined_scan_text, fallback_q)
        cohort = _extract_cohort(combined_scan_text)

        # Extract candidate patient numeric IDs from typed prompt OR OCR text inside attached images
        num_tokens = [int(x) for x in re.findall(r"\b\d{5,11}\b", combined_scan_text) if not (2000 <= int(x) <= 2039)]
        patient_audit: dict[str, Any] | None = None
        for nid in num_tokens[:4]:
            patient_audit = lookup_patient_lineage(db, nid)
            if patient_audit:
                break

        # Detect sample/list record query inside Cleaned Datasets
        ql = message.lower()
        sample_rows = None
        drug_or_term = None
        for known in ("dupixent", "zantac", "humira", "oxycontin", "oxycodone", "xolair", "genotropin", "risperdal", "montelukast", "cyclophosphamide", "urticaria", "dermatitis", "death", "asthma"):
            if known in ql:
                drug_or_term = known
                break

        if not patient_audit and any(w in ql for w in ("sample", "show patient", "list patient", "records for")) and quarter != "ALL" and not quarter.endswith("_ALL"):
            sample_rows = search_patient_records(db, quarter=quarter, scope=cohort or "resolved", search=drug_or_term)

        # Quarter summary (skip heavy summary query when user only asks about a specific patient ID)
        quarter_data: dict[str, Any] | None = None
        loaded_q_set = {q["quarter"] for q in inventory.get("quarters", [])}
        wants_overview = any(w in ql for w in ("quarter", "summary", "count", "how many", "overview", "top drug", "top adr", "all year", "5 year"))
        if not patient_audit and (wants_overview or quarter in loaded_q_set or quarter.endswith("_ALL")):
            try:
                quarter_data = query_quarter_overview(db, quarter=quarter)
            except ValueError:
                quarter_data = None

        # Signals / GNN data
        sig_gnn_data: dict[str, Any] | None = None
        if drug_or_term or any(w in ql for w in ("signal", "prr", "ror", "ic025", "ebgm", "eb05", "gnn", "hanconv", "emerging", "surge", "auc", "novel")):
            sig_gnn_data = query_signals_and_gnn(db, term=drug_or_term, quarter=quarter, age_group=cohort)

        # 7-table live Raw vs Cleaned PostgreSQL stats when asking about raw files / 7 tables / Tab 8 vs Tab 10
        raw_clean_bundle: list[str] = []
        scan_l = combined_scan_text.lower()
        wants_7table = (
            current_route == "/raw-files"
            or any(
                w in scan_l
                for w in (
                    "raw", "7 file", "7 table", "outc", "indi", "ther", "rpsr",
                    "clean count", "cleaned count", "all 7", "46.9m", "46,906,237",
                    "201,725", "201725", "tab 8", "tab 10", "cleaned datasets",
                )
            )
        )
        if wants_7table:
            scopes_to_load = ["ALL"] if quarter == "ALL" else [quarter, "ALL"]
            for sc_key in scopes_to_load:
                try:
                    rs = get_raw_quarter_summary(sc_key)
                    lines = [
                        f"Scope={rs['quarter']} ({rs['quarter_count']}Q): "
                        f"TotalRaw={rs['total_raw_rows']:,}, CleanActive={rs['total_clean_active_rows']:,}, "
                        f"Superseded={rs['total_clean_superseded_rows']:,}, TotalInPG={rs['total_clean_active_rows'] + rs['total_clean_superseded_rows']:,}"
                    ]
                    for ti in rs.get("tables", []):
                        pgc = ti.get("pg_clean") or {}
                        lines.append(
                            f"  - {ti['table']} ({ti['filename']}): Raw={ti['raw_rows']:,} ({ti['col_count']}c) | "
                            f"CleanActive={pgc.get('clean_active_rows', 0):,} ({pgc.get('pg_col_count', 0)}c PG) | "
                            f"Superseded={pgc.get('superseded_rows', 0):,} | TotalInPG={pgc.get('total_in_pg', 0):,}"
                        )
                    raw_clean_bundle.append("\n".join(lines))
                except Exception:
                    pass

        # BM25 RAG Docs + Active Uploaded PDF Pages
        has_rich_inputs = bool(images or (pdf_context_id and pdf_meta) or patient_audit)
        kb_hits = kb.search_kb(
            f"{message} {ROUTE_GUIDE.get(current_route, {}).get('tab', '')}",
            top_k=2 if has_rich_inputs else 3,
        )
        pdf_hits = kb.search_session_pdf(pdf_context_id, message, top_k=2 if images else 3) if (pdf_context_id and pdf_meta) else []

        # If PDF had an ID mentioned on retrieved page and no explicit ID typed, offer lookup too
        actions = _plan_actions(message, quarter, cohort, inventory)

        # Build verified structured grounding bundle
        ctx_sections: list[str] = []
        sources: list[str] = []

        if current_route in ROUTE_GUIDE:
            rg = ROUTE_GUIDE[current_route]
            ctx_sections.append(f"[ACTIVE DASHBOARD TAB] {rg['tab']} ({current_route}): {rg['summary']} Selected Year={selected_year}, Selected Quarter={selected_quarter}.")

        ctx_sections.append(
            f"[LIVE DATABASE INVENTORY] {inventory['quarters_loaded_count']} quarters loaded ({inventory['quarter_range']}): "
            f"{', '.join(q['quarter'] for q in inventory['quarters'])}. "
            f"Total Active Patients={inventory['total_active_patients']:,}, Superseded Pruned={inventory['total_superseded_removed']:,}, "
            f"Pooled Signals={inventory['pooled_flagged_signals']:,}. GNN Checkpoints={json.dumps(inventory['gnn_checkpoints'])}."
        )
        sources.append("PostgreSQL Live")

        if patient_audit:
            ctx_sections.append("[EXACT PATIENT 27-COL RECORD & 13-STEP CLEANING LINEAGE]\n" + json.dumps(patient_audit, indent=1, default=str)[:4200])
            sources.append(f"Patient caseid:{patient_audit['matched_caseid']}")

        if sample_rows and sample_rows.get("rows"):
            ctx_sections.append("[MATCHING CLEANED DATASET ROWS]\n" + json.dumps(sample_rows["rows"][:3], default=str)[:2200])
            sources.append(f"Cleaned Rows ({quarter})")

        if quarter_data:
            ctx_sections.append("[QUARTER POSTGRESQL STATS & TOP DRUGS/ADRS]\n" + json.dumps(quarter_data, default=str)[:1800])
            sources.append(f"Quarter {quarter}")

        if raw_clean_bundle:
            ctx_sections.append(
                "[LIVE 7-TABLE RAW VS CLEANED POSTGRESQL BREAKDOWN (EXACT DB COUNTS)]\n"
                "Architecture Fact: Tab 8 (/cleaned-datasets) anchors on 1 row per unique patient primaryid (DEMO active count) "
                "and folds all 1-to-many rows from DRUG/REAC/OUTC/INDI/THER/RPSR horizontally into each patient row via GROUP BY primaryid + STRING_AGG/MIN/MAX (27 cols). "
                "Tab 10 (/raw-files) shows all 7 separate FDA files (named e.g. DEMO21Q1.txt..RPSR21Q1.txt) and each table's independent Raw vs Clean Active count.\n"
                + "\n---\n".join(raw_clean_bundle)[:2800]
            )
            sources.append("7-Table Raw vs Clean PG")

        if sig_gnn_data and (sig_gnn_data.get("signals") or sig_gnn_data.get("top_emerging_hubs")):
            ctx_sections.append("[SIGNAL CACHE & GNN EMERGING DATA]\n" + json.dumps(sig_gnn_data, default=str)[:2000])
            sources.append("Signals & GNN Cache")

        if pdf_hits and pdf_meta:
            ctx_sections.append(f"[ATTACHED/LIVE PDF: {pdf_meta['filename']} ({pdf_meta['total_pages']} pages)]\n" + json.dumps(pdf_hits, default=str)[:1600])
            sources.append(f"PDF: {pdf_meta['filename']}")

        if images:
            per_img_budget = max(450, 2600 // len(images))
            img_ctx_blocks = []
            for idx_i, im in enumerate(images, 1):
                ocr_txt = (im.get("ocr_text") or "").strip()
                img_ctx_blocks.append(
                    f"Image {idx_i}: {im.get('filename')} ({im.get('width')}x{im.get('height')})"
                    + (f"\nVisible OCR Text:\n{ocr_txt[:per_img_budget]}" if ocr_txt else "\n(No OCR text detected)")
                )
            ctx_sections.append(f"[ATTACHED IMAGES ({len(images)})]\n" + "\n---\n".join(img_ctx_blocks))
            sources.append(f"{len(images)} Image{'s' if len(images) > 1 else ''} (OCR/Vision)")

        if kb_hits:
            kb_per = 850 if has_rich_inputs else 1400
            ctx_sections.append("[PULSETECH SYSTEM DOCS]\n" + "\n".join(f"- {h['title']}: {str(h['text'])[:kb_per]}" for h in kb_hits))
            sources.append("System Docs RAG")

        if actions:
            ctx_sections.append("[FRONTEND ACTIONS SCHEDULED TO EXECUTE]\n" + json.dumps(actions))
            sources.append("UI Action Agent")

        context_blob = "\n\n".join(ctx_sections)
        if len(context_blob) > 9500:
            context_blob = context_blob[:9500] + "\n...[context trimmed to stay within free-tier token budget]"
        llm_reply, provider_used = await generate_grounded_reply(message, context_blob, history, images=images)

        if not llm_reply:
            llm_reply = _deterministic_synthesis(
                message, inventory, patient_audit, quarter_data, sig_gnn_data,
                kb_hits, pdf_hits, pdf_meta, actions, current_route, images=images,
            )

        suggestions = [
            "Explain this current page",
            "How was caseid 13158340 cleaned across steps 1-13?" if not patient_audit else f"Download {patient_audit['record_27_cols'].get('source_quarter', '2021Q1')} {patient_audit['record_27_cols'].get('age_group', 'CHILD')} Cleaned PDF",
            "Download 2021Q1 CHILD Cleaned A3 PDF",
            "Show top GNN Emerging Drugs in 2021Q2 CHILD",
        ]

        return {
            "answer": llm_reply,
            "provider_used": provider_used,
            "sources": list(dict.fromkeys(sources)),
            "actions": actions,
            "patient_audit": patient_audit,
            "quarter_resolved": quarter,
            "suggested_prompts": suggestions,
        }


_AGENT_SINGLETON: PulseTechCopilotAgent | None = None
_AGENT_GUARD = threading.Lock()


def get_copilot_agent() -> PulseTechCopilotAgent:
    global _AGENT_SINGLETON
    if _AGENT_SINGLETON is None:
        with _AGENT_GUARD:
            if _AGENT_SINGLETON is None:
                _AGENT_SINGLETON = PulseTechCopilotAgent()
    return _AGENT_SINGLETON
