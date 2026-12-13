import type {
  CaseDetail,
  CaseSummary,
  EvalSuiteResult,
  KnowledgeItem,
  Role,
} from './types';

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  if (!res.ok) {
    const errBody = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(errBody.detail || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () =>
    request<{
      status: string;
      llm_mode: string;
      fast_model: string;
      reasoning_model: string;
      knowledge_items: number;
      total_cases: number;
    }>('/api/health'),

  listCases: () => request<CaseSummary[]>('/api/cases'),

  createCase: (payload: {
    title: string;
    initial_message: string;
    reporter_name: string;
    reporter_role: Role;
  }) =>
    request<{ case: CaseDetail }>('/api/cases', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getCase: (id: string) => request<CaseDetail>(`/api/cases/${id}`),

  createThread: (
    caseId: string,
    payload: { title: string; stakeholder_name: string; stakeholder_role: Role },
  ) =>
    request(`/api/cases/${caseId}/threads`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  postMessage: (
    caseId: string,
    payload: {
      content: string;
      sender_name: string;
      sender_role: Role;
      thread_id?: string;
    },
  ) =>
    request<{ case: CaseDetail }>(`/api/cases/${caseId}/messages`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  decidePr: (
    caseId: string,
    prId: string,
    payload: { actor_name: string; actor_role: Role; decision: 'approved' | 'rejected'; comment: string },
  ) =>
    request<CaseDetail>(`/api/cases/${caseId}/prs/${prId}/decide`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  decidePrd: (
    caseId: string,
    prdId: string,
    payload: { actor_name: string; actor_role: Role; decision: 'approved' | 'rejected'; comment: string },
  ) =>
    request<CaseDetail>(`/api/cases/${caseId}/prds/${prdId}/decide`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  resolveConflict: (
    caseId: string,
    conflictId: string,
    payload: {
      actor_name: string;
      actor_role: Role;
      chosen_option: 'A' | 'B' | 'merged';
      merged_decision: string;
    },
  ) =>
    request<CaseDetail>(`/api/cases/${caseId}/conflicts/${conflictId}/resolve`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  validateClosure: (
    caseId: string,
    payload: { actor_name: string; actor_role: Role; resolved_successfully: boolean; notes: string },
  ) =>
    request<{ case: CaseDetail }>(`/api/cases/${caseId}/validate`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  updateTicketStatus: (
    caseId: string,
    ticketId: string,
    payload: { actor_name: string; actor_role: Role; status: string; blocker?: string },
  ) =>
    request<CaseDetail>(`/api/cases/${caseId}/tickets/${ticketId}/status`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  updateFollowUp: (
    caseId: string,
    followUpId: string,
    payload: { actor_name: string; actor_role: Role; status: string; note?: string },
  ) =>
    request<CaseDetail>(`/api/cases/${caseId}/followups/${followUpId}/resolve`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  submitFeedback: (
    caseId: string,
    payload: { actor_name: string; actor_role: Role; correction: string },
  ) =>
    request(`/api/cases/${caseId}/feedback`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  searchKnowledge: (q = '') =>
    request<KnowledgeItem[]>(`/api/knowledge${q ? `?q=${encodeURIComponent(q)}` : ''}`),

  ingestKnowledge: (payload: {
    title: string;
    kind: string;
    content: string;
    tags: string[];
    status: string;
    actor_role: Role;
  }) =>
    request('/api/knowledge', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  telemetrySummary: () =>
    request<{
      by_model: {
        model: string;
        calls: number;
        input_tokens: number;
        output_tokens: number;
        total_cost_usd: number;
        avg_latency_ms: number;
      }[];
    }>('/api/telemetry/summary'),

  getLatestEvals: () => request<EvalSuiteResult>('/api/evals/latest'),
  runEvals: () => request<EvalSuiteResult>('/api/evals/run', { method: 'POST' }),
};
