-- Nullable claim metadata required by operational kickoff policy rules.
-- submitted_at uses the existing created_at value; only manager approval and
-- train class require additional stored fields.
ALTER TABLE app_claims ADD COLUMN manager_approval_reference TEXT;
ALTER TABLE app_claims ADD COLUMN train_class TEXT;
