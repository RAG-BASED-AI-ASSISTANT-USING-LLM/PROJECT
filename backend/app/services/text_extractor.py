import abc
import io
import re
import unicodedata
import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from pypdf import PdfReader
from pypdf.errors import PdfReadError

logger = logging.getLogger("app.text_extractor")


class TextExtractionError(Exception):
    """Raised when document text extraction fails due to format, corruption, or encryption."""
    pass


@dataclass
class ExtractedPage:
    page_number: int  # 1-indexed (equivalent to slide_number for presentations)
    text: str
    char_count: int
    title: Optional[str] = None
    slide_number: Optional[int] = None

    def __post_init__(self):
        if self.slide_number is None:
            self.slide_number = self.page_number


# Alias for explicit presentation nomenclature
ExtractedSlide = ExtractedPage


@dataclass
class ExtractionResult:
    total_pages: int
    pages: List[ExtractedPage]
    full_text: str
    is_empty: bool
    source_type: str = "pdf"


def clean_text(text: str) -> str:
    """Normalize and clean extracted text.

    - Normalizes unicode (NFKC)
    - Removes non-printable / control characters (except newline, carriage return, tab)
    - Normalizes carriage returns and multiple spaces
    - Normalizes paragraphs while retaining readable structure
    """
    if not text:
        return ""

    # Normalize unicode representations
    text = unicodedata.normalize("NFKC", text)

    # Filter out control characters except standard whitespace characters (\n, \r, \t)
    text = "".join(ch for ch in text if ch in ("\n", "\r", "\t") or (ch >= " " and unicodedata.category(ch)[0] != "C"))

    # Convert \r\n to \n
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    # Replace runs of horizontal tabs and spaces with a single space
    text = re.sub(r"[ \t]+", " ", text)

    # Replace 3 or more consecutive newlines with double newline (paragraph break)
    text = re.sub(r"\n{3,}", "\n\n", text)

    # Strip whitespace on each line
    lines = [line.strip() for line in text.split("\n")]
    cleaned = "\n".join(lines).strip()

    return cleaned


class DocumentTextExtractor(abc.ABC):
    """Abstract base class for document text extractors (PDF, PPTX)."""

    @abc.abstractmethod
    def extract_from_bytes(self, content_bytes: bytes) -> ExtractionResult:
        """Extract text from raw file bytes."""
        raise NotImplementedError


class PDFTextExtractor(DocumentTextExtractor):
    """Modular PDF text extraction service with page-level tracking and cleaning."""

    def __init__(self, settings: Optional[Any] = None):
        self._settings = settings

    @property
    def settings(self) -> Any:
        if self._settings is None:
            from app.core.config import get_settings
            self._settings = get_settings()
        return self._settings

    def extract_from_bytes(self, pdf_bytes: bytes) -> ExtractionResult:
        """Extract text from raw PDF bytes.

        Args:
            pdf_bytes: Raw bytes of the PDF file.

        Returns:
            ExtractionResult containing structured page texts and combined cleaned text.

        Raises:
            TextExtractionError: If PDF is invalid, corrupted, encrypted, or cannot be parsed.
        """
        if not pdf_bytes:
            raise TextExtractionError("Cannot extract text: PDF byte content is empty (0 bytes)")

        try:
            stream = io.BytesIO(pdf_bytes)
            reader = PdfReader(stream)
        except PdfReadError as err:
            logger.error(f"PdfReadError parsing document: {err}")
            raise TextExtractionError(f"Corrupted or invalid PDF format: {err}") from err
        except Exception as err:
            logger.error(f"Unexpected error initializing PdfReader: {err}")
            raise TextExtractionError(f"Failed to read PDF document: {err}") from err

        if reader.is_encrypted:
            try:
                # Attempt empty password decryption if applicable
                decrypted = reader.decrypt("")
                if decrypted == 0:
                    raise TextExtractionError("PDF is password-protected or encrypted; unable to extract text")
            except Exception as err:
                raise TextExtractionError(f"PDF is encrypted: {err}") from err

        total_pages = len(reader.pages)
        if total_pages == 0:
            raise TextExtractionError("PDF document contains 0 pages")

        extracted_pages: List[ExtractedPage] = []
        combined_texts: List[str] = []

        for idx, page in enumerate(reader.pages):
            page_num = idx + 1
            try:
                raw_text = page.extract_text() or ""
                cleaned = clean_text(raw_text)
                extracted_pages.append(
                    ExtractedPage(
                        page_number=page_num,
                        text=cleaned,
                        char_count=len(cleaned),
                    )
                )
                if cleaned:
                    combined_texts.append(cleaned)
            except Exception as page_err:
                logger.warning(f"Error extracting text from page {page_num}: {page_err}")
                extracted_pages.append(
                    ExtractedPage(
                        page_number=page_num,
                        text="",
                        char_count=0,
                    )
                )

        full_text = "\n\n".join(combined_texts).strip()
        is_empty = len(full_text) == 0

        logger.info(
            f"Native PDF extraction: {len(full_text)} characters across {total_pages} pages "
            f"({len(combined_texts)} pages contained extractable text)"
        )

        return ExtractionResult(
            total_pages=total_pages,
            pages=extracted_pages,
            full_text=full_text,
            is_empty=is_empty,
            source_type="pdf",
        )


class PPTXTextExtractor(DocumentTextExtractor):
    """Production PPTX text extraction service preserving slide structure, titles, tables, and notes."""

    def _extract_shape_text(self, shape: Any) -> List[str]:
        """Extract lines of text from a shape, table, or group shape."""
        lines: List[str] = []

        # 1. Group shape: recurse through children
        if hasattr(shape, "shapes"):
            try:
                for child in shape.shapes:
                    lines.extend(self._extract_shape_text(child))
            except Exception as exc:
                logger.debug(f"Error inspecting group subshape: {exc}")
            return lines

        # 2. Table: extract structured rows
        if getattr(shape, "has_table", False):
            try:
                for row in shape.table.rows:
                    row_cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                    if row_cells:
                        lines.append(" | ".join(row_cells))
            except Exception as exc:
                logger.debug(f"Error extracting table text: {exc}")
            return lines

        # 3. Text frame: extract paragraphs & bullet text
        if getattr(shape, "has_text_frame", False):
            try:
                for paragraph in shape.text_frame.paragraphs:
                    p_text = paragraph.text.strip()
                    if p_text:
                        lines.append(p_text)
            except Exception as exc:
                logger.debug(f"Error extracting text frame: {exc}")
            return lines

        return lines

    def extract_from_bytes(self, pptx_bytes: bytes) -> ExtractionResult:
        """Extract text from raw PPTX bytes preserving slide boundaries.

        Args:
            pptx_bytes: Raw bytes of the PPTX presentation file.

        Returns:
            ExtractionResult containing structured slide texts and combined cleaned text.

        Raises:
            TextExtractionError: If PPTX is invalid, corrupted, or contains 0 slides.
        """
        if not pptx_bytes:
            raise TextExtractionError("Cannot extract text: PPTX byte content is empty (0 bytes)")

        try:
            import pptx
            from pptx import Presentation
        except ImportError as err:
            logger.error(f"python-pptx is not installed: {err}")
            raise TextExtractionError("python-pptx library is missing; unable to process PPTX files") from err

        try:
            stream = io.BytesIO(pptx_bytes)
            prs = Presentation(stream)
        except Exception as err:
            logger.error(f"Error parsing PPTX presentation: {err}")
            raise TextExtractionError(f"Corrupted or invalid PPTX format: {err}") from err

        total_slides = len(prs.slides)
        if total_slides == 0:
            raise TextExtractionError("PPTX presentation contains 0 slides")

        extracted_slides: List[ExtractedPage] = []
        combined_texts: List[str] = []

        for idx, slide in enumerate(prs.slides):
            slide_num = idx + 1
            slide_title = ""
            body_parts: List[str] = []

            # 1. Extract slide title
            try:
                if slide.shapes.title and hasattr(slide.shapes.title, "text"):
                    slide_title = slide.shapes.title.text.strip()
            except Exception:
                slide_title = ""

            # 2. Extract shape text & tables
            for shape in slide.shapes:
                # Skip title shape if already captured as slide title
                if slide.shapes.title and shape == slide.shapes.title:
                    continue

                extracted = self._extract_shape_text(shape)
                if extracted:
                    body_parts.extend(extracted)

            # Fallback title if title shape was empty but body has text
            if not slide_title and body_parts:
                first_line = body_parts[0].strip()
                if len(first_line) <= 80 and not first_line.endswith("."):
                    slide_title = first_line
                    body_parts = body_parts[1:]

            # 3. Extract speaker notes
            notes_text = ""
            try:
                if slide.has_notes_slide and slide.notes_slide and slide.notes_slide.notes_text_frame:
                    notes_raw = slide.notes_slide.notes_text_frame.text.strip()
                    # Filter out purely slide number placeholder repetition if present
                    if notes_raw and notes_raw != str(slide_num):
                        notes_text = notes_raw
            except Exception as note_err:
                logger.debug(f"Error extracting notes from slide {slide_num}: {note_err}")

            # 4. Build standard internal representation preserving slide boundaries
            # Format:
            # Slide N:
            # Title: ...
            # Content: ...
            slide_blocks: List[str] = [f"Slide {slide_num}:"]
            if slide_title:
                slide_blocks.append(f"Title: {slide_title}")
            
            content_str = "\n".join(body_parts).strip()
            if content_str:
                slide_blocks.append(f"Content:\n{content_str}")
            
            if notes_text:
                slide_blocks.append(f"Notes:\n{notes_text}")

            slide_raw = "\n".join(slide_blocks)
            slide_cleaned = clean_text(slide_raw)

            # Check if slide has actual content beyond just the 'Slide N:' header
            has_substance = bool(slide_title or content_str or notes_text)
            char_count = len(slide_cleaned) if has_substance else 0
            stored_text = slide_cleaned if has_substance else ""

            extracted_slides.append(
                ExtractedPage(
                    page_number=slide_num,
                    slide_number=slide_num,
                    title=slide_title or None,
                    text=stored_text,
                    char_count=char_count,
                )
            )

            if stored_text:
                combined_texts.append(stored_text)

        full_text = "\n\n".join(combined_texts).strip()
        is_empty = len(full_text) == 0

        logger.info(
            f"Extracted {len(full_text)} characters across {total_slides} slides "
            f"({len(combined_texts)} slides contained extractable text)"
        )

        return ExtractionResult(
            total_pages=total_slides,
            pages=extracted_slides,
            full_text=full_text,
            is_empty=is_empty,
            source_type="pptx",
        )


_pdf_extractor: Optional[PDFTextExtractor] = None
_pptx_extractor: Optional[PPTXTextExtractor] = None


def get_pdf_extractor(settings: Optional[Any] = None) -> PDFTextExtractor:
    """Singleton getter for PDFTextExtractor."""
    global _pdf_extractor
    if _pdf_extractor is None or settings is not None:
        _pdf_extractor = PDFTextExtractor(settings=settings)
    return _pdf_extractor


def get_pptx_extractor() -> PPTXTextExtractor:
    """Singleton getter for PPTXTextExtractor."""
    global _pptx_extractor
    if _pptx_extractor is None:
        _pptx_extractor = PPTXTextExtractor()
    return _pptx_extractor


def get_text_extractor(file_name: str) -> DocumentTextExtractor:
    """Factory retrieving the appropriate DocumentTextExtractor based on file extension."""
    if file_name and file_name.lower().endswith(".pptx"):
        return get_pptx_extractor()
    return get_pdf_extractor()

