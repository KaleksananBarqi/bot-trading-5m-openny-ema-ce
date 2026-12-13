"""Repository CRUD asinkron untuk konfigurasi, posisi, order, trade, dan log."""

from __future__ import annotations

import json
import time
from typing import Any

from pydantic import BaseModel

from bot.core.models import ExitReason, PositionState, Side, StrategyConfig
from bot.persistence.db import Database


def _now_ms() -> int:
    return int(time.time() * 1000)


class StoredPosition(BaseModel):
    """Representasi baris posisi pada SQLite."""

    position_id: str
    mode: str
    symbol: str
    side: Side
    qty: float
    entry_price: float
    initial_sl: float
    current_sl: float
    tp_price: float | None = None
    partial_tp_price: float | None = None
    partial_tp_taken: bool = False
    sl_order_id: str | None = None
    tp_order_id: str | None = None
    risk_pct: float = 0.01
    pyramid_count: int = 1
    entry_fee_paid: float = 0.0
    status: str = "OPEN"
    opened_at_ms: int
    updated_at_ms: int

    def to_strategy_state(self) -> PositionState:
        """Mengonversi StoredPosition ke PositionState murni untuk NYOpenEMACEStrategy."""
        return PositionState(
            position_id=self.position_id,
            symbol=self.symbol,
            side=self.side,
            qty=self.qty,
            entry_price=self.entry_price,
            initial_sl=self.initial_sl,
            current_sl=self.current_sl,
            tp_price=self.tp_price,
            partial_tp_price=self.partial_tp_price,
            partial_tp_taken=self.partial_tp_taken,
            risk_pct=self.risk_pct,
            pyramid_count=self.pyramid_count,
            opened_at_ms=self.opened_at_ms,
        )


class StoredOrder(BaseModel):
    """Audit trail order yang dikirim ke broker/exchange."""

    order_id: str
    position_id: str
    mode: str
    symbol: str
    order_type: str
    side: Side
    qty: float
    price: float | None = None
    stop_price: float | None = None
    reduce_only: bool = False
    status: str
    created_at_ms: int


class StoredTrade(BaseModel):
    """Riwayat penutupan trade lengkap dengan metrik R-Multiple dan biaya."""

    position_id: str
    mode: str
    symbol: str
    side: Side
    qty: float
    entry_price: float
    exit_price: float
    initial_sl: float
    gross_pnl: float
    fee_paid: float
    funding_paid: float
    net_pnl: float
    r_multiple: float
    exit_reason: ExitReason
    opened_at_ms: int
    closed_at_ms: int


class ExecutionLogEntry(BaseModel):
    """Catatan log event eksekusi dan error sistem."""

    id: int | None = None
    level: str
    event_type: str
    symbol: str | None = None
    message: str
    details: dict[str, Any] | None = None
    created_at_ms: int


class BotRepository:
    """Antarmuka penyimpanan state bot ke SQLite."""

    def __init__(self, db: Database) -> None:
        self.db = db

    async def save_config(self, config: StrategyConfig) -> int:
        """Menyimpan snapshot versi StrategyConfig terbaru."""
        cur = await self.db.conn.execute(
            "INSERT INTO strategy_configs (config_json, created_at_ms) VALUES (?, ?)",
            (config.model_dump_json(), _now_ms()),
        )
        await self.db.conn.commit()
        return int(cur.lastrowid or 0)

    async def get_latest_config(self) -> StrategyConfig | None:
        """Mengambil StrategyConfig versi paling baru dari database."""
        cur = await self.db.conn.execute(
            "SELECT config_json FROM strategy_configs ORDER BY id DESC LIMIT 1"
        )
        row = await cur.fetchone()
        if row is None:
            return None
        return StrategyConfig.model_validate_json(row["config_json"])

    async def upsert_position(self, pos: StoredPosition) -> None:
        """Menyimpan atau memperbarui state posisi di SQLite."""
        await self.db.conn.execute(
            """
            INSERT INTO positions (
                position_id, mode, symbol, side, qty, entry_price,
                initial_sl, current_sl, tp_price, partial_tp_price,
                partial_tp_taken, sl_order_id, tp_order_id, risk_pct,
                pyramid_count, entry_fee_paid, status, opened_at_ms, updated_at_ms
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(position_id) DO UPDATE SET
                qty = excluded.qty,
                entry_price = excluded.entry_price,
                current_sl = excluded.current_sl,
                tp_price = excluded.tp_price,
                partial_tp_price = excluded.partial_tp_price,
                partial_tp_taken = excluded.partial_tp_taken,
                sl_order_id = excluded.sl_order_id,
                tp_order_id = excluded.tp_order_id,
                risk_pct = excluded.risk_pct,
                pyramid_count = excluded.pyramid_count,
                entry_fee_paid = excluded.entry_fee_paid,
                status = excluded.status,
                updated_at_ms = excluded.updated_at_ms
            """,
            (
                pos.position_id,
                pos.mode,
                pos.symbol,
                pos.side.value,
                pos.qty,
                pos.entry_price,
                pos.initial_sl,
                pos.current_sl,
                pos.tp_price,
                pos.partial_tp_price,
                1 if pos.partial_tp_taken else 0,
                pos.sl_order_id,
                pos.tp_order_id,
                pos.risk_pct,
                pos.pyramid_count,
                pos.entry_fee_paid,
                pos.status,
                pos.opened_at_ms,
                pos.updated_at_ms,
            ),
        )
        await self.db.conn.commit()

    @staticmethod
    def _row_to_position(row: Any) -> StoredPosition:
        return StoredPosition(
            position_id=row["position_id"],
            mode=row["mode"],
            symbol=row["symbol"],
            side=Side(row["side"]),
            qty=float(row["qty"]),
            entry_price=float(row["entry_price"]),
            initial_sl=float(row["initial_sl"]),
            current_sl=float(row["current_sl"]),
            tp_price=float(row["tp_price"]) if row["tp_price"] is not None else None,
            partial_tp_price=(
                float(row["partial_tp_price"])
                if row["partial_tp_price"] is not None
                else None
            ),
            partial_tp_taken=bool(row["partial_tp_taken"]),
            sl_order_id=row["sl_order_id"],
            tp_order_id=row["tp_order_id"],
            risk_pct=float(row["risk_pct"]),
            pyramid_count=int(row["pyramid_count"]),
            entry_fee_paid=float(row["entry_fee_paid"]),
            status=row["status"],
            opened_at_ms=int(row["opened_at_ms"]),
            updated_at_ms=int(row["updated_at_ms"]),
        )

    async def get_open_positions(self, mode: str) -> list[StoredPosition]:
        """Mengambil seluruh posisi berstatus OPEN pada mode tertentu."""
        cur = await self.db.conn.execute(
            "SELECT * FROM positions WHERE mode = ? AND status = 'OPEN' ORDER BY opened_at_ms ASC",
            (mode,),
        )
        rows = await cur.fetchall()
        return [self._row_to_position(r) for r in rows]

    async def get_open_position_by_symbol(self, mode: str, symbol: str) -> StoredPosition | None:
        """Mengambil posisi OPEN untuk simbol tertentu pada mode tertentu."""
        cur = await self.db.conn.execute(
            """
            SELECT * FROM positions
            WHERE mode = ? AND symbol = ? AND status = 'OPEN'
            ORDER BY opened_at_ms DESC LIMIT 1
            """,
            (mode, symbol),
        )
        row = await cur.fetchone()
        return self._row_to_position(row) if row is not None else None

    async def mark_position_closed(self, position_id: str, updated_at_ms: int) -> None:
        """Menandai posisi sudah tertutup (CLOSED)."""
        await self.db.conn.execute(
            "UPDATE positions SET status = 'CLOSED', updated_at_ms = ? WHERE position_id = ?",
            (updated_at_ms, position_id),
        )
        await self.db.conn.commit()

    async def record_order(self, order: StoredOrder) -> None:
        """Mencatat atau memperbarui order di audit trail."""
        await self.db.conn.execute(
            """
            INSERT INTO orders (
                order_id, position_id, mode, symbol, order_type, side,
                qty, price, stop_price, reduce_only, status, created_at_ms
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(order_id) DO UPDATE SET
                status = excluded.status,
                price = excluded.price,
                stop_price = excluded.stop_price
            """,
            (
                order.order_id,
                order.position_id,
                order.mode,
                order.symbol,
                order.order_type,
                order.side.value,
                order.qty,
                order.price,
                order.stop_price,
                1 if order.reduce_only else 0,
                order.status,
                order.created_at_ms,
            ),
        )
        await self.db.conn.commit()

    async def record_trade(self, trade: StoredTrade) -> None:
        """Menyimpan catatan trade yang telah selesai."""
        await self.db.conn.execute(
            """
            INSERT INTO trades (
                position_id, mode, symbol, side, qty, entry_price, exit_price,
                initial_sl, gross_pnl, fee_paid, funding_paid, net_pnl,
                r_multiple, exit_reason, opened_at_ms, closed_at_ms
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trade.position_id,
                trade.mode,
                trade.symbol,
                trade.side.value,
                trade.qty,
                trade.entry_price,
                trade.exit_price,
                trade.initial_sl,
                trade.gross_pnl,
                trade.fee_paid,
                trade.funding_paid,
                trade.net_pnl,
                trade.r_multiple,
                trade.exit_reason.value,
                trade.opened_at_ms,
                trade.closed_at_ms,
            ),
        )
        await self.db.conn.commit()

    async def list_trades(self, mode: str | None = None, limit: int = 200) -> list[StoredTrade]:
        """Mengambil daftar riwayat trade terbaru."""
        if mode is not None:
            cur = await self.db.conn.execute(
                "SELECT * FROM trades WHERE mode = ? ORDER BY closed_at_ms DESC LIMIT ?",
                (mode, limit),
            )
        else:
            cur = await self.db.conn.execute(
                "SELECT * FROM trades ORDER BY closed_at_ms DESC LIMIT ?",
                (limit,),
            )
        rows = await cur.fetchall()
        return [
            StoredTrade(
                position_id=r["position_id"],
                mode=r["mode"],
                symbol=r["symbol"],
                side=Side(r["side"]),
                qty=float(r["qty"]),
                entry_price=float(r["entry_price"]),
                exit_price=float(r["exit_price"]),
                initial_sl=float(r["initial_sl"]),
                gross_pnl=float(r["gross_pnl"]),
                fee_paid=float(r["fee_paid"]),
                funding_paid=float(r["funding_paid"]),
                net_pnl=float(r["net_pnl"]),
                r_multiple=float(r["r_multiple"]),
                exit_reason=ExitReason(r["exit_reason"]),
                opened_at_ms=int(r["opened_at_ms"]),
                closed_at_ms=int(r["closed_at_ms"]),
            )
            for r in rows
        ]

    async def add_log(
        self,
        level: str,
        event_type: str,
        message: str,
        symbol: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        """Menambahkan entri log eksekusi ke SQLite."""
        details_json = json.dumps(details) if details is not None else None
        await self.db.conn.execute(
            """
            INSERT INTO execution_logs (
                level, event_type, symbol, message, details_json, created_at_ms
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (level, event_type, symbol, message, details_json, _now_ms()),
        )
        await self.db.conn.commit()

    async def list_logs(self, limit: int = 100) -> list[ExecutionLogEntry]:
        """Mengambil daftar log terbaru."""
        cur = await self.db.conn.execute(
            "SELECT * FROM execution_logs ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        rows = await cur.fetchall()
        return [
            ExecutionLogEntry(
                id=int(r["id"]),
                level=r["level"],
                event_type=r["event_type"],
                symbol=r["symbol"],
                message=r["message"],
                details=json.loads(r["details_json"]) if r["details_json"] else None,
                created_at_ms=int(r["created_at_ms"]),
            )
            for r in rows
        ]
