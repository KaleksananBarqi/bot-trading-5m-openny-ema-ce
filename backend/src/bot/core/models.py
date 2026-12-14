"""Model data dan konfigurasi inti strategi (tanpa dependensi I/O)."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class Side(StrEnum):
    """Arah posisi perdagangan futures."""

    LONG = "LONG"
    SHORT = "SHORT"


class ExitMode(StrEnum):
    """Mode pengelolaan target profit dan trailing stop loss."""

    TRAILING_PURE = "trailing_pure"
    FIXED_RR = "fixed_rr"
    HYBRID = "hybrid"


class OverlapPolicy(StrEnum):
    """Kebijakan saat sinyal NY Open baru muncul ketika posisi masih aktif."""

    IGNORE = "ignore"
    CLOSE_REVERSE = "close_reverse"
    PYRAMID = "pyramid"


class MarginMode(StrEnum):
    """Mode margin pada Binance Futures."""

    CROSS = "cross"
    ISOLATED = "isolated"


class ExitReason(StrEnum):
    """Alasan penutupan posisi."""

    TRAILING_SL = "TRAILING_SL"
    INITIAL_SL = "INITIAL_SL"
    TAKE_PROFIT = "TAKE_PROFIT"
    PARTIAL_TP = "PARTIAL_TP"
    CLOSE_REVERSE = "CLOSE_REVERSE"
    KILL_SWITCH = "KILL_SWITCH"
    END_OF_BACKTEST = "END_OF_BACKTEST"


class Candle(BaseModel):
    """Representasi satu bar OHLCV pada timeframe tertentu."""

    timestamp_ms: int = Field(..., description="Waktu buka candle dalam epoch milidetik UTC.")
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


class MarketPrecision(BaseModel):
    """Aturan presisi kontrak dan margin maintenance dari exchange."""

    step_size: float = Field(default=0.001, gt=0.0)
    tick_size: float = Field(default=0.1, gt=0.0)
    min_qty: float = Field(default=0.001, gt=0.0)
    min_notional: float = Field(default=5.0, ge=0.0)
    maintenance_margin_rate: float = Field(default=0.004, ge=0.0, lt=1.0)


class StrategyConfig(BaseModel):
    """Seluruh parameter strategi dan manajemen risiko yang dapat dikonfigurasi."""

    # Daftar simbol yang dikelola (multi-pair ready)
    symbols: list[str] = Field(default_factory=lambda: ["BTCUSDT"])

    # Jadwal NY Open (DST-aware)
    timezone: str = "America/New_York"
    session_hour: int = Field(default=9, ge=0, le=23)
    session_minute: int = Field(default=30, ge=0, le=59)
    trade_weekends: bool = False
    skip_us_holidays: bool = False

    # Parameter Indikator (default optimal hasil backtest BTCUSDT 2026)
    ema_length: int = Field(default=50, ge=2)
    ce_atr_period: int = Field(default=22, ge=2)
    ce_atr_multiplier: float = Field(default=20.0, gt=0.0)
    ce_use_close: bool = False

    # Manajemen Risiko & Leverage
    risk_per_trade_pct: float = Field(default=0.01, gt=0.0, le=0.25)
    max_total_risk_pct: float = Field(default=0.03, gt=0.0, le=0.50)
    max_concurrent_positions: int = Field(default=3, ge=1)
    margin_mode: MarginMode = MarginMode.ISOLATED
    max_leverage: float = Field(default=5.0, ge=1.0, le=125.0)
    liq_safety_buffer_pct: float = Field(default=0.005, ge=0.0, lt=0.5)

    # Mode Exit & Trailing Stop
    exit_mode: ExitMode = ExitMode.TRAILING_PURE
    fixed_rr_ratio: float = Field(default=2.0, gt=0.0)
    partial_tp_rr: float = Field(default=1.5, gt=0.0)
    partial_tp_pct: float = Field(default=0.5, gt=0.0, lt=1.0)
    move_sl_to_breakeven: bool = True
    min_sl_step_pct: float = Field(default=0.0005, ge=0.0)

    # Aturan Overlap Posisi
    overlap_policy: OverlapPolicy = OverlapPolicy.IGNORE
    max_pyramid_entries: int = Field(default=2, ge=1, le=10)


class PositionState(BaseModel):
    """State posisi aktif yang dipegang oleh runner atau simulator."""

    position_id: str
    symbol: str
    side: Side
    qty: float = Field(..., gt=0.0)
    entry_price: float = Field(..., gt=0.0)
    initial_sl: float = Field(..., gt=0.0)
    current_sl: float = Field(..., gt=0.0)
    tp_price: float | None = None
    partial_tp_price: float | None = None
    partial_tp_taken: bool = False
    risk_pct: float = Field(default=0.01, ge=0.0)
    pyramid_count: int = Field(default=1, ge=1)
    opened_at_ms: int = 0


class SizingResult(BaseModel):
    """Hasil kalkulasi ukuran posisi beserta status validasi risikonya."""

    qty: float = 0.0
    notional: float = 0.0
    effective_leverage: float = 0.0
    estimated_liq_price: float = 0.0
    actual_risk_pct: float = 0.0
    capped_by_leverage: bool = False
    adjusted_by_liq_guard: bool = False
    rejected: bool = False
    reject_reason: str | None = None


class OpenPositionAction(BaseModel):
    """Instruksi untuk membuka posisi baru."""

    action: Literal["OPEN_POSITION"] = "OPEN_POSITION"
    symbol: str
    side: Side
    qty: float
    entry_price_ref: float
    initial_sl: float
    tp_price: float | None = None
    partial_tp_price: float | None = None
    risk_pct: float
    effective_leverage: float
    estimated_liq_price: float
    reason: str


class UpdateStopLossAction(BaseModel):
    """Instruksi untuk menggeser level Trailing Stop Loss."""

    action: Literal["UPDATE_SL"] = "UPDATE_SL"
    symbol: str
    position_id: str
    old_sl: float
    new_sl: float
    reason: str


class ClosePositionAction(BaseModel):
    """Instruksi untuk menutup posisi aktif (misalnya pada Close & Reverse)."""

    action: Literal["CLOSE_POSITION"] = "CLOSE_POSITION"
    symbol: str
    position_id: str
    exit_reason: ExitReason
    reason: str


class PyramidAddAction(BaseModel):
    """Instruksi untuk menambah ukuran posisi pada mode Pyramiding."""

    action: Literal["PYRAMID_ADD"] = "PYRAMID_ADD"
    symbol: str
    position_id: str
    side: Side
    add_qty: float
    entry_price_ref: float
    new_sl: float
    risk_pct: float
    reason: str


class SkipSignalLog(BaseModel):
    """Catatan sinyal yang dilewati atau ditolak oleh filter/risk guard."""

    action: Literal["SKIP_SIGNAL"] = "SKIP_SIGNAL"
    symbol: str
    side: Side | None = None
    reason: str


StrategyAction = (
    OpenPositionAction
    | UpdateStopLossAction
    | ClosePositionAction
    | PyramidAddAction
    | SkipSignalLog
)
