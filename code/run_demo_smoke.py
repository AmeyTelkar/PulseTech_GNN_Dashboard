#!/usr/bin/env python3
"""
End-to-end PulseTech stack smoke test (MIT License).

Exercises schema initialization, authentication, Step 0-13 FAERS ingestion
on the synthetic 2025Q1 7-file fixture (sample_data/FAERS_SYNTHETIC_DEMO_2025Q1/),
four-metric disproportionality signal detection, demographics/reactions/outcomes/
reports/PDF export endpoints, and PediatricADRHAN (HANConv) GNN training, graph
serialization, and novel-link prediction.

Usage (in-process ASGI client against a fresh PostgreSQL database):
    set DATABASE_URL_SYNC=postgresql+psycopg2://USER:PASS@localhost:5432/pulsetech_smoke
    python code/run_demo_smoke.py

Usage (against a running Docker Compose deployment at http://localhost:8000):
    python code/run_demo_smoke.py --base-url http://localhost:8000 --username analyst --password change_this_password
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
DEFAULT_SAMPLE_DIR = REPO_ROOT / "sample_data" / "FAERS_SYNTHETIC_DEMO_2025Q1"


def _configure_env(args: argparse.Namespace) -> None:
    if args.database_url:
        os.environ["DATABASE_URL_SYNC"] = args.database_url
        os.environ["DATABASE_URL"] = (
            args.database_url
            .replace("+psycopg2", "+asyncpg")
            .replace("postgresql://", "postgresql+asyncpg://")
        )
    elif os.environ.get("DATABASE_URL_SYNC") and not os.environ.get("DATABASE_URL"):
        os.environ["DATABASE_URL"] = (
            os.environ["DATABASE_URL_SYNC"]
            .replace("+psycopg2", "+asyncpg")
            .replace("postgresql://", "postgresql+asyncpg://")
        )
    elif os.environ.get("DATABASE_URL") and not os.environ.get("DATABASE_URL_SYNC"):
        os.environ["DATABASE_URL_SYNC"] = (
            os.environ["DATABASE_URL"]
            .replace("+asyncpg", "+psycopg2")
            .replace("postgresql://", "postgresql+psycopg2://")
        )

    os.environ.setdefault("PULSETECH_ADMIN_USER", args.username)
    os.environ.setdefault("PULSETECH_ADMIN_PASS", args.password)
    os.environ.setdefault("PULSETECH_SECRET_KEY", "pulsetech-smoke-test-ephemeral-key-32b")
    os.environ.setdefault("SKIP_RXNORM", "0" if args.online_rxnorm else "1")
    os.environ.setdefault("PULSETECH_AUDIT_LOG", str(Path(tempfile.gettempdir()) / "pulsetech_smoke_audit.log"))
    os.environ.setdefault("GNN_CHECKPOINT_DIR", str(Path(tempfile.gettempdir()) / "pulsetech_smoke_checkpoints"))


def _run_with_client(client, sample_dir: Path, username: str, password: str, epochs: int) -> None:
    print("[1/7] Checking GET /api/health ...")
    r = client.get("/api/health")
    assert r.status_code == 200, f"health HTTP {r.status_code}: {r.text}"
    health = r.json()
    print("      health:", health)
    assert health.get("status") == "ok", health
    assert health.get("postgresql") == "connected", f"PostgreSQL unreachable: {health}"

    print("[2/7] Logging in via POST /api/auth/login ...")
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, f"login HTTP {r.status_code}: {r.text}"
    token = r.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    print(f"[3/7] Uploading 7 synthetic FAERS files from {sample_dir} ...")
    txt_files = sorted(sample_dir.glob("*.txt"))
    assert len(txt_files) == 7, f"Expected 7 .txt files in {sample_dir}, found {len(txt_files)}"
    opened = []
    try:
        files_payload = []
        for p in txt_files:
            fh = open(p, "rb")
            opened.append(fh)
            files_payload.append(("files", (p.name, fh, "text/plain")))
        r = client.post(
            "/api/upload/ingest",
            data={"quarter": "2025Q1", "year": "2025"},
            files=files_payload,
            headers=headers,
        )
    finally:
        for fh in opened:
            fh.close()
    assert r.status_code == 200, f"ingest HTTP {r.status_code}: {r.text}"
    task_id = r.json()["task_id"]

    preview = None
    for _ in range(120):
        pr = client.get(f"/api/upload/task/{task_id}", headers=headers)
        assert pr.status_code == 200, f"task poll HTTP {pr.status_code}: {pr.text}"
        body = pr.json()
        if body["status"] == "ready":
            preview = body["preview"]
            break
        if body["status"] == "failed":
            raise AssertionError(f"Pipeline failed: {body}")
        time.sleep(0.25)
    assert preview is not None, "Timed out waiting for pipeline preview"
    print(
        f"      preview: raw={preview['demo_raw_rows']}, after_dedup={preview['demo_after_dedup']}, "
        f"pediatric={preview['demo_after_pediatric_filter']}, drug_rows={preview['drug_rows_total']}, "
        f"gnn_pairs_n3={preview['gnn_drug_adr_pairs_n3']}"
    )
    assert preview["demo_raw_rows"] == 66
    assert preview["demo_after_dedup"] == 64
    assert preview["demo_after_pediatric_filter"] == 58
    assert set(preview["file_types_detected"]) == {"DEMO", "DRUG", "REAC", "OUTC", "RPSR", "THER", "INDI"}

    print("[4/7] Approving Step 13 human-in-the-loop quality gate -> PostgreSQL commit ...")
    r = client.post(f"/api/upload/approve/{task_id}", headers=headers)
    assert r.status_code == 200, f"approve HTTP {r.status_code}: {r.text}"
    commit_info = r.json()
    print("      approved:", commit_info)
    assert commit_info.get("status") == "committed"

    print("[5/7] Recomputing & querying disproportionality signals (PRR, ROR, IC, EBGM) ...")
    r = client.post("/api/signals/recompute", params={"quarter": "ALL", "min_n": 3}, headers=headers)
    assert r.status_code == 200, f"recompute HTTP {r.status_code}: {r.text}"
    sig_recompute = r.json()
    print("      recompute:", sig_recompute)
    assert sig_recompute["signals_computed"] > 0

    r = client.get("/api/signals/compute", params={"quarter": "ALL", "min_n": 3, "limit": 500}, headers=headers)
    assert r.status_code == 200, f"signals/compute HTTP {r.status_code}: {r.text}"
    all_pairs = r.json()
    flagged = [row for row in all_pairs if row.get("is_signal")]
    print(f"      signal_cache rows={len(all_pairs)}, flagged={len(flagged)}")
    assert len(all_pairs) >= 15

    print("[6/7] Verifying Demographics, Reactions, Outcomes, Stored-Proc Report & PDF Export ...")
    demo_sum = client.get("/api/demographics/summary", params={"quarter": "ALL"}, headers=headers)
    assert demo_sum.status_code == 200, demo_sum.text
    djson = demo_sum.json()
    assert djson["total_patients"] == 58, djson

    qres = client.get("/api/demographics/quarters", headers=headers)
    assert qres.status_code == 200 and qres.json()["total_quarters"] >= 1, qres.text

    ptres = client.get("/api/reactions/top-pt", params={"quarter": "ALL", "limit": 10}, headers=headers)
    assert ptres.status_code == 200 and len(ptres.json()) > 0, ptres.text

    outcres = client.get("/api/outcomes/distribution", params={"quarter": "ALL"}, headers=headers)
    assert outcres.status_code == 200 and len(outcres.json()) > 0, outcres.text

    repres = client.get("/api/reports/summary", params={"quarter": "ALL"}, headers=headers)
    assert repres.status_code == 200, repres.text
    rep_sum = repres.json().get("summary", {})
    assert rep_sum.get("total_patients") == 58, rep_sum

    pdfres = client.get("/api/reports/export-pdf", params={"quarter": "ALL"}, headers=headers)
    assert pdfres.status_code == 200 and pdfres.content.startswith(b"%PDF-"), "PDF export failed"
    print(f"      report patients={rep_sum['total_patients']}, pdf_bytes={len(pdfres.content)}")

    print(f"[7/7] Training PediatricADRHAN (HANConv) on CHILD band (epochs={epochs}) & scoring novel links ...")
    train_res = client.post(
        "/api/gnn/train/CHILD",
        params={"quarter": "ALL", "epochs": epochs},
        headers=headers,
    )
    assert train_res.status_code == 200, f"gnn train HTTP {train_res.status_code}: {train_res.text}"
    tr = train_res.json()
    print("      train:", tr)
    assert tr.get("status") == "completed", tr
    assert tr.get("n_drugs", 0) > 0 and tr.get("n_adrs", 0) > 0 and tr.get("n_edges", 0) >= 10

    g_res = client.get("/api/gnn/graph-data/CHILD", params={"quarter": "ALL"}, headers=headers)
    assert g_res.status_code == 200, g_res.text
    gjson = g_res.json()
    assert len(gjson.get("nodes", [])) > 0 and len(gjson.get("edges", [])) > 0, gjson

    p_res = client.get("/api/gnn/predictions/CHILD", params={"quarter": "ALL", "top_k": 5}, headers=headers)
    assert p_res.status_code == 200, p_res.text
    pjson = p_res.json()
    assert pjson.get("status") == "ok" and len(pjson.get("predictions", [])) > 0, pjson
    print(
        f"      graph nodes={len(gjson['nodes'])}, edges={len(gjson['edges'])}, "
        f"top prediction={pjson['predictions'][0]}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="PulseTech end-to-end smoke verification")
    parser.add_argument("--base-url", default="", help="Optional running API base URL (e.g. http://localhost:8000)")
    parser.add_argument("--database-url", default="", help="PostgreSQL sync URL (postgresql+psycopg2://...)")
    parser.add_argument("--sample-dir", default=str(DEFAULT_SAMPLE_DIR), help="Directory of 7 FAERS ASCII .txt files")
    parser.add_argument("--username", default=os.environ.get("PULSETECH_ADMIN_USER", "analyst"))
    parser.add_argument("--password", default=os.environ.get("PULSETECH_ADMIN_PASS", "change_this_password"))
    parser.add_argument("--epochs", type=int, default=20)
    parser.add_argument("--online-rxnorm", action="store_true", help="Enable live NLM RxNav lookups instead of SKIP_RXNORM=1")
    args = parser.parse_args()

    sample_dir = Path(args.sample_dir).resolve()
    if not sample_dir.is_dir():
        print(f"ERROR: sample directory not found: {sample_dir}", file=sys.stderr)
        return 1

    if args.base_url:
        import httpx
        with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=120.0) as client:
            _run_with_client(client, sample_dir, args.username, args.password, args.epochs)
    else:
        _configure_env(args)
        if str(BACKEND_DIR) not in sys.path:
            sys.path.insert(0, str(BACKEND_DIR))
        with tempfile.TemporaryDirectory() as runtime_tmp:
            prev_cwd = os.getcwd()
            os.chdir(runtime_tmp)
            try:
                from fastapi.testclient import TestClient
                from app.main import app

                with TestClient(app) as client:
                    _run_with_client(client, sample_dir, args.username, args.password, args.epochs)
            finally:
                os.chdir(prev_cwd)

    print("\nALL END-TO-END SMOKE CHECKS PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
