"""Manajemen state runtime backend, WebSocket Hub, dan eksekusi backtest untuk API."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from datetime import UTC, datetime
from typing import Any

from fastapi import WebSocket

from bot.api.schemas import (
    BacktestChartBundle,
    BacktestMetricsDTO,
    BacktestRunRequest,
    BacktestRunResponse,
    BacktestTradeDTO,
    ChartCandlePoint,
    ChartMarkerPoint,
    ConfigUpdateResponse,
    EquityPointDTO,
    StatusSnapshotResponse,
)
from bot.backtest.data_loader import BinanceHistoricalDataLoader, generate_synthetic_candles
from bot.backtest.metrics import BacktestMetrics, compute_metrics
from bot.backtest.simulator import BacktestConfig, BacktestSimulator, TradeRecord
from bot.config import AppSettings
from bot.core.indicators import ChandelierExitState, EMAState
from bot.core.models import Candle, ExitMode, Side, StrategyConfig
from bot.engine.runner import KillSwitchReport, TradingEngineRunner
from bot.execution.base import BotStatus, ExecutionGateway, ExecutionMode
from bot.execution.binance_adapter import BinanceExecutionAdapter
from bot.execution.paper_broker import PaperBroker
from bot.notifications.notifier import NotificationDispatcher
from bot.persistence.db import Database
from bot.persistence.repositories import BotRepository

logger = logging.getLogger(__name__)


class WebSocketHub:
    """Mengelola koneksi WebSocket klien GUI dan broadcast event real-time."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        """Menerima koneksi WebSocket baru."""
        await ws.accept()
        self._connections.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        """Menghapus koneksi WebSocket yang terputus."""
        self._connections.discard(ws)

    async def broadcast(self, payload: dict[str, Any]) -> None:
        """Mengirim JSON payload ke semua klien tanpa melempar error bila ada klien putus."""
        if not self._connections:
            return
        dead: list[WebSocket] = []
        for ws in list(self._connections):
            try:
                await ws.send_json(payload)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self._connections.discard(ws)


def _metrics_to_dto(mode_name: str, m: BacktestMetrics) -> BacktestMetricsDTO:
    pf = 999.99 if m.profit_factor == float("inf") else m.profit_factor
    return BacktestMetricsDTO(
        mode=mode_name,
        initial_capital=m.initial_capital,
        final_equity=round(m.final_equity, 2),
        net_profit_usd=round(m.net_profit_usd, 2),
        net_profit_pct=round(m.net_profit_pct, 2),
        total_trades=m.total_trades,
        win_count=m.win_count,
        loss_count=m.loss_count,
        winrate_pct=round(m.winrate_pct, 2),
        profit_factor=round(pf, 2),
        max_drawdown_usd=round(m.max_drawdown_usd, 2),
        max_drawdown_pct=round(m.max_drawdown_pct, 2),
        expectancy_r=round(m.expectancy_r, 4),
        avg_win_r=round(m.avg_win_r, 4),
        avg_loss_r=round(m.avg_loss_r, 4),
        avg_hold_hours=round(m.avg_hold_hours, 2),
        total_fees_usd=round(m.total_fees_usd, 2),
        total_funding_usd=round(m.total_funding_usd, 2),
    )


def _build_chart_bundle(
    symbol: str,
    candles: list[Candle],
    trades: list[TradeRecord],
    config: StrategyConfig,
    max_candles: int = 800,
) -> BacktestChartBundle:
    """Menghitung overlay EMA & CE pada data candle serta menyusun marker Entry/Exit."""
    ema = EMAState(length=config.ema_length)
    ce = ChandelierExitState(
        atr_period=config.ce_atr_period,
        multiplier=config.ce_atr_multiplier,
        use_close=config.ce_use_close,
    )

    all_points: list[ChartCandlePoint] = []
    for c in candles:
        ema_v = ema.update(c.close)
        ce_v = ce.update(c)
        all_points.append(
            ChartCandlePoint(
                time=c.timestamp_ms // 1000,
                open=c.open,
                high=c.high,
                low=c.low,
                close=c.close,
                volume=c.volume,
                ema=round(ema_v, 4) if ema_v is not None else None,
                ce_long=round(ce_v.raw_long_stop, 4) if ce_v is not None else None,
                ce_short=round(ce_v.raw_short_stop, 4) if ce_v is not None else None,
            )
        )

    # Potong ke `max_candles` terbaru agar render grafik di browser tetap ringan & responsif
    sliced = all_points[-max_candles:] if len(all_points) > max_candles else all_points
    min_time_sec = sliced[0].time if sliced else 0

    markers: list[ChartMarkerPoint] = []
    seen_entries: set[str] = set()
    for t in trades:
        entry_sec = t.entry_time_ms // 1000
        exit_sec = t.exit_time_ms // 1000
        if entry_sec >= min_time_sec and t.position_id not in seen_entries:
            seen_entries.add(t.position_id)
            is_long = t.side == Side.LONG
            markers.append(
                ChartMarkerPoint(
                    time=entry_sec,
                    position="belowBar" if is_long else "aboveBar",
                    color="#10b981" if is_long else "#f43f5e",
                    shape="arrowUp" if is_long else "arrowDown",
                    text=f"IN {t.side.value}",
                )
            )
        if exit_sec >= min_time_sec:
            is_long = t.side == Side.LONG
            markers.append(
                ChartMarkerPoint(
                    time=exit_sec,
                    position="aboveBar" if is_long else "belowBar",
                    color="#38bdf8" if t.net_pnl >= 0 else "#f59e0b",
                    shape="circle",
                    text=f"OUT {t.exit_reason.value}",
                )
            )

    markers.sort(key=lambda m: m.time)
    return BacktestChartBundle(symbol=symbol, candles=sliced, markers=markers)


class BotAppState:
    """Konteks state terpusat untuk aplikasi FastAPI."""

    def __init__(self, settings: AppSettings | None = None) -> None:
        self.settings = settings or AppSettings()
        self.db = Database(self.settings.db_path)
        self.repo = BotRepository(self.db)
        self.notifier = NotificationDispatcher(
            telegram_bot_token=self.settings.telegram_bot_token,
            telegram_chat_id=self.settings.telegram_chat_id,
            discord_webhook_url=self.settings.discord_webhook_url,
            proxy_url=self.settings.proxy_url,
        )
        self.ws_hub = WebSocketHub()
        self.active_config: StrategyConfig = StrategyConfig()
        self.runner: TradingEngineRunner | None = None
        self.live_candles: dict[str, deque[ChartCandlePoint]] = {}
        self.last_backtest_trades: list[TradeRecord] = []

    async def startup(self) -> None:
        """Membuka database SQLite dan memuat konfigurasi tersimpan terakhir."""
        await self.db.connect()
        saved = await self.repo.get_latest_config()
        if saved is not None:
            self.active_config = saved
        else:
            await self.repo.save_config(self.active_config)

    async def shutdown(self) -> None:
        """Menghentikan runner jika masih aktif dan menutup koneksi database."""
        if self.runner is not None and self.runner.status == BotStatus.RUNNING:
            await self.runner.stop()
        await self.db.close()

    async def _on_runner_event(self, event: dict[str, Any]) -> None:
        """Menangkap event dari TradingEngineRunner untuk buffer chart & broadcast WS."""
        if event.get("event") == "candle_processed":
            sym = str(event["symbol"])
            buf = self.live_candles.setdefault(sym, deque(maxlen=300))
            buf.append(
                ChartCandlePoint(
                    time=int(event["timestamp_ms"]) // 1000,
                    open=float(event["close"]),
                    high=float(event["close"]),
                    low=float(event["close"]),
                    close=float(event["close"]),
                    ema=event.get("ema"),
                    ce_long=event.get("ce_long"),
                    ce_short=event.get("ce_short"),
                )
            )
        await self.ws_hub.broadcast(event)

    async def get_status_snapshot(self) -> StatusSnapshotResponse:
        """Menyusun snapshot status lengkap untuk Dashboard dan initial WS payload."""
        status = self.runner.status.value if self.runner else BotStatus.STOPPED.value
        mode = self.runner.mode.value if self.runner else None

        equity = 0.0
        if self.runner is not None and self.runner.status == BotStatus.RUNNING:
            try:
                equity = await self.runner.gateway.get_equity_usdt()
            except Exception:  # noqa: BLE001
                equity = 0.0

        open_positions: list[dict[str, Any]] = []
        if mode is not None:
            rows = await self.repo.get_open_positions(mode)
            open_positions = [r.model_dump() for r in rows]
        else:
            # Tetap tampilkan posisi OPEN terakhir dari mode mana pun jika ada
            for m in ExecutionMode:
                rows = await self.repo.get_open_positions(m.value)
                open_positions.extend([r.model_dump() for r in rows])

        logs = [log.model_dump() for log in await self.repo.list_logs(limit=40)]
        reconcile_warn = (
            self.runner.last_reconcile_report.untracked_exchange_positions
            if self.runner and self.runner.last_reconcile_report
            else []
        )
        return StatusSnapshotResponse(
            status=status,
            mode=mode,
            equity_usdt=round(equity, 2),
            config=self.active_config,
            open_positions=open_positions,
            recent_logs=logs,
            reconcile_warning=reconcile_warn,
        )

    async def update_config(self, new_config: StrategyConfig) -> ConfigUpdateResponse:
        """Menyimpan versi baru StrategyConfig ke SQLite."""
        self.active_config = new_config
        version_id = await self.repo.save_config(new_config)
        is_running = self.runner is not None and self.runner.status == BotStatus.RUNNING
        if is_running:
            msg = "Konfigurasi disimpan. Stop & Start bot agar parameter baru berlaku penuh."
        else:
            msg = "Konfigurasi berhasil disimpan dan aktif."
        await self.repo.add_log("INFO", "CONFIG_UPDATED", msg)
        await self.ws_hub.broadcast({"event": "config_updated", "version_id": version_id})
        return ConfigUpdateResponse(
            config=new_config,
            saved_version_id=version_id,
            applied_immediately=not is_running,
            message=msg,
        )

    async def start_bot(self, mode: ExecutionMode, paper_equity: float) -> StatusSnapshotResponse:
        """Menyalakan TradingEngineRunner pada mode yang dipilih."""
        if self.runner is not None and self.runner.status == BotStatus.RUNNING:
            raise ValueError("Bot sudah berjalan. Hentikan terlebih dahulu sebelum mengganti mode.")

        gateway: ExecutionGateway
        if mode == ExecutionMode.PAPER:
            gateway = PaperBroker(
                initial_equity=paper_equity,
                proxy_url=self.settings.proxy_url,
            )
        elif mode == ExecutionMode.TESTNET:
            if (
                not self.settings.binance_testnet_api_key
                or not self.settings.binance_testnet_api_secret
            ):
                raise ValueError(
                    "BINANCE_TESTNET_API_KEY & BINANCE_TESTNET_API_SECRET belum diisi di .env."
                )
            gateway = BinanceExecutionAdapter(
                mode=mode,
                api_key=self.settings.binance_testnet_api_key,
                api_secret=self.settings.binance_testnet_api_secret,
                proxy_url=self.settings.proxy_url,
            )
        else:
            if not self.settings.binance_api_key or not self.settings.binance_api_secret:
                raise ValueError("BINANCE_API_KEY & BINANCE_API_SECRET belum diisi di .env.")
            gateway = BinanceExecutionAdapter(
                mode=mode,
                api_key=self.settings.binance_api_key,
                api_secret=self.settings.binance_api_secret,
                proxy_url=self.settings.proxy_url,
            )

        runner = TradingEngineRunner(
            mode=mode,
            strategy_config=self.active_config,
            gateway=gateway,
            repo=self.repo,
            notifier=self.notifier,
        )
        runner.add_event_listener(self._on_runner_event)
        await runner.start(start_watchers=True)
        self.runner = runner

        # Isi buffer chart awal dari candle historis yang sama
        for sym in self.active_config.symbols:
            try:
                recent = await gateway.fetch_recent_candles(sym, "5m", limit=120)
                ema = EMAState(self.active_config.ema_length)
                ce = ChandelierExitState(
                    self.active_config.ce_atr_period,
                    self.active_config.ce_atr_multiplier,
                    self.active_config.ce_use_close,
                )
                buf: deque[ChartCandlePoint] = deque(maxlen=300)
                for c in recent:
                    ev = ema.update(c.close)
                    cv = ce.update(c)
                    buf.append(
                        ChartCandlePoint(
                            time=c.timestamp_ms // 1000,
                            open=c.open,
                            high=c.high,
                            low=c.low,
                            close=c.close,
                            volume=c.volume,
                            ema=round(ev, 4) if ev is not None else None,
                            ce_long=round(cv.raw_long_stop, 4) if cv is not None else None,
                            ce_short=round(cv.raw_short_stop, 4) if cv is not None else None,
                        )
                    )
                self.live_candles[sym] = buf
            except Exception as exc:  # noqa: BLE001
                logger.warning("Gagal memuat candle awal chart %s: %s", sym, exc)

        return await self.get_status_snapshot()

    async def stop_bot(self) -> StatusSnapshotResponse:
        """Menghentikan TradingEngineRunner secara normal tanpa menutup posisi aktif."""
        if self.runner is not None and self.runner.status != BotStatus.STOPPED:
            await self.runner.stop()
        return await self.get_status_snapshot()

    async def kill_switch(self, reason: str) -> KillSwitchReport:
        """Mengeksekusi Emergency Kill Switch pada runner aktif atau log jika sedang stopped."""
        if self.runner is not None:
            return await self.runner.emergency_kill_switch(reason)
        await self.repo.add_log(
            "CRITICAL",
            "KILL_SWITCH",
            f"Kill Switch dipicu saat bot dalam kondisi STOPPED ({reason}).",
        )
        await self.ws_hub.broadcast({"event": "kill_switch", "status": BotStatus.STOPPED.value})
        return KillSwitchReport()

    async def run_backtest(self, req: BacktestRunRequest) -> BacktestRunResponse:
        """Menjalankan backtest di thread terpisah agar event loop FastAPI tetap responsif."""

        def _execute() -> BacktestRunResponse:
            base_cfg = (
                req.strategy_override.model_copy()
                if req.strategy_override is not None
                else self.active_config.model_copy()
            )
            base_cfg.symbols = [req.symbol.upper()]

            if req.use_synthetic:
                candles = generate_synthetic_candles(num_days=req.days)
                funding_rates = None
            else:
                start_dt = datetime.strptime(req.start_date, "%Y-%m-%d").replace(tzinfo=UTC)
                end_dt = datetime.strptime(req.end_date, "%Y-%m-%d").replace(
                    hour=23, minute=59, second=59, tzinfo=UTC
                )
                loader = BinanceHistoricalDataLoader(
                    data_dir=self.settings.data_dir,
                    proxy_url=self.settings.proxy_url,
                )
                candles = loader.load_ohlcv(
                    symbol=req.symbol.upper(),
                    start_ms=int(start_dt.timestamp() * 1000),
                    end_ms=int(end_dt.timestamp() * 1000),
                )
                funding_rates = loader.load_funding_rates(
                    symbol=req.symbol.upper(),
                    start_ms=int(start_dt.timestamp() * 1000),
                    end_ms=int(end_dt.timestamp() * 1000),
                )

            bt_cfg = BacktestConfig(
                initial_capital=req.initial_capital,
                taker_fee_pct=req.taker_fee_pct,
                maker_fee_pct=req.maker_fee_pct,
                slippage_pct=req.slippage_pct,
            )

            modes = list(ExitMode) if req.compare_modes else [req.exit_mode]
            comparison: list[BacktestMetricsDTO] = []
            primary_res = None
            primary_metrics = None

            for mode in modes:
                cfg_run = base_cfg.model_copy(update={"exit_mode": mode})
                sim = BacktestSimulator(strategy_config=cfg_run, backtest_config=bt_cfg)
                res = sim.run(req.symbol.upper(), candles, funding_rates=funding_rates)
                m = compute_metrics(res.trades, res.equity_curve, bt_cfg.initial_capital)
                dto = _metrics_to_dto(mode.value, m)
                comparison.append(dto)
                if mode == req.exit_mode:
                    primary_res = res
                    primary_metrics = dto

            assert primary_res is not None and primary_metrics is not None
            self.last_backtest_trades = primary_res.trades

            # Downsample kurva ekuitas menjadi maks ~400 titik agar ringan dikirim ke browser
            eq = primary_res.equity_curve
            step = max(1, len(eq) // 400)
            eq_dtos = [
                EquityPointDTO(time=pt.timestamp_ms // 1000, equity=round(pt.equity, 2))
                for pt in eq[::step]
            ]
            if eq and (eq[-1].timestamp_ms // 1000) != (eq_dtos[-1].time if eq_dtos else -1):
                eq_dtos.append(
                    EquityPointDTO(time=eq[-1].timestamp_ms // 1000, equity=round(eq[-1].equity, 2))
                )

            trade_dtos = [
                BacktestTradeDTO(
                    position_id=t.position_id,
                    symbol=t.symbol,
                    side=t.side.value,
                    qty=round(t.qty, 6),
                    entry_price=round(t.entry_price, 4),
                    exit_price=round(t.exit_price, 4),
                    initial_sl=round(t.initial_sl, 4),
                    entry_time_ms=t.entry_time_ms,
                    exit_time_ms=t.exit_time_ms,
                    exit_reason=t.exit_reason.value,
                    gross_pnl=round(t.gross_pnl, 4),
                    fee_paid=round(t.fee_paid, 4),
                    funding_paid=round(t.funding_paid, 4),
                    net_pnl=round(t.net_pnl, 4),
                    r_multiple=round(t.r_multiple, 4),
                    hold_minutes=round(t.hold_minutes, 1),
                )
                for t in primary_res.trades
            ]

            chart_bundle = _build_chart_bundle(
                symbol=req.symbol.upper(),
                candles=candles,
                trades=primary_res.trades,
                config=base_cfg.model_copy(update={"exit_mode": req.exit_mode}),
            )

            return BacktestRunResponse(
                symbol=req.symbol.upper(),
                primary_mode=req.exit_mode.value,
                metrics=primary_metrics,
                comparison=comparison,
                equity_curve=eq_dtos,
                trades=trade_dtos,
                chart_data=chart_bundle,
            )

        return await asyncio.to_thread(_execute)
