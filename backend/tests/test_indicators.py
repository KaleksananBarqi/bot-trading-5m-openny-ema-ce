"""Unit test indikator EMA, Chandelier Exit (Wilder RMA), dan kemurnian paket core."""

import ast
from pathlib import Path

import pytest

from bot.core.indicators import ChandelierExitState, EMAState
from bot.core.models import Candle


def test_ema_warmup_and_smoothing() -> None:
    """EMA harus mengembalikan None saat warm-up lalu seed SMA dan smooth standar."""
    ema = EMAState(length=3)
    assert ema.update(10.0) is None
    assert ema.update(20.0) is None
    # Bar ke-3: SMA(10, 20, 30) = 20.0
    assert ema.update(30.0) == pytest.approx(20.0)
    # Bar ke-4: alpha = 2/(3+1) = 0.5 -> (40 - 20)*0.5 + 20 = 30.0
    assert ema.update(40.0) == pytest.approx(30.0)


def test_chandelier_exit_wilder_rma_and_use_close() -> None:
    """Memastikan Wilder RMA ATR dan toggle use_close menghasilkan nilai CE presisi."""
    candles = [
        Candle(timestamp_ms=1, open=100, high=105, low=95, close=102),   # TR = 10
        Candle(timestamp_ms=2, open=102, high=110, low=100, close=108),  # TR = 10
        Candle(timestamp_ms=3, open=108, high=112, low=104, close=106),  # TR = 8
        Candle(timestamp_ms=4, open=106, high=115, low=105, close=114),  # TR = 10
    ]

    ce_hl = ChandelierExitState(atr_period=3, multiplier=2.0, use_close=False)
    assert ce_hl.update(candles[0]) is None
    assert ce_hl.update(candles[1]) is None

    # Bar ke-3: ATR seed = (10 + 10 + 8)/3 = 28/3; Highest(high,3)=112, Lowest(low,3)=95
    v3 = ce_hl.update(candles[2])
    assert v3 is not None
    expected_atr3 = 28.0 / 3.0
    assert v3.atr == pytest.approx(expected_atr3)
    assert v3.raw_long_stop == pytest.approx(112.0 - 2.0 * expected_atr3)
    assert v3.raw_short_stop == pytest.approx(95.0 + 2.0 * expected_atr3)

    # Bar ke-4: Wilder RMA = (expected_atr3 * 2 + 10) / 3
    v4 = ce_hl.update(candles[3])
    assert v4 is not None
    expected_atr4 = (expected_atr3 * 2.0 + 10.0) / 3.0
    assert v4.atr == pytest.approx(expected_atr4)
    # Rolling high(3) = max(110, 112, 115) = 115; rolling low(3) = min(100, 104, 105) = 100
    assert v4.raw_long_stop == pytest.approx(115.0 - 2.0 * expected_atr4)
    assert v4.raw_short_stop == pytest.approx(100.0 + 2.0 * expected_atr4)

    # Uji toggle use_close=True
    ce_close = ChandelierExitState(atr_period=3, multiplier=2.0, use_close=True)
    for c in candles[:2]:
        ce_close.update(c)
    vc3 = ce_close.update(candles[2])
    assert vc3 is not None
    # Highest(close, 3) = max(102, 108, 106) = 108; Lowest(close, 3) = 102
    assert vc3.raw_long_stop == pytest.approx(108.0 - 2.0 * expected_atr3)
    assert vc3.raw_short_stop == pytest.approx(102.0 + 2.0 * expected_atr3)


def test_core_package_is_pure_no_io_imports() -> None:
    """Memastikan tidak ada file di bot/core yang meng-import modul I/O, network, atau DB."""
    forbidden = {
        "httpx",
        "ccxt",
        "sqlite3",
        "fastapi",
        "pyarrow",
        "requests",
        "aiohttp",
        "os",
        "pathlib",
        "socket",
    }
    core_dir = Path(__file__).resolve().parent.parent / "src" / "bot" / "core"
    for py_file in core_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root not in forbidden, f"{py_file.name} meng-import {root}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                assert root not in forbidden, f"{py_file.name} meng-import {root}"
