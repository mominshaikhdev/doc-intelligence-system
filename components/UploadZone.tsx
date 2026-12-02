"use client";

import { useRef, useState } from "react";
import { AlertCircle, CheckCircle2, FileUp, Loader2 } from "lucide-react";
import { api } from "@/lib/api";

interface UploadZoneProps {
  onUploaded: () => void;
}

const ACCEPTED = ".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv";

export function UploadZone({ onUploaded }: UploadZoneProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [message, setMessage] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  const handleFiles = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    const files = Array.from(fileList);
    setUploading(true);
    setMessage(null);
    try {
      const res = await api.uploadDocuments(files);
      const okCount = res.uploaded.length;
      const rejCount = res.rejected.length;
      if (rejCount > 0) {
        const reasons = res.rejected.map((r) => `${r.filename}: ${r.reason}`).join("; ");
        setMessage({
          type: okCount > 0 ? "ok" : "err",
          text: `Uploaded ${okCount} file(s). Rejected ${rejCount}: ${reasons}`,
        });
      } else {
        setMessage({
          type: "ok",
          text: `Queued ${okCount} document(s) for OCR, AI extraction, and validation.`,
        });
      }
      onUploaded();
    } catch (err) {
      setMessage({
        type: "err",
        text: err instanceof Error ? err.message : "Upload failed.",
      });
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  };

  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          void handleFiles(e.dataTransfer.files);
        }}
        onClick={() => inputRef.current?.click()}
        className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-8 text-center transition ${
          dragging
            ? "border-indigo-400 bg-indigo-500/10"
            : "border-slate-700 bg-slate-950/50 hover:border-indigo-500/60 hover:bg-slate-900"
        }`}
      >
        <input
          ref={inputRef}
          type="file"
          multiple
          accept={ACCEPTED}
          className="hidden"
          onChange={(e) => void handleFiles(e.target.files)}
        />
        {uploading ? (
          <Loader2 className="mb-3 h-9 w-9 animate-spin text-indigo-400" />
        ) : (
          <FileUp className="mb-3 h-9 w-9 text-indigo-400" />
        )}
        <p className="text-sm font-semibold text-slate-100">
          {uploading ? "Uploading & dispatching pipeline..." : "Drop financial documents here or click to browse"}
        </p>
        <p className="mt-1 text-xs text-slate-400">
          Supports multi-page PDFs (digital &amp; scanned), JPG, PNG, TIFF, XLSX, XLS, and CSV — batch upload enabled
        </p>
      </div>

      {message && (
        <div
          className={`mt-3 flex items-start gap-2 rounded-lg border px-3 py-2 text-xs ${
            message.type === "ok"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
              : "border-rose-500/30 bg-rose-500/10 text-rose-300"
          }`}
        >
          {message.type === "ok" ? (
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
          ) : (
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          )}
          <span>{message.text}</span>
        </div>
      )}
    </div>
  );
}
