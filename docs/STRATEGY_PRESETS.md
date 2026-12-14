# Dokumentasi Settingan & Preset Strategi Terbaik (Backtest 2026)

Dokumen ini merangkum hasil riset dan pengujian kuantitatif pada data historis Binance Perpetual Futures periode **1 Januari 2026 – 14 Desember 2026** untuk pair `BTCUSDT`, `ETHUSDT`, dan `SOLUSDT` (timeframe `5m`, ~`99.982–99.985` candle OHLCV + `1.042` record funding rate per pair).

> [!NOTE]
> **Asumsi Simulator (`BacktestConfig`):**
> - Biaya eksekusi: Taker fee `0.05%`, Maker fee `0.02%`, Slippage `0.02%`, serta Funding Rate historis per 8 jam.
> - Jadwal sesi: `09:30–09:35 ET` (`America/New_York`, otomatis DST-aware Summer/Winter).
> - Default `StrategyConfig` di `backend/src/bot/core/models.py` telah diperbarui menggunakan preset universal (`ema_length = 50`, `ce_atr_period = 22`, `ce_atr_multiplier = 20.0`, `exit_mode = trailing_pure`).

---

## 1. Mengapa Setting Klasik (`EMA 12/13 + CE 3x–8x`) Tidak Cocok di 2026

Pengujian awal 21 skenario pada `BTCUSDT` dan 16 skenario pada `ETHUSDT`/`SOLUSDT` menunjukkan bahwa multiplier Chandelier Exit `3x–8x` di timeframe `5m` terlalu sempit terhadap volatilitas pembukaan sesi New York:
- Stop loss terlalu dekat memicu *stop-out* akibat noise (`avg hold` hanya ~`0.5–9` jam), memperbesar ukuran posisi untuk mengejar risiko `1%`, dan membuat biaya fee + slippage menggerus modal.
- **Hasil setting lama (`EMA 12 + CE(22, 8x) + Trailing Pure`, modal `$10,000`, risk `1%`):**
  - `BTCUSDT`: **-18.63%** (`PF 0.85`, `Max DD 32.44%`)
  - `ETHUSDT`: **-11.57%** (`PF 0.91`, `Max DD 34.79%`)
  - `SOLUSDT`: **-27.46%** (`PF 0.74`, `Max DD 37.97%`)

Dengan memperlebar **`ce_atr_multiplier` ke `16x–20x`** dan menghaluskan filter arah menjadi **`EMA 50` atau `EMA 100`**, posisi mendapat ruang napas tanpa memperbesar risiko per trade (ukuran posisi otomatis menyesuaikan jarak SL), biaya fee turun drastis, dan bot menangkap tren utama.

---

## 2. Preset Terbaik per Pair (Modal `$10,000`, Risk `1%`)

### A. `BTCUSDT` — Paling Stabil & DD Terkecil
- **Indikator:** `ema_length = 50`, `ce_atr_period = 22`, `ce_atr_multiplier = 20.0`, `ce_use_close = false`
- **Exit & Overlap:** `exit_mode = trailing_pure`, `overlap_policy = ignore`
- **Jadwal:** `trade_weekends = false` *(opsi `skip_us_holidays = true` tetap sangat solid)*
- **Hasil Backtest 2026:**
  - `skip_us_holidays = false` (`Isolated 5x`): **+22.33%** (`104 trades`, `WR 40.4%`, `PF 1.71`, `Max DD 6.02%`, `Exp +0.206 R`)
  - `skip_us_holidays = true` (`Cross 100x`): **+21.02%** (`101 trades`, `WR 38.6%`, `PF 1.68`, `Max DD 7.02%`, `Exp +0.201 R`)

### B. `ETHUSDT` — Return Tertinggi & PF Sangat Kuat
- **Opsi 1 (Return Tertinggi):** `ema_length = 50`, `ce_atr_period = 22`, `ce_atr_multiplier = 16.0`, `exit_mode = trailing_pure`
  - Hasil: **+27.25%** (`131 trades`, `WR 42.7%`, `PF 1.54`, `Max DD 8.93%`)
- **Opsi 2 (Profit Factor Tertinggi / Seragam BTC):** `ema_length = 50`, `ce_atr_period = 22`, `ce_atr_multiplier = 20.0`, `exit_mode = trailing_pure`
  - `skip_us_holidays = false` (`Isolated 5x`): **+22.83%** (`100 trades`, `WR 42.0%`, `PF 1.71`, `Max DD 9.71%`)
  - `skip_us_holidays = true` (`Cross 100x`): **+23.05%** (`97 trades`, `WR 43.3%`, `PF 1.81`, `Max DD 7.77%`)

### C. `SOLUSDT` — Butuh Filter Tren Lebih Halus
- **Opsi 1 (Terbaik di SOL):** `ema_length = 100`, `ce_atr_period = 22`, `ce_atr_multiplier = 20.0`, `exit_mode = trailing_pure`
  - Hasil: **+18.11%** (`94 trades`, `WR 41.5%`, `PF 1.55`, `Max DD 9.49%`)
- **Opsi 2 (CE Berbasis Close):** `ema_length = 50`, `ce_atr_period = 22`, `ce_atr_multiplier = 20.0`, `ce_use_close = true`, `exit_mode = trailing_pure`
  - Hasil: **+17.58%** (`89 trades`, `WR 38.2%`, `PF 1.54`, `Max DD 9.11%`)
- **Opsi 3 (Preset Universal `EMA 50 | CE 20x`):** **+8.12%** (`96 trades`, `WR 39.6%`, `PF 1.24`, `Max DD 8.24%`)

---

## 3. Preset Terbaik Khusus Modal Kecil (`$100`)

Pada modal `$100`, aturan **`min_qty`** dan **`min_notional`** exchange sangat menentukan apakah sinyal bisa dieksekusi atau ditolak.

### A. `ETHUSDT` Modal `$100` *(Paling Ramah untuk Modal Kecil, `min_notional = $20`)*

Menggunakan **`EMA 50`**, **`CE(22, 16x)`**, **`skip_us_holidays = true`**, **`trade_weekends = false`**, dan **`Exit Mode = Hybrid`** dengan **`Geser SL ke Breakeven = ON`** menghasilkan rasio Return/Drawdown tertinggi dibanding `Trailing Pure` saat modal di-*compound* pada risk `2%–10%`:

#### Preset 1 — Rekomendasi Utama (Seimbang & Winrate Tinggi)
- **Indikator:** `EMA Length = 50`, `CE ATR Period = 22`, **`CE Multiplier = 16`**
- **Exit Mode:** **`Hybrid`** | `Hybrid Partial RR = 1.0` | `Partial TP = 50%` | **`Geser SL ke Breakeven = ON`**
- **Performa Modal `$100` (2026):**
  - **Konservatif (`Risk 2%`, `Max Total Risk 3%`):** Modal akhir **`$149.56` (`+49.56%`)**, `WR 61.1%`, `PF 1.49`, **`Max DD 9.29%`** (`Net/DD = 5.33`)
  - **Moderat / Sweet Spot (`Risk 5%`, `Max Total Risk 10%`):** Modal akhir **`$250.43` (`+150.43%`)**, `WR 61.1%`, `PF 1.40`, **`Max DD 21.87%`** (`Net/DD = 6.88`)
  - **Agresif (`Risk 10%`, `Max Total Risk 20%`):** Modal akhir **`$459.05` (`+359.05%`)**, `WR 61.1%`, `PF 1.27`, **`Max DD 39.49%`** (`Net/DD = 9.09`)

#### Preset 2 — Drawdown Paling Tipis (`Hybrid 1.5R + 70% TP + BE ON`)
- **Indikator:** `EMA Length = 50`, `CE ATR Period = 22`, **`CE Multiplier = 16`**
- **Exit Mode:** **`Hybrid`** | `Hybrid Partial RR = 1.5` | `Partial TP = 70%` | **`Geser SL ke Breakeven = ON`**
- **Performa Modal `$100` (2026):**
  - **Konservatif (`Risk 2%`, `Max Total Risk 3%`):** Modal akhir **`$147.67` (`+47.67%`)**, `WR 56.1%`, `PF 1.48`, **`Max DD 8.90%`** (`Net/DD = 5.36`)
  - **Moderat (`Risk 5%`, `Max Total Risk 10%`):** Modal akhir **`$244.88` (`+144.88%`)**, `WR 56.1%`, `PF 1.41`, **`Max DD 20.99%`** (`Net/DD = 6.90`)
  - **Agresif (`Risk 10%`, `Max Total Risk 20%`):** Modal akhir **`$451.22` (`+351.22%`)**, `WR 56.1%`, `PF 1.30`, **`Max DD 38.24%`** (`Net/DD = 9.19`)

#### Preset 3 — Alternatif `Trailing Pure` (`ETHUSDT`, Modal `$100`)
- **`CE 16x` (`Trailing Pure`):**
  - `Risk 2% / Max 3%`: **`$156.43` (`+56.43%`)**, `WR 43.8%`, `PF 1.52`, `Max DD 14.62%`
  - `Risk 5% / Max 10%`: **`$254.93` (`+154.93%`)**, `WR 43.8%`, `PF 1.38`, `Max DD 31.04%`
- **`CE 20x` (`Trailing Pure`):**
  - `Risk 2% / Max 3%`: **`$149.21` (`+49.21%`)**, `WR 43.8%`, **`PF 1.79`**, `Max DD 14.26%`
  - `Risk 5% / Max 10%`: **`$230.44` (`+130.44%`)**, `WR 43.3%`, `PF 1.65`, `Max DD 29.91%`

### B. `BTCUSDT` Modal `$100` *(Perhatikan Batas `min_notional = $100`)*
- Pada `Risk 1%–2%`, hampir seluruh sinyal BTCUSDT tertolak oleh batas `min_qty = 0.001 BTC` / `min_notional = $100` (`3 trades`, `-4.32%`).
- **Sweet Spot `BTCUSDT` Modal `$100`:**
  - `EMA 50`, `CE(22, 20x)`, `trailing_pure`, **`risk_per_trade_pct = 0.05` (`5%`)**, **`max_total_risk_pct = 0.15` (`15%`)**
  - Hasil: **`$222.02` (`+122.02%`)**, `93 trades`, `WR 40.9%`, **`PF 1.73`**, `Max DD 20.73%`
- **Mode Agresif (`Risk 10%`, `Max Total Risk 30%`, `Cross 20x/100x`):**
  - Hasil: **`$318.08` (`+218.08%`)**, `104 trades`, `WR 40.4%`, `PF 1.45`, `Max DD 40.24%`

### C. `SOLUSDT` Modal `$100`
- Menggunakan `EMA 50`, `CE(22, 20x)`, `trailing_pure`:
  - `Risk 2% / Max 10%`: **`$115.15` (`+15.15%`)**, `96 trades`, `PF 1.22`, `Max DD 15.21%`
  - `Risk 5% / Max 15%`: **`$130.35` (`+30.35%`)**, `96 trades`, `PF 1.17`, `Max DD 32.56%`
  - *(Risk `10%` tidak disarankan di SOL karena drawdown naik ke `55.28%` dengan hasil akhir lebih rendah `$130.08`).*

---

## 4. Aturan Penting & Hal yang Harus Dihindari

1. **Jangan aktifkan `trade_weekends = true`:** Likuiditas akhir pekan merusak pola NY Open (di `ETHUSDT` profit turun dari `+22.83%` → `+1.41%`; di `SOLUSDT` berbalik rugi `+8.12%` → `-10.42%`).
2. **Pertahankan `overlap_policy = ignore`:** Opsi `close_reverse` memutus posisi pemenang terlalu cepat (`ETHUSDT` turun menjadi `-0.35%`; `SOLUSDT` menjadi `-14.22%`).
3. **Wajib sesuaikan `max_total_risk_pct`:** Jika menaikkan `risk_per_trade_pct` di atas default `3%` (misal ke `5%` atau `10%`), **`max_total_risk_pct` wajib diset lebih tinggi** (misal `10%` atau `20%`), jika tidak seluruh sinyal akan di-skip oleh risk guard.
4. **Catatan `Isolated` vs `Cross`:** Pada risk `2%–5%` dengan `CE 16x–20x`, leverage efektif umumnya tetap di bawah `5x` sehingga hasil simulasi `Isolated 5x` dan `Cross 100x` identik. Untuk keamanan akun live saat terjadi *flash crash* ekstrem, **`Isolated 5x–10x`** tetap lebih aman dibanding `Cross 100x` karena membatasi kerugian maksimal hanya pada margin posisi terkait.
5. **Uji Lanjutan:** Sebelum alokasi modal live penuh, disarankan menjalankan validasi *out-of-sample* pada data historis **2024–2025** dan *soak test* di **Binance Futures Testnet** minimal 48 jam.
