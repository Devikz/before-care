import data from "./data/enterprise-research.json";

const studies = [
  {
    title: "Denial risk",
    result: "+0.205 average precision",
    detail: "Logistic regression improved on the checklist under strong interactions with extraction errors. The gain was +0.010 under weak interactions in that arm.",
    method: "32 simulation cells varied event rates, predictor interactions, extraction errors and distribution shifts. The low-interaction gate was missed in the error-free arm.",
  },
  {
    title: "Cash and access",
    result: "+$13.10 in receipts per episode",
    detail: "The documentation scenario also served 1.49 percentage points more cases in the primary synthetic forecast.",
    method: "2,000 matched simulations of 240 episodes used exact-cent adjudication. The 95% intervals were $12.71 to $13.49 and 1.45 to 1.53 points. Independent-latent Sobol indices and a correlated scenario tested sensitivity.",
  },
  {
    title: "FHIR profile validation",
    result: "405 base R4 bundles passed",
    detail: "Eight PAS research bundles retained 12 profile errors. Four standalone US Core Patient fixtures passed.",
    method: "The pinned PAS 2.0.1 research run recorded service-code and reference failures. PAS transport, executable DTR and Inferno testing remain outside the approved R18 release scope.",
  },
  {
    title: "Evidence retrieval",
    result: "23 of 23 spans in both arms",
    detail: "Fixed retrieval and the local evidence planner recovered the same gold spans. The workbench uses fixed retrieval.",
    method: "Across 24 open synthetic cases, each arm supported 11 of 23 exact facts. Median wall time was 0.92 ms fixed and 6.77 s with planning. The planner could only read scoped evidence.",
  },
  {
    title: "Work queue",
    result: "+0.50 points in missed deadlines",
    detail: "The urgency, deadline and gap policy missed 13.57% of modeled deadlines. Eligible first-in, first-out missed 13.07%.",
    method: "200 matched staffed workloads preserved clinical urgency. Service, abandonment, denial and manual escalation were competing outcomes. Routine 95th-percentile wait rose by 0.36 hours.",
  },
  {
    title: "Drift and disparity",
    result: "14.2% versus 85.8% detection",
    detail: "A planted five-point disparity was detected more often with 1,590 observations per group than with 200.",
    method: "32 cells ran 2,000 replications each with clustering and Holm control. Recalibration with 200 labels missed the preregistered restoration range. The evidence challenge cases were correlated.",
  },
  {
    title: "Policy transfer",
    result: "0.112 transfer macro-F1",
    detail: "The frozen facet extractor marked one conflicting ESI case as met. The experimental adapter stays outside the workbench.",
    method: "30 transfer cases were opened once. On a separate 18-case comparison, ESI rules gained 0.251 macro-F1 (95% interval 0.128 to 0.355). A single implementer authored and separately reviewed the labels.",
  },
] as const;

export function ResearchOverview({ openMethods }: { openMethods: React.ReactNode }) {
  return <section className="panel research-panel" aria-labelledby="research-heading">
    <div className="panel-heading">
      <div><h2 id="research-heading">Research findings</h2>
        <p>Synthetic studies and local interoperability checks</p></div>
      {openMethods}
    </div>
    <div className="research-content">
      <ModelResults />
      <figure className="research-figure">
        <figcaption>Detecting a planted 5-point disparity</figcaption>
        <p>Percentage of simulations detecting the gap with drift also present</p>
        {[
          { observations: "200 per group", detection: 14.2 },
          { observations: "1,590 per group", detection: 85.8 },
        ].map(({ observations, detection }) => <div className="research-bar" key={observations}>
          <label htmlFor={`power-${detection}`}>{observations}</label>
          <meter id={`power-${detection}`} min={0} max={100} value={detection} aria-valuetext={`${detection}%`} />
          <strong>{detection}%</strong>
        </div>)}
      </figure>
      <EvidenceResults />
      <ul className="study-grid">
        {studies.filter((study) => study.title !== "Drift and disparity").map((study) => <li key={study.title}>
          <h3>{study.title}</h3>
          <strong>{study.result}</strong>
          <p>{study.detail}</p>
        </li>)}
      </ul>
    </div>
  </section>;
}

export function ResearchMethods() {
  return <section className="panel research-panel" aria-labelledby="study-designs">
    <div className="panel-heading"><div><h2 id="study-designs">Study designs and limits</h2>
      <p>Measures, comparisons and evaluation cohorts</p></div></div>
    <div className="research-content research-methods">
      {studies.map((study) => <details key={study.title}>
        <summary>{study.title}</summary>
        <p>{study.method}</p>
      </details>)}
    </div>
  </section>;
}

const fixed = (value: number) => value.toFixed(3);
function ModelResults() {
  return <section className="model-results" aria-label="Traditional machine learning results">
    <h3>Traditional ML · average precision and calibration</h3>
    <p className="footnote">Observed-error arm · Equal-weight summaries across {data.mlCells} synthetic design cells.
      Intervals reflect Monte Carlo uncertainty. Calibration slope of 1 is the reference.</p>
    <div className="model-comparison">
      {data.methods.map(method => <div className="model-row" key={method.name}>
        <strong>{method.name}</strong><meter min={0} max={1} value={method.ap} aria-label={method.name + " average precision"} />
        <span>{fixed(method.ap)} <small>({method.interval.map(fixed).join("–")})</small></span>
      </div>)}
    </div>
    <table className="atlas-table compact-comparison model-calibration"><caption>Calibration slope by evaluation regime</caption><thead><tr><th scope="col">Method</th><th scope="col">Shift AP</th><th scope="col">In regime</th><th scope="col">Shifted</th><th scope="col">Recalibrated</th></tr></thead>
      <tbody>{data.methods.map(method => <tr key={method.name}><th scope="row">{method.name}</th><td>{fixed(method.shiftAveragePrecision)}</td>
        {method.slope.map((value, index) => <td key={index}>{value === null ? "—" : fixed(value)}</td>)}</tr>)}</tbody></table>
    <p className="footnote">Calibration slope is undefined for a constant prevalence score. Results describe simulated operating regimes.</p>
  </section>;
}

function EvidenceResults() {
  const { extraction, retrieval } = data;
  const spans = Object.values(extraction.ranks).reduce((a,b) => a+b, 0);
  return <details className="study-details">
    <summary>Evidence extraction and retrieval</summary>
    <p>Held-out requirement status · {extraction.cases} cases · Macro-F1 {fixed(extraction.rules)} for contextual rules
      and {fixed(extraction.phi)} for contextual Phi plus rules.</p>
    <div className="model-comparison">{[
      ["Contextual rules", extraction.rules], ["Contextual Phi plus rules", extraction.phi],
    ].map(([name, score]) => <div className="model-row" key={name}>
      <strong>{name}</strong><meter min={0} max={1} value={Number(score)} aria-label={name + " macro-F1"} />
      <span>{fixed(Number(score))}</span></div>)}</div>
    <p className="footnote">Paired difference {fixed(extraction.delta)} (95% interval {extraction.interval.map(fixed).join(" to ")}).
      BM25 located {spans}/{spans} gold spans by rank two. Retrieval measures span availability. Macro-F1 measures final status interpretation.</p>
    <h3>Validation replay · {retrieval.cases} cases</h3>
    <table className="atlas-table compact-comparison"><thead><tr>
      <th scope="col">Method</th><th scope="col">Spans / exact facts</th><th scope="col">P50 / P95</th>
    </tr></thead><tbody>{Object.entries(retrieval.arms).map(([name, arm]) => <tr key={name}>
      <th scope="row">{name === "fixed" ? "Fixed retrieval" : "Bounded agent"}</th>
      <td>{arm.retrieved}/{retrieval.gold} · {arm.exact_matches}/{retrieval.gold}</td>
      <td>{name === "fixed" ? [arm.p50_ms,arm.p95_ms].map(v => v.toFixed(2) + " ms").join(" / ")
        : [arm.p50_ms,arm.p95_ms].map(v => (v/1000).toFixed(2) + " s").join(" / ")}</td>
    </tr>)}</tbody></table>
  </details>;
}
