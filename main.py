"""BTC anchor-and-scalp bot: protocol agent-fun/bars-replay/v1.

Reads NDJSON batches (one closed 1-minute cbBTC bar per batch) on stdin and
answers every batch with exactly one reply echoing its seq. All trading
logic lives in strategy.py: a $890 anchor bought on the first bar and held
to the end, plus one $110 scalp slot that buys only a >= 25 bps jump over
3 bars and exits at +100 bps, -12 bps, or after 60 bars. This file only
owns the wire, via the vendored kit SDK shim under vendor/ (byte-identical
copy, excluded from authorship).

Run as: python3 -P -s main.py
"""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.join(_HERE, "vendor"))

import makefun_bars  # noqa: E402  (vendored kit shim)
from strategy import Trader  # noqa: E402

BOT = Trader()


def on_hello(state):
    # Fail fast if the universe does not carry the symbol this bot trades;
    # otherwise the first batch would silently do nothing for 1,440 bars.
    if "CBBTC" not in state.symbols:
        raise makefun_bars.ProtocolError("hello carries no CBBTC symbol")


def on_batch(state, batch):
    # Fold the fills of the orders sent on the previous batch first, so
    # slot entries are the actual fill prices the harness reports.
    BOT.apply_fills(batch.get("fills"), state.seq)
    return BOT.plan(state, batch)


if __name__ == "__main__":
    makefun_bars.run(on_batch, on_hello=on_hello)
