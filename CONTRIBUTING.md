# Contributing

Thanks for helping improve the AI Print-Ready Design Plugin. Bug reports, documentation improvements, tests, and focused code changes are welcome.

## Before opening an issue

- Search existing issues for the same problem.
- Include the Python version, operating system, steps to reproduce, and a short expected-versus-actual description.
- Never include API tokens, customer artwork, personal data, or other secrets. For security vulnerabilities, follow [SECURITY.md](SECURITY.md) and report them privately.

## Development setup

Python 3.11 or newer is required. From the repository root, create and activate a virtual environment, then install dependencies.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

On macOS or Linux, activate the environment with `source .venv/bin/activate`.

## Run checks

Run the security and MCP verification suite before submitting changes.

```powershell
python scripts/test_security_and_mcp.py
```

For changes to PDF generation, templates, or design skills, also run the relevant verification scripts such as `python test_generate.py`, `python scripts/test_business_card.py`, or `python scripts/test_next_level.py`.

Generated files are written under `output/` and are ignored by Git. Do not commit generated exports, uploaded customer files, credentials, or locally installed dependencies.

## Pull requests

- Keep each pull request focused and describe the user-facing impact.
- Add or update tests when behavior changes.
- Update documentation when setup, API behavior, or supported workflows change.
- Confirm that the checks above pass and note any checks you could not run.
- Make sure you have the rights to contribute any assets or fonts included in the change, and document their license where appropriate.
