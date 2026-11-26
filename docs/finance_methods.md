# Fictional benefits, cash and access

The finance command estimates synthetic scenarios with versioned inputs. The claim allocator models two fictional hospital outpatient plan variants and eligible in-network lines. It uses exact integer cents, deductible-first allocation, either a fixed copay or basis-point coinsurance, and the remaining eligible out-of-pocket capacity. Coinsurance rounds half up at the line boundary. Only the deductible amount allocated to patient responsibility reduces the deductible balance.

Estimates read a snapshot without posting. The SQLite ledger is keyed by member, plan and benefit year from the service date. It posts only eligible final adjudications, with separate receipt identity and optimistic row version; a retry returns the original receipt. Ineligible events record no modeled patient obligation or accumulator movement. Reversal and late posting replay the remaining eligible lines in adjudication time and event ID order. Each affected allocation's before and after values are retained in the new receipt. The event and balance update commit together. Annual opening terms remain immutable within each simulated account. Benefits that change their allocation formula within a year require a separate modeled policy.

Each authorization path supplies conditional service, paid-claim and collection fractions, allowed amount, service cost, delays and labor. Expected payer and patient cash require both service and payment. Patient collections apply a separate conditional fraction. The default unrecovered path has no service. Labor is incurred at expected minutes even on unrecovered paths. Delivery cost is incurred conditional on performance, including on paths with unpaid claims. The present value of first cash receipts and delivery costs uses the path delay and annual discount rate.

The result keeps payer cash, patient cash, modeled delivery costs, revenue less administrative labor, modeled contribution, and served share distinct. Dollar totals are rounded half up when reported. Scenario contrasts subtract unrounded expected values first and then round. A difference between individually rounded displays can be one cent larger or smaller. The assumption hash identifies the validated, canonically serialized input.

## Reproduction

Run `make finance-example` from the repository root for the reference calculation. To compare the documentation scenario with the reference, run:

```sh
PYTHONPATH=src uv run --locked python -m before_care.cli finance \
  --plan BC-DEMO-MA-A \
  --assumptions assumptions/facet-documentation-scenario-v1.json \
  --baseline assumptions/facet-reference-v1.json
```

The reference returns expected payer cash of $715.67 and patient cash of $75.78, plus 86.8% served share. The synthetic alternative adds $9.22 in present value of receipts less modeled labor and 1.5 percentage points to served share. That comparison uses invented paths. No observed change in access, savings or payment has been measured. Contract adjustments, actual liability, and cash disbursement are outside this calculator.
