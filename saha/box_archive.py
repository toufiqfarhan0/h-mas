"""Box Sprites gateway client for Saha (write-only care vault + read-only Inbox intake).

Uses the Fly.io Sprites Box OAuth connector (`http://sprite.internal/v1/gateway/box/<id>`).
Zero Box tokens live inside any Sprite. Fly.io's Box gateway enforces non-destructive
permissions (list, info, search, download, upload, folder create; delete/move/rename/copy
are blocked at the gateway level), so even a compromised Sprite cannot erase family records.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)
MAX_BOX_JSON_BYTES = 2_000_000
MAX_BOX_FILE_BYTES = 10 * 1024 * 1024
MAX_UPLOAD_RETRIES = 5
TRANSIENT_HTTP = frozenset({502, 503, 504})
ALLOWED_INBOX_EXTS = frozenset({".pdf", ".txt", ".md", ".csv", ".json"})
SAFE_BOX_ID_RE = re.compile(r"^[0-9]{1,32}$")
SAFE_CONTENT_TYPE_RE = re.compile(r"^[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+$")


def _validate_box_id(value: str, *, allow_root: bool = False) -> str:
    raw = str(value or "").strip()
    if allow_root and raw == "0":
        return "0"
    if not SAFE_BOX_ID_RE.fullmatch(raw) or (not allow_root and raw == "0"):
        raise ValueError("Invalid Box id.")
    return raw


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _safe_filename(name: str) -> str:
    base = re.split(r"[/\\]", name or "archive.json")[-1]
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base).strip("._")
    return cleaned[:120] or "archive.json"


def _rename_with_suffix(filename: str) -> str:
    stem, dot, ext = filename.rpartition(".")
    suffix = uuid.uuid4().hex[:6]
    return f"{stem or filename}-{suffix}{dot}{ext if stem else ''}"


class BoxArchive:
    def __init__(self, gateway_base: str = "", root_folder: str = "SahaCareLog") -> None:
        self.base = gateway_base.rstrip("/")
        self.root_folder = root_folder or "SahaCareLog"
        self._folder_cache: dict[tuple[str, str], str] = {}
        self._lock = threading.Lock()

    @property
    def is_configured(self) -> bool:
        return bool(self.base)

    def _request_json(
        self,
        method: str,
        path: str,
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: int = 30,
    ) -> dict[str, Any]:
        attempts = 2 if method.upper() == "GET" else 1
        for attempt in range(attempts):
            req = urllib.request.Request(f"{self.base}{path}", data=data, headers=headers or {}, method=method)
            try:
                with _OPENER.open(req, timeout=timeout) as resp:
                    raw = resp.read(MAX_BOX_JSON_BYTES + 1)
                    if len(raw) > MAX_BOX_JSON_BYTES:
                        raise RuntimeError("Box JSON response exceeded limit.")
                    return json.loads(raw.decode("utf-8")) if raw else {}
            except urllib.error.HTTPError as exc:
                if exc.code in TRANSIENT_HTTP and attempt + 1 < attempts:
                    _ = exc.read(4096)
                    time.sleep(0.5)
                    continue
                raise
        raise RuntimeError("Box request failed.")

    def _request_bytes(self, path: str, timeout: int = 60) -> bytes:
        for attempt in range(2):
            req = urllib.request.Request(f"{self.base}{path}", method="GET")
            try:
                with _OPENER.open(req, timeout=timeout) as resp:
                    raw = resp.read(MAX_BOX_FILE_BYTES + 1)
                    if len(raw) > MAX_BOX_FILE_BYTES:
                        raise RuntimeError("Box file exceeded 10 MiB safety limit.")
                    return raw
            except urllib.error.HTTPError as exc:
                if exc.code in TRANSIENT_HTTP and attempt == 0:
                    _ = exc.read(4096)
                    time.sleep(0.5)
                    continue
                raise
        raise RuntimeError("Box file download failed.")

    def ping(self) -> dict[str, Any]:
        if not self.base:
            return {"ok": False, "source": "unconfigured"}
        try:
            me = self._request_json("GET", "/2.0/users/me?fields=id,name,login", timeout=10)
            return {
                "ok": bool(me.get("id")),
                "account": me.get("name") or me.get("login") or "Box",
                "root_folder": self.root_folder,
                "source": "box_gateway",
            }
        except Exception as exc:  # noqa: BLE001
            logger.warning("Box ping failed: %s", exc)
            return {"ok": False, "source": "unreachable", "error": "unreachable"}

    def ensure_folder(self, name: str, parent_id: str = "0") -> str:
        safe_parent = _validate_box_id(parent_id, allow_root=True)
        key = (safe_parent, name)
        with self._lock:
            cached = self._folder_cache.get(key)
        if cached:
            return cached
        listing = self._request_json(
            "GET",
            f"/2.0/folders/{safe_parent}/items?fields=name,type&limit=1000",
        )
        for entry in listing.get("entries") or []:
            if entry.get("type") == "folder" and entry.get("name") == name:
                fid = _validate_box_id(str(entry.get("id") or ""))
                with self._lock:
                    self._folder_cache[key] = fid
                return fid
        body = json.dumps({"name": name, "parent": {"id": safe_parent}}).encode("utf-8")
        try:
            created = self._request_json(
                "POST",
                "/2.0/folders",
                data=body,
                headers={"Content-Type": "application/json"},
            )
            fid = _validate_box_id(str(created.get("id") or ""))
        except urllib.error.HTTPError as exc:
            err_body = exc.read(65536).decode("utf-8", errors="replace")
            if exc.code != 409:
                raise RuntimeError(f"Box folder create failed (HTTP {exc.code})") from exc
            try:
                fid = _validate_box_id(str(json.loads(err_body)["context_info"]["conflicts"][0]["id"]))
            except (KeyError, IndexError, ValueError, TypeError) as parse_exc:
                raise RuntimeError("Box folder conflict response malformed.") from parse_exc
        with self._lock:
            self._folder_cache[key] = fid
        return fid

    def ensure_layout(self) -> dict[str, str]:
        root_id = self.ensure_folder(self.root_folder, "0")
        return {
            "root": root_id,
            "inbox": self.ensure_folder("Inbox", root_id),
            "care_logs": self.ensure_folder("CareLogs", root_id),
            "safety_alerts": self.ensure_folder("SafetyAlerts", root_id),
            "reviewed": self.ensure_folder("Reviewed", root_id),
        }

    def list_inbox(self) -> list[dict[str, Any]]:
        if not self.base:
            return []
        layout = self.ensure_layout()
        inbox_id = _validate_box_id(layout["inbox"])
        listing = self._request_json(
            "GET",
            f"/2.0/folders/{inbox_id}/items?fields=name,type,size,sha1,modified_at&limit=100",
        )
        out: list[dict[str, Any]] = []
        for entry in listing.get("entries") or []:
            if entry.get("type") != "file":
                continue
            eid = str(entry.get("id") or "").strip()
            if not SAFE_BOX_ID_RE.fullmatch(eid):
                continue
            name = str(entry.get("name") or "")
            if Path(name).suffix.lower() not in ALLOWED_INBOX_EXTS:
                continue
            out.append(
                {
                    "id": eid,
                    "name": _safe_filename(name),
                    "size": int(entry.get("size") or 0),
                    "sha1": str(entry.get("sha1") or ""),
                    "modified_at": str(entry.get("modified_at") or ""),
                }
            )
        return out

    def download_file(self, file_id: str, expected_parent_id: str | None = None) -> tuple[str, bytes]:
        if not self.base:
            raise RuntimeError("Box connector is not configured.")
        if not SAFE_BOX_ID_RE.fullmatch(file_id or ""):
            raise ValueError("Invalid Box file id.")
        info = self._request_json("GET", f"/2.0/files/{file_id}?fields=name,size,parent")
        if expected_parent_id is not None:
            actual_parent = str((info.get("parent") or {}).get("id") or "")
            if actual_parent != _validate_box_id(expected_parent_id):
                raise ValueError("Box file is outside the allowed SahaCareLog/Inbox folder.")
        size = int(info.get("size") or 0)
        if size > MAX_BOX_FILE_BYTES:
            raise ValueError("Box file exceeds 10 MiB safety limit.")
        filename = _safe_filename(str(info.get("name") or f"box-{file_id}.pdf"))
        if Path(filename).suffix.lower() not in ALLOWED_INBOX_EXTS:
            raise ValueError("Unsupported file type in Box Inbox.")
        data = self._request_bytes(f"/2.0/files/{file_id}/content")
        return filename, data

    def upload_bytes(
        self,
        folder_id: str,
        filename: str,
        raw: bytes,
        content_type: str = "application/octet-stream",
    ) -> dict[str, Any]:
        safe_folder = _validate_box_id(folder_id, allow_root=True)
        if not SAFE_CONTENT_TYPE_RE.fullmatch(content_type or ""):
            raise ValueError("Invalid content_type for Box upload.")
        safe_name = _safe_filename(filename)
        for attempt in range(MAX_UPLOAD_RETRIES):
            candidate = safe_name if attempt == 0 else _rename_with_suffix(safe_name)
            boundary = uuid.uuid4().hex
            attrs = json.dumps({"name": candidate, "parent": {"id": safe_folder}})
            body = (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="attributes"\r\n\r\n{attrs}\r\n'
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="file"; filename="{candidate}"\r\n'
                f"Content-Type: {content_type}\r\n\r\n"
            ).encode("utf-8") + raw + f"\r\n--{boundary}--\r\n".encode("utf-8")
            try:
                data = self._request_json(
                    "POST",
                    "/upload/files/content",
                    data=body,
                    headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                    timeout=45,
                )
                entries = data.get("entries") or []
                if not entries or not entries[0].get("id"):
                    raise RuntimeError("Box upload returned unexpected response without entry id.")
                return {
                    "archived": True,
                    "file_id": str(entries[0]["id"]),
                    "filename": candidate,
                    "bytes": len(raw),
                    "transport": "box_gateway",
                    "immutable_policy": "gateway_no_delete",
                }
            except urllib.error.HTTPError as exc:
                _ = exc.read(4096)
                if exc.code != 409:
                    raise RuntimeError(f"Box upload failed (HTTP {exc.code})") from exc
        raise RuntimeError(f"Box upload conflicted after {MAX_UPLOAD_RETRIES} attempts.")

    def archive_json(
        self,
        filename: str,
        payload: dict[str, Any],
        subfolder: str = "CareLogs",
        parent_folder_id: str | None = None,
    ) -> dict[str, Any]:
        if not self.base:
            return {"archived": False, "reason": "Box connector not yet connected."}
        folder_id = parent_folder_id
        folder_path = self.root_folder
        if not folder_id:
            layout = self.ensure_layout()
            key_map = {
                "CareLogs": ("care_logs", f"{self.root_folder}/CareLogs"),
                "SafetyAlerts": ("safety_alerts", f"{self.root_folder}/SafetyAlerts"),
                "Reviewed": ("reviewed", f"{self.root_folder}/Reviewed"),
                "Inbox": ("inbox", f"{self.root_folder}/Inbox"),
            }
            layout_key, folder_path = key_map.get(subfolder, ("care_logs", f"{self.root_folder}/CareLogs"))
            folder_id = layout[layout_key]
        raw = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
        res = self.upload_bytes(folder_id, filename, raw, content_type="application/json")
        res["folder"] = folder_path
        return res
