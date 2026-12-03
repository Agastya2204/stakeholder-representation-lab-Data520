# Project audit

## Existing components

- `rag.py`: local/Azure model clients, sentence-transformer embeddings, Chroma retrieval, and a prompt-injection-resistant question-answering prompt.
- `ingest.py`: incremental PDF/TXT extraction, overlapping chunks, content fingerprints, and crash-tolerant Chroma upserts.
- `server.py`, `cli.py`, and `public/index.html`: a minimal Flask/CLI question-answering interface.
- `setup_rag.sh`, `start.sh`, and `common.sh`: Longleaf-aware Python environment, Apptainer/Ollama lifecycle, Slurm safeguards, resource-sensitive model creation, and clean shutdown.

## Reusable functionality

The exploratory RAG endpoint and CLI remain available. PDF/text extraction concepts and the Longleaf startup lifecycle are retained. The new primary experiment does **not** use top-k retrieval; it constructs one frozen, complete corpus shared by every condition.

## Missing research requirements

The starter had no scenarios, provenance-rich documents/passages, freezing/versioning, reference checklists, experimental conditions, fairness checks, structured validation, durable attempt logs, blinded review, adjudication, statistics, exports, authentication, or automated tests.

## Compatibility problems

- The default model was `llama3.2:3b`, not the required `qwen3:8b`.
- The OpenAI-compatible endpoint does not expose all Ollama metadata and thinking controls, so experimental calls use Ollama's native API.
- Chroma chunk IDs are filename/index based and are unsuitable as frozen scholarly citations.
- The supplied archive was not a Git checkout. A local repository is initialized during implementation; no remote is configured or pushed.

## Decisions and justifications

- Flask plus SQLite and server-rendered/static JavaScript minimize Longleaf dependencies while supporting the complete workflow.
- Scientific artifacts use immutable snapshots, SHA-256 hashes, database transactions, and raw-attempt preservation.
- Qwen is configured through the native Ollama API with explicit sampling, context, seed, output limit, and non-thinking mode.
- Multi-agent calls are sequential by default to fit CPU nodes. Independence is enforced by constructing every request from frozen inputs only.
- Lightweight role accounts support blinded review. UNC SSO and institutional authorization remain deployment integrations.

