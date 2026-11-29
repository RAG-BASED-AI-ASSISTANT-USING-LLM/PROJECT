import asyncio
import json
import os
import pathlib
import sys
sys.stdout.reconfigure(encoding="utf-8")


backend_dir = pathlib.Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))
if "." not in sys.path:
    sys.path.insert(0, ".")

from sqlalchemy import select, or_, and_
from app.db.session import async_session_factory
from app.db.models.document_chunk import DocumentChunk
from app.db.models.academic_document import AcademicDocument
from app.services.bm25 import academic_tokenize

async def audit_dataset():
    dataset_path = pathlib.Path(__file__).resolve().parent.parent / "evaluation" / "benchmark_dataset.json"
    with open(dataset_path, "r", encoding="utf-8") as f:
        dataset = json.load(f)

    queries = dataset["queries"]
    print(f"Auditing {len(queries)} queries against actual database chunks...")

    async with async_session_factory() as db:
        # Load all documents
        docs_res = await db.execute(select(AcademicDocument))
        docs = {d.id: d for d in docs_res.scalars().all()}

        # Load all chunks into memory for inspection
        chunks_res = await db.execute(select(DocumentChunk))
        all_chunks = chunks_res.scalars().all()
        print(f"Total chunks in database: {len(all_chunks)}")

        audit_results = []

        for q in queries:
            qid = q["id"]
            qtext = q["query"]
            is_relevant = q["is_relevant"]
            subj = q.get("expected_subject_code")
            topic = q.get("expected_topic")

            tokens = academic_tokenize(qtext)
            # Remove generic stop tokens
            meaningful_tokens = [t for t in tokens if t not in {"what", "is", "explain", "the", "in", "and", "of", "how", "does", "with", "an", "are", "its"}]

            matching_chunks = []
            for c in all_chunks:
                meta = c.metadata_json or {}
                c_subj = meta.get("subject_code")
                content_lower = c.content.lower()

                # Check if tokens appear in content
                match_count = sum(1 for t in meaningful_tokens if t in content_lower)
                fraction = match_count / len(meaningful_tokens) if meaningful_tokens else 0.0

                if is_relevant:
                    if c_subj == subj and fraction >= 0.5:
                        matching_chunks.append({
                            "chunk_id": str(c.id),
                            "document_id": str(c.document_id),
                            "document_title": docs.get(c.document_id).title if c.document_id in docs else "Unknown",
                            "subject_code": c_subj,
                            "fraction": round(fraction, 2),
                            "content_snippet": c.content.replace("\n", " ")[:150]
                        })
                else:
                    # For negative queries, check if any chunk matches significantly
                    if fraction >= 0.6:
                        matching_chunks.append({
                            "chunk_id": str(c.id),
                            "document_id": str(c.document_id),
                            "document_title": docs.get(c.document_id).title if c.document_id in docs else "Unknown",
                            "subject_code": c_subj,
                            "fraction": round(fraction, 2),
                            "content_snippet": c.content.replace("\n", " ")[:150]
                        })

            # Sort by match fraction descending
            matching_chunks.sort(key=lambda x: x["fraction"], reverse=True)

            status = "UNKNOWN"
            if is_relevant:
                if len(matching_chunks) >= 1:
                    status = "CONTENT_SUPPORTED"
                else:
                    status = "UNCERTAIN_NO_EXACT_CHUNK_MATCH"
            else:
                if len(matching_chunks) == 0:
                    status = "CONFIRMED_TRUE_NEGATIVE"
                else:
                    status = "POTENTIAL_LEAKAGE_OR_DISTRACTOR_FOUND"

            audit_results.append({
                "id": qid,
                "query": qtext,
                "is_relevant": is_relevant,
                "expected_subject": subj,
                "status": status,
                "matched_chunks_count": len(matching_chunks),
                "top_matched_chunk": matching_chunks[0] if matching_chunks else None,
            })

        # Summary
        content_supported = sum(1 for r in audit_results if r["status"] == "CONTENT_SUPPORTED")
        uncertain = sum(1 for r in audit_results if r["status"] == "UNCERTAIN_NO_EXACT_CHUNK_MATCH")
        confirmed_neg = sum(1 for r in audit_results if r["status"] == "CONFIRMED_TRUE_NEGATIVE")
        leakage = sum(1 for r in audit_results if r["status"] == "POTENTIAL_LEAKAGE_OR_DISTRACTOR_FOUND")

        print(f"\n--- AUDIT SUMMARY ---")
        print(f"Positive Queries with Verified Content in DB: {content_supported}/60")
        print(f"Positive Queries with Uncertain / Weak Matches: {uncertain}/60")
        print(f"Confirmed Out-of-Domain True Negatives: {confirmed_neg}/20")
        print(f"Distractor Queries with Potential Matches in DB: {leakage}/20")

        # Print details of any uncertain or leakage items
        if uncertain > 0:
            print(f"\nUncertain Positive Queries:")
            for r in audit_results:
                if r["status"] == "UNCERTAIN_NO_EXACT_CHUNK_MATCH":
                    print(f"  [{r['id']}] {r['expected_subject']} - '{r['query']}'")

        if leakage > 0:
            print(f"\nPotential Leakage in Distractors:")
            for r in audit_results:
                if r["status"] == "POTENTIAL_LEAKAGE_OR_DISTRACTOR_FOUND":
                    print(f"  [{r['id']}] '{r['query']}' -> matched {r['top_matched_chunk']['subject_code']}: {r['top_matched_chunk']['content_snippet']}")

        # Save audit review JSON
        audit_out = pathlib.Path(__file__).resolve().parent / "ground_truth_audit.json"
        with open(audit_out, "w", encoding="utf-8") as f:
            json.dump(audit_results, f, indent=2)
        print(f"\nSaved ground-truth audit details to: {audit_out}")

if __name__ == "__main__":
    asyncio.run(audit_dataset())
