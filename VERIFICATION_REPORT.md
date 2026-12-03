# Testing and Verification Notes

We want to be clear about the difference between checking that the program runs and checking that its answers are correct.

## Software testing

During development, Python compilation and shell-script syntax checks passed, and four tests in `tests/test_hardening.py` passed in a separate test environment. These are earlier development checks, **not** a claim that every test in this GitHub version has been rerun.

A separate Qwen3 8B formatting test is described in [REAL_MODEL_VERIFICATION.md](REAL_MODEL_VERIFICATION.md). That test checked whether the model followed the required response format; it did not measure historical accuracy.

## Our environmental policy experiment

We planned 45 model runs across five agreements. We completed 42, with three missing Ramsar multi-agent runs after a duplicate statement-ID error. Because of that gap, our comparisons across all three approaches use four complete scenarios.

The reported accuracy and coverage results were produced using AI-assisted evaluation. We did not have two independent human reviewers verify every statement, so the results are preliminary. A matching citation ID also doesn't guarantee that the passage supports the claim.

## What still needs checking

Someone setting up a new copy of the project should install the dependencies, run the automated tests, and test the frontend with Ollama and Qwen3 8B on the intended computer or Longleaf allocation. Reproducing our original scores also requires the saved research data and documents, which are not included in this repository.

Before using the outputs for real policy research, researchers should independently check factual claims against the original treaty documents.
