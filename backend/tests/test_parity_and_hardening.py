"""Uji paritas Backtest vs Paper Runner, crash recovery, multi-pair limit, dan WS reconnect."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from bot.backtest.data_loader import generate_synthetic_candles
from bot.backtest.simulator import BacktestConfig, BacktestSimulator
from bot.core.models import (
    Candle,
    ExitMode,
    ExitReason,
    MarketPrecision,
    OpenPositionAction,
    SkipSignalLog,
    StrategyConfig,
)
from bot.engine.runner import TradingEngineRunner
from bot.execution.base import BotStatus, ExecutionMode
from bot.execution.binance_adapter import BinanceExecutionAdapter
from bot.execution.paper_broker import PaperBroker
from bot.persistence.db import Database
from bot.persistence.repositories import BotRepository

FIVE_MIN_MS = 5 * 60 * 1000


@pytest.mark.asyncio
async def test_parity_backtest_simulator_vs_paper_runner(tmp_path: Path) -> None:
    """Trade yang sudah tertutup di BacktestSimulator harus identik dengan TradingEngineRunner."""
    candles = generate_synthetic_candles(num_days=20, seed=77)
    cfg = StrategyConfig(symbols=["BTCUSDT"], exit_mode=ExitMode.TRAILING_PURE)
    prec = MarketPrecision()

    sim = BacktestSimulator(
        strategy_config=cfg,
        backtest_config=BacktestConfig(
            initial_capital=10000.0,
            taker_fee_pct=0.0005,
            slippage_pct=0.0002,
            fallback_funding_rate=0.0,
        ),
        precision=prec,
    )
    bt_res = sim.run("BTCUSDT", candles)
    bt_closed = [t for t in bt_res.trades if t.exit_reason != ExitReason.END_OF_BACKTEST]

    db = Database(tmp_path / "parity.db")
    await db.connect()
    try:
        repo = BotRepository(db)
        broker = PaperBroker(
            initial_equity=10000.0,
            taker_fee_pct=0.0005,
            slippage_pct=0.0002,
            precision=prec,
            candle_source={"BTCUSDT": []},
        )
        runner = TradingEngineRunner(
            mode=ExecutionMode.PAPER,
            strategy_config=cfg,
            gateway=broker,
            repo=repo,
        )
        await runner.start(start_watchers=False)

        for c in candles:
            await runner.process_closed_candle("BTCUSDT", c)

        runner_trades = list(reversed(await repo.list_trades("paper", limit=500)))
        assert len(runner_trades) == len(bt_closed)
        assert len(runner_trades) > 0

        for bt_t, run_t in zip(bt_closed, runner_trades, strict=True):
            assert run_t.side == bt_t.side
            assert run_t.exit_reason == bt_t.exit_reason
            assert run_t.qty == pytest.approx(bt_t.qty, rel=1e-6)
            assert run_t.entry_price == pytest.approx(bt_t.entry_price, rel=1e-6)
            assert run_t.exit_price == pytest.approx(bt_t.exit_price, rel=1e-6)
            assert run_t.net_pnl == pytest.approx(bt_t.net_pnl, rel=1e-4)
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_crash_recovery_restart_continues_trailing_sl(tmp_path: Path) -> None:
    """Setelah restart & SL hilang, Reconciler memasang ulang SL lalu runner tetap men-trail."""
    db_path = tmp_path / "crash.db"
    ny_open_dt = datetime(2025, 1, 13, 14, 30, tzinfo=UTC)
    start_ms = int((ny_open_dt - timedelta(minutes=5 * 10)).timestamp() * 1000)

    hist = [
        Candle(
            timestamp_ms=start_ms + i * FIVE_MIN_MS,
            open=50000.0,
            high=50050.0,
            low=49950.0,
            close=50000.0,
        )
        for i in range(10)
    ]

    cfg = StrategyConfig(
        symbols=["BTCUSDT"],
        ema_length=3,
        ce_atr_period=3,
        ce_atr_multiplier=2.0,
        min_sl_step_pct=0.001,
    )
    prec = MarketPrecision(step_size=0.001, tick_size=0.1)

    broker = PaperBroker(
        initial_equity=10000.0,
        precision=prec,
        candle_source={"BTCUSDT": hist},
    )

    # Sesi #1: buka posisi lalu simulasi crash
    db1 = Database(db_path)
    await db1.connect()
    try:
        repo1 = BotRepository(db1)
        runner1 = TradingEngineRunner(ExecutionMode.PAPER, cfg, broker, repo1)
        await runner1.start(start_watchers=False)

        ny_candle = Candle(
            timestamp_ms=int(ny_open_dt.timestamp() * 1000),
            open=50000.0,
            high=50550.0,
            low=49980.0,
            close=50500.0,
        )
        await runner1.process_closed_candle("BTCUSDT", ny_candle)
        pos1 = await repo1.get_open_position_by_symbol("paper", "BTCUSDT")
        assert pos1 is not None
        initial_sl = pos1.initial_sl
    finally:
        await db1.close()

    # Simulasikan order SL sempat hilang saat downtime
    await broker.cancel_all_orders("BTCUSDT")
    assert await broker.fetch_open_orders("BTCUSDT") == []

    # Sesi #2: restart dengan SQLite & broker yang sama
    db2 = Database(db_path)
    await db2.connect()
    try:
        repo2 = BotRepository(db2)
        runner2 = TradingEngineRunner(ExecutionMode.PAPER, cfg, broker, repo2)
        report = await runner2.start(start_watchers=False)

        assert runner2.status == BotStatus.RUNNING
        assert len(report.restored_sl_orders) == 1
        assert len(await broker.fetch_open_orders("BTCUSDT")) == 1

        # Candle reli baru masuk ke runner #2 -> SL harus bergeser naik
        rally = Candle(
            timestamp_ms=int(ny_open_dt.timestamp() * 1000) + FIVE_MIN_MS,
            open=50500.0,
            high=51600.0,
            low=50490.0,
            close=51500.0,
        )
        await runner2.process_closed_candle("BTCUSDT", rally)
        pos2 = await repo2.get_open_position_by_symbol("paper", "BTCUSDT")
        assert pos2 is not None
        assert pos2.current_sl > initial_sl
    finally:
        await db2.close()


@pytest.mark.asyncio
async def test_multi_pair_max_concurrent_positions_limit(tmp_path: Path) -> None:
    """Memastikan batas max_concurrent_positions menolak entry pada pair ke-2."""
    db = Database(tmp_path / "multipair.db")
    await db.connect()
    try:
        repo = BotRepository(db)
        ny_open_dt = datetime(2025, 1, 13, 14, 30, tzinfo=UTC)
        start_ms = int((ny_open_dt - timedelta(minutes=5 * 5)).timestamp() * 1000)

        btc_hist = [
            Candle(
                timestamp_ms=start_ms + i * FIVE_MIN_MS,
                open=50000.0,
                high=50050.0,
                low=49950.0,
                close=50000.0,
            )
            for i in range(5)
        ]
        eth_hist = [
            Candle(
                timestamp_ms=start_ms + i * FIVE_MIN_MS,
                open=3000.0,
                high=3010.0,
                low=2990.0,
                close=3000.0,
            )
            for i in range(5)
        ]

        broker = PaperBroker(
            initial_equity=10000.0,
            candle_source={"BTCUSDT": btc_hist, "ETHUSDT": eth_hist},
        )
        cfg = StrategyConfig(
            symbols=["BTCUSDT", "ETHUSDT"],
            max_concurrent_positions=1,
            ema_length=3,
            ce_atr_period=3,
            ce_atr_multiplier=2.0,
        )
        runner = TradingEngineRunner(ExecutionMode.PAPER, cfg, broker, repo)
        await runner.start(start_watchers=False)

        ny_ts = int(ny_open_dt.timestamp() * 1000)
        btc_acts = await runner.process_closed_candle(
            "BTCUSDT",
            Candle(timestamp_ms=ny_ts, open=50000.0, high=50500.0, low=49980.0, close=50450.0),
        )
        eth_acts = await runner.process_closed_candle(
            "ETHUSDT",
            Candle(timestamp_ms=ny_ts, open=3000.0, high=3060.0, low=2995.0, close=3050.0),
        )

        assert any(isinstance(a, OpenPositionAction) for a in btc_acts)
        assert any(isinstance(a, SkipSignalLog) for a in eth_acts)
        open_positions = await repo.get_open_positions("paper")
        assert len(open_positions) == 1
        assert open_positions[0].symbol == "BTCUSDT"
    finally:
        await db.close()


class _FlakyWatchExchange:
    """Mock ccxt.pro exchange yang gagal sekali lalu menghasilkan candle baru."""

    def __init__(self) -> None:
        self.calls = 0

    async def watch_ohlcv(self, symbol: str, timeframe: str = "5m") -> list[list[float]]:
        self.calls += 1
        if self.calls == 1:
            raise ConnectionError("Simulasi WS terputus sesaat")
        if self.calls == 2:
            return [[1000, 100.0, 105.0, 95.0, 102.0, 10.0]]
        return [
            [1000, 100.0, 105.0, 95.0, 102.0, 10.0],
            [301000, 102.0, 106.0, 101.0, 104.0, 12.0],
        ]


@pytest.mark.asyncio
async def test_binance_adapter_websocket_auto_reconnect(monkeypatch: pytest.MonkeyPatch) -> None:
    """watch_closed_candles harus otomatis pulih setelah error WS dan men-yield bar tertutup."""
    adapter = BinanceExecutionAdapter(ExecutionMode.TESTNET, "k", "s")
    adapter._exchange = _FlakyWatchExchange()

    async def _fast_sleep(_sec: float) -> None:
        return None

    monkeypatch.setattr(asyncio, "sleep", _fast_sleep)

    stream = adapter.watch_closed_candles("BTCUSDT", "5m")
    closed = await asyncio.wait_for(stream.__anext__(), timeout=2.0)
    adapter._closing = True
    await stream.aclose()

    assert closed.timestamp_ms == 1000
    assert closed.close == pytest.approx(102.0)
