import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("app.services.question_quality")

# Category Constants for Academic Quality Gate
CATEGORY_DOCUMENT_METADATA = "DOCUMENT_METADATA"
CATEGORY_COURSE_METADATA = "COURSE_METADATA"
CATEGORY_ADMINISTRATIVE_CONTENT = "ADMINISTRATIVE_CONTENT"
CATEGORY_SYLLABUS_STRUCTURE = "SYLLABUS_STRUCTURE"
CATEGORY_TEXTBOOK_METADATA = "TEXTBOOK_METADATA"
CATEGORY_SLIDE_STRUCTURE = "SLIDE_STRUCTURE"
CATEGORY_NON_TECHNICAL_FACT = "NON_TECHNICAL_FACT"
CATEGORY_TRIVIAL_RECALL = "TRIVIAL_RECALL"
CATEGORY_INSUFFICIENT_GROUNDING = "INSUFFICIENT_GROUNDING"
CATEGORY_LOW_CONCEPTUAL_VALUE = "LOW_CONCEPTUAL_VALUE"

# Generic Rejection Patterns Tagged by Academic Quality Gate Category
REJECTION_PATTERNS = [
    # -------------------------------------------------------------
    # 1. TEXTBOOK_METADATA: Authors, titles, publishers, editions
    # -------------------------------------------------------------
    (
        re.compile(
            r"\b(?:who\s+(?:is|are)\s+the\s+)?(?:author|authors|editor|editors|writer|writers)\s+of\s+(?:the\s+)?(?:prescribed|recommended|reference)?\s*(?:textbook|book|text)\b",
            re.IGNORECASE,
        ),
        f"[{CATEGORY_TEXTBOOK_METADATA}] Asks for author(s) of prescribed textbook instead of testing subject knowledge.",
    ),
    (
        re.compile(
            r"\b(?:prescribed|recommended|reference)\s+(?:textbook|book|text|reading)s?\b",
            re.IGNORECASE,
        ),
        f"[{CATEGORY_TEXTBOOK_METADATA}] Questions citing prescribed/reference textbooks evaluate document bibliographic metadata.",
    ),
    (
        re.compile(
            r"\b(?:textbook|reference\s+book)\s*(?:author|title|edition|publisher|name|year)\b",
            re.IGNORECASE,
        ),
        f"[{CATEGORY_TEXTBOOK_METADATA}] Asks about textbook title, author, edition, or publisher.",
    ),
    (
        re.compile(
            r"\bwho\s+(?:wrote|authored|published|prescribed)\s+(?:the\s+)?(?:textbook|book|prescribed\s+text|syllabus\s+text)\b",
            re.IGNORECASE,
        ),
        f"[{CATEGORY_TEXTBOOK_METADATA}] Asks who wrote/authored/published the textbook.",
    ),
    (
        re.compile(
            r"\b(?:which\s+edition|edition\s+number|published\s+by|publisher\s+of)\b",
            re.IGNORECASE,
        ),
        f"[{CATEGORY_TEXTBOOK_METADATA}] Asks for textbook edition number or publisher.",
    ),
    (
        re.compile(
            r"\b(?:isbn|publication\s+year|year\s+of\s+publication)\b",
            re.IGNORECASE,
        ),
        f"[{CATEGORY_TEXTBOOK_METADATA}] Asks for ISBN or publication year bibliographic metadata.",
    ),
    (
        re.compile(
            r"\bauthors?\s+of\s+(?:the\s+)?(?:prescribed\s+)?(?:textbook|book)\b",
            re.IGNORECASE,
        ),
        f"[{CATEGORY_TEXTBOOK_METADATA}] Evaluates textbook authorship instead of engineering concepts.",
    ),

    # -------------------------------------------------------------
    # 2. COURSE_METADATA: Subject codes, titles, COs, POs, mapping
    # -------------------------------------------------------------
    (
        re.compile(r"\b(?:what\s+is\s+the|which)\s+(?:subject|course)\s*(?:code|number)\b", re.IGNORECASE),
        f"[{CATEGORY_COURSE_METADATA}] Asks for subject code/number instead of an academic concept.",
    ),
    (
        re.compile(r"\b(?:subject|course)\s+code\b", re.IGNORECASE),
        f"[{CATEGORY_COURSE_METADATA}] Mentions subject/course code query.",
    ),
    (
        re.compile(r"\b(?:main\s+)?(?:subject|course)\s*(?:title|name)\s+(?:for|of)\b", re.IGNORECASE),
        f"[{CATEGORY_COURSE_METADATA}] Asks for subject title/name instead of an academic concept.",
    ),
    (
        re.compile(r"\b(?:what\s+is\s+the|which)\s+(?:subject|course)\s*(?:name|title)\b", re.IGNORECASE),
        f"[{CATEGORY_COURSE_METADATA}] Asks for subject/course name instead of an academic concept.",
    ),
    (
        re.compile(r"\bwhich\s+(?:subject|course)\s+is\s+this\b", re.IGNORECASE),
        f"[{CATEGORY_COURSE_METADATA}] Asks which subject/course this is.",
    ),
    (
        re.compile(r"\bwhat\s+does\s+[A-Z]{3}\d{3}\s+stand\s+for\b", re.IGNORECASE),
        f"[{CATEGORY_COURSE_METADATA}] Asks what subject code stands for.",
    ),
    (
        re.compile(r"\bcourse\s+outcomes?\b", re.IGNORECASE),
        f"[{CATEGORY_COURSE_METADATA}] Asks about Course Outcomes (COs) administrative wording instead of technical concepts.",
    ),
    (
        re.compile(r"\bprogram(?:me)?\s+outcomes?\b", re.IGNORECASE),
        f"[{CATEGORY_COURSE_METADATA}] Asks about Program Outcomes (POs) administrative wording instead of technical concepts.",
    ),
    (
        re.compile(r"\bprogram(?:me)?\s+specific\s+outcomes?\b", re.IGNORECASE),
        f"[{CATEGORY_COURSE_METADATA}] Asks about Program Specific Outcomes (PSOs) administrative wording.",
    ),
    (
        re.compile(r"\b\bCO[1-6]\b", re.IGNORECASE),
        f"[{CATEGORY_COURSE_METADATA}] References Course Outcome labels (CO1-CO6).",
    ),
    (
        re.compile(r"\b\bPO[1-9]\b|\bPO1[0-2]\b", re.IGNORECASE),
        f"[{CATEGORY_COURSE_METADATA}] References Program Outcome labels (PO1-PO12).",
    ),
    (
        re.compile(r"\b(?:PO\s*[-/]?\s*CO|CO\s*[-/]?\s*PO)\s*(?:mapping|correlation|matrix|context)\b", re.IGNORECASE),
        f"[{CATEGORY_COURSE_METADATA}] Asks about PO/CO mapping or correlation matrix.",
    ),
    (
        re.compile(r"\bcurriculum\s+mapping\b", re.IGNORECASE),
        f"[{CATEGORY_COURSE_METADATA}] Asks about curriculum mapping metadata.",
    ),
    (
        re.compile(
            r"\bwhich\s+organization\s+defines\s+(?:the\s+)?(?:abstract\s+)?(?:POs?|COs?|outcomes?|framework)\b",
            re.IGNORECASE,
        ),
        f"[{CATEGORY_COURSE_METADATA}] Asks which organization defines POs/COs curriculum framework.",
    ),

    # -------------------------------------------------------------
    # 3. ADMINISTRATIVE_CONTENT: Accreditation, credits, schemes
    # -------------------------------------------------------------
    (
        re.compile(r"\b(?:NBA|NAAC|AICTE|UGC|Board\s+of\s+Studies|Washington\s+Accord)\b", re.IGNORECASE),
        f"[{CATEGORY_ADMINISTRATIVE_CONTENT}] References educational accreditation or regulatory bodies (NBA/NAAC/AICTE).",
    ),
    (
        re.compile(
            r"\bwhich\s+organization\s+(?:defines|prescribes|regulates|accredits|sets|mandates)\b",
            re.IGNORECASE,
        ),
        f"[{CATEGORY_ADMINISTRATIVE_CONTENT}] Asks about administrative/regulatory organizations rather than technical concepts.",
    ),
    (
        re.compile(
            r"\b(?:internal\s+assessment|continuous\s+assessment|end\s+semester\s+exam(?:ination)?)\s*(?:marks?|pattern|weightage|allotment)\b",
            re.IGNORECASE,
        ),
        f"[{CATEGORY_ADMINISTRATIVE_CONTENT}] Asks about marks allotment or evaluation patterns.",
    ),
    (
        re.compile(r"\bacademic\s+(?:branch|semester)\b", re.IGNORECASE),
        f"[{CATEGORY_ADMINISTRATIVE_CONTENT}] Asks about academic branch or semester metadata.",
    ),
    (
        re.compile(r"\bwhich\s+(?:branch|semester)\b", re.IGNORECASE),
        f"[{CATEGORY_ADMINISTRATIVE_CONTENT}] Asks which branch or semester metadata.",
    ),
    (
        re.compile(r"\b(?:how\s+many|number\s+of)\s+credits\b", re.IGNORECASE),
        f"[{CATEGORY_ADMINISTRATIVE_CONTENT}] Asks about course credit hours.",
    ),
    (
        re.compile(r"\b(?:how\s+many|number\s+of)\s+hours?\s+(?:are\s+)?(?:allotted|allocated|per\s+week)\b", re.IGNORECASE),
        f"[{CATEGORY_ADMINISTRATIVE_CONTENT}] Asks about allotted teaching hours.",
    ),
    (
        re.compile(r"\b(?:scheme\s+regulations?|2019\s+scheme|2024\s+scheme)\b", re.IGNORECASE),
        f"[{CATEGORY_ADMINISTRATIVE_CONTENT}] Asks about university scheme regulations.",
    ),
    (
        re.compile(r"\b(?:faculty|college|department|university)\s+(?:name|info|details|information)\b", re.IGNORECASE),
        f"[{CATEGORY_ADMINISTRATIVE_CONTENT}] Asks about college, faculty, or department administrative information.",
    ),

    # -------------------------------------------------------------
    # 4. DOCUMENT_METADATA: Document filename, excerpt, layout
    # -------------------------------------------------------------
    (
        re.compile(r"\b(?:according\s+to|in)\s+(?:the\s+)?(?:excerpt|pdf|pptx|slide|notes\s*document|file|filename|document)\b", re.IGNORECASE),
        f"[{CATEGORY_DOCUMENT_METADATA}] References document file, slide, or excerpt metadata.",
    ),
    (
        re.compile(r"\b(?:file|document)\s*name\b", re.IGNORECASE),
        f"[{CATEGORY_DOCUMENT_METADATA}] Asks about filename or document metadata.",
    ),
    (
        re.compile(r"\bwhich\s+(?:document|file|notes\s*file)\s+(?:contains|covers)\b", re.IGNORECASE),
        f"[{CATEGORY_DOCUMENT_METADATA}] Asks which file/document contains a topic.",
    ),
    (
        re.compile(r"\bdocument\s+structure\b", re.IGNORECASE),
        f"[{CATEGORY_DOCUMENT_METADATA}] Asks about document structural format.",
    ),
    (
        re.compile(r"\bstructural\s+breakdown\s+of\s+(?:the\s+)?(?:course|materials?|syllabus|curriculum|document)\b", re.IGNORECASE),
        f"[{CATEGORY_DOCUMENT_METADATA}] Asks about structural breakdown of course materials instead of technical topics.",
    ),
    (
        re.compile(r"\bpage\s*(?:number|\d+)\b", re.IGNORECASE),
        f"[{CATEGORY_DOCUMENT_METADATA}] Asks about document page numbers.",
    ),

    # -------------------------------------------------------------
    # 5. SLIDE_STRUCTURE: Presentation slides, layout, ordering
    # -------------------------------------------------------------
    (
        re.compile(r"\bslide\s*(?:number|\d+)\b", re.IGNORECASE),
        f"[{CATEGORY_SLIDE_STRUCTURE}] Asks about slide numbers.",
    ),
    (
        re.compile(r"\bwhich\s+slide\s+(?:covers|introduces|presents|shows|contains|deals)\b", re.IGNORECASE),
        f"[{CATEGORY_SLIDE_STRUCTURE}] Asks which presentation slide covers a topic.",
    ),
    (
        re.compile(r"\bon\s+slide\s*\d+\b", re.IGNORECASE),
        f"[{CATEGORY_SLIDE_STRUCTURE}] References content on a specific slide number.",
    ),

    # -------------------------------------------------------------
    # 6. SYLLABUS_STRUCTURE: Module numbers, sequence, "what follows"
    # -------------------------------------------------------------
    (
        re.compile(r"\b(?:what\s+(?:is|are)|which\s+topics?\s+are)\s+(?:covered|included|listed)\s+in\s+module\b", re.IGNORECASE),
        f"[{CATEGORY_SYLLABUS_STRUCTURE}] Asks what topics are covered/listed in a module.",
    ),
    (
        re.compile(r"\bwhich\s+module\s+(?:covers|contains|includes|introduces|deals\s+with|is\s+this)\b", re.IGNORECASE),
        f"[{CATEGORY_SYLLABUS_STRUCTURE}] Asks which module covers a topic instead of evaluating understanding of the topic.",
    ),
    (
        re.compile(r"\bwhat\s+is\s+(?:the\s+)?module\s*(?:number|name|title)\b", re.IGNORECASE),
        f"[{CATEGORY_SYLLABUS_STRUCTURE}] Asks for module number, name, or title.",
    ),
    (
        re.compile(r"\bmodule\s*\d*\s*(?:covers|includes|contains)\b.*?\b(?:true|false)\b", re.IGNORECASE),
        f"[{CATEGORY_SYLLABUS_STRUCTURE}] Tests module coverage existence rather than a technical concept.",
    ),
    (
        re.compile(r"\b(?:mentioned|listed|stated)\s+in\s+(?:the\s+)?(?:module\s*\d*|syllabus|notes\s*syllabus)\b", re.IGNORECASE),
        f"[{CATEGORY_SYLLABUS_STRUCTURE}] Tests presence in syllabus/notes rather than technical understanding.",
    ),
    (
        re.compile(r"\bname\s+(?:two|three|\d+|some)\s+.*?\b(?:mentioned|listed)\s+in\s+(?:the\s+)?module\b", re.IGNORECASE),
        f"[{CATEGORY_SYLLABUS_STRUCTURE}] Asks to list items mentioned in a module syllabus rather than explaining concepts.",
    ),
    (
        re.compile(r"\b(?:as\s+per|according\s+to)\s+(?:the\s+)?(?:syllabus|curriculum)\b", re.IGNORECASE),
        f"[{CATEGORY_SYLLABUS_STRUCTURE}] Asks about syllabus structure rather than technical concept.",
    ),
    (
        re.compile(r"\b(?:in|under)\s+module\s*\d+,\s*(?:which|what)\s+topics?\b", re.IGNORECASE),
        f"[{CATEGORY_SYLLABUS_STRUCTURE}] Catalogues topics under a module.",
    ),
    (
        re.compile(r"\bwhich\s+of\s+the\s+following\s+is\s+(?:included|listed)\s+in\s+(?:the\s+)?(?:evolution|syllabus|topics|module)\b", re.IGNORECASE),
        f"[{CATEGORY_SYLLABUS_STRUCTURE}] Tests mere inclusion in a topic list rather than conceptual understanding.",
    ),
    (
        re.compile(r"\b(?:is|are)\s+.*?\b(?:included|covered|listed)\s+in\s+(?:the\s+)?(?:module|syllabus)\b", re.IGNORECASE),
        f"[{CATEGORY_SYLLABUS_STRUCTURE}] Tests whether a topic is included in the syllabus.",
    ),
    (
        re.compile(r"\bwhat\s+(?:typically\s+)?follows\s+(?:immediately\s+)?after\b", re.IGNORECASE),
        f"[{CATEGORY_SYLLABUS_STRUCTURE}] Asks what follows immediately after in syllabus/document ordering.",
    ),
    (
        re.compile(r"\bwhat\s+comes\s+(?:immediately\s+)?(?:after|before|next)\b", re.IGNORECASE),
        f"[{CATEGORY_SYLLABUS_STRUCTURE}] Asks about sequential ordering in the syllabus or course material.",
    ),
    (
        re.compile(r"\bwhich\s+section\s+(?:of\s+the\s+(?:document|syllabus|notes)|follows|precedes)\b", re.IGNORECASE),
        f"[{CATEGORY_SYLLABUS_STRUCTURE}] Asks about section numbering or ordering.",
    ),

    # -------------------------------------------------------------
    # 7. NON_TECHNICAL_FACT: Origin anecdotes, who prescribed, etc.
    # -------------------------------------------------------------
    (
        re.compile(r"\bwho\s+(?:prescribed|approved|mandated|designed|framed)\s+(?:this|the\s+syllabus|the\s+curriculum)\b", re.IGNORECASE),
        f"[{CATEGORY_NON_TECHNICAL_FACT}] Asks who prescribed or approved the syllabus.",
    ),
    (
        re.compile(r"\bwhat\s+origin\s+story\s+does\s+the\s+internet\s+trace\s+back\s+to\b", re.IGNORECASE),
        f"[{CATEGORY_NON_TECHNICAL_FACT}] Asks about conversational document trivia rather than syllabus engineering concepts.",
    ),

    # -------------------------------------------------------------
    # 8. TRIVIAL_RECALL & LOW_CONCEPTUAL_VALUE: Boilerplate templates
    # -------------------------------------------------------------
    (
        re.compile(r"\b(?:the|this)\s+(?:studied|described|analyzed|given)\s+(?:concept|topic|system|process|method)\b", re.IGNORECASE),
        f"[{CATEGORY_LOW_CONCEPTUAL_VALUE}] Generic question references 'the studied/described concept' instead of a named technical concept.",
    ),
    (
        re.compile(r"\binvolved\s+in\s+this\s+(?:process|topic|concept|system)\b", re.IGNORECASE),
        f"[{CATEGORY_LOW_CONCEPTUAL_VALUE}] Generic question asks about 'this process/system' without naming the technical mechanism.",
    ),
    (
        re.compile(r"\bprimary\s+function\s+of\s+this\s+(?:concept|topic|system)\b", re.IGNORECASE),
        f"[{CATEGORY_LOW_CONCEPTUAL_VALUE}] Generic question asks for 'function of this concept' without naming the technical topic.",
    ),
    (
        re.compile(r"\b(?:according\s+to|as\s+(?:stated|mentioned|per|given))\s+(?:in\s+)?(?:the\s+)?(?:material|textbook|text|notes|guidelines|curriculum|academic\s+guidelines)\b", re.IGNORECASE),
        f"[{CATEGORY_TRIVIAL_RECALL}] Boilerplate reference ('According to the material/guidelines') instead of directly evaluating the technical concept.",
    ),
    (
        re.compile(r"\bas\s+per\s+(?:standard\s+)?academic\s+guidelines\b", re.IGNORECASE),
        f"[{CATEGORY_TRIVIAL_RECALL}] Boilerplate reference ('as per standard academic guidelines') instead of directly testing the technical concept.",
    ),
    (
        re.compile(r"\bas\s+per\s+standard\s+academic\b", re.IGNORECASE),
        f"[{CATEGORY_TRIVIAL_RECALL}] Boilerplate reference ('as per standard academic') instead of directly testing the technical concept.",
    ),
]


class QuestionQualityGate:
    """Enforces strict academic quality standards on generated practice and quiz questions."""

    @classmethod
    def _extract_substantive_tokens(cls, text: str) -> Set[str]:
        """Extract substantive technical domain tokens (>=4 letters, excluding generic academic stopwords)."""
        if not text:
            return set()
        words = set(re.findall(r"\b[a-zA-Z]{4,}\b", text.lower()))
        stopwords = {
            "this", "that", "with", "from", "have", "were", "they", "will", "been", "which",
            "when", "what", "where", "into", "more", "also", "some", "than", "them", "then",
            "these", "does", "each", "used", "such", "other", "their", "about", "above",
            "following", "correct", "incorrect", "statement", "true", "false", "option",
            "options", "explain", "describe", "define", "definition", "discuss", "regard",
            "regarding", "based", "according", "given", "select", "choose", "among", "below",
            "under", "between", "primary", "main", "major", "various", "general", "specific",
            "represents", "represented", "involves", "involved", "process", "concept",
            "system", "method", "principle", "mechanism", "workflow", "guidelines",
            "answer", "question", "state", "name", "show", "role", "type", "types",
        }
        return words - stopwords

    @classmethod
    def _stem_token(cls, word: str) -> str:
        """Simple, robust singularization/stemming for technical terms."""
        w = word.lower()
        if w.endswith("ies") and len(w) > 4:
            return w[:-3] + "y"
        if w.endswith("sses") and len(w) > 5:
            return w[:-2]
        if w.endswith("es") and len(w) > 4 and not (w.endswith("ces") or w.endswith("ges")):
            return w[:-2]
        if w.endswith("s") and len(w) > 3 and not w.endswith("ss"):
            return w[:-1]
        return w

    @classmethod
    def validate_question(
        cls,
        question_text: str,
        question_type: str,
        options: Optional[List[str]],
        correct_answer: str,
        subject_code: str,
        subject_name: Optional[str] = None,
        module: Optional[str] = None,
        retrieved_text: Optional[str] = None,
        explanation: Optional[str] = None,
        grounding_evidence: Optional[str] = None,
        concept: Optional[str] = None,
    ) -> Tuple[bool, Optional[str]]:
        """Validate a single question against KTU exam-preparation standards.

        Returns:
            (True, None) if the question is academically valid.
            (False, rejection_reason) if the question violates quality rules.
        """
        q_clean = (question_text or "").strip()
        ans_clean = (correct_answer or "").strip()
        q_type = (question_type or "MCQ").strip().upper()

        # Rule 0: Minimum length & presence
        if len(q_clean) < 15:
            return False, f"[{CATEGORY_LOW_CONCEPTUAL_VALUE}] Question text is too short or trivial (< 15 characters)."
        if not ans_clean:
            return False, f"[{CATEGORY_LOW_CONCEPTUAL_VALUE}] Question is missing a correct answer."

        # Rule 1: Regex pattern checks against metadata & cataloguing queries
        for pattern, reason in REJECTION_PATTERNS:
            if pattern.search(q_clean):
                return False, f"Rejected by quality rule: {reason}"

        # Rule 2: Explicit Subject Code in question asking for code/name definition
        code_clean = (subject_code or "").strip().upper()
        if code_clean:
            if re.search(rf"\bwhat\s+is\s+{code_clean}\b", q_clean, re.IGNORECASE):
                return False, f"[{CATEGORY_COURSE_METADATA}] Question asks what subject code '{code_clean}' is."
            if re.search(rf"\bwhat\s+does\s+{code_clean}\b", q_clean, re.IGNORECASE):
                return False, f"[{CATEGORY_COURSE_METADATA}] Question asks about meaning of subject code '{code_clean}'."

        # Rule 3: Options testing subject codes, module names, organizations, CO/PO labels, or publishers
        if options and isinstance(options, list):
            clean_opts = [str(o).strip().lower() for o in options]

            # Check if options are placeholder options
            if any(opt.lower() in ("option a", "option b", "option c", "option d") for opt in clean_opts):
                return False, f"[{CATEGORY_LOW_CONCEPTUAL_VALUE}] Options contain unpopulated placeholder labels (Option A/B/C/D)."

            # Check if options are just course codes (e.g. ['cst463', 'cst401', ...])
            course_code_count = sum(1 for o in clean_opts if re.match(r"^[a-z]{3}\d{3}$", o))
            if course_code_count >= 2:
                return False, f"[{CATEGORY_COURSE_METADATA}] Options test subject codes rather than conceptual answers."

            # Check if options are just module names (e.g. ['module 1', 'module 2', ...])
            module_opt_count = sum(1 for o in clean_opts if re.match(r"^module\s*\d+$", o))
            if module_opt_count >= 2:
                return False, f"[{CATEGORY_SYLLABUS_STRUCTURE}] Options test module numbers rather than conceptual answers."

            # Check if options are CO/PO outcome labels (e.g. ['co1', 'co2', 'po1', 'po2'])
            copo_opt_count = sum(1 for o in clean_opts if re.match(r"^(?:co[1-6]|po[1-9]|po1[0-2]|pso[1-4])$", o))
            if copo_opt_count >= 2:
                return False, f"[{CATEGORY_COURSE_METADATA}] Options test Course Outcome / Program Outcome labels rather than conceptual answers."

            # Check if options are accreditation/regulatory bodies (e.g. ['nba', 'aicte', 'naac', 'ugc'])
            accred_bodies = {"nba", "aicte", "naac", "ugc", "ktu", "ieee", "acm"}
            if sum(1 for o in clean_opts if o in accred_bodies) >= 2:
                return False, f"[{CATEGORY_ADMINISTRATIVE_CONTENT}] Options test regulatory/accreditation bodies rather than academic concepts."

            # Check if options are textbook publishers (e.g. ['pearson', 'mcgraw-hill', 'wiley', 'phi'])
            publishers = {"pearson", "mcgraw-hill", "mcgraw hill", "wiley", "phi", "prentice hall", "oxford university press", "springer"}
            if sum(1 for o in clean_opts if o in publishers) >= 2:
                return False, f"[{CATEGORY_TEXTBOOK_METADATA}] Options test textbook publishers rather than technical concepts."

            # Check if options are duplicate choices
            if len(set(clean_opts)) < len(clean_opts):
                return False, f"[{CATEGORY_LOW_CONCEPTUAL_VALUE}] Options contain duplicate choices."

        # Rule 4: True/False statements that are syllabus coverage assertions
        if q_type == "TRUE_FALSE":
            lower_q = q_clean.lower()
            if any(term in lower_q for term in ["covers", "includes", "syllabus", "module 1", "module 2", "module 3", "module 4", "module 5"]):
                if any(phrase in lower_q for phrase in ["covers the", "includes the", "syllabus explicitly", "listed in", "topics covered", "prescribed in"]):
                    return False, f"[{CATEGORY_SYLLABUS_STRUCTURE}] True/False question tests syllabus coverage rather than a technical concept."

        # Rule 5: Short answer questions that ask to list syllabus contents
        if q_type == "SHORT_ANSWER":
            lower_q = q_clean.lower()
            if re.search(r"\bname\s+(?:two|three|\d+|some)\s+.*?\b(?:mentioned|listed)\b", lower_q):
                return False, f"[{CATEGORY_SYLLABUS_STRUCTURE}] Short answer question asks to list topics from syllabus rather than explaining a concept."

        # Rule 6: Subject title trivia
        name_clean = (subject_name or "").strip().lower()
        if name_clean and len(name_clean) > 4:
            if re.search(rf"\b(?:title|name)\s+for\s+{code_clean}\b", q_clean, re.IGNORECASE):
                return False, f"[{CATEGORY_COURSE_METADATA}] Question asks for course title."

        # Rule 7: Context Grounding and Answer Claim Verification (if context supplied)
        if retrieved_text and len(retrieved_text.strip()) >= 150:
            context_words = set(re.findall(r"\b[a-zA-Z]{4,}\b", retrieved_text.lower()))
            context_stems = {cls._stem_token(w) for w in context_words} | context_words

            # Verify that question stem's substantive concepts ground in context
            q_tokens = cls._extract_substantive_tokens(q_clean)
            q_stems = {cls._stem_token(w) for w in q_tokens} | q_tokens
            q_overlap = q_stems & context_stems
            if len(q_overlap) < 1:
                return False, f"[{CATEGORY_INSUFFICIENT_GROUNDING}] Question concepts do not ground in the retrieved academic material."

            # Answer claim verification:
            # For TRUE_FALSE, the statement itself is the claim, already validated by q_tokens.
            # For MCQ and SHORT_ANSWER, ensure the answer / explanation contains substantive domain claims
            # supported by the authoritative context, rejecting ungrounded outside assertions.
            if q_type != "TRUE_FALSE":
                ans_claim_text = (ans_clean + " " + (explanation or "") + " " + (grounding_evidence or "")).strip()
                ans_tokens = cls._extract_substantive_tokens(ans_claim_text)
                ans_stems = {cls._stem_token(w) for w in ans_tokens} | ans_tokens
                ans_overlap = ans_stems & context_stems
                if len(ans_overlap) < 1:
                    return False, f"[{CATEGORY_INSUFFICIENT_GROUNDING}] Answer claim is not supported by the authoritative source context."

        return True, None

    @classmethod
    def filter_questions(
        cls,
        questions: List[Dict[str, Any]],
        subject_code: str,
        subject_name: Optional[str] = None,
        module: Optional[str] = None,
        retrieved_text: Optional[str] = None,
    ) -> Tuple[List[Dict[str, Any]], List[Tuple[Dict[str, Any], str]]]:
        """Separate a batch of questions into valid and rejected lists.

        Returns:
            (valid_questions, rejected_questions_with_reasons)
        """
        valid: List[Dict[str, Any]] = []
        rejected: List[Tuple[Dict[str, Any], str]] = []

        for q in questions:
            is_valid, reason = cls.validate_question(
                question_text=str(q.get("question_text", "")),
                question_type=str(q.get("question_type", "MCQ")),
                options=q.get("options"),
                correct_answer=str(q.get("correct_answer", "")),
                subject_code=subject_code,
                subject_name=subject_name,
                module=module,
                retrieved_text=retrieved_text,
                explanation=q.get("explanation"),
                grounding_evidence=q.get("grounding_evidence"),
                concept=q.get("concept"),
            )
            if is_valid:
                valid.append(q)
            else:
                rejected.append((q, reason or "Failed academic quality gate."))

        return valid, rejected
