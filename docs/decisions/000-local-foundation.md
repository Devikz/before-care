# ADR-000 — Local foundation and toolchain

Accepted November 24, 2026.

Use the installed CPython 3.12.16 and uv 0.10.2 for the Python environment. Use Node 24.22.1 and npm 11.19.1 for TypeScript. Keep initial dependencies limited to Pydantic, schema type generation, and local development checks. Use hashed uv and npm locks, install npm packages without lifecycle scripts, and add application dependencies when their first consumer enters the repository.

The alternative of installing the entire anticipated stack would introduce unverified dependencies ahead of their use. npm provides the lockfile and clean install path specified in Appendix A. Local Make targets exercise installed tooling, distinguish unavailable gates, and avoid hosted automation. The artifact scanner verifies a supplied inventory and content hashes and screens known restricted paths and credential signatures. Release verification still requires independent rights, data, and security checks.

The code license is Apache-2.0. Designated project-authored synthetic datasets use CC BY 4.0. The rights register tracks third-party use independently. An internal handoff document is ineligible for a static release artifact and stays subject to the exact publication review.

Local tool and anonymous package registry use incurred $0 external service spend. Verification is recorded in the BC-001 journal.
