"""Pinecone integrated-embedding memory engine for Saha.

Uses the real Pinecone index (`saha-memory`, `llama-text-embed-v2`) through
the Fly.io Sprites connector gateway (`http://sprite.internal/v1/gateway/pinecone/...`).
Zero API keys live inside the Sprite. When running locally off-Sprite where
`sprite.internal` is unreachable, falls back transparently to lexical search
over SQLite records and labels results `local_index`.
"""
from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

logger = logging.getLogger(__name__)
API_HEADERS = {"x-pinecone-api-version": "2025-04"}
TRANSIENT_HTTP = frozenset({502, 503, 504})
TOKEN_RE = re.compile(r"[a-z0-9]{2,}")
MAX_PINECONE_RESPONSE_BYTES = 2_000_000


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)
STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
        "have", "has", "had", "what", "when", "where", "who", "how", "why", "did",
        "does", "can", "will", "should", "would", "could", "about", "into", "your",
        "mom", "her", "his", "she", "him", "you", "my", "our", "me", "is", "it",
        "in", "on", "at", "to", "of", "by", "or", "an", "as", "be",
    }
)


class MemoryClient:
    def __init__(self, gateway_base: str = "", index_name: str = "saha-memory", namespace: str = "mom") -> None:
        self.base = gateway_base.rstrip("/")
        self.index_name = index_name
        self.namespace = namespace

    @property
    def is_configured(self) -> bool:
        return bool(self.base)

    def _ns_url(self) -> str:
        idx = urllib.parse.quote(self.index_name, safe="")
        ns = urllib.parse.quote(self.namespace, safe="")
        return f"{self.base}/indexes/{idx}/records/namespaces/{ns}"

    def _request(self, method: str, url: str, data: bytes | None = None, headers: dict[str, str] | None = None, timeout: int = 20) -> Any:
        hdrs = {**API_HEADERS, **(headers or {})}
        for attempt in range(2):
            req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
            try:
                with _OPENER.open(req, timeout=timeout) as resp:
                    raw = resp.read(MAX_PINECONE_RESPONSE_BYTES + 1)
                    if len(raw) > MAX_PINECONE_RESPONSE_BYTES:
                        raise RuntimeError("Pinecone response exceeded limit.")
                    return json.loads(raw.decode("utf-8")) if raw else {}
            except urllib.error.HTTPError as exc:
                if exc.code in TRANSIENT_HTTP and attempt == 0:
                    _ = exc.read(4096)
                    time.sleep(0.5)
                    continue
                raise

    def upsert(self, memory_id: str, kind: str, title: str, text: str, tags: str = "") -> str:
        if not self.base:
            return "local_index"
        payload = json.dumps(
            {
                "_id": memory_id,
                "kind": kind[:40],
                "title": title[:140],
                "text": text[:1800],
                "tags": tags[:240],
            }
        ).encode("utf-8")
        try:
            self._request(
                "POST",
                f"{self._ns_url()}/upsert",
                data=payload,
                headers={"Content-Type": "application/x-ndjson"},
            )
            return "pinecone_gateway"
        except Exception as exc:  # noqa: BLE001
            logger.warning("Pinecone upsert failed for %s: %s", memory_id, exc)
            return "local_index"

    def upsert_many(self, records: list[dict[str, str]]) -> tuple[int, str]:
        if not self.base or not records:
            return 0, "local_index"
        ndjson = "\n".join(
            json.dumps(
                {
                    "_id": r["id"],
                    "kind": r.get("kind", "note")[:40],
                    "title": r.get("title", "")[:140],
                    "text": r.get("text", "")[:1800],
                    "tags": r.get("tags", "")[:240],
                }
            )
            for r in records
        ).encode("utf-8")
        try:
            self._request(
                "POST",
                f"{self._ns_url()}/upsert",
                data=ndjson,
                headers={"Content-Type": "application/x-ndjson"},
            )
            return len(records), "pinecone_gateway"
        except Exception as exc:  # noqa: BLE001
            logger.warning("Pinecone batch upsert failed: %s", exc)
            return 0, "local_index"

    def delete(self, memory_id: str) -> str:
        """Delete a record from Pinecone via the Sprites gateway `/vectors/delete` endpoint."""
        if not self.base or not memory_id:
            return "local_index"
        idx = urllib.parse.quote(self.index_name, safe="")
        payload = json.dumps({"ids": [memory_id], "namespace": self.namespace}).encode("utf-8")
        try:
            self._request(
                "POST",
                f"{self.base}/indexes/{idx}/vectors/delete",
                data=payload,
                headers={"Content-Type": "application/json"},
            )
            return "pinecone_gateway"
        except Exception as exc:  # noqa: BLE001
            logger.warning("Pinecone delete failed for %s: %s", memory_id, exc)
            return "local_index"

    def search(
        self,
        query: str,
        local_memories: list[dict[str, Any]],
        top_k: int = 4,
    ) -> tuple[list[dict[str, Any]], str]:
        if not query.strip():
            return [], "empty"
        if self.base:
            try:
                body = json.dumps(
                    {
                        "query": {"inputs": {"text": query[:800]}, "top_k": top_k},
                        "fields": ["kind", "title", "text", "tags"],
                    }
                ).encode("utf-8")
                resp = self._request(
                    "POST",
                    f"{self._ns_url()}/search",
                    data=body,
                    headers={"Content-Type": "application/json"},
                )
                hits = resp.get("result", {}).get("hits") or []
                out = [
                    {
                        "id": h["_id"],
                        "score": round(float(h.get("_score", 0.0)), 3),
                        "kind": (h.get("fields") or {}).get("kind", "memory"),
                        "title": (h.get("fields") or {}).get("title", h["_id"]),
                        "text": (h.get("fields") or {}).get("text", ""),
                        "source": "pinecone_gateway",
                    }
                    for h in hits
                ]
                return out, "pinecone_gateway"
            except Exception as exc:  # noqa: BLE001
                logger.warning("Pinecone search failed, falling back to local index: %s", exc)
        return search_local(query, local_memories, top_k=top_k), "local_index"

    def ping(self) -> dict[str, Any]:
        if not self.base:
            return {"ok": False, "source": "local_index"}
        try:
            idx = urllib.parse.quote(self.index_name, safe="")
            data = self._request("GET", f"{self.base}/indexes/{idx}", timeout=10)
            status = data.get("status") or {}
            return {
                "ok": bool(status.get("ready", False)),
                "state": status.get("state", "Unknown"),
                "source": "pinecone_gateway",
            }
        except Exception as exc:  # noqa: BLE001
            logger.warning("Pinecone ping failed: %s", exc)
            return {"ok": False, "source": "unreachable", "error": "unreachable"}


def search_local(query: str, memories: list[dict[str, Any]], top_k: int = 4) -> list[dict[str, Any]]:
    raw_tokens = set(TOKEN_RE.findall(query.lower()))
    q_tokens = raw_tokens - STOPWORDS or raw_tokens
    if not q_tokens:
        return []
    scored = []
    for m in memories:
        hay = f"{m.get('kind', '')} {m.get('title', '')} {m.get('text', '')} {m.get('tags', '')}".lower()
        m_tokens = set(TOKEN_RE.findall(hay))
        if not m_tokens:
            continue
        inter = len(q_tokens & m_tokens)
        if inter == 0:
            continue
        score = round(inter / max(1, len(q_tokens)), 3)
        scored.append(
            {
                "id": m["id"],
                "score": min(0.99, score),
                "kind": m.get("kind", "memory"),
                "title": m.get("title", ""),
                "text": m.get("text", ""),
                "source": "local_index",
            }
        )
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:top_k]
