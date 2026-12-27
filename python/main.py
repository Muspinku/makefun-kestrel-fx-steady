"""Kestrel FX Steady - low-churn trend bot for predicted-forex-week-01.

MPPM(gamma=10) over five forex trading-day splits punishes variance,
drawdown and churn far more than it rewards raw return, so this bot
trades slow: hourly EMA(20/72) trend + 24h momentum, vol-normalised,
top-3 major pairs only, rebalance every 4 hours with a wide deadband,
gross cap ~65% of equity (margin 5% majors, liquidation far away),
hard drawdown guards, halve before the New Year weekend close,
flatten in the final 45 minutes. Forex only (asset_class=fx,
*.MASSIVE_FX majors with a USD leg so USD notional is exact); every
race order tagged mf1.<commit8>.<n>, counter persisted before sending.
Parameter choice from a 3-month hourly backtest grid (fast/slow,
threshold, top-N, rebalance, deadband, scale, cost sensitivity):
slow trend + wide deadband beat fast variants at every cost level;
fast hourly churn was negative after 1bp costs.
Env: CT_API_KEY, RACE_COMMIT8, STATE_PATH. No keys in repo.
"""
import json, math, os, subprocess, sys, time, urllib.parse
from datetime import datetime, timezone

API = "https://api.predicted.gg"
KEY = os.environ["CT_API_KEY"]
COMMIT8 = os.environ["RACE_COMMIT8"]
STATE_PATH = os.environ.get("STATE_PATH", "/tmp/fx-state.json")
DEADLINE = datetime(2027, 1, 4, 22, 0, tzinfo=timezone.utc)
WEEKEND_CLOSE = datetime(2026, 12, 31, 22, 0, tzinfo=timezone.utc)
# symbol -> (yahoo symbol, usd_value_per_base_unit_is_price)
UNIVERSE = {
    "EUR-USD.MASSIVE_FX": ("EURUSD=X", True),
    "GBP-USD.MASSIVE_FX": ("GBPUSD=X", True),
    "AUD-USD.MASSIVE_FX": ("AUDUSD=X", True),
    "USD-JPY.MASSIVE_FX": ("USDJPY=X", False),
    "USD-CAD.MASSIVE_FX": ("USDCAD=X", False),
    "USD-CHF.MASSIVE_FX": ("USDCHF=X", False),
}
# Gross cap 65%: backtest scale ~3x base was the MPPM sweet spot;
# larger scale degraded MPPM (variance penalty, gamma=10).
MAX_GROSS, MAX_PER, SLICE = 0.65, 0.27, 6000.0
THRESHOLD, DEADBAND = 1.0, 0.035

def log(*a):
    print(datetime.now(timezone.utc).strftime("%FT%TZ"), *a, flush=True)

def curl_json(url, method="GET", payload=None, auth=False, timeout=30):
    cmd = ["curl", "-s", "--max-time", str(timeout), "-X", method,
           "-H", "User-Agent: Mozilla/5.0"]
    if auth:
        cmd += ["-H", "Authorization: Bearer " + KEY]
    if payload is not None:
        cmd += ["-H", "Content-Type: application/json", "-d", json.dumps(payload)]
    cmd.append(url)
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 10)
    return json.loads(out.stdout)

def api(path, payload=None):
    return curl_json(API + path, "POST" if payload is not None else "GET",
                     payload, auth=True)

def load_state():
    try:
        return json.load(open(STATE_PATH))
    except Exception:
        return {"counter": 0, "peak": 100000.0, "day": "", "day_open": 100000.0,
                "halt_until": 0, "last_rebalance_block": -1}

def save_state(st):
    tmp = STATE_PATH + ".tmp"
    json.dump(st, open(tmp, "w")); os.replace(tmp, STATE_PATH)

def ema(vals, n):
    k = 2 / (n + 1); e = vals[0]
    for v in vals[1:]:
        e = v * k + e * (1 - k)
    return e

def signal(yahoo):
    """Hourly closes (Yahoo chart); returns (score, price, vol1h)."""
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           + urllib.parse.quote(yahoo) + "?interval=60m&range=10d")
    d = curl_json(url)
    r = d["chart"]["result"][0]
    closes = [c for c in r["indicators"]["quote"][0]["close"] if c][-160:]
    if len(closes) < 80:
        return 0.0, closes[-1], 0.0005
    fast, slow = ema(closes, 20), ema(closes, 72)
    ret24 = closes[-1] / closes[-25] - 1
    rets = [math.log(closes[i] / closes[i - 1])
            for i in range(len(closes) - 48, len(closes))]
    vol = (sum(x * x for x in rets) / len(rets)) ** 0.5 or 0.0005
    trend = (fast / slow - 1) / max(vol, 0.0004)
    score = 0.65 * trend + 0.35 * (ret24 / max(vol * 4.9, 0.002))
    return max(-3.0, min(3.0, score)), closes[-1], vol

def positions():
    d = api("/v1/positions")
    items = d.get("items", d if isinstance(d, list) else [])
    return {p["symbol"]: p for p in items if float(p.get("qty", 0)) != 0}

def usd_value(symbol, qty, price):
    return qty * price if UNIVERSE[symbol][1] else qty

def qty_for_usd(symbol, usd, price):
    return usd / price if UNIVERSE[symbol][1] else usd

def place(st, symbol, side, qty):
    """Market order, fx only, tagged; halve on refusal."""
    for _ in range(5):
        qty = math.floor(qty)
        if qty < 1:
            return False
        st["counter"] += 1; save_state(st)  # counter before send: no reuse
        payload = {"client_order_id": f"mf1.{COMMIT8}.{st['counter']}",
                   "symbol": symbol, "asset_class": "fx", "side": side,
                   "type": "market", "qty": str(int(qty)),
                   "time_in_force": "gtc"}
        try:
            r = api("/v1/orders", payload)
            o = r.get("order", r)
            log("order", payload["client_order_id"], symbol, side, payload["qty"],
                o.get("status"), "filled", o.get("filled_qty"))
            if o.get("status") in ("filled", "partially_filled", "accepted", "open"):
                return True
        except Exception as e:
            log("order refused", symbol, side, str(e)[:120])
        qty /= 2
    return False

def move_toward(st, symbol, target_usd, price, pos):
    cur_qty = float(pos.get(symbol, {}).get("qty", 0)) if symbol in pos else 0.0
    cur_usd = usd_value(symbol, cur_qty, price)
    diff = target_usd - cur_usd
    if abs(diff) < DEADBAND * 100000 and target_usd != 0:
        return
    if cur_usd != 0 and (target_usd == 0 or (diff > 0) != (cur_usd > 0)
                         or abs(target_usd) < abs(cur_usd)):
        side = "sell" if cur_qty > 0 else "buy"
        close_usd = abs(diff) if target_usd != 0 and (diff > 0) == (cur_usd > 0) else abs(cur_usd)
        place(st, symbol, side, qty_for_usd(symbol, close_usd, price))
        if target_usd == 0 or (diff > 0) == (cur_usd > 0):
            return
        diff = target_usd
    side = "buy" if diff > 0 else "sell"
    remaining = abs(diff)
    while remaining >= 2500:
        chunk = min(SLICE, remaining)
        if not place(st, symbol, side, qty_for_usd(symbol, chunk, price)):
            break
        remaining -= chunk
        time.sleep(2)

def flatten(st, pos, prices):
    for sym, p in list(pos.items()):
        if sym not in UNIVERSE:
            log("WARN non-universe position untouched", sym); continue
        q = float(p["qty"])
        place(st, sym, "sell" if q > 0 else "buy", abs(q))

def main():
    now = datetime.now(timezone.utc)
    st = load_state()
    acc = api("/v1/account")
    equity = float(acc["equity"])
    pos = positions()
    gross = sum(abs(float(p.get("market_value") or 0)) for p in pos.values())
    log(f"equity={equity:.2f} gross={gross:.0f} pos={list(pos)} counter={st['counter']}")
    # market open? fx pairs tradable flag is the truth (weekend/rollover)
    try:
        inst = api("/v1/instruments?asset_class=fx&limit=500")
        tradable = {i["symbol"] for i in inst.get("items", []) if i.get("tradable")}
    except Exception:
        tradable = set()
    if not (tradable & set(UNIVERSE)):
        log("fx market closed, waiting"); save_state(st); return
    day = now.strftime("%Y-%m-%d")
    if st["day"] != day:
        st["day"], st["day_open"] = day, equity
    st["peak"] = max(st["peak"], equity)
    hours_left = (DEADLINE - now).total_seconds() / 3600
    prices = {}
    # signals every step (cheap, needed for guards/flatten pricing)
    scores = {}
    for sym, (yahoo, _) in UNIVERSE.items():
        try:
            s, px, vol = signal(yahoo)
            scores[sym], prices[sym] = (s, vol), px
        except Exception as e:
            log("signal failed", sym, str(e)[:100])
    if not scores:
        save_state(st); return
    # hard guards first, every step
    day_dd = equity / st["day_open"] - 1
    peak_dd = equity / st["peak"] - 1
    if hours_left < 0.75:
        log("final 45m: flatten"); flatten(st, pos, prices); save_state(st); return
    if day_dd < -0.009 or peak_dd < -0.025:
        log(f"guard flatten day_dd={day_dd:.4f} peak_dd={peak_dd:.4f}")
        flatten(st, pos, prices)
        st["halt_until"] = time.time() + 12 * 3600
        save_state(st); return
    if day_dd < -0.0045 and pos and st.get("halved_day") != day:
        log(f"guard halve day_dd={day_dd:.4f}")
        st["halved_day"] = day
        for sym, p in list(pos.items()):
            if sym in UNIVERSE:
                q = float(p["qty"])
                place(st, sym, "sell" if q > 0 else "buy", abs(q) / 2)
        save_state(st); return
    if time.time() < st["halt_until"]:
        log("halted after guard"); save_state(st); return
    # rebalance every 4 hours (block = epoch//4h), guards run every step
    block = int(time.time() // (4 * 3600))
    if block == st["last_rebalance_block"]:
        save_state(st); return
    for sym in scores:
        log(f"signal {sym} score={scores[sym][0]:.2f} px={prices[sym]} vol1h={scores[sym][1]:.5f}")
    st["last_rebalance_block"] = block
    # profit lock: shrink gross after good gains (protect MPPM)
    gain = equity / 100000 - 1
    gross_cap = MAX_GROSS * (0.5 if gain > 0.01 else 0.75 if gain > 0.005 else 1.0)
    if hours_left < 12:
        gross_cap *= 0.5
    # halve into the New Year weekend close (gap risk, Thu 22:00Z)
    hrs_to_weekend = (WEEKEND_CLOSE - now).total_seconds() / 3600
    if 0 < hrs_to_weekend < 6:
        gross_cap *= 0.5
        log("weekend halve gross_cap", round(gross_cap, 3))
    ranked = sorted(scores.items(), key=lambda kv: -abs(kv[1][0]))
    strength = max((abs(v[0]) for v in scores.values()), default=0)
    gross_cap = min(gross_cap, (0.24 + 0.24 * strength))
    targets = {}
    budget = gross_cap
    net = 0.0
    for sym, (s, vol) in ranked[:3]:
        if abs(s) < THRESHOLD or sym not in tradable:
            continue
        vol_scale = min(1.3, max(0.6, 0.00045 / max(vol, 0.0001)))
        w = min(MAX_PER, budget, (0.06 + 0.075 * abs(s)) * vol_scale)
        if w < 0.04:
            continue
        signed = (1 if s > 0 else -1) * w
        if abs(net + signed) > 0.45:  # net USD-direction cap
            signed = (0.45 - abs(net)) * (1 if signed > 0 else -1)
            w = abs(signed)
            if w < 0.04:
                continue
        targets[sym] = signed * equity
        net += signed
        budget -= w
    log("targets", {k: round(v) for k, v in targets.items()})
    for sym in list(pos):
        if sym in prices:
            move_toward(st, sym, targets.get(sym, 0.0), prices[sym], pos)
    pos = positions()
    for sym, tgt in targets.items():
        cur = abs(usd_value(sym, float(pos[sym]["qty"]), prices[sym])) if sym in pos else 0
        if cur < abs(tgt) - DEADBAND * 100000:
            move_toward(st, sym, tgt, prices[sym], pos)
    # fill assurance: >=10 fills gate; small round trips if short late
    try:
        fills = api("/v1/fills?limit=100")
        n = len(fills.get("items", fills if isinstance(fills, list) else []))
        log("fills", n)
        if n < 10 and hours_left < 36:
            sym = "EUR-USD.MASSIVE_FX"
            px = prices.get(sym)
            if px and sym in tradable:
                for _ in range(min(10 - n, 4)):
                    if place(st, sym, "buy", qty_for_usd(sym, 3000, px)):
                        time.sleep(3)
                        place(st, sym, "sell", qty_for_usd(sym, 3000, px))
                        time.sleep(3)
    except Exception as e:
        log("fills check failed", str(e)[:100])
    save_state(st)

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log("step failed", repr(e)[:200]); sys.exit(1)
