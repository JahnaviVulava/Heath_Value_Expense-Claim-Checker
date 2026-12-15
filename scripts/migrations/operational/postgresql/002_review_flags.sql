ALTER TABLE app_claims
    ADD COLUMN review_flags_json TEXT NOT NULL DEFAULT '[]';
