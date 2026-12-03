# Verification report — updated project

## Independently executed in this environment

- Python bytecode compilation passed for research package, tests and application entry points.
- Bash syntax checks passed for the local and cluster shell scripts.
- New regression suite `tests/test_hardening.py`: **4 passed**.
- Source inspected and research-validation fixes implemented.

## Unable to execute here

- Full original pytest suite: Flask/Werkzeug and krippendorff are not installed.
- Package installation: package repository DNS/network unavailable.
- Running web dashboard: Flask missing.
- Real Qwen3 8B inference: Ollama and model are not available in the container.
- Longleaf deployment: no access to UNC compute environment.

## Do not infer from these checks

- No actual historical-factual accuracy or source-support rate has been measured.
- No five-scenario, 45-output study has been run.
- The software has not been independently verified end to end on Windows, macOS or Longleaf.

## Exact next steps

Run setup and tests using the updated Windows PowerShell or macOS/Linux scripts, then test with a pilot scenario with at least three stakeholders, manually verified historical documents, and a frozen human-reviewed checklist.
