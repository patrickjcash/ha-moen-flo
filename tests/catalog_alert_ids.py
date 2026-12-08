"""
Catalog every alert/event ID seen for the account's NAB devices, to check the
ALERT_CODES table in const.py.

Collects ID, title, severity and an example text from:
  - each device's event log (up to --limit entries),
  - the v2 active alerts API (adds `dismiss`),
then prints one row per ID next to the current ALERT_CODES entry.

USAGE:
    .venv/bin/python tests/catalog_alert_ids.py [--limit 1000]

Requires .env file with MOEN_USERNAME and MOEN_PASSWORD
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "custom_components" / "moen_sump_pump"))

from test_device_identity import authenticate, invoke, list_nab  # noqa: E402

# Read ALERT_CODES without importing Home Assistant.
_const = {}
exec((Path(__file__).parent.parent / "custom_components/moen_sump_pump/const.py").read_text(), _const)
ALERT_CODES = _const["ALERT_CODES"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=1000)
    args = parser.parse_args()

    token = authenticate(os.environ["MOEN_USERNAME"], os.environ["MOEN_PASSWORD"])
    seen = {}
    for d in list_nab(token):
        logs = invoke(
            token,
            "fbgpg_logs_v1_get_device_logs_user_prod",
            {"cognitoIdentityId": d.get("federatedIdentity"), "duid": d.get("duid"),
             "limit": args.limit, "locale": "en_US"},
        )
        events = logs.get("events", []) if isinstance(logs, dict) else []
        times = [e.get("time") for e in events if e.get("time")]
        print(f"{d.get('nickname')}: {len(events)} events"
              + (f", {min(times)} .. {max(times)}" if times else ""))
        for e in events:
            i = str(e.get("id"))
            row = seen.setdefault(i, {"title": e.get("title"), "severity": e.get("severity"),
                                      "text": e.get("text"), "count": 0, "dismiss": None})
            row["count"] += 1

    active = invoke(token, "fbgpg_alerts_v2_get_alerts_active_by_user_prod")
    for a in (active.get("alerts", []) if isinstance(active, dict) else []):
        i = str(a.get("id"))
        row = seen.setdefault(i, {"title": a.get("title"), "severity": a.get("severity"),
                                  "text": a.get("text"), "count": 0, "dismiss": None})
        row["dismiss"] = a.get("dismiss")

    print(f"\n{'ID':>5}  {'n':>4}  {'severity':9} {'title (Moen)':42} ALERT_CODES")
    for i in sorted(set(seen) | set(ALERT_CODES), key=lambda x: int(x) if x.isdigit() else 0):
        r = seen.get(i)
        ours = ALERT_CODES.get(i, {}).get("title", "-")
        if r:
            flag = "" if ours == r["title"] else "   <-- differs" if ours != "-" else "   <-- missing"
            print(f"{i:>5}  {r['count']:>4}  {str(r['severity']):9} {str(r['title'])[:42]:42} {ours}{flag}")
        else:
            print(f"{i:>5}  {'0':>4}  {'':9} {'(not seen)':42} {ours}")
    print("\nTexts:")
    for i in sorted(seen, key=lambda x: int(x) if x.isdigit() else 0):
        print(f"  {i}: {seen[i]['text']}")


if __name__ == "__main__":
    main()
