"""Simulator event-driven yang menggunakan class NYOpenEMACEStrategy identik dengan Live."""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, Field

from bot.core.models import (
    Candle,
    ClosePositionAction,
    ExitReason,
    MarketPrecision,
    OpenPositionAction,
    PositionState,
    PyramidAddAction,
    Side,
    SkipSignalLog,
    StrategyConfig,
    UpdateStopLossAction,
)
from bot.core.risk import round_step_down, round_tick
from bot.core.strategy import NYOpenEMACEStrategy

EIGHT_HOURS_MS = 8 * 3600 * 1000
FIVE_MINUTES_MS = 5 * 60 * 1000


class BacktestConfig(BaseModel):
    """Parameter realisme eksekusi backtest."""

    initial_capital: float = Field(default=10000.0, gt=0.0)
    taker_fee_pct: float = Field(default=0.0005, ge=0.0)
    maker_fee_pct: float = Field(default=0.0002, ge=0.0)
    slippage_pct: float = Field(default=0.0002, ge=0.0)
    fallback_funding_rate: float = 0.0001  # 0.01% per 8 jam jika data historis tidak ada


@dataclass
class TradeRecord:
    """Catatan satu transaksi penutupan (penuh atau parsial) untuk metrik & CSV."""

    position_id: str
    symbol: str
    side: Side
    qty: float
    entry_price: float
    exit_price: float
    initial_sl: float
    entry_time_ms: int
    exit_time_ms: int
    exit_reason: ExitReason
    gross_pnl: float
    fee_paid: float
    funding_paid: float
    net_pnl: float
    r_multiple: float
    hold_minutes: float


@dataclass
class EquityPoint:
    """Titik kurva ekuitas per candle."""

    timestamp_ms: int
    equity: float


@dataclass
class BacktestResult:
    """Keluaran lengkap satu sesi simulasi backtest."""

    symbol: str
    strategy_config: StrategyConfig
    backtest_config: BacktestConfig
    trades: list[TradeRecord]
    equity_curve: list[EquityPoint]
    skipped_signals: list[SkipSignalLog]
    final_equity: float


class BacktestSimulator:
    """Menjalankan simulasi historis candle-demi-candle dengan paritas 100% ke Live."""

    def __init__(
        self,
        strategy_config: StrategyConfig,
        backtest_config: BacktestConfig | None = None,
        precision: MarketPrecision | None = None,
    ) -> None:
        self.strategy_config = strategy_config
        self.backtest_config = backtest_config or BacktestConfig()
        self.precision = precision or MarketPrecision()

    def _apply_slippage(self, price: float, side: Side, is_entry: bool) -> float:
        """Menambahkan slippage merugikan pada eksekusi Market / Stop Market."""
        slip = self.backtest_config.slippage_pct
        if is_entry:
            return price * (1.0 + slip) if side == Side.LONG else price * (1.0 - slip)
        return price * (1.0 - slip) if side == Side.LONG else price * (1.0 + slip)

    def _unrealized_pnl(self, pos: PositionState, mark_price: float) -> float:
        if pos.side == Side.LONG:
            return (mark_price - pos.entry_price) * pos.qty
        return (pos.entry_price - mark_price) * pos.qty

    def _find_funding_rate(
        self,
        candle_ts_ms: int,
        funding_rates: dict[int, float] | None,
    ) -> float | None:
        """Memeriksa apakah candle jatuh pada boundary funding 8-jam (00:00, 08:00, 16:00 UTC)."""
        # Boundary funding tepat jatuh pada kelipatan 8 jam
        if candle_ts_ms % EIGHT_HOURS_MS != 0:
            return None
        if funding_rates is not None:
            if candle_ts_ms in funding_rates:
                return funding_rates[candle_ts_ms]
            # Toleransi 5 detik untuk pencatatan timestamp funding Binance yang kadang geser 1-2ms
            for offset in (-1000, 1000, -2000, 2000):
                if (candle_ts_ms + offset) in funding_rates:
                    return funding_rates[candle_ts_ms + offset]
        return self.backtest_config.fallback_funding_rate

    def run(
        self,
        symbol: str,
        candles: list[Candle],
        funding_rates: dict[int, float] | None = None,
    ) -> BacktestResult:
        """Menjalankan backtest pada urutan candle 5m historis."""
        if not candles:
            return BacktestResult(
                symbol=symbol,
                strategy_config=self.strategy_config,
                backtest_config=self.backtest_config,
                trades=[],
                equity_curve=[],
                skipped_signals=[],
                final_equity=self.backtest_config.initial_capital,
            )

        strategy = NYOpenEMACEStrategy(self.strategy_config)
        cash = self.backtest_config.initial_capital
        active_pos: PositionState | None = None

        # Pelacakan biaya & risk per posisi aktif agar tercatat akurat saat close/partial
        entry_fee_remaining = 0.0
        funding_accum = 0.0
        pos_seq = 0

        trades: list[TradeRecord] = []
        equity_curve: list[EquityPoint] = []
        skipped_signals: list[SkipSignalLog] = []

        def close_portion(
            pos: PositionState,
            close_qty: float,
            raw_exit_price: float,
            exit_ts_ms: int,
            reason: ExitReason,
        ) -> None:
            nonlocal cash, entry_fee_remaining, funding_accum
            ratio = min(1.0, close_qty / pos.qty)
            exit_fill = self._apply_slippage(raw_exit_price, pos.side, is_entry=False)
            exit_fee = close_qty * exit_fill * self.backtest_config.taker_fee_pct

            allocated_entry_fee = entry_fee_remaining * ratio
            allocated_funding = funding_accum * ratio
            entry_fee_remaining -= allocated_entry_fee
            funding_accum -= allocated_funding

            if pos.side == Side.LONG:
                gross_pnl = (exit_fill - pos.entry_price) * close_qty
            else:
                gross_pnl = (pos.entry_price - exit_fill) * close_qty

            total_fee = allocated_entry_fee + exit_fee
            net_pnl = gross_pnl - total_fee - allocated_funding
            cash += gross_pnl - exit_fee

            risk_usd = abs(pos.entry_price - pos.initial_sl) * close_qty
            r_mult = (net_pnl / risk_usd) if risk_usd > 0 else 0.0

            trades.append(
                TradeRecord(
                    position_id=pos.position_id,
                    symbol=pos.symbol,
                    side=pos.side,
                    qty=close_qty,
                    entry_price=pos.entry_price,
                    exit_price=exit_fill,
                    initial_sl=pos.initial_sl,
                    entry_time_ms=pos.opened_at_ms,
                    exit_time_ms=exit_ts_ms,
                    exit_reason=reason,
                    gross_pnl=gross_pnl,
                    fee_paid=total_fee,
                    funding_paid=allocated_funding,
                    net_pnl=net_pnl,
                    r_multiple=r_mult,
                    hold_minutes=(exit_ts_ms - pos.opened_at_ms) / 60000.0,
                )
            )

        for candle in candles:
            # 1. Terapkan Funding Rate 8-jam jika ada posisi aktif pada boundary UTC
            if active_pos is not None:
                f_rate = self._find_funding_rate(candle.timestamp_ms, funding_rates)
                if f_rate is not None:
                    notional = active_pos.qty * candle.open
                    # Positif f_rate: LONG membayar, SHORT menerima
                    paid = (
                        notional * f_rate
                        if active_pos.side == Side.LONG
                        else -notional * f_rate
                    )
                    cash -= paid
                    funding_accum += paid

            # 2. Cek eksekusi intra-candle SL / TP pada posisi aktif
            if active_pos is not None:
                sl = active_pos.current_sl
                if active_pos.side == Side.LONG:
                    sl_hit = candle.low <= sl
                    tp_target = (
                        active_pos.tp_price
                        if active_pos.tp_price is not None
                        else (
                            active_pos.partial_tp_price
                            if not active_pos.partial_tp_taken
                            else None
                        )
                    )
                    tp_hit = tp_target is not None and candle.high >= tp_target
                else:
                    sl_hit = candle.high >= sl
                    tp_target = (
                        active_pos.tp_price
                        if active_pos.tp_price is not None
                        else (
                            active_pos.partial_tp_price
                            if not active_pos.partial_tp_taken
                            else None
                        )
                    )
                    tp_hit = tp_target is not None and candle.low <= tp_target

                # Tie-breaker konservatif: jika SL & TP tersentuh di bar yang sama, SL menang
                if sl_hit:
                    # Jika candle open sudah gap melewati SL, isi di candle.open
                    if active_pos.side == Side.LONG:
                        fill_ref = min(candle.open, sl) if candle.open < sl else sl
                    else:
                        fill_ref = max(candle.open, sl) if candle.open > sl else sl
                    sl_reason = (
                        ExitReason.INITIAL_SL
                        if abs(sl - active_pos.initial_sl) < 1e-9
                        else ExitReason.TRAILING_SL
                    )
                    close_portion(
                        pos=active_pos,
                        close_qty=active_pos.qty,
                        raw_exit_price=fill_ref,
                        exit_ts_ms=candle.timestamp_ms,
                        reason=sl_reason,
                    )
                    active_pos = None
                    entry_fee_remaining = 0.0
                    funding_accum = 0.0
                elif tp_hit and tp_target is not None:
                    if active_pos.tp_price is not None:
                        close_portion(
                            pos=active_pos,
                            close_qty=active_pos.qty,
                            raw_exit_price=tp_target,
                            exit_ts_ms=candle.timestamp_ms,
                            reason=ExitReason.TAKE_PROFIT,
                        )
                        active_pos = None
                        entry_fee_remaining = 0.0
                        funding_accum = 0.0
                    elif (
                        active_pos.partial_tp_price is not None
                        and not active_pos.partial_tp_taken
                    ):
                        p_qty = round_step_down(
                            active_pos.qty * self.strategy_config.partial_tp_pct,
                            self.precision.step_size,
                        )
                        rem_qty = active_pos.qty - p_qty
                        if p_qty >= self.precision.min_qty and rem_qty >= self.precision.min_qty:
                            close_portion(
                                pos=active_pos,
                                close_qty=p_qty,
                                raw_exit_price=tp_target,
                                exit_ts_ms=candle.timestamp_ms,
                                reason=ExitReason.PARTIAL_TP,
                            )
                            active_pos.qty = round_step_down(
                                active_pos.qty - p_qty,
                                self.precision.step_size,
                            )
                            active_pos.partial_tp_taken = True
                            if self.strategy_config.move_sl_to_breakeven:
                                be_sl = round_tick(
                                    active_pos.entry_price,
                                    self.precision.tick_size,
                                )
                                if active_pos.side == Side.LONG:
                                    active_pos.current_sl = max(active_pos.current_sl, be_sl)
                                else:
                                    active_pos.current_sl = min(active_pos.current_sl, be_sl)

            # 3. Evaluasi strategi pada penutupan candle 5m
            mark_equity = cash + (
                self._unrealized_pnl(active_pos, candle.close) if active_pos is not None else 0.0
            )
            actions = strategy.on_candle_close(
                symbol=symbol,
                candle=candle,
                equity=mark_equity,
                active_position=active_pos,
                total_open_positions=1 if active_pos is not None else 0,
                total_open_risk_pct=active_pos.risk_pct if active_pos is not None else 0.0,
                precision=self.precision,
            )

            for act in actions:
                if isinstance(act, SkipSignalLog):
                    skipped_signals.append(act)
                elif isinstance(act, UpdateStopLossAction) and active_pos is not None:
                    active_pos.current_sl = act.new_sl
                elif isinstance(act, ClosePositionAction) and active_pos is not None:
                    close_portion(
                        pos=active_pos,
                        close_qty=active_pos.qty,
                        raw_exit_price=candle.close,
                        exit_ts_ms=candle.timestamp_ms + FIVE_MINUTES_MS,
                        reason=act.exit_reason,
                    )
                    active_pos = None
                    entry_fee_remaining = 0.0
                    funding_accum = 0.0
                elif isinstance(act, OpenPositionAction):
                    pos_seq += 1
                    fill_price = self._apply_slippage(candle.close, act.side, is_entry=True)
                    fee = act.qty * fill_price * self.backtest_config.taker_fee_pct
                    cash -= fee
                    entry_fee_remaining = fee
                    funding_accum = 0.0
                    active_pos = PositionState(
                        position_id=f"BT-{pos_seq}",
                        symbol=symbol,
                        side=act.side,
                        qty=act.qty,
                        entry_price=fill_price,
                        initial_sl=act.initial_sl,
                        current_sl=act.initial_sl,
                        tp_price=act.tp_price,
                        partial_tp_price=act.partial_tp_price,
                        partial_tp_taken=False,
                        risk_pct=act.risk_pct,
                        pyramid_count=1,
                        opened_at_ms=candle.timestamp_ms + FIVE_MINUTES_MS,
                    )
                elif isinstance(act, PyramidAddAction) and active_pos is not None:
                    fill_price = self._apply_slippage(candle.close, act.side, is_entry=True)
                    fee = act.add_qty * fill_price * self.backtest_config.taker_fee_pct
                    cash -= fee
                    entry_fee_remaining += fee
                    total_qty = active_pos.qty + act.add_qty
                    avg_entry = (
                        (active_pos.entry_price * active_pos.qty) + (fill_price * act.add_qty)
                    ) / total_qty
                    active_pos.qty = total_qty
                    active_pos.entry_price = avg_entry
                    active_pos.current_sl = act.new_sl
                    active_pos.risk_pct += act.risk_pct
                    active_pos.pyramid_count += 1

            final_bar_equity = cash + (
                self._unrealized_pnl(active_pos, candle.close) if active_pos is not None else 0.0
            )
            equity_curve.append(
                EquityPoint(
                    timestamp_ms=candle.timestamp_ms + FIVE_MINUTES_MS,
                    equity=final_bar_equity,
                )
            )

        # Tutup sisa posisi aktif pada bar terakhir agar laporan PnL final bersih
        if active_pos is not None:
            last_candle = candles[-1]
            close_portion(
                pos=active_pos,
                close_qty=active_pos.qty,
                raw_exit_price=last_candle.close,
                exit_ts_ms=last_candle.timestamp_ms + FIVE_MINUTES_MS,
                reason=ExitReason.END_OF_BACKTEST,
            )
            if equity_curve:
                equity_curve[-1] = EquityPoint(
                    timestamp_ms=equity_curve[-1].timestamp_ms,
                    equity=cash,
                )

        return BacktestResult(
            symbol=symbol,
            strategy_config=self.strategy_config,
            backtest_config=self.backtest_config,
            trades=trades,
            equity_curve=equity_curve,
            skipped_signals=skipped_signals,
            final_equity=cash,
        )
