# System Architecture & MongoDB Atlas Schema

## 1. High-Level Architecture

DocIntel AI is a cloud-native, serverless-ready Document Intelligence System designed for **Vercel + MongoDB Atlas** (with zero Docker required) and managed with **pnpm** (frontend) and **Python 3.12 / FastAPI** (backend).

```mermaid
flowchart LR
    User["Finance / Operations User"] --> UI["Next.js 15 + React 19 UI (pnpm, Vercel)"]
    UI -->|REST API /api/v1/*| API["FastAPI Backend (Python 3.12, Vercel Serverless / Uvicorn)"]

    subgraph ProcessingPipeline["Document Intelligence Pipeline"]
        direction TB
        Ingest["1. Format & Corruption Validator\n(PDF, JPG, PNG, TIFF, XLSX, XLS, CSV)"]
        PDF["Digital PDF Streaming\n(PyMuPDF, 1000+ pages)"]
        OCR["Scanned PDF & Image OCR\n(OpenCV Enhance + RapidOCR ONNX)"]
        Sheet["Multi-Sheet Spreadsheet Parser\n(pandas + openpyxl + xlrd)"]
        Extract["2. AI Structured Extractor\n(Gemini 2.5 Flash / OpenAI / Local Hybrid)"]
        Validate["3. Financial & Duplicate Validator\n(Arithmetic, Required Fields, Duplicates)"]
        Cross["4. Cross-Verification Engine\n(PDF↔PDF & PDF↔Excel/CSV)"]
        Embed["5. Semantic Embedding Engine\n(Gemini Embeddings / 384-d Vector)"]

        Ingest --> PDF
        Ingest --> OCR
        Ingest --> Sheet
        PDF --> Extract
        OCR --> Extract
        Sheet --> Extract
        Extract --> Validate
        Extract --> Cross
        Extract --> Embed
    end

    API --> ProcessingPipeline
    ProcessingPipeline --> Mongo[("MongoDB Atlas\n(Documents, Pages, Extractions,\nValidation Issues, Audit History,\nCross-Verifications, Vectors)")]
    API --> Mongo
```

## 2. MongoDB Atlas Database Schema

All application state, extracted structured records, validation findings, audit trails, cross-verification runs, and vector embeddings are persisted in **MongoDB Atlas** (`docintel_ai` database):

```mermaid
erDiagram
    DOCUMENTS ||--o{ DOCUMENT_PAGES : "contains"
    DOCUMENTS ||--o{ EXTRACTIONS : "produces"
    DOCUMENTS ||--o{ VALIDATION_ISSUES : "flags"
    DOCUMENTS ||--o{ PROCESSING_HISTORY : "logs"
    EXTRACTIONS ||--o{ VALIDATION_ISSUES : "has"

    DOCUMENTS {
        string id PK "UUID"
        string filename
        string file_type "pdf | image | xlsx | xls | csv"
        string mime_type
        int file_size_bytes
        string sha256_hash "Indexed"
        string status "queued | processing | completed | needs_review | failed"
        float progress "0.0 - 100.0"
        int total_pages
        int processed_pages
        float processing_time_ms
        bool ocr_used
        string error_message
        int retry_count
        string extracted_text
        float[] embedding "384-d or 768-d semantic vector"
        datetime created_at
        datetime updated_at
    }

    DOCUMENT_PAGES {
        string document_id FK
        int page_number
        string sheet_name
        string text
        bool ocr_used
        float ocr_confidence
        object[] structured_rows
    }

    EXTRACTIONS {
        string id PK "UUID"
        string document_id FK
        string file_type
        int record_index
        string invoice_number "Indexed"
        string invoice_date
        string supplier_name "Indexed"
        string customer_name
        float subtotal
        float tax
        float total "Indexed"
        string currency "Indexed"
        object[] line_items "description, quantity, unit_price, amount"
        object confidence "per-field confidence 0.0-1.0"
        string extraction_method
        bool needs_review "Indexed"
        bool is_manually_corrected
        string source_pages
        datetime created_at
        datetime updated_at
    }

    VALIDATION_ISSUES {
        int id
        string document_id FK
        string extraction_id FK
        string rule_code "MISSING_REQUIRED_FIELD | TOTAL_RECONCILIATION_MISMATCH | DUPLICATE_INVOICE | ..."
        string severity "error | warning | info"
        string field
        string message
        object details
        bool resolved
        datetime created_at
    }

    PROCESSING_HISTORY {
        int id
        string document_id FK
        string event_type "uploaded | started | parsed | completed | manual_correction | reprocess_requested | failed"
        string message
        object metadata
        datetime created_at
    }

    CROSS_VERIFICATIONS {
        int id
        string run_id "Indexed"
        string verification_type "pdf_to_pdf | pdf_to_spreadsheet"
        string status "matched | discrepancy | missing_in_counterpart"
        string invoice_number
        string source_document_id
        string target_document_id
        string source_filename
        string target_filename
        object[] discrepancies
        float confidence
        datetime created_at
    }
```

## 3. Key Engineering & Design Decisions

1. **MongoDB Atlas + Motor Async Driver**:
   - Financial documents naturally contain variable-length `line_items`, dynamic `confidence` maps, heterogeneous spreadsheet `structured_rows`, and dense vector `embedding` arrays—making MongoDB's document model an ideal fit.
   - Connects directly to **MongoDB Atlas** (`mongodb+srv://...`) with `certifi` TLS certificates. When `MONGODB_URI` is omitted (e.g., local offline testing or CI), it automatically uses `mongomock-motor` so tests run with zero external infrastructure.
2. **RapidOCR (ONNXRuntime) + OpenCV Adaptive Preprocessing**:
   - Unlike legacy Tesseract setups that require OS-level binaries (incompatible with Vercel/lightweight Python deployments), **RapidOCR** ships pure Python + ONNXRuntime PaddleOCR models with fast CPU inference.
   - Poor-quality scans automatically trigger CLAHE contrast normalization, bilateral denoising, resolution upscaling, and skew correction (`cv2.minAreaRect`).
3. **Streaming Multi-Page PDF Processing (1000+ Pages)**:
   - `PyMuPDF` iterates page-by-page without loading full rasterized bitmaps into memory, selectively invoking OCR only on pages with sparse digital text (`< 40 chars`), and segments multi-invoice PDFs by invoice header boundaries.
4. **No-Hallucination Hybrid AI Extraction**:
   - Uses **Gemini 2.5 Flash** (`google-genai` structured `response_schema`) or **OpenAI GPT-4o-mini** when API keys are configured, with a deterministic layout-aware local extractor and spreadsheet column mapper as an automatic fallback. Missing or illegible fields are always returned as `null`.
5. **Hybrid Semantic + Keyword Search**:
   - Combines MongoDB structured filters (`status`, `currency`, `supplier`, `min_total`, `max_total`, `needs_review`) with cosine similarity over stored dense embeddings and keyword boosting. Compatible with MongoDB Atlas M0 free tier out of the box, and ready for Atlas `$vectorSearch`.
6. **Security**:
   - Extension allowlisting, filename sanitization, max upload size enforcement, SHA-256 hashing, security response headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`), optional `X-API-Key` protection, and full audit logging on every manual correction.
