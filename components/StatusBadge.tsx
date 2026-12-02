"use client";

import { AlertTriangle, CheckCircle2, Clock, Loader2, XCircle } from "lucide-react";

const STYLES: Record<string, string> = {
  completed: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  needs_review: "bg-amber-500/15 text-amber-300 border-amber-500/30",
  processing: "bg-sky-500/15 text-sky-300 border-sky-500/30",
  queued: "bg-slate-500/15 text-slate-300 border-slate-500/30",
  failed: "bg-rose-500/15 text-rose-300 border-rose-500/30",
  matched: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  discrepancy: "bg-rose-500/15 text-rose-300 border-rose-500/30",
  missing_in_counterpart: "bg-amber-500/15 text-amber-300 border-amber-500/30",
};

const LABELS: Record<string, string> = {
  completed: "Completed",
  needs_review: "Needs Review",
  processing: "Processing",
  queued: "Queued",
  failed: "Failed",
  matched: "Matched",
  discrepancy: "Discrepancy",
  missing_in_counterpart: "Missing Match",
};

export function StatusBadge({ status }: { status: string }) {
  const cls = STYLES[status] || STYLES.queued;
  const label = LABELS[status] || status;

  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${cls}`}>
      {status === "completed" || status === "matched" ? (
        <CheckCircle2 className="h-3.5 w-3.5" />
      ) : status === "needs_review" || status === "missing_in_counterpart" ? (
        <AlertTriangle className="h-3.5 w-3.5" />
      ) : status === "processing" ? (
        <Loader2 className="h-3.5 w-3.5 animate-spin" />
      ) : status === "failed" || status === "discrepancy" ? (
        <XCircle className="h-3.5 w-3.5" />
      ) : (
        <Clock className="h-3.5 w-3.5" />
      )}
      {label}
    </span>
  );
}
