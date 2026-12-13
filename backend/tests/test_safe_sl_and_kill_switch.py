"""Integration test safe_replace_stop_loss, TradingEngineRunner, dan Emergency Kill Switch."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from bot.core.models import Candle, MarketPrecision, Side, StrategyConfig
from bot.engine.runner import TradingEngineRunner
from bot.execution.base import BotStatus, ExecutionMode, safe_replace_stop_loss
from bot.execution.paper_broker import PaperBroker
from bot.persistence.db import Database
from bot.persistence.repositories import BotRepository

FIVE_MIN_MS = 5 * 60 * 1000


class _BrokenCreateSLGateway(PaperBroker):
    """Broker tiruan untuk mensimulasikan kegagalan koneksi saat membuat STOP_MARKET baru."""

    async def place_stop_market_order(
        self,
        symbol: str,
        side: Side,
        qty: float,
        stop_price: float,
        reduce_only: bool = True,
    ) -> str:
        raise ConnectionError("Simulasi koneksi Binance terputus saat create SL baru.")


@pytest.mark.asyncio
async def test_safe_replace_sl_creates_new_before_cancelling_old() -> None:
    """Jika create SL baru gagal, order SL lama tidak boleh ikut terhapus."""
    broker = PaperBroker(initial_equity=10000.0)
    old_id = await broker.place_stop_market_order("BTCUSDT", Side.SHORT, 0.1, 48000.0)

    # Kasus sukses: create baru dulu baru cancel lama
    new_id = await safe_replace_stop_loss(broker, "BTCUSDT", Side.SHORT, 0.1, 49000.0, old_id)
    assert new_id != old_id
    orders = await broker.fetch_open_orders("BTCUSDT")
    assert len(orders) == 1
    assert orders[0].order_id == new_id
    assert orders[0].stop_price == pytest.approx(49000.0)

    # Kasus gagal: create baru error -> order lama harus tetap bertahan
    broken = _BrokenCreateSLGateway(initial_equity=10000.0)
    kept_id = await PaperBroker.place_stop_market_order(broken, "BTCUSDT", Side.SHORT, 0.1, 49000.0)
    with pytest.raises(ConnectionError):
        await safe_replace_stop_loss(broken, "BTCUSDT", Side.SHORT, 0.1, 49500.0, kept_id)
    kept_orders = await broken.fetch_open_orders("BTCUSDT")
    assert len(kept_orders) == 1
    assert kept_orders[0].order_id == kept_id


@pytest.mark.asyncio
async def test_runner_paper_entry_trailing_and_emergency_kill_switch(tmp_path: Path) -> None:
    """Uji end-to-end: warm-up -> NY Open entry -> trailing SL -> Emergency Kill Switch."""
    db = Database(tmp_path / "runner.db")
    await db.connect()

    try:
        repo = BotRepository(db)
        # 13 Jan 2025 09:30 EST = 14:30 UTC
        ny_open_dt = datetime(2025, 1, 13, 14, 30, tzinfo=UTC)
        start_dt = ny_open_dt - timedelta(minutes=5 * 10)
        start_ms = int(start_dt.timestamp() * 1000)

        # 10 bar historis datar untuk warm-up
        hist_candles = [
            Candle(
                timestamp_ms=start_ms + i * FIVE_MIN_MS,
                open=50000.0,
                high=50050.0,
                low=49950.0,
                close=50000.0,
            )
            for i in range(10)
        ]

        broker = PaperBroker(
            initial_equity=10000.0,
            precision=MarketPrecision(step_size=0.001, tick_size=0.1),
            candle_source={"BTCUSDT": hist_candles},
        )
        cfg = StrategyConfig(
            symbols=["BTCUSDT"],
            ema_length=3,
            ce_atr_period=3,
            ce_atr_multiplier=2.0,
            min_sl_step_pct=0.001,
        )
        runner = TradingEngineRunner(
            mode=ExecutionMode.PAPER,
            strategy_config=cfg,
            gateway=broker,
            repo=repo,
        )

        events: list[str] = []
        runner.add_event_listener(lambda ev: events.append(str(ev["event"])))

        report = await runner.start(start_watchers=False)
        assert report.requires_manual_intervention is False
        assert runner.status == BotStatus.RUNNING

        # Candle NY Open close di atas EMA (50500 > 50000) -> harus buka LONG + pasang STOP_MARKET
        ny_candle = Candle(
            timestamp_ms=int(ny_open_dt.timestamp() * 1000),
            open=50000.0,
            high=50550.0,
            low=49980.0,
            close=50500.0,
        )
        await runner.process_closed_candle("BTCUSDT", ny_candle)

        pos = await repo.get_open_position_by_symbol("paper", "BTCUSDT")
        assert pos is not None
        assert pos.side == Side.LONG
        assert pos.sl_order_id is not None

        # Candle berikutnya reli tajam -> Trailing SL harus bergeser naik
        rally_candle = Candle(
            timestamp_ms=int(ny_open_dt.timestamp() * 1000) + FIVE_MIN_MS,
            open=50500.0,
            high=51500.0,
            low=50480.0,
            close=51400.0,
        )
        await runner.process_closed_candle("BTCUSDT", rally_candle)

        pos_after_trail = await repo.get_open_position_by_symbol("paper", "BTCUSDT")
        assert pos_after_trail is not None
        assert pos_after_trail.current_sl > pos.initial_sl
        assert pos_after_trail.sl_order_id != pos.sl_order_id

        # Jalankan Emergency Kill Switch
        ks_report = await runner.emergency_kill_switch("Uji Kill Switch")
        assert runner.status == BotStatus.STOPPED
        assert ks_report.cancelled_orders >= 1
        assert ks_report.closed_positions == 1
        assert ks_report.errors == []

        assert await repo.get_open_positions("paper") == []
        assert await broker.fetch_open_positions(["BTCUSDT"]) == []
        assert await broker.fetch_open_orders("BTCUSDT") == []
        trades = await repo.list_trades("paper")
        assert len(trades) == 1
        assert "kill_switch" in events
    finally:
        await db.close()
