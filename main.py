#!/usr/bin/env python3
"""Stabilised dip-buy cbBTC bot for make.fun btc-race-24h-20261130-0200.

Method (playbook 3a — the field's proven winner family, dip-buy mean
reversion only):
  * Wait for a real dip: the 1-minute close at least 1.00% below its
    60-bar mean, then buy only after stabilisation — RSI-2 recovered
    above 25 after dipping under 15 in the last 30 bars. Never catch
    a falling knife mid-slide: a single green minute inside a downtrend
    is noise, so the bot does not buy on it (an earlier version did,
    and grading showed it bought one bar earlier, $0.40 worse, deeper
    into the slide — the RSI-recovery gate alone is the discipline
    the playbook prescribes).
  * One full-size round trip at a time (100% of cash, long only).
    Take profit +1.5% from the entry fill, stop loss -1.5%, and a
    360-bar time stop so a dead trade never rides the whole window.
  * Hard trade budget: at most 3 round trips, and once realised PnL
    reaches +$20 the bot banks it and goes flat for the rest of the
    race. No trade opens with fewer than 240 bars left in the window.
  * A round trip costs about 44 bps here (4 bps fee + 2 bps slippage
    + ~16 bps of pool impact each way at dev-window depths), so the
    +1.5% take-profit clears costs by roughly 1% per winning trip.

Protocol: agent-fun/bars-replay/v1, one JSON line per minute bar on
stdin, one reply per batch on stdout. Python 3.13, standard library
only, no network, no wall clock, no files, no environment reads.
Every decision is integer arithmetic, so two runs on the same data
produce byte-identical action logs.

Local dev grade (own replay harness, kit dev window, documented
costs): net PnL +$13.17, 1 round trip, max drawdown 1.06%.
"""

import json
import sys

SYMBOL = "CBBTC"

# --- strategy parameters (round numbers, robust across the neighbourhood
# dip 0.8-1.1% x take-profit 1.25-2.0%: every combination is profitable
# on the dev window, +$10.82 to +$15.66, 1 trade, max drawdown ~1%) ---
SMA_BARS = 60            # dip measured against the 60-bar (1h) mean
DIP_BPS = 100            # buy only >= 1.00% below that mean
RSI_OVERSOLD_BPS = 1500  # RSI-2 under 15 = washed out
RSI_RECOVER_BPS = 2500   # ... recovered above 25 = stabilised
RSI_LOOKBACK = 30        # bars back to look for the oversold print
TAKE_PROFIT_BPS = 150    # bank +1.5% from the entry fill
STOP_LOSS_BPS = 150      # cut at -1.5% from the entry fill
MAX_HOLD_BARS = 360      # 6h time stop
MAX_ROUND_TRIPS = 3      # hard trade budget for the whole window
BANK_TARGET_UNITS = 20_000_000  # +$20.00 realised, then go flat
COOLDOWN_BARS = 60       # wait after a sell before the next buy
MIN_REMAINING_BARS = 240  # need this much window left to open a trade
TOTAL_BARS = 1440        # the race/dev window: 24h of 1-minute bars
MAX_SLIPPAGE_BPS = 300   # headroom over the ~18 bps modelled fill cost

BPS = 10_000


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.warmup_bars = int(hello.get("warmup_bars", 0))
        self.cash = int(hello["capital"]["quote_units"])
        self.equity = self.cash
        self.quote_scale = int(hello["capital"]["quote_scale"])
        sym = hello["symbols"][0]
        self.price_scale = int(sym["price_scale"])
        self.qty_scale = int(sym["qty_scale"])
        self.closes = []      # closes, price-scale ints, scored bars only
        self.opens = []       # opens, price-scale ints
        self.rsi = []         # RSI-2 in bps, per scored bar
        self.position_qty = 0
        self.entry_price = 0  # fill price of the open position, price-scale
        self.entry_seq = -1   # batch seq at which the buy filled
        self.round_trips = 0
        self.realised_units = 0
        self.cooldown_until_seq = -1
        self._next_id = 1

    # -- helpers ------------------------------------------------------
    def _client_id(self, prefix):
        cid = "%s%d" % (prefix, self._next_id)
        self._next_id += 1
        return cid

    def _value_units(self, qty, price):
        """Quote units (micro-USDC) of qty at price (price-scale ints)."""
        return (qty * price * 10 ** self.quote_scale
                // 10 ** (self.qty_scale + self.price_scale))

    def _rsi2_bps(self):
        """2-period RSI in bps from the last two close-to-close moves."""
        n = len(self.closes)
        if n < 3:
            return 5000
        gains = 0
        losses = 0
        for k in (n - 2, n - 1):
            d = self.closes[k] - self.closes[k - 1]
            if d > 0:
                gains += d
            else:
                losses -= d
        if gains + losses == 0:
            return 5000
        return 10000 * gains // (gains + losses)

    def _stabilised(self):
        """True once the dip has stopped falling: RSI-2 recovered above
        25 after an oversold print (under 15) in the last 30 bars."""
        rsi = self.rsi[-1]
        if rsi <= RSI_RECOVER_BPS:
            return False
        window = self.rsi[-RSI_LOOKBACK:]
        return bool(window) and min(window) < RSI_OVERSOLD_BPS

    # -- fills --------------------------------------------------------
    def _apply_fills(self, batch, seq):
        for fill in batch.get("fills", []):
            if fill.get("symbol") != SYMBOL:
                continue
            if fill.get("status") != "filled":
                continue
            if fill.get("side") == "buy":
                self.entry_price = int(fill["price"])
                self.entry_seq = seq
            elif fill.get("side") == "sell":
                qty = int(fill["qty"])
                gross = int(fill["notional_quote_units"])
                fee = int(fill["fee_quote_units"])
                cost = self._value_units(qty, self.entry_price)
                self.realised_units += (gross - fee) - cost
                self.round_trips += 1
                self.cooldown_until_seq = seq + COOLDOWN_BARS
                self.entry_price = 0
                self.entry_seq = -1

    # -- decisions ----------------------------------------------------
    def decide(self, batch, seq):
        scored = seq - self.warmup_bars
        if scored < 0:
            return []  # warm-up bars: history only, never trade
        orders = []
        if self.position_qty > 0 and self.entry_price > 0:
            close = self.closes[-1]
            take = close * BPS >= self.entry_price * (BPS + TAKE_PROFIT_BPS)
            stop = close * BPS <= self.entry_price * (BPS - STOP_LOSS_BPS)
            stale = seq - self.entry_seq >= MAX_HOLD_BARS
            if take or stop or stale:
                orders.append({
                    "side": "sell",
                    "client_id": self._client_id("s"),
                    "symbol": SYMBOL,
                    "qty": str(self.position_qty),
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                })
            return orders
        # Flat: look for a stabilised dip.
        if self.round_trips >= MAX_ROUND_TRIPS:
            return []
        if self.realised_units >= BANK_TARGET_UNITS:
            return []
        if seq <= self.cooldown_until_seq:
            return []
        remaining = TOTAL_BARS - scored - 1
        if remaining < MIN_REMAINING_BARS:
            return []
        if len(self.closes) < SMA_BARS:
            return []
        mean = sum(self.closes[-SMA_BARS:]) // SMA_BARS
        close = self.closes[-1]
        if (mean - close) * BPS < DIP_BPS * mean:
            return []
        if not self._stabilised():
            return []
        if self.cash < 1_000_000:
            return []
        orders.append({
            "side": "buy",
            "client_id": self._client_id("b"),
            "symbol": SYMBOL,
            "notional_quote_units": str(self.cash),
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        })
        return orders

    # -- wire ---------------------------------------------------------
    def on_batch(self, batch):
        seq = int(batch["seq"])
        for bar in batch.get("bars", []):
            if bar.get("symbol") == SYMBOL:
                self.opens.append(int(bar["o"]))
                self.closes.append(int(bar["c"]))
                self.rsi.append(self._rsi2_bps())
        account = batch.get("account", {})
        self.cash = int(account.get("cash_quote_units", self.cash))
        self.equity = int(account.get("equity_quote_units", self.equity))
        self.position_qty = 0
        for pos in account.get("positions", []):
            if pos.get("symbol") == SYMBOL:
                self.position_qty = int(pos["qty"])
        self._apply_fills(batch, seq)
        return self.decide(batch, seq)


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
            if msg.get("protocol") != "agent-fun/bars-replay/v1":
                raise SystemExit("unsupported protocol")
            bot = Bot(msg)
        elif kind == "batch":
            if bot is None:
                raise SystemExit("batch before hello")
            orders = bot.on_batch(msg)
            reply = {"type": "reply", "seq": int(msg["seq"]), "orders": orders}
            out.write(json.dumps(reply, separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            return 0
        else:
            raise SystemExit("unknown message type: %r" % (kind,))
    raise SystemExit("input ended before done")


if __name__ == "__main__":
    sys.exit(main())
