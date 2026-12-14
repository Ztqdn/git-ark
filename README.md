# git-ark

[![CI](https://github.com/Ztqdn/git-ark/actions/workflows/ci.yml/badge.svg)](https://github.com/Ztqdn/git-ark/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![Dependencies: Zero](https://img.shields.io/badge/dependencies-0%20third--party-brightgreen.svg)](pyproject.toml)

[简体中文](README.zh-CN.md)

**Anti-deletion, force-push-proof Git source mirror, verified offline `.bundle` archiver, and append-only backup CLI.**

Zero third-party Python dependencies. Only requires `git` (and optionally `gh` for private GitHub backup auto-creation).

---

## Why `git-ark`?

Standard `git clone --mirror` + `git fetch --prune` fails when you need it most:
- If an upstream author **deletes a repo**, wipes branches/tags, or **force-pushes** rewritten history, ordinary mirror jobs overwrite or prune your local backup on the very next cron run.
- If a repository exceeds GitHub's **2.00 GiB pack push limit**, regular `git push` fails completely.
- If you keep local patches in a working tree, naive sync scripts either fail or clobber your work.

`git-ark` treats every backup as **append-only**:

```mermaid
flowchart LR
    UP["Upstream Git Repo(s)"] -->|"1. ls-remote probe<br/>(404 / ref-drop >50% breaker)"| CHK{"Safe to sync?"}
    CHK -- "No (ALERT)" --> STOP["Abort & keep local intact"]
    CHK -- "Yes" --> FETCH["Append-only fetch<br/>(never --prune, immutable tags)"]
    FETCH --> FP["Force-push detector<br/>-> refs/preserved/<ts>/<branch>"]
    FP --> BUNDLE["Atomic verified .bundle<br/>(git bundle verify)"]
    FP --> SUB["Recursive .gitmodules<br/>archiving (optional)"]
    FP --> REM["Append-only remote push<br/>(never --force, >2 GiB chunking)"]
```

---

## Key Features

- **Zero Third-Party Dependencies**: Pure Python 3.10+ standard library; works identically on Windows, macOS, and Linux.
- **Pre-Fetch Deletion & Wipe Circuit Breaker**: Probes upstream via `git ls-remote` before touching local state. Aborts with non-zero exit if upstream is unreachable, returns 0 refs, or drops more than 50% of refs (configurable; override with `--allow-ref-drop`).
- **Force-Push History Preservation**: Detects non-ancestor branch rewrites and permanently archives old commits under `refs/preserved/<timestamp>/<branch>` (included inside `.bundle` snapshots and backup pushes).
- **Append-Only Fetch & Push**: Never uses `--prune` or `--force`. Deleted upstream branches stay preserved locally; non-fast-forward remote branches are saved under `upstream-rewritten/<timestamp>/<branch>`.
- **Verified Offline `.bundle` Snapshots**: Atomically generates and runs `git bundle verify` on standalone full-history `.bundle` files whenever refs change—restorable 100% offline even after upstream is permanently deleted.
- **Recursive Submodule Discovery**: Parses `.gitmodules` (including relative URLs) and archives every submodule with the same anti-deletion protections (`--recursive-submodules`).
- **Local Worktree Protection**: Fast-forwards the working tree only when completely clean on the default branch; never touches uncommitted local modifications.
- **Large Repo (>2 GiB) Chunked Push**: Automatically slices massive branches chronologically when pushing to GitHub private backup repositories (`--github-owner`, refuses to push if target repo is public).

---

## Quick Start (10 Seconds)

### Install

```bash
# Run directly without installing (requires uv)
uvx --from git+https://github.com/Ztqdn/git-ark.git git-ark backup https://github.com/octocat/Hello-World.git

# Or install globally with pipx / uv / pip
pipx install git+https://github.com/Ztqdn/git-ark.git
# or: uv tool install git+https://github.com/Ztqdn/git-ark.git
# or: pip install git+https://github.com/Ztqdn/git-ark.git
```

*(Once published to PyPI, install directly with `pipx install git-ark` or `uvx git-ark ...`.)*

### 1. Back up any repository (zero config)

```bash
git-ark backup https://github.com/octocat/Hello-World.git --dir ./ark --recursive-submodules
```

### 2. Batch-sync multiple repositories from a manifest

```bash
git-ark init                     # generates starter git-ark.json
git-ark sync --dry-run           # probe upstreams without writing
git-ark sync --config git-ark.json
git-ark sync --repo my-dep --json
```

### 3. Verify integrity & restore offline after deletion

```bash
# Verify a .bundle snapshot or mirrored repo (runs git bundle verify / git fsck)
git-ark verify ./ark/bundles/Hello-World/2026-12-14_120000_abc1234.bundle
git-ark verify ./ark/repos/Hello-World

# Restore a full working repository completely offline from a .bundle
git-ark restore ./ark/bundles/Hello-World/2026-12-14_120000_abc1234.bundle ./restored-repo
```

---

## Optional: Append-Only Mirror to Private GitHub or Any Git Remote

```bash
# Generic Git remote (Gitea, GitLab, self-hosted SSH, bare repo)
git-ark backup https://github.com/org/repo.git --backup-remote ssh://git@my-nas/backups/repo.git

# Auto-create & push to a PRIVATE GitHub repo (requires gh CLI; refuses public targets)
git-ark backup https://github.com/org/repo.git --github-owner your-username
```

---

## Manifest Schema (`git-ark.json` or `.toml` on Python 3.11+)

```json
{
  "source_root": "./ark/repos",
  "bundle_root": "./ark/bundles",
  "github_owner": "",
  "push_to_private_github": false,
  "ref_drop_threshold": 0.5,
  "min_refs_for_drop_check": 10,
  "repos": [
    {
      "name": "example-repo",
      "upstream": "https://github.com/octocat/Hello-World.git",
      "submodules": true,
      "backup_remote": "",
      "private_repo": "backup-example-repo"
    }
  ]
}
```

---

## Development & Testing

All tests run against **real temporary Git bare repositories** (no mocks):

```bash
pip install -e ".[dev]"
pytest -v
```

## License

[MIT](LICENSE)
