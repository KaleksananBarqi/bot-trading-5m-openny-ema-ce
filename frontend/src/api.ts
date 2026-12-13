import { useEffect, useRef, useState } from "react";
import type {
  BacktestRunResponse,
  ChartCandlePoint,
  ExecutionLogEntry,
  ExecutionMode,
  StatusSnapshot,
  StrategyConfig,
} from "./types";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || `Permintaan gagal (${res.status})`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getStatus: () => requestJson<StatusSnapshot>("/api/status"),
  getConfig: () => requestJson<StrategyConfig>("/api/config"),
  updateConfig: (cfg: StrategyConfig) =>
    requestJson<{
      config: StrategyConfig;
      saved_version_id: number;
      applied_immediately: boolean;
      message: string;
    }>("/api/config", {
      method: "PUT",
      body: JSON.stringify(cfg),
    }),
  startBot: (mode: ExecutionMode, paper_equity: number) =>
    requestJson<StatusSnapshot>("/api/bot/start", {
      method: "POST",
      body: JSON.stringify({ mode, paper_equity }),
    }),
  stopBot: () =>
    requestJson<StatusSnapshot>("/api/bot/stop", {
      method: "POST",
    }),
  killSwitch: (reason: string) =>
    requestJson<{
      cancelled_orders: number;
      closed_positions: number;
      errors: string[];
      status: string;
    }>("/api/bot/kill-switch", {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  getLiveChart: (symbol: string) =>
    requestJson<ChartCandlePoint[]>(`/api/chart/${encodeURIComponent(symbol)}`),
  getTrades: (mode?: string) =>
    requestJson<any[]>(mode ? `/api/trades?mode=${encodeURIComponent(mode)}` : "/api/trades"),
  getLogs: () => requestJson<ExecutionLogEntry[]>("/api/logs"),
  runBacktest: (payload: Record<string, unknown>) =>
    requestJson<BacktestRunResponse>("/api/backtest/run", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};

export function useLiveSocket(onEvent: (event: Record<string, any>) => void) {
  const [connected, setConnected] = useState(false);
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;

  useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: number | undefined;
    let closedByUser = false;

    const connect = () => {
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      const wsUrl = `${proto}//${window.location.host}/ws/live`;
      ws = new WebSocket(wsUrl);

      ws.onopen = () => {
        setConnected(true);
      };

      ws.onmessage = (msg) => {
        try {
          const parsed = JSON.parse(msg.data);
          onEventRef.current(parsed);
        } catch {
          // Abaikan payload non-JSON
        }
      };

      ws.onclose = () => {
        setConnected(false);
        if (!closedByUser) {
          timer = window.setTimeout(connect, 2000);
        }
      };

      ws.onerror = () => {
        ws?.close();
      };
    };

    connect();

    return () => {
      closedByUser = true;
      if (timer) window.clearTimeout(timer);
      ws?.close();
    };
  }, []);

  return connected;
}
