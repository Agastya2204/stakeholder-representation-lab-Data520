# Reproducibility protocol

1. Record the Git commit, Ollama version, Qwen model tag/digest, host allocation, and environment export.
2. Validate original document dates, provenance, and passage extraction. Freeze the scenario and corpus hash.
3. Approve and freeze the reference checklist separately; it must never appear in an inference prompt.
4. Run preflight and retain its configuration record. Use seeds 101, 202, and 303 without changing settings between conditions.
5. Preserve every attempt, including failures. Do not count incomplete simulations as outputs or repair scientific responses silently.
6. Use two independent blinded reviewers. Reveal neither condition metadata nor the other review until both are complete. Preserve original ratings after adjudication.
7. Treat the five scenarios—not 45 outputs—as independent comparison units. Report uncertainty and small-sample limitations.
8. Export and checksum the final bundle; archive the frozen source corpus under the project's authorized data-governance process.

Exact reproduction across different hardware or Ollama releases is not guaranteed even with fixed seeds. The model digest, runtime, prompt, corpus hash, parameters, and raw responses are therefore part of the scientific record.
