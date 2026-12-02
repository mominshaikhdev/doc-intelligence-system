from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any

from app.config import settings
from app.schemas import InvoiceExtractionPayload, LineItemSchema
from app.services.processor import ProcessedDocument

logger = logging.getLogger(__name__)

EXTRACTION_SYSTEM_PROMPT = """You are a financial document information extraction engine.
Extract invoice or receipt fields into the requested JSON schema.
CRITICAL RULES:
1. NEVER invent, guess, or hallucinate values that are not explicitly present in the document text.
2. If a field is missing, illegible, or uncertain, set it to null.
3. Normalize invoice_date to YYYY-MM-DD only when the date is unambiguous; otherwise return the raw date string or null.
4. Normalize currency to ISO 4217 code (USD, EUR, GBP, BDT, CAD, AUD, JPY, INR) when clearly indicated by a code or unambiguous symbol; otherwise null.
5. Return numeric amounts as plain floats without currency symbols or commas.
6. Provide per-field confidence scores between 0.0 and 1.0 in the confidence dictionary (0.0 if null).
"""

CURRENCY_SYMBOL_MAP = {
    "$": "USD",
    "US$": "USD",
    "USD": "USD",
    "€": "EUR",
    "EUR": "EUR",
    "£": "GBP",
    "GBP": "GBP",
    "¥": "JPY",
    "JPY": "JPY",
    "₹": "INR",
    "INR": "INR",
    "৳": "BDT",
    "BDT": "BDT",
    "CAD": "CAD",
    "C$": "CAD",
    "AUD": "AUD",
    "A$": "AUD",
}

DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d-%m-%Y",
    "%m/%d/%Y",
    "%d/%m/%Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%d %b %Y",
    "%d %B %Y",
    "%m-%d-%Y",
)


def parse_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if value != value:  # NaN check
            return None
        return round(float(value), 4)
    s = str(value).strip()
    if not s or s.lower() in {"null", "none", "n/a", "na", "-", "--"}:
        return None
    # Handle accounting negatives like (125.00)
    neg = s.startswith("(") and s.endswith(")")
    cleaned = re.sub(r"[^0-9.\-]", "", s.replace(",", ""))
    if not cleaned or cleaned in {"-", ".", "-."}:
        return None
    try:
        num = float(cleaned)
        return round(-abs(num) if neg else num, 4)
    except ValueError:
        return None


def normalize_date(raw: Any) -> str | None:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s or s.lower() in {"null", "none", "n/a"}:
        return None
    # Strip trailing timestamp if ISO datetime
    if re.match(r"^\d{4}-\d{2}-\d{2}[T ]", s):
        s = s[:10]
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s


def detect_currency(text: str, raw_currency: Any = None) -> str | None:
    if raw_currency is not None:
        rc = str(raw_currency).strip().upper()
        if rc in CURRENCY_SYMBOL_MAP:
            return CURRENCY_SYMBOL_MAP[rc]
        if re.fullmatch(r"[A-Z]{3}", rc):
            return rc

    # Explicit label like "Currency: USD"
    m = re.search(r"(?i)\bcurrency\s*[:\-]?\s*([A-Z]{3})\b", text)
    if m:
        return m.group(1).upper()

    # ISO code near amounts
    m_code = re.search(r"\b(USD|EUR|GBP|CAD|AUD|JPY|INR|BDT)\b", text)
    if m_code:
        return m_code.group(1).upper()

    # Symbol detection
    for sym, code in (("US$", "USD"), ("€", "EUR"), ("£", "GBP"), ("₹", "INR"), ("৳", "BDT"), ("$", "USD")):
        if sym in text:
            return code
    return None


def _extract_regex_field(text: str, patterns: list[str]) -> str | None:
    for pat in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE | re.MULTILINE)
        if m:
            val = m.group(1).strip()
            # Clean trailing punctuation / noise
            val = re.sub(r"[\s|]+$", "", val).strip()
            if val and val.lower() not in {"none", "null", "n/a", "na", "-"}:
                return val
    return None


def _extract_line_items_from_text(text: str) -> list[LineItemSchema]:
    items: list[LineItemSchema] = []
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    # match pipe- or column-aligned line item rows
    row_pattern = re.compile(
        r"^(?P<desc>[A-Za-z][A-Za-z0-9\s\-/&(),.#]{2,80}?)\s{2,}"
        r"(?P<qty>\d+(?:\.\d+)?)\s+"
        r"[\$€£₹৳]?\s*(?P<unit>\d[\d,]*\.\d{2})\s+"
        r"[\$€£₹৳]?\s*(?P<amt>\d[\d,]*\.\d{2})$"
    )
    pipe_pattern = re.compile(
        r"^(?P<desc>[^|]{2,80}?)\s*\|\s*"
        r"(?P<qty>\d+(?:\.\d+)?)\s*\|\s*"
        r"[\$€£₹৳]?\s*(?P<unit>\d[\d,]*(?:\.\d{1,2})?)\s*\|\s*"
        r"[\$€£₹৳]?\s*(?P<amt>\d[\d,]*(?:\.\d{1,2})?)$"
    )
    # fallback for single-space OCR rows ending in qty, unit price, and amount
    loose_pattern = re.compile(
        r"^(?P<desc>[A-Za-z][A-Za-z0-9\s\-/&(),.#]{2,70}?)\s+"
        r"(?P<qty>\d+(?:\.\d+)?)\s+"
        r"[\$€£₹৳]?(?P<unit>\d[\d,]*\.\d{2})\s+"
        r"[\$€£₹৳]?(?P<amt>\d[\d,]*\.\d{2})$"
    )

    skip_prefixes = ("subtotal", "sub total", "tax", "vat", "gst", "total", "grand total", "balance", "amount due", "description")
    for line in lines:
        low = line.lower()
        if any(low.startswith(p) for p in skip_prefixes):
            continue
        m = pipe_pattern.match(line) or row_pattern.match(line) or loose_pattern.match(line)
        if m:
            desc = m.group("desc").strip(" -|:")
            qty = parse_number(m.group("qty"))
            unit = parse_number(m.group("unit"))
            amt = parse_number(m.group("amt"))
            if desc and amt is not None:
                items.append(
                    LineItemSchema(
                        description=desc,
                        quantity=qty,
                        unit_price=unit,
                        amount=amt,
                    )
                )
    return items


def extract_invoice_local(text: str, source_pages: str | None = None) -> InvoiceExtractionPayload:
    """Deterministic layout-aware extractor (no-hallucination local engine)."""
    invoice_number = _extract_regex_field(
        text,
        [
            r"(?:invoice\s*(?:no|number|num|id|#)\s*[:#\-]?\s*)([A-Z0-9][A-Z0-9\-/]{2,32})",
            r"(?:inv\s*(?:no|#)\s*[:#\-]?\s*)([A-Z0-9][A-Z0-9\-/]{2,32})",
            r"(?:receipt\s*(?:no|number|#)\s*[:#\-]?\s*)([A-Z0-9][A-Z0-9\-/]{2,32})",
        ],
    )

    raw_date = _extract_regex_field(
        text,
        [
            r"(?:invoice\s*date|issue\s*date|date\s*of\s*issue|billing\s*date|date)\s*[:\-]?\s*(\d{4}[-/]\d{2}[-/]\d{2})",
            r"(?:invoice\s*date|issue\s*date|date)\s*[:\-]?\s*(\d{1,2}[-/]\d{1,2}[-/]\d{2,4})",
            r"(?:invoice\s*date|issue\s*date|date)\s*[:\-]?\s*([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})",
            r"(?:invoice\s*date|issue\s*date|date)\s*[:\-]?\s*(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})",
        ],
    )
    invoice_date = normalize_date(raw_date)

    supplier_name = _extract_regex_field(
        text,
        [
            r"(?:supplier|vendor|seller|from|billed\s*by|company)\s*[:\-]\s*([^\n]{2,90})",
        ],
    )
    if not supplier_name:
        # Check top lines for a company header (e.g. "Acme Corp LLC") when not a label
        for line in text.splitlines()[:6]:
            clean = line.strip()
            if (
                clean
                and not clean.startswith("---")
                and not re.match(r"(?i)^(invoice|receipt|tax invoice|bill|page\s+\d+)", clean)
                and ":" not in clean
                and 3 <= len(clean) <= 70
            ):
                supplier_name = clean
                break

    customer_name = _extract_regex_field(
        text,
        [
            r"(?:customer|client|buyer|bill\s*to|billed\s*to|sold\s*to|to)\s*[:\-]\s*([^\n]{2,90})",
        ],
    )

    # Clean potential inline right-column metadata accidentally joined on the same OCR line
    if supplier_name:
        supplier_name = re.split(r"\s{2,}(?:invoice|date|bill\s*to|customer|currency)", supplier_name, flags=re.I)[0].strip()
    if customer_name:
        customer_name = re.split(r"\s{2,}(?:invoice|date|due\s*date|currency|subtotal)", customer_name, flags=re.I)[0].strip()

    subtotal_raw = _extract_regex_field(
        text,
        [
            r"(?:sub[\s\-]?total|net\s*amount)\s*[:\-]?\s*(?:USD|EUR|GBP|CAD|AUD|BDT|INR)?\s*[\$€£₹৳]?\s*([\(]?-?\d[\d,]*\.\d{2}[\)]?)",
        ],
    )
    tax_raw = _extract_regex_field(
        text,
        [
            r"(?:sales\s*tax|tax|vat|gst)(?:\s*\([^)]*\))?\s*[:\-]?\s*(?:USD|EUR|GBP|CAD|AUD|BDT|INR)?\s*[\$€£₹৳]?\s*([\(]?-?\d[\d,]*\.\d{2}[\)]?)",
        ],
    )
    total_raw = _extract_regex_field(
        text,
        [
            r"(?:grand\s*total|total\s*due|amount\s*due|balance\s*due|invoice\s*total|(?<!sub)(?<!sub\s)total)\s*[:\-]?\s*(?:USD|EUR|GBP|CAD|AUD|BDT|INR)?\s*[\$€£₹৳]?\s*([\(]?-?\d[\d,]*\.\d{2}[\)]?)",
        ],
    )

    subtotal = parse_number(subtotal_raw)
    tax = parse_number(tax_raw)
    total = parse_number(total_raw)
    currency = detect_currency(text)
    line_items = _extract_line_items_from_text(text)

    confidence = {
        "invoice_number": 0.94 if invoice_number else 0.0,
        "invoice_date": 0.92 if invoice_date else 0.0,
        "supplier_name": 0.88 if supplier_name else 0.0,
        "customer_name": 0.88 if customer_name else 0.0,
        "subtotal": 0.93 if subtotal is not None else 0.0,
        "tax": 0.92 if tax is not None else 0.0,
        "total": 0.95 if total is not None else 0.0,
        "currency": 0.95 if currency else 0.0,
        "line_items": 0.90 if line_items else 0.0,
    }

    return InvoiceExtractionPayload(
        invoice_number=invoice_number,
        invoice_date=invoice_date,
        supplier_name=supplier_name,
        customer_name=customer_name,
        subtotal=subtotal,
        tax=tax,
        total=total,
        currency=currency,
        line_items=line_items,
        confidence=confidence,
        source_pages=source_pages,
    )


async def _extract_with_groq(text: str, source_pages: str | None = None) -> InvoiceExtractionPayload | None:
    if not settings.groq_api_key:
        return None
    try:
        from openai import AsyncOpenAI

        client = AsyncOpenAI(
            api_key=settings.groq_api_key,
            base_url="https://api.groq.com/openai/v1",
        )
        schema_hint = (
            "Return ONLY a valid JSON object matching these keys: "
            "invoice_number (string|null), invoice_date (YYYY-MM-DD|null), supplier_name (string|null), "
            "customer_name (string|null), subtotal (number|null), tax (number|null), total (number|null), "
            "currency (ISO 4217 string|null), line_items (array of {description, quantity, unit_price, amount}), "
            "confidence (object mapping field names to 0.0-1.0)."
        )
        response = await client.chat.completions.create(
            model=settings.groq_model,
            temperature=0.0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": f"{EXTRACTION_SYSTEM_PROMPT}\n{schema_hint}"},
                {"role": "user", "content": f"Document text:\n\n{text[:24000]}"},
            ],
        )
        raw = response.choices[0].message.content or "{}"
        data = json.loads(raw)
        payload = InvoiceExtractionPayload.model_validate(data)
        payload.source_pages = source_pages
        return payload
    except Exception as exc:
        logger.warning("Groq extraction failed, falling back: %s", exc)
        return None


async def _extract_with_gemini(text: str, source_pages: str | None = None) -> InvoiceExtractionPayload | None:
    if not settings.gemini_api_key:
        return None
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=settings.gemini_api_key)
        prompt = f"Document text:\n\n{text[:30000]}"
        response = client.models.generate_content(
            model=settings.gemini_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=EXTRACTION_SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=InvoiceExtractionPayload,
                temperature=0.0,
            ),
        )
        data = json.loads(response.text)
        payload = InvoiceExtractionPayload.model_validate(data)
        payload.source_pages = source_pages
        return payload
    except Exception as exc:
        logger.warning("Gemini extraction failed, falling back to local extractor: %s", exc)
        return None


async def _extract_with_openai(text: str, source_pages: str | None = None) -> InvoiceExtractionPayload | None:
    if not settings.openai_api_key:
        return None
    try:
        from openai import AsyncOpenAI

        client = AsyncOpenAI(api_key=settings.openai_api_key)
        response = await client.beta.chat.completions.parse(
            model=settings.openai_model,
            temperature=0.0,
            messages=[
                {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
                {"role": "user", "content": f"Document text:\n\n{text[:30000]}"},
            ],
            response_format=InvoiceExtractionPayload,
        )
        parsed = response.choices[0].message.parsed
        if parsed is not None:
            parsed.source_pages = source_pages
            return parsed
        return None
    except Exception as exc:
        logger.warning("OpenAI extraction failed, falling back to local extractor: %s", exc)
        return None


def _match_column(row: dict[str, Any], aliases: tuple[str, ...]) -> Any:
    norm_map = {re.sub(r"[^a-z0-9]", "", k.lower()): v for k, v in row.items()}
    for alias in aliases:
        key = re.sub(r"[^a-z0-9]", "", alias.lower())
        if key in norm_map and norm_map[key] is not None and str(norm_map[key]).strip() != "":
            return norm_map[key]
    return None


def extract_from_spreadsheet(processed: ProcessedDocument) -> list[tuple[InvoiceExtractionPayload, str]]:
    """Convert multi-sheet Excel / CSV structured rows into InvoiceExtractionPayload records."""
    grouped: dict[str, InvoiceExtractionPayload] = {}
    ordered_keys: list[str] = []

    for page in processed.pages:
        if not page.structured_rows:
            continue
        sheet_label = page.sheet_name or f"Sheet{page.page_number}"
        for row_idx, row in enumerate(page.structured_rows, start=1):
            inv_no_raw = _match_column(
                row,
                ("invoice_number", "invoice_no", "invoice_id", "inv_no", "invoice", "receipt_no", "bill_no"),
            )
            inv_no = str(inv_no_raw).strip() if inv_no_raw is not None else None
            inv_date = normalize_date(
                _match_column(row, ("invoice_date", "date", "issue_date", "billing_date", "bill_date"))
            )
            supplier = _match_column(row, ("supplier_name", "supplier", "vendor", "vendor_name", "seller", "from"))
            customer = _match_column(row, ("customer_name", "customer", "client", "buyer", "bill_to", "to"))
            subtotal = parse_number(_match_column(row, ("subtotal", "sub_total", "net_amount", "net")))
            tax = parse_number(_match_column(row, ("tax", "vat", "gst", "tax_amount", "sales_tax")))
            total = parse_number(_match_column(row, ("total", "grand_total", "total_amount", "amount_due", "gross_total")))
            raw_curr = _match_column(row, ("currency", "curr", "ccy"))
            currency = detect_currency(str(row), raw_curr)

            item_desc = _match_column(row, ("description", "item", "item_description", "line_item", "product", "service"))
            item_qty = parse_number(_match_column(row, ("quantity", "qty", "units")))
            item_unit = parse_number(_match_column(row, ("unit_price", "price", "rate")))
            item_amt = parse_number(_match_column(row, ("line_amount", "item_amount", "amount", "line_total")))

            # Skip completely empty / irrelevant rows
            if all(v is None for v in (inv_no, supplier, total, subtotal, item_desc)):
                continue

            group_key = inv_no if inv_no else f"{sheet_label}:row-{row_idx}"
            if group_key not in grouped:
                ordered_keys.append(group_key)
                grouped[group_key] = InvoiceExtractionPayload(
                    invoice_number=inv_no,
                    invoice_date=inv_date,
                    supplier_name=str(supplier).strip() if supplier is not None else None,
                    customer_name=str(customer).strip() if customer is not None else None,
                    subtotal=subtotal,
                    tax=tax,
                    total=total,
                    currency=currency,
                    line_items=[],
                    confidence={
                        "invoice_number": 0.99 if inv_no else 0.0,
                        "invoice_date": 0.98 if inv_date else 0.0,
                        "supplier_name": 0.98 if supplier else 0.0,
                        "customer_name": 0.98 if customer else 0.0,
                        "subtotal": 0.99 if subtotal is not None else 0.0,
                        "tax": 0.99 if tax is not None else 0.0,
                        "total": 0.99 if total is not None else 0.0,
                        "currency": 0.99 if currency else 0.0,
                    },
                    source_pages=f"{sheet_label}:row {row_idx}",
                )
            else:
                existing = grouped[group_key]
                if existing.subtotal is None and subtotal is not None:
                    existing.subtotal = subtotal
                if existing.tax is None and tax is not None:
                    existing.tax = tax
                if existing.total is None and total is not None:
                    existing.total = total

            if item_desc is not None:
                grouped[group_key].line_items.append(
                    LineItemSchema(
                        description=str(item_desc).strip(),
                        quantity=item_qty,
                        unit_price=item_unit,
                        amount=item_amt if item_amt is not None else (
                            round(item_qty * item_unit, 2) if (item_qty is not None and item_unit is not None) else None
                        ),
                    )
                )

    return [(grouped[k], "spreadsheet_parser") for k in ordered_keys]


def _segment_multipage_pdf_chunks(processed: ProcessedDocument) -> list[tuple[str, str]]:
    """Split multi-page PDFs into logical invoice chunks (handles 1000-page batch PDFs)."""
    if len(processed.pages) <= 1:
        return [(processed.full_text, "1")]

    chunks: list[tuple[list[int], list[str]]] = []
    current_inv_no: str | None = None

    inv_re = re.compile(
        r"(?i)(?:invoice\s*(?:no|number|num|id|#)|inv\s*(?:no|#))\s*[:#\-]?\s*([A-Z0-9][A-Z0-9\-/]{2,32})"
    )

    for page in processed.pages:
        m = inv_re.search(page.text)
        page_inv_no = m.group(1).strip() if m else None

        if not chunks:
            chunks.append(([page.page_number], [page.text]))
            current_inv_no = page_inv_no
        elif page_inv_no and current_inv_no and page_inv_no != current_inv_no:
            chunks.append(([page.page_number], [page.text]))
            current_inv_no = page_inv_no
        else:
            chunks[-1][0].append(page.page_number)
            chunks[-1][1].append(page.text)
            if page_inv_no and not current_inv_no:
                current_inv_no = page_inv_no

    result: list[tuple[str, str]] = []
    for page_nums, texts in chunks:
        label = str(page_nums[0]) if len(page_nums) == 1 else f"{page_nums[0]}-{page_nums[-1]}"
        result.append(("\n\n".join(texts), label))
    return result


async def extract_document_records(
    processed: ProcessedDocument,
) -> list[tuple[InvoiceExtractionPayload, str]]:
    """Task 2 entrypoint: extract one or more structured invoice records from a processed document."""
    if processed.file_type in ("xlsx", "xls", "csv"):
        records = extract_from_spreadsheet(processed)
        if records:
            return records

    chunks = _segment_multipage_pdf_chunks(processed)
    results: list[tuple[InvoiceExtractionPayload, str]] = []

    provider = settings.llm_provider.lower()
    for chunk_text, page_label in chunks:
        payload: InvoiceExtractionPayload | None = None
        method = "hybrid_local"

        if provider in ("auto", "groq") and settings.groq_api_key:
            payload = await _extract_with_groq(chunk_text, source_pages=page_label)
            if payload is not None:
                method = f"groq:{settings.groq_model}"

        if payload is None and provider in ("auto", "gemini") and settings.gemini_api_key:
            payload = await _extract_with_gemini(chunk_text, source_pages=page_label)
            if payload is not None:
                method = f"gemini:{settings.gemini_model}"

        if payload is None and provider in ("auto", "openai") and settings.openai_api_key:
            payload = await _extract_with_openai(chunk_text, source_pages=page_label)
            if payload is not None:
                method = f"openai:{settings.openai_model}"

        if payload is None:
            payload = extract_invoice_local(chunk_text, source_pages=page_label)
            method = "hybrid_local"

        results.append((payload, method))

    return results
