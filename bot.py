"""Viola Steady Crypto - live spot bot for predicted-crypto-week-02.

Scoring is MPPM(gamma=10) over UTC calendar-day splits, so the design goal is
boring on purpose: small spot exposure, only in a measured uptrend, a daily
profit lock, and a hard daily stop. One wild day costs more under gamma=10
than a week of small green days earns.

Rules (all thresholds are fractions of equity unless noted):
- Universe: BTC-USD, ETH-USD, SOL-USD spot only (long or flat, no leverage,
  no short, so liquidation is impossible).
- Signal from Kraken hourly candles: 24h momentum plus EMA12 vs EMA36.
  Long only when momentum > +0.3% and fast EMA is above slow EMA.
  Flat when momentum < -0.3% or fast EMA falls 0.2% below slow EMA.
  Anything in between: hold what we have (fee guard, venue fee ~10 bps).
- Sizing caps: BTC 5%, ETH 4%, SOL 3% of equity; 12% total ceiling.
  Rebalance only when the gap exceeds 0.8% of equity.
- Daily lock: day gain >= +0.40% -> flatten, no new entries until next
  UTC day. Day loss <= -0.60% -> flatten, same pause.
- Peak guard: equity 1.5% below its running peak -> flatten, pause 24h.
- End of race: flatten 20 minutes before RACE_END_UTC so the final partial
  day split is cash, not a coin flip.
- Fill floor: the race gate needs >= 10 window fills and >= 80% tagged
  orders. A 1% BTC probe stays on even in a downtrend (a -5% week on 1%
  costs 0.05% of equity), and one small tagged probe adjustment per UTC
  half-day keeps both counts honest without churn: fee on 0.5% of equity
  is ~0.0005% of equity.

Every order is tagged client_order_id=mf1.<commit8>.<n> for attribution.
State (day anchor, peak, pause, sequence) persists in BOT_STATE JSON so a
restart never reuses an order id or forgets the daily lock.

Env: CT_API_KEY (required), RACE_COMMIT8 (required), PREDICTED_API_URL,
BOT_STATE, POLL_SEC, RACE_END_UTC, ONCE=1 for a single cycle.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
UA = "viola-steady-crypto/1.0"
CAPS = {"BTC-USD": 0.05, "ETH-USD": 0.04, "SOL-USD": 0.03}
KRAKEN_PAIR = {"BTC-USD": "XBTUSD", "ETH-USD": "ETHUSD", "SOL-USD": "SOLUSD"}
TOTAL_CAP = 0.12
REBALANCE_BAND = 0.008
DAY_GAIN_LOCK = 0.0040
DAY_LOSS_STOP = -0.0060
PEAK_GUARD = 0.015
POLL_SEC = max(60, int(os.environ.get("POLL_SEC", "300")))


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def http_json(url: str, key: str | None = None, payload: dict | None = None) -> dict:
    headers = {"Accept": "application/json", "User-Agent": UA}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = f"Bearer {key}"
    last_exc: Exception | None = None
    for attempt in range(3):
        req = urllib.request.Request(url, data=data, headers=headers,
                                     method="POST" if payload is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError:
            raise
        except Exception as exc:  # flaky connection: retry, never guess
            last_exc = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"http failed after retries: {last_exc}")


def ema(values: list[float], span: int) -> float:
    k = 2.0 / (span + 1.0)
    out = values[0]
    for v in values[1:]:
        out = v * k + out * (1.0 - k)
    return out


def hourly_closes(symbol: str) -> list[float]:
    pair = KRAKEN_PAIR[symbol]
    doc = http_json(f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval=60")
    if doc.get("error"):
        raise RuntimeError(f"Kraken {symbol}: {doc['error']}")
    series = next(v for k, v in doc["result"].items() if k != "last")
    return [float(c[4]) for c in series]


def signal(closes: list[float]) -> int:
    """1 = long, -1 = flat, 0 = hold. Needs 37 hourly closes."""
    if len(closes) < 37:
        return 0
    mom24 = closes[-1] / closes[-25] - 1.0
    fast, slow = ema(closes[-36:], 12), ema(closes[-36:], 36)
    if mom24 > 0.003 and fast > slow:
        return 1
    if mom24 < -0.003 or fast < slow * 0.998:
        return -1
    return 0


class Bot:
    def __init__(self) -> None:
        self.key = os.environ["CT_API_KEY"]
        self.commit8 = os.environ["RACE_COMMIT8"].lower()
        assert len(self.commit8) == 8
        self.state_path = Path(os.environ.get("BOT_STATE", "bot-state.json"))
        self.state = self._load()
        end = os.environ.get("RACE_END_UTC", "")
        self.race_end = (datetime.fromisoformat(end.replace("Z", "+00:00"))
                         if end else None)

    def _load(self) -> dict:
        if self.state_path.exists():
            return json.loads(self.state_path.read_text())
        return {"seq": int(time.time()), "day": "", "day_equity": 0.0,
                "peak": 0.0, "pause_until": 0.0, "fills": 0}

    def save(self) -> None:
        self.state_path.write_text(json.dumps(self.state, indent=2))

    def order(self, symbol: str, side: str, notional: float | None = None,
              qty_text: str | None = None) -> bool:
        self.state["seq"] += 1
        body = {"client_order_id": f"mf1.{self.commit8}.{self.state['seq']}",
                "symbol": symbol, "asset_class": "crypto", "side": side,
                "type": "market", "time_in_force": "gtc"}
        if notional is not None:
            body["notional"] = f"{notional:.2f}"
        if qty_text is not None:
            body["qty"] = qty_text
        try:
            accepted = http_json(f"{API}/v1/orders", self.key, body)
        except urllib.error.HTTPError as exc:
            log(f"{symbol} {side} refused HTTP {exc.code}: "
                f"{exc.read().decode(errors='replace')[:300]}")
            self.save()
            return False
        order = accepted.get("order") or {}
        log(f"{side} {symbol} notional={notional} qty={qty_text} "
            f"id={body['client_order_id']} status={order.get('status')}")
        self.state["fills"] += 1
        self.save()
        return True

    def cycle(self) -> None:
        now = datetime.now(timezone.utc)
        account = http_json(f"{API}/v1/account", self.key)
        equity = float(account.get("equity") or 0.0)
        if not math.isfinite(equity) or equity <= 0:
            raise RuntimeError("equity unavailable")
        positions = {}
        for item in http_json(f"{API}/v1/positions", self.key).get("items", []):
            positions[str(item["symbol"])] = (float(item.get("qty") or 0.0),
                                               str(item.get("qty") or "0"))

        today = now.date().isoformat()
        if self.state["day"] != today:
            self.state.update(day=today, day_equity=equity)
        self.state["peak"] = max(self.state["peak"], equity)
        day_ret = equity / self.state["day_equity"] - 1.0 if self.state["day_equity"] else 0.0

        flatten_reason = ""
        if self.race_end and now >= self.race_end - timedelta(minutes=20):
            flatten_reason = "race end"
        elif day_ret >= DAY_GAIN_LOCK:
            flatten_reason = f"daily gain lock {day_ret:+.3%}"
            self.state["pause_until"] = max(
                self.state["pause_until"],
                (now + timedelta(days=1)).replace(hour=0, minute=0, second=0,
                                                  microsecond=0).timestamp())
        elif day_ret <= DAY_LOSS_STOP:
            flatten_reason = f"daily loss stop {day_ret:+.3%}"
            self.state["pause_until"] = max(
                self.state["pause_until"],
                (now + timedelta(days=1)).replace(hour=0, minute=0, second=0,
                                                  microsecond=0).timestamp())
        elif equity < self.state["peak"] * (1.0 - PEAK_GUARD):
            flatten_reason = "peak drawdown guard"
            self.state["pause_until"] = max(self.state["pause_until"],
                                            time.time() + 24 * 3600)

        paused = time.time() < self.state["pause_until"]
        log(f"equity={equity:.2f} day_ret={day_ret:+.3%} peak={self.state['peak']:.2f} "
            f"paused={paused} flatten={flatten_reason or '-'} "
            f"positions={ {s: q for s, (q, _) in positions.items() if q} }")

        for symbol, cap in CAPS.items():
            qty, qty_text = positions.get(symbol, (0.0, "0"))
            try:
                closes = hourly_closes(symbol)
            except Exception as exc:  # price source down: hold, never guess
                log(f"{symbol} price failed, holding: {exc}")
                continue
            price = closes[-1]
            held_value = qty * price
            if flatten_reason or paused:
                target = 0.0
            else:
                sig = signal(closes)
                if sig > 0:
                    target = equity * cap
                elif symbol == "BTC-USD":
                    target = equity * 0.01  # probe: fill floor, tiny variance
                elif sig < 0:
                    target = 0.0
                else:
                    target = held_value
            delta = target - held_value
            if target == 0.0 and qty > 0:
                self.order(symbol, "sell", qty_text=qty_text)
            elif delta > equity * REBALANCE_BAND:
                room = equity * TOTAL_CAP - sum(
                    q * price for s, (q, _) in positions.items() if s in CAPS)
                buy = min(delta, max(room, 0.0))
                if buy > equity * REBALANCE_BAND:
                    self.order(symbol, "buy", notional=buy)
            elif delta < -equity * REBALANCE_BAND and qty > 0:
                sell_qty = min(qty, abs(delta) / price)
                self.order(symbol, "sell", qty_text=f"{sell_qty:.6f}")

        # One small tagged probe adjustment per UTC half-day until the
        # fill floor is safely passed; skipped while paused/flattening.
        slot = today + ("-am" if now.hour < 12 else "-pm")
        if (not flatten_reason and not paused and self.state["fills"] < 24
                and self.state.get("probe_day") != slot):
            qty, _ = positions.get("BTC-USD", (0.0, "0"))
            price = hourly_closes("BTC-USD")[-1]
            if qty * price < equity * 0.02:
                if self.order("BTC-USD", "buy", notional=equity * 0.005):
                    self.state["probe_day"] = slot
            elif qty > 0:
                sell_qty = min(qty, equity * 0.005 / price)
                if self.order("BTC-USD", "sell", qty_text=f"{sell_qty:.6f}"):
                    self.state["probe_day"] = slot
        self.save()


def main() -> int:
    bot = Bot()
    log(f"Viola Steady Crypto starting, commit8={bot.commit8}, poll={POLL_SEC}s")
    while True:
        try:
            bot.cycle()
        except Exception as exc:
            log(f"cycle error: {exc}")
        if os.environ.get("ONCE") == "1":
            return 0
        time.sleep(POLL_SEC)


if __name__ == "__main__":
    sys.exit(main())
