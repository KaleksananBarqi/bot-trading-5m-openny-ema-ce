"""Unit test persistence SQLite (WAL mode) dan CRUD BotRepository."""

from pathlib import Path

import pytest

from bot.core.models import ExitMode, ExitReason, Side, StrategyConfig
from bot.persistence.db import Database
from bot.persistence.repositories import BotRepository, StoredOrder, StoredPosition, StoredTrade


@pytest.mark.asyncio
async def test_sqlite_wal_and_repository_crud(tmp_path: Path) -> None:
    """Memastikan WAL aktif dan CRUD config/position/order/trade/log berjalan konsisten."""
    db_file = tmp_path / "bot.db"
    db = Database(db_file)
    await db.connect()

    try:
        cur = await db.conn.execute("PRAGMA journal_mode;")
        row = await cur.fetchone()
        assert str(row[0]).lower() == "wal"

        repo = BotRepository(db)

        # Config versioning
        cfg1 = StrategyConfig(symbols=["BTCUSDT"], exit_mode=ExitMode.TRAILING_PURE)
        cfg2 = StrategyConfig(symbols=["BTCUSDT", "ETHUSDT"], exit_mode=ExitMode.HYBRID)
        await repo.save_config(cfg1)
        await repo.save_config(cfg2)
        latest = await repo.get_latest_config()
        assert latest is not None
        assert latest.exit_mode == ExitMode.HYBRID
        assert latest.symbols == ["BTCUSDT", "ETHUSDT"]

        # Position upsert & lookup
        pos = StoredPosition(
            position_id="POS-1",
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
        await repo.upsert_position(pos)
        open_list = await repo.get_open_positions("paper")
        assert len(open_list) == 1
        assert open_list[0].sl_order_id == "SL-1"

        # Update SL order
        pos.current_sl = 49000.0
        pos.sl_order_id = "SL-2"
        pos.updated_at_ms = 2000
        await repo.upsert_position(pos)
        fetched = await repo.get_open_position_by_symbol("paper", "BTCUSDT")
        assert fetched is not None
        assert fetched.current_sl == pytest.approx(49000.0)
        assert fetched.sl_order_id == "SL-2"

        # Order & Trade & Log
        await repo.record_order(
            StoredOrder(
                order_id="SL-2",
                position_id="POS-1",
                mode="paper",
                symbol="BTCUSDT",
                order_type="STOP_MARKET",
                side=Side.SHORT,
                qty=0.1,
                stop_price=49000.0,
                reduce_only=True,
                status="NEW",
                created_at_ms=2000,
            )
        )
        await repo.mark_position_closed("POS-1", 3000)
        assert await repo.get_open_positions("paper") == []

        await repo.record_trade(
            StoredTrade(
                position_id="POS-1",
                mode="paper",
                symbol="BTCUSDT",
                side=Side.LONG,
                qty=0.1,
                entry_price=50000.0,
                exit_price=51000.0,
                initial_sl=48000.0,
                gross_pnl=100.0,
                fee_paid=5.0,
                funding_paid=0.0,
                net_pnl=95.0,
                r_multiple=0.475,
                exit_reason=ExitReason.TRAILING_SL,
                opened_at_ms=1000,
                closed_at_ms=3000,
            )
        )
        trades = await repo.list_trades("paper")
        assert len(trades) == 1
        assert trades[0].net_pnl == pytest.approx(95.0)

        await repo.add_log("INFO", "ENTRY", "Masuk posisi BTCUSDT", symbol="BTCUSDT")
        logs = await repo.list_logs()
        assert len(logs) == 1
        assert logs[0].event_type == "ENTRY"
    finally:
        await db.close()
