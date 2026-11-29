import json
import pathlib
import matplotlib
import matplotlib.pyplot as plt
import matplotlib.patches as patches
import numpy as np

matplotlib.use("Agg")

def generate_confusion_matrix_diagram():
    # 1. Load measured results
    res_path = pathlib.Path(__file__).resolve().parent / "results_metrics.json"
    with open(res_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    std = data["standard_rag"]
    hyb = data["hybrid_rag"]
    delta = data["improvement_delta"]

    # 2. Figure Setup (16:9 Aspect Ratio, High Resolution)
    fig_w, fig_h = 16.0, 9.0
    fig = plt.figure(figsize=(fig_w, fig_h), dpi=300, facecolor="#F8FAFC")

    # Title & Subtitle
    fig.text(
        0.5, 0.945,
        "Standard RAG vs Hybrid RAG — Retrieval Evaluation",
        ha="center", va="top",
        fontsize=22, fontweight="bold",
        color="#0F172A", fontfamily="sans-serif"
    )
    fig.text(
        0.5, 0.910,
        "Comparative Confusion Matrix Analysis for PADAM — KTU S7 Academic Assistant",
        ha="center", va="top",
        fontsize=12, fontweight="normal",
        color="#475569", fontfamily="sans-serif"
    )

    # Coordinates for Left and Right Panels
    # [left, bottom, width, height]
    left_ax = fig.add_axes([0.07, 0.12, 0.40, 0.74])
    right_ax = fig.add_axes([0.53, 0.12, 0.40, 0.74])

    panels = [
        {
            "ax": left_ax,
            "title": "Standard RAG",
            "subtitle": "Dense Vector Retrieval Only (BAAI/bge-small-en-v1.5)",
            "matrix": [
                [std["TP"], std["FN"]],
                [std["FP"], std["TN"]]
            ],
            "metrics": std,
            "is_hybrid": False,
            "header_bg": "#E2E8F0",
            "header_text": "#1E293B",
        },
        {
            "ax": right_ax,
            "title": "Hybrid RAG",
            "subtitle": "Dense Retrieval + BM25 + RRF + Cross-Encoder Reranking",
            "matrix": [
                [hyb["TP"], hyb["FN"]],
                [hyb["FP"], hyb["TN"]]
            ],
            "metrics": hyb,
            "is_hybrid": True,
            "header_bg": "#0284C7",
            "header_text": "#FFFFFF",
        }
    ]

    for p in panels:
        ax = p["ax"]
        ax.set_facecolor("#FFFFFF")
        ax.set_xlim(0, 10)
        ax.set_ylim(0, 10)
        ax.axis("off")

        # Outer card container border
        card = patches.FancyBboxPatch(
            (0, 0), 10, 10,
            boxstyle="round,pad=0.0,rounding_size=0.25",
            edgecolor="#CBD5E1", facecolor="#FFFFFF",
            linewidth=1.5, zorder=1
        )
        ax.add_patch(card)

        # Panel Header Banner
        header = patches.FancyBboxPatch(
            (0, 8.6), 10, 1.4,
            boxstyle="round,pad=0.0,rounding_size=0.25",
            edgecolor="none", facecolor=p["header_bg"],
            zorder=2
        )
        ax.add_patch(header)
        # Rect to square off bottom of header
        ax.add_patch(patches.Rectangle((0, 8.6), 10, 0.5, facecolor=p["header_bg"], edgecolor="none", zorder=2))

        ax.text(
            5.0, 9.45, p["title"],
            ha="center", va="center",
            fontsize=16, fontweight="bold",
            color=p["header_text"], zorder=3
        )
        ax.text(
            5.0, 8.95, p["subtitle"],
            ha="center", va="center",
            fontsize=9.5, fontweight="500",
            color=p["header_text"] if p["is_hybrid"] else "#475569", zorder=3
        )

        # Column Labels (Predicted Class)
        ax.text(5.5, 8.20, "Predicted Class", ha="center", va="center", fontsize=11, fontweight="bold", color="#334155")
        ax.text(3.75, 7.75, "Relevant", ha="center", va="center", fontsize=10.5, fontweight="600", color="#0F172A")
        ax.text(7.25, 7.75, "Not Relevant", ha="center", va="center", fontsize=10.5, fontweight="600", color="#0F172A")

        # Row Labels (Actual Class)
        ax.text(0.35, 5.25, "Actual Class", ha="center", va="center", fontsize=11, fontweight="bold", color="#334155", rotation=90)
        ax.text(1.35, 6.40, "Relevant", ha="center", va="center", fontsize=10.5, fontweight="600", color="#0F172A")
        ax.text(1.35, 4.10, "Not\nRelevant", ha="center", va="center", fontsize=10, fontweight="600", color="#0F172A")

        # Matrix Cells:
        # Cell layout:
        # TP: (2.0, 5.25), size (3.5, 2.3)
        # FN: (5.5, 5.25), size (3.5, 2.3)
        # FP: (2.0, 2.95), size (3.5, 2.3)
        # TN: (5.5, 2.95), size (3.5, 2.3)
        cells_config = [
            {
                "rect": (2.0, 5.25, 3.5, 2.3),
                "val": p["matrix"][0][0],
                "type": "TP",
                "label": "True Positive (TP)",
                "sub": f"{p['matrix'][0][0] / 80 * 100:.1f}% of total ({p['matrix'][0][0]}/60 relevant)",
                "bg": "#DCFCE7",  # soft green
                "border": "#22C55E",
                "text_color": "#14532D",
            },
            {
                "rect": (5.5, 5.25, 3.5, 2.3),
                "val": p["matrix"][0][1],
                "type": "FN",
                "label": "False Negative (FN)",
                "sub": f"{p['matrix'][0][1] / 80 * 100:.1f}% of total ({p['matrix'][0][1]}/60 relevant)",
                "bg": "#FEE2E2" if p["matrix"][0][1] > 0 else "#F8FAFC",  # soft red
                "border": "#EF4444" if p["matrix"][0][1] > 0 else "#CBD5E1",
                "text_color": "#7F1D1D" if p["matrix"][0][1] > 0 else "#64748B",
            },
            {
                "rect": (2.0, 2.95, 3.5, 2.3),
                "val": p["matrix"][1][0],
                "type": "FP",
                "label": "False Positive (FP)",
                "sub": f"{p['matrix'][1][0] / 80 * 100:.1f}% of total ({p['matrix'][1][0]}/20 distractors)",
                "bg": "#FEE2E2" if p["matrix"][1][0] > 0 else "#F8FAFC",  # soft red
                "border": "#EF4444" if p["matrix"][1][0] > 0 else "#CBD5E1",
                "text_color": "#7F1D1D" if p["matrix"][1][0] > 0 else "#64748B",
            },
            {
                "rect": (5.5, 2.95, 3.5, 2.3),
                "val": p["matrix"][1][1],
                "type": "TN",
                "label": "True Negative (TN)",
                "sub": f"{p['matrix'][1][1] / 80 * 100:.1f}% of total ({p['matrix'][1][1]}/20 distractors)",
                "bg": "#DCFCE7" if p["matrix"][1][1] > 0 else "#F1F5F9",  # soft green
                "border": "#22C55E" if p["matrix"][1][1] > 0 else "#CBD5E1",
                "text_color": "#14532D" if p["matrix"][1][1] > 0 else "#64748B",
            },
        ]

        for c in cells_config:
            rx, ry, rw, rh = c["rect"]
            box = patches.FancyBboxPatch(
                (rx, ry), rw, rh,
                boxstyle="round,pad=0.0,rounding_size=0.15",
                edgecolor=c["border"], facecolor=c["bg"],
                linewidth=1.5, zorder=2
            )
            ax.add_patch(box)

            # Cell values
            cx = rx + rw / 2
            ax.text(
                cx, ry + rh * 0.65, str(c["val"]),
                ha="center", va="center",
                fontsize=24, fontweight="bold",
                color=c["text_color"], zorder=3
            )
            ax.text(
                cx, ry + rh * 0.32, c["label"],
                ha="center", va="center",
                fontsize=9.0, fontweight="bold",
                color=c["text_color"], zorder=3
            )
            ax.text(
                cx, ry + rh * 0.13, c["sub"],
                ha="center", va="center",
                fontsize=7.2, fontweight="normal",
                color=c["text_color"], zorder=3
            )

        # Performance Metrics Card (Bottom Area)
        # Background bar for metrics
        m_bar = patches.FancyBboxPatch(
            (0.5, 0.35), 9.0, 2.2,
            boxstyle="round,pad=0.0,rounding_size=0.15",
            edgecolor="#E2E8F0", facecolor="#F8FAFC",
            linewidth=1.0, zorder=2
        )
        ax.add_patch(m_bar)

        ax.text(5.0, 2.25, "Verified Classification Metrics", ha="center", va="center", fontsize=10, fontweight="bold", color="#334155", zorder=3)

        # Metrics layout: 5 items
        # Precision, Recall, Specificity, F1-Score, Accuracy
        m_data = p["metrics"]
        metric_items = [
            ("Precision", f"{m_data['Precision']*100:.1f}%", f"+{delta['precision']*100:.1f}%" if p["is_hybrid"] and delta['precision'] >= 0 else ""),
            ("Recall", f"{m_data['Recall']*100:.1f}%", f"{delta['recall']*100:.1f}%" if p["is_hybrid"] else ""),
            ("Specificity", f"{m_data['Specificity']*100:.1f}%", f"+{delta['specificity']*100:.1f}%" if p["is_hybrid"] and delta['specificity'] >= 0 else ""),
            ("F1-Score", f"{m_data['F1']:.3f}", f"+{delta['f1']:.3f}" if p["is_hybrid"] and delta['f1'] >= 0 else ""),
            ("Accuracy", f"{m_data['Accuracy']*100:.1f}%", f"+{delta['accuracy']*100:.1f}%" if p["is_hybrid"] and delta['accuracy'] >= 0 else ""),
        ]

        xs = [1.4, 3.2, 5.0, 6.8, 8.6]
        for (name, val_str, delta_str), x in zip(metric_items, xs):
            ax.text(x, 1.70, name, ha="center", va="center", fontsize=8.5, fontweight="600", color="#64748B", zorder=3)
            ax.text(x, 1.15, val_str, ha="center", va="center", fontsize=13, fontweight="bold", color="#0F172A", zorder=3)
            if p["is_hybrid"] and delta_str:
                d_color = "#16A34A" if ("+" in delta_str) else "#DC2626"
                ax.text(x, 0.65, delta_str, ha="center", va="center", fontsize=8.0, fontweight="bold", color=d_color, zorder=3)

    # Footer Metadata Description
    footer_text = (
        "Dataset: KTU S7 B.Tech Curriculum Benchmark (CST401 Artificial Intelligence, CET415 Environmental Impact Assessment, CST463 Web Programming, MCN401 Industrial Safety Engineering)\n"
        "Sample Size: N = 80 queries (60 in-domain syllabus questions, 20 out-of-domain distractors)  |  Knowledge Base: 3,880 chunks across 70 documents  |  Top-K = 4 candidates\n"
        "Relevance Threshold: τ = 0.50 (PADAM Grounding Criterion)  |  Hybrid Pipeline: Dense Cosine Similarity + BM25 Okapi + Reciprocal Rank Fusion (k=60) + TinyBERT Cross-Encoder"
    )
    fig.text(
        0.5, 0.045,
        footer_text,
        ha="center", va="center",
        fontsize=8.5, color="#64748B",
        linespacing=1.4,
        bbox=dict(boxstyle="round,pad=0.5", facecolor="#F1F5F9", edgecolor="#E2E8F0", linewidth=0.8)
    )

    # 3. Save high-resolution PNG
    out_dir = pathlib.Path(__file__).resolve().parent
    png_path = out_dir / "confusion_matrix_comparison.png"
    plt.savefig(png_path, dpi=300, facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close(fig)
    print(f"High-resolution confusion matrix diagram saved successfully to: {png_path}")

if __name__ == "__main__":
    generate_confusion_matrix_diagram()
