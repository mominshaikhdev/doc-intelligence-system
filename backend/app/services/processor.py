from __future__ import annotations

import csv
import io
import logging
import math
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pymupdf
from charset_normalizer import from_bytes
from PIL import Image, ImageSequence, UnidentifiedImageError

try:
    import cv2  # type: ignore
except ImportError:
    cv2 = None  # Optional on lightweight Vercel serverless

try:
    import pandas as pd  # type: ignore
except ImportError:
    pd = None  # Pure-Python openpyxl/xlrd/csv fallback on Vercel serverless

from app.config import settings

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS: dict[str, str] = {
    ".pdf": "pdf",
    ".jpg": "image",
    ".jpeg": "image",
    ".png": "image",
    ".tif": "image",
    ".tiff": "image",
    ".xlsx": "xlsx",
    ".xls": "xls",
    ".csv": "csv",
}


class DocumentProcessingError(Exception):
    """Raised when a file is corrupted, unreadable, or unsupported."""


@dataclass
class ProcessedPage:
    page_number: int
    text: str
    ocr_used: bool = False
    ocr_confidence: float | None = None
    sheet_name: str | None = None
    structured_rows: list[dict[str, Any]] | None = None


@dataclass
class ProcessedDocument:
    file_type: str
    total_pages: int
    ocr_used: bool
    pages: list[ProcessedPage] = field(default_factory=list)
    full_text: str = ""
    warnings: list[str] = field(default_factory=list)


class _OCREngineSingleton:
    """Thread-safe lazy loader for RapidOCR (ONNXRuntime PaddleOCR models)."""

    _instance = None
    _checked = False
    _lock = threading.Lock()

    @classmethod
    def get(cls):
        if not cls._checked:
            with cls._lock:
                if not cls._checked:
                    try:
                        from rapidocr_onnxruntime import RapidOCR

                        cls._instance = RapidOCR()
                    except ImportError:
                        cls._instance = None
                    cls._checked = True
        return cls._instance


def detect_file_type(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise DocumentProcessingError(
            f"Unsupported file extension '{ext}'. Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
        )
    return SUPPORTED_EXTENSIONS[ext]


def _estimate_skew_angle(binary_inv: np.ndarray) -> float:
    if cv2 is None:
        return 0.0
    coords = np.column_stack(np.where(binary_inv > 0))
    if len(coords) < 100:
        return 0.0
    angle = cv2.minAreaRect(coords)[-1]
    if angle < -45:
        angle = -(90 + angle)
    else:
        angle = -angle
    if abs(angle) < 0.5 or abs(angle) > 15.0:
        return 0.0
    return float(angle)


def _rotate_image(image: np.ndarray, angle: float) -> np.ndarray:
    h, w = image.shape[:2]
    center = (w // 2, h // 2)
    mat = cv2.getRotationMatrix2D(center, angle, 1.0)
    return cv2.warpAffine(
        image, mat, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE
    )


def preprocess_image_for_ocr(img_rgb: np.ndarray) -> np.ndarray:
    """Enhance poor-quality, low-contrast, noisy, or slightly skewed scans."""
    if cv2 is None:
        return img_rgb
    h, w = img_rgb.shape[:2]
    if max(h, w) < 1000:
        scale = min(2.0, 1400.0 / max(h, w, 1))
        img_rgb = cv2.resize(img_rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)

    gray = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    denoised = cv2.bilateralFilter(enhanced, 5, 45, 45)

    _, thresh = cv2.threshold(denoised, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    skew = _estimate_skew_angle(thresh)
    if skew != 0.0:
        denoised = _rotate_image(denoised, skew)

    return cv2.cvtColor(denoised, cv2.COLOR_GRAY2RGB)


def _reconstruct_lines_from_ocr(ocr_result: list[Any] | None) -> tuple[str, float]:
    """Sort OCR boxes into reading order (top-to-bottom rows, left-to-right columns)."""
    if not ocr_result:
        return "", 0.0

    items: list[tuple[float, float, float, str, float]] = []
    confidences: list[float] = []
    for entry in ocr_result:
        box, text, score = entry[0], str(entry[1]).strip(), float(entry[2])
        if not text:
            continue
        ys = [pt[1] for pt in box]
        xs = [pt[0] for pt in box]
        y_center = sum(ys) / len(ys)
        x_left = min(xs)
        height = max(ys) - min(ys)
        items.append((y_center, x_left, max(height, 10.0), text, score))
        confidences.append(score)

    if not items:
        return "", 0.0

    items.sort(key=lambda it: (it[0], it[1]))
    lines: list[list[tuple[float, float, float, str, float]]] = []
    for item in items:
        if not lines:
            lines.append([item])
            continue
        prev_line = lines[-1]
        avg_y = sum(x[0] for x in prev_line) / len(prev_line)
        avg_h = sum(x[2] for x in prev_line) / len(prev_line)
        if abs(item[0] - avg_y) <= avg_h * 0.65:
            prev_line.append(item)
        else:
            lines.append([item])

    rendered_lines: list[str] = []
    for line in lines:
        line.sort(key=lambda it: it[1])
        rendered_lines.append("  ".join(it[3] for it in line))

    avg_conf = sum(confidences) / len(confidences) if confidences else 0.0
    return "\n".join(rendered_lines), round(avg_conf, 4)


def _run_groq_vision_ocr(img_rgb: np.ndarray) -> tuple[str, float]:
    """Cloud OCR via Groq Vision (used on Vercel serverless when RapidOCR isn't bundled)."""
    if not settings.groq_api_key:
        return "", 0.0
    try:
        import base64
        from openai import OpenAI

        buf = io.BytesIO()
        Image.fromarray(img_rgb).save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        client = OpenAI(
            api_key=settings.groq_api_key,
            base_url="https://api.groq.com/openai/v1",
        )
        resp = client.chat.completions.create(
            model=settings.groq_vision_model,
            temperature=0.0,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": "Transcribe all text from this financial document accurately, preserving line structure and amounts. Return plain text only.",
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{b64}"},
                        },
                    ],
                }
            ],
        )
        return (resp.choices[0].message.content or "").strip(), 0.95
    except Exception as exc:
        logger.warning("Groq Vision OCR failed: %s", exc)
        return "", 0.0


def _run_gemini_vision_ocr(img_rgb: np.ndarray) -> tuple[str, float]:
    """Cloud OCR fallback via Gemini 2.5 Flash Vision (used on Vercel serverless when RapidOCR isn't bundled)."""
    if not settings.gemini_api_key:
        return "", 0.0
    try:
        from google import genai
        from google.genai import types

        buf = io.BytesIO()
        Image.fromarray(img_rgb).save(buf, format="PNG")
        client = genai.Client(api_key=settings.gemini_api_key)
        resp = client.models.generate_content(
            model=settings.gemini_model,
            contents=[
                types.Part.from_bytes(data=buf.getvalue(), mime_type="image/png"),
                "Transcribe all text from this financial document accurately, preserving line structure and amounts. Return plain text only.",
            ],
        )
        return (resp.text or "").strip(), 0.95
    except Exception as exc:
        logger.warning("Gemini Vision OCR failed: %s", exc)
        return "", 0.0


def run_ocr_on_rgb_array(img_rgb: np.ndarray) -> tuple[str, float]:
    """Run RapidOCR locally (with OpenCV enhancement), or Groq/Gemini Vision OCR on Vercel serverless."""
    engine = _OCREngineSingleton.get()
    if engine is None:
        if settings.groq_api_key:
            return _run_groq_vision_ocr(img_rgb)
        return _run_gemini_vision_ocr(img_rgb)

    raw_res, _ = engine(img_rgb)
    raw_text, raw_conf = _reconstruct_lines_from_ocr(raw_res)

    if len(raw_text.strip()) < 40 or raw_conf < 0.85:
        enhanced = preprocess_image_for_ocr(img_rgb)
        enh_res, _ = engine(enhanced)
        enh_text, enh_conf = _reconstruct_lines_from_ocr(enh_res)

        raw_score = raw_conf * math.log1p(len(raw_text.strip()))
        enh_score = enh_conf * math.log1p(len(enh_text.strip()))
        if enh_score > raw_score:
            return enh_text, enh_conf

    return raw_text, raw_conf


def _process_pdf(
    file_path: Path,
    progress_callback: Callable[[int, int], None] | None = None,
) -> ProcessedDocument:
    try:
        doc = pymupdf.open(str(file_path))
    except Exception as exc:
        raise DocumentProcessingError(f"Corrupted or unreadable PDF file: {exc}") from exc

    if doc.is_encrypted:
        doc.close()
        raise DocumentProcessingError("PDF is password-protected / encrypted and cannot be read.")

    total_pages = len(doc)
    if total_pages == 0:
        doc.close()
        raise DocumentProcessingError("PDF contains zero pages.")

    pages: list[ProcessedPage] = []
    any_ocr = False
    warnings: list[str] = []
    if total_pages > settings.max_pdf_pages_warning:
        warnings.append(f"Large PDF ({total_pages} pages) processed in streaming mode.")

    try:
        for idx in range(total_pages):
            page = doc.load_page(idx)
            digital_text = (page.get_text("text") or "").strip()
            page_ocr_used = False
            ocr_conf: float | None = None

            if len(digital_text) >= settings.ocr_min_text_chars_per_page:
                text = digital_text
            else:
                pix = page.get_pixmap(dpi=200, alpha=False)
                img_rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
                ocr_text, ocr_conf = run_ocr_on_rgb_array(img_rgb)
                text = ocr_text if len(ocr_text) >= len(digital_text) else digital_text
                page_ocr_used = True
                any_ocr = True

            pages.append(
                ProcessedPage(
                    page_number=idx + 1,
                    text=text,
                    ocr_used=page_ocr_used,
                    ocr_confidence=ocr_conf,
                )
            )
            if progress_callback and ((idx + 1) % 5 == 0 or (idx + 1) == total_pages):
                progress_callback(idx + 1, total_pages)
    finally:
        doc.close()

    full_text = "\n\n".join(
        f"--- Page {p.page_number} ---\n{p.text}" for p in pages if p.text.strip()
    )
    return ProcessedDocument(
        file_type="pdf",
        total_pages=total_pages,
        ocr_used=any_ocr,
        pages=pages,
        full_text=full_text,
        warnings=warnings,
    )


def _process_image(
    file_path: Path,
    progress_callback: Callable[[int, int], None] | None = None,
) -> ProcessedDocument:
    try:
        with Image.open(file_path) as img:
            img.verify()
    except (UnidentifiedImageError, OSError, Exception) as exc:
        raise DocumentProcessingError(f"Corrupted or invalid image file: {exc}") from exc

    pages: list[ProcessedPage] = []
    try:
        with Image.open(file_path) as img:
            frames = list(ImageSequence.Iterator(img))
            total_frames = max(len(frames), 1)
            for idx, frame in enumerate(frames):
                rgb = np.array(frame.convert("RGB"))
                text, conf = run_ocr_on_rgb_array(rgb)
                pages.append(
                    ProcessedPage(
                        page_number=idx + 1,
                        text=text,
                        ocr_used=True,
                        ocr_confidence=conf,
                    )
                )
                if progress_callback:
                    progress_callback(idx + 1, total_frames)
    except Exception as exc:
        raise DocumentProcessingError(f"Failed while decoding image frames: {exc}") from exc

    full_text = "\n\n".join(
        f"--- Page {p.page_number} ---\n{p.text}" for p in pages if p.text.strip()
    )
    return ProcessedDocument(
        file_type="image",
        total_pages=len(pages),
        ocr_used=True,
        pages=pages,
        full_text=full_text,
    )


def _rows_to_records_and_text(
    headers: list[str], raw_rows: list[list[Any]], sheet_label: str
) -> tuple[list[dict[str, Any]], str]:
    clean_headers = [str(h).strip() if h is not None else f"col_{i}" for i, h in enumerate(headers)]
    records: list[dict[str, Any]] = []
    lines = [f"Sheet: {sheet_label}", " | ".join(clean_headers)]

    for row in raw_rows:
        if all(v is None or str(v).strip() == "" for v in row):
            continue
        rec: dict[str, Any] = {}
        vals: list[str] = []
        for idx, col in enumerate(clean_headers):
            val = row[idx] if idx < len(row) else None
            if val is None or (isinstance(val, float) and math.isnan(val)) or str(val).strip() == "":
                rec[col] = None
                vals.append("")
            elif hasattr(val, "isoformat"):
                sval = val.isoformat()[:10]
                rec[col] = sval
                vals.append(sval)
            else:
                rec[col] = val.item() if hasattr(val, "item") else val
                vals.append(str(rec[col]))
        records.append(rec)
        lines.append(" | ".join(vals))

    return records, "\n".join(lines) if records else ""


def _process_spreadsheet(
    file_path: Path,
    file_type: str,
    progress_callback: Callable[[int, int], None] | None = None,
) -> ProcessedDocument:
    pages: list[ProcessedPage] = []

    if file_type == "csv":
        raw_bytes = file_path.read_bytes()
        if not raw_bytes.strip():
            raise DocumentProcessingError("CSV file is empty.")
        if b"\x00" in raw_bytes[:2048]:
            raise DocumentProcessingError("Corrupted CSV file (binary null bytes detected).")

        best_match = from_bytes(raw_bytes).best()
        encoding = best_match.encoding if best_match and best_match.encoding else "utf-8"
        decoded = raw_bytes.decode(encoding, errors="replace")

        delimiter = ","
        try:
            dialect = csv.Sniffer().sniff(decoded[:4096], delimiters=",;\t|")
            delimiter = dialect.delimiter
        except csv.Error:
            delimiter = ","

        try:
            reader = list(csv.reader(io.StringIO(decoded), delimiter=delimiter))
        except Exception as exc:
            raise DocumentProcessingError(f"Failed to parse CSV file: {exc}") from exc

        if len(reader) < 2:
            raise DocumentProcessingError("CSV file contains no data rows.")

        records, text = _rows_to_records_and_text(reader[0], reader[1:], file_path.stem)
        if not records:
            raise DocumentProcessingError("CSV file contains no data rows.")
        pages.append(
            ProcessedPage(
                page_number=1,
                sheet_name=file_path.stem,
                text=text,
                ocr_used=False,
                structured_rows=records,
            )
        )
        if progress_callback:
            progress_callback(1, 1)
    elif file_type == "xlsx":
        import openpyxl

        try:
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        except Exception as exc:
            raise DocumentProcessingError(f"Corrupted or unreadable Excel (xlsx) file: {exc}") from exc

        sheet_names = wb.sheetnames
        if not sheet_names:
            wb.close()
            raise DocumentProcessingError("Excel workbook contains no sheets.")

        for idx, sheet_name in enumerate(sheet_names, start=1):
            ws = wb[sheet_name]
            all_rows = [list(r) for r in ws.iter_rows(values_only=True) if any(v is not None for v in r)]
            records, text = ([], "")
            if len(all_rows) >= 2:
                records, text = _rows_to_records_and_text(all_rows[0], all_rows[1:], sheet_name)
            pages.append(
                ProcessedPage(
                    page_number=idx,
                    sheet_name=str(sheet_name),
                    text=text,
                    ocr_used=False,
                    structured_rows=records,
                )
            )
            if progress_callback:
                progress_callback(idx, len(sheet_names))
        wb.close()

        if all(not p.structured_rows for p in pages):
            raise DocumentProcessingError("Excel workbook has no readable data rows across sheets.")
    else:  # xls
        import xlrd

        try:
            wb = xlrd.open_workbook(str(file_path))
        except Exception as exc:
            raise DocumentProcessingError(f"Corrupted or unreadable Excel (xls) file: {exc}") from exc

        if wb.nsheets == 0:
            raise DocumentProcessingError("Excel workbook contains no sheets.")

        for idx in range(wb.nsheets):
            sh = wb.sheet_by_index(idx)
            all_rows = [sh.row_values(r) for r in range(sh.nrows) if any(str(v).strip() for v in sh.row_values(r))]
            records, text = ([], "")
            if len(all_rows) >= 2:
                records, text = _rows_to_records_and_text(all_rows[0], all_rows[1:], sh.name)
            pages.append(
                ProcessedPage(
                    page_number=idx + 1,
                    sheet_name=str(sh.name),
                    text=text,
                    ocr_used=False,
                    structured_rows=records,
                )
            )
            if progress_callback:
                progress_callback(idx + 1, wb.nsheets)

        if all(not p.structured_rows for p in pages):
            raise DocumentProcessingError("Excel workbook has no readable data rows across sheets.")

    full_text = "\n\n".join(p.text for p in pages if p.text.strip())
    return ProcessedDocument(
        file_type=file_type,
        total_pages=len(pages),
        ocr_used=False,
        pages=pages,
        full_text=full_text,
    )


def process_document_file(
    file_path: Path,
    filename: str,
    progress_callback: Callable[[int, int], None] | None = None,
) -> ProcessedDocument:
    """Entrypoint for Task 1: parse PDF, Image, Excel, or CSV safely."""
    if not file_path.exists() or file_path.stat().st_size == 0:
        raise DocumentProcessingError("Uploaded file is empty or missing on disk.")

    file_type = detect_file_type(filename)
    if file_type == "pdf":
        return _process_pdf(file_path, progress_callback=progress_callback)
    if file_type == "image":
        return _process_image(file_path, progress_callback=progress_callback)
    if file_type in ("xlsx", "xls", "csv"):
        return _process_spreadsheet(file_path, file_type, progress_callback=progress_callback)

    raise DocumentProcessingError(f"Unsupported file type: {file_type}")
