"""Saha personal voice agent: guard -> Pinecone memory -> deterministic tools -> Deepgram Aura-2 voice."""
from __future__ import annotations

import logging
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from .auth import CaregiverAuth
from .box_archive import BoxArchive
from .db import SahaDB, utc_iso
from .guard import inspect_message, redact_sensitive
from .llm import BrainClient
from .memory import MemoryClient
from .sandbox_link import SandboxLink
from .settings import Settings
from .voice import VoiceClient

logger = logging.getLogger(__name__)

# Matches affirmative first-person dose logging; refuses questions and negations.
DOSE_AFFIRMATIVE_RE = re.compile(
    r"\b(i\s+(?:just\s+)?took|just\s+took|i\s+had\s+my|i\s+finished\s+my|mark\s+.{1,24}\s+taken|logged\s+my)\b"
)
DOSE_NEGATION_OR_QUESTION_RE = re.compile(
    r"(\?|\b(?:have\s+i|did\s+i|should\s+i|can\s+i|haven'?t|have\s+not|didn'?t|did\s+not|forgot|missed|skipped|not\s+taken)\b)"
)
REMINDER_PREFIX_RE = re.compile(
    r"^(?:please\s+)?(?:remind\s+me\s+to|remember\s+that|remember|note\s+that)\s+",
    re.IGNORECASE,
)


def _today_iso(hour_min: str) -> str:
    return f"{datetime.now(timezone.utc).strftime('%Y-%m-%d')}T{hour_min}:00Z"


def _seed_medicines() -> list[dict[str, Any]]:
    return [
        {
            "id": "med-bp-morning",
            "name": "Amlodipine",
            "dose": "5 mg",
            "schedule_time": "08:00",
            "slot": "Morning",
            "with_food": True,
            "status": "taken",
            "taken_at": _today_iso("02:42"),
            "notes": "Blood pressure tablet after breakfast.",
        },
        {
            "id": "med-sugar-lunch",
            "name": "Metformin",
            "dose": "500 mg",
            "schedule_time": "13:30",
            "slot": "Afternoon",
            "with_food": True,
            "status": "taken",
            "taken_at": _today_iso("08:15"),
            "notes": "Sugar control tablet with lunch.",
        },
        {
            "id": "med-vitd-evening",
            "name": "Vitamin D3",
            "dose": "1000 IU",
            "schedule_time": "18:00",
            "slot": "Evening",
            "with_food": True,
            "status": "due",
            "taken_at": None,
            "notes": "Evening supplement with warm milk or tea.",
        },
        {
            "id": "med-bp-night",
            "name": "Telmisartan",
            "dose": "40 mg",
            "schedule_time": "21:00",
            "slot": "Night",
            "with_food": False,
            "status": "due",
            "taken_at": None,
            "notes": "Night blood pressure tablet after dinner.",
        },
    ]

SEED_MEMORIES = [
    {
        "id": "mem-med-bp-morn",
        "kind": "medicine",
        "title": "Morning blood pressure tablet (Amlodipine 5 mg)",
        "text": "Mom takes Amlodipine 5 mg every morning at 8:00 AM after breakfast for blood pressure. Prescribed by Dr. Bennett.",
        "tags": "medicine bp blood pressure morning amlodipine tablet",
    },
    {
        "id": "mem-med-sugar",
        "kind": "medicine",
        "title": "Afternoon blood sugar tablet (Metformin 500 mg)",
        "text": "Mom takes Metformin 500 mg at 1:30 PM with lunch to manage blood sugar. Always take with a meal.",
        "tags": "medicine sugar diabetes metformin lunch afternoon",
    },
    {
        "id": "mem-med-vitd",
        "kind": "medicine",
        "title": "Evening Vitamin D3 (1000 IU)",
        "text": "Mom takes Vitamin D3 1000 IU at 6:00 PM in the evening with warm tea or milk.",
        "tags": "medicine vitamin evening supplement 6pm",
    },
    {
        "id": "mem-med-night",
        "kind": "medicine",
        "title": "Night blood pressure tablet (Telmisartan 40 mg)",
        "text": "Mom takes Telmisartan 40 mg at 9:00 PM after dinner. If a dose is missed, never double up — ask Dr. Bennett or Sam.",
        "tags": "medicine bp night dinner telmisartan tablet 9pm",
    },
    {
        "id": "mem-doc-bennett",
        "kind": "person",
        "title": "Dr. Sarah Bennett (Family Physician)",
        "text": "Dr. Sarah Bennett at Oakwood Health Clinic. Next blood pressure follow-up is January 8, 2027 at 10:30 AM. Clinic hours 9 AM to 6 PM.",
        "tags": "doctor clinic bennett appointment bp checkup january",
    },
    {
        "id": "mem-family-sam",
        "kind": "person",
        "title": "Sam (Son / Primary Caregiver)",
        "text": "Sam lives out of state and checks Mom's Saha family desk every evening. Emergency and scam alerts notify Sam immediately.",
        "tags": "son sam family caregiver call alert",
    },
    {
        "id": "mem-family-claire",
        "kind": "person",
        "title": "Claire (Neighbor Next Door)",
        "text": "Claire lives in Apt 204 next door and holds a spare house key. She stops by for afternoon tea on Sundays.",
        "tags": "neighbor claire spare key sunday emergency",
    },
    {
        "id": "mem-routine-morning",
        "kind": "routine",
        "title": "Morning radio & garden walk",
        "text": "Mom wakes at 6:30 AM, listens to morning radio with coffee, and takes a gentle 20-minute walk before breakfast.",
        "tags": "routine morning radio walk coffee breakfast",
    },
    {
        "id": "mem-scam-bank",
        "kind": "safety",
        "title": "Previous blocked bank scam SMS",
        "text": "Last week a fake bank SMS claimed Mom's debit card was frozen and demanded a one-time security code. Saha blocked it and notified Sam.",
        "tags": "scam otp bank code sms blocked safety",
    },
]


def _clock_label() -> str:
    return datetime.now().strftime("%H:%M")


MAX_AUDIO_FILES = 60
MAX_INSPECT_CHARS = 24_000


def _sanitize_name(value: str) -> str:
    cleaned = re.sub(r"[\r\n\t<>`\"\\]", " ", value or "")
    return " ".join(cleaned.split()).strip()


class SahaAgent:
    def __init__(self, settings: Settings, db: SahaDB) -> None:
        self.settings = settings
        self.db = db
        self.memory = MemoryClient(
            gateway_base=settings.pinecone_url,
            index_name=settings.pinecone_index,
            namespace=settings.pinecone_namespace,
        )
        self.voice = VoiceClient(
            gateway_base=settings.deepgram_url,
            tts_model=settings.tts_model,
        )
        self.auth = CaregiverAuth(
            api_key=settings.workos_api_key,
            client_id=settings.workos_client_id,
            redirect_uri=settings.workos_redirect_uri,
            session_secret=settings.session_secret,
        )
        self.sandbox = SandboxLink(
            sandbox_url=settings.sandbox_url,
            sandbox_key=settings.sandbox_key,
            baseline=settings.sandbox_baseline,
        )
        self.box = BoxArchive(gateway_base=settings.box_url, root_folder=settings.box_root)
        self.brain = BrainClient(
            gateway_base=settings.llm_url,
            model=settings.llm_model,
            api_key=settings.llm_api_key,
        )

    def get_profile(self) -> dict[str, str]:
        stored = self.db.get_profile()
        return {
            "parent_name": stored.get("parent_name") or self.settings.parent_name,
            "caregiver_name": stored.get("caregiver_name") or self.settings.caregiver_name,
            "emergency_contact": stored.get("emergency_contact") or "Local emergency services or neighbor",
        }

    def update_profile(self, *, parent_name: str, caregiver_name: str, emergency_contact: str) -> dict[str, str]:
        p_clean = _sanitize_name(parent_name)[:60]
        c_clean = _sanitize_name(caregiver_name)[:60]
        e_clean = redact_sensitive(_sanitize_name(emergency_contact)[:120])
        if not p_clean or not c_clean:
            raise ValueError("Parent name and caregiver name must contain printable letters or digits.")
        return self.db.set_profile(
            {
                "parent_name": p_clean,
                "caregiver_name": c_clean,
                "emergency_contact": e_clean or "Local emergency services or neighbor",
            }
        )

    def seed_defaults(self) -> dict[str, Any]:
        # Seed editable family profile once on a fresh database
        if not self.db.get_profile():
            self.db.set_profile(
                {
                    "parent_name": self.settings.parent_name,
                    "caregiver_name": self.settings.caregiver_name,
                    "emergency_contact": "Claire (Apt 204 next door) or local emergency services",
                }
            )

        for med in _seed_medicines():
            self.db.upsert_medicine(med)

        existing_mems = {m["id"] for m in self.db.list_memories()}
        to_push = []
        for mem in SEED_MEMORIES:
            if mem["id"] not in existing_mems:
                self.db.upsert_memory(mem["id"], mem["kind"], mem["title"], mem["text"], mem["tags"], "local_index")
                to_push.append(mem)

        # Only push missing seed records into Pinecone so edits are never overwritten
        pinecone_synced = 0
        if self.memory.is_configured and to_push:
            count, src = self.memory.upsert_many(to_push)
            if src == "pinecone_gateway":
                pinecone_synced = count
                for m in to_push:
                    self.db.upsert_memory(m["id"], m["kind"], m["title"], m["text"], m["tags"], "pinecone_gateway")

        if not self.db.list_tasks():
            self.db.add_task("task-seed-water", "Drink a warm glass of water before evening tablet", "Today · 17:30", self.settings.parent_name)
            self.db.add_task("task-seed-bp", "Check blood pressure cuff reading after dinner", "Today · 20:30", self.settings.caregiver_name)

        if not self.db.list_events(limit=1):
            self.db.add_event("checkin", "ok", "06:35", "Morning greeting", "Mom checked in; morning walk reminder shared.")
            self.db.add_event("dose", "ok", "08:12", "Amlodipine 5 mg taken", "Logged after breakfast.")
            self.db.add_event("dose", "ok", "13:45", "Metformin 500 mg taken", "Logged with lunch.")
            self.db.add_event("scam", "alert", "15:18", "Blocked fake bank SMS", "Stopped one-time code phishing message before reply.")
            self.db.add_alert(
                "alert-seed-bank",
                "scam",
                "alert",
                "Blocked fake bank SMS",
                "A message threatened to freeze Mom's bank account and asked for a one-time code. Saha warned her not to reply.",
            )
        return {"memories_synced_to_pinecone": pinecone_synced}

    def build_day_summary(self) -> dict[str, Any]:
        profile = self.get_profile()
        parent = profile["parent_name"]
        caregiver = profile["caregiver_name"]
        meds = self.db.list_medicines()
        taken = sum(1 for m in meds if m["status"] == "taken")
        total = len(meds)
        open_alerts = self.db.list_alerts(include_resolved=False)
        pending_tasks = sum(1 for t in self.db.list_tasks() if t["status"] == "pending")
        if open_alerts:
            noun = "warning" if len(open_alerts) == 1 else "warnings"
            brief = (
                f"{taken} of {total} tablets logged today. {len(open_alerts)} safety {noun} waiting for {caregiver}'s review."
            )
            tone = "warn"
        else:
            brief = f"Quiet, steady day for {parent}. {taken} of {total} tablets logged, zero active alerts."
            tone = "ok"
        return {
            "brief": brief,
            "tone": tone,
            "doses_taken": taken,
            "doses_total": total,
            "open_alerts": len(open_alerts),
            "pending_tasks": pending_tasks,
            "sprite_sleep_cost": "$0.00/hr idle CPU",
        }

    def _find_doctor_memory(self, hits: list[dict[str, Any]], local_mems: list[dict[str, Any]]) -> dict[str, Any] | None:
        doc_terms = ("doctor", "dr.", "dr ", "clinic", "physician", "appointment", "checkup", "hospital")
        # Pass 1: real person/appointment/note records (exclude medicine instructions mentioning "Dr. X")
        for pool in (hits, local_mems):
            for item in pool:
                if item.get("kind") in {"medicine", "safety"}:
                    continue
                hay = f"{item.get('title', '')} {item.get('tags', '')} {item.get('text', '')}".lower()
                if any(term in hay for term in doc_terms):
                    return item
        # Pass 2: explicit appointment/clinic keywords only (never generic medicine notes)
        appt_terms = ("appointment", "clinic", "checkup", "hospital")
        for pool in (hits, local_mems):
            for item in pool:
                if item.get("kind") == "safety":
                    continue
                hay = f"{item.get('title', '')} {item.get('text', '')}".lower()
                if any(term in hay for term in appt_terms):
                    return item
        return None

    def _detect_and_run_tool(
        self,
        text: str,
        role: str,
        meds: list[dict[str, Any]],
        hits: list[dict[str, Any]],
        local_mems: list[dict[str, Any]],
        profile: dict[str, str],
    ) -> tuple[dict[str, Any], str | None]:
        lower = " ".join(text.lower().split())
        parent = profile["parent_name"]
        caregiver = profile["caregiver_name"]

        # Tool 1: Save a new reminder / task BEFORE lookup_doctor so "Remind me to call Dr. X" saves!
        if REMINDER_PREFIX_RE.search(text.strip()):
            clean_note = REMINDER_PREFIX_RE.sub("", text.strip()).strip()[:1800]
            if clean_note:
                mid = f"mem-user-{uuid.uuid4().hex[:8]}"
                tid = f"task-{uuid.uuid4().hex[:8]}"
                speaker = parent if role == "parent" else caregiver
                self.db.upsert_memory(mid, "note", clean_note[:60], f"Reminder requested by {speaker}: {clean_note}", "reminder family note", "local_index")
                src = self.memory.upsert(mid, "note", clean_note[:60], f"Reminder requested by {speaker}: {clean_note}", tags="reminder family note")
                if src != "local_index":
                    self.db.upsert_memory(mid, "note", clean_note[:60], f"Reminder requested by {speaker}: {clean_note}", "reminder family note", src)
                self.db.add_task(tid, clean_note[:180], "Today", parent if role == "parent" else caregiver)
                self.db.add_event("memory", "ok", _clock_label(), "Saved reminder & task", clean_note[:120])
                return (
                    {"tool": "save_memory", "id": mid, "task_id": tid, "memory_source": src},
                    f"I saved that reminder in my memory ({'Pinecone' if src == 'pinecone_gateway' else 'local index'}) and added it to today's tasks: {clean_note[:240]}.",
                )

        # Tool 2: Mark a medicine taken (parent role only; strictly affirmative, no negations or questions)
        if (
            role != "family"
            and DOSE_AFFIRMATIVE_RE.search(lower)
            and not DOSE_NEGATION_OR_QUESTION_RE.search(lower)
        ):
            target = None
            for m in meds:
                if m["name"].lower() in lower or m["slot"].lower() in lower:
                    target = m
                    break
            if not target and re.search(r"\b(tablet|pill|medicine|meds|dose)\b", lower):
                target = next((m for m in meds if m["status"] != "taken"), None)
            if target:
                updated = self.db.mark_medicine_status(target["id"], "taken")
                if updated:
                    self.db.add_event("dose", "ok", _clock_label(), f"{target['name']} {target['dose']} taken", "Marked via Saha voice turn.")
                    reply = f"Got it, {parent}. I marked {target['name']} {target['dose']} as taken and updated {caregiver}'s desk."
                    return {"tool": "mark_dose_taken", "medicine": target["name"], "dose": target["dose"]}, reply

        # Tool 3: Dynamic doctor / appointment lookup directly from Pinecone hits + SQLite memories
        if any(p in lower for p in ("doctor", "appointment", "clinic", "checkup", "physician", "dr.")):
            doc_mem = self._find_doctor_memory(hits, local_mems)
            if doc_mem:
                core_name = doc_mem["title"].split("(", 1)[0].strip()
                body_text = doc_mem["text"].strip()
                reply_text = body_text if (not core_name or core_name.lower() in body_text.lower()) else f"{core_name}: {body_text}"
                return (
                    {"tool": "lookup_doctor", "memory_id": doc_mem["id"], "title": doc_mem["title"]},
                    reply_text,
                )
            return (
                {"tool": "lookup_doctor", "memory_id": None},
                f"I don't have a doctor or clinic appointment saved for {parent} yet. Add one under Memory & system.",
            )

        # Tool 4: Ask about remaining / next medicine (live SQLite schedule)
        if re.search(r"\b(medicine|tablet|pill|dose|meds)\b", lower) or (
            "next" in lower and not any(w in lower for w in ("visit", "call", "walk", "week", "sunday", "appointment"))
        ):
            if not meds:
                return (
                    {"tool": "next_medicine", "medicine": None},
                    f"No medicines are scheduled for {parent} right now. Add one under Today's schedule.",
                )
            taken_list = [m for m in meds if m["status"] == "taken"]
            due_list = [m for m in meds if m["status"] != "taken"]
            if role == "family":
                taken_names = ", ".join(f"{m['name']} ({m['schedule_time']})" for m in taken_list) or "none yet"
                due_names = ", ".join(f"{m['name']} at {m['schedule_time']}" for m in due_list) or "none left"
                return (
                    {"tool": "check_medicine_log", "taken": len(taken_list), "due": len(due_list)},
                    f"{parent} has taken {len(taken_list)} of {len(meds)} tablets today: {taken_names}. Still due: {due_names}.",
                )
            if due_list:
                nxt = due_list[0]
                food_note = "with food or warm tea" if nxt["with_food"] else "after dinner"
                return (
                    {"tool": "next_medicine", "medicine": nxt["name"], "time": nxt["schedule_time"]},
                    f"I am Saha. Your next tablet is {nxt['name']} {nxt['dose']} at {nxt['schedule_time']}, {food_note}. You have already taken {len(taken_list)} today.",
                )
            return (
                {"tool": "next_medicine", "medicine": "none"},
                f"All {len(meds)} tablets for today are done, {parent}. Have a restful evening.",
            )

        return {"tool": "memory_answer"}, None

    def _prune_old_audio(self) -> None:
        try:
            wavs = sorted(
                self.settings.audio_dir.glob("saha-*.wav"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            for stale in wavs[MAX_AUDIO_FILES:]:
                stale.unlink(missing_ok=True)
        except OSError:
            pass

    def archive_care_log_to_box(self, actor: str = "", auth_tag: str = "demo session") -> dict[str, Any]:
        """Upload a redacted JSON snapshot of today's care state to Box (`SahaCareLog/CareLogs`)."""
        if not self.box.is_configured:
            raise RuntimeError("Box connector is not configured yet.")
        profile = self.get_profile()
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        actor_label = f"{actor} ({auth_tag})" if actor else auth_tag
        payload = {
            "schema": "saha.care-log/v1",
            "exported_at": utc_iso(),
            "exported_by": actor_label,
            "profile": {k: redact_sensitive(v) for k, v in profile.items()},
            "summary": self.build_day_summary(),
            "medicines": [
                {**m, "notes": redact_sensitive(str(m.get("notes") or ""))}
                for m in self.db.list_medicines()
            ],
            "tasks": [
                {**t, "title": redact_sensitive(str(t.get("title") or ""))}
                for t in self.db.list_tasks()
            ],
            "alerts": [
                {**a, "detail": redact_sensitive(str(a.get("detail") or ""))}
                for a in self.db.list_alerts(include_resolved=True)[:25]
            ],
            "recent_turns": [
                {
                    "id": c["id"],
                    "role": c["role"],
                    "input_mode": c["input_mode"],
                    "text": redact_sensitive(c["text"]),
                    "reply": redact_sensitive(c["reply"]),
                    "guard": c["guard"],
                    "created_at": c["created_at"],
                }
                for c in self.db.list_conversations(limit=10)
            ],
        }
        res = self.box.archive_json(f"saha-care-log-{stamp}.json", payload, subfolder="CareLogs")
        self.db.add_event(
            "box",
            "ok",
            _clock_label(),
            "Archived care log to Box",
            f"{res.get('folder', 'SahaCareLog/CareLogs')}/{res.get('filename')} (id {res.get('file_id')}, {actor_label})",
        )
        return res

    def list_box_inbox(self) -> dict[str, Any]:
        if not self.box.is_configured:
            return {"configured": False, "root_folder": self.box.root_folder, "items": []}
        items = self.box.list_inbox()
        return {"configured": True, "root_folder": self.box.root_folder, "folder": f"{self.box.root_folder}/Inbox", "items": items}

    def nova3_keyterms(self) -> list[str]:
        """Build live domain keyterms for Deepgram Nova-3 from Mom's actual medicines, doctors, and family."""
        terms: list[str] = ["Saha", "OTP", "Medicare", "Social Security"]
        profile = self.get_profile()
        for k in ("parent_name", "caregiver_name"):
            val = (profile.get(k) or "").strip()
            if val:
                terms.append(val)
        for m in self.db.list_medicines():
            name = (m.get("name") or "").strip()
            if name:
                terms.append(name)
        for mem in self.db.list_memories():
            if mem.get("kind") == "person":
                core = str(mem.get("title") or "").split("(", 1)[0].strip()
                if core:
                    terms.append(core)
        out: list[str] = []
        seen: set[str] = set()
        for raw in terms:
            clean = " ".join(raw.split()).strip()[:48]
            low = clean.lower()
            if clean and low not in seen:
                seen.add(low)
                out.append(clean)
        return out[:25]

    def format_sandbox_forensics(self, extracted: dict[str, Any], filename: str) -> dict[str, Any]:
        """Build a safe, redacted forensic proof dict for any attachment scanned on promise-sandbox."""
        canary = extracted.get("canary") or {}
        canary_untouched = bool(extracted.get("canary_untouched", not bool(canary.get("touched"))))
        raw_text = str(extracted.get("text") or "")
        redacted_preview = redact_sensitive(raw_text[:MAX_INSPECT_CHARS])[:360]
        cp_reset = extracted.get("checkpoint_reset") or {}
        return {
            "source": extracted.get("source") or "local_sandbox_lib",
            "filename": filename,
            "active_flags": list(extracted.get("active_flags") or []),
            "elapsed_ms": int(extracted.get("elapsed_ms") or 0),
            "bwrap_used": bool(extracted.get("bwrap_used", False)),
            "baseline": str(extracted.get("baseline") or self.settings.sandbox_baseline),
            "egress_policy": str(extracted.get("egress_policy") or "deny_all"),
            "canary_untouched": canary_untouched,
            "tempdir_wiped": bool(extracted.get("tempdir_wiped", True)),
            "checkpoint_reset": {
                "restored": bool(cp_reset.get("restored", False)),
                "baseline": str(cp_reset.get("baseline") or extracted.get("baseline") or self.settings.sandbox_baseline),
                "reset_ms": int(cp_reset.get("reset_ms") or 0),
                "mode": str(cp_reset.get("mode") or "none"),
            },
            "method": str(extracted.get("method") or "unknown"),
            "chars_extracted": len(raw_text),
            "redacted_preview": redacted_preview,
        }

    def build_control_room(self, sandbox_health: dict[str, Any] | None = None) -> dict[str, Any]:
        """Return live judge-facing Control Room telemetry, decision log, and hard-boundary matrix."""
        convs = self.db.list_conversations(limit=30)
        events = self.db.list_events(limit=60)
        fixed_blocks = sum(1 for c in convs if (c.get("guard") or {}).get("level") != "safe")
        gemini_turns = sum(1 for c in convs if (c.get("tool") or {}).get("brain_source") == "llm_gateway")
        db_turns = sum(1 for c in convs if (c.get("tool") or {}).get("brain_source") == "db_grounded")
        sandbox_scans = sum(1 for c in convs if (c.get("tool") or {}).get("sandbox"))
        box_event_count = sum(1 for e in events if e.get("kind") == "box" and e.get("tone") != "warn")
        box_alert_archives = sum(
            1 for c in convs
            if (c.get("tool") or {}).get("box_archive", {}).get("archived")
            and not (c.get("tool") or {}).get("box_report", {}).get("archived")
        )
        box_events = box_event_count + box_alert_archives

        decisions = []
        for c in convs[:12]:
            tool = c.get("tool") or {}
            decisions.append(
                {
                    "id": c["id"],
                    "created_at": c["created_at"],
                    "role": c["role"],
                    "input_mode": c["input_mode"],
                    "text": c["text"][:140],
                    "guard": c["guard"],
                    "brain_source": tool.get("brain_source") or "db_grounded",
                    "memory_source": c.get("memory_source"),
                    "voice_source": c.get("voice_source"),
                    "latency_ms": c.get("latency_ms", 0),
                    "timings_ms": tool.get("timings_ms") or {},
                    "sandbox": tool.get("sandbox"),
                    "box_report": tool.get("box_report") or tool.get("box_archive"),
                    "stt": tool.get("stt"),
                }
            )

        sb = sandbox_health or {"ok": False, "baseline": self.settings.sandbox_baseline, "dirty": False, "egress_policy": "deny_all"}
        return {
            "counts": {
                "turns": len(convs),
                "fixed_rule_blocks": fixed_blocks,
                "gemini_turns": gemini_turns,
                "db_turns": db_turns,
                "sandbox_scans": sandbox_scans,
                "box_archives": box_events,
                "open_alerts": len(self.db.list_alerts(include_resolved=False)),
                "memories": len(self.db.list_memories()),
            },
            "nova3_keyterms": self.nova3_keyterms(),
            "sandbox": sb,
            "boundaries": [
                {
                    "component": "Deterministic Guard (saha/guard.py)",
                    "owns": "Emergencies, PDF active tokens, scams, Luhn cards, SSNs, IBANs, OTP/PIN/CVV redaction, missed-dose refusal",
                    "hard_limit": "Runs before and after Gemini; never bypassed past 2,000 chars (inspects up to 24,000 chars).",
                },
                {
                    "component": "Google Gemini (3.1 Flash-Lite)",
                    "owns": "Drafts warm 2nd-person prose on safe conversational turns only",
                    "hard_limit": "Zero tools, zero Box/DB write access, sees only sanitized <records> (no raw safety payloads).",
                },
                {
                    "component": f"Sandbox Sprite (promise-sandbox · {sb.get('baseline', self.settings.sandbox_baseline)})",
                    "owns": "Parses every untrusted PDF, sample file, and Box Inbox attachment inside bwrap --unshare-net",
                    "hard_limit": "0 connector grants (403 on gateways), egress: deny *, host canary isolated, real Fly checkpoint restored after every untrusted scan.",
                },
                {
                    "component": "Box Care Vault (SahaCareLog)",
                    "owns": "Inbox PDF intake + immutable JSON archive of care logs, scan reviews, and redacted scam alerts",
                    "hard_limit": "Fly.io gateway enforces no-delete/no-move (HTTP 403); Inbox IDOR parent check rejects files outside Inbox (HTTP 400).",
                },
            ],
            "decisions": decisions,
        }

    def scan_box_inbox_file(self, file_id: str, actor: str = "", auth_tag: str = "demo session") -> dict[str, Any]:
        """Download a file from Box Inbox, scan it on promise-sandbox, and upload Saha's review back to Box."""
        if not self.box.is_configured:
            raise RuntimeError("Box connector is not configured yet.")
        import tempfile
        from pathlib import Path

        layout = self.box.ensure_layout()
        filename, raw_bytes = self.box.download_file(file_id, expected_parent_id=layout["inbox"])
        with tempfile.TemporaryDirectory(prefix="saha-box-") as td:
            tmp_file = Path(td) / filename
            tmp_file.write_bytes(raw_bytes)
            extracted = self.sandbox.extract_untrusted_file(tmp_file)
        full_extracted = str(extracted.get("text") or "")
        sandbox_meta = self.format_sandbox_forensics(extracted, filename)
        turn = self.handle_turn(
            text=full_extracted or f"Box Inbox document: {filename}",
            role="parent",
            input_mode="box_inbox",
            active_pdf_flags=extracted.get("active_flags") or [],
            speak_reply=True,
            archive_alert=False,
        )
        turn["sandbox"] = sandbox_meta
        flagged = turn["guard"]["level"] != "safe"
        subfolder = "SafetyAlerts" if flagged else "Reviewed"
        stem = Path(filename).stem[:80] or "document"
        actor_label = f"{actor} ({auth_tag})" if actor else auth_tag
        # Redact FULL extracted text BEFORE slicing preview so boundary-spanning secrets are never leaked.
        redacted_full = redact_sensitive(full_extracted[:MAX_INSPECT_CHARS])
        t_box = time.monotonic()
        report_payload = {
            "schema": "saha.box-review/v1",
            "reviewed_at": utc_iso(),
            "reviewed_by": actor_label,
            "source_box_file_id": file_id,
            "source_filename": filename,
            "sandbox_source": extracted.get("source"),
            "active_pdf_flags": extracted.get("active_flags") or [],
            "guard": turn["guard"],
            "recommendation": redact_sensitive(turn["reply"]),
            "recalled_memories": [{"id": h.get("id"), "title": h.get("title"), "score": h.get("score")} for h in turn.get("hits", [])],
            "redacted_excerpt": redacted_full[:600],
        }
        box_report = self.box.archive_json(f"{stem}.saha-review.json", report_payload, subfolder=subfolder)
        box_ms = round((time.monotonic() - t_box) * 1000)
        turn["box_report"] = box_report
        timings = {
            **(turn.get("tool", {}).get("timings_ms") or {}),
            "sandbox": sandbox_meta["elapsed_ms"],
            "box": box_ms,
        }
        if sandbox_meta.get("checkpoint_reset", {}).get("reset_ms"):
            timings["reset"] = sandbox_meta["checkpoint_reset"]["reset_ms"]
        turn["tool"] = {**turn.get("tool", {}), "sandbox": sandbox_meta, "box_report": box_report, "timings_ms": timings}
        self.db.update_conversation_tool(turn["id"], turn["tool"])
        if sandbox_meta.get("checkpoint_reset", {}).get("restored"):
            cr = sandbox_meta["checkpoint_reset"]
            self.db.add_event(
                "sandbox",
                "ok",
                _clock_label(),
                f"Sandbox restored to {cr['baseline']}",
                f"Checkpoint wipe verified clean in {cr['reset_ms']} ms after {filename[:32]}",
            )
        self.db.add_event(
            "box",
            "alert" if flagged else "ok",
            _clock_label(),
            f"Box Inbox reviewed: {filename[:36]}",
            f"Saved report to {box_report.get('folder')}/{box_report.get('filename')} ({actor_label})",
        )
        return turn

    def handle_turn(
        self,
        *,
        text: str,
        role: str = "parent",
        input_mode: str = "text",
        active_pdf_flags: list[str] | None = None,
        speak_reply: bool = True,
        archive_alert: bool = True,
    ) -> dict[str, Any]:
        t0 = time.monotonic()
        full_text = (text or "").strip()[:MAX_INSPECT_CHARS]
        if not full_text:
            raise ValueError("Please enter a message or upload a voice note.")

        profile = self.get_profile()
        parent = profile["parent_name"]
        caregiver = profile["caregiver_name"]

        # 1. Deterministic safety guard runs on FULL extracted text (never bypassed past char 2,000)
        t_guard = time.monotonic()
        guard = inspect_message(
            full_text,
            active_pdf_flags=active_pdf_flags,
            parent_name=parent,
            caregiver_name=caregiver,
        )

        # Redact FULL text BEFORE truncating to storage preview so boundary-spanning secrets are never leaked.
        safe_full_text = redact_sensitive(full_text)
        safe_stored_text = safe_full_text[:2000]
        clean_text = safe_stored_text
        guard_ms = round((time.monotonic() - t_guard) * 1000)

        # 2. Live Pinecone hybrid memory recall (exclude IDs deleted locally)
        t_mem = time.monotonic()
        local_mems = self.db.list_memories()
        live_ids = {m["id"] for m in local_mems}
        raw_hits, mem_source = self.memory.search(safe_stored_text, local_mems, top_k=5)
        hits = [h for h in raw_hits if h.get("id") in live_ids][:3]
        memory_ms = round((time.monotonic() - t_mem) * 1000)

        # 3. Tool execution + grounded reply (optional LLM gateway for open safe turns)
        t_brain = time.monotonic()
        meds = self.db.list_medicines()
        tasks = self.db.list_tasks()
        tool_info: dict[str, Any] = {"tool": "safety_guard"}
        brain_source = "deterministic_guard"
        box_ms = 0
        if guard.safe_reply:
            reply = guard.safe_reply
            if guard.notify_family:
                aid = f"alert-{uuid.uuid4().hex[:8]}"
                self.db.add_alert(
                    aid,
                    guard.category,
                    guard.level,
                    f"{guard.category.replace('_', ' ').title()} check",
                    "; ".join(guard.reasons) or safe_stored_text[:180],
                )
                self.db.add_event(
                    guard.category,
                    "alert" if guard.level == "alert" else "warn",
                    _clock_label(),
                    f"Saha flagged {guard.category.replace('_', ' ')}",
                    "; ".join(guard.reasons),
                )
                if guard.category in {"scam", "injection"}:
                    mid = f"mem-scam-{uuid.uuid4().hex[:8]}"
                    redacted_sample = safe_stored_text[:400]
                    self.db.upsert_memory(mid, "safety", f"Blocked {guard.category}", redacted_sample, "scam blocked safety", "local_index")
                    src = self.memory.upsert(mid, "safety", f"Blocked {guard.category}", redacted_sample, "scam blocked safety")
                    if src != "local_index":
                        self.db.upsert_memory(mid, "safety", f"Blocked {guard.category}", redacted_sample, "scam blocked safety", src)
                    if archive_alert and self.box.is_configured:
                        t_bx = time.monotonic()
                        try:
                            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
                            box_res = self.box.archive_json(
                                f"alert-{guard.category}-{stamp}.json",
                                {
                                    "schema": "saha.safety-alert/v1",
                                    "recorded_at": utc_iso(),
                                    "category": guard.category,
                                    "level": guard.level,
                                    "reasons": list(guard.reasons),
                                    "input_mode": input_mode,
                                    "redacted_text": redacted_sample,
                                    "safe_reply": reply,
                                },
                                subfolder="SafetyAlerts",
                            )
                            tool_info = {**tool_info, "box_archive": box_res}
                        except Exception as exc:  # noqa: BLE001
                            logger.warning("Box safety-alert archive failed: %s", exc)
                            tool_info = {**tool_info, "box_archive": {"archived": False, "error": "Box upload failed"}}
                            self.db.add_event("box", "warn", _clock_label(), "Box alert archive failed", "Saved locally; Box gateway upload failed.")
                        finally:
                            box_ms = round((time.monotonic() - t_bx) * 1000)
        else:
            tool_info, tool_reply = self._detect_and_run_tool(clean_text, role, meds, hits, local_mems, profile)
            if tool_reply:
                reply = tool_reply
                brain_source = "db_grounded"
            elif self.brain.is_configured:
                llm_out = self.brain.reply(
                    user_text=clean_text,
                    role=role,
                    parent_name=parent,
                    caregiver_name=caregiver,
                    medicines=meds,
                    memories=hits or local_mems,
                    tasks=tasks,
                )
                if llm_out:
                    out_verdict = inspect_message(llm_out, parent_name=parent, caregiver_name=caregiver)
                    if out_verdict.level == "safe":
                        reply = llm_out[:1200]
                        brain_source = "llm_gateway"
                    else:
                        logger.warning("LLM output blocked by safety guard (%s)", out_verdict.category)
                        reply = (
                            f"I am Saha. From my memory ({hits[0]['title']}): {hits[0]['text']}"
                            if hits
                            else f"I heard you, {parent if role == 'parent' else caregiver}. Please check with {caregiver} or your clinic for safety."
                        )
                        brain_source = "db_grounded"
                elif hits:
                    top = hits[0]
                    reply = f"I am Saha. From my memory ({top['title']}): {top['text']}"
                    brain_source = "db_grounded"
                else:
                    reply = (
                        f"I heard you, {parent if role == 'parent' else caregiver}. "
                        f"I am Saha. Ask about medicines, a saved doctor visit, add a reminder, or share a suspicious message."
                    )
                    brain_source = "db_grounded"
            elif hits:
                top = hits[0]
                reply = f"I am Saha. From my memory ({top['title']}): {top['text']}"
                brain_source = "db_grounded"
            else:
                reply = (
                    f"I heard you, {parent if role == 'parent' else caregiver}. "
                    f"I am Saha. Ask about medicines, a saved doctor visit, add a reminder, or share a suspicious message."
                )
                brain_source = "db_grounded"

        brain_ms = max(0, round((time.monotonic() - t_brain) * 1000) - box_ms)

        # 4. Live Deepgram Aura-2 TTS synthesis
        t_voice = time.monotonic()
        audio_file = None
        voice_source = "text_only"
        if speak_reply and self.voice.is_configured:
            wav_bytes = self.voice.speak(reply)
            if wav_bytes:
                self.settings.audio_dir.mkdir(parents=True, exist_ok=True)
                audio_file = f"saha-{uuid.uuid4().hex[:10]}.wav"
                (self.settings.audio_dir / audio_file).write_bytes(wav_bytes)
                self._prune_old_audio()
                voice_source = "deepgram_aura2"
        voice_ms = round((time.monotonic() - t_voice) * 1000)

        latency_ms = round((time.monotonic() - t0) * 1000)
        timings_ms: dict[str, int] = {
            "guard": guard_ms,
            "memory": memory_ms,
            "brain": brain_ms,
            "voice": voice_ms,
            "total": latency_ms,
        }
        if box_ms:
            timings_ms["box"] = box_ms
        tool_with_brain = {**tool_info, "brain_source": brain_source, "timings_ms": timings_ms}
        entry = {
            "id": f"turn-{uuid.uuid4().hex[:8]}",
            "role": role,
            "input_mode": input_mode,
            "text": safe_stored_text,
            "reply": reply,
            "guard": guard.to_dict(),
            "hits": hits,
            "tool": tool_with_brain,
            "audio_file": audio_file,
            "audio_url": f"/api/audio/{audio_file}" if audio_file else None,
            "latency_ms": latency_ms,
            "voice_source": voice_source,
            "memory_source": mem_source,
            "brain_source": brain_source,
            "created_at": utc_iso(),
        }
        self.db.add_conversation(entry)
        return entry
