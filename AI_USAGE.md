# AI tool use

## Tools used

OpenAI Codex assisted with repository inspection, implementation, tests, and documentation in this development session. No external generative API was configured or used by the application during these code changes. The application's optional Ollama explanation path was not run in this environment.

## Actual assistant mistakes observed during this work

1. The first shell inspection used the workspace parent rather than the nested Git checkout, so Git reported “not a repository.” The checkout path was identified with a read-only directory listing and subsequent commands used the correct repository root.
2. The first test command assumed a repository-local `.venv`, but the available virtual environment was in the workspace parent. The command was corrected to use that environment.
3. The first focused backend test collection was attempted before the runtime dependencies were available. After collection reported missing modules, a repository-local ignored `.venv` was created and the pinned base requirements plus NumPy were installed there; no tracked dependency file changed. The test suite was then rerun successfully, while optional Ollama/model behavior remains unverified.

The project team should review this record and add any other AI tools or actual mistakes from work not performed in this session. Do not add hypothetical mistakes or claim that these notes cover earlier development.
