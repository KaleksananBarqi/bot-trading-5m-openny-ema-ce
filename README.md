# NY Open 5m EMA + Chandelier Exit Trading Bot

Bot trading kripto otomatis untuk **Binance Perpetual Futures** dengan GUI lokal (React + TradingView Lightweight Charts) yang mengeksekusi strategi **NY Open Momentum + Wide Trailing Stop**.

---

## 1. Ringkasan Strategi Inti

- **Market & Timeframe:** Binance Perpetual Futures (default `BTCUSDT`, mendukung multi-pair), timeframe `5m`.
- **Jadwal DST-Aware:** Menggunakan IANA timezone `America/New_York`. Memantau candle `5m` pertama saat New York Open (`09:30–09:35 ET`) dan mengevaluasi sinyal tepat saat candle **close** (`09:35 ET`). Mendukung filter akhir pekan dan hari libur penuh NYSE.
- **Indikator (Configurable via GUI):**
  - `EMA 12` (close)
  - `Chandelier Exit (CE)`: ATR periode `22` (Wilder's RMA) dengan multiplier `8.0x` (`Highest(High)`/`Lowest(Low)` atau `Close`).
- **Aturan Entry (`09:35 ET`):**
  - `Close > EMA` → **LONG** (`MARKET`)
  - `Close < EMA` → **SHORT** (`MARKET`)
- **Mode Exit (3 Pilihan untuk Perbandingan Backtest & Live):**
  - `trailing_pure` *(default)*: Initial SL & Trailing SL berbasis Chandelier Exit (ratcheting searah profit, order `STOP_MARKET` `MARK_PRICE` di server Binance dengan pola *create-new-then-cancel-old*).
  - `fixed_rr`: Initial SL statis + `TAKE_PROFIT_MARKET` pada rasio Risk:Reward tertentu (default `1:2`).
  - `hybrid`: Partial TP (default `50%` pada `1.5R`) + Trailing CE untuk sisa posisi (dengan opsi geser SL ke breakeven).
- **Manajemen Risiko & Guard:**
  - **Dynamic Position Sizing:** Risiko tetap `1%` ekuitas berdasarkan jarak `|Entry - Initial SL|`.
  - **Margin & Leverage Cap:** Mendukung `isolated` maupun `cross` margin, batas `max_leverage` (default `5x`), dan **Liquidation Guard** (otomatis mengecilkan ukuran atau menolak entry jika estimasi harga likuidasi lebih dekat dari SL).
  - **Overlap Policy:** `ignore` *(default)*, `close_reverse`, atau `pyramid`.

---

## 2. Arsitektur & Struktur Folder

Paket `backend/src/bot/core/` dijaga **100% murni & deterministik** (tanpa I/O, network, atau database) sehingga logika strategi yang diuji di Backtest **identik 100%** dengan Paper, Testnet, dan Live Trading.

```text
bot-trading-5m-openny-ema-ce/
├── backend/
│   ├── pyproject.toml
│   ├── src/bot/
│   │   ├── core/            # Pure strategy: clock, indicators, risk, models, strategy
│   │   ├── backtest/        # Parquet loader (OHLCV + Funding), simulator, metrics, CLI
│   │   ├── persistence/     # SQLite (WAL mode) & repositories
│   │   ├── execution/       # PaperBroker, BinanceExecutionAdapter (ccxt.pro), Reconciler
│   │   ├── notifications/   # Telegram Bot & Discord Webhook (async)
│   │   ├── engine/          # TradingEngineRunner, Emergency Kill Switch, CLI
│   │   └── api/             # FastAPI REST + WebSocket (bind 127.0.0.1:8000)
│   └── tests/               # Unit, API, Parity, & Hardening tests
├── frontend/                # React + Vite + TypeScript + TradingView Lightweight Charts
├── scripts/dev.sh           # Jalankan backend + frontend sekaligus
├── docs/RFC.md              # Technical Plan & Spesifikasi Kuantitatif
└── .env.example             # Template kredensial & proxy
```

---

## 3. Instalasi

### Prasyarat
- Python `3.12` + [`uv`](https://docs.astral.sh/uv/)
- Node.js `v20+` + `pnpm`

### Setup Backend & Frontend
```bash
# 1. Backend
cd backend
uv sync --extra dev

# 2. Frontend
cd ../frontend
pnpm install --allow-build esbuild
pnpm build
```

---

## 4. Konfigurasi `.env`

Salin `.env.example` menjadi `.env` di root repository:

```bash
cp .env.example .env
```

Isi sesuai kebutuhan:
- **API Key Binance:** Buat API Key dengan izin **Enable Futures / Trade-Only saja** — **JANGAN aktifkan Enable Withdrawals**. Gunakan whitelist IP jika memungkinkan.
  - Uji coba aman terlebih dahulu memakai `BINANCE_TESTNET_API_KEY` & `BINANCE_TESTNET_API_SECRET`.
- **Proxy (Opsional):** Jika koneksi ke API Binance Futures diblokir ISP lokal, isi `HTTP_PROXY` / `HTTPS_PROXY` (mendukung HTTP dan `socks5://`).
- **Notifikasi (Opsional):** Isi `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` dan/atau `DISCORD_WEBHOOK_URL` untuk alert Entry, Trailing SL, Exit, dan Error/Kill Switch.

---

## 5. Cara Menjalankan

### A. GUI Lokal (1-Server Terpadu — Direkomendasikan)
Setelah `pnpm build` selesai, seluruh GUI disajikan langsung oleh FastAPI di `127.0.0.1`:
```bash
cd backend
uv run bot-api
```
Buka di browser: `http://127.0.0.1:8000`

### B. GUI Lokal Mode Development (Hot-Reload)
```bash
./scripts/dev.sh
```
Buka di browser: `http://127.0.0.1:5173`

### C. CLI Backtest
```bash
cd backend
# Simulasi cepat offline (data sintetis 90 hari, bandingkan 3 mode exit)
uv run bot-backtest --synthetic --compare-modes

# Tarik data historis asli Binance Futures + Funding Rate (otomatis cache Parquet)
uv run bot-backtest --symbol BTCUSDT --start 2025-01-01 --end 2025-03-31 --compare-modes
```

### D. CLI Trading Engine (Headless)
```bash
cd backend
uv run bot-run --mode paper --symbols BTCUSDT
# Mode testnet:
uv run bot-run --mode testnet --symbols BTCUSDT --margin-mode isolated --max-leverage 5
```

---

## 6. Prosedur Keamanan & Checklist Sebelum Live Trading

1. **Verifikasi Otomatis:** Pastikan `cd backend && uv run pytest -v` seluruhnya hijau sebelum menjalankan sesi baru.
2. **Paper Trading:** Jalankan mode `paper` memakai live price feed Binance untuk memantau sinyal `09:35 ET` dan perilaku chart/log.
3. **Soak Test di Binance Futures Testnet:** Jalankan mode `testnet` minimal 48 jam untuk memverifikasi transisi hari, order `STOP_MARKET` (`MARK_PRICE`), update trailing SL, dan simulasi **Emergency Kill Switch** dari header GUI.
4. **Crash Recovery:** Saat bot restart dengan posisi terbuka di Binance, `StartupReconciler` otomatis menyinkronkan SQLite & memastikan order SL aktif. Jika ditemukan posisi manual yang tidak tercatat di SQLite, bot otomatis masuk status `PAUSED_RECONCILE` tanpa menyentuh posisi manual tersebut.
5. **Live Trading dengan Modal Terbatas:** Saat beralih ke `live`, mulai dengan alokasi modal kecil dan `risk_per_trade_pct = 0.01` (`1%`).
