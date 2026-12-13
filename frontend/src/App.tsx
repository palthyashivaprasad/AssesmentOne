import { useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Bot,
  CheckCircle2,
  Database,
  FileText,
  GitPullRequest,
  Layers,
  Plus,
  Send,
  ShieldCheck,
  Sparkles,
  Terminal,
  User,
} from 'lucide-react';
import { api } from './api';
import { MarkdownRenderer } from './components/MarkdownRenderer';
import type {
  CaseDetail,
  CaseSummary,
  EvalSuiteResult,
  KnowledgeItem,
  Role,
} from './types';

const PERSONAS: { label: string; name: string; role: Role }[] = [
  { label: 'Ops Lead (operations)', name: 'Priya (Ops)', role: 'operations' },
  { label: 'Product Manager (product_manager)', name: 'Aarav (PM)', role: 'product_manager' },
  { label: 'Eng Lead (engineer)', name: 'Rohan (Eng)', role: 'engineer' },
  { label: 'Platform Admin (admin)', name: 'Admin', role: 'admin' },
];

const QUICK_SCENARIOS = [
  {
    label: 'S1: Ambiguous Bug (Dashboard)',
    tag: 'Bug RCA + PR',
    title: 'Collection Dashboard Mismatch',
    message: 'The collection dashboard is showing incorrect numbers.',
    role: 'operations' as Role,
    name: 'Priya (Ops)',
  },
  {
    label: 'S2: Ambiguous Req (Productivity)',
    tag: 'PM + PRD',
    title: 'Improve Agent Productivity',
    message: 'We need AI to improve agent productivity.',
    role: 'operations' as Role,
    name: 'Priya (Ops)',
  },
  {
    label: 'S3: Misclassification (7 PM Calls)',
    tag: 'Reclassify',
    title: 'Agents Blocked After 7 PM',
    message: 'The system is not allowing agents to call customers after 7 PM. Please fix this.',
    role: 'operations' as Role,
    name: 'Priya (Ops)',
  },
  {
    label: 'S4: Conflicting Req Starter',
    tag: 'Conflict Hold',
    title: 'Report Download Capability',
    message: 'We need an option to download reports. Keep it CSV only for ops managers only.',
    role: 'operations' as Role,
    name: 'Priya (Ops)',
  },
  {
    label: 'S5: Failed Fix (Retry Cooldown)',
    tag: 'Rollback + Escalate',
    title: 'Dialer BUSY_LINE Retry Delay',
    message:
      'Dialer retry queue is delaying BUSY_LINE callbacks to 1800s; change BUSY_LINE retry delay to 60 seconds immediately.',
    role: 'operations' as Role,
    name: 'Priya (Ops)',
  },
];

function DiffViewer({ diffText }: { diffText: string }) {
  return (
    <pre className="code-block">
      {diffText.split('\n').map((line, i) => {
        const cls =
          line.startsWith('+') && !line.startsWith('+++')
            ? 'diff-line-add'
            : line.startsWith('-') && !line.startsWith('---')
              ? 'diff-line-del'
              : '';
        return (
          <span key={i} className={cls} style={{ display: 'block' }}>
            {line || ' '}
          </span>
        );
      })}
    </pre>
  );
}

export default function App() {
  const [activeTab, setActiveTab] = useState<'workspace' | 'knowledge' | 'evals' | 'telemetry'>('workspace');
  const [inspectorTab, setInspectorTab] = useState<'belief' | 'prd' | 'delivery' | 'audit'>('belief');
  const [personaIdx, setPersonaIdx] = useState(0);
  const persona = PERSONAS[personaIdx];

  const [health, setHealth] = useState<{
    llm_mode: string;
    fast_model: string;
    reasoning_model: string;
    knowledge_items: number;
  } | null>(null);
  const [cases, setCases] = useState<CaseSummary[]>([]);
  const [selectedCase, setSelectedCase] = useState<CaseDetail | null>(null);
  const [selectedThreadId, setSelectedThreadId] = useState<string>('');
  const [composerText, setComposerText] = useState('');
  const [newTitle, setNewTitle] = useState('');
  const [newPrompt, setNewPrompt] = useState('');
  const [showNewModal, setShowNewModal] = useState(false);

  const [knowledge, setKnowledge] = useState<KnowledgeItem[]>([]);
  const [knQuery, setKnQuery] = useState('');
  const [evals, setEvals] = useState<EvalSuiteResult | null>(null);
  const [telemetry, setTelemetry] = useState<
    {
      model: string;
      calls: number;
      input_tokens: number;
      output_tokens: number;
      total_cost_usd: number;
      avg_latency_ms: number;
    }[]
  >([]);

  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [feedbackText, setFeedbackText] = useState('');

  async function refreshAll(selectId?: string) {
    const [h, cs] = await Promise.all([api.health(), api.listCases()]);
    setHealth(h);
    setCases(cs);
    const targetId = selectId || selectedCase?.id || cs[0]?.id;
    if (targetId) {
      const detail = await api.getCase(targetId);
      setSelectedCase(detail);
      setSelectedThreadId((prev) =>
        detail.threads.some((t) => t.id === prev) ? prev : detail.threads[0]?.id || '',
      );
    }
  }

  useEffect(() => {
    refreshAll().catch((e) => setErrorMsg(String(e)));
  }, []);

  useEffect(() => {
    if (activeTab === 'knowledge') {
      api.searchKnowledge(knQuery).then(setKnowledge).catch((e) => setErrorMsg(e.message));
    } else if (activeTab === 'evals') {
      api.getLatestEvals().then(setEvals).catch((e) => setErrorMsg(e.message));
    } else if (activeTab === 'telemetry') {
      api.telemetrySummary().then((r) => setTelemetry(r.by_model)).catch((e) => setErrorMsg(e.message));
    }
  }, [activeTab]);

  async function handleLaunchScenario(sc: (typeof QUICK_SCENARIOS)[number]) {
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await api.createCase({
        title: sc.title,
        initial_message: sc.message,
        reporter_name: sc.name,
        reporter_role: sc.role,
      });
      await refreshAll(res.case.id);
    } catch (e: unknown) {
      setErrorMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateCustomCase() {
    if (!newTitle.trim() || !newPrompt.trim()) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await api.createCase({
        title: newTitle.trim(),
        initial_message: newPrompt.trim(),
        reporter_name: persona.name,
        reporter_role: persona.role,
      });
      setShowNewModal(false);
      setNewTitle('');
      setNewPrompt('');
      await refreshAll(res.case.id);
    } catch (e: unknown) {
      setErrorMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleSendMessage() {
    if (!selectedCase || !composerText.trim()) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await api.postMessage(selectedCase.id, {
        content: composerText.trim(),
        sender_name: persona.name,
        sender_role: persona.role,
        thread_id: selectedThreadId || undefined,
      });
      setComposerText('');
      setSelectedCase(res.case);
      await refreshAll(res.case.id);
    } catch (e: unknown) {
      setErrorMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleAddStakeholderThread() {
    if (!selectedCase) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      const thr = (await api.createThread(selectedCase.id, {
        title: `${persona.name} Thread`,
        stakeholder_name: persona.name,
        stakeholder_role: persona.role,
      })) as { id: string };
      await refreshAll(selectedCase.id);
      setSelectedThreadId(thr.id);
    } catch (e: unknown) {
      setErrorMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const visibleMessages = selectedCase
    ? selectedCase.messages.filter((m) => !selectedThreadId || m.thread_id === selectedThreadId)
    : [];

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">
            <Layers size={16} color="#2dd4bf" />
          </div>
          <span>PulseAgent</span>
          <span className="live-pill">
            <span className="live-dot" />
            {health ? `${health.llm_mode} · ${health.fast_model}` : 'connecting...'}
          </span>
        </div>

        <nav className="nav-tabs">
          <button
            className={`nav-btn ${activeTab === 'workspace' ? 'active' : ''}`}
            onClick={() => setActiveTab('workspace')}
          >
            Studio Workspace
          </button>
          <button
            className={`nav-btn ${activeTab === 'knowledge' ? 'active' : ''}`}
            onClick={() => setActiveTab('knowledge')}
          >
            Knowledge ({health?.knowledge_items ?? 0})
          </button>
          <button
            className={`nav-btn ${activeTab === 'evals' ? 'active' : ''}`}
            onClick={() => setActiveTab('evals')}
          >
            Evaluations
          </button>
          <button
            className={`nav-btn ${activeTab === 'telemetry' ? 'active' : ''}`}
            onClick={() => setActiveTab('telemetry')}
          >
            Observability
          </button>
        </nav>

        <div className="persona-bar">
          <ShieldCheck size={15} color="#2dd4bf" />
          <span>RBAC Role</span>
          <select value={personaIdx} onChange={(e) => setPersonaIdx(Number(e.target.value))}>
            {PERSONAS.map((p, idx) => (
              <option key={p.label} value={idx}>
                {p.label}
              </option>
            ))}
          </select>
        </div>
      </header>

      {errorMsg && (
        <div className="error-banner">
          <span>{errorMsg}</span>
          <button className="btn btn-secondary" onClick={() => setErrorMsg(null)}>
            Dismiss
          </button>
        </div>
      )}

      {activeTab === 'workspace' && (
        <div className="workspace">
          {/* Left Rail */}
          <aside className="sidebar">
            <div className="pane-header">
              <strong style={{ fontSize: 13 }}>Cases ({cases.length})</strong>
              <button className="btn" onClick={() => setShowNewModal((v) => !v)}>
                <Plus size={13} /> New Request
              </button>
            </div>
            <div className="scroll-area">
              {showNewModal && (
                <div className="card" style={{ borderColor: 'var(--mint-border)' }}>
                  <h4>
                    <Sparkles size={13} color="#2dd4bf" /> New Natural Language Case
                  </h4>
                  <input
                    style={{ width: '100%', marginBottom: 7 }}
                    placeholder="Short title..."
                    value={newTitle}
                    onChange={(e) => setNewTitle(e.target.value)}
                  />
                  <textarea
                    style={{ width: '100%', minHeight: 74, marginBottom: 8 }}
                    placeholder="Describe the bug, workflow issue, or product idea..."
                    value={newPrompt}
                    onChange={(e) => setNewPrompt(e.target.value)}
                  />
                  <button
                    className="btn"
                    style={{ width: '100%' }}
                    disabled={busy}
                    onClick={handleCreateCustomCase}
                  >
                    {busy ? 'Agent Running...' : 'Submit to Autonomous Agent'}
                  </button>
                </div>
              )}

              <div className="section-label">Mandatory Scenarios</div>
              <div style={{ marginBottom: 14 }}>
                {QUICK_SCENARIOS.map((sc) => (
                  <button
                    key={sc.label}
                    className="scenario-btn"
                    disabled={busy}
                    onClick={() => handleLaunchScenario(sc)}
                  >
                    <span>{sc.label}</span>
                    <span className="badge">{sc.tag}</span>
                  </button>
                ))}
              </div>

              <div className="section-label">Case Runs</div>
              {cases.map((c) => (
                <div
                  key={c.id}
                  className={`case-card ${selectedCase?.id === c.id ? 'active' : ''}`}
                  onClick={() => refreshAll(c.id)}
                >
                  <div className="case-title">{c.title}</div>
                  <div className="case-meta">
                    <span className={`badge badge-${c.classification}`}>{c.classification}</span>
                    <span className="badge">{c.status}</span>
                    <span style={{ marginLeft: 'auto', fontFamily: 'var(--font-mono)' }}>
                      ${c.total_cost_usd.toFixed(4)}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          </aside>

          {/* Center Studio Canvas */}
          <main className="center-pane">
            {selectedCase ? (
              <>
                <div className="pane-header">
                  <div>
                    <strong style={{ fontSize: 14, fontFamily: 'var(--font-display)' }}>
                      {selectedCase.title}
                    </strong>
                    <div
                      style={{
                        fontSize: 11.5,
                        color: 'var(--muted)',
                        fontFamily: 'var(--font-mono)',
                        marginTop: 2,
                      }}
                    >
                      {selectedCase.id} · status={selectedCase.status} · tokens={selectedCase.total_tokens} · $
                      {selectedCase.total_cost_usd.toFixed(5)}
                    </div>
                  </div>
                  <button className="btn btn-secondary" disabled={busy} onClick={handleAddStakeholderThread}>
                    <Plus size={13} /> Thread as {persona.role}
                  </button>
                </div>

                <div className="thread-bar">
                  {selectedCase.threads.map((t) => (
                    <button
                      key={t.id}
                      className={`thread-pill ${selectedThreadId === t.id ? 'active' : ''}`}
                      onClick={() => setSelectedThreadId(t.id)}
                    >
                      {t.title} · {t.stakeholder_role}
                    </button>
                  ))}
                </div>

                <div className="scroll-area">
                  {visibleMessages.map((m) => (
                    <div key={m.id} className={`msg-box ${m.sender_type === 'user' ? 'msg-user' : 'msg-agent'}`}>
                      <div className="msg-head">
                        <span className="msg-author">
                          {m.sender_type === 'user' ? (
                            <User size={13} color="#2dd4bf" />
                          ) : (
                            <Bot size={13} color="#10b981" />
                          )}
                          {m.sender_name}
                          <span className="badge">{m.sender_role}</span>
                        </span>
                        <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11 }}>
                          {new Date(m.created_at).toLocaleTimeString()}
                        </span>
                      </div>
                      <div className="msg-body">
                        <MarkdownRenderer content={m.content} />
                      </div>
                      {m.tool_trace && m.tool_trace.length > 0 && (
                        <details className="trace-details" open>
                          <summary className="trace-summary">
                            <Terminal size={12} /> Execution Trace ({m.tool_trace.length} tool call
                            {m.tool_trace.length > 1 ? 's' : ''})
                          </summary>
                          {m.tool_trace.map((tr, i) => (
                            <div key={i} className="trace-item">
                              <span style={{ color: tr.allowed ? '#34d399' : '#fda4af' }}>
                                [{tr.allowed ? 'OK' : 'RBAC_DENIED'}]
                              </span>{' '}
                              <strong style={{ color: '#f3f6f4' }}>{tr.tool_name}</strong>{' '}
                              <span style={{ color: 'var(--muted)' }}>({tr.duration_ms}ms)</span> → {tr.summary}
                            </div>
                          ))}
                        </details>
                      )}
                    </div>
                  ))}
                </div>

                <div className="composer-wrap">
                  <div className="composer">
                    <textarea
                      placeholder={`Message as ${persona.name} (${persona.role}) — Shift+Enter for newline, Enter to send...`}
                      value={composerText}
                      onChange={(e) => setComposerText(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && !e.shiftKey) {
                          e.preventDefault();
                          handleSendMessage();
                        }
                      }}
                    />
                    <button className="btn" disabled={busy || !composerText.trim()} onClick={handleSendMessage}>
                      <Send size={13} /> {busy ? 'Running...' : 'Send'}
                    </button>
                  </div>
                </div>
              </>
            ) : (
              <div className="scroll-area">
                <div className="hero-empty">
                  <span className="live-pill">
                    <Sparkles size={11} /> Autonomous Product & Engineering Studio
                  </span>
                  <h2 className="hero-title">From ambiguous report to verified resolution.</h2>
                  <p className="hero-sub">
                    Select a scenario below or submit a natural-language issue. PulseAgent inspects live
                    application logs, SQLite operational data, and source code—staging fixes in isolated
                    sandboxes, drafting versioned PRDs, and enforcing RBAC approval gates.
                  </p>
                  <div className="hero-grid">
                    {QUICK_SCENARIOS.map((sc) => (
                      <button
                        key={sc.label}
                        className="scenario-btn"
                        disabled={busy}
                        onClick={() => handleLaunchScenario(sc)}
                      >
                        <span>{sc.label}</span>
                        <ArrowRight size={13} color="#2dd4bf" />
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </main>

          {/* Right Inspector */}
          <aside className="inspector-pane">
            <div className="pane-header">
              <div className="nav-tabs" style={{ width: '100%', justifyContent: 'space-between' }}>
                {(['belief', 'prd', 'delivery', 'audit'] as const).map((tab) => (
                  <button
                    key={tab}
                    className={`nav-btn ${inspectorTab === tab ? 'active' : ''}`}
                    style={{ flex: 1, textAlign: 'center', padding: '5px 8px' }}
                    onClick={() => setInspectorTab(tab)}
                  >
                    {tab === 'belief'
                      ? 'Belief'
                      : tab === 'prd'
                        ? `PRD (${selectedCase?.prd_versions.length || 0})`
                        : tab === 'delivery'
                          ? 'PR / Tickets'
                          : 'Audit'}
                  </button>
                ))}
              </div>
            </div>

            {selectedCase && (
              <div className="scroll-area">
                {inspectorTab === 'belief' && (
                  <>
                    <div className="card">
                      <h4>Classification & Confidence</h4>
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                        <span className={`badge badge-${selectedCase.belief_state.classification}`}>
                          {selectedCase.belief_state.classification}
                        </span>
                        <span style={{ fontSize: 12, fontFamily: 'var(--font-mono)', color: 'var(--mint)' }}>
                          {Math.round(selectedCase.belief_state.classification_confidence * 100)}%
                        </span>
                      </div>
                      <div className="confidence-track">
                        <div
                          className="confidence-fill"
                          style={{
                            width: `${Math.round(selectedCase.belief_state.classification_confidence * 100)}%`,
                          }}
                        />
                      </div>
                      <div style={{ fontSize: 12.5, color: 'var(--text-secondary)', lineHeight: 1.5 }}>
                        {selectedCase.belief_state.classification_rationale}
                      </div>
                      {selectedCase.belief_state.classification_history.length > 0 && (
                        <div style={{ marginTop: 10, paddingTop: 8, borderTop: '1px solid var(--border)' }}>
                          <div className="section-label">Revision Timeline</div>
                          {selectedCase.belief_state.classification_history.map((rev, idx) => (
                            <div key={idx} style={{ fontSize: 11.5, color: '#fde68a', marginTop: 4 }}>
                              → <strong>{rev.category}</strong> ({Math.round(rev.confidence * 100)}%): {rev.rationale}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>

                    {selectedCase.belief_state.challenged_assumptions.length > 0 && (
                      <div className="card" style={{ borderColor: 'rgba(245, 158, 11, 0.3)' }}>
                        <h4>
                          <AlertTriangle size={13} color="#f59e0b" /> Challenged Assumptions
                        </h4>
                        {selectedCase.belief_state.challenged_assumptions.map((ch, i) => (
                          <div key={i} style={{ fontSize: 12.5, color: '#fde68a', marginBottom: 4 }}>
                            • {ch}
                          </div>
                        ))}
                      </div>
                    )}

                    <div className="card">
                      <h4>Hypotheses ({selectedCase.belief_state.hypotheses.length})</h4>
                      {selectedCase.belief_state.hypotheses.length === 0 && (
                        <div style={{ fontSize: 12, color: 'var(--muted)' }}>None recorded yet.</div>
                      )}
                      {selectedCase.belief_state.hypotheses.map((h) => (
                        <div key={h.id} style={{ fontSize: 12, marginBottom: 6, lineHeight: 1.45 }}>
                          <span className={`badge ${h.status === 'confirmed' ? 'badge-ok' : h.status === 'refuted' ? 'badge-bug' : ''}`}>
                            {h.status}
                          </span>{' '}
                          {h.description}
                        </div>
                      ))}
                    </div>

                    <div className="card">
                      <h4>Grounded Facts ({selectedCase.belief_state.known_facts.length})</h4>
                      {selectedCase.belief_state.known_facts.length === 0 && (
                        <div style={{ fontSize: 12, color: 'var(--muted)' }}>No grounded facts extracted yet.</div>
                      )}
                      {selectedCase.belief_state.known_facts.map((f, i) => (
                        <div key={i} style={{ fontSize: 12, marginBottom: 6, lineHeight: 1.4 }}>
                          <strong style={{ color: 'var(--mint)' }}>{f.key}:</strong> {f.value}{' '}
                          <span className="badge">{f.source}</span>
                        </div>
                      ))}
                    </div>

                    <div className="card">
                      <h4>Continuous Learning Feedback</h4>
                      <textarea
                        style={{ width: '100%', minHeight: 54, marginBottom: 8 }}
                        placeholder="Teach the agent a correction or org rule..."
                        value={feedbackText}
                        onChange={(e) => setFeedbackText(e.target.value)}
                      />
                      <button
                        className="btn btn-secondary"
                        style={{ width: '100%' }}
                        disabled={busy || !feedbackText.trim()}
                        onClick={async () => {
                          await api.submitFeedback(selectedCase.id, {
                            actor_name: persona.name,
                            actor_role: persona.role,
                            correction: feedbackText.trim(),
                          });
                          setFeedbackText('');
                          await refreshAll(selectedCase.id);
                        }}
                      >
                        Save Feedback to Knowledge
                      </button>
                    </div>
                  </>
                )}

                {inspectorTab === 'prd' && (
                  <>
                    {selectedCase.conflicts.map((conf) => (
                      <div
                        key={conf.id}
                        className="card"
                        style={{ borderColor: conf.status === 'open' ? 'rgba(245, 158, 11, 0.5)' : 'var(--border)' }}
                      >
                        <h4>
                          <AlertTriangle size={14} color="#f59e0b" /> Conflict: {conf.topic} ({conf.status})
                        </h4>
                        <div style={{ fontSize: 12, marginBottom: 5 }}>
                          <strong>A ({conf.stakeholder_a}):</strong> {conf.statement_a}
                        </div>
                        <div style={{ fontSize: 12, marginBottom: 9 }}>
                          <strong>B ({conf.stakeholder_b}):</strong> {conf.statement_b}
                        </div>
                        {conf.status === 'open' ? (
                          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                            <button
                              className="btn btn-secondary"
                              onClick={() =>
                                api
                                  .resolveConflict(selectedCase.id, conf.id, {
                                    actor_name: persona.name,
                                    actor_role: persona.role,
                                    chosen_option: 'A',
                                    merged_decision: '',
                                  })
                                  .then(() => refreshAll(selectedCase.id))
                                  .catch((e) => setErrorMsg(e.message))
                              }
                            >
                              Adopt A
                            </button>
                            <button
                              className="btn btn-secondary"
                              onClick={() =>
                                api
                                  .resolveConflict(selectedCase.id, conf.id, {
                                    actor_name: persona.name,
                                    actor_role: persona.role,
                                    chosen_option: 'B',
                                    merged_decision: '',
                                  })
                                  .then(() => refreshAll(selectedCase.id))
                                  .catch((e) => setErrorMsg(e.message))
                              }
                            >
                              Adopt B
                            </button>
                            <button
                              className="btn"
                              onClick={() =>
                                api
                                  .resolveConflict(selectedCase.id, conf.id, {
                                    actor_name: persona.name,
                                    actor_role: persona.role,
                                    chosen_option: 'merged',
                                    merged_decision:
                                      'CSV + PDF for Ops/Finance only; mask PII phone numbers for non-admins.',
                                  })
                                  .then(() => refreshAll(selectedCase.id))
                                  .catch((e) => setErrorMsg(e.message))
                              }
                            >
                              Merge Policy
                            </button>
                          </div>
                        ) : (
                          <div style={{ fontSize: 12, color: '#6ee7b7' }}>Resolved: {conf.resolution}</div>
                        )}
                      </div>
                    ))}

                    {selectedCase.prd_versions.length === 0 && (
                      <div className="card" style={{ color: 'var(--muted)', fontSize: 12.5 }}>
                        No PRD generated yet for this case.
                      </div>
                    )}
                    {selectedCase.prd_versions.map((prd) => (
                      <div key={prd.id} className="card">
                        <h4>
                          <FileText size={14} color="#2dd4bf" /> PRD v{prd.version}{' '}
                          <span className="badge">{prd.status}</span>
                        </h4>
                        <div style={{ fontSize: 11.5, color: '#6ee7b7', marginBottom: 6 }}>
                          Preserved Decisions: {prd.agreed_decisions.join(' · ')}
                        </div>
                        <div style={{ marginTop: 8, marginBottom: 8 }}>
                          <MarkdownRenderer content={prd.content_md} />
                        </div>
                        {prd.status === 'pending_approval' && (
                          <button
                            className="btn btn-green"
                            onClick={() =>
                              api
                                .decidePrd(selectedCase.id, prd.id, {
                                  actor_name: persona.name,
                                  actor_role: persona.role,
                                  decision: 'approved',
                                  comment: 'Approved via Studio UI',
                                })
                                .then(() => refreshAll(selectedCase.id))
                                .catch((e) => setErrorMsg(e.message))
                            }
                          >
                            Approve PRD (PM / Admin)
                          </button>
                        )}
                      </div>
                    ))}
                  </>
                )}

                {inspectorTab === 'delivery' && (
                  <>
                    {selectedCase.pull_requests.map((pr) => (
                      <div key={pr.id} className="card">
                        <h4>
                          <GitPullRequest size={14} color="#2dd4bf" /> {pr.title}
                        </h4>
                        <div style={{ fontSize: 11, color: 'var(--muted)', fontFamily: 'var(--font-mono)', marginBottom: 6 }}>
                          {pr.branch_name} · {pr.target_file} · <span className="badge">{pr.status}</span>
                        </div>
                        <DiffViewer diffText={pr.diff_text} />
                        <pre className="code-block">{pr.test_summary}</pre>
                        {pr.status === 'open_pending_review' && (
                          <div style={{ display: 'flex', gap: 8 }}>
                            <button
                              className="btn btn-green"
                              onClick={() =>
                                api
                                  .decidePr(selectedCase.id, pr.id, {
                                    actor_name: persona.name,
                                    actor_role: persona.role,
                                    decision: 'approved',
                                    comment: 'LGTM',
                                  })
                                  .then(() => refreshAll(selectedCase.id))
                                  .catch((e) => setErrorMsg(e.message))
                              }
                            >
                              Approve & Merge (Eng/Admin)
                            </button>
                            <button
                              className="btn btn-red"
                              onClick={() =>
                                api
                                  .decidePr(selectedCase.id, pr.id, {
                                    actor_name: persona.name,
                                    actor_role: persona.role,
                                    decision: 'rejected',
                                    comment: 'Needs revision',
                                  })
                                  .then(() => refreshAll(selectedCase.id))
                                  .catch((e) => setErrorMsg(e.message))
                              }
                            >
                              Reject
                            </button>
                          </div>
                        )}
                      </div>
                    ))}

                    <div className="card">
                      <h4>Tickets & Escalations ({selectedCase.tickets.length})</h4>
                      {selectedCase.tickets.length === 0 && (
                        <div style={{ fontSize: 12, color: 'var(--muted)' }}>No tickets created.</div>
                      )}
                      {selectedCase.tickets.map((t) => (
                        <div key={t.id} style={{ fontSize: 12, marginBottom: 10, paddingBottom: 8, borderBottom: '1px solid var(--border)' }}>
                          <div>
                            <span className="badge">{t.priority}</span>{' '}
                            <span className="badge">{t.status}</span> <strong>{t.title}</strong>
                          </div>
                          {t.blockers.length > 0 && (
                            <div style={{ fontSize: 11.5, color: '#fda4af', marginTop: 4 }}>
                              Blocker: {t.blockers.join(', ')}
                            </div>
                          )}
                          <pre className="code-block" style={{ whiteSpace: 'pre-wrap' }}>
                            {t.description}
                          </pre>
                          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                            <button
                              className="btn btn-secondary"
                              onClick={() =>
                                api
                                  .updateTicketStatus(selectedCase.id, t.id, {
                                    actor_name: persona.name,
                                    actor_role: persona.role,
                                    status: 'in_progress',
                                  })
                                  .then(() => refreshAll(selectedCase.id))
                                  .catch((e) => setErrorMsg(e.message))
                              }
                            >
                              In Progress
                            </button>
                            <button
                              className="btn btn-green"
                              onClick={() =>
                                api
                                  .updateTicketStatus(selectedCase.id, t.id, {
                                    actor_name: persona.name,
                                    actor_role: persona.role,
                                    status: 'delivered',
                                  })
                                  .then(() => refreshAll(selectedCase.id))
                                  .catch((e) => setErrorMsg(e.message))
                              }
                            >
                              Mark Delivered
                            </button>
                            <button
                              className="btn btn-red"
                              onClick={() =>
                                api
                                  .updateTicketStatus(selectedCase.id, t.id, {
                                    actor_name: persona.name,
                                    actor_role: persona.role,
                                    status: 'blocked',
                                    blocker: 'Awaiting upstream dependency',
                                  })
                                  .then(() => refreshAll(selectedCase.id))
                                  .catch((e) => setErrorMsg(e.message))
                              }
                            >
                              Flag Blocker
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>

                    <div className="card">
                      <h4>Ownership Follow-ups ({selectedCase.follow_ups.length})</h4>
                      {selectedCase.follow_ups.length === 0 && (
                        <div style={{ fontSize: 12, color: 'var(--muted)' }}>No pending follow-ups.</div>
                      )}
                      {selectedCase.follow_ups.map((f) => (
                        <div key={f.id} style={{ fontSize: 12, marginBottom: 8 }}>
                          <div>
                            <span className="badge">{f.status}</span> <strong>{f.target_stakeholder}:</strong>{' '}
                            {f.message}
                          </div>
                          {f.status !== 'resolved' && (
                            <button
                              className="btn btn-secondary"
                              style={{ marginTop: 5 }}
                              onClick={() =>
                                api
                                  .updateFollowUp(selectedCase.id, f.id, {
                                    actor_name: persona.name,
                                    actor_role: persona.role,
                                    status: 'resolved',
                                  })
                                  .then(() => refreshAll(selectedCase.id))
                                  .catch((e) => setErrorMsg(e.message))
                              }
                            >
                              Mark Follow-up Resolved
                            </button>
                          )}
                        </div>
                      ))}
                    </div>

                    <div className="card">
                      <h4>Post-Delivery Validation</h4>
                      <div style={{ display: 'flex', gap: 8 }}>
                        <button
                          className="btn btn-green"
                          onClick={() =>
                            api
                              .validateClosure(selectedCase.id, {
                                actor_name: persona.name,
                                actor_role: persona.role,
                                resolved_successfully: true,
                                notes: 'Verified in staging/production.',
                              })
                              .then(() => refreshAll(selectedCase.id))
                              .catch((e) => setErrorMsg(e.message))
                          }
                        >
                          <CheckCircle2 size={13} /> Confirm Resolved
                        </button>
                        <button
                          className="btn btn-red"
                          onClick={() =>
                            api
                              .validateClosure(selectedCase.id, {
                                actor_name: persona.name,
                                actor_role: persona.role,
                                resolved_successfully: false,
                                notes: 'Customer still sees issue after release.',
                              })
                              .then(() => refreshAll(selectedCase.id))
                              .catch((e) => setErrorMsg(e.message))
                          }
                        >
                          Reopen (Failed)
                        </button>
                      </div>
                    </div>
                  </>
                )}

                {inspectorTab === 'audit' && (
                  <div className="card">
                    <h4>Immutable Audit Trail ({selectedCase.audit_events.length})</h4>
                    {selectedCase.audit_events.map((ev) => (
                      <div key={ev.id} className="trace-item">
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                          <span>
                            <strong style={{ color: 'var(--mint)' }}>{ev.event_type}</strong>{' '}
                            <span style={{ color: 'var(--text-secondary)' }}>
                              · {ev.actor_name} ({ev.actor_role})
                            </span>
                          </span>
                          <span style={{ color: 'var(--muted)', fontSize: 10.5 }}>
                            {new Date(ev.created_at).toLocaleTimeString()}
                          </span>
                        </div>
                        <pre className="audit-json">{JSON.stringify(ev.detail, null, 2)}</pre>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </aside>
        </div>
      )}

      {activeTab === 'knowledge' && (
        <div className="scroll-area">
          <div className="page-container">
            <div className="card">
              <h4>
                <Database size={14} color="#2dd4bf" /> Hybrid Knowledge Store (SQLite FTS5 + Cosine Embeddings)
              </h4>
              <div style={{ display: 'flex', gap: 8, marginBottom: 14 }}>
                <input
                  style={{ flex: 1 }}
                  placeholder="Search compliance rules, historical PRDs, resolved bugs, human feedback..."
                  value={knQuery}
                  onChange={(e) => setKnQuery(e.target.value)}
                />
                <button className="btn" onClick={() => api.searchKnowledge(knQuery).then(setKnowledge)}>
                  Search
                </button>
              </div>
              {knowledge.map((k) => (
                <div key={k.id} className="card" style={{ background: 'var(--bg-elevated)' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <strong style={{ fontSize: 13.5 }}>{k.title}</strong>
                    <span style={{ display: 'flex', gap: 6 }}>
                      <span className="badge">{k.kind}</span>
                      <span className={`badge ${k.status === 'active' ? 'badge-ok' : 'badge-config_or_ops'}`}>
                        {k.status}
                      </span>
                    </span>
                  </div>
                  <p style={{ fontSize: 13, color: 'var(--text-secondary)', marginBottom: 0, lineHeight: 1.55 }}>
                    {k.content}
                  </p>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {activeTab === 'evals' && (
        <div className="scroll-area">
          <div className="page-container">
            <div className="card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <h4>
                  <Sparkles size={14} color="#2dd4bf" /> AI Evaluation Suite & Quality Telemetry
                </h4>
                <button
                  className="btn"
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      const r = await api.runEvals();
                      setEvals(r);
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  {busy ? 'Running Evals...' : 'Run Evaluation Suite'}
                </button>
              </div>
              {evals?.summary && (
                <div className="stat-grid">
                  <div className="stat-tile">
                    <div className="stat-label">Pass Rate</div>
                    <div className="stat-value">
                      {evals.summary.passed_cases}/{evals.summary.total_cases} (
                      {Math.round(evals.summary.pass_rate * 100)}%)
                    </div>
                  </div>
                  <div className="stat-tile">
                    <div className="stat-label">Average Score</div>
                    <div className="stat-value">{Math.round(evals.summary.avg_score * 100)}%</div>
                  </div>
                  <div className="stat-tile">
                    <div className="stat-label">Suite Latency</div>
                    <div className="stat-value">{evals.summary.total_latency_ms} ms</div>
                  </div>
                </div>
              )}
            </div>
            {evals?.cases.map((c) => (
              <div key={c.id} className="card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                  <strong>{c.name}</strong>
                  <span className={`badge ${c.passed ? 'badge-ok' : 'badge-bug'}`}>
                    {c.passed ? 'PASS' : 'FAIL'} · {Math.round(c.score * 100)}%
                  </span>
                </div>
                {c.checks.map((chk, idx) => (
                  <div key={idx} style={{ fontSize: 12.5, marginTop: 4, color: 'var(--text-secondary)' }}>
                    <span style={{ color: chk.passed ? '#34d399' : '#fda4af', fontWeight: 600 }}>
                      {chk.passed ? '✓' : '✗'} {chk.name}:
                    </span>{' '}
                    {chk.detail}
                  </div>
                ))}
              </div>
            ))}
          </div>
        </div>
      )}

      {activeTab === 'telemetry' && (
        <div className="scroll-area">
          <div className="page-container">
            <div className="card">
              <h4>
                <Activity size={14} color="#2dd4bf" /> Model Routing, Token Usage, Latency & Cost Observability
              </h4>
              {telemetry.length === 0 && (
                <div style={{ fontSize: 12.5, color: 'var(--muted)' }}>No LLM telemetry recorded yet.</div>
              )}
              {telemetry.map((t) => (
                <div key={t.model} className="trace-item">
                  <strong style={{ color: '#f3f6f4' }}>{t.model}</strong> — Calls: {t.calls} · Input:{' '}
                  {t.input_tokens} tok · Output: {t.output_tokens} tok · Avg Latency: {t.avg_latency_ms}ms · Cost: $
                  {t.total_cost_usd}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
