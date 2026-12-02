export interface LineItem {
  description: string | null;
  quantity: number | null;
  unit_price: number | null;
  amount: number | null;
}

export interface Extraction {
  id: string;
  document_id: string;
  record_index: number;
  invoice_number: string | null;
  invoice_date: string | null;
  supplier_name: string | null;
  customer_name: string | null;
  subtotal: number | null;
  tax: number | null;
  total: number | null;
  currency: string | null;
  line_items: LineItem[];
  confidence: Record<string, number>;
  extraction_method: string;
  needs_review: boolean;
  is_manually_corrected: boolean;
  source_pages: string | null;
  created_at: string;
  updated_at: string;
}

export interface ValidationIssue {
  id: number;
  document_id: string;
  extraction_id: string | null;
  rule_code: string;
  severity: "error" | "warning" | "info";
  field: string | null;
  message: string;
  details: Record<string, unknown> | null;
  resolved: boolean;
  created_at: string;
}

export interface ProcessingHistory {
  id: number;
  event_type: string;
  message: string;
  metadata: Record<string, unknown> | null;
  created_at: string;
}

export interface DocumentPage {
  page_number: number;
  sheet_name: string | null;
  text: string;
  ocr_used: boolean;
  ocr_confidence: number | null;
}

export interface DocumentSummary {
  id: string;
  filename: string;
  file_type: string;
  mime_type: string;
  file_size_bytes: number;
  status: "queued" | "processing" | "completed" | "needs_review" | "failed";
  progress: number;
  total_pages: number;
  processed_pages: number;
  processing_time_ms: number;
  ocr_used: boolean;
  error_message: string | null;
  retry_count: number;
  extraction_count: number;
  validation_error_count: number;
  needs_review: boolean;
  primary_invoice_number: string | null;
  primary_supplier: string | null;
  primary_total: number | null;
  primary_currency: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentDetail extends DocumentSummary {
  sha256_hash: string;
  extracted_text: string;
  pages: DocumentPage[];
  extractions: Extraction[];
  validation_issues: ValidationIssue[];
  history: ProcessingHistory[];
}

export interface UploadResponse {
  uploaded: DocumentSummary[];
  rejected: { filename: string; reason: string }[];
}

export interface SearchResultItem {
  document: DocumentSummary;
  score: number;
  match_type: string;
  snippet: string;
}

export interface SearchResponse {
  query: string;
  mode: string;
  total_results: number;
  results: SearchResultItem[];
}

export interface CrossVerifyItem {
  id: number;
  run_id: string;
  verification_type: string;
  status: "matched" | "discrepancy" | "missing_in_counterpart";
  invoice_number: string | null;
  source_document_id: string;
  target_document_id: string | null;
  source_filename: string;
  target_filename: string | null;
  discrepancies: Record<string, unknown>[];
  confidence: number;
  created_at: string;
}

export interface CrossVerifyResponse {
  run_id: string;
  summary: Record<string, number>;
  items: CrossVerifyItem[];
}

export interface DashboardStats {
  total_documents: number;
  completed: number;
  needs_review: number;
  processing: number;
  failed: number;
  total_extractions: number;
  open_validation_issues: number;
  avg_processing_time_ms: number;
  success_rate: number;
  ocr_documents: number;
}

export interface HealthInfo {
  status: string;
  app: string;
  database: string;
  llm_provider: string;
  vercel: boolean;
}
