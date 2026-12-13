import { useState } from "react";
import { Download, FlaskConical } from "lucide-react";
import { api } from "../api";
import { TradingChart } from "../components/TradingChart";
import type { BacktestRunResponse, ExitMode } from "../types";

export function BacktestLabPage() {
  const [symbol, setSymbol] = useState("BTCUSDT");
  const [useSynthetic, setUseSynthetic] = useState(true);
  const [days, setDays] = useState(60);
  const [startDate, setStartDate] = useState("2025-01-01");
  const [endDate, setEndDate] = useState("2025-03-31");
  const [initialCapital, setInitialCapital] = useState(10000);
  const [takerFeePct, setTakerFeePct] = useState(0.0005);
  const [slippagePct, setSlippagePct] = useState(0.0002);
  const [exitMode, setExitMode] = useState<ExitMode>("trailing_pure");
  const [compareModes, setCompareModes] = useState(true);

  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [result, setResult] = useState<BacktestRunResponse | null>(null);

  const handleRun = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await api.runBacktest({
        symbol,
        use_synthetic: useSynthetic,
        days,
        start_date: startDate,
        end_date: endDate,
        initial_capital: initialCapital,
        taker_fee_pct: takerFeePct,
        slippage_pct: slippagePct,
        exit_mode: exitMode,
        compare_modes: compareModes,
      });
      setResult(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Backtest gagal dijalankan.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <form
        onSubmit={handleRun}
        className="rounded-xl border border-slate-800 bg-slate-900/70 p-5"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-base font-semibold text-white">Backtest Lab (Paritas Core 100%)</h2>
          <div className="flex items-center gap-3">
            <label className="flex items-center gap-2 text-xs text-slate-300">
              <input
                type="checkbox"
                checked={useSynthetic}
                onChange={(e) => setUseSynthetic(e.target.checked)}
                className="rounded border-slate-700 bg-slate-950"
              />
              Data Sintetis Offline
            </label>
            <label className="flex items-center gap-2 text-xs text-slate-300">
              <input
                type="checkbox"
                checked={compareModes}
                onChange={(e) => setCompareModes(e.target.checked)}
                className="rounded border-slate-700 bg-slate-950"
              />
              Bandingkan 3 Mode Exit
            </label>
          </div>
        </div>

        <div className="mt-4 grid grid-cols-2 gap-4 md:grid-cols-6">
          <div>
            <label className="block text-xs text-slate-400">Pair</label>
            <input
              type="text"
              value={symbol}
              onChange={(e) => setSymbol(e.target.value.toUpperCase())}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm font-mono text-white"
            />
          </div>

          {useSynthetic ? (
            <div>
              <label className="block text-xs text-slate-400">Durasi (Hari)</label>
              <input
                type="number"
                min={7}
                max={365}
                value={days}
                onChange={(e) => setDays(Number(e.target.value))}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums text-white"
              />
            </div>
          ) : (
            <>
              <div>
                <label className="block text-xs text-slate-400">Mulai (UTC)</label>
                <input
                  type="date"
                  value={startDate}
                  onChange={(e) => setStartDate(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-400">Akhir (UTC)</label>
                <input
                  type="date"
                  value={endDate}
                  onChange={(e) => setEndDate(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
                />
              </div>
            </>
          )}

          <div>
            <label className="block text-xs text-slate-400">Modal Awal ($)</label>
            <input
              type="number"
              value={initialCapital}
              onChange={(e) => setInitialCapital(Number(e.target.value))}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums text-white"
            />
          </div>

          <div>
            <label className="block text-xs text-slate-400">Taker Fee</label>
            <input
              type="number"
              step="0.0001"
              value={takerFeePct}
              onChange={(e) => setTakerFeePct(Number(e.target.value))}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums text-white"
            />
          </div>

          <div>
            <label className="block text-xs text-slate-400">Slippage</label>
            <input
              type="number"
              step="0.0001"
              value={slippagePct}
              onChange={(e) => setSlippagePct(Number(e.target.value))}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums text-white"
            />
          </div>

          <div>
            <label className="block text-xs text-slate-400">Mode Utama</label>
            <select
              value={exitMode}
              onChange={(e) => setExitMode(e.target.value as ExitMode)}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
            >
              <option value="trailing_pure">Trailing Pure</option>
              <option value="fixed_rr">Fixed RR</option>
              <option value="hybrid">Hybrid</option>
            </select>
          </div>
        </div>

        <div className="mt-4 flex items-center justify-between">
          <span className="text-xs text-slate-400">
            Menggunakan parameter indikator &amp; risiko aktif dari halaman Konfigurasi.
          </span>
          <button
            type="submit"
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-lg bg-sky-600 px-4 py-2 text-sm font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
          >
            <FlaskConical className="h-4 w-4" />
            {loading ? "Mensimulasikan..." : "Jalankan Backtest"}
          </button>
        </div>
      </form>

      {errorMsg && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-200">
          {errorMsg}
        </div>
      )}

      {result && (
        <>
          {/* Kartu Metrik Utama */}
          <div className="grid grid-cols-2 gap-4 md:grid-cols-6">
            <MetricCard
              label="Net Profit"
              value={`${result.metrics.net_profit_pct >= 0 ? "+" : ""}${result.metrics.net_profit_pct}%`}
              sub={`$${result.metrics.net_profit_usd.toFixed(2)}`}
              positive={result.metrics.net_profit_pct >= 0}
            />
            <MetricCard
              label="Total Trades"
              value={String(result.metrics.total_trades)}
              sub={`Winrate ${result.metrics.winrate_pct}%`}
            />
            <MetricCard
              label="Profit Factor"
              value={String(result.metrics.profit_factor)}
              sub={`${result.metrics.win_count}W / ${result.metrics.loss_count}L`}
            />
            <MetricCard
              label="Max Drawdown"
              value={`${result.metrics.max_drawdown_pct}%`}
              sub={`-$${result.metrics.max_drawdown_usd.toFixed(2)}`}
              positive={false}
            />
            <MetricCard
              label="Expectancy (R)"
              value={`${result.metrics.expectancy_r.toFixed(3)} R`}
              sub={`Avg Hold ${result.metrics.avg_hold_hours}h`}
              positive={result.metrics.expectancy_r >= 0}
            />
            <MetricCard
              label="Fees + Funding"
              value={`$${(result.metrics.total_fees_usd + result.metrics.total_funding_usd).toFixed(2)}`}
              sub={`Fund $${result.metrics.total_funding_usd.toFixed(2)}`}
            />
          </div>

          {/* Tabel Perbandingan 3 Mode */}
          {result.comparison.length > 1 && (
            <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <h3 className="mb-3 text-sm font-semibold text-white">Perbandingan Mode Exit</h3>
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-800 text-slate-400">
                  <tr>
                    <th className="py-2">Mode</th>
                    <th className="py-2 text-right">Trades</th>
                    <th className="py-2 text-right">Winrate</th>
                    <th className="py-2 text-right">Net %</th>
                    <th className="py-2 text-right">Profit Factor</th>
                    <th className="py-2 text-right">Max DD %</th>
                    <th className="py-2 text-right">Expectancy (R)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70 font-mono tabular-nums">
                  {result.comparison.map((row) => (
                    <tr key={row.mode} className="hover:bg-slate-800/30">
                      <td className="py-2 font-semibold text-sky-300">{row.mode}</td>
                      <td className="py-2 text-right">{row.total_trades}</td>
                      <td className="py-2 text-right">{row.winrate_pct}%</td>
                      <td
                        className={`py-2 text-right ${
                          row.net_profit_pct >= 0 ? "text-emerald-400" : "text-rose-400"
                        }`}
                      >
                        {row.net_profit_pct}%
                      </td>
                      <td className="py-2 text-right">{row.profit_factor}</td>
                      <td className="py-2 text-right text-amber-300">{row.max_drawdown_pct}%</td>
                      <td className="py-2 text-right">{row.expectancy_r.toFixed(3)}R</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {/* Chart Hasil Backtest */}
          <div className="space-y-2">
            <h3 className="text-sm font-semibold text-white">
              Visualisasi Candle, EMA, Chandelier Exit &amp; Entry/Exit Markers ({result.primary_mode})
            </h3>
            <TradingChart
              candles={result.chart_data.candles}
              markers={result.chart_data.markers}
              height={430}
            />
          </div>

          {/* Tabel Riwayat Trade Backtest */}
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-sm font-semibold text-white">
                Riwayat Trade ({result.trades.length})
              </h3>
              <a
                href="/api/backtest/export.csv"
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
              >
                <Download className="h-3.5 w-3.5" />
                Export CSV
              </a>
            </div>
            <div className="max-h-72 overflow-auto">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 bg-slate-900 text-slate-400">
                  <tr>
                    <th className="py-2">ID</th>
                    <th className="py-2">Side</th>
                    <th className="py-2 text-right">Qty</th>
                    <th className="py-2 text-right">Entry</th>
                    <th className="py-2 text-right">Exit</th>
                    <th className="py-2">Alasan</th>
                    <th className="py-2 text-right">Net PnL</th>
                    <th className="py-2 text-right">R</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
                  {result.trades.map((t, i) => (
                    <tr key={`${t.position_id}-${i}`} className="hover:bg-slate-800/30">
                      <td className="py-1.5 text-slate-300">{t.position_id}</td>
                      <td
                        className={`py-1.5 font-semibold ${
                          t.side === "LONG" ? "text-emerald-400" : "text-rose-400"
                        }`}
                      >
                        {t.side}
                      </td>
                      <td className="py-1.5 text-right">{t.qty}</td>
                      <td className="py-1.5 text-right">{t.entry_price.toFixed(2)}</td>
                      <td className="py-1.5 text-right">{t.exit_price.toFixed(2)}</td>
                      <td className="py-1.5 text-slate-300">{t.exit_reason}</td>
                      <td
                        className={`py-1.5 text-right ${
                          t.net_pnl >= 0 ? "text-emerald-400" : "text-rose-400"
                        }`}
                      >
                        ${t.net_pnl.toFixed(2)}
                      </td>
                      <td className="py-1.5 text-right">{t.r_multiple.toFixed(2)}R</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

function MetricCard({
  label,
  value,
  sub,
  positive,
}: {
  label: string;
  value: string;
  sub: string;
  positive?: boolean;
}) {
  const color =
    positive === undefined
      ? "text-white"
      : positive
        ? "text-emerald-400"
        : "text-rose-400";
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
      <div className="text-xs text-slate-400">{label}</div>
      <div className={`mt-1 text-xl font-bold tabular-nums ${color}`}>{value}</div>
      <div className="mt-1 text-xs text-slate-400">{sub}</div>
    </div>
  );
}
