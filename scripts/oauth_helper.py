"""Pinterest OAuth helper — code-exchange + token-refresh.

Usage:
  python oauth_helper.py auth_url        # print authorization URL for Harto to click
  python oauth_helper.py exchange CODE   # exchange auth code for access+refresh token
  python oauth_helper.py refresh         # refresh access_token using saved refresh_token
  python oauth_helper.py whoami          # quick auth verification (calls /v5/user_account)
"""
import sys, json, time, secrets, base64, urllib.parse, urllib.request, urllib.error
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CLIENT_ID = "1563550"
SECRET_FILE = REPO / ".client_secret"
TOKEN_FILE = REPO / "data" / "pinterest_oauth.json"
REDIRECT_URI = "https://vedhs9131ocmc.github.io/homediyfinds/oauth/callback"
SCOPES = "pins:read,pins:write,boards:read,boards:write,user_accounts:read"
AUTH_URL = "https://www.pinterest.com/oauth/"
TOKEN_URL = "https://api.pinterest.com/v5/oauth/token"


def _client_secret():
    return SECRET_FILE.read_text().strip()


def _basic_auth():
    raw = f"{CLIENT_ID}:{_client_secret()}".encode()
    return "Basic " + base64.b64encode(raw).decode()


def _post_token(data):
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(
        TOKEN_URL,
        data=body,
        method="POST",
        headers={
            "Authorization": _basic_auth(),
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"error": e.code, "body": e.read().decode()}


def auth_url():
    state = secrets.token_urlsafe(16)
    params = {
        "response_type": "code",
        "redirect_uri": REDIRECT_URI,
        "client_id": CLIENT_ID,
        "scope": SCOPES,
        "state": state,
    }
    (REPO / "data").mkdir(parents=True, exist_ok=True)
    (REPO / "data" / ".oauth_state").write_text(state)
    return AUTH_URL + "?" + urllib.parse.urlencode(params)


def exchange(code):
    res = _post_token({
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT_URI,
    })
    if "access_token" in res:
        res["created_at"] = int(time.time())
        TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        TOKEN_FILE.write_text(json.dumps(res, indent=2))
        TOKEN_FILE.chmod(0o600)
    return res


def refresh():
    tok = json.loads(TOKEN_FILE.read_text())
    res = _post_token({
        "grant_type": "refresh_token",
        "refresh_token": tok["refresh_token"],
        "scope": SCOPES,
    })
    if "access_token" in res:
        tok["access_token"] = res["access_token"]
        tok["expires_in"] = res.get("expires_in", tok.get("expires_in"))
        tok["created_at"] = int(time.time())
        TOKEN_FILE.write_text(json.dumps(tok, indent=2))
        TOKEN_FILE.chmod(0o600)
    return res


def whoami():
    tok = json.loads(TOKEN_FILE.read_text())
    req = urllib.request.Request(
        "https://api.pinterest.com/v5/user_account",
        headers={"Authorization": "Bearer " + tok["access_token"]},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"error": e.code, "body": e.read().decode()}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "auth_url"
    if cmd == "auth_url":
        print(auth_url())
    elif cmd == "exchange":
        print(json.dumps(exchange(sys.argv[2]), indent=2))
    elif cmd == "refresh":
        print(json.dumps(refresh(), indent=2))
    elif cmd == "whoami":
        print(json.dumps(whoami(), indent=2))
    else:
        print(__doc__)
        sys.exit(2)
