# Dataset documentation

## Application data handling

The legacy development/test path sends claim fields and reviewed `bill_text` to `POST /claims/check`; receipt images are processed in the browser and are not uploaded. Authenticated employee submissions use `POST /claims` and persist claim, receipt text/metadata, and the original deterministic decision in the separate operational database. The UI also keeps a minimal membership-scoped browser history summary; it does not contain bill text or authentication tokens and does not sync between browsers. The app does not use dataset labels or split manifests during normal claim checking.

## Source dataset (preserved)

This repository contains a synthetic dataset created before the current preparation work: 100 claim objects in `data/claims/claims.json`, 100 UTF-8 bill text files in `data/bills/`, 50,000 history records in `data/history/history_50000.csv`, and a SQLite database with 100 `claims` rows and 50,000 `expense_history` rows. Bills use `VENDOR`, `DATE`, `INVOICE`, `AMOUNT`, and `CATEGORY` labels. The history CSV fields are `history_id`, `employee_id`, `expense_date`, `vendor`, `invoice_number`, `amount`, and `category`.

No original claim, bill, history CSV, or SQLite record was edited or regenerated. The SHA-256 hashes recorded before and after preparation match for all three structured source files. The dataset audit is in `docs/dataset_audit.md` and the current preparation checks are in `docs/dataset_validation.md`.

## Benchmark policy and labels

`docs/reimbursement_policy.md` is the complete synthetic reimbursement benchmark policy. The policy uses the supplied practice limits (₹1,200 combined meals per employee/date, ₹5,000 per hotel claim, and ₹1,500 per cab claim). These are not official company rules. The policy defines evidence checks, date checks, duplicate handling, decision precedence, and rule references B0–B8.

The policy-derived ground truth covers all 100 claims. It is split into two separate CSVs:

- `data/labels/development_labels.csv`: 70 labeled development claims, including explanations, issue codes, and policy references.
- `data/labels/sealed_test_labels.csv`: 30 labeled test claims in the same format. Do not use these labels to revise the policy, develop rules, or tune a checker. Keep this file closed until final evaluation.

`data/splits/claim_splits.csv` maps every claim ID to its split and contains no decisions. The split uses fixed seed `20261214`, Python's seeded pseudorandom permutation of duplicate-linked groups, and a fixed 30-claim holdout size. Groups that would overrun the exact target are left wholly in development; this keeps related duplicate claims together while preserving exactly 70 development and 30 test records. Assignment is made without labels.

## Recreate and validate preparation artifacts

The existing generator currently writes directly to the canonical `data/` paths and will overwrite claims, bills, and history. Do not run it when preserving the supplied dataset. A non-destructive versioned-output mode is a remaining reproducibility task.

From the project directory (the directory containing `app`), the prior artifact preparation command is:

```powershell
..\.venv\Scripts\python.exe scripts\prepare_dataset_labels.py
..\.venv\Scripts\python.exe scripts\validate_dataset_artifacts.py
```

The preparation script reads the JSON, referenced bill text, and SQLite using read-only mode. It writes split and label artifacts, including a sealed test label file, and can overwrite those outputs; do not rerun it without explicit dataset-owner authorization. Its code should be reviewed and its generated artifacts independently validated before any use. Keep sealed labels out of tuning and routine evaluation.

## Known synthetic data conditions

The source generator deliberately introduced three missing invoice numbers (CLM-0007, CLM-0029, CLM-0061), two missing business purposes (CLM-0013, CLM-0077), and a duplicate vendor/invoice pair. The duplicate pair is verified from both claims and receipts: both show Metro Cabs / INV-00001; CLM-0001's bill is dated 2026-03-07 for ₹677.15 and CLM-0042's is dated 2026-03-27 for ₹1,016.00. The earlier bill is treated as original, the later bill as duplicate. Vendor/category pairings are not constrained by this synthetic data design and do not independently indicate an error.

## Separate synthetic hackathon dataset

The next-task dataset is independent of the preserved source files and is generated only under the ignored path `data/synthetic_hackathon/` by `scripts/generate_synthetic_hackathon.py`. Its fixed seeds are claims `20261215`, history `20261216`, and split `20261217`. It creates 100 claim records with generated text receipts, exactly 50,000 history rows, a group-aware 70/30 manifest, separate development and sealed-test label files, and no source-data copies. Scenario-derived overall label counts are 32 APPROVE, 49 NEEDS_INFO, and 19 REJECT.

Coverage includes meals, hotels, cabs, and trains; missing required fields; absent receipts; unclear totals; amount mismatches; invalid travel ranges; duplicate invoices; hotel/cab ceilings; same-day meal-cap pairs; weekend approval, stale submission, and train-class cases. Duplicate invoice peers and same-employee/date meal groups are assigned together. Labels are scenario-derived from this generated synthetic case design and expected policy outcomes. They are not human-adjudicated, statistically independent ground truth, or a blind holdout. Test labels are available in the workspace and are never read by development evaluation or prediction generation; only explicit final evaluation reads them after predictions are written.

Claim records include claim and employee IDs, employee grade, category, amount, vendor, invoice number, bill date, travel dates, business purpose, relative receipt-text path, manager approval reference, train class, fixed synthetic submission date, and a generation scenario marker. Generated history CSV fields are `history_id`, `employee_id`, `expense_date`, `vendor`, `invoice_number`, `amount`, and `category`. Currency is generated to two decimals; the loader parses it as `Decimal` for PostgreSQL `NUMERIC`. Dates in the benchmark rows are valid ISO dates; invalid-date coverage uses reversed travel ranges because PostgreSQL `DATE` columns cannot contain malformed date strings. Synthetic vendors, employee distribution, and scenario counts are intentionally not representative of real organizations.

Recreate the local-only data with:

```powershell
python -m scripts.generate_synthetic_hackathon
```

Files are ignored by Git because the repository ignores `data/`. Do not point the generator at any other directory or run the legacy `scripts/generate_data.py`, which writes to canonical paths.

## Optional PostgreSQL benchmark runtime

SQLite remains the default application backend. The current separate synthetic-hackathon run used a fresh Compose project and the exact disposable PostgreSQL database `expense_task5b_benchmark`, then applied the PostgreSQL benchmark schema and loaded only the new generated claims/history files. SQL counts confirmed 100 claims and 50,000 history rows; distinct-key counts matched. Test labels were not loaded into PostgreSQL.

The final report includes actual app-service predictions for 70 development and 30 frozen-test claims. Accuracy was 100% on each split, but the labels are scenario-derived from the policy definition and available to the development team; this is policy-consistency evidence only, not blind or independent performance evidence. The frozen-test labels were read only after the predictions file was written and the development workflow was frozen.

Actual raw before/after `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` plans and timing samples are in [`docs/query_plans/postgres_synthetic_20261215T045259Z_96821a3c.json`](docs/query_plans/postgres_synthetic_20261215T045259Z_96821a3c.json). Results use identical before/after copies of the generated tables and are machine-dependent. Index selection and observed median changes are summarized in README; scans that remained sequential are not described as index gains.
