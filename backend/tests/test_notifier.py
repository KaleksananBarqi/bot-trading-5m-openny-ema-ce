"""Unit test NotificationDispatcher (Telegram & Discord) dengan MockTransport."""

import httpx
import pytest

from bot.notifications.notifier import (
    NotificationConfig,
    NotificationDispatcher,
    NotificationEventType,
)


@pytest.mark.asyncio
async def test_notifier_sends_to_telegram_and_discord_with_event_filter() -> None:
    """Memastikan filter event bekerja dan request terkirim ke channel yang terkonfigurasi."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, json={"ok": True})

    dispatcher = NotificationDispatcher(
        telegram_bot_token="123:ABC",
        telegram_chat_id="999",
        discord_webhook_url="https://discord.example/api/webhooks/1/x",
        config=NotificationConfig(notify_entry=True, notify_trailing_sl=False),
        transport=httpx.MockTransport(handler),
    )

    # Trailing SL dinonaktifkan -> tidak mengirim request sama sekali
    await dispatcher.send_event(
        NotificationEventType.TRAILING_SL.value,
        "Trailing SL",
        "SL naik ke 50100",
    )
    assert calls == []

    # Entry aktif -> mengirim ke Telegram + Discord
    await dispatcher.send_event(
        NotificationEventType.ENTRY.value,
        "Entry LONG",
        "BTCUSDT @ 50500",
    )
    assert len(calls) == 2
    assert any("api.telegram.org" in u for u in calls)
    assert any("discord.example" in u for u in calls)


@pytest.mark.asyncio
async def test_notifier_isolates_network_errors() -> None:
    """Kegagalan jaringan notifikasi tidak boleh menghentikan eksekusi bot."""

    def failing_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Timeout simulasi", request=request)

    dispatcher = NotificationDispatcher(
        telegram_bot_token="123:ABC",
        telegram_chat_id="999",
        transport=httpx.MockTransport(failing_handler),
    )

    # Tidak boleh memunculkan exception
    await dispatcher.send_event(NotificationEventType.ERROR.value, "Alert", "Test error")
