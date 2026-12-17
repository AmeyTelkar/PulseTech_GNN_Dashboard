"""
PulseTech Domain Knowledge Base, BM25 Document Retriever, and Live PDF Parser.
All cached index files reside strictly inside backend/rag_store/ on the project drive (E:)
with zero external cache writes and minimal memory footprint (<15 MB) for cloud deployment.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import threading
import uuid
from collections import Counter, OrderedDict
from pathlib import Path
from typing import Any

logger = logging.getLogger("pulsetech.rag.kb")

BASE_BACKEND_DIR = Path(__file__).resolve().parents[2]
RAG_STORE_DIR = BASE_BACKEND_DIR / "rag_store"
RAG_STORE_DIR.mkdir(parents=True, exist_ok=True)
KB_INDEX_FILE = RAG_STORE_DIR / "kb_index.json"

TOKEN_RE = re.compile(r"[a-z0-9_]+")
STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "were", "in", "on", "at", "for", "to", "of",
    "and", "or", "with", "this", "that", "how", "what", "why", "can", "you", "me", "my",
    "please", "tell", "about", "from", "all", "our", "does", "do", "it", "be", "by", "as",
}

# Verified canonical PulseTech system knowledge chunks
CORE_DOC_CHUNKS: list[dict[str, str]] = [
    {
        "id": "sys_overview",
        "title": "PulseTech System Overview & Provenance",
        "source": "System Architecture",
        "text": (
            "PulseTech (Team ANC-031, MIT Vishwaprayag University; Co-Leads Atherv Deepak Telkar & Amey Deepak Telkar; "
            "Guides Prof. Darshan Ruikar & Prof. Preethi Baligar; Indian Copyright Reg. SW-2026024546 / SW-26162/2026-CO) "
            "is an end-to-end pediatric pharmacovigilance platform analyzing FDA FAERS quarterly data (2021Q1-2025Q4 and any newly uploaded 2026+ quarters). "
            "It integrates a 6-rule schema validator, 13-step pediatric ETL pipeline, PostgreSQL 16 (13 tables), 4-metric disproportionality signals, "
            "and the PediatricADRHAN PyTorch Geometric Heterogeneous Graph Attention Network."
        ),
    },
    {
        "id": "raw_7_files",
        "title": "Raw 7 FDA FAERS Files & Relational Schema Mapping",
        "source": "Pipeline Ingestion",
        "text": (
            "Each FAERS quarterly release consists of 7 separate dollar-delimited ($) ASCII text tables linked by primaryid and caseid: "
            "1) DEMO (25 raw cols -> 21 DB cols, drops 9 sparse fields), "
            "2) DRUG (20 raw cols -> 17 DB cols, drops 8 sparse fields), "
            "3) REAC (4 raw cols -> 7 DB cols, drops 1 sparse field), "
            "4) OUTC (3 raw cols -> 6 DB cols: outcomes with severity scores 7 to 1), "
            "5) INDI (4 raw cols -> 7 DB cols: prescribing clinical indications), "
            "6) THER (7 raw cols -> 11 DB cols: therapy start_dt, end_dt, duration_days), "
            "7) RPSR (3 raw cols -> 6 DB cols: reporter source codes HP, MD, CN, CSM). "
            "Across 66 raw FAERS fields, 18 sparse >90% null fields are dropped and 48 kept fields expand cleanly with normalized metadata into 75 relational columns across 7 core tables, plus 6 system/signal/GNN/cache tables (13 PostgreSQL tables total)."
        ),
    },
    {
        "id": "validator_6_rules",
        "title": "Strict 6-Rule FDA Schema Validator",
        "source": "pipeline/validator.py",
        "text": (
            "Before ETL runs, PulseTech executes 6 mandatory validation rules in parallel using PyArrow and ThreadPoolExecutor: "
            "Rule 1 verifies authentic dollar ($) delimiter integrity; "
            "Rule 2 detects exact FAERS table signatures (DEMO, DRUG, REAC, OUTC, INDI, THER, RPSR) and rejects non-FDA files; "
            "Rule 3 blocks duplicate file types (e.g. two copies of DEMO renamed); "
            "Rule 4 rejects empty or corrupted files; "
            "Rule 5 enforces numeric primaryid and caseid identifiers; "
            "Rule 6 validates FDA domain codes (age_cod, sex, role_cod, outc_cod) and primaryid linkage to DEMO."
        ),
    },
    {
        "id": "cleaning_steps_1_to_6",
        "title": "13-Step Cleaning Pipeline: Steps 1 to 6 (Deduplication, Age Units, ICH E11, Weight, Pediatric Filter)",
        "source": "pipeline/orchestrator.py",
        "text": (
            "Step 1 drops 18 technical columns with >90% null values (e.g. auth_num, lit_ref, mfr_num). "
            "Step 2 deduplicates records per caseid keeping max(caseversion) with 4-level fallback tie-breaking (i_f_code 'F' > 'I', latest fda_dt, max primaryid). "
            "Step 3 converts 6 FDA age units (DY days, WK weeks, MON months, YR years, DEC decades, HR hours) to continuous decimal age_years. "
            "Step 4 classifies pediatric cohorts per ICH E11(R1): NEONATE (<0.0767 yr / <28 days), INFANT (28d-2y), CHILD (2-12y), ADOLESCENT (12-18y); sets is_age_imputed=True when numeric age is blank but age_grp gives midpoint fallback (e.g. CHILD=7.0, ADOLESCENT=14.5, INFANT=0.5, NEONATE=0.04). "
            "Step 5 normalizes body weight into weight_kg (converting LBS, OZ, G, MG -> KG). "
            "Step 6 filters out adult reports (age_years >= 18) while intentionally retaining age=NULL/'UNK' rows in population denominators so removing missing-age rows (>80% of raw data) does not destroy signal sensitivity."
        ),
    },
    {
        "id": "cleaning_steps_7_to_13",
        "title": "13-Step Cleaning Pipeline: Steps 7 to 13 (Dates, Cascades, RxNorm, Severity Score, Approval Gate)",
        "source": "pipeline/orchestrator.py & drug_normalizer.py",
        "text": (
            "Step 7 parses partial FAERS dates (YYYYMM, YYYY) using safe first-of-month/year ISO-8601 imputation with partial flags. "
            "Step 8 cascades active DEMO primaryids across all 6 child tables (DRUG, REAC, OUTC, INDI, THER, RPSR) removing adult orphan rows. "
            "Step 9 removes unvalidated drug records (val_vbm='2') and role_cod='DN' (Drug Not Administered). "
            "Step 10 cleans messy drug names and maps them via NLM RxNorm REST API (with RapidFuzz >=85% token_sort_ratio fallback) to canonical drugname_normalized and official rxcui while preserving brand-level concepts when distinct, and standardizes administration routes. "
            "Step 11 assigns outcome severity_score: DE (Death)=7, LT (Life-Threatening)=6, HO (Hospitalization)=5, DS (Disability)=4, CA (Congenital Anomaly)=3, RI (Required Intervention)=2, OT (Other)=1. "
            "Step 12 nullifies placeholder indication strings like 'UNKNOWN INDICATION' cleanly. "
            "Step 13 passes Human Quality Review Approval Gate (POST /api/upload/approve/{task_id}), tags source_quarter, deduplicates across quarters marking older versions is_superseded=TRUE, and commits to PostgreSQL."
        ),
    },
    {
        "id": "signal_4gate",
        "title": "4-Metric Disproportionality Signal Detection Engine",
        "source": "analytics/signal_engine.py",
        "text": (
            "PulseTech builds vectorized 2x2 contingency tables per ICH E11 pediatric band using Primary Suspect (role_cod='PS') drugs with N11 >= 3 co-occurrences and evaluates 4 independent pharmacovigilance metrics: "
            "1) PRR (Proportional Reporting Ratio): Signal when PRR >= 2.0, Yates chi-squared >= 4.0, N11 >= 3; "
            "2) ROR (Reporting Odds Ratio): Signal when ROR >= 2.0 and lower 95% CI > 1.0; "
            "3) BCPNN IC (WHO-UMC Information Component): Signal when conservative lower bound IC025 > 0.0; "
            "4) DuMouchel MGPS EBGM (Empirical Bayes Geometric Mean): Signal when 5th percentile lower bound EB05 >= 2.0. "
            "Results are cached in signal_cache by quarter_filter (single quarter, year_ALL, or pooled ALL)."
        ),
    },
    {
        "id": "gnn_model",
        "title": "PediatricADRHAN Heterogeneous Graph Attention Network (GNN)",
        "source": "gnn/model.py & gnn/graph_builder.py",
        "text": (
            "PediatricADRHAN builds a PyTorch Geometric HeteroData tripartite graph with Drug nodes (normalized drug + RxCUI + PS/SS/C/I role counts), Reaction (MedDRA pt_term) nodes, and ICH E11 Cohort context, weighted by ln(1 + n11). "
            "It passes embeddings through 2 HANConv layers (4 attention heads + ELU activation + dropout 0.3) and scores unobserved Drug-ADR links (n11 = 0) using a Dot-Product link decoder trained with RandomLinkSplit (80/10/10), Adam optimizer, and BCEWithLogitsLoss. "
            "Tab 9 (GNN Cleaned Records) pairs Red Signal Edges vs Indigo Normal Edges, role counts (PS/SS/C/I), QoQ emerging drug detection (NEW Drug in Quarter vs Fast-Rising Surge >= +50% QoQ vs Established Hub), live HANConv scoring, and A3 Landscape PDF/XLSX/CSV export."
        ),
    },
    {
        "id": "dashboard_tabs_and_pdfs",
        "title": "Dashboard 10 Tabs, 0.3s Speedup & PDF Reports",
        "source": "Dashboard UI & Exporters",
        "text": (
            "- **Tab 1 Upload Hub** (`/upload`): Upload 7 FAERS ASCII files, run 6-rule validator & 13-step cleaning\n"
            "- **Tab 2 Demographics** (`/demographics`) & **Tab 3 ADR Analysis** (`/adr-analysis`): ICH E11 cohorts, MedDRA rankings & heatmap\n"
            "- **Tab 4 Signal Detection** (`/signals`): PRR, ROR, IC025, EBGM disproportionality table & CSV export\n"
            "- **Tab 5 GNN Network** (`/gnn`): Interactive Sigma.js WebGL `PediatricADRHAN` Drug–ADR graph\n"
            "- **Tab 6 Outcomes** (`/outcomes`) & **Tab 7 Report Builder** (`/reports`): Severity DE=7..OT=1 & 225-page executive PDFs\n"
            "- **Tab 8 Cleaned Datasets** (`/cleaned-datasets`): 2-phase keyset pagination (`~0.3s` vs `17.5s` in pgAdmin) with 27-col A3/A4 PDF, 9-sheet Excel, and UTF-8 CSV\n"
            "- **Tab 9 GNN Cleaned Records** (`/gnn-cleaned-records`): Red vs Indigo edges, PS/SS/C/I roles, `+50%` QoQ surges, and GNN A3 PDF export\n"
            "- **Tab 10 Raw Files** (`/raw-files`): Original uncleaned `$`-delimited FAERS ASCII `.txt` browser across all 7 tables (25 DEMO, 20 DRUG, 4 REAC, 3 OUTC, 4 INDI, 7 THER, 3 RPSR columns — 0 reduced columns) with inline A3 PDF view and A3 PDF export for Raw vs Cleaned comparison"
        ),
    },
]


def _tokenize(text: str) -> list[str]:
    return [t for t in TOKEN_RE.findall((text or "").lower()) if len(t) > 1 and t not in STOPWORDS]


def extract_pdf_chunks(pdf_bytes: bytes, filename: str, doc_id: str | None = None) -> dict[str, Any]:
    """Parse an uploaded or generated PDF with PyMuPDF cleanly and index every page + patient IDs."""
    try:
        import fitz  # PyMuPDF
    except ImportError as exc:
        raise RuntimeError("PyMuPDF (fitz) is required for PDF inspection.") from exc

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    pages_data: list[dict[str, Any]] = []
    all_pids: set[int] = set()
    detected_quarters: set[str] = set()
    detected_cohorts: set[str] = set()

    max_pages = min(len(doc), 150)  # protect RAM on low-memory deployments
    for idx in range(max_pages):
        txt = (doc[idx].get_text("text") or "").strip()
        if not txt:
            continue
        # Extract genuine 7-11 digit FAERS IDs (non-zero-padded >= 1_000_000), quarter markers, cohort names
        for m in re.findall(r"\b[1-9]\d{6,10}\b", txt):
            try:
                all_pids.add(int(m))
            except ValueError:
                pass
        for qm in re.findall(r"\b20\d{2}Q[1-4]\b", txt.upper()):
            detected_quarters.add(qm)
        for cm in re.findall(r"\b(NEONATE|INFANT|CHILD|ADOLESCENT)\b", txt.upper()):
            detected_cohorts.add(cm)

        # Keep clean lines for chunk retrieval (cap per page cleanly)
        clean_txt = re.sub(r"\s+", " ", txt)
        pages_data.append({
            "page": idx + 1,
            "text": clean_txt[:4500],
            "tokens": Counter(_tokenize(clean_txt)),
        })

    return {
        "doc_id": doc_id or str(uuid.uuid4())[:12],
        "filename": filename,
        "total_pages": len(doc),
        "indexed_pages": len(pages_data),
        "pages": pages_data,
        "detected_ids": sorted(all_pids)[:100],
        "detected_quarters": sorted(detected_quarters),
        "detected_cohorts": sorted(detected_cohorts),
    }


class PulseTechKnowledgeBase:
    """Lightweight BM25 retriever persisted on E: drive + ephemeral uploaded-PDF inspector."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.chunks: list[dict[str, Any]] = []
        self._idf: dict[str, float] = {}
        self._doc_tf: list[Counter[str]] = []
        self._avg_len: float = 1.0
        self._session_pdfs: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._load_or_build()

    def _scan_external_audit_docs(self) -> list[dict[str, str]]:
        """Optionally index small text/cleaning summary PDFs if present locally on E: drive."""
        extra: list[dict[str, str]] = []
        # 1) Quarter cleaning reports (2-page concise PDFs) if located in workspace sibling folder
        candidate_dir = BASE_BACKEND_DIR.parent.parent / "FAERS_Reports_2021_2025" / "Analysis Reports numbersCleaned_Dataset_Reports_2021_2025"
        if candidate_dir.is_dir():
            try:
                import fitz
                for pdf_path in sorted(candidate_dir.glob("FAERS_Cleaning_Report_*.pdf"))[:32]:
                    try:
                        d = fitz.open(str(pdf_path))
                        body = " ".join(
                            re.sub(r"\s+", " ", (d[i].get_text("text") or ""))
                            for i in range(min(2, len(d)))
                        ).strip()
                        if body:
                            q_tag = pdf_path.stem.replace("FAERS_Cleaning_Report_", "")
                            extra.append({
                                "id": f"audit_pdf_{q_tag}",
                                "title": f"Cleaning Audit PDF ({q_tag})",
                                "source": pdf_path.name,
                                "text": body[:5000],
                            })
                    except Exception:
                        continue
            except ImportError:
                pass
        return extra

    def _build_bm25(self) -> None:
        df: Counter[str] = Counter()
        self._doc_tf = []
        lengths = []
        for ch in self.chunks:
            title_toks = _tokenize(ch.get('title', ''))
            body_toks = _tokenize(ch.get('text', ''))
            # Boost title terms 3x so system overview & topical docs rank precisely
            toks = title_toks * 3 + body_toks
            tf = Counter(toks)
            self._doc_tf.append(tf)
            lengths.append(len(toks))
            for term in tf.keys():
                df[term] += 1
        n_docs = max(1, len(self.chunks))
        self._avg_len = (sum(lengths) / n_docs) or 1.0
        self._idf = {
            term: math.log(1.0 + (n_docs - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

    def _load_or_build(self) -> None:
        docs = list(CORE_DOC_CHUNKS) + self._scan_external_audit_docs()
        sig = hashlib.sha256(
            json.dumps([d["id"] + str(len(d["text"])) for d in docs], sort_keys=True).encode()
        ).hexdigest()[:16]

        if KB_INDEX_FILE.exists():
            try:
                cached = json.loads(KB_INDEX_FILE.read_text(encoding="utf-8"))
                if cached.get("sig") == sig and cached.get("chunks"):
                    self.chunks = cached["chunks"]
                    self._build_bm25()
                    logger.info(f"[RAG-KB] Loaded cached E: index ({len(self.chunks)} chunks)")
                    return
            except Exception:
                pass

        self.chunks = docs
        self._build_bm25()
        try:
            KB_INDEX_FILE.write_text(
                json.dumps({"sig": sig, "chunks": self.chunks}, ensure_ascii=False),
                encoding="utf-8",
            )
            logger.info(f"[RAG-KB] Built E: drive index ({len(self.chunks)} chunks) -> {KB_INDEX_FILE}")
        except Exception as exc:
            logger.warning(f"[RAG-KB] Could not write index cache: {exc}")

    def search_kb(self, query: str, top_k: int = 4) -> list[dict[str, Any]]:
        q_toks = _tokenize(query)
        if not q_toks or not self.chunks:
            return self.chunks[:top_k]

        k1, b = 1.5, 0.75
        scored: list[tuple[float, dict[str, Any]]] = []
        for idx, ch in enumerate(self.chunks):
            tf = self._doc_tf[idx]
            dl = sum(tf.values()) or 1
            score = 0.0
            for qt in q_toks:
                if qt not in tf:
                    continue
                idf = self._idf.get(qt, 0.0)
                f = tf[qt]
                score += idf * (f * (k1 + 1.0)) / (f + k1 * (1.0 - b + b * (dl / self._avg_len)))
            if score > 0:
                scored.append((score, ch))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [c for _, c in scored[:top_k]]

    def register_session_pdf(self, parsed: dict[str, Any]) -> None:
        with self._lock:
            did = parsed["doc_id"]
            if did in self._session_pdfs:
                self._session_pdfs.move_to_end(did)
            self._session_pdfs[did] = parsed
            while len(self._session_pdfs) > 10:
                self._session_pdfs.popitem(last=False)

    def get_session_pdf(self, doc_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._session_pdfs.get(doc_id)

    def search_session_pdf(self, doc_id: str, query: str, top_k: int = 3) -> list[dict[str, Any]]:
        pdf = self.get_session_pdf(doc_id)
        if not pdf or not pdf.get("pages"):
            return []
        q_toks = set(_tokenize(query))
        pages = pdf["pages"]
        if not q_toks:
            return [{"page": p["page"], "text": p["text"][:1800]} for p in pages[:top_k]]
        scored = []
        for p in pages:
            tf = p["tokens"]
            hit = sum(tf.get(qt, 0) for qt in q_toks)
            # Exact ID/number match boost
            for num in re.findall(r"\b\d{5,11}\b", query):
                if num in p["text"]:
                    hit += 25
            scored.append((hit, p))
        scored.sort(key=lambda x: x[0], reverse=True)
        out = [{"page": p["page"], "text": p["text"][:1800]} for _, p in scored[:top_k]]
        return out


_KB_SINGLETON: PulseTechKnowledgeBase | None = None
_KB_GUARD = threading.Lock()


def get_knowledge_base() -> PulseTechKnowledgeBase:
    global _KB_SINGLETON
    if _KB_SINGLETON is None:
        with _KB_GUARD:
            if _KB_SINGLETON is None:
                _KB_SINGLETON = PulseTechKnowledgeBase()
    return _KB_SINGLETON
