import Decimal from "decimal.js";

import baselineFile from "../../../assumptions/facet-reference-v1.json";
import benefitFile from "../../../policy/benefit-variants.json";
import scenarioFile from "../../../assumptions/facet-documentation-scenario-v1.json";
import type { BenefitCatalog, BenefitVariant, FinanceAssumptionSet } from "./contracts.generated";

const D = Decimal.clone({ precision: 50, rounding: Decimal.ROUND_HALF_UP });
export const baseline = baselineFile as FinanceAssumptionSet;
export const scenario = scenarioFile as FinanceAssumptionSet;
export const plans = (benefitFile as BenefitCatalog).variants;
export const money = (cents: number) =>
  new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(cents / 100);

export function allocate(
  allowed: number, benefit: BenefitVariant, deductible: number, capacity: number,
): { patient: number; payer: number; deductibleCredit: number } {
  for (const value of [allowed, deductible, capacity]) {
    if (!Number.isSafeInteger(value) || value < 0) throw new Error("Enter valid amounts in cents.");
  }
  const raw = benefit.deductible_applies ? Math.min(allowed, deductible) : 0;
  const remainder = allowed - raw;
  const share = benefit.cost_share;
  const shareRaw = share.kind === "copay"
    ? Math.min(share.amount_cents, remainder)
    : share.kind === "coinsurance"
      ? Number((BigInt(share.rate_basis_points) * BigInt(remainder) + 5000n) / 10000n)
      : 0;
  const deductibleCredit = Math.min(raw, capacity);
  const patient = deductibleCredit + Math.min(shareRaw, capacity - deductibleCredit, allowed - deductibleCredit);
  return { patient, payer: allowed - patient, deductibleCredit };
}

export function estimate(
  input: FinanceAssumptionSet, benefit: BenefitVariant, deductible: number, capacity: number,
  allowedOverride?: number,
) {
  const paths = [input.first_pass, input.pend_recovered, input.denial_recovered, input.unrecovered];
  const factor = new D(input.annual_discount_rate_bps).div(10000).plus(1);
  const df = (days: number) => factor.pow(new D(-days).div(365));
  const round = (value: Decimal) => value.toDecimalPlaces(0).toNumber();
  let payer = new D(0), patient = new D(0), payerPv = new D(0), patientPv = new D(0);
  let labor = new D(0), deliveryPv = new D(0), served = new D(0);
  for (const path of paths) {
    const probability = new D(path.probability_bps).div(10000);
    const service = probability.mul(path.service_completion_bps).div(10000);
    const paid = service.mul(path.paid_claim_bps).div(10000);
    const shares = allocate(allowedOverride ?? path.allowed_cents, benefit, deductible, capacity);
    const payerCash = paid.mul(shares.payer);
    const patientCash = paid.mul(shares.patient).mul(path.patient_collection_bps).div(10000);
    const payerDay = path.service_delay_days + path.payer_delay_days;
    payer = payer.plus(payerCash);
    patient = patient.plus(patientCash);
    payerPv = payerPv.plus(payerCash.mul(df(payerDay)));
    patientPv = patientPv.plus(patientCash.mul(df(payerDay + path.patient_delay_days)));
    labor = labor.plus(probability.mul(path.labor_minutes).mul(input.loaded_labor_cents_per_hour).div(60));
    deliveryPv = deliveryPv.plus(service.mul(path.variable_service_cost_cents).mul(df(path.service_delay_days)));
    served = served.plus(service);
  }
  const receiptsLessLabor = payerPv.plus(patientPv).minus(labor);
  return {
    payer: round(payer), patient: round(patient), payerPv: round(payerPv), patientPv: round(patientPv),
    labor: round(labor), contribution: round(receiptsLessLabor.minus(deliveryPv)),
    receiptsLessLabor: round(receiptsLessLabor), served: served.toNumber(),
  };
}
