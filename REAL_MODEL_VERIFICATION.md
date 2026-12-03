# Real-model verification

Verified locally on 2026-11-15 (America/New_York).

- Ollama: `0.40.16`
- Model: `qwen3:8b` (`8.2B`, `Q4_K_M`)
- Digest: `500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41`
- Thinking mode: disabled and confirmed by the integration probe
- Automated suite: 25 passed, including the real-Ollama test

An isolated synthetic pilot ran all three conditions with one stakeholder and one frozen passage. The first prompt version produced structurally invalid shortened citations (`DOC:P001`), which the validator correctly retained as incomplete attempts. The prompt was versioned and revised to enumerate exact valid passage IDs. A new pilot scenario then completed all three conditions successfully with citation `CHECK02_DOC_CHECK:P001`.

Recorded successful-call usage:

| Condition | Prompt tokens | Completion tokens | Limit |
|---|---:|---:|---:|
| Unstructured | 390 | 97 | 512 |
| Structured | 422 | 97 | 512 |
| Multi-agent (one stakeholder) | 414 | 97 | 512 |

This synthetic formatting pilot does not establish historical accuracy or prove that 512 tokens will be sufficient for multi-stakeholder historical scenarios. A representative historical pilot is still required before freezing final study settings. Longleaf/Slurm deployment remains separately unverified on the actual cluster.
