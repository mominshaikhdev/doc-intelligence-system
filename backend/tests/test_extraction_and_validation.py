from __future__ import annotations

from app.schemas import InvoiceExtractionPayload, LineItemSchema
from app.services.cross_verifier import run_cross_verification
from app.services.extractor import extract_invoice_local
from app.services.validator import validate_extraction


def test_local_extractor_extracts_all_fields_and_line_items():
    sample_text = """
    INVOICE
    Supplier: Horizon Cloud Inc.
    Customer: Meridian Labs
    Invoice Number: INV-2026-0091
    Invoice Date: 2026-04-12
    Currency: USD

    Cloud Hosting Cluster | 2 | 450.00 | 900.00
    Managed MongoDB Atlas | 1 | 300.00 | 300.00

    Subtotal: $1,200.00
    Tax: $120.00
    Total: $1,320.00
    """
    payload = extract_invoice_local(sample_text)
    assert payload.invoice_number == "INV-2026-0091"
    assert payload.invoice_date == "2026-04-12"
    assert payload.supplier_name == "Horizon Cloud Inc."
    assert payload.customer_name == "Meridian Labs"
    assert payload.subtotal == 1200.0
    assert payload.tax == 120.0
    assert payload.total == 1320.0
    assert payload.currency == "USD"
    assert len(payload.line_items) == 2
    assert payload.line_items[0].amount == 900.0


def test_no_hallucination_for_missing_fields():
    sparse_text = """
    RECEIPT
    Supplier: Corner Cafe
    Total: 14.50
    """
    payload = extract_invoice_local(sparse_text)
    assert payload.supplier_name == "Corner Cafe"
    assert payload.total == 14.5
    assert payload.invoice_number is None
    assert payload.invoice_date is None
    assert payload.customer_name is None
    assert payload.subtotal is None
    assert payload.tax is None
    assert payload.currency is None


def test_validation_catches_arithmetic_missing_and_duplicate():
    flawed = InvoiceExtractionPayload(
        invoice_number="INV-DUP-1",
        invoice_date="2026-05-01",
        supplier_name="Acme Corp",
        customer_name="Buyer Co",
        subtotal=500.0,
        tax=50.0,
        total=600.0,  # Wrong! 500 + 50 != 600
        currency="USD",
        line_items=[
            LineItemSchema(description="Item A", quantity=2, unit_price=100.0, amount=250.0),  # 2*100 != 250
        ],
    )
    existing = [
        {"id": "ext-old", "document_id": "doc-old", "invoice_number": "INV-DUP-1", "supplier_name": "Acme Corp"}
    ]
    findings, needs_review = validate_extraction(flawed, existing_records=existing, current_document_id="doc-new")
    codes = {f.rule_code for f in findings}
    assert needs_review is True
    assert "LINE_ITEM_CALC_MISMATCH" in codes
    assert "LINE_ITEMS_SUBTOTAL_MISMATCH" in codes
    assert "TOTAL_RECONCILIATION_MISMATCH" in codes
    assert "DUPLICATE_INVOICE" in codes


def test_cross_verification_pdf_to_excel_and_pdf_to_pdf():
    docs = {
        "doc-pdf-1": {"id": "doc-pdf-1", "filename": "inv1.pdf", "file_type": "pdf"},
        "doc-pdf-2": {"id": "doc-pdf-2", "filename": "inv1_copy.pdf", "file_type": "pdf"},
        "doc-xlsx": {"id": "doc-xlsx", "filename": "ledger.xlsx", "file_type": "xlsx"},
    }
    exts = [
        {
            "id": "e1",
            "document_id": "doc-pdf-1",
            "invoice_number": "INV-500",
            "invoice_date": "2026-05-10",
            "supplier_name": "Acme",
            "subtotal": 100.0,
            "tax": 10.0,
            "total": 110.0,
            "currency": "USD",
        },
        {
            "id": "e2",
            "document_id": "doc-pdf-2",
            "invoice_number": "INV-500",
            "invoice_date": "2026-05-10",
            "supplier_name": "Acme",
            "subtotal": 100.0,
            "tax": 10.0,
            "total": 110.0,
            "currency": "USD",
        },
        {
            "id": "e3",
            "document_id": "doc-xlsx",
            "invoice_number": "INV-500",
            "invoice_date": "2026-05-10",
            "supplier_name": "Acme",
            "subtotal": 100.0,
            "tax": 10.0,
            "total": 125.0,  # Discrepancy vs PDF!
            "currency": "USD",
        },
    ]
    _, items, summary = run_cross_verification(docs, exts, mode="all")
    assert summary["total"] == 3
    assert summary["discrepancy"] == 2  # Both PDFs differ from Excel 125.0
    assert summary["matched"] == 1  # PDF-1 matches PDF-2
    assert any(it["verification_type"] == "pdf_to_pdf" and it["status"] == "matched" for it in items)
    assert any(it["verification_type"] == "pdf_to_spreadsheet" and it["status"] == "discrepancy" for it in items)
