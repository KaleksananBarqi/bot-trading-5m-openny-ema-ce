"""Abstraksi ExecutionGateway, enum mode/status, dan helper safe replace SL."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from bot.core.models import Candle, ExitReason, MarginMode, MarketPrecision, Side

logger = logging.getLogger(__name__)


class ExecutionMode(StrEnum):
    """Mode eksekusi trading engine (di luar backtest)."""

    PAPER = "paper"
    TESTNET = "testnet"
    LIVE = "live"


class BotStatus(StrEnum):
    """Status siklus hidup trading engine."""

    STOPPED = "STOPPED"
    RUNNING = "RUNNING"
    PAUSED_RECONCILE = "PAUSED_RECONCILE"
    ERROR = "ERROR"


@dataclass(frozen=True)
class OrderFill:
    """Hasil eksekusi order market yang terisi."""

    order_id: str
    symbol: str
    side: Side
    qty: float
    avg_price: float
    fee_paid: float
    timestamp_ms: int


@dataclass(frozen=True)
class ExchangePositionSnapshot:
    """Snapshot posisi terbuka aktual di sisi exchange/broker."""

    symbol: str
    side: Side
    qty: float
    entry_price: float
    unrealized_pnl: float = 0.0
    leverage: float = 1.0


@dataclass(frozen=True)
class ExchangeOrderSnapshot:
    """Snapshot open order aktif di sisi exchange/broker."""

    order_id: str
    symbol: str
    order_type: str
    side: Side
    qty: float
    stop_price: float | None = None
    reduce_only: bool = False


@dataclass(frozen=True)
class TriggeredExitEvent:
    """Event penutupan intra-candle yang dipicu pada PaperBroker."""

    position_id: str
    symbol: str
    side: Side
    closed_qty: float
    remaining_qty: float
    exit_price: float
    fee_paid: float
    exit_reason: ExitReason
    timestamp_ms: int
    new_sl_after_partial: float | None = None


class ExecutionGateway(Protocol):
    """Kontrak antarmuka antara TradingEngineRunner/Reconciler dengan broker atau exchange."""

    async def connect(self) -> None: ...

    async def close(self) -> None: ...

    async def get_equity_usdt(self) -> float: ...

    async def get_market_precision(self, symbol: str) -> MarketPrecision: ...

    async def configure_symbol(
        self,
        symbol: str,
        margin_mode: MarginMode,
        leverage: float,
    ) -> None: ...

    async def place_market_order(
        self,
        symbol: str,
        side: Side,
        qty: float,
        reduce_only: bool = False,
        ref_price: float | None = None,
    ) -> OrderFill: ...

    async def place_stop_market_order(
        self,
        symbol: str,
        side: Side,
        qty: float,
        stop_price: float,
        reduce_only: bool = True,
    ) -> str: ...

    async def place_take_profit_market_order(
        self,
        symbol: str,
        side: Side,
        qty: float,
        stop_price: float,
        reduce_only: bool = True,
    ) -> str: ...

    async def cancel_order(self, symbol: str, order_id: str) -> bool: ...

    async def cancel_all_orders(self, symbol: str) -> int: ...

    async def replace_stop_loss_safe(
        self,
        symbol: str,
        side: Side,
        qty: float,
        new_stop_price: float,
        old_order_id: str | None,
    ) -> str: ...

    async def fetch_open_positions(
        self,
        symbols: list[str],
    ) -> list[ExchangePositionSnapshot]: ...

    async def fetch_open_orders(self, symbol: str) -> list[ExchangeOrderSnapshot]: ...

    async def fetch_recent_candles(
        self,
        symbol: str,
        timeframe: str = "5m",
        limit: int = 100,
    ) -> list[Candle]: ...

    def watch_closed_candles(
        self,
        symbol: str,
        timeframe: str = "5m",
    ) -> AsyncIterator[Candle]: ...


async def safe_replace_stop_loss(
    gateway: ExecutionGateway,
    symbol: str,
    side: Side,
    qty: float,
    new_stop_price: float,
    old_order_id: str | None,
) -> str:
    """Menggeser Trailing SL secara aman dengan pola create-new-then-cancel-old.

    Order STOP_MARKET baru (`reduce_only=True`) wajib dibuat dan terkonfirmasi dulu
    sebelum order lama dibatalkan, sehingga posisi tidak pernah dalam kondisi tanpa SL
    apabila koneksi terputus di tengah proses.
    """
    new_order_id = await gateway.place_stop_market_order(
        symbol=symbol,
        side=side,
        qty=qty,
        stop_price=new_stop_price,
        reduce_only=True,
    )

    if old_order_id:
        try:
            await gateway.cancel_order(symbol=symbol, order_id=old_order_id)
        except Exception as exc:  # noqa: BLE001
            # Jika cancel order lama gagal (misal sudah tereksekusi atau tidak ditemukan),
            # order baru tetap aktif melindungi posisi sehingga ID baru tetap dikembalikan.
            logger.warning(
                "Gagal membatalkan order SL lama %s untuk %s (SL baru %s tetap aktif): %s",
                old_order_id,
                symbol,
                new_order_id,
                exc,
            )

    return new_order_id
