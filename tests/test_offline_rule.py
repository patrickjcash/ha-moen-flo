"""
Check the integration's "monitor is offline" rule against live Moen data.

Moen's `connected` flag can stick at false after a reconnect while the monitor
keeps reporting. Up to 2.5.1 the integration trusted that flag alone, so live
readings went unavailable. The rule since 2.5.2b1 (entity.device_is_offline):

    offline = connected is False AND the last water reading is missing or
              older than WATER_READING_MAX_AGE

What it does:
  1. Runs the flag-only rule and the integration's rule on made-up cases (real outage, stuck flag, edges).
  2. Reads each monitor's shadow and shows both verdicts.
  3. Waits for each monitor to report a NEW water reading. That proves it is
     online without relying on either rule, so the verdicts can be judged.
     Home Assistant's own polling triggers the readings (every ~5 min when
     idle); the wait ends as soon as every monitor has reported.

Read-only: sends no device commands (only shadow/get). The integration's rule
is loaded from its source, so this tests the real code.

USAGE:
    .venv/bin/python tests/test_offline_rule.py [--wait 340]

Requires .env with MOEN_USERNAME and MOEN_PASSWORD, and the HA integration
running. Exit code: 0 pass, 1 a check failed, 2 inconclusive.
"""

import argparse
import ast
import asyncio
import importlib
import json
import os
import sys
import time
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import aiohttp
from dotenv import load_dotenv

ROOT = Path(__file__).parent.parent
SRC = ROOT / "custom_components" / "moen_sump_pump"
load_dotenv(ROOT / ".env")

# Import api.py and const.py without running __init__.py, which needs Home Assistant.
_pkg = types.ModuleType("moen_src")
_pkg.__path__ = [str(SRC)]
sys.modules["moen_src"] = _pkg
api = importlib.import_module("moen_src.api")


def load_from_source(path, names, extra=None):
    """Return the named top-level functions/constants without importing the file."""
    tree = ast.parse(path.read_text())
    keep = [
        node for node in tree.body
        if (isinstance(node, ast.FunctionDef) and node.name in names)
        or (isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) in names)
    ]
    scope = {"Any": Any, "datetime": datetime, "timezone": timezone, **(extra or {})}
    exec(compile(ast.Module(keep, []), str(path), "exec"), scope)
    return [scope[name] for name in names]


(MAX_AGE,) = load_from_source(SRC / "const.py", ["WATER_READING_MAX_AGE"])
(integration_rule,) = load_from_source(
    SRC / "entity.py", ["device_is_offline"], {"WATER_READING_MAX_AGE": MAX_AGE}
)


def flag_only_rule(device_data):
    """The rule up to 2.5.1: trust Moen's flag."""
    return device_data.get("info", {}).get("connected") is False


def verdict(offline):
    return "offline" if offline else "online"


def check_cases():
    now = datetime.now(timezone.utc)
    cases = [  # name, connected, reading age (s), expected offline
        ("normal", True, 60, False),
        ("stuck flag, fresh reading", False, 60, False),
        ("stuck flag, one slow poll", False, 330, False),
        ("just under the age limit", False, MAX_AGE - 5, False),
        ("just past the age limit", False, MAX_AGE + 1, True),
        ("real outage, a week old", False, 7 * 86400, True),
        ("flag false, no reading time", False, None, True),
        ("flag true, old reading", True, 7 * 86400, False),
        ("flag missing, fresh reading", None, 60, False),
    ]
    print(f"1. Made-up cases (age limit {MAX_AGE}s)")
    ok = True
    for name, connected, age, expected in cases:
        data = {
            "info": {"connected": connected},
            "last_reported": None if age is None else now - timedelta(seconds=age),
        }
        got = integration_rule(data)
        ok &= got == expected
        print(f"   {'PASS' if got == expected else 'FAIL'}  {name:<30}"
              f"flag only={verdict(flag_only_rule(data)):<8} integration={verdict(got)}")
    return ok


def watch_metadata(mqtt_client):
    """Record per-field write times from full shadow responses."""
    times = {}
    original = mqtt_client._on_shadow_message

    def wrapper(topic, payload, **kwargs):
        if topic.endswith("/get/accepted"):
            meta = json.loads(payload).get("metadata", {}).get("reported", {})
            times.update({
                field: value["timestamp"] for field, value in meta.items()
                if isinstance(value, dict) and "timestamp" in value
            })
        original(topic=topic, payload=payload, **kwargs)

    mqtt_client._on_shadow_message = wrapper
    return times


async def wait_until(condition, seconds):
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        await asyncio.sleep(0.5)
    return condition()


async def check_monitor(client, device, wait):
    """Return (report lines, True pass / False fail / None inconclusive)."""
    out = [f"\n   {device.get('nickname')}"]
    mqtt_client = client.create_mqtt_client(device["clientId"])
    if mqtt_client is None:
        return out + ["     INCONCLUSIVE: MQTT libraries missing"], None
    times = watch_metadata(mqtt_client)
    try:
        if not await mqtt_client.connect():
            return out + ["     INCONCLUSIVE: MQTT connection failed"], None
        await mqtt_client.request_shadow()
        if not await wait_until(lambda: "crockTofDistance" in times and mqtt_client.last_shadow_data, 10):
            return out + ["     INCONCLUSIVE: no shadow with a reading time"], None

        def snapshot():
            return {
                "info": {"connected": mqtt_client.last_shadow_data.get("connected")},
                "last_reported": mqtt_client.last_reading_time,
            }

        def show(label, data):
            age = (datetime.now(timezone.utc) - data["last_reported"]).total_seconds()
            out.append(f"     {label}: connected={data['info']['connected']}, "
                       f"reading {data['last_reported'].astimezone():%H:%M:%S} ({age:.0f}s old), "
                       f"distance {mqtt_client.last_shadow_data.get('crockTofDistance')} mm")

        first = snapshot()
        show("start", first)
        for field in ("connected", "wifiRssi"):
            if field in times:
                out.append(f"     {field} last written {datetime.fromtimestamp(times[field]):%b %d %H:%M:%S}")

        started = time.monotonic()
        alive = await wait_until(
            lambda: mqtt_client.last_reading_time > first["last_reported"], wait)
        waited = time.monotonic() - started
        last = snapshot()
        show("end  ", last)
        old_rule, new_rule = flag_only_rule(last), integration_rule(last)
        out.append(f"     flag only: {verdict(old_rule)}   integration: {verdict(new_rule)}")
        if not alive:
            return out + [f"     INCONCLUSIVE: no new reading in {waited:.0f}s"], None
        out.append(f"     new reading after {waited:.0f}s, so the monitor is online")
        out.append(f"     flag only {'WRONG' if old_rule else 'right'}, "
                   f"integration {'WRONG' if new_rule else 'right'}")
        return out, not new_rule
    finally:
        await mqtt_client.disconnect()


async def check_live(wait):
    print(f"\n2. Live monitors (waiting up to {wait}s for a new reading)", flush=True)
    async with aiohttp.ClientSession() as session:
        client = api.MoenFloNABClient(os.environ["MOEN_USERNAME"], os.environ["MOEN_PASSWORD"], session)
        await client.authenticate()
        devices = [d for d in await client.get_devices() if d.get("deviceType") == "NAB"]
        results = await asyncio.gather(*(check_monitor(client, d, wait) for d in devices))
    for lines, _ in results:
        print("\n".join(lines))
    return [result for _, result in results]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wait", type=int, default=340, help="max seconds to wait for new readings")
    args = parser.parse_args()
    cases_ok = check_cases()
    live = asyncio.run(check_live(args.wait))
    if not cases_ok or False in live:
        print("\nRESULT: FAIL")
        return 1
    if not live or None in live:
        print("\nRESULT: INCONCLUSIVE")
        return 2
    print("\nRESULT: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
