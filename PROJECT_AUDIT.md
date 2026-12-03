# How We Built the Project

Our DATA 520 project started with a document-search application (RAG) that we adapted for our environmental policy research question. The original search features are still in the code, but the main study compares three ways to ask Qwen3 8B to describe stakeholder responsibilities.

## Main parts of the application

- `public/index.html` is the web interface, and `server.py` handles requests from it.
- `research/experiment.py` and `research/prompts.py` run the unstructured single-agent, structured single-agent, and multi-agent conditions.
- `research/managers.py` and `research/db.py` organize scenarios, documents, and saved results using SQLite.
- `research/ai_evaluation.py` compares generated statements with source passages and reference checklists.
- `rag.py` and `ingest.py` support the older document-search feature.
- The `.slurm` scripts are used to submit jobs on UNC Longleaf.

We chose Flask and SQLite to keep the application manageable and used Ollama to run Qwen3 8B. The multi-agent approach makes separate calls for assigned roles and combines their responses. The agents do **not** communicate with one another.

## What we learned while building it

It wasn't enough to check whether a model returned the right format or a valid citation ID. A statement could still misrepresent a treaty obligation or leave out an important condition. We added validation and saved failed attempts so we could see where a run went wrong instead of silently ignoring errors.

The study's reported scores were AI-assisted and have not been independently checked by human reviewers. The repository also excludes the original research database and source documents. See [README.md](README.md) for the overview and [V2_README.md](V2_README.md) for experiment details.
