# Evaluation

## Existing benchmark workflow

`scripts/prepare_dataset_labels.py` is a label/split preparation tool and writes artifacts; do not rerun it over existing artifacts without explicit data-owner approval. `scripts/evaluate.py` selects the development split by claim ID and calls the actual service for predictions. It reports accuracy, per-class metrics, macro/weighted summaries, confusion matrix, and error analysis. The evaluator is not a sealed-test evaluation.

The new synthetic-hackathon evaluator uses only `data/synthetic_hackathon/`. It calls the actual `app.service.evaluate_claim` PostgreSQL-backed query path and the application's `apply_operational_rules` B9–B11 function. Development mode reads only development labels. `--freeze-test-predictions` selects test claim inputs from the newly generated synthetic manifest and writes predictions without opening the test-label file. `--evaluate-frozen-test` is a distinct final action that reads test labels only after the prediction file exists.

This run produced development accuracy 70/70 (100%, no errors) and final-test accuracy 30/30 (100%, no errors). The fixed class order is APPROVE, NEEDS_INFO, REJECT. The test confusion matrix was `[[11,0,0],[0,13,0],[0,0,6]]`. A majority-class baseline selected NEEDS_INFO using development labels and scored 13/30 (43.33%) on test. Per-rule performance and human error categories were not calculated.

Labels are scenario-derived from generated synthetic cases and expected policy outcomes, not independently adjudicated. The test file is available in the workspace and scenario metadata can reveal likely outcomes. The 100% score is policy-consistency evidence, not a blind-holdout or generalization claim. No tuning was performed using final-test metrics. Existing canonical labels and split files were not used by this synthetic evaluation.

## RAG synthetic evaluation

`scripts/evaluate_rag.py` uses its own in-memory synthetic policy corpus and measures Recall@5, Precision@5, and cross-company retrieval leakage. `--include-llm` calls configured Ollama using synthetic prompts. No semantic correctness claim can be made from schema validation alone; unsupported-statement rate requires blinded human review.

## Baselines and sealed holdout

Do not tune policy, prompts, embeddings, or model choice against final-test results. This local synthetic test is accessible, not cryptographically sealed, and should not be presented as an independent holdout.
