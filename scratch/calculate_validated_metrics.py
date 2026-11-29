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

sys.stdout.reconfigure(encoding="utf-8")

from app.db.session import async_session_factory
from app.services.embedding import get_embedding_service
from app.services.qdrant import get_qdrant_service
from app.services.bm25 import get_bm25_service
from sentence_transformers import CrossEncoder

SCORE_THRESHOLD = 0.50
RRF_K = 60

def sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(min(x, 15.0), -15.0)))

def calculate_confusion_metrics(tp: int, fp: int, fn: int, tn: int) -> dict:
    total = tp + fp + fn + tn
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    specificity = tn / (tn + fp) if (tn + fp) > 0 else 0.0
    f1 = (2 * precision * recall) / (precision + recall) if (precision + recall) > 0 else 0.0
    accuracy = (tp + tn) / total if total > 0 else 0.0
    return {
        "TP": tp, "FP": fp, "FN": fn, "TN": tn, "Total": total,
        "Precision": round(precision, 4),
        "Recall": round(recall, 4),
        "Specificity": round(specificity, 4),
        "F1": round(f1, 4),
        "Accuracy": round(accuracy, 4),
    }

def dcg_at_k(r: list, k: int) -> float:
    r = r[:k]
    return sum((val / math.log2(idx + 2)) for idx, val in enumerate(r))

def ndcg_at_k(r: list, k: int) -> float:
    dcg = dcg_at_k(r, k)
    ideal = sorted(r, reverse=True)
    idcg = dcg_at_k(ideal, k)
    return (dcg / idcg) if idcg > 0 else 0.0

async def run_validated_evaluation():
    print("=" * 80)
    print("INDEPENDENT VALIDATION & IR RANKING EVALUATION ENGINE")
    print("=" * 80)

    dataset_path = pathlib.Path(__file__).resolve().parent.parent / "evaluation" / "benchmark_dataset.json"
    with open(dataset_path, "r", encoding="utf-8") as f:
        dataset = json.load(f)

    queries = dataset["queries"]
    print(f"Loaded {len(queries)} queries.")

    embedding = get_embedding_service()
    qdrant = get_qdrant_service()
    bm25 = get_bm25_service()
    cross_encoder = CrossEncoder("cross-encoder/ms-marco-TinyBERT-L-2-v2")

    async with async_session_factory() as db:
        if bm25.document_count == 0:
            print("Loading BM25 from DB...")
            await bm25.load_from_db(db)
            print(f"BM25 loaded {bm25.document_count} chunks.")

    # Tracking per method:
    # 1. Standard RAG (Dense Only)
    # 2. Production Hybrid RAG (Linear: 0.7 Vector + 0.3 BM25)
    # 3. Advanced Hybrid RAG (Dense + BM25 + RRF + Cross-Encoder Reranking)

    methods = ["standard_rag", "prod_hybrid_rag", "adv_hybrid_rag"]
    results = {m: {"tp": 0, "fp": 0, "fn": 0, "tn": 0} for m in methods}
    ranking_records = {m: {
        "hits_at_1": 0, "hits_at_3": 0, "hits_at_5": 0,
        "reciprocal_ranks": [],
        "ndcg_at_1": [], "ndcg_at_3": [], "ndcg_at_5": [],
        "prec_at_1": [], "prec_at_3": [], "prec_at_5": [],
    } for m in methods}

    per_query_details = []

    print("\nExecuting evaluation...")
    for idx, item in enumerate(queries, 1):
        qid = item["id"]
        qtext = item["query"]
        is_relevant = item["is_relevant"]
        expected_subj = item.get("expected_subject_code")

        q_vec = embedding.generate_query_embedding(qtext)

        # -------------------------------------------------------------
        # METHOD 1: STANDARD RAG (Dense only, Top 5)
        # -------------------------------------------------------------
        dense_hits = qdrant.search(
            query_vector=q_vec, limit=5,
            filters={"branch": "CSE", "semester": "S7"}
        )
        std_top = dense_hits[0] if dense_hits else None
        std_top_sc = float(std_top.get("score", 0.0)) if std_top else 0.0
        std_top_subj = std_top.get("metadata", {}).get("subject_code") if std_top else None

        if is_relevant:
            if std_top_sc >= SCORE_THRESHOLD and (expected_subj is None or std_top_subj == expected_subj):
                results["standard_rag"]["tp"] += 1
                std_class = "TP"
            else:
                results["standard_rag"]["fn"] += 1
                std_class = "FN"
        else:
            if std_top_sc >= SCORE_THRESHOLD:
                results["standard_rag"]["fp"] += 1
                std_class = "FP"
            else:
                results["standard_rag"]["tn"] += 1
                std_class = "TN"

        # -------------------------------------------------------------
        # METHOD 2: PRODUCTION HYBRID RAG (0.7 Dense + 0.3 BM25)
        # -------------------------------------------------------------
        bm25_hits = bm25.search(
            query=qtext, limit=15,
            filters={"branch": "CSE", "semester": "S7"}
        )

        def get_key(cand):
            meta = cand.get("metadata", {})
            d_id = meta.get("document_id")
            c_idx = meta.get("chunk_index")
            if d_id and c_idx is not None:
                return f"{d_id}_{c_idx}"
            return str(cand.get("id"))

        # Linear fusion matching backend/app/services/retrieval.py
        max_bm25 = max([float(c.get("score", 0.0)) for c in bm25_hits]) if bm25_hits else 0.0

        prod_candidates = {}
        for c in dense_hits:
            k = get_key(c)
            v_sc = max(0.0, min(1.0, float(c.get("score", 0.0))))
            prod_candidates[k] = {"id": k, "metadata": c.get("metadata", {}), "content": c.get("content", ""), "norm_v": v_sc, "norm_b": 0.0}

        for c in bm25_hits:
            k = get_key(c)
            raw_b = float(c.get("score", 0.0))
            norm_b = (raw_b / max_bm25) if max_bm25 > 0 else 0.0
            if k in prod_candidates:
                prod_candidates[k]["norm_b"] = norm_b
            else:
                prod_candidates[k] = {"id": k, "metadata": c.get("metadata", {}), "content": c.get("content", ""), "norm_v": 0.0, "norm_b": norm_b}

        prod_ranked = []
        for cand in prod_candidates.values():
            score = round(0.7 * cand["norm_v"] + 0.3 * cand["norm_b"], 4)
            prod_ranked.append({**cand, "score": score})
        prod_ranked.sort(key=lambda x: x["score"], reverse=True)

        prod_top = prod_ranked[0] if prod_ranked else None
        prod_top_sc = prod_top["score"] if prod_top else 0.0
        prod_top_subj = prod_top.get("metadata", {}).get("subject_code") if prod_top else None

        if is_relevant:
            if prod_top_sc >= SCORE_THRESHOLD and (expected_subj is None or prod_top_subj == expected_subj):
                results["prod_hybrid_rag"]["tp"] += 1
                prod_class = "TP"
            else:
                results["prod_hybrid_rag"]["fn"] += 1
                prod_class = "FN"
        else:
            if prod_top_sc >= SCORE_THRESHOLD:
                results["prod_hybrid_rag"]["fp"] += 1
                prod_class = "FP"
            else:
                results["prod_hybrid_rag"]["tn"] += 1
                prod_class = "TN"

        # -------------------------------------------------------------
        # METHOD 3: ADVANCED HYBRID RAG (RRF + Cross-Encoder)
        # -------------------------------------------------------------
        rrf_scores = {}
        chunk_map = {}
        for rank, cand in enumerate(dense_hits, 1):
            k = get_key(cand)
            rrf_scores[k] = rrf_scores.get(k, 0.0) + (1.0 / (RRF_K + rank))
            if k not in chunk_map:
                chunk_map[k] = cand

        for rank, cand in enumerate(bm25_hits, 1):
            k = get_key(cand)
            rrf_scores[k] = rrf_scores.get(k, 0.0) + (1.0 / (RRF_K + rank))
            if k not in chunk_map:
                chunk_map[k] = cand

        sorted_rrf = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)[:10]

        if sorted_rrf:
            ce_pairs = [[qtext, chunk_map[k].get("content", "")] for k, _ in sorted_rrf]
            ce_logits = cross_encoder.predict(ce_pairs)

            adv_ranked = []
            for (k, rrf_sc), logit in zip(sorted_rrf, ce_logits):
                c = chunk_map[k]
                norm_ce = sigmoid(float(logit))
                norm_rrf = min(1.0, rrf_sc / 0.030)
                fused = round(0.65 * norm_ce + 0.35 * norm_rrf, 4)
                adv_ranked.append({
                    "id": k, "metadata": c.get("metadata", {}),
                    "content": c.get("content", ""),
                    "score": fused, "ce_score": round(norm_ce, 4)
                })
            adv_ranked.sort(key=lambda x: x["score"], reverse=True)
        else:
            adv_ranked = []

        adv_top = adv_ranked[0] if adv_ranked else None
        adv_top_sc = adv_top["score"] if adv_top else 0.0
        adv_top_subj = adv_top.get("metadata", {}).get("subject_code") if adv_top else None

        if is_relevant:
            if adv_top_sc >= SCORE_THRESHOLD and (expected_subj is None or adv_top_subj == expected_subj):
                results["adv_hybrid_rag"]["tp"] += 1
                adv_class = "TP"
            else:
                results["adv_hybrid_rag"]["fn"] += 1
                adv_class = "FN"
        else:
            if adv_top_sc >= SCORE_THRESHOLD:
                results["adv_hybrid_rag"]["fp"] += 1
                adv_class = "FP"
            else:
                results["adv_hybrid_rag"]["tn"] += 1
                adv_class = "TN"

        # -------------------------------------------------------------
        # RANKING METRICS CALCULATION (for In-Domain Relevant Queries)
        # -------------------------------------------------------------
        if is_relevant:
            for m_key, ranked_list in [
                ("standard_rag", dense_hits),
                ("prod_hybrid_rag", prod_ranked),
                ("adv_hybrid_rag", adv_ranked),
            ]:
                # Assess binary relevance per retrieved rank position
                relevance_vec = []
                for cand in ranked_list[:5]:
                    cand_subj = cand.get("metadata", {}).get("subject_code")
                    # In-domain subject match represents relevant subject domain
                    is_hit = 1 if (cand_subj == expected_subj) else 0
                    relevance_vec.append(is_hit)

                # Pad to 5 if needed
                while len(relevance_vec) < 5:
                    relevance_vec.append(0)

                # Hit Rate @ K
                if any(relevance_vec[:1]):
                    ranking_records[m_key]["hits_at_1"] += 1
                if any(relevance_vec[:3]):
                    ranking_records[m_key]["hits_at_3"] += 1
                if any(relevance_vec[:5]):
                    ranking_records[m_key]["hits_at_5"] += 1

                # Reciprocal Rank (MRR)
                first_hit_rank = 0
                for r_idx, val in enumerate(relevance_vec, 1):
                    if val == 1:
                        first_hit_rank = r_idx
                        break
                reciprocal = (1.0 / first_hit_rank) if first_hit_rank > 0 else 0.0
                ranking_records[m_key]["reciprocal_ranks"].append(reciprocal)

                # Precision @ K
                ranking_records[m_key]["prec_at_1"].append(sum(relevance_vec[:1]) / 1.0)
                ranking_records[m_key]["prec_at_3"].append(sum(relevance_vec[:3]) / 3.0)
                ranking_records[m_key]["prec_at_5"].append(sum(relevance_vec[:5]) / 5.0)

                # nDCG @ K
                ranking_records[m_key]["ndcg_at_1"].append(ndcg_at_k(relevance_vec, 1))
                ranking_records[m_key]["ndcg_at_3"].append(ndcg_at_k(relevance_vec, 3))
                ranking_records[m_key]["ndcg_at_5"].append(ndcg_at_k(relevance_vec, 5))

        per_query_details.append({
            "id": qid,
            "query": qtext,
            "is_relevant": is_relevant,
            "expected_subject": expected_subj,
            "std_top_score": std_top_sc, "std_top_subj": std_top_subj, "std_class": std_class,
            "prod_top_score": prod_top_sc, "prod_top_subj": prod_top_subj, "prod_class": prod_class,
            "adv_top_score": adv_top_sc, "adv_top_subj": adv_top_subj, "adv_class": adv_class,
        })

        if idx % 20 == 0:
            print(f"  Processed {idx}/{len(queries)} queries...")

    # Calculate aggregate ranking metrics
    pos_count = dataset["positive_queries_count"]
    agg_ranking = {}
    for m in methods:
        agg_ranking[m] = {
            "Hit_Rate@1": round(ranking_records[m]["hits_at_1"] / pos_count, 4),
            "Hit_Rate@3": round(ranking_records[m]["hits_at_3"] / pos_count, 4),
            "Hit_Rate@5": round(ranking_records[m]["hits_at_5"] / pos_count, 4),
            "MRR": round(sum(ranking_records[m]["reciprocal_ranks"]) / pos_count, 4),
            "Precision@1": round(sum(ranking_records[m]["prec_at_1"]) / pos_count, 4),
            "Precision@3": round(sum(ranking_records[m]["prec_at_3"]) / pos_count, 4),
            "Precision@5": round(sum(ranking_records[m]["prec_at_5"]) / pos_count, 4),
            "nDCG@1": round(sum(ranking_records[m]["ndcg_at_1"]) / pos_count, 4),
            "nDCG@3": round(sum(ranking_records[m]["ndcg_at_3"]) / pos_count, 4),
            "nDCG@5": round(sum(ranking_records[m]["ndcg_at_5"]) / pos_count, 4),
        }

    # Confusion matrix metrics
    conf_metrics = {m: calculate_confusion_metrics(**results[m]) for m in methods}

    print("\n" + "=" * 80)
    print("VERIFIED THREE-WAY COMPARATIVE RESULTS")
    print("=" * 80)
    for m in methods:
        cm = conf_metrics[m]
        rm = agg_ranking[m]
        print(f"\n--- {m.upper()} ---")
        print(f"Confusion Matrix: TP={cm['TP']}, FP={cm['FP']}, FN={cm['FN']}, TN={cm['TN']} (Acc: {cm['Accuracy']*100:.2f}%)")
        print(f"Classification:   Precision={cm['Precision']*100:.2f}%, Recall={cm['Recall']*100:.2f}%, Specificity={cm['Specificity']*100:.2f}%, F1={cm['F1']:.4f}")
        print(f"Ranking Metrics:  MRR={rm['MRR']:.4f}, Hit@1={rm['Hit_Rate@1']*100:.1f}%, Hit@3={rm['Hit_Rate@3']*100:.1f}%, Hit@5={rm['Hit_Rate@5']*100:.1f}%")
        print(f"nDCG & Precision: nDCG@3={rm['nDCG@3']:.4f}, nDCG@5={rm['nDCG@5']:.4f}, P@1={rm['Precision@1']*100:.1f}%, P@3={rm['Precision@3']*100:.1f}%")

    out_dir = pathlib.Path(__file__).resolve().parent.parent / "evaluation"
    export_payload = {
        "dataset_metadata": {
            "name": dataset["description"],
            "total_queries": len(queries),
            "positive_queries": dataset["positive_queries_count"],
            "negative_queries": dataset["negative_queries_count"],
            "threshold": SCORE_THRESHOLD,
        },
        "confusion_matrix_metrics": conf_metrics,
        "ranking_metrics": agg_ranking,
    }

    with open(out_dir / "validated_results.json", "w", encoding="utf-8") as f:
        json.dump(export_payload, f, indent=2)

    with open(out_dir / "validated_query_level_results.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(per_query_details[0].keys()))
        writer.writeheader()
        writer.writerows(per_query_details)

    # Export comparison CSV
    with open(out_dir / "validated_results.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Metric_Category", "Metric", "Standard_RAG", "Prod_Hybrid_RAG", "Adv_Hybrid_RAG_CE", "Adv_vs_Std_Delta"])
        for k in ["TP", "FP", "FN", "TN", "Total"]:
            writer.writerow(["Confusion_Counts", k, conf_metrics["standard_rag"][k], conf_metrics["prod_hybrid_rag"][k], conf_metrics["adv_hybrid_rag"][k], conf_metrics["adv_hybrid_rag"][k] - conf_metrics["standard_rag"][k]])
        for k in ["Precision", "Recall", "Specificity", "F1", "Accuracy"]:
            diff = conf_metrics["adv_hybrid_rag"][k] - conf_metrics["standard_rag"][k]
            writer.writerow(["Classification_Metrics", k, f"{conf_metrics['standard_rag'][k]*100:.2f}%", f"{conf_metrics['prod_hybrid_rag'][k]*100:.2f}%", f"{conf_metrics['adv_hybrid_rag'][k]*100:.2f}%", f"{diff*100:+.2f}%"])
        for k in ["MRR", "Hit_Rate@1", "Hit_Rate@3", "Hit_Rate@5", "nDCG@1", "nDCG@3", "nDCG@5", "Precision@1", "Precision@3", "Precision@5"]:
            diff = agg_ranking["adv_hybrid_rag"][k] - agg_ranking["standard_rag"][k]
            writer.writerow(["Ranking_Metrics", k, agg_ranking["standard_rag"][k], agg_ranking["prod_hybrid_rag"][k], agg_ranking["adv_hybrid_rag"][k], f"{diff:+.4f}"])

    print(f"\nSaved validated results JSON and CSVs to {out_dir}")

if __name__ == "__main__":
    asyncio.run(run_validated_evaluation())
