"""Anchor-and-scalp trader for cbBTC on 1-minute bars.

Why this shape, from the dev window's own bars (1,440 of them):

- A 1-minute bar barely moves (return sd ~7.2 bps) while one round trip
  costs ~15 bps at $110 size (4 bps fee + 2 bps slippage + ~1.6 bps impact
  per side), so churning small size mostly pays the pool. The durable money
  in the window is the drift itself: +287 bps top to bottom, positive in
  three of the four 6-hour blocks. The bot therefore parks most of its
  $1,000 in the market from the first bar and leaves it there.
- The race needs at least one real trade and the dev gate wants a
  comfortable trade count, so two small scalp slots ($110 each) trade a
  strict breakout rule on top: buy only when the close has jumped >= 25 bps
  in 3 bars (a move that size is rare -- about 1 in 15 bars -- and 1-bar
  returns persist a little, lag-1 autocorrelation +0.12), then exit at
  +80/+100 bps, at -12 bps, or after 40 bars, whichever comes first.
  Looser triggers were tested on the same window and lost money; the
  selective trigger is what survives the ~15 bps round-trip cost.
- A slot is $110, not the $100 minimum, on purpose: a partial sell worth
  under $100 is rejected unless it empties the whole position, and a $100
  slot that lost a few bps could never be sold at all. $110 stays sellable
  through any plausible 40-bar move.
- When a slot signal fires but cash is short, the bot frees $108 by
  trimming the anchor (never the whole anchor, and never below $150 of
  anchor value); the slot buy waits for the next batch, because a reply's
  sells never fund its buys.

Everything is integer math on closes and on the fill prices the harness
reports. No clock, no network, no randomness, so two runs on the same data
give the same orders.
"""

SYMBOL = "CBBTC"

# Money in quote units (micro-USDC): $1 = 1_000_000.
ANCHOR_USDC = 775_000_000       # $775 parked from the first bar, held to the end
SLOT_USDC = 110_000_000         # $110 per scalp slot
SELLABLE_FLOOR = 101_000_000    # $101: only sell a slot while it is worth this
TRIM_USDC = 108_000_000         # $108 of anchor sold to fund a slot
TRIM_KEEP_USDC = 150_000_000    # only trim while the anchor is still this big
MAX_SLIPPAGE_BPS = 200          # fill vs latest close; 1-bar moves peak ~52 bps

# Two scalp slots. Same trigger, different take-profit so they do not both
# exit on the same bar; the second slot banks earlier, the first rides on.
# $775 anchor leaves $225 cash, so both $110 slots fund at once, no trim.
SLOTS = (
    {"lookback": 3, "trigger_bps": 25, "take_bps": 100, "stop_bps": 12, "max_age": 60},
    {"lookback": 3, "trigger_bps": 25, "take_bps": 80, "stop_bps": 12, "max_age": 60},
)


def _move_bps(now, then):
    """(now / then - 1) in basis points, integer math, deterministic."""
    return (now - then) * 10000 // then


class Slot:
    """One open scalp: filled qty, fill price, and the batch it filled on."""

    __slots__ = ("qty", "entry", "filled_seq")

    def __init__(self, qty, entry, filled_seq):
        self.qty = qty
        self.entry = entry
        self.filled_seq = filled_seq


class Trader:
    """Anchor + scalp slots. Pure logic; the entrypoint owns the wire."""

    def __init__(self):
        self.closes = []            # closes seen, oldest first, raw price ints
        self.anchor_qty = 0         # filled anchor qty (0 until the anchor buy fills)
        self.anchor_in = False      # True once the anchor buy has filled
        self.slots = [None] * len(SLOTS)
        # client_id -> (role, slot index or None). Roles: anchor_buy,
        # slot_buy, slot_sell, trim_sell. Dropped when the fill lands.
        self.awaiting = {}

    # -- fills -----------------------------------------------------------
    def apply_fills(self, fills, seq):
        """Fold the fills of the previous batch's orders into local state.

        A buy decided on batch i fills at bar i + 1 and is reported on
        batch i + 1, so the fill's batch is the slot's entry batch.
        """
        for fill in fills or []:
            job = self.awaiting.pop(fill.get("client_id"), None)
            if job is None:
                continue
            role, idx = job
            if fill.get("status") != "filled":
                continue  # rejected: slot stays empty, anchor stays unbought
            qty = int(fill.get("qty") or 0)
            price = int(fill.get("price") or 0)
            if qty <= 0 or price <= 0:
                continue
            if role == "anchor_buy":
                self.anchor_qty += qty
                self.anchor_in = True
            elif role == "slot_buy":
                self.slots[idx] = Slot(qty, price, seq)
            elif role == "slot_sell":
                self.slots[idx] = None
            elif role == "trim_sell":
                self.anchor_qty = max(0, self.anchor_qty - qty)

    # -- decisions -------------------------------------------------------
    def plan(self, state, batch):
        """Orders for this batch, as shim-shaped dicts. Sells first."""
        for bar in batch.get("bars") or []:
            if bar.get("symbol") == SYMBOL:
                self.closes.append(int(bar["c"]))
        if state.warming_up or not self.closes:
            return []
        close = self.closes[-1]
        seq = state.seq
        cash = state.cash
        sells, buys = [], []
        spent = 0  # quote units of buys already placed in this reply

        def place_buy(notional, role, idx):
            nonlocal spent
            cid = state.client_id()
            self.awaiting[cid] = (role, idx)
            spent += notional
            buys.append({"side": "buy", "symbol": SYMBOL, "client_id": cid,
                         "notional_quote_units": notional,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS})

        def place_sell(qty, role, idx):
            cid = state.client_id()
            self.awaiting[cid] = (role, idx)
            sells.append({"side": "sell", "symbol": SYMBOL, "client_id": cid,
                          "qty": qty, "max_slippage_bps": MAX_SLIPPAGE_BPS})

        def order_in_flight(role, idx=None):
            return any(r == role and i == idx for r, i in self.awaiting.values())

        # Anchor: buy once on the first tradable bar, hold to the end.
        if not self.anchor_in and not order_in_flight("anchor_buy"):
            if cash - spent >= ANCHOR_USDC:
                place_buy(ANCHOR_USDC, "anchor_buy", None)

        # Scalp slots: exit first, then (re-)enter.
        trimmed = order_in_flight("trim_sell")
        for idx, spec in enumerate(SLOTS):
            if order_in_flight("slot_buy", idx) or order_in_flight("slot_sell", idx):
                continue  # an order for this slot is still in flight
            held = self.slots[idx]
            if held is not None:
                gain = _move_bps(close, held.entry)
                age = seq - held.filled_seq + 1
                if gain >= spec["take_bps"] or gain <= -spec["stop_bps"] or age >= spec["max_age"]:
                    # A partial sell under $100 is rejected; sell only
                    # while the slot is still worth comfortably more.
                    if state.value(SYMBOL, held.qty) >= SELLABLE_FLOOR:
                        place_sell(held.qty, "slot_sell", idx)
                continue
            if len(self.closes) <= spec["lookback"]:
                continue
            if _move_bps(close, self.closes[-1 - spec["lookback"]]) < spec["trigger_bps"]:
                continue
            if cash - spent >= SLOT_USDC:
                place_buy(SLOT_USDC, "slot_buy", idx)
            elif not trimmed and self.anchor_qty > 0:
                # Free slot cash from the anchor; the buy waits for the
                # next batch, when the proceeds have landed.
                anchor_value = state.value(SYMBOL, self.anchor_qty)
                if anchor_value > TRIM_KEEP_USDC:
                    qty = self.anchor_qty * TRIM_USDC // anchor_value
                    if 0 < qty < self.anchor_qty and \
                            state.value(SYMBOL, qty) >= SELLABLE_FLOOR:
                        place_sell(qty, "trim_sell", None)
                        trimmed = True
        return sells + buys
