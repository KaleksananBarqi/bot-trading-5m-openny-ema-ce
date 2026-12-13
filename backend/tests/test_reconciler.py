"""Unit test StartupReconciler untuk Kasus A, Kasus B, dan Kasus C."""

from pathlib import Path

import pytest

from bot.core.models import Side
from bot.execution.base import ExecutionMode
from bot.execution.paper_broker import PaperBroker
from bot.execution.reconciler import StartupReconciler
from bot.persistence.db import Database
from bot.persistence.repositories import BotRepository, StoredPosition


@pytest.mark.asyncio
async def test_reconciler_case_a_restores_missing_sl_order(tmp_path: Path) -> None:
    """Kasus A: Posisi cocok di SQLite & Exchange, namun order SL hilang -> pasang ulang."""
    db = Database(tmp_path / "bot.db")
    await db.connect()
    try:
        repo = BotRepository(db)
        broker = PaperBroker(initial_equity=10000.0)
        broker.set_mark_price("BTCUSDT", 50000.0)
        await broker.place_market_order("BTCUSDT", Side.LONG, 0.1, ref_price=50000.0)

        await repo.upsert_position(
            StoredPosition(
                position_id="POS-A",
                mode="paper",
                symbol="BTCUSDT",
                side=Side.LONG,
                qty=0.1,
                entry_price=50000.0,
                initial_sl=48000.0,
                current_sl=48500.0,
                sl_order_id="SL-HILANG",
                opened_at_ms=1000,
                updated_at_ms=1000,
            )
        )

        reconciler = StartupReconciler(broker, repo)
        report = await reconciler.reconcile(ExecutionMode.PAPER, ["BTCUSDT"])

        assert report.requires_manual_intervention is False
        assert report.resumed_positions == ["POS-A"]
        assert report.restored_sl_orders == ["POS-A"]

        open_orders = await broker.fetch_open_orders("BTCUSDT")
        assert len(open_orders) == 1
        assert open_orders[0].order_type == "STOP_MARKET"
        assert open_orders[0].stop_price == pytest.approx(48500.0)

        updated_pos = await repo.get_open_position_by_symbol("paper", "BTCUSDT")
        assert updated_pos is not None
        assert updated_pos.sl_order_id == open_orders[0].order_id
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_reconciler_case_b_closes_stale_db_position(tmp_path: Path) -> None:
    """Kasus B: SQLite OPEN tetapi di Exchange sudah CLOSED -> tandai CLOSED & catat trade."""
    db = Database(tmp_path / "bot.db")
    await db.connect()
    try:
        repo = BotRepository(db)
        broker = PaperBroker(initial_equity=10000.0)

        await repo.upsert_position(
            StoredPosition(
                position_id="POS-B",
                mode="paper",
                symbol="BTCUSDT",
                side=Side.LONG,
                qty=0.1,
                entry_price=50000.0,
                initial_sl=48000.0,
                current_sl=48000.0,
                sl_order_id="SL-1",
                opened_at_ms=1000,
                updated_at_ms=1000,
            )
        )

        reconciler = StartupReconciler(broker, repo)
        report = await reconciler.reconcile(ExecutionMode.PAPER, ["BTCUSDT"])

        assert report.requires_manual_intervention is False
        assert report.closed_stale_positions == ["POS-B"]
        assert await repo.get_open_positions("paper") == []
        trades = await repo.list_trades("paper")
        assert len(trades) == 1
        assert trades[0].position_id == "POS-B"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_reconciler_case_c_untracked_position_not_touched(tmp_path: Path) -> None:
    """Kasus C: Posisi manual di Exchange tidak ada di SQLite -> jangan sentuh & pause."""
    db = Database(tmp_path / "bot.db")
    await db.connect()
    try:
        repo = BotRepository(db)
        broker = PaperBroker(initial_equity=10000.0)
        broker.set_mark_price("ETHUSDT", 3000.0)
        await broker.place_market_order("ETHUSDT", Side.SHORT, 1.0, ref_price=3000.0)

        reconciler = StartupReconciler(broker, repo)
        report = await reconciler.reconcile(ExecutionMode.PAPER, ["ETHUSDT"])

        assert report.requires_manual_intervention is True
        assert report.untracked_exchange_positions == ["ETHUSDT"]

        # Posisi manual di broker harus tetap utuh
        ex_pos = await broker.fetch_open_positions(["ETHUSDT"])
        assert len(ex_pos) == 1
        assert ex_pos[0].qty == pytest.approx(1.0)
    finally:
        await db.close()
