import "./local.css";
import { ResearchMethods, ResearchOverview } from "./Research";
import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { FileText, ShieldCheck } from "lucide-react";
import { Architecture, CompletedReviews, Distribution, MetricStrip, PageHeading, ProductHeader, quantity, roleLabels, Status } from "./Enterprise";
import type { EmployeeRole } from "./Enterprise";
import { AccessQueueSummary, Administration, BillingWorkspace, Operations } from "./StaffWorkspaces";
import { Forecast, ForecastSummary, PatientAccess } from "./Forecast";
import { Confirmations, decisionLabel, Decisions } from "./RoleViews";
import type { components } from "./domain/local-api.generated";
type AtomicFact = components["schemas"]["AtomicFact"];
type SourceDocument = components["schemas"]["SourceDocument"];
import {
  ApiError, request,
} from "./domain/local-api";
import type {
  Atlas, LocalCase, LocalDraft, LocalEvent, LocalReceipt, LocalSession,
  RequirementView, ServiceIdentity,
} from "./domain/local-api";

const label = (value: string) => value.replaceAll("_", " ").toLocaleLowerCase("en-US");
const readable = (value: string) => { const text = label(value); return text[0]?.toUpperCase() + text.slice(1); };
type Side = "" | "left" | "right" | "bilateral";
const casePath = (id: string) => "/cases/" + encodeURIComponent(id);
const currency = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const count = new Intl.NumberFormat("en-US");
const message = (error: unknown) => error instanceof Error ? error.message : "The local request failed.";

const navigation = {
  specialist: [["queue","Work queue"],["requests","Requests"],["insights","Insights"],["methods","Methods"]],
  clinician: [["queue","Assigned cases"],["confirmations","Confirmations"],["methods","Methods"]],
  reviewer: [["queue","Review queue"],["decisions","Decisions"],["methods","Methods"]],
  finance: [["billing","Revenue overview"],["claims","Claims"],["forecast","Forecasts"],["calculator","Calculator"]],
  management: [["overview","Overview"],["insights","Operations"],["financial","Financial insights"],["access","Patient access"],["methods","Methods"]],
  administrator: [["overview","Overview"],["users","Users"],["permissions","Permissions"],["policies","Policies"],["audit","Audit logs"]],
} as const satisfies Record<EmployeeRole, readonly (readonly [string, string])[]>;

export default function LocalWorkbench() {
  const [session, setSession] = useState<LocalSession | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [page, setPage] = useState("");
  const [selection, setSelection] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    request<LocalSession>("/auth/session").then((user) => { if (active) setSession(user); })
      .catch((failure: unknown) => {
        if (active && !(failure instanceof ApiError && failure.status === 401)) setError(message(failure));
      }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);
  useEffect(() => {
    const expire = () => { setSession(null); setSelection(null); setPage(""); };
    window.addEventListener("before-care-session-expired", expire);
    return () => window.removeEventListener("before-care-session-expired", expire);
  }, []);
  const role = session?.actor.role;
  const employee = role && role in navigation ? role as EmployeeRole : undefined;
  const tabs = employee ? navigation[employee] : undefined;
  const activePage = page || tabs?.[0][0] || "";
  const title = tabs?.find(([key]) => key === activePage)?.[1] ?? tabs?.[0][1] ?? "Work queue";
  const choose = (id: string) => setSelection(id);
  const go = (next: string) => { setPage(next); setSelection(null); };
  return <>
    <a className="skip-link" href="#local-main">Skip to content</a>
    <ProductHeader home="/local" local
      navigation={tabs?.map(([key, name]) => <button key={key}
        aria-current={activePage === key ? "page" : undefined}
        onClick={() => go(key)}>{name}</button>)}
      controls={employee && <>
        <span className="workbench-role">{roleLabels[employee]}</span>
        <button className="icon-button" onClick={() => {
          if (!session) return;
          request<void>("/auth/logout", { write: true, csrf: session.csrf })
            .then(() => { setSession(null); go(""); setError(""); })
            .catch((failure: unknown) => setError(message(failure)));
        }}>Sign out</button>
      </>} />
    <main className="frame main" id="local-main" tabIndex={-1}>
      {error && <p role="alert" className="alert local-alert">{error}</p>}
      {loading ? <p role="status">Checking local session…</p> : !session || !employee ? <SignIn signIn={setSession} /> :
        employee === "administrator" ? <Administration key={activePage} page={activePage} session={session} /> :
        employee === "finance" ? <BillingWorkspace key={activePage} page={activePage} session={session} showClaims={() => go("claims")} /> :
        activePage === "methods" ? <><PageHeading title="Methods" description="Local research, comparisons and limitations" />
          <button className="button secondary" onClick={() => go("")}>Return to {tabs?.[0][1].toLowerCase()}</button>
          <Architecture /><ResearchMethods /></> :
        activePage === "financial" || activePage === "access" ? <><PageHeading title={title}
          description="Aggregate outcomes from retained synthetic experiments" />{activePage === "access" ? <><AccessQueueSummary /><PatientAccess /></> : <Forecast />}</> :
        activePage === "overview" ? <><Operations title="Management overview" /><ForecastSummary /></> :
        activePage === "insights" ? <LocalInsights management={employee === "management"} openMethods={() => go("methods")} /> :
        selection ? <CaseDetail key={selection + session.actor.actor_id} session={session}
          caseId={selection} returnToQueue={() => setSelection(null)} backLabel={title} onCreated={choose} /> :
        activePage === "confirmations" || activePage === "decisions" ?
          <ScopedReview key={activePage} mode={activePage} choose={choose} goHome={() => go("queue")} /> :
          <LocalQueue key={activePage} choose={choose} title={title} page={activePage} />}
    </main>
  </>;
}

function SignIn({ signIn }: { signIn: (value: LocalSession) => void }) {
  const [login, setLogin] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try { signIn(await request<LocalSession>("/auth/login", { write: true, body: { login, password } })); }
    catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }
  return <section className="panel local-login"><h1>Sign in</h1>
    <p>Use the generated credentials for this local workspace.</p>
    <form onSubmit={submit}>
      <label className="field">Username<input autoComplete="username" required value={login} onChange={(e) => setLogin(e.target.value)} /></label>
      <label className="field">Password<input type="password" autoComplete="current-password" required value={password}
        onChange={(e) => setPassword(e.target.value)} /></label>
      {error && <p role="alert" className="alert">{error}</p>}
      <button className="button primary" disabled={busy} type="submit">{busy ? "Signing in…" : "Sign in"}</button>
    </form>
  </section>;
}

function useCaseList() {
  const [items, setItems] = useState<LocalCase[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [more, setMore] = useState(true);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    request<LocalCase[]>("/cases").then(setItems).catch((failure: unknown) => setError(message(failure)))
      .finally(() => setLoading(false));
  }, []);
  function loadMore() {
    setBusy(true);
    request<LocalCase[]>("/cases?offset=" + items.length)
      .then(next => { setItems(current => [...current, ...next]); setMore(next.length > 0); })
      .catch((failure: unknown) => setError(message(failure))).finally(() => setBusy(false));
  }
  const moreButton = items.length > 0 && more ? <div className="table-footer"><button type="button"
    className="button secondary" disabled={busy} onClick={loadMore}>{busy ? "Loading cases…" : "Load more assigned cases"}</button></div> : null;
  return { items, error, loading, moreButton };
}

function ScopedReview({ mode, choose, goHome }: {
  mode: "confirmations" | "decisions"; choose: (id: string) => void; goHome: () => void;
}) {
  const { items, error, loading, moreButton } = useCaseList();
  const [reviews, setReviews] = useState<Record<string, RequirementView>>({});
  const [history, setHistory] = useState<Record<string, LocalEvent[]>>({});
  const [pending, setPending] = useState(false);
  const [failures, setFailures] = useState(0);
  useEffect(() => {
    let current = true;
    setPending(items.length > 0);
    const projected = items.filter(item => !["DRAFTING", "MANUAL_REVIEW"].includes(item.snapshot.state));
    const finish = (outcomes: PromiseSettledResult<unknown>[]) => {
      setFailures(outcomes.filter(row => row.status === "rejected").length);
      setPending(false);
    };
    if (mode === "confirmations") {
      void Promise.allSettled(projected.map(async item => [item.case_id,
        await request<RequirementView>(casePath(item.case_id) + "/requirements")] as const)).then(outcomes => {
        if (!current) return;
        setReviews(Object.fromEntries(outcomes.flatMap(row => row.status === "fulfilled" ? [row.value] : [])));
        finish(outcomes);
      });
    } else {
      void Promise.allSettled(items.map(async item => [item.case_id,
        await request<LocalEvent[]>(casePath(item.case_id) + "/events")] as const)).then(outcomes => {
        if (!current) return;
        setHistory(Object.fromEntries(outcomes.flatMap(row => row.status === "fulfilled" ? [row.value] : [])));
        finish(outcomes);
      });
    }
    return () => { current = false; };
  }, [items, mode]);
  const open = (item: LocalCase) => <button className="button secondary" onClick={() => choose(item.case_id)}
    aria-label={"Open case " + item.title}>Open case</button>;
  const issue = error || (failures ? quantity(failures, "case") + " could not be loaded." : undefined);
  const rows = items.flatMap(item => (history[item.case_id] ?? []).flatMap((event, index) => {
    const decision = event.kind === "workflow_transition" && decisionLabel(event.outcome);
    return decision ? [{key:item.case_id + "-" + index, label:item.title, decision, open:open(item),
      when:new Date(event.recorded_epoch * 1000).toISOString()}] : [];
  })).sort((a,b) => b.when.localeCompare(a.when));
  return <>{mode === "decisions" ? <Decisions records={rows} loading={loading || pending} error={issue}
    guidance={<p>Draft approvals, returns and payer decisions appear here. <button className="local-link" onClick={goHome}>Back to review queue</button></p>} /> :
    <Confirmations loading={loading || pending} error={issue} cases={items.map(item => {
      const assessment = reviews[item.case_id];
      return {id:item.case_id, label:item.title, stage:item.snapshot.state, open:open(item),
        pending:item.snapshot.state === "REQUIREMENTS_RESOLVED" ? assessment?.evidence.filter(fact =>
          fact.verification.verdict === "supported" && !fact.acknowledgement).length ?? 0 : 0,
        confirmed:assessment?.evidence.filter(fact => !!fact.acknowledgement).length ?? 0,
        unresolved:assessment ? assessment.readiness.applicable_count - assessment.readiness.met_count : undefined};
    })} guidance={<p>Assigned findings appear after the specialist runs Find evidence. Synthetic lumbar case 01 exercises the handoff.</p>} />}
    {moreButton}</>;
}

function LocalQueue({ choose, title, page }: { choose: (id: string) => void; title: string; page: string }) {
  const { items, error, loading, moreButton } = useCaseList();
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState("urgency");
  const [status, setStatus] = useState("");
  const reviewing = title === "Review queue";
  const stages: Record<string, string[]> = {
    requests: ["READY_FOR_APPROVAL", "HUMAN_APPROVED", "SUBMITTING", "PENDED", "DENIED", "PAYER_APPROVED"],
  };
  const scoped = items.filter(item => reviewing ? item.snapshot.state === "READY_FOR_APPROVAL" : !stages[page] || stages[page].includes(item.snapshot.state));
  const visible = scoped.filter(item =>
    (!status || status === item.snapshot.state) &&
    [item.title, item.case_id, item.snapshot.state].some(value => value.toLowerCase().includes(query.trim().toLowerCase())))
    .sort((first, second) => sort === "date" ? (first.intended_date ?? "").localeCompare(second.intended_date ?? "")
      : sort === "case" ? first.case_id.localeCompare(second.case_id) : 0);
  const distribution = visible.reduce<Record<string, number>>((current, item) => {
    current[item.snapshot.state] = (current[item.snapshot.state] ?? 0) + 1; return current;
  }, {});
  return <>
    <PageHeading title={title} description={reviewing ? "Assigned drafts awaiting a decision on the exact version" : "Assigned synthetic lumbar cases"} />
    <MetricStrip values={[
      { label: reviewing ? "Drafts awaiting review" : "Cases in view", value: visible.length },
      { label: "Urgent", value: visible.filter(item => item.urgency === "urgent").length },
      { label: "Expedited", value: visible.filter(item => item.urgency === "expedited").length },
    ]} />
    <Distribution label="Case stages in view" values={distribution} />
    <section className="panel queue-panel"><div className="panel-heading queue-controls">
      <h2>Cases <small>({visible.length})</small></h2>
      <label className="field">Search cases<input type="search" value={query} onChange={(e) => setQuery(e.target.value)} /></label>
      <label className="field">Case status<select value={status} onChange={e => setStatus(e.target.value)}>
        <option value="">All statuses</option>{[...new Set(scoped.map(item => item.snapshot.state))].map(state =>
          <option value={state} key={state}>{readable(state)}</option>)}</select></label>
      <label className="field">Sort cases<select value={sort} onChange={e => setSort(e.target.value)}>
        <option value="urgency">Clinician urgency</option><option value="date">Intended date</option><option value="case">Case ID</option>
      </select></label>
    </div>
    {error && <p className="alert local-alert" role="alert">{error}</p>}
    {loading ? <p className="local-content" role="status">Loading cases…</p> : <div className="local-table-scroll">
      <table className="queue-table"><thead><tr><th scope="col">Case</th><th scope="col">Urgency</th>
        <th scope="col">Intended date</th><th scope="col">State</th></tr></thead>
      <tbody>{visible.map((item) => <tr key={item.case_id}><td>
        <button className="local-link" onClick={() => choose(item.case_id)}>{item.title}</button>
        <span className="muted">{item.case_id}</span></td><td><Status text={readable(item.urgency)} /></td>
        <td>{item.intended_date ?? "Pending"}</td><td><Status text={readable(item.snapshot.state)} /></td>
        </tr>)}</tbody></table>
      {!visible.length && !error && <div className="local-content role-empty">
        <strong>{reviewing && !scoped.length ? "No drafts awaiting review" : "No cases match"}</strong>
        {reviewing && !scoped.length && <p>Drafts appear after a specialist prepares an assigned request. Open Decisions to see recorded outcomes.</p>}
      </div>}
    </div>}
    {moreButton}
    </section>
  </>;
}

function CaseDetail({ caseId, session, returnToQueue, backLabel, onCreated }: {
  caseId: string; session: LocalSession; returnToQueue: () => void; backLabel: string; onCreated: (id: string) => void;
}) {
  const [item, setItem] = useState<LocalCase | null>(null);
  const [requirements, setRequirements] = useState<RequirementView | null>(null);
  const [draft, setDraft] = useState<LocalDraft | null>(null);
  const [receipt, setReceipt] = useState<LocalReceipt | null>(null);
  const [events, setEvents] = useState<LocalEvent[]>([]);
  const [evidence, setEvidence] = useState<{ fact: AtomicFact; source: SourceDocument | null } | null>(null);
  const [meaningConfirmed, setMeaningConfirmed] = useState(false);
  const [finance, setFinance] = useState<{ patient_cash_cents?: number; payer_cash_cents?: number; expected_patient_collections_cents?: number } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [newDate, setNewDate] = useState("");
  const [manualReason, setManualReason] = useState("");
  const [side, setSide] = useState<Side>("");
  const [recordedService, setRecordedService] = useState<ServiceIdentity | null>(null);

  const drawer = useRef<HTMLDialogElement>(null);
  const path = casePath(caseId);
  async function refresh() {
    const next = await request<LocalCase>(path);
    setItem(next);
    setEvents(await request<LocalEvent[]>(path + "/events"));
    if (!["DRAFTING", "MANUAL_REVIEW"].includes(next.snapshot.state)) {
      setRequirements(await request<RequirementView>(path + "/requirements"));
    } else { setRequirements(null); }
    if (next.snapshot.draft_version) {
      setDraft(await request<LocalDraft>(path + "/draft"));
      setReceipt(await request<LocalReceipt | null>(path + "/receipt"));
    } else { setDraft(null); setReceipt(null); }
    if (session.actor.role === "specialist" && ["SERVICE_PERFORMED", "CLAIM_READY", "CLAIM_SUBMITTED", "ADJUDICATED", "CLOSED"].includes(next.snapshot.state)) {
      setRecordedService((await request<{ service: ServiceIdentity }>(path + "/service")).service);
    }
  }
  useEffect(() => { refresh().catch((failure: unknown) => setError(message(failure))); }, [caseId]);
  const options = { write: true, csrf: session.csrf };
  async function act(work: () => Promise<void>, notice: string) {
    setBusy(true); setError(""); setFeedback("");
    try { await work(); await refresh(); setFeedback(notice); }
    catch (failure) {
      if (failure instanceof ApiError && failure.status === 503) await refresh().catch(() => undefined);
      setError(message(failure));
    }
    finally { setBusy(false); }
  }
  if (!item) return <><button className="button secondary" onClick={returnToQueue}>{backLabel}</button>
    {error ? <p role="alert" className="alert local-alert">{error}</p> : <p role="status">Loading case…</p>}</>;
  const version = { row_version: item.snapshot.row_version };
  const post = <T,>(endpoint: string, body?: unknown, key?: string) => request<T>(path + endpoint,
    { ...options, ...(body !== undefined ? { body } : {}), ...(key ? { key } : {}) });
  const write = (endpoint: string, body: unknown, notice: string) => act(async () => { await post(endpoint, body); }, notice);
  const state = item.snapshot.state;
  const specialist = session.actor.role === "specialist";
  const clinician = session.actor.role === "clinician";
  const reviewer = session.actor.role === "reviewer";
  const needsEvidenceReview = !!requirements && requirements.readiness.route !== "ready";
  function openEvidence(fact: AtomicFact) {
    setMeaningConfirmed(false);
    act(async () => {
      const viewed = reviewer ? fact : await post<AtomicFact>("/review-actions", { ...version, action: "view", fact_id: fact.fact_id });
      const provenance = viewed.candidate.provenance;
      const source = provenance.kind === "text" && !reviewer ? await request<SourceDocument>(path + "/documents/" + encodeURIComponent(provenance.document.document_id)) : null;
      setEvidence({ fact: viewed, source }); drawer.current?.showModal();
    }, "Evidence opened.").catch(() => undefined);
  }
  const actual = draft && side ? { ...draft.payload.basis.service, laterality: side } : null;
  let action = null;
  if (specialist && state === "DRAFTING") action = <button className="button primary" disabled={busy}
    onClick={() => write("/resolve", version, "Coverage checked.")}>Resolve coverage</button>;
  if (state === "REQUIREMENTS_RESOLVED") action = <>
    {specialist && <button className="button secondary" disabled={busy} onClick={() => write("/extract", version, "Evidence generated for review.")}>Find evidence</button>}
    {clinician && <button className="button primary" disabled={busy || requirements?.readiness.route !== "ready"}
      onClick={() => write("/review-actions", { ...version, action: "finish" }, "Evidence review complete.")}>Finish evidence review</button>
    }
    {specialist && <p className="footnote">An assigned clinician confirms evidence before draft preparation.</p>}
  </>;
  if (specialist && state === "EVIDENCE_REVIEWED") action = <button className="button primary" disabled={busy}
    onClick={() => write("/draft", version, "Draft prepared.")}>Prepare draft</button>;
  if (reviewer && state === "READY_FOR_APPROVAL" && draft) action = <>
    <button className="button primary" disabled={busy}
      onClick={() => write("/approve", { ...version, draft_version: draft.payload.version, sha256: draft.sha256 }, "Exact draft approved.")}>Approve this draft</button>
    <button className="button secondary" disabled={busy}
      onClick={() => write("/return-draft", version, "Draft returned to the authorization specialist.")}>Return draft</button>
  </>;
  if (specialist && state === "HUMAN_APPROVED") action = <button className="button primary" disabled={busy}
    onClick={() => act(async () => setReceipt(await post<LocalReceipt>("/submit", undefined, "RECEIPT-" + caseId + "-" + item.snapshot.draft_version)), "Mock payer receipt saved.")}>Submit to simulated payer</button>;
  if (specialist && state === "SUBMITTING") action = <button className="button primary" disabled={busy}
    onClick={() => act(async () => { const recovered = await post<LocalReceipt["receipt"] | null>("/recover");
      if (recovered) setReceipt({ receipt: recovered, duplicate: true }); }, "Queried the existing receipt.")}>Check existing receipt</button>;
  if (specialist && ["PENDED", "DENIED"].includes(state)) action = <>
    <button className="button primary" disabled={busy}
      onClick={() => write("/revise", version, "Returned to drafting. Approval is required on the revised version.")}>Revise request</button>
    {state === "DENIED" && <button className="button secondary" disabled={busy}
      onClick={() => write("/reconsideration", version, "Simulated reconsideration requested.")}>Request reconsideration</button>}
  </>;
  if (specialist && state === "RECONSIDERATION_REQUESTED") action = <button className="button primary" disabled={busy}
    onClick={() => write("/reconsideration/replay", version, "Mock reconsideration decision recorded.")}>Replay payer decision</button>;
  if (specialist && state === "PAYER_APPROVED") action = <button className="button primary" disabled={busy || !item.intended_date}
    onClick={() => write("/schedule", { day: item.intended_date }, "Simulated appointment scheduled.")}>Schedule intended date</button>;
  if (specialist && state === "SCHEDULED") action = <><SideField labelText="Performed side" value={side} onChange={setSide} />
    <button className="button primary" disabled={busy || !actual || !item.intended_date} onClick={() => act(async () => {
      if (!actual) return; await post("/service", { synthetic: true, case_id: caseId, performed_on: item.intended_date, service: actual }); setRecordedService(actual);
    }, "Performed service recorded.")}>Record service</button></>;
  if (specialist && recordedService) action = <p className="footnote">
    Recorded service · {readable(recordedService.laterality)} · {recordedService.units} units. Billing reconciles the claim in its workspace.
  </p>;
  if (needsEvidenceReview && ["EVIDENCE_REVIEWED", "HUMAN_APPROVED"].includes(state)) {
    action = specialist ? <button className="button secondary" disabled={busy}
      onClick={() => write("/revise", version, "Returned to drafting for source review.")}>Reopen evidence review</button>
      : state === "READY_FOR_APPROVAL" && reviewer ? <p>Return the draft to the specialist for evidence review.</p>
      : <p>Ask the specialist to reopen the evidence review.</p>;
  }
  const canConfirmMeaning = clinician && state === "REQUIREMENTS_RESOLVED"
    && evidence?.fact.verification.verdict === "supported" && !evidence.fact.acknowledgement;
  return <>
    <button className="local-link local-back" onClick={returnToQueue}>← {backLabel}</button>
    <div className="page-heading"><div><h1>{item.title}</h1><p>{item.case_id} · {item.intended_date ?? "Date pending"}</p></div>
      <Status text={readable(state)} /></div>
    {error && <p className="alert local-alert" role="alert">{error}</p>}
    <p className="local-feedback" role="status">{feedback}</p>
    <MetricStrip values={[
      { label: "Workflow stage", value: readable(state) },
      { label: "Documented requirements", value: requirements ? requirements.readiness.met_count + " / " + requirements.readiness.applicable_count : "Pending" },
      { label: "Clinician confirmations", value: requirements?.evidence.filter(fact => !!fact.acknowledgement).length ?? 0 },
    ]} />
    <div className="insight-grid local-case-grid">
      <section className="panel"><div className="panel-heading"><div><h2>Requirements</h2><p>{requirements ?
        `${requirements.readiness.met_count} of ${requirements.readiness.applicable_count} documented` : "Resolve coverage to open review"}</p></div><FileText size={20} aria-hidden="true" /></div>
        {requirements && <div className="documentation-progress">
          <label>Documentation progress <progress value={requirements.readiness.met_count} max={Math.max(1,requirements.readiness.applicable_count)} /></label>
          {requirements.readiness.met_count < requirements.readiness.applicable_count && <strong>
            {quantity(requirements.readiness.applicable_count - requirements.readiness.met_count, "unresolved requirement")}</strong>}
        </div>}
        <ul className="local-evidence-list">
          {requirements?.readiness.requirements.map((rule) => <li key={rule.requirement_id}><span>{rule.label}</span>
            <Status text={readable(rule.finding.status)} /></li>)}
        </ul>
        {!!requirements?.evidence.length && <div className="local-content"><h3>Evidence candidates</h3><ul className="local-evidence-list">
          {requirements.evidence.map((fact) => <li key={fact.fact_id}>
            <button className="local-link" onClick={() => openEvidence(fact)}>{readable(fact.candidate.fact_key)}</button>
            <span className="muted">{fact.acknowledgement ? "Meaning confirmed"
              : fact.verification.verdict === "supported" ? "Awaiting clinician" : readable(fact.verification.verdict)}</span></li>)}
        </ul></div>}
      </section>
      <aside className="local-sidebar"><section className="panel"><div className="panel-heading"><div><h2>Case actions</h2>
        <p>{readable(item.requested_service)} · {readable(item.urgency)}</p></div><ShieldCheck size={20} aria-hidden="true" /></div>
        <div className="local-content local-actions">
          {state === "MANUAL_REVIEW" && <p>Manual review required.</p>}
          {draft && <dl className="local-details"><div><dt>Draft version</dt><dd>{draft.payload.version}</dd></div>
            <div><dt>Policy version</dt><dd>{draft.payload.basis.policy_version}</dd></div>
            <div><dt>Payload hash</dt><dd><code>{draft.sha256}</code></dd></div></dl>}
          {draft && reviewer && <details className="local-extra"><summary>Inspect exact draft</summary>
            <div className="local-source"><pre>{JSON.stringify(draft.payload, null, 2)}</pre></div></details>}
          {action ?? (clinician && !["MANUAL_REVIEW", "REQUIREMENTS_RESOLVED"].includes(state) ?
            <p className="footnote">{state === "DRAFTING" ? "The specialist resolves coverage before evidence review opens." :
              "Use Confirmations to review completed and unresolved evidence."}</p> : reviewer && state !== "READY_FOR_APPROVAL" ?
            <p className="footnote">Recorded outcomes are in Decisions. A new decision requires a pending draft.</p> : null)}
          {draft && specialist && <button className="button secondary" disabled={busy} onClick={() => act(async () => {
            const { bundle } = await request<components["schemas"]["Exchange"]>(path + "/fhir");
            const url = URL.createObjectURL(new Blob([JSON.stringify(bundle, null, 2)], { type: "application/fhir+json" }));
            const download = document.createElement("a");
            download.href = url;
            const posted = state === "ADJUDICATED" || state === "CLOSED";
            download.download = caseId + (posted ? "-r4-adjudication.json" : "-r4-authorization.json");
            document.body.append(download);
            download.click();
            download.remove();
            setTimeout(() => URL.revokeObjectURL(url), 5000);
          }, "FHIR R4-based, PAS-inspired prototype exported.")}>Download FHIR R4 bundle</button>}
          {specialist && state === "DRAFTING" && <details className="local-extra"><summary>Create case from request</summary>
            <label className="field">New intended date<input type="date" value={newDate} onChange={(e) => setNewDate(e.target.value)} /></label>
            <button className="button secondary" disabled={!newDate || busy} onClick={() => act(async () => {
              const created = await request<LocalCase>("/cases", { ...options, body: { source_case_id: caseId, intended_date: newDate } });
              onCreated(created.case_id);
            }, "Case created.")}>Create synthetic case</button></details>}
          {(specialist || clinician) && ["REQUIREMENTS_RESOLVED", "MANUAL_REVIEW"].includes(state) && <details className="local-extra"><summary>Escalate a review gap</summary>
            <label className="field">Review reason<select value={manualReason} onChange={(e) => setManualReason(e.target.value)}>
              <option value="">Select reason</option><option value="source_conflict">Source conflict</option>
              <option value="insufficient_context">Insufficient context</option><option value="correction_needed">Correction needed</option>
            </select></label>
            <button className="button secondary" disabled={!manualReason || busy} onClick={() => write("/review-actions",
              { ...version, action: state === "MANUAL_REVIEW" ? "resume_review" : "manual_review", reason: manualReason },
              state === "MANUAL_REVIEW" ? "Returned to evidence review." : "Routed to manual review.")}>
              {state === "MANUAL_REVIEW" ? "Resume source review" : "Route to manual review"}</button></details>}
        </div></section>
        {specialist && state !== "DRAFTING" && state !== "MANUAL_REVIEW" && <details className="panel local-finance"><summary>Scenario estimate</summary>
          <div className="local-content"><button className="button secondary" disabled={busy} onClick={() => act(async () => {
            setFinance(await post<typeof finance>("/finance", { assumption: "reference" }));
          }, "Reference scenario calculated.")}>Calculate estimate</button>
          {finance && <dl className="local-details">{Object.entries(finance).filter(([key, value]) => key.endsWith("_cents") && typeof value === "number").slice(0, 6).map(([key, value]) =>
            <div key={key}><dt>{readable(key.replace(/_cents$/, ""))}</dt><dd>{currency.format(value / 100)}</dd></div>)}</dl>}</div>
        </details>}
        <section className="panel"><div className="panel-heading"><h2>Case activity</h2></div>
          <ol className="local-events">{events.slice(0, 12).map((event, index) => <li key={event.kind + event.recorded_epoch + index}>
            <span>{readable(event.kind)} · {label(event.outcome)}</span></li>)}</ol></section>
      </aside>
    </div>
    <dialog className="evidence-drawer" ref={drawer} aria-labelledby="local-evidence-title" onClose={() => setEvidence(null)}>
      <div className="panel-heading"><h2 id="local-evidence-title">Source evidence</h2>
        <button className="button secondary" onClick={() => drawer.current?.close()}>Close</button></div>
      {evidence && <div className="local-content"><h3>{readable(evidence.fact.candidate.fact_key)}</h3>
        <p className="footnote">Proposed finding · {findingValue(evidence.fact.candidate.value)} · {readable(evidence.fact.candidate.context.event_status)}</p>
        <p>{readable(evidence.fact.verification.reason)}</p>
        <EvidenceSource fact={evidence.fact} source={evidence.source} />
        {evidence.fact.acknowledgement ? <p>Source meaning confirmed by the assigned clinician.</p>
          : evidence.fact.verification.verdict !== "supported" ? <p>Manual verification required. The specialist can route this case for review.</p>
            : canConfirmMeaning ? <>
              <label className="local-confirmation"><input type="checkbox" checked={meaningConfirmed}
                onChange={(event) => setMeaningConfirmed(event.target.checked)} />
                <span>I verified that the source supports this finding and applies to this case.</span>
              </label>
              <button className="button primary" disabled={busy || !meaningConfirmed}
                onClick={() => act(async () => {
                  await post("/review-actions", { ...version, action: "confirm_meaning", fact_id: evidence.fact.fact_id, meaning_confirmed: meaningConfirmed });
                  drawer.current?.close();
                }, "Source meaning confirmed.")}>Confirm source meaning</button>
            </> : <p>An assigned clinician must verify this finding against the source.</p>}
      </div>}
    </dialog>
  </>;
}

function findingValue(value: AtomicFact["candidate"]["value"]): string {
  const measure = (amount: number, unit: string) =>
    unit === "basis_points" ? (amount / 100).toLocaleString("en-US") + "%" : amount + " " + label(unit);
  switch (value.kind) {
    case "boolean": return value.value ? "Yes" : "No";
    case "integer": return measure(value.value, value.unit);
    case "range": return measure(value.lower, value.unit) + "–" + measure(value.upper, value.unit);
    default: return value.value;
  }
}

function SideField({ labelText, value, onChange }: { labelText: string; value: Side; onChange: (v: Side) => void }) {
  return <label className="field">{labelText}<select value={value} onChange={(event) => onChange(event.target.value as Side)}>
    <option value="">Select side</option><option value="right">Right</option><option value="left">Left</option>
    <option value="bilateral">Bilateral</option></select></label>;
}

function EvidenceSource({ fact, source }: { fact: AtomicFact; source: SourceDocument | null }) {
  const provenance = fact.candidate.provenance;
  if (provenance.kind === "structured") return <div className="local-source"><p>{provenance.resource.document_id} · Version {provenance.resource.version}</p>
    <code>{provenance.field_pointer}</code><pre>{JSON.stringify(fact.candidate.value, null, 2)}</pre></div>;
  if (!source) return <div className="local-source"><p>Confirmed source excerpt · Version {provenance.document.version}</p><blockquote>{provenance.quote}</blockquote></div>;
  const chars = Array.from(source.original_text.replace(/\r\n?/g, "\n"));
  return <div className="local-source"><p>{readable(source.author_role)} · {source.recorded_at.slice(0, 10)} · Version {source.identity.version}</p>
    <pre>{chars.slice(0, provenance.char_start).join("")}<mark>{provenance.quote}</mark>{chars.slice(provenance.char_end).join("")}</pre></div>;
}

function LocalInsights({ openMethods, management }: { openMethods: () => void; management: boolean }) {
  const [atlas, setAtlas] = useState<Atlas>([]);
  const [selected, setSelected] = useState(0);
  const [simulation, setSimulation] = useState<{ case_count: number; adjudicated_cases: number } | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    Promise.all([request<Atlas>("/analytics/public").then(setAtlas),
      request<typeof simulation>("/analytics/simulation").then(setSimulation)]).catch((failure: unknown) => setError(message(failure)));
  }, []);
  const current = atlas[selected];
  return <><div className="page-heading"><div><h1>{management ? "Operations" : "Insights"}</h1><p>Public measures and synthetic activity</p></div></div>
    {error && <p role="alert" className="alert local-alert">{error}</p>}
    <div className="insight-grid"><section className="panel"><div className="panel-heading"><h2>Public statistics</h2></div>
      <div className="atlas"><label className="field">Reporting source<select value={selected} onChange={(e) => setSelected(Number(e.target.value))}>
        {atlas.map((group, i) => <option key={group.source_id} value={i}>{group.publisher} · {group.market} · {group.period}</option>)}</select></label>
        {current && <><p>{current.market} · {current.period}</p><p className="footnote">{current.population}</p>
          <CompletedReviews metrics={current.metrics} />
          <table className="atlas-table"><thead><tr><th scope="col">Measure</th><th scope="col">Value</th></tr></thead>
            <tbody>{current.metrics.map((metric) => <tr key={metric.metric_id}><td>{metric.label}
              {metric.kind === "rate" && metric.count_limitation && <span className="muted">{metric.count_limitation}</span>}
            </td><td>{metric.kind === "rate" ? (metric.rate_bps / 100).toFixed(metric.precision) + "%" :
              `${metric.approximate ? "≈" : ""}${count.format(metric.count)}`}
              {metric.kind === "rate" && metric.numerator_count != null && metric.denominator_count != null &&
                <span className="muted">{count.format(metric.numerator_count)} / {count.format(metric.denominator_count)}</span>}
            </td></tr>)}</tbody></table>
          <p className="footnote">{current.scope_note}</p><a href={current.source_url} target="_blank" rel="noreferrer">{current.publisher} source</a></>}
      </div></section><section className="panel"><div className="panel-heading"><h2>Synthetic activity</h2></div>
      <div className="local-content">{simulation && <dl className="local-details"><div><dt>Cases</dt><dd>{count.format(simulation.case_count)}</dd></div>
        <div><dt>Adjudicated</dt><dd>{count.format(simulation.adjudicated_cases)}</dd></div></dl>}
</div></section></div>
    {!management && <ForecastSummary />}
    <ResearchOverview openMethods={<button className="button secondary" onClick={openMethods}>Study methods</button>} />
  </>;
}
