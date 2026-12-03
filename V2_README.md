# Environmental Policy Experiment (V2)

This file explains the updated experiment that we used for our DATA 520 research. For a general introduction to the project, start with [README.md](README.md).

## What we compared

We used Qwen3 8B in three configurations:

1. **Unstructured single-agent:** one model call analyzes the evidence and responds without additional stakeholder-by-stakeholder instructions.
2. **Structured single-agent:** one call follows a clearer sequence for examining the assigned roles.
3. **Multi-agent:** separate calls examine assigned roles, and we combine the outputs. The agents do not talk to each other.

We used historical environmental agreements and checked whether each approach represented the documented responsibilities in the source material. Some assigned roles were actual stakeholders, while others were categories of policy work. That choice may have affected what the model emphasized.

## How we checked the responses

Each condition used the same frozen source evidence for a scenario. The program checked response formatting and citation IDs and saved failed attempts. A separate AI-assisted evaluator then looked at factual support and whether key responsibilities from a reference checklist were included.

We treated statements about documented treaty responsibilities differently from hypothetical actions. The checklist wasn't provided to the model while it generated answers.

This process helps us compare outputs, but **AI evaluation is not the same as independent human verification**. We still need people to check whether the cited passages really support each claim.

## Study results and limits

We planned five agreements × three configurations × three repetitions, for 45 runs. We completed 42. All three missing runs were for the Ramsar multi-agent condition after a statement-ID problem, so the balanced comparison used the four agreements with complete results.

The multi-agent method showed slightly higher checklist coverage, while the unstructured single-agent method showed slightly higher factual support. The differences were not statistically significant. Our results shouldn't be read as proof that one method is better in general.

## Running V2 on Longleaf

Use an approved compute node or Open OnDemand Desktop session; model inference should not run on a login node. In the project folder, the normal application launcher is:

```bash
bash start.sh
```

The application uses Ollama and Qwen3 8B. The repository includes Slurm scripts such as `v2_generate.slurm`, `v2_evaluate.slurm`, and `data520_pilot80.slurm` for experiment jobs. Check the scripts' paths, resource requests, and database settings for your allocation before running them. **Don't run experiment jobs against the original study database without a backup.**

You can check parts of the code with:

```bash
python -m pytest -q tests/test_v2.py
python -m compileall -q research server.py research_cli.py
```

These checks don't test the historical correctness of AI responses. The original documents, experiment database, and downloaded model files are not included in the GitHub repository.

## Next steps

The main priorities are independent human review of the statements and citations, confirming source provenance, addressing the missing Ramsar runs, and testing whether the platform is useful for analysts working with real documents.
