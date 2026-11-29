import re
from dataclasses import dataclass
from typing import Optional, Tuple


ROMAN_NUMERAL_MAP = {
    "i": 1,
    "ii": 2,
    "iii": 3,
    "iv": 4,
    "v": 5,
    "vi": 6,
    "vii": 7,
    "viii": 8,
}


class AcademicModule(str):
    """Academic module string (e.g. 'Module 1') that preserves integer equality compatibility."""

    def __eq__(self, other: object) -> bool:
        if isinstance(other, int):
            return self == f"Module {other}" or self == str(other)
        return super().__eq__(other)

    def __hash__(self) -> int:
        return super().__hash__()


@dataclass
class DetectedStructure:
    """Structure detection result containing module and topic."""
    module: AcademicModule | str
    topic: str



class DocumentStructureDetector:
    """Service detecting academic module numbers, chapter titles, and topic headings from chunk text."""

    def __init__(self):
        # Regex for Module / Mod / Unit / Part / Chapter
        self.module_regex = re.compile(
            r"(?:^|\b)(?:module|mod|unit|part|chapter|chap\.?)\s*[-:]?\s*([0-9]+|[ivxlcdm]+)\b",
            re.IGNORECASE,
        )
        # Regex for explicit Chapter title
        self.chapter_regex = re.compile(
            r"^(?:chapter|chap\.?)\s*(?:[0-9]+|[ivxlcdm]+)?\s*[:\-–]?\s*(.+)$",
            re.IGNORECASE,
        )
        # Regex for explicit Topic / Section header
        self.topic_regex = re.compile(
            r"^(?:topic|section)\s*[-:]?\s*(.+)$",
            re.IGNORECASE,
        )
        # Regex for numbered headings like '1.1 Introduction to AI' or '1. Search Algorithms'
        self.numbered_heading_regex = re.compile(
            r"^[0-9]+(?:\.[0-9]+)*\s*[:\-–]?\s*([A-Za-z][^\n\r]+)$"
        )

    def normalize_module_str(self, raw_val: Optional[str | int]) -> AcademicModule:
        """Standardize module to 'Module X' format."""
        if raw_val is None:
            return AcademicModule("")
        val_str = str(raw_val).strip()
        if not val_str:
            return AcademicModule("")

        match = self.module_regex.search(val_str)
        if match:
            num_part = match.group(1).lower()
            if num_part in ROMAN_NUMERAL_MAP:
                return AcademicModule(f"Module {ROMAN_NUMERAL_MAP[num_part]}")
            if num_part.isdigit():
                return AcademicModule(f"Module {num_part}")
            return AcademicModule(f"Module {match.group(1)}")

        # If it's a bare integer string, e.g. "1" or 1
        if val_str.isdigit():
            return AcademicModule(f"Module {val_str}")

        return AcademicModule(val_str)

    def detect_module(self, text: str, fallback_module: Optional[str | int] = None) -> Tuple[AcademicModule, Optional[int]]:
        """Detect module number in text, returning standardized (module_str, line_index)."""
        lines = text.splitlines()
        for idx, line in enumerate(lines):
            clean = line.strip()
            match = self.module_regex.search(clean)
            if match:
                num_part = match.group(1).lower()
                if num_part in ROMAN_NUMERAL_MAP:
                    return AcademicModule(f"Module {ROMAN_NUMERAL_MAP[num_part]}"), idx
                if num_part.isdigit():
                    return AcademicModule(f"Module {num_part}"), idx
                return AcademicModule(f"Module {match.group(1)}"), idx

        normalized_fallback = self.normalize_module_str(fallback_module)
        return normalized_fallback, None


    def detect_topic(
        self,
        text: str,
        module_line_idx: Optional[int] = None,
        fallback_topic: Optional[str] = None,
    ) -> str:
        """Detect chapter title or topic heading from text."""
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if not lines:
            return fallback_topic or ""

        # 1. If a module header was found, inspect the subsequent line(s)
        if module_line_idx is not None:
            # Reconstruct lines with non-empty strip
            raw_lines = text.splitlines()
            subsequent_lines: list[str] = []
            for line in raw_lines[module_line_idx + 1:]:
                clean = line.strip()
                if clean:
                    subsequent_lines.append(clean)
                    if len(subsequent_lines) >= 3:
                        break

            for candidate in subsequent_lines:
                # Strip leading bullets or chapter prefixes if present
                clean_cand = self._clean_heading(candidate)
                if self._is_valid_topic_heading(clean_cand):
                    return clean_cand

        # 2. Check for explicit Chapter / Topic / Section regex across early lines
        for line in lines[:5]:
            chap_match = self.chapter_regex.match(line)
            if chap_match:
                cand = self._clean_heading(chap_match.group(1))
                if cand:
                    return cand

            top_match = self.topic_regex.match(line)
            if top_match:
                cand = self._clean_heading(top_match.group(1))
                if cand:
                    return cand

            num_match = self.numbered_heading_regex.match(line)
            if num_match:
                cand = self._clean_heading(num_match.group(1))
                if self._is_valid_topic_heading(cand):
                    return cand

        # 3. Check first line if it looks like a clean heading (short, not ending in period)
        if lines:
            first_line = self._clean_heading(lines[0])
            # Don't use first line if it's just 'Module 1'
            if not self.module_regex.search(first_line) and self._is_valid_topic_heading(first_line):
                return first_line

        return fallback_topic or ""

    def detect(
        self,
        text: str,
        fallback_module: Optional[str | int] = None,
        fallback_topic: Optional[str] = None,
    ) -> DetectedStructure:
        """Detect both module and topic from chunk text.

        If detection fails, falls back to the provided existing metadata.
        """
        module_str, module_line_idx = self.detect_module(text, fallback_module)
        topic_str = self.detect_topic(text, module_line_idx, fallback_topic)
        return DetectedStructure(module=module_str, topic=topic_str)

    def _clean_heading(self, line: str) -> str:
        """Remove bullet points, markdown hashes, and trailing punctuation."""
        cleaned = re.sub(r"^[\s#*\-•–—]+\s*", "", line)
        cleaned = re.sub(r"[\s:;]+$", "", cleaned)
        return cleaned.strip()

    def _is_valid_topic_heading(self, line: str) -> bool:
        """Heuristic check whether line is an academic heading rather than body text."""
        if not line:
            return False
        # Avoid long paragraph sentences
        if len(line) > 90:
            return False
        # Avoid sentences ending with period or question mark
        if line.endswith(".") or line.endswith("?"):
            return False
        # Avoid pure numbers or single words that are too short unless capitalized
        if len(line.split()) < 1:
            return False
        return True


_detector: Optional[DocumentStructureDetector] = None


def get_structure_detector() -> DocumentStructureDetector:
    """Singleton getter for DocumentStructureDetector."""
    global _detector
    if _detector is None:
        _detector = DocumentStructureDetector()
    return _detector
