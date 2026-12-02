from __future__ import annotations

import hashlib
import logging
import re
from typing import Any

import numpy as np

from app.config import settings

logger = logging.getLogger(__name__)

EMBEDDING_DIM = 384


def _local_semantic_embedding(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """Fast, deterministic 384-d L2-normalized semantic vector using word + char n-gram projection.
    Captures both exact terms and fuzzy/OCR-noisy subword similarity with zero external model downloads.
    """
    vec = np.zeros(dim, dtype=np.float32)
    cleaned = re.sub(r"[^a-z0-9\s\.\-]", " ", text.lower())
    tokens = [t for t in cleaned.split() if len(t) >= 2]
    if not tokens:
        return vec.tolist()

    features: list[tuple[str, float]] = []
    for tok in tokens[:2000]:
        features.append((f"w:{tok}", 2.0))
        # Character 3-grams and 4-grams give strong resilience to OCR typos & morphology
        padded = f"<{tok}>"
        for n in (3, 4):
            if len(padded) >= n:
                for i in range(len(padded) - n + 1):
                    features.append((f"c{n}:{padded[i:i+n]}", 0.6))

    # Word bigrams for phrase semantics (e.g. "cloud hosting", "office supplies")
    for i in range(min(len(tokens) - 1, 500)):
        features.append((f"b:{tokens[i]}_{tokens[i+1]}", 1.5))

    for feat, weight in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        h = int.from_bytes(digest[:4], "little")
        sign = 1.0 if (digest[4] & 1) else -1.0
        idx = h % dim
        vec[idx] += sign * weight

    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return [round(float(x), 6) for x in vec]


async def compute_embedding(text: str) -> list[float]:
    """Compute dense embedding via Gemini/OpenAI when configured, else local 384-d semantic projection."""
    snippet = text.strip()[:8000]
    if not snippet:
        return [0.0] * EMBEDDING_DIM

    if settings.llm_provider.lower() in ("auto", "gemini") and settings.gemini_api_key:
        try:
            from google import genai

            client = genai.Client(api_key=settings.gemini_api_key)
            res = client.models.embed_content(
                model="text-embedding-004",
                contents=snippet,
            )
            if res.embeddings and res.embeddings[0].values:
                return [float(x) for x in res.embeddings[0].values]
        except Exception as exc:
            logger.debug("Gemini embedding fallback to local: %s", exc)

    return _local_semantic_embedding(snippet)


def cosine_similarity(vec_a: list[float] | None, vec_b: list[float] | None) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    a = np.asarray(vec_a, dtype=np.float32)
    b = np.asarray(vec_b, dtype=np.float32)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)


def build_snippet(text: str, query: str, max_len: int = 220) -> str:
    if not text:
        return ""
    compact = re.sub(r"\s+", " ", text).strip()
    if not query:
        return compact[:max_len] + ("..." if len(compact) > max_len else "")
    terms = [re.escape(t) for t in query.split() if len(t) >= 2]
    if terms:
        m = re.search("|".join(terms), compact, flags=re.IGNORECASE)
        if m:
            start = max(0, m.start() - 70)
            end = min(len(compact), start + max_len)
            prefix = "..." if start > 0 else ""
            suffix = "..." if end < len(compact) else ""
            return f"{prefix}{compact[start:end]}{suffix}"
    return compact[:max_len] + ("..." if len(compact) > max_len else "")


def keyword_score(doc: dict[str, Any], extractions: list[dict[str, Any]], query: str) -> float:
    if not query.strip():
        return 1.0
    terms = [t.lower() for t in re.split(r"\s+", query.strip()) if t]
    if not terms:
        return 1.0

    haystack_parts = [
        doc.get("filename", ""),
        doc.get("extracted_text", ""),
    ]
    for ext in extractions:
        haystack_parts.extend(
            [
                str(ext.get("invoice_number") or ""),
                str(ext.get("supplier_name") or ""),
                str(ext.get("customer_name") or ""),
                str(ext.get("currency") or ""),
                str(ext.get("invoice_date") or ""),
            ]
        )
        for li in ext.get("line_items", []):
            haystack_parts.append(str(li.get("description") or ""))

    haystack = " ".join(haystack_parts).lower()
    matched = sum(1 for t in terms if t in haystack)
    if matched == 0:
        return 0.0
    # Boost exact invoice number or supplier matches
    boost = 0.0
    q_low = query.strip().lower()
    for ext in extractions:
        if (ext.get("invoice_number") or "").lower() == q_low:
            boost += 1.0
        elif q_low in (ext.get("supplier_name") or "").lower():
            boost += 0.5
    return round((matched / len(terms)) + boost, 4)
