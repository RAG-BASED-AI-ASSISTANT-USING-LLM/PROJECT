"""
Unit tests validating evaluation methodology, metrics calculations, threshold handling,
and dataset integrity for PADAM Standard RAG vs Hybrid RAG Audit.
"""
import csv
import json
import math
import os
import pytest

def calculate_classification_metrics(tp: int, fp: int, fn: int, tn: int):
    total = tp + fp + fn + tn
    accuracy = (tp + tn) / total if total > 0 else 0.0
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    specificity = tn / (tn + fp) if (tn + fp) > 0 else 0.0
    f1 = (2 * precision * recall) / (precision + recall) if (precision + recall) > 0 else 0.0
    return {
        "accuracy": accuracy,
        "precision": precision,
        "recall": recall,
        "specificity": specificity,
        "f1": f1
    }

def calculate_dcg(relevances, k=3):
    dcg = 0.0
    for i in range(min(k, len(relevances))):
        rel = relevances[i]
        dcg += rel / math.log2(i + 2)
    return dcg

def calculate_ndcg(relevances, k=3):
    dcg = calculate_dcg(relevances, k)
    ideal = sorted(relevances, reverse=True)
    idcg = calculate_dcg(ideal, k)
    return dcg / idcg if idcg > 0 else 0.0


def test_standard_rag_metrics_formula_consistency():
    """Verify Standard RAG confusion matrix metrics match mathematical definitions."""
    # TP=59, FP=20, FN=1, TN=0
    m = calculate_classification_metrics(59, 20, 1, 0)
    assert round(m["accuracy"], 4) == 0.7375
    assert round(m["precision"], 4) == 0.7468
    assert round(m["recall"], 4) == 0.9833
    assert round(m["specificity"], 4) == 0.0000
    assert round(m["f1"], 4) == 0.8489


def test_production_hybrid_metrics_formula_consistency():
    """Verify Production Hybrid RAG confusion matrix metrics match mathematical definitions."""
    # TP=58, FP=7, FN=2, TN=13
    m = calculate_classification_metrics(58, 7, 2, 13)
    assert round(m["accuracy"], 4) == 0.8875
    assert round(m["precision"], 4) == 0.8923
    assert round(m["recall"], 4) == 0.9667
    assert round(m["specificity"], 4) == 0.6500
    assert round(m["f1"], 4) == 0.9280


def test_advanced_hybrid_metrics_formula_consistency():
    """Verify Advanced Hybrid RAG confusion matrix metrics match mathematical definitions."""
    # TP=51, FP=2, FN=9, TN=18
    m = calculate_classification_metrics(51, 2, 9, 18)
    assert round(m["accuracy"], 4) == 0.8625
    assert round(m["precision"], 4) == 0.9623
    assert round(m["recall"], 4) == 0.8500
    assert round(m["specificity"], 4) == 0.9000
    assert round(m["f1"], 4) == 0.9027


def test_division_by_zero_handling():
    """Handle edge-case where no items are classified as positive or negative."""
    m_zero_tp = calculate_classification_metrics(0, 0, 10, 10)
    assert m_zero_tp["precision"] == 0.0
    assert m_zero_tp["recall"] == 0.0
    assert m_zero_tp["f1"] == 0.0
    assert m_zero_tp["specificity"] == 1.0


def test_ndcg_properties():
    """Verify nDCG logic on ranked lists."""
    assert calculate_ndcg([1, 1, 1], k=3) == 1.0
    assert calculate_ndcg([0, 0, 0], k=3) == 0.0
    # Relevant at rank 1 is strictly better than relevant at rank 2
    ndcg_rank1 = calculate_ndcg([1, 0, 0], k=3)
    ndcg_rank2 = calculate_ndcg([0, 1, 0], k=3)
    assert ndcg_rank1 > ndcg_rank2
    assert round(ndcg_rank1, 4) == 1.0
    assert round(ndcg_rank2, 4) == 0.6309


def test_validated_files_exist_and_consistent():
    """Ensure all required validation artifacts exist on disk and have consistent row counts."""
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    eval_dir = os.path.join(os.path.dirname(base_dir), "evaluation")
    if not os.path.exists(eval_dir):
        eval_dir = os.path.join(base_dir, "..", "evaluation")

    json_path = os.path.join(eval_dir, "validated_results.json")
    query_csv_path = os.path.join(eval_dir, "validated_query_level_results.csv")
    review_csv_path = os.path.join(eval_dir, "annotation_review.csv")
    cm_png_path = os.path.join(eval_dir, "validated_confusion_matrix.png")
    rank_png_path = os.path.join(eval_dir, "validated_ranking_metrics.png")

    assert os.path.exists(json_path), f"Missing {json_path}"
    assert os.path.exists(query_csv_path), f"Missing {query_csv_path}"
    assert os.path.exists(review_csv_path), f"Missing {review_csv_path}"
    assert os.path.exists(cm_png_path), f"Missing {cm_png_path}"
    assert os.path.exists(rank_png_path), f"Missing {rank_png_path}"

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert data["dataset_metadata"]["total_queries"] == 80
    assert data["dataset_metadata"]["positive_queries"] == 60
    assert data["dataset_metadata"]["negative_queries"] == 20

    with open(query_csv_path, "r", encoding="utf-8") as f:
        reader = list(csv.DictReader(f))
    assert len(reader) == 80

    # Cross-check that query-level classifications tally up to the confusion matrix numbers
    std_tp = sum(1 for r in reader if r["std_class"] == "TP")
    std_fp = sum(1 for r in reader if r["std_class"] == "FP")
    std_fn = sum(1 for r in reader if r["std_class"] == "FN")
    std_tn = sum(1 for r in reader if r["std_class"] == "TN")
    assert std_tp == data["confusion_matrix_metrics"]["standard_rag"]["TP"]
    assert std_fp == data["confusion_matrix_metrics"]["standard_rag"]["FP"]
    assert std_fn == data["confusion_matrix_metrics"]["standard_rag"]["FN"]
    assert std_tn == data["confusion_matrix_metrics"]["standard_rag"]["TN"]

    prod_tp = sum(1 for r in reader if r["prod_class"] == "TP")
    prod_fp = sum(1 for r in reader if r["prod_class"] == "FP")
    prod_fn = sum(1 for r in reader if r["prod_class"] == "FN")
    prod_tn = sum(1 for r in reader if r["prod_class"] == "TN")
    assert prod_tp == data["confusion_matrix_metrics"]["prod_hybrid_rag"]["TP"]
    assert prod_fp == data["confusion_matrix_metrics"]["prod_hybrid_rag"]["FP"]
    assert prod_fn == data["confusion_matrix_metrics"]["prod_hybrid_rag"]["FN"]
    assert prod_tn == data["confusion_matrix_metrics"]["prod_hybrid_rag"]["TN"]

    adv_tp = sum(1 for r in reader if r["adv_class"] == "TP")
    adv_fp = sum(1 for r in reader if r["adv_class"] == "FP")
    adv_fn = sum(1 for r in reader if r["adv_class"] == "FN")
    adv_tn = sum(1 for r in reader if r["adv_class"] == "TN")
    assert adv_tp == data["confusion_matrix_metrics"]["adv_hybrid_rag"]["TP"]
    assert adv_fp == data["confusion_matrix_metrics"]["adv_hybrid_rag"]["FP"]
    assert adv_fn == data["confusion_matrix_metrics"]["adv_hybrid_rag"]["FN"]
    assert adv_tn == data["confusion_matrix_metrics"]["adv_hybrid_rag"]["TN"]
