-- PostgreSQL-only schema for an explicitly managed synthetic benchmark database.
-- This migration is not run by application startup and must not target the
-- protected SQLite dataset.

CREATE TABLE IF NOT EXISTS claims (
    claim_id TEXT PRIMARY KEY,
    employee_id TEXT NOT NULL,
    employee_grade TEXT NOT NULL,
    trip_purpose TEXT,
    travel_start DATE,
    travel_end DATE,
    vendor TEXT,
    bill_date DATE,
    invoice_number TEXT,
    amount NUMERIC(14, 2),
    category TEXT,
    bill_text_path TEXT,
    decision TEXT,
    reason TEXT
);

CREATE TABLE IF NOT EXISTS expense_history (
    history_id BIGINT PRIMARY KEY,
    employee_id TEXT NOT NULL,
    expense_date DATE NOT NULL,
    vendor TEXT,
    invoice_number TEXT,
    amount NUMERIC(14, 2),
    category TEXT
);

-- Preserve the existing SQLite history key uniqueness rule. Claim-batch
-- duplicates remain permitted so the checker can identify and evaluate them.
CREATE UNIQUE INDEX IF NOT EXISTS idx_history_invoice_vendor
    ON expense_history (vendor, invoice_number)
    WHERE invoice_number IS NOT NULL AND invoice_number <> '';

-- Normalization for PostgreSQL queries in the next phase:
-- lower(btrim(value, chr(9) || chr(10) || chr(11) || chr(12) || chr(13) || ' '))
-- This trims the same ASCII whitespace set as the SQLite benchmark and then
-- compares case-insensitively. Keep query expressions identical to these keys.
CREATE INDEX IF NOT EXISTS idx_history_vendor_invoice_norm
    ON expense_history (
        lower(btrim(vendor, chr(9) || chr(10) || chr(11) || chr(12) || chr(13) || ' ')),
        lower(btrim(invoice_number, chr(9) || chr(10) || chr(11) || chr(12) || chr(13) || ' '))
    );

CREATE INDEX IF NOT EXISTS idx_claims_vendor_invoice_norm
    ON claims (
        lower(btrim(vendor, chr(9) || chr(10) || chr(11) || chr(12) || chr(13) || ' ')),
        lower(btrim(invoice_number, chr(9) || chr(10) || chr(11) || chr(12) || chr(13) || ' '))
    ) INCLUDE (claim_id, bill_date);

-- Employee/date prefixes support the existing lookups; normalized category
-- supports B8, and included values can cover its sum/key-exclusion columns.
CREATE INDEX IF NOT EXISTS idx_history_employee_expense_date_category_norm
    ON expense_history (
        employee_id,
        expense_date,
        lower(btrim(category, chr(9) || chr(10) || chr(11) || chr(12) || chr(13) || ' '))
    ) INCLUDE (vendor, invoice_number, amount);

CREATE INDEX IF NOT EXISTS idx_claims_employee_bill_date_category_norm
    ON claims (
        employee_id,
        bill_date,
        lower(btrim(category, chr(9) || chr(10) || chr(11) || chr(12) || chr(13) || ' '))
    ) INCLUDE (claim_id, amount);

-- Employee-wide totals aggregate all history/claim rows. A dedicated index
-- would not avoid scanning those rows, so the query should use sequential scans.
-- The application computes integer paise as ROUND(amount * 100)::BIGINT when
-- exact currency aggregation is required; no derived paise column is stored.
