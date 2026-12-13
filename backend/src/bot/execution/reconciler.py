"""Sinkronisasi ulang (crash recovery) antara state SQLite dan exchange saat startup."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from bot.core.models import ExitReason, Side
from bot.execution.base import ExecutionGateway, ExecutionMode
from bot.notifications.notifier import NotificationDispatcher, NotificationEventType
from bot.persistence.repositories import BotRepository, StoredOrder, StoredTrade


@dataclass
class ReconcileReport:
    """Ringkasan hasil rekonsiliasi startup antara SQLite dan exchange."""

    resumed_positions: list[str] = field(default_factory=list)
    restored_sl_orders: list[str] = field(default_factory=list)
    closed_stale_positions: list[str] = field(default_factory=list)
    untracked_exchange_positions: list[str] = field(default_factory=list)
    requires_manual_intervention: bool = False


class StartupReconciler:
    """Memastikan konsistensi posisi SQLite dan Binance sebelum bot mulai mengeksekusi."""

    def __init__(
        self,
        gateway: ExecutionGateway,
        repo: BotRepository,
        notifier: NotificationDispatcher | None = None,
    ) -> None:
        self.gateway = gateway
        self.repo = repo
        self.notifier = notifier

    async def reconcile(
        self,
        mode: ExecutionMode,
        symbols: list[str],
    ) -> ReconcileReport:
        """Menjalankan prosedur rekonsiliasi Kasus A, B, dan C."""
        report = ReconcileReport()
        now_ms = int(time.time() * 1000)

        db_positions = await self.repo.get_open_positions(mode.value)
        ex_positions = await self.gateway.fetch_open_positions(symbols)

        db_by_sym = {p.symbol: p for p in db_positions}
        ex_by_sym = {p.symbol: p for p in ex_positions}

        # Kasus C: Posisi aktif di exchange tetapi tidak tercatat di SQLite (trade manual)
        for sym, ex_pos in ex_by_sym.items():
            if sym not in db_by_sym:
                report.untracked_exchange_positions.append(sym)
                report.requires_manual_intervention = True
                msg = (
                    f"Posisi {sym} ({ex_pos.side.value} qty={ex_pos.qty}) ditemukan di exchange "
                    "namun tidak tercatat di SQLite. Bot masuk mode PAUSED_RECONCILE tanpa "
                    "menyentuh posisi tersebut."
                )
                await self.repo.add_log(
                    level="WARNING",
                    event_type="RECONCILE_UNTRACKED",
                    symbol=sym,
                    message=msg,
                )
                if self.notifier is not None:
                    await self.notifier.send_event(
                        NotificationEventType.ERROR.value,
                        f"Reconcile Required: {sym}",
                        msg,
                    )

        # Kasus B: Di SQLite OPEN tetapi di exchange sudah CLOSED (mis. kena SL saat PC mati)
        for sym, db_pos in db_by_sym.items():
            if sym not in ex_by_sym:
                exit_price = db_pos.current_sl
                gross_pnl = (
                    (exit_price - db_pos.entry_price) * db_pos.qty
                    if db_pos.side == Side.LONG
                    else (db_pos.entry_price - exit_price) * db_pos.qty
                )
                risk_usd = abs(db_pos.entry_price - db_pos.initial_sl) * db_pos.qty
                r_mult = (gross_pnl / risk_usd) if risk_usd > 0 else 0.0
                reason = (
                    ExitReason.INITIAL_SL
                    if abs(db_pos.current_sl - db_pos.initial_sl) < 1e-9
                    else ExitReason.TRAILING_SL
                )
                await self.repo.mark_position_closed(db_pos.position_id, now_ms)
                await self.repo.record_trade(
                    StoredTrade(
                        position_id=db_pos.position_id,
                        mode=mode.value,
                        symbol=sym,
                        side=db_pos.side,
                        qty=db_pos.qty,
                        entry_price=db_pos.entry_price,
                        exit_price=exit_price,
                        initial_sl=db_pos.initial_sl,
                        gross_pnl=gross_pnl,
                        fee_paid=0.0,
                        funding_paid=0.0,
                        net_pnl=gross_pnl,
                        r_multiple=r_mult,
                        exit_reason=reason,
                        opened_at_ms=db_pos.opened_at_ms,
                        closed_at_ms=now_ms,
                    )
                )
                msg = (
                    f"Posisi {sym} ({db_pos.position_id}) sudah tertutup di exchange saat bot "
                    f"offline; ditandai CLOSED di SQLite (estimasi exit={exit_price:.4f})."
                )
                await self.repo.add_log(
                    level="INFO",
                    event_type="RECONCILE_CLOSED",
                    symbol=sym,
                    message=msg,
                )
                if self.notifier is not None:
                    await self.notifier.send_event(
                        NotificationEventType.EXIT.value,
                        f"Reconcile Closed: {sym}",
                        msg,
                    )
                report.closed_stale_positions.append(db_pos.position_id)
                continue

            # Kasus A: Posisi cocok antara SQLite & Exchange -> verifikasi order STOP_MARKET aktif
            ex_pos = ex_by_sym[sym]
            open_orders = await self.gateway.fetch_open_orders(sym)
            has_sl_order = any(
                o.order_id == db_pos.sl_order_id
                or (o.order_type == "STOP_MARKET" and o.reduce_only)
                for o in open_orders
            )
            if not has_sl_order:
                close_side = Side.SHORT if db_pos.side == Side.LONG else Side.LONG
                new_sl_id = await self.gateway.place_stop_market_order(
                    symbol=sym,
                    side=close_side,
                    qty=ex_pos.qty,
                    stop_price=db_pos.current_sl,
                    reduce_only=True,
                )
                db_pos.sl_order_id = new_sl_id
                db_pos.qty = ex_pos.qty
                db_pos.updated_at_ms = now_ms
                await self.repo.upsert_position(db_pos)
                await self.repo.record_order(
                    StoredOrder(
                        order_id=new_sl_id,
                        position_id=db_pos.position_id,
                        mode=mode.value,
                        symbol=sym,
                        order_type="STOP_MARKET",
                        side=close_side,
                        qty=ex_pos.qty,
                        stop_price=db_pos.current_sl,
                        reduce_only=True,
                        status="NEW",
                        created_at_ms=now_ms,
                    )
                )
                await self.repo.add_log(
                    level="WARNING",
                    event_type="RECONCILE_RESTORE_SL",
                    symbol=sym,
                    message=(
                        f"Order SL hilang pada {sym}; dipasang ulang STOP_MARKET {new_sl_id} "
                        f"di {db_pos.current_sl:.4f}."
                    ),
                )
                report.restored_sl_orders.append(db_pos.position_id)

            report.resumed_positions.append(db_pos.position_id)

        return report
