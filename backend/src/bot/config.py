"""Konfigurasi aplikasi dan kredensial dari variabel lingkungan / file .env."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    """Pengaturan kredensial API, proxy, notifikasi, dan lokasi penyimpanan lokal."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Kredensial Binance Futures Live
    binance_api_key: str = ""
    binance_api_secret: str = ""

    # Kredensial Binance Futures Testnet
    binance_testnet_api_key: str = ""
    binance_testnet_api_secret: str = ""

    # Proxy HTTP / SOCKS5 opsional (misal jika Binance diblokir ISP)
    http_proxy: str = ""
    https_proxy: str = ""

    # Notifikasi Telegram & Discord (opsional)
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    discord_webhook_url: str = ""

    # Path penyimpanan lokal
    db_path: Path = Path("../data/bot.db")
    data_dir: Path = Path("../data")

    @property
    def proxy_url(self) -> str | None:
        """Mengembalikan URL proxy aktif atau None jika tidak dikonfigurasi."""
        val = self.https_proxy or self.http_proxy
        return val.strip() or None
