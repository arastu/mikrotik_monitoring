#!/usr/bin/env python3

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List

import requests
from requests.auth import HTTPBasicAuth


STATE_FILE = Path("/var/lib/mikrotik-monitoring/log-state.json")
LOKI_URL = os.getenv("LOKI_PUSH_URL", "http://loki:3100/loki/api/v1/push")
POLL_INTERVAL = int(os.getenv("MIKROTIK_LOG_POLL_INTERVAL", "10"))
MAX_TRACKED_IDS = int(os.getenv("MIKROTIK_LOG_MAX_TRACKED_IDS", "5000"))


def rest_session() -> requests.Session:
    session = requests.Session()
    host = os.environ["MIKROTIK_HOST"]
    scheme = os.getenv("MIKROTIK_REST_SCHEME", "http")
    port = os.getenv("MIKROTIK_REST_PORT", "80")
    session.base_url = f"{scheme}://{host}:{port}/rest"  # type: ignore[attr-defined]
    session.auth = HTTPBasicAuth(os.environ["MIKROTIK_REST_USER"], os.environ["MIKROTIK_REST_PASSWORD"])
    session.verify = os.getenv("MIKROTIK_REST_VERIFY_TLS", "false").lower() in {"1", "true", "yes", "on"}
    session.headers.update({"Content-Type": "application/json"})
    return session


def load_state() -> Dict[str, Any]:
    if not STATE_FILE.exists():
        return {"known_ids": []}
    try:
        return json.loads(STATE_FILE.read_text())
    except Exception:  # noqa: BLE001
        return {"known_ids": []}


def save_state(known_ids: List[str]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps({"known_ids": known_ids[-MAX_TRACKED_IDS:]}))


def fetch_logs(session: requests.Session) -> List[Dict[str, Any]]:
    response = session.post(
        f"{session.base_url}/log/print",  # type: ignore[attr-defined]
        data=json.dumps({".proplist": ".id,time,topics,message"}),
        timeout=10,
    )
    response.raise_for_status()
    payload = response.json()
    return payload if isinstance(payload, list) else []


def push_logs(entries: List[Dict[str, Any]]) -> None:
    if not entries:
        return
    router = os.getenv("MIKROTIK_DISPLAY_NAME", os.getenv("MIKROTIK_HOST", "mikrotik"))
    streams = []
    for entry in entries:
        streams.append(
            {
                "stream": {
                    "job": "mikrotik-rest-log",
                    "host": router,
                    "topics": str(entry.get("topics", "unknown")),
                },
                "values": [[str(time.time_ns()), str(entry.get("message", ""))]],
            }
        )
    requests.post(LOKI_URL, json={"streams": streams}, timeout=10).raise_for_status()


def main() -> int:
    session = rest_session()
    state = load_state()
    known_ids = state.get("known_ids", [])
    initialized = bool(known_ids)

    while True:
        try:
            logs = fetch_logs(session)
            current_ids = [str(item.get(".id")) for item in logs if item.get(".id")]
            if not initialized:
                known_ids = current_ids[-MAX_TRACKED_IDS:]
                save_state(known_ids)
                initialized = True
            else:
                unseen = [item for item in logs if str(item.get(".id")) not in set(known_ids)]
                if unseen:
                    push_logs(unseen)
                    known_ids.extend(str(item.get(".id")) for item in unseen if item.get(".id"))
                    known_ids = known_ids[-MAX_TRACKED_IDS:]
                    save_state(known_ids)
        except Exception:  # noqa: BLE001
            pass
        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    raise SystemExit(main())
