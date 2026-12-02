import type {
  CrossVerifyItem,
  CrossVerifyResponse,
  DashboardStats,
  DocumentDetail,
  DocumentSummary,
  Extraction,
  HealthInfo,
  SearchResponse,
  UploadResponse,
} from "./types";

const API_PREFIX = "/api/v1";

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_PREFIX}${path}`, {
    ...init,
    cache: "no-store",
  });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (data?.detail) detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export const api = {
  health: () => apiFetch<HealthInfo>("/health"),
  stats: () => apiFetch<DashboardStats>("/stats"),

  listDocuments: (params?: { status?: string; file_type?: string; needs_review?: boolean }) => {
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.file_type) qs.set("file_type", params.file_type);
    if (params?.needs_review) qs.set("needs_review", "true");
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiFetch<DocumentSummary[]>(`/documents${suffix}`);
  },

  getDocument: (id: string) => apiFetch<DocumentDetail>(`/documents/${id}`),

  uploadDocuments: async (files: File[]): Promise<UploadResponse> => {
    const form = new FormData();
    for (const file of files) {
      form.append("files", file);
    }
    return apiFetch<UploadResponse>("/documents/upload", {
      method: "POST",
      body: form,
    });
  },

  correctExtraction: (
    documentId: string,
    payload: {
      extraction_id?: string;
      invoice_number?: string | null;
      invoice_date?: string | null;
      supplier_name?: string | null;
      customer_name?: string | null;
      subtotal?: number | null;
      tax?: number | null;
      total?: number | null;
      currency?: string | null;
      reviewer_note?: string;
    }
  ) =>
    apiFetch<Extraction>(`/documents/${documentId}/extraction`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  reprocessDocument: (id: string) =>
    apiFetch<DocumentSummary>(`/documents/${id}/reprocess`, { method: "POST" }),

  deleteDocument: (id: string) =>
    apiFetch<void>(`/documents/${id}`, { method: "DELETE" }),

  search: (params: {
    q: string;
    mode: "hybrid" | "semantic" | "keyword";
    status?: string;
    currency?: string;
    supplier?: string;
    needs_review?: boolean;
    min_total?: string;
    max_total?: string;
  }) => {
    const qs = new URLSearchParams();
    qs.set("q", params.q);
    qs.set("mode", params.mode);
    if (params.status) qs.set("status", params.status);
    if (params.currency) qs.set("currency", params.currency);
    if (params.supplier) qs.set("supplier", params.supplier);
    if (params.needs_review) qs.set("needs_review", "true");
    if (params.min_total) qs.set("min_total", params.min_total);
    if (params.max_total) qs.set("max_total", params.max_total);
    return apiFetch<SearchResponse>(`/search?${qs.toString()}`);
  },

  runCrossVerify: (mode: "all" | "pdf_to_pdf" | "pdf_to_spreadsheet" = "all") =>
    apiFetch<CrossVerifyResponse>("/cross-verify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode }),
    }),

  getCrossVerifications: () => apiFetch<CrossVerifyItem[]>("/cross-verify"),
};
