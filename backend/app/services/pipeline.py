from __future__ import annotations

import asyncio
import logging
import time
import uuid
from pathlib import Path
from typing import Any

from app.database import utcnow
from app.schemas import InvoiceExtractionPayload, LineItemSchema, ManualCorrectionRequest
from app.services.extractor import extract_document_records
from app.services.processor import DocumentProcessingError, process_document_file
from app.services.search import compute_embedding
from app.services.validator import validate_extraction

logger = logging.getLogger(__name__)


async def _log_history(
    db: Any,
    document_id: str,
    event_type: str,
    message: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    await db["processing_history"].insert_one(
        {
            "id": int(time.time() * 1_000_000) % 2_000_000_000,
            "document_id": document_id,
            "event_type": event_type,
            "message": message,
            "metadata": metadata or {},
            "created_at": utcnow(),
        }
    )


async def process_document_job(db: Any, document_id: str) -> None:
    """Background worker job: OCR/Parse -> AI Extract -> Validate -> Embed -> Persist in MongoDB."""
    started = time.perf_counter()
    doc = await db["documents"].find_one({"id": document_id})
    if not doc:
        logger.warning("Document %s not found for processing.", document_id)
        return

    await db["documents"].update_one(
        {"id": document_id},
        {
            "$set": {
                "status": "processing",
                "progress": 5.0,
                "error_message": None,
                "updated_at": utcnow(),
            }
        },
    )
    await _log_history(db, document_id, "started", f"Started processing '{doc['filename']}'.")

    # Clear prior outputs on reprocess
    await db["document_pages"].delete_many({"document_id": document_id})
    await db["extractions"].delete_many({"document_id": document_id})
    await db["validation_issues"].delete_many({"document_id": document_id})

    loop = asyncio.get_running_loop()

    async def _update_progress(done_pages: int, total_pages: int, pct: float) -> None:
        await db["documents"].update_one(
            {"id": document_id},
            {
                "$set": {
                    "total_pages": total_pages,
                    "processed_pages": done_pages,
                    "progress": round(pct, 1),
                    "updated_at": utcnow(),
                }
            },
        )

    def _progress_cb(done_pages: int, total_pages: int) -> None:
        pct = min(65.0, 10.0 + (done_pages / max(total_pages, 1)) * 55.0)
        asyncio.run_coroutine_threadsafe(_update_progress(done_pages, total_pages, pct), loop)

    try:
        processed = await asyncio.to_thread(
            process_document_file,
            Path(doc["stored_path"]),
            doc["filename"],
            _progress_cb,
        )

        # Persist pages
        if processed.pages:
            page_docs = [
                {
                    "document_id": document_id,
                    "page_number": p.page_number,
                    "sheet_name": p.sheet_name,
                    "text": p.text,
                    "ocr_used": p.ocr_used,
                    "ocr_confidence": p.ocr_confidence,
                    "structured_rows": p.structured_rows,
                }
                for p in processed.pages
            ]
            await db["document_pages"].insert_many(page_docs)

        await db["documents"].update_one(
            {"id": document_id},
            {
                "$set": {
                    "total_pages": processed.total_pages,
                    "processed_pages": processed.total_pages,
                    "ocr_used": processed.ocr_used,
                    "extracted_text": processed.full_text,
                    "progress": 70.0,
                    "updated_at": utcnow(),
                }
            },
        )
        await _log_history(
            db,
            document_id,
            "parsed",
            f"Parsed {processed.total_pages} page(s)/sheet(s) (OCR used: {processed.ocr_used}).",
            {"total_pages": processed.total_pages, "ocr_used": processed.ocr_used},
        )

        # run structured extraction (Groq / Gemini / OpenAI / local fallback)
        extracted_records = await extract_document_records(processed)
        await db["documents"].update_one(
            {"id": document_id},
            {"$set": {"progress": 85.0, "updated_at": utcnow()}},
        )

        # Fetch existing extractions for duplicate detection
        existing_records = await db["extractions"].find(
            {"document_id": {"$ne": document_id}},
            {"id": 1, "document_id": 1, "invoice_number": 1, "supplier_name": 1, "total": 1, "file_type": 1},
        ).to_list(length=5000)

        any_needs_review = False
        issue_seq = int(time.time() * 1000) % 1_000_000
        now = utcnow()
        embedding_parts = [doc["filename"], processed.full_text[:6000]]

        for rec_idx, (payload, method) in enumerate(extracted_records):
            ext_id = str(uuid.uuid4())
            findings, needs_review = validate_extraction(
                payload,
                existing_records=existing_records,
                current_document_id=document_id,
                current_file_type=doc["file_type"],
            )
            if needs_review:
                any_needs_review = True

            ext_doc = {
                "id": ext_id,
                "document_id": document_id,
                "file_type": doc["file_type"],
                "record_index": rec_idx,
                "invoice_number": payload.invoice_number,
                "invoice_date": payload.invoice_date,
                "supplier_name": payload.supplier_name,
                "customer_name": payload.customer_name,
                "subtotal": payload.subtotal,
                "tax": payload.tax,
                "total": payload.total,
                "currency": payload.currency,
                "line_items": [li.model_dump() for li in payload.line_items],
                "confidence": payload.confidence,
                "extraction_method": method,
                "needs_review": needs_review,
                "is_manually_corrected": False,
                "source_pages": payload.source_pages,
                "created_at": now,
                "updated_at": now,
            }
            await db["extractions"].insert_one(ext_doc)
            existing_records.append(ext_doc)

            if payload.supplier_name:
                embedding_parts.append(payload.supplier_name)
            if payload.customer_name:
                embedding_parts.append(payload.customer_name)
            if payload.invoice_number:
                embedding_parts.append(payload.invoice_number)

            if findings:
                issue_docs = []
                for f in findings:
                    issue_seq += 1
                    issue_docs.append(
                        {
                            "id": issue_seq,
                            "document_id": document_id,
                            "extraction_id": ext_id,
                            "rule_code": f.rule_code,
                            "severity": f.severity,
                            "field": f.field,
                            "message": f.message,
                            "details": f.details,
                            "resolved": False,
                            "created_at": now,
                        }
                    )
                await db["validation_issues"].insert_many(issue_docs)

        # Compute semantic vector embedding for hybrid search
        embedding = await compute_embedding("\n".join(embedding_parts))
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        final_status = "needs_review" if any_needs_review else "completed"

        await db["documents"].update_one(
            {"id": document_id},
            {
                "$set": {
                    "status": final_status,
                    "progress": 100.0,
                    "processing_time_ms": elapsed_ms,
                    "embedding": embedding,
                    "updated_at": utcnow(),
                }
            },
        )
        await _log_history(
            db,
            document_id,
            "completed",
            f"Extracted {len(extracted_records)} record(s) in {elapsed_ms:.1f} ms. Status: {final_status}.",
            {"records": len(extracted_records), "status": final_status, "elapsed_ms": elapsed_ms},
        )

    except DocumentProcessingError as exc:
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        await db["documents"].update_one(
            {"id": document_id},
            {
                "$set": {
                    "status": "failed",
                    "progress": 100.0,
                    "processing_time_ms": elapsed_ms,
                    "error_message": str(exc),
                    "updated_at": utcnow(),
                }
            },
        )
        await _log_history(db, document_id, "failed", str(exc))
    except Exception as exc:
        logger.exception("Unexpected error processing document %s", document_id)
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        await db["documents"].update_one(
            {"id": document_id},
            {
                "$set": {
                    "status": "failed",
                    "progress": 100.0,
                    "processing_time_ms": elapsed_ms,
                    "error_message": f"Unexpected processing error: {exc}",
                    "updated_at": utcnow(),
                }
            },
        )
        await _log_history(db, document_id, "failed", f"Unexpected processing error: {exc}")


async def apply_manual_correction(
    db: Any,
    document_id: str,
    correction: ManualCorrectionRequest,
) -> dict[str, Any]:
    """Update an extracted record manually, re-run validation, and record audit history."""
    query: dict[str, Any] = {"document_id": document_id}
    if correction.extraction_id:
        query["id"] = correction.extraction_id
    else:
        query["record_index"] = 0

    ext = await db["extractions"].find_one(query)
    if not ext:
        raise ValueError("Extraction record not found for this document.")

    patch_data = correction.model_dump(exclude_unset=True, exclude={"extraction_id", "reviewer_note"})
    before_snapshot = {k: ext.get(k) for k in patch_data}

    updated_fields = dict(ext)
    for k, v in patch_data.items():
        if k == "line_items" and v is not None:
            updated_fields["line_items"] = [
                li.model_dump() if isinstance(li, LineItemSchema) else li for li in v
            ]
        else:
            updated_fields[k] = v

    payload = InvoiceExtractionPayload(
        invoice_number=updated_fields.get("invoice_number"),
        invoice_date=updated_fields.get("invoice_date"),
        supplier_name=updated_fields.get("supplier_name"),
        customer_name=updated_fields.get("customer_name"),
        subtotal=updated_fields.get("subtotal"),
        tax=updated_fields.get("tax"),
        total=updated_fields.get("total"),
        currency=updated_fields.get("currency"),
        line_items=[LineItemSchema.model_validate(li) for li in updated_fields.get("line_items", [])],
        confidence=updated_fields.get("confidence", {}),
        source_pages=updated_fields.get("source_pages"),
    )

    existing_records = await db["extractions"].find(
        {"document_id": {"$ne": document_id}},
        {"id": 1, "document_id": 1, "invoice_number": 1, "supplier_name": 1, "file_type": 1},
    ).to_list(length=5000)

    parent_doc = await db["documents"].find_one({"id": document_id}, {"file_type": 1})
    findings, needs_review = validate_extraction(
        payload,
        existing_records=existing_records,
        current_document_id=document_id,
        current_file_type=parent_doc.get("file_type") if parent_doc else None,
    )

    now = utcnow()
    await db["extractions"].update_one(
        {"id": ext["id"]},
        {
            "$set": {
                "invoice_number": payload.invoice_number,
                "invoice_date": payload.invoice_date,
                "supplier_name": payload.supplier_name,
                "customer_name": payload.customer_name,
                "subtotal": payload.subtotal,
                "tax": payload.tax,
                "total": payload.total,
                "currency": payload.currency,
                "line_items": [li.model_dump() for li in payload.line_items],
                "needs_review": needs_review,
                "is_manually_corrected": True,
                "updated_at": now,
            }
        },
    )

    # Replace validation issues for this extraction
    await db["validation_issues"].delete_many({"extraction_id": ext["id"]})
    if findings:
        issue_seq = int(time.time() * 1000) % 1_000_000
        await db["validation_issues"].insert_many(
            [
                {
                    "id": issue_seq + i + 1,
                    "document_id": document_id,
                    "extraction_id": ext["id"],
                    "rule_code": f.rule_code,
                    "severity": f.severity,
                    "field": f.field,
                    "message": f.message,
                    "details": f.details,
                    "resolved": False,
                    "created_at": now,
                }
                for i, f in enumerate(findings)
            ]
        )

    # Update parent document status based on all extractions
    remaining_review = await db["extractions"].count_documents(
        {"document_id": document_id, "needs_review": True}
    )
    new_doc_status = "needs_review" if remaining_review > 0 else "completed"
    await db["documents"].update_one(
        {"id": document_id},
        {"$set": {"status": new_doc_status, "updated_at": now}},
    )

    await _log_history(
        db,
        document_id,
        "manual_correction",
        correction.reviewer_note or f"Manual correction applied to extraction {ext['id']}.",
        {"before": before_snapshot, "after": patch_data, "needs_review": needs_review},
    )

    refreshed = await db["extractions"].find_one({"id": ext["id"]})
    return refreshed
