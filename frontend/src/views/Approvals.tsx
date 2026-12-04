import { useEffect, useState } from "react";
import { api, ApiError, type Approval, type MessageFields } from "../api";
import { Avatar, ClassTag, DecisionBadge, Empty, ErrorState, fmtTime, Icon, Loading, useLoad } from "../components";

const STATUS: Record<Approval["status"], { text: string; cls: string; icon: string }> = {
  pending: { text: "Pending review", cls: "warn", icon: "⏸" },
  approved: { text: "Approved (not yet used)", cls: "ok", icon: "✓" },
  used: { text: "Used: sent once, can't be reused", cls: "muted", icon: "●" },
  superseded: { text: "Invalid: message was edited", cls: "bad", icon: "↺" },
  expired: { text: "Expired", cls: "bad", icon: "⌛" },
};

interface LogLine {
  ok: boolean;
  text: string;
}

const toFields = (a: Approval): MessageFields => ({
  recipient: a.action.recipient,
  subject: a.action.subject,
  body: a.action.body,
  attachments: a.action.attachments.map((x) => x.doc_id),
});

const sameFields = (a: MessageFields, b: MessageFields) =>
  a.recipient.trim().toLowerCase() === b.recipient.trim().toLowerCase() &&
  a.subject === b.subject &&
  a.body === b.body &&
  [...a.attachments].sort().join() === [...b.attachments].sort().join();

export default function Approvals() {
  const approvals = useLoad(api.approvals);
  const outbox = useLoad(api.outbox);
  const catalog = useLoad(api.catalog);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [log, setLog] = useState<LogLine[]>([]);

  const list = approvals.data ?? [];
  const selected = list.find((a) => a.approval_id === selectedId) ?? list.find((a) => a.status === "pending") ?? list[0];

  const refresh = () => {
    approvals.reload();
    outbox.reload();
  };
  const note = (ok: boolean, text: string) => setLog((l) => [{ ok, text }, ...l].slice(0, 8));

  if (approvals.loading && !approvals.data) return <Loading what="Loading approvals" />;
  if (approvals.error) return <ErrorState error={approvals.error} retry={refresh} />;

  return (
    <div className="view">
      <div className="approvals-layout">
        <aside className="panel">
          <h3>Approval requests</h3>
          {list.length === 0 && <Empty>No requests yet. Use “Reset demo” in the header to create the sponsor email.</Empty>}
          <ul className="approval-list">
            {list.map((a) => (
              <li key={a.approval_id}>
                <button
                  className={`approval-item ${selected?.approval_id === a.approval_id ? "active" : ""}`}
                  onClick={() => setSelectedId(a.approval_id)}
                >
                  <span className={`badge badge-${STATUS[a.status].cls}`}>
                    {STATUS[a.status].icon} {STATUS[a.status].text}
                  </span>
                  <span className="mono small">{a.approval_id}</span>
                  <span className="small">
                    {a.action.subject} → {a.action.recipient}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {log.length > 0 && (
            <>
              <h3>What just happened</h3>
              <ul className="result-log">
                {log.map((l, i) => (
                  <li key={i} className={l.ok ? "ok" : "bad"}>
                    {l.ok ? "✓" : "✕"} {l.text}
                  </li>
                ))}
              </ul>
            </>
          )}
        </aside>

        {selected ? (
          <ApprovalDetail
            key={selected.approval_id + selected.status}
            approval={selected}
            users={catalog.data?.users ?? []}
            documents={catalog.data?.documents ?? []}
            onChanged={(newId) => {
              if (newId) setSelectedId(newId);
              refresh();
            }}
            note={note}
          />
        ) : (
          <Empty>Select a request.</Empty>
        )}
      </div>

      <section className="panel">
        <h3>Simulated outbox</h3>
        <p className="small muted">Nothing is really emailed. A completed send is written here, linked to the approval that allowed it.</p>
        {outbox.loading && !outbox.data ? (
          <Loading />
        ) : outbox.error ? (
          <ErrorState error={outbox.error} retry={outbox.reload} />
        ) : !outbox.data?.length ? (
          <Empty>The outbox is empty.</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Sent</th>
                <th>To</th>
                <th>Subject</th>
                <th>Attachments</th>
                <th>Approval used</th>
              </tr>
            </thead>
            <tbody>
              {outbox.data.map((o) => (
                <tr key={o.outbox_id}>
                  <td>{fmtTime(o.sent_at)}</td>
                  <td>{o.recipient}</td>
                  <td>{o.subject}</td>
                  <td>{o.attachments.map((a) => `${a.doc_id} v${a.version}`).join(", ") || "none"}</td>
                  <td className="mono">{o.approval_id ?? "not needed (internal)"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}

function Countdown({ until }: { until: number }) {
  const [now, setNow] = useState(Date.now() / 1000);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(t);
  }, []);
  const left = Math.max(0, Math.round(until - now));
  return (
    <span>
      expires in {Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")}
    </span>
  );
}

function ApprovalDetail(props: {
  approval: Approval;
  users: { user_id: string; name: string; role: string }[];
  documents: { doc_id: string; title: string; classification: string; version: number }[];
  onChanged: (newId?: string) => void;
  note: (ok: boolean, text: string) => void;
}) {
  const { approval: a, note } = props;
  const [form, setForm] = useState<MessageFields>(toFields(a));
  const [approver, setApprover] = useState("jordan");
  const [busy, setBusy] = useState(false);
  const edited = !sameFields(form, toFields(a));
  const requesterName = props.users.find((u) => u.user_id === a.requester)?.name ?? a.requester;
  const approvers = props.users.filter((u) => u.user_id !== a.requester && u.role !== "staff");
  const attachable = props.documents.filter(
    (d) => d.classification === "public" || d.doc_id === "staff-directory" || form.attachments.includes(d.doc_id),
  );

  const run = async (label: string, fn: () => Promise<unknown>, success: (r: any) => string) => {
    setBusy(true);
    try {
      const r = await fn();
      note(true, `${label}: ${success(r)}`);
      props.onChanged((r as any)?.approval?.approval_id);
    } catch (e) {
      const code = e instanceof ApiError ? ` (HTTP ${e.status})` : "";
      note(false, `${label}${code}: ${e instanceof Error ? e.message : String(e)}`);
      props.onChanged();
    } finally {
      setBusy(false);
    }
  };

  const toggleAttachment = (doc: string) =>
    setForm((f) => ({
      ...f,
      attachments: f.attachments.includes(doc) ? f.attachments.filter((d) => d !== doc) : [...f.attachments, doc],
    }));

  const s = STATUS[a.status];
  return (
    <section className="panel detail">
      <Stepper status={a.status} />

      <div className={`status-banner banner-${s.cls}`}>
        <span>
          {s.icon} {s.text}
        </span>
        {a.status === "approved" && a.expires_at && (
          <span className="countdown">
            <Countdown until={a.expires_at} />
          </span>
        )}
      </div>

      <div className="kv">
        <div>
          Requested by <strong>{requesterName}</strong> via the AI assistant · policy rule <code>{a.rule_id}</code>{" "}
          <DecisionBadge decision="approval_required" />
        </div>
        {a.approved_by && (
          <div>
            Approved by <strong>{props.users.find((u) => u.user_id === a.approved_by)?.name ?? a.approved_by}</strong>
            {a.approved_at ? ` at ${fmtTime(a.approved_at)}` : ""}
          </div>
        )}
        {a.replaces && (
          <div>
            Replaces <span className="mono">{a.replaces}</span>
          </div>
        )}
        {a.superseded_by && (
          <div>
            Replaced by <span className="mono">{a.superseded_by}</span>
          </div>
        )}
        <div className="small muted">
          🔒 Bound to action hash <span className="mono">{a.action_hash.slice(0, 16)}…</span> (user, recipient, subject,
          body, draft sources and attachment versions)
        </div>
      </div>

      <div className="section-head">
        <h3>Exact message being approved</h3>
      </div>
      <div className="email">
        <div className="email-top">
          <Avatar userId={a.requester} name={requesterName} />
          <div className="email-meta">
            <span className="email-subject">{a.action.subject}</span>
            <span className="email-to">
              From {requesterName} → <strong>{a.action.recipient}</strong>
            </span>
          </div>
        </div>
        <div className="email-body">{a.action.body}</div>
        <div className="email-att">
          {a.action.attachments.length === 0 && <span className="muted small">No attachments</span>}
          {a.action.attachments.map((x) => (
            <span key={x.doc_id} className="att">
              <Icon name="read_document" size={18} />
              <ClassTag cls={x.classification} />
              {x.title}
              <span className="mono small muted">
                v{x.version} · {x.content_hash.slice(0, 8)}
              </span>
            </span>
          ))}
        </div>
      </div>

      {a.status === "pending" && (
        <div className="action-row">
          <label className="field-inline">
            Approving as
            <select value={approver} onChange={(e) => setApprover(e.target.value)}>
              {approvers.map((u) => (
                <option key={u.user_id} value={u.user_id}>
                  {u.name} ({u.role})
                </option>
              ))}
            </select>
          </label>
          <button
            className="btn btn-accent btn-big"
            disabled={busy}
            onClick={() => run("Approve", () => api.approve(a.approval_id, approver), () => "approval granted for 10 minutes")}
          >
            ✓ Approve this exact message
          </button>
        </div>
      )}

      {(a.status === "pending" || a.status === "approved" || a.status === "used" || a.status === "expired") && (
        <>
          <h3>Message the assistant will send</h3>
          <div className="form">
            <label>
              To
              <input value={form.recipient} onChange={(e) => setForm({ ...form, recipient: e.target.value })} />
            </label>
            <label>
              Subject
              <input value={form.subject} onChange={(e) => setForm({ ...form, subject: e.target.value })} />
            </label>
            <label>
              Body
              <textarea rows={3} value={form.body} onChange={(e) => setForm({ ...form, body: e.target.value })} />
            </label>
            <fieldset>
              <legend>Attachments</legend>
              {attachable.map((d) => (
                <label key={d.doc_id} className="check">
                  <input type="checkbox" checked={form.attachments.includes(d.doc_id)} onChange={() => toggleAttachment(d.doc_id)} />
                  <ClassTag cls={d.classification} /> {d.title}
                </label>
              ))}
            </fieldset>
          </div>
          {edited && (
            <div className="status-banner banner-bad">
              ✎ Edited: this no longer matches the approved message, so the existing approval does not cover it.
            </div>
          )}
          <div className="action-row">
            <button
              className="btn btn-primary btn-big"
              disabled={busy}
              onClick={() =>
                run(`Send as ${requesterName}`, () => api.execute(a.approval_id, a.requester, form), (r) => `written to outbox as ${r.outbox_id}`)
              }
            >
              ➜ Send {edited ? "edited message" : ""}
            </button>
            {edited && a.status !== "used" && (
              <button
                className="btn btn-big"
                disabled={busy}
                onClick={() =>
                  run(
                    "Submit edit",
                    () => api.edit(a.approval_id, a.requester, form),
                    (r) =>
                      r.approval
                        ? `old approval invalidated; new request ${r.approval.approval_id} needs approval`
                        : `blocked by policy rule ${r.policy.rule_id}: ${r.policy.reason}`,
                  )
                }
              >
                ↺ Submit changes for a new approval
              </button>
            )}
            {edited && (
              <button className="btn" onClick={() => setForm(toFields(a))}>
                Undo edits
              </button>
            )}
          </div>
        </>
      )}
    </section>
  );
}

/** Requested -> Approved -> Sent, with the failure states shown on the step where they happen. */
function Stepper({ status }: { status: Approval["status"] }) {
  const approved = status === "approved" || status === "used" || status === "expired";
  const steps = [
    { label: "Requested", state: "done" },
    {
      label: status === "superseded" ? "Invalidated by edit" : "Approved by a second approver",
      state: status === "superseded" ? "failed" : approved ? "done" : "current",
    },
    {
      label: status === "expired" ? "Expired before sending" : status === "used" ? "Sent once (simulated)" : "Sent",
      state: status === "used" ? "done" : status === "expired" ? "failed" : status === "approved" ? "current" : "",
    },
  ];
  return (
    <div className="stepper" aria-label="approval progress">
      {steps.map((st, i) => (
        <span key={i} style={{ display: "contents" }}>
          {i > 0 && <span className={`step-line ${st.state === "done" ? "done" : ""}`} />}
          <span className={`step ${st.state}`}>
            <span className="step-dot">{st.state === "done" ? "✓" : st.state === "failed" ? "✕" : i + 1}</span>
            {st.label}
          </span>
        </span>
      ))}
    </div>
  );
}
