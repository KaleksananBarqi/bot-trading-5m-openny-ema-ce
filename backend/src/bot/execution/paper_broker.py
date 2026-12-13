"""Broker simulasi Paper Trading lokal yang mengimplementasikan ExecutionGateway."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass

from bot.core.models import Candle, ExitReason, MarginMode, MarketPrecision, Side
from bot.core.risk import round_step_down, round_tick
from bot.execution.base import (
    ExchangeOrderSnapshot,
    ExchangePositionSnapshot,
    OrderFill,
    TriggeredExitEvent,
    safe_replace_stop_loss,
)


@dataclass
class _PaperPosition:
    symbol: str
    side: Side
    qty: float
    entry_price: float
    leverage: float = 5.0


class PaperBroker:
    """Simulasi eksekusi order & proteksi SL/TP lokal menggunakan data pasar nyata/injeksi."""

    def __init__(
        self,
        initial_equity: float = 10000.0,
        taker_fee_pct: float = 0.0005,
        slippage_pct: float = 0.0002,
        precision: MarketPrecision | None = None,
        proxy_url: str | None = None,
        candle_source: dict[str, list[Candle]] | None = None,
    ) -> None:
        self.cash: float = initial_equity
        self.taker_fee_pct = taker_fee_pct
        self.slippage_pct = slippage_pct
        self.default_precision = precision or MarketPrecision()
        self.proxy_url = proxy_url
        self._candle_source = candle_source or {}

        self._positions: dict[str, _PaperPosition] = {}
        self._orders: dict[str, ExchangeOrderSnapshot] = {}
        self._last_prices: dict[str, float] = {}
        self._leverages: dict[str, float] = {}
        self._order_seq = 0
        self._exchange: object | None = None

    async def connect(self) -> None:
        """Menghubungkan public feed Binance jika tidak memakai candle_source lokal."""
        if self._candle_source:
            return
        import ccxt.pro as ccxtpro

        options: dict[str, object] = {
            "enableRateLimit": True,
            "options": {"defaultType": "future"},
        }
        if self.proxy_url:
            options["aiohttp_proxy"] = self.proxy_url
            options["ws_proxy"] = self.proxy_url
        self._exchange = ccxtpro.binanceusdm(options)

    async def close(self) -> None:
        """Menutup koneksi feed publik jika ada."""
        if self._exchange is not None:
            await self._exchange.close()  # type: ignore[attr-defined]
            self._exchange = None

    def set_mark_price(self, symbol: str, price: float) -> None:
        """Memperbarui harga mark terakhir secara manual (berguna untuk pengujian)."""
        self._last_prices[symbol] = price

    async def get_equity_usdt(self) -> float:
        """Menghitung total ekuitas (cash + unrealized PnL seluruh posisi aktif)."""
        unrealized = 0.0
        for sym, pos in self._positions.items():
            mark = self._last_prices.get(sym, pos.entry_price)
            if pos.side == Side.LONG:
                unrealized += (mark - pos.entry_price) * pos.qty
            else:
                unrealized += (pos.entry_price - mark) * pos.qty
        return self.cash + unrealized

    async def get_market_precision(self, symbol: str) -> MarketPrecision:
        """Mengembalikan presisi market default atau dari Binance public markets."""
        return self.default_precision

    async def configure_symbol(
        self,
        symbol: str,
        margin_mode: MarginMode,
        leverage: float,
    ) -> None:
        """Menyimpan konfigurasi leverage per simbol di broker paper."""
        self._leverages[symbol] = leverage

    def _apply_slippage(self, price: float, order_side: Side) -> float:
        if order_side == Side.LONG:
            return price * (1.0 + self.slippage_pct)
        return price * (1.0 - self.slippage_pct)

    async def place_market_order(
        self,
        symbol: str,
        side: Side,
        qty: float,
        reduce_only: bool = False,
        ref_price: float | None = None,
    ) -> OrderFill:
        """Menjalankan market order simulasi dengan slippage & taker fee."""
        base_price = ref_price or self._last_prices.get(symbol)
        if base_price is None or base_price <= 0:
            raise RuntimeError(f"Harga referensi tidak tersedia untuk PaperBroker ({symbol}).")

        fill_price = self._apply_slippage(base_price, side)
        fee = qty * fill_price * self.taker_fee_pct
        self.cash -= fee
        self._order_seq += 1
        order_id = f"PAPER-MKT-{self._order_seq}"

        pos = self._positions.get(symbol)
        if reduce_only:
            if pos is not None:
                close_qty = min(qty, pos.qty)
                if pos.side == Side.LONG:
                    pnl = (fill_price - pos.entry_price) * close_qty
                else:
                    pnl = (pos.entry_price - fill_price) * close_qty
                self.cash += pnl
                rem = round_step_down(pos.qty - close_qty, self.default_precision.step_size)
                if rem < self.default_precision.min_qty:
                    del self._positions[symbol]
                else:
                    pos.qty = rem
        else:
            if pos is None:
                self._positions[symbol] = _PaperPosition(
                    symbol=symbol,
                    side=side,
                    qty=qty,
                    entry_price=fill_price,
                    leverage=self._leverages.get(symbol, 5.0),
                )
            elif pos.side == side:
                total = pos.qty + qty
                pos.entry_price = ((pos.entry_price * pos.qty) + (fill_price * qty)) / total
                pos.qty = total
            else:
                # Mengurangi atau membalik arah posisi
                if qty < pos.qty:
                    pnl = (
                        (fill_price - pos.entry_price) * qty
                        if pos.side == Side.LONG
                        else (pos.entry_price - fill_price) * qty
                    )
                    self.cash += pnl
                    pos.qty -= qty
                else:
                    pnl = (
                        (fill_price - pos.entry_price) * pos.qty
                        if pos.side == Side.LONG
                        else (pos.entry_price - fill_price) * pos.qty
                    )
                    self.cash += pnl
                    leftover = qty - pos.qty
                    if leftover >= self.default_precision.min_qty:
                        self._positions[symbol] = _PaperPosition(
                            symbol=symbol,
                            side=side,
                            qty=leftover,
                            entry_price=fill_price,
                            leverage=self._leverages.get(symbol, 5.0),
                        )
                    else:
                        del self._positions[symbol]

        return OrderFill(
            order_id=order_id,
            symbol=symbol,
            side=side,
            qty=qty,
            avg_price=fill_price,
            fee_paid=fee,
            timestamp_ms=int(time.time() * 1000),
        )

    async def place_stop_market_order(
        self,
        symbol: str,
        side: Side,
        qty: float,
        stop_price: float,
        reduce_only: bool = True,
    ) -> str:
        """Menempatkan simulasi order STOP_MARKET lokal."""
        self._order_seq += 1
        order_id = f"PAPER-SL-{self._order_seq}"
        self._orders[order_id] = ExchangeOrderSnapshot(
            order_id=order_id,
            symbol=symbol,
            order_type="STOP_MARKET",
            side=side,
            qty=qty,
            stop_price=stop_price,
            reduce_only=reduce_only,
        )
        return order_id

    async def place_take_profit_market_order(
        self,
        symbol: str,
        side: Side,
        qty: float,
        stop_price: float,
        reduce_only: bool = True,
    ) -> str:
        """Menempatkan simulasi order TAKE_PROFIT_MARKET lokal."""
        self._order_seq += 1
        order_id = f"PAPER-TP-{self._order_seq}"
        self._orders[order_id] = ExchangeOrderSnapshot(
            order_id=order_id,
            symbol=symbol,
            order_type="TAKE_PROFIT_MARKET",
            side=side,
            qty=qty,
            stop_price=stop_price,
            reduce_only=reduce_only,
        )
        return order_id

    async def cancel_order(self, symbol: str, order_id: str) -> bool:
        """Membatalkan open order simulasi berdasarkan ID."""
        if order_id in self._orders and self._orders[order_id].symbol == symbol:
            del self._orders[order_id]
            return True
        return False

    async def cancel_all_orders(self, symbol: str) -> int:
        """Membatalkan seluruh open order simulasi pada suatu simbol."""
        to_delete = [oid for oid, o in self._orders.items() if o.symbol == symbol]
        for oid in to_delete:
            del self._orders[oid]
        return len(to_delete)

    async def replace_stop_loss_safe(
        self,
        symbol: str,
        side: Side,
        qty: float,
        new_stop_price: float,
        old_order_id: str | None,
    ) -> str:
        """Menggeser order SL simulasi dengan pola create-new-then-cancel-old."""
        return await safe_replace_stop_loss(
            gateway=self,
            symbol=symbol,
            side=side,
            qty=qty,
            new_stop_price=new_stop_price,
            old_order_id=old_order_id,
        )

    async def fetch_open_positions(
        self,
        symbols: list[str],
    ) -> list[ExchangePositionSnapshot]:
        """Mengembalikan posisi aktif lokal untuk daftar simbol yang diminta."""
        results: list[ExchangePositionSnapshot] = []
        for sym in symbols:
            pos = self._positions.get(sym)
            if pos is None or pos.qty <= 0:
                continue
            mark = self._last_prices.get(sym, pos.entry_price)
            upnl = (
                (mark - pos.entry_price) * pos.qty
                if pos.side == Side.LONG
                else (pos.entry_price - mark) * pos.qty
            )
            results.append(
                ExchangePositionSnapshot(
                    symbol=sym,
                    side=pos.side,
                    qty=pos.qty,
                    entry_price=pos.entry_price,
                    unrealized_pnl=upnl,
                    leverage=pos.leverage,
                )
            )
        return results

    async def fetch_open_orders(self, symbol: str) -> list[ExchangeOrderSnapshot]:
        """Mengembalikan open order aktif lokal pada simbol tertentu."""
        return [o for o in self._orders.values() if o.symbol == symbol]

    async def fetch_recent_candles(
        self,
        symbol: str,
        timeframe: str = "5m",
        limit: int = 100,
    ) -> list[Candle]:
        """Mengambil candle historis dari source lokal (pengujian) atau Binance public REST."""
        if symbol in self._candle_source:
            candles = self._candle_source[symbol][:limit]
            if candles:
                self._last_prices[symbol] = candles[-1].close
            return candles
        if self._exchange is None:
            return []
        rows = await self._exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)  # type: ignore[attr-defined]
        candles = [
            Candle(
                timestamp_ms=int(r[0]),
                open=float(r[1]),
                high=float(r[2]),
                low=float(r[3]),
                close=float(r[4]),
                volume=float(r[5]),
            )
            for r in rows
        ]
        # Buang bar terakhir jika masih terbuka
        if len(candles) > 1:
            candles = candles[:-1]
        if candles:
            self._last_prices[symbol] = candles[-1].close
        return candles

    async def watch_closed_candles(
        self,
        symbol: str,
        timeframe: str = "5m",
    ) -> AsyncIterator[Candle]:
        """Men-yield candle tertutup dari source pengujian atau public WebSocket Binance."""
        if symbol in self._candle_source:
            for c in self._candle_source[symbol]:
                self._last_prices[symbol] = c.close
                yield c
                await asyncio.sleep(0)
            return

        if self._exchange is None:
            return

        last_ts: int | None = None
        while True:
            ohlcv = await self._exchange.watch_ohlcv(symbol, timeframe=timeframe)  # type: ignore[attr-defined]
            if not ohlcv:
                continue
            latest = ohlcv[-1]
            latest_ts = int(latest[0])
            if last_ts is None:
                last_ts = latest_ts
                continue
            if latest_ts > last_ts and len(ohlcv) >= 2:
                closed = ohlcv[-2]
                c = Candle(
                    timestamp_ms=int(closed[0]),
                    open=float(closed[1]),
                    high=float(closed[2]),
                    low=float(closed[3]),
                    close=float(closed[4]),
                    volume=float(closed[5]),
                )
                last_ts = latest_ts
                self._last_prices[symbol] = c.close
                yield c

    async def process_candle_triggers(
        self,
        symbol: str,
        candle: Candle,
        position_id: str,
        initial_sl: float,
        precision: MarketPrecision,
        move_sl_to_breakeven: bool = True,
    ) -> list[TriggeredExitEvent]:
        """Mengevaluasi trigger intra-candle SL/TP lokal dengan tie-breaker konservatif."""
        self._last_prices[symbol] = candle.close
        pos = self._positions.get(symbol)
        if pos is None:
            return []

        open_orders = await self.fetch_open_orders(symbol)
        sl_order = next((o for o in open_orders if o.order_type == "STOP_MARKET"), None)
        tp_order = next((o for o in open_orders if o.order_type == "TAKE_PROFIT_MARKET"), None)

        sl_hit = False
        if sl_order is not None and sl_order.stop_price is not None:
            sl_hit = (pos.side == Side.LONG and candle.low <= sl_order.stop_price) or (
                pos.side == Side.SHORT and candle.high >= sl_order.stop_price
            )

        tp_hit = False
        if tp_order is not None and tp_order.stop_price is not None:
            tp_hit = (pos.side == Side.LONG and candle.high >= tp_order.stop_price) or (
                pos.side == Side.SHORT and candle.low <= tp_order.stop_price
            )

        events: list[TriggeredExitEvent] = []

        # Tie-breaker konservatif: SL didahulukan jika kena di candle yang sama dengan TP
        if sl_hit and sl_order is not None and sl_order.stop_price is not None:
            stop_p = sl_order.stop_price
            if pos.side == Side.LONG:
                ref_p = min(candle.open, stop_p) if candle.open < stop_p else stop_p
            else:
                ref_p = max(candle.open, stop_p) if candle.open > stop_p else stop_p
            close_side = Side.SHORT if pos.side == Side.LONG else Side.LONG
            qty_closed = pos.qty
            fill = await self.place_market_order(
                symbol=symbol,
                side=close_side,
                qty=qty_closed,
                reduce_only=True,
                ref_price=ref_p,
            )
            await self.cancel_all_orders(symbol)
            reason = (
                ExitReason.INITIAL_SL
                if abs(stop_p - initial_sl) < 1e-9
                else ExitReason.TRAILING_SL
            )
            events.append(
                TriggeredExitEvent(
                    position_id=position_id,
                    symbol=symbol,
                    side=pos.side,
                    closed_qty=qty_closed,
                    remaining_qty=0.0,
                    exit_price=fill.avg_price,
                    fee_paid=fill.fee_paid,
                    exit_reason=reason,
                    timestamp_ms=candle.timestamp_ms,
                )
            )
            return events

        if tp_hit and tp_order is not None and tp_order.stop_price is not None:
            close_side = Side.SHORT if pos.side == Side.LONG else Side.LONG
            is_partial = tp_order.qty < pos.qty - (precision.min_qty * 0.5)
            qty_to_close = min(tp_order.qty, pos.qty)
            fill = await self.place_market_order(
                symbol=symbol,
                side=close_side,
                qty=qty_to_close,
                reduce_only=True,
                ref_price=tp_order.stop_price,
            )
            await self.cancel_order(symbol, tp_order.order_id)

            remaining = self._positions[symbol].qty if symbol in self._positions else 0.0
            new_sl_val: float | None = None
            if (
                is_partial
                and remaining > 0
                and sl_order is not None
                and sl_order.stop_price is not None
            ):
                if move_sl_to_breakeven:
                    be_sl = round_tick(pos.entry_price, precision.tick_size)
                    candidate = (
                        max(sl_order.stop_price, be_sl)
                        if pos.side == Side.LONG
                        else min(sl_order.stop_price, be_sl)
                    )
                else:
                    candidate = sl_order.stop_price
                new_sl_val = candidate
                await self.replace_stop_loss_safe(
                    symbol=symbol,
                    side=close_side,
                    qty=remaining,
                    new_stop_price=candidate,
                    old_order_id=sl_order.order_id,
                )
            else:
                await self.cancel_all_orders(symbol)

            events.append(
                TriggeredExitEvent(
                    position_id=position_id,
                    symbol=symbol,
                    side=pos.side,
                    closed_qty=qty_to_close,
                    remaining_qty=remaining,
                    exit_price=fill.avg_price,
                    fee_paid=fill.fee_paid,
                    exit_reason=ExitReason.PARTIAL_TP if is_partial else ExitReason.TAKE_PROFIT,
                    timestamp_ms=candle.timestamp_ms,
                    new_sl_after_partial=new_sl_val,
                )
            )

        return events
