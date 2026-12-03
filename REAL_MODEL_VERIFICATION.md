# Early Qwen3 8B Test

Before the environmental treaty experiment, we ran a small formatting test to see whether Qwen3 8B could return responses in the structure our program expected.

The recorded local test on November 15, 2026 used Ollama `0.40.16` and `qwen3:8b` (Q4_K_M). The earlier test record reported 25 passing automated tests, including a real-model integration check. We haven't independently rerun that exact environment as part of this documentation update.

For the test, we used a made-up scenario with one stakeholder and one source passage. At first, the model shortened a citation ID, which caused validation to fail. After updating the prompt to include the exact valid IDs, the test completed successfully.

| Condition | Prompt tokens | Completion tokens | Output limit |
| --- | ---: | ---: | ---: |
| Unstructured | 390 | 97 | 512 |
| Structured | 422 | 97 | 512 |
| Multi-agent (one stakeholder) | 414 | 97 | 512 |

This was a basic formatting check, not a test of treaty knowledge. The later environmental experiment used actual historical source materials and is described in [V2_README.md](V2_README.md).
