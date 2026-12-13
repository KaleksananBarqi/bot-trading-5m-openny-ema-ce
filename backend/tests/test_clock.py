"""Unit test penjadwalan NY Open yang DST-aware serta filter akhir pekan dan libur NYSE."""

from datetime import UTC, date, datetime

from bot.core.clock import is_ny_open_5m_candle, is_us_nyse_holiday
from bot.core.models import StrategyConfig


def _ms(year: int, month: int, day: int, hour: int, minute: int) -> int:
    dt = datetime(year, month, day, hour, minute, tzinfo=UTC)
    return int(dt.timestamp() * 1000)


def test_ny_open_winter_est_utc_minus_5() -> None:
    """Pada musim dingin (EST = UTC-5), 09:30 ET harus cocok tepat pada 14:30 UTC."""
    cfg = StrategyConfig()
    # Senin 13 Januari 2025 (EST)
    assert is_ny_open_5m_candle(_ms(2025, 1, 13, 14, 30), cfg) is True
    assert is_ny_open_5m_candle(_ms(2025, 1, 13, 13, 30), cfg) is False
    assert is_ny_open_5m_candle(_ms(2025, 1, 13, 14, 35), cfg) is False


def test_ny_open_dst_spring_forward_march() -> None:
    """Memastikan perpindahan EDT (UTC-4) pada Minggu ke-2 Maret langsung bergeser ke 13:30 UTC."""
    cfg = StrategyConfig()
    # Jumat 7 Maret 2025 (masih EST = 14:30 UTC)
    assert is_ny_open_5m_candle(_ms(2025, 3, 7, 14, 30), cfg) is True
    assert is_ny_open_5m_candle(_ms(2025, 3, 7, 13, 30), cfg) is False

    # DST mulai Minggu 9 Maret 2025 -> Senin 10 Maret 2025 (EDT = 13:30 UTC)
    assert is_ny_open_5m_candle(_ms(2025, 3, 10, 13, 30), cfg) is True
    assert is_ny_open_5m_candle(_ms(2025, 3, 10, 14, 30), cfg) is False


def test_ny_open_dst_fall_back_november() -> None:
    """Memastikan perpindahan kembali ke EST (UTC-5) pada Minggu ke-1 November."""
    cfg = StrategyConfig()
    # Jumat 31 Oktober 2025 (masih EDT = 13:30 UTC)
    assert is_ny_open_5m_candle(_ms(2025, 10, 31, 13, 30), cfg) is True

    # DST berakhir Minggu 2 November 2025 -> Senin 3 November 2025 (EST = 14:30 UTC)
    assert is_ny_open_5m_candle(_ms(2025, 11, 3, 14, 30), cfg) is True
    assert is_ny_open_5m_candle(_ms(2025, 11, 3, 13, 30), cfg) is False


def test_weekend_filter_toggle() -> None:
    """Filter akhir pekan dapat diaktifkan atau dinonaktifkan via config."""
    # Sabtu 11 Januari 2025, 09:30 EST = 14:30 UTC
    sat_ms = _ms(2025, 1, 11, 14, 30)
    assert is_ny_open_5m_candle(sat_ms, StrategyConfig(trade_weekends=False)) is False
    assert is_ny_open_5m_candle(sat_ms, StrategyConfig(trade_weekends=True)) is True


def test_nyse_holidays_and_filter() -> None:
    """Memverifikasi deteksi hari libur NYSE (Good Friday, Thanksgiving, dan observed)."""
    # Good Friday 2025: 18 April 2025
    assert is_us_nyse_holiday(date(2025, 4, 18)) is True
    # Thanksgiving 2025: 27 November 2025
    assert is_us_nyse_holiday(date(2025, 11, 27)) is True
    # Independence Day 2026 jatuh Sabtu 4 Juli -> diamati Jumat 3 Juli 2026
    assert is_us_nyse_holiday(date(2026, 7, 3)) is True
    # Hari kerja biasa
    assert is_us_nyse_holiday(date(2025, 4, 17)) is False

    good_friday_open_ms = _ms(2025, 4, 18, 13, 30)  # EDT
    assert is_ny_open_5m_candle(good_friday_open_ms, StrategyConfig(skip_us_holidays=False)) is True
    assert is_ny_open_5m_candle(good_friday_open_ms, StrategyConfig(skip_us_holidays=True)) is False
