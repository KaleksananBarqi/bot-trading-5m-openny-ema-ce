"""Orkestrator eksekusi real-time, crash recovery, dan Emergency Kill Switch."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from bot.core.models import (
    Candle,
    ClosePositionAction,
    ExitReason,
    MarketPrecision,
    OpenPositionAction,
    PyramidAddAction,
    Side,
    SkipSignalLog,
    StrategyAction,
    StrategyConfig,
    UpdateStopLossAction,
)
from bot.core.risk import round_step_down
from bot.core.strategy import NYOpenEMACEStrategy
from bot.execution.base import BotStatus, ExecutionGateway, ExecutionMode
from bot.execution.paper_broker import PaperBroker
from bot.execution.reconciler import ReconcileReport, StartupReconciler
from bot.notifications.notifier import NotificationDispatcher, NotificationEventType
from bot.persistence.repositories import BotRepository, StoredOrder, StoredPosition, StoredTrade

logger = logging.getLogger(__name__)

EventListener = Callable[[dict[str, Any]], Awaitable[None] | None]


@dataclass
class KillSwitchReport:
    """Ringkasan hasil eksekusi Emergency Kill Switch."""

    cancelled_orders: int = 0
    closed_positions: int = 0
    errors: list[str] = field(default_factory=list)


class TradingEngineRunner:
    """Menghubungkan NYOpenEMACEStrategy dengan ExecutionGateway, SQLite, dan Notifier."""

    def __init__(
        self,
        mode: ExecutionMode,
        strategy_config: StrategyConfig,
        gateway: ExecutionGateway,
        repo: BotRepository,
        notifier: NotificationDispatcher | None = None,
    ) -> None:
        self.mode = mode
        self.strategy_config = strategy_config
        self.gateway = gateway
        self.repo = repo
        self.notifier = notifier

        self.strategy = NYOpenEMACEStrategy(strategy_config)
        self.status: BotStatus = BotStatus.STOPPED
        self.last_reconcile_report: ReconcileReport | None = None
        self._precisions: dict[str, MarketPrecision] = {}
        self._watcher_tasks: list[asyncio.Task[None]] = []
        self._listeners: list[EventListener] = []
        self._lock = asyncio.Lock()

    def add_event_listener(self, listener: EventListener) -> None:
        """Mendaftarkan callback untuk menerima event live (dipakai GUI/WebSocket Phase 3)."""
        self._listeners.append(listener)

    async def _emit(self, event_name: str, payload: dict[str, Any]) -> None:
        event = {"event": event_name, "mode": self.mode.value, **payload}
        for cb in self._listeners:
            try:
                res = cb(event)
                if asyncio.iscoroutine(res):
                    await res
            except Exception as exc:  # noqa: BLE001
                logger.warning("Event listener gagal memproses %s: %s", event_name, exc)

    async def start(self, start_watchers: bool = True) -> ReconcileReport:
        """Menghubungkan gateway, menjalankan rekonsiliasi, warm-up indikator, lalu berjalan."""
        await self.gateway.connect()
        await self.repo.save_config(self.strategy_config)

        for sym in self.strategy_config.symbols:
            prec = await self.gateway.get_market_precision(sym)
            self._precisions[sym] = prec
            await self.gateway.configure_symbol(
                symbol=sym,
                margin_mode=self.strategy_config.margin_mode,
                leverage=self.strategy_config.max_leverage,
            )

        reconciler = StartupReconciler(self.gateway, self.repo, self.notifier)
        report = await reconciler.reconcile(self.mode, self.strategy_config.symbols)
        self.last_reconcile_report = report

        if report.requires_manual_intervention:
            self.status = BotStatus.PAUSED_RECONCILE
            await self._emit(
                "status_changed",
                {"status": self.status.value, "untracked": report.untracked_exchange_positions},
            )
            return report

        # Warm-up indikator dari candle historis sebelum mengeksekusi candle baru
        warmup_bars = max(self.strategy_config.ema_length, self.strategy_config.ce_atr_period) + 20
        for sym in self.strategy_config.symbols:
            hist = await self.gateway.fetch_recent_candles(sym, timeframe="5m", limit=warmup_bars)
            for c in hist:
                self.strategy.warmup_candle(sym, c)

        self.status = BotStatus.RUNNING
        await self.repo.add_log(
            level="INFO",
            event_type="ENGINE_STARTED",
            message=f"TradingEngineRunner aktif pada mode {self.mode.value}.",
            details={"symbols": self.strategy_config.symbols},
        )
        await self._emit("status_changed", {"status": self.status.value})

        if start_watchers:
            self._watcher_tasks = [
                asyncio.create_task(self._watch_symbol_loop(sym), name=f"watch-{sym}")
                for sym in self.strategy_config.symbols
            ]
        return report

    async def _watch_symbol_loop(self, symbol: str) -> None:
        """Loop stream candle tertutup per simbol."""
        try:
            async for candle in self.gateway.watch_closed_candles(symbol, timeframe="5m"):
                if self.status != BotStatus.RUNNING:
                    break
                await self.process_closed_candle(symbol, candle)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            self.status = BotStatus.ERROR
            msg = f"Watcher {symbol} berhenti karena error: {exc}"
            logger.exception(msg)
            await self.repo.add_log("ERROR", "WATCHER_ERROR", msg, symbol=symbol)
            if self.notifier is not None:
                await self.notifier.send_event(
                    NotificationEventType.ERROR.value,
                    "Watcher Error",
                    msg,
                )
            await self._emit("status_changed", {"status": self.status.value, "error": str(exc)})

    async def _cancel_watchers(self) -> None:
        for task in self._watcher_tasks:
            task.cancel()
        if self._watcher_tasks:
            await asyncio.gather(*self._watcher_tasks, return_exceptions=True)
        self._watcher_tasks.clear()

    async def stop(self) -> None:
        """Menghentikan watcher secara graceful tanpa menutup posisi aktif."""
        await self._cancel_watchers()
        self.status = BotStatus.STOPPED
        await self.repo.add_log(
            level="INFO",
            event_type="ENGINE_STOPPED",
            message="TradingEngineRunner dihentikan secara normal.",
        )
        await self._emit("status_changed", {"status": self.status.value})
        await self.gateway.close()

    async def wait_watchers(self) -> None:
        """Menunggu seluruh watcher task selesai."""
        if self._watcher_tasks:
            await asyncio.gather(*self._watcher_tasks, return_exceptions=True)

    async def _sync_paper_triggers(self, symbol: str, candle: Candle) -> None:
        """Mengeksekusi SL/TP intra-candle pada PaperBroker dan memperbarui SQLite."""
        if not isinstance(self.gateway, PaperBroker):
            return
        db_pos = await self.repo.get_open_position_by_symbol(self.mode.value, symbol)
        if db_pos is None:
            return
        prec = self._precisions.get(symbol, MarketPrecision())
        events = await self.gateway.process_candle_triggers(
            symbol=symbol,
            candle=candle,
            position_id=db_pos.position_id,
            initial_sl=db_pos.initial_sl,
            precision=prec,
            move_sl_to_breakeven=self.strategy_config.move_sl_to_breakeven,
        )
        for ev in events:
            ratio = min(1.0, ev.closed_qty / max(db_pos.qty, 1e-12))
            alloc_entry_fee = db_pos.entry_fee_paid * ratio
            db_pos.entry_fee_paid = max(0.0, db_pos.entry_fee_paid - alloc_entry_fee)
            total_fee = alloc_entry_fee + ev.fee_paid
            gross = (
                (ev.exit_price - db_pos.entry_price) * ev.closed_qty
                if db_pos.side == Side.LONG
                else (db_pos.entry_price - ev.exit_price) * ev.closed_qty
            )
            net_pnl = gross - total_fee
            risk_usd = abs(db_pos.entry_price - db_pos.initial_sl) * ev.closed_qty
            r_mult = (net_pnl / risk_usd) if risk_usd > 0 else 0.0
            await self.repo.record_trade(
                StoredTrade(
                    position_id=db_pos.position_id,
                    mode=self.mode.value,
                    symbol=symbol,
                    side=db_pos.side,
                    qty=ev.closed_qty,
                    entry_price=db_pos.entry_price,
                    exit_price=ev.exit_price,
                    initial_sl=db_pos.initial_sl,
                    gross_pnl=gross,
                    fee_paid=total_fee,
                    funding_paid=0.0,
                    net_pnl=net_pnl,
                    r_multiple=r_mult,
                    exit_reason=ev.exit_reason,
                    opened_at_ms=db_pos.opened_at_ms,
                    closed_at_ms=ev.timestamp_ms,
                )
            )
            if ev.remaining_qty <= 0:
                await self.repo.mark_position_closed(db_pos.position_id, ev.timestamp_ms)
            else:
                db_pos.qty = ev.remaining_qty
                db_pos.partial_tp_taken = True
                if ev.new_sl_after_partial is not None:
                    db_pos.current_sl = ev.new_sl_after_partial
                db_pos.updated_at_ms = ev.timestamp_ms
                await self.repo.upsert_position(db_pos)

            msg = (
                f"{symbol} {ev.exit_reason.value} qty={ev.closed_qty} @ {ev.exit_price:.4f} "
                f"(Net PnL={net_pnl:.2f}, R={r_mult:.2f})"
            )
            await self.repo.add_log("INFO", ev.exit_reason.value, msg, symbol=symbol)
            if self.notifier is not None:
                await self.notifier.send_event(
                    NotificationEventType.EXIT.value,
                    f"Exit {symbol} ({ev.exit_reason.value})",
                    msg,
                )
            await self._emit("trade_closed", {"symbol": symbol, "reason": ev.exit_reason.value})

    async def _sync_exchange_closed_if_needed(self, symbol: str, candle: Candle) -> None:
        """Pada Live/Testnet, deteksi jika posisi sudah terkena SL/TP di server Binance."""
        if isinstance(self.gateway, PaperBroker):
            return
        db_pos = await self.repo.get_open_position_by_symbol(self.mode.value, symbol)
        if db_pos is None:
            return
        ex_positions = await self.gateway.fetch_open_positions([symbol])
        if ex_positions:
            return
        # Posisi sudah tidak ada di Binance -> bersihkan sisa open orders & tandai closed
        await self.gateway.cancel_all_orders(symbol)
        now_ms = int(time.time() * 1000)
        exit_price = candle.close
        gross = (
            (exit_price - db_pos.entry_price) * db_pos.qty
            if db_pos.side == Side.LONG
            else (db_pos.entry_price - exit_price) * db_pos.qty
        )
        risk_usd = abs(db_pos.entry_price - db_pos.initial_sl) * db_pos.qty
        r_mult = (gross / risk_usd) if risk_usd > 0 else 0.0
        reason = (
            ExitReason.INITIAL_SL
            if abs(db_pos.current_sl - db_pos.initial_sl) < 1e-9
            else ExitReason.TRAILING_SL
        )
        await self.repo.mark_position_closed(db_pos.position_id, now_ms)
        await self.repo.record_trade(
            StoredTrade(
                position_id=db_pos.position_id,
                mode=self.mode.value,
                symbol=symbol,
                side=db_pos.side,
                qty=db_pos.qty,
                entry_price=db_pos.entry_price,
                exit_price=exit_price,
                initial_sl=db_pos.initial_sl,
                gross_pnl=gross,
                fee_paid=0.0,
                funding_paid=0.0,
                net_pnl=gross,
                r_multiple=r_mult,
                exit_reason=reason,
                opened_at_ms=db_pos.opened_at_ms,
                closed_at_ms=now_ms,
            )
        )
        msg = f"Posisi {symbol} terdeteksi sudah tertutup di exchange (ref close={exit_price:.4f})."
        await self.repo.add_log("INFO", "EXCHANGE_CLOSED", msg, symbol=symbol)
        if self.notifier is not None:
            await self.notifier.send_event(
                NotificationEventType.EXIT.value, f"Exit {symbol}", msg
            )

    async def process_closed_candle(self, symbol: str, candle: Candle) -> list[StrategyAction]:
        """Memproses satu candle 5m yang baru tutup secara thread/async-safe."""
        async with self._lock:
            if self.status != BotStatus.RUNNING:
                return []

            if isinstance(self.gateway, PaperBroker):
                await self._sync_paper_triggers(symbol, candle)
            else:
                await self._sync_exchange_closed_if_needed(symbol, candle)

            equity = await self.gateway.get_equity_usdt()
            open_positions = await self.repo.get_open_positions(self.mode.value)
            active_db_pos = next((p for p in open_positions if p.symbol == symbol), None)
            total_risk = sum(p.risk_pct for p in open_positions)
            prec = self._precisions.get(symbol, MarketPrecision())

            actions = self.strategy.on_candle_close(
                symbol=symbol,
                candle=candle,
                equity=equity,
                active_position=active_db_pos.to_strategy_state() if active_db_pos else None,
                total_open_positions=len(open_positions),
                total_open_risk_pct=total_risk,
                precision=prec,
            )

            for act in actions:
                await self._execute_action(symbol, candle, act, prec)

            ema_val, ce_vals = self.strategy.get_indicator_snapshot(symbol)
            await self._emit(
                "candle_processed",
                {
                    "symbol": symbol,
                    "timestamp_ms": candle.timestamp_ms,
                    "close": candle.close,
                    "ema": ema_val,
                    "ce_long": ce_vals.raw_long_stop if ce_vals else None,
                    "ce_short": ce_vals.raw_short_stop if ce_vals else None,
                    "equity": equity,
                },
            )
            return actions

    async def _execute_action(
        self,
        symbol: str,
        candle: Candle,
        act: StrategyAction,
        precision: MarketPrecision,
    ) -> None:
        now_ms = int(time.time() * 1000)

        if isinstance(act, SkipSignalLog):
            await self.repo.add_log("INFO", "SKIP_SIGNAL", act.reason, symbol=symbol)
            return

        if isinstance(act, UpdateStopLossAction):
            db_pos = await self.repo.get_open_position_by_symbol(self.mode.value, symbol)
            if db_pos is None:
                return
            close_side = Side.SHORT if db_pos.side == Side.LONG else Side.LONG
            new_sl_id = await self.gateway.replace_stop_loss_safe(
                symbol=symbol,
                side=close_side,
                qty=db_pos.qty,
                new_stop_price=act.new_sl,
                old_order_id=db_pos.sl_order_id,
            )
            db_pos.current_sl = act.new_sl
            db_pos.sl_order_id = new_sl_id
            db_pos.updated_at_ms = now_ms
            await self.repo.upsert_position(db_pos)
            await self.repo.record_order(
                StoredOrder(
                    order_id=new_sl_id,
                    position_id=db_pos.position_id,
                    mode=self.mode.value,
                    symbol=symbol,
                    order_type="STOP_MARKET",
                    side=close_side,
                    qty=db_pos.qty,
                    stop_price=act.new_sl,
                    reduce_only=True,
                    status="NEW",
                    created_at_ms=now_ms,
                )
            )
            await self.repo.add_log("INFO", "TRAILING_SL", act.reason, symbol=symbol)
            if self.notifier is not None:
                await self.notifier.send_event(
                    NotificationEventType.TRAILING_SL.value,
                    f"Trailing SL {symbol}",
                    act.reason,
                )
            await self._emit("trailing_sl_updated", {"symbol": symbol, "new_sl": act.new_sl})
            return

        if isinstance(act, ClosePositionAction):
            db_pos = await self.repo.get_open_position_by_symbol(self.mode.value, symbol)
            if db_pos is None:
                return
            close_side = Side.SHORT if db_pos.side == Side.LONG else Side.LONG
            fill = await self.gateway.place_market_order(
                symbol=symbol,
                side=close_side,
                qty=db_pos.qty,
                reduce_only=True,
                ref_price=candle.close,
            )
            await self.gateway.cancel_all_orders(symbol)
            gross = (
                (fill.avg_price - db_pos.entry_price) * db_pos.qty
                if db_pos.side == Side.LONG
                else (db_pos.entry_price - fill.avg_price) * db_pos.qty
            )
            total_fee = db_pos.entry_fee_paid + fill.fee_paid
            net_pnl = gross - total_fee
            risk_usd = abs(db_pos.entry_price - db_pos.initial_sl) * db_pos.qty
            r_mult = (net_pnl / risk_usd) if risk_usd > 0 else 0.0
            await self.repo.mark_position_closed(db_pos.position_id, now_ms)
            await self.repo.record_trade(
                StoredTrade(
                    position_id=db_pos.position_id,
                    mode=self.mode.value,
                    symbol=symbol,
                    side=db_pos.side,
                    qty=db_pos.qty,
                    entry_price=db_pos.entry_price,
                    exit_price=fill.avg_price,
                    initial_sl=db_pos.initial_sl,
                    gross_pnl=gross,
                    fee_paid=total_fee,
                    funding_paid=0.0,
                    net_pnl=net_pnl,
                    r_multiple=r_mult,
                    exit_reason=act.exit_reason,
                    opened_at_ms=db_pos.opened_at_ms,
                    closed_at_ms=now_ms,
                )
            )
            await self.repo.add_log("INFO", act.exit_reason.value, act.reason, symbol=symbol)
            if self.notifier is not None:
                await self.notifier.send_event(
                    NotificationEventType.EXIT.value,
                    f"Close {symbol} ({act.exit_reason.value})",
                    f"{act.reason} | exit={fill.avg_price:.4f} | Net={net_pnl:.2f}",
                )
            return

        if isinstance(act, OpenPositionAction):
            pos_id = f"{self.mode.value.upper()}-{uuid.uuid4().hex[:10]}"
            fill = await self.gateway.place_market_order(
                symbol=symbol,
                side=act.side,
                qty=act.qty,
                reduce_only=False,
                ref_price=candle.close,
            )
            close_side = Side.SHORT if act.side == Side.LONG else Side.LONG
            sl_id = await self.gateway.place_stop_market_order(
                symbol=symbol,
                side=close_side,
                qty=fill.qty,
                stop_price=act.initial_sl,
                reduce_only=True,
            )
            tp_id: str | None = None
            if act.tp_price is not None:
                tp_id = await self.gateway.place_take_profit_market_order(
                    symbol=symbol,
                    side=close_side,
                    qty=fill.qty,
                    stop_price=act.tp_price,
                    reduce_only=True,
                )
            elif act.partial_tp_price is not None:
                p_qty = round_step_down(
                    fill.qty * self.strategy_config.partial_tp_pct,
                    precision.step_size,
                )
                if p_qty >= precision.min_qty and (fill.qty - p_qty) >= precision.min_qty:
                    tp_id = await self.gateway.place_take_profit_market_order(
                        symbol=symbol,
                        side=close_side,
                        qty=p_qty,
                        stop_price=act.partial_tp_price,
                        reduce_only=True,
                    )

            stored_pos = StoredPosition(
                position_id=pos_id,
                mode=self.mode.value,
                symbol=symbol,
                side=act.side,
                qty=fill.qty,
                entry_price=fill.avg_price,
                initial_sl=act.initial_sl,
                current_sl=act.initial_sl,
                tp_price=act.tp_price,
                partial_tp_price=act.partial_tp_price,
                sl_order_id=sl_id,
                tp_order_id=tp_id,
                risk_pct=act.risk_pct,
                pyramid_count=1,
                entry_fee_paid=fill.fee_paid,
                status="OPEN",
                opened_at_ms=now_ms,
                updated_at_ms=now_ms,
            )
            await self.repo.upsert_position(stored_pos)
            await self.repo.record_order(
                StoredOrder(
                    order_id=fill.order_id,
                    position_id=pos_id,
                    mode=self.mode.value,
                    symbol=symbol,
                    order_type="MARKET",
                    side=act.side,
                    qty=fill.qty,
                    price=fill.avg_price,
                    reduce_only=False,
                    status="FILLED",
                    created_at_ms=now_ms,
                )
            )
            await self.repo.record_order(
                StoredOrder(
                    order_id=sl_id,
                    position_id=pos_id,
                    mode=self.mode.value,
                    symbol=symbol,
                    order_type="STOP_MARKET",
                    side=close_side,
                    qty=fill.qty,
                    stop_price=act.initial_sl,
                    reduce_only=True,
                    status="NEW",
                    created_at_ms=now_ms,
                )
            )
            msg = (
                f"Entry {act.side.value} {symbol} qty={fill.qty} @ {fill.avg_price:.4f} | "
                f"SL={act.initial_sl:.4f} | Lev={act.effective_leverage:.2f}x"
            )
            await self.repo.add_log("INFO", "ENTRY", msg, symbol=symbol)
            if self.notifier is not None:
                await self.notifier.send_event(
                    NotificationEventType.ENTRY.value,
                    f"Entry {act.side.value} {symbol}",
                    msg,
                )
            await self._emit("position_opened", {"symbol": symbol, "side": act.side.value})
            return

        if isinstance(act, PyramidAddAction):
            db_pos = await self.repo.get_open_position_by_symbol(self.mode.value, symbol)
            if db_pos is None:
                return
            fill = await self.gateway.place_market_order(
                symbol=symbol,
                side=act.side,
                qty=act.add_qty,
                reduce_only=False,
                ref_price=candle.close,
            )
            new_total_qty = db_pos.qty + fill.qty
            new_avg_entry = (
                (db_pos.entry_price * db_pos.qty) + (fill.avg_price * fill.qty)
            ) / new_total_qty
            close_side = Side.SHORT if db_pos.side == Side.LONG else Side.LONG
            new_sl_id = await self.gateway.replace_stop_loss_safe(
                symbol=symbol,
                side=close_side,
                qty=new_total_qty,
                new_stop_price=act.new_sl,
                old_order_id=db_pos.sl_order_id,
            )
            db_pos.qty = new_total_qty
            db_pos.entry_price = new_avg_entry
            db_pos.current_sl = act.new_sl
            db_pos.sl_order_id = new_sl_id
            db_pos.risk_pct += act.risk_pct
            db_pos.pyramid_count += 1
            db_pos.entry_fee_paid += fill.fee_paid
            db_pos.updated_at_ms = now_ms
            await self.repo.upsert_position(db_pos)
            await self.repo.add_log("INFO", "PYRAMID_ADD", act.reason, symbol=symbol)
            if self.notifier is not None:
                await self.notifier.send_event(
                    NotificationEventType.ENTRY.value,
                    f"Pyramid Add {symbol}",
                    act.reason,
                )

    async def emergency_kill_switch(self, reason: str = "Manual Kill Switch") -> KillSwitchReport:
        """Menghentikan bot seketika, membatalkan semua order, dan menutup semua posisi kelolaan."""
        report = KillSwitchReport()
        await self._cancel_watchers()
        self.status = BotStatus.STOPPED
        now_ms = int(time.time() * 1000)

        for sym in self.strategy_config.symbols:
            try:
                report.cancelled_orders += await self.gateway.cancel_all_orders(sym)
            except Exception as exc:  # noqa: BLE001
                report.errors.append(f"Cancel orders {sym} gagal: {exc}")

        open_positions = await self.repo.get_open_positions(self.mode.value)
        ex_positions = await self.gateway.fetch_open_positions(self.strategy_config.symbols)
        ex_by_sym = {p.symbol: p for p in ex_positions}

        for db_pos in open_positions:
            try:
                ex_pos = ex_by_sym.get(db_pos.symbol)
                if ex_pos is not None and ex_pos.qty > 0:
                    close_side = Side.SHORT if db_pos.side == Side.LONG else Side.LONG
                    fill = await self.gateway.place_market_order(
                        symbol=db_pos.symbol,
                        side=close_side,
                        qty=ex_pos.qty,
                        reduce_only=True,
                    )
                    exit_price = fill.avg_price
                    fee_paid = fill.fee_paid
                else:
                    exit_price = db_pos.current_sl
                    fee_paid = 0.0

                gross = (
                    (exit_price - db_pos.entry_price) * db_pos.qty
                    if db_pos.side == Side.LONG
                    else (db_pos.entry_price - exit_price) * db_pos.qty
                )
                net_pnl = gross - fee_paid
                risk_usd = abs(db_pos.entry_price - db_pos.initial_sl) * db_pos.qty
                r_mult = (net_pnl / risk_usd) if risk_usd > 0 else 0.0
                await self.repo.mark_position_closed(db_pos.position_id, now_ms)
                await self.repo.record_trade(
                    StoredTrade(
                        position_id=db_pos.position_id,
                        mode=self.mode.value,
                        symbol=db_pos.symbol,
                        side=db_pos.side,
                        qty=db_pos.qty,
                        entry_price=db_pos.entry_price,
                        exit_price=exit_price,
                        initial_sl=db_pos.initial_sl,
                        gross_pnl=gross,
                        fee_paid=fee_paid,
                        funding_paid=0.0,
                        net_pnl=net_pnl,
                        r_multiple=r_mult,
                        exit_reason=ExitReason.KILL_SWITCH,
                        opened_at_ms=db_pos.opened_at_ms,
                        closed_at_ms=now_ms,
                    )
                )
                report.closed_positions += 1
            except Exception as exc:  # noqa: BLE001
                report.errors.append(f"Close posisi {db_pos.symbol} gagal: {exc}")

        msg = (
            f"EMERGENCY KILL SWITCH ({reason}): cancelled_orders={report.cancelled_orders}, "
            f"closed_positions={report.closed_positions}, errors={len(report.errors)}"
        )
        await self.repo.add_log("CRITICAL", "KILL_SWITCH", msg)
        if self.notifier is not None:
            await self.notifier.send_event(
                NotificationEventType.ERROR.value,
                "EMERGENCY KILL SWITCH",
                msg,
            )
        await self._emit(
            "kill_switch",
            {
                "status": self.status.value,
                "cancelled_orders": report.cancelled_orders,
                "closed_positions": report.closed_positions,
                "errors": report.errors,
            },
        )
        return report
