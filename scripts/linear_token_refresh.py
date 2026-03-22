#!/usr/bin/env python3
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
TOKENS_PATH = ROOT / "data" / "linear_tokens.json"
ENV_PATH = ROOT / ".env.local"
TOKEN_URL = "https://api.linear.app/oauth/token"


def load_env():
    if not ENV_PATH.exists():
        return
    for line in ENV_PATH.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def refresh(refresh_token: str) -> dict:
    form = urllib.parse.urlencode(
        {
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
            "client_id": os.environ["LINEAR_CLIENT_ID"],
            "client_secret": os.environ["LINEAR_CLIENT_SECRET"],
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


def main():
    load_env()
    if not TOKENS_PATH.exists():
        raise SystemExit("No token file found.")
    data = json.loads(TOKENS_PATH.read_text())
    updated = False
    for key, value in list(data.items()):
        refresh_token = value.get("refresh_token")
        if not refresh_token:
            continue
        new_token = refresh(refresh_token)
        data[key] = {**value, **new_token}
        updated = True
    if updated:
        TOKENS_PATH.write_text(json.dumps(data, indent=2))
        print(f"Updated {TOKENS_PATH}")
    else:
        print("No refresh_token entries found.")


if __name__ == "__main__":
    main()

