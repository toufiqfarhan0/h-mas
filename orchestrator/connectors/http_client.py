"""Minimal stdlib HTTP client for Sprites connector gateway and sandbox calls."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any


class GatewayHTTPError(RuntimeError):
    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"HTTP {status}: {body[:240]}")
        self.status = status
        self.body = body


def http_json(
    method: str,
    url: str,
    payload: dict[str, Any] | bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 45,
) -> Any:
    hdrs = dict(headers or {})
    data: bytes | None = None
    if isinstance(payload, bytes):
        data = payload
    elif payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")

    req = urllib.request.Request(url, data=data, headers=hdrs, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            if not raw:
                return {}
            return json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise GatewayHTTPError(exc.code, body) from exc


def http_bytes(
    method: str,
    url: str,
    payload: dict[str, Any] | bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 60,
) -> bytes:
    hdrs = dict(headers or {})
    data: bytes | None = None
    if isinstance(payload, bytes):
        data = payload
    elif payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")

    req = urllib.request.Request(url, data=data, headers=hdrs, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise GatewayHTTPError(exc.code, body) from exc
