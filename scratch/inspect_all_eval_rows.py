import asyncio
import os
import sys
import pathlib

backend_dir = pathlib.Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from sqlalchemy import select
from app.db.session import async_session_factory
from app.db.models.rag_evaluation import RAGEvaluation

async def main():
    async with async_session_factory() as db:
        stmt = select(RAGEvaluation).order_by(RAGEvaluation.created_at.asc())
        records = (await db.execute(stmt)).scalars().all()
        print(f"Total RAGEvaluation records: {len(records)}")
        for i, r in enumerate(records, 1):
            print(f"[{i:02d}] query='{r.query}' | status={r.grounding_status} | top_score={r.top_score} | suff={r.retrieval_sufficient} | subjs={r.retrieved_subjects} | doc_ids={len(r.retrieved_document_ids or [])} | chunk_ids={len(r.retrieved_chunk_ids or [])}")

if __name__ == "__main__":
    asyncio.run(main())
