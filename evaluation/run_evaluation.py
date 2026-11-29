import asyncio
import csv
import json
import math
import os
import pathlib
import sys
import time

backend_dir = pathlib.Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))
if "." not in sys.path:
    sys.path.insert(0, ".")

from app.db.session import async_session_factory
from app.services.embedding import get_embedding_service
from app.services.qdrant import get_qdrant_service
from app.services.bm25 import get_bm25_service
from sentence_transformers import CrossEncoder

SCORE_THRESHOLD = 0.50
TOP_K = 4
RRF_K = 60

def sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(min(x, 15.0), -15.0)))

def calculate_metrics(tp: int, fp: int, fn: int, tn: int) -> dict:
    total = tp + fp + fn + tn
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    specificity = tn / (tn + fp) if (tn + fp) > 0 else 0.0
    f1 = (2 * precision * recall) / (precision + recall) if (precision + recall) > 0 else 0.0
    accuracy = (tp + tn) / total if total > 0 else 0.0

    return {
        "TP": tp,
        "FP": fp,
        "FN": fn,
        "TN": tn,
        "Total": total,
        "Precision": round(precision, 4),
        "Recall": round(recall, 4),
        "Specificity": round(specificity, 4),
        "F1": round(f1, 4),
        "Accuracy": round(accuracy, 4),
    }

async def execute_evaluation():
    print("=" * 80)
    print("PADAM RAG EVALUATION ENGINE: STANDARD RAG VS HYBRID RAG (RRF + CROSS-ENCODER)")
    print("=" * 80)

    # 1. Load benchmark dataset
    dataset_path = pathlib.Path(__file__).resolve().parent / "benchmark_dataset.json"
    with open(dataset_path, "r", encoding="utf-8") as f:
        dataset = json.load(f)

    queries = dataset["queries"]
    print(f"Loaded {len(queries)} evaluation queries from {dataset_path.name}")
    print(f"Positive (In-Domain) Queries: {dataset['positive_queries_count']}")
    print(f"Negative (Distractor) Queries: {dataset['negative_queries_count']}")

    # 2. Initialize retrieval components
    print("\nInitializing AI retrieval components...")
    embedding = get_embedding_service()
    qdrant = get_qdrant_service()
    bm25 = get_bm25_service()
    cross_encoder = CrossEncoder("cross-encoder/ms-marco-TinyBERT-L-2-v2")

    async with async_session_factory() as db:
        if bm25.document_count == 0:
            print("Loading BM25 inverted index from PostgreSQL database...")
            await bm25.load_from_db(db)
            print(f"BM25 loaded {bm25.document_count} chunks successfully.")
        else:
            print(f"BM25 index already hydrated with {bm25.document_count} chunks.")

    # 3. Containers for tracking
    std_tp = std_fp = std_fn = std_tn = 0
    hyb_tp = hyb_fp = hyb_fn = hyb_tn = 0

    per_query_records = []

    print("\nRunning side-by-side evaluation across all 80 benchmark queries...")
    t0_all = time.perf_counter()

    for idx, item in enumerate(queries, 1):
        q_id = item["id"]
        q_text = item["query"]
        is_relevant = item["is_relevant"]
        expected_subj = item.get("expected_subject_code")

        # -------------------------------------------------------------
        # METHOD 1: STANDARD RAG (Dense Vector Retrieval Only)
        # -------------------------------------------------------------
        q_vec = embedding.generate_query_embedding(q_text)
        raw_dense_candidates = qdrant.search(
            query_vector=q_vec,
            limit=TOP_K,
            filters={"branch": "CSE", "semester": "S7"},
        )

        std_top_chunk = raw_dense_candidates[0] if raw_dense_candidates else None
        std_top_score = float(std_top_chunk.get("score", 0.0)) if std_top_chunk else 0.0
        std_top_subj = std_top_chunk.get("metadata", {}).get("subject_code") if std_top_chunk else None

        # Relevance Decision for Standard RAG
        # Predict Positive (Relevant) if top candidate passes threshold (>= 0.50)
        # AND (if query was in-domain, subject matches expected subject)
        if is_relevant:
            if std_top_score >= SCORE_THRESHOLD and (expected_subj is None or std_top_subj == expected_subj):
                std_pred = True
                std_class = "TP"
                std_tp += 1
            else:
                std_pred = False
                std_class = "FN"
                std_fn += 1
        else:
            # For out-of-domain query, if system retrieves any chunk >= SCORE_THRESHOLD, it's a False Positive
            if std_top_score >= SCORE_THRESHOLD:
                std_pred = True
                std_class = "FP"
                std_fp += 1
            else:
                std_pred = False
                std_class = "TN"
                std_tn += 1

        # -------------------------------------------------------------
        # METHOD 2: HYBRID RAG (Dense + BM25 + RRF + Cross-Encoder)
        # -------------------------------------------------------------
        # Step 2a: Retrieve candidate pools (top 15 each)
        cand_limit = 15
        dense_pool = qdrant.search(
            query_vector=q_vec,
            limit=cand_limit,
            filters={"branch": "CSE", "semester": "S7"},
        )
        bm25_pool = bm25.search(
            query=q_text,
            limit=cand_limit,
            filters={"branch": "CSE", "semester": "S7"},
        )

        # Step 2b: Reciprocal Rank Fusion (RRF)
        # Unique chunk key mapping
        def get_key(cand):
            meta = cand.get("metadata", {})
            d_id = meta.get("document_id")
            c_idx = meta.get("chunk_index")
            if d_id and c_idx is not None:
                return f"{d_id}_{c_idx}"
            return str(cand.get("id"))

        rrf_scores = {}
        chunk_map = {}

        for rank, cand in enumerate(dense_pool, 1):
            k = get_key(cand)
            rrf_scores[k] = rrf_scores.get(k, 0.0) + (1.0 / (RRF_K + rank))
            if k not in chunk_map:
                chunk_map[k] = cand

        for rank, cand in enumerate(bm25_pool, 1):
            k = get_key(cand)
            rrf_scores[k] = rrf_scores.get(k, 0.0) + (1.0 / (RRF_K + rank))
            if k not in chunk_map:
                chunk_map[k] = cand

        # Rank by RRF score and take top 10 for neural cross-encoder reranking
        sorted_rrf = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)[:10]

        # Step 2c: Cross-Encoder Reranking
        if sorted_rrf:
            ce_pairs = []
            cand_list = []
            for k, rrf_sc in sorted_rrf:
                c = chunk_map[k]
                cand_list.append((k, c, rrf_sc))
                ce_pairs.append([q_text, c.get("content", "")])

            ce_logits = cross_encoder.predict(ce_pairs)

            reranked_candidates = []
            for (k, c, rrf_sc), logit in zip(cand_list, ce_logits):
                norm_ce = sigmoid(float(logit))
                # Final hybrid fused score: 0.6 * Cross-Encoder confidence + 0.4 * normalized RRF
                # (RRF max possible for top-1 in both is 2 / 61 ~ 0.0328, scale to ~1.0)
                norm_rrf = min(1.0, rrf_sc / 0.030)
                fused_score = round(0.65 * norm_ce + 0.35 * norm_rrf, 4)
                reranked_candidates.append({
                    "id": k,
                    "content": c.get("content", ""),
                    "metadata": c.get("metadata", {}),
                    "score": fused_score,
                    "ce_score": round(norm_ce, 4),
                    "rrf_score": round(rrf_sc, 5),
                })

            reranked_candidates.sort(key=lambda x: x["score"], reverse=True)
            hyb_top_chunk = reranked_candidates[0] if reranked_candidates else None
            hyb_top_score = hyb_top_chunk["score"] if hyb_top_chunk else 0.0
            hyb_top_subj = hyb_top_chunk.get("metadata", {}).get("subject_code") if hyb_top_chunk else None
        else:
            hyb_top_chunk = None
            hyb_top_score = 0.0
            hyb_top_subj = None

        # Relevance Decision for Hybrid RAG
        if is_relevant:
            if hyb_top_score >= SCORE_THRESHOLD and (expected_subj is None or hyb_top_subj == expected_subj):
                hyb_pred = True
                hyb_class = "TP"
                hyb_tp += 1
            else:
                hyb_pred = False
                hyb_class = "FN"
                hyb_fn += 1
        else:
            if hyb_top_score >= SCORE_THRESHOLD:
                hyb_pred = True
                hyb_class = "FP"
                hyb_fp += 1
            else:
                hyb_pred = False
                hyb_class = "TN"
                hyb_tn += 1

        per_query_records.append({
            "id": q_id,
            "query": q_text,
            "actual_relevant": is_relevant,
            "expected_subject": expected_subj,
            "std_top_score": round(std_top_score, 4),
            "std_top_subject": std_top_subj,
            "std_prediction": std_pred,
            "std_class": std_class,
            "hyb_top_score": round(hyb_top_score, 4),
            "hyb_top_subject": hyb_top_subj,
            "hyb_prediction": hyb_pred,
            "hyb_class": hyb_class,
        })

        if idx % 10 == 0 or idx == len(queries):
            print(f"  Processed {idx}/{len(queries)} queries... (Current Standard F1: {calculate_metrics(std_tp, std_fp, std_fn, std_tn)['F1']:.3f} | Hybrid F1: {calculate_metrics(hyb_tp, hyb_fp, hyb_fn, hyb_tn)['F1']:.3f})")

    elapsed_all = time.perf_counter() - t0_all
    print(f"\nEvaluation completed in {elapsed_all:.2f} seconds.")

    # 4. Compute Final Metrics
    std_metrics = calculate_metrics(std_tp, std_fp, std_fn, std_tn)
    hyb_metrics = calculate_metrics(hyb_tp, hyb_fp, hyb_fn, hyb_tn)

    print("\n" + "=" * 80)
    print("FINAL MEASURED EVALUATION RESULTS:")
    print("=" * 80)
    print("STANDARD RAG (Dense Vector Retrieval Only):")
    print(f"  TP: {std_metrics['TP']}, FP: {std_metrics['FP']}, FN: {std_metrics['FN']}, TN: {std_metrics['TN']} (Total: {std_metrics['Total']})")
    print(f"  Precision:   {std_metrics['Precision']:.4f}")
    print(f"  Recall:      {std_metrics['Recall']:.4f}")
    print(f"  Specificity: {std_metrics['Specificity']:.4f}")
    print(f"  F1-Score:    {std_metrics['F1']:.4f}")
    print(f"  Accuracy:    {std_metrics['Accuracy']:.4f}")

    print("\nHYBRID RAG (Dense + BM25 + RRF + Cross-Encoder Reranking):")
    print(f"  TP: {hyb_metrics['TP']}, FP: {hyb_metrics['FP']}, FN: {hyb_metrics['FN']}, TN: {hyb_metrics['TN']} (Total: {hyb_metrics['Total']})")
    print(f"  Precision:   {hyb_metrics['Precision']:.4f}")
    print(f"  Recall:      {hyb_metrics['Recall']:.4f}")
    print(f"  Specificity: {hyb_metrics['Specificity']:.4f}")
    print(f"  F1-Score:    {hyb_metrics['F1']:.4f}")
    print(f"  Accuracy:    {hyb_metrics['Accuracy']:.4f}")

    # Delatas
    prec_diff = hyb_metrics["Precision"] - std_metrics["Precision"]
    rec_diff = hyb_metrics["Recall"] - std_metrics["Recall"]
    spec_diff = hyb_metrics["Specificity"] - std_metrics["Specificity"]
    f1_diff = hyb_metrics["F1"] - std_metrics["F1"]
    acc_diff = hyb_metrics["Accuracy"] - std_metrics["Accuracy"]

    print("\nIMPROVEMENTS (Delta Hybrid vs Standard):")
    print(f"  Precision:   {'+' if prec_diff >= 0 else ''}{prec_diff:.4f} ({'+' if prec_diff >= 0 else ''}{prec_diff*100:.2f}%)")
    print(f"  Recall:      {'+' if rec_diff >= 0 else ''}{rec_diff:.4f} ({'+' if rec_diff >= 0 else ''}{rec_diff*100:.2f}%)")
    print(f"  Specificity: {'+' if spec_diff >= 0 else ''}{spec_diff:.4f} ({'+' if spec_diff >= 0 else ''}{spec_diff*100:.2f}%)")
    print(f"  F1-Score:    {'+' if f1_diff >= 0 else ''}{f1_diff:.4f} ({'+' if f1_diff >= 0 else ''}{f1_diff*100:.2f}%)")
    print(f"  Accuracy:    {'+' if acc_diff >= 0 else ''}{acc_diff:.4f} ({'+' if acc_diff >= 0 else ''}{acc_diff*100:.2f}%)")
    print("=" * 80)

    # 5. Export JSON & CSV
    out_dir = pathlib.Path(__file__).resolve().parent

    results_data = {
        "evaluation_name": "PADAM Retrieval Evaluation — Standard RAG vs Hybrid RAG",
        "dataset": "KTU S7 B.Tech Curriculum Benchmark (CST401, CET415, CST463, MCN401)",
        "sample_size": len(queries),
        "positive_sample_size": dataset["positive_queries_count"],
        "negative_sample_size": dataset["negative_queries_count"],
        "top_k": TOP_K,
        "relevance_threshold": SCORE_THRESHOLD,
        "standard_rag": std_metrics,
        "hybrid_rag": hyb_metrics,
        "improvement_delta": {
            "precision": round(prec_diff, 4),
            "recall": round(rec_diff, 4),
            "specificity": round(spec_diff, 4),
            "f1": round(f1_diff, 4),
            "accuracy": round(acc_diff, 4),
        },
    }

    json_path = out_dir / "results_metrics.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(results_data, f, indent=2)
    print(f"\nSaved metrics summary JSON to: {json_path}")

    csv_summary_path = out_dir / "results_metrics.csv"
    with open(csv_summary_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Metric", "Standard_RAG", "Hybrid_RAG", "Delta", "Percentage_Improvement"])
        for m in ["TP", "FP", "FN", "TN", "Total"]:
            writer.writerow([m, std_metrics[m], hyb_metrics[m], hyb_metrics[m] - std_metrics[m], "N/A"])
        for m in ["Precision", "Recall", "Specificity", "F1", "Accuracy"]:
            diff = hyb_metrics[m] - std_metrics[m]
            pct = (diff / std_metrics[m] * 100) if std_metrics[m] > 0 else 0.0
            writer.writerow([m, std_metrics[m], hyb_metrics[m], f"{diff:+.4f}", f"{pct:+.2f}%"])
    print(f"Saved metrics comparison CSV to: {csv_summary_path}")

    csv_details_path = out_dir / "query_level_classifications.csv"
    with open(csv_details_path, "w", newline="", encoding="utf-8") as f:
        fieldnames = [
            "id", "query", "actual_relevant", "expected_subject",
            "std_top_score", "std_top_subject", "std_prediction", "std_class",
            "hyb_top_score", "hyb_top_subject", "hyb_prediction", "hyb_class",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(per_query_records)
    print(f"Saved query-level classification details CSV to: {csv_details_path}")

    return results_data

if __name__ == "__main__":
    asyncio.run(execute_evaluation())
