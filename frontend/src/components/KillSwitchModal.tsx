import { AlertTriangle } from "lucide-react";

interface KillSwitchModalProps {
  open: boolean;
  loading: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}

export function KillSwitchModal({
  open,
  loading,
  onCancel,
  onConfirm,
}: KillSwitchModalProps) {
  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
      <div className="w-full max-w-md rounded-xl border border-rose-500/40 bg-slate-900 p-6 shadow-2xl">
        <div className="flex items-center gap-3 text-rose-400">
          <AlertTriangle className="h-6 w-6 shrink-0" />
          <h3 className="text-lg font-semibold">Konfirmasi Emergency Kill Switch</h3>
        </div>
        <p className="mt-3 text-sm leading-relaxed text-slate-300">
          Tindakan ini akan seketika menghentikan watcher bot, membatalkan seluruh open order
          pada pair yang dikelola bot, dan menutup semua posisi aktif bot menggunakan{" "}
          <span className="font-mono font-semibold text-white">MARKET reduceOnly</span>.
        </p>
        <div className="mt-6 flex justify-end gap-3">
          <button
            type="button"
            disabled={loading}
            onClick={onCancel}
            className="rounded-lg border border-slate-700 px-4 py-2 text-sm text-slate-300 hover:bg-slate-800"
          >
            Batal
          </button>
          <button
            type="button"
            disabled={loading}
            onClick={onConfirm}
            className="rounded-lg bg-rose-600 px-4 py-2 text-sm font-semibold text-white hover:bg-rose-500 disabled:opacity-50"
          >
            {loading ? "Mengeksekusi..." : "Ya, Tutup Semua & Stop"}
          </button>
        </div>
      </div>
    </div>
  );
}
