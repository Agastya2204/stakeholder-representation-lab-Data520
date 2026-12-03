# How to Reproduce the Study

We want other researchers to be able to tell what we ran, which documents we used, and how the results were scored. The code is in this repository, but the original experiment database and document collection are not included.

## Before running experiments

1. Record the Git commit, Python and Ollama versions, Qwen3 8B model version, and computing environment.
2. Check the source documents, including their dates and whether they reflect the treaty provisions being studied.
3. Set up the same scenarios and role assignments. Freeze the sources and reference checklists before generating responses.
4. Keep the prompts, model settings, and three repetition seeds (`101`, `202`, `303`) consistent across the approaches.
5. Save every attempt, including responses that fail validation, instead of rewriting or silently replacing them.

## Checking the results

Our reported scores were AI-assisted. For stronger evidence, the next study should have independent reviewers check individual claims and citations without seeing which AI approach produced them. Any disagreements should be recorded and resolved separately.

When comparing approaches, treat each agreement as a scenario rather than counting all repeated runs as fully independent cases. Report missing runs and uncertainty instead of treating them as zero accuracy.

A model can produce somewhat different responses on different hardware or software versions, even when the same seed is used. Save the original prompts, settings, source files, responses, and evaluations whenever possible.
