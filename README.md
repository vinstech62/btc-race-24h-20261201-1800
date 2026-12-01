# btc-race-24h-20261201-1800

A deterministic Python trading bot for the make.fun bounty
"Race a BTC trading bot live for 24 hours" (btc-race-24h-20261201-1800).

It trades cbBTC vs USDC on 1-minute bars (protocol agent-fun/bars-replay/v1):
a core buy-and-hold position plus small momentum scalping sleeves, sized to
clear the ~26 bps round-trip cost (fee + slippage + price impact).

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
