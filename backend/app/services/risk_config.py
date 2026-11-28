"""
Stage 3B: Configurable heuristic weights, thresholds, and point values.
All values here are CONFIGURABLE HEURISTICS, not calibrated fraud probabilities.
Adjust as needed for your dataset; a human bank officer makes the final decision.
"""

# ---------------------------------------------------------------------------
# Similarity weights (must sum to 1.0)
# ---------------------------------------------------------------------------
SIMILARITY_WEIGHTS = {
    "supplier_id":   0.15,   # exact match
    "supplier_name": 0.10,   # fuzzy (token_set_ratio)
    "buyer_id":      0.15,   # exact match
    "buyer_name":    0.10,   # fuzzy (token_set_ratio)
    "total_amount":  0.25,   # 1.0 if equal; scaled by relative difference
    "invoice_date":  0.10,   # 1.0 same day; 0.8 within 3d; 0.5 within 14d; 0 else
    "description":   0.15,   # fuzzy (token_set_ratio)
}
assert abs(sum(SIMILARITY_WEIGHTS.values()) - 1.0) < 1e-9, "Weights must sum to 1.0"

# Matching threshold: a field is "matching" if its per-field score >= this value
FIELD_MATCH_THRESHOLD = 0.9

# Amount similarity: score = max(0, 1 - relative_diff / AMOUNT_TOLERANCE_FRACTION)
AMOUNT_TOLERANCE_FRACTION = 0.05  # 5% difference → score 0

# Date similarity buckets (days -> score)
DATE_BUCKETS = [(0, 1.0), (3, 0.8), (14, 0.5)]  # (max_days_inclusive, score); else 0

# Text similarity: RapidFuzz fuzz.ratio/100 — supplementary, NOT in the score

# ---------------------------------------------------------------------------
# Anomaly point values
# ---------------------------------------------------------------------------
ANOMALY_POINTS = {
    "MISSING_REQUIRED_FIELDS":      15,
    "DUE_BEFORE_INVOICE_DATE":      25,
    "TAX_INCONSISTENT":             15,
    "AMOUNT_ANOMALY":               25,
    "RAPID_SUBMISSIONS":            10,
    "REPEATED_SUPPLIER_BUYER_PAIR": 10,
    "INVOICE_NUMBER_SEQUENCE":       5,
}

# AMOUNT_ANOMALY thresholds
AMOUNT_ANOMALY_MEAN_MULTIPLIER = 3.0   # flag if > N * mean of earlier invoices
AMOUNT_ANOMALY_ABS_THRESHOLD_CENTS = 100_000_000  # $1,000,000.00 absolute floor

# TAX_INCONSISTENT: flag if tax > this fraction of total
TAX_INCONSISTENT_MAX_FRACTION = 0.30

# RAPID_SUBMISSIONS: window and count
RAPID_SUBMISSIONS_WINDOW_MINUTES = 10
RAPID_SUBMISSIONS_COUNT = 3

# REPEATED_SUPPLIER_BUYER_PAIR: window and count
REPEATED_PAIR_WINDOW_DAYS = 7
REPEATED_PAIR_COUNT = 3

# INVOICE_NUMBER_SEQUENCE max allowed forward jump
INVOICE_SEQ_MAX_JUMP = 100

# ---------------------------------------------------------------------------
# Duplicate point values
# ---------------------------------------------------------------------------
DUPLICATE_POINTS = {
    "EXACT_FILE":        70,
    "SAME_FINGERPRINT":  60,
    "SIMILAR":           40,  # base; scaled up by proximity to 1.0
}
SIMILAR_THRESHOLD = 0.85     # min similarity to trigger SIMILAR duplicate type
SIMILAR_MAX_BONUS  = 20      # extra points for similarity close to 1.0

# ---------------------------------------------------------------------------
# Risk levels (inclusive lower bound)
# ---------------------------------------------------------------------------
RISK_LEVELS = [
    (80, "CRITICAL"),
    (60, "HIGH"),
    (30, "MEDIUM"),
    (0,  "LOW"),
]

RISK_RECOMMENDATIONS = {
    "LOW":      "ELIGIBLE_FOR_BANK_REVIEW",
    "MEDIUM":   "ADDITIONAL_VERIFICATION",
    "HIGH":     "MANUAL_REVIEW",
    "CRITICAL": "BLOCK_AUTOMATIC_APPROVAL",
}

DISCLAIMER = (
    "Heuristic, rule-based assessment on synthetic data. "
    "Not a validated fraud probability. "
    "A human bank officer makes the final decision."
)
