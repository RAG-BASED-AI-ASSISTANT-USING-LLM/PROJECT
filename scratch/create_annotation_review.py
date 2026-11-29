import csv
import json
import pathlib

def generate_annotation_review():
    eval_dir = pathlib.Path(__file__).resolve().parent.parent / "evaluation"
    scratch_dir = pathlib.Path(__file__).resolve().parent.parent / "scratch"

    with open(eval_dir / "benchmark_dataset.json", "r", encoding="utf-8") as f:
        dataset = json.load(f)

    with open(scratch_dir / "ground_truth_audit.json", "r", encoding="utf-8") as f:
        audit_data = {r["id"]: r for r in json.load(f)}

    out_csv = eval_dir / "annotation_review.csv"

    fieldnames = [
        "query_id",
        "query_text",
        "expected_subject",
        "expected_relevance",
        "annotation_status",
        "evidence_in_db",
        "matched_chunk_id",
        "matched_document_title",
        "content_snippet",
        "human_review_required",
        "review_instructions"
    ]

    rows = []
    for q in dataset["queries"]:
        qid = q["id"]
        audit = audit_data.get(qid, {})
        status = audit.get("status", "UNKNOWN")
        top_match = audit.get("top_matched_chunk")

        chunk_id = top_match.get("chunk_id", "None") if top_match else "None"
        doc_title = top_match.get("document_title", "None") if top_match else "None"
        snippet = top_match.get("content_snippet", "None") if top_match else "None"

        if status == "CONTENT_SUPPORTED":
            review_req = "No"
            instructions = "Content verified present in uploaded KTU document chunks."
            status_label = "VERIFIED_CONTENT_PRESENT"
            evidence = "Strong"
        elif status == "UNCERTAIN_NO_EXACT_CHUNK_MATCH":
            review_req = "Yes"
            instructions = "Legitimate KTU S7 syllabus concept, but corresponding notes for Module 5 are incomplete/absent in the 70 uploaded documents. Confirm whether to keep in test set as a corpus coverage failure or upload missing Module 5 notes."
            status_label = "UNCERTAIN_CORPUS_COVERAGE_GAP"
            evidence = "Weak / None"
        elif status == "CONFIRMED_TRUE_NEGATIVE":
            review_req = "No"
            instructions = "Confirmed genuine out-of-domain distractor. Zero relevant chunks exist in KTU S7 knowledge base."
            status_label = "CONFIRMED_TRUE_NEGATIVE"
            evidence = "None (Intended Negative)"
        else:
            review_req = "Yes"
            instructions = "Conversational query triggered incidental stop-word match in slides. Verify if chat gatekeeper or LLM classifier should filter before retrieval."
            status_label = "DISTRACTOR_INCIDENTAL_LEXICAL_MATCH"
            evidence = "Incidental Noise"

        rows.append({
            "query_id": qid,
            "query_text": q["query"],
            "expected_subject": q.get("expected_subject_code") or "N/A",
            "expected_relevance": "Relevant" if q["is_relevant"] else "Not Relevant",
            "annotation_status": status_label,
            "evidence_in_db": evidence,
            "matched_chunk_id": chunk_id,
            "matched_document_title": doc_title,
            "content_snippet": snippet,
            "human_review_required": review_req,
            "review_instructions": instructions,
        })

    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Generated annotation review file with {len(rows)} items at: {out_csv}")

if __name__ == "__main__":
    generate_annotation_review()
