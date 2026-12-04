// Typed wrappers around the FastAPI endpoints.

export type Decision = "allowed" | "blocked" | "approval_required";

export interface PolicyDecision {
  decision: Decision;
  rule_id: string;
  reason: string;
  details: Record<string, unknown>;
}

export interface DocRef {
  doc_id: string;
  title: string;
  classification: "public" | "internal" | "private";
}

export interface ReplayEvent {
  event_id: string;
  t: number;
  actor: string;
  action: "read_document" | "create_draft" | "request_send";
  params: Record<string, any>;
  policy: PolicyDecision;
  documents: DocRef[];
}

export interface FeatureComparison {
  feature: string;
  value: number;
  typical_low: number;
  typical_median: number;
  typical_high: number;
  position: "typical" | "above typical" | "below typical";
  description: string;
}

export interface ModelResult {
  status: "scored" | "insufficient_activity";
  score?: number;
  threshold: number;
  alert?: boolean;
  reason?: string;
  n_events: number;
  features?: Record<string, number>;
  feature_comparisons?: FeatureComparison[];
}

export interface SessionSummary {
  session_id: string;
  title: string;
  description: string;
  actor: string;
  actor_name: string;
  actor_role: string;
  start_time: string;
  n_events: number;
}

export interface Replay {
  session: SessionSummary;
  revealed: number;
  total: number;
  complete: boolean;
  events: ReplayEvent[];
  model: ModelResult;
  final?: { policy_counts: Record<Decision, number>; model: ModelResult };
}

export interface Attachment {
  doc_id: string;
  version: number;
  content_hash: string;
  title: string;
  classification: string;
}

export interface Approval {
  approval_id: string;
  requester: string;
  session_id: string;
  rule_id: string;
  status: "pending" | "approved" | "used" | "superseded" | "expired";
  created_at: number;
  approved_by: string | null;
  approved_at: number | null;
  expires_at: number | null;
  used_at: number | null;
  superseded_by: string | null;
  replaces: string | null;
  action_hash: string;
  action: {
    requester: string;
    recipient: string;
    subject: string;
    body: string;
    draft_id: string | null;
    draft_sources: string[];
    attachments: Attachment[];
  };
}

export interface OutboxItem {
  outbox_id: string;
  approval_id: string | null;
  requester: string;
  recipient: string;
  subject: string;
  body: string;
  attachments: { doc_id: string; version: number }[];
  sent_at: number;
}

export interface AuditRow {
  id: number;
  ts: number;
  session_id: string | null;
  actor: string;
  action: string;
  decision: string;
  rule_id: string | null;
  outcome: string;
  metadata: Record<string, any>;
  approval_id: string | null;
  outbox_id: string | null;
}

export interface Metrics {
  name: string;
  precision: number | null;
  recall: number | null;
  false_positive_rate: number | null;
  tp: number;
  fp: number;
  tn: number;
  fn: number;
  n: number;
  n_suspicious: number;
  n_routine: number;
  insiders_caught?: number;
  insiders_total?: number;
  alerts_per_1000_user_days?: number;
}

export interface Example {
  session_id: string;
  scenario: string;
  score: number;
  n_events: number;
  features: Record<string, number>;
}

export interface Evaluation {
  simulated: boolean;
  note: string;
  dataset: {
    sessions_generated: number;
    too_short_to_score: number;
    scored_sessions: number;
    splits: Record<string, { routine: number; suspicious: number }>;
    held_out_variants: string[];
    test_suspicious_share: number;
  };
  threshold: number;
  threshold_rule: string;
  test_metrics: Record<string, Metrics>;
  threshold_v1: number;
  feature_names_v1: string[];
  feature_names_v2: string[];
  by_variant: {
    scenario: string;
    label: string;
    held_out: boolean;
    n: number;
    isolation_forest: number;
    isolation_forest_v1: number;
    model_or_rule: number;
    doc_count_rule: number;
    private_first_time_rule: number;
  }[];
  false_positive_examples: Example[];
  missed_detection_examples: Example[];
  feature_descriptions: Record<string, string>;
  reference_ranges: Record<string, { p5: number; median: number; p95: number }>;
}

export interface CertEvaluation {
  available: boolean;
  source?: string;
  citation?: string;
  note?: string;
  unit?: string;
  threshold?: number;
  threshold_rule?: string;
  dataset?: {
    users: number;
    insiders: number;
    user_days: number;
    malicious_user_days: number;
    splits: Record<string, { users: number; user_days: number; malicious_user_days: number }>;
    test_malicious_share: number;
    not_used: string;
  };
  features?: string[];
  feature_descriptions?: Record<string, string>;
  test_metrics?: Record<string, Metrics>;
  by_scenario?: { scenario: number; insiders: number; malicious_days: number; [k: string]: number | null }[];
}

export interface Catalog {
  organization: string;
  users: { user_id: string; name: string; role: string }[];
  documents: { doc_id: string; title: string; classification: string; version: number }[];
  rules: Record<string, string>;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

const post = <T,>(path: string, body: unknown) =>
  request<T>(path, { method: "POST", body: JSON.stringify(body) });

export const api = {
  catalog: () => request<Catalog>("/api/catalog"),
  sessions: () => request<SessionSummary[]>("/api/sessions"),
  replay: (id: string, upto: number) => request<Replay>(`/api/sessions/${id}/replay?upto=${upto}`),
  evaluation: () => request<Evaluation>("/api/evaluation"),
  certEvaluation: () => request<CertEvaluation>("/api/evaluation/cert"),
  approvals: () => request<Approval[]>("/api/approvals"),
  approve: (id: string, approver: string) => post<Approval>(`/api/approvals/${id}/approve`, { approver }),
  edit: (id: string, editor: string, msg: MessageFields) =>
    post<{ policy: PolicyDecision; approval: Approval | null }>(`/api/approvals/${id}/edit`, { editor, ...msg }),
  execute: (id: string, requester: string, msg: MessageFields) =>
    post<{ outbox_id: string; approval: Approval }>(`/api/approvals/${id}/execute`, { requester, ...msg }),
  outbox: () => request<OutboxItem[]>("/api/outbox"),
  audit: (filters: Record<string, string>) => {
    const q = new URLSearchParams(Object.entries(filters).filter(([, v]) => v)).toString();
    return request<AuditRow[]>(`/api/audit${q ? "?" + q : ""}`);
  },
  reset: () => post<{ ok: boolean }>("/api/demo/reset", {}),
};

export interface MessageFields {
  recipient: string;
  subject: string;
  body: string;
  attachments: string[];
}
