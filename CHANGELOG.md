# Changelog

All notable changes to `git-ark` are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-14

### Added
- Zero-dependency Python 3.10+ CLI (`git-ark`) with six subcommands: `backup`, `sync`, `init`, `verify`, `restore`, and `version`.
- Pre-fetch upstream probe (`git ls-remote`) and configurable ref-drop circuit breaker (`--ref-drop-threshold`, `--min-refs-for-drop-check`, `--allow-ref-drop`) to prevent deleted or wiped upstreams from corrupting local mirrors.
- Append-only fetch (no `--prune`, immutable tags) and automatic force-push history archiving under `refs/preserved/<timestamp>/<branch>`.
- Atomic, full-history offline `.bundle` snapshots verified with `git bundle verify` before replacing files.
- Recursive `.gitmodules` discovery (`--recursive-submodules`) supporting absolute HTTPS/SSH and relative submodule URLs with cycle detection.
- Dirty local worktree protection: fast-forwards only when clean on the default branch.
- Append-only backup remote mirroring (`--backup-remote` for any Git host, or `--github-owner` with private-only enforcement via `gh` CLI) featuring automatic chronological chunked pushing for repositories exceeding GitHub's 2.00 GiB pack limit.
- End-to-end test suite using real temporary bare Git repositories (no mocks) and cross-platform CI (Linux, macOS, Windows × Python 3.10/3.12/3.13).
