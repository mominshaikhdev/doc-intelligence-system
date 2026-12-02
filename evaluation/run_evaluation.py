"""Labeled Dataset Evaluation Harness for DocIntel AI.

Generates a reproducible benchmark dataset across PDF, multi-page PDF, clean/degraded images
(JPG, PNG, TIFF), multi-sheet Excel (XLSX), CSV, flawed invoices, and corrupted files, then
measures actual extraction accuracy, validation recall, processing latency, and failure rates.
"""
from __future__ import annotations

import asyncio
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

import openpyxl
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.services.extractor import extract_document_records  # noqa: E402
from app.services.processor import DocumentProcessingError, process_document_file  # noqa: E402
from app.services.validator import validate_extraction  # noqa: E402
from tests.conftest import create_invoice_image, create_invoice_pdf, create_multisheet_excel  # noqa: E402

FIELDS = (
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "customer_name",
    "subtotal",
    "tax",
    "total",
    "currency",
)


def _norm_compare(field: str, pred: Any, truth: Any) -> bool:
    if pred is None and truth is None:
        return True
    if pred is None or truth is None:
        return False
    if field in ("subtotal", "tax", "total"):
        return abs(float(pred) - float(truth)) <= 0.02
    return str(pred).strip().lower() == str(truth).strip().lower()


def build_labeled_dataset(out_dir: Path) -> list[dict[str, Any]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    cases: list[dict[str, Any]] = []

    # 1. Digital single-page PDFs (5 cases)
    digital_specs = [
        ("INV-2026-001", "2026-01-12", "CloudNova Systems", "Apex Retail", 1200.0, 120.0, 1320.0, "USD"),
        ("INV-2026-002", "2026-01-18", "Nordic Logistics GmbH", "EuroMart AG", 850.0, 161.5, 1011.5, "EUR"),
        ("INV-2026-003", "2026-02-02", "Thames Advisory Ltd", "Brighton Finance", 2400.0, 480.0, 2880.0, "GBP"),
        ("INV-2026-004", "2026-02-14", "Vertex Data Labs", "Meridian Health", 600.0, 48.0, 648.0, "USD"),
        ("INV-2026-005", "2026-02-22", "Summit Office Supply", "Northwind Corp", 310.0, 31.0, 341.0, "USD"),
    ]
    for inv_no, dt, sup, cust, sub, tax, tot, curr in digital_specs:
        record = {
            "invoice_number": inv_no,
            "invoice_date": dt,
            "supplier_name": sup,
            "customer_name": cust,
            "subtotal": sub,
            "tax": tax,
            "total": tot,
            "currency": curr,
            "line_items": [{"description": "Standard Service Package", "quantity": 2, "unit_price": sub / 2, "amount": sub}],
        }
        p = create_invoice_pdf(out_dir / f"{inv_no}.pdf", [record])
        cases.append({"file": p, "category": "digital_pdf", "expect_fail": False, "expect_review": False, "truth": [record]})

    # 2. Multi-page PDF (5 invoices in 1 PDF)
    multi_records = [
        {
            "invoice_number": f"BATCH-50{i}",
            "invoice_date": f"2026-03-0{i}",
            "supplier_name": "Pacific Freight Co",
            "customer_name": "Harbor Imports",
            "subtotal": float(100 * i),
            "tax": float(10 * i),
            "total": float(110 * i),
            "currency": "USD",
            "line_items": [{"description": f"Container Shipment #{i}", "quantity": 1, "unit_price": float(100 * i), "amount": float(100 * i)}],
        }
        for i in range(1, 6)
    ]
    mp = create_invoice_pdf(out_dir / "multipage_batch.pdf", multi_records)
    cases.append({"file": mp, "category": "multipage_pdf", "expect_fail": False, "expect_review": False, "truth": multi_records})

    # 3. Clean Scanned Images (PNG, JPG, TIFF)
    clean_img_specs = [
        ("scan_clean_1.png", "SCN-101", "2026-03-10", "Metro Printing Co", "Studio Nine", 450.0, 45.0, 495.0, "USD"),
        ("scan_clean_2.jpg", "SCN-102", "2026-03-14", "Orbit Security Inc", "Global Bank", 900.0, 90.0, 990.0, "USD"),
        ("scan_clean_3.tiff", "SCN-103", "2026-03-19", "GreenLeaf Catering", "TechSummit LLC", 320.0, 32.0, 352.0, "USD"),
    ]
    for fname, inv_no, dt, sup, cust, sub, tax, tot, curr in clean_img_specs:
        rec = {
            "invoice_number": inv_no,
            "invoice_date": dt,
            "supplier_name": sup,
            "customer_name": cust,
            "subtotal": sub,
            "tax": tax,
            "total": tot,
            "currency": curr,
            "line_items": [{"description": "Service Fee", "quantity": 1, "unit_price": sub, "amount": sub}],
        }
        p = create_invoice_image(out_dir / fname, rec, degrade=False)
        cases.append({"file": p, "category": "clean_image_ocr", "expect_fail": False, "expect_review": False, "truth": [rec]})

    # 4. Degraded / Noisy / Rotated Scanned Images
    degraded_specs = [
        ("scan_noisy_1.jpg", "DEG-201", "2026-04-01", "Silverline Couriers", "Omni Logistics", 280.0, 28.0, 308.0, "USD"),
        ("scan_noisy_2.png", "DEG-202", "2026-04-05", "BluePeak Telecom", "Delta Corp", 520.0, 52.0, 572.0, "USD"),
    ]
    for fname, inv_no, dt, sup, cust, sub, tax, tot, curr in degraded_specs:
        rec = {
            "invoice_number": inv_no,
            "invoice_date": dt,
            "supplier_name": sup,
            "customer_name": cust,
            "subtotal": sub,
            "tax": tax,
            "total": tot,
            "currency": curr,
            "line_items": [{"description": "Monthly Plan", "quantity": 1, "unit_price": sub, "amount": sub}],
        }
        p = create_invoice_image(out_dir / fname, rec, degrade=True)
        cases.append({"file": p, "category": "degraded_image_ocr", "expect_fail": False, "expect_review": False, "truth": [rec]})

    # 5. Multi-sheet Excel (.xlsx) & CSV
    xlsx_records = [
        {
            "invoice_number": "XLS-701",
            "invoice_date": "2026-04-10",
            "supplier_name": "Alpha Components",
            "customer_name": "Apex Retail",
            "subtotal": 1500.0,
            "tax": 150.0,
            "total": 1650.0,
            "currency": "USD",
        },
        {
            "invoice_number": "XLS-702",
            "invoice_date": "2026-04-12",
            "supplier_name": "Beta Plastics",
            "customer_name": "Apex Retail",
            "subtotal": 750.0,
            "tax": 75.0,
            "total": 825.0,
            "currency": "EUR",
        },
    ]
    xp = create_multisheet_excel(
        out_dir / "q2_invoices.xlsx",
        {"Sheet1": [xlsx_records[0]], "Sheet2": [xlsx_records[1]]},
    )
    cases.append({"file": xp, "category": "excel_xlsx", "expect_fail": False, "expect_review": False, "truth": xlsx_records})

    csv_truth = [
        {
            "invoice_number": "CSV-801",
            "invoice_date": "2026-04-15",
            "supplier_name": "CloudNova Systems",
            "customer_name": "Apex Retail",
            "subtotal": 400.0,
            "tax": 40.0,
            "total": 440.0,
            "currency": "USD",
        }
    ]
    cp = out_dir / "export.csv"
    cp.write_text(
        "invoice_number,invoice_date,supplier_name,customer_name,subtotal,tax,total,currency\n"
        "CSV-801,2026-04-15,CloudNova Systems,Apex Retail,400.0,40.0,440.0,USD\n",
        encoding="utf-8",
    )
    cases.append({"file": cp, "category": "csv", "expect_fail": False, "expect_review": False, "truth": csv_truth})

    # 6. Intentionally Flawed Invoice (arithmetic mismatch: 500 + 50 != 599) -> should trigger needs_review
    flawed_rec = {
        "invoice_number": "ERR-901",
        "invoice_date": "2026-04-20",
        "supplier_name": "MisCalc Vendors",
        "customer_name": "Audit Co",
        "subtotal": 500.0,
        "tax": 50.0,
        "total": 599.0,
        "currency": "USD",
        "line_items": [{"description": "Consulting", "quantity": 5, "unit_price": 100.0, "amount": 500.0}],
    }
    fp = create_invoice_pdf(out_dir / "flawed_math.pdf", [flawed_rec])
    cases.append({"file": fp, "category": "validation_flawed_pdf", "expect_fail": False, "expect_review": True, "truth": [flawed_rec]})

    # 7. Corrupted Files (2 cases) -> should fail gracefully
    bad_pdf = out_dir / "corrupted_doc.pdf"
    bad_pdf.write_bytes(b"%PDF-1.7\ncorrupted_stream_bytes")
    cases.append({"file": bad_pdf, "category": "corrupted", "expect_fail": True, "expect_review": False, "truth": []})

    bad_img = out_dir / "corrupted_img.png"
    bad_img.write_bytes(b"\x89PNG\r\n\x1a\ncorrupted_image_payload")
    cases.append({"file": bad_img, "category": "corrupted", "expect_fail": True, "expect_review": False, "truth": []})

    return cases


async def run_benchmark() -> dict[str, Any]:
    dataset_dir = ROOT / "evaluation" / "dataset"
    cases = build_labeled_dataset(dataset_dir)

    field_correct = {f: 0 for f in FIELDS}
    field_total = {f: 0 for f in FIELDS}
    latencies_by_cat: dict[str, list[float]] = {}
    all_latencies: list[float] = []

    valid_total = 0
    valid_succeeded = 0
    corrupted_total = 0
    corrupted_handled = 0
    validation_expected = 0
    validation_caught = 0
    per_doc_results: list[dict[str, Any]] = []

    for case in cases:
        file_path: Path = case["file"]
        cat = case["category"]
        t0 = time.perf_counter()
        try:
            processed = process_document_file(file_path, file_path.name)
            extracted = await extract_document_records(processed)
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            all_latencies.append(elapsed_ms)
            latencies_by_cat.setdefault(cat, []).append(elapsed_ms)

            if case["expect_fail"]:
                corrupted_total += 1
                per_doc_results.append({"file": file_path.name, "category": cat, "status": "unexpected_success", "ms": elapsed_ms})
                continue

            valid_total += 1
            valid_succeeded += 1

            any_review = False
            for payload, _ in extracted:
                _, needs_rev = validate_extraction(payload)
                if needs_rev:
                    any_review = True

            if case["expect_review"]:
                validation_expected += 1
                if any_review:
                    validation_caught += 1

            # Compare against ground truth
            truth_list = case["truth"]
            matched_fields = 0
            checked_fields = 0
            for idx, truth in enumerate(truth_list):
                pred = extracted[idx][0] if idx < len(extracted) else None
                for f in FIELDS:
                    field_total[f] += 1
                    checked_fields += 1
                    pred_val = getattr(pred, f) if pred is not None else None
                    if _norm_compare(f, pred_val, truth.get(f)):
                        field_correct[f] += 1
                        matched_fields += 1

            per_doc_results.append(
                {
                    "file": file_path.name,
                    "category": cat,
                    "status": "needs_review" if any_review else "completed",
                    "records_extracted": len(extracted),
                    "records_expected": len(truth_list),
                    "field_accuracy": round((matched_fields / max(checked_fields, 1)) * 100.0, 2),
                    "ms": elapsed_ms,
                }
            )
        except DocumentProcessingError as exc:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            if case["expect_fail"]:
                corrupted_total += 1
                corrupted_handled += 1
                per_doc_results.append({"file": file_path.name, "category": cat, "status": "failed_gracefully", "error": str(exc), "ms": elapsed_ms})
            else:
                valid_total += 1
                per_doc_results.append({"file": file_path.name, "category": cat, "status": "unexpected_failure", "error": str(exc), "ms": elapsed_ms})

    field_accuracy = {
        f: round((field_correct[f] / max(field_total[f], 1)) * 100.0, 2) for f in FIELDS
    }
    overall_field_acc = round(
        (sum(field_correct.values()) / max(sum(field_total.values()), 1)) * 100.0, 2
    )
    sorted_lat = sorted(all_latencies)
    p95_idx = min(len(sorted_lat) - 1, int(len(sorted_lat) * 0.95))

    summary = {
        "total_documents": len(cases),
        "valid_documents": valid_total,
        "corrupted_documents": corrupted_total,
        "document_success_rate_pct": round((valid_succeeded / max(valid_total, 1)) * 100.0, 2),
        "overall_failure_rate_pct": round(((len(cases) - valid_succeeded) / max(len(cases), 1)) * 100.0, 2),
        "corrupted_graceful_handling_pct": round((corrupted_handled / max(corrupted_total, 1)) * 100.0, 2),
        "overall_field_accuracy_pct": overall_field_acc,
        "field_accuracy_pct": field_accuracy,
        "validation_recall_pct": round((validation_caught / max(validation_expected, 1)) * 100.0, 2),
        "latency_ms": {
            "mean": round(statistics.mean(all_latencies), 2) if all_latencies else 0.0,
            "median": round(statistics.median(all_latencies), 2) if all_latencies else 0.0,
            "p95": round(sorted_lat[p95_idx], 2) if sorted_lat else 0.0,
            "by_category_mean": {
                k: round(statistics.mean(v), 2) for k, v in latencies_by_cat.items()
            },
        },
        "documents": per_doc_results,
    }

    (ROOT / "evaluation" / "results.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    _write_markdown_report(summary)
    return summary


def _write_markdown_report(summary: dict[str, Any]) -> None:
    lines = [
        "# Evaluation Report — DocIntel AI",
        "",
        "Measured on a reproducible labeled multi-format benchmark dataset generated by `evaluation/run_evaluation.py`.",
        "",
        "## Headline Metrics",
        "",
        "| Metric | Measured Value |",
        "| --- | ---: |",
        f"| Total Benchmark Documents | {summary['total_documents']} ({summary['valid_documents']} valid + {summary['corrupted_documents']} corrupted) |",
        f"| Valid Document Success Rate | **{summary['document_success_rate_pct']}%** |",
        f"| Corrupted File Graceful Failure Handling | **{summary['corrupted_graceful_handling_pct']}%** |",
        f"| Overall Batch Failure Rate (corrupted inputs) | {summary['overall_failure_rate_pct']}% |",
        f"| Overall Field Extraction Accuracy | **{summary['overall_field_accuracy_pct']}%** |",
        f"| Validation Error Detection Recall | **{summary['validation_recall_pct']}%** |",
        f"| Mean Processing Latency | {summary['latency_ms']['mean']} ms |",
        f"| Median Processing Latency | {summary['latency_ms']['median']} ms |",
        f"| P95 Processing Latency | {summary['latency_ms']['p95']} ms |",
        "",
        "## Field-Level Extraction Accuracy",
        "",
        "| Field | Exact Match Accuracy |",
        "| --- | ---: |",
    ]
    for f, acc in summary["field_accuracy_pct"].items():
        lines.append(f"| `{f}` | {acc}% |")

    lines.extend(
        [
            "",
            "## Mean Processing Time by Document Type",
            "",
            "| Category | Mean Latency (ms) |",
            "| --- | ---: |",
        ]
    )
    for cat, ms in summary["latency_ms"]["by_category_mean"].items():
        lines.append(f"| `{cat}` | {ms} ms |")

    lines.extend(
        [
            "",
            "## Per-Document Evaluation Breakdown",
            "",
            "| File | Category | Status | Records | Field Accuracy | Latency (ms) |",
            "| --- | --- | --- | ---: | ---: | ---: |",
        ]
    )
    for d in summary["documents"]:
        recs = f"{d.get('records_extracted', 0)}/{d.get('records_expected', 0)}" if "records_extracted" in d else "—"
        facc = f"{d['field_accuracy']}%" if "field_accuracy" in d else "—"
        lines.append(f"| `{d['file']}` | `{d['category']}` | `{d['status']}` | {recs} | {facc} | {d['ms']} |")

    (ROOT / "docs" / "EVALUATION_REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    res = asyncio.run(run_benchmark())
    print(json.dumps({k: v for k, v in res.items() if k != "documents"}, indent=2))
