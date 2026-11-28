"""
Stage 3B: Structured + text similarity between two invoice documents.
Invoice number is excluded from the weighted score but always reported in differences.
All weights and thresholds come from risk_config.py.
"""
import re
from datetime import date, datetime
from typing import Optional

from rapidfuzz import fuzz

from . import risk_config as cfg


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _exact(a, b) -> float:
    """1.0 if both present and equal (case-insensitive), 0.0 otherwise."""
    if a is None or b is None:
        return 0.0
    return 1.0 if str(a).strip().upper() == str(b).strip().upper() else 0.0


def _fuzzy(a, b) -> float:
    """RapidFuzz token_set_ratio normalised to 0..1. 0 if either is missing."""
    if not a or not b:
        return 0.0
    return fuzz.token_set_ratio(str(a), str(b)) / 100.0


def _amount_score(a: Optional[int], b: Optional[int]) -> float:
    """1.0 if equal; scaled by relative difference; 0 if either missing."""
    if a is None or b is None:
        return 0.0
    if a == b:
        return 1.0
    if a == 0 and b == 0:
        return 1.0
    denom = max(abs(a), abs(b))
    rel_diff = abs(a - b) / denom
    return max(0.0, 1.0 - rel_diff / cfg.AMOUNT_TOLERANCE_FRACTION)


def _date_score(a: Optional[str], b: Optional[str]) -> float:
    """Compare ISO date strings by calendar-day distance."""
    if not a or not b:
        return 0.0
    try:
        da = date.fromisoformat(a)
        db = date.fromisoformat(b)
    except ValueError:
        return 0.0
    diff = abs((da - db).days)
    for max_days, score in cfg.DATE_BUCKETS:
        if diff <= max_days:
            return score
    return 0.0


def _normalise_text(text: str) -> str:
    """Lowercase, collapse whitespace, remove invoice number line."""
    text = text.lower()
    # Remove the invoice number line so it doesn't bias text similarity
    text = re.sub(r"invoice\s+number\s*:\s*\S+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def compare_documents(
    fields_a: dict,
    fields_b: dict,
    text_a: str = "",
    text_b: str = "",
) -> dict:
    """
    Compare two invoice documents and return a similarity result dict.

    Returns:
        score            float 0..1  — weighted structured score
        field_scores     dict        — per-field score breakdown
        matching_fields  list[str]   — fields with score >= FIELD_MATCH_THRESHOLD
        differences      list[dict]  — {field, a, b} for all differing fields
                                       (invoice_number included even though not scored)
        text_similarity  float       — supplementary RapidFuzz ratio (NOT in score)
    """
    w = cfg.SIMILARITY_WEIGHTS

    field_scores = {
        "supplier_id":   _exact(fields_a.get("supplier_id"),   fields_b.get("supplier_id")),
        "supplier_name": _fuzzy(fields_a.get("supplier_name"), fields_b.get("supplier_name")),
        "buyer_id":      _exact(fields_a.get("buyer_id"),      fields_b.get("buyer_id")),
        "buyer_name":    _fuzzy(fields_a.get("buyer_name"),    fields_b.get("buyer_name")),
        "total_amount":  _amount_score(
            fields_a.get("total_amount_cents"), fields_b.get("total_amount_cents")
        ),
        "invoice_date":  _date_score(
            fields_a.get("invoice_date"), fields_b.get("invoice_date")
        ),
        "description":   _fuzzy(fields_a.get("description"), fields_b.get("description")),
    }

    score = sum(w[k] * v for k, v in field_scores.items())

    matching_fields = [k for k, v in field_scores.items() if v >= cfg.FIELD_MATCH_THRESHOLD]

    # Differences: ALL scored fields that don't match, PLUS invoice_number always
    differences = []
    scored_field_map = {
        "supplier_id":   ("supplier_id",   "supplier_id"),
        "supplier_name": ("supplier_name", "supplier_name"),
        "buyer_id":      ("buyer_id",      "buyer_id"),
        "buyer_name":    ("buyer_name",    "buyer_name"),
        "total_amount":  ("total_amount_cents", "total_amount_cents"),
        "invoice_date":  ("invoice_date",  "invoice_date"),
        "description":   ("description",   "description"),
    }
    for score_key, (fa, fb) in scored_field_map.items():
        va = fields_a.get(fa)
        vb = fields_b.get(fb)
        if va != vb:
            differences.append({"field": score_key, "a": va, "b": vb})

    # Always include invoice_number in differences
    inv_a = fields_a.get("invoice_number")
    inv_b = fields_b.get("invoice_number")
    if inv_a != inv_b:
        differences.append({"field": "invoice_number", "a": inv_a, "b": inv_b})

    # Text similarity (supplementary)
    text_similarity = 0.0
    if text_a and text_b:
        norm_a = _normalise_text(text_a)
        norm_b = _normalise_text(text_b)
        text_similarity = fuzz.ratio(norm_a, norm_b) / 100.0

    return {
        "score": round(score, 6),
        "field_scores": {k: round(v, 6) for k, v in field_scores.items()},
        "matching_fields": matching_fields,
        "differences": differences,
        "text_similarity": round(text_similarity, 6),
    }
