"""Box Sprites gateway client for immutable evidence vaulting."""
from __future__ import annotations

import hashlib
import io
import json
import re
import threading
import uuid
import zipfile
from pathlib import Path
from typing import Any

from .http_client import GatewayHTTPError, http_json

FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)
MAX_UPLOAD_RETRIES = 5


def _safe_header_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", Path(name).name)
    return cleaned[:120] or "evidence.zip"


def _write_deterministic_zip_entry(zf: zipfile.ZipFile, arcname: str, data: bytes) -> None:
    info = zipfile.ZipInfo(filename=arcname, date_time=FIXED_ZIP_TIME)
    info.compress_type = zipfile.ZIP_DEFLATED
    zf.writestr(info, data)


def build_evidence_zip(
    case: dict[str, Any],
    clip_files: list[tuple[str, Path]],
    audio_bytes: bytes | None = None,
    doc_bytes: bytes | None = None,
) -> tuple[bytes, str]:
    """Assemble a byte-deterministic ZIP evidence packet and return (bytes, sha256)."""
    manifest = {
        "schema": "promise-ledger.evidence/v1",
        "case_id": case["id"],
        "title": case["title"],
        "vendor": case["vendor"],
        "verdict": case["verdict"],
        "summary": case["summary"],
        "total_delta_cents": case["total_delta_cents"],
        "audio_filename": case["audio_filename"],
        "audio_sha256": case["audio_sha256"],
        "doc_filename": case["doc_filename"],
        "doc_sha256": case["doc_sha256"],
        "findings": case["findings"],
        "alarms": case["alarms"],
        "counterparty": case["counterparty"],
        "created_at": case["created_at"],
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        _write_deterministic_zip_entry(zf, "ledger.json", json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8"))
        if audio_bytes is not None:
            _write_deterministic_zip_entry(zf, f"original/{_safe_header_filename(case['audio_filename'])}", audio_bytes)
        if doc_bytes is not None:
            _write_deterministic_zip_entry(zf, f"original/{_safe_header_filename(case['doc_filename'])}", doc_bytes)
        for name, clip_path in clip_files:
            if clip_path.exists():
                _write_deterministic_zip_entry(zf, f"clips/{_safe_header_filename(name)}", clip_path.read_bytes())
    raw = buf.getvalue()
    return raw, hashlib.sha256(raw).hexdigest()


class BoxConnector:
    def __init__(self, gateway_base: str = "", root_folder: str = "PromiseLedger", local_vault_dir: Path | None = None) -> None:
        self.base = gateway_base.rstrip("/")
        self.root_folder = root_folder
        self.local_vault_dir = local_vault_dir
        self._folder_cache: dict[tuple[str, str], str] = {}
        self._cache_lock = threading.Lock()

    @property
    def is_live(self) -> bool:
        return bool(self.base)

    def _ensure_folder(self, name: str, parent_id: str = "0") -> str:
        key = (parent_id, name)
        with self._cache_lock:
            cached = self._folder_cache.get(key)
        if cached:
            return cached
        listing = http_json("GET", f"{self.base}/2.0/folders/{parent_id}/items?fields=name,type&limit=1000")
        for entry in listing.get("entries") or []:
            if entry.get("type") == "folder" and entry.get("name") == name:
                with self._cache_lock:
                    self._folder_cache[key] = entry["id"]
                return entry["id"]
        try:
            created = http_json("POST", f"{self.base}/2.0/folders", payload={"name": name, "parent": {"id": parent_id}})
            fid = str(created["id"])
        except GatewayHTTPError as exc:
            if exc.status != 409:
                raise
            try:
                fid = str(json.loads(exc.body)["context_info"]["conflicts"][0]["id"])
            except (KeyError, IndexError, ValueError, TypeError) as parse_exc:
                raise RuntimeError(f"Box folder conflict response malformed: {exc.body[:160]}") from parse_exc
        with self._cache_lock:
            self._folder_cache[key] = fid
        return fid

    def _upload_file(self, folder_id: str, filename: str, data: bytes) -> tuple[str, str]:
        safe_name = _safe_header_filename(filename)
        for attempt in range(MAX_UPLOAD_RETRIES):
            candidate = safe_name if attempt == 0 else self._rename_with_suffix(safe_name)
            boundary = uuid.uuid4().hex
            attrs = json.dumps({"name": candidate, "parent": {"id": folder_id}})
            body = (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="attributes"\r\n\r\n'
                f"{attrs}\r\n"
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="file"; filename="{candidate}"\r\n'
                f"Content-Type: application/octet-stream\r\n\r\n"
            ).encode("utf-8") + data + f"\r\n--{boundary}--\r\n".encode("utf-8")
            try:
                resp = http_json(
                    "POST",
                    f"{self.base}/upload/files/content",
                    payload=body,
                    headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                    timeout=120,
                )
                return str(resp["entries"][0]["id"]), candidate
            except GatewayHTTPError as exc:
                if exc.status != 409:
                    raise
        raise RuntimeError(f"Box upload conflicted after {MAX_UPLOAD_RETRIES} attempts.")

    @staticmethod
    def _rename_with_suffix(filename: str) -> str:
        stem, dot, ext = filename.rpartition(".")
        suffix = uuid.uuid4().hex[:6]
        return f"{stem or filename}-{suffix}{dot}{ext if stem else ''}"

    def vault_packet(self, case_id: str, packet_name: str, packet_bytes: bytes, packet_sha256: str) -> dict[str, Any]:
        """Store an immutable evidence bundle in Box (or local write-only vault)."""
        safe_case = re.sub(r"[^a-zA-Z0-9_-]", "-", case_id)[:64] or "case"
        safe_packet = _safe_header_filename(packet_name)

        if self.base:
            root_id = self._ensure_folder(self.root_folder, "0")
            cases_id = self._ensure_folder("Evidence", root_id)
            case_folder_id = self._ensure_folder(safe_case, cases_id)
            file_id, stored_name = self._upload_file(case_folder_id, safe_packet, packet_bytes)
            return {
                "vaulted": True,
                "transport": "box_gateway",
                "folder": f"{self.root_folder}/Evidence/{safe_case}",
                "file_name": stored_name,
                "file_id": file_id,
                "sha256": packet_sha256,
                "bytes": len(packet_bytes),
                "immutable_policy": "write_only_no_delete",
            }

        if self.local_vault_dir is None:
            raise RuntimeError("Local vault directory is required when Box gateway is unconfigured.")
        base_dir = self.local_vault_dir.resolve()
        dest = (base_dir / safe_case).resolve()
        if base_dir not in dest.parents:
            raise ValueError("Invalid vault case directory.")
        dest.mkdir(parents=True, exist_ok=True)
        stored_name = safe_packet
        packet_path = dest / stored_name
        if packet_path.exists():
            stored_name = self._rename_with_suffix(safe_packet)
            packet_path = dest / stored_name
        with packet_path.open("xb") as fh:
            fh.write(packet_bytes)
        return {
            "vaulted": True,
            "transport": "local_vault",
            "folder": f"data/packets/{safe_case}",
            "file_name": stored_name,
            "file_id": f"local-{packet_sha256[:12]}",
            "sha256": packet_sha256,
            "bytes": len(packet_bytes),
            "immutable_policy": "write_only_no_delete",
        }
