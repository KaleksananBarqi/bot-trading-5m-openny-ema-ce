"""Pengirim notifikasi asinkron Telegram dan Discord dengan isolasi error."""

from __future__ import annotations

import logging
from enum import StrEnum

import httpx
from pydantic import BaseModel

logger = logging.getLogger(__name__)


class NotificationEventType(StrEnum):
    """Kategori event yang dapat difilter pada notifikasi."""

    ENTRY = "entry"
    TRAILING_SL = "trailing_sl"
    EXIT = "exit"
    ERROR = "error"


class NotificationConfig(BaseModel):
    """Toggle filter notifikasi per jenis event."""

    notify_entry: bool = True
    notify_trailing_sl: bool = True
    notify_exit: bool = True
    notify_errors: bool = True


class NotificationDispatcher:
    """Mengirim notifikasi ke Telegram dan/atau Discord secara non-blocking."""

    def __init__(
        self,
        telegram_bot_token: str = "",
        telegram_chat_id: str = "",
        discord_webhook_url: str = "",
        config: NotificationConfig | None = None,
        proxy_url: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.telegram_bot_token = telegram_bot_token.strip()
        self.telegram_chat_id = telegram_chat_id.strip()
        self.discord_webhook_url = discord_webhook_url.strip()
        self.config = config or NotificationConfig()
        self.proxy_url = proxy_url
        self._transport = transport

    @property
    def telegram_enabled(self) -> bool:
        """True jika token bot dan chat ID Telegram tersedia."""
        return bool(self.telegram_bot_token and self.telegram_chat_id)

    @property
    def discord_enabled(self) -> bool:
        """True jika URL Discord Webhook tersedia."""
        return bool(self.discord_webhook_url)

    def _is_event_enabled(self, event_type: str) -> bool:
        mapping = {
            NotificationEventType.ENTRY.value: self.config.notify_entry,
            NotificationEventType.TRAILING_SL.value: self.config.notify_trailing_sl,
            NotificationEventType.EXIT.value: self.config.notify_exit,
            NotificationEventType.ERROR.value: self.config.notify_errors,
        }
        return mapping.get(event_type, True)

    async def send_event(self, event_type: str, title: str, message: str) -> None:
        """Mengirim pesan notifikasi ke seluruh channel aktif tanpa melempar error ke pemanggil."""
        if not self._is_event_enabled(event_type):
            return
        if not self.telegram_enabled and not self.discord_enabled:
            return

        formatted = f"[{title}]\n{message}"
        async with httpx.AsyncClient(
            proxy=self.proxy_url,
            transport=self._transport,
            timeout=10.0,
        ) as client:
            if self.telegram_enabled:
                await self._send_telegram(client, formatted)
            if self.discord_enabled:
                await self._send_discord(client, formatted)

    async def _send_telegram(self, client: httpx.AsyncClient, text: str) -> None:
        url = f"https://api.telegram.org/bot{self.telegram_bot_token}/sendMessage"
        try:
            resp = await client.post(
                url,
                json={"chat_id": self.telegram_chat_id, "text": text},
            )
            resp.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Gagal mengirim notifikasi Telegram: %s", exc)

    async def _send_discord(self, client: httpx.AsyncClient, text: str) -> None:
        try:
            resp = await client.post(
                self.discord_webhook_url,
                json={"content": text[:1900]},
            )
            resp.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Gagal mengirim notifikasi Discord: %s", exc)
