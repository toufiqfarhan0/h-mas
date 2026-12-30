"""Pinecone Sprites gateway client for cross-case contradiction memory."""
from __future__ import annotations

import json
import re
import urllib.parse
from typing import Any

from .http_client import GatewayHTTPError, http_json

API_HEADERS = {"X-Pinecone-API-Version": "2025-04"}
TOKEN_RE = re.compile(r"[a-z0-9]{3,}")


class PineconeConnector:
    def __init__(
        self,
        gateway_base: str = "",
        index_name: str = "promise-ledger-claims",
        namespace: str = "verified-cases",
    ) -> None:
        self.base = gateway_base.rstrip("/")
        self.index_name = index_name
        self.namespace = namespace

    @property
    def is_live(self) -> bool:
        return bool(self.base)

    def _ns_url(self) -> str:
        idx = urllib.parse.quote(self.index_name, safe="")
        ns = urllib.parse.quote(self.namespace, safe="")
        return f"{self.base}/indexes/{idx}/records/namespaces/{ns}"

    def ensure_index(self) -> None:
        if not self.base:
            return
        idx = urllib.parse.quote(self.index_name, safe="")
        try:
            http_json("GET", f"{self.base}/indexes/{idx}", headers=API_HEADERS)
        except GatewayHTTPError as exc:
            if exc.status != 404:
                raise
            http_json(
                "POST",
                f"{self.base}/indexes/create-for-model",
                payload={
                    "name": self.index_name,
                    "cloud": "aws",
                    "region": "us-east-1",
                    "embed": {"model": "llama-text-embed-v2", "field_map": {"text": "text"}},
                },
                headers=API_HEADERS,
            )

    def upsert_case_record(
        self,
        record_id: str,
        title: str,
        text: str,
        vendor: str,
        verdict: str,
        delta_cents: int,
        created_at: str,
    ) -> dict[str, Any]:
        if not self.base:
            return {"indexed": True, "source": "local_index", "id": record_id}
        line = json.dumps(
            {
                "_id": record_id,
                "title": title[:120],
                "text": text[:2000],
                "vendor": vendor[:120],
                "verdict": verdict,
                "delta_cents": int(delta_cents),
                "created_at": created_at,
            }
        ).encode("utf-8")
        http_json(
            "POST",
            f"{self._ns_url()}/upsert",
            payload=line,
            headers={**API_HEADERS, "Content-Type": "application/x-ndjson"},
        )
        return {"indexed": True, "source": "pinecone_gateway", "id": record_id}

    def search_similar(
        self,
        query: str,
        vendor: str = "",
        exclude_id: str = "",
        top_k: int = 3,
        min_score: float = 0.72,
    ) -> list[dict[str, Any]]:
        if not self.base or not query.strip():
            return []
        body: dict[str, Any] = {
            "query": {"inputs": {"text": query[:1200]}, "top_k": top_k + 1},
            "fields": ["title", "text", "vendor", "verdict", "delta_cents", "created_at"],
        }
        if vendor:
            body["query"]["filter"] = {"vendor": {"$eq": vendor}}
        resp = http_json("POST", f"{self._ns_url()}/search", payload=body, headers=API_HEADERS)
        hits = resp.get("result", {}).get("hits") or []
        results: list[dict[str, Any]] = []
        for hit in hits:
            if hit.get("_id") == exclude_id:
                continue
            score = round(float(hit.get("_score", 0.0)), 3)
            if score < min_score:
                continue
            fields = hit.get("fields") or {}
            results.append(
                {
                    "case_id": hit["_id"],
                    "title": fields.get("title") or hit["_id"],
                    "score": score,
                    "vendor": fields.get("vendor", ""),
                    "verdict": fields.get("verdict", ""),
                    "text": fields.get("text", ""),
                    "source": "pinecone_gateway",
                }
            )
            if len(results) >= top_k:
                break
        return results


def search_local_cases(
    cases: list[dict[str, Any]],
    vendor: str,
    query_text: str,
    exclude_id: str,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Deterministic lexical lookup over verified (non-quarantined) cases."""
    q_tokens = set(TOKEN_RE.findall(f"{vendor} {query_text}".lower()))
    if not q_tokens:
        return []
    scored: list[dict[str, Any]] = []
    for item in cases:
        if item["id"] == exclude_id or item.get("verdict") == "QUARANTINE":
            continue
        haystack = f"{item['vendor']} {item['category']} {item['title']} {item['summary']}".lower()
        c_tokens = set(TOKEN_RE.findall(haystack))
        if not c_tokens:
            continue
        overlap = len(q_tokens & c_tokens) / max(1, len(q_tokens | c_tokens))
        vendor_boost = 0.45 if vendor and item["vendor"].strip().lower() == vendor.strip().lower() else 0.0
        score = round(min(0.99, overlap + vendor_boost), 3)
        if score >= 0.28:
            scored.append(
                {
                    "case_id": item["id"],
                    "title": item["title"],
                    "vendor": item["vendor"],
                    "verdict": item["verdict"],
                    "score": score,
                    "text": item["summary"],
                    "source": "local_index",
                }
            )
    scored.sort(key=lambda r: r["score"], reverse=True)
    return scored[:limit]
