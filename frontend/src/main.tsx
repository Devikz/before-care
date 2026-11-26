import React, { Suspense, lazy, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity, BarChart3, Check, ChevronRight, Clock3,
  FileText, ListFilter, RotateCcw, Search, ShieldCheck, X,
} from "lucide-react";

import aggregateFile from "../../data/public_metrics/cms-opd-fy2024.json";
import { ResearchMethods, ResearchOverview } from "./Research";
import type { PublicAggregate } from "./domain/contracts.generated";
import { Architecture, CompletedReviews, Distribution, MetricStrip, PageHeading, ProductHeader, quantity, roleLabels, Status } from "./Enterprise";
import type { EmployeeRole } from "./Enterprise";
import { FinanceCalculator } from "./FinanceCalculator";
import { Forecast, ForecastSummary, PatientAccess } from "./Forecast";
import { Confirmations, decisionLabel, Decisions, PermissionMatrix } from "./RoleViews";
import grants from "./data/permission-matrix.json";
import {
  evidenceLabels, getSnapshot, initialReplay, readSpans, replays, rowState, transition,
} from "./domain/replay";
import type { Replay, ReplayState, Requirement, Snapshot } from "./domain/replay";
import "./styles.css";

const atlas = aggregateFile as PublicAggregate;
const num = new Intl.NumberFormat("en-US");
const dateFormat = new Intl.DateTimeFormat("en-US", { dateStyle: "medium", timeZone: "UTC" });
const formatDay = (value: string) => dateFormat.format(new Date(value + "T00:00:00Z"));
const home = "#/queue";
const caseUrl = (id: string) => "#/case/" + id;
const defaultCases = () => Object.fromEntries(replays.map((entry) => [entry.id, initialReplay(entry)]));

const urgencyLabel = {
  routine: "Routine",
  expedited: "Clinician-set expedited",
  urgent: "Clinician-set urgent",
};
const urgencyOrder = { urgent: 0, expedited: 1, routine: 2 };

function Badge({ children }: { children: string }) {
  return <Status text={children} />;
}

const demoNavigation = {
  specialist: [["queue","Work queue"],["case","Case workspace"],["insights","Insights"],["methods","Methods"]],
  clinician: [["queue","Assigned cases"],["case","Evidence"],["confirmations","Confirmations"],["methods","Methods"]],
  reviewer: [["queue","Review queue"],["decisions","Decisions"],["methods","Methods"]],
  finance: [["revenue","Revenue overview"],["queue","Claims"],["forecast","Forecasts"],["calculator","Calculator"]],
  management: [["overview","Overview"],["operations","Operations"],["finance","Financial insights"],["access","Patient access"],["methods","Methods"]],
  administrator: [["overview","Overview"],["users","Users"],["permissions","Permissions"],["policies","Policies"],["audit","Audit logs"]],
} as const satisfies Record<EmployeeRole, readonly (readonly [string, string])[]>;
const claimStages = new Set(["PAYER_APPROVED", "SCHEDULED", "SERVICE_PERFORMED", "CLAIM_READY", "CLAIM_SUBMITTED", "ADJUDICATED"]);
const decisionStages = new Set(["HUMAN_APPROVED", "PAYER_APPROVED", "PENDED", "DENIED", "DENIED_FINAL", "RECONSIDERATION_REQUESTED", "SCHEDULED", "SERVICE_PERFORMED", "CLAIM_READY", "CLAIM_SUBMITTED", "ADJUDICATED"]);

function App() {
  const [path, setPath] = useState(window.location.hash || home);
  const [role, setRole] = useState<EmployeeRole>("specialist");
  const [cases, setCases] = useState(defaultCases);
  const [resetKey, setResetKey] = useState(0);
  const [notice, setNotice] = useState("");
  const [assignment, setAssignment] = useState(true);
  const [adminEvents, setAdminEvents] = useState<string[]>([]);
  const title = useRef<HTMLElement>(null);
  const firstRoute = useRef(true);
  useEffect(() => {
    const changed = () => setPath(window.location.hash || home);
    window.addEventListener("hashchange", changed);
    return () => window.removeEventListener("hashchange", changed);
  }, []);
  useEffect(() => {
    if (!firstRoute.current) title.current?.focus({ preventScroll: true });
    firstRoute.current = false;
  }, [path]);

  function visibleFor(employee: EmployeeRole, item: Replay) {
    const state = cases[item.id]!.state;
    if (employee === "specialist") return true;
    if (employee === "clinician") return item.id !== "BC-1024" || assignment;
    if (employee === "reviewer") return state === "READY_FOR_APPROVAL" || decisionStages.has(state) || cases[item.id]!.eventHistory.includes("return_draft");
    return employee === "finance" && claimStages.has(state);
  }
  const items = replays.filter(item => visibleFor(role, item));
  const isCase = path.startsWith("#/case/");
  const current = isCase ? items.find(entry => caseUrl(entry.id) === path) : undefined;
  const tabs = demoNavigation[role];
  const key = isCase ? "case" : path.slice(2);
  const allowedPage = !isCase && tabs.some(([value]) => value === key);
  const page = current ? "case" : allowedPage ? key : tabs[0][0];
  const queuePage = tabs.find(([value]) => value === page)?.[1] ?? tabs[0][1];
  const defaultRoute = "#/" + tabs[0][0];
  useEffect(() => {
    if (isCase && !current && window.location.hash === path) {
      window.history.replaceState(window.history.state, "", defaultRoute);
      setPath(defaultRoute);
    }
  }, [current, defaultRoute, isCase, path]);
  const activeReview = items.filter(item => cases[item.id]!.state === "READY_FOR_APPROVAL");
  const openCase = (id: string) => <a className="button secondary" href={caseUrl(id)} aria-label={"Open case " + id}>Open case</a>;
  const stats = Object.values(cases).reduce<Record<string, number>>((record, item) => {
    record[item.state] = (record[item.state] ?? 0) + 1; return record;
  }, {});

  function changeRole(next: EmployeeRole) {
    const hash = window.location.hash;
    const openCase = replays.find(item => caseUrl(item.id) === hash);
    const destination = openCase && visibleFor(next, openCase) ? hash : "#/" + demoNavigation[next][0][0];
    setRole(next);
    setPath(destination);
    setNotice(roleLabels[next] + " workspace.");
    if (hash !== destination) window.location.hash = destination;
  }

  function reset() {
    setCases(defaultCases()); setAssignment(true); setAdminEvents([]); setRole("specialist");
    setResetKey(value => value + 1); setNotice("Demo reset."); setPath(home); window.location.hash = home;
  }

  return <>
    <a href="#main" className="skip-link" onClick={event => { event.preventDefault(); title.current?.focus(); }}>Skip to content</a>
    <ProductHeader home={defaultRoute}
      navigation={tabs.map(([id, label]) => id === "case" && !items.length
        ? null
        : <a key={id} href={id === "case" ? caseUrl(current?.id ?? items[0]!.id) : "#/" + id}
          aria-current={page === id ? "page" : undefined}>{label}</a>)}
      controls={<>
        <label className="demo-selector">Demo workspace<select value={role}
          onChange={event => changeRole(event.target.value as EmployeeRole)}>
          {Object.entries(roleLabels).map(([value,label]) => <option value={value} key={value}>{label}</option>)}
        </select></label>
        <button className="icon-button reset-button" onClick={reset}><RotateCcw size={16} aria-hidden="true" /><span>Reset demo</span></button>
      </>} />
    <main className="frame main" ref={title} id="main" tabIndex={-1}>
      <div className="sr-only" role="status">{notice}</div>
      {current ? <CaseWorkspace key={role + ":" + current.id + ":" + resetKey} replay={current} role={role}
        state={cases[current.id]!}
        update={updater => setCases(old => ({ ...old, [current.id]: updater(old[current.id]!) }))} />
        : role === "administrator" ? <DemoAdministration page={page} assignment={assignment} events={adminEvents} change={() => {
          setAssignment(!assignment); setAdminEvents([...adminEvents, assignment ? "BC-1024 assignment removed" : "BC-1024 assigned to clinician"]);
        }} /> : page === "methods" ? <Methods role={role} defaultRoute={defaultRoute} />
        : ["insights", "forecast", "calculator", "operations", "finance", "access"].includes(page) ? <Insights page={page} states={stats} />
        : role === "reviewer" && page === "decisions" ? <Decisions records={items.flatMap(item =>
          cases[item.id]!.eventHistory.flatMap((event, index) => {
            const decision = decisionLabel(event);
            return decision ? [{key: item.id + "-" + index, label: item.id + " · " + item.title,
              decision, open: openCase(item.id)}] : [];
          }).reverse())} guidance={<p>Recorded approvals, returns and payer outcomes appear here. Prepare BC-1024 as the specialist after clinical confirmation to exercise this workflow. <a href="#/queue">Review queue</a></p>} />
        : role === "clinician" && page === "confirmations" ? <Confirmations cases={items.map(item => {
          const state = cases[item.id]!;
          const snapshot = getSnapshot(item, state);
          const pending = state.state === "REQUIREMENTS_RESOLVED" && !state.clinicianConfirmed &&
            snapshot?.route === "ready" && snapshot.requirements.some(rule => rule.id === item.focus && rule.status === "met");
          return {id:item.id, label:item.id + " · " + item.title, stage:state.state, pending:Number(pending),
            confirmed:Number(state.clinicianConfirmed), unresolved:snapshot && snapshot.met < snapshot.total ? snapshot.total - snapshot.met : undefined,
            open:openCase(item.id)};
        })} guidance={<p>Review unresolved cases below. In {assignment ? <a href={caseUrl("BC-1024")}>BC-1024</a> : "BC-1024 after assignment is restored"}, the specialist can attach the existing diary before the clinician confirms its meaning.</p>} />
        : role === "finance" ? <DemoClaims cases={cases} items={items} overview={page === "revenue"} />
        : page === "overview" ? <><PageHeading title="Management overview" description="Operational, financial and access indicators for synthetic cases" />
          <MetricStrip values={[{label:"Synthetic cases",value: replays.length}, {label:"Adjudicated",value: stats.ADJUDICATED ?? 0},
            {label:"Manual review",value:stats.MANUAL_REVIEW ?? 0}]} />
          <section className="panel enterprise-panel-body"><Distribution label="Replay case stages" values={stats} /></section><ForecastSummary /></>
        : role === "reviewer" && !activeReview.length ? <><PageHeading title="Review queue" description="Assigned drafts awaiting an exact decision" />
          <section className="panel enterprise-panel-body role-empty"><h2>No drafts awaiting review</h2>
          <p>Prepare BC-1024 as the specialist after clinical confirmation, then return to the reviewer workspace.</p>
          <a href="#/decisions">View decision history</a></section></>
        : <Queue key={role + page + resetKey} role={role} heading={queuePage} cases={cases}
          entries={role === "reviewer" ? activeReview : items} />}
    </main>
    <footer className="frame footer"><span>Before Care</span><span>Educational demonstration · Synthetic cases · Simulated payer</span></footer>
  </>;
}

function DemoClaims({ items, cases, overview }: { items: Replay[]; cases: Record<string, ReplayState>; overview: boolean }) {
  return <><PageHeading title={overview ? "Revenue overview" : "Claims"}
      description="Authorized, performed, reconciled and adjudicated synthetic services" />
    <MetricStrip values={[
      {label:"Approved authorizations",value:items.length},
      {label:"Awaiting reconciliation",value:items.filter(item => cases[item.id]!.state === "SERVICE_PERFORMED").length},
      {label:"Adjudicated",value:items.filter(item => cases[item.id]!.state === "ADJUDICATED").length},
    ]} />
    {overview ? <><section className="panel enterprise-panel-body role-empty">
      <h2>Revenue integrity</h2><p>Compare service evidence with the authorized and billed units.</p>
      <a href="#/queue">Open claims</a></section><ForecastSummary /></> :
      <section className="panel enterprise-panel-body"><h2>Billing worklist</h2>
        {!items.length && <p>Approved demo services appear here after authorization.</p>}
        <ul className="staff-list">{items.map(item => {
          const state = cases[item.id]!;
          const performed = ["SERVICE_PERFORMED","CLAIM_READY","CLAIM_SUBMITTED","ADJUDICATED"].includes(state.state);
          return <li key={item.id}><div><strong>{item.id} · {item.procedure}</strong>
            <span className="muted">Authorization {item.authorization?.authorization_id ?? "pending"}</span>
            <span className="muted">{performed ? "Performed " + quantity(item.unitsPerformed, "unit") : "Awaiting performed service"}
              {performed ? " · Billed " + quantity(state.billedUnits, "unit") : ""}</span></div>
            <div><Status text={performed && state.billedUnits !== item.unitsPerformed ? "Unit mismatch" : rowState(item,state)} />
            <a href={caseUrl(item.id)} aria-label={"Open claim for " + item.id}>Open claim</a></div></li>;
        })}</ul>
      </section>}
  </>;
}

function DemoAdministration({ page, assignment, events, change }: {
  page: string; assignment: boolean; events: string[]; change: () => void;
}) {
  if (page === "audit") return <><PageHeading title="Audit logs" description="Actions taken in this browser demonstration" />
    <section className="panel enterprise-panel-body"><h2>Workspace activity</h2>
      {events.length ? <ol className="timeline">{events.map((event,index) => <li key={index}>{event}</li>)}</ol>
        : <div className="role-empty"><strong>No demo audit events</strong><p>Change the clinician assignment in Permissions to record an event in this browser.</p><a href="#/permissions">Open permissions</a></div>}</section></>;
  if (page === "policies") return <><PageHeading title="Policies" description="Fictional policy versions used in recorded cases" />
    <section className="panel enterprise-panel-body"><h2>Policy versions in this replay</h2>
      <ul className="staff-list">{[...new Set(replays.flatMap(item => item.policy ? [item.policy] : []))].map(version =>
        <li key={version}>BC-FACET {version}<span>{replays.filter(item => item.policy === version).length} cases</span></li>)}</ul>
    </section></>;
  if (page === "users") return <><PageHeading title="Users" description="Available simulated employee workspaces" />
    <section className="panel enterprise-panel-body"><h2>Demo workspaces</h2>
      <ul className="staff-list">{Object.values(roleLabels).map(role => <li key={role}>{role}</li>)}</ul>
      <a href="#/permissions">View capabilities and simulated assignments</a></section></>;
  if (page === "permissions") return <>
    <PageHeading title="Permissions" description="Local role policy reference · This browser uses simulated permissions" />
    <div className="insight-grid">
      <section className="panel enterprise-panel-body"><h2>Role capabilities</h2><PermissionMatrix grants={grants} /></section>
      <section className="panel enterprise-panel-body staff-form"><h2>Clinician assignment</h2>
        <p>BC-1024 {assignment ? "is assigned to the clinician workspace." : "is outside the clinician queue."}</p>
        <button className="button secondary" onClick={change}>{assignment ? "Remove demo assignment" : "Restore demo assignment"}</button>
        <p className="footnote">Switch to Clinician to see the updated queue. Reset demo restores the original assignment.</p>
      </section>
    </div>
  </>;
  return <><PageHeading title="Administration overview" description="Explore identity, assignment and policy oversight" />
    <MetricStrip values={[{label:"Employee workspaces",value:Object.keys(roleLabels).length},
      {label:"Synthetic cases",value:replays.length},{label:"Demo audit events",value:events.length}]} />
    <div className="insight-grid"><section className="panel enterprise-panel-body staff-form"><h2>Permissions and assignments</h2>
      <p>Review each workspace and change a case assignment in this browser.</p><a className="button primary" href="#/permissions">Open permissions</a></section>
      <section className="panel enterprise-panel-body staff-form"><h2>Policy versions</h2><p>Inspect which recorded cases use each version.</p><a className="button secondary" href="#/policies">Open policies</a></section></div>
  </>;
}

function Queue({ cases, entries, role, heading }: {
  cases: Record<string, ReplayState>; entries: Replay[]; role: EmployeeRole; heading: string;
}) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("All cases");
  const [sort, setSort] = useState("urgency");
  const items = entries.map((replay) => ({
    replay, state: cases[replay.id] ?? initialReplay(replay),
    status: rowState(replay, cases[replay.id] ?? initialReplay(replay)),
  }));
  const known = ["All cases", "Evidence review", "Ready for review", "Manual review", "Reconciliation"];
  const visible = items.filter(({ replay, status }) =>
    (filter === "All cases" || status === filter) &&
    [replay.id, replay.title, replay.procedure, status].join(" ").toLowerCase().includes(query.trim().toLowerCase()),
  ).sort((a, b) => {
    if (sort === "case") return a.replay.id.localeCompare(b.replay.id);
    if (sort === "date") return a.replay.intendedDate.localeCompare(b.replay.intendedDate);
    return urgencyOrder[a.replay.urgency] - urgencyOrder[b.replay.urgency] ||
      a.replay.id.localeCompare(b.replay.id);
  });
  const distribution = visible.reduce<Record<string, number>>((counts, item) => {
    counts[item.status] = (counts[item.status] ?? 0) + 1; return counts;
  }, {});
  return <>
      <PageHeading title={heading} description={role === "specialist"
        ? "Healthcare authorization readiness, patient access and financial integrity"
        : role === "finance" ? "Authorized, performed and billed services" : "Scoped synthetic cases"} aside={
        role === "specialist" ? <a className="button primary" href={caseUrl("BC-1024")}>Explore a case <ChevronRight size={16} aria-hidden="true" /></a> : undefined
      } />
      <MetricStrip values={[
        {label:"Cases in view",value:visible.length},
        {label:"Urgent",value:visible.filter(item => item.replay.urgency === "urgent").length},
        {label:"Expedited",value:visible.filter(item => item.replay.urgency === "expedited").length},
      ]} />
      <Distribution label="Case status distribution" values={distribution} />
      <section className="panel queue-panel" aria-labelledby="queue-heading">
        <div className="panel-heading queue-controls">
          <h2 id="queue-heading">Cases</h2>
          <label className="search">
            <Search size={17} aria-hidden="true" />
            <span className="sr-only">Search cases</span>
            <input placeholder="Search cases" value={query} onChange={(event) => setQuery(event.target.value)} />
          </label>
          <label className="sort">
            <ListFilter size={16} aria-hidden="true" />
            <span className="sr-only">Sort cases</span>
            <select value={sort} onChange={(event) => setSort(event.target.value)}>
              <option value="urgency">Clinician urgency</option>
              <option value="date">Intended date</option>
              <option value="case">Case ID</option>
            </select>
          </label>
        </div>
        <div className="filters" aria-label="Filter by case status">
          {known.map((item) => <button type="button" key={item} aria-pressed={filter === item}
            onClick={() => setFilter(item)}>{item}</button>)}
        </div>
        {visible.length ? (
          <table className="queue-table">
            <thead><tr>
              <th scope="col">Case</th><th scope="col">Requested procedure</th>
              <th scope="col">Status</th><th scope="col" className="date-col">Intended date</th>
              <th scope="col"><span className="sr-only">Open case</span></th>
            </tr></thead>
            <tbody>
              {visible.map(({ replay, status }) => <tr key={replay.id}>
                <td><strong className="case-id">{replay.id}</strong><span className="muted">{replay.title}</span></td>
                <td className="procedure-cell">{replay.procedure}
                  <span className="muted">{replay.urgency === "routine" ? "Routine" : <Status text={urgencyLabel[replay.urgency]} />}</span></td>
                <td><Badge>{status}</Badge></td>
                <td className="date-col">{formatDay(replay.intendedDate)}</td>
                <td><a href={caseUrl(replay.id)} className="table-link" aria-label={`Open case ${replay.id}`}>
                  <span>Open</span><ChevronRight size={16} aria-hidden="true" />
                </a></td>
              </tr>)}
            </tbody>
          </table>
        ) : <div className="empty">
          <h3>No matching cases</h3>
          <button className="button secondary" onClick={() => { setQuery(""); setFilter("All cases"); }}>
            Clear search and filters
          </button>
        </div>}
        <div className="table-footer">{visible.length} of {items.length} cases</div>
      </section>
    </>;
}

const HISTORY: Record<string, string> = {
  return_draft: "Draft returned", review_evidence: "Evidence reviewed", prepare_draft: "Draft prepared", approve: "Reviewer approved",
  start_submission: "Submission started", record_submission: "Receipt recorded", payer_approve: "Mock approval",
  schedule: "Scheduled", record_service: "Performed service recorded", reconcile_claim: "Claim reconciled",
  submit_claim: "Demo claim submitted", adjudicate_claim: "Simulated adjudication posted",
  payer_pend: "Information requested", payer_deny: "Administrative denial",
  revise_pended: "Pended request reopened", revise_denied: "Denied request reopened",
  request_reconsideration: "Reconsideration requested", reconsideration_deny: "Denial upheld",
  resolve: "Coverage resolved",
};

const billingEvents = new Set([
  "payer_approve", "schedule", "record_service", "reconcile_claim", "submit_claim", "adjudicate_claim",
]);

function CaseWorkspace({ replay, state, update, role }: {
  replay: Replay; state: ReplayState; update: (fn: (state: ReplayState) => ReplayState) => void; role: EmployeeRole;
}) {
  const [opened, setOpened] = useState<Requirement | null>(null);
  const [checked, setChecked] = useState(false);
  const [scheduleDay, setScheduleDay] = useState(replay.initialAppointment ?? replay.intendedDate);
  const snapshot = getSnapshot(replay, state);
  const seenPrimary = state.seen.includes(replay.focus);
  const ready = snapshot?.route === "ready";
  const specialist = role === "specialist";
  const clinician = role === "clinician";
  const reviewer = role === "reviewer";
  const finance = role === "finance";
  const canReadEvidence = (rule: Requirement) => !finance &&
    (!reviewer || (state.clinicianConfirmed && rule.status === "met"));
  const auth = replay.authorization;
  const validDay = auth && scheduleDay >= auth.valid_from && scheduleDay <= auth.valid_through;
  const run = (...actions: string[]) => update((old) => transition(old, ...actions));
  const revise = (event: "revise_pended" | "revise_denied") => update((old) => ({
    ...transition(old, event, "resolve"), draftVersion: 2, seen: [], clinicianConfirmed: false,
  }));
  const payloadHash = state.draftVersion === 1 ? replay.payloadHash : replay.revisedPayloadHash;

  let control: React.ReactNode = null;
  if (state.state === "REQUIREMENTS_RESOLVED") {
    control = <>
      {specialist && replay.revised && !state.attached &&
        <button className="button secondary" disabled={!seenPrimary} onClick={() => update((old) => ({
          ...old, attached: true, clinicianConfirmed: false, seen: old.seen.filter((id) => id !== replay.focus),
        }))}>Attach existing diary</button>}
      {specialist && ready && <button className="button primary" disabled={!state.clinicianConfirmed}
        onClick={() => run("review_evidence", "prepare_draft")}>Prepare draft</button>}
      {clinician && ready && !state.clinicianConfirmed && <p className="action-note">Open the highlighted requirement and confirm the source meaning.</p>}
      {specialist && ready && !state.clinicianConfirmed && <p className="action-note">Clinician confirmation is required to prepare this draft.</p>}
      {specialist && !seenPrimary && !ready && <p className="action-note">Review the highlighted requirement to continue.</p>}
      {seenPrimary && !ready && !replay.revised &&
        <p className="action-note">The documented evidence does not support preparing a draft.</p>}
    </>;
  } else if (reviewer && state.state === "READY_FOR_APPROVAL") {
    control = <>
      <p className="action-note">Version {state.draftVersion} · Payload <code>{payloadHash?.slice(0, 12)}</code></p>
      <button className="button primary" disabled={!state.clinicianConfirmed} onClick={() => run("approve")}>Approve draft</button>
      {replay.revisedPayloadHash && state.draftVersion === 1 && <button className="button secondary"
        onClick={() => update(old => ({
          ...transition(old, "return_draft", "resolve"), draftVersion: 2, clinicianConfirmed: false, seen: [],
        }))}>Return draft</button>}
    </>;
  } else if (specialist && state.state === "HUMAN_APPROVED") {
    const outcome = state.draftVersion === 1 ? replay.firstOutcome : undefined;
    const event = outcome === "pended" ? "payer_pend" : outcome === "denied" ? "payer_deny" : "payer_approve";
    control = <button className="button primary"
      onClick={() => run("start_submission", "record_submission", event)}>Submit to demo payer</button>;
  } else if (specialist && state.state === "PENDED") {
    control = <>
      <p className="action-note">{replay.respondBy
        ? "The simulated payer requested more information by " + formatDay(replay.respondBy) + "."
        : "The simulated payer requested more information."}</p>
      <button className="button primary" onClick={() => revise("revise_pended")}>Revise request</button>
    </>;
  } else if (specialist && state.state === "DENIED") {
    control = <>
      <p className="action-note">The simulated payer returned an administrative denial.</p>
      <button className="button primary" onClick={() => revise("revise_denied")}>Revise request</button>
      <button className="button secondary" onClick={() => run("request_reconsideration")}>Request reconsideration</button>
    </>;
  } else if (specialist && state.state === "RECONSIDERATION_REQUESTED") {
    control = <button className="button primary" onClick={() => run("reconsideration_deny")}>Replay payer decision</button>;
  } else if (state.state === "DENIED_FINAL") {
    control = <p className="action-note">The simulated payer upheld the administrative denial.</p>;
  } else if (specialist && state.state === "PAYER_APPROVED") {
    control = <>
      <label className="field">Appointment date<input type="date" value={scheduleDay}
        onChange={(event) => setScheduleDay(event.target.value)} /></label>
      <button className="button primary" disabled={!validDay} onClick={() => update((old) => ({
        ...transition(old, "schedule"), appointmentDay: scheduleDay,
      }))}>Schedule service</button>
      {!validDay && <p className="action-note">Choose a day in the authorization window.</p>}
    </>;
  } else if (specialist && state.state === "SCHEDULED") {
    control = <button className="button primary" onClick={() => run("record_service")}>Record service</button>;
  } else if (finance && state.state === "SERVICE_PERFORMED") {
    const mismatch = state.billedUnits !== replay.unitsPerformed;
    control = <>
      <p className="action-note">Recorded service units <strong>{replay.unitsPerformed}</strong></p>
      <label className="field">Billed units<input type="number" min="1" max="20" step="1"
        value={state.billedUnits} onChange={(event) => {
          const amount = event.target.valueAsNumber;
          if (Number.isInteger(amount) && amount >= 1 && amount <= 20) {
            setChecked(false);
            update((old) => ({ ...old, billedUnits: amount }));
          }
        }} /></label>
      <button className="button primary" onClick={() => {
        setChecked(true);
        if (!mismatch) run("reconcile_claim");
      }}>Check reconciliation</button>
      {checked && mismatch && <p className="alert" role="alert">Billed units differ from the recorded service.</p>}
    </>;
  } else if (finance && state.state === "CLAIM_READY") {
    control = <button className="button primary" onClick={() => run("submit_claim")}>Submit demo claim</button>;
  } else if (finance && state.state === "CLAIM_SUBMITTED") {
    control = <>
      <p className="confirmation"><Check size={17} aria-hidden="true" /> Simulated claim submitted</p>
      <button className="button primary" onClick={() => run("adjudicate_claim")}>Post simulated adjudication</button>
    </>;
  } else if (state.state === "ADJUDICATED") {
    control = <p className="confirmation"><Check size={17} aria-hidden="true" /> Simulated adjudication posted</p>;
  } else if (state.state === "MANUAL_REVIEW") {
    control = <p className="action-note">{replay.manualReason}</p>;
  }
  const authorized = auth && claimStages.has(state.state);
  const performed = authorized && !["PAYER_APPROVED", "SCHEDULED"].includes(state.state);
  const events = finance ? state.eventHistory.filter(event => billingEvents.has(event)) : state.eventHistory;
  return (
    <>
      <a className="back-link" href={home}>{finance ? "Claims" : reviewer ? "Review queue" : clinician ? "Assigned cases" : "Work queue"}</a>
      <div className="page-heading case-heading">
        <div><div className="case-meta">{replay.id} · {replay.site}</div>
          <h1>{replay.procedure}</h1><p>{replay.plan} · {formatDay(replay.intendedDate)}</p></div>
        <div className="case-heading-status"><Badge>{rowState(replay, state)}</Badge>
          {!finance && replay.urgency !== "routine" && <span className="subtle-label"><Status text={urgencyLabel[replay.urgency]} /></span>}</div>
      </div>
      <MetricStrip values={[
        {label:"Workflow stage",value:rowState(replay,state)},
        {label:finance ? "Recorded service units" : "Documented requirements",value:finance ? performed ? replay.unitsPerformed : "Pending" : snapshot ? snapshot.met + " / " + snapshot.total : "Manual review"},
        {label:finance ? "Billed units" : "Clinician confirmation",value:finance ? performed ? state.billedUnits : "Pending" : state.clinicianConfirmed ? "Confirmed" : "Pending"},
      ]} />
      <div className="case-layout">
        <section className="panel" aria-labelledby="evidence-title">
          <div className="panel-heading">
            <div><h2 id="evidence-title">{finance ? "Service and authorization" : "Documentation"}</h2>
              {!finance && replay.policy && <p>Policy BC-FACET {replay.policy} · LCD L35936 v{replay.policySource}</p>}</div>
            {snapshot && !finance && <span className="score">{snapshot.met} / {snapshot.total} documented</span>}
          </div>
          {finance ? <div className="enterprise-panel-body">
            {performed ? <p className="footnote">Synthetic service performed {formatDay(state.appointmentDay ?? replay.intendedDate)}.</p>
              : <p className="footnote">Awaiting performed service.</p>}
          </div> : snapshot ? <>
            {state.attached && <p className="inline-notice" role="status">
              <FileText size={16} aria-hidden="true" /> Existing pain diary attached.
            </p>}
            {state.draftVersion === 2 && <p className="inline-notice" role="status">
              <FileText size={16} aria-hidden="true" /> Existing credential record added.
            </p>}
            <div className="documentation-progress">
              <label>Documentation progress <progress value={snapshot.met} max={Math.max(1,snapshot.total)} /></label>
              {snapshot.met < snapshot.total && <strong>{quantity(snapshot.total - snapshot.met, "unresolved requirement")}</strong>}
            </div>
            <ul className="requirement-list">
              {snapshot.requirements.map((requirement) => (
                <li key={requirement.id} className={requirement.id === replay.focus ? "focus-row" : undefined}>
                  <div><strong>{requirement.label}</strong><span className="muted">{requirement.id}</span></div>
                  <Badge>{evidenceLabels[requirement.status]}</Badge>
                  {canReadEvidence(requirement) && <button className="text-button" onClick={() => setOpened(requirement)}
                    aria-label={`Review evidence for ${requirement.label}`}>Review evidence</button>}
                </li>
              ))}
            </ul>
          </> : <div className="empty manual">
            <ShieldCheck size={26} aria-hidden="true" /><h3>Manual review</h3>
            <p>Review the request and its scope with the responsible clinician.</p>
          </div>}
        </section>
        <aside className="case-side">
          <section className="panel">
            <div className="panel-heading"><div><h2>Case actions</h2><p>Simulated workflow</p></div></div>
            <div className="action-body" aria-live="polite">{control ?? <p className="footnote">This stage has no action in the {roleLabels[role].toLowerCase()} workspace.</p>}</div>
            {authorized && <dl className="auth-details">
              <div><dt>Authorization</dt><dd>{auth.authorization_id}</dd></div>
              <div><dt>Validity</dt><dd>{formatDay(auth.valid_from)} – {formatDay(auth.valid_through)}</dd></div>
              {state.appointmentDay && <div><dt>Appointment</dt><dd>{formatDay(state.appointmentDay)}</dd></div>}
            </dl>}
          </section>
          <section className="panel">
            <div className="panel-heading"><h2>Timeline</h2></div>
            <ol className="timeline">
              {!finance && <li><Clock3 size={15} aria-hidden="true" /> Synthetic request captured</li>}
              {replay.variant === "claim" && <li><Check size={15} aria-hidden="true" /> Performed service recorded</li>}
              {finance && !events.length && replay.variant !== "claim" && authorized &&
                <li><Check size={15} aria-hidden="true" /> Mock approval</li>}
              {events.map((event, index) =>
                <li key={event + index}><Check size={15} aria-hidden="true" />{HISTORY[event] ?? event}</li>)}
            </ol>
          </section>
        </aside>
      </div>
      {opened && snapshot && canReadEvidence(opened) && <EvidenceDialog key={opened.id} rule={opened} snapshot={snapshot}
        canConfirm={clinician && ready && opened.id === replay.focus && opened.status === "met" && !state.clinicianConfirmed}
        excerptOnly={reviewer}
        confirm={() => { update(old => ({ ...old, clinicianConfirmed: true })); setOpened(null); }}
        close={() => setOpened(null)} onReview={() => {
          update((old) => old.seen.includes(opened.id) ? old : ({ ...old, seen: [...old.seen, opened.id] }));
          setOpened(null);
        }} />}
    </>
  );
}

function EvidenceDialog({ rule, snapshot, close, onReview, canConfirm, confirm, excerptOnly }: {
  rule: Requirement; snapshot: Snapshot; close: () => void; onReview: () => void;
  canConfirm: boolean; confirm: () => void; excerptOnly: boolean;
}) {
  const [confirmed, setConfirmed] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const available = snapshot.documents.flatMap((document) =>
    document.facts.filter((fact) => rule.evidenceIds.includes(fact.id)).map((fact) => ({ document, fact })));
  available.sort((a, b) => Number(b.document.documentId.endsWith("-DIARY")) - Number(a.document.documentId.endsWith("-DIARY"))
    || Number(b.fact.key === "relief_bps") - Number(a.fact.key === "relief_bps")
    || b.fact.start - a.fact.start);
  const [selected, setSelected] = useState(0);
  const match = available[selected];
  useEffect(() => {
    const node = dialog.current;
    node?.showModal();
    return () => { if (node?.open) node.close(); };
  }, []);
  const chunks = match ? readSpans(match.document.text, match.fact) : undefined;

  function dismiss(afterClose: () => void) {
    dialog.current?.close();
    afterClose();
  }

  return (
    <dialog className="evidence-dialog" ref={dialog} aria-labelledby="drawer-heading" onCancel={(event) => {
      event.preventDefault();
      dismiss(close);
    }}>
      <div className="panel-heading">
        <div><h2 id="drawer-heading">{rule.label}</h2><p>Source evidence · {rule.id}</p></div>
        <button className="icon-button" aria-label="Close evidence" onClick={() => dismiss(close)}><X size={21} /></button>
      </div>
      <div className="drawer-body">
          <Badge>{evidenceLabels[rule.status]}</Badge>
        {match && chunks ? <>
          {available.length > 1 && <label className="field">Evidence span
            <select value={selected} onChange={(event) => setSelected(Number(event.target.value))}>
              {available.map(({ fact, document }, index) =>
                <option key={fact.id} value={index}>{document.documentId.endsWith("-DIARY") ? "Pain diary" : "Case note"} · {index + 1}</option>)}
            </select>
          </label>}
          <blockquote>{match.fact.quote}</blockquote>
          <div className="source-meta">
            {match.document.authorRole} · {formatDay(match.document.recorded)} · v{match.document.version}
          </div>
          {!excerptOnly && <details><summary>View source note</summary>
            <p className="note-text">{chunks[0]}<mark>{chunks[1]}</mark>{chunks[2]}</p>
          </details>}
        </> : <p>There is no supporting span in the current snapshot.</p>}
        <p className="action-note">The status comes from the recorded synthetic assessment.</p>
        {canConfirm && match && <label className="local-confirmation">
          <input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />
          <span>I verified that the source supports the finding in this synthetic case.</span>
        </label>}
      </div>
      <div className="drawer-actions">
        <button className="button secondary" onClick={() => dismiss(close)}>Close</button>
        {canConfirm && match ? <button className="button primary" disabled={!confirmed} onClick={() => dismiss(confirm)}>Confirm source meaning</button>
          : <button className="button primary" onClick={() => dismiss(onReview)}>Continue replay</button>}
      </div>
    </dialog>
  );
}

function Insights({ page = "insights", states }: { page?: string; states: Record<string, number> }) {
  const labels: Record<string, [string, string]> = {
    insights: ["Insights", "Public authorization statistics and independent financial scenarios"],
    forecast: ["Forecasts", "Cash uncertainty across modeled authorization and claim pathways"],
    calculator: ["Calculator", "Compare modeled cash and access under fictional benefits"],
    operations: ["Operations", "Public utilization measures and research from synthetic cohorts"],
    finance: ["Financial insights", "Modeled payer receipts, patient collections and administrative cost"],
    access: ["Patient access", "Modeled served share and evaluation uncertainty"],
  };
  const [title, description] = labels[page] ?? labels.insights!;
  return <>
    <PageHeading title={title} description={description} />
    {page === "calculator" ? <FinanceCalculator /> : ["forecast", "finance", "access"].includes(page)
      ? page === "access" ? <><section className="panel enterprise-panel-body">
        <h2>Current replay access pathways</h2><MetricStrip values={[
          {label:"Manual review",value:states.MANUAL_REVIEW ?? 0},
          {label:"Payer information requested",value:states.PENDED ?? 0},
        ]} /></section><PatientAccess /></> : <Forecast /> : <>
        <div className="insight-grid">
        <section className="panel" aria-labelledby="public-title">
          <div className="panel-heading"><div><h2 id="public-title">Public statistics</h2>
            <p>{atlas.market} · FY 2024</p></div><BarChart3 size={20} aria-hidden="true" /></div>
          <div className="atlas enterprise-panel-body">
            <p>{atlas.population}</p>
            <CompletedReviews metrics={atlas.metrics} />
            <table className="atlas-table"><thead><tr><th scope="col">Measure</th><th scope="col">Value</th></tr></thead>
              <tbody>{atlas.metrics.map((metric) => <tr key={metric.metric_id}>
                <td>{metric.label}<span className="muted">{metric.kind === "rate" && metric.count_limitation
                  ? metric.count_limitation : metric.definition.numerator}</span></td>
                <td><strong>{metric.kind === "count" ? num.format(metric.count)
                  : (metric.rate_bps / 100).toFixed(metric.precision) + "%"}</strong>
                  {metric.kind === "rate" && metric.numerator_count != null && metric.denominator_count != null &&
                    <span className="muted">{num.format(metric.numerator_count)} / {num.format(metric.denominator_count)}</span>}
                </td>
              </tr>)}</tbody>
            </table>
            <p className="footnote">{atlas.scope_note}</p>
            <a href={atlas.source_url} target="_blank" rel="noreferrer">CMS source · Page 3</a>
          </div>
        </section>

          {page === "operations" && <section className="panel enterprise-panel-body">
            <Distribution label="Current replay stages" values={states} /></section>}
        </div>
        {page === "insights" && <FinanceCalculator />}
        <ResearchOverview openMethods={<a className="button secondary" href="#/methods">Study methods</a>} />
      </>}
  </>;
}

function Methods({ role, defaultRoute }: { role: EmployeeRole; defaultRoute: string }) {
  return (
    <>
      <div className="page-heading"><div><h1>Methods</h1><p>Sources, calculations and replay boundaries</p></div></div>
      <div className="method-grid">
        <section className="panel method-card"><h2>Evidence and policy</h2>
          <p>This preview uses precomputed, synthetic notes and review outcomes. Before Care resolves a fictional benefit and a dated policy for New York hospital outpatient lumbar procedures. Source excerpts in the workspace are synthetic.</p>
          <a href="https://www.cms.gov/medicare-coverage-database/view/lcd.aspx?lcdid=35936&ver=59"
            target="_blank" rel="noreferrer">CMS coverage reference</a></section>
        <section className="panel method-card"><h2>Cash and access</h2>
          <p>The calculator weights service, claim payment and patient collections across authorization pathways. It keeps delivery cost, contribution and served share separate. The two benefit variants are fictional.</p>
          {role === "specialist" && <a href="#/insights">Open Insights and calculator</a>}
          {role === "management" && <a href="#/finance">Open Financial insights</a>}</section>
        <section className="panel method-card"><h2>Local replay</h2>
          <p>The 16 cases replay approval, payer responses, scheduling and claim checks in the browser. The separate local workbench uses transactional approvals. The extraction study scored 30 synthetic cases and retained manual source review.</p>
          <a href={defaultRoute}>Return to {demoNavigation[role][0][1].toLowerCase()}</a>
          <a href="./THIRD_PARTY_NOTICES.txt">Third-party notices</a></section>
      </div>
      <Architecture />
      <ResearchMethods />
    </>
  );
}

const root = createRoot(document.getElementById("root")!);
if (import.meta.env.MODE === "workbench") {
  const LocalWorkbench = lazy(() => import("./LocalWorkbench"));
  root.render(<Suspense fallback={<p role="status">Loading local workspace…</p>}><LocalWorkbench /></Suspense>);
} else {
  root.render(<App />);
}
