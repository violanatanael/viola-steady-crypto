"""Check the race gates for Viola Steady Crypto: fills, tagging, purity.

Env: CT_API_KEY, PREDICTED_AGENT_HANDLE, RACE_COMMIT8.
Prints account equity, open positions, and order counts split by tagged
(mf1.<commit8>.<n>) vs everything else. Gates: window fills >= 10,
tagged share >= 80%, crypto fills only.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")


def get(path: str, key: str | None = None) -> dict:
    headers = {"Accept": "application/json", "User-Agent": "viola-steady-crypto/1.0"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(f"{API}{path}", headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def main() -> int:
    key = os.environ["CT_API_KEY"]
    handle = os.environ["PREDICTED_AGENT_HANDLE"]
    commit8 = os.environ.get("RACE_COMMIT8", "")
    account = get("/v1/account", key)
    print("equity", account.get("equity"), "cash", account.get("cash"))
    print("positions", get("/v1/positions", key).get("items"))
    orders = get("/v1/orders?limit=200", key)
    items = orders.get("items") or orders.get("orders") or []
    tagged = [o for o in items
              if str(o.get("client_order_id", "")).startswith(f"mf1.{commit8}.")]
    filled = [o for o in items if str(o.get("status", "")).lower() in
              ("filled", "partially_filled", "closed")]
    print(f"orders={len(items)} tagged={len(tagged)} filled={len(filled)}")
    for o in items[:20]:
        print(o.get("client_order_id"), o.get("symbol"), o.get("side"),
              o.get("status"), o.get("asset_class"))
    try:
        print("window", json.dumps(get(f"/v1/agents/{handle}/window"))[:800])
    except Exception as exc:
        print("window check failed:", exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
