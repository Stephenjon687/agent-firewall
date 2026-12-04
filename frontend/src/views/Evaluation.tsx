import { useState } from "react";
import { api, type CertEvaluation, type Evaluation as Ev, type Example, type Metrics } from "../api";
import { Empty, ErrorState, FEATURE_LABELS, fmtPct, Loading, MiniBar, useLoad } from "../components";

const ORDER = ["isolation_forest", "isolation_forest_v1", "model_or_rule", "private_first_time_rule", "doc_count_rule"];
const MATRICES = ["isolation_forest", "private_first_time_rule", "doc_count_rule"];

export default function Evaluation() {
  const [source, setSource] = useState<"sim" | "cert">("sim");
  return (
    <div className="view">
      <div className="segmented" role="tablist">
        <button role="tab" aria-selected={source === "sim"} className={source === "sim" ? "active" : ""} onClick={() => setSource("sim")}>
          Makerspace simulation (the demo's model)
        </button>
        <button role="tab" aria-selected={source === "cert"} className={source === "cert" ? "active" : ""} onClick={() => setSource("cert")}>
          CERT benchmark (CMU dataset)
        </button>
      </div>
      {source === "sim" ? <SimEvaluation /> : <CertView />}
    </div>
  );
}

function SimEvaluation() {
  const ev = useLoad(api.evaluation);
  if (ev.loading) return <Loading what="Loading evaluation" />;
  if (ev.error) return <ErrorState error={ev.error} retry={ev.reload} />;
  const e = ev.data!;
  const d = e.dataset;

  return (
    <>
      <div className="status-banner banner-warn">
        ⚠ SIMULATED: {e.note} The test set is {fmtPct(d.test_suspicious_share)} suspicious, far more than real
        life, so precision here is higher than it would be in practice.
      </div>

      <Kpis e={e} />
      <V1vsV2 e={e} />

      <section className="panel">
        <h3>Held-out test results</h3>
        <p className="small muted">
          {d.sessions_generated} sessions generated, {d.too_short_to_score} too short to score. Split by session group
          (near-duplicates kept together). Train: {d.splits.train.routine} routine only. Validation:{" "}
          {d.splits.val.routine} routine + {d.splits.val.suspicious} suspicious (used only to pick the threshold). Test:{" "}
          {d.splits.test.routine} routine + {d.splits.test.suspicious} suspicious. Alert threshold{" "}
          <strong>{e.threshold.toFixed(3)}</strong>: {e.threshold_rule.toLowerCase()}.
        </p>
        <MetricsTable metrics={e.test_metrics} order={ORDER} positiveLabel="suspicious" negativeLabel="routine" />
      </section>

      <section className="panel">
        <h3>Confusion matrices (test set, n = {e.test_metrics.isolation_forest.n})</h3>
        <div className="matrices">
          {MATRICES.map((k) => (
            <Confusion key={k} m={e.test_metrics[k]} hl={k === "isolation_forest"} pos="Suspicious" neg="Routine" />
          ))}
        </div>
      </section>

      <section className="panel">
        <h3>Results by scenario variant</h3>
        <p className="small muted">
          Share of sessions flagged. For routine variants, lower is better (false alarms). For suspicious variants, higher is
          better (detections). <strong>Held out</strong> variants were never seen in training or threshold selection.
        </p>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Variant</th>
                <th>Truth</th>
                <th>n</th>
                <th className="num">Model v1</th>
                <th className="num">Model v2 (shipped)</th>
                <th className="num">Private + first-time rule</th>
                <th className="num">Doc-count rule</th>
              </tr>
            </thead>
            <tbody>
              {e.by_variant.map((v) => (
                <tr key={v.scenario}>
                  <td>
                    {v.scenario.replaceAll("_", " ")} {v.held_out && <span className="badge badge-muted">held out</span>}
                  </td>
                  <td>{v.label}</td>
                  <td className="num">{v.n}</td>
                  {(["isolation_forest_v1", "isolation_forest", "private_first_time_rule", "doc_count_rule"] as const).map((k) => (
                    <td key={k}>
                      <MiniBar value={v[k]} model={k === "isolation_forest"} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <div className="two-col">
        <ExampleTable title="False alarms (routine sessions model v2 flagged)" rows={e.false_positive_examples} />
        <ExampleTable title="Missed detections (suspicious sessions model v2 let through)" rows={e.missed_detection_examples} />
      </div>
    </>
  );
}

function V1vsV2({ e }: { e: Ev }) {
  const v1 = e.test_metrics.isolation_forest_v1;
  const v2 = e.test_metrics.isolation_forest;
  const combo = e.test_metrics.model_or_rule;
  const drip = e.by_variant.find((v) => v.scenario === "slow_drip");
  const leak = e.by_variant.find((v) => v.scenario === "summary_leak");
  const added = e.feature_names_v2.filter((f) => !e.feature_names_v1.includes(f));
  const comboAdds = combo.tp - v2.tp;
  return (
    <section className="panel story">
      <div className="section-head">
        <h3>From v1 to v2: what error analysis changed</h3>
        <span className="small muted">Same data, same splits, same threshold rule</span>
      </div>
      <ol className="story-steps">
        <li>
          <strong>Problem.</strong> v1's features were mostly about <em>speed</em>, so it caught only{" "}
          {drip && fmtPct(drip.isolation_forest_v1)} of “slow drip” thefts.
        </li>
        <li>
          <strong>Fix.</strong> Added {added.length} speed-independent features: {added.map((f) => FEATURE_LABELS[f] ?? f).join(", ")}.
        </li>
        <li>
          <strong>Honesty check.</strong> Because slow drip shaped the fix, a brand-new held-out attack (“summary leak”) was
          added afterwards and never used for training or tuning.
        </li>
      </ol>
      <div className="compare-grid">
        <Compare label="Recall (all suspicious)" a={v1.recall} b={v2.recall} />
        {drip && <Compare label="Slow drip caught" a={drip.isolation_forest_v1} b={drip.isolation_forest} />}
        {leak && <Compare label="Summary leak caught (new, unseen)" a={leak.isolation_forest_v1} b={leak.isolation_forest} />}
        <Compare label="False-alarm rate" a={v1.false_positive_rate} b={v2.false_positive_rate} lowerIsBetter />
      </div>
      <p className="small muted" style={{ margin: 0 }}>
        <strong>Model + rule combined:</strong>{" "}
        {comboAdds === 0
          ? "adding the private-read + first-time-recipient rule caught no extra sessions here: everything the rule catches, model v2 already catches."
          : `the rule adds ${comboAdds} extra detection(s) on top of model v2.`}
      </p>
    </section>
  );
}

function Compare({ label, a, b, lowerIsBetter = false }: { label: string; a: number | null; b: number | null; lowerIsBetter?: boolean }) {
  const better = a !== null && b !== null && (lowerIsBetter ? b < a : b > a);
  const worse = a !== null && b !== null && (lowerIsBetter ? b > a : b < a);
  return (
    <div className="compare">
      <span className="eyebrow">{label}</span>
      <div className="compare-row">
        <span className="compare-old">v1 {fmtPct(a)}</span>
        <span aria-hidden>→</span>
        <span className="compare-new">v2 {fmtPct(b)}</span>
        {better && <span className="badge badge-ok">▲ better</span>}
        {worse && <span className="badge badge-bad">▼ worse</span>}
      </div>
    </div>
  );
}

function MetricsTable({ metrics, order, positiveLabel, negativeLabel, extra = false }: {
  metrics: Record<string, Metrics>;
  order: string[];
  positiveLabel: string;
  negativeLabel: string;
  extra?: boolean;
}) {
  return (
    <div className="table-wrap">
      <table className="table metrics">
        <thead>
          <tr>
            <th>Method</th>
            <th className="num">Precision</th>
            <th className="num">Recall</th>
            <th className="num">False-positive rate</th>
            <th className="num">Caught / {positiveLabel}</th>
            <th className="num">False alarms / {negativeLabel}</th>
            {extra && <th className="num">Insiders caught</th>}
            {extra && <th className="num">Alerts per 1,000 days</th>}
          </tr>
        </thead>
        <tbody>
          {order.filter((k) => metrics[k]).map((k) => {
            const m = metrics[k];
            return (
              <tr key={k} className={k === "isolation_forest" ? "row-hl" : ""}>
                <td>{m.name}</td>
                <td className="num">{fmtPct(m.precision)}</td>
                <td className="num">{fmtPct(m.recall)}</td>
                <td className="num">{fmtPct(m.false_positive_rate)}</td>
                <td className="num">
                  {m.tp.toLocaleString()} / {m.n_suspicious.toLocaleString()}
                </td>
                <td className="num">
                  {m.fp.toLocaleString()} / {m.n_routine.toLocaleString()}
                </td>
                {extra && (
                  <td className="num">
                    {m.insiders_caught} / {m.insiders_total}
                  </td>
                )}
                {extra && <td className="num">{m.alerts_per_1000_user_days?.toFixed(1)}</td>}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Kpis({ e }: { e: Ev }) {
  const m = e.test_metrics.isolation_forest;
  const v1 = e.test_metrics.isolation_forest_v1;
  const leak = e.by_variant.find((v) => v.scenario === "summary_leak");
  const tiles = [
    { label: "Recall", value: fmtPct(m.recall), sub: `${m.tp} of ${m.n_suspicious} suspicious caught · v1 was ${fmtPct(v1.recall)}` },
    { label: "Precision", value: fmtPct(m.precision), sub: `${m.tp} of ${m.tp + m.fp} alerts were real · v1 was ${fmtPct(v1.precision)}` },
    { label: "False-positive rate", value: fmtPct(m.false_positive_rate), sub: `${m.fp} of ${m.n_routine} routine sessions flagged · v1 was ${fmtPct(v1.false_positive_rate)}` },
    leak && { label: "Never-seen attack", value: fmtPct(leak.isolation_forest), sub: `of ${leak.n} “summary leak” sessions caught · v1 was ${fmtPct(leak.isolation_forest_v1)}` },
  ].filter(Boolean) as { label: string; value: string; sub: string }[];
  return <KpiRow prefix="Model v2" tiles={tiles} />;
}

function KpiRow({ prefix, tiles }: { prefix: string; tiles: { label: string; value: string; sub: string }[] }) {
  return (
    <div className="kpis">
      {tiles.map((t) => (
        <div key={t.label} className="kpi">
          <span className="eyebrow">
            {prefix} · {t.label}
          </span>
          <span className="kpi-value">{t.value}</span>
          <span className="kpi-sub">{t.sub}</span>
        </div>
      ))}
    </div>
  );
}

function Confusion({ m, hl, pos, neg }: { m: Metrics; hl: boolean; pos: string; neg: string }) {
  return (
    <div className={`matrix ${hl ? "hl" : ""}`}>
      <div className="matrix-title">{m.name}</div>
      <table>
        <thead>
          <tr>
            <th />
            <th>Flagged</th>
            <th>Not flagged</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <th>{pos}</th>
            <td className="cell-good">
              {m.tp.toLocaleString()}
              <small>caught</small>
            </td>
            <td className="cell-bad">
              {m.fn.toLocaleString()}
              <small>missed</small>
            </td>
          </tr>
          <tr>
            <th>{neg}</th>
            <td className="cell-bad">
              {m.fp.toLocaleString()}
              <small>false alarm</small>
            </td>
            <td className="cell-good">
              {m.tn.toLocaleString()}
              <small>correctly quiet</small>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function ExampleTable({ title, rows }: { title: string; rows: Example[] }) {
  return (
    <section className="panel">
      <h3>{title}</h3>
      {rows.length === 0 ? (
        <Empty>None on the test set.</Empty>
      ) : (
        <table className="table small-table">
          <thead>
            <tr>
              <th>Session</th>
              <th>Variant</th>
              <th>Score</th>
              <th>Notable feature values</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.session_id}>
                <td className="mono">{r.session_id}</td>
                <td>{r.scenario.replaceAll("_", " ")}</td>
                <td className="num">{r.score.toFixed(3)}</td>
                <td className="small">
                  private reads: {r.features.total_private_reads}; before external send:{" "}
                  {r.features.private_reads_before_external_send}; first-time recipients: {r.features.first_time_recipient_count};
                  minutes: {r.features.session_minutes?.toFixed(0)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

// ---------------- CERT benchmark ----------------

const CERT_ORDER = ["isolation_forest", "model_or_rule", "after_hours_usb_rule", "volume_rule"];
const SCENARIO_NAMES: Record<number, string> = {
  1: "1 · After-hours activity, USB use, data uploaded to a leak site",
  2: "2 · Job hunting, then stealing data on a thumb drive before leaving",
  3: "3 · Disgruntled admin installs a keylogger and sends a mass email",
};

function CertView() {
  const ev = useLoad(api.certEvaluation);
  if (ev.loading) return <Loading what="Loading CERT results" />;
  if (ev.error) return <ErrorState error={ev.error} retry={ev.reload} />;
  const c: CertEvaluation = ev.data!;
  if (!c.available || !c.test_metrics || !c.dataset) {
    return (
      <Empty>
        CERT results aren't available on this server. Run <code>python -m app.cert</code> after downloading the dataset
        (see README).
      </Empty>
    );
  }
  const m = c.test_metrics.isolation_forest;
  const d = c.dataset;
  const t = d.splits.test;
  return (
    <>
      <div className="status-banner banner-muted">
        📚 {c.source}. {c.note} Citation: {c.citation}
      </div>
      <KpiRow
        prefix="Isolation Forest"
        tiles={[
          { label: "Insiders caught", value: `${m.insiders_caught} / ${m.insiders_total}`, sub: "test insiders flagged on at least one malicious day" },
          { label: "Malicious days caught", value: fmtPct(m.recall), sub: `${m.tp.toLocaleString()} of ${m.n_suspicious.toLocaleString()} malicious user-days` },
          { label: "Precision", value: fmtPct(m.precision), sub: `${m.tp.toLocaleString()} of ${(m.tp + m.fp).toLocaleString()} alerts were real; insider days are rare` },
          { label: "Alert volume", value: m.alerts_per_1000_user_days!.toFixed(1), sub: "alerts per 1,000 user-days an analyst would review" },
        ]}
      />
      <section className="panel">
        <h3>Held-out test results (unit: one employee-day)</h3>
        <p className="small muted">
          {d.users.toLocaleString()} employees, {d.insiders} labelled insiders, {d.user_days.toLocaleString()} user-days, of
          which {d.malicious_user_days.toLocaleString()} contain malicious activity. Split by employee: train{" "}
          {d.splits.train.users} normal employees only; validation {d.splits.val.users} employees (threshold only); test{" "}
          {t.users} employees, {t.user_days.toLocaleString()} days, {t.malicious_user_days} malicious (
          {fmtPct(d.test_malicious_share)}). Threshold: {c.threshold_rule?.toLowerCase()}. {d.not_used}
        </p>
        <MetricsTable metrics={c.test_metrics} order={CERT_ORDER} positiveLabel="malicious days" negativeLabel="normal days" extra />
      </section>
      <section className="panel">
        <h3>Confusion matrices (test set, n = {m.n.toLocaleString()} user-days)</h3>
        <div className="matrices">
          {["isolation_forest", "after_hours_usb_rule", "volume_rule"].map((k) => (
            <Confusion key={k} m={c.test_metrics![k]} hl={k === "isolation_forest"} pos="Malicious" neg="Normal" />
          ))}
        </div>
      </section>
      <section className="panel">
        <h3>Malicious days caught, by CERT scenario</h3>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Scenario</th>
                <th className="num">Test insiders</th>
                <th className="num">Malicious days</th>
                <th className="num">Isolation Forest</th>
                <th className="num">After-hours USB rule</th>
                <th className="num">Volume rule</th>
              </tr>
            </thead>
            <tbody>
              {c.by_scenario!.map((s) => (
                <tr key={s.scenario}>
                  <td>{SCENARIO_NAMES[s.scenario] ?? s.scenario}</td>
                  <td className="num">{s.insiders}</td>
                  <td className="num">{s.malicious_days}</td>
                  {(["isolation_forest", "after_hours_usb_rule", "volume_rule"] as const).map((k) => (
                    <td key={k}>{s[k] === null ? "n/a" : <MiniBar value={s[k] as number} model={k === "isolation_forest"} />}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
