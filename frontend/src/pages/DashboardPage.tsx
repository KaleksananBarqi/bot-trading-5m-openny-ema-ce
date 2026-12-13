import { useEffect, useState } from "react";
import { Play, Square } from "lucide-react";
import { api } from "../api";
import { TradingChart } from "../components/TradingChart";
import type { ChartCandlePoint, ExecutionMode, StatusSnapshot } from "../types";

interface DashboardPageProps {
  snapshot: StatusSnapshot | null;
  onRefresh: () => void;
}

export function DashboardPage({ snapshot, onRefresh }: DashboardPageProps) {
  const [selectedMode, setSelectedMode] = useState<ExecutionMode>("paper");
  const [paperEquity, setPaperEquity] = useState<number>(10000);
  const [selectedSymbol, setSelectedSymbol] = useState<string>("BTCUSDT");
  const [chartCandles, setChartCandles] = useState<ChartCandlePoint[]>([]);
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const symbols = snapshot?.config.symbols ?? ["BTCUSDT"];

  useEffect(() => {
    if (!symbols.includes(selectedSymbol) && symbols.length > 0) {
      setSelectedSymbol(symbols[0]);
    }
  }, [symbols, selectedSymbol]);

  useEffect(() => {
    let active = true;
    const loadChart = async () => {
      try {
        const data = await api.getLiveChart(selectedSymbol);
        if (active) setChartCandles(data);
      } catch {
        // Biarkan kosong jika belum ada data live
      }
    };
    loadChart();
    const id = window.setInterval(loadChart, 5000);
    return () => {
      active = false;
      window.clearInterval(id);
    };
  }, [selectedSymbol, snapshot?.recent_logs.length]);

  const isRunning = snapshot?.status === "RUNNING";
  const activePos = snapshot?.open_positions.find((p) => p.symbol === selectedSymbol) ?? null;

  const handleStart = async () => {
    setBusy(true);
    setErrorMsg(null);
    try {
      await api.startBot(selectedMode, paperEquity);
      onRefresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Gagal menyalakan bot.");
    } finally {
      setBusy(false);
    }
  };

  const handleStop = async () => {
    setBusy(true);
    setErrorMsg(null);
    try {
      await api.stopBot();
      onRefresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Gagal menghentikan bot.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      {snapshot && snapshot.reconcile_warning.length > 0 && (
        <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 text-sm text-amber-200">
          <strong>Perhatian Rekonsiliasi:</strong> Ditemukan posisi manual di Binance pada{" "}
          <span className="font-mono">{snapshot.reconcile_warning.join(", ")}</span> yang tidak
          tercatat di SQLite. Bot dijeda agar posisi manual tidak tersentuh.
        </div>
      )}

      {errorMsg && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-200">
          {errorMsg}
        </div>
      )}

      {/* Kontrol Start/Stop & Ringkasan */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs uppercase tracking-wider text-slate-400">Ekuitas Akun</div>
          <div className="mt-1 text-2xl font-bold tabular-nums text-white">
            ${(snapshot?.equity_usdt ?? 0).toLocaleString("en-US", { minimumFractionDigits: 2 })}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            Mode aktif: <span className="font-mono text-slate-200">{snapshot?.mode ?? "idle"}</span>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs uppercase tracking-wider text-slate-400">Posisi Aktif</div>
          <div className="mt-1 text-2xl font-bold tabular-nums text-white">
            {snapshot?.open_positions.length ?? 0} / {snapshot?.config.max_concurrent_positions ?? 3}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            Exit: <span className="font-mono text-sky-300">{snapshot?.config.exit_mode}</span>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 lg:col-span-2">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div className="flex flex-wrap items-center gap-3">
              <div>
                <label className="block text-xs text-slate-400">Mode Eksekusi</label>
                <select
                  disabled={isRunning}
                  value={selectedMode}
                  onChange={(e) => setSelectedMode(e.target.value as ExecutionMode)}
                  className="mt-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white disabled:opacity-50"
                >
                  <option value="paper">Paper (Live Feed)</option>
                  <option value="testnet">Binance Testnet</option>
                  <option value="live">Binance Live</option>
                </select>
              </div>
              {selectedMode === "paper" && (
                <div>
                  <label className="block text-xs text-slate-400">Modal Paper (USDT)</label>
                  <input
                    type="number"
                    disabled={isRunning}
                    value={paperEquity}
                    onChange={(e) => setPaperEquity(Number(e.target.value))}
                    className="mt-1 w-32 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums text-white disabled:opacity-50"
                  />
                </div>
              )}
            </div>

            {isRunning ? (
              <button
                type="button"
                disabled={busy}
                onClick={handleStop}
                className="inline-flex items-center gap-2 rounded-lg border border-amber-500/40 bg-amber-500/20 px-4 py-2 text-sm font-semibold text-amber-200 hover:bg-amber-500/30"
              >
                <Square className="h-4 w-4" />
                Stop Normal
              </button>
            ) : (
              <button
                type="button"
                disabled={busy}
                onClick={handleStart}
                className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
              >
                <Play className="h-4 w-4" />
                {busy ? "Memulai..." : "Start Bot"}
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Chart Live + Posisi Aktif */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="space-y-3 lg:col-span-2">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <h2 className="text-base font-semibold text-white">Chart 5m Live (EMA &amp; Chandelier)</h2>
              <select
                value={selectedSymbol}
                onChange={(e) => setSelectedSymbol(e.target.value)}
                className="rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs font-mono text-white"
              >
                {symbols.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex items-center gap-3 text-xs text-slate-400">
              <span className="inline-flex items-center gap-1">
                <span className="h-2 w-2 rounded-full bg-sky-400" /> EMA {snapshot?.config.ema_length}
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="h-2 w-2 rounded-full bg-emerald-500" /> CE Long
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="h-2 w-2 rounded-full bg-amber-500" /> CE Short
              </span>
            </div>
          </div>
          <TradingChart
            candles={chartCandles}
            activeStopLoss={activePos?.current_sl ?? null}
            height={410}
          />
        </div>

        {/* Panel Posisi Terbuka & Log Eksekusi */}
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <h3 className="text-sm font-semibold text-white">Detail Posisi Aktif</h3>
            {snapshot && snapshot.open_positions.length > 0 ? (
              <div className="mt-3 space-y-3">
                {snapshot.open_positions.map((pos) => (
                  <div
                    key={pos.position_id}
                    className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 text-xs"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-mono text-sm font-bold text-white">{pos.symbol}</span>
                      <span
                        className={`rounded px-2 py-0.5 font-semibold ${
                          pos.side === "LONG"
                            ? "bg-emerald-500/20 text-emerald-300"
                            : "bg-rose-500/20 text-rose-300"
                        }`}
                      >
                        {pos.side}
                      </span>
                    </div>
                    <div className="mt-2 grid grid-cols-2 gap-y-1 text-slate-400">
                      <span>Qty:</span>
                      <span className="text-right font-mono tabular-nums text-slate-200">{pos.qty}</span>
                      <span>Entry:</span>
                      <span className="text-right font-mono tabular-nums text-slate-200">
                        {pos.entry_price.toFixed(2)}
                      </span>
                      <span>Initial SL:</span>
                      <span className="text-right font-mono tabular-nums text-slate-300">
                        {pos.initial_sl.toFixed(2)}
                      </span>
                      <span>Trailing SL:</span>
                      <span className="text-right font-mono tabular-nums font-semibold text-rose-300">
                        {pos.current_sl.toFixed(2)}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="mt-3 text-xs text-slate-500">Tidak ada posisi terbuka saat ini.</p>
            )}
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <h3 className="text-sm font-semibold text-white">Log Eksekusi Terbaru</h3>
            <div className="mt-3 max-h-64 space-y-2 overflow-y-auto pr-1 text-xs">
              {snapshot && snapshot.recent_logs.length > 0 ? (
                snapshot.recent_logs.slice(0, 20).map((log, idx) => (
                  <div
                    key={log.id ?? idx}
                    className="rounded border border-slate-800/80 bg-slate-950/70 p-2"
                  >
                    <div className="flex items-center justify-between text-[11px] text-slate-400">
                      <span className="font-mono font-semibold text-sky-300">{log.event_type}</span>
                      <span>{new Date(log.created_at_ms).toLocaleTimeString()}</span>
                    </div>
                    <div className="mt-1 text-slate-300">{log.message}</div>
                  </div>
                ))
              ) : (
                <p className="text-slate-500">Belum ada log eksekusi.</p>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
