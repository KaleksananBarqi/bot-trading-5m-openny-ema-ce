"""Implementasi inkremental EMA dan Chandelier Exit (Wilder's RMA ATR)."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from bot.core.models import Candle


class EMAState:
    """Kalkulator Exponential Moving Average (EMA) inkremental.

    Warm-up menggunakan SMA dari `length` bar pertama agar konsisten dengan
    implementasi standar TradingView/TA-Lib, kemudian memakai smoothing
    `alpha = 2 / (length + 1)`.
    """

    def __init__(self, length: int) -> None:
        if length < 1:
            raise ValueError("Panjang EMA harus >= 1.")
        self.length = length
        self._alpha = 2.0 / (length + 1)
        self._warmup: list[float] = []
        self._value: float | None = None

    @property
    def value(self) -> float | None:
        """Nilai EMA terakhir, atau None jika belum selesai warm-up."""
        return self._value

    def update(self, close: float) -> float | None:
        """Memperbarui EMA dengan harga close terbaru."""
        if self._value is None:
            self._warmup.append(close)
            if len(self._warmup) < self.length:
                return None
            self._value = sum(self._warmup) / self.length
            self._warmup.clear()
            return self._value

        self._value = (close - self._value) * self._alpha + self._value
        return self._value


@dataclass(frozen=True)
class ChandelierValues:
    """Output nilai Chandelier Exit pada satu bar."""

    atr: float
    raw_long_stop: float
    raw_short_stop: float


class ChandelierExitState:
    """Kalkulator Chandelier Exit (CE) berbasis Wilder's RMA ATR.

    Rumus:
        - True Range = max(high - low, |high - prev_close|, |low - prev_close|)
        - ATR = Wilder RMA periode N (seed SMA N bar pertama, lalu (prev * (N-1) + TR) / N)
        - raw_long_stop = Highest(source_high, N) - multiplier * ATR
        - raw_short_stop = Lowest(source_low, N) + multiplier * ATR
    """

    def __init__(
        self,
        atr_period: int = 22,
        multiplier: float = 8.0,
        use_close: bool = False,
    ) -> None:
        if atr_period < 1:
            raise ValueError("Periode ATR harus >= 1.")
        if multiplier <= 0:
            raise ValueError("Multiplier ATR harus > 0.")

        self.atr_period = atr_period
        self.multiplier = multiplier
        self.use_close = use_close

        self._prev_close: float | None = None
        self._tr_warmup: list[float] = []
        self._atr: float | None = None
        self._highs: deque[float] = deque(maxlen=atr_period)
        self._lows: deque[float] = deque(maxlen=atr_period)
        self._last: ChandelierValues | None = None

    @property
    def last(self) -> ChandelierValues | None:
        """Nilai Chandelier Exit terakhir yang tersedia."""
        return self._last

    def update(self, candle: Candle) -> ChandelierValues | None:
        """Memperbarui ATR dan level Chandelier Exit untuk candle yang baru tutup."""
        if self._prev_close is None:
            tr = candle.high - candle.low
        else:
            tr = max(
                candle.high - candle.low,
                abs(candle.high - self._prev_close),
                abs(candle.low - self._prev_close),
            )
        self._prev_close = candle.close

        if self.use_close:
            self._highs.append(candle.close)
            self._lows.append(candle.close)
        else:
            self._highs.append(candle.high)
            self._lows.append(candle.low)

        # Hitung Wilder's RMA ATR
        if self._atr is None:
            self._tr_warmup.append(tr)
            if len(self._tr_warmup) < self.atr_period:
                return None
            self._atr = sum(self._tr_warmup) / self.atr_period
            self._tr_warmup.clear()
        else:
            self._atr = (self._atr * (self.atr_period - 1) + tr) / self.atr_period

        if len(self._highs) < self.atr_period:
            return None

        highest_val = max(self._highs)
        lowest_val = min(self._lows)
        offset = self.multiplier * self._atr

        values = ChandelierValues(
            atr=self._atr,
            raw_long_stop=highest_val - offset,
            raw_short_stop=lowest_val + offset,
        )
        self._last = values
        return values
