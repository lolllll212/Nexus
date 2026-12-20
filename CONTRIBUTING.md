# Contributing to NEXUS

Thank you for your interest in contributing to NEXUS! This document provides guidelines for contributing code, documentation, tests, and ideas.

## Table of Contents

- [Code of Conduct](#code-of-conduct)
- [Getting Started](#getting-started)
- [Development Workflow](#development-workflow)
- [Coding Standards](#coding-standards)
- [Testing](#testing)
- [Pull Request Process](#pull-request-process)
- [Architecture Guidelines](#architecture-guidelines)
- [Security](#security)

## Code of Conduct

This project follows the [Contributor Covenant Code of Conduct](CODE_OF_CONDUCT.md). By participating, you are expected to uphold this code.

## Getting Started

### Prerequisites

- Python 3.11+
- Node.js 22+ (for frontend)
- Git

### Quick Setup

```bash
# Clone and enter directory
git clone https://github.com/lolllll212/Nexus.git
cd Nexus

# Python environment
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e ".[dev]"

# Frontend dependencies
cd web && npm ci && cd ..

# Copy environment template
cp .env.example .env
```

### Preflight Check

```bash
# Verify environment is ready
python scripts/preflight.py

# Machine-readable (exits 1 on failure)
python scripts/preflight.py --json
```

## Development Workflow

### Branch Strategy

- `main` - stable, release-ready code
- `feature/<topic>` - new features
- `fix/<topic>` - bug fixes
- `docs/<topic>` - documentation updates
- `chore/<topic>` - maintenance tasks

### Before You Start

1. Check existing [issues](https://github.com/lolllll212/Nexus/issues) and [discussions](https://github.com/lolllll212/Nexus/discussions)
2. For significant changes, open an issue first to discuss the approach
3. Fork the repository and create your branch from `main`

### Making Changes

```bash
# Create feature branch
git checkout -b feature/your-topic

# Make your changes
# ...

# Run quality checks locally
ruff check src/ tests/
black --check src/ tests/
mypy src/nexus/domain/ src/nexus/application/ --ignore-missing-imports
pytest tests/ -q --tb=short

# Commit with conventional message
git commit -m "feat: add new tool for X

Agent: opencode
"

# Push and open PR
git push origin feature/your-topic
```

## Coding Standards

### Python

- **Style**: Black (line length 88) + Ruff
- **Types**: Full type hints required; mypy strict on domain/application
- **Imports**: Absolute imports only; domain layer has zero dependencies
- **Architecture**: Hexagonal (ports & adapters) - domain never imports infrastructure

```python
# ✅ Good: domain imports only domain
from nexus.domain.entities.memory import Memory
from nexus.domain.ports.memory_repository import MemoryRepository

# ❌ Bad: domain importing infrastructure
from nexus.infrastructure.adapters.persistence import SomeAdapter
```

### Commit Messages

Follow [Conventional Commits](https://www.conventionalcommits.org/):

```
feat: add new repository scaffolding tool
fix: resolve SSRF bypass in web_fetch
docs: update architecture diagram
refactor: extract tool approval logic
test: add unit tests for create_repository
chore: bump dependencies
```

### Agent Attribution

Include the agent that made the change:

```
feat: add new tool for X

Agent: opencode
```

Agents: `opencode` | `antigravity` | `copilot` | `astra` | `tron` | `xenom` | `ceo`

## Testing

### Test Structure

```
tests/
├── unit/           # Fast, isolated unit tests (no external deps)
├── integration/    # Tests requiring external services
├── eval/           # Golden-set evaluation harness
├── fakes/          # Shared test fakes and fixtures
```

### Running Tests

```bash
# Unit tests (default - no external services)
pytest tests/unit/ -q --tb=short

# Specific test file
pytest tests/unit/test_token_budget.py -v

# With coverage
pytest tests/unit/ --cov=src/nexus --cov-report=term-missing

# Integration tests (requires Docker/services)
pytest tests/integration/ -v

# Evaluation harness
pytest tests/eval/ -v
```

### Writing Tests

- Use `tests/fakes/FakeContainer` for isolated unit tests
- Test the use case, not the adapter
- One assertion per test when possible
- Name tests: `test_<behavior>_<expected_outcome>`

```python
async def test_create_repository_creates_git_ready_project():
    """Scaffolding produces runnable FastAPI project with tests."""
    fake = FakeContainer()
    # ... setup
    result = await fake.process_message.execute(...)
    assert "pyproject.toml" in result
```

## Pull Request Process

### PR Requirements

1. **All CI checks pass**: lint, type-check, tests, architecture
2. **No broken tests**: existing tests must pass
3. **New tests**: add tests for new functionality
4. **Documentation**: update relevant docs (README, docstrings, guides)
5. **Changelog**: add entry to `CHANGELOG.md` under "Unreleased"

### Review Checklist

- [ ] Architecture: domain layer has no infrastructure imports
- [ ] Types: mypy passes on domain/application
- [ ] Style: ruff + black pass
- [ ] Tests: new coverage for changes
- [ ] Security: no secrets, no SSRF bypass, no path traversal
- [ ] Performance: no N+1 queries, reasonable timeouts

### Merge Process

1. At least one maintainer approval required
2. All CI checks green
3. Squash and merge (preserves clean history)
4. Branch deleted after merge

## Architecture Guidelines

### Hexagonal Architecture (Ports & Adapters)

```
src/nexus/
├── domain/          # Pure entities + ports (ZERO external deps)
├── application/     # Use cases (depends ONLY on ports)
├── infrastructure/  # Adapters, API, DI container
└── training/        # Coding training CLI + store
```

**Dependency Rule (enforced by CI):**
- `domain` → nothing external
- `application` → `domain` only
- `infrastructure` → anything

### Adding a New Tool

1. Define port in `domain/ports/tool_registry.py` (if new category)
2. Add handler in `infrastructure/adapters/execution/extended_tools.py`
3. Register in `infrastructure/adapters/execution/builtin_tools.py`
4. Add approval action to `NEXUS_AUTONOMY_ALLOWLIST` if mutating
5. Write unit test using `FakeContainer`

### Adding an API Endpoint

1. Create route module in `infrastructure/api/routes/`
2. Add dependency on `get_container` and `require_identity`
3. Register router in `infrastructure/api/main.py`
4. Add route authentication test

## Security

### Reporting Vulnerabilities

See [SECURITY.md](SECURITY.md) for responsible disclosure process.

### Security Practices

- Never commit `.env`, API keys, or credentials
- Use `resolve_confined_path()` for all file operations
- Validate all URLs through SSRF guard
- Read-only database queries only
- Cryptographic action hashes for approvals (`tool:action:{sha256}`)

### Dependencies

- Keep `requirements.txt` and `requirements-dev.txt` locked via `uv`
- Run `pip-audit` regularly (in CI)
- Pin transitive dependencies in lockfiles

## Questions?

- Open a [GitHub Discussion](https://github.com/lolllll212/Nexus/discussions)
- Check [docs/](docs/) for architecture guides
- Review [AGENTS.md](AGENTS.md) for multi-agent coordination

---

*This document is a living guide. Propose improvements via PR.*