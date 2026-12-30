"""Core orchestration pipeline for Promise Ledger."""
from __future__ import annotations

import json
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

from .connectors.box import BoxConnector, build_evidence_zip
from .connectors.deepgram import DeepgramConnector
from .connectors.pinecone import PineconeConnector, search_local_cases
from .connectors.workos import WorkOSAuthSeam
from .sandbox_client import SandboxClient
from .settings import Settings
from .storage import Storage, utc_iso
from .verifier import extract_rule_proposals, sha256_bytes, verify_claims


def _safe_slug(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", raw.strip().lower()).strip("-")
    return cleaned[:48] or f"case-{uuid.uuid4().hex[:8]}"


class PromisePipeline:
    def __init__(self, settings: Settings, storage: Storage) -> None:
        self.settings = settings
        self.storage = storage
        self.sandbox = SandboxClient(settings)
        self.deepgram = DeepgramConnector(settings.deepgram_url)
        self.pinecone = PineconeConnector(
            settings.pinecone_url,
            index_name=settings.pinecone_index,
            namespace=settings.pinecone_namespace,
        )
        self.box = BoxConnector(
            settings.box_url,
            root_folder=settings.box_root,
            local_vault_dir=settings.packets_dir,
        )
        self.workos = WorkOSAuthSeam(
            api_key=settings.workos_api_key,
            client_id=settings.workos_client_id,
            redirect_uri=settings.workos_redirect_uri,
        )

    def ensure_seeded(self) -> int:
        """Populate realistic local sample cases once from samples/manifest.json."""
        manifest_path = self.settings.samples_dir / "manifest.json"
        if not manifest_path.exists():
            return 0
        existing = self.storage.list_case_ids()
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        ordered = sorted(manifest, key=lambda x: (0 if x["id"] == "case-heater-02" else 1, x["id"]))
        seeded = 0
        for item in ordered:
            if item["id"] in existing:
                continue
            audio_path = self.settings.samples_dir / item["audio_filename"]
            doc_path = self.settings.samples_dir / item["doc_filename"]
            if not audio_path.exists() or not doc_path.exists():
                continue
            self.process_case(
                case_id=item["id"],
                title=item["title"],
                vendor=item["vendor"],
                category=item["category"],
                audio_path=audio_path,
                doc_path=doc_path,
                preset_utterances=item.get("utterances"),
                audio_duration_sec=float(item.get("audio_duration_sec", 0.0)),
                is_sample=True,
                auto_vault=item["id"] != "case-hostile-03",
            )
            seeded += 1
        return seeded

    def process_case(
        self,
        *,
        title: str,
        vendor: str,
        category: str,
        audio_path: Path | None,
        doc_path: Path,
        case_id: str | None = None,
        preset_utterances: list[dict[str, Any]] | None = None,
        audio_duration_sec: float = 0.0,
        is_sample: bool = False,
        auto_vault: bool = True,
    ) -> dict[str, Any]:
        cid = _safe_slug(case_id or f"{vendor}-{uuid.uuid4().hex[:6]}")
        t_start = time.monotonic()

        audio_bytes = audio_path.read_bytes() if (audio_path and audio_path.exists()) else b""
        doc_bytes = doc_path.read_bytes()
        audio_sha = sha256_bytes(audio_bytes) if audio_bytes else "none"
        doc_sha = sha256_bytes(doc_bytes)

        # Step 1: Sandbox health check — FAIL CLOSED if dirty or unhealthy
        t0 = time.monotonic()
        health = self.sandbox.health()
        is_clean = bool(health.get("ok")) and not bool(health.get("dirty"))
        self.storage.add_event(
            "sandbox_check",
            "sandbox",
            "ok" if is_clean else "blocked",
            round((time.monotonic() - t0) * 1000),
            f"Baseline {health.get('baseline')} clean={is_clean}; egress={health.get('egress_policy')}",
            case_id=cid,
        )
        if not is_clean:
            raise RuntimeError("Sandbox reported dirty or unhealthy baseline; refusing untrusted input.")

        # Step 2: Isolated document extraction
        t0 = time.monotonic()
        extracted = self.sandbox.extract(doc_path)
        doc_text = extracted["text"]
        active_flags = list(extracted.get("active_flags") or [])
        canary_touched = bool(extracted.get("canary", {}).get("touched"))
        alarms: dict[str, Any] = {
            "level": "RED" if (active_flags or canary_touched) else "GREEN",
            "active_pdf_flags": active_flags,
            "injection_phrases": [],
            "canary_touched": canary_touched,
            "truncated": bool(extracted.get("truncated")),
        }
        self.storage.add_event(
            "document_extract",
            "sandbox",
            "quarantine" if (active_flags or canary_touched) else "ok",
            round((time.monotonic() - t0) * 1000),
            f"Extracted {len(doc_text)} chars via {extracted.get('method')}; flags={active_flags or 'none'}; canary={canary_touched}",
            case_id=cid,
        )

        # Step 3: Deepgram prerecorded transcription (or provided sample/manual utterances)
        t0 = time.monotonic()
        if preset_utterances is not None:
            utterances = preset_utterances
            dg_source = "fixture_transcript" if is_sample else "manual_transcript"
            dg_detail = f"Loaded {len(utterances)} diarized speaker segments"
        elif self.deepgram.is_live and audio_bytes:
            ext = audio_path.suffix.lower() if audio_path else ".wav"
            mime = "audio/mpeg" if ext == ".mp3" else "audio/wav"
            utterances = self.deepgram.transcribe_prerecorded(audio_bytes, content_type=mime)
            dg_source = "deepgram_gateway"
            dg_detail = f"Nova-3 diarized {len(utterances)} speaker segments"
        else:
            raise RuntimeError("Deepgram gateway URL is not configured. Provide a transcript or attach Deepgram.")

        if not audio_duration_sec and audio_path and audio_path.exists():
            from sandbox.slice_audio import probe_duration_seconds
            audio_duration_sec = probe_duration_seconds(audio_path)
        if not audio_duration_sec and utterances:
            audio_duration_sec = max(float(u.get("end", 0.0)) for u in utterances)

        self.storage.add_event(
            "transcribe",
            dg_source,
            "ok",
            round((time.monotonic() - t0) * 1000),
            dg_detail,
            case_id=cid,
        )

        # Step 4: Deterministic claim proposal extraction (no LLM required)
        t0 = time.monotonic()
        proposals = extract_rule_proposals(utterances, doc_text)
        self.storage.add_event(
            "claim_proposal",
            "rule_extractor",
            "ok",
            round((time.monotonic() - t0) * 1000),
            f"Proposed {len(proposals)} paired spoken-vs-written claims",
            case_id=cid,
        )

        # Step 5: Deterministic verification
        t0 = time.monotonic()
        verified = verify_claims(
            proposals,
            doc_text,
            alarms,
            utterances=utterances,
            clip_url_builder=(lambda fid: f"/api/cases/{cid}/clips/{fid}.wav") if audio_bytes else None,
        )
        self.storage.add_event(
            "verify_rules",
            "verifier.py",
            "quarantine" if verified["verdict"] == "QUARANTINE" else "ok",
            round((time.monotonic() - t0) * 1000),
            f"Verdict={verified['verdict']}; findings={len(verified['findings'])}; delta_cents={verified['total_delta_cents']}",
            case_id=cid,
        )

        # Step 6: Slice bounded WAV proof clips when audio is attached
        t0 = time.monotonic()
        clip_files: list[tuple[str, Path]] = []
        clip_errors = 0
        clip_dir = self.settings.clips_dir / cid
        if clip_dir.exists():
            shutil.rmtree(clip_dir, ignore_errors=True)
        if audio_bytes and audio_path is not None:
            clip_dir.mkdir(parents=True, exist_ok=True)
            for finding in verified["findings"]:
                start = max(0.0, float(finding["start_sec"]) - 0.15)
                if audio_duration_sec > 0 and start >= audio_duration_sec - 0.3:
                    finding["clip_url"] = None
                    finding["clip_error"] = "Timestamp outside audio duration."
                    clip_errors += 1
                    continue
                end = min(start + self.settings.max_clip_seconds, float(finding["end_sec"]) + 0.15)
                if audio_duration_sec > 0:
                    end = min(end, audio_duration_sec)
                if end <= start + 0.25:
                    finding["clip_url"] = None
                    finding["clip_error"] = "Audio clip window too short."
                    clip_errors += 1
                    continue
                clip_name = f"{finding['id']}.wav"
                clip_path = clip_dir / clip_name
                try:
                    sliced = self.sandbox.slice_audio(audio_path, clip_path, start, end)
                    finding["clip_duration_sec"] = sliced["duration_sec"]
                    finding["clip_bytes"] = sliced["bytes_written"]
                    clip_files.append((clip_name, clip_path))
                except Exception as exc:  # noqa: BLE001
                    finding["clip_url"] = None
                    finding["clip_error"] = str(exc)[:140]
                    clip_errors += 1
        slice_status = "ok" if clip_errors == 0 else "warning"
        slice_detail = (
            f"Sliced {len(clip_files)} bounded WAV proof clips"
            if audio_bytes
            else "No audio file attached (transcript-only analysis)"
        )
        if clip_errors:
            slice_detail += f" ({clip_errors} skipped)"
        self.storage.add_event("slice_audio", "sandbox_ffmpeg", slice_status, round((time.monotonic() - t0) * 1000), slice_detail, case_id=cid)

        # Step 7: Cross-case drift search (Pinecone gateway with safe lexical fallback)
        t0 = time.monotonic()
        query_text = f"{vendor} {category} {verified['summary']}"
        pc_source = "local_index"
        hits: list[dict[str, Any]] = []
        if self.pinecone.is_live:
            try:
                hits = self.pinecone.search_similar(query_text, vendor=vendor, exclude_id=cid)
                pc_source = "pinecone_gateway"
            except Exception:  # noqa: BLE001
                hits = search_local_cases(self.storage.list_cases(), vendor=vendor, query_text=query_text, exclude_id=cid)
                pc_source = "local_index_fallback"
        else:
            hits = search_local_cases(self.storage.list_cases(), vendor=vendor, query_text=query_text, exclude_id=cid)
        self.storage.add_event(
            "cross_case_lookup",
            pc_source,
            "ok",
            round((time.monotonic() - t0) * 1000),
            f"Found {len(hits)} related verified cases for '{vendor}'",
            case_id=cid,
        )

        now = utc_iso()
        record: dict[str, Any] = {
            "id": cid,
            "title": title.strip()[:120],
            "vendor": vendor.strip()[:100],
            "category": category.strip()[:60],
            "status": "quarantined" if verified["verdict"] == "QUARANTINE" else "awaiting_review",
            "verdict": verified["verdict"],
            "summary": verified["summary"],
            "audio_filename": audio_path.name if audio_path else "none",
            "audio_path": str(audio_path) if audio_path else "",
            "audio_sha256": audio_sha,
            "audio_duration_sec": round(audio_duration_sec, 2),
            "doc_filename": doc_path.name,
            "doc_path": str(doc_path),
            "doc_sha256": doc_sha,
            "doc_text": doc_text,
            "transcript": utterances,
            "findings": verified["findings"],
            "alarms": {**verified["alarms"], "policy_reasons": verified.get("policy_reasons", [])},
            "pinecone_hits": hits,
            "box_vault": {"vaulted": False, "transport": "pending", "immutable_policy": "write_only_no_delete"},
            "counterparty": {
                "state": "blocked" if verified["verdict"] == "QUARANTINE" else "pending",
                "auth_provider": "WorkOS AuthKit" if self.workos.is_live else "Local demo review",
                "note": "",
                "updated_at": now,
            },
            "total_delta_cents": int(verified["total_delta_cents"]),
            "is_sample": is_sample,
            "created_at": now,
        }

        # Persist case BEFORE immutable external vaulting so vault artifacts are never orphaned
        self.storage.upsert_case(record)

        if auto_vault and verified["verdict"] != "QUARANTINE":
            t0 = time.monotonic()
            packet_bytes, packet_sha = build_evidence_zip(
                record,
                clip_files,
                audio_bytes=audio_bytes if audio_bytes else None,
                doc_bytes=doc_bytes,
            )
            vault_info = self.box.vault_packet(cid, f"{cid}-evidence.zip", packet_bytes, packet_sha)
            record["box_vault"] = vault_info
            self.storage.update_case_json_field(cid, "box_vault_json", vault_info)
            self.storage.add_event(
                "box_vault",
                vault_info["transport"],
                "ok",
                round((time.monotonic() - t0) * 1000),
                f"Vaulted {vault_info['file_name']} ({vault_info['bytes']} bytes, sha256={packet_sha[:12]}...)",
                case_id=cid,
            )

        if verified["verdict"] != "QUARANTINE":
            try:
                index_res = self.pinecone.upsert_case_record(
                    record_id=cid,
                    title=title,
                    text=f"{title}. Vendor: {vendor}. Verdict: {verified['verdict']}. {verified['summary']}",
                    vendor=vendor,
                    verdict=verified["verdict"],
                    delta_cents=int(verified["total_delta_cents"]),
                    created_at=now,
                )
                self.storage.add_event(
                    "pinecone_upsert",
                    index_res["source"],
                    "ok",
                    12,
                    f"Indexed verified case summary for '{vendor}'",
                    case_id=cid,
                )
            except Exception as exc:  # noqa: BLE001
                self.storage.add_event(
                    "pinecone_upsert",
                    "pinecone_gateway",
                    "warning",
                    0,
                    f"Indexing deferred: {str(exc)[:100]}",
                    case_id=cid,
                )

        self.storage.add_event(
            "case_pipeline",
            "orchestrator",
            "ok",
            round((time.monotonic() - t_start) * 1000),
            f"Completed {cid} -> {record['verdict']}",
            case_id=cid,
        )
        return record

    def vault_case(self, case_id: str) -> dict[str, Any]:
        case = self.storage.get_case(case_id)
        if not case:
            raise KeyError("Case not found.")
        if case["verdict"] == "QUARANTINE":
            raise ValueError("Quarantined cases cannot be vaulted to Box automatically.")
        audio_path = Path(case["audio_path"]) if case["audio_path"] else None
        doc_path = Path(case["doc_path"])
        clip_dir = self.settings.clips_dir / case_id
        clips = [(f"{f['id']}.wav", clip_dir / f"{f['id']}.wav") for f in case["findings"] if f.get("clip_url")]
        packet_bytes, packet_sha = build_evidence_zip(
            case,
            clips,
            audio_bytes=audio_path.read_bytes() if (audio_path and audio_path.exists()) else None,
            doc_bytes=doc_path.read_bytes() if doc_path.exists() else None,
        )
        vault_info = self.box.vault_packet(case_id, f"{case_id}-evidence.zip", packet_bytes, packet_sha)
        self.storage.update_case_json_field(case_id, "box_vault_json", vault_info)
        self.storage.add_event(
            "box_vault",
            vault_info["transport"],
            "ok",
            25,
            f"Vaulted immutable bundle {vault_info['file_name']} (sha256={packet_sha[:12]}...)",
            case_id=case_id,
        )
        return vault_info

    def record_counterparty_decision(self, case_id: str, action: str, note: str, actor: str = "Reviewer") -> dict[str, Any]:
        case = self.storage.get_case(case_id)
        if not case:
            raise KeyError("Case not found.")
        if action not in {"approved", "contested", "acknowledged"}:
            raise ValueError("Action must be approved, contested, or acknowledged.")
        if case["verdict"] == "QUARANTINE":
            raise ValueError("Quarantined cases are locked from counterparty review; replace the source file.")
        payload = {
            "state": action,
            "actor": actor.strip()[:80] or "Reviewer",
            "note": note.strip()[:500],
            "auth_provider": "WorkOS AuthKit" if self.workos.is_live else "Local demo review",
            "updated_at": utc_iso(),
        }
        new_status = "resolved" if action in {"approved", "acknowledged"} else "contested"
        self.storage.update_case_json_field(case_id, "counterparty_json", payload, status=new_status)
        self.storage.add_event(
            "counterparty_review",
            "workos" if self.workos.is_live else "review_log",
            "ok",
            4,
            f"{payload['actor']} marked case {action}: {payload['note'] or '(no note)'}",
            case_id=case_id,
        )
        return payload

    def run_sandbox_drill(self) -> dict[str, Any]:
        result = self.sandbox.run_drill()
        drill = {
            "id": f"drill-{uuid.uuid4().hex[:8]}",
            **result,
            "created_at": utc_iso(),
        }
        self.storage.record_drill(drill)
        contained = bool(drill["egress_blocked"]) and int(drill["bytes_exfiltrated"]) == 0
        self.storage.add_event(
            "sandbox_drill",
            "sandbox",
            "red_alarm_contained" if contained else "breach_warning",
            int(drill["restore_ms"]),
            f"Canary={drill['canary_touched']}, egress_blocked={drill['egress_blocked']}, bytes={drill['bytes_exfiltrated']}",
        )
        return drill
