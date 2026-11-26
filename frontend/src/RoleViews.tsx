import type { ReactNode } from "react";
import { MetricStrip, PageHeading, roleLabels, Status, words } from "./Enterprise";
import type { EmployeeRole } from "./Enterprise";

export type PermissionGrants = Record<string, readonly string[]>;
const permissions = [
  ["Read case records", "case_read", "Assignment and role fields"],
  ["Read full source documentation", "source_read", "Assigned sources"],
  ["Prepare and track requests", "case_prepare", "Assigned requests"],
  ["Route manual evidence review", "manual_review", "Assigned cases"],
  ["Confirm source meaning", "confirm_evidence", "Assigned findings"],
  ["Approve or return drafts", "approve_draft", "Assignment and separate identity"],
  ["View patient timelines", "patient_timeline", "Assigned episodes"],
  ["View case finance", "case_finance", "Assigned cases · billing stage for finance"],
  ["Reconcile and post claims", "billing", "Assigned billing view"],
  ["Download base R4 bundles", "case_export", "Assigned exports"],
  ["View aggregate analytics", "aggregates", ""],
  ["Manage accounts, assignments and policy", "administer", ""],
] as const;
const roles = Object.keys(roleLabels) as EmployeeRole[];

export function PermissionMatrix({ grants }: { grants: PermissionGrants }) {
  return <div className="permission-matrix">
    <p className="footnote">Allowed · workspace permission. Limited · assignment, fields or workflow apply. Restricted · unavailable.</p>
    {roles.map(role => <details className="study-details" key={role} open={role === "specialist"}>
      <summary>{roleLabels[role]}</summary>
      <dl>{permissions.map(([name, capability, scope]) => {
        const granted = grants[role]?.includes(capability);
        return <div key={capability}><dt>{name}</dt>
          <dd><Status text={granted ? scope ? "Limited" : "Allowed" : "Restricted"} />
            {granted && scope && <span className="footnote">{scope}</span>}</dd></div>;
      })}</dl>
    </details>)}
  </div>;
}

export type ConfirmationCase = {
  id: string; label: string; stage: string; pending: number; unresolved: number | undefined; confirmed: number; open: ReactNode;
};
export function Confirmations({ cases, loading, error, guidance }: {
  cases: ConfirmationCase[]; loading?: boolean; error?: string | undefined; guidance: ReactNode;
}) {
  const totals = cases.reduce((total, row) => ({
    pending: total.pending + row.pending,
    unresolved: total.unresolved + (row.unresolved || row.stage === "MANUAL_REVIEW" ? 1 : 0),
    confirmed: total.confirmed + row.confirmed,
  }), { pending: 0, unresolved: 0, confirmed: 0 });
  const sorted = [...cases].sort((a,b) => Number(b.pending > 0) - Number(a.pending > 0) ||
    Number(b.stage === "MANUAL_REVIEW") - Number(a.stage === "MANUAL_REVIEW") ||
    Number(!!b.unresolved) - Number(!!a.unresolved));
  return <><PageHeading title="Confirmations" description="Findings to check, unresolved documentation and completed confirmations" />
    {error && <p role="alert" className="alert">{error}</p>}
    {loading && <p role="status">Loading confirmations…</p>}
    {!loading && <MetricStrip values={[
      { label: "Findings awaiting confirmation", value: totals.pending },
      { label: "Cases with gaps or manual review", value: totals.unresolved },
      { label: "Confirmed findings", value: totals.confirmed },
    ]} />}
    <section className="panel enterprise-panel-body">
      <h2>Evidence review</h2>
      {!loading && !error && !totals.pending && <div className="role-empty"><strong>No findings awaiting confirmation</strong>{guidance}</div>}
      <ul className="staff-list">{sorted.map(row => <li key={row.id}>
        <div><strong>{row.label}</strong><span className="muted">{words(row.stage)}</span>
          <span className="muted">{row.pending.toLocaleString("en-US")} awaiting · {row.confirmed.toLocaleString("en-US")} confirmed
            {row.unresolved !== undefined ? " · " + row.unresolved.toLocaleString("en-US") + " unresolved" : ""}</span>
        </div>{row.open}
      </li>)}</ul>
    </section>
  </>;
}

const decisions: Record<string, string> = {
  approve: "Draft approved", return_draft: "Draft returned",
  payer_approve: "Simulated payer approval", payer_pend: "Information requested",
  payer_deny: "Administrative denial", reconsideration_deny: "Denial upheld",
  reconsideration_approve: "Approval on reconsideration",
};
export const decisionLabel = (action: string): string | undefined => decisions[action];

export function Decisions({ records, loading, error, guidance }: {
  records: { key: string; label: string; decision: string; when?: string; open: ReactNode }[];
  loading?: boolean; error?: string | undefined; guidance: ReactNode;
}) {
  return <><PageHeading title="Decisions" description="Recorded draft decisions and simulated payer outcomes" />
    {error && <p role="alert" className="alert">{error}</p>}
    {loading && <p role="status">Loading decision history…</p>}
    <section className="panel enterprise-panel-body"><h2>Decision history</h2>
      {!loading && !error && !records.length && <div className="role-empty"><strong>No recorded decisions</strong>{guidance}</div>}
      <ol className="staff-list">{records.map(row => <li key={row.key}>
        <div><strong>{row.label}</strong><Status text={row.decision} />
          {row.when && <time className="muted" dateTime={row.when}>{new Date(row.when).toLocaleString("en-US",
            { dateStyle: "medium", timeStyle: "short" })}</time>}</div>{row.open}
      </li>)}</ol>
    </section>
  </>;
}
