# Before Care demo guide

Open the [public replay](http://127.0.0.1:4173/). It opens to the Authorization Specialist queue. The **Demo workspace** selector changes roles instantly and keeps the current synthetic case state in the browser. **Reset demo** restores the starting state. The exact release and gallery include offline instructions.

## Public replay

| Workspace | What to try |
| --- | --- |
| Authorization Specialist | Filter by workflow stage, search cases or change the sort order. Open [BC-1024](http://127.0.0.1:4173/#/case/BC-1024). Review **Qualifying diagnostic records** and its ambiguous 70–80% quotation. Select **Continue replay**, attach the synthetic diary and inspect the 88% source. |
| Clinician | In the same case, switch to Clinician. Use **Confirmations** to find pending and completed reviews. Open the qualifying record, inspect the full context, check the attestation and select **Confirm source meaning**. Return to Specialist and prepare the draft. |
| Authorization Reviewer | Inspect the draft version and hash. Approve the exact draft or return it for revision. **Decisions** lists recorded outcomes. Switch to Specialist to submit the approved request to the simulated payer and inspect the receipt and validity. |
| Billing and Finance | Open [BC-1036](http://127.0.0.1:4173/#/case/BC-1036) as Billing and Finance. Check reconciliation. A billed-unit mismatch blocks submission. Change billed units to one, then recheck and submit. Use the calculator to compare a reference with a changed scenario. |
| Hospital Management | Review demand, access, finance and research at aggregate level. Use **Financial insights** for payer cash, patient collections and sensitivity. Use **Patient access** for served and abandoned shares and synthetic queue delays. |
| Administrator | Inspect the example directory and permissions. Reassign the synthetic case, check the audit event and use **Reset demo** to reverse the replay. |

Cases BC-1052 and BC-1054 show payer pend, revision and administrative denial. BC-1031 stays in manual review. From the specialist workspace, open **Insights** for attributed CMS counts, cash and access forecasts and measured research. **Methods** has an architecture diagram and expandable study details. The earlier recording shows a preserved predecessor.

## Authenticated workbench

Open the [workbench](http://127.0.0.1:4310/local). Use the generated credentials in the private file `.local/workbench-enterprise-v1/sign-in.json`. Sign out between roles. Initialize once with `make local-init`, build with `make build-local` and launch with `make local-workbench`. For a separate workspace, use a fresh `LOCAL_WORKSPACE` directory. The [permission matrix](permissions.md) lists allowed operations and field limits.

1. Sign in as `specialist`. Open Synthetic lumbar case 01, resolve coverage, select **Find evidence** and inspect the proposed facts. Close the drawer with its button or Escape.
2. Sign in as `clinician` and open the assigned case. Open each eligible source, read the proposed finding in context, attest to meaning and applicability, and finish evidence review. Route unresolved material through manual review.
3. Sign in as `specialist` to draft. As `reviewer`, open the request from **Review queue**, review its version and payload hash, and approve the exact draft. **Decisions** lists the recorded approval. As `specialist`, submit to the simulated payer, schedule and record the performed right-sided service.
4. Sign in as `finance` and open the assigned claim. Reconcile left against performed right to see the stop, then use right, reconcile, submit and post the payment. Reopen the claim to see the stored payer and patient responsibilities. Use the case estimate for expected collections. Return to `specialist` for the authorized base FHIR R4 downloads.
5. Sign in as `management` for aggregate Operations, Patient access and Financial insights. Sign in as `administrator` for Users, Permissions, Policies and Audit logs. The administrator can register an inactive identity. A local operator can provision its password privately using `PYTHONPATH=src uv run --locked python -m before_care.api.local provision-user --directory .local/workbench-enterprise-v1 --login <login>`.

Authenticated cases 02, 03 and 04 show an information pend and revision, denial and reconsideration, and timeout with receipt recovery. Case 05 demonstrates urgent manual routing.
