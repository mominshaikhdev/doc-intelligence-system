# DocIntel AI — AI-Powered Document Intelligence System

A **single-repo**, cloud-native **Financial Document Intelligence System** built with **Next.js 15 + React 19 + Tailwind CSS v4 (`pnpm`, no `src/` folder)**, **FastAPI (Python 3.12)**, **RapidOCR / Gemini Vision + PyMuPDF**, and **MongoDB Atlas** — deployable as **one single Vercel project** directly from GitHub (zero Docker required).

## Key Capabilities

- **Multi-Format Ingestion (Task 1)**: Batch upload and parse digital & multi-page PDFs (streaming support for 1,000+ page batches), scanned PDFs & images (`JPG`, `PNG`, `TIFF` including multi-page TIFF), multi-sheet Excel (`XLSX`, `XLS`), and `CSV` files with graceful handling of corrupted files.
- **No-Hallucination AI Extraction (Task 2)**: Extracts `invoice_number`, `invoice_date`, `supplier_name`, `customer_name`, `subtotal`, `tax`, `total`, `currency`, and `line_items` into strict Pydantic JSON with per-field confidence scores (`null` for missing/uncertain values).
- **Financial Validation & Cross-Verification (Task 3)**: Detects missing fields, invalid/negative numbers, line-item & total arithmetic mismatches, duplicate invoices, and runs **PDF ↔ PDF** & **PDF ↔ Excel/CSV Cross-Verification**.
- **REST API & MongoDB Atlas (Tasks 4 & 5)**: Async FastAPI endpoints backed by **MongoDB Atlas** (`motor`) with hybrid semantic + keyword search, inline manual corrections with audit trail, and failed-job reprocessing.
- **Modern Next.js 15 Dashboard (Task 6)**: Multi-file drag-and-drop upload, live progress monitor, Document Inspector with inline correction editor, Hybrid Search, and Cross-Verification Center.
- **Automated Tests & Labeled Benchmark Evaluation (Task 7)**: Full `pytest` suite + reproducible evaluation harness in [`evaluation/run_evaluation.py`](evaluation/run_evaluation.py) with measured metrics in [`docs/EVALUATION_REPORT.md`](docs/EVALUATION_REPORT.md).

---

## Single-Repo Project Structure

```text
doc-intelligence-system/
├── api/
│   └── index.py                     # Vercel Python Serverless entrypoint (FastAPI)
├── app/                             # Next.js 15 App Router (layout.tsx, page.tsx, globals.css)
├── components/                      # UploadZone, DocumentInspector, SearchPanel, CrossVerifyPanel
├── lib/                             # api.ts, types.ts
├── backend/
│   ├── app/                         # FastAPI app, MongoDB Atlas layer, OCR/AI/validation services
│   ├── tests/                       # Pytest unit, OCR, validation & E2E API tests
│   └── requirements.txt             # Full local dev/test/RapidOCR requirements
├── evaluation/                      # Labeled benchmark script & results.json
├── docs/                            # ARCHITECTURE.md, EVALUATION_REPORT.md, AI_PROMPTS_AND_DISCLOSURE.md
├── package.json                     # Next.js + pnpm
├── next.config.ts                   # Local dev proxy -> 127.0.0.1:8000; Vercel uses api/index.py
├── requirements.txt                 # Lean Vercel Python serverless requirements (<250MB)
├── vercel.json                      # Single-repo Next.js + FastAPI routing
└── .env.example
```

---

## Local Setup & Running (No Docker Required)

### 1. Environment Variables (Local)
Create `backend/.env` (copy from `.env.example`):
```env
APP_ENV=production
MONGODB_URI=mongodb+srv://<user>:<password>@<cluster>.mongodb.net/?retryWrites=true&w=majority
MONGODB_DB_NAME=docintel_ai
GROQ_API_KEY=gsk_your_groq_api_key
```
*(Leave `API_KEY` empty unless you want to password-protect the REST API with an `X-API-Key` header.)*

### 2. Run Backend + Frontend Locally

```powershell
# Terminal 1 — Backend (Python 3.12 + FastAPI)
cd backend
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000

# Terminal 2 — Frontend (Next.js 15 + pnpm at repo root)
pnpm install
pnpm dev
```

- Web Dashboard: `http://localhost:3000`
- FastAPI Swagger Docs: `http://127.0.0.1:8000/docs`

---

## Single-Click Vercel Deployment (One Repo, One Project)

1. Push this repo to **GitHub**.
2. In **Vercel** → **Add New Project** → import your GitHub repo (leave **Root Directory** as `.`).
3. In **Project Settings → Environment Variables**, add:
   - `APP_ENV` = `production`
   - `MONGODB_URI` = your MongoDB Atlas SRV connection string (`mongodb+srv://...`)
   - `MONGODB_DB_NAME` = `docintel_ai`
   - `GROQ_API_KEY` = your Groq API key (`https://console.groq.com/keys`) — powers structured extraction (`openai/gpt-oss-120b`) & cloud Vision OCR (`qwen/qwen3.8-27b`) on Vercel
4. Click **Deploy** — Vercel builds the Next.js frontend with `pnpm` and automatically deploys `/api/v1/*` as a Python Serverless Function via `api/index.py` + `vercel.json`!

*(In MongoDB Atlas → **Network Access**, make sure `0.0.0.0/0` is allowed so Vercel Serverless Functions can connect.)*

---

## Running Tests & Evaluation Benchmark

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe ..\evaluation\run_evaluation.py
```

---

## Documentation Links

- [Architecture Diagram & MongoDB Schema](docs/ARCHITECTURE.md)
- [Evaluation Report (Measured Metrics)](docs/EVALUATION_REPORT.md)
