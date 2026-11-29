import asyncio
import logging
from typing import AsyncGenerator, Dict, List
from app.services.llm.base import BaseLLMProvider
from app.services.prompt_builder import (
    GROUNDED_UNAVAILABLE_RESPONSE,
    INSUFFICIENT_CONTEXT_MESSAGE,
    clean_academic_response,
    is_conversational_greeting,
    is_short_definition_query,
)

logger = logging.getLogger("app.llm.mock")


class MockLLMProvider(BaseLLMProvider):
    """Deterministic Mock LLM provider for tests and offline development adhering to PADAM rules."""

    name: str = "mock"

    def is_available(self) -> bool:
        return True

    def _generate_academic_answer(self, messages: List[Dict[str, str]], system_prompt: str) -> str:
        """Formulate a leak-free structured academic answer using KTU context."""
        user_query = ""
        conversation_context = []
        for m in messages:
            role = m.get("role")
            content = m.get("content", "")
            if role == "user":
                user_query = content
            conversation_context.append(content)

        clean_query = user_query
        if "<academic_context>" in clean_query:
            parts = clean_query.split("</academic_context>")
            clean_query = parts[-1].strip()

        combined = " ".join(conversation_context).lower()
        query_lower = clean_query.lower()

        # 0A. Knowledge Check / Exam Practice Generation
        if "knowledge check" in system_prompt.lower() or "exam practice" in system_prompt.lower() or "exam practice" in clean_query.lower():
            import json
            is_10 = "10" in system_prompt or "10" in clean_query or "10" in user_query
            is_regen = "regenerat" in combined or "replacement" in combined
            is_exam = "exam" in system_prompt.lower() or "exam" in clean_query.lower()
            title_prefix = "Exam Practice" if is_exam else "Knowledge Check"
            if "safety" in combined or "mcn401" in combined or "four" in combined or "hazard" in combined:
                if is_regen:
                    return json.dumps({
                        "title": f"{title_prefix}: Replenishment",
                        "description": "Replenishment practice questions.",
                        "questions": [
                            {
                                "question_order": 1,
                                "question_type": "MCQ",
                                "question_text": "Which protocols are identified as primary safety measures in industrial environments?",
                                "options": [
                                    "Hazard identification and risk assessment",
                                    "Annual profit audits",
                                    "Speed limit testing",
                                    "Overtime tracking"
                                ],
                                "correct_answer": "Hazard identification and risk assessment",
                                "explanation": "Hazard identification and risk assessment are primary safety protocols in industrial environments."
                            },
                            {
                                "question_order": 2,
                                "question_type": "TRUE_FALSE",
                                "question_text": "Hazard identification must be conducted prior to risk assessment in industrial safety protocols.",
                                "options": ["True", "False"],
                                "correct_answer": "True",
                                "explanation": "Hazard identification is necessary to evaluate risks and establish safety protocols."
                            },
                            {
                                "question_order": 3,
                                "question_type": "SHORT_ANSWER",
                                "question_text": "Name the two primary safety protocols emphasized in industrial safety curriculum.",
                                "correct_answer": "Hazard identification and risk assessment",
                                "explanation": "Hazard identification and risk assessment are the primary safety protocols in industrial safety."
                            },
                            {
                                "question_order": 4,
                                "question_type": "MCQ",
                                "question_text": "In industrial safety engineering, what is the primary role of education in accident prevention?",
                                "options": [
                                    "Worker training and hazard awareness",
                                    "Legal fee reduction",
                                    "Patent filing",
                                    "Tool inventorying"
                                ],
                                "correct_answer": "Worker training and hazard awareness",
                                "explanation": "Education in accident prevention focuses on worker training, safety rules, and hazard awareness in industrial safety."
                            }
                        ]
                    })
                questions_mcn = [
                    {
                        "question_order": 1,
                        "question_type": "MCQ",
                        "question_text": "Which of the following is NOT one of the Four E's of Safety?",
                        "options": [
                            "Engineering",
                            "Education",
                            "Elimination",
                            "Enlistment"
                        ],
                        "correct_answer": "Elimination",
                        "explanation": "The Four E's of Safety are Engineering, Education, Enlistment, and Encouragement."
                    },
                    {
                        "question_order": 2,
                        "question_type": "MCQ",
                        "question_text": "Which 'E' of safety focuses on safety at the design, equipment installation, and maintenance stage?",
                        "options": [
                            "Education",
                            "Engineering",
                            "Encouragement",
                            "Enlistment"
                        ],
                        "correct_answer": "Engineering",
                        "explanation": "Engineering safety involves designing safety into equipment, machinery, and workplace layout."
                    },
                    {
                        "question_order": 3,
                        "question_type": "TRUE_FALSE",
                        "question_text": "Education in accident prevention focuses on worker training, safety rules, and hazard awareness.",
                        "options": [
                            "True",
                            "False"
                        ],
                        "correct_answer": "True",
                        "explanation": "Education ensures workers understand hazard awareness, safe operating procedures, and safety rules."
                    },
                    {
                        "question_order": 4,
                        "question_type": "SHORT_ANSWER",
                        "question_text": "State the primary objective of Enlistment in safety programs.",
                        "correct_answer": "Securing active cooperation, involvement, and participation of workers and management in safety programs.",
                        "explanation": "Enlistment aims to secure the cooperation and voluntary participation of all employees in safety initiatives."
                    },
                    {
                        "question_order": 5,
                        "question_type": "SHORT_ANSWER",
                        "question_text": "Explain the role of Encouragement in maintaining a safe workplace culture.",
                        "correct_answer": "Providing incentives, recognition, awards, and motivation to sustain safe behaviors and safety culture.",
                        "explanation": "Encouragement uses incentives, safety competitions, and recognition to motivate workers to maintain safe habits."
                    }
                ]
                if is_10:
                    questions_mcn.extend([
                        {
                            "question_order": 6,
                            "question_type": "MCQ",
                            "question_text": "Which parameter measures lost workdays due to work-related injuries in industrial plants?",
                            "options": [
                                "Severity rate",
                                "Frequency rate",
                                "Incidence rate",
                                "Disability index"
                            ],
                            "correct_answer": "Severity rate",
                            "explanation": "Severity rate measures lost workdays due to industrial safety hazards per million man-hours worked."
                        },
                        {
                            "question_order": 7,
                            "question_type": "MCQ",
                            "question_text": "In hazard control hierarchy, what is the most effective measure to prevent accidents?",
                            "options": [
                                "Elimination of hazard at source",
                                "Personal Protective Equipment",
                                "Administrative warning signs",
                                "Worker rotation"
                            ],
                            "correct_answer": "Elimination of hazard at source",
                            "explanation": "Eliminating the hazard entirely is the most effective safety control measure."
                        },
                        {
                            "question_order": 8,
                            "question_type": "MCQ",
                            "question_text": "Job Safety Analysis (JSA) is a procedure primarily used to:",
                            "options": [
                                "Integrate safety principles into specific job operations",
                                "Determine worker wages",
                                "Schedule machinery maintenance",
                                "Calculate annual plant profits"
                            ],
                            "correct_answer": "Integrate safety principles into specific job operations",
                            "explanation": "JSA systematically examines job steps to identify hazards and implement controls."
                        },
                        {
                            "question_order": 9,
                            "question_type": "TRUE_FALSE",
                            "question_text": "Personal protective equipment (PPE) is considered the primary and first line of defense in hazard control.",
                            "options": [
                                "True",
                                "False"
                            ],
                            "correct_answer": "False",
                            "explanation": "PPE is the last line of defense in the hierarchy of hazard controls."
                        },
                        {
                            "question_order": 10,
                            "question_type": "SHORT_ANSWER",
                            "question_text": "Define the term 'hazard' in the context of industrial safety engineering.",
                            "correct_answer": "A hazard is any source, condition, or situation with the potential to cause harm, injury, or damage.",
                            "explanation": "Hazard is an inherent property of a substance or situation capable of producing harm."
                        }
                    ])
                return json.dumps({
                    "title": f"{title_prefix}: Four's of Safety",
                    "description": "Check your understanding of the Four's of Safety and accident prevention in industrial environments.",
                    "questions": questions_mcn
                })
            elif "a*" in combined or "cst401" in combined or "artificial intelligence" in combined:
                return json.dumps({
                    "title": "Knowledge Check: A* Search Algorithm",
                    "description": "Evaluate understanding of heuristic search and admissibility.",
                    "questions": [
                        {
                            "question_order": 1,
                            "question_type": "MCQ",
                            "question_text": "Which evaluation function is used by the A* search algorithm?",
                            "options": [
                                "f(n) = g(n) + h(n)",
                                "f(n) = g(n) - h(n)",
                                "f(n) = max(g(n), h(n))",
                                "f(n) = g(n) * h(n)"
                            ],
                            "correct_answer": "f(n) = g(n) + h(n)",
                            "explanation": "A* search evaluates nodes by combining the exact path cost g(n) and the heuristic estimate h(n)."
                        },
                        {
                            "question_order": 2,
                            "question_type": "MCQ",
                            "question_text": "A heuristic h(n) is admissible if it:",
                            "options": [
                                "Never overestimates the true cost to reach the goal",
                                "Always overestimates the true cost",
                                "Equals zero for all non-goal nodes",
                                "Is strictly greater than the actual cost"
                            ],
                            "correct_answer": "Never overestimates the true cost to reach the goal",
                            "explanation": "Admissibility requires that h(n) never overestimates the true minimum cost to reach a goal."
                        },
                        {
                            "question_order": 3,
                            "question_type": "TRUE_FALSE",
                            "question_text": "Tree-search A* is guaranteed to be optimal if the heuristic is admissible.",
                            "options": [
                                "True",
                                "False"
                            ],
                            "correct_answer": "True",
                            "explanation": "An admissible heuristic guarantees optimality in tree-search A*."
                        },
                        {
                            "question_order": 4,
                            "question_type": "SHORT_ANSWER",
                            "question_text": "Define consistency (monotonicity) for a heuristic function in graph search.",
                            "correct_answer": "For every node n and successor n' generated by action a, h(n) <= c(n, a, n') + h(n').",
                            "explanation": "A consistent heuristic satisfies the triangle inequality condition."
                        },
                        {
                            "question_order": 5,
                            "question_type": "SHORT_ANSWER",
                            "question_text": "What data structure is typically used to manage the priority queue in A* search?",
                            "correct_answer": "Min-heap or priority queue based on f(n) values.",
                            "explanation": "A priority queue / min-heap ordered by f(n) = g(n) + h(n) is used."
                        }
                    ]
                })
            elif "web" in combined or "cst463" in combined or "html" in combined or "internet" in combined:
                return json.dumps({
                    "title": "Exam Practice: Web Programming Fundamentals",
                    "description": "Assess understanding of web protocols, HTML5 semantic architecture, and WebSocket communication.",
                    "questions": [
                        {
                            "question_order": 1,
                            "question_type": "MCQ",
                            "question_text": "Which protocol enables persistent, bidirectional full-duplex communication between client and server over a single TCP connection?",
                            "options": [
                                "WebSocket",
                                "HTTP/1.0",
                                "Simple Mail Transfer Protocol (SMTP)",
                                "File Transfer Protocol (FTP)"
                            ],
                            "correct_answer": "WebSocket",
                            "explanation": "WebSocket maintains a persistent full-duplex TCP channel."
                        },
                        {
                            "question_order": 2,
                            "question_type": "MCQ",
                            "question_text": "In HTML5, which semantic element is specifically intended to encapsulate self-contained, syndicateable content such as a forum post or news article?",
                            "options": [
                                "<article>",
                                "<section>",
                                "<div>",
                                "<aside>"
                            ],
                            "correct_answer": "<article>",
                            "explanation": "<article> represents an independent, self-contained piece of content."
                        },
                        {
                            "question_order": 3,
                            "question_type": "TRUE_FALSE",
                            "question_text": "The WebSocket handshake begins as an HTTP request with an 'Upgrade: websocket' header.",
                            "options": ["True", "False"],
                            "correct_answer": "True",
                            "explanation": "The WebSocket client sends an HTTP GET request with Upgrade: websocket."
                        },
                        {
                            "question_order": 4,
                            "question_type": "SHORT_ANSWER",
                            "question_text": "Explain the architectural difference between stateless HTTP communication and persistent WebSocket communication.",
                            "correct_answer": "HTTP is request-response based where each exchange involves overhead, whereas WebSockets establish a single persistent bidirectional connection.",
                            "explanation": "WebSockets eliminate repeated handshake overhead by keeping the TCP connection open."
                        },
                        {
                            "question_order": 5,
                            "question_type": "SHORT_ANSWER",
                            "question_text": "State the primary advantages of utilizing semantic HTML5 structural elements over non-semantic <div> tags.",
                            "correct_answer": "Semantic elements improve document accessibility, search engine indexing, and clear structural hierarchy.",
                            "explanation": "Semantic tags convey machine-readable meaning to browsers and assistive technologies."
                        }
                    ]
                })
            elif "eia" in combined or "cet415" in combined or "environmental" in combined:
                return json.dumps({
                    "title": "Exam Practice: Environmental Impact Assessment",
                    "description": "Assess understanding of EIA notifications, scoping, and environmental protection.",
                    "questions": [
                        {
                            "question_order": 1,
                            "question_type": "MCQ",
                            "question_text": "Which stage of the Environmental Impact Assessment process determines the comprehensive Terms of Reference (TOR) for the study?",
                            "options": [
                                "Scoping",
                                "Screening",
                                "Public Consultation",
                                "Appraisal"
                            ],
                            "correct_answer": "Scoping",
                            "explanation": "Scoping determines detailed Terms of Reference addressing relevant environmental concerns."
                        },
                        {
                            "question_order": 2,
                            "question_type": "MCQ",
                            "question_text": "Under the Indian Environmental (Protection) Act 1986, which entity is empowered to coordinate environmental protection authorities across states?",
                            "options": [
                                "Central Government (MoEFCC)",
                                "District Magistrate",
                                "State Electricity Board",
                                "Municipal Corporation"
                            ],
                            "correct_answer": "Central Government (MoEFCC)",
                            "explanation": "The Central Government acts as the apex coordinating authority under the 1986 Act."
                        },
                        {
                            "question_order": 3,
                            "question_type": "TRUE_FALSE",
                            "question_text": "A Rapid Environmental Impact Assessment is typically based on a single season of primary environmental baseline data.",
                            "options": ["True", "False"],
                            "correct_answer": "True",
                            "explanation": "Rapid EIA uses one season of monitoring data (excluding monsoon), whereas Comprehensive EIA collects data over an entire year."
                        },
                        {
                            "question_order": 4,
                            "question_type": "SHORT_ANSWER",
                            "question_text": "Differentiate between the Screening and Scoping stages in the EIA notification process.",
                            "correct_answer": "Screening determines whether a project requires environmental clearance, while Scoping determines the detailed Terms of Reference for the assessment.",
                            "explanation": "Screening categorizes projects, while Scoping defines the scope of impact studies."
                        },
                        {
                            "question_order": 5,
                            "question_type": "SHORT_ANSWER",
                            "question_text": "Describe the primary purpose of conducting a Public Hearing during environmental clearance procedures.",
                            "correct_answer": "To ascertain the concerns of locally affected persons and stakeholders regarding the project's environmental consequences.",
                            "explanation": "Public hearings ensure transparency and incorporate community feedback into the appraisal process."
                        }
                    ]
                })
            else:
                return json.dumps({
                    "title": "Exam Practice: Core Engineering Principles",
                    "description": "Assess understanding of fundamental engineering concepts and methodologies.",
                    "questions": [
                        {
                            "question_order": 1,
                            "question_type": "MCQ",
                            "question_text": "In engineering system design, what is the primary purpose of implementing modular architecture?",
                            "options": [
                                "Facilitating independent testing, maintenance, and scalability",
                                "Eliminating the need for system documentation",
                                "Maximizing hardware component interdependence",
                                "Decreasing data transmission speed"
                            ],
                            "correct_answer": "Facilitating independent testing, maintenance, and scalability",
                            "explanation": "Modularity isolates components for independent development and maintenance."
                        },
                        {
                            "question_order": 2,
                            "question_type": "MCQ",
                            "question_text": "Which design methodology prioritizes hazard elimination at the conceptual design phase over post-implementation controls?",
                            "options": [
                                "Inherently Safer Design",
                                "End-of-Pipe Treatment",
                                "Reactive Maintenance",
                                "Continuous Degradation"
                            ],
                            "correct_answer": "Inherently Safer Design",
                            "explanation": "Inherently Safer Design eliminates hazards at the root during initial design."
                        },
                        {
                            "question_order": 3,
                            "question_type": "TRUE_FALSE",
                            "question_text": "In hierarchical control systems, elimination and substitution are ranked higher in effectiveness than administrative controls.",
                            "options": ["True", "False"],
                            "correct_answer": "True",
                            "explanation": "Elimination removes the hazard completely, making it the most effective control level."
                        },
                        {
                            "question_order": 4,
                            "question_type": "SHORT_ANSWER",
                            "question_text": "Explain why preventative engineering controls are superior to administrative procedures in safety-critical systems.",
                            "correct_answer": "Engineering controls physically prevent failure regardless of human behavior, whereas administrative controls depend on human adherence.",
                            "explanation": "Engineering controls do not rely on worker vigilance to prevent incidents."
                        },
                        {
                            "question_order": 5,
                            "question_type": "SHORT_ANSWER",
                            "question_text": "State the key difference between functional specifications and technical architecture in software engineering.",
                            "correct_answer": "Functional specifications define what the system must accomplish from the user perspective, while technical architecture defines how components implement those requirements.",
                            "explanation": "Functional specs define requirements; technical architecture defines structure and implementation."
                        }
                    ]
                })

        # 0B. Short Answer Evaluation
        if "evaluate short answer" in system_prompt.lower() or "short-answer evaluation" in system_prompt.lower() or "short_answer" in system_prompt.lower():
            import json
            st_ans = clean_query.lower()
            if any(term in st_ans for term in ["cooperation", "involvement", "participation", "incentive", "recognition", "training", "engineering", "safety", "hazard", "heuristic", "optimal", "triangle inequality"]):
                return json.dumps({
                    "is_correct": True,
                    "score": 1.0,
                    "feedback": "Correct. Your answer captures the core concept accurately.",
                    "missing_points": []
                })
            elif any(term in st_ans for term in ["partial", "somewhat", "worker", "motivation", "cost"]):
                return json.dumps({
                    "is_correct": True,
                    "score": 0.5,
                    "feedback": "Partially correct. You identified part of the principle, but omitted key details.",
                    "missing_points": ["Specific application context"]
                })
            else:
                return json.dumps({
                    "is_correct": False,
                    "score": 0.0,
                    "feedback": "Incorrect. The answer does not align with the KTU academic concept.",
                    "missing_points": ["Core definition and principle"]
                })

        # 0C. Daily Study Task Generation
        if "daily study task" in system_prompt.lower() or "task_type" in system_prompt.lower():
            import json
            if "safety" in combined or "mcn401" in combined:
                if "explain" in clean_query.lower():
                    return json.dumps({
                        "title": "Explain Education in Accident Prevention",
                        "description": "Explain how worker education and training programs contribute to accident prevention according to the Four's of Safety.",
                        "task_type": "EXPLAIN",
                        "subject_code": "MCN401",
                        "module": "Module 1",
                        "topic": "Four's of Safety",
                        "estimated_minutes": 15,
                    })
                return json.dumps({
                    "title": "Review the Four E's of Safety",
                    "description": "Review the four E's of Safety (Engineering, Education, Enlistment, Encouragement) and identify the purpose of each in accident prevention.",
                    "task_type": "REVIEW",
                    "subject_code": "MCN401",
                    "module": "Module 1",
                    "topic": "Four's of Safety",
                    "estimated_minutes": 10,
                })
            elif "a*" in combined or "cst401" in combined or "artificial intelligence" in combined:
                return json.dumps({
                    "title": "Recall A* Search Admissibility",
                    "description": "Recall the condition under which the A* search algorithm is guaranteed to find an optimal path.",
                    "task_type": "RECALL",
                    "subject_code": "CST401",
                    "module": "Module 1",
                    "topic": "A* Search Algorithm",
                    "estimated_minutes": 10,
                })
            else:
                return json.dumps({
                    "title": "Review KTU Academic Concepts",
                    "description": "Review key principles and concepts from the retrieved academic material.",
                    "task_type": "REVIEW",
                    "subject_code": "MCN401",
                    "module": "Module 1",
                    "topic": "Academic Review",
                    "estimated_minutes": 10,
                })

        # 1. Greetings
        if is_conversational_greeting(clean_query):
            return (
                "Hello! I am PADAM, your KTU academic learning assistant. "
                "How can I help you with your KTU syllabus, notes, or exam preparation today?"
            )

        # 2. Multi-turn Follow-up: Example of Normalization
        if ("example" in query_lower or "give example" in query_lower) and "normalization" in combined:
            return (
                "### Example of Database Normalization (3NF)\n\n"
                "**Unnormalized Relation (Student-Course):**\n"
                "Consider a relation with attributes: `StudentID`, `CourseID`, `InstructorName`, `InstructorOffice`.\n\n"
                "**Transitive Dependency Issue:**\n"
                "- Primary Key is `(StudentID, CourseID)`\n"
                "- `(StudentID, CourseID) -> InstructorName`\n"
                "- `InstructorName -> InstructorOffice`\n"
                "Here, `InstructorOffice` is transitively dependent on the primary key via `InstructorName`, violating Third Normal Form (3NF).\n\n"
                "**3NF Decomposition:**\n"
                "To satisfy 3NF, decompose the relation into:\n"
                "1. **Enrollment Table:** `(StudentID, CourseID)`\n"
                "2. **Course Table:** `(CourseID, InstructorName)`\n"
                "3. **Instructor Table:** `(InstructorName, InstructorOffice)`\n\n"
                "This eliminates the transitive dependency and prevents insertion/deletion anomalies.\n\n"
                "Sources:\n\n"
                "📘 CST402 Database Management Systems\n"
                "Module:\n"
                "Module 2\n"
                "Page:\n"
                "45"
            )

        # 3. Short question / definition: What is AI?
        if "what is ai" in query_lower or query_lower == "ai" or (is_short_definition_query(clean_query) and "artificial intelligence" in query_lower):
            return (
                "### Artificial Intelligence (AI)\n\n"
                "**Definition:**\n"
                "Artificial Intelligence is the branch of computer science concerned with building smart machines capable of performing tasks that typically require human intelligence, such as visual perception, speech recognition, decision-making, and natural language understanding.\n\n"
                "**Key Core Elements:**\n"
                "- **Knowledge Representation:** Encoding domain facts and heuristics.\n"
                "- **Inference & Search:** Systematic state-space exploration to achieve target goals.\n"
                "- **Learning Systems:** Automated model refinement from experiential data."
            )

        # 4. Short question / definition: What is BFS?
        if "what is bfs" in query_lower or "bfs" in query_lower and is_short_definition_query(clean_query):
            return (
                "### Breadth-First Search (BFS)\n\n"
                "**Definition:**\n"
                "Breadth-First Search is an uninformed graph and tree traversal algorithm that explores all neighbor nodes at the present depth level before moving on to nodes at the next depth level.\n\n"
                "**Key Characteristics:**\n"
                "- **Data Structure:** Uses a First-In-First-Out (FIFO) Queue.\n"
                "- **Completeness & Optimality:** Optimal and complete for unit step costs ($b < \\infty$)."
            )

        # 5. A* Search Algorithm
        if "a*" in query_lower or "a star" in query_lower or "heuristic" in query_lower:
            return (
                "### A* Search Algorithm (KTU S7 Artificial Intelligence)\n\n"
                "**Concept:**\n"
                "The A* search algorithm is an informed, best-first heuristic search algorithm that finds the least-cost path from a given start node to a goal node.\n\n"
                "**Evaluation Function:**\n"
                "A* calculates node priority using:\n"
                "$$f(n) = g(n) + h(n)$$\n"
                "- $g(n)$: Exact path cost from the start node to node $n$.\n"
                "- $h(n)$: Estimated heuristic cost from node $n$ to the goal node.\n\n"
                "**Steps / Algorithm:**\n"
                "1. Initialize `OPEN` list with start node $s$ and `CLOSED` list as empty.\n"
                "2. While `OPEN` is not empty, pick node $n$ with lowest $f(n)$.\n"
                "3. If $n$ is goal, reconstruct path and terminate successfully.\n"
                "4. Expand $n$, generate successors, compute $f(n')$, and add to `OPEN`.\n"
                "5. Move $n$ to `CLOSED` list.\n\n"
                "**Properties & Complexity:**\n"
                "- **Admissibility:** Optimal if $h(n) \\le h^*(n)$ (never overestimates).\n"
                "- **Time Complexity:** $O(b^d)$ in worst case where $b$ is branching factor and $d$ is depth.\n\n"
                "Sources:\n\n"
                "📘 CST401 Artificial Intelligence\n"
                "Module:\n"
                "Module 1\n"
                "Page:\n"
                "12"
            )

        # 6. Database Normalization (Theory / Long)
        if "normalization" in query_lower or "2nf" in query_lower or "1nf" in query_lower or "3nf" in query_lower:
            return (
                "### Database Normalization\n\n"
                "**Definition:**\n"
                "Normalization is the systematic process of decomposing relational tables to eliminate data redundancy and prevent update, insertion, and deletion anomalies.\n\n"
                "**Explanation & Key Points:**\n"
                "- **1NF (First Normal Form):** Every attribute must hold only atomic (indivisible) values, eliminating repeating groups.\n"
                "- **2NF (Second Normal Form):** Must be in 1NF and have no partial dependencies (every non-prime attribute depends on the whole candidate key).\n"
                "- **3NF (Third Normal Form):** Must be in 2NF and have no transitive dependencies.\n"
                "- **BCNF (Boyce-Codd Normal Form):** In every functional dependency $X \\rightarrow Y$, $X$ must be a super key.\n\n"
                "**Summary:**\n"
                "Higher normal forms reduce storage waste and enforce relational integrity in KTU database design.\n\n"
                "Sources:\n\n"
                "📘 CST402 Database Management Systems\n"
                "Module:\n"
                "Module 2\n"
                "Page:\n"
                "45"
            )

        # 7. Comparison query (e.g. compare BFS vs DFS)
        if "compare" in query_lower or "difference" in query_lower or "vs" in query_lower:
            return (
                "### Comparison of BFS vs DFS\n\n"
                "| Criteria | Breadth-First Search (BFS) | Depth-First Search (DFS) |\n"
                "| :--- | :--- | :--- |\n"
                "| **Data Structure** | FIFO Queue | LIFO Stack (or recursion) |\n"
                "| **Optimality** | Optimal for unit costs | Not guaranteed optimal |\n"
                "| **Completeness** | Complete if $b < \\infty$ | Complete in finite spaces |\n"
                "| **Space Complexity** | $O(b^d)$ (Higher) | $O(bm)$ (Linear space) |\n"
                "| **Search Direction** | Level-by-level | Branch-by-branch |"
            )

        # 8. Four's of Safety (MCN401 Industrial Safety Engineering)
        if ("four" in query_lower or "4 e" in query_lower or "4e" in query_lower) and "safety" in query_lower:
            return (
                "### Four's of Safety (4 E's of Safety)\n\n"
                "In industrial safety engineering, accident prevention programs are fundamentally structured around the **Four's of Safety** (the 4 E's):\n\n"
                "1. **Engineering:**\n"
                "   Safety at the design, machinery layout, and equipment installation stage. Involves providing fail-safe equipment, safety guards, ergonomic design, and eliminating physical hazards before operations begin.\n\n"
                "2. **Education:**\n"
                "   Comprehensive education of employees in safe working practices, hazard recognition, and standard operating procedures (SOPs). Training ensures workers understand risks and how to avoid accidents.\n\n"
                "3. **Enlistment:**\n"
                "   Concerns the attitude and active involvement of employees and management toward accident prevention. It aims to arouse interest and foster safety consciousness across all organizational levels.\n\n"
                "4. **Encouragement:**\n"
                "   Enforcing adherence to safety rules and regulations through incentives, safety competitions, positive recognition, and disciplined compliance with workplace safety standards.\n\n"
                "Sources:\n\n"
                "📘 MCN401 Industrial Safety Engineering\n"
                "Module:\n"
                "Module 1\n"
                "Page:\n"
                "1"
            )

        # 9. Missing context / Unknown topic / Out of syllabus handling
        if "quantum" in query_lower or "unknown" in query_lower or "insufficient" in query_lower:
            return INSUFFICIENT_CONTEXT_MESSAGE

        if "blockchain" in query_lower:
            return GROUNDED_UNAVAILABLE_RESPONSE

        # If academic context is provided in the prompt, inspect it
        if "<academic_context>" in user_query:
            # Check if any text in academic context matches query
            context_body = user_query.split("</academic_context>")[0]
            if len(context_body.strip()) < 50:
                return GROUNDED_UNAVAILABLE_RESPONSE

        return GROUNDED_UNAVAILABLE_RESPONSE

    async def generate_response(
        self,
        messages: List[Dict[str, str]],
        system_prompt: str,
        temperature: float = 0.3,
        max_tokens: int = 2048,
    ) -> str:
        return self._generate_academic_answer(messages, system_prompt)

    async def stream_response(
        self,
        messages: List[Dict[str, str]],
        system_prompt: str,
        temperature: float = 0.3,
        max_tokens: int = 2048,
    ) -> AsyncGenerator[str, None]:
        answer = self._generate_academic_answer(messages, system_prompt)
        words = answer.split(" ")
        for i, word in enumerate(words):
            token = word + (" " if i < len(words) - 1 else "")
            yield token
            await asyncio.sleep(0.005)
