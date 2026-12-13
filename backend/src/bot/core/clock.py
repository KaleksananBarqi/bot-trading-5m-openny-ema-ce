"""Penjadwalan sesi New York Open berbasis IANA timezone (DST-aware)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from bot.core.models import StrategyConfig


def _easter_sunday(year: int) -> date:
    """Menghitung tanggal Minggu Paskah dengan algoritma Anonymous Gregorian."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _observed_date(d: date) -> date:
    """Menyesuaikan tanggal libur tetap NYSE jika jatuh di akhir pekan."""
    if d.weekday() == 5:  # Sabtu -> diamati Jumat
        return d - timedelta(days=1)
    if d.weekday() == 6:  # Minggu -> diamati Senin
        return d + timedelta(days=1)
    return d


def _nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> date:
    """Mengambil tanggal hari ke-n (1-indexed) dalam suatu bulan."""
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + (n - 1) * 7)


def _last_weekday_of_month(year: int, month: int, weekday: int) -> date:
    """Mengambil tanggal hari tertentu yang terakhir dalam suatu bulan."""
    next_month = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    last_day = next_month - timedelta(days=1)
    offset = (last_day.weekday() - weekday) % 7
    return last_day - timedelta(days=offset)


def is_us_nyse_holiday(d: date) -> bool:
    """Memeriksa apakah tanggal `d` adalah hari libur penuh bursa saham NYSE."""
    year = d.year
    good_friday = _easter_sunday(year) - timedelta(days=2)

    holidays = {
        # New Year's Day (termasuk jika 1 Jan tahun berikutnya diamati 31 Des)
        _observed_date(date(year, 1, 1)),
        _observed_date(date(year + 1, 1, 1)),
        # Martin Luther King Jr. Day: Senin ke-3 Januari
        _nth_weekday_of_month(year, 1, 0, 3),
        # Presidents' Day (Washington's Birthday): Senin ke-3 Februari
        _nth_weekday_of_month(year, 2, 0, 3),
        # Good Friday
        good_friday,
        # Memorial Day: Senin terakhir Mei
        _last_weekday_of_month(year, 5, 0),
        # Juneteenth (berlaku NYSE mulai 2022)
        *({_observed_date(date(year, 6, 19))} if year >= 2022 else set()),
        # Independence Day: 4 Juli
        _observed_date(date(year, 7, 4)),
        # Labor Day: Senin ke-1 September
        _nth_weekday_of_month(year, 9, 0, 1),
        # Thanksgiving Day: Kamis ke-4 November
        _nth_weekday_of_month(year, 11, 3, 4),
        # Christmas Day: 25 Desember
        _observed_date(date(year, 12, 25)),
    }
    return d in holidays


def is_ny_open_5m_candle(open_time_ms: int, config: StrategyConfig) -> bool:
    """Menentukan apakah candle 5m yang baru tutup merupakan candle pembukaan sesi NY.

    Args:
        open_time_ms: Timestamp waktu buka candle (UTC epoch milidetik).
        config: Konfigurasi strategi berisi timezone, jam sesi, dan filter hari.

    Returns:
        True jika candle tersebut adalah candle target (default 09:30–09:35 ET).
    """
    utc_dt = datetime.fromtimestamp(open_time_ms / 1000.0, tz=UTC)
    ny_dt = utc_dt.astimezone(ZoneInfo(config.timezone))

    # Pastikan cocok tepat pada jam & menit pembukaan sesi
    if (
        ny_dt.hour != config.session_hour
        or ny_dt.minute != config.session_minute
        or ny_dt.second != 0
    ):
        return False

    # Filter akhir pekan (Sabtu=5, Minggu=6)
    if not config.trade_weekends and ny_dt.weekday() >= 5:
        return False

    # Filter opsional hari libur NYSE
    return not (config.skip_us_holidays and is_us_nyse_holiday(ny_dt.date()))
