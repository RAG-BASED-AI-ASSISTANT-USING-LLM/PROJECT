import hashlib
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from app.core.config import Settings, get_settings

logger = logging.getLogger("app.retrieval_validator")

# Stop words excluded when extracting substantive query domain terms
STOP_WORDS: Set[str] = {
    "a", "about", "all", "an", "and", "any", "are", "as", "at", "be", "been", "brief",
    "by", "can", "describe", "detail", "details", "discuss", "do", "does", "example",
    "examples", "explain", "explanation", "for", "from", "give", "how", "i", "in", "is",
    "it", "its", "ktu", "list", "meaning", "me", "note", "notes", "of", "on", "or",
    "overview", "please", "short", "state", "step", "steps", "syllabus", "tell", "the",
    "their", "these", "this", "those", "to", "was", "were", "what", "when", "where",
    "which", "who", "why", "with", "write", "you", "your",
}

GENERIC_ACADEMIC_TERMS = {
    "proof", "process", "processes", "system", "systems", "network", "networks",
    "work", "works", "model", "models", "method", "methods", "analysis",
    "design", "theory", "theories", "structure", "structures", "control",
    "management", "data", "function", "functions", "order", "time", "space",
    "type", "types", "case", "cases", "application", "applications",
    "concept", "concepts", "principle", "principles", "rule", "rules",
    "stage", "stages", "step", "steps", "standard", "standards", "level", "levels",
    "approach", "approaches", "procedure", "procedures", "base", "based",
}


@dataclass
class ValidationResult:
    """Outcome of retrieval relevance validation."""

    is_valid: bool
    accepted_chunks: List[Dict[str, Any]]
    retrieved_count: int
    accepted_count: int
    top_score: float
    rejection_reason: Optional[str] = None
    accepted_sources: List[Dict[str, Any]] = field(default_factory=list)


class RetrievalValidationService:
    """Retrieval validation layer ensuring only sufficiently relevant, grounded academic

    chunks enter the LLM prompt. Prevents hallucinations and generic filler answers.
    """

    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()

    def _extract_substantive_tokens(self, text: str) -> List[str]:
        """Extract substantive domain-specific keywords from text, ignoring generic stop words."""
        if not text:
            return []
        clean = text.lower()
        # Normalize algorithms (A*, A-star)
        clean = re.sub(r"\ba\s*\*|\ba-star\b", " a_star ", clean)
        raw_tokens = re.findall(r"[a-z0-9_]+", clean)
        substantive = [t for t in raw_tokens if len(t) >= 2 and t not in STOP_WORDS]
        return substantive

    def _get_chunk_dedup_key(self, chunk: Dict[str, Any]) -> str:
        """Derive a canonical deduplication key for a chunk."""
        meta = chunk.get("metadata", {})
        doc_id = meta.get("document_id")
        idx = meta.get("chunk_index")
        if doc_id is not None and idx is not None:
            return f"{doc_id}_{idx}"
        chunk_id = chunk.get("id")
        if chunk_id:
            return str(chunk_id)
        # Content hash
        content = (chunk.get("content") or "").strip().lower()
        return hashlib.md5(content[:200].encode("utf-8")).hexdigest()

    def _check_topical_evidence(
        self,
        query_substantive: List[str],
        chunk: Dict[str, Any],
        score: float,
    ) -> Tuple[bool, str]:
        """Verify whether the chunk provides genuine topical evidence for the query.

        Prevents common-word false positives where unrelated documents get retrieved
        merely because they contain incidental words like 'system', 'organization', or 'process'.
        Distinguishes single generic term overlap from genuine multi-term semantic topic support.
        """
        if not query_substantive:
            # If query has no substantive words, rely on score
            return True, "no_substantive_tokens"

        content = (chunk.get("content") or "").lower()
        meta = chunk.get("metadata", {})
        searchable_meta = " ".join(
            str(meta.get(k, "")).lower()
            for k in ("subject_code", "subject_name", "subject", "module", "topic")
        )
        searchable_text = f"{searchable_meta} {content}"
        chunk_tokens = set(self._extract_substantive_tokens(searchable_text))

        unique_query = list(dict.fromkeys(query_substantive))
        num_terms = len(unique_query)

        matched = [
            token for token in unique_query
            if token in chunk_tokens or bool(re.search(rf"\b{re.escape(token)}", searchable_text))
        ]
        num_matched = len(matched)
        coverage = num_matched / num_terms if num_terms > 0 else 1.0

        # If zero substantive query keywords appear in chunk or its metadata, it is irrelevant
        if num_matched == 0:
            return False, "zero_query_keyword_overlap"

        # Multi-term query (3+ substantive terms) matching only a single generic/common term:
        # e.g. 'Explain blockchain proof of work consensus' (4 terms) matching only 'proof' or 'work'
        # e.g. 'Explain process scheduling in operating systems' (4 terms) matching only 'process'
        # A single generic academic word overlap cannot ground an unrelated multi-concept question.
        if num_terms >= 3 and num_matched == 1:
            only_term = matched[0]
            if only_term in GENERIC_ACADEMIC_TERMS:
                return False, f"generic_single_term_match_{only_term}_coverage_{coverage:.2f}"
            if score < 0.82:
                return False, f"insufficient_term_coverage_{coverage:.2f}_score_{score:.2f}"

        # Multi-term query (4+ terms) with low coverage (< 50%) and moderate score:
        # e.g. 4 terms where only 1 or 2 generic terms matched without core topic keywords
        if num_terms >= 4 and coverage < 0.50 and score < 0.80:
            return False, f"low_coverage_multi_term_{coverage:.2f}_score_{score:.2f}"

        # Multi-term query (3+ terms) with low coverage (< 40%) and moderate score:
        if num_terms >= 3 and coverage < 0.40 and score < 0.70:
            return False, f"insufficient_term_coverage_{coverage:.2f}"

        # High confidence direct vector/hybrid match:
        if score >= 0.75:
            return True, f"high_score_{score:.2f}"

        return True, f"coverage_{coverage:.2f}"

    def validate(
        self,
        retrieved_chunks: List[Dict[str, Any]],
        query: str,
        student_branch: Optional[str] = None,
        student_semester: Optional[str] = None,
        min_score: Optional[float] = None,
        min_results: Optional[int] = None,
        max_context_chunks: Optional[int] = None,
    ) -> ValidationResult:
        """Validate retrieved academic chunks for strict RAG grounding.

        Args:
            retrieved_chunks: Candidate chunks from HybridRetrievalService.
            query: User's question or resolved multi-turn search query.
            student_branch: Student profile branch (e.g. 'CSE').
            student_semester: Student profile semester (e.g. 'S7').
            min_score: Minimum relevance score threshold (default from settings).
            min_results: Minimum accepted results threshold (default from settings).
            max_context_chunks: Maximum chunks allowed into LLM prompt (default from settings).

        Returns:
            ValidationResult containing validation status, accepted chunks, and diagnostics.
        """
        threshold = min_score if min_score is not None else self.settings.RETRIEVAL_MIN_SCORE
        required_results = min_results if min_results is not None else self.settings.RETRIEVAL_MIN_RESULTS
        max_chunks = max_context_chunks if max_context_chunks is not None else self.settings.RETRIEVAL_MAX_CONTEXT_CHUNKS

        retrieved_count = len(retrieved_chunks) if retrieved_chunks else 0

        # Handle empty retrieval
        if not retrieved_chunks:
            logger.info(
                f"Retrieval Validation: query='{query}' | retrieved_count=0 | "
                f"accepted_count=0 | top_score=0.0 | is_valid=False (reason: no_chunks_retrieved)"
            )
            return ValidationResult(
                is_valid=False,
                accepted_chunks=[],
                retrieved_count=0,
                accepted_count=0,
                top_score=0.0,
                rejection_reason="no_chunks_retrieved",
                accepted_sources=[],
            )

        top_score = max((float(c.get("score", 0.0)) for c in retrieved_chunks), default=0.0)

        # 1. Deduplication (preserving highest score per unique chunk)
        dedup_map: Dict[str, Dict[str, Any]] = {}
        for chunk in retrieved_chunks:
            key = self._get_chunk_dedup_key(chunk)
            existing = dedup_map.get(key)
            if existing is None or float(chunk.get("score", 0.0)) > float(existing.get("score", 0.0)):
                dedup_map[key] = chunk

        unique_chunks = list(dedup_map.values())
        unique_chunks.sort(key=lambda x: float(x.get("score", 0.0)), reverse=True)

        query_tokens = self._extract_substantive_tokens(query)

        # 2. Quality and relevance filtering
        accepted: List[Dict[str, Any]] = []
        for chunk in unique_chunks:
            score = float(chunk.get("score", 0.0))

            # Must satisfy minimum relevance score
            if score < threshold:
                continue

            # Must satisfy topical evidence check (Test D & Section 6)
            is_evidential, reason = self._check_topical_evidence(query_tokens, chunk, score)
            if not is_evidential:
                logger.debug(
                    f"Chunk rejected by topical evidence check: score={score}, reason={reason}, "
                    f"subject={chunk.get('metadata', {}).get('subject')}"
                )
                continue

            # STAIR metadata semester compatibility check
            meta = chunk.get("metadata", {})
            chunk_sem = str(meta.get("semester", "")).strip().upper()
            if student_semester and chunk_sem:
                # If student semester is specified and chunk has a conflicting semester, penalize/skip
                # unless subject is marked common or module is foundational
                if chunk_sem != student_semester.strip().upper():
                    # If score is not overwhelmingly high (>0.80), reject mismatched semester
                    if score < 0.80:
                        logger.debug(
                            f"Chunk rejected due to semester mismatch: student={student_semester}, chunk={chunk_sem}"
                        )
                        continue

            accepted.append(chunk)

        # Respect maximum context limit
        accepted = accepted[:max_chunks]
        accepted_count = len(accepted)
        is_valid = accepted_count >= required_results and top_score >= threshold

        rejection_reason = None
        if not is_valid:
            if top_score < threshold:
                rejection_reason = f"top_score_{top_score:.4f}_below_threshold_{threshold:.4f}"
            else:
                rejection_reason = f"accepted_count_{accepted_count}_below_min_results_{required_results}"

        # Build diagnostic sources summary (no sensitive info)
        accepted_sources: List[Dict[str, Any]] = []
        for c in accepted:
            m = c.get("metadata", {})
            entry = {
                "subject": m.get("subject_code") or m.get("subject") or "N/A",
                "module": m.get("module"),
                "page": m.get("page_number"),
                "score": c.get("score"),
            }
            if m.get("slide_number") is not None:
                entry["slide"] = m.get("slide_number")
            accepted_sources.append(entry)

        # Secure internal logging for administrators / developers only (Section 8 & 9)
        logger.info(
            f"Retrieval Validation: query='{query}' | "
            f"retrieved_count={retrieved_count} | "
            f"accepted_count={accepted_count} | "
            f"top_score={round(top_score, 4)} | "
            f"accepted_sources={accepted_sources} | "
            f"is_valid={is_valid}"
            + (f" (reason: {rejection_reason})" if not is_valid else "")
        )

        return ValidationResult(
            is_valid=is_valid,
            accepted_chunks=accepted,
            retrieved_count=retrieved_count,
            accepted_count=accepted_count,
            top_score=round(top_score, 4),
            rejection_reason=rejection_reason,
            accepted_sources=accepted_sources,
        )


_retrieval_validator: Optional[RetrievalValidationService] = None


def get_retrieval_validator() -> RetrievalValidationService:
    """Retrieve singleton RetrievalValidationService instance."""
    global _retrieval_validator
    if _retrieval_validator is None:
        _retrieval_validator = RetrievalValidationService()
    return _retrieval_validator
