from __future__ import annotations

import hashlib
import mimetypes
import re
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    File,
    Header,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import settings
from app.database import db_manager, get_db, utcnow
from app.schemas import (
    CrossVerifyItemOut,
    CrossVerifyRequest,
    CrossVerifyResponse,
    DashboardStatsOut,
    DocumentDetailOut,
    DocumentPageOut,
    DocumentSummaryOut,
    ExtractionOut,
    LineItemSchema,
    ManualCorrectionRequest,
    ProcessingHistoryOut,
    SearchResponse,
    SearchResultItem,
    UploadResponse,
    ValidationIssueOut,
)
from app.services.cross_verifier import run_cross_verification
from app.services.pipeline import apply_manual_correction, process_document_job
from app.services.processor import SUPPORTED_EXTENSIONS, detect_file_type
from app.services.search import build_snippet, compute_embedding, cosine_similarity, keyword_score


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await db_manager.connect()
    yield
    await db_manager.close()


app = FastAPI(
    title="DocIntel AI — Document Intelligence API",
    version="1.0.0",
    description=(
        "AI-Powered Document Intelligence System for multi-format financial documents "
        "(PDF, JPG, PNG, TIFF, XLSX, XLS, CSV) with OCR, structured extraction, validation, "
        "cross-verification, and hybrid semantic search backed by MongoDB Atlas."
    ),
    lifespan=lifespan,
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response


app.add_middleware(SecurityHeadersMiddleware)
_cors_origins = settings.cors_origin_list if settings.cors_origin_list else ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=_cors_origins != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


async def verify_api_key(x_api_key: str | None = Header(default=None)) -> None:
    if settings.api_key and x_api_key != settings.api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key header.",
        )


def _sanitize_filename(name: str) -> str:
    base = Path(name).name
    cleaned = re.sub(r"[^A-Za-z0-9._\- ]+", "_", base).strip()
    return cleaned or "document.bin"


def _format_extraction(ext: dict[str, Any]) -> ExtractionOut:
    return ExtractionOut(
        id=ext["id"],
        document_id=ext["document_id"],
        record_index=ext.get("record_index", 0),
        invoice_number=ext.get("invoice_number"),
        invoice_date=ext.get("invoice_date"),
        supplier_name=ext.get("supplier_name"),
        customer_name=ext.get("customer_name"),
        subtotal=ext.get("subtotal"),
        tax=ext.get("tax"),
        total=ext.get("total"),
        currency=ext.get("currency"),
        line_items=[LineItemSchema.model_validate(li) for li in ext.get("line_items", [])],
        confidence=ext.get("confidence", {}),
        extraction_method=ext.get("extraction_method", "hybrid_local"),
        needs_review=bool(ext.get("needs_review", False)),
        is_manually_corrected=bool(ext.get("is_manually_corrected", False)),
        source_pages=ext.get("source_pages"),
        created_at=ext["created_at"],
        updated_at=ext["updated_at"],
    )


async def _build_summary(db: Any, doc: dict[str, Any]) -> DocumentSummaryOut:
    exts = await db["extractions"].find({"document_id": doc["id"]}).sort("record_index", 1).to_list(length=500)
    err_count = await db["validation_issues"].count_documents(
        {"document_id": doc["id"], "severity": "error", "resolved": False}
    )
    primary = exts[0] if exts else None
    needs_review = doc["status"] == "needs_review" or any(e.get("needs_review") for e in exts)
    return DocumentSummaryOut(
        id=doc["id"],
        filename=doc["filename"],
        file_type=doc["file_type"],
        mime_type=doc["mime_type"],
        file_size_bytes=doc["file_size_bytes"],
        status=doc["status"],
        progress=float(doc.get("progress", 0.0)),
        total_pages=int(doc.get("total_pages", 0)),
        processed_pages=int(doc.get("processed_pages", 0)),
        processing_time_ms=float(doc.get("processing_time_ms", 0.0)),
        ocr_used=bool(doc.get("ocr_used", False)),
        error_message=doc.get("error_message"),
        retry_count=int(doc.get("retry_count", 0)),
        extraction_count=len(exts),
        validation_error_count=err_count,
        needs_review=needs_review,
        primary_invoice_number=primary.get("invoice_number") if primary else None,
        primary_supplier=primary.get("supplier_name") if primary else None,
        primary_total=primary.get("total") if primary else None,
        primary_currency=primary.get("currency") if primary else None,
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


@app.get("/")
async def root() -> dict[str, Any]:
    return {
        "name": settings.app_name,
        "status": "running",
        "docs": "/docs",
        "health": "/api/v1/health",
    }


@app.get("/api/v1/health")
async def health_check(db: Any = Depends(get_db)) -> dict[str, Any]:
    if settings.groq_api_key:
        llm = f"groq:{settings.groq_model}"
    elif settings.gemini_api_key:
        llm = f"gemini:{settings.gemini_model}"
    elif settings.openai_api_key:
        llm = f"openai:{settings.openai_model}"
    else:
        llm = "hybrid_local"

    mongo_status = await db_manager.ping()

    return {
        "status": "ok" if mongo_status.get("connected") else "degraded",
        "app": settings.app_name,
        "database": mongo_status.get("mode", "disconnected"),
        "mongodb_connected": bool(mongo_status.get("connected")),
        "mongodb": mongo_status,
        "llm_provider": llm,
        "vercel": settings.is_vercel,
    }


@app.get("/api/v1/stats", response_model=DashboardStatsOut, dependencies=[Depends(verify_api_key)])
async def get_stats(db: Any = Depends(get_db)) -> DashboardStatsOut:
    docs = await db["documents"].find({}, {"status": 1, "processing_time_ms": 1, "ocr_used": 1}).to_list(length=10000)
    total = len(docs)
    completed = sum(1 for d in docs if d["status"] == "completed")
    needs_review = sum(1 for d in docs if d["status"] == "needs_review")
    processing = sum(1 for d in docs if d["status"] in ("queued", "processing"))
    failed = sum(1 for d in docs if d["status"] == "failed")
    ocr_docs = sum(1 for d in docs if d.get("ocr_used"))

    times = [float(d.get("processing_time_ms", 0.0)) for d in docs if d.get("processing_time_ms", 0) > 0]
    avg_ms = round(sum(times) / len(times), 2) if times else 0.0
    finished = completed + needs_review + failed
    success_rate = round(((completed + needs_review) / finished) * 100.0, 2) if finished > 0 else 100.0

    total_ext = await db["extractions"].count_documents({})
    open_issues = await db["validation_issues"].count_documents({"resolved": False, "severity": "error"})

    return DashboardStatsOut(
        total_documents=total,
        completed=completed,
        needs_review=needs_review,
        processing=processing,
        failed=failed,
        total_extractions=total_ext,
        open_validation_issues=open_issues,
        avg_processing_time_ms=avg_ms,
        success_rate=success_rate,
        ocr_documents=ocr_docs,
    )


@app.post(
    "/api/v1/documents/upload",
    response_model=UploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(verify_api_key)],
)
async def upload_documents(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    sync: bool = Query(default=False, description="If true, waits for processing before returning"),
    db: Any = Depends(get_db),
) -> UploadResponse:
    if not files:
        raise HTTPException(status_code=400, detail="At least one file must be uploaded.")

    uploaded: list[DocumentSummaryOut] = []
    rejected: list[dict[str, str]] = []
    max_bytes = settings.max_upload_mb * 1024 * 1024

    for upload in files:
        safe_name = _sanitize_filename(upload.filename or "untitled")
        ext = Path(safe_name).suffix.lower()
        if ext not in SUPPORTED_EXTENSIONS:
            rejected.append(
                {
                    "filename": safe_name,
                    "reason": f"Unsupported file extension '{ext}'. Allowed: {', '.join(sorted(SUPPORTED_EXTENSIONS))}",
                }
            )
            continue

        content = await upload.read()
        if len(content) > max_bytes:
            rejected.append(
                {
                    "filename": safe_name,
                    "reason": f"File exceeds maximum allowed size of {settings.max_upload_mb} MB.",
                }
            )
            continue

        doc_id = str(uuid.uuid4())
        stored_file = settings.upload_path / f"{doc_id}_{safe_name}"
        stored_file.write_bytes(content)

        sha256 = hashlib.sha256(content).hexdigest()
        file_type = detect_file_type(safe_name)
        mime = upload.content_type or mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
        now = utcnow()

        doc_record = {
            "id": doc_id,
            "filename": safe_name,
            "stored_path": str(stored_file),
            "file_type": file_type,
            "mime_type": mime,
            "file_size_bytes": len(content),
            "sha256_hash": sha256,
            "status": "queued",
            "progress": 0.0,
            "total_pages": 0,
            "processed_pages": 0,
            "processing_time_ms": 0.0,
            "ocr_used": False,
            "error_message": None,
            "retry_count": 0,
            "extracted_text": "",
            "embedding": None,
            "created_at": now,
            "updated_at": now,
        }
        await db["documents"].insert_one(doc_record)
        await db["processing_history"].insert_one(
            {
                "id": 1,
                "document_id": doc_id,
                "event_type": "uploaded",
                "message": f"Uploaded '{safe_name}' ({len(content):,} bytes).",
                "metadata": {"sha256": sha256, "file_type": file_type},
                "created_at": now,
            }
        )

        if sync or settings.is_vercel:
            await process_document_job(db, doc_id)
            doc_record = await db["documents"].find_one({"id": doc_id})
        else:
            background_tasks.add_task(process_document_job, db, doc_id)

        uploaded.append(await _build_summary(db, doc_record))

    return UploadResponse(uploaded=uploaded, rejected=rejected)


@app.get("/api/v1/documents", response_model=list[DocumentSummaryOut], dependencies=[Depends(verify_api_key)])
async def list_documents(
    status_filter: str | None = Query(default=None, alias="status"),
    file_type: str | None = Query(default=None),
    needs_review: bool | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Any = Depends(get_db),
) -> list[DocumentSummaryOut]:
    query: dict[str, Any] = {}
    if status_filter:
        query["status"] = status_filter
    if file_type:
        query["file_type"] = file_type
    if needs_review is True:
        query["status"] = "needs_review"

    docs = (
        await db["documents"]
        .find(query)
        .sort("created_at", -1)
        .skip(offset)
        .limit(limit)
        .to_list(length=limit)
    )
    return [await _build_summary(db, d) for d in docs]


@app.get("/api/v1/documents/{document_id}", response_model=DocumentDetailOut, dependencies=[Depends(verify_api_key)])
async def get_document_detail(document_id: str, db: Any = Depends(get_db)) -> DocumentDetailOut:
    doc = await db["documents"].find_one({"id": document_id})
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    summary = await _build_summary(db, doc)
    pages = await db["document_pages"].find({"document_id": document_id}).sort("page_number", 1).to_list(length=2000)
    exts = await db["extractions"].find({"document_id": document_id}).sort("record_index", 1).to_list(length=500)
    issues = await db["validation_issues"].find({"document_id": document_id}).sort("id", 1).to_list(length=500)
    history = await db["processing_history"].find({"document_id": document_id}).sort("created_at", 1).to_list(length=200)

    return DocumentDetailOut(
        **summary.model_dump(),
        sha256_hash=doc["sha256_hash"],
        extracted_text=doc.get("extracted_text", ""),
        pages=[
            DocumentPageOut(
                page_number=p["page_number"],
                sheet_name=p.get("sheet_name"),
                text=p.get("text", ""),
                ocr_used=bool(p.get("ocr_used", False)),
                ocr_confidence=p.get("ocr_confidence"),
            )
            for p in pages
        ],
        extractions=[_format_extraction(e) for e in exts],
        validation_issues=[
            ValidationIssueOut(
                id=i["id"],
                document_id=i["document_id"],
                extraction_id=i.get("extraction_id"),
                rule_code=i["rule_code"],
                severity=i["severity"],
                field=i.get("field"),
                message=i["message"],
                details=i.get("details"),
                resolved=bool(i.get("resolved", False)),
                created_at=i["created_at"],
            )
            for i in issues
        ],
        history=[
            ProcessingHistoryOut(
                id=h["id"],
                event_type=h["event_type"],
                message=h["message"],
                metadata=h.get("metadata"),
                created_at=h["created_at"],
            )
            for h in history
        ],
    )


@app.get("/api/v1/documents/{document_id}/status", dependencies=[Depends(verify_api_key)])
async def get_document_status(document_id: str, db: Any = Depends(get_db)) -> dict[str, Any]:
    doc = await db["documents"].find_one(
        {"id": document_id},
        {"id": 1, "status": 1, "progress": 1, "total_pages": 1, "processed_pages": 1, "error_message": 1, "retry_count": 1},
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    doc.pop("_id", None)
    return doc


@app.get(
    "/api/v1/documents/{document_id}/extraction",
    response_model=list[ExtractionOut],
    dependencies=[Depends(verify_api_key)],
)
async def get_document_extraction(document_id: str, db: Any = Depends(get_db)) -> list[ExtractionOut]:
    doc = await db["documents"].find_one({"id": document_id}, {"id": 1})
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    exts = await db["extractions"].find({"document_id": document_id}).sort("record_index", 1).to_list(length=500)
    return [_format_extraction(e) for e in exts]


@app.patch(
    "/api/v1/documents/{document_id}/extraction",
    response_model=ExtractionOut,
    dependencies=[Depends(verify_api_key)],
)
async def patch_document_extraction(
    document_id: str,
    payload: ManualCorrectionRequest,
    db: Any = Depends(get_db),
) -> ExtractionOut:
    doc = await db["documents"].find_one({"id": document_id}, {"id": 1})
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    try:
        updated = await apply_manual_correction(db, document_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _format_extraction(updated)


@app.post(
    "/api/v1/documents/{document_id}/reprocess",
    response_model=DocumentSummaryOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(verify_api_key)],
)
async def reprocess_document(
    document_id: str,
    background_tasks: BackgroundTasks,
    sync: bool = Query(default=False),
    db: Any = Depends(get_db),
) -> DocumentSummaryOut:
    doc = await db["documents"].find_one({"id": document_id})
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    new_retry = int(doc.get("retry_count", 0)) + 1
    await db["documents"].update_one(
        {"id": document_id},
        {
            "$set": {
                "status": "queued",
                "progress": 0.0,
                "error_message": None,
                "retry_count": new_retry,
                "updated_at": utcnow(),
            }
        },
    )
    await db["processing_history"].insert_one(
        {
            "id": new_retry + 1000,
            "document_id": document_id,
            "event_type": "reprocess_requested",
            "message": f"Reprocessing requested (attempt #{new_retry}).",
            "metadata": {"retry_count": new_retry},
            "created_at": utcnow(),
        }
    )

    if sync or settings.is_vercel:
        await process_document_job(db, document_id)
    else:
        background_tasks.add_task(process_document_job, db, document_id)

    refreshed = await db["documents"].find_one({"id": document_id})
    return await _build_summary(db, refreshed)


@app.delete("/api/v1/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(verify_api_key)])
async def delete_document(document_id: str, db: Any = Depends(get_db)) -> None:
    doc = await db["documents"].find_one({"id": document_id})
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    try:
        stored = Path(doc["stored_path"])
        if stored.exists():
            stored.unlink()
    except OSError:
        pass
    await db["documents"].delete_one({"id": document_id})
    await db["document_pages"].delete_many({"document_id": document_id})
    await db["extractions"].delete_many({"document_id": document_id})
    await db["validation_issues"].delete_many({"document_id": document_id})
    await db["processing_history"].delete_many({"document_id": document_id})


@app.get("/api/v1/search", response_model=SearchResponse, dependencies=[Depends(verify_api_key)])
async def search_documents(
    q: str = Query(default="", description="Keyword or natural language semantic search query"),
    mode: str = Query(default="hybrid", pattern="^(hybrid|semantic|keyword)$"),
    status_filter: str | None = Query(default=None, alias="status"),
    currency: str | None = Query(default=None),
    supplier: str | None = Query(default=None),
    needs_review: bool | None = Query(default=None),
    min_total: float | None = Query(default=None),
    max_total: float | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=200),
    db: Any = Depends(get_db),
) -> SearchResponse:
    doc_filter: dict[str, Any] = {}
    if status_filter:
        doc_filter["status"] = status_filter
    if needs_review is True:
        doc_filter["status"] = "needs_review"

    docs = await db["documents"].find(doc_filter).sort("created_at", -1).to_list(length=1000)
    query_vec = await compute_embedding(q) if (q.strip() and mode in ("hybrid", "semantic")) else None

    scored_items: list[tuple[float, str, dict[str, Any]]] = []
    for doc in docs:
        exts = await db["extractions"].find({"document_id": doc["id"]}).to_list(length=200)

        # Structured filters against extractions
        if currency and not any((e.get("currency") or "").upper() == currency.upper() for e in exts):
            continue
        if supplier and not any(supplier.lower() in (e.get("supplier_name") or "").lower() for e in exts):
            continue
        if min_total is not None and not any((e.get("total") or -1e18) >= min_total for e in exts):
            continue
        if max_total is not None and not any((e.get("total") if e.get("total") is not None else 1e18) <= max_total for e in exts):
            continue

        if not q.strip():
            scored_items.append((1.0, "filter", doc))
            continue

        kw = keyword_score(doc, exts, q)
        sem = cosine_similarity(query_vec, doc.get("embedding")) if query_vec is not None else 0.0

        if mode == "keyword":
            if kw > 0:
                scored_items.append((kw, "keyword", doc))
        elif mode == "semantic":
            if sem > 0.05:
                scored_items.append((round(sem, 4), "semantic", doc))
        else:
            # Hybrid fusion
            combined = round(0.55 * kw + 0.45 * max(sem, 0.0), 4)
            if kw > 0 or sem > 0.12:
                match_label = "hybrid" if (kw > 0 and sem > 0.12) else ("keyword" if kw > 0 else "semantic")
                scored_items.append((combined, match_label, doc))

    scored_items.sort(key=lambda x: x[0], reverse=True)
    results: list[SearchResultItem] = []
    for score, match_type, doc in scored_items[:limit]:
        summary = await _build_summary(db, doc)
        results.append(
            SearchResultItem(
                document=summary,
                score=score,
                match_type=match_type,
                snippet=build_snippet(doc.get("extracted_text", ""), q),
            )
        )

    return SearchResponse(query=q, mode=mode, total_results=len(results), results=results)


@app.post("/api/v1/cross-verify", response_model=CrossVerifyResponse, dependencies=[Depends(verify_api_key)])
async def create_cross_verification(
    req: CrossVerifyRequest,
    db: Any = Depends(get_db),
) -> CrossVerifyResponse:
    doc_query: dict[str, Any] = {"status": {"$in": ["completed", "needs_review"]}}
    if req.document_ids:
        doc_query["id"] = {"$in": req.document_ids}

    docs = await db["documents"].find(doc_query).to_list(length=1000)
    docs_by_id = {d["id"]: d for d in docs}
    exts = await db["extractions"].find({"document_id": {"$in": list(docs_by_id.keys())}}).to_list(length=5000)

    run_id, items, summary = run_cross_verification(docs_by_id, exts, mode=req.mode)
    if items:
        await db["cross_verifications"].insert_many([dict(it) for it in items])

    return CrossVerifyResponse(
        run_id=run_id,
        summary=summary,
        items=[CrossVerifyItemOut.model_validate(it) for it in items],
    )


@app.get("/api/v1/cross-verify", response_model=list[CrossVerifyItemOut], dependencies=[Depends(verify_api_key)])
async def get_latest_cross_verification(
    limit: int = Query(default=100, ge=1, le=500),
    db: Any = Depends(get_db),
) -> list[CrossVerifyItemOut]:
    items = await db["cross_verifications"].find({}).sort("created_at", -1).limit(limit).to_list(length=limit)
    return [CrossVerifyItemOut.model_validate(it) for it in items]
