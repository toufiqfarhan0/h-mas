"""WorkOS AuthKit caregiver sign-in + signed HMAC session cookie."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import urllib.parse
import urllib.request
from typing import Any

MAX_AUTH_RESPONSE_BYTES = 256_000


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


class CaregiverAuth:
    def __init__(self, api_key: str, client_id: str, redirect_uri: str, session_secret: str) -> None:
        self.api_key = api_key
        self.client_id = client_id
        self.redirect_uri = redirect_uri
        self.session_secret = session_secret.encode("utf-8")

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.client_id)

    def authorization_url(self, state: str) -> str:
        if not self.is_configured:
            return ""
        params = urllib.parse.urlencode(
            {
                "client_id": self.client_id,
                "redirect_uri": self.redirect_uri,
                "response_type": "code",
                "provider": "authkit",
                "state": state,
            }
        )
        return f"https://api.workos.com/user_management/authorize?{params}"

    def exchange_code(self, code: str) -> dict[str, Any]:
        payload = json.dumps(
            {
                "client_id": self.client_id,
                "client_secret": self.api_key,
                "grant_type": "authorization_code",
                "code": code,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            "https://api.workos.com/user_management/authenticate",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with _OPENER.open(req, timeout=20) as resp:
            raw = resp.read(MAX_AUTH_RESPONSE_BYTES + 1)
            if len(raw) > MAX_AUTH_RESPONSE_BYTES:
                raise RuntimeError("WorkOS response exceeded limit.")
            return json.loads(raw.decode("utf-8"))

    def make_session_cookie(self, email: str, name: str) -> str:
        body = json.dumps({"email": email, "name": name, "exp": int(time.time()) + 86400}).encode("utf-8")
        b64 = base64.urlsafe_b64encode(body).decode("ascii")
        sig = hmac.new(self.session_secret, b64.encode("ascii"), hashlib.sha256).hexdigest()
        return f"{b64}.{sig}"

    def read_session_cookie(self, token: str | None) -> dict[str, Any] | None:
        if not token or "." not in token:
            return None
        b64, sig = token.split(".", 1)
        expected = hmac.new(self.session_secret, b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig.encode("utf-8"), expected.encode("utf-8")):
            return None
        try:
            data = json.loads(base64.urlsafe_b64decode(b64.encode("ascii")).decode("utf-8"))
        except Exception:  # noqa: BLE001
            return None
        if int(data.get("exp", 0)) < int(time.time()):
            return None
        return data
