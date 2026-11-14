# Nexus Training Coding Result

Training coding result repository

Created with the Nexus repository builder.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e '.[dev]'
pytest
uvicorn app.main:app --reload
```

## Development notes

- Keep secrets in environment variables, never in Git.
- Add one small end-to-end feature at a time and run the tests after each change.
- Replace starter sample data with production data and persistence when the first workflow is proven.

## Template highlights

- typed API models
- health endpoint
- pytest coverage

Recommended Nexus checks: `python_compile`, `pytest`.
