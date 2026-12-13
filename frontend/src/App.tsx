import { useCallback, useEffect, useState } from "react";
import { Activity, FlaskConical, History, OctagonAlert, Settings } from "lucide-react";
import { api, useLiveSocket } from "./api";
import { KillSwitchModal } from "./components/KillSwitchModal";
import { BacktestLabPage } from "./pages/BacktestLabPage";
import { ConfigPage } from "./pages/ConfigPage";
import { DashboardPage } from "./pages/DashboardPage";
import { HistoryPage } from "./pages/HistoryPage";
import type { StatusSnapshot } from "./types";

type TabId = "dashboard" | "backtest" | "config" | "history";

export default function App() {
  const [tab, setTab] = useState<TabId>("dashboard");
  const [snapshot, setSnapshot] = useState<StatusSnapshot | null>(null);
  const [ksOpen, setKsOpen] = useState(false);
  const [ksLoading, setKsLoading] = useState(false);

  const refreshStatus = useCallback(async () => {
    try {
      const data = await api.getStatus();
      setSnapshot(data);
    } catch {
      // Abaikan bila server belum siap
    }
  }, []);

  useEffect(() => {
    refreshStatus();
  }, [refreshStatus]);

  const wsConnected = useLiveSocket((event) => {
    if (event.event === "snapshot") {
      setSnapshot(event as unknown as StatusSnapshot);
    } else {
      refreshStatus();
    }
  });

  const handleKillSwitch = async () => {
    setKsLoading(true);
    try {
      await api.killSwitch("Emergency Kill Switch dari Header GUI");
      await refreshStatus();
      setKsOpen(false);
    } finally {
      setKsLoading(false);
    }
  };

  const statusBadgeClass =
    snapshot?.status === "RUNNING"
      ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
      : snapshot?.status === "PAUSED_RECONCILE"
        ? "border-amber-500/40 bg-amber-500/15 text-amber-300"
        : "border-slate-700 bg-slate-800/80 text-slate-300";

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="sticky top-0 z-30 border-b border-slate-800 bg-slate-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-3">
          <div className="flex items-center gap-4">
            <div>
              <h1 className="text-base font-bold tracking-tight text-white">
                NY Open EMA + CE Bot
              </h1>
              <p className="text-[11px] text-slate-400">
                Binance Perpetual Futures • 5m America/New_York
              </p>
            </div>
            <span className={`rounded-full border px-3 py-0.5 text-xs font-mono ${statusBadgeClass}`}>
              {snapshot?.status ?? "CONNECTING"}
            </span>
            <span
              className={`text-[11px] ${wsConnected ? "text-emerald-400" : "text-slate-500"}`}
            >
              {wsConnected ? "● WS Live" : "○ WS Reconnecting"}
            </span>
          </div>

          <button
            type="button"
            onClick={() => setKsOpen(true)}
            className="inline-flex items-center gap-2 rounded-lg bg-rose-600 px-3.5 py-2 text-xs font-bold uppercase tracking-wider text-white shadow hover:bg-rose-500"
          >
            <OctagonAlert className="h-4 w-4" />
            Emergency Kill Switch
          </button>
        </div>

        <nav className="mx-auto flex max-w-7xl gap-1 px-4">
          <TabButton
            active={tab === "dashboard"}
            onClick={() => setTab("dashboard")}
            icon={<Activity className="h-4 w-4" />}
            label="Dashboard"
          />
          <TabButton
            active={tab === "backtest"}
            onClick={() => setTab("backtest")}
            icon={<FlaskConical className="h-4 w-4" />}
            label="Backtest Lab"
          />
          <TabButton
            active={tab === "config"}
            onClick={() => setTab("config")}
            icon={<Settings className="h-4 w-4" />}
            label="Konfigurasi"
          />
          <TabButton
            active={tab === "history"}
            onClick={() => setTab("history")}
            icon={<History className="h-4 w-4" />}
            label="Riwayat & Log"
          />
        </nav>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6">
        {tab === "dashboard" && <DashboardPage snapshot={snapshot} onRefresh={refreshStatus} />}
        {tab === "backtest" && <BacktestLabPage />}
        {tab === "config" && (
          <ConfigPage initialConfig={snapshot?.config ?? null} onSaved={refreshStatus} />
        )}
        {tab === "history" && <HistoryPage />}
      </main>

      <KillSwitchModal
        open={ksOpen}
        loading={ksLoading}
        onCancel={() => setKsOpen(false)}
        onConfirm={handleKillSwitch}
      />
    </div>
  );
}

function TabButton({
  active,
  onClick,
  icon,
  label,
}: {
  active: boolean;
  onClick: () => void;
  icon: React.ReactNode;
  label: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium transition-colors ${
        active
          ? "border-sky-400 text-sky-300"
          : "border-transparent text-slate-400 hover:text-slate-200"
      }`}
    >
      {icon}
      {label}
    </button>
  );
}
