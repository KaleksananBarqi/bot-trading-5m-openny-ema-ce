import { useEffect, useRef } from "react";
import {
  ColorType,
  createChart,
  LineStyle,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import type { ChartCandlePoint, ChartMarkerPoint } from "../types";

interface TradingChartProps {
  candles: ChartCandlePoint[];
  markers?: ChartMarkerPoint[];
  activeStopLoss?: number | null;
  height?: number;
}

export function TradingChart({
  candles,
  markers = [],
  activeStopLoss = null,
  height = 420,
}: TradingChartProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const chart = createChart(el, {
      height,
      layout: {
        background: { type: ColorType.Solid, color: "#090d16" },
        textColor: "#94a3b8",
      },
      grid: {
        vertLines: { color: "#1e293b" },
        horzLines: { color: "#1e293b" },
      },
      timeScale: {
        borderColor: "#1e293b",
        timeVisible: true,
        secondsVisible: false,
      },
      rightPriceScale: {
        borderColor: "#1e293b",
      },
    });

    const candleSeries = chart.addCandlestickSeries({
      upColor: "#10b981",
      downColor: "#f43f5e",
      borderVisible: false,
      wickUpColor: "#10b981",
      wickDownColor: "#f43f5e",
    });

    const emaSeries = chart.addLineSeries({
      color: "#38bdf8",
      lineWidth: 2,
      title: "EMA",
    });

    const ceLongSeries = chart.addLineSeries({
      color: "#22c55e",
      lineWidth: 1,
      lineStyle: LineStyle.Dotted,
      title: "CE Long",
    });

    const ceShortSeries = chart.addLineSeries({
      color: "#f59e0b",
      lineWidth: 1,
      lineStyle: LineStyle.Dotted,
      title: "CE Short",
    });

    if (candles.length > 0) {
      candleSeries.setData(
        candles.map((c) => ({
          time: c.time as Time,
          open: c.open,
          high: c.high,
          low: c.low,
          close: c.close,
        }))
      );

      emaSeries.setData(
        candles
          .filter((c) => c.ema !== null && c.ema !== undefined)
          .map((c) => ({ time: c.time as Time, value: c.ema as number }))
      );

      ceLongSeries.setData(
        candles
          .filter((c) => c.ce_long !== null && c.ce_long !== undefined)
          .map((c) => ({ time: c.time as Time, value: c.ce_long as number }))
      );

      ceShortSeries.setData(
        candles
          .filter((c) => c.ce_short !== null && c.ce_short !== undefined)
          .map((c) => ({ time: c.time as Time, value: c.ce_short as number }))
      );

      if (markers.length > 0) {
        const formatted: SeriesMarker<Time>[] = markers.map((m) => ({
          time: m.time as Time,
          position: m.position,
          color: m.color,
          shape: m.shape,
          text: m.text,
        }));
        candleSeries.setMarkers(formatted);
      }
    }

    if (activeStopLoss !== null && activeStopLoss > 0) {
      candleSeries.createPriceLine({
        price: activeStopLoss,
        color: "#ef4444",
        lineWidth: 2,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: "Trailing SL",
      });
    }

    chart.timeScale().fitContent();

    const handleResize = () => {
      if (containerRef.current) {
        chart.applyOptions({ width: containerRef.current.clientWidth });
      }
    };
    window.addEventListener("resize", handleResize);

    return () => {
      window.removeEventListener("resize", handleResize);
      chart.remove();
    };
  }, [candles, markers, activeStopLoss, height]);

  return (
    <div className="w-full overflow-hidden rounded-lg border border-slate-800 bg-[#090d16]">
      {candles.length === 0 ? (
        <div
          style={{ height }}
          className="flex items-center justify-center text-sm text-slate-500"
        >
          Belum ada data candle. Jalankan bot atau Backtest Lab untuk melihat grafik EMA & CE.
        </div>
      ) : (
        <div ref={containerRef} className="w-full" />
      )}
    </div>
  );
}
