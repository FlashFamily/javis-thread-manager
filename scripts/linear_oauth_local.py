#!/usr/bin/env python3
import json
import os
import secrets
import time
import urllib.parse
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
TOKENS_PATH = DATA_DIR / "linear_tokens.json"
ENV_PATH = ROOT / ".env.local"


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


load_env(ENV_PATH)

CLIENT_ID = os.environ.get("LINEAR_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("LINEAR_CLIENT_SECRET", "")
REDIRECT_URI = os.environ.get("LINEAR_REDIRECT_URI", "http://localhost:8787/oauth/linear/callback")
PORT = int(os.environ.get("LINEAR_PORT", "8787"))

AUTHORIZE_URL = "https://linear.app/oauth/authorize"
TOKEN_URL = "https://api.linear.app/oauth/token"

SCOPES = {
    "user_admin": "read,write,admin",
    "app_runtime": "read,write,app:assignable,app:mentionable",
    "app_basic": "read,write",
}

STATE_STORE = {}


def token_file_data():
    if TOKENS_PATH.exists():
        return json.loads(TOKENS_PATH.read_text())
    return {}


def write_tokens(payload):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    existing = token_file_data()
    existing.update(payload)
    TOKENS_PATH.write_text(json.dumps(existing, indent=2))


def exchange_code(code: str) -> dict:
    form = urllib.parse.urlencode(
        {
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "grant_type": "authorization_code",
        }
    ).encode()
    req = urllib.request.Request(
        TOKEN_URL,
        data=form,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def fetch_client_credentials_token(scope: str) -> dict:
    form = urllib.parse.urlencode(
        {
            "grant_type": "client_credentials",
            "scope": scope,
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
        }
    ).encode()
    req = urllib.request.Request(
        TOKEN_URL,
        data=form,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def authorize_link(actor: str, scope: str, state: str) -> str:
    params = {
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": scope,
        "state": state,
        "actor": actor,
    }
    return AUTHORIZE_URL + "?" + urllib.parse.urlencode(params)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)

        if parsed.path == "/":
            self.send_html(
                f"""
                <h1>Javis Linear OAuth</h1>
                <ul>
                  <li><a href="/oauth/linear/start-user">Install user admin token</a></li>
                  <li><a href="/oauth/linear/start-app">Install app runtime token</a></li>
                  <li><a href="/oauth/linear/client-credentials">Fetch app client_credentials token</a></li>
                </ul>
                <p>Redirect URI: <code>{REDIRECT_URI}</code></p>
                <p>Token file: <code>{TOKENS_PATH}</code></p>
                """
            )
            return

        if parsed.path == "/oauth/linear/start-user":
            self.start_auth(actor="user", scope=SCOPES["user_admin"], label="user_admin")
            return

        if parsed.path == "/oauth/linear/start-app":
            self.start_auth(actor="app", scope=SCOPES["app_runtime"], label="app_runtime")
            return

        if parsed.path == "/oauth/linear/callback":
            state = query.get("state", [""])[0]
            code = query.get("code", [""])[0]
            error = query.get("error", [""])[0]
            error_description = query.get("error_description", [""])[0]
            entry = STATE_STORE.pop(state, None)
            if error:
                self.send_html(
                    f"""
                    <h1>OAuth failed</h1>
                    <p>Error: <code>{error}</code></p>
                    <p>Description: <code>{error_description}</code></p>
                    """,
                    status=400,
                )
                return
            if not entry or not code:
                self.send_html("<h1>OAuth failed</h1><p>Missing or invalid state/code.</p>", status=400)
                return
            try:
                token = exchange_code(code)
            except urllib.error.HTTPError as exc:
                body = exc.read().decode()
                self.send_html(
                    f"""
                    <h1>Token exchange failed</h1>
                    <p>HTTP status: <code>{exc.code}</code></p>
                    <pre>{body}</pre>
                    """,
                    status=500,
                )
                return
            write_tokens(
                {
                    entry["label"]: {
                        "actor": entry["actor"],
                        "scope": entry["scope"],
                        "received_at": int(time.time()),
                        **token,
                    }
                }
            )
            self.send_html(
                f"""
                <h1>OAuth complete</h1>
                <p>Saved token bundle: <code>{entry["label"]}</code></p>
                <p>Stored in <code>{TOKENS_PATH}</code></p>
                """
            )
            return

        if parsed.path == "/oauth/linear/client-credentials":
            try:
                token = fetch_client_credentials_token(SCOPES["app_basic"])
            except urllib.error.HTTPError as exc:
                body = exc.read().decode()
                self.send_html(
                    f"""
                    <h1>Client credentials failed</h1>
                    <p>HTTP status: <code>{exc.code}</code></p>
                    <pre>{body}</pre>
                    <p>Check whether client credentials tokens are enabled for the Linear OAuth app.</p>
                    """,
                    status=500,
                )
                return
            write_tokens({"client_credentials": {"received_at": int(time.time()), **token}})
            self.send_html(
                f"""
                <h1>Client credentials token fetched</h1>
                <p>Stored in <code>{TOKENS_PATH}</code> as <code>client_credentials</code>.</p>
                """
            )
            return

        self.send_html("<h1>Not found</h1>", status=404)

    def start_auth(self, actor: str, scope: str, label: str):
        state = secrets.token_urlsafe(24)
        STATE_STORE[state] = {"actor": actor, "scope": scope, "label": label}
        self.send_response(302)
        self.send_header("Location", authorize_link(actor=actor, scope=scope, state=state))
        self.end_headers()

    def send_html(self, body: str, status: int = 200):
        payload = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt, *args):
        return


def main():
    if not CLIENT_ID or not CLIENT_SECRET:
        raise SystemExit("Set LINEAR_CLIENT_ID and LINEAR_CLIENT_SECRET in .env.local first.")
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Javis Linear OAuth listening on http://127.0.0.1:{PORT}")
    print(f"Redirect URI must be: {REDIRECT_URI}")
    server.serve_forever()


if __name__ == "__main__":
    main()
