from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class LineItemSchema(BaseModel):
    description: str | None = None
    quantity: float | None = None
    unit_price: float | None = None
    amount: float | None = None


class InvoiceExtractionPayload(BaseModel):
    """Structured extraction schema returned by AI/local extractors.
    Missing or uncertain fields MUST be null — never invented.
    """

    invoice_number: str | None = Field(default=None, description="Invoice or receipt identifier")
    invoice_date: str | None = Field(default=None, description="ISO date YYYY-MM-DD when determinable")
    supplier_name: str | None = Field(default=None, description="Vendor / seller organization name")
    customer_name: str | None = Field(default=None, description="Bill-to customer / buyer name")
    subtotal: float | None = Field(default=None, description="Pre-tax subtotal amount")
    tax: float | None = Field(default=None, description="Tax / VAT / GST amount")
    total: float | None = Field(default=None, description="Grand total amount due")
    currency: str | None = Field(default=None, description="ISO 4217 currency code e.g. USD, EUR, GBP")
    line_items: list[LineItemSchema] = Field(default_factory=list)
    confidence: dict[str, float] = Field(default_factory=dict)
    source_pages: str | None = None


class ValidationIssueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    document_id: str
    extraction_id: str | None = None
    rule_code: str
    severity: str
    field: str | None = None
    message: str
    details: dict[str, Any] | None = None
    resolved: bool = False
    created_at: datetime


class ExtractionOut(BaseModel):
    id: str
    document_id: str
    record_index: int
    invoice_number: str | None = None
    invoice_date: str | None = None
    supplier_name: str | None = None
    customer_name: str | None = None
    subtotal: float | None = None
    tax: float | None = None
    total: float | None = None
    currency: str | None = None
    line_items: list[LineItemSchema] = Field(default_factory=list)
    confidence: dict[str, float] = Field(default_factory=dict)
    extraction_method: str
    needs_review: bool
    is_manually_corrected: bool
    source_pages: str | None = None
    created_at: datetime
    updated_at: datetime


class ManualCorrectionRequest(BaseModel):
    extraction_id: str | None = None
    invoice_number: str | None = None
    invoice_date: str | None = None
    supplier_name: str | None = None
    customer_name: str | None = None
    subtotal: float | None = None
    tax: float | None = None
    total: float | None = None
    currency: str | None = None
    line_items: list[LineItemSchema] | None = None
    reviewer_note: str | None = None


class ProcessingHistoryOut(BaseModel):
    id: int
    event_type: str
    message: str
    metadata: dict[str, Any] | None = None
    created_at: datetime


class DocumentPageOut(BaseModel):
    page_number: int
    sheet_name: str | None = None
    text: str
    ocr_used: bool
    ocr_confidence: float | None = None


class DocumentSummaryOut(BaseModel):
    id: str
    filename: str
    file_type: str
    mime_type: str
    file_size_bytes: int
    status: str
    progress: float
    total_pages: int
    processed_pages: int
    processing_time_ms: float
    ocr_used: bool
    error_message: str | None = None
    retry_count: int
    extraction_count: int = 0
    validation_error_count: int = 0
    needs_review: bool = False
    primary_invoice_number: str | None = None
    primary_supplier: str | None = None
    primary_total: float | None = None
    primary_currency: str | None = None
    created_at: datetime
    updated_at: datetime


class DocumentDetailOut(DocumentSummaryOut):
    sha256_hash: str
    extracted_text: str
    pages: list[DocumentPageOut] = Field(default_factory=list)
    extractions: list[ExtractionOut] = Field(default_factory=list)
    validation_issues: list[ValidationIssueOut] = Field(default_factory=list)
    history: list[ProcessingHistoryOut] = Field(default_factory=list)


class UploadResponse(BaseModel):
    uploaded: list[DocumentSummaryOut]
    rejected: list[dict[str, str]] = Field(default_factory=list)


class SearchResultItem(BaseModel):
    document: DocumentSummaryOut
    score: float
    match_type: str  # hybrid | semantic | keyword
    snippet: str


class SearchResponse(BaseModel):
    query: str
    mode: str
    total_results: int
    results: list[SearchResultItem]


class CrossVerifyRequest(BaseModel):
    document_ids: list[str] | None = None
    mode: str = "all"  # all | pdf_to_pdf | pdf_to_spreadsheet


class CrossVerifyItemOut(BaseModel):
    id: int
    run_id: str
    verification_type: str
    status: str
    invoice_number: str | None = None
    source_document_id: str
    target_document_id: str | None = None
    source_filename: str
    target_filename: str | None = None
    discrepancies: list[dict[str, Any]] = Field(default_factory=list)
    confidence: float
    created_at: datetime


class CrossVerifyResponse(BaseModel):
    run_id: str
    summary: dict[str, int]
    items: list[CrossVerifyItemOut]


class DashboardStatsOut(BaseModel):
    total_documents: int
    completed: int
    needs_review: int
    processing: int
    failed: int
    total_extractions: int
    open_validation_issues: int
    avg_processing_time_ms: float
    success_rate: float
    ocr_documents: int
