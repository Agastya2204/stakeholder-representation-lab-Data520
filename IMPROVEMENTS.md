# Research platform hardening — November 2026

This version extends the supplied Team 11 project without replacing its professor-provided RAG components.

## Reliability changes

- Validates the **scenario ID** in every model output, not just stakeholder IDs.
- Runs **Pydantic, citation-ID, stakeholder-order and scenario validation inside the auditable retry loop**. Failed validation attempts remain in the `attempts` table with the raw response and explicit error.
- Checks context estimates for **each actual condition prompt**, including multi-agent stakeholder-specific instructions, not only a representative structured prompt.
- Refuses outputs whose **reported** prompt token count plus the reserved output budget exceeds the configured context window. This adds a post-inference safety check, not a mathematical guarantee that the Ollama server never truncated its input.
- Adds Windows PowerShell launch scripts for installing dependencies, downloading Qwen3 8B and starting the server against standard local Ollama port 11434.

## Important scientific caveats

- The current context check is a conservative character-based approximation plus post-inference Ollama statistics. It is **not exact tokenizer-level verification**. For publication-grade assurance, independently verify token counts against the model's actual tokenizer and ensure the backend does not truncate.
- A structurally valid citation can still fail to support its claim. Two blinded human reviewers are essential.
- A valid JSON response is not proof of historical accuracy.
- The five-scenario study requires five approved historic corpora, frozen reference checklists, 45 successful runs and independently scored outputs. None are fabricated or prefilled.
- Live Ollama inference, the full Flask UI and UNC Longleaf operation need testing on a machine with the dependencies and model installed.

## Windows quick start

Install **Python 3.11+** and **Ollama**, then open **PowerShell in this folder**:

```powershell
powershell -ExecutionPolicy Bypass -File .\setup_windows.ps1
powershell -ExecutionPolicy Bypass -File .\start_windows.ps1 tests
powershell -ExecutionPolicy Bypass -File .\start_windows.ps1
```

Open `http://127.0.0.1:3001` in your browser. Keep the terminal open while using the web interface. Use `Ctrl+C` to stop it.

macOS/Linux users should use `bash setup_local.sh` and `bash start_local.sh` instead. UNC Longleaf users should use the existing documented Slurm scripts.
