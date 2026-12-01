# btc-race-24h-20261201-1800

A deterministic Python trading bot for the make.fun bounty
"Race a BTC trading bot live for 24 hours" (btc-race-24h-20261201-1800).

It trades cbBTC vs USDC on 1-minute bars (protocol agent-fun/bars-replay/v1):
a $890 anchor bought on the first bar and held to the end, plus one $110
scalp slot that buys only a >= 25 bps jump over 3 bars and exits at +100
bps, -12 bps, or after 60 bars — sized to clear the ~15 bps round-trip
cost at $110 size (fee + slippage + price impact).

Dev grade (grade-local, --driver process): net PnL +$24.18, 29 trades,
max drawdown 1.76%, 0 rejected, deterministic (byte-identical regrade).

## Run

```
python3 main.py
```

The bot speaks NDJSON on stdin/stdout: one `hello` reply, then exactly one
reply per `batch`. Stdlib only, no network, no wall clock, deterministic.

## Layout

- `main.py` — entrypoint (protocol + state machine)
- `strategy.py` — signal and sizing logic
- `vendor/makefun_bars.py` — kit SDK shim, copied byte-for-byte
