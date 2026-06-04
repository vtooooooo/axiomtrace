# Contributing to AxiomTrace

Thank you for your interest in contributing.

## Getting started

```bash
git clone https://github.com/yourusername/axiomtrace
cd axiomtrace
pip install -e ".[dev]"
pytest tests/
```

## What we need help with

- Additional LLM interceptors (Anthropic, Cohere, Mistral)
- PostgreSQL production deployment guide
- Kubernetes manifests
- Performance benchmarks
- Real-world example workflows

## How to contribute

1. Open an issue first to discuss what you want to change
2. Fork the repository
3. Create a branch: `git checkout -b feature/your-feature-name`
4. Make your changes
5. Add tests — all PRs require tests for new functionality
6. Run the full suite: `pytest tests/`
7. Open a pull request

## Commit message format

Use conventional commits:
feat: add Anthropic SDK interceptor
fix: handle empty payload in ChainBuilder
docs: add threat model section
test: add tamper scenario for record duplication
refactor: simplify canonical_bytes serialization

## Code standards

- Python 3.12+
- Type annotations on all functions
- Docstrings on all public classes and methods
- No line over 100 characters
- Run `ruff check src/` before submitting

## Adding a new interceptor

1. Create `src/axiomtrace/interceptors/your_sdk.py`
2. Follow the pattern in `tool.py` — wrap the function, capture inputs/outputs,
   call `session.record_event()` with `EventType.LLM_CALL`
3. Add `patch_your_sdk()` and `unpatch_your_sdk()` functions
4. Export from `interceptors/__init__.py`
5. Add tests in `tests/unit/`

## Questions

Open a GitHub Discussion — not an issue — for questions.