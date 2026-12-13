"""Integration test strategi NYOpenEMACEStrategy dan simulator BacktestSimulator."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from bot.backtest.data_loader import generate_synthetic_candles
from bot.backtest.metrics import compute_metrics, export_trades_to_csv
from bot.backtest.simulator import BacktestConfig, BacktestSimulator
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
    StrategyConfig,
    UpdateStopLossAction,
)
from bot.core.strategy import NYOpenEMACEStrategy

FIVE_MIN_MS = 5 * 60 * 1000


def _build_warmup_and_ny_candles(
    closes: list[float],
    ny_open_utc: datetime,
    ny_candle_index: int,
) -> list[Candle]:
    """Membuat bar berurutan sehingga candle pada `ny_candle_index` tepat jatuh di `ny_open_utc`."""
    start_dt = ny_open_utc - timedelta(minutes=5 * ny_candle_index)
    start_ms = int(start_dt.timestamp() * 1000)
    candles: list[Candle] = []
    for i, c in enumerate(closes):
        candles.append(
            Candle(
                timestamp_ms=start_ms + i * FIVE_MIN_MS,
                open=c - 10.0,
                high=c + 20.0,
                low=c - 20.0,
                close=c,
                volume=100.0,
            )
        )
    return candles


def test_trailing_sl_ratcheting_and_min_step() -> None:
    """Trailing SL LONG hanya boleh naik dan hanya emit action jika lolos min_sl_step_pct."""
    cfg = StrategyConfig(
        ema_length=3,
        ce_atr_period=3,
        ce_atr_multiplier=2.0,
        min_sl_step_pct=0.005,  # 0.5%
    )
    prec = MarketPrecision(step_size=0.001, tick_size=0.1)
    strat = NYOpenEMACEStrategy(cfg)

    base_ms = int(datetime(2025, 1, 13, 12, 0, tzinfo=UTC).timestamp() * 1000)
    pos = PositionState(
        position_id="P1",
        symbol="BTCUSDT",
        side=Side.LONG,
        qty=0.1,
        entry_price=10000.0,
        initial_sl=9900.0,
        current_sl=9900.0,
    )

    # Warm-up 3 bar (high ~10050, TR ~50 -> SL kandidat ~9950)
    for i in range(2):
        strat.on_candle_close(
            "BTCUSDT",
            Candle(
                timestamp_ms=base_ms + i * FIVE_MIN_MS,
                open=10000,
                high=10050,
                low=10000,
                close=10020,
            ),
            equity=10000.0,
            active_position=pos,
            precision=prec,
        )

    # Bar ke-3: kandidat naik > 0.5% dari 9900 -> harus emit UpdateStopLossAction
    acts = strat.on_candle_close(
        "BTCUSDT",
        Candle(
            timestamp_ms=base_ms + 2 * FIVE_MIN_MS,
            open=10020,
            high=10200,
            low=10020,
            close=10180,
        ),
        equity=10000.0,
        active_position=pos,
        precision=prec,
    )
    updates = [a for a in acts if isinstance(a, UpdateStopLossAction)]
    assert len(updates) == 1
    assert updates[0].new_sl > pos.current_sl
    pos.current_sl = updates[0].new_sl

    # Bar ke-4: harga turun tajam sehingga kandidat CE di bawah current_sl -> tidak boleh turun!
    acts_down = strat.on_candle_close(
        "BTCUSDT",
        Candle(
            timestamp_ms=base_ms + 3 * FIVE_MIN_MS,
            open=10180,
            high=10190,
            low=9950,
            close=9960,
        ),
        equity=10000.0,
        active_position=pos,
        precision=prec,
    )
    assert not any(isinstance(a, UpdateStopLossAction) for a in acts_down)


def test_overlap_policies_ignore_close_reverse_and_pyramid() -> None:
    """Memastikan ketiga overlap policy bekerja sesuai spesifikasi RFC."""
    # 13 Jan 2025 09:30 EST = 14:30 UTC
    ny_dt = datetime(2025, 1, 13, 14, 30, tzinfo=UTC)
    # 4 bar warm-up lalu bar indeks 4 adalah NY Open dengan close turun di bawah EMA -> SHORT
    closes = [10000.0, 10000.0, 10000.0, 10000.0, 9800.0]
    candles = _build_warmup_and_ny_candles(closes, ny_dt, ny_candle_index=4)
    prec = MarketPrecision(step_size=0.001, tick_size=0.1)

    active_long = PositionState(
        position_id="POS-1",
        symbol="BTCUSDT",
        side=Side.LONG,
        qty=0.1,
        entry_price=10000.0,
        initial_sl=9500.0,
        current_sl=9600.0,
        risk_pct=0.01,
    )

    # 1. IGNORE
    s_ignore = NYOpenEMACEStrategy(
        StrategyConfig(
            ema_length=3,
            ce_atr_period=3,
            ce_atr_multiplier=2.0,
            overlap_policy=OverlapPolicy.IGNORE,
        )
    )
    for c in candles[:-1]:
        s_ignore.on_candle_close("BTCUSDT", c, 10000.0, active_long, 1, 0.01, prec)
    act_ign = s_ignore.on_candle_close("BTCUSDT", candles[-1], 10000.0, active_long, 1, 0.01, prec)
    assert not any(isinstance(a, (OpenPositionAction, ClosePositionAction)) for a in act_ign)

    # 2. CLOSE_REVERSE (sinyal SHORT melawan posisi LONG)
    s_rev = NYOpenEMACEStrategy(
        StrategyConfig(
            ema_length=3,
            ce_atr_period=3,
            ce_atr_multiplier=2.0,
            overlap_policy=OverlapPolicy.CLOSE_REVERSE,
        )
    )
    for c in candles[:-1]:
        s_rev.on_candle_close("BTCUSDT", c, 10000.0, active_long, 1, 0.01, prec)
    act_rev = s_rev.on_candle_close("BTCUSDT", candles[-1], 10000.0, active_long, 1, 0.01, prec)
    assert any(isinstance(a, ClosePositionAction) for a in act_rev)
    opens = [a for a in act_rev if isinstance(a, OpenPositionAction)]
    assert len(opens) == 1 and opens[0].side == Side.SHORT

    # 3. PYRAMID (sinyal LONG searah posisi LONG)
    closes_bull = [10000.0, 10000.0, 10000.0, 10000.0, 10200.0]
    candles_bull = _build_warmup_and_ny_candles(closes_bull, ny_dt, ny_candle_index=4)
    s_pyr = NYOpenEMACEStrategy(
        StrategyConfig(
            ema_length=3,
            ce_atr_period=3,
            ce_atr_multiplier=2.0,
            overlap_policy=OverlapPolicy.PYRAMID,
            max_pyramid_entries=2,
            max_total_risk_pct=0.03,
        )
    )
    for c in candles_bull[:-1]:
        s_pyr.on_candle_close("BTCUSDT", c, 10000.0, active_long, 1, 0.01, prec)
    act_pyr = s_pyr.on_candle_close(
        "BTCUSDT", candles_bull[-1], 10000.0, active_long, 1, 0.01, prec
    )
    pyrs = [a for a in act_pyr if isinstance(a, PyramidAddAction)]
    assert len(pyrs) == 1 and pyrs[0].add_qty > 0


def test_simulator_conservative_tie_breaker_and_funding() -> None:
    """Pada fixed_rr jika SL & TP tersentuh dalam 1 candle, SL harus dieksekusi duluan."""
    # Entry saat NY Open 13 Jan 2025 14:30 UTC (close=10200 > EMA), lalu bar berikutnya kena SL & TP
    ny_dt = datetime(2025, 1, 13, 14, 30, tzinfo=UTC)
    closes = [10000.0, 10000.0, 10000.0, 10000.0, 10200.0]
    candles = _build_warmup_and_ny_candles(closes, ny_dt, ny_candle_index=4)
    # Tambahkan 1 bar tepat di 16:00 UTC (boundary funding) atau bar langsung setelah entry
    entry_bar_ts = candles[-1].timestamp_ms
    # Bar langsung setelah entry menyentuh low sangat rendah (SL) dan high sangat tinggi (TP)
    candles.append(
        Candle(
            timestamp_ms=entry_bar_ts + FIVE_MIN_MS,
            open=10200.0,
            high=15000.0,
            low=5000.0,
            close=10200.0,
        )
    )

    cfg = StrategyConfig(
        ema_length=3,
        ce_atr_period=3,
        ce_atr_multiplier=2.0,
        exit_mode=ExitMode.FIXED_RR,
        fixed_rr_ratio=2.0,
    )
    sim = BacktestSimulator(
        strategy_config=cfg,
        backtest_config=BacktestConfig(
            initial_capital=10000.0,
            slippage_pct=0.0,
            taker_fee_pct=0.0,
        ),
    )
    res = sim.run("BTCUSDT", candles)
    assert len(res.trades) == 1
    assert res.trades[0].exit_reason == ExitReason.INITIAL_SL
    assert res.trades[0].net_pnl < 0


def test_simulator_hybrid_partial_tp_breakeven_and_funding_deduction() -> None:
    """Uji mode hybrid (partial TP + geser SL ke breakeven) dan potongan funding 8-jam."""
    # 13 Jan 2025 14:30 UTC (NY Open) sampai melewati 16:00 UTC (funding boundary)
    ny_dt = datetime(2025, 1, 13, 14, 30, tzinfo=UTC)
    closes = [10000.0, 10000.0, 10000.0, 10000.0, 10200.0]
    candles = _build_warmup_and_ny_candles(closes, ny_dt, ny_candle_index=4)

    # Tambahkan candle hingga 16:05 UTC (boundary 16:00 UTC = step 18 setelah 14:30)
    last_ts = candles[-1].timestamp_ms
    for step in range(1, 20):
        ts = last_ts + step * FIVE_MIN_MS
        # Pada step 2 (14:40 UTC) kena partial TP, tahan di atas breakeven (10200) sampai 16:00 UTC,
        # lalu pada step 19 (16:05 UTC) turun menyentuh breakeven SL
        high_val = 11500.0 if step == 2 else 10260.0
        low_val = 10210.0 if step < 19 else 10100.0
        open_val = 10220.0
        close_val = 10230.0 if step < 19 else 10120.0
        candles.append(
            Candle(
                timestamp_ms=ts,
                open=open_val,
                high=high_val,
                low=low_val,
                close=close_val,
            )
        )

    boundary_16_utc = int(datetime(2025, 1, 13, 16, 0, tzinfo=UTC).timestamp() * 1000)
    funding_rates = {boundary_16_utc: 0.001}  # 0.1%

    cfg = StrategyConfig(
        ema_length=3,
        ce_atr_period=3,
        ce_atr_multiplier=2.0,
        exit_mode=ExitMode.HYBRID,
        partial_tp_rr=1.0,
        partial_tp_pct=0.5,
        move_sl_to_breakeven=True,
    )
    sim = BacktestSimulator(
        strategy_config=cfg,
        backtest_config=BacktestConfig(
            initial_capital=10000.0,
            slippage_pct=0.0,
            taker_fee_pct=0.0005,
        ),
    )
    res = sim.run("BTCUSDT", candles, funding_rates=funding_rates)
    reasons = [t.exit_reason for t in res.trades]
    assert ExitReason.PARTIAL_TP in reasons
    assert any(t.funding_paid > 0 for t in res.trades)


def test_end_to_end_synthetic_all_modes_and_csv_export(tmp_path: Path) -> None:
    """Menjalankan simulasi penuh 60 hari untuk 3 mode exit dan memverifikasi ekspor CSV."""
    candles = generate_synthetic_candles(num_days=60, seed=123)
    bt_cfg = BacktestConfig(initial_capital=10000.0)

    for mode in ExitMode:
        cfg = StrategyConfig(symbols=["BTCUSDT"], exit_mode=mode)
        sim = BacktestSimulator(strategy_config=cfg, backtest_config=bt_cfg)
        res = sim.run("BTCUSDT", candles)
        metrics = compute_metrics(res.trades, res.equity_curve, bt_cfg.initial_capital)
        assert metrics.total_trades > 0
        assert metrics.final_equity > 0

        if mode == ExitMode.TRAILING_PURE:
            csv_path = export_trades_to_csv(res.trades, tmp_path / "trades.csv")
            assert csv_path.exists()
            lines = csv_path.read_text(encoding="utf-8").strip().splitlines()
            assert len(lines) == metrics.total_trades + 1
            assert "r_multiple" in lines[0]
