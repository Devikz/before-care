import { useEffect, useState } from "react";
import { Distribution, MetricStrip, PageHeading, quantity, roleLabels, Status, words } from "./Enterprise";
import type { EmployeeRole } from "./Enterprise";
import { FinanceCalculator } from "./FinanceCalculator";
import { Forecast, ForecastSummary } from "./Forecast";
import { PermissionMatrix } from "./RoleViews";
import type { PermissionGrants } from "./RoleViews";
import { request } from "./domain/local-api";
import type { LocalSession } from "./domain/local-api";
import type { components } from "./domain/local-api.generated";

type Model<T extends keyof components["schemas"]> = components["schemas"][T];
type Account = Model<"Account">;
type Assignment = Model<"AssignmentInfo">;
type BillingCase = Model<"BillingCase">;
type Totals = Model<"OperationTotals">;
type Side = BillingCase["authorized"]["side"];

const amount = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const currency = (cents: number) => amount.format(cents / 100);
const errorText = (error: unknown) => error instanceof Error ? error.message : "The workspace action could not be completed.";
const employeeRoles = Object.keys(roleLabels).filter(role => role !== "administrator") as Exclude<EmployeeRole, "administrator">[];
const roleName = (role: string) => role in roleLabels ? roleLabels[role as EmployeeRole] : words(role);

function useData<T>(path: string) {
  const [value, setValue] = useState<T | null>(null);
  const [error, setError] = useState("");
  const refresh = () => { setError(""); return request<T>(path).then(setValue).catch((e: unknown) => setError(errorText(e))); };
  useEffect(() => { void refresh(); }, [path]);
  return { value, setValue, error, refresh };
}

export function Operations({ title = "Operations overview" }: { title?: string }) {
  const { value, error } = useData<Totals>("/analytics/simulation");
  return <>
    <PageHeading title={title} description="Aggregate status across the local synthetic workspace" />
    {error && <p className="alert" role="alert">{error}</p>}
    {value ? <>
      <MetricStrip values={[
        { label: "Synthetic cases", value: value.case_count },
        { label: "Adjudicated", value: value.adjudicated_cases },
        { label: "Manual review", value: value.states.MANUAL_REVIEW ?? 0 },
      ]} />
      <section className="panel enterprise-panel-body">
        <Distribution label="Case stage distribution" values={value.states} />
      </section>
    </> : !error && <p role="status">Loading operations…</p>}
  </>;
}

export function AccessQueueSummary() {
  const data = useData<Totals>("/analytics/simulation");
  return <section className="panel enterprise-panel-body">
    <h2>Current synthetic access pathways</h2>
    {data.error && <p role="alert">{data.error}</p>}
    {data.value ? <MetricStrip values={[
      {label:"Manual review",value:data.value.states.MANUAL_REVIEW ?? 0},
      {label:"Payer information requested",value:data.value.states.PENDED ?? 0},
    ]} /> : !data.error && <p role="status">Loading access pathways…</p>}
  </section>;
}

export function Administration({ page, session }: { page: string; session: LocalSession }) {
  const users = useData<Account[]>("/admin/users");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [login, setLogin] = useState("");
  const [role, setRole] = useState<Exclude<EmployeeRole, "administrator">>("specialist");
  const [selected, choose] = useState("");
  const [nextRole, chooseRole] = useState<Exclude<EmployeeRole, "administrator">>("specialist");
  const picked = users.value?.find(item => item.actor_id === selected);
  async function act(action: () => Promise<unknown>, success: string) {
    setBusy(true); setError(""); setNotice("");
    try { await action(); setNotice(success); } catch (e) { setError(errorText(e)); } finally { setBusy(false); }
  }
  const update = (person: Account, active: boolean, chosen: EmployeeRole) => act(async () => {
    await request("/admin/users/" + person.actor_id, { method: "PUT", csrf: session.csrf, body: { role: chosen, active } });
    await users.refresh();
  }, "Account updated. Existing sessions were revoked when access changed.");
  return <>
    <p className="local-feedback" role="status">{notice}</p>
    {(error || users.error) && <p className="alert" role="alert">{error || users.error}</p>}
    {page === "users" ? <>
      <PageHeading title="Users" description="Local identities, role assignments and account status" />
      <div className="insight-grid">
        <section className="panel enterprise-panel-body">
          <h2>Employee directory</h2>
          {!users.value ? <p role="status">Loading users…</p> : <ul className="staff-list">
            {users.value.map(person => <li key={person.actor_id}><div><strong>{person.login}</strong>
              <span className="muted">{roleName(person.role)} · {person.active ? "Active" : "Inactive"}</span></div>
              {person.role !== "administrator" && <button className="button secondary" onClick={() => {
                choose(person.actor_id); chooseRole(person.role as Exclude<EmployeeRole, "administrator">);
              }}>Manage<span className="sr-only"> {person.login}</span></button>}</li>)}
          </ul>}
        </section>
        <section className="panel enterprise-panel-body staff-form">
          {picked ? <><h2>Manage {picked.login}</h2>
            <label className="field">Employee role<select value={nextRole} onChange={e => chooseRole(e.target.value as typeof nextRole)}>
              {employeeRoles.map(value => <option key={value} value={value}>{roleLabels[value]}</option>)}
            </select></label>
            <button className="button primary" disabled={busy || nextRole === picked.role}
              onClick={() => void update(picked, picked.active, nextRole)}>Save role</button>
            <button className="button secondary" disabled={busy}
              onClick={() => void update(picked, !picked.active, picked.role)}>
              {picked.active ? "Disable account" : "Enable account"}</button>
            <button className="text-button" onClick={() => choose("")}>Create another account</button>
          </> : <form className="staff-form" onSubmit={e => {
            e.preventDefault();
            void act(async () => {
              await request("/admin/users", { write: true, csrf: session.csrf, body: { login, role } });
              setLogin(""); await users.refresh();
            }, "Identity created. The local operator provisions its credential.");
          }}>
            <h2>Create local account</h2>
            <label className="field">Username<input value={login} onChange={e => setLogin(e.target.value)}
              minLength={3} maxLength={40} pattern="[a-z][a-z0-9._-]{2,39}" required /></label>
            <label className="field">Employee role<select value={role} onChange={e => setRole(e.target.value as typeof role)}>
              {employeeRoles.map(value => <option key={value} value={value}>{roleLabels[value]}</option>)}
            </select></label>
            <p className="footnote">The local operator installs the password separately.</p>
            <button className="button primary" disabled={busy}>Create account</button>
          </form>}
        </section>
      </div>
    </> : page === "permissions" ? <PermissionWorkspace users={users.value} session={session} />
      : page === "policies" ? <PolicyRegistry session={session} />
      : page === "audit" ? <AuditEvents />
      : <><Operations /><WorkspaceSettings session={session} /></>}
  </>;
}

function WorkspaceSettings({ session }: { session: LocalSession }) {
  const data = useData<Model<"WorkspaceSettings">>("/admin/settings");
  const [size, setSize] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  return <form className="panel enterprise-panel-body staff-form" onSubmit={e => {
    e.preventDefault(); setError(""); setNotice("");
    request("/admin/settings", { method: "PUT", csrf: session.csrf, body: { queue_limit: Number(size) } })
      .then(() => { data.setValue({ queue_limit: Number(size) }); setSize(""); setNotice("Queue page size updated."); }).catch(e => setError(errorText(e)));
  }}>
    <h2>Workspace settings</h2>
    <label className="field">Default queue page size<input type="number" min="5" max="50" step="1"
      value={size || data.value?.queue_limit || ""} onChange={e => setSize(e.target.value)} required /></label>
    <button className="button secondary" disabled={!size || Number(size) === data.value?.queue_limit}>Save page size</button>
    {notice && <p role="status">{notice}</p>}{(error || data.error) && <p role="alert">{error || data.error}</p>}
  </form>;
}

function PermissionWorkspace({ users, session }: { users: Account[] | null; session: LocalSession }) {
  const matrix = useData<PermissionGrants>("/admin/permissions");
  const assignments = useData<Assignment[]>("/admin/assignments");
  const [caseId, setCase] = useState("");
  const [actorId, setActor] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const selected = assignments.value?.find(item => item.case_id === caseId);
  const assigned = !!selected?.assignees.includes(actorId);
  const staff = users?.filter(item => item.active && ["specialist","clinician","reviewer","finance"].includes(item.role)) ?? [];
  return <>
    <PageHeading title="Permissions" description="Server-enforced roles and case assignments" />
    <div className="insight-grid">
      <section className="panel enterprise-panel-body"><h2>Role capabilities</h2>
        {matrix.value ? <PermissionMatrix grants={matrix.value} />
          : !matrix.error && <p role="status">Loading capabilities…</p>}
      </section>
      <form className="panel enterprise-panel-body staff-form" onSubmit={e => {
        e.preventDefault(); setError(""); setNotice("");
        request("/admin/assignments/" + caseId, { method: "PUT", csrf: session.csrf, body: { actor_id: actorId, assigned: !assigned }})
          .then(async () => { await assignments.refresh(); setNotice(assigned ? "Assignment revoked." : "Case assigned."); })
          .catch(e => setError(errorText(e)));
      }}>
        <h2>Case assignments</h2>
        <label className="field">Case<select value={caseId} onChange={e => setCase(e.target.value)} required>
          <option value="">Choose case</option>{assignments.value?.map(item => <option key={item.case_id}>{item.case_id}</option>)}
        </select></label>
        <label className="field">Employee<select value={actorId} onChange={e => setActor(e.target.value)} required>
          <option value="">Choose employee</option>{staff.map(item => <option key={item.actor_id} value={item.actor_id}>{item.login}</option>)}
        </select></label>
        <button className="button primary" disabled={!caseId || !actorId}>{assigned ? "Revoke assignment" : "Assign case"}</button>
        {selected && <div className="assignment-summary"><strong>{quantity(selected.assignees.length, "assigned employee")}</strong>
          {!selected.assignees.length ? <p className="footnote">This case has no current assignment.</p> :
            <ul>{selected.assignees.map(id => {
              const employee = users?.find(user => user.actor_id === id);
              return <li key={id}>{employee ? employee.login + " · " + roleName(employee.role) : id}</li>;
            })}</ul>}</div>}
        {notice && <p role="status">{notice}</p>}
      </form>
    </div>
    {(error || matrix.error || assignments.error) && <p className="alert" role="alert">{error || matrix.error || assignments.error}</p>}
  </>;
}

function PolicyRegistry({ session }: { session: LocalSession }) {
  const data = useData<Model<"PolicyInfo">[]>("/policies");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return <><PageHeading title="Policies" description="Effective-dated insurance configurations with verified signatures" />
    <section className="panel enterprise-panel-body"><h2>Signed policy registry</h2>
      <ul className="staff-list">{data.value?.map(item => <li key={item.bundle_id}>
        <div><strong>{item.bundle_id}</strong><span className="muted">Effective {item.effective_from} · {item.active ? "Active" : "Inactive"}</span></div>
        <button className="button secondary" disabled={busy} onClick={() => {
          setBusy(true); setError(""); setNotice("");
          request("/admin/policy-bundles/" + item.bundle_id + (item.active ? "/deactivate" : "/activate"),
            { write: true, csrf: session.csrf })
            .then(async () => { await data.refresh(); setNotice("Signed policy status updated."); })
            .catch(e => setError(errorText(e))).finally(() => setBusy(false));
        }}>{item.active ? "Deactivate" : "Activate"}<span className="sr-only"> {item.bundle_id}</span></button>
      </li>)}</ul>
      {notice && <p role="status">{notice}</p>}{(error || data.error) && <p role="alert">{error || data.error}</p>}
    </section></>;
}

function AuditEvents() {
  const data = useData<{ events: Model<"AuditEvent">[] }>("/audit");
  return <><PageHeading title="Audit logs" description="Append-only security and administration activity" />
    <section className="panel enterprise-panel-body"><h2>Recent protected events</h2>
      {data.error && <p role="alert">{data.error}</p>}
      {!data.value && !data.error && <p role="status">Loading activity…</p>}
      {data.value?.events.length === 0 && <div className="role-empty"><strong>No protected events recorded</strong>
        <p>Account, assignment, policy and workspace settings changes appear here when made.</p></div>}
      <ol className="staff-list">{data.value?.events.map((event, index) => <li key={index}>
        <div><strong>{words(event.kind)}</strong><span className="muted">{event.actor_id ?? "System"} · {words(event.outcome)}</span>
          {event.object_id && <span className="muted">Target {event.object_id}</span>}</div>
        <time dateTime={new Date(event.recorded_epoch * 1000).toISOString()}>
          {new Date(event.recorded_epoch * 1000).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" })}</time>
      </li>)}</ol>
    </section></>;
}

export function BillingWorkspace({ page, session, showClaims }: { page: string; session: LocalSession; showClaims: () => void }) {
  if (page === "forecast") return <><PageHeading title="Forecasts" description="Modeled reimbursement and patient collections" /><Forecast /></>;
  if (page === "calculator") return <><PageHeading title="Calculator" description="Fictional benefit and cash scenario comparison" /><FinanceCalculator /></>;
  return <ClaimQueue session={session} overview={page === "billing"} showClaims={showClaims} />;
}

function ClaimQueue({ session, overview, showClaims }: { session: LocalSession; overview: boolean; showClaims: () => void }) {
  const [selected, select] = useState("");
  const [extra, setExtra] = useState<BillingCase[]>([]);
  const [more, setMore] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState("");
  const data = useData<BillingCase[]>("/billing/claims");
  const items = [...(data.value ?? []), ...extra];
  function loadMore() {
    setLoadingMore(true); setMoreError("");
    request<BillingCase[]>("/billing/claims?offset=" + items.length)
      .then(next => { setExtra(old => [...old, ...next]); setMore(next.length > 0); })
      .catch((e: unknown) => setMoreError(errorText(e))).finally(() => setLoadingMore(false));
  }
  if (selected) return <ClaimDetail caseId={selected} session={session} back={() => {
    select(""); setExtra([]); setMore(true); setMoreError(""); void data.refresh();
  }} />;
  const billingPhase = (item: BillingCase) => {
    if (item.posted_amounts) return "Adjudicated";
    if (item.state === "CLAIM_SUBMITTED") return "Claim submitted";
    if (item.billed) return "Reconciled";
    if (item.actual) return "Reconciliation pending";
    return "Awaiting performed service";
  };
  const sorted = [...items].sort((a,b) => Number(b.state === "SERVICE_PERFORMED") - Number(a.state === "SERVICE_PERFORMED"));
  return <><PageHeading title={overview ? "Revenue overview" : "Claims"}
    description="Assigned authorizations, performed services and claim postings" />
    {(data.error || moreError) && <p role="alert" className="alert">{data.error || moreError}</p>}
    {data.value ? <MetricStrip values={[
      {label:"Assigned authorizations in view",value:items.length},
      {label:"Awaiting reconciliation",value:items.filter(item => item.state === "SERVICE_PERFORMED").length},
      {label:"Posted adjudications",value:items.filter(item => !!item.posted_amounts).length},
    ]} /> : !data.error && <p role="status">Loading billing records…</p>}
    {overview ? <><section className="panel enterprise-panel-body role-empty"><h2>Revenue integrity</h2>
      <p>Use Claims to compare the authorized, performed and billed service and review posted responsibilities.</p>
      <button className="button secondary" onClick={showClaims}>Open claims</button></section><ForecastSummary /></> :
      <section className="panel enterprise-panel-body">
        <h2>Billing worklist</h2>
        {data.value && !items.length && <div className="role-empty"><strong>No assigned billing records</strong>
          <p>Cases appear after simulated payer approval. Synthetic lumbar case 01 exercises the authorization-to-claim handoff.</p></div>}
        <ul className="staff-list">{sorted.map(item => <li key={item.case_id}>
          <div><strong>{item.title}</strong>
            <span className="muted">Authorized {item.authorized.code} · {quantity(item.authorized.units, "unit")}</span>
            <span className="muted">{item.actual ? "Performed " + item.actual.day + " · " + quantity(item.actual.units, "unit") : "Service pending"}
              {item.billed ? " · Billed " + quantity(item.billed.units, "unit") : ""}</span></div>
          <div><Status text={billingPhase(item)} />
            <button className="local-link" onClick={() => select(item.case_id)} aria-label={"Open claim for " + item.title}>Open claim</button></div>
        </li>)}</ul>
        {more && items.length > 0 && <button className="button secondary" onClick={loadMore} disabled={loadingMore}>{loadingMore ? "Loading claims…" : "Load more assigned claims"}</button>}
      </section>}
    </>;
}

function ClaimDetail({ caseId, session, back }: { caseId: string; session: LocalSession; back: () => void }) {
  const data = useData<BillingCase>("/billing/claims/" + caseId);
  const [day, setDay] = useState("");
  const [side, setSide] = useState<Side | "">("");
  const [units, setUnits] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [estimate, setEstimate] = useState<Model<"FinanceEstimate"> | null>(null);
  const [busy, setBusy] = useState(false);
  async function run(task: () => Promise<void>, success: string) {
    setBusy(true); setError(""); setNotice("");
    try { await task(); await data.refresh(); setNotice(success); }
    catch (e) { setError(errorText(e)); } finally { setBusy(false); }
  }
  const item = data.value;
  const options = { write: true, csrf: session.csrf };
  async function bill(action: "reconcile" | "submit") {
    await run(async () => {
      const result = await request<Model<"Reconciliation">>("/billing/claims/" + caseId,
        { ...options, body: { action, day, side, units: Number(units) } });
      if (!result.allowed) throw new Error("Claim mismatch · " + result.mismatches.map(words).join(", "));
    }, action === "reconcile" ? "Claim reconciled." : "Simulated claim submitted.");
  }
  const valid = day && side && Number.isInteger(Number(units)) && Number(units) >= 1 && Number(units) <= 20;
  return <>
    <button className="local-link local-back" onClick={back}>← Claims</button>
    <PageHeading title={item?.title ?? "Claim workspace"} description={item ? item.authorization_id + " · " + words(item.state) : "Assigned billing record"} />
    {(error || data.error) && <p className="alert" role="alert">{error || data.error}</p>}
    <p className="local-feedback" role="status">{notice}</p>
    {item && <div className="insight-grid">
      <section className="panel enterprise-panel-body"><h2>Service and authorization</h2>
        <dl className="permission-list">
          <div><dt>Authorization window</dt><dd>{item.valid_from} to {item.valid_through}</dd></div>
          {(["authorized", "actual", "billed"] as const).map(key => {
            const service = item[key];
            return <div key={key}><dt>{words(key)}</dt><dd>{service
              ? [service.code, words(service.side), service.levels.join(", "), service.units + (service.units === 1 ? " unit" : " units"), service.day].join(" · ")
              : "Awaiting this stage"}</dd></div>;
          })}
        </dl>
        <button className="button secondary" disabled={busy} onClick={() => void run(async () => {
          setEstimate(await request("/cases/" + caseId + "/finance", { ...options, body: { assumption: "reference" } }));
        }, "Scenario estimate calculated.")}>Calculate case estimate</button>
        {estimate && <MetricStrip values={[
          { label: "Expected payer cash", value: currency(estimate.expected_payer_cash_cents) },
          { label: "Expected patient collections", value: currency(estimate.expected_patient_cash_cents) },
        ]} />}
      </section>
      <section className="panel enterprise-panel-body staff-form"><h2>Reconciliation</h2>
        {item.actual && ["SERVICE_PERFORMED", "CLAIM_READY"].includes(item.state) ? <>
          <label className="field">Billed date<input type="date" value={day} onChange={e => setDay(e.target.value)} /></label>
          <label className="field">Billed side<select value={side} onChange={e => setSide(e.target.value as Side | "")}>
            <option value="">Select side</option><option value="right">Right</option><option value="left">Left</option><option value="bilateral">Bilateral</option>
          </select></label>
          <label className="field">Billed units<input type="number" min="1" max="20" step="1" value={units} onChange={e => setUnits(e.target.value)} /></label>
          <button className="button primary" disabled={!valid || busy} onClick={() => void bill("reconcile")}>Reconcile claim</button>
          {item.state === "CLAIM_READY" && <button className="button secondary" disabled={!valid || busy} onClick={() => void bill("submit")}>Submit claim</button>}
        </> : item.state === "CLAIM_SUBMITTED" ? <button className="button primary" disabled={busy} onClick={() => void run(async () => {
          await request("/billing/claims/" + caseId + "/adjudicate", options);
        }, "Simulated adjudication posted.")}>Post adjudication</button>
          : <p className="footnote">{item.actual ? "The claim has passed the reconciliation stage." : "Wait for the performed service to be recorded."}</p>}
        {item.posted_amounts && <MetricStrip values={[
          { label: "Patient responsibility", value: currency(item.posted_amounts.patient_cents) },
          { label: "Payer responsibility", value: currency(item.posted_amounts.payer_cents) },
        ]} />}
      </section>
    </div>}
  </>;
}
