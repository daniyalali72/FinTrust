"""
Stage 3B: Explainable, heuristic risk scoring.
Takes the best-match result and anomaly list; produces a final risk assessment.
All weights and thresholds come from risk_config.py.
No ML. Everything is auditable rule application.
"""
from typing import Optional
from . import risk_config as cfg


def _level_for(score: int) -> str:
    for threshold, level in cfg.RISK_LEVELS:
        if score >= threshold:
            return level
    return "LOW"


def compute_risk(
    best_match: Optional[dict],
    anomalies: list[dict],
) -> dict:
    """
    Compute explainable risk score.

    best_match keys (may be None):
        duplicate_type       "EXACT_FILE" | "SAME_FINGERPRINT" | "SIMILAR" | "NONE"
        similarity           float
        matched_document_id  int | None
        matched_invoice_key  str | None
        matching_fields      list[str]
        differences          list[dict]

    Returns full risk assessment dict.
    """
    explanation: list[str] = []

    # --- Duplicate points ---
    dup_type = "NONE"
    dup_similarity: Optional[float] = None
    matched_doc_id: Optional[int] = None
    matched_inv_key: Optional[str] = None
    matching_fields: list = []
    differences: list = []
    dup_points = 0

    if best_match:
        dup_type = best_match.get("duplicate_type", "NONE")
        dup_similarity = best_match.get("similarity")
        matched_doc_id = best_match.get("matched_document_id")
        matched_inv_key = best_match.get("matched_invoice_key")
        matching_fields = best_match.get("matching_fields", [])
        differences = best_match.get("differences", [])

        if dup_type == "EXACT_FILE":
            dup_points = cfg.DUPLICATE_POINTS["EXACT_FILE"]
            explanation.append(
                f"Exact file duplicate of document #{matched_doc_id} "
                f"(same SHA-256 hash): +{dup_points} points."
            )
        elif dup_type == "SAME_FINGERPRINT":
            dup_points = cfg.DUPLICATE_POINTS["SAME_FINGERPRINT"]
            explanation.append(
                f"Same canonical invoice fingerprint as document #{matched_doc_id} "
                f"(same supplier/buyer/amount/date/currency, different file): +{dup_points} points."
            )
        elif dup_type == "SIMILAR":
            base = cfg.DUPLICATE_POINTS["SIMILAR"]
            bonus = round(
                (dup_similarity - cfg.SIMILAR_THRESHOLD) / (1.0 - cfg.SIMILAR_THRESHOLD) * cfg.SIMILAR_MAX_BONUS
            ) if dup_similarity is not None else 0
            dup_points = base + bonus
            explanation.append(
                f"Structurally similar to document #{matched_doc_id} "
                f"(similarity {dup_similarity:.3f} >= {cfg.SIMILAR_THRESHOLD}): "
                f"+{base} base +{bonus} proximity bonus = +{dup_points} points."
            )
        # NONE → 0 points, no explanation line

    # --- Anomaly points ---
    anomaly_total = sum(a["points"] for a in anomalies)
    for a in anomalies:
        explanation.append(f"Anomaly [{a['code']}]: {a['message']} (+{a['points']} points)")

    # --- Total ---
    total = min(100, dup_points + anomaly_total)
    risk_level = _level_for(total)
    recommendation = cfg.RISK_RECOMMENDATIONS[risk_level]

    if not explanation:
        explanation.append("No duplicate matches or anomalies detected.")

    explanation.append(
        f"Total risk score: {total}/100 → {risk_level} ({recommendation})."
    )

    return {
        "risk_score": total,
        "risk_level": risk_level,
        "detected_anomalies": anomalies,
        "duplicate_type": dup_type,
        "duplicate_similarity": dup_similarity,
        "matched_document_id": matched_doc_id,
        "matched_invoice_key": matched_inv_key,
        "matching_fields": matching_fields,
        "differences": differences,
        "explanation": explanation,
        "recommendation": recommendation,
        "disclaimer": cfg.DISCLAIMER,
    }
