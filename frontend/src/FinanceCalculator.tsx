import { useState } from "react";
import { allocate, baseline, estimate, money, plans, scenario } from "./domain/finance";

export function FinanceCalculator() {
  const [planIndex, selectPlan] = useState(0);
  const [amount, setAmount] = useState("1000");
  const [selected, setSelected] = useState("reference");
  const benefit = plans[planIndex] ?? plans[0]!;
  const cents = Math.round(Number(amount) * 100);
  const valid = amount !== "" && Number.isSafeInteger(cents) && cents >= 0 && cents <= 20_000_000;
  const result = valid ? estimate(
    selected === "scenario" ? scenario : baseline, benefit, benefit.annual_deductible_cents,
    benefit.annual_out_of_pocket_cap_cents, cents,
  ) : undefined;
  const allocation = valid ? allocate(
    cents, benefit, benefit.annual_deductible_cents, benefit.annual_out_of_pocket_cap_cents,
  ) : undefined;
  const comparison = valid ? estimate(
    selected === "scenario" ? baseline : scenario, benefit,
    benefit.annual_deductible_cents, benefit.annual_out_of_pocket_cap_cents, cents,
  ) : undefined;
  const pair = result && comparison ? (selected === "scenario" ? [comparison, result] : [result, comparison]) : undefined;
  const cashScale = pair ? Math.max(1, ...pair.map(item => item.payer + item.patient)) : 1;
  return <section className="panel calculator" aria-labelledby="calculator-title">
          <div className="panel-heading"><div><h2 id="calculator-title">Scenario estimate</h2>
            <p>Fictional benefit and authorization paths</p></div></div>
          <div className="calculator-body calculator-grid">
            <div className="calculator-inputs">
            <label className="field">Benefit variant<select value={planIndex}
              onChange={(event) => selectPlan(Number(event.target.value))}>
              {plans.map((entry, index) => <option key={entry.plan_id} value={index}>{entry.label}</option>)}
            </select></label>
            <label className="field">Allowed amount ($)<input type="number" min="0" max="200000" step="0.01"
              value={amount} onChange={(event) => setAmount(event.target.value)}
              aria-invalid={!valid} aria-describedby={!valid ? "amount-error" : undefined} /></label>
            {!valid && <p id="amount-error" className="alert" role="alert">Enter an amount between $0 and $200,000.</p>}
            <label className="field">Authorization paths<select value={selected}
              onChange={(event) => setSelected(event.target.value)}>
              <option value="reference">Reference</option><option value="scenario">Documentation scenario</option>
            </select></label>
            <p className="footnote">Starting deductible {money(benefit.annual_deductible_cents)} · Out-of-pocket cap {money(benefit.annual_out_of_pocket_cap_cents)}</p>
            <button className="button secondary" type="button" onClick={() => {
              selectPlan(0); setAmount("1000"); setSelected("reference");
            }}>Reset calculator</button>
            </div>
            <div className="calculator-results">
              <h3>{selected === "scenario" ? "Documentation scenario" : "Reference"} outputs</h3>
              {result && allocation && <dl className="estimate" aria-live="polite">
                <div><dt>Patient responsibility if adjudicated</dt><dd>{money(allocation.patient)}</dd></div>
                <div><dt>Expected payer cash</dt><dd>{money(result.payer)}</dd></div>
                <div><dt>Expected patient collections</dt><dd>{money(result.patient)}</dd></div>
                <div><dt>Modeled contribution, present value</dt><dd>{money(result.contribution)}</dd></div>
                <div><dt>Served share</dt><dd>{(result.served * 100).toFixed(1)}%</dd></div>
              </dl>}
              {pair && <div className="paired-measures calculator-comparison">
                  <div><h4>Expected combined cash</h4>{pair.map((item, i) => <label key={i}
                    className={"comparison-measure " + (i === 0 ? "reference" : "documentation")}>
                    {i === 0 ? "Reference" : "Documentation"}<meter min={0} max={cashScale} value={item.payer + item.patient} />
                    <span>{money(item.payer + item.patient)}</span></label>)}</div>
                  <div><h4>Served share</h4>{pair.map((item, i) => <label key={i}
                    className={"comparison-measure " + (i === 0 ? "reference" : "documentation")}>
                    {i === 0 ? "Reference" : "Documentation"}<meter min={0} max={1} value={item.served} />
                    <span>{(item.served * 100).toFixed(1)}%</span></label>)}</div>
                </div>}
            </div>
          </div>
        </section>;
}
