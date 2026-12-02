from __future__ import annotations

import uuid
from typing import Any

from app.config import settings
from app.database import utcnow


def _norm_key(val: str | None) -> str:
    return (val or "").strip().upper()


def _is_spreadsheet(file_type: str) -> bool:
    return file_type in ("xlsx", "xls", "csv")


def _compare_records(src: dict[str, Any], tgt: dict[str, Any], tol: float) -> list[dict[str, Any]]:
    discrepancies: list[dict[str, Any]] = []

    for num_field in ("subtotal", "tax", "total"):
        a = src.get(num_field)
        b = tgt.get(num_field)
        if a is not None and b is not None and abs(float(a) - float(b)) > tol:
            discrepancies.append(
                {
                    "field": num_field,
                    "source_value": a,
                    "target_value": b,
                    "difference": round(float(a) - float(b), 2),
                }
            )

    if src.get("invoice_date") and tgt.get("invoice_date") and src["invoice_date"] != tgt["invoice_date"]:
        discrepancies.append(
            {
                "field": "invoice_date",
                "source_value": src["invoice_date"],
                "target_value": tgt["invoice_date"],
            }
        )

    if src.get("currency") and tgt.get("currency") and src["currency"].upper() != tgt["currency"].upper():
        discrepancies.append(
            {
                "field": "currency",
                "source_value": src["currency"],
                "target_value": tgt["currency"],
            }
        )

    src_sup = (src.get("supplier_name") or "").strip().lower()
    tgt_sup = (tgt.get("supplier_name") or "").strip().lower()
    if src_sup and tgt_sup and src_sup != tgt_sup and (src_sup not in tgt_sup and tgt_sup not in src_sup):
        discrepancies.append(
            {
                "field": "supplier_name",
                "source_value": src.get("supplier_name"),
                "target_value": tgt.get("supplier_name"),
            }
        )

    return discrepancies


def run_cross_verification(
    documents_by_id: dict[str, dict[str, Any]],
    extractions: list[dict[str, Any]],
    mode: str = "all",
    tolerance: float | None = None,
) -> tuple[str, list[dict[str, Any]], dict[str, int]]:
    """Perform PDF-to-PDF and PDF-to-Excel/CSV cross-verification across extracted records."""
    tol = tolerance if tolerance is not None else settings.amount_tolerance
    run_id = str(uuid.uuid4())
    now = utcnow()

    pdf_records: list[dict[str, Any]] = []
    sheet_records: list[dict[str, Any]] = []

    for ext in extractions:
        doc = documents_by_id.get(ext["document_id"])
        if not doc:
            continue
        enriched = {
            **ext,
            "filename": doc["filename"],
            "file_type": doc["file_type"],
        }
        if _is_spreadsheet(doc["file_type"]):
            sheet_records.append(enriched)
        else:
            pdf_records.append(enriched)

    results: list[dict[str, Any]] = []
    seq = 1

    # compare PDFs and images against spreadsheet ledgers
    if mode in ("all", "pdf_to_spreadsheet") and (pdf_records or sheet_records):
        sheet_by_inv: dict[str, list[dict[str, Any]]] = {}
        for srec in sheet_records:
            k = _norm_key(srec.get("invoice_number"))
            if k:
                sheet_by_inv.setdefault(k, []).append(srec)

        matched_sheet_ids: set[str] = set()
        for prec in pdf_records:
            k = _norm_key(prec.get("invoice_number"))
            if not k:
                continue
            matches = sheet_by_inv.get(k, [])
            if not matches:
                if sheet_records:
                    results.append(
                        {
                            "id": seq,
                            "run_id": run_id,
                            "verification_type": "pdf_to_spreadsheet",
                            "status": "missing_in_counterpart",
                            "invoice_number": prec.get("invoice_number"),
                            "source_document_id": prec["document_id"],
                            "target_document_id": None,
                            "source_filename": prec["filename"],
                            "target_filename": None,
                            "discrepancies": [
                                {"field": "invoice_number", "message": "Invoice found in PDF/Image but missing from spreadsheet ledger."}
                            ],
                            "confidence": 1.0,
                            "created_at": now,
                        }
                    )
                    seq += 1
            else:
                for srec in matches:
                    matched_sheet_ids.add(srec["id"])
                    diffs = _compare_records(prec, srec, tol)
                    results.append(
                        {
                            "id": seq,
                            "run_id": run_id,
                            "verification_type": "pdf_to_spreadsheet",
                            "status": "discrepancy" if diffs else "matched",
                            "invoice_number": prec.get("invoice_number"),
                            "source_document_id": prec["document_id"],
                            "target_document_id": srec["document_id"],
                            "source_filename": prec["filename"],
                            "target_filename": srec["filename"],
                            "discrepancies": diffs,
                            "confidence": 0.98 if not diffs else 0.95,
                            "created_at": now,
                        }
                    )
                    seq += 1

        # Spreadsheet invoices missing from PDFs
        if pdf_records:
            for srec in sheet_records:
                if srec["id"] in matched_sheet_ids or not srec.get("invoice_number"):
                    continue
                results.append(
                    {
                        "id": seq,
                        "run_id": run_id,
                        "verification_type": "pdf_to_spreadsheet",
                        "status": "missing_in_counterpart",
                        "invoice_number": srec.get("invoice_number"),
                        "source_document_id": srec["document_id"],
                        "target_document_id": None,
                        "source_filename": srec["filename"],
                        "target_filename": None,
                        "discrepancies": [
                            {"field": "invoice_number", "message": "Invoice found in spreadsheet ledger but missing from uploaded PDFs/Images."}
                        ],
                        "confidence": 1.0,
                        "created_at": now,
                    }
                )
                seq += 1

    # compare matching invoice numbers across different PDF/image files
    if mode in ("all", "pdf_to_pdf") and len(pdf_records) >= 2:
        pdf_by_inv: dict[str, list[dict[str, Any]]] = {}
        for prec in pdf_records:
            k = _norm_key(prec.get("invoice_number"))
            if k:
                pdf_by_inv.setdefault(k, []).append(prec)

        for inv_key, group in pdf_by_inv.items():
            if len(group) < 2:
                continue
            base = group[0]
            for other in group[1:]:
                if base["document_id"] == other["document_id"]:
                    continue
                diffs = _compare_records(base, other, tol)
                results.append(
                    {
                        "id": seq,
                        "run_id": run_id,
                        "verification_type": "pdf_to_pdf",
                        "status": "discrepancy" if diffs else "matched",
                        "invoice_number": base.get("invoice_number"),
                        "source_document_id": base["document_id"],
                        "target_document_id": other["document_id"],
                        "source_filename": base["filename"],
                        "target_filename": other["filename"],
                        "discrepancies": diffs,
                        "confidence": 0.98 if not diffs else 0.95,
                        "created_at": now,
                    }
                )
                seq += 1

    summary = {
        "total": len(results),
        "matched": sum(1 for r in results if r["status"] == "matched"),
        "discrepancy": sum(1 for r in results if r["status"] == "discrepancy"),
        "missing_in_counterpart": sum(1 for r in results if r["status"] == "missing_in_counterpart"),
    }
    return run_id, results, summary
