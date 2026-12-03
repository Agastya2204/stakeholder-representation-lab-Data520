# Stakeholder Representation Lab — DATA 520

## About the Project

For our DATA 520 project at UNC-Chapel Hill, we wanted to explore how AI could help researchers understand different perspectives in international environmental policy.

Diplomatic agreements often involve several countries with different responsibilities and priorities. Reading through the documents and keeping track of everyone's role can take a lot of time. We wanted to see whether AI could make that process easier, and whether using multiple AI agents actually improved the results.

We built a web-based research tool that lets users work with historical documents, run AI analyses, and compare the results.

## What We Tested

We compared three approaches using the same AI model, Qwen3 8B:

1. **Unstructured single-agent:** One AI model analyzes the documents and produces a response without being asked to organize its analysis by stakeholder.
2. **Structured single-agent:** The same model follows a more specific set of instructions to examine each stakeholder or assigned category.
3. **Multi-agent:** Separate AI calls focus on different stakeholders or categories, and their responses are combined.

The multi-agent approach does not involve agents talking to one another.

We tested these approaches using five historical environmental agreements, including the Montreal Protocol, Basel Convention, CITES, Ramsar Convention, and Antarctic Environmental Protocol.

## How the Platform Works

The application allows researchers to upload documents, organize sources by policy scenario, and run different AI approaches on the same evidence.

The backend is written in Python using Flask. The web interface uses HTML, CSS, and JavaScript. We used Ollama to run Qwen3 8B and SQLite to store experiment information.

We also built an evaluation system to compare AI responses with the source documents. It checks whether generated statements are supported by the evidence and whether important responsibilities were included.

## What We Found

We planned 45 experiment runs and completed 42. A duplicate statement ID caused all three Ramsar multi-agent runs to fail. We compared the three approaches using the four agreements with complete results.

Our preliminary results suggested that the multi-agent approach included a slightly broader range of responsibilities, while the unstructured single-agent approach had a slightly higher factual-support rate. However, the differences were not statistically significant.

## Limitations

Our evaluation relied on AI-assisted scoring rather than independent human reviewers, so the results should be treated as preliminary. We also tested only one AI model and a small number of historical agreements.

The roles we assigned may have affected which responsibilities appeared in the outputs. Some roles represented actual stakeholders, while others focused on policy topics.

This project is a research prototype. It is not intended to replace diplomatic judgment or provide verified policy recommendations without human review.

## Running the Project

Run the commands from the repository folder. On Windows, macOS, or Linux, install Python 3.11 or newer and start Ollama first.

- **Windows** — Run `./setup_windows.ps1` in PowerShell, then `./start_windows.ps1`.
- **macOS or Linux** — Run `bash setup_local.sh`, `ollama pull qwen3:8b`, then `bash start_local.sh`.
- **UNC Longleaf** — From a compute allocation or Open OnDemand Desktop session, run `bash setup_rag.sh` once to install the dependencies and download the models. Then run `bash start.sh`.

Open the address printed by the launcher. On a fresh database, create a researcher account in the web app, then create a scenario and upload your own source documents. To reproduce the reported scores, you also need the original source documents and experiment database, which are outside this repository.


Run the automated tests with `python -m pytest -q -m "not real_ollama"` in the project’s Python environment. Two tests use the original study database and will skip unless you set `DATA520_ORIGINAL_STUDY_DB` to its path.

Thanks to Evan and the DATA 520 team!
