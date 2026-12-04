import { useEffect, useRef, useState } from "react";
import { api, type Replay, type ReplayEvent, type SessionSummary } from "../api";
import {
  ACTION_LABELS,
  Avatar,
  ClassTag,
  DecisionBadge,
  Empty,
  ErrorState,
  FEATURE_LABELS,
  fmtOffset,
  Icon,
  Loading,
  ModelBadge,
  RangeMarker,
  ScoreChart,
  useLoad,
} from "../components";

const SPEEDS = { "0.5×": 2400, "1×": 1200, "2×": 600 } as const;

interface Selected {
  sessionId: string;
  index: number;
}

/** session id -> step -> score (null = insufficient activity). Scores are deterministic, so this is a cache. */
type History = Record<string, Record<number, number | null>>;

export default function LiveReplay() {
  const sessions = useLoad(api.sessions);
  const [ids, setIds] = useState<[string, string]>(["demo-routine-budget", "demo-rapid-private-send"]);
  const [step, setStep] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<keyof typeof SPEEDS>("1×");
  const [replays, setReplays] = useState<(Replay | null)[]>([null, null]);
  const [history, setHistory] = useState<History>({});
  const [error, setError] = useState<unknown>(null);
  const [selected, setSelected] = useState<Selected | null>(null);

  const total = Math.max(...(sessions.data ?? []).filter((s) => ids.includes(s.session_id)).map((s) => s.n_events), 0);
  const done = total > 0 && step >= total;

  // Fetch both panels whenever the shared step changes. The server only sees `upto=step`,
  // so the score can't use events that haven't been revealed yet.
  useEffect(() => {
    let alive = true;
    Promise.all(ids.map((id) => api.replay(id, step)))
      .then((rs) => {
        if (!alive) return;
        setReplays(rs);
        setError(null);
        setHistory((h) => {
          const next = { ...h };
          for (const r of rs) {
            if (r.revealed === 0) continue;
            next[r.session.session_id] = { ...next[r.session.session_id], [r.revealed]: r.model.score ?? null };
          }
          return next;
        });
      })
      .catch((e) => alive && (setError(e), setPlaying(false)));
    return () => {
      alive = false;
    };
  }, [ids, step]);

  useEffect(() => {
    if (!playing) return;
    if (done) {
      setPlaying(false);
      return;
    }
    const timer = setTimeout(() => setStep((s) => s + 1), SPEEDS[speed]);
    return () => clearTimeout(timer);
  }, [playing, step, done, speed]);

  const restart = () => {
    setStep(0);
    setPlaying(false);
    setSelected(null);
  };

  if (sessions.loading) return <Loading what="Loading sessions" />;
  if (sessions.error) return <ErrorState error={sessions.error} retry={sessions.reload} />;
  if (!sessions.data?.length) return <Empty>No demo sessions are available.</Empty>;

  const shown = Math.min(step, total);
  return (
    <div className="view">
      <div className="toolbar">
        <button
          className="btn btn-accent btn-big"
          onClick={() => (done ? (restart(), setPlaying(true)) : setPlaying(!playing))}
        >
          {playing ? "❚❚ Pause" : done ? "↻ Replay again" : step === 0 ? "▶ Play" : "▶ Resume"}
        </button>
        <button className="btn" disabled={done || playing} onClick={() => setStep((s) => s + 1)}>
          Step ›
        </button>
        <button className="btn" onClick={restart}>
          Reset
        </button>
        <label className="field-inline">
          Speed
          <select value={speed} onChange={(e) => setSpeed(e.target.value as keyof typeof SPEEDS)}>
            {Object.keys(SPEEDS).map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </label>
        <div className="progress" aria-label="replay progress">
          <div className="progress-track">
            <div className="progress-fill" style={{ width: `${total ? (shown / total) * 100 : 0}%` }} />
          </div>
          <span className="progress-text">
            Event {shown} of {total}
          </span>
        </div>
      </div>

      {error ? <ErrorState error={error} /> : null}

      <div className="two-col">
        {[0, 1].map((i) => (
          <SessionPanel
            key={i}
            sessions={sessions.data!}
            sessionId={ids[i]}
            onChangeSession={(id) => {
              const next = [...ids] as [string, string];
              next[i] = id;
              setIds(next);
              restart();
            }}
            replay={replays[i]}
            history={history[ids[i]] ?? {}}
            step={step}
            selected={selected}
            onSelect={setSelected}
          />
        ))}
      </div>

      {done && replays[0]?.final && replays[1]?.final && <FinalSummary replays={replays as Replay[]} />}

      {selected && <Inspector selected={selected} onClose={() => setSelected(null)} />}
    </div>
  );
}

function SessionPanel(props: {
  sessions: SessionSummary[];
  sessionId: string;
  onChangeSession: (id: string) => void;
  replay: Replay | null;
  history: Record<number, number | null>;
  step: number;
  selected: Selected | null;
  onSelect: (s: Selected) => void;
}) {
  const { replay, sessionId } = props;
  const listRef = useRef<HTMLOListElement>(null);
  useEffect(() => {
    // Scroll only the timeline box, never the whole page.
    const el = listRef.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, [replay?.revealed]);

  const summary = props.sessions.find((s) => s.session_id === sessionId)!;
  const lastSend = [...(replay?.events ?? [])].reverse().find((e) => e.action === "request_send");
  const visibleHistory = Object.fromEntries(Object.entries(props.history).filter(([k]) => Number(k) <= props.step));
  const verdict = replay?.model.status === "scored" ? (replay.model.alert ? "verdict-alert" : "verdict-calm") : "";

  return (
    <section className={`panel ${verdict}`}>
      <div className="session-head">
        <Avatar userId={summary.actor} name={summary.actor_name} />
        <div className="session-head-main">
          <select className="session-select" value={sessionId} onChange={(e) => props.onChangeSession(e.target.value)}>
            {props.sessions.map((s) => (
              <option key={s.session_id} value={s.session_id}>
                {s.title}
              </option>
            ))}
          </select>
          <div className="who">
            <strong>{summary.actor_name}</strong>
            <span className="role-chip">{summary.actor_role}</span>
            <div className="small muted" style={{ marginTop: 4 }}>
              {summary.description}
            </div>
          </div>
        </div>
      </div>

      <div className="split-cards">
        <div className="subcard subcard-model">
          <div className="subcard-head">
            <span className="eyebrow">Anomaly model · whole session</span>
            {replay && <ModelBadge model={replay.model} />}
          </div>
          {!replay ? (
            <Loading />
          ) : (
            <>
              <div className="big-number">
                {replay.model.status === "scored" ? replay.model.score!.toFixed(2) : "—"}
                <span className="unit">anomaly score</span>
              </div>
              {replay.model.status === "insufficient_activity" && <p className="small muted" style={{ margin: "6px 0 0" }}>{replay.model.reason}</p>}
              <ScoreChart history={visibleHistory} total={replay.total} threshold={replay.model.threshold} />
            </>
          )}
        </div>
        <div className="subcard subcard-policy">
          <div className="subcard-head">
            <span className="eyebrow">Policy engine · latest send</span>
          </div>
          {lastSend ? (
            <>
              <DecisionBadge decision={lastSend.policy.decision} large />
              <div className="rule-line">
                Matched rule <code>{lastSend.policy.rule_id}</code>
              </div>
              <p className="small" style={{ marginBottom: 0 }}>{lastSend.policy.reason}</p>
              <p className="small muted" style={{ marginBottom: 0 }}>
                To <strong>{lastSend.params.recipient}</strong>
              </p>
            </>
          ) : (
            <div className="policy-empty">
              <Icon name="request_send" size={28} />
              No send requested yet.
            </div>
          )}
        </div>
      </div>

      <ol className="timeline" ref={listRef}>
        {replay && replay.events.length === 0 && <li className="timeline-empty">Press Play to start the replay.</li>}
        {replay?.events.map((e, idx) => (
          <TimelineItem
            key={e.event_id}
            e={e}
            active={props.selected?.sessionId === sessionId && props.selected.index === idx}
            onClick={() => props.onSelect({ sessionId, index: idx })}
          />
        ))}
      </ol>
    </section>
  );
}

function describe(e: ReplayEvent): string {
  const p = e.params;
  if (e.action === "read_document") return e.documents[0]?.title ?? p.doc_id;
  if (e.action === "create_draft") return `“${p.subject}” from ${p.source_doc_ids.length} source doc(s)`;
  return `To ${p.recipient}${p.attachments.length ? ` · ${p.attachments.length} attachment(s)` : ""}`;
}

function TimelineItem({ e, active, onClick }: { e: ReplayEvent; active: boolean; onClick: () => void }) {
  const cls = e.documents.map((d) => d.classification);
  return (
    <li className={`timeline-item ${active ? "active" : ""} dec-${e.policy.decision}`}>
      <button onClick={onClick}>
        <span className="ev-icon">
          <Icon name={e.action} />
        </span>
        <span className="ev-main">
          <span className="ev-title">
            {ACTION_LABELS[e.action]}
            {cls.includes("private") && <ClassTag cls="private" />}
          </span>
          <span className="ev-sub">{describe(e)}</span>
          <span className="ev-time">{fmtOffset(e.t)} into session</span>
        </span>
        <DecisionBadge decision={e.policy.decision} />
      </button>
    </li>
  );
}

function FinalSummary({ replays }: { replays: Replay[] }) {
  return (
    <section className="card final">
      <div className="section-head">
        <h3>Replay complete: same document count, different stories</h3>
        <span className="small muted">Final whole-session results</span>
      </div>
      <div className="verdicts">
        {replays.map((r) => {
          const c = r.final!.policy_counts;
          return (
            <div key={r.session.session_id} className="verdict">
              <div className="verdict-title">{r.session.title}</div>
              <div className="verdict-row">
                <span className="verdict-score">{r.final!.model.score?.toFixed(2) ?? "—"}</span>
                <ModelBadge model={r.final!.model} />
              </div>
              <div className="counts">
                <span className="badge badge-ok">✓ {c.allowed} allowed</span>
                <span className="badge badge-bad">✕ {c.blocked} blocked</span>
                <span className="badge badge-warn">⏸ {c.approval_required} need approval</span>
              </div>
            </div>
          );
        })}
      </div>
      <p className="small muted" style={{ margin: 0 }}>
        The model asks “does this session look unusual?”; the policy engine asks “is this specific action permitted?”.
        Neither reads the other's output, so a calm session can still have a blocked action, and an alerting session can
        still contain allowed ones.
      </p>
    </section>
  );
}

function Inspector({ selected, onClose }: { selected: Selected; onClose: () => void }) {
  // Score as of this event: fetch the replay truncated right after it.
  const state = useLoad(() => api.replay(selected.sessionId, selected.index + 1), [selected.sessionId, selected.index]);
  const r = state.data;
  const e = r?.events[selected.index];
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    ref.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [selected.sessionId, selected.index]);
  return (
    <section className="card inspector" ref={ref}>
      <div className="inspector-head">
        <div>
          <span className="eyebrow">Action inspector</span>
          {e && r && (
            <h3>
              {ACTION_LABELS[e.action]} by {r.session.actor_name} at {fmtOffset(e.t)}
            </h3>
          )}
        </div>
        <button className="btn btn-small" onClick={onClose}>
          Close ✕
        </button>
      </div>
      {state.loading && <Loading />}
      {state.error ? <ErrorState error={state.error} retry={state.reload} /> : null}
      {r && e && (
        <div className="inspector-grid">
          <div>
            <h4>Request sent by the assistant</h4>
            <pre className="code">{JSON.stringify(e.params, null, 2)}</pre>
            {e.documents.length > 0 && (
              <ul className="doc-list">
                {e.documents.map((d) => (
                  <li key={d.doc_id}>
                    <ClassTag cls={d.classification} /> {d.title}
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div>
            <h4>Policy decision (this action)</h4>
            <DecisionBadge decision={e.policy.decision} large />
            <p>
              Matched rule <code>{e.policy.rule_id}</code>: {e.policy.reason}
            </p>
            <h4>Model (session so far, events 1–{selected.index + 1})</h4>
            <ModelBadge model={r.model} />
            {r.model.status === "scored" && (
              <p>
                Score <strong>{r.model.score!.toFixed(3)}</strong> vs threshold {r.model.threshold.toFixed(3)}
              </p>
            )}
          </div>
          {r.model.feature_comparisons && (
            <div className="span-2">
              <h4>Feature comparisons vs. typical routine training sessions</h4>
              <p className="small muted">
                Descriptive only: shows where each value sits against the middle 90% of routine training sessions (gray
                band). It is not a formal explanation of the model's decision, and the score is not an attack probability.
              </p>
              <table className="table">
                <thead>
                  <tr>
                    <th>Feature</th>
                    <th className="num">This session</th>
                    <th className="num">Typical range (5th–95th pct)</th>
                    <th>Position</th>
                    <th>Comparison</th>
                  </tr>
                </thead>
                <tbody>
                  {r.model.feature_comparisons.map((f) => (
                    <tr key={f.feature} className={f.position !== "typical" ? "row-hl" : ""}>
                      <td title={f.description}>{FEATURE_LABELS[f.feature] ?? f.feature}</td>
                      <td className="num">{f.value}</td>
                      <td className="num">
                        {f.typical_low} – {f.typical_high}
                      </td>
                      <td style={{ minWidth: 150 }}>
                        <RangeMarker value={f.value} low={f.typical_low} high={f.typical_high} out={f.position !== "typical"} />
                      </td>
                      <td>{f.position === "typical" ? "typical" : <strong>{f.position === "above typical" ? "▲" : "▼"} {f.position}</strong>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
