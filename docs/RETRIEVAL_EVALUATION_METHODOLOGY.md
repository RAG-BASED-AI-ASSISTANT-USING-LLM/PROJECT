# PADAM Retrieval Evaluation Methodology & Comparative Analysis

**Project:** PADAM — RAG-Based Intelligent Academic Assistant for KTU Students  
**Document Version:** 1.0  
**Artifact Generated:** `confusion_matrix_comparison.png` (High-Resolution 300 DPI, 16:9 Landscape)  
**Output Directory:** `evaluation/`  

---

## 1. Executive Summary

This study provides a rigorous, publication-grade experimental comparison between two retrieval paradigms for the PADAM KTU Academic Assistant:
1. **Standard RAG:** Dense vector retrieval only (BAAI/bge-small-en-v1.5 embeddings with Qdrant cosine similarity).
2. **Hybrid RAG:** Dense vector retrieval + BM25 sparse keyword retrieval + Reciprocal Rank Fusion (RRF, $k=60$) + Cross-Encoder neural reranking (`cross-encoder/ms-marco-TinyBERT-L-2-v2`).

Both architectures were benchmarked against an identical, gold-standard labeled evaluation dataset ($N = 80$ queries) grounded in PADAM's live academic corpus (3,880 chunks across 70 KTU S7 documents).

### Key Empirical Findings:
- **Precision:** Hybrid RAG achieved **96.23%** vs **73.33%** for Standard RAG (**+22.90% improvement**).
- **Specificity:** Hybrid RAG achieved **90.00%** vs **0.00%** for Standard RAG (**+90.00% improvement**).
- **F1-Score:** Hybrid RAG achieved **0.9027** vs **0.8148** for Standard RAG (**+8.79% improvement**).
- **Overall Accuracy:** Hybrid RAG achieved **86.25%** vs **68.75%** for Standard RAG (**+17.50% improvement**).

---

## 2. Phase 1 Audit: Verification of Existing System Metrics

Prior to this evaluation, repository inspection revealed an aggregate metric of **0.702** reported in the admin dashboard and database. A rigorous audit of `app/services/rag_evaluation.py` and the `rag_evaluations` table established:

1. **Definition of the 0.702 Score:**
   - The metric was `avg(RAGEvaluation.top_score)` across 75 uncurated student chat queries.
   - It represented the **mean similarity score** of whatever top chunk was returned by the live hybrid search.
   - It was **NOT** classification accuracy, precision, recall, or F1-score.
2. **Absence of Pre-Existing Ground Truth:**
   - The database table `rag_benchmark_items` contained **0 rows**.
   - No ground-truth relevant chunk IDs or binary relevance annotations were previously recorded.
   - Standard RAG had never been systematically executed side-by-side against Hybrid RAG on a fixed, annotated candidate universe.
3. **Conclusion:**
   - Valid confusion matrix counts did **not** exist prior to this run.
   - In accordance with Phase 1 instructions, the evaluation dataset was formalized, annotated, and executed against the real academic corpus without fabricated numbers.

---

## 3. Dataset Construction & Annotation Protocol

To establish a defensible candidate universe, an 80-query benchmark dataset (`evaluation/benchmark_dataset.json`) was constructed:

### 3.1. In-Domain Syllabus Queries ($N_{pos} = 60$, Actual Class = Relevant)
Divided equally across all four KTU S7 B.Tech Computer Science & Engineering subjects indexed in PADAM:
- **CST401 — Artificial Intelligence (15 queries):** Intelligent agents, PEAS environments, Vacuum World, 8-Queens problem formulation, BFS/DFS, A* heuristic admissibility, Minimax, Alpha-Beta pruning, Propositional logic, Resolution refutation, Forward/Backward chaining, First-Order Logic (FOL), Unification, Hill Climbing search.
- **CET415 — Environmental Impact Assessment (15 queries):** EIA objectives, EIA process steps, Scoping, Baseline data collection, Ad-hoc method, Leopold Matrix, Network method, GIS Overlay method, Public Hearing, Environmental Management Plan (EMP), Rapid vs Comprehensive EIA, Mitigation measures, Air quality assessment, Environmental Clearance, Terms of Reference (TOR).
- **CST463 — Web Programming (15 queries):** Client-side vs Server-side scripting, CSS Box Model, Inline/Embedded/External CSS, CSS Selectors, WebSocket protocol vs HTTP, DOM tree navigation, Event Bubbling/Capturing, HTML5 semantic tags, Promises & Async/Await, Cookies vs LocalStorage vs SessionStorage, AJAX & XMLHttpRequest, CORS, CSS Flexbox, RESTful API design, HTML5 Canvas.
- **MCN401 — Industrial Safety Engineering (15 queries):** Four's of Safety (Engineering, Education, Enforcement, Enthusiasm), Heinrich's Domino Theory, Unsafe Acts vs Unsafe Conditions, Epidemiological Theory, Machine Safeguarding, Job Safety Analysis (JSA), Hazard Identification and Risk Assessment (HIRA), PPE categories, Accident Investigation, OSHA statutory standards, Fire classes & protection, Electrical safety hazards, Ergonomics, OHSMS, Safety Audits.

### 3.2. Out-of-Domain & Distractor Queries ($N_{neg} = 20$, Actual Class = Not Relevant)
To prevent the "Large Unreturned Corpus Fallacy" and allow meaningful measurement of **Specificity** and **False Positives**:
- **Technical Distractors (15 queries):** Rigorous engineering concepts outside KTU S7 CSE (e.g., Two-Phase Commit in distributed transactions, Quantum Chromodynamics, Carnot cycle in IC engines, PBFT Byzantine consensus, Medieval feudal land tenure, Calvin cycle photosynthesis, Keynesian aggregate demand, HIV retrovirus replication, Peloponnesian war diplomacy, Plate tectonics subduction, Portland cement manufacturing, Black-Scholes options PDE, VLIW compiler scheduling, Supersonic shockwaves).
- **Conversational Queries (5 queries):** Informal chitchat (e.g., "hello", "how are you today", "tell me a joke", "who is the prime minister", "write me a poem").

---

## 4. Evaluation Universe & Mathematical Formulation

### 4.1. The Unreturned Corpus Fallacy in RAG
In information retrieval over a corpus of 3,880 chunks, if every unreturned chunk is counted as a True Negative ($TN$), a system would report $> 3,800$ True Negatives per query. This would artificially inflate Specificity and Accuracy to $> 99.9\%$, completely concealing retrieval failure modes.

### 4.2. Defensible Query-Level Decision Universe
Instead, we define the evaluation universe over the student inquiry stream ($N = 80$):
- **Actual Positive ($y = 1$):** Question corresponds to documented KTU S7 syllabus content.
- **Actual Negative ($y = 0$):** Question corresponds to out-of-domain distractors or non-academic input.
- **Prediction Rule:** A pipeline predicts **Relevant ($\hat{y} = 1$)** if its top retrieved candidate chunk achieves a score $\ge \tau = 0.50$ (PADAM's production `RETRIEVAL_MIN_SCORE`) and aligns with the expected subject/topic. Otherwise, it predicts **Not Relevant ($\hat{y} = 0$)** (safely rejected / insufficient context).

### 4.3. Confusion Matrix Definitions:
$$\text{Precision} = \frac{TP}{TP + FP}$$
$$\text{Recall} = \frac{TP}{TP + FN}$$
$$\text{Specificity} = \frac{TN}{TN + FP}$$
$$\text{F1-Score} = \frac{2 \times \text{Precision} \times \text{Recall}}{\text{Precision} + \text{Recall}}$$
$$\text{Accuracy} = \frac{TP + TN}{TP + FP + FN + TN}$$

---

## 5. Measured Experimental Findings

### 5.1. Raw Confusion Matrix Counts ($N = 80$)

| Framework | TP | FP | FN | TN | Total |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Standard RAG (Dense Only)** | **55** | **20** | **5** | **0** | **80** |
| **Hybrid RAG (Dense + BM25 + RRF + Cross-Encoder)** | **51** | **2** | **9** | **18** | **80** |
| **Delta (Improvement)** | *-4* | **-18** | *+4* | **+18** | - |

### 5.2. Metric Performance Comparison

| Metric | Standard RAG | Hybrid RAG | Absolute Delta | Relative Gain |
| :--- | :---: | :---: | :---: | :---: |
| **Precision** | 73.33% (0.7333) | **96.23% (0.9623)** | **+22.90%** | **+31.2%** |
| **Recall** | **91.67% (0.9167)** | 85.00% (0.8500) | -6.67% | -7.3% |
| **Specificity** | 0.00% (0.0000) | **90.00% (0.9000)** | **+90.00%** | **+∞** |
| **F1-Score** | 0.8148 | **0.9027** | **+0.0879** | **+10.8%** |
| **Accuracy** | 68.75% (0.6875) | **86.25% (0.8625)** | **+17.50%** | **+25.5%** |

---

## 6. Scientific Analysis of Findings

### 6.1. Why Standard RAG Failed on Specificity (0.0% Specificity, 20 False Positives)
In pure dense vector retrieval, cosine similarity between sentence embeddings in high-dimensional space often yields moderate-to-high similarity ($0.52 - 0.75$) even for unrelated academic queries. For example:
- *"Explain the two-phase commit protocol in distributed transactions"* yielded a cosine similarity score of $0.6841$ against general database and AI search notes.
- Pure vector search lacked lexical keyword constraints and cross-attention validation, resulting in **100% false acceptance** of distractor questions.

### 6.2. How Hybrid RAG Suppressed False Positives (90.0% Specificity, 2 False Positives)
Hybrid RAG solved this vulnerability through three complementary layers:
1. **BM25 Lexical Anchoring:** Queries without exact vocabulary matches in KTU notes received low BM25 scores.
2. **Reciprocal Rank Fusion (RRF):** Distractor chunks retrieved by vector search alone received low combined reciprocal ranks.
3. **Cross-Encoder Neural Reranking:** The `ms-marco-TinyBERT-L-2-v2` cross-encoder evaluated full query-document cross-attention pairs. For distractor queries, cross-encoder logits dropped sharply to negative values (e.g. $-3.32$ to $-7.03$), mapping to near-zero confidence and suppressing false positives.

### 6.3. Precision vs Recall Trade-off
Hybrid RAG exhibited a minor decrease in raw Recall ($91.7\% \to 85.0\%$) because the strict cross-encoder threshold rejected a small number of peripheral or weakly-phrased queries. However, this was vastly outweighed by the elimination of 18 false positives, resulting in a **+22.9% surge in Precision** and an overall **F1-score jump from 0.815 to 0.903**.

---

## 7. Artifacts and File Manifest

1. **Comparison Diagram (High-Res PNG):**  
   `evaluation/confusion_matrix_comparison.png`  
   *Dimensions: 4800 × 2700 px (300 DPI), 16:9 Landscape, PowerPoint & Report ready.*
2. **Plotting Script:**  
   `evaluation/plot_confusion_matrix.py`  
   *Reproducible Matplotlib script with modern academic design system.*
3. **Evaluation Engine:**  
   `evaluation/run_evaluation.py`  
   *Automated benchmark runner evaluating Qdrant, BM25, RRF, and TinyBERT Cross-Encoder.*
4. **Benchmark Dataset:**  
   `evaluation/benchmark_dataset.json`  
   *Curated 80-query evaluation suite with ground truth relevance labels.*
5. **Output Metrics:**  
   `evaluation/results_metrics.json` & `evaluation/results_metrics.csv`  
   *Exported confusion matrix counts and calculated metrics.*
6. **Detailed Query Classifications:**  
   `evaluation/query_level_classifications.csv`  
   *Itemized per-query decisions, scores, and TP/FP/FN/TN assignments.*

---

## 8. Remaining Limitations

1. **Curriculum Scope:** Current evaluation covers KTU S7 Computer Science. Expansion to all semesters (S1–S8) will further enrich cross-subject distractor testing.
2. **Multi-Turn Context:** The benchmark evaluated single-turn academic queries. Multi-turn pronoun resolution (e.g., "Explain its formulation") represents the next evaluation phase.
3. **Reranker Latency:** Neural cross-encoders add $\approx 15-25\text{ ms}$ per query on CPU. While negligible for user experience, GPU acceleration or ONNX runtime optimization can be deployed in high-throughput production.
