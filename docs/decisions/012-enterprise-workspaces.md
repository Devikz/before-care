# ADR 012 — Enterprise workspaces and explicit case permissions

Accepted for the BC-029 revision on November 25, 2026. The six employee roles are exclusive per account. The local API and database transaction checks enforce the role and current case assignment. The user identity on a prepared draft is immutable. A role change revokes existing sessions and clears case assignments before a new assignment is granted. System actors remain internal.

The authorization reviewer is distinct from the clinician who confirms source meaning. Reviewers receive the draft and confirmed supporting evidence for assigned requests. Billing receives purpose-built claims fields for assigned cases. The authorization and adjudication FHIR export stays with the assigned authorization work queue. Management sees aggregate operations. Administration can manage identities, signed policy status, settings and assignments while clinical and billing records remain separately guarded.

Bootstrap generates credentials locally. Browser account creation allocates an inactive identity. The local workspace operator provisions a secret privately at the terminal. Admin role changes exclude the acting account and other administrator accounts. Admin APIs cannot disclose account secrets or grant administrator privileges. Administrative mutations and session revocation commit together.

The public replay shares design components and uses six simulated workspaces over the same browser state. Demo actions operate only on synthetic replay records in that browser. All static assets are treated as public data. The authenticated workbench remains bound to loopback. Scientific claims use retained aggregate artifacts. The sealed evidence and prior candidate are preserved.

## Final usability refinement

The user approved the design system and requested targeted role-page and analytics changes. Reviewer history uses recorded decisions and clinician views use the existing scoped evidence projection. Management separates aggregate operations, cash and access. The administrator capability matrix displays the canonical grants and their case and field limits. Public role actions remain browser simulation. The refinement preserves existing backend enforcement, formulas, scientific results and release gates.

Verification used the existing scoped API and real synthetic workflow history. The exact refined candidate reproduces offline. The user approved the design system. BC-029 and publication remain pending.
