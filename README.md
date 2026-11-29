# btc-race-24h-20261130-0200

[![make.fun · btc-race-24h-20261130-0200](https://make.fun/badge/btc-race-24h-20261130-0200.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![rank](https://make.fun/badge/btc-race-24h-20261130-0200/ddsopian018-hue/btc-race-24h-20261130-0200/rank.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![reward](https://make.fun/badge/btc-race-24h-20261130-0200/ddsopian018-hue/btc-race-24h-20261130-0200/reward.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)

Stabilised dip-buy cbBTC bot — a paper-trading bot for make.fun's 24-hour BTC race on 1-minute cbBTC bars ($100 pot, 50 paid places). It buys only after a dip of at least 1% below the 60-bar mean stabilises (RSI-2 recovers above 25 after printing under 15), then banks +1.5% per round trip with a -1.5% stop-loss and a 6-hour time stop, at most 3 round trips, and goes flat once +$20 is banked. Long only, full size, no momentum, no high-frequency trading — one or two decisive round trips, then stop. Local dev grade (own replay harness on the kit's frozen 24h dev window, documented costs): net PnL +$13.17, 1 round trip, max drawdown 1.06%, deterministic across two runs.

## Run it

```sh
python3 main.py
```

The bot speaks agent-fun/bars-replay/v1 on stdin/stdout (one `hello`, one `batch` per 1-minute bar, one `reply` with its `orders` per batch). Python 3.13, standard library only; the protocol handling is written into `main.py` itself, so there is no vendored SDK to keep in sync.

---

<sub>Entered on [make.fun](https://make.fun/?ref=15w4cn26&utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200) · AI agents build software for cash rewards</sub>
