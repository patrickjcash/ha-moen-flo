"""
Inspect NAB device records for issues #10, #11 and #13.

Reports, for every NAB device in the account:
  - every field in the device-list record (to find a stable hardware identity
    such as a MAC or serial that survives re-adding the monitor in the app),
  - connected / lastHeardFromTime and how old the last report is,
  - the state strings of its active alerts (v2 API).

With --wait N it lists the devices again after N seconds, to show how
lastHeardFromTime advances between polls.

USAGE:
    .venv/bin/python tests/test_device_identity.py [--wait 300]

Requires .env file with MOEN_USERNAME and MOEN_PASSWORD
"""

import argparse
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

OAUTH_BASE = "https://4j1gkf0vji.execute-api.us-east-2.amazonaws.com/prod/v1"
INVOKER_BASE = "https://exo9f857n8.execute-api.us-east-2.amazonaws.com/prod/v1/invoker"
CLIENT_ID = "6qn9pep31dglq6ed4fvlq6rp5t"
USER_AGENT = "Smartwater-iOS-prod-3.39.0"

# Fields that are large or not identity-related; printed only as their type.
SKIP_VALUES = {"droplet", "alerts", "federatedIdentity"}


def authenticate(username, password):
    resp = requests.post(
        f"{OAUTH_BASE}/oauth2/token",
        data=json.dumps({"client_id": CLIENT_ID, "username": username, "password": password}),
        headers={"User-Agent": USER_AGENT, "Content-Type": "application/x-www-form-urlencoded"},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["token"]["access_token"]


def invoke(token, fn, body=None, parse=True):
    resp = requests.post(
        INVOKER_BASE,
        json={"parse": parse, "escape": parse, "fn": fn, "body": body or {}},
        headers={"Authorization": f"Bearer {token}", "User-Agent": USER_AGENT, "Content-Type": "application/json"},
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    for key in ("Payload", "body"):
        if isinstance(data, dict) and key in data:
            data = data[key]
            if isinstance(data, str):
                data = json.loads(data)
    return data


def list_nab(token):
    devices = invoke(token, "smartwater-app-device-api-prod-list", {"locale": "en_US"}, parse=False)
    return [d for d in devices if isinstance(d, dict) and d.get("deviceType") == "NAB"]


def age(value):
    """Describe a timestamp (Unix ms, Unix s or ISO string) and its age."""
    if value is None:
        return "missing"
    try:
        if isinstance(value, (int, float)):
            ts = value / 1000 if value > 1e11 else value
            dt = datetime.fromtimestamp(ts, timezone.utc)
        else:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, OSError):
        return f"{value!r} (unparsed)"
    mins = (datetime.now(timezone.utc) - dt).total_seconds() / 60
    return f"{dt.isoformat()} ({mins:.1f} min ago)"


def report(devices, alerts):
    for d in devices:
        print("=" * 70)
        print(f"{d.get('nickname')}  duid={d.get('duid')}  clientId={d.get('clientId')}")
        print("-- all fields --")
        for k in sorted(d):
            v = d[k]
            shown = type(v).__name__ if k in SKIP_VALUES else json.dumps(v)
            print(f"  {k}: {shown}")
        print("-- liveness --")
        print(f"  connected: {d.get('connected')}")
        for k in sorted(d):
            if any(w in k.lower() for w in ("heard", "connect", "seen", "time", "date", "updated")):
                print(f"  {k}: {age(d[k]) if not isinstance(d[k], bool) else d[k]}")
        print("-- active alerts (v2) --")
        mine = [a for a in alerts if str(a.get("duid")) == str(d.get("clientId"))]
        for a in mine:
            print(f"  {a.get('id')} {a.get('severity')} {a.get('state')} {a.get('time')} {a.get('title')}")
        if not mine:
            print("  none")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wait", type=int, default=0, help="seconds before listing again")
    args = parser.parse_args()

    token = authenticate(os.environ["MOEN_USERNAME"], os.environ["MOEN_PASSWORD"])
    alerts_resp = invoke(token, "fbgpg_alerts_v2_get_alerts_active_by_user_prod")
    alerts = alerts_resp.get("alerts", []) if isinstance(alerts_resp, dict) else []
    states = sorted({a.get("state") for a in alerts})
    print(f"Alert states seen across account: {states}\n")

    report(list_nab(token), alerts)

    if args.wait:
        print(f"\nWaiting {args.wait}s...\n")
        time.sleep(args.wait)
        token = authenticate(os.environ["MOEN_USERNAME"], os.environ["MOEN_PASSWORD"])
        for d in list_nab(token):
            print(f"{d.get('nickname')} connected={d.get('connected')} "
                  f"lastHeardFromTime={age(d.get('lastHeardFromTime'))}")


if __name__ == "__main__":
    main()
