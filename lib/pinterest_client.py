"""
pinterest_client.py — Pinterest API v5 wrapper.

OAuth 2.0 token flow + pin/board operations.
Requires: PINTEREST_APP_ID, PINTEREST_APP_SECRET, PINTEREST_ACCESS_TOKEN env vars.

Docs: https://developers.pinterest.com/docs/api/v5/
"""
from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Any

import requests

API_BASE = "https://api.pinterest.com/v5"
SANDBOX_BASE = "https://api-sandbox.pinterest.com/v5"


class PinterestError(Exception):
    pass


class PinterestClient:
    def __init__(
        self,
        access_token: str | None = None,
        app_id: str | None = None,
        app_secret: str | None = None,
        sandbox: bool = False,
    ) -> None:
        self.access_token = access_token or os.environ.get("PINTEREST_ACCESS_TOKEN", "")
        self.app_id = app_id or os.environ.get("PINTEREST_APP_ID", "")
        self.app_secret = app_secret or os.environ.get("PINTEREST_APP_SECRET", "")
        self.base = SANDBOX_BASE if sandbox else API_BASE
        if not self.access_token:
            raise PinterestError("access_token missing — pass directly or set PINTEREST_ACCESS_TOKEN")

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
        }

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        url = f"{self.base}{path}"
        resp = requests.request(method, url, headers=self._headers(), timeout=30, **kwargs)
        if resp.status_code >= 400:
            raise PinterestError(f"{method} {path} → {resp.status_code}: {resp.text[:500]}")
        return resp.json() if resp.text else {}

    # --- Account ---
    def get_user(self) -> dict[str, Any]:
        return self._request("GET", "/user_account")

    # --- Boards ---
    def list_boards(self, page_size: int = 25) -> list[dict[str, Any]]:
        data = self._request("GET", f"/boards?page_size={page_size}")
        return data.get("items", [])

    def get_board_by_name(self, name: str) -> dict[str, Any] | None:
        for b in self.list_boards(page_size=100):
            if b.get("name", "").strip().lower() == name.strip().lower():
                return b
        return None

    def create_board(self, name: str, description: str = "", privacy: str = "PUBLIC") -> dict[str, Any]:
        return self._request("POST", "/boards", json={
            "name": name,
            "description": description,
            "privacy": privacy,
        })

    # --- Pins ---
    def create_pin(
        self,
        board_id: str,
        image_path: Path,
        title: str,
        description: str,
        link: str,
        alt_text: str = "",
    ) -> dict[str, Any]:
        """Create a pin by uploading a local image file as base64."""
        img_bytes = Path(image_path).read_bytes()
        img_b64 = base64.b64encode(img_bytes).decode()

        payload = {
            "board_id": board_id,
            "title": title[:100],
            "description": description[:500],
            "link": link,
            "alt_text": alt_text[:500] if alt_text else title[:500],
            "media_source": {
                "source_type": "image_base64",
                "content_type": "image/png",
                "data": img_b64,
            },
        }
        return self._request("POST", "/pins", json=payload)

    def get_pin(self, pin_id: str) -> dict[str, Any]:
        return self._request("GET", f"/pins/{pin_id}")

    # --- Analytics (v3 feedback loop) ---
    def get_pin_analytics(
        self,
        pin_id: str,
        start_date: str,
        end_date: str,
        metric_types: str = "SAVE,PIN_CLICK,IMPRESSION",
    ) -> dict[str, Any]:
        params = f"start_date={start_date}&end_date={end_date}&metric_types={metric_types}"
        return self._request("GET", f"/pins/{pin_id}/analytics?{params}")


# --- OAuth helpers ---
def oauth_authorize_url(app_id: str, redirect_uri: str, scopes: list[str]) -> str:
    """Build the URL user visits in browser to authorize the app."""
    from urllib.parse import urlencode
    params = urlencode({
        "client_id": app_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": ",".join(scopes),
        "state": "pipeline-auth",
    })
    return f"https://www.pinterest.com/oauth/?{params}"


def oauth_exchange_code(
    app_id: str,
    app_secret: str,
    code: str,
    redirect_uri: str,
    sandbox: bool = False,
) -> dict[str, Any]:
    """Exchange authorization code for access_token + refresh_token."""
    base = SANDBOX_BASE if sandbox else API_BASE
    auth = base64.b64encode(f"{app_id}:{app_secret}".encode()).decode()
    resp = requests.post(
        f"{base}/oauth/token",
        headers={
            "Authorization": f"Basic {auth}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
        },
        timeout=30,
    )
    if resp.status_code >= 400:
        raise PinterestError(f"token exchange failed: {resp.status_code} {resp.text}")
    return resp.json()


def oauth_refresh(
    app_id: str,
    app_secret: str,
    refresh_token: str,
    sandbox: bool = False,
) -> dict[str, Any]:
    """Refresh expired access_token."""
    base = SANDBOX_BASE if sandbox else API_BASE
    auth = base64.b64encode(f"{app_id}:{app_secret}".encode()).decode()
    resp = requests.post(
        f"{base}/oauth/token",
        headers={
            "Authorization": f"Basic {auth}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        },
        timeout=30,
    )
    if resp.status_code >= 400:
        raise PinterestError(f"refresh failed: {resp.status_code} {resp.text}")
    return resp.json()
