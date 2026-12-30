"""Probe Pinecone index creation modes through the Fly.io Sprites gateway."""
from __future__ import annotations

import json
import urllib.error
import urllib.request

BASE = "http://sprite.internal/v1/gateway/pinecone/hN73IlKlGu418qtPr7nUXQ"
INDEX_NAME = "saha-memory"


def req(method: str, path: str, body: dict | None = None, version: str = "2025-10") -> tuple[int, str]:
    headers = {"x-pinecone-api-version": version}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    r = urllib.request.Request(f"{BASE}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


print("LIST (2025-10):", req("GET", "/indexes", version="2025-10"))
print("LIST (2026-10):", req("GET", "/indexes", version="2026-10"))

# Check if integrated-embedding vector index already exists or can be created
status, text = req("GET", f"/indexes/{INDEX_NAME}", version="2025-10")
print("GET INDEX:", status, text[:240])
if status == 404:
    # Try Documents API 2026-10 schema first, fall back to integrated embeddings 2025-04
    create_payload = {
        "name": INDEX_NAME,
        "cloud": "aws",
        "region": "us-east-1",
        "embed": {
            "model": "llama-text-embed-v2",
            "field_map": {"text": "text"},
        },
    }
    st2, tx2 = req("POST", "/indexes/create-for-model", create_payload, version="2025-04")
    print("CREATE (2025-04 create-for-model):", st2, tx2[:320])
