"use client";

import { useEffect, useState } from "react";
import { ArrowLeftRight, Loader2, Play } from "lucide-react";
import { api } from "@/lib/api";
import type { CrossVerifyItem } from "@/lib/types";
import { StatusBadge } from "./StatusBadge";

interface CrossVerifyPanelProps {
  onSelectDocument: (id: string) => void;
}

export function CrossVerifyPanel({ onSelectDocument }: CrossVerifyPanelProps) {
  const [mode, setMode] = useState<"all" | "pdf_to_spreadsheet" | "pdf_to_pdf">("all");
  const [running, setRunning] = useState(false);
  const [items, setItems] = useState<CrossVerifyItem[]>([]);
  const [summary, setSummary] = useState<Record<string, number> | null>(null);

  useEffect(() => {
    void api.getCrossVerifications().then((data) => setItems(data)).catch(() => {});
  }, []);

  const handleRun = async () => {
    setRunning(true);
    try {
      const res = await api.runCrossVerify(mode);
      setItems(res.items);
      setSummary(res.summary);
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
        <div>
          <h2 className="flex items-center gap-2 text-base font-semibold text-white">
            <ArrowLeftRight className="h-4 w-4 text-indigo-400" />
            Automated Cross-Verification (PDF ↔ PDF &amp; PDF ↔ Excel/CSV)
          </h2>
          <p className="mt-1 text-xs text-slate-400">
            Reconciles invoice numbers, totals, tax, dates, and suppliers across uploaded PDFs, images, and spreadsheets.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <select
            value={mode}
            onChange={(e) => setMode(e.target.value as typeof mode)}
            className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-200 focus:border-indigo-500 focus:outline-none"
          >
            <option value="all">All (PDF↔PDF + PDF↔Excel/CSV)</option>
            <option value="pdf_to_spreadsheet">PDF ↔ Excel / CSV Only</option>
            <option value="pdf_to_pdf">PDF ↔ PDF Only</option>
          </select>
          <button
            onClick={() => void handleRun()}
            disabled={running}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
            Run Cross-Verification
          </button>
        </div>
      </div>

      {summary && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {[
            { label: "Total Checked", val: summary.total ?? 0, color: "text-white" },
            { label: "Matched", val: summary.matched ?? 0, color: "text-emerald-400" },
            { label: "Discrepancies", val: summary.discrepancy ?? 0, color: "text-rose-400" },
            { label: "Missing Counterpart", val: summary.missing_in_counterpart ?? 0, color: "text-amber-400" },
          ].map((c) => (
            <div key={c.label} className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <p className="text-xs text-slate-400">{c.label}</p>
              <p className={`font-mono-num mt-1 text-2xl font-bold ${c.color}`}>{c.val}</p>
            </div>
          ))}
        </div>
      )}

      {items.length === 0 ? (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-10 text-center text-sm text-slate-400">
          Upload at least two documents (e.g., an invoice PDF and an Excel/CSV ledger) and click{" "}
          <span className="font-semibold text-slate-200">Run Cross-Verification</span>.
        </div>
      ) : (
        <div className="overflow-x-auto rounded-2xl border border-slate-800 bg-slate-900/60">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 bg-slate-900 text-slate-400">
              <tr>
                <th className="px-4 py-3">Invoice #</th>
                <th className="px-4 py-3">Type</th>
                <th className="px-4 py-3">Source Document</th>
                <th className="px-4 py-3">Target Document</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Discrepancies</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/80">
              {items.map((it, idx) => (
                <tr key={`${it.run_id}-${idx}`} className="hover:bg-slate-900/80">
                  <td className="font-mono-num px-4 py-3 font-medium text-white">
                    {it.invoice_number || "—"}
                  </td>
                  <td className="px-4 py-3 text-slate-400">{it.verification_type.replaceAll("_", " ")}</td>
                  <td className="px-4 py-3">
                    <button
                      onClick={() => onSelectDocument(it.source_document_id)}
                      className="text-indigo-300 hover:underline"
                    >
                      {it.source_filename}
                    </button>
                  </td>
                  <td className="px-4 py-3">
                    {it.target_document_id && it.target_filename ? (
                      <button
                        onClick={() => onSelectDocument(it.target_document_id!)}
                        className="text-indigo-300 hover:underline"
                      >
                        {it.target_filename}
                      </button>
                    ) : (
                      <span className="text-slate-500">—</span>
                    )}
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge status={it.status} />
                  </td>
                  <td className="px-4 py-3 text-slate-300">
                    {it.discrepancies.length === 0 ? (
                      <span className="text-emerald-400">All fields match</span>
                    ) : (
                      <ul className="space-y-1">
                        {it.discrepancies.map((d, j) => (
                          <li key={j} className="text-rose-300">
                            {d.message
                              ? String(d.message)
                              : `${String(d.field)}: ${String(d.source_value)} vs ${String(d.target_value)}`}
                          </li>
                        ))}
                      </ul>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
