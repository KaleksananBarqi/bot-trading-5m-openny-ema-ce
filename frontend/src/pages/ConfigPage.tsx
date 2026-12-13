import { useEffect, useState } from "react";
import { Save } from "lucide-react";
import { api } from "../api";
import type { ExitMode, MarginMode, OverlapPolicy, StrategyConfig } from "../types";

interface ConfigPageProps {
  initialConfig: StrategyConfig | null;
  onSaved: () => void;
}

export function ConfigPage({ initialConfig, onSaved }: ConfigPageProps) {
  const [cfg, setCfg] = useState<StrategyConfig | null>(initialConfig);
  const [symbolsText, setSymbolsText] = useState(
    initialConfig ? initialConfig.symbols.join(", ") : "BTCUSDT"
  );
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  useEffect(() => {
    if (initialConfig) {
      setCfg(initialConfig);
      setSymbolsText(initialConfig.symbols.join(", "));
    }
  }, [initialConfig]);

  if (!cfg) {
    return <div className="text-sm text-slate-400">Memuat konfigurasi...</div>;
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setFeedback(null);
    try {
      const parsedSymbols = symbolsText
        .split(",")
        .map((s) => s.trim().toUpperCase())
        .filter(Boolean);
      const payload: StrategyConfig = {
        ...cfg,
        symbols: parsedSymbols.length > 0 ? parsedSymbols : ["BTCUSDT"],
      };
      const res = await api.updateConfig(payload);
      setFeedback(res.message);
      onSaved();
    } catch (err) {
      setFeedback(err instanceof Error ? err.message : "Gagal menyimpan konfigurasi.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      {feedback && (
        <div className="rounded-xl border border-sky-500/40 bg-sky-500/10 p-3 text-sm text-sky-200">
          {feedback}
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Market & Jadwal NY Open */}
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
          <h3 className="text-sm font-semibold text-white">Market &amp; Jadwal NY Open (DST-Aware)</h3>
          <div>
            <label className="block text-xs text-slate-400">Pair Futures (pisahkan koma)</label>
            <input
              type="text"
              value={symbolsText}
              onChange={(e) => setSymbolsText(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm font-mono text-white"
            />
          </div>
          <div className="grid grid-cols-3 gap-3">
            <div className="col-span-1">
              <label className="block text-xs text-slate-400">Jam Sesi</label>
              <input
                type="number"
                min={0}
                max={23}
                value={cfg.session_hour}
                onChange={(e) => setCfg({ ...cfg, session_hour: Number(e.target.value) })}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums text-white"
              />
            </div>
            <div className="col-span-1">
              <label className="block text-xs text-slate-400">Menit Sesi</label>
              <input
                type="number"
                min={0}
                max={59}
                value={cfg.session_minute}
                onChange={(e) => setCfg({ ...cfg, session_minute: Number(e.target.value) })}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums text-white"
              />
            </div>
            <div className="col-span-1">
              <label className="block text-xs text-slate-400">Timezone</label>
              <input
                type="text"
                value={cfg.timezone}
                onChange={(e) => setCfg({ ...cfg, timezone: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm font-mono text-white"
              />
            </div>
          </div>
          <div className="flex flex-wrap gap-6 pt-1 text-xs text-slate-300">
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={cfg.trade_weekends}
                onChange={(e) => setCfg({ ...cfg, trade_weekends: e.target.checked })}
              />
              Aktif saat Akhir Pekan (Sabtu/Minggu)
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={cfg.skip_us_holidays}
                onChange={(e) => setCfg({ ...cfg, skip_us_holidays: e.target.checked })}
              />
              Skip Hari Libur Bursa NYSE
            </label>
          </div>
        </section>

        {/* Indikator EMA & Chandelier Exit */}
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
          <h3 className="text-sm font-semibold text-white">Indikator EMA &amp; Chandelier Exit</h3>
          <div className="grid grid-cols-3 gap-3">
            <div>
              <label className="block text-xs text-slate-400">EMA Length</label>
              <input
                type="number"
                min={2}
                value={cfg.ema_length}
                onChange={(e) => setCfg({ ...cfg, ema_length: Number(e.target.value) })}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400">CE ATR Period</label>
              <input
                type="number"
                min={2}
                value={cfg.ce_atr_period}
                onChange={(e) => setCfg({ ...cfg, ce_atr_period: Number(e.target.value) })}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400">CE Multiplier</label>
              <input
                type="number"
                step="0.1"
                min={0.5}
                value={cfg.ce_atr_multiplier}
                onChange={(e) => setCfg({ ...cfg, ce_atr_multiplier: Number(e.target.value) })}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums text-white"
              />
            </div>
          </div>
          <label className="flex items-center gap-2 pt-1 text-xs text-slate-300">
            <input
              type="checkbox"
              checked={cfg.ce_use_close}
              onChange={(e) => setCfg({ ...cfg, ce_use_close: e.target.checked })}
            />
            Gunakan Highest/Lowest Close (default: High/Low)
          </label>
        </section>

        {/* Risk Management & Margin */}
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
          <h3 className="text-sm font-semibold text-white">Manajemen Risiko &amp; Leverage</h3>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3">
            <div>
              <label className="block text-xs text-slate-400">Risk / Trade (%)</label>
              <input
                type="number"
                step="0.1"
                value={Number((cfg.risk_per_trade_pct * 100).toFixed(2))}
                onChange={(e) =>
                  setCfg({ ...cfg, risk_per_trade_pct: Number(e.target.value) / 100 })
                }
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400">Max Total Risk (%)</label>
              <input
                type="number"
                step="0.1"
                value={Number((cfg.max_total_risk_pct * 100).toFixed(2))}
                onChange={(e) =>
                  setCfg({ ...cfg, max_total_risk_pct: Number(e.target.value) / 100 })
                }
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400">Max Posisi Aktif</label>
              <input
                type="number"
                min={1}
                value={cfg.max_concurrent_positions}
                onChange={(e) =>
                  setCfg({ ...cfg, max_concurrent_positions: Number(e.target.value) })
                }
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400">Margin Mode</label>
              <select
                value={cfg.margin_mode}
                onChange={(e) => setCfg({ ...cfg, margin_mode: e.target.value as MarginMode })}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
              >
                <option value="isolated">Isolated</option>
                <option value="cross">Cross</option>
              </select>
            </div>
            <div>
              <label className="block text-xs text-slate-400">Max Leverage Cap</label>
              <input
                type="number"
                min={1}
                max={125}
                value={cfg.max_leverage}
                onChange={(e) => setCfg({ ...cfg, max_leverage: Number(e.target.value) })}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400">Liq Safety Buffer (%)</label>
              <input
                type="number"
                step="0.1"
                value={Number((cfg.liq_safety_buffer_pct * 100).toFixed(2))}
                onChange={(e) =>
                  setCfg({ ...cfg, liq_safety_buffer_pct: Number(e.target.value) / 100 })
                }
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums text-white"
              />
            </div>
          </div>
        </section>

        {/* Mode Exit & Overlap */}
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
          <h3 className="text-sm font-semibold text-white">Exit Mode &amp; Aturan Overlap</h3>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3">
            <div>
              <label className="block text-xs text-slate-400">Exit Mode</label>
              <select
                value={cfg.exit_mode}
                onChange={(e) => setCfg({ ...cfg, exit_mode: e.target.value as ExitMode })}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
              >
                <option value="trailing_pure">Trailing Pure</option>
                <option value="fixed_rr">Fixed RR</option>
                <option value="hybrid">Hybrid</option>
              </select>
            </div>
            <div>
              <label className="block text-xs text-slate-400">Fixed RR Ratio</label>
              <input
                type="number"
                step="0.1"
                value={cfg.fixed_rr_ratio}
                onChange={(e) => setCfg({ ...cfg, fixed_rr_ratio: Number(e.target.value) })}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400">Min SL Step (%)</label>
              <input
                type="number"
                step="0.01"
                value={Number((cfg.min_sl_step_pct * 100).toFixed(3))}
                onChange={(e) => setCfg({ ...cfg, min_sl_step_pct: Number(e.target.value) / 100 })}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400">Hybrid Partial RR</label>
              <input
                type="number"
                step="0.1"
                value={cfg.partial_tp_rr}
                onChange={(e) => setCfg({ ...cfg, partial_tp_rr: Number(e.target.value) })}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400">Partial TP (%)</label>
              <input
                type="number"
                step="5"
                value={Number((cfg.partial_tp_pct * 100).toFixed(1))}
                onChange={(e) => setCfg({ ...cfg, partial_tp_pct: Number(e.target.value) / 100 })}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm tabular-nums text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400">Overlap Policy</label>
              <select
                value={cfg.overlap_policy}
                onChange={(e) =>
                  setCfg({ ...cfg, overlap_policy: e.target.value as OverlapPolicy })
                }
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
              >
                <option value="ignore">Ignore / Skip</option>
                <option value="close_reverse">Close &amp; Reverse</option>
                <option value="pyramid">Allow Pyramiding</option>
              </select>
            </div>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-4 pt-1">
            <label className="flex items-center gap-2 text-xs text-slate-300">
              <input
                type="checkbox"
                checked={cfg.move_sl_to_breakeven}
                onChange={(e) => setCfg({ ...cfg, move_sl_to_breakeven: e.target.checked })}
              />
              Geser SL ke Breakeven setelah Partial TP (Hybrid)
            </label>
            {cfg.overlap_policy === "pyramid" && (
              <div className="flex items-center gap-2 text-xs text-slate-300">
                <span>Max Pyramid:</span>
                <input
                  type="number"
                  min={1}
                  max={10}
                  value={cfg.max_pyramid_entries}
                  onChange={(e) =>
                    setCfg({ ...cfg, max_pyramid_entries: Number(e.target.value) })
                  }
                  className="w-16 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-white"
                />
              </div>
            )}
          </div>
        </section>
      </div>

      <div className="flex justify-end">
        <button
          type="submit"
          disabled={saving}
          className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
        >
          <Save className="h-4 w-4" />
          {saving ? "Menyimpan..." : "Simpan Konfigurasi"}
        </button>
      </div>
    </form>
  );
}
