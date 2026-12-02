from __future__ import annotations

from pathlib import Path

import pytest

from tests.conftest import create_invoice_pdf, create_multisheet_excel


@pytest.mark.asyncio
async def test_full_api_lifecycle_upload_correct_search_crossverify_reprocess(api_client, tmp_path: Path):
    # 1. Health check
    h = await api_client.get("/api/v1/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"

    # 2. Prepare test PDF (with intentional total mismatch so it triggers needs_review), Excel ledger, and corrupted PDF
    pdf_path = create_invoice_pdf(
        tmp_path / "invoice_cloud.pdf",
        [
            {
                "supplier_name": "Stratos Cloud Services",
                "customer_name": "Apex Holdings",
                "invoice_number": "INV-9001",
                "invoice_date": "2026-06-01",
                "currency": "USD",
                "line_items": [{"description": "Kubernetes Cluster", "quantity": 2, "unit_price": 250.0, "amount": 500.0}],
                "subtotal": 500.0,
                "tax": 50.0,
                "total": 575.0,  # Intentional mismatch: 500 + 50 = 550 != 575
            }
        ],
    )
    xlsx_path = create_multisheet_excel(
        tmp_path / "finance_ledger.xlsx",
        {
            "Q2": [
                {
                    "invoice_number": "INV-9001",
                    "invoice_date": "2026-06-01",
                    "supplier_name": "Stratos Cloud Services",
                    "customer_name": "Apex Holdings",
                    "subtotal": 500.0,
                    "tax": 50.0,
                    "total": 550.0,
                    "currency": "USD",
                }
            ]
        },
    )
    bad_pdf = tmp_path / "broken.pdf"
    bad_pdf.write_bytes(b"%PDF-1.7 broken payload")

    # 3. Upload batch synchronously for deterministic test assertions
    upload_res = await api_client.post(
        "/api/v1/documents/upload?sync=true",
        files=[
            ("files", (pdf_path.name, pdf_path.read_bytes(), "application/pdf")),
            ("files", (xlsx_path.name, xlsx_path.read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
            ("files", (bad_pdf.name, bad_pdf.read_bytes(), "application/pdf")),
            ("files", ("malware.exe", b"MZ...", "application/octet-stream")),
        ],
    )
    assert upload_res.status_code == 202
    body = upload_res.json()
    assert len(body["uploaded"]) == 3
    assert len(body["rejected"]) == 1

    pdf_doc = next(d for d in body["uploaded"] if d["filename"] == "invoice_cloud.pdf")
    xlsx_doc = next(d for d in body["uploaded"] if d["filename"] == "finance_ledger.xlsx")
    broken_doc = next(d for d in body["uploaded"] if d["filename"] == "broken.pdf")

    assert pdf_doc["status"] == "needs_review"
    assert xlsx_doc["status"] == "completed"
    assert broken_doc["status"] == "failed"

    # 4. Cross-verification catches the 575 vs 550 discrepancy between PDF and Excel!
    cv_res = await api_client.post("/api/v1/cross-verify", json={"mode": "pdf_to_spreadsheet"})
    assert cv_res.status_code == 200
    cv_data = cv_res.json()
    assert cv_data["summary"]["discrepancy"] == 1

    # 5. Manual correction on PDF fixes total to 550.0 -> status becomes completed!
    patch_res = await api_client.patch(
        f"/api/v1/documents/{pdf_doc['id']}/extraction",
        json={"total": 550.0, "reviewer_note": "Fixed OCR total typo"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["needs_review"] is False
    assert patch_res.json()["is_manually_corrected"] is True

    detail_res = await api_client.get(f"/api/v1/documents/{pdf_doc['id']}")
    assert detail_res.status_code == 200
    assert detail_res.json()["status"] == "completed"

    # 6. Cross-verification now reports 100% matched!
    cv_after = await api_client.post("/api/v1/cross-verify", json={"mode": "pdf_to_spreadsheet"})
    assert cv_after.json()["summary"]["matched"] == 1
    assert cv_after.json()["summary"]["discrepancy"] == 0

    # 7. Hybrid & semantic search finds the Kubernetes cloud invoice
    search_res = await api_client.get("/api/v1/search?q=Kubernetes+cloud&mode=hybrid")
    assert search_res.status_code == 200
    assert search_res.json()["total_results"] >= 1
    assert search_res.json()["results"][0]["document"]["id"] == pdf_doc["id"]

    # 8. Reprocess failed document increments retry_count
    reproc = await api_client.post(f"/api/v1/documents/{broken_doc['id']}/reprocess?sync=true")
    assert reproc.status_code == 202
    assert reproc.json()["retry_count"] == 1
    assert reproc.json()["status"] == "failed"

    # 9. Stats endpoint reflects counts
    stats_res = await api_client.get("/api/v1/stats")
    assert stats_res.status_code == 200
    assert stats_res.json()["total_documents"] == 3
    assert stats_res.json()["failed"] == 1

    # 10. Delete document
    del_res = await api_client.delete(f"/api/v1/documents/{broken_doc['id']}")
    assert del_res.status_code == 204
