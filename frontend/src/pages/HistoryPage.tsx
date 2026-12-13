import { useEffect, useState } from "react";
import { Download, RefreshCw } from "lucide-react";
import { api } from "../api";
import type { ExecutionLogEntry } from "../types";

export function HistoryPage() {
  const [trades, setTrades] = useState<any[]>([]);
  const [logs, setLogs] = useState<ExecutionLogEntry[]>([]);

  const load = async () => {
    try {
      const [t, l] = await Promise.all([api.getTrades(), api.getLogs()]);
      setTrades(t);
      setLogs(l);
    } catch {
      // Abaikan sementara jika backend sedang restart
    }
  };

  useEffect(() => {
    load();
  }, []);

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-base font-semibold text-white">
            Riwayat Trade Paper / Testnet / Live ({trades.length})
          </h2>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={load}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Refresh
            </button>
            <a
              href="/api/trades/export.csv"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
            >
              <Download className="h-3.5 w-3.5" />
              Export CSV
            </a>
          </div>
        </div>

        <div className="max-h-80 overflow-auto">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 bg-slate-900 text-slate-400">
              <tr>
                <th className="py-2">Mode</th>
                <th className="py-2">Pair</th>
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
              {trades.length === 0 ? (
                <tr>
                  <td colSpan={9} className="py-6 text-center font-sans text-slate-500">
                    Belum ada riwayat trade tersimpan di SQLite.
                  </td>
                </tr>
              ) : (
                trades.map((t, i) => (
                  <tr key={`${t.position_id}-${i}`} className="hover:bg-slate-800/30">
                    <td className="py-1.5 text-slate-400">{t.mode}</td>
                    <td className="py-1.5 font-semibold text-white">{t.symbol}</td>
                    <td
                      className={`py-1.5 ${
                        t.side === "LONG" ? "text-emerald-400" : "text-rose-400"
                      }`}
                    >
                      {t.side}
                    </td>
                    <td className="py-1.5 text-right">{t.qty}</td>
                    <td className="py-1.5 text-right">{Number(t.entry_price).toFixed(2)}</td>
                    <td className="py-1.5 text-right">{Number(t.exit_price).toFixed(2)}</td>
                    <td className="py-1.5 text-slate-300">{t.exit_reason}</td>
                    <td
                      className={`py-1.5 text-right ${
                        t.net_pnl >= 0 ? "text-emerald-400" : "text-rose-400"
                      }`}
                    >
                      ${Number(t.net_pnl).toFixed(2)}
                    </td>
                    <td className="py-1.5 text-right">{Number(t.r_multiple).toFixed(2)}R</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <h3 className="mb-3 text-sm font-semibold text-white">Audit Log Sistem ({logs.length})</h3>
        <div className="max-h-72 space-y-2 overflow-y-auto text-xs">
          {logs.map((log, i) => (
            <div
              key={log.id ?? i}
              className="flex items-start justify-between gap-4 rounded border border-slate-800/70 bg-slate-950/70 px-3 py-2"
            >
              <div>
                <span className="mr-2 font-mono font-semibold text-sky-300">{log.event_type}</span>
                {log.symbol && (
                  <span className="mr-2 rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[11px] text-slate-300">
                    {log.symbol}
                  </span>
                )}
                <span className="text-slate-300">{log.message}</span>
              </div>
              <span className="shrink-0 text-[11px] text-slate-500">
                {new Date(log.created_at_ms).toLocaleString()}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
