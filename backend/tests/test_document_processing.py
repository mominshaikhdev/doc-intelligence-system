from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from app.services.processor import DocumentProcessingError, process_document_file
from tests.conftest import create_invoice_image, create_invoice_pdf, create_multisheet_excel


def test_digital_multipage_pdf_processing(tmp_path: Path):
    pdf_path = create_invoice_pdf(
        tmp_path / "batch_invoices.pdf",
        [
            {
                "supplier_name": "CloudScale Systems",
                "customer_name": "Northwind Corp",
                "invoice_number": "INV-1001",
                "invoice_date": "2026-01-15",
                "currency": "USD",
                "line_items": [{"description": "GPU Compute Hours", "quantity": 10, "unit_price": 50.0, "amount": 500.0}],
                "subtotal": 500.0,
                "tax": 50.0,
                "total": 550.0,
            },
            {
                "supplier_name": "CloudScale Systems",
                "customer_name": "Northwind Corp",
                "invoice_number": "INV-1002",
                "invoice_date": "2026-01-20",
                "currency": "USD",
                "line_items": [{"description": "Object Storage", "quantity": 5, "unit_price": 20.0, "amount": 100.0}],
                "subtotal": 100.0,
                "tax": 10.0,
                "total": 110.0,
            },
        ],
    )
    processed = process_document_file(pdf_path, pdf_path.name)
    assert processed.file_type == "pdf"
    assert processed.total_pages == 2
    assert processed.ocr_used is False
    assert "INV-1001" in processed.pages[0].text
    assert "INV-1002" in processed.pages[1].text


def test_scanned_image_and_degraded_ocr(tmp_path: Path):
    img_path = create_invoice_image(
        tmp_path / "noisy_scan.jpg",
        {
            "supplier_name": "Apex Logistics Ltd",
            "customer_name": "Global Retail Inc",
            "invoice_number": "INV-8842",
            "invoice_date": "2026-02-10",
            "currency": "USD",
            "line_items": [{"description": "Freight Delivery", "quantity": 2, "unit_price": 150.0, "amount": 300.0}],
            "subtotal": 300.0,
            "tax": 30.0,
            "total": 330.0,
        },
        degrade=True,
    )
    processed = process_document_file(img_path, img_path.name)
    assert processed.file_type == "image"
    assert processed.ocr_used is True
    assert processed.total_pages == 1
    assert "INV-8842" in processed.full_text
    assert "330.00" in processed.full_text


def test_multipage_tiff_processing(tmp_path: Path):
    p1 = create_invoice_image(
        tmp_path / "f1.png",
        {
            "supplier_name": "Delta Supplies",
            "customer_name": "Beta LLC",
            "invoice_number": "TIF-201",
            "invoice_date": "2026-03-01",
            "currency": "USD",
            "line_items": [],
            "subtotal": 100.0,
            "tax": 5.0,
            "total": 105.0,
        },
    )
    tiff_path = tmp_path / "multipage.tiff"
    im1 = Image.open(p1)
    im1.save(tiff_path, save_all=True, append_images=[im1.copy()])

    processed = process_document_file(tiff_path, tiff_path.name)
    assert processed.total_pages == 2
    assert processed.ocr_used is True
    assert "TIF-201" in processed.full_text


def test_multisheet_xlsx_and_csv_parsing(tmp_path: Path):
    xlsx_path = create_multisheet_excel(
        tmp_path / "ledger.xlsx",
        {
            "January": [
                {
                    "invoice_number": "INV-3001",
                    "invoice_date": "2026-01-05",
                    "supplier_name": "Acme Corp",
                    "customer_name": "Contoso",
                    "subtotal": 200.0,
                    "tax": 20.0,
                    "total": 220.0,
                    "currency": "USD",
                }
            ],
            "February": [
                {
                    "invoice_number": "INV-3002",
                    "invoice_date": "2026-02-05",
                    "supplier_name": "Globex",
                    "customer_name": "Contoso",
                    "subtotal": 400.0,
                    "tax": 40.0,
                    "total": 440.0,
                    "currency": "EUR",
                }
            ],
        },
    )
    processed = process_document_file(xlsx_path, xlsx_path.name)
    assert processed.total_pages == 2
    assert processed.pages[0].sheet_name == "January"
    assert processed.pages[1].sheet_name == "February"
    assert len(processed.pages[0].structured_rows or []) == 1

    csv_path = tmp_path / "invoices.csv"
    csv_path.write_text(
        "invoice_number,invoice_date,supplier_name,customer_name,subtotal,tax,total,currency\n"
        "INV-4001,2026-03-10,Zenith Tech,Contoso,1000.00,100.00,1100.00,USD\n",
        encoding="utf-8",
    )
    csv_proc = process_document_file(csv_path, csv_path.name)
    assert csv_proc.file_type == "csv"
    assert len(csv_proc.pages[0].structured_rows or []) == 1


def test_corrupted_files_raise_clean_error(tmp_path: Path):
    bad_pdf = tmp_path / "corrupted.pdf"
    bad_pdf.write_bytes(b"%PDF-1.4\nthis is corrupted garbage bytes")
    with pytest.raises(DocumentProcessingError):
        process_document_file(bad_pdf, bad_pdf.name)

    bad_img = tmp_path / "corrupted.png"
    bad_img.write_bytes(b"not a real png image")
    with pytest.raises(DocumentProcessingError):
        process_document_file(bad_img, bad_img.name)

    bad_csv = tmp_path / "binary.csv"
    bad_csv.write_bytes(b"\x00\x01\x02\x03binary_payload")
    with pytest.raises(DocumentProcessingError):
        process_document_file(bad_csv, bad_csv.name)
