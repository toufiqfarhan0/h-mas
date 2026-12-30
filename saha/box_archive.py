"""Optional write-only Box archive adapter for monthly care logs and scam records.

Note: This adapter is a standalone stub ready to wire once Box OAuth is connected
via Fly.io Sprites connectors. It is not called automatically during turns yet.
"""
from __future__ import annotations

import json
import re
import urllib.request
import uuid
from typing import Any


def _safe_filename(name: str) -> str:
    base = re.split(r"[/\\]", name or "archive.json")[-1]
    cleaned = re.sub(r'[^A-Za-z0-9._-]', "_", base).strip("._")
    return cleaned[:120] or "archive.json"


class BoxArchive:
    def __init__(self, gateway_base: str = "", root_folder: str = "SahaCareLog") -> None:
        self.base = gateway_base.rstrip("/")
        self.root_folder = root_folder

    @property
    def is_configured(self) -> bool:
        return bool(self.base)

    def archive_json(self, filename: str, payload: dict[str, Any], parent_folder_id: str = "0") -> dict[str, Any]:
        if not self.base:
            return {"archived": False, "reason": "Box connector not yet connected."}
        safe_name = _safe_filename(filename)
        raw = json.dumps(payload, indent=2).encode("utf-8")
        boundary = uuid.uuid4().hex
        attrs = json.dumps({"name": safe_name, "parent": {"id": parent_folder_id or "0"}})
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="attributes"\r\n\r\n{attrs}\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{safe_name}"\r\n'
            f"Content-Type: application/json\r\n\r\n"
        ).encode("utf-8") + raw + f"\r\n--{boundary}--\r\n".encode("utf-8")
        req = urllib.request.Request(
            f"{self.base}/upload/files/content",
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=45) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        entries = data.get("entries") or []
        if not entries or not entries[0].get("id"):
            raise RuntimeError("Box upload returned unexpected response without entry id.")
        return {"archived": True, "file_id": entries[0]["id"], "filename": safe_name, "transport": "box_gateway"}
