"""
pinterest_api_poster.py — Official Pinterest v5 API client for posting pins.

Drop-in replacement for the (deprecated) pinterest_browser_poster.py.
Same `create_pin(...)` signature; uses POST /v5/pins with base64 image upload.

Auth: reads access_token from data/pinterest_oauth.json. Auto-refreshes on 401
using the saved refresh_token.

Refs:
- https://developers.pinterest.com/docs/api/v5/pins-create
- https://developers.pinterest.com/docs/api/v5/oauth-token
"""
from __future__ import annotations

import base64
import json
import logging
import mimetypes
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

API_BASE = "https://api.pinterest.com/v5"
TOKEN_URL = f"{API_BASE}/oauth/token"
PINS_URL = f"{API_BASE}/pins"


class PinterestPosterError(Exception):
    """Raised on any unrecoverable Pinterest API failure."""


class PinterestAPIPoster:
    """Posts pins via the official Pinterest v5 API.

    Public surface mirrors the previous browser poster so run_batch.py
    swaps with a one-line import change.
    """

    def __init__(
        self,
        token_path: Path,
        client_id: str,
        client_secret_path: Path,
    ):
        self.token_path = Path(token_path)
        self.client_id = client_id
        self.client_secret_path = Path(client_secret_path)
        if not self.token_path.exists():
            raise PinterestPosterError(
                f"OAuth token file missing: {self.token_path}. "
                "Run: python scripts/oauth_helper.py exchange <code>"
            )
        self._tok: dict[str, Any] = json.loads(self.token_path.read_text())

    # context manager for symmetric API with the browser poster
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def _basic_auth(self) -> str:
        secret = self.client_secret_path.read_text().strip()
        raw = f"{self.client_id}:{secret}".encode()
        return "Basic " + base64.b64encode(raw).decode()

    def _refresh_token(self) -> None:
        log.info("Refreshing access_token via refresh_token")
        body = urllib.parse.urlencode({
            "grant_type": "refresh_token",
            "refresh_token": self._tok["refresh_token"],
            "scope": "pins:read,pins:write,boards:read,boards:write,user_accounts:read",
        }).encode()
        req = urllib.request.Request(
            TOKEN_URL,
            data=body,
            method="POST",
            headers={
                "Authorization": self._basic_auth(),
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                res = json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise PinterestPosterError(
                f"Refresh failed: HTTP {e.code} {e.read().decode()}"
            )
        if "access_token" not in res:
            raise PinterestPosterError(f"Refresh returned no token: {res}")
        self._tok["access_token"] = res["access_token"]
        self._tok["expires_in"] = res.get("expires_in", self._tok.get("expires_in"))
        self._tok["created_at"] = int(time.time())
        self.token_path.write_text(json.dumps(self._tok, indent=2))
        self.token_path.chmod(0o600)

    def _api_post(self, url: str, payload: dict, retry_on_401: bool = True) -> dict:
        body = json.dumps(payload).encode()
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Authorization": "Bearer " + self._tok["access_token"],
                "Content-Type": "application/json",
            },
        )
        # 180s — base64 image upload + Pinterest moderation can be slow
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 401 and retry_on_401:
                self._refresh_token()
                return self._api_post(url, payload, retry_on_401=False)
            err_body = e.read().decode()
            raise PinterestPosterError(f"HTTP {e.code}: {err_body}")

    def create_pin(
        self,
        image_path: Path,
        title: str,
        description: str,
        destination_url: str,
        board_id: str | None = None,
        board_name: str | None = None,  # accepted for back-compat, unused
        alt_text: str | None = None,
    ) -> str:
        """Create a pin and return its public URL.

        Either `board_id` (preferred) or the legacy `board_name` may be passed.
        Resolution of board_name → id is done by the caller (see run_batch).
        """
        if not board_id:
            raise PinterestPosterError("board_id is required")

        image_path = Path(image_path)
        if not image_path.exists():
            raise PinterestPosterError(f"image_path missing: {image_path}")

        mime, _ = mimetypes.guess_type(str(image_path))
        if mime not in ("image/png", "image/jpeg"):
            raise PinterestPosterError(f"Unsupported image type for {image_path}: {mime}")

        with image_path.open("rb") as f:
            data_b64 = base64.b64encode(f.read()).decode()

        # Title cap 100, description 800, alt_text 500 (Pinterest limits)
        payload = {
            "board_id": board_id,
            "title": title[:100],
            "description": description[:800],
            "alt_text": (alt_text or title)[:500],
            "link": destination_url,
            "media_source": {
                "source_type": "image_base64",
                "content_type": mime,
                "data": data_b64,
            },
        }

        log.info(
            f"POST /v5/pins board_id={board_id} title={title[:40]!r} "
            f"img={image_path.name} ({len(data_b64)//1024}KB b64)"
        )
        res = self._api_post(PINS_URL, payload)

        pin_id = res.get("id")
        if not pin_id:
            raise PinterestPosterError(f"Pin create returned no id: {res}")

        pin_url = f"https://www.pinterest.com/pin/{pin_id}/"
        log.info(f"Pin created: {pin_url}")
        return pin_url
