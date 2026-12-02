"use client";

import { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  FileText,
  History,
  RefreshCw,
  Save,
  Sparkles,
  X,
} from "lucide-react";
import { api } from "@/lib/api";
import type { DocumentDetail, Extraction } from "@/lib/types";
import { StatusBadge } from "./StatusBadge";

interface DocumentInspectorProps {
  documentId: string;
  onClose: () => void;
  onUpdated: () => void;
}

export function DocumentInspector({ documentId, onClose, onUpdated }: DocumentInspectorProps) {
  const [doc, setDoc] = useState<DocumentDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [activeTab, setActiveTab] = useState<"extracted" | "text" | "history">("extracted");
  const [selectedIdx, setSelectedIdx] = useState(0);
  const [saving, setSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState<string | null>(null);

  // Editable form state
  const [form, setForm] = useState({
    invoice_number: "",
    invoice_date: "",
    supplier_name: "",
    customer_name: "",
    subtotal: "",
    tax: "",
    total: "",
    currency: "",
    reviewer_note: "",
  });

  const loadDetail = async () => {
    setLoading(true);
    try {
      const data = await api.getDocument(documentId);
      setDoc(data);
      const ext = data.extractions[selectedIdx] || data.extractions[0];
      if (ext) syncForm(ext);
    } finally {
      setLoading(false);
    }
  };

  const syncForm = (ext: Extraction) => {
    setForm({
      invoice_number: ext.invoice_number ?? "",
      invoice_date: ext.invoice_date ?? "",
      supplier_name: ext.supplier_name ?? "",
      customer_name: ext.customer_name ?? "",
      subtotal: ext.subtotal !== null ? String(ext.subtotal) : "",
      tax: ext.tax !== null ? String(ext.tax) : "",
      total: ext.total !== null ? String(ext.total) : "",
      currency: ext.currency ?? "",
      reviewer_note: "",
    });
  };

  useEffect(() => {
    void loadDetail();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [documentId]);

  const currentExt = doc?.extractions[selectedIdx] ?? null;

  const handleSelectRecord = (idx: number) => {
    setSelectedIdx(idx);
    if (doc?.extractions[idx]) syncForm(doc.extractions[idx]);
  };

  const handleSave = async () => {
    if (!doc || !currentExt) return;
    setSaving(true);
    setSaveMsg(null);
    try {
      await api.correctExtraction(doc.id, {
        extraction_id: currentExt.id,
        invoice_number: form.invoice_number.trim() || null,
        invoice_date: form.invoice_date.trim() || null,
        supplier_name: form.supplier_name.trim() || null,
        customer_name: form.customer_name.trim() || null,
        subtotal: form.subtotal.trim() !== "" ? Number(form.subtotal) : null,
        tax: form.tax.trim() !== "" ? Number(form.tax) : null,
        total: form.total.trim() !== "" ? Number(form.total) : null,
        currency: form.currency.trim().toUpperCase() || null,
        reviewer_note: form.reviewer_note.trim() || "Manual reviewer correction",
      });
      setSaveMsg("Saved & re-validated successfully.");
      await loadDetail();
      onUpdated();
    } catch (err) {
      setSaveMsg(err instanceof Error ? err.message : "Failed to save correction.");
    } finally {
      setSaving(false);
    }
  };

  const handleReprocess = async () => {
    if (!doc) return;
    await api.reprocessDocument(doc.id);
    await loadDetail();
    onUpdated();
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/70 backdrop-blur-sm">
      <div className="flex h-full w-full max-w-4xl flex-col border-l border-slate-800 bg-slate-950 shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-800 px-6 py-4">
          <div className="min-w-0">
            <div className="flex items-center gap-3">
              <h2 className="truncate text-lg font-semibold text-white">
                {doc?.filename || "Loading document..."}
              </h2>
              {doc && <StatusBadge status={doc.status} />}
            </div>
            {doc && (
              <p className="mt-1 text-xs text-slate-400">
                {doc.file_type.toUpperCase()} • {doc.total_pages} page(s)/sheet(s) •{" "}
                {doc.ocr_used ? "OCR Applied" : "Digital/Structured"} •{" "}
                <span className="font-mono-num">{doc.processing_time_ms.toFixed(0)} ms</span>
              </p>
            )}
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={() => void handleReprocess()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Reprocess
            </button>
            <button
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        <div className="flex items-center gap-2 border-b border-slate-800 px-6 py-2.5 text-xs">
          <button
            onClick={() => setActiveTab("extracted")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium ${
              activeTab === "extracted" ? "bg-indigo-600 text-white" : "text-slate-400 hover:bg-slate-900"
            }`}
          >
            <Sparkles className="h-3.5 w-3.5" />
            Extracted Data &amp; Review ({doc?.extractions.length ?? 0})
          </button>
          <button
            onClick={() => setActiveTab("text")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium ${
              activeTab === "text" ? "bg-indigo-600 text-white" : "text-slate-400 hover:bg-slate-900"
            }`}
          >
            <FileText className="h-3.5 w-3.5" />
            Raw Text / OCR ({doc?.pages.length ?? 0})
          </button>
          <button
            onClick={() => setActiveTab("history")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium ${
              activeTab === "history" ? "bg-indigo-600 text-white" : "text-slate-400 hover:bg-slate-900"
            }`}
          >
            <History className="h-3.5 w-3.5" />
            Audit History ({doc?.history.length ?? 0})
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-6">
          {loading || !doc ? (
            <div className="py-16 text-center text-sm text-slate-400">Loading document details...</div>
          ) : doc.status === "failed" ? (
            <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-5 text-sm text-rose-200">
              <p className="font-semibold">Processing Failed</p>
              <p className="mt-1 text-xs text-rose-300">{doc.error_message}</p>
            </div>
          ) : activeTab === "extracted" ? (
            <div className="space-y-6">
              {doc.extractions.length > 1 && (
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs text-slate-400">Records in file:</span>
                  {doc.extractions.map((ext, i) => (
                    <button
                      key={ext.id}
                      onClick={() => handleSelectRecord(i)}
                      className={`rounded-lg border px-2.5 py-1 text-xs font-medium ${
                        i === selectedIdx
                          ? "border-indigo-500 bg-indigo-500/20 text-indigo-200"
                          : "border-slate-800 bg-slate-900 text-slate-400 hover:border-slate-700"
                      }`}
                    >
                      #{i + 1} {ext.invoice_number || "Untitled"}
                      {ext.needs_review ? " ⚠" : ""}
                    </button>
                  ))}
                </div>
              )}

              {doc.validation_issues.length > 0 && (
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/5 p-4">
                  <h3 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-amber-300">
                    <AlertTriangle className="h-4 w-4" />
                    Validation Findings ({doc.validation_issues.length})
                  </h3>
                  <ul className="mt-3 space-y-2">
                    {doc.validation_issues.map((issue) => (
                      <li
                        key={issue.id}
                        className={`rounded-lg border px-3 py-2 text-xs ${
                          issue.severity === "error"
                            ? "border-rose-500/30 bg-rose-500/10 text-rose-200"
                            : "border-amber-500/25 bg-amber-500/10 text-amber-200"
                        }`}
                      >
                        <span className="font-mono-num font-semibold">[{issue.rule_code}]</span>{" "}
                        {issue.message}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {currentExt ? (
                <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-5">
                  <div className="mb-4 flex items-center justify-between">
                    <div>
                      <h3 className="text-sm font-semibold text-white">Structured Invoice Fields</h3>
                      <p className="text-xs text-slate-400">
                        Method: <span className="font-mono-num text-indigo-300">{currentExt.extraction_method}</span>
                        {currentExt.source_pages ? ` • Source: ${currentExt.source_pages}` : ""}
                        {currentExt.is_manually_corrected ? " • Manually Corrected" : ""}
                      </p>
                    </div>
                    <button
                      onClick={() => void handleSave()}
                      disabled={saving}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
                    >
                      <Save className="h-3.5 w-3.5" />
                      {saving ? "Saving..." : "Save Correction & Re-Validate"}
                    </button>
                  </div>

                  {saveMsg && (
                    <div className="mb-4 flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
                      <CheckCircle2 className="h-4 w-4" />
                      {saveMsg}
                    </div>
                  )}

                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    {[
                      { key: "invoice_number", label: "Invoice Number" },
                      { key: "invoice_date", label: "Invoice Date (YYYY-MM-DD)" },
                      { key: "supplier_name", label: "Supplier Name" },
                      { key: "customer_name", label: "Customer Name" },
                      { key: "subtotal", label: "Subtotal" },
                      { key: "tax", label: "Tax" },
                      { key: "total", label: "Total Amount" },
                      { key: "currency", label: "Currency (ISO)" },
                    ].map(({ key, label }) => {
                      const conf = currentExt.confidence?.[key];
                      return (
                        <label key={key} className="block">
                          <div className="mb-1 flex items-center justify-between text-xs">
                            <span className="font-medium text-slate-300">{label}</span>
                            {conf !== undefined && (
                              <span className="font-mono-num text-[11px] text-slate-500">
                                conf: {(conf * 100).toFixed(0)}%
                              </span>
                            )}
                          </div>
                          <input
                            type="text"
                            value={form[key as keyof typeof form]}
                            onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))}
                            placeholder="null (not extracted)"
                            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-600 focus:border-indigo-500 focus:outline-none"
                          />
                        </label>
                      );
                    })}
                  </div>

                  <label className="mt-4 block">
                    <span className="mb-1 block text-xs font-medium text-slate-300">Reviewer Note (optional)</span>
                    <input
                      type="text"
                      value={form.reviewer_note}
                      onChange={(e) => setForm((f) => ({ ...f, reviewer_note: e.target.value }))}
                      placeholder="Reason for manual correction..."
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-600 focus:border-indigo-500 focus:outline-none"
                    />
                  </label>

                  <div className="mt-6">
                    <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                      Line Items ({currentExt.line_items.length})
                    </h4>
                    {currentExt.line_items.length === 0 ? (
                      <p className="text-xs text-slate-500">No line items extracted.</p>
                    ) : (
                      <div className="overflow-x-auto rounded-lg border border-slate-800">
                        <table className="w-full text-left text-xs">
                          <thead className="bg-slate-900 text-slate-400">
                            <tr>
                              <th className="px-3 py-2">Description</th>
                              <th className="px-3 py-2 text-right">Qty</th>
                              <th className="px-3 py-2 text-right">Unit Price</th>
                              <th className="px-3 py-2 text-right">Amount</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-800">
                            {currentExt.line_items.map((li, idx) => (
                              <tr key={idx} className="bg-slate-950/60">
                                <td className="px-3 py-2 text-slate-200">{li.description ?? "—"}</td>
                                <td className="font-mono-num px-3 py-2 text-right text-slate-300">
                                  {li.quantity ?? "—"}
                                </td>
                                <td className="font-mono-num px-3 py-2 text-right text-slate-300">
                                  {li.unit_price !== null ? li.unit_price.toFixed(2) : "—"}
                                </td>
                                <td className="font-mono-num px-3 py-2 text-right font-medium text-white">
                                  {li.amount !== null ? li.amount.toFixed(2) : "—"}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                </div>
              ) : (
                <p className="text-sm text-slate-400">No extraction records available yet.</p>
              )}
            </div>
          ) : activeTab === "text" ? (
            <div className="space-y-4">
              {doc.pages.map((p) => (
                <div key={p.page_number} className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
                  <div className="mb-2 flex items-center justify-between text-xs text-slate-400">
                    <span className="font-semibold text-slate-200">
                      {p.sheet_name ? `Sheet: ${p.sheet_name}` : `Page ${p.page_number}`}
                    </span>
                    <span>
                      {p.ocr_used
                        ? `OCR (${p.ocr_confidence ? `${(p.ocr_confidence * 100).toFixed(1)}% conf` : "applied"})`
                        : "Native Digital Text"}
                    </span>
                  </div>
                  <pre className="max-h-72 overflow-auto whitespace-pre-wrap rounded-lg bg-slate-950 p-3 font-mono-num text-xs text-slate-300">
                    {p.text || "(empty)"}
                  </pre>
                </div>
              ))}
            </div>
          ) : (
            <div className="space-y-3">
              {doc.history.map((h, i) => (
                <div key={i} className="rounded-xl border border-slate-800 bg-slate-900/60 p-3.5 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="rounded bg-indigo-500/20 px-2 py-0.5 font-mono-num font-medium text-indigo-300">
                      {h.event_type}
                    </span>
                    <span className="text-slate-500">{new Date(h.created_at).toLocaleString()}</span>
                  </div>
                  <p className="mt-1.5 text-slate-200">{h.message}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
