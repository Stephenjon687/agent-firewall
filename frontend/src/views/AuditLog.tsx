import { useState } from "react";
import { api, type AuditRow } from "../api";
import { ACTION_LABELS, DecisionBadge, Empty, ErrorState, fmtTime, Icon, Loading, useLoad } from "../components";

const SESSION_SHORT: Record<string, string> = {
  "demo-routine-budget": "A · routine budget",
  "demo-rapid-private-send": "B · rapid private",
  "demo-sponsor-update": "C · sponsor update",
};
const SESSIONS = ["demo-routine-budget", "demo-rapid-private-send", "demo-sponsor-update"];
const ACTIONS = ["read_document", "create_draft", "request_send", "approve", "edit_request", "execute_send"];
const DECISIONS = ["allowed", "blocked", "approval_required", "approved", "superseded", "rejected", "sent"];

function details(r: AuditRow): string {
  const m = r.metadata;
  const parts: string[] = [];
  if (m.doc_id) parts.push(`${m.doc_id}${m.classification ? ` (${m.classification})` : ""}`);
  if (m.recipient) parts.push(`to ${m.recipient}`);
  if (Array.isArray(m.attachments) && m.attachments.length)
    parts.push(`attach: ${m.attachments.map((a: any) => (typeof a === "string" ? a : `${a.doc_id} (${a.classification})`)).join(", ")}`);
  if (m.source_doc_ids) parts.push(`sources: ${m.source_doc_ids.join(", ")}`);
  if (m.material_classification) parts.push(`material: ${m.material_classification}`);
  if (m.changed_fields?.length) parts.push(`changed: ${m.changed_fields.join(", ")}`);
  if (m.approved_by) parts.push(`approved by ${m.approved_by}`);
  return parts.join(" · ");
}

export default function AuditLog() {
  const [filters, setFilters] = useState({ session_id: "", action: "", decision: "" });
  const audit = useLoad(() => api.audit(filters), [filters.session_id, filters.action, filters.decision]);
  const set = (k: keyof typeof filters) => (e: React.ChangeEvent<HTMLSelectElement>) => setFilters({ ...filters, [k]: e.target.value });

  return (
    <div className="view">
      <div className="toolbar">
        <label className="field-inline">
          Session
          <select value={filters.session_id} onChange={set("session_id")}>
            <option value="">All</option>
            {SESSIONS.map((s) => (
              <option key={s} value={s}>
                {SESSION_SHORT[s]}
              </option>
            ))}
          </select>
        </label>
        <label className="field-inline">
          Action
          <select value={filters.action} onChange={set("action")}>
            <option value="">All</option>
            {ACTIONS.map((a) => (
              <option key={a} value={a}>
                {ACTION_LABELS[a]}
              </option>
            ))}
          </select>
        </label>
        <label className="field-inline">
          Outcome
          <select value={filters.decision} onChange={set("decision")}>
            <option value="">All</option>
            {DECISIONS.map((d) => (
              <option key={d}>{d}</option>
            ))}
          </select>
        </label>
        <button className="btn" onClick={audit.reload}>
          ↻ Refresh
        </button>
        <span className="progress-text">{audit.data ? `${audit.data.length} entries` : ""}</span>
      </div>
      <p className="small muted">
        The audit log stores who acted, what was decided, the matched rule and the outcome. It stores ids, classifications
        and recipients only, never message bodies or document contents.
      </p>
      {audit.loading && !audit.data ? (
        <Loading what="Loading audit log" />
      ) : audit.error ? (
        <ErrorState error={audit.error} retry={audit.reload} />
      ) : !audit.data?.length ? (
        <Empty>No audit entries match these filters.</Empty>
      ) : (
        <div className="panel table-wrap" style={{ padding: 0 }}>
        <table className="table audit">
          <thead>
            <tr>
              <th>Time</th>
              <th>Session</th>
              <th>Who</th>
              <th>Action</th>
              <th>Decision</th>
              <th>Rule</th>
              <th>Outcome</th>
              <th>Details</th>
              <th>Approval → Outbox</th>
            </tr>
          </thead>
          <tbody>
            {audit.data.map((r) => (
              <tr key={r.id}>
                <td>{fmtTime(r.ts)}</td>
                <td className="small">{r.session_id ? SESSION_SHORT[r.session_id] ?? r.session_id : "-"}</td>
                <td>{r.actor}</td>
                <td>
                  <span style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
                    <Icon name={r.action} size={16} />
                    {ACTION_LABELS[r.action] ?? r.action}
                  </span>
                </td>
                <td>
                  <DecisionBadge decision={r.decision} />
                </td>
                <td>
                  <code>{r.rule_id ?? "-"}</code>
                </td>
                <td>{r.outcome}</td>
                <td className="small">{details(r)}</td>
                <td className="mono small">
                  {r.approval_id ?? ""}
                  {r.outbox_id ? ` → ${r.outbox_id}` : ""}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      )}
    </div>
  );
}
