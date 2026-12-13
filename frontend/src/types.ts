export type Role = 'operations' | 'product_manager' | 'engineer' | 'admin';

export interface ToolTraceItem {
  tool_name: string;
  args: Record<string, unknown>;
  allowed: boolean;
  summary: string;
  duration_ms: number;
}

export interface ClassificationRevision {
  category: string;
  confidence: number;
  rationale: string;
  evidence: string[];
  revised_at: string;
}

export interface KnownFact {
  key: string;
  value: string;
  source: string;
  stakeholder?: string;
  recorded_at: string;
}

export interface Hypothesis {
  id: string;
  description: string;
  status: string;
  evidence: string;
}

export interface BeliefState {
  classification: string;
  classification_confidence: number;
  classification_rationale: string;
  classification_history: ClassificationRevision[];
  user_intent: string;
  expected_behavior: string;
  actual_behavior: string;
  known_facts: KnownFact[];
  open_questions: string[];
  asked_questions: string[];
  challenged_assumptions: string[];
  hypotheses: Hypothesis[];
  ready_for_resolution: boolean;
}

export interface CaseSummary {
  id: string;
  title: string;
  status: string;
  classification: string;
  confidence: number;
  reporter_name: string;
  reporter_role: Role;
  total_tokens: number;
  total_cost_usd: number;
  created_at: string;
  updated_at: string;
}

export interface ThreadItem {
  id: string;
  case_id: string;
  title: string;
  stakeholder_name: string;
  stakeholder_role: Role;
  created_at: string;
}

export interface MessageItem {
  id: string;
  case_id: string;
  thread_id: string;
  sender_type: 'user' | 'agent' | 'system';
  sender_name: string;
  sender_role: string;
  content: string;
  tool_trace: ToolTraceItem[];
  created_at: string;
}

export interface PrdVersion {
  id: string;
  version: number;
  status: string;
  content_md: string;
  agreed_decisions: string[];
  acceptance_criteria: string[];
  success_metrics: string[];
  approved_by?: string;
  created_at: string;
}

export interface ConflictItem {
  id: string;
  topic: string;
  stakeholder_a: string;
  statement_a: string;
  stakeholder_b: string;
  statement_b: string;
  status: 'open' | 'resolved';
  resolution?: string;
  resolved_by?: string;
  created_at: string;
}

export interface PullRequestItem {
  id: string;
  title: string;
  branch_name: string;
  target_file: string;
  diff_text: string;
  test_summary: string;
  status: string;
  reviewed_by?: string;
  review_comment?: string;
  created_at: string;
}

export interface TicketItem {
  id: string;
  ticket_type: string;
  title: string;
  description: string;
  assignee_team: string;
  priority: string;
  status: string;
  blockers: string[];
  dependencies: string[];
}

export interface FollowUpItem {
  id: string;
  target_stakeholder: string;
  target_role: string;
  reason: string;
  message: string;
  status: string;
}

export interface AuditEventItem {
  id: number;
  actor_name: string;
  actor_role: string;
  event_type: string;
  detail: Record<string, unknown>;
  created_at: string;
}

export interface CaseDetail {
  id: string;
  title: string;
  status: string;
  reporter_name: string;
  reporter_role: Role;
  belief_state: BeliefState;
  total_tokens: number;
  total_cost_usd: number;
  created_at: string;
  updated_at: string;
  threads: ThreadItem[];
  messages: MessageItem[];
  prd_versions: PrdVersion[];
  conflicts: ConflictItem[];
  pull_requests: PullRequestItem[];
  tickets: TicketItem[];
  follow_ups: FollowUpItem[];
  audit_events: AuditEventItem[];
}

export interface KnowledgeItem {
  id: string;
  title: string;
  kind: string;
  status: string;
  content: string;
  tags: string[];
  score?: number;
}

export interface EvalCaseResult {
  id: string;
  name: string;
  passed: boolean;
  score: number;
  checks: { name: string; passed: boolean; detail: string }[];
  latency_ms: number;
  total_cost_usd: number;
}

export interface EvalSuiteResult {
  status: string;
  ran_at?: string;
  summary?: {
    total_cases: number;
    passed_cases: number;
    pass_rate: number;
    avg_score: number;
    total_latency_ms: number;
    total_cost_usd: number;
  };
  cases: EvalCaseResult[];
}
