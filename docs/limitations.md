# Limitations and unverified requirements

- No pre-existing sealed labels or split manifests were accessed, and no source records or protected database were modified. Newly generated synthetic test labels were read only in the explicit final-evaluation step after predictions were frozen. An earlier broad test invocation did read one historical invoice key from the protected SQLite database through a read-only query and opened one supplied bill text file; neither value was printed or retained. Those tests now use disposable synthetic fixtures.
- The legacy synthetic generator still targets canonical `data/` paths and can overwrite those files; use the new isolated generator instead.
- A fresh benchmark database was loaded with the new synthetic dataset and query plans were captured. This verifies this synthetic dataset and local PostgreSQL runtime only, not production-scale or production-ready behavior.
- The optional embedding model and Ollama service were not installed or tested. RAG behavior that requires those services remains unverified.
- No authenticated browser E2E was executed in this completion. Frontend unit tests/build can pass without proving a browser session, OCR worker network access, or live backend integration.
- `GET /health` is a liveness response, not a readiness/database check. `/version` reports the configured model name, not a running model health/version.
- There is no budget ledger, payment ledger, finance review workflow, verified manager-approval system, or database-backed dashboard analytics.
- B9–B11 are synthetic operational additions. Grade/train-class allowances and 30-day window are stated benchmark assumptions; confirm them before any real reimbursement use. Existing B0–B8 benchmark labels remain defined by the separate benchmark policy.
- The generated test labels are scenario-derived and accessible; their 100% score is not independent holdout evidence. A separately authored blinded test set is needed for generalization claims.
- CI is not configured.
