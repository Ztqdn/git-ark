"""Append-only remote backup push (generic Git remotes + private GitHub auto-create)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Callable

from git_ark.git_ops import get_local_refs, git_cmd, run_cmd


def ensure_private_github_repo(
    owner: str,
    repo_name: str,
    upstream_url: str,
    log_fn: Callable[[str], None] | None = None,
) -> str:
    full_name = f"{owner}/{repo_name}"
    view = run_cmd(["gh", "repo", "view", full_name, "--json", "isPrivate,url"], check=False)
    if view.returncode == 0:
        info = json.loads(view.stdout)
        if not info.get("isPrivate"):
            raise RuntimeError(
                f"Safety block: target GitHub repository {full_name} is PUBLIC, not private. Refusing to push."
            )
        return f"https://github.com/{full_name}.git"

    desc = f"Private anti-deletion source backup of {upstream_url}"
    if log_fn:
        log_fn(f"  Creating private GitHub backup repo: {full_name}")
    run_cmd(["gh", "repo", "create", full_name, "--private", "--description", desc], check=True)
    return f"https://github.com/{full_name}.git"


def push_branch_chunked(
    repo_dir: Path,
    remote_name: str,
    local_ref: str,
    remote_branch: str,
    slices: int = 12,
    log_fn: Callable[[str], None] | None = None,
) -> None:
    """Push a large branch (>2 GiB pack) in chronological commit slices."""
    rev_proc = git_cmd(repo_dir, "rev-list", "--reverse", "--first-parent", local_ref, check=True)
    commits = [c.strip() for c in rev_proc.stdout.splitlines() if c.strip()]
    if not commits:
        return
    step = max(1, len(commits) // max(1, slices))
    checkpoints = commits[step - 1 :: step]
    if checkpoints[-1] != commits[-1]:
        checkpoints.append(commits[-1])

    if log_fn:
        log_fn(f"  Large pack detected; pushing {len(commits)} commits in {len(checkpoints)} chunks...")
    for idx, sha in enumerate(checkpoints, start=1):
        if log_fn:
            log_fn(f"    Chunk {idx}/{len(checkpoints)} ({sha[:8]})...")
        git_cmd(
            repo_dir,
            "push",
            remote_name,
            f"{sha}:refs/heads/{remote_branch}",
            check=True,
            log_fn=log_fn,
        )


def push_append_only(
    repo_dir: Path,
    remote_url: str,
    default_branch: str,
    remote_name: str = "ark-backup",
    log_fn: Callable[[str], None] | None = None,
) -> list[str]:
    """Push all origin branches, tags, and refs/preserved/* append-only (never --force, never --prune).

    Returns a list of any rewritten branch names saved under upstream-rewritten/.
    """
    rewritten_saved: list[str] = []

    existing = git_cmd(repo_dir, "remote", "get-url", remote_name, check=False)
    if existing.returncode != 0:
        git_cmd(repo_dir, "remote", "add", remote_name, remote_url)
    elif existing.stdout.strip() != remote_url:
        git_cmd(repo_dir, "remote", "set-url", remote_name, remote_url)

    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")

    # 1. Push default branch first (with >2 GiB chunked fallback and non-ff preservation)
    def_ref = f"refs/remotes/origin/{default_branch}"
    if git_cmd(repo_dir, "show-ref", "--verify", def_ref, check=False).returncode == 0:
        proc = git_cmd(
            repo_dir,
            "push",
            remote_name,
            f"{def_ref}:refs/heads/{default_branch}",
            check=False,
            log_fn=log_fn,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip()
            if "without `workflow` scope" in err:
                raise RuntimeError(
                    "GitHub token lacks `workflow` scope needed to push .github/workflows/. "
                    "Run: gh auth refresh -h github.com -s workflow"
                )
            elif "2.00 GiB" in err or "exceeds" in err or "pack exceeds" in err.lower() or "RPC failed" in err:
                push_branch_chunked(repo_dir, remote_name, def_ref, default_branch, log_fn=log_fn)
            elif "non-fast-forward" in err or "[rejected]" in err:
                alt = f"upstream-rewritten/{stamp}/{default_branch}"
                if log_fn:
                    log_fn(f"  [warn] Non-fast-forward on {default_branch}; preserving tip at {alt}")
                git_cmd(repo_dir, "push", remote_name, f"{def_ref}:refs/heads/{alt}", check=True)
                rewritten_saved.append(alt)
            else:
                raise RuntimeError(f"Failed pushing default branch to backup remote: {err}")

    # 2. Push remaining origin branches append-only
    origin_refs = get_local_refs(repo_dir, "refs/remotes/origin/")
    for ref in sorted(origin_refs.keys()):
        if ref.endswith("/HEAD"):
            continue
        bname = ref.removeprefix("refs/remotes/origin/")
        if bname == default_branch:
            continue
        proc = git_cmd(repo_dir, "push", remote_name, f"{ref}:refs/heads/{bname}", check=False)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip()
            if "non-fast-forward" in err or "[rejected]" in err:
                alt = f"upstream-rewritten/{stamp}/{bname}"
                if log_fn:
                    log_fn(f"  [warn] Non-fast-forward on {bname}; preserving tip at {alt}")
                git_cmd(repo_dir, "push", remote_name, f"{ref}:refs/heads/{alt}", check=False)
                rewritten_saved.append(alt)
            elif log_fn:
                log_fn(f"  [warn] Skipped branch {bname}: {err[:160]}")

    # 3. Push tags append-only (never overwrite existing tags)
    proc_tags = git_cmd(repo_dir, "push", remote_name, "refs/tags/*:refs/tags/*", check=False)
    if proc_tags.returncode != 0 and log_fn:
        err = (proc_tags.stderr or proc_tags.stdout).strip()
        if "no matches" not in err.lower() and "does not match" not in err.lower():
            log_fn(f"  [warn] Some tags skipped (existing immutable tags preserved): {err[:160]}")

    # 4. Push refs/preserved/* if any force-push backups exist
    if get_local_refs(repo_dir, "refs/preserved/"):
        git_cmd(repo_dir, "push", remote_name, "refs/preserved/*:refs/preserved/*", check=False)

    return rewritten_saved
