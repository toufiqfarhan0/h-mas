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
        return self.db.set_profile(
            {
                "parent_name": parent_name.strip()[:60],
                "caregiver_name": caregiver_name.strip()[:60],
                "emergency_contact": emergency_contact.strip()[:120],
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

    def handle_turn(
        self,
        *,
        text: str,
        role: str = "parent",
        input_mode: str = "text",
        active_pdf_flags: list[str] | None = None,
        speak_reply: bool = True,
    ) -> dict[str, Any]:
        t0 = time.monotonic()
        clean_text = text.strip()[:2000]
        if not clean_text:
            raise ValueError("Please enter a message or upload a voice note.")

        profile = self.get_profile()
        parent = profile["parent_name"]
        caregiver = profile["caregiver_name"]

        # 1. Deterministic safety guard first (never delegated to an LLM)
        guard = inspect_message(
            clean_text,
            active_pdf_flags=active_pdf_flags,
            parent_name=parent,
            caregiver_name=caregiver,
        )

        # Redact Luhn-valid cards, SSNs, and bank numbers before storing or syncing anywhere.
        safe_stored_text = redact_sensitive(clean_text)

        # 2. Live Pinecone hybrid memory recall (exclude IDs deleted locally)
        local_mems = self.db.list_memories()
        live_ids = {m["id"] for m in local_mems}
        raw_hits, mem_source = self.memory.search(safe_stored_text, local_mems, top_k=5)
        hits = [h for h in raw_hits if h.get("id") in live_ids][:3]

        # 3. Tool execution + grounded reply (optional LLM gateway for open safe turns)
        meds = self.db.list_medicines()
        tasks = self.db.list_tasks()
        tool_info: dict[str, Any] = {"tool": "safety_guard"}
        brain_source = "deterministic_guard"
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

        # 4. Live Deepgram Aura-2 TTS synthesis
        audio_file = None
        voice_source = "text_only"
        if speak_reply and self.voice.is_configured:
            wav_bytes = self.voice.speak(reply)
            if wav_bytes:
                self.settings.audio_dir.mkdir(parents=True, exist_ok=True)
                audio_file = f"saha-{uuid.uuid4().hex[:10]}.wav"
                (self.settings.audio_dir / audio_file).write_bytes(wav_bytes)
                voice_source = "deepgram_aura2"

        latency_ms = round((time.monotonic() - t0) * 1000)
        tool_with_brain = {**tool_info, "brain_source": brain_source}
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
