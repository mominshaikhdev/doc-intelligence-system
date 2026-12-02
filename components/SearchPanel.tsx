"use client";

import { useState } from "react";
import { Filter, Loader2, Search, Sparkles } from "lucide-react";
import { api } from "@/lib/api";
import type { SearchResultItem } from "@/lib/types";
import { StatusBadge } from "./StatusBadge";

interface SearchPanelProps {
  onSelectDocument: (id: string) => void;
}

export function SearchPanel({ onSelectDocument }: SearchPanelProps) {
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<"hybrid" | "semantic" | "keyword">("hybrid");
  const [currency, setCurrency] = useState("");
  const [supplier, setSupplier] = useState("");
  const [minTotal, setMinTotal] = useState("");
  const [maxTotal, setMaxTotal] = useState("");
  const [needsReviewOnly, setNeedsReviewOnly] = useState(false);

  const [loading, setLoading] = useState(false);
  const [results, setResults] = useState<SearchResultItem[]>([]);
  const [hasSearched, setHasSearched] = useState(false);

  const handleSearch = async (e?: React.FormEvent) => {
    e?.preventDefault();
    setLoading(true);
    try {
      const res = await api.search({
        q: query,
        mode,
        currency: currency || undefined,
        supplier: supplier || undefined,
        min_total: minTotal || undefined,
        max_total: maxTotal || undefined,
        needs_review: needsReviewOnly || undefined,
      });
      setResults(res.results);
      setHasSearched(true);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-5">
      <form
        onSubmit={(e) => void handleSearch(e)}
        className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5"
      >
        <div className="flex flex-col gap-3 md:flex-row">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search invoices by keyword, supplier, invoice #, or natural language (e.g. cloud hosting services)..."
              className="w-full rounded-xl border border-slate-700 bg-slate-950 py-2.5 pl-10 pr-4 text-sm text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div className="flex items-center gap-2">
            {(["hybrid", "semantic", "keyword"] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setMode(m)}
                className={`rounded-xl border px-3 py-2 text-xs font-medium capitalize transition ${
                  mode === m
                    ? "border-indigo-500 bg-indigo-500/20 text-indigo-200"
                    : "border-slate-700 bg-slate-950 text-slate-400 hover:text-slate-200"
                }`}
              >
                {m === "semantic" && <Sparkles className="mr-1 inline h-3 w-3" />}
                {m}
              </button>
            ))}
            <button
              type="submit"
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Search className="h-3.5 w-3.5" />}
              Search
            </button>
          </div>
        </div>

        <div className="mt-4 grid grid-cols-2 gap-3 border-t border-slate-800 pt-4 sm:grid-cols-5">
          <input
            type="text"
            value={supplier}
            onChange={(e) => setSupplier(e.target.value)}
            placeholder="Supplier filter"
            className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-1.5 text-xs text-slate-200 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none"
          />
          <input
            type="text"
            value={currency}
            onChange={(e) => setCurrency(e.target.value)}
            placeholder="Currency (USD, EUR)"
            className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-1.5 text-xs text-slate-200 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none"
          />
          <input
            type="number"
            value={minTotal}
            onChange={(e) => setMinTotal(e.target.value)}
            placeholder="Min Total"
            className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-1.5 text-xs text-slate-200 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none"
          />
          <input
            type="number"
            value={maxTotal}
            onChange={(e) => setMaxTotal(e.target.value)}
            placeholder="Max Total"
            className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-1.5 text-xs text-slate-200 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none"
          />
          <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-slate-800 bg-slate-950 px-3 py-1.5 text-xs text-slate-300">
            <input
              type="checkbox"
              checked={needsReviewOnly}
              onChange={(e) => setNeedsReviewOnly(e.target.checked)}
              className="rounded border-slate-600 accent-indigo-500"
            />
            <Filter className="h-3 w-3 text-amber-400" />
            Needs Review
          </label>
        </div>
      </form>

      {hasSearched && (
        <div className="space-y-3">
          <p className="text-xs text-slate-400">
            Found <span className="font-semibold text-white">{results.length}</span> matching document(s) using{" "}
            <span className="font-semibold text-indigo-300">{mode}</span> search.
          </p>
          {results.length === 0 ? (
            <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-10 text-center text-sm text-slate-400">
              No matching documents found. Try broadening your query or switching to semantic mode.
            </div>
          ) : (
            results.map((item) => (
              <div
                key={item.document.id}
                onClick={() => onSelectDocument(item.document.id)}
                className="cursor-pointer rounded-xl border border-slate-800 bg-slate-900/70 p-4 transition hover:border-indigo-500/50 hover:bg-slate-900"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2.5">
                    <span className="text-sm font-semibold text-white">{item.document.filename}</span>
                    <StatusBadge status={item.document.status} />
                    <span className="rounded bg-indigo-500/15 px-2 py-0.5 font-mono-num text-[11px] text-indigo-300">
                      {item.match_type} • score {item.score.toFixed(2)}
                    </span>
                  </div>
                  <div className="font-mono-num text-xs text-slate-300">
                    {item.document.primary_invoice_number && (
                      <span className="mr-3 text-slate-400">#{item.document.primary_invoice_number}</span>
                    )}
                    {item.document.primary_total !== null && (
                      <span className="font-semibold text-emerald-300">
                        {item.document.primary_currency || ""} {item.document.primary_total.toFixed(2)}
                      </span>
                    )}
                  </div>
                </div>
                {item.snippet && (
                  <p className="mt-2 line-clamp-2 text-xs text-slate-400">{item.snippet}</p>
                )}
              </div>
            ))
          )}
        </div>
      )}
    </div>
  );
}
