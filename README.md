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

We planned 45 experiment runs and completed 42. The remaining three runs, all from the Ramsar multi-agent condition, were affected by a technical issue.

Our preliminary results suggested that the multi-agent approach included a slightly broader range of responsibilities, while the unstructured single-agent approach had a slightly higher factual-support rate. However, the differences were not statistically significant.

The biggest takeaway from our project is that using more AI agents does not automatically make an analysis more accurate. Checking the evidence and reviewing the results is just as important as choosing the AI setup.

## Limitations

Our evaluation relied on AI-assisted scoring rather than independent human reviewers, so the results should be treated as preliminary. We also tested only one AI model and a small number of historical agreements.

The roles we assigned may have affected which responsibilities appeared in the outputs. Some roles represented actual stakeholders, while others focused on policy topics.

This project is a research prototype. It is not intended to replace diplomatic judgment or provide verified policy recommendations without human review.

## Running the Project

The repository includes the Python application, frontend, research scripts, and tests.

To run it, you'll need Python, Ollama, the Qwen3 8B model, and the appropriate project dependencies. The original research datasets and model files are not included in this repository.


For more details about the experiment setup, see `V2_README.md`.

## Project Status

This repository contains our DATA 520 research application and experimental code. 
The overall goal is to develop a tool that helps researchers organize evidence and understand different perspectives more efficiently, while keeping people responsible for checking the results.

Thank You Evan and data 520 team!
