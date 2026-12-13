"""Definisi aplikasi FastAPI REST + WebSocket serta penyajian static frontend."""

from __future__ import annotations

import csv
import io
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from bot.api.schemas import (
    BacktestRunRequest,
    BacktestRunResponse,
    BotStartRequest,
    ChartCandlePoint,
    ConfigUpdateResponse,
    KillSwitchRequest,
    StatusSnapshotResponse,
)
from bot.api.state import BotAppState
from bot.config import AppSettings
from bot.core.models import StrategyConfig


def create_app(settings: AppSettings | None = None) -> FastAPI:
    """Membuat instance FastAPI beserta lifecycle startup/shutdown."""
    state = BotAppState(settings=settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await state.startup()
        try:
            yield
        finally:
            await state.shutdown()

    api = FastAPI(
        title="NY Open EMA + Chandelier Exit Trading Bot API",
        version="0.1.0",
        lifespan=lifespan,
    )
    api.state.bot = state

    api.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:5173",
            "http://localhost:5173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @api.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @api.get("/api/status", response_model=StatusSnapshotResponse)
    async def get_status() -> StatusSnapshotResponse:
        return await state.get_status_snapshot()

    @api.get("/api/config", response_model=StrategyConfig)
    async def get_config() -> StrategyConfig:
        return state.active_config

    @api.put("/api/config", response_model=ConfigUpdateResponse)
    async def put_config(cfg: StrategyConfig) -> ConfigUpdateResponse:
        return await state.update_config(cfg)

    @api.post("/api/bot/start", response_model=StatusSnapshotResponse)
    async def start_bot(req: BotStartRequest) -> StatusSnapshotResponse:
        try:
            return await state.start_bot(mode=req.mode, paper_equity=req.paper_equity)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @api.post("/api/bot/stop", response_model=StatusSnapshotResponse)
    async def stop_bot() -> StatusSnapshotResponse:
        return await state.stop_bot()

    @api.post("/api/bot/kill-switch")
    async def kill_switch(req: KillSwitchRequest) -> dict:
        report = await state.kill_switch(req.reason)
        return {
            "cancelled_orders": report.cancelled_orders,
            "closed_positions": report.closed_positions,
            "errors": report.errors,
            "status": (await state.get_status_snapshot()).status,
        }

    @api.get("/api/trades")
    async def list_trades(mode: str | None = None, limit: int = 200) -> list[dict]:
        rows = await state.repo.list_trades(mode=mode, limit=limit)
        return [r.model_dump() for r in rows]

    @api.get("/api/trades/export.csv")
    async def export_live_trades_csv(mode: str | None = None) -> StreamingResponse:
        rows = await state.repo.list_trades(mode=mode, limit=5000)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "position_id",
                "mode",
                "symbol",
                "side",
                "qty",
                "entry_price",
                "exit_price",
                "initial_sl",
                "gross_pnl",
                "fee_paid",
                "funding_paid",
                "net_pnl",
                "r_multiple",
                "exit_reason",
                "opened_at_utc",
                "closed_at_utc",
            ]
        )
        for r in rows:
            writer.writerow(
                [
                    r.position_id,
                    r.mode,
                    r.symbol,
                    r.side.value,
                    f"{r.qty:.6f}",
                    f"{r.entry_price:.4f}",
                    f"{r.exit_price:.4f}",
                    f"{r.initial_sl:.4f}",
                    f"{r.gross_pnl:.4f}",
                    f"{r.fee_paid:.4f}",
                    f"{r.funding_paid:.4f}",
                    f"{r.net_pnl:.4f}",
                    f"{r.r_multiple:.4f}",
                    r.exit_reason.value,
                    datetime.fromtimestamp(r.opened_at_ms / 1000.0, tz=UTC).isoformat(),
                    datetime.fromtimestamp(r.closed_at_ms / 1000.0, tz=UTC).isoformat(),
                ]
            )
        buf.seek(0)
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=bot_trades.csv"},
        )

    @api.get("/api/logs")
    async def list_logs(limit: int = 100) -> list[dict]:
        rows = await state.repo.list_logs(limit=limit)
        return [r.model_dump() for r in rows]

    @api.get("/api/chart/{symbol}", response_model=list[ChartCandlePoint])
    async def get_live_chart(symbol: str) -> list[ChartCandlePoint]:
        buf = state.live_candles.get(symbol.upper())
        return list(buf) if buf else []

    @api.post("/api/backtest/run", response_model=BacktestRunResponse)
    async def run_backtest(req: BacktestRunRequest) -> BacktestRunResponse:
        try:
            return await state.run_backtest(req)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @api.get("/api/backtest/export.csv")
    async def export_backtest_csv() -> StreamingResponse:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "position_id",
                "symbol",
                "side",
                "qty",
                "entry_price",
                "exit_price",
                "initial_sl",
                "entry_time_utc",
                "exit_time_utc",
                "exit_reason",
                "gross_pnl",
                "fee_paid",
                "funding_paid",
                "net_pnl",
                "r_multiple",
                "hold_minutes",
            ]
        )
        for t in state.last_backtest_trades:
            writer.writerow(
                [
                    t.position_id,
                    t.symbol,
                    t.side.value,
                    f"{t.qty:.6f}",
                    f"{t.entry_price:.4f}",
                    f"{t.exit_price:.4f}",
                    f"{t.initial_sl:.4f}",
                    datetime.fromtimestamp(t.entry_time_ms / 1000.0, tz=UTC).isoformat(),
                    datetime.fromtimestamp(t.exit_time_ms / 1000.0, tz=UTC).isoformat(),
                    t.exit_reason.value,
                    f"{t.gross_pnl:.4f}",
                    f"{t.fee_paid:.4f}",
                    f"{t.funding_paid:.4f}",
                    f"{t.net_pnl:.4f}",
                    f"{t.r_multiple:.4f}",
                    f"{t.hold_minutes:.1f}",
                ]
            )
        buf.seek(0)
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=backtest_trades.csv"},
        )

    @api.websocket("/ws/live")
    async def ws_live(websocket: WebSocket) -> None:
        await state.ws_hub.connect(websocket)
        try:
            snapshot = await state.get_status_snapshot()
            await websocket.send_json({"event": "snapshot", **snapshot.model_dump()})
            while True:
                # Jaga koneksi tetap hidup menunggu pesan/ping dari klien
                await websocket.receive_text()
        except WebSocketDisconnect:
            state.ws_hub.disconnect(websocket)
        except Exception:  # noqa: BLE001
            state.ws_hub.disconnect(websocket)

    # Sajikan build produksi frontend jika tersedia (untuk mode 1-server lokal)
    dist_dir = Path(__file__).resolve().parents[4] / "frontend" / "dist"
    if dist_dir.exists():
        api.mount("/", StaticFiles(directory=str(dist_dir), html=True), name="frontend")

    return api


app = create_app()
