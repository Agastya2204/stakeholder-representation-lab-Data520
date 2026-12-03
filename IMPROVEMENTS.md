# Changes We Made to the Platform

## Keeping the experiments organized

- The application checks that generated responses use the correct scenario and stakeholder IDs.
- Responses that fail validation are saved as failed attempts rather than counted as completed experiments.
- Each experimental condition uses the same frozen source passages, while its instructions differ.
- We record prompts, model settings, and citations to make it easier to review individual runs.
- We added startup scripts for local computers and Slurm job scripts for UNC Longleaf.

## What these changes don't solve

Getting valid JSON or an existing citation ID doesn't mean a statement is historically correct. Our code also estimates whether a prompt fits the model's available context, but that check isn't a substitute for verifying the exact token count.

See the [experiment results](V2_README.md#study-results-and-limits) for the run counts and scoring limitations.

## Running the application

Install Python and Ollama, then use the instructions in [README.md](README.md). The repository includes `setup_local.sh`, `start_local.sh`, `setup_windows.ps1`, and `start_windows.ps1`. UNC Longleaf users should run the application on an approved compute node, not a login node.

The code does not include the original datasets, experiment database, or downloaded model files. Those have to be set up separately before reproducing the full study.
