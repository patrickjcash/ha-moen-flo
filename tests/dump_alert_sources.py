"""
Compare the alert sources for each NAB device, to see why an alert shows in
Home Assistant but not in the Moen app.

Prints, per device:
  - the `alerts` dict from the device list (what the integration reads),
  - the v2 active alerts (what the app's notification list uses),
  - the v2 current alerts,
  - recent event-log entries for any alert ID found above.

USAGE:
    .venv/bin/python tests/dump_alert_sources.py

Requires .env file with MOEN_USERNAME and MOEN_PASSWORD
"""

import json
import os

from test_device_identity import authenticate, invoke, list_nab


def main():
    token = authenticate(os.environ["MOEN_USERNAME"], os.environ["MOEN_PASSWORD"])
    active = invoke(token, "fbgpg_alerts_v2_get_alerts_active_by_user_prod")
    current = invoke(token, "fbgpg_alerts_v2_get_alerts_current_by_user_prod")
    active = active.get("alerts", []) if isinstance(active, dict) else []
    current = current.get("alerts", []) if isinstance(current, dict) else []

    for d in list_nab(token):
        cid = str(d.get("clientId"))
        print("=" * 70)
        print(f"{d.get('nickname')}  duid={d.get('duid')}  clientId={cid}  connected={d.get('connected')}")
        print("-- device list `alerts` --")
        print(json.dumps(d.get("alerts"), indent=2))
        print("-- v2 active alerts --")
        for a in active:
            if str(a.get("duid")) == cid:
                print(json.dumps(a, indent=2))
        print("-- v2 current alerts --")
        for a in current:
            if str(a.get("duid")) == cid:
                print(json.dumps(a, indent=2))

        ids = set((d.get("alerts") or {}).keys()) | {
            str(a.get("id")) for a in active if str(a.get("duid")) == cid
        }
        logs = invoke(
            token,
            "fbgpg_logs_v1_get_device_logs_user_prod",
            {"cognitoIdentityId": d.get("federatedIdentity"), "duid": d.get("duid"), "limit": 50, "locale": "en_US"},
        )
        events = logs.get("events", []) if isinstance(logs, dict) else []
        print(f"-- event log (last 50), entries for {sorted(ids)} --")
        for e in events:
            if str(e.get("id")) in ids:
                print(f"  {e.get('time')}  {e.get('id')}  {e.get('severity')}  {e.get('title')}  {e.get('text')!r}")


if __name__ == "__main__":
    main()
