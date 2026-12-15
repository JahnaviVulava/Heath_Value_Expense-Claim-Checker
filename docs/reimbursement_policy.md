# Track A Reimbursement Policy

**Synthetic benchmark policy — version 1.0**  
**Status:** Dataset labeling standard only. This is not an official employer policy.  
**Currency:** Indian rupees (₹), as used for this synthetic dataset.

## Page 1 of 2 — Eligibility and claim evidence

### 1. Purpose and scope

This policy provides one consistent standard for assigning reproducible labels to the 100 synthetic Track A expense claims. It defines what information a claim must contain, how the supplied bills are checked, the reimbursement limits used in this benchmark, and how a final label is selected. It is intended for dataset evaluation and classroom demonstration. It does not authorize or deny real employee reimbursement.

The policy applies to each claim in `data/claims/claims.json`, its referenced text receipt in `data/bills/`, and relevant same-day meal history in `data/expense_claims.db`. The source records remain unchanged. Each label is a decision under this policy and the evidence present in those records; no missing fact is inferred.

### 2. Eligible expenses and submitted information

An employee may submit ordinary business travel expenses in the supported categories **meal, hotel, cab, flight, train,** and **other**. A claim must identify the employee, business purpose, vendor, invoice number, expense date, category, positive total amount, travel start and end dates, and a readable itemized bill. Employee grade is retained as source data but does not change any benchmark limit.

The travel start and end values must be valid dates, and the start cannot follow the end. Where travel dates are supplied, the bill date must fall within that travel period. A missing business purpose, invoice number, date, category, amount, travel date, or attachment leaves the claim incomplete and is labeled **NEEDS_INFO**, unless a separate rejection rule applies.

### 3. Receipt checks

The benchmark receipts are UTF-8 text files with labeled values such as `VENDOR`, `DATE`, `INVOICE`, and `AMOUNT`; ordinary receipts need not print the employee-entered expense category. Vendor, invoice, and date are compared when present, and a printed category is also compared when present. Vendor, invoice, date, and category comparisons ignore letter case and surrounding whitespace. The receipt must provide vendor, invoice number, expense date, and a payable total amount; amounts must match within ₹0.01. A labeled `AMOUNT` or an explicit payable-total label such as `TOTAL` or `GRAND TOTAL` may supply the total. Subtotal and tax are not added to infer a missing payable total. A missing or unreadable attachment, a missing required receipt value, or an unexplained difference is not repaired by copying the other value; it is recorded as an issue and normally produces **NEEDS_INFO**.

The benchmark supports these supplied text receipts only. It does not use OCR, infer a vendor from its name, infer a category from a vendor, or convert currencies. Vendor names and categories were sampled independently in the synthetic generator, so a vendor/category pairing by itself is not evidence of an invalid claim.

<div style="page-break-after: always;"></div>

## Page 2 of 2 — Limits, duplicate handling, and decisions

### 4. Synthetic reimbursement limits

The numeric limits below are copied from the starter project's practice policy. They are explicitly **synthetic benchmark assumptions**, not approved company limits.

| Category / check | Benchmark rule | Policy reference |
|---|---|---|
| Meal | Combined meal expenditure for one employee on one calendar day must not exceed ₹1,200. | B8 |
| Hotel | A single claim must not exceed ₹5,000. | B7 |
| Cab | A single claim must not exceed ₹1,500. The source data has no reliable trip grouping for a trip-level total. | B7 |
| Flight, train, other | No numeric cap is supplied; no cap is invented for this benchmark. | — |

Daily meal expenditure combines qualifying meal records in the historical database with all meal claims in this 100-claim batch for the same employee and date. If the combined amount is greater than ₹1,200, **every meal claim in that employee/date batch is REJECTED** under B8. Each such label explains the combined total and its claim/history components. This batch-level rule avoids assigning an arbitrary order where submission timestamps are unavailable. An amount exactly equal to the cap complies.

### 5. Duplicate invoices

An invoice is considered a duplicate when the same nonblank invoice number is associated with the same vendor, ignoring case and surrounding whitespace, in the claim batch or in historical expense records. A blank invoice number is incomplete under B1; it is not treated as a duplicate. For an invoice repeated within the claim batch, the bill with the earliest valid bill date is the original; each later dated occurrence is a duplicate and is **REJECTED** under B6. If dates tie, claim ID ascending is the deterministic tie-break. A match in historical expense records makes the submitted claim a duplicate. This is an exact vendor-and-invoice check; similar amounts or vendors alone do not establish duplication.

For the observed pair, both claims and both attachments state **Metro Cabs / INV-00001**. CLM-0001's attached bill states 2026-03-07 and ₹677.15; CLM-0042's attached bill states 2026-03-27 and ₹1,016.00. The dates establish CLM-0001 as the earlier original and CLM-0042 as the later duplicate for benchmark labeling. Their differing amounts/categories do not override the matching vendor/invoice evidence.

### 6. Decision rules and precedence

Each label contains a decision, issue code, policy reference, and plain-language explanation.

- **B1 — Required claim information:** required field is absent.
- **B0 — No benchmark violation:** all specified checks pass; this reference applies to APPROVE labels.
- **B2 — Positive amount:** amount is nonnumeric or not greater than zero.
- **B3 — Receipt required:** bill is missing, unreadable, or missing a required receipt value.
- **B4 — Claim agrees with receipt:** a claim value differs from its receipt value.
- **B5 — Valid dates:** dates are invalid, travel dates are reversed, or bill date is outside the stated travel period.
- **B6 — One reimbursement per invoice:** matching vendor/invoice already appears as a prior claim or history expense.
- **B7 — Category amount ceiling:** hotel or cab claim exceeds its synthetic per-claim cap.
- **B8 — Daily meal ceiling:** combined same-day meal amount is over ₹1,200.

Apply the following outcome precedence: any B6, B7, or B8 violation yields **REJECT**; otherwise any incomplete or inconsistent claim (B1–B5) yields **NEEDS_INFO**; otherwise label **APPROVE**. When several rules apply, include every applicable rule and issue in the explanation. An approved label means only that no violation was found under this limited benchmark; it is not a certification of business necessity or legal/tax compliance.

### 7. Dataset use and limitations

These policy-derived labels are synthetic benchmark ground truth, not official decisions. The source generator deliberately includes missing invoice/purpose and duplicate-invoice cases. No other hidden intent is presumed. The fixed development/test split keeps matching duplicate claims together; sealed test labels must not be used for development or rule changes. Any later policy revision requires a new version and regenerated labels/split documentation, without editing the original source records.
