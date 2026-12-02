"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowLeftRight,
  CheckCircle2,
  Database,
  FileSpreadsheet,
  FileText,
  Image as ImageIcon,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
} from "lucide-react";
import { api } from "@/lib/api";
import type { DashboardStats, DocumentSummary, HealthInfo } from "@/lib/types";
import { CrossVerifyPanel } from "@/components/CrossVerifyPanel";
import { DocumentInspector } from "@/components/DocumentInspector";
import { SearchPanel } from "@/components/SearchPanel";
import { StatusBadge } from "@/components/StatusBadge";
import { UploadZone } from "@/components/UploadZone";

export default function DashboardPage() {
  const [tab, setTab] = useState<"documents" | "search" | "cross_verify">("documents");
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const refreshAll = useCallback(async () => {
    try {
      const [docsData, statsData, healthData] = await Promise.all([
        api.listDocuments(statusFilter ? { status: statusFilter } : undefined),
        api.stats(),
        api.health(),
      ]);
      setDocuments(docsData);
      setStats(statsData);
      setHealth(healthData);
    } catch {
      // backend may still be starting
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  // Auto-poll every 2s while any document is queued or processing
  useEffect(() => {
    const hasActive = documents.some((d) => d.status === "queued" || d.status === "processing");
    if (!hasActive) return;
    const timer = setInterval(() => void refreshAll(), 2000);
    return () => clearInterval(timer);
  }, [documents, refreshAll]);

  const handleReprocess = async (e: React.MouseEvent, id: string) => {
    e.stopPropagation();
    await api.reprocessDocument(id);
    void refreshAll();
  };

  const handleDelete = async (e: React.MouseEvent, id: string) => {
    e.stopPropagation();
    await api.deleteDocument(id);
    if (selectedDocId === id) setSelectedDocId(null);
    void refreshAll();
  };

  const fileIcon = (type: string) => {
    if (type === "image") return <ImageIcon className="h-4 w-4 text-sky-400" />;
    if (type === "xlsx" || type === "xls" || type === "csv") {
      return <FileSpreadsheet className="h-4 w-4 text-emerald-400" />;
    }
    return <FileText className="h-4 w-4 text-indigo-400" />;
  };

  return (
    <div className="min-h-screen bg-[#0b0f19] text-slate-100">
      <header className="sticky top-0 z-30 border-b border-slate-800/80 bg-[#0b0f19]/90 backdrop-blur-md">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3.5 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-600/20 ring-1 ring-indigo-500/40">
              <Sparkles className="h-5 w-5 text-indigo-400" />
            </div>
            <div>
              <h1 className="text-base font-bold tracking-tight text-white">DocIntel AI</h1>
              <p className="text-[11px] text-slate-400">
                Multi-Format Financial Document Intelligence &amp; Reconciliation
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3 text-xs">
            {health && (
              <span className="hidden items-center gap-1.5 rounded-full border border-slate-800 bg-slate-900 px-3 py-1 text-slate-300 sm:inline-flex">
                <Database className="h-3.5 w-3.5 text-emerald-400" />
                {health.database === "mongodb_atlas" ? "MongoDB Atlas" : "MongoDB (Local Dev)"}
                <span className="mx-1 text-slate-600">|</span>
                <span className="text-indigo-300">{health.llm_provider}</span>
              </span>
            )}
            <button
              onClick={() => void refreshAll()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900 px-3 py-1.5 text-slate-300 hover:bg-slate-800"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Refresh
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-6">
        <section className="grid grid-cols-2 gap-3.5 lg:grid-cols-5">
          {[
            {
              label: "Total Documents",
              value: stats?.total_documents ?? 0,
              sub: `${stats?.total_extractions ?? 0} extracted records`,
              color: "text-white",
            },
            {
              label: "Success Rate",
              value: `${stats?.success_rate ?? 100}%`,
              sub: `${stats?.completed ?? 0} clean • ${stats?.failed ?? 0} failed`,
              color: "text-emerald-400",
            },
            {
              label: "Needs Review",
              value: stats?.needs_review ?? 0,
              sub: `${stats?.open_validation_issues ?? 0} validation errors`,
              color: "text-amber-400",
            },
            {
              label: "OCR Processed",
              value: stats?.ocr_documents ?? 0,
              sub: "Scanned PDFs & images",
              color: "text-sky-400",
            },
            {
              label: "Avg Processing",
              value: `${(stats?.avg_processing_time_ms ?? 0).toFixed(0)} ms`,
              sub: "End-to-end latency",
              color: "text-indigo-300",
            },
          ].map((card) => (
            <div key={card.label} className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
              <p className="text-xs font-medium text-slate-400">{card.label}</p>
              <p className={`font-mono-num mt-1.5 text-2xl font-bold ${card.color}`}>{card.value}</p>
              <p className="mt-1 text-[11px] text-slate-500">{card.sub}</p>
            </div>
          ))}
        </section>

        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-3">
          <div className="flex items-center gap-2">
            {[
              { id: "documents", label: "Documents & Queue", icon: FileText },
              { id: "search", label: "Hybrid & Semantic Search", icon: Search },
              { id: "cross_verify", label: "Cross-Verification", icon: ArrowLeftRight },
            ].map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                onClick={() => setTab(id as typeof tab)}
                className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-semibold transition ${
                  tab === id
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "bg-slate-900 text-slate-400 hover:bg-slate-800 hover:text-slate-200"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {label}
              </button>
            ))}
          </div>

          {tab === "documents" && (
            <div className="flex items-center gap-2 text-xs">
              {["", "completed", "needs_review", "failed"].map((st) => (
                <button
                  key={st || "all"}
                  onClick={() => setStatusFilter(st)}
                  className={`rounded-lg border px-2.5 py-1 capitalize ${
                    statusFilter === st
                      ? "border-indigo-500 bg-indigo-500/20 text-indigo-200"
                      : "border-slate-800 bg-slate-900 text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {st ? st.replace("_", " ") : "All"}
                </button>
              ))}
            </div>
          )}
        </div>

        {tab === "documents" ? (
          <div className="space-y-6">
            <UploadZone onUploaded={() => void refreshAll()} />

            <div className="overflow-x-auto rounded-2xl border border-slate-800 bg-slate-900/60">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-800 bg-slate-900/90 text-slate-400">
                  <tr>
                    <th className="px-4 py-3">Document</th>
                    <th className="px-4 py-3">Status &amp; Progress</th>
                    <th className="px-4 py-3">Invoice #</th>
                    <th className="px-4 py-3">Supplier</th>
                    <th className="px-4 py-3 text-right">Total</th>
                    <th className="px-4 py-3 text-center">Issues</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/80">
                  {loading ? (
                    <tr>
                      <td colSpan={7} className="px-4 py-12 text-center text-slate-400">
                        Loading documents...
                      </td>
                    </tr>
                  ) : documents.length === 0 ? (
                    <tr>
                      <td colSpan={7} className="px-4 py-12 text-center text-slate-400">
                        No documents yet. Drop invoices, scanned receipts, Excel workbooks, or CSV files above to begin.
                      </td>
                    </tr>
                  ) : (
                    documents.map((doc) => (
                      <tr
                        key={doc.id}
                        onClick={() => setSelectedDocId(doc.id)}
                        className="cursor-pointer transition hover:bg-slate-800/40"
                      >
                        <td className="px-4 py-3.5">
                          <div className="flex items-center gap-2.5">
                            {fileIcon(doc.file_type)}
                            <div>
                              <p className="font-medium text-white">{doc.filename}</p>
                              <p className="text-[11px] text-slate-500">
                                {doc.file_type.toUpperCase()} • {doc.total_pages || 1} pg/sheet
                                {doc.ocr_used ? " • OCR" : ""}
                                {doc.extraction_count > 1 ? ` • ${doc.extraction_count} records` : ""}
                              </p>
                            </div>
                          </div>
                        </td>
                        <td className="px-4 py-3.5">
                          <div className="flex flex-col gap-1.5">
                            <StatusBadge status={doc.status} />
                            {(doc.status === "processing" || doc.status === "queued") && (
                              <div className="h-1.5 w-28 overflow-hidden rounded-full bg-slate-800">
                                <div
                                  className="h-full bg-indigo-500 transition-all"
                                  style={{ width: `${Math.max(8, doc.progress)}%` }}
                                />
                              </div>
                            )}
                          </div>
                        </td>
                        <td className="font-mono-num px-4 py-3.5 text-slate-200">
                          {doc.primary_invoice_number || "—"}
                        </td>
                        <td className="px-4 py-3.5 text-slate-300">{doc.primary_supplier || "—"}</td>
                        <td className="font-mono-num px-4 py-3.5 text-right font-semibold text-white">
                          {doc.primary_total !== null
                            ? `${doc.primary_currency || ""} ${doc.primary_total.toFixed(2)}`
                            : "—"}
                        </td>
                        <td className="px-4 py-3.5 text-center">
                          {doc.validation_error_count > 0 ? (
                            <span className="inline-flex items-center gap-1 rounded-full bg-rose-500/15 px-2 py-0.5 font-mono-num text-rose-300">
                              <AlertTriangle className="h-3 w-3" />
                              {doc.validation_error_count}
                            </span>
                          ) : doc.status === "completed" ? (
                            <CheckCircle2 className="mx-auto h-4 w-4 text-emerald-400" />
                          ) : (
                            <span className="text-slate-600">—</span>
                          )}
                        </td>
                        <td className="px-4 py-3.5 text-right">
                          <div className="inline-flex items-center gap-1.5">
                            <button
                              onClick={(e) => void handleReprocess(e, doc.id)}
                              title="Reprocess document"
                              className="rounded-lg border border-slate-700 bg-slate-900 p-1.5 text-slate-300 hover:border-indigo-500 hover:text-white"
                            >
                              <RefreshCw className="h-3.5 w-3.5" />
                            </button>
                            <button
                              onClick={(e) => void handleDelete(e, doc.id)}
                              title="Delete document"
                              className="rounded-lg border border-slate-700 bg-slate-900 p-1.5 text-slate-400 hover:border-rose-500 hover:text-rose-300"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        ) : tab === "search" ? (
          <SearchPanel onSelectDocument={(id) => setSelectedDocId(id)} />
        ) : (
          <CrossVerifyPanel onSelectDocument={(id) => setSelectedDocId(id)} />
        )}
      </main>

      {selectedDocId && (
        <DocumentInspector
          documentId={selectedDocId}
          onClose={() => setSelectedDocId(null)}
          onUpdated={() => void refreshAll()}
        />
      )}
    </div>
  );
}
