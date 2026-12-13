"""Unit test position sizing dinamis, pembulatan presisi, leverage cap, dan Liquidation Guard."""

import pytest

from bot.core.models import MarketPrecision, Side, StrategyConfig
from bot.core.risk import (
    calculate_position_size,
    estimate_liquidation_price,
    round_step_down,
    round_tick,
)


def test_decimal_rounding_step_and_tick() -> None:
    """Pembulatan step_size harus floor dan tick_size ke kelipatan terdekat."""
    assert round_step_down(1.2399, 0.01) == pytest.approx(1.23)
    assert round_step_down(0.0009, 0.001) == pytest.approx(0.0)
    assert round_tick(50123.46, 0.1) == pytest.approx(50123.5)


def test_position_sizing_one_percent_risk() -> None:
    """Risiko 1% dari equity $10,000 dengan jarak SL $500 harus menghasilkan 0.2 BTC."""
    cfg = StrategyConfig(risk_per_trade_pct=0.01, max_leverage=5.0)
    prec = MarketPrecision(step_size=0.001, tick_size=0.1, min_qty=0.001, min_notional=5.0)

    res = calculate_position_size(
        equity=10000.0,
        entry_price=50000.0,
        initial_sl=49500.0,
        side=Side.LONG,
        config=cfg,
        precision=prec,
    )
    assert res.rejected is False
    assert res.qty == pytest.approx(0.2)
    assert res.actual_risk_pct == pytest.approx(0.01)
    assert res.effective_leverage == pytest.approx(1.0)
    assert res.capped_by_leverage is False


def test_max_leverage_cap_enforced() -> None:
    """SL super ketat tidak boleh menembus batas max_leverage."""
    cfg = StrategyConfig(risk_per_trade_pct=0.02, max_leverage=5.0)
    prec = MarketPrecision(step_size=0.001, tick_size=0.1, min_qty=0.001, min_notional=5.0)

    # Jarak SL cuma $50 -> tanpa cap butuh 4 BTC (20x lev). Harus ter-cap di 5x = 1 BTC.
    res = calculate_position_size(
        equity=10000.0,
        entry_price=50000.0,
        initial_sl=49950.0,
        side=Side.LONG,
        config=cfg,
        precision=prec,
    )
    assert res.rejected is False
    assert res.capped_by_leverage is True
    assert res.qty <= 1.0
    assert res.effective_leverage <= 5.0


def test_liquidation_guard_prevents_liq_before_sl() -> None:
    """Jika leverage & buffer membuat likuidasi lebih dekat dari SL, guard mengecilkan qty."""
    cfg = StrategyConfig(
        risk_per_trade_pct=0.25,
        max_leverage=25.0,
        liq_safety_buffer_pct=0.05,
    )
    prec = MarketPrecision(
        step_size=0.001,
        tick_size=0.1,
        min_qty=0.001,
        min_notional=5.0,
        maintenance_margin_rate=0.02,
    )

    # Entry 50000, SL 49000 (jarak 2%). Raw eff_lev = 12.5x -> liq ~47000 > safe threshold 46550.
    res = calculate_position_size(
        equity=10000.0,
        entry_price=50000.0,
        initial_sl=49000.0,
        side=Side.LONG,
        config=cfg,
        precision=prec,
    )
    assert res.rejected is False
    assert res.adjusted_by_liq_guard is True
    liq = estimate_liquidation_price(50000.0, Side.LONG, res.effective_leverage, 0.02)
    assert liq < 49000.0 * (1.0 - cfg.liq_safety_buffer_pct)


def test_invalid_sl_direction_rejected() -> None:
    """SL LONG di atas entry atau SL SHORT di bawah entry harus ditolak bersih."""
    cfg = StrategyConfig()
    prec = MarketPrecision()

    bad_long = calculate_position_size(10000.0, 50000.0, 50100.0, Side.LONG, cfg, prec)
    assert bad_long.rejected is True

    bad_short = calculate_position_size(10000.0, 50000.0, 49900.0, Side.SHORT, cfg, prec)
    assert bad_short.rejected is True
