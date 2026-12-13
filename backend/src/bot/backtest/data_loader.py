"""Pengunduh dan cache lokal (Parquet) untuk data OHLCV & Funding Rate Binance Futures."""

from __future__ import annotations

import math
import os
import random
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pyarrow as pa
import pyarrow.parquet as pq

from bot.core.models import Candle

BINANCE_FAPI_BASE = "https://fapi.binance.com"
FIVE_MINUTES_MS = 5 * 60 * 1000


class BinanceHistoricalDataLoader:
    """Mengunduh data historis klines & funding rate Binance Futures dengan cache Parquet."""

    def __init__(self, data_dir: Path, proxy_url: str | None = None) -> None:
        self.data_dir = data_dir
        self.ohlcv_dir = data_dir / "ohlcv"
        self.funding_dir = data_dir / "funding"
        self.ohlcv_dir.mkdir(parents=True, exist_ok=True)
        self.funding_dir.mkdir(parents=True, exist_ok=True)
        self.proxy_url = proxy_url or os.getenv("HTTPS_PROXY") or os.getenv("HTTP_PROXY") or None

    def _ohlcv_cache_path(self, symbol: str, interval: str = "5m") -> Path:
        return self.ohlcv_dir / f"{symbol.upper()}_{interval}.parquet"

    def _funding_cache_path(self, symbol: str) -> Path:
        return self.funding_dir / f"{symbol.upper()}_funding.parquet"

    def _create_client(self) -> httpx.Client:
        return httpx.Client(
            base_url=BINANCE_FAPI_BASE,
            proxy=self.proxy_url,
            timeout=30.0,
        )

    @staticmethod
    def _read_ohlcv_parquet(path: Path) -> list[Candle]:
        if not path.exists():
            return []
        table = pq.read_table(path)
        rows = table.to_pydict()
        timestamps = rows.get("timestamp_ms", [])
        opens = rows.get("open", [])
        highs = rows.get("high", [])
        lows = rows.get("low", [])
        closes = rows.get("close", [])
        volumes = rows.get("volume", [])
        return [
            Candle(
                timestamp_ms=int(ts),
                open=float(o),
                high=float(h),
                low=float(l_val),
                close=float(c),
                volume=float(v),
            )
            for ts, o, h, l_val, c, v in zip(
                timestamps, opens, highs, lows, closes, volumes, strict=True
            )
        ]

    @staticmethod
    def _write_ohlcv_parquet(path: Path, candles: list[Candle]) -> None:
        # Deduplikasi berdasarkan timestamp_ms dan urutkan menaik
        by_ts = {c.timestamp_ms: c for c in candles}
        ordered = [by_ts[k] for k in sorted(by_ts.keys())]
        table = pa.table(
            {
                "timestamp_ms": pa.array([c.timestamp_ms for c in ordered], type=pa.int64()),
                "open": pa.array([c.open for c in ordered], type=pa.float64()),
                "high": pa.array([c.high for c in ordered], type=pa.float64()),
                "low": pa.array([c.low for c in ordered], type=pa.float64()),
                "close": pa.array([c.close for c in ordered], type=pa.float64()),
                "volume": pa.array([c.volume for c in ordered], type=pa.float64()),
            }
        )
        pq.write_table(table, path)

    @staticmethod
    def _read_funding_parquet(path: Path) -> dict[int, float]:
        if not path.exists():
            return {}
        table = pq.read_table(path)
        rows = table.to_pydict()
        return {
            int(ts): float(rate)
            for ts, rate in zip(
                rows.get("funding_time_ms", []), rows.get("funding_rate", []), strict=True
            )
        }

    @staticmethod
    def _write_funding_parquet(path: Path, rates: dict[int, float]) -> None:
        ordered_keys = sorted(rates.keys())
        table = pa.table(
            {
                "funding_time_ms": pa.array(ordered_keys, type=pa.int64()),
                "funding_rate": pa.array([rates[k] for k in ordered_keys], type=pa.float64()),
            }
        )
        pq.write_table(table, path)

    def load_ohlcv(
        self,
        symbol: str,
        start_ms: int,
        end_ms: int,
        interval: str = "5m",
        force_refresh: bool = False,
    ) -> list[Candle]:
        """Mengambil data candle OHLCV dari cache Parquet dan mengunduh bagian yang belum ada."""
        cache_path = self._ohlcv_cache_path(symbol, interval)
        cached = [] if force_refresh else self._read_ohlcv_parquet(cache_path)
        by_ts = {c.timestamp_ms: c for c in cached}

        # Tentukan apakah perlu mengunduh data dari API Binance
        need_fetch = force_refresh or not by_ts
        if not need_fetch:
            min_ts = min(by_ts.keys())
            max_ts = max(by_ts.keys())
            if start_ms < min_ts or end_ms - FIVE_MINUTES_MS > max_ts:
                need_fetch = True

        if need_fetch:
            fetched = self._fetch_klines_range(
                symbol=symbol.upper(),
                interval=interval,
                start_ms=start_ms,
                end_ms=end_ms,
            )
            for c in fetched:
                by_ts[c.timestamp_ms] = c
            if by_ts:
                self._write_ohlcv_parquet(cache_path, list(by_ts.values()))

        return [
            by_ts[ts]
            for ts in sorted(by_ts.keys())
            if start_ms <= ts <= end_ms
        ]

    def _fetch_klines_range(
        self,
        symbol: str,
        interval: str,
        start_ms: int,
        end_ms: int,
    ) -> list[Candle]:
        """Mengunduh klines secara bertahap (maks 1500 bar per permintaan)."""
        results: list[Candle] = []
        cursor = start_ms
        with self._create_client() as client:
            while cursor <= end_ms:
                resp = client.get(
                    "/fapi/v1/klines",
                    params={
                        "symbol": symbol,
                        "interval": interval,
                        "startTime": cursor,
                        "endTime": end_ms,
                        "limit": 1500,
                    },
                )
                resp.raise_for_status()
                batch = resp.json()
                if not batch:
                    break
                for row in batch:
                    results.append(
                        Candle(
                            timestamp_ms=int(row[0]),
                            open=float(row[1]),
                            high=float(row[2]),
                            low=float(row[3]),
                            close=float(row[4]),
                            volume=float(row[5]),
                        )
                    )
                last_open_ms = int(batch[-1][0])
                if len(batch) < 1500 or last_open_ms <= cursor:
                    break
                cursor = last_open_ms + FIVE_MINUTES_MS
        return results

    def load_funding_rates(
        self,
        symbol: str,
        start_ms: int,
        end_ms: int,
        force_refresh: bool = False,
    ) -> dict[int, float]:
        """Mengambil riwayat funding rate 8-jam dari cache Parquet atau Binance API."""
        cache_path = self._funding_cache_path(symbol)
        cached = {} if force_refresh else self._read_funding_parquet(cache_path)

        need_fetch = force_refresh or not cached
        if not need_fetch:
            min_ts = min(cached.keys())
            max_ts = max(cached.keys())
            if start_ms < min_ts or end_ms > max_ts + 8 * 3600 * 1000:
                need_fetch = True

        if need_fetch:
            fetched = self._fetch_funding_range(
                symbol=symbol.upper(),
                start_ms=start_ms,
                end_ms=end_ms,
            )
            cached.update(fetched)
            if cached:
                self._write_funding_parquet(cache_path, cached)

        return {
            ts: rate
            for ts, rate in cached.items()
            if start_ms <= ts <= end_ms
        }

    def _fetch_funding_range(
        self,
        symbol: str,
        start_ms: int,
        end_ms: int,
    ) -> dict[int, float]:
        """Mengunduh funding rate secara bertahap (maks 1000 entri per permintaan)."""
        rates: dict[int, float] = {}
        cursor = start_ms
        with self._create_client() as client:
            while cursor <= end_ms:
                resp = client.get(
                    "/fapi/v1/fundingRate",
                    params={
                        "symbol": symbol,
                        "startTime": cursor,
                        "endTime": end_ms,
                        "limit": 1000,
                    },
                )
                resp.raise_for_status()
                batch = resp.json()
                if not batch:
                    break
                for row in batch:
                    # Normalisasi ke boundary detik penuh agar cocok dengan kline
                    ts_ms = (int(row["fundingTime"]) // 1000) * 1000
                    rates[ts_ms] = float(row["fundingRate"])
                last_ts = int(batch[-1]["fundingTime"])
                if len(batch) < 1000 or last_ts <= cursor:
                    break
                cursor = last_ts + 1
        return rates


def generate_synthetic_candles(
    num_days: int = 90,
    start_utc: datetime | None = None,
    start_price: float = 60000.0,
    seed: int = 42,
) -> list[Candle]:
    """Menghasilkan data candle 5m sintetis dengan rezim tren realistis untuk simulasi offline."""
    rng = random.Random(seed)
    base_dt = start_utc or datetime(2025, 1, 1, 0, 0, tzinfo=UTC)
    start_ms = int(base_dt.timestamp() * 1000)
    total_bars = num_days * 24 * 12

    candles: list[Candle] = []
    price = start_price
    regime_bars = 12 * 24 * 7  # Ganti arah bias tren tiap ~7 hari

    for i in range(total_bars):
        ts_ms = start_ms + i * FIVE_MINUTES_MS
        # Drift gelombang tren + noise volatilitas 5m
        phase = (i // regime_bars) % 3
        drift = 0.00006 if phase == 0 else (-0.00005 if phase == 1 else 0.0)
        wave = 0.00015 * math.sin(i / 48.0)
        ret = drift + wave + rng.gauss(0.0, 0.0018)

        open_p = price
        close_p = max(100.0, open_p * (1.0 + ret))
        wick_up = abs(rng.gauss(0.0, 0.0012)) * max(open_p, close_p)
        wick_dn = abs(rng.gauss(0.0, 0.0012)) * max(open_p, close_p)
        high_p = max(open_p, close_p) + wick_up
        low_p = max(10.0, min(open_p, close_p) - wick_dn)

        candles.append(
            Candle(
                timestamp_ms=ts_ms,
                open=round(open_p, 2),
                high=round(high_p, 2),
                low=round(low_p, 2),
                close=round(close_p, 2),
                volume=round(rng.uniform(50.0, 450.0), 3),
            )
        )
        price = close_p

    return candles
