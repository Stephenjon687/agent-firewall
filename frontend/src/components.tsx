// Shared UI pieces. Every status uses a text label AND a color/icon,
// so nothing depends on color alone (projectors and color-blind viewers).
import { useEffect, useState, type ReactNode } from "react";
import type { Decision, ModelResult } from "./api";

const DECISION_LABEL: Record<string, { text: string; icon: string; cls: string }> = {
  allowed: { text: "Allowed", icon: "✓", cls: "ok" },
  blocked: { text: "Blocked", icon: "✕", cls: "bad" },
  approval_required: { text: "Approval Required", icon: "⏸", cls: "warn" },
  approved: { text: "Approved", icon: "✓", cls: "ok" },
  sent: { text: "Sent (simulated)", icon: "➜", cls: "ok" },
  rejected: { text: "Rejected", icon: "✕", cls: "bad" },
  superseded: { text: "Superseded", icon: "↺", cls: "muted" },
};

export function DecisionBadge({ decision, large = false }: { decision: Decision | string; large?: boolean }) {
  const d = DECISION_LABEL[decision] ?? { text: decision, icon: "•", cls: "muted" };
  return (
    <span className={`badge badge-${d.cls} ${large ? "badge-lg" : ""}`}>
      <span aria-hidden>{d.icon}</span> {d.text}
    </span>
  );
}

/** Model output is shown with a different shape (outlined pill) and wording than permission decisions. */
export function ModelBadge({ model }: { model: ModelResult }) {
  if (model.status === "insufficient_activity")
    return <span className="model-badge model-na">◌ Model: insufficient activity</span>;
  return model.alert ? (
    <span className="model-badge model-alert">▲ Model alert: unusual session</span>
  ) : (
    <span className="model-badge model-calm">● Model: no alert</span>
  );
}

export function ClassTag({ cls }: { cls: string }) {
  return <span className={`cls cls-${cls}`}>{cls}</span>;
}

export function ScoreBar({ model }: { model: ModelResult }) {
  const max = 1;
  const th = (model.threshold / max) * 100;
  const v = model.score !== undefined ? Math.min(100, (model.score / max) * 100) : 0;
  return (
    <div className="scorebar" aria-label="anomaly score">
      <div className="scorebar-track">
        {model.status === "scored" && (
          <div className={`scorebar-fill ${model.alert ? "alert" : ""}`} style={{ width: `${v}%` }} />
        )}
        <div className="scorebar-threshold" style={{ left: `${th}%` }}>
          <span>alert threshold {model.threshold.toFixed(2)}</span>
        </div>
      </div>
    </div>
  );
}

export function Loading({ what = "Loading" }: { what?: string }) {
  return (
    <div className="state">
      <span className="spinner" aria-hidden /> {what}…
    </div>
  );
}

export function ErrorState({ error, retry }: { error: unknown; retry?: () => void }) {
  return (
    <div className="state state-error" role="alert">
      <strong>Something went wrong.</strong> {error instanceof Error ? error.message : String(error)}
      {retry && (
        <button className="btn btn-small" onClick={retry}>
          Retry
        </button>
      )}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="state state-empty">{children}</div>;
}

/** Small data-loading hook: { data, error, loading, reload }. */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let alive = true;
    setLoading(true);
    fn()
      .then((d) => alive && (setData(d), setError(null)))
      .catch((e) => alive && setError(e))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  return { data, error, loading, reload: () => setTick((t) => t + 1) };
}

export const fmtPct = (x: number | null | undefined) => (x === null || x === undefined ? "n/a" : `${(x * 100).toFixed(1)}%`);
export const fmtTime = (unix: number) => new Date(unix * 1000).toLocaleTimeString();
export const fmtOffset = (s: number) => `+${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;

export const FEATURE_LABELS: Record<string, string> = {
  private_reads_per_min: "Private reads / min",
  private_read_fraction: "Share of reads that were private",
  max_private_reads_5min: "Most private reads in 5 min",
  first_time_recipient_count: "First-time external recipients",
  secs_private_read_to_external_send: "Seconds from private read to external send",
  external_send_count: "External send requests",
  reads_per_min: "Reads / min",
  distinct_docs_read: "Different documents opened",
  total_private_reads: "Total private reads",
  private_reads_before_external_send: "Private reads before an external send",
  session_minutes: "Session length (minutes)",
};

export const ACTION_LABELS: Record<string, string> = {
  read_document: "Read document",
  create_draft: "Create draft",
  request_send: "Request send",
  approve: "Approve",
  edit_request: "Edit request",
  execute_send: "Execute send",
};

// ---------- visual helpers ----------

const ICON_PATHS: Record<string, string> = {
  read_document: "M7 3h7l5 5v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zm7 0v5h5M9 13h6M9 17h6",
  create_draft: "M4 20h4L19 9l-4-4L4 16v4zM13.5 6.5l4 4",
  request_send: "M3 5h18v14H3zM3 6l9 7 9-7",
  approve: "M5 12.5l4.5 4.5L19 7.5",
  edit_request: "M4 20h4L19 9l-4-4L4 16v4z",
  execute_send: "M4 12l16-8-6 16-3-7-7-1z",
  replay: "M8 5v14l11-7z",
  approvals: "M9 12l2 2 4-4M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6z",
  evaluation: "M4 20V10M10 20V4M16 20v-7M22 20H2",
  audit: "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01",
};

export function Icon({ name, size = 20 }: { name: string; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d={ICON_PATHS[name] ?? ICON_PATHS.read_document} />
    </svg>
  );
}

const AVATAR_GRADIENTS: Record<string, string> = {
  maya: "linear-gradient(135deg,#6366f1,#8b5cf6)",
  jordan: "linear-gradient(135deg,#0ea5e9,#2563eb)",
  alex: "linear-gradient(135deg,#10b981,#0d9488)",
  priya: "linear-gradient(135deg,#f59e0b,#ea580c)",
  riley: "linear-gradient(135deg,#64748b,#334155)",
};

export function Avatar({ userId, name }: { userId: string; name: string }) {
  const initials = name.split(" ").map((p) => p[0]).join("").slice(0, 2);
  return (
    <span className="avatar" style={{ background: AVATAR_GRADIENTS[userId] ?? AVATAR_GRADIENTS.riley }} aria-hidden>
      {initials}
    </span>
  );
}

/** Horizontal magnitude bar with its value as a text label (one neutral color; value is never color-only). */
export function MiniBar({ value, model = false }: { value: number; model?: boolean }) {
  return (
    <div className="minibar">
      <div className="minibar-track">
        <div className={`minibar-fill ${model ? "model" : ""}`} style={{ width: `${Math.max(value * 100, value > 0 ? 3 : 0)}%` }} />
      </div>
      <span className="minibar-val">{fmtPct(value)}</span>
    </div>
  );
}

/** Where a value sits relative to the typical (5th–95th percentile) training range. */
export function RangeMarker({ value, low, high, out }: { value: number; low: number; high: number; out: boolean }) {
  const max = Math.max(high * 1.6, value * 1.1, 1e-6);
  const pct = (v: number) => `${Math.min(100, (v / max) * 100)}%`;
  return (
    <div className="range" title={`typical ${low}–${high}`}>
      <div className="range-band" style={{ left: pct(low), width: `calc(${pct(high)} - ${pct(low)})`, minWidth: 3 }} />
      <div className={`range-dot ${out ? "out" : ""}`} style={{ left: pct(value) }} />
    </div>
  );
}

/**
 * Anomaly score after each revealed event. One series (no legend: the card title names it),
 * a dashed threshold reference line, recessive grid, and a hover tooltip per event.
 */
export function ScoreChart({ history, total, threshold, minEvents = 4 }: {
  history: Record<number, number | null>;
  total: number;
  threshold: number;
  minEvents?: number;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 520, H = 150, L = 34, R = 14, T = 14, B = 26;
  const lo = 0.3, hi = 0.9;
  const n = Math.max(total, minEvents);
  const x = (step: number) => L + ((step - 1) / Math.max(n - 1, 1)) * (W - L - R);
  const y = (s: number) => T + (1 - (Math.min(hi, Math.max(lo, s)) - lo) / (hi - lo)) * (H - T - B);
  const pts = Object.entries(history)
    .map(([k, v]) => ({ step: Number(k), score: v }))
    .filter((p): p is { step: number; score: number } => p.score !== null && p.step >= 1)
    .sort((a, b) => a.step - b.step);
  const path = pts.map((p, i) => `${i ? "L" : "M"}${x(p.step).toFixed(1)},${y(p.score).toFixed(1)}`).join(" ");
  const last = pts[pts.length - 1];
  const hp = hover !== null ? pts.find((p) => p.step === hover) : undefined;
  const ty = y(threshold);

  return (
    <div className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Anomaly score after each event">
        {/* alert zone above the threshold */}
        <rect x={L} y={T} width={W - L - R} height={ty - T} fill="#f1edff" />
        {/* too-few-events zone */}
        <rect x={L} y={T} width={x(minEvents - 0.5) - L} height={H - T - B} fill="#f1f5f9" />
        <text x={L + 6} y={H - B - 8} fontSize="11" fill="#5b6475">too few events</text>
        {[0.4, 0.6, 0.8].map((g) => (
          <g key={g}>
            <line x1={L} x2={W - R} y1={y(g)} y2={y(g)} stroke="#e3e8f0" strokeWidth="1" />
            <text x={L - 6} y={y(g) + 4} fontSize="11" textAnchor="end" fill="#5b6475">{g.toFixed(1)}</text>
          </g>
        ))}
        <line x1={L} x2={W - R} y1={ty} y2={ty} stroke="#0f172a" strokeWidth="1.5" strokeDasharray="5 4" />
        {/* label sits in the "too few events" zone, where no score point can collide with it */}
        <text x={L + 5} y={ty - 6} fontSize="11" fill="#0f172a" fontWeight="700">
          alert threshold {threshold.toFixed(2)}
        </text>
        <line x1={L} x2={W - R} y1={H - B} y2={H - B} stroke="#cbd5e1" />
        {Array.from({ length: n }, (_, i) => i + 1).map((s) => (
          <text key={s} x={x(s)} y={H - 8} fontSize="11" textAnchor="middle" fill="#5b6475">{s}</text>
        ))}
        {hp && <line x1={x(hp.step)} x2={x(hp.step)} y1={T} y2={H - B} stroke="#94a3b8" strokeWidth="1" />}
        {path && <path d={path} fill="none" stroke="#6a4ce2" strokeWidth="2.5" strokeLinejoin="round" strokeLinecap="round" />}
        {pts.map((p) => (
          <circle key={p.step} cx={x(p.step)} cy={y(p.score)} r={p === last || p.step === hover ? 6 : 4}
            fill={p.score >= threshold ? "#6a4ce2" : "#fff"} stroke={p.score >= threshold ? "#fff" : "#6a4ce2"} strokeWidth="2" />
        ))}
        {/* hit targets wider than the marks */}
        {Array.from({ length: n }, (_, i) => i + 1).map((s) => (
          <rect key={s} x={x(s) - (W - L - R) / n / 2} y={T} width={(W - L - R) / n} height={H - T - B} fill="transparent"
            onMouseEnter={() => setHover(s)} onMouseLeave={() => setHover(null)} />
        ))}
      </svg>
      {hp && (
        <div className="chart-tip" style={{ left: `${(x(hp.step) / W) * 100}%`, top: `${(y(hp.score) / H) * 100}%` }}>
          After event {hp.step}: <strong>{hp.score.toFixed(3)}</strong> {hp.score >= threshold ? "▲ above threshold" : "● below threshold"}
        </div>
      )}
    </div>
  );
}
