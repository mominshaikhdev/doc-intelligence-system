from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.config import settings
from app.schemas import InvoiceExtractionPayload

VALID_CURRENCIES = {"USD", "EUR", "GBP", "CAD", "AUD", "JPY", "INR", "BDT", "CHF", "CNY", "SGD"}
REQUIRED_FIELDS = ("invoice_number", "invoice_date", "supplier_name", "total", "currency")


@dataclass
class ValidationFinding:
    rule_code: str
    severity: str  # error | warning | info
    field: str | None
    message: str
    details: dict[str, Any] | None = None


def validate_extraction(
    payload: InvoiceExtractionPayload,
    existing_records: list[dict[str, Any]] | None = None,
    current_document_id: str | None = None,
    current_file_type: str | None = None,
    tolerance: float | None = None,
) -> tuple[list[ValidationFinding], bool]:
    """Task 3: Run all financial, schema, arithmetic, and duplicate validation rules."""
    tol = tolerance if tolerance is not None else settings.amount_tolerance
    findings: list[ValidationFinding] = []

    # check required fields
    for field_name in REQUIRED_FIELDS:
        val = getattr(payload, field_name)
        if val is None or (isinstance(val, str) and not val.strip()):
            findings.append(
                ValidationFinding(
                    rule_code="MISSING_REQUIRED_FIELD",
                    severity="error",
                    field=field_name,
                    message=f"Required field '{field_name}' is missing or could not be extracted.",
                )
            )

    # Optional but recommended field warning
    if not payload.customer_name:
        findings.append(
            ValidationFinding(
                rule_code="MISSING_RECOMMENDED_FIELD",
                severity="warning",
                field="customer_name",
                message="Customer name was not detected in the document.",
            )
        )

    # validate date format and range
    if payload.invoice_date:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", payload.invoice_date):
            findings.append(
                ValidationFinding(
                    rule_code="INVALID_DATE_FORMAT",
                    severity="warning",
                    field="invoice_date",
                    message=f"Invoice date '{payload.invoice_date}' could not be normalized to ISO YYYY-MM-DD.",
                )
            )
        else:
            try:
                parsed = datetime.strptime(payload.invoice_date, "%Y-%m-%d")
                if parsed.year < 2000 or parsed.year > 2035:
                    findings.append(
                        ValidationFinding(
                            rule_code="SUSPICIOUS_DATE_RANGE",
                            severity="warning",
                            field="invoice_date",
                            message=f"Invoice date '{payload.invoice_date}' is outside expected business range (2000-2035).",
                        )
                    )
            except ValueError:
                findings.append(
                    ValidationFinding(
                        rule_code="INVALID_DATE_VALUE",
                        severity="error",
                        field="invoice_date",
                        message=f"Invoice date '{payload.invoice_date}' is not a valid calendar date.",
                    )
                )

    # check currency code
    if payload.currency and payload.currency.upper() not in VALID_CURRENCIES:
        findings.append(
            ValidationFinding(
                rule_code="UNRECOGNIZED_CURRENCY",
                severity="warning",
                field="currency",
                message=f"Currency '{payload.currency}' is not in the standard ISO-4217 allowlist.",
            )
        )

    # reject negative amounts unless handled as credit note
    for num_field in ("subtotal", "tax", "total"):
        val = getattr(payload, num_field)
        if val is not None and val < 0:
            findings.append(
                ValidationFinding(
                    rule_code="NEGATIVE_AMOUNT",
                    severity="error",
                    field=num_field,
                    message=f"Field '{num_field}' has a negative numeric value ({val}). Verify if this is a credit note.",
                    details={"value": val},
                )
            )

    if payload.total is not None and payload.total == 0:
        findings.append(
            ValidationFinding(
                rule_code="ZERO_TOTAL_AMOUNT",
                severity="warning",
                field="total",
                message="Invoice total amount is 0.00.",
            )
        )

    # verify line item math and subtotal sum
    line_sum = 0.0
    valid_line_amounts = 0
    for idx, item in enumerate(payload.line_items, start=1):
        if item.quantity is not None and item.quantity < 0:
            findings.append(
                ValidationFinding(
                    rule_code="INVALID_LINE_ITEM_NUMERIC",
                    severity="error",
                    field="line_items",
                    message=f"Line item #{idx} ('{item.description}') has negative quantity ({item.quantity}).",
                )
            )
        if item.unit_price is not None and item.unit_price < 0:
            findings.append(
                ValidationFinding(
                    rule_code="INVALID_LINE_ITEM_NUMERIC",
                    severity="error",
                    field="line_items",
                    message=f"Line item #{idx} ('{item.description}') has negative unit price ({item.unit_price}).",
                )
            )
        if item.quantity is not None and item.unit_price is not None and item.amount is not None:
            expected_amt = round(item.quantity * item.unit_price, 2)
            if abs(expected_amt - item.amount) > tol:
                findings.append(
                    ValidationFinding(
                        rule_code="LINE_ITEM_CALC_MISMATCH",
                        severity="error",
                        field="line_items",
                        message=(
                            f"Line item #{idx} ('{item.description}'): qty ({item.quantity}) × "
                            f"unit_price ({item.unit_price}) = {expected_amt:.2f}, but amount is {item.amount:.2f}."
                        ),
                        details={
                            "line_index": idx,
                            "expected_amount": expected_amt,
                            "actual_amount": item.amount,
                            "difference": round(item.amount - expected_amt, 2),
                        },
                    )
                )
        if item.amount is not None:
            line_sum += item.amount
            valid_line_amounts += 1

    if valid_line_amounts > 0 and payload.subtotal is not None:
        line_sum_rounded = round(line_sum, 2)
        if abs(line_sum_rounded - payload.subtotal) > tol:
            findings.append(
                ValidationFinding(
                    rule_code="LINE_ITEMS_SUBTOTAL_MISMATCH",
                    severity="error",
                    field="subtotal",
                    message=(
                        f"Sum of line items ({line_sum_rounded:.2f}) does not match "
                        f"subtotal ({payload.subtotal:.2f})."
                    ),
                    details={
                        "line_items_sum": line_sum_rounded,
                        "subtotal": payload.subtotal,
                        "difference": round(payload.subtotal - line_sum_rounded, 2),
                    },
                )
            )

    # check subtotal + tax matches total
    if payload.subtotal is not None and payload.total is not None:
        tax_val = payload.tax if payload.tax is not None else 0.0
        expected_total = round(payload.subtotal + tax_val, 2)
        if abs(expected_total - payload.total) > tol:
            findings.append(
                ValidationFinding(
                    rule_code="TOTAL_RECONCILIATION_MISMATCH",
                    severity="error",
                    field="total",
                    message=(
                        f"Subtotal ({payload.subtotal:.2f}) + Tax ({tax_val:.2f}) = "
                        f"{expected_total:.2f}, which does not match Total ({payload.total:.2f})."
                    ),
                    details={
                        "subtotal": payload.subtotal,
                        "tax": tax_val,
                        "expected_total": expected_total,
                        "actual_total": payload.total,
                        "difference": round(payload.total - expected_total, 2),
                    },
                )
            )

    # flag duplicates within the same document class (cross-format pairs are handled by cross-verification)
    if existing_records and payload.invoice_number:
        norm_inv = payload.invoice_number.strip().upper()
        norm_sup = (payload.supplier_name or "").strip().lower()
        cur_is_sheet = current_file_type in ("xlsx", "xls", "csv") if current_file_type else None
        for existing in existing_records:
            if current_document_id and existing.get("document_id") == current_document_id:
                continue
            ex_ft = existing.get("file_type")
            if cur_is_sheet is not None and ex_ft:
                if (ex_ft in ("xlsx", "xls", "csv")) != cur_is_sheet:
                    continue
            ex_inv = (existing.get("invoice_number") or "").strip().upper()
            ex_sup = (existing.get("supplier_name") or "").strip().lower()
            if ex_inv and ex_inv == norm_inv:
                same_supplier = (not norm_sup or not ex_sup) or (norm_sup == ex_sup)
                if same_supplier:
                    findings.append(
                        ValidationFinding(
                            rule_code="DUPLICATE_INVOICE",
                            severity="error",
                            field="invoice_number",
                            message=(
                                f"Duplicate invoice '{payload.invoice_number}' detected "
                                f"(already exists in document {existing.get('document_id')})."
                            ),
                            details={
                                "duplicate_document_id": existing.get("document_id"),
                                "duplicate_extraction_id": existing.get("id"),
                            },
                        )
                    )
                    break

    needs_review = any(f.severity == "error" for f in findings)
    return findings, needs_review
