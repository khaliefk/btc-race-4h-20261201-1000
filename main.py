"""cbBTC scalp bot for agent-fun/bars-replay/v1.

Strategy: EMA(8)/EMA(21) trend core built and exited in $100 clips, swing clips
that buy bounces off a trailing low while the core is held, a flat-market swing
clip, a fast momentum entry for early legs, a periodic rotation backstop and a
dead-market insurance clip so the bot keeps trading in quiet windows. Long only,
deterministic, standard library only; time comes from the bars, never the clock.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
CLIP = 100_000_000          # $100 in quote units (1e6 per USDC)
SELL_CLIP = 105_000_000     # sell clips target $105 so truncation stays over $100
CORE_TARGET = 850_000_000   # core position target, $850 of the $1,000 start
MIN_NOTIONAL = 100_000_000
MAX_SLIP_BPS = 1000

FAST = 8
SLOW = 21
BAND_IN_BPS = 5
BAND_OUT_BPS = 20
SL_BPS = 120
TRAIL_BPS = 85
SWING_ENTRY_BPS = 10
SWING_EXIT_BPS = 13
SWING_TP_BPS = 45
SWING_SL_BPS = 55
MAX_SWING = 2
BACKSTOP_BARS = 18
FS_ENTRY_BPS = 14
FS_EXIT_BPS = 12
FS_TP_BPS = 30
FS_SL_BPS = 40
FE_LOOK = 6
FE_BPS = 22
FE_HIGH = 15
MIN_BARS = 12
INSURANCE_BARS = 12
INS_HOLD_BARS = 4
FS_MAX_HOLD_BARS = 30
STOP_SLIP_BPS = 10000


class Bot:
    def __init__(self):
        self.i = -1                 # index of the latest bar seen
        self.closes = []
        self.highs = []
        self.ef = None
        self.es = None
        self.kf = 2.0 / (FAST + 1)
        self.ks = 2.0 / (SLOW + 1)
        self.mode = "flat"          # flat | in | out
        self.peak = None
        self.low = None
        self.swings = []            # [entry_price, peak_price]
        self.since_trade = 0
        self.last_backstop = "buy"
        self.backstop_sell_price = None
        self.flow = None            # trailing low while flat
        self.fclip = None           # [entry, peak, held_bars, timed]

    # -- helpers ---------------------------------------------------------
    def _buy(self, state, amount):
        amount = min(amount, state.cash, state.weight_room(SYMBOL))
        if amount < MIN_NOTIONAL:
            return None
        return {"side": "buy", "symbol": SYMBOL,
                "notional_quote_units": amount, "max_slippage_bps": MAX_SLIP_BPS}

    def _sell_clip(self, state, target_value, held_qty, close_int):
        if held_qty <= 0:
            return None, 0
        sym = state.symbols[SYMBOL]
        num = target_value * 10 ** (sym["qty_scale"] + sym["price_scale"])
        den = close_int * 10 ** state.hello["capital"]["quote_scale"]
        qty = (num + den - 1) // den
        if qty >= held_qty:
            qty = held_qty
        elif state.value(SYMBOL, qty, close_int) < MIN_NOTIONAL:
            qty = held_qty
        order = {"side": "sell", "symbol": SYMBOL, "qty": qty,
                 "max_slippage_bps": MAX_SLIP_BPS}
        return order, qty

    def _sell_all(self, held_qty, urgent=False):
        slip = STOP_SLIP_BPS if urgent else MAX_SLIP_BPS
        return {"side": "sell", "symbol": SYMBOL, "qty": held_qty,
                "max_slippage_bps": slip}

    # -- main ------------------------------------------------------------
    def on_batch(self, state, batch):
        bar = None
        for b in batch["bars"]:
            if b["symbol"] == SYMBOL:
                bar = b
                break
        if bar is None:
            return []
        sym = state.symbols[SYMBOL]
        scale = 10 ** sym["price_scale"]
        close_int = int(bar["c"])
        price = close_int / scale
        high = int(bar["h"]) / scale

        self.i += 1
        i = self.i
        self.closes.append(price)
        self.highs.append(high)
        if self.ef is None:
            self.ef = price
            self.es = price
        else:
            self.ef = price * self.kf + self.ef * (1.0 - self.kf)
            self.es = price * self.ks + self.es * (1.0 - self.ks)

        if state.warming_up or i < MIN_BARS:
            return []

        holding = state.positions.get(SYMBOL)
        qty = holding.qty if holding else 0
        cost = holding.cost if holding else 0
        pos_val = state.value(SYMBOL, qty, close_int) if qty > 0 else 0
        pnl_bps = (pos_val - cost) * 10000.0 / cost if cost > 0 else 0.0

        trend_up = self.ef > self.es * (1.0 + BAND_IN_BPS / 10000.0) and price > self.es
        trend_dn = self.ef < self.es * (1.0 - BAND_OUT_BPS / 10000.0)
        fe = False
        if i >= FE_HIGH:
            ret6 = (price - self.closes[i - FE_LOOK]) / self.closes[i - FE_LOOK] * 10000.0
            fe = ret6 >= FE_BPS and price >= max(self.highs[i - FE_HIGH + 1:i + 1]) and price > self.es

        self.since_trade += 1

        # A position we did not expect (a rejected flatten): fold it back in.
        if self.mode == "flat" and qty > 0 and self.fclip is None:
            if trend_up or fe:
                self.mode = "in"
                self.peak = price
                self.low = price
                self.swings = []
            else:
                self.mode = "out"
        if self.mode == "in" and qty <= 0:
            self.mode = "flat"
            self.peak = None
            self.low = None
            self.flow = price
            self.fclip = None
            return []

        if self.mode == "flat":
            return self._flat(state, i, price, qty, trend_up, trend_dn, fe)
        if self.mode == "out":
            return self._out(state, price, qty, close_int, pnl_bps)
        return self._in(state, price, qty, close_int, pos_val, pnl_bps, trend_dn)

    def _flat(self, state, i, price, qty, trend_up, trend_dn, fe):
        if self.fclip is not None:
            cl = self.fclip
            cl[1] = max(cl[1], price)
            cl[2] += 1
            drop = (price - cl[1]) / cl[1] * 10000.0
            cpnl = (price - cl[0]) / cl[0] * 10000.0
            if trend_up or fe:
                order = self._buy(state, CLIP)
                if order is not None:
                    self.mode = "in"
                    self.peak = price
                    self.low = price
                    self.swings = []
                    self.fclip = None
                    self.since_trade = 0
                    return [order]
                return []
            timed = cl[3] and cl[2] >= INS_HOLD_BARS
            stale = not cl[3] and cl[2] >= FS_MAX_HOLD_BARS
            if drop <= -FS_EXIT_BPS or cpnl >= FS_TP_BPS or cpnl <= -FS_SL_BPS or trend_dn or timed or stale:
                self.fclip = None
                self.flow = price
                self.since_trade = 0
                urgent = cpnl <= -FS_SL_BPS
                return [self._sell_all(qty, urgent=urgent)] if qty > 0 else []
            return []

        self.flow = price if self.flow is None else min(self.flow, price)
        if trend_up or fe:
            order = self._buy(state, CLIP)
            if order is not None:
                self.mode = "in"
                self.peak = price
                self.low = price
                self.swings = []
                self.since_trade = 0
                return [order]
            return []
        if i >= SLOW and price > self.es:
            bounce = (price - self.flow) / self.flow * 10000.0 if self.flow else 0.0
            if bounce >= FS_ENTRY_BPS:
                order = self._buy(state, CLIP)
                if order is not None:
                    self.fclip = [price, price, 0, False]
                    self.flow = price
                    self.since_trade = 0
                    return [order]
                return []
        if self.since_trade >= INSURANCE_BARS and i >= SLOW:
            order = self._buy(state, CLIP)
            if order is not None:
                self.fclip = [price, price, 0, True]
                self.flow = price
                self.since_trade = 0
                return [order]
        return []

    def _out(self, state, price, qty, close_int, pnl_bps):
        if qty <= 0:
            self.mode = "flat"
            self.peak = None
            self.low = None
            self.flow = price
            self.fclip = None
            return []
        if pnl_bps <= -SL_BPS:
            self.mode = "flat"
            self.peak = None
            self.low = None
            self.flow = price
            self.fclip = None
            return [self._sell_all(qty, urgent=True)]
        order, _ = self._sell_clip(state, SELL_CLIP, qty, close_int)
        self.since_trade = 0
        return [order] if order is not None else []

    def _in(self, state, price, qty, close_int, pos_val, pnl_bps, trend_dn):
        self.peak = max(self.peak if self.peak is not None else price, price)
        self.low = min(self.low if self.low is not None else price, price)
        trail = (price - self.peak) / self.peak * 10000.0
        if trend_dn or pnl_bps <= -SL_BPS or trail <= -TRAIL_BPS:
            if pnl_bps <= -SL_BPS:
                self.mode = "flat"
                self.peak = None
                self.low = None
                self.flow = price
                self.fclip = None
                return [self._sell_all(qty, urgent=True)]
            self.mode = "out"
            self.since_trade = 0
            self.swings = []
            order, _ = self._sell_clip(state, SELL_CLIP, qty, close_int)
            return [order] if order is not None else []

        orders = []
        remaining_qty = qty
        keep = []
        for cl in self.swings:
            cl[1] = max(cl[1], price)
            drop = (price - cl[1]) / cl[1] * 10000.0
            cpnl = (price - cl[0]) / cl[0] * 10000.0
            if drop <= -SWING_EXIT_BPS or cpnl >= SWING_TP_BPS or cpnl <= -SWING_SL_BPS:
                order, used = self._sell_clip(state, SELL_CLIP, remaining_qty, close_int)
                if order is not None:
                    orders.append(order)
                    remaining_qty -= used
            else:
                keep.append(cl)
        self.swings = keep
        if orders:
            self.low = price
            self.since_trade = 0
            return orders

        if pos_val < CORE_TARGET and state.cash >= MIN_NOTIONAL:
            order = self._buy(state, CLIP)
            if order is not None:
                self.low = price
                self.since_trade = 0
                return [order]

        bounce = (price - self.low) / self.low * 10000.0 if self.low else 0.0
        if bounce >= SWING_ENTRY_BPS and len(self.swings) < MAX_SWING and state.cash >= MIN_NOTIONAL:
            order = self._buy(state, CLIP)
            if order is not None:
                self.swings.append([price, price])
                self.low = price
                self.since_trade = 0
                return [order]

        if self.since_trade >= BACKSTOP_BARS:
            if self.last_backstop == "sell":
                dip_ok = (self.backstop_sell_price is None
                          or price <= self.backstop_sell_price * (1.0 - 8.0 / 10000.0)
                          or self.since_trade >= BACKSTOP_BARS + 12)
                if dip_ok:
                    order = self._buy(state, CLIP)
                    if order is not None:
                        self.last_backstop = "buy"
                        self.low = price
                        self.since_trade = 0
                        return [order]
            if pos_val > 350_000_000:
                order, _ = self._sell_clip(state, SELL_CLIP, qty, close_int)
                if order is not None:
                    self.last_backstop = "sell"
                    self.backstop_sell_price = price
                    self.low = price
                    self.since_trade = 0
                    return [order]
            if self.last_backstop != "sell":
                order = self._buy(state, CLIP)
                if order is not None:
                    self.last_backstop = "buy"
                    self.low = price
                    self.since_trade = 0
                    return [order]
        return []


_bot = Bot()


def on_batch(state, batch):
    return _bot.on_batch(state, batch)


if __name__ == "__main__":
    makefun_bars.run(on_batch)
