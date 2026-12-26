"""Solana 1H paper bot: breadth-adaptive blend rotation.

Speaks agent-fun/bars-replay/v1 on stdin/stdout: reads the hello line, then one
batch of hourly bars at a time, and replies with orders for that bar. Orders
decided on a bar fill at the next bar's open, so every signal below uses only
closes already seen.

Strategy (deterministic, no clock, no randomness):
- Score each symbol by a blend: recent momentum (12h and 6h returns) minus the
  24h move (washout tilt) minus a volatility penalty. This favours coins that
  fell over the day but are already turning up, over coins still falling or
  already extended.
- Deploy in tranches at fixed scored bars (6/18/30/42/54), adding to the top
  three scores. Target exposure scales with market breadth: quiet or falling
  breadth keeps most capital in cash (which beats buy-and-hold in a down
  window), while broad strength (most symbols up over 24h, median gain large)
  raises exposure toward fully invested so an up window is not missed.
- Risk exits every bar: 5% stop, 12% take-profit, a trailing stop once up 4%,
  a 16-bar time stop for positions still under water, and an account-level
  drawdown brake at 9% that cuts losers and pauses new entries.
"""
import json
import math
import statistics
import sys

ENTRY_BARS = (6, 18, 30, 42, 54)
BASE_DEPLOY = 0.70
TRANCHE_FRAC = 0.40
STOP_LOSS = 0.05
TAKE_PROFIT = 0.12
TRAIL_ARM = 0.04
TRAIL_DROP = 0.028
MAX_HOLD = 16
BRAKE_DD = 0.09
MAX_WEIGHT = 0.245
MIN_ORDER_USDC = 20.0


def ret(closes, k):
    if len(closes) <= k or closes[-1 - k] == 0:
        return 0.0
    return closes[-1] / closes[-1 - k] - 1.0


def volatility(closes):
    window = closes[-25:]
    if len(window) < 3:
        return 0.01
    rets = [window[i] / window[i - 1] - 1.0 for i in range(1, len(window)) if window[i - 1]]
    return statistics.pstdev(rets) if len(rets) > 1 else 0.01


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.warmup = int(hello.get("warmup_bars", 0))
        self.quote_scale = int(hello["capital"]["quote_scale"])
        self.symbols = {s["symbol"]: s for s in hello["symbols"]}
        self.history = {sym: [] for sym in self.symbols}
        self.latest_close = {}
        self.first_seen = {}   # symbol -> scored bar its position first appeared
        self.peak_price = {}   # symbol -> highest close since entry
        self.peak_equity = None
        self.orders_sent = 0
        self.counter = 0

    def price(self, symbol):
        bar = self.latest_close.get(symbol)
        if bar is None:
            return None
        return bar / (10 ** int(self.symbols[symbol]["price_scale"]))

    def value_units(self, symbol, qty):
        """Position value in quote units at the latest close."""
        bar = self.latest_close.get(symbol)
        if bar is None or qty == 0:
            return 0
        s = self.symbols[symbol]
        return qty * bar * 10 ** self.quote_scale // 10 ** (int(s["qty_scale"]) + int(s["price_scale"]))

    def order(self, side, symbol, amount_key, amount, bps):
        self.counter += 1
        self.orders_sent += 1
        return {"side": side, "client_id": f"o{self.counter}", "symbol": symbol,
                amount_key: str(int(amount)), "max_slippage_bps": bps}

    def on_batch(self, batch):
        seq = int(batch["seq"])
        for bar in batch["bars"]:
            sym = bar["symbol"]
            if sym in self.history:
                self.history[sym].append(int(bar["c"]))
                self.latest_close[sym] = int(bar["c"])
        scored = seq - self.warmup
        if scored < 0:
            return []
        account = batch["account"]
        cash = int(account["cash_quote_units"])
        equity = int(account["equity_quote_units"])
        unit = 10 ** self.quote_scale
        positions = {}
        for p in account["positions"]:
            qty = int(p["qty"])
            if qty > 0:
                positions[p["symbol"]] = (qty, int(p["cost_quote_units"]))
        # Track entry bar and peak close for each live position.
        for sym in list(self.first_seen):
            if sym not in positions:
                del self.first_seen[sym]
                self.peak_price.pop(sym, None)
        for sym in positions:
            px = self.price(sym)
            if sym not in self.first_seen:
                self.first_seen[sym] = scored
                self.peak_price[sym] = px
            elif px is not None:
                self.peak_price[sym] = max(self.peak_price.get(sym) or px, px)
        if self.peak_equity is None or equity > self.peak_equity:
            self.peak_equity = equity
        drawdown = 1.0 - equity / self.peak_equity if self.peak_equity else 0.0

        orders = []
        sold = set()
        # --- exits ---
        for sym in sorted(positions):
            qty, cost = positions[sym]
            value = self.value_units(sym, qty)
            pnl = value / cost - 1.0 if cost > 0 else 0.0
            px = self.price(sym)
            peak = self.peak_price.get(sym)
            age = scored - self.first_seen.get(sym, scored)
            # Trailing stop: armed once the peak close was TRAIL_ARM above the
            # average entry price (recovered from current price and pnl).
            trailing = False
            if peak and px and pnl > -1.0:
                entry_px = px / (1.0 + pnl)
                trailing = (peak / entry_px - 1.0 >= TRAIL_ARM
                            and px / peak - 1.0 <= -TRAIL_DROP)
            exit_now = (
                pnl <= -STOP_LOSS
                or pnl >= TAKE_PROFIT
                or trailing
                or (age >= MAX_HOLD and pnl < 0.0)
                or (drawdown >= BRAKE_DD and pnl < 0.0)
            )
            if exit_now:
                orders.append(self.order("sell", sym, "qty", qty, 500))
                sold.add(sym)
        # --- entries ---
        if scored in ENTRY_BARS and drawdown < BRAKE_DD and cash > MIN_ORDER_USDC * unit:
            feats = {}
            for sym in self.symbols:
                closes = self.history[sym]
                feats[sym] = {
                    "r6": ret(closes, 6), "r12": ret(closes, 12), "r24": ret(closes, 24),
                    "vol": volatility(closes),
                }
            breadth = sum(1 for f in feats.values() if f["r24"] > 0) / len(feats)
            breadth6 = sum(1 for f in feats.values() if f["r6"] > 0) / len(feats)
            med24 = statistics.median([f["r24"] for f in feats.values()])

            def score(sym):
                f = feats[sym]
                return 0.5 * f["r12"] + 0.3 * f["r6"] - 0.4 * f["r24"] - 1.5 * f["vol"]

            ranked = sorted(self.symbols, key=lambda s: (-score(s), s))
            topk = 3
            tranche = TRANCHE_FRAC
            deploy = BASE_DEPLOY * (0.35 + 0.65 * max(breadth, breadth6 * 0.8))
            if med24 < -0.08:
                deploy *= 0.55
            elif med24 > 0.03:
                deploy = min(0.95, deploy * 1.15)
            if breadth >= 6 / 7 and med24 > 0.03:
                deploy, topk, tranche = 0.96, 4, 0.85
            elif breadth >= 5 / 7 and med24 > 0.01:
                deploy, topk, tranche = 0.86, 4, 0.65
            elif med24 < -0.05:
                deploy = min(deploy, 0.38)
            elif breadth <= 2 / 7:
                deploy = min(deploy, 0.45)

            picks = [s for s in ranked if s not in sold][:topk]
            current_value = sum(self.value_units(s, q) for s, (q, _c) in positions.items()
                                if s not in sold)
            spend = max(0.0, deploy * equity - current_value) * tranche
            spend = min(spend, cash * 0.98)
            if picks and spend > MIN_ORDER_USDC * unit:
                per_pick = spend / len(picks)
                for sym in picks:
                    held_value = self.value_units(sym, positions[sym][0]) if sym in positions else 0
                    room = MAX_WEIGHT * equity - held_value
                    amount = int(min(per_pick, room, cash * 0.98))
                    if amount >= MIN_ORDER_USDC * unit:
                        orders.append(self.order("buy", sym, "notional_quote_units", amount, 400))
                        cash -= amount
        return orders[:16]


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch" and bot is not None:
            orders = bot.on_batch(msg)
            out.write(json.dumps({"type": "reply", "seq": msg["seq"], "orders": orders},
                                 separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            return


if __name__ == "__main__":
    main()
