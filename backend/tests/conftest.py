from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np
import openpyxl
import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from app.config import settings
from app.database import db_manager
from app.main import app


def create_invoice_pdf(
    path: Path,
    invoices: list[dict[str, Any]],
) -> Path:
    c = canvas.Canvas(str(path), pagesize=letter)
    for inv in invoices:
        y = 750
        c.setFont("Helvetica-Bold", 14)
        c.drawString(50, y, "INVOICE")
        y -= 24
        c.setFont("Helvetica", 11)
        if inv.get("supplier_name"):
            c.drawString(50, y, f"Supplier: {inv['supplier_name']}")
            y -= 18
        if inv.get("customer_name"):
            c.drawString(50, y, f"Customer: {inv['customer_name']}")
            y -= 18
        if inv.get("invoice_number"):
            c.drawString(50, y, f"Invoice Number: {inv['invoice_number']}")
            y -= 18
        if inv.get("invoice_date"):
            c.drawString(50, y, f"Invoice Date: {inv['invoice_date']}")
            y -= 18
        if inv.get("currency"):
            c.drawString(50, y, f"Currency: {inv['currency']}")
            y -= 24

        c.setFont("Helvetica-Bold", 10)
        c.drawString(50, y, "Description | Qty | Unit Price | Amount")
        y -= 16
        c.setFont("Helvetica", 10)
        for li in inv.get("line_items", []):
            line = f"{li['description']} | {li['quantity']} | {li['unit_price']:.2f} | {li['amount']:.2f}"
            c.drawString(50, y, line)
            y -= 15

        y -= 12
        sym = "$" if inv.get("currency", "USD") == "USD" else ""
        if inv.get("subtotal") is not None:
            c.drawString(50, y, f"Subtotal: {sym}{inv['subtotal']:.2f}")
            y -= 16
        if inv.get("tax") is not None:
            c.drawString(50, y, f"Tax: {sym}{inv['tax']:.2f}")
            y -= 16
        if inv.get("total") is not None:
            c.setFont("Helvetica-Bold", 11)
            c.drawString(50, y, f"Total: {sym}{inv['total']:.2f}")
        c.showPage()
    c.save()
    return path


def create_invoice_image(
    path: Path,
    inv: dict[str, Any],
    degrade: bool = False,
) -> Path:
    img = Image.new("RGB", (1100, 900), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    try:
        font_lg = ImageFont.truetype("arial.ttf", 30)
        font_md = ImageFont.truetype("arial.ttf", 22)
    except OSError:
        font_lg = ImageFont.load_default()
        font_md = ImageFont.load_default()

    y = 40
    draw.text((50, y), "INVOICE", fill=(0, 0, 0), font=font_lg)
    y += 50
    lines = [
        f"Supplier: {inv['supplier_name']}",
        f"Customer: {inv['customer_name']}",
        f"Invoice Number: {inv['invoice_number']}",
        f"Invoice Date: {inv['invoice_date']}",
        f"Currency: {inv['currency']}",
        "",
    ]
    for li in inv.get("line_items", []):
        lines.append(
            f"{li['description']}    {li['quantity']}    {li['unit_price']:.2f}    {li['amount']:.2f}"
        )
    lines.extend(
        [
            "",
            f"Subtotal: {inv['subtotal']:.2f}",
            f"Tax: {inv['tax']:.2f}",
            f"Total: {inv['total']:.2f}",
        ]
    )
    for ln in lines:
        draw.text((50, y), ln, fill=(20, 20, 20), font=font_md)
        y += 38

    if degrade:
        arr = np.array(img)
        # Add realistic scan noise + slight contrast fade + 2-degree rotation
        rng = np.random.default_rng(42)
        noise = rng.normal(0, 10, arr.shape).astype(np.int16)
        noisy = np.clip(arr.astype(np.int16) + noise, 0, 255).astype(np.uint8)
        h, w = noisy.shape[:2]
        mat = cv2.getRotationMatrix2D((w // 2, h // 2), 2.0, 1.0)
        rotated = cv2.warpAffine(noisy, mat, (w, h), borderValue=(245, 245, 245))
        img = Image.fromarray(rotated)

    img.save(path)
    return path


def create_multisheet_excel(path: Path, sheets: dict[str, list[dict[str, Any]]]) -> Path:
    wb = openpyxl.Workbook()
    first = True
    for sheet_name, rows in sheets.items():
        ws = wb.active if first else wb.create_sheet(title=sheet_name)
        ws.title = sheet_name
        first = False
        if not rows:
            continue
        headers = list(rows[0].keys())
        ws.append(headers)
        for row in rows:
            ws.append([row.get(h) for h in headers])
    wb.save(path)
    return path


@pytest.fixture
async def api_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "api_key", "")
    await db_manager.connect(uri="", db_name="test_docintel", force_mock=True)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    await db_manager.close()
