# Contributing to `git-ark`

Thank you for your interest in contributing to `git-ark`.

## Design Principles

1. **Zero third-party runtime dependencies**: Core code under `src/git_ark/` must rely solely on Python 3.10+ standard library modules and the `git` CLI (`gh` remains strictly optional for GitHub private-repo auto-creation).
2. **Append-only by default**: Never introduce `--force`, `--prune`, or destructive working-tree resets in mirror/push paths.
3. **Real Git E2E tests**: All behavioral changes must be verified against real temporary Git repositories in `tests/` (avoid mocking `git` subprocess behavior).

## Local Development Setup

```bash
git clone https://github.com/Ztqdn/git-ark.git
cd git-ark
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows:     .venv\Scripts\activate
pip install -e ".[dev]"
pytest -v
```

## Pull Request Checklist

- Keep PRs focused and small.
- Add or update tests in `tests/` for any bug fix or feature.
- Ensure `pytest -v` passes locally across your Python environment.
- Update `README.md` / `README.zh-CN.md` and `CHANGELOG.md` if CLI flags or config fields change.
