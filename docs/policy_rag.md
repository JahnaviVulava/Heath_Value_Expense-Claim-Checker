# Company policy RAG and optional local explanations

The deterministic policy engine remains the sole source of `APPROVE`, `REJECT`, and `NEEDS_INFO`: benchmark evaluation uses B0–B8, and authenticated operational submissions add B9–B11. The optional AI feature runs only after a saved operational decision is read. It cannot change the decision and its generated text is advisory.

## Local dependencies and models

The core application remains usable without these optional dependencies. From the repository root, install them explicitly:

```powershell
python -m pip install -r requirements-ai.txt
```

The embedding loader uses `sentence-transformers/all-MiniLM-L6-v2` on CPU, with model weights required in the local model cache. The application does not download weights automatically. To fetch the configured model as an explicit operator action:

```powershell
python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"
```

Install and start Ollama separately, then explicitly fetch the default local model:

```powershell
ollama pull qwen2.5:1.5b
```

Ollama model names, endpoint, and timeout are configurable with `OLLAMA_MODEL`, `OLLAMA_BASE_URL`, and `OLLAMA_TIMEOUT_SECONDS`. The default Qwen2.5 1.5B artifact is listed at about 986 MB; actual runtime memory and speed depend on the machine and quantization. No hardware capacity was verified for this repository environment. The Qwen2.5 catalog lists 1.5B among its model variants and documents structured-output support in the family; check the current model license before redistributing weights. [Ollama model catalog](https://ollama.com/library/qwen2.5)

## Operational schema and document management

`app_policy_documents` and `app_policy_chunks` are part of operational migration `006_policy_rag`. The migration is not run automatically. Follow the existing separate operational database setup in README, then explicitly apply migrations with `python -m scripts.migrate_operational` and the exact target confirmation for PostgreSQL. Never point `APP_DATABASE_URL` at the benchmark `DATABASE_URL`.

Policy management is an operator CLI, not a public HTTP upload API. It requires an existing company and explicit database confirmation. Keep source policies in an access-controlled operator directory; they are copied as extracted text and embeddings to that company's operational records. `source_name` identifies a versioned policy file: the same company/name/content/model is a no-op; changed content or embedding model replaces its old chunks transactionally. `delete` scopes by both company and document ID.

```powershell
$policyFile = "C:\secure-operator-files\company-policy.pdf"
$operationalTarget = (Resolve-Path -LiteralPath $env:APP_DATABASE_PATH).Path
python scripts/manage_policy_documents.py ingest --company-id acme --file $policyFile --confirm-target $operationalTarget
python scripts/manage_policy_documents.py list --company-id acme --confirm-target $operationalTarget
```

For PostgreSQL, pass its exact connected database name to `--confirm-target`. PDF, TXT, and DOCX are supported. Scanned PDFs without selectable text are rejected; OCR must be performed and reviewed before ingestion. Chunk metadata includes document name, heading where available, page number where available, and source type. Chunking uses clause/heading boundaries and overlap. Embedding vectors and source text are stored in the operational schema. Exact cosine ranking scans only the authenticated company's chunks; this is intentionally simple for small policy collections and does not use a cross-tenant global FAISS index.

## Retrieval and API behavior

The authorized `GET /claims/{claim_id}/ai-explanation` requires the existing claim-read authorization. Employee reads are restricted to their own claims; Finance and Admin reads are limited to their company. The company ID is taken from the authenticated server-side principal. Each retrieval SQL query filters both chunk and document rows by that company ID.

The endpoint reads the saved decision, findings, and receipt text, retrieves up to five relevant company policy chunks, and asks local Ollama for a Pydantic-validated JSON explanation. Citations are chunk IDs from retrieval, not model-invented document paths. Model output cannot supply or change a decision. Unknown chunk citations or B0–B11 references fall back to the deterministic explanation. Disabled AI, missing relevant sections, embedding errors, Ollama errors, and malformed responses are reported with explicit status values. The endpoint is separate from `POST /claims`; no AI error can roll back or duplicate a submitted claim. AI explanations are generated on request and are not persisted.

Configure via process environment (the application does not load `.env` automatically):

```powershell
$env:AI_EXPLANATIONS_ENABLED = "true"
$env:RAG_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
$env:OLLAMA_BASE_URL = "http://127.0.0.1:11434"
$env:OLLAMA_MODEL = "qwen2.5:1.5b"
$env:OLLAMA_TIMEOUT_SECONDS = "45"
```

AI is disabled by default. The Ollama URL must be a trusted local service endpoint; do not expose it publicly or place credentials in its URL. Never put receipt content, claim details, or proprietary policies in an untrusted remote model endpoint.

## Evaluation and limitations

Run `python scripts/evaluate_rag.py` after installing the embedding model to calculate Recall@5, Precision@5, and cross-company retrieval leakage on a small synthetic policy corpus. `--include-llm` additionally calls the configured local Ollama with synthetic claim/receipt text and reports JSON-generation and citation/rule-reference checks. It never reads benchmark claims, labels, splits, or databases. Semantic unsupported-statement rate requires a blinded human review; schema validation alone is not a factuality metric. This synthetic evaluation is not a claim-decision accuracy score.

The initial vector ranking is exact CPU cosine search and is appropriate only for a small policy corpus; a larger corpus needs a measured vector index. PDF extraction does not OCR scanned pages. Local model latency, memory use, explanation quality, Windows/PostgreSQL runtime behavior, and live Ollama compatibility remain machine-dependent and must be verified on the deployment hardware. Retrieval query filtering is covered by isolated SQLite tests; no live PostgreSQL migration or model connection is performed by unit tests.
