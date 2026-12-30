"""Runtime settings and policy constants for Promise Ledger."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv_if_present() -> None:
    env_file = ROOT_DIR / ".env"
    if not env_file.exists():
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


_load_dotenv_if_present()


@dataclass(frozen=True)
class Settings:
    mode: str
    host: str
    port: int
    data_dir: Path
    samples_dir: Path
    web_dir: Path
    deepgram_url: str
    pinecone_url: str
    pinecone_index: str
    pinecone_namespace: str
    box_url: str
    box_root: str
    sandbox_url: str
    sandbox_key: str
    sandbox_baseline: str
    sandbox_canary: str
    admin_password: str
    public_readonly: bool
    workos_api_key: str
    workos_client_id: str
    workos_redirect_uri: str
    max_audio_bytes: int
    max_doc_bytes: int
    max_clip_seconds: float
    daily_analysis_cap: int

    @property
    def db_path(self) -> Path:
        return self.data_dir / "promise_ledger.db"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def clips_dir(self) -> Path:
        return self.data_dir / "clips"

    @property
    def packets_dir(self) -> Path:
        return self.data_dir / "packets"

    def connector_status(self) -> dict[str, dict[str, str | bool]]:
        return {
            "deepgram": {
                "label": "Deepgram",
                "configured": bool(self.deepgram_url),
                "transport": "Sprites gateway" if self.deepgram_url else "Local fixture",
                "capability": "Prerecorded STT (Nova-3 diarization) and HTTP TTS",
            },
            "pinecone": {
                "label": "Pinecone",
                "configured": bool(self.pinecone_url),
                "transport": "Sprites gateway" if self.pinecone_url else "Local index",
                "capability": "Integrated embeddings and cross-case drift search",
            },
            "box": {
                "label": "Box",
                "configured": bool(self.box_url),
                "transport": "Sprites gateway" if self.box_url else "Local vault",
                "capability": "Write-only evidence packets (no delete/move/rename)",
            },
            "workos": {
                "label": "WorkOS",
                "configured": bool(self.workos_api_key and self.workos_client_id),
                "transport": "WorkOS SDK (AuthKit)" if self.workos_api_key else "Local review mode",
                "capability": "Counterparty sign-off and dispute contest portal",
            },
            "sandbox": {
                "label": "Sandbox",
                "configured": bool(self.sandbox_url and self.sandbox_key),
                "transport": "Isolated Sprite URL" if self.sandbox_url else "Local bounded worker",
                "capability": "Egress-denied extraction, ffmpeg slicing, canary drill",
            },
        }


def load_settings() -> Settings:
    data_dir = Path(os.environ.get("PROMISE_LEDGER_DATA_DIR", str(ROOT_DIR / "data"))).resolve()
    return Settings(
        mode=os.environ.get("PROMISE_LEDGER_MODE", "local").strip().lower(),
        host=os.environ.get("PROMISE_LEDGER_HOST", "127.0.0.1"),
        port=int(os.environ.get("PROMISE_LEDGER_PORT", "8090")),
        data_dir=data_dir,
        samples_dir=ROOT_DIR / "samples",
        web_dir=ROOT_DIR / "web",
        deepgram_url=os.environ.get("PROMISE_LEDGER_DEEPGRAM_URL", "").rstrip("/"),
        pinecone_url=os.environ.get("PROMISE_LEDGER_PINECONE_URL", "").rstrip("/"),
        pinecone_index=os.environ.get("PROMISE_LEDGER_PINECONE_INDEX", "promise-ledger-claims"),
        pinecone_namespace=os.environ.get("PROMISE_LEDGER_PINECONE_NAMESPACE", "verified-cases"),
        box_url=os.environ.get("PROMISE_LEDGER_BOX_URL", "").rstrip("/"),
        box_root=os.environ.get("PROMISE_LEDGER_BOX_ROOT", "PromiseLedger"),
        sandbox_url=os.environ.get("PROMISE_LEDGER_SANDBOX_URL", "").rstrip("/"),
        sandbox_key=os.environ.get("PROMISE_LEDGER_SANDBOX_KEY", ""),
        sandbox_baseline=os.environ.get("PROMISE_LEDGER_SANDBOX_BASELINE", "local-baseline"),
        sandbox_canary=os.environ.get("PROMISE_LEDGER_SANDBOX_CANARY", ""),
        admin_password=os.environ.get("PROMISE_LEDGER_ADMIN_PASSWORD", ""),
        public_readonly=os.environ.get("PROMISE_LEDGER_PUBLIC_READONLY", "0") == "1",
        workos_api_key=os.environ.get("WORKOS_API_KEY", ""),
        workos_client_id=os.environ.get("WORKOS_CLIENT_ID", ""),
        workos_redirect_uri=os.environ.get(
            "WORKOS_REDIRECT_URI",
            f"http://127.0.0.1:{int(os.environ.get('PROMISE_LEDGER_PORT', '8090'))}/api/auth/callback",
        ),
        max_audio_bytes=int(os.environ.get("PROMISE_LEDGER_MAX_AUDIO_MB", "25")) * 1024 * 1024,
        max_doc_bytes=int(os.environ.get("PROMISE_LEDGER_MAX_DOC_MB", "10")) * 1024 * 1024,
        max_clip_seconds=float(os.environ.get("PROMISE_LEDGER_MAX_CLIP_SECONDS", "12")),
        daily_analysis_cap=int(os.environ.get("PROMISE_LEDGER_DAILY_ANALYSIS_CAP", "100")),
    )
