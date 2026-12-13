"""Implementasi core strategi NY Open 5m EMA + Chandelier Exit (100% pure)."""

from __future__ import annotations

from bot.core.clock import is_ny_open_5m_candle
from bot.core.indicators import ChandelierExitState, ChandelierValues, EMAState
from bot.core.models import (
    Candle,
    ClosePositionAction,
    ExitMode,
    ExitReason,
    MarketPrecision,
    OpenPositionAction,
    OverlapPolicy,
    PositionState,
    PyramidAddAction,
    Side,
    SkipSignalLog,
    StrategyAction,
    StrategyConfig,
    UpdateStopLossAction,
)
from bot.core.risk import calculate_position_size, round_tick


class NYOpenEMACEStrategy:
    """Strategi NY Open Momentum + Wide Trailing Stop (Chandelier Exit).

    Class ini bebas dari segala bentuk I/O agar dapat dijalankan secara identik
    di mode Backtest, Paper Trading, Testnet, maupun Live Trading.
    """

    def __init__(self, config: StrategyConfig) -> None:
        self.config = config
        self._emas: dict[str, EMAState] = {}
        self._ces: dict[str, ChandelierExitState] = {}
        self._last_ema: dict[str, float | None] = {}
        self._last_ce: dict[str, ChandelierValues | None] = {}

    def _ensure_indicators(self, symbol: str) -> tuple[EMAState, ChandelierExitState]:
        """Menyiapkan instance indikator per simbol jika belum terdaftar."""
        if symbol not in self._emas:
            self._emas[symbol] = EMAState(length=self.config.ema_length)
            self._ces[symbol] = ChandelierExitState(
                atr_period=self.config.ce_atr_period,
                multiplier=self.config.ce_atr_multiplier,
                use_close=self.config.ce_use_close,
            )
            self._last_ema[symbol] = None
            self._last_ce[symbol] = None
        return self._emas[symbol], self._ces[symbol]

    def get_indicator_snapshot(self, symbol: str) -> tuple[float | None, ChandelierValues | None]:
        """Mengembalikan nilai EMA dan Chandelier Exit terakhir untuk keperluan chart/log."""
        return self._last_ema.get(symbol), self._last_ce.get(symbol)

    def warmup_candle(self, symbol: str, candle: Candle) -> None:
        """Memasukkan candle historis hanya untuk warm-up indikator tanpa memicu sinyal."""
        ema_state, ce_state = self._ensure_indicators(symbol)
        self._last_ema[symbol] = ema_state.update(candle.close)
        self._last_ce[symbol] = ce_state.update(candle)

    def _compute_trailing_sl_update(
        self,
        symbol: str,
        candle: Candle,
        position: PositionState,
        ce_vals: ChandelierValues,
        precision: MarketPrecision,
    ) -> UpdateStopLossAction | None:
        """Menghitung pembaruan Trailing SL dengan aturan ratcheting & minimum step."""
        if self.config.exit_mode == ExitMode.FIXED_RR:
            return None

        if position.side == Side.LONG:
            candidate = round_tick(ce_vals.raw_long_stop, precision.tick_size)
            # Ratcheting: untuk LONG, SL hanya boleh naik dan tidak boleh melewati harga close
            if candidate <= position.current_sl or candidate >= candle.close:
                return None
            step_pct = (candidate - position.current_sl) / position.current_sl
            tick_diff = candidate - position.current_sl
        else:
            candidate = round_tick(ce_vals.raw_short_stop, precision.tick_size)
            # Ratcheting: untuk SHORT, SL hanya boleh turun dan tidak boleh di bawah harga close
            if candidate >= position.current_sl or candidate <= candle.close:
                return None
            step_pct = (position.current_sl - candidate) / position.current_sl
            tick_diff = position.current_sl - candidate

        # Wajib memenuhi threshold minimum pergeseran SL agar hemat rate-limit API
        if step_pct < self.config.min_sl_step_pct or tick_diff < precision.tick_size * 0.99:
            return None

        return UpdateStopLossAction(
            symbol=symbol,
            position_id=position.position_id,
            old_sl=position.current_sl,
            new_sl=candidate,
            reason=(
                f"Trailing CE update ({position.side.value}): "
                f"{position.current_sl:.4f} -> {candidate:.4f}"
            ),
        )

    def _build_entry_targets(
        self,
        entry_price: float,
        initial_sl: float,
        side: Side,
        precision: MarketPrecision,
    ) -> tuple[float | None, float | None]:
        """Menghitung target TP (FIXED_RR) atau Partial TP (HYBRID)."""
        sl_dist = abs(entry_price - initial_sl)
        if self.config.exit_mode == ExitMode.FIXED_RR:
            raw_tp = (
                entry_price + sl_dist * self.config.fixed_rr_ratio
                if side == Side.LONG
                else entry_price - sl_dist * self.config.fixed_rr_ratio
            )
            return round_tick(raw_tp, precision.tick_size), None

        if self.config.exit_mode == ExitMode.HYBRID:
            raw_partial = (
                entry_price + sl_dist * self.config.partial_tp_rr
                if side == Side.LONG
                else entry_price - sl_dist * self.config.partial_tp_rr
            )
            return None, round_tick(raw_partial, precision.tick_size)

        return None, None

    def _prepare_open_action(
        self,
        symbol: str,
        candle: Candle,
        signal_side: Side,
        ce_vals: ChandelierValues,
        equity: float,
        precision: MarketPrecision,
        reason_prefix: str,
    ) -> OpenPositionAction | SkipSignalLog:
        """Menyiapkan OpenPositionAction lengkap dengan Pure Entry Anchor & Sizing Guard."""
        raw_sl = ce_vals.raw_long_stop if signal_side == Side.LONG else ce_vals.raw_short_stop
        initial_sl = round_tick(raw_sl, precision.tick_size)

        sizing = calculate_position_size(
            equity=equity,
            entry_price=candle.close,
            initial_sl=initial_sl,
            side=signal_side,
            config=self.config,
            precision=precision,
        )
        if sizing.rejected:
            return SkipSignalLog(
                symbol=symbol,
                side=signal_side,
                reason=sizing.reject_reason or "Ditolak oleh risk guard.",
            )

        tp_price, partial_tp_price = self._build_entry_targets(
            entry_price=candle.close,
            initial_sl=initial_sl,
            side=signal_side,
            precision=precision,
        )

        return OpenPositionAction(
            symbol=symbol,
            side=signal_side,
            qty=sizing.qty,
            entry_price_ref=candle.close,
            initial_sl=initial_sl,
            tp_price=tp_price,
            partial_tp_price=partial_tp_price,
            risk_pct=sizing.actual_risk_pct,
            effective_leverage=sizing.effective_leverage,
            estimated_liq_price=sizing.estimated_liq_price,
            reason=reason_prefix,
        )

    def on_candle_close(
        self,
        symbol: str,
        candle: Candle,
        equity: float,
        active_position: PositionState | None = None,
        total_open_positions: int = 0,
        total_open_risk_pct: float = 0.0,
        precision: MarketPrecision | None = None,
    ) -> list[StrategyAction]:
        """Memproses penutupan satu candle 5m secara deterministik.

        Urutan evaluasi:
        1. Update indikator EMA dan Chandelier Exit.
        2. Jika belum selesai warm-up, tidak ada aksi.
        3. Evaluasi Trailing SL jika ada posisi aktif.
        4. Jika candle ini adalah NY Open (`09:30–09:35 ET`), evaluasi sinyal entry
           beserta aturan overlap & batas risiko portofolio.
        """
        prec = precision or MarketPrecision()
        ema_state, ce_state = self._ensure_indicators(symbol)

        ema_val = ema_state.update(candle.close)
        ce_vals = ce_state.update(candle)
        self._last_ema[symbol] = ema_val
        self._last_ce[symbol] = ce_vals

        if ema_val is None or ce_vals is None:
            return []

        actions: list[StrategyAction] = []
        will_close_active = False

        # 1. Evaluasi sinyal NY Open terlebih dahulu untuk mendeteksi kebutuhan Close & Reverse
        is_ny_candle = is_ny_open_5m_candle(candle.timestamp_ms, self.config)
        signal_side: Side | None = None
        if is_ny_candle:
            if candle.close > ema_val:
                signal_side = Side.LONG
            elif candle.close < ema_val:
                signal_side = Side.SHORT
            else:
                actions.append(
                    SkipSignalLog(
                        symbol=symbol,
                        side=None,
                        reason=f"Close ({candle.close:.4f}) tepat sama dengan EMA ({ema_val:.4f}).",
                    )
                )

        # Cek apakah sinyal akan menutup posisi lama (Close & Reverse)
        if (
            active_position is not None
            and signal_side is not None
            and self.config.overlap_policy == OverlapPolicy.CLOSE_REVERSE
            and signal_side != active_position.side
        ):
            will_close_active = True

        # 2. Update Trailing SL jika posisi aktif tetap dipertahankan
        if active_position is not None and not will_close_active:
            sl_action = self._compute_trailing_sl_update(
                symbol=symbol,
                candle=candle,
                position=active_position,
                ce_vals=ce_vals,
                precision=prec,
            )
            if sl_action is not None:
                actions.append(sl_action)

        if signal_side is None:
            return actions

        # 3. Tangani sinyal entry saat posisi masih aktif atau belum ada posisi
        if active_position is not None:
            policy = self.config.overlap_policy

            if policy == OverlapPolicy.IGNORE:
                actions.append(
                    SkipSignalLog(
                        symbol=symbol,
                        side=signal_side,
                        reason=(
                            f"Sinyal {signal_side.value} diabaikan (OverlapPolicy=ignore, "
                            f"posisi {active_position.side.value} masih aktif)."
                        ),
                    )
                )
                return actions

            if policy == OverlapPolicy.CLOSE_REVERSE:
                if signal_side == active_position.side:
                    actions.append(
                        SkipSignalLog(
                            symbol=symbol,
                            side=signal_side,
                            reason=(
                                f"Sinyal {signal_side.value} searah dengan posisi aktif; "
                                "Close & Reverse dilewati."
                            ),
                        )
                    )
                    return actions

                actions.append(
                    ClosePositionAction(
                        symbol=symbol,
                        position_id=active_position.position_id,
                        exit_reason=ExitReason.CLOSE_REVERSE,
                        reason=(
                            f"Close & Reverse dari {active_position.side.value} ke "
                            f"{signal_side.value} pada NY Open."
                        ),
                    )
                )
                open_action = self._prepare_open_action(
                    symbol=symbol,
                    candle=candle,
                    signal_side=signal_side,
                    ce_vals=ce_vals,
                    equity=equity,
                    precision=prec,
                    reason_prefix=(
                        f"NY Open Close & Reverse {signal_side.value}: "
                        f"close={candle.close:.4f}, ema={ema_val:.4f}"
                    ),
                )
                actions.append(open_action)
                return actions

            if policy == OverlapPolicy.PYRAMID:
                if signal_side != active_position.side:
                    actions.append(
                        SkipSignalLog(
                            symbol=symbol,
                            side=signal_side,
                            reason=(
                                f"Sinyal {signal_side.value} berlawanan arah pada mode Pyramid; "
                                "sinyal dilewati."
                            ),
                        )
                    )
                    return actions
                if active_position.pyramid_count >= self.config.max_pyramid_entries:
                    actions.append(
                        SkipSignalLog(
                            symbol=symbol,
                            side=signal_side,
                            reason=(
                                f"Batas max_pyramid_entries ({self.config.max_pyramid_entries}) "
                                "sudah tercapai."
                            ),
                        )
                    )
                    return actions
                if total_open_risk_pct + self.config.risk_per_trade_pct > (
                    self.config.max_total_risk_pct + 1e-9
                ):
                    actions.append(
                        SkipSignalLog(
                            symbol=symbol,
                            side=signal_side,
                            reason=(
                                "Pyramid ditolak: total risiko portofolio akan melebihi "
                                f"max_total_risk_pct ({self.config.max_total_risk_pct:.2%})."
                            ),
                        )
                    )
                    return actions

                # Gunakan SL ratcheted paling aman antara current_sl dan kandidat CE baru
                raw_ce_sl = (
                    ce_vals.raw_long_stop if signal_side == Side.LONG else ce_vals.raw_short_stop
                )
                ce_sl_rounded = round_tick(raw_ce_sl, prec.tick_size)
                anchor_sl = (
                    max(active_position.current_sl, ce_sl_rounded)
                    if signal_side == Side.LONG
                    else min(active_position.current_sl, ce_sl_rounded)
                )
                sizing = calculate_position_size(
                    equity=equity,
                    entry_price=candle.close,
                    initial_sl=anchor_sl,
                    side=signal_side,
                    config=self.config,
                    precision=prec,
                )
                if sizing.rejected:
                    actions.append(
                        SkipSignalLog(
                            symbol=symbol,
                            side=signal_side,
                            reason=sizing.reject_reason or "Pyramid ditolak oleh risk guard.",
                        )
                    )
                    return actions

                actions.append(
                    PyramidAddAction(
                        symbol=symbol,
                        position_id=active_position.position_id,
                        side=signal_side,
                        add_qty=sizing.qty,
                        entry_price_ref=candle.close,
                        new_sl=anchor_sl,
                        risk_pct=sizing.actual_risk_pct,
                        reason=(
                            f"Pyramid entry #{active_position.pyramid_count + 1} "
                            f"{signal_side.value}: close={candle.close:.4f}, ema={ema_val:.4f}"
                        ),
                    )
                )
                return actions

        # 4. Tidak ada posisi aktif pada simbol ini -> cek batas portofolio global
        if total_open_positions >= self.config.max_concurrent_positions:
            actions.append(
                SkipSignalLog(
                    symbol=symbol,
                    side=signal_side,
                    reason=(
                        f"Batas max_concurrent_positions ({self.config.max_concurrent_positions}) "
                        "sudah penuh."
                    ),
                )
            )
            return actions

        if (
            total_open_risk_pct + self.config.risk_per_trade_pct
            > self.config.max_total_risk_pct + 1e-9
        ):
            actions.append(
                SkipSignalLog(
                    symbol=symbol,
                    side=signal_side,
                    reason=(
                        "Batas max_total_risk_pct "
                        f"({self.config.max_total_risk_pct:.2%}) akan terlewati."
                    ),
                )
            )
            return actions

        open_action = self._prepare_open_action(
            symbol=symbol,
            candle=candle,
            signal_side=signal_side,
            ce_vals=ce_vals,
            equity=equity,
            precision=prec,
            reason_prefix=(
                f"NY Open {signal_side.value}: close={candle.close:.4f} vs ema={ema_val:.4f}"
            ),
        )
        actions.append(open_action)
        return actions
