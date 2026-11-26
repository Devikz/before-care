import { Activity, ChevronRight } from "lucide-react";
import type { ReactNode } from "react";

export const roleLabels = {
  specialist: "Authorization specialist",
  clinician: "Clinician",
  reviewer: "Authorization reviewer",
  finance: "Billing and finance",
  management: "Hospital management",
  administrator: "Administrator",
} as const;
export type EmployeeRole = keyof typeof roleLabels;

export const words = (value: string) =>
  value.toLowerCase().replaceAll("_", " ").replace(/^./, (first) => first.toUpperCase());

const grouped = new Intl.NumberFormat("en-US");
export const quantity = (value: number, noun: string) => grouped.format(value) + " " + noun + (value === 1 ? "" : "s");

const positive = /^(met|documented|allowed|affirmed|reviewer approved|human approved|payer approved|authorized|claim ready|reconciled|adjudicated|closed)$|approval|draft approved/;
const caution = /ambiguous|manual|expedited|awaiting|pending|unresolved|unverified|evidence review|requirements resolved|ready for approval|limited|information requested|pended|returned|mismatch|discrepancy/;
const negative = /urgent|unmet|not met|deni(ed|al)|conflict|restrict|unsupported|failed/;
export function statusTone(text: string) {
  const label = words(text).toLowerCase();
  if (negative.test(label)) return "bad";
  if (caution.test(label)) return "warn";
  if (positive.test(label)) return "good";
  return "neutral";
}

export function Status({ text }: { text: string }) {
  return <span className={"badge " + statusTone(text)}>{text}</span>;
}

export function ProductHeader({ navigation, controls, local, home }: {
  navigation: ReactNode; controls: ReactNode; local?: boolean; home: string;
}) {
  return <>
    <header className="enterprise-header">
      <div className="enterprise-brand-row frame">
        <a className="brand" href={home} aria-label="Before Care workspace">
          <span className="brand-mark"><Activity size={20} aria-hidden="true" /></span>Before Care
        </a>
        <div className="enterprise-controls">{controls}</div>
      </div>
      {navigation && <nav className="enterprise-nav frame" aria-label="Primary">{navigation}</nav>}
    </header>
    <div className="environment">
      <div className="frame environment-inner">
        <span><span className="status-dot" />{local ? "Authenticated workspace" : "Public demonstration"}</span>
        <span>{local ? "Synthetic data · Local only" : "Synthetic data · Simulated permissions"}</span>
      </div>
    </div>
  </>;
}

export function PageHeading({ title, description, aside }: {
  title: string; description?: string; aside?: ReactNode;
}) {
  return <div className="page-heading">
    <div><h1>{title}</h1>{description && <p>{description}</p>}</div>{aside}
  </div>;
}

export function MetricStrip({ values }: { values: { label: string; value: string | number }[] }) {
  return <dl className="metric-strip">{values.map(({ label, value }) => <div key={label}>
    <dt>{label}</dt><dd>{typeof value === "number" ? grouped.format(value) : value}</dd>
  </div>)}</dl>;
}

export function Distribution({ label, values }: { label: string; values: Record<string, number> }) {
  const entries = Object.entries(values).filter(([, count]) => count > 0);
  const total = entries.reduce((sum, [, count]) => sum + count, 0);
  return <figure className="distribution">
    <figcaption>{label}</figcaption>
    {total ? <><div className="distribution-bars" aria-hidden="true">
      {entries.map(([key, count]) => <span key={key} className={"distribution-" + statusTone(key)}
        style={{ flexGrow: count }} />)}
    </div><ul>{entries.map(([key, count]) => <li key={key}>
      <span className={"distribution-key distribution-" + statusTone(key)} aria-hidden="true" />
      {words(key)} <strong>{grouped.format(count)}</strong>
    </li>)}</ul></> : <p className="footnote">No cases in this view.</p>}
  </figure>;
}

export function Architecture() {
  const stages = [
    ["Scoped data", "Synthetic documents, structured fields and versioned payer policy"],
    ["Policy and evidence", "Coverage rules, fixed retrieval and contextual verification"],
    ["Human decisions", "Clinician confirmation, exact-draft review and payer simulation"],
    ["Revenue integrity", "Authorization-to-claim checks, exact-cent allocation and financial scenarios"],
  ];
  return <section className="panel architecture" aria-labelledby="architecture-heading">
    <div className="panel-heading"><div><h2 id="architecture-heading">System architecture</h2>
      <p>Operational workflow and research boundary</p></div></div>
    <ol>{stages.map(([title, description], index) => <li key={title}>
      <strong>{title}</strong><p>{description}</p>
      {index < stages.length - 1 && <ChevronRight className="architecture-arrow" size={16} aria-hidden="true" />}
    </li>)}</ol>
    <div className="architecture-notes">
      <p><strong>Access control</strong> · Local sessions, case assignments, scoped fields and append-only audit.</p>
      <p><strong>Analytics and research</strong> · Public aggregates and retained simulation outputs. Experimental models remain separate from case decisions.</p>
    </div>
  </section>;
}

export function CompletedReviews({ metrics }: { metrics: {
  metric_id: string; kind: string; numerator_count?: number | null; denominator_count?: number | null;
}[] }) {
  const rate = metrics.find(metric => metric.kind === "rate" && metric.metric_id === "provisional_affirmation");
  if (rate?.numerator_count == null || rate.denominator_count == null || rate.denominator_count < rate.numerator_count) return null;
  return <Distribution label="Decisions among completed reviews" values={{
    Affirmed: rate.numerator_count,
    "Other completed reviews": rate.denominator_count - rate.numerator_count,
  }} />;
}
