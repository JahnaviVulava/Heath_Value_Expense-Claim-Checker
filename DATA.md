# Dataset documentation

## Application data handling

The frontend sends the claim fields and user-reviewed `bill_text` to `POST /claims/check`; receipt images are processed in the browser and are not uploaded. The API evaluates claims read-only and does not persist submissions. Successful results and a minimal subset of claim details are kept in browser-local history for dashboard counts and history display. The optional profile picture is kept in browser IndexedDB. These records are local to that browser and are not synchronized. The app does not use dataset labels or split manifests during normal claim checking.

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

From the project directory (the directory containing `app`), run:

```powershell
..\.venv\Scripts\python.exe scripts\prepare_dataset_labels.py
..\.venv\Scripts\python.exe scripts\validate_dataset_artifacts.py
```

The preparation script reads the JSON, referenced bill text, and SQLite using read-only mode. It writes only the new split and label artifacts. It does not regenerate source data or modify the source database. Its fixed policy and seed make the output reproducible. The generated test-label CSV should be treated as sealed after creation; validation checks coverage by test claim ID without opening individual sealed labels.

## Known synthetic data conditions

The source generator deliberately introduced three missing invoice numbers (CLM-0007, CLM-0029, CLM-0061), two missing business purposes (CLM-0013, CLM-0077), and a duplicate vendor/invoice pair. The duplicate pair is verified from both claims and receipts: both show Metro Cabs / INV-00001; CLM-0001's bill is dated 2026-03-07 for ₹677.15 and CLM-0042's is dated 2026-03-27 for ₹1,016.00. The earlier bill is treated as original, the later bill as duplicate. Vendor/category pairings are not constrained by this synthetic data design and do not independently indicate an error.

## Optional PostgreSQL benchmark runtime

SQLite remains the default application backend. PostgreSQL is supported as an explicitly configured optional backend for the disposable database named `expense_task5b_benchmark`. Follow the setup and cleanup commands in [README.md](README.md); they use Compose project `expense-task5b`, a temporary Compose override, and a localhost-only port. The base Compose service uses database name `expenses`, so do not start it for this benchmark without the documented override.

The verified PostgreSQL 16 migration created `public.claims` and `public.expense_history` and seven indexes including the two primary-key indexes. The approved loader loaded 100 claims and 50,000 history rows. Aggregate checks found 100 unique claim IDs, 50,000 unique history IDs, two null trip purposes, no null amounts, and two-decimal scale for all stored amounts. The loaded database remained separate from the protected SQLite database; labels and split manifests were not used.

Live integration checks exercised the actual PostgreSQL service and API path, the public original/later duplicate pair, and a generated test-only schema for historical matching, blank keys, invalid dates, same-day meal claims and history, current-claim and matching-invoice exclusions, and exact paise aggregation. Public employee and employee/category totals accounted for 50,100 transactions and matched the exact PostgreSQL `NUMERIC` totals. Equivalent synthetic edge cases were compared with an in-memory SQLite fixture; the protected SQLite database was not used for comparison.

The PostgreSQL-focused suite, including live integration, passed 65 tests. The complete suite with PostgreSQL environment variables unset passed 148 tests with two opt-in integration tests skipped; each run reported one existing Starlette deprecation warning.

One PostgreSQL benchmark run reported these before/after median times:

| Query | Before | After | Change | Index selected after |
| --- | ---: | ---: | ---: | --- |
| Historical duplicate | 0.9108 ms | 0.8712 ms | -4.3% | `idx_history_vendor_invoice_norm` |
| Claim-batch duplicate | 2.0616 ms | 1.4104 ms | -31.6% | None |
| Combined daily meals | 9.0045 ms | 1.0876 ms | -87.9% | `idx_history_employee_expense_date_category_norm` for history only |
| Employee totals | 21.8499 ms | 18.3927 ms | -15.8% | None |
| Employee/category totals | 26.3259 ms | 26.1040 ms | -0.8% | None |

The benchmark used five warm-ups and nine samples of ten executions. PostgreSQL selected sequential scans for the claim-batch lookup and employee aggregations, so their lower medians do not demonstrate an index improvement. All measurements are from one local, machine-dependent run. The before/after and live-test schemas were removed after verification; public PostgreSQL source counts and indexes remained unchanged.
