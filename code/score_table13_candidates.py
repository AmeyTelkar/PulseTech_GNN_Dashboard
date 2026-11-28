"""
score_table13_candidates.py -- Train PediatricADRHAN (seed 4, Table 5 settings) on
the 5-year pooled CHILD cohort and score Dupixent and idursulfase against every
MedDRA Preferred Term in the CHILD graph.

Follows the exact data loading, 80/10/10 RandomLinkSplit, training loop, and best
validation ROC-AUC checkpointing of evaluate_link_prediction.py (seed 4), then
applies predictor.py's all-pairs scoring: model(data.x_dict, data.edge_index_dict)
and model.decode_all(drug_emb, adr_emb).

Input: loaded PulseTech PostgreSQL database via DATABASE_URL_SYNC, e.g.:
    set DATABASE_URL_SYNC=postgresql+psycopg2://USER:PASSWORD@localhost:5432/faers_pediatric
    python code/score_table13_candidates.py

Output: code/table13_candidate_scores.csv (columns: drug, adr, score,
is_existing_edge, n11, best_val_auc).
"""
import argparse
import os
import sys

import pandas as pd
import torch
import torch.nn.functional as F
from sklearn.metrics import roc_auc_score
from torch_geometric.transforms import RandomLinkSplit

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from evaluate_link_prediction import (  # noqa: E402
    EDGE,
    EPOCHS,
    HIDDEN,
    LR,
    OUT,
    REV,
    WD,
    load_frames,
    safe,
    set_seed,
)
from graph_builder import build_heterogeneous_graph  # noqa: E402
from model import PediatricADRHAN  # noqa: E402

TARGET_DRUGS = ("Dupixent", "idursulfase")


def compute_n11_map(demo_df: pd.DataFrame, drug_df: pd.DataFrame, reac_df: pd.DataFrame, age_group: str) -> dict:
    """Count unique active primary-suspect cases (n11) per (drug, pt_term) in age_group."""
    pids = set(demo_df[demo_df["age_group"] == age_group]["primaryid"].astype(str))
    ps = drug_df[(drug_df["role_cod"] == "PS") & (drug_df["primaryid"].astype(str).isin(pids))][
        ["primaryid", "drugname_normalized"]
    ].copy()
    ps["primaryid"] = ps["primaryid"].astype(str)
    reac = reac_df[reac_df["primaryid"].astype(str).isin(pids)][["primaryid", "pt_term"]].copy()
    reac["primaryid"] = reac["primaryid"].astype(str)
    merged = pd.merge(ps, reac, on="primaryid")
    counts = merged.groupby(["drugname_normalized", "pt_term"])["primaryid"].nunique()
    return {(str(d), str(a)): int(c) for (d, a), c in counts.items()}


def train_seed_model(data, n_drug: int, n_adr: int, seed: int):
    """Exact evaluate_link_prediction.py training loop; returns (model, test_d, best_val_auc, best_epoch)."""
    set_seed(seed)
    split = RandomLinkSplit(num_val=0.1, num_test=0.1, edge_types=[EDGE], rev_edge_types=[REV])
    train_d, val_d, test_d = split(data)

    set_seed(seed)
    in_ch = {nt: data[nt].x.size(1) for nt in data.node_types}
    model = PediatricADRHAN(in_ch, HIDDEN, OUT, data.metadata())
    opt = torch.optim.Adam(model.parameters(), lr=LR, weight_decay=WD)

    best_auc, best_state, best_epoch = 0.0, None, 0
    for epoch in range(EPOCHS):
        model.train()
        opt.zero_grad()
        out = safe(model(train_d.x_dict, train_d.edge_index_dict), n_drug, n_adr)
        pred = model.decode(out["drug"], out["adr"], train_d[EDGE].edge_label_index)
        loss = F.binary_cross_entropy_with_logits(pred, train_d[EDGE].edge_label)
        loss.backward()
        opt.step()
        if (epoch + 1) % 5 == 0:
            model.eval()
            with torch.no_grad():
                vo = safe(model(val_d.x_dict, val_d.edge_index_dict), n_drug, n_adr)
                vp = torch.sigmoid(model.decode(vo["drug"], vo["adr"], val_d[EDGE].edge_label_index))
                try:
                    vauc = float(roc_auc_score(val_d[EDGE].edge_label.numpy(), vp.numpy()))
                except ValueError:
                    vauc = 0.0
            if vauc > best_auc:
                best_auc, best_epoch = vauc, epoch + 1
                best_state = {k: v.clone() for k, v in model.state_dict().items()}
    if best_state:
        model.load_state_dict(best_state)
    return model, test_d, best_auc, best_epoch


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quarter", default="ALL")
    ap.add_argument("--age-group", default="CHILD")
    ap.add_argument("--seed", type=int, default=4)
    ap.add_argument("--drugs", nargs="+", default=list(TARGET_DRUGS))
    ap.add_argument("--out", default=os.path.join(HERE, "table13_candidate_scores.csv"))
    args = ap.parse_args()

    demo, drug, reac = load_frames(args.quarter)
    data, drug_idx, adr_idx, _ = build_heterogeneous_graph(demo, drug, reac, args.age_group)
    n_drug, n_adr = len(drug_idx), len(adr_idx)
    n11_map = compute_n11_map(demo, drug, reac, args.age_group)

    model, test_d, best_val_auc, best_epoch = train_seed_model(data, n_drug, n_adr, args.seed)

    model.eval()
    with torch.no_grad():
        to = safe(model(test_d.x_dict, test_d.edge_index_dict), n_drug, n_adr)
        tp = torch.sigmoid(model.decode(to["drug"], to["adr"], test_d[EDGE].edge_label_index)).numpy()
        test_auc = float(roc_auc_score(test_d[EDGE].edge_label.numpy(), tp))

        # Full-graph scoring as in predictor.py: predict_novel_links()
        full_out = safe(model(data.x_dict, data.edge_index_dict), n_drug, n_adr)
        all_scores = model.decode_all(full_out["drug"], full_out["adr"]).numpy()

    ei = data[EDGE].edge_index
    existing_edges = {(int(ei[0, i]), int(ei[1, i])) for i in range(ei.size(1))}
    idx_to_adr = {v: k for k, v in adr_idx.items()}

    print(
        f"{args.age_group} {args.quarter} seed={args.seed}: "
        f"best_val_auc={best_val_auc:.4f} (epoch {best_epoch}), test_roc_auc={test_auc:.4f}"
    )

    rows = []
    for dname in args.drugs:
        if dname not in drug_idx:
            sys.exit(f"Drug not found in {args.age_group} graph: {dname}")
        di = drug_idx[dname]
        for ai in range(n_adr):
            aname = idx_to_adr[ai]
            rows.append(
                {
                    "drug": dname,
                    "adr": aname,
                    "score": round(float(all_scores[di, ai]), 6),
                    "is_existing_edge": (di, ai) in existing_edges,
                    "n11": n11_map.get((dname, aname), 0),
                    "best_val_auc": round(float(best_val_auc), 4),
                }
            )

    df = pd.DataFrame(rows).sort_values(["drug", "score", "adr"], ascending=[True, False, True])
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        df.to_csv(f, index=False, lineterminator="\n")
    print(f"Wrote {len(df)} rows to {args.out}")


if __name__ == "__main__":
    main()
