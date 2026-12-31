"""Runtime configuration for Saha (reads .env; supports SAHA_* and legacy PROMISE_LEDGER_*)."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    env_file = ROOT_DIR / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        val = v.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        os.environ.setdefault(k.strip(), val)


_load_dotenv()


def _env(primary: str, fallback: str = "", default: str = "") -> str:
    val = os.environ.get(primary, "").strip()
    if val:
        return val
    if fallback:
        val = os.environ.get(fallback, "").strip()
        if val:
            return val
    return default


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    data_dir: Path
    web_dir: Path
    deepgram_url: str
    pinecone_url: str
    pinecone_index: str
    pinecone_namespace: str
    box_url: str
    box_root: str
    llm_url: str
    llm_model: str
    llm_api_key: str
    sandbox_url: str
    sandbox_key: str
    sandbox_baseline: str
    workos_api_key: str
    workos_client_id: str
    workos_redirect_uri: str
    session_secret: str
    admin_password: str
    public_readonly: bool
    tts_model: str
    parent_name: str
    caregiver_name: str

    @property
    def db_path(self) -> Path:
        return self.data_dir / "saha.db"

    @property
    def audio_dir(self) -> Path:
        return self.data_dir / "audio"

    def integration_status(self) -> dict[str, dict[str, str | bool]]:
        sandbox_remote = bool(self.sandbox_url and self.sandbox_key)
        status: dict[str, dict[str, str | bool]] = {
            "deepgram": {
                "label": "Deepgram",
                "configured": bool(self.deepgram_url),
                "mode": "Sprites gateway (Nova-3 + Aura-2)" if self.deepgram_url else "Local transcript mode",
                "detail": "Prerecorded speech recognition and warm calm voice replies via zero-key gateway.",
            },
            "pinecone": {
                "label": "Pinecone",
                "configured": bool(self.pinecone_url),
                "mode": f"Sprites gateway ({self.pinecone_index})" if self.pinecone_url else "Local memory index",
                "detail": "Integrated llama-text-embed-v2 memory recalling medicines, people, routines, and scam history.",
            },
            "llm": {
                "label": "Gemini" if "/gateway/gemini" in self.llm_url.lower() or self.llm_model.lower().startswith("gemini") else "LLM Brain",
                "configured": bool(self.llm_url),
                "mode": f"Sprites gateway ({self.llm_model})" if self.llm_url else "DB-grounded responder",
                "detail": "Zero-key gateway drafting warm replies from live records; safety rules always check input and output.",
            },
            "workos": {
                "label": "WorkOS",
                "configured": bool(self.workos_api_key and self.workos_client_id),
                "mode": "AuthKit live" if (self.workos_api_key and self.workos_client_id) else "Demo access only",
                "detail": "Caregiver sign-in for the private family view; demo view stays open for cold review.",
            },
            "sandbox": {
                "label": "Sandbox Sprite",
                "configured": sandbox_remote,
                "mode": f"Egress denied ({self.sandbox_baseline})" if sandbox_remote else "Local PDF scanner",
                "detail": "Separate connector-less Sprite scanning forwarded PDFs and suspicious attachments (fails closed when configured).",
            },
        }
        # Only display Box when actually configured.
        if self.box_url:
            status["box"] = {
                "label": "Box",
                "configured": True,
                "mode": f"Sprites gateway ({self.box_root})",
                "detail": "Zero-key Box care vault: reads Inbox PDFs for sandbox scanning and archives non-deletable care logs and scam evidence.",
            }
        return status


def load_settings() -> Settings:
    data_dir = Path(_env("SAHA_DATA_DIR", "PROMISE_LEDGER_DATA_DIR", str(ROOT_DIR / "data"))).resolve()
    port = int(_env("SAHA_PORT", "PROMISE_LEDGER_PORT", "8090"))
    admin_pw = _env("SAHA_ADMIN_PASSWORD", "PROMISE_LEDGER_ADMIN_PASSWORD", "")
    return Settings(
        host=_env("SAHA_HOST", "PROMISE_LEDGER_HOST", "127.0.0.1"),
        port=port,
        data_dir=data_dir,
        web_dir=ROOT_DIR / "web_saha",
        deepgram_url=_env("SAHA_DEEPGRAM_URL", "PROMISE_LEDGER_DEEPGRAM_URL").rstrip("/"),
        pinecone_url=_env("SAHA_PINECONE_URL", "PROMISE_LEDGER_PINECONE_URL").rstrip("/"),
        pinecone_index=_env("SAHA_PINECONE_INDEX", default="saha-memory"),
        pinecone_namespace=_env("SAHA_PINECONE_NAMESPACE", default="mom"),
        box_url=_env("SAHA_BOX_URL", "PROMISE_LEDGER_BOX_URL").rstrip("/"),
        box_root=_env("SAHA_BOX_ROOT", "PROMISE_LEDGER_BOX_ROOT", "SahaCareLog"),
        llm_url=_env("SAHA_LLM_URL").rstrip("/"),
        llm_model=_env("SAHA_LLM_MODEL", default="gemini-3.1-flash-lite"),
        llm_api_key=_env("SAHA_LLM_API_KEY"),
        sandbox_url=_env("SAHA_SANDBOX_URL", "PROMISE_LEDGER_SANDBOX_URL").rstrip("/"),
        sandbox_key=_env("SAHA_SANDBOX_KEY", "PROMISE_LEDGER_SANDBOX_KEY"),
        sandbox_baseline=_env("SAHA_SANDBOX_BASELINE", "PROMISE_LEDGER_SANDBOX_BASELINE", "v1"),
        workos_api_key=_env("WORKOS_API_KEY"),
        workos_client_id=_env("WORKOS_CLIENT_ID"),
        workos_redirect_uri=_env("WORKOS_REDIRECT_URI", default=f"http://127.0.0.1:{port}/api/auth/callback"),
        session_secret=_env("SAHA_SESSION_SECRET", default=secrets.token_hex(32)),
        admin_password=admin_pw,
        public_readonly=_env("SAHA_PUBLIC_READONLY", "PROMISE_LEDGER_PUBLIC_READONLY", "0").lower() in {"1", "true", "yes"},
        tts_model=_env("SAHA_TTS_MODEL", default="aura-2-thalia-en"),
        parent_name=_env("SAHA_PARENT_NAME", default="Mom"),
        caregiver_name=_env("SAHA_CAREGIVER_NAME", default="Sam"),
    )
