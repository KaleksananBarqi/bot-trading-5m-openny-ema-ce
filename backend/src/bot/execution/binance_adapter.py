"""Adapter eksekusi Binance Futures (Live & Testnet) menggunakan ccxt.pro."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from typing import Any

from bot.core.models import Candle, MarginMode, MarketPrecision, Side
from bot.execution.base import (
    ExchangeOrderSnapshot,
    ExchangePositionSnapshot,
    ExecutionMode,
    OrderFill,
    safe_replace_stop_loss,
)

logger = logging.getLogger(__name__)


class BinanceExecutionAdapter:
    """Implementasi ExecutionGateway untuk Binance Perpetual Futures via ccxt.pro."""

    def __init__(
        self,
        mode: ExecutionMode,
        api_key: str,
        api_secret: str,
        proxy_url: str | None = None,
    ) -> None:
        if mode not in (ExecutionMode.TESTNET, ExecutionMode.LIVE):
            raise ValueError("BinanceExecutionAdapter hanya untuk mode TESTNET atau LIVE.")
        self.mode = mode
        self.api_key = api_key
        self.api_secret = api_secret
        self.proxy_url = proxy_url
        self._exchange: Any = None
        self._symbol_map: dict[str, str] = {}
        self._closing = False

    async def connect(self) -> None:
        """Membuka koneksi ccxt.pro dan memuat metadata kontrak Binance Futures."""
        import ccxt.pro as ccxtpro

        config: dict[str, Any] = {
            "apiKey": self.api_key,
            "secret": self.api_secret,
            "enableRateLimit": True,
            "options": {"defaultType": "future"},
        }
        if self.proxy_url:
            config["aiohttp_proxy"] = self.proxy_url
            config["ws_proxy"] = self.proxy_url

        self._exchange = ccxtpro.binanceusdm(config)
        if self.mode == ExecutionMode.TESTNET:
            self._exchange.set_sandbox_mode(True)

        markets = await self._exchange.load_markets()
        for ccxt_sym, m in markets.items():
            raw_id = m.get("id")
            if raw_id and m.get("contract"):
                self._symbol_map[str(raw_id).upper()] = ccxt_sym

    async def close(self) -> None:
        """Menutup koneksi REST & WebSocket ccxt.pro."""
        self._closing = True
        if self._exchange is not None:
            await self._exchange.close()
            self._exchange = None

    def _ccxt_symbol(self, symbol: str) -> str:
        key = symbol.upper()
        if key in self._symbol_map:
            return self._symbol_map[key]
        if "/" in symbol:
            return symbol
        if key.endswith("USDT"):
            base = key[:-4]
            return f"{base}/USDT:USDT"
        return symbol

    @staticmethod
    def _to_ccxt_side(side: Side) -> str:
        return "buy" if side == Side.LONG else "sell"

    @staticmethod
    def _from_ccxt_side(side_str: str) -> Side:
        return Side.LONG if side_str.lower() in ("buy", "long") else Side.SHORT

    async def get_equity_usdt(self) -> float:
        """Mengambil total ekuitas USDT (total wallet + unrealized PnL) dari Binance Futures."""
        balance = await self._exchange.fetch_balance()
        usdt = balance.get("USDT", {})
        total = usdt.get("total")
        if total is None:
            info_assets = balance.get("info", {}).get("assets", [])
            for a in info_assets:
                if a.get("asset") == "USDT":
                    return float(a.get("marginBalance", a.get("walletBalance", 0.0)))
            return 0.0
        return float(total)

    async def get_market_precision(self, symbol: str) -> MarketPrecision:
        """Mengambil stepSize, tickSize, minQty, minNotional langsung dari exchange market."""
        ccxt_sym = self._ccxt_symbol(symbol)
        market = self._exchange.market(ccxt_sym)
        limits = market.get("limits", {})
        precision = market.get("precision", {})
        step_size = float(precision.get("amount") or limits.get("amount", {}).get("min") or 0.001)
        tick_size = float(precision.get("price") or limits.get("price", {}).get("min") or 0.1)
        min_qty = float(limits.get("amount", {}).get("min") or step_size)
        min_notional = float(limits.get("cost", {}).get("min") or 5.0)
        return MarketPrecision(
            step_size=step_size,
            tick_size=tick_size,
            min_qty=min_qty,
            min_notional=min_notional,
        )

    async def configure_symbol(
        self,
        symbol: str,
        margin_mode: MarginMode,
        leverage: float,
    ) -> None:
        """Mengatur margin mode (isolated/cross) dan leverage maksimum pada simbol Binance."""
        ccxt_sym = self._ccxt_symbol(symbol)
        try:
            await self._exchange.set_margin_mode(margin_mode.value, ccxt_sym)
        except Exception as exc:  # noqa: BLE001
            # Binance mengembalikan error jika margin mode sudah sama (-4046 No need to change)
            logger.debug("set_margin_mode %s (%s): %s", symbol, margin_mode.value, exc)
        await self._exchange.set_leverage(int(leverage), ccxt_sym)

    async def place_market_order(
        self,
        symbol: str,
        side: Side,
        qty: float,
        reduce_only: bool = False,
        ref_price: float | None = None,
    ) -> OrderFill:
        """Mengirim order MARKET ke Binance Futures."""
        ccxt_sym = self._ccxt_symbol(symbol)
        params = {"reduceOnly": True} if reduce_only else {}
        resp = await self._exchange.create_order(
            symbol=ccxt_sym,
            type="market",
            side=self._to_ccxt_side(side),
            amount=qty,
            params=params,
        )
        avg = float(resp.get("average") or resp.get("price") or ref_price or 0.0)
        filled = float(resp.get("filled") or qty)
        fee_info = resp.get("fee") or {}
        fee_cost = float(fee_info.get("cost") or 0.0)
        ts = int(resp.get("timestamp") or time.time() * 1000)
        return OrderFill(
            order_id=str(resp["id"]),
            symbol=symbol,
            side=side,
            qty=filled,
            avg_price=avg,
            fee_paid=fee_cost,
            timestamp_ms=ts,
        )

    async def place_stop_market_order(
        self,
        symbol: str,
        side: Side,
        qty: float,
        stop_price: float,
        reduce_only: bool = True,
    ) -> str:
        """Mengirim order STOP_MARKET dengan workingType=MARK_PRICE ke Binance."""
        ccxt_sym = self._ccxt_symbol(symbol)
        resp = await self._exchange.create_order(
            symbol=ccxt_sym,
            type="STOP_MARKET",
            side=self._to_ccxt_side(side),
            amount=qty,
            params={
                "stopPrice": stop_price,
                "workingType": "MARK_PRICE",
                "reduceOnly": reduce_only,
            },
        )
        return str(resp["id"])

    async def place_take_profit_market_order(
        self,
        symbol: str,
        side: Side,
        qty: float,
        stop_price: float,
        reduce_only: bool = True,
    ) -> str:
        """Mengirim order TAKE_PROFIT_MARKET dengan workingType=MARK_PRICE ke Binance."""
        ccxt_sym = self._ccxt_symbol(symbol)
        resp = await self._exchange.create_order(
            symbol=ccxt_sym,
            type="TAKE_PROFIT_MARKET",
            side=self._to_ccxt_side(side),
            amount=qty,
            params={
                "stopPrice": stop_price,
                "workingType": "MARK_PRICE",
                "reduceOnly": reduce_only,
            },
        )
        return str(resp["id"])

    async def cancel_order(self, symbol: str, order_id: str) -> bool:
        """Membatalkan satu open order di Binance."""
        ccxt_sym = self._ccxt_symbol(symbol)
        await self._exchange.cancel_order(order_id, ccxt_sym)
        return True

    async def cancel_all_orders(self, symbol: str) -> int:
        """Membatalkan seluruh open order aktif pada simbol terkait."""
        ccxt_sym = self._ccxt_symbol(symbol)
        open_orders = await self._exchange.fetch_open_orders(ccxt_sym)
        if not open_orders:
            return 0
        await self._exchange.cancel_all_orders(ccxt_sym)
        return len(open_orders)

    async def replace_stop_loss_safe(
        self,
        symbol: str,
        side: Side,
        qty: float,
        new_stop_price: float,
        old_order_id: str | None,
    ) -> str:
        """Menggeser Trailing SL Binance dengan pola create-new-then-cancel-old."""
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
        """Mengambil seluruh posisi aktif pada Binance untuk daftar simbol bot."""
        ccxt_syms = [self._ccxt_symbol(s) for s in symbols]
        raw_positions = await self._exchange.fetch_positions(ccxt_syms)
        reverse_map = {self._ccxt_symbol(s): s for s in symbols}
        snapshots: list[ExchangePositionSnapshot] = []
        for p in raw_positions:
            contracts = abs(float(p.get("contracts") or 0.0))
            if contracts <= 0:
                continue
            ccxt_sym = str(p.get("symbol"))
            orig_sym = reverse_map.get(ccxt_sym, ccxt_sym)
            side_raw = str(p.get("side") or "long")
            snapshots.append(
                ExchangePositionSnapshot(
                    symbol=orig_sym,
                    side=self._from_ccxt_side(side_raw),
                    qty=contracts,
                    entry_price=float(p.get("entryPrice") or 0.0),
                    unrealized_pnl=float(p.get("unrealizedPnl") or 0.0),
                    leverage=float(p.get("leverage") or 1.0),
                )
            )
        return snapshots

    async def fetch_open_orders(self, symbol: str) -> list[ExchangeOrderSnapshot]:
        """Mengambil seluruh open order aktif untuk satu simbol dari Binance."""
        ccxt_sym = self._ccxt_symbol(symbol)
        raw_orders = await self._exchange.fetch_open_orders(ccxt_sym)
        snapshots: list[ExchangeOrderSnapshot] = []
        for o in raw_orders:
            info = o.get("info") or {}
            stop_p = o.get("stopPrice") or info.get("stopPrice")
            snapshots.append(
                ExchangeOrderSnapshot(
                    order_id=str(o["id"]),
                    symbol=symbol,
                    order_type=str(info.get("type") or o.get("type") or "").upper(),
                    side=self._from_ccxt_side(str(o.get("side") or "buy")),
                    qty=float(o.get("amount") or 0.0),
                    stop_price=float(stop_p) if stop_p is not None else None,
                    reduce_only=bool(o.get("reduceOnly") or info.get("reduceOnly")),
                )
            )
        return snapshots

    async def fetch_recent_candles(
        self,
        symbol: str,
        timeframe: str = "5m",
        limit: int = 100,
    ) -> list[Candle]:
        """Mengambil riwayat candle tertutup terbaru via REST untuk warm-up indikator."""
        ccxt_sym = self._ccxt_symbol(symbol)
        rows = await self._exchange.fetch_ohlcv(ccxt_sym, timeframe=timeframe, limit=limit + 1)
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
        # Buang bar paling akhir karena kemungkinan besar masih berjalan
        return candles[:-1] if len(candles) > 1 else candles

    async def watch_closed_candles(
        self,
        symbol: str,
        timeframe: str = "5m",
    ) -> AsyncIterator[Candle]:
        """Stream candle yang baru CLOSE via WebSocket dengan auto-reconnect eksponensial."""
        ccxt_sym = self._ccxt_symbol(symbol)
        last_ts: int | None = None
        backoff = 1.0

        while not self._closing:
            try:
                ohlcv = await self._exchange.watch_ohlcv(ccxt_sym, timeframe=timeframe)
                backoff = 1.0
                if not ohlcv:
                    continue
                latest_ts = int(ohlcv[-1][0])
                if last_ts is None:
                    last_ts = latest_ts
                    continue
                if latest_ts > last_ts and len(ohlcv) >= 2:
                    closed = ohlcv[-2]
                    last_ts = latest_ts
                    yield Candle(
                        timestamp_ms=int(closed[0]),
                        open=float(closed[1]),
                        high=float(closed[2]),
                        low=float(closed[3]),
                        close=float(closed[4]),
                        volume=float(closed[5]),
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                if self._closing:
                    break
                logger.warning(
                    "Koneksi WebSocket %s terputus (%s). Reconnect dalam %.1fs...",
                    symbol,
                    exc,
                    backoff,
                )
                await asyncio.sleep(backoff)
                backoff = min(30.0, backoff * 2.0)
