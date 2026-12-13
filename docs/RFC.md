# RFC v1.0 — Crypto Automated Trading Bot (NY Open 5m EMA + Chandelier Exit)

Tanggal: 2026-12-13  
Status: Disetujui (Locked)

## 1. Ringkasan & Tujuan
Bot trading kripto otomatis untuk **Binance Perpetual Futures** yang mengeksekusi strategi **NY Open Momentum (`09:30–09:35 ET`) + Wide Trailing Stop (Chandelier Exit 8x ATR)** dengan paritas kode penuh antara Backtest, Paper Trading, Testnet, dan Live Trading, dilengkapi GUI lokal dan sistem proteksi risiko berlapis.

## 2. Keputusan Arsitektur (Locked)

| Area | Keputusan Final |
| :--- | :--- |
| **Tech Stack** | Backend: **Python 3.12 (`uv`) + FastAPI + `asyncio` + `ccxt` (async/WS)**.<br>Storage: **SQLite (WAL)** + **Parquet** (cache OHLCV & Funding Rate).<br>Frontend: **React + Vite + TypeScript + Tailwind + TradingView Lightweight Charts**. |
| **Mode Eksekusi** | 4 mode: `backtest`, `paper` (live Mainnet feed, simulasi lokal), `testnet` (Binance Futures Testnet), `live` (Binance Futures Mainnet). |
| **Arsitektur Parity** | Paket `core/` 100% *pure & deterministic* (tanpa I/O, tanpa import `ccxt`, `httpx`, `fastapi`, `sqlite3`). Class `NYOpenEMACEStrategy` yang sama persis dipakai di Backtest, Paper, Testnet, dan Live. |
| **Multi-Pair** | **Multi-pair ready** sejak awal (default aktif: `["BTCUSDT"]`), dilengkapi `max_concurrent_positions` dan `max_total_risk_pct`. |
| **Network & Keamanan** | API Key hanya di `.env` (trade-only, tanpa withdrawal), dukungan **opsional HTTP/SOCKS5 proxy** untuk REST & WS, GUI lokal bind ke `127.0.0.1`. |
| **Notifikasi** | Opsional **Telegram Bot** & **Discord Webhook** (aktif otomatis jika kredensial di `.env` terisi) dengan filter per jenis event. |

## 3. Struktur Folder Project

```text
bot-trading-5m-openny-ema-ce/
├── docs/
│   └── RFC.md
├── backend/
│   ├── .python-version               # 3.12
│   ├── pyproject.toml
│   ├── src/bot/
│   │   ├── core/                     # 100% PURE & DETERMINISTIC (Backtest & Live)
│   │   │   ├── models.py             # Enum, Candle, StrategyConfig, PositionState, Actions
│   │   │   ├── clock.py              # DST-aware NY Open scheduler (America/New_York)
│   │   │   ├── indicators.py         # EMA & Chandelier Exit (Wilder RMA ATR)
│   │   │   ├── risk.py               # Position sizing dinamis, leverage cap, liquidation guard
│   │   │   └── strategy.py           # NYOpenEMACEStrategy
│   │   ├── backtest/                 # Phase 1
│   │   │   ├── data_loader.py        # Tarik OHLCV + Funding Rate Binance & cache Parquet
│   │   │   ├── simulator.py          # Fee, slippage, funding, intra-bar SL/TP
│   │   │   ├── metrics.py            # Metrik R-Multiple, Equity Curve, CSV export
│   │   │   └── cli.py                # CLI runner backtest
│   │   ├── execution/                # Phase 2: BinanceAdapter, PaperBroker, Reconciler
│   │   ├── persistence/              # Phase 2: SQLite WAL & repositories
│   │   ├── notifications/            # Phase 2: Telegram & Discord notifier
│   │   ├── engine/                   # Phase 2: Live/Paper/Testnet runner & Kill Switch
│   │   └── api/                      # Phase 3: FastAPI REST & WebSocket
│   └── tests/
├── frontend/                         # Phase 3: React + Vite + TS + Lightweight Charts
├── data/                             # Git-ignored: SQLite DB & Parquet cache
├── .env.example
└── .gitignore
```

## 4. Spesifikasi Kuantitatif & Aturan Eksekusi

### A. Jadwal & Timezone (DST-Aware)
- Timezone menggunakan `zoneinfo.ZoneInfo("America/New_York")`.
- Filter hari default: **Senin–Jumat** (`trade_weekends: bool = False`, `skip_us_holidays: bool = False`).
- Target candle: candle `5m` dengan `open_time` pukul `09:30:00 ET` dan tutup pukul `09:35:00 ET`.
- Evaluasi sinyal hanya dijalankan pada event **candle close** (`09:35 ET`), bukan intra-candle.

### B. Indikator (`core/indicators.py`)
- **EMA:** `length = 12` (configurable), source `close`, warm-up menggunakan SMA `length` bar pertama lalu `alpha = 2 / (length + 1)`.
- **Chandelier Exit (CE):**
  - `atr_period = 22` (configurable), metode **Wilder's RMA** (seed SMA `atr_period` bar pertama, lalu `(prev_atr * (N - 1) + tr) / N`).
  - `atr_multiplier = 8.0` (configurable).
  - Sumber ekstrem: `Highest(High, N)` / `Lowest(Low, N)` (dengan toggle `ce_use_close: bool = False`).
  - **Pure Entry Anchor:** Saat sinyal entry muncul di bar $t$:
    - LONG: `initial_sl = Highest(High, N)[t] - mult * ATR[t]`
    - SHORT: `initial_sl = Lowest(Low, N)[t] + mult * ATR[t]`
    - Validasi: jika `initial_sl >= entry_price` (LONG) atau `initial_sl <= entry_price` (SHORT), **skip trade** dan catat log.
  - **Ratcheting:** Di setiap candle `5m` close berikutnya selama posisi aktif:
    - LONG: `new_sl = max(current_sl, candidate_ce_long)`
    - SHORT: `new_sl = min(current_sl, candidate_ce_short)`

### C. Entry, Position Sizing, & Risk Guard (`core/risk.py`)
- **Sinyal Entry (`09:35 ET`):**
  - `close > EMA` → **LONG** (`MARKET` order).
  - `close < EMA` → **SHORT** (`MARKET` order).
  - `close == EMA` → tidak ada entry.
- **Position Sizing Dinamis:**
  $$\text{qty} = \frac{\text{equity} \times \text{risk\_per\_trade\_pct}}{|\text{entry\_price} - \text{initial\_sl}|}$$
  - Dibulatkan ke bawah (*floor*) sesuai `step_size` exchange; validasi `min_qty` dan `min_notional`.
- **Margin, Leverage Cap, & Liquidation Guard:**
  - `margin_mode`: configurable (`"cross"` atau `"isolated"`).
  - `max_leverage`: configurable (default `5.0`). Jika `qty * entry_price > equity * max_leverage`, `qty` dibatasi pada leverage maksimum.
  - **Liquidation Guard:** Hitung estimasi harga likuidasi menggunakan *maintenance margin rate* (`mmr`). Jika jarak likuidasi lebih dekat dari `initial_sl` (dengan buffer keamanan `liq_safety_buffer_pct`), perkecil `qty` agar aman; bila di bawah `min_qty`/`min_notional`, tolak entry dan catat log.

### D. Mode Exit & Eksekusi Trailing SL
1. **`trailing_pure` (default):** 100% posisi dilindungi `STOP_MARKET` (`workingType=MARK_PRICE`, `reduceOnly=True`) yang di-trail mengikuti CE ratcheting.
2. **`fixed_rr`:** `STOP_MARKET` statis di `initial_sl` + `TAKE_PROFIT_MARKET` (`reduceOnly=True`) di `entry ± (rr_ratio * sl_dist)` (default `2.0`).
3. **`hybrid`:** `TAKE_PROFIT_MARKET` parsial sebesar `partial_tp_pct` (default `0.5`) di `partial_tp_rr` (default `1.5`), sisa posisi memakai Trailing CE + opsi `move_sl_to_breakeven` setelah partial TP tercapai.
- **Update Trailing SL di Binance (Safe Replace):**
  - Hanya kirim update jika pergeseran SL ≥ `min_sl_step_pct` (default `0.0005` / `0.05%`) dan ≥ 1 `tick_size`.
  - Urutan wajib di Live/Testnet: **Create `STOP_MARKET` baru (`reduceOnly=True`) → konfirmasi sukses → Cancel `STOP_MARKET` lama**.

### E. Overlap Policy
Ketika sinyal `09:35 ET` baru muncul saat posisi pada pair tersebut masih `OPEN`:
- `ignore` *(default)*: abaikan sinyal baru, biarkan posisi lama berjalan.
- `close_reverse`: jika sinyal berlawanan arah, tutup posisi lama (`MARKET`) lalu buka posisi baru; jika searah, abaikan.
- `pyramid`: tambah posisi hingga batas `max_pyramid_entries` (default `2`) dan tetap patuh pada `max_total_risk_pct`.

## 5. Backtest Engine, Persistence, & Crash Recovery

- **Backtest Realism (`backtest/simulator.py`):**
  - Default fee: Taker `0.05%`, Maker `0.02%`; default slippage: `0.02%` per side.
  - **Funding Rate:** Tarik riwayat funding aktual 8-jam Binance (`/fapi/v1/fundingRate`) dan cache ke Parquet; fallback `0.01%` / 8 jam jika ada gap.
  - **Intra-Candle SL/TP Fill:** SL & TP dicek terhadap `High`/`Low` candle `5m`. Jika SL dan TP tersentuh dalam candle yang sama, **konservatif: SL dianggap kena duluan**.
  - **Output Metrik:** Net Profit USD/%, Total Trades, Winrate %, Profit Factor, Max Drawdown USD/%, Expectancy (**R-Multiple**), Avg Hold Hours, Total Fees & Funding Paid, Equity Curve, dan ekspor CSV.
- **SQLite Schema (Phase 2 — `data/bot.db`, WAL mode):**
  - `strategy_configs`, `positions`, `orders`, `trades`, `execution_logs`.
- **Startup Reconciliation & Kill Switch (Phase 2):**
  - Posisi manual di Binance yang tidak tercatat di SQLite **tidak disentuh** (status berubah ke `PAUSED / RECONCILE_REQUIRED` + alert).
  - Kill Switch membatalkan open order pair kelolaan bot, menutup posisi aktif bot via `MARKET` (`reduceOnly=True`), mengunci status ke `STOPPED`, dan mengirim alert.

## 6. Roadmap Pengembangan Bertahap

1. **Phase 1 — Core Strategy & Backtest Engine** *(Target saat ini)*
2. **Phase 2 — Persistence, Execution Adapters (`BinanceAdapter`, `PaperBroker`, `Reconciler`), & Notifier**
3. **Phase 3 — FastAPI Backend & React Local GUI (Lightweight Charts + Kill Switch)**
4. **Phase 4 — Hardening & Soak Testing (Testnet 24/7 & Parity Audit)**
