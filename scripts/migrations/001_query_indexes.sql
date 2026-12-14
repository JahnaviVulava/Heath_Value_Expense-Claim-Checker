-- Optional SQLite indexes for an explicitly managed copy.
-- Do not apply to the protected, read-only benchmark database.
-- These expressions match the normalized predicates in app/service.py.
CREATE INDEX IF NOT EXISTS idx_history_vendor_invoice_norm
    ON expense_history(lower(trim(vendor, char(9) || char(10) || char(11) || char(12) || char(13) || ' ')),
                       lower(trim(invoice_number, char(9) || char(10) || char(11) || char(12) || char(13) || ' ')));
CREATE INDEX IF NOT EXISTS idx_claims_vendor_invoice_norm
    ON claims(lower(trim(vendor, char(9) || char(10) || char(11) || char(12) || char(13) || ' ')),
              lower(trim(invoice_number, char(9) || char(10) || char(11) || char(12) || char(13) || ' ')));
CREATE INDEX IF NOT EXISTS idx_history_employee_date_category_norm
    ON expense_history(employee_id, expense_date,
                       lower(trim(category, char(9) || char(10) || char(11) || char(12) || char(13) || ' ')));
CREATE INDEX IF NOT EXISTS idx_claims_employee_date_category_norm
    ON claims(employee_id, bill_date,
              lower(trim(category, char(9) || char(10) || char(11) || char(12) || char(13) || ' ')));
