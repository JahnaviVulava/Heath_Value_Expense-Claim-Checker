# Query-plan evidence

PostgreSQL `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` output from the synthetic-hackathon run is stored in [postgres_synthetic_20261215T045259Z_96821a3c.json](postgres_synthetic_20261215T045259Z_96821a3c.json). It was captured against newly generated claims/history in `expense_task5b_benchmark`; pre-existing benchmark data and protected SQLite were not used.

To create reviewable PostgreSQL evidence in an isolated disposable benchmark database:

1. Generate/load an authorized synthetic history dataset with a fixed seed and verify its count.
2. Use the exact SQL predicates in `app/postgres_queries.py` and `scripts/db_performance_postgres.py`.
3. Capture `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` before and after the optional indexes, using equivalent copies and read-only SELECTs.
4. Save the query, index definition, raw plan, machine settings, dataset seed/count, and interpretation in this directory.
5. Report slower or unchanged measurements as observed; do not claim guaranteed gains.

The comparison used 100 synthetic claims and 50,000 synthetic history rows, identical before/after data copies, five warm-ups, and nine samples of ten executions per query. The JSON contains raw plans, timing, buffers, SQL, row estimates, scans, indexes, database version, and platform. Results are one machine-dependent run; only indexes shown in an actual index scan are reported as used.
