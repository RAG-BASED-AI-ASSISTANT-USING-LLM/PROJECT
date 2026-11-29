import asyncio
import os
import sys

import pathlib
backend_dir = pathlib.Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))
if "." not in sys.path:
    sys.path.insert(0, ".")


from sqlalchemy import select, func
from app.db.session import async_session_factory
from app.db.models.rag_evaluation import RAGEvaluation, RAGBenchmarkItem
from app.db.models.subject import Subject
from app.db.models.academic_document import AcademicDocument
from app.db.models.document_chunk import DocumentChunk
from app.services.qdrant import get_qdrant_service

async def main():
    print("=== INSPECTING DATABASE & RAG DATA ===")
    async with async_session_factory() as db:
        # 1. Subjects
        subjs = (await db.execute(select(Subject))).scalars().all()
        print(f"\n1. Subjects ({len(subjs)} total):")
        for s in subjs:
            print(f"   [{s.code}] {s.name} (Semester: {s.semester}, Branch: {s.branch})")

        # 2. Documents
        docs = (await db.execute(select(AcademicDocument))).scalars().all()
        print(f"\n2. Academic Documents ({len(docs)} total):")
        for d in docs[:10]:
            print(f"   id={d.id} | title='{d.title}' | type={d.document_type}")

        # 3. Document chunks
        chunk_count = (await db.execute(select(func.count(DocumentChunk.id)))).scalar() or 0
        print(f"\n3. Document Chunks count: {chunk_count}")

        # 4. RAGEvaluation records
        eval_count = (await db.execute(select(func.count(RAGEvaluation.id)))).scalar() or 0
        print(f"\n4. RAGEvaluation count: {eval_count}")
        if eval_count > 0:
            eval_records = (await db.execute(select(RAGEvaluation).order_by(RAGEvaluation.created_at.desc()).limit(15))).scalars().all()
            for r in eval_records:
                print(f"   id={r.id} | status={r.grounding_status} | top_score={r.top_score} | chunks={r.retrieved_chunk_count} | query='{r.query}'")
            
            # Aggregate stats
            avg_score = (await db.execute(select(func.avg(RAGEvaluation.top_score)))).scalar()
            print(f"   Average top_score across all records: {avg_score}")

        # 5. RAGBenchmarkItem records
        bench_count = (await db.execute(select(func.count(RAGBenchmarkItem.id)))).scalar() or 0
        print(f"\n5. RAGBenchmarkItem count: {bench_count}")
        if bench_count > 0:
            bench_items = (await db.execute(select(RAGBenchmarkItem))).scalars().all()
            for b in bench_items:
                print(f"   id={b.id} | active={b.is_active} | subj={b.expected_subject_code} | q='{b.question}' | ans='{b.expected_answer}'")

    # 6. Qdrant
    try:
        qdrant = get_qdrant_service()
        coll_info = qdrant.client.get_collection(qdrant.collection_name)
        print(f"\n6. Qdrant Collection '{qdrant.collection_name}': points_count={coll_info.points_count}")
    except Exception as e:
        print(f"\n6. Qdrant error: {e}")

if __name__ == "__main__":
    asyncio.run(main())
