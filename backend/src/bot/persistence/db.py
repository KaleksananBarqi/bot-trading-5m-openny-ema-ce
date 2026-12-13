"""Manajemen koneksi dan skema SQLite (mode WAL) via aiosqlite."""

from __future__ import annotations

from pathlib import Path

import aiosqlite

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS strategy_configs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    config_json TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS positions (
    position_id TEXT PRIMARY KEY,
    mode TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    qty REAL NOT NULL,
    entry_price REAL NOT NULL,
    initial_sl REAL NOT NULL,
    current_sl REAL NOT NULL,
    tp_price REAL,
    partial_tp_price REAL,
    partial_tp_taken INTEGER NOT NULL DEFAULT 0,
    sl_order_id TEXT,
    tp_order_id TEXT,
    risk_pct REAL NOT NULL,
    pyramid_count INTEGER NOT NULL DEFAULT 1,
    entry_fee_paid REAL NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL,
    opened_at_ms INTEGER NOT NULL,
    updated_at_ms INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_positions_mode_status
    ON positions(mode, status, symbol);

CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    position_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    symbol TEXT NOT NULL,
    order_type TEXT NOT NULL,
    side TEXT NOT NULL,
    qty REAL NOT NULL,
    price REAL,
    stop_price REAL,
    reduce_only INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    position_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    qty REAL NOT NULL,
    entry_price REAL NOT NULL,
    exit_price REAL NOT NULL,
    initial_sl REAL NOT NULL,
    gross_pnl REAL NOT NULL,
    fee_paid REAL NOT NULL,
    funding_paid REAL NOT NULL,
    net_pnl REAL NOT NULL,
    r_multiple REAL NOT NULL,
    exit_reason TEXT NOT NULL,
    opened_at_ms INTEGER NOT NULL,
    closed_at_ms INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS execution_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    level TEXT NOT NULL,
    event_type TEXT NOT NULL,
    symbol TEXT,
    message TEXT NOT NULL,
    details_json TEXT,
    created_at_ms INTEGER NOT NULL
);
"""


class Database:
    """Wrapper koneksi SQLite asinkron dengan WAL aktif untuk reliabilitas crash recovery."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._conn: aiosqlite.Connection | None = None

    @property
    def conn(self) -> aiosqlite.Connection:
        """Mengembalikan koneksi aktif atau memunculkan RuntimeError jika belum terhubung."""
        if self._conn is None:
            raise RuntimeError("Database belum terhubung. Panggil connect() terlebih dahulu.")
        return self._conn

    async def connect(self) -> None:
        """Membuka koneksi SQLite, mengaktifkan WAL, dan membuat tabel jika belum ada."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(str(self.db_path))
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL;")
        await self._conn.execute("PRAGMA synchronous=NORMAL;")
        await self._conn.execute("PRAGMA foreign_keys=ON;")
        await self.init_schema()

    async def init_schema(self) -> None:
        """Menjalankan DDL pembuatan tabel dan indeks."""
        await self.conn.executescript(SCHEMA_SQL)
        # Migrasi ringan untuk DB lama yang belum memiliki kolom entry_fee_paid
        cur = await self.conn.execute("PRAGMA table_info(positions)")
        cols = {row["name"] for row in await cur.fetchall()}
        if "entry_fee_paid" not in cols:
            await self.conn.execute(
                "ALTER TABLE positions ADD COLUMN entry_fee_paid REAL NOT NULL DEFAULT 0.0"
            )
        await self.conn.commit()

    async def close(self) -> None:
        """Menutup koneksi SQLite dengan aman."""
        if self._conn is not None:
            await self._conn.close()
            self._conn = None
