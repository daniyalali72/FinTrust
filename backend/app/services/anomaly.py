"""
Stage 3B: Rule-based anomaly detection.
Compares a document against EARLIER documents (smaller id) in the same DB session.
All point values and thresholds come from risk_config.py.
Messages are human-readable and include the specific numbers that triggered the rule.
"""
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from .. import models
from . import risk_config as cfg


def _parse_int(val) -> Optional[int]:
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _extract_number(inv_num: str) -> Optional[int]:
    """Extract trailing integer from an invoice number string, e.g. 'INV-001' -> 1."""
    if not inv_num:
        return None
    m = re.search(r"(\d+)\s*$", inv_num.strip())
    return int(m.group(1)) if m else None


def _extract_prefix(inv_num: str) -> Optional[str]:
    """Extract the alphabetic prefix, e.g. 'INV-001' -> 'INV-'."""
    if not inv_num:
        return None
    m = re.match(r"([A-Za-z][A-Za-z0-9\-_]*?)\d+\s*$", inv_num.strip())
    return m.group(1).upper() if m else None


def detect_anomalies(
    db: Session,
    document: models.InvoiceDocument,
    fields: dict,
) -> list[dict]:
    """
    Detect rule-based anomalies for the given document.
    Returns a list of {code, message, points}.
    Only compares against documents with a smaller id (earlier uploads).
    """
    anomalies: list[dict] = []

    # -----------------------------------------------------------------------
    # MISSING_REQUIRED_FIELDS
    # -----------------------------------------------------------------------
    required = ["invoice_number", "supplier_id", "buyer_id", "invoice_date",
                "total_amount_cents", "currency"]
    missing = [f for f in required if not fields.get(f)]
    if missing:
        anomalies.append({
            "code": "MISSING_REQUIRED_FIELDS",
            "message": f"Required fields are missing: {', '.join(missing)}.",
            "points": cfg.ANOMALY_POINTS["MISSING_REQUIRED_FIELDS"],
        })

    # -----------------------------------------------------------------------
    # DUE_BEFORE_INVOICE_DATE
    # -----------------------------------------------------------------------
    inv_date_str = fields.get("invoice_date")
    due_date_str = fields.get("due_date")
    if inv_date_str and due_date_str and due_date_str < inv_date_str:
        anomalies.append({
            "code": "DUE_BEFORE_INVOICE_DATE",
            "message": (
                f"Due date ({due_date_str}) is earlier than invoice date ({inv_date_str}). "
                "This is inconsistent and may indicate data tampering."
            ),
            "points": cfg.ANOMALY_POINTS["DUE_BEFORE_INVOICE_DATE"],
        })

    # -----------------------------------------------------------------------
    # TAX_INCONSISTENT
    # -----------------------------------------------------------------------
    tax = _parse_int(fields.get("tax_amount_cents"))
    total = _parse_int(fields.get("total_amount_cents"))
    if tax is not None and total is not None:
        if tax > total:
            anomalies.append({
                "code": "TAX_INCONSISTENT",
                "message": (
                    f"Tax amount (${tax / 100:,.2f}) exceeds total amount (${total / 100:,.2f}). "
                    "Tax cannot be greater than the invoice total."
                ),
                "points": cfg.ANOMALY_POINTS["TAX_INCONSISTENT"],
            })
        elif total > 0 and tax / total > cfg.TAX_INCONSISTENT_MAX_FRACTION:
            pct = tax / total * 100
            anomalies.append({
                "code": "TAX_INCONSISTENT",
                "message": (
                    f"Tax amount (${tax / 100:,.2f}) is {pct:.1f}% of the total "
                    f"(${total / 100:,.2f}), exceeding the {cfg.TAX_INCONSISTENT_MAX_FRACTION * 100:.0f}% threshold."
                ),
                "points": cfg.ANOMALY_POINTS["TAX_INCONSISTENT"],
            })

    # -----------------------------------------------------------------------
    # Fetch earlier documents for context-based rules
    # -----------------------------------------------------------------------
    earlier_docs = (
        db.query(models.InvoiceDocument)
        .filter(models.InvoiceDocument.id < document.id)
        .all()
    )

    supplier_id = fields.get("supplier_id")
    buyer_id = fields.get("buyer_id")

    # -----------------------------------------------------------------------
    # AMOUNT_ANOMALY
    # -----------------------------------------------------------------------
    if total is not None:
        supplier_docs = [
            d for d in earlier_docs
            if d.fields_json and
            json.loads(d.fields_json).get("supplier_id") == supplier_id
        ]
        supplier_amounts = [
            _parse_int(json.loads(d.fields_json).get("total_amount_cents"))
            for d in supplier_docs
        ]
        supplier_amounts = [a for a in supplier_amounts if a is not None]

        if len(supplier_amounts) >= 2:
            mean_amt = sum(supplier_amounts) / len(supplier_amounts)
            threshold = mean_amt * cfg.AMOUNT_ANOMALY_MEAN_MULTIPLIER
            if total > threshold:
                anomalies.append({
                    "code": "AMOUNT_ANOMALY",
                    "message": (
                        f"Invoice total (${total / 100:,.2f}) is more than "
                        f"{cfg.AMOUNT_ANOMALY_MEAN_MULTIPLIER:.0f}x the supplier's mean "
                        f"(${mean_amt / 100:,.2f} from {len(supplier_amounts)} earlier invoices)."
                    ),
                    "points": cfg.ANOMALY_POINTS["AMOUNT_ANOMALY"],
                })
        else:
            # Absolute threshold when fewer than 2 prior invoices
            if total >= cfg.AMOUNT_ANOMALY_ABS_THRESHOLD_CENTS:
                anomalies.append({
                    "code": "AMOUNT_ANOMALY",
                    "message": (
                        f"Invoice total (${total / 100:,.2f}) meets or exceeds the "
                        f"absolute threshold of "
                        f"${cfg.AMOUNT_ANOMALY_ABS_THRESHOLD_CENTS / 100:,.2f} "
                        f"with insufficient supplier history to assess normality."
                    ),
                    "points": cfg.ANOMALY_POINTS["AMOUNT_ANOMALY"],
                })

    # -----------------------------------------------------------------------
    # RAPID_SUBMISSIONS
    # -----------------------------------------------------------------------
    if supplier_id and document.created_at:
        # Use timezone-aware window
        doc_created = document.created_at
        if doc_created.tzinfo is None:
            # Treat naively-stored datetimes as UTC
            doc_created = doc_created.replace(tzinfo=timezone.utc)
        window_start = doc_created - timedelta(minutes=cfg.RAPID_SUBMISSIONS_WINDOW_MINUTES)

        rapid_count = 0
        for d in earlier_docs:
            if not d.fields_json:
                continue
            if json.loads(d.fields_json).get("supplier_id") != supplier_id:
                continue
            d_created = d.created_at
            if d_created is None:
                continue
            if d_created.tzinfo is None:
                d_created = d_created.replace(tzinfo=timezone.utc)
            if window_start <= d_created <= doc_created:
                rapid_count += 1

        if rapid_count >= cfg.RAPID_SUBMISSIONS_COUNT:
            anomalies.append({
                "code": "RAPID_SUBMISSIONS",
                "message": (
                    f"Supplier '{supplier_id}' has {rapid_count} other document(s) uploaded "
                    f"within the previous {cfg.RAPID_SUBMISSIONS_WINDOW_MINUTES} minutes. "
                    "Rapid repeat submissions may indicate automated abuse."
                ),
                "points": cfg.ANOMALY_POINTS["RAPID_SUBMISSIONS"],
            })

    # -----------------------------------------------------------------------
    # REPEATED_SUPPLIER_BUYER_PAIR
    # -----------------------------------------------------------------------
    if supplier_id and buyer_id and document.created_at:
        doc_created = document.created_at
        if doc_created.tzinfo is None:
            doc_created = doc_created.replace(tzinfo=timezone.utc)
        window_start = doc_created - timedelta(days=cfg.REPEATED_PAIR_WINDOW_DAYS)

        pair_count = 0
        for d in earlier_docs:
            if not d.fields_json:
                continue
            df = json.loads(d.fields_json)
            if df.get("supplier_id") != supplier_id or df.get("buyer_id") != buyer_id:
                continue
            d_created = d.created_at
            if d_created is None:
                continue
            if d_created.tzinfo is None:
                d_created = d_created.replace(tzinfo=timezone.utc)
            if window_start <= d_created <= doc_created:
                pair_count += 1

        if pair_count >= cfg.REPEATED_PAIR_COUNT:
            anomalies.append({
                "code": "REPEATED_SUPPLIER_BUYER_PAIR",
                "message": (
                    f"Supplier '{supplier_id}' and buyer '{buyer_id}' appear together "
                    f"in {pair_count} other document(s) in the past {cfg.REPEATED_PAIR_WINDOW_DAYS} days. "
                    "Unusually frequent pairings may warrant review."
                ),
                "points": cfg.ANOMALY_POINTS["REPEATED_SUPPLIER_BUYER_PAIR"],
            })

    # -----------------------------------------------------------------------
    # INVOICE_NUMBER_SEQUENCE
    # -----------------------------------------------------------------------
    inv_num = fields.get("invoice_number")
    if supplier_id and inv_num:
        this_prefix = _extract_prefix(inv_num)
        this_seq = _extract_number(inv_num)
        if this_prefix is not None and this_seq is not None:
            # Find earlier documents from same supplier with the same alphabetic prefix
            prev_seqs = []
            for d in earlier_docs:
                if not d.fields_json:
                    continue
                df = json.loads(d.fields_json)
                if df.get("supplier_id") != supplier_id:
                    continue
                prev_inv = df.get("invoice_number")
                if not prev_inv:
                    continue
                if _extract_prefix(prev_inv) == this_prefix:
                    ps = _extract_number(prev_inv)
                    if ps is not None:
                        prev_seqs.append(ps)

            if prev_seqs:
                max_prev = max(prev_seqs)
                if this_seq < max_prev:
                    anomalies.append({
                        "code": "INVOICE_NUMBER_SEQUENCE",
                        "message": (
                            f"Invoice number '{inv_num}' (sequence {this_seq}) is lower than "
                            f"a previously seen invoice from the same supplier "
                            f"(max sequence: {max_prev}). "
                            "Out-of-order numbering may indicate backdating."
                        ),
                        "points": cfg.ANOMALY_POINTS["INVOICE_NUMBER_SEQUENCE"],
                    })
                elif this_seq - max_prev > cfg.INVOICE_SEQ_MAX_JUMP:
                    jump = this_seq - max_prev
                    anomalies.append({
                        "code": "INVOICE_NUMBER_SEQUENCE",
                        "message": (
                            f"Invoice number '{inv_num}' (sequence {this_seq}) jumps "
                            f"{jump} ahead of the previous maximum ({max_prev}) from the same "
                            f"supplier, exceeding the allowed jump of {cfg.INVOICE_SEQ_MAX_JUMP}."
                        ),
                        "points": cfg.ANOMALY_POINTS["INVOICE_NUMBER_SEQUENCE"],
                    })

    return anomalies
