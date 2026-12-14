<div align="center">

# git-ark

**Anti-deletion, force-push-proof Git mirror, verified offline `.bundle` archiver, and append-only backup CLI.**

[![CI](https://github.com/Ztqdn/git-ark/actions/workflows/ci.yml/badge.svg)](https://github.com/Ztqdn/git-ark/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Ztqdn/git-ark?display_name=tag)](https://github.com/Ztqdn/git-ark/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0%20third--party-2ea44f.svg)](pyproject.toml)

English | [简体中文](README.zh-CN.md)

</div>

---

## Why `git-ark`?

When you depend on upstream open-source repositories, ordinary mirroring breaks precisely during an incident:

- An upstream maintainer **deletes the repository** or wipes releases/tags -> your next `git fetch --prune` or mirror job destroys your local copy.
- An upstream branch is **force-pushed** to rewrite history -> your previous commits silently disappear from refs.
- A repository exceeds GitHub's **2.00 GiB pack push limit** -> standard `git push` fails outright.
- You carry **local patches** in a cloned checkout -> naive sync scripts either crash or clobber uncommitted changes.

`git-ark` treats every backup as **strictly append-only**, zero-dependency, and verifiable offline.

| Capability | `git clone --mirror` | Account Backup Tools | **`git-ark`** |
| :--- | :---: | :---: | :---: |
| Pre-fetch 404 / ref-drop (>50%) circuit breaker | No | Rare | **Yes** |
| Preserves overwritten commits on force-push (`refs/preserved/`) | No | No | **Yes** |
| Never prunes deleted upstream branches or rewrites tags | Manual | Varies | **Enforced** |
| Atomic standalone `.bundle` + `git bundle verify` | No | Rare | **Yes** |
| Recursive `.gitmodules` archiving (with relative URLs) | No | No | **Yes** |
| Preserves uncommitted local patches in worktree | N/A | N/A | **Yes** |
| Automatic chunked push for >2 GiB repos to private GitHub | No | No | **Yes** |
| Zero third-party Python dependencies | N/A | No | **Yes (stdlib only)** |

---

## Architecture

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

## Quick Start (10 Seconds)

Only requires **Python 3.10+** and **`git`** (`gh` is optional, only needed for `--github-owner`).

### Install

```bash
# Run directly without installing (via uv)
uvx --from git+https://github.com/Ztqdn/git-ark.git git-ark backup https://github.com/octocat/Hello-World.git

# Or install globally with pipx / uv / pip
pipx install git+https://github.com/Ztqdn/git-ark.git
# uv tool install git+https://github.com/Ztqdn/git-ark.git
# pip install git+https://github.com/Ztqdn/git-ark.git
```

### 1. Zero-config single repository backup

```bash
git-ark backup https://github.com/octocat/Hello-World.git --dir ./ark --recursive-submodules
```

Example output:

```text
[22:10:01] === [Hello-World] https://github.com/octocat/Hello-World.git ===
[22:10:02]   Cloning full history -> ./ark/repos/Hello-World
[22:10:04]   Creating full-history bundle: 2026-12-14_221004_7fd1a60.bundle
[22:10:04]   Bundle verified & saved: 2026-12-14_221004_7fd1a60.bundle (0.01 MB)

================ git-ark summary ================
- Hello-World: cloned
    bundle: ./ark/bundles/Hello-World/2026-12-14_221004_7fd1a60.bundle
=================================================
```

### 2. Batch-sync multiple repositories from a manifest

```bash
git-ark init                      # creates starter git-ark.json
git-ark sync --dry-run            # probe upstreams without touching disk
git-ark sync --config git-ark.json
git-ark sync --repo my-dep --json # machine-readable JSON for cron/CI alerts
```

### 3. Verify integrity & restore 100% offline after deletion

```bash
# Verify a standalone .bundle (git bundle verify) or mirrored repo (git fsck)
git-ark verify ./ark/bundles/Hello-World/2026-12-14_221004_7fd1a60.bundle
git-ark verify ./ark/repos/Hello-World

# Restore a complete working repository offline even if upstream returns 404
git-ark restore ./ark/bundles/Hello-World/2026-12-14_221004_7fd1a60.bundle ./restored-repo
```

---

## Append-Only Remote Mirroring (Optional)

```bash
# Push append-only to any Git host (Gitea, GitLab, self-hosted SSH, bare repo)
git-ark backup https://github.com/org/repo.git --backup-remote ssh://git@nas/backups/repo.git

# Auto-create & push to a PRIVATE GitHub repo (requires gh CLI; refuses public targets)
git-ark backup https://github.com/org/repo.git --github-owner your-username
```

- **Private-only safety guard**: Before pushing via `--github-owner`, `git-ark` verifies `isPrivate == true` and aborts if the target repo is public.
- **Non-fast-forward preservation**: If an upstream branch is rewritten, the new tip is pushed to `refs/heads/upstream-rewritten/<timestamp>/<branch>` while preserving the original branch and pushing `refs/preserved/*`.
- **>2 GiB chunking**: Repositories exceeding GitHub's 2.00 GiB pack limit are automatically pushed in chronological commit slices.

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

### Exit Codes (Cron / CI Friendly)

- `0`: All selected repositories synced cleanly (`cloned`, `updated`, `up-to-date`, or `dry-run`).
- `1`: One or more repositories triggered an anti-deletion `alert` (404, 0 refs, ref-drop breaker) or failed with an `error`.

---

## Documentation & Policies

- [Changelog](CHANGELOG.md)
- [Contributing Guide](CONTRIBUTING.md)
- [Security Policy](SECURITY.md)
- [MIT License](LICENSE)

## Development & Testing

Every test runs against **real temporary Git bare repositories** (no mocks):

```bash
pip install -e ".[dev]"
pytest -v
```
