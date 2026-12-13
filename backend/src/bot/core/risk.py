"""Kalkulasi position sizing dinamis, pembulatan presisi exchange, dan Liquidation Guard."""

from __future__ import annotations

from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from bot.core.models import (
    MarketPrecision,
    Side,
    SizingResult,
    StrategyConfig,
)


def round_step_down(value: float, step: float) -> float:
    """Membulatkan kuantitas ke bawah mengikuti `step_size` exchange secara eksak."""
    if value <= 0 or step <= 0:
        return 0.0
    d_val = Decimal(str(value))
    d_step = Decimal(str(step))
    floored = (d_val // d_step) * d_step
    return float(floored.quantize(d_step, rounding=ROUND_DOWN))


def round_tick(price: float, tick: float) -> float:
    """Membulatkan harga ke kelipatan `tick_size` terdekat."""
    if price <= 0 or tick <= 0:
        return 0.0
    d_price = Decimal(str(price))
    d_tick = Decimal(str(tick))
    steps = (d_price / d_tick).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return float((steps * d_tick).quantize(d_tick))


def estimate_liquidation_price(
    entry_price: float,
    side: Side,
    leverage: float,
    mmr: float = 0.004,
) -> float:
    """Menghitung estimasi harga likuidasi (pendekatan konservatif Isolated Margin).

    Untuk posisi LONG: liq = entry * (1 - 1/leverage + mmr)
    Untuk posisi SHORT: liq = entry * (1 + 1/leverage - mmr)
    Jika leverage <= 1 pada LONG, harga likuidasi dikunci minimal 0.0.
    """
    if entry_price <= 0 or leverage <= 0:
        return 0.0
    inv_lev = 1.0 / leverage
    if side == Side.LONG:
        return max(0.0, entry_price * (1.0 - inv_lev + mmr))
    return entry_price * (1.0 + inv_lev - mmr)


def _is_liquidation_safe(
    entry_price: float,
    initial_sl: float,
    side: Side,
    liq_price: float,
    buffer_pct: float,
) -> bool:
    """Memastikan harga likuidasi berada cukup jauh di luar Stop Loss."""
    if side == Side.LONG:
        # Untuk LONG, harga likuidasi wajib lebih rendah dari SL dikurangi buffer
        safe_threshold = initial_sl * (1.0 - buffer_pct)
        return liq_price < safe_threshold
    # Untuk SHORT, harga likuidasi wajib lebih tinggi dari SL ditambah buffer
    safe_threshold = initial_sl * (1.0 + buffer_pct)
    return liq_price > safe_threshold


def _max_safe_leverage_for_sl(
    entry_price: float,
    initial_sl: float,
    side: Side,
    mmr: float,
    buffer_pct: float,
) -> float:
    """Menghitung leverage efektif maksimum agar likuidasi tidak mendahului SL."""
    if side == Side.LONG:
        safe_liq = initial_sl * (1.0 - buffer_pct)
        # safe_liq >= entry * (1 - 1/L + mmr)  =>  1/L > 1 + mmr - safe_liq/entry
        denom = 1.0 + mmr - (safe_liq / entry_price)
    else:
        safe_liq = initial_sl * (1.0 + buffer_pct)
        # safe_liq <= entry * (1 + 1/L - mmr)  =>  1/L > safe_liq/entry - 1 + mmr
        denom = (safe_liq / entry_price) - 1.0 + mmr

    if denom <= 0:
        return 0.0
    # Beri margin kecil 0.99 agar tegas berada di sisi aman
    return max(0.0, (1.0 / denom) * 0.99)


def calculate_position_size(
    equity: float,
    entry_price: float,
    initial_sl: float,
    side: Side,
    config: StrategyConfig,
    precision: MarketPrecision,
) -> SizingResult:
    """Menghitung ukuran posisi dinamis berdasarkan 1% risk dengan Leverage Cap & Liq Guard."""
    if equity <= 0:
        return SizingResult(rejected=True, reject_reason="Equity harus > 0.")
    if entry_price <= 0 or initial_sl <= 0:
        return SizingResult(rejected=True, reject_reason="Harga entry dan SL harus > 0.")

    # Validasi arah Stop Loss
    if side == Side.LONG and initial_sl >= entry_price:
        return SizingResult(
            rejected=True,
            reject_reason=(
                f"Initial SL LONG ({initial_sl:.4f}) >= entry ({entry_price:.4f}); sinyal dilewati."
            ),
        )
    if side == Side.SHORT and initial_sl <= entry_price:
        return SizingResult(
            rejected=True,
            reject_reason=(
                f"Initial SL SHORT ({initial_sl:.4f}) <= entry ({entry_price:.4f}); "
                "sinyal dilewati."
            ),
        )

    sl_distance = abs(entry_price - initial_sl)
    risk_amount = equity * config.risk_per_trade_pct
    raw_qty = risk_amount / sl_distance

    capped_by_leverage = False
    adjusted_by_liq_guard = False

    # 1. Terapkan batas Max Leverage Cap
    max_notional = equity * config.max_leverage
    if raw_qty * entry_price > max_notional:
        raw_qty = max_notional / entry_price
        capped_by_leverage = True

    # 2. Terapkan Liquidation Guard
    # Evaluasi leverage efektif posisi terhadap equity akun (dan juga min 1x/effective)
    eff_lev = (raw_qty * entry_price) / equity
    if eff_lev > 0:
        liq_check = estimate_liquidation_price(
            entry_price=entry_price,
            side=side,
            leverage=eff_lev,
            mmr=precision.maintenance_margin_rate,
        )
        if not _is_liquidation_safe(
            entry_price=entry_price,
            initial_sl=initial_sl,
            side=side,
            liq_price=liq_check,
            buffer_pct=config.liq_safety_buffer_pct,
        ):
            safe_lev = _max_safe_leverage_for_sl(
                entry_price=entry_price,
                initial_sl=initial_sl,
                side=side,
                mmr=precision.maintenance_margin_rate,
                buffer_pct=config.liq_safety_buffer_pct,
            )
            if safe_lev <= 0:
                return SizingResult(
                    rejected=True,
                    reject_reason="Liquidation Guard: jarak SL terlalu lebar untuk dilindungi.",
                )
            safe_notional = equity * safe_lev
            if safe_notional < raw_qty * entry_price:
                raw_qty = safe_notional / entry_price
                adjusted_by_liq_guard = True

    # 3. Pembulatan ke bawah sesuai step_size exchange
    qty = round_step_down(raw_qty, precision.step_size)
    if qty < precision.min_qty:
        return SizingResult(
            rejected=True,
            reject_reason=(
                f"Kuantitas ({qty}) di bawah min_qty ({precision.min_qty}) "
                "setelah sizing & pembulatan."
            ),
        )

    notional = qty * entry_price
    if notional < precision.min_notional:
        return SizingResult(
            rejected=True,
            reject_reason=(
                f"Nilai notional ({notional:.2f}) di bawah min_notional "
                f"({precision.min_notional:.2f})."
            ),
        )

    final_eff_lev = notional / equity
    final_liq = estimate_liquidation_price(
        entry_price=entry_price,
        side=side,
        leverage=max(final_eff_lev, 1e-9),
        mmr=precision.maintenance_margin_rate,
    )
    actual_risk_pct = (qty * sl_distance) / equity

    return SizingResult(
        qty=qty,
        notional=notional,
        effective_leverage=final_eff_lev,
        estimated_liq_price=final_liq,
        actual_risk_pct=actual_risk_pct,
        capped_by_leverage=capped_by_leverage,
        adjusted_by_liq_guard=adjusted_by_liq_guard,
        rejected=False,
    )
