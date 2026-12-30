"""Optional WorkOS AuthKit SDK seam for counterparty sign-off.

WorkOS is not listed in the Fly.io Sprites connector catalog, so Promise Ledger
integrates it directly via WorkOS AuthKit REST endpoints when WORKOS_API_KEY
and WORKOS_CLIENT_ID are supplied. The cold public demo never gates viewing on it.
"""
from __future__ import annotations

import urllib.parse
from typing import Any

from .http_client import http_json


class WorkOSAuthSeam:
    def __init__(self, api_key: str = "", client_id: str = "", redirect_uri: str = "") -> None:
        self.api_key = api_key
        self.client_id = client_id
        self.redirect_uri = redirect_uri

    @property
    def is_live(self) -> bool:
        return bool(self.api_key and self.client_id)

    def authorization_url(self, state: str) -> str:
        if not self.is_live:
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
        if not self.is_live:
            raise RuntimeError("WorkOS credentials are not configured.")
        return http_json(
            "POST",
            "https://api.workos.com/user_management/authenticate",
            payload={
                "client_id": self.client_id,
                "client_secret": self.api_key,
                "grant_type": "authorization_code",
                "code": code,
            },
            timeout=20,
        )
