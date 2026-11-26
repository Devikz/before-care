import { useState } from "react";
import data from "./data/enterprise-research.json";
import { MetricStrip, quantity, words } from "./Enterprise";

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const tickMoney = new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 1,
});
const cash = (cents: number) => usd.format(cents / 100);
const percent = (value: number) => (value * 100).toFixed(2) + "%";
const range = (values: number[], format: (value: number) => string) => values.map(format).join("–");
const f = data.forecast;
const source = `${quantity(f.replicates, "paired forecast")} · ${quantity(f.episodes, "synthetic episode")} per run`;
const receipts = f.delta.total_cents_per_episode;
const served = f.delta.served_share;
const labels = { reference: "Reference", documentation: "Documentation" } as const;
type Scenario = keyof typeof labels;
const scenarios: Scenario[] = ["reference", "documentation"];

export function ForecastSummary() {
  return <section className="panel enterprise-panel-body">
    <h2>Modeled cash and access</h2>
    <p className="footnote">{source}</p>
    <MetricStrip values={[
      { label: "Documentation vs reference · receipts per episode", value: "+" + cash(receipts.mean) },
      { label: "Documentation vs reference · served share", value: "+" + (served.mean * 100).toFixed(2) + " pp" },
    ]} />
    <p className="footnote">95% Monte Carlo intervals · {range(receipts.mean_ci95, cash)} and{" "}
      {range(served.mean_ci95, value => (100 * value).toFixed(2))} percentage points.</p>
  </section>;
}

export function Forecast() {
  const [scenario, select] = useState<Scenario>("reference");
  const [stream, selectStream] = useState<"weekly_payer_cents" | "weekly_patient_cents">("weekly_payer_cents");
  const [week, selectWeek] = useState(5);
  const rows = f.scenarios[scenario][stream];
  const selected = rows[week]!;
  const otherScenario = scenario === "reference" ? "documentation" : "reference";
  const other = f.scenarios[otherScenario][stream][week]!;
  const currencyTitle = stream === "weekly_payer_cents" ? "Payer cash" : "Patient collections";
  const steps = 4;
  const highest = Math.max(1, ...scenarios.flatMap(label => f.scenarios[label][stream].map(row => row[2]!)));
  const tick = Math.ceil(highest / steps / 100000) * 100000;
  const y = (value: number) => 100 - value * 100 / (tick * steps);
  const x = (index: number) => index * 510 / (rows.length - 1);
  const points = (series: number[][], position: number) => series.map((row, index) => `${x(index)},${y(row[position]!)}`);
  const band = [...points(rows, 2), ...points(rows, 0).reverse()].join(" ");
  const measures = [
    ["Payer cash per episode", "payer_cents_per_episode", cash],
    ["Patient collections per episode", "patient_cents_per_episode", cash],
    ["Administrative labor per episode", "labor_cents_per_episode", cash],
    ["Initially authorized", "initial_approval_share", percent],
    ["Claim paid", "paid_claim_share", percent],
  ] as const;
  return <section className="panel forecast-panel" aria-labelledby="forecast-heading">
    <div className="panel-heading"><div><h2 id="forecast-heading">Cash forecast</h2><p>{source}</p></div></div>
    <div className="enterprise-panel-body analytics-stack">
      <MetricStrip values={[
        { label: "Additional receipts per episode", value: "+" + cash(receipts.mean) },
        { label: "95% Monte Carlo interval for mean change", value: range(receipts.mean_ci95, cash) },
      ]} />
      <div className="chart-controls">
        <label className="field">Forecast scenario<select value={scenario} onChange={e => select(e.target.value === "reference" ? "reference" : "documentation")}>
          <option value="reference">Reference</option><option value="documentation">Documentation scenario</option>
        </select></label>
        <label className="field">Cash stream<select value={stream} onChange={e => selectStream(e.target.value === "weekly_payer_cents" ? "weekly_payer_cents" : "weekly_patient_cents")}>
          <option value="weekly_payer_cents">Payer cash</option><option value="weekly_patient_cents">Patient collections</option>
        </select></label>
      </div>
      <figure className="cash-figure">
        <figcaption>{currencyTitle} by forecast week</figcaption>
        <p className="axis-title">Weekly total (USD)</p>
        <div className="forecast-axes" aria-hidden="true">
          <div className="forecast-ticks">{Array.from({ length: steps + 1 }, (_, i) => <span key={i}>{tickMoney.format((steps - i) * tick / 100)}</span>)}</div>
          <svg className="forecast-plot" viewBox="0 0 510 100" preserveAspectRatio="none" focusable="false">
            {Array.from({ length: steps + 1 }, (_, i) => <line className="forecast-grid" key={i} x2="510" y1={i * 100 / steps} y2={i * 100 / steps} />)}
            <polygon className={"forecast-band " + scenario} points={band} />
            {scenarios.map(label => <polyline key={label} className={"forecast-line " + label}
              points={points(f.scenarios[label][stream], 1).join(" ")} />)}
            <line className="forecast-marker" x1={x(week)} x2={x(week)} y2="100" />
          </svg>
          <div className="forecast-weeks">{[1, 13, 26, 39, 52].map(i => <span key={i} style={{left: (100 * (i - 1) / (rows.length - 1)) + "%"}}>{i}</span>)}</div>
        </div>
        <p className="axis-title week-axis">Forecast week</p>
        <ul className="forecast-legend">
          <li><span className="reference" />Reference median</li>
          <li><span className="documentation" />Documentation median</li>
          <li><span className="interval" />{labels[scenario]} 5th–95th percentile</li>
        </ul>
        <label className="field week-control">Week <select value={week} onChange={e => selectWeek(Number(e.target.value))}>
          {rows.map((_, index) => <option value={index} key={index}>{index + 1}</option>)}</select></label>
        <output>Week {week + 1} · {labels[scenario]} median {cash(selected[1]!)} ({range([selected[0]!, selected[2]!], cash)}).
          {" "}{labels[otherScenario]} median {cash(other[1]!)} ({range([other[0]!, other[2]!], cash)}).</output>
        <p className="footnote">Weekly percentiles show variation across runs. The Monte Carlo interval above measures precision of the simulated mean.</p>
      </figure>
      <details className="study-details"><summary>Scenario comparison and sensitivity</summary>
        <table className="atlas-table compact-comparison"><thead><tr><th scope="col">Measure</th><th scope="col">Reference</th><th scope="col">Documentation</th></tr></thead>
          <tbody>{measures.map(([title, key, format]) => <tr key={key}><th scope="row">{title}</th>
            <td>{format(f.scenarios.reference[key].mean)}</td><td>{format(f.scenarios.documentation[key].mean)}</td></tr>)}</tbody></table>
        <h3>Cash sensitivity</h3>
        <ul className="sensitivity-list">{f.drivers.map(row => <li key={row.latent}>{words(row.latent)}
          <strong>{row.ST.toFixed(3)} ± {row.ST_conf.toFixed(3)}</strong></li>)}</ul>
        <p className="footnote">Total-order Sobol indices from independent latent inputs.</p>
      </details>
    </div>
  </section>;
}

export function PatientAccess() {
  const [urgency, setUrgency] = useState<"urgent" | "expedited" | "routine">("urgent");
  const queue = data.queueDelay;
  return <div className="analytics-stack">
    <section className="panel enterprise-panel-body analytics-stack">
      <h2>Service and abandonment</h2>
      <p className="footnote">{source}</p>
      <MetricStrip values={[
        { label: "Additional served share", value: "+" + (served.mean * 100).toFixed(2) + " pp" },
        { label: "95% Monte Carlo interval for mean change", value: range(served.mean_ci95, value => (100 * value).toFixed(2)) + " pp" },
      ]} />
      <div className="paired-measures">
        {([["Served share", "served_share"], ["Abandoned share", "abandoned_share"]] as const).map(([label, key]) =>
          <div key={key}><h3>{label}</h3>{scenarios.map(scenario => {
            const item = f.scenarios[scenario][key];
            return <label className={"comparison-measure " + scenario} key={scenario}>{labels[scenario]}
              <meter min={0} max={1} value={item.mean} aria-label={labels[scenario] + " " + label.toLowerCase()} />
              <span>{percent(item.mean)} <small>({range(item.mean_ci95, percent)})</small></span></label>;
          })}</div>)}
      </div>
      <p className="footnote">Bars show simulated mean shares. Parentheses show 95% Monte Carlo intervals for those means.</p>
    </section>
    <section className="panel enterprise-panel-body analytics-stack">
      <h2>Queue delays</h2>
      <p className="footnote">{quantity(queue.replicates, "matched workload")} · Separate work-queue experiment</p>
      <label className="field access-urgency">Clinician urgency<select value={urgency} onChange={e => setUrgency(e.target.value as typeof urgency)}>
        <option value="urgent">Urgent</option><option value="expedited">Expedited</option><option value="routine">Routine</option>
      </select></label>
      <table className="atlas-table compact-comparison"><caption>Mean p95 wait, hours · 95% Monte Carlo interval</caption>
        <thead><tr><th scope="col">Queue policy</th><th scope="col">Hours (95% interval)</th></tr></thead>
        <tbody>{Object.entries(queue.policies).map(([policy, groups]) => <tr key={policy}>
          <th scope="row">{policy === "eligible_fifo" ? "Eligible first-in, first-out" : "Urgency and deadline"}</th>
          <td>{groups[urgency].mean.toFixed(1)} ({range(groups[urgency].ci95, v => v.toFixed(1))})</td>
        </tr>)}</tbody>
      </table>
      <p className="footnote">The urgency and deadline policy missed the preregistered H8 gate. These delays describe synthetic queues.</p>
    </section>
  </div>;
}
