"""Core anti-deletion Git mirror, force-push preservation, bundle archiving, verify & restore."""

from __future__ import annotations

import datetime as dt
import os
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from git_ark.config import ArkConfig, RepoSpec, derive_repo_name
from git_ark.git_ops import (
    get_default_remote_branch,
    get_head_label,
    get_local_refs,
    git_cmd,
    is_ancestor,
    ls_remote_refs,
    parse_gitmodules,
    refs_fingerprint,
    retry_fs_op,
    rmtree_force,
    sanitize_filename,
)
from git_ark.remote import ensure_private_github_repo, push_append_only


@dataclass
class SyncOptions:
    dry_run: bool = False
    no_push: bool = False
    force_bundle: bool = False
    allow_ref_drop: bool = False


@dataclass
class SyncResult:
    name: str
    upstream: str
    local_dir: str
    status: str
    detail: str = ""
    bundle: str | None = None
    remote_url: str | None = None
    preserved_refs: list[str] = field(default_factory=list)
    rewritten_remote_branches: list[str] = field(default_factory=list)
    worktree_protected: bool = False
    submodules: list["SyncResult"] = field(default_factory=list)

    @property
    def is_alert_or_error(self) -> bool:
        if self.status in ("alert", "error"):
            return True
        return any(sub.is_alert_or_error for sub in self.submodules)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class VerifyResult:
    target: str
    kind: str  # "bundle" | "repo"
    ok: bool
    detail: str
    heads_count: int = 0
    tags_count: int = 0
    preserved_refs: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def create_bundle_snapshot(
    repo_dir: Path,
    bundle_root: Path,
    repo_name: str,
    label: str,
    log_fn: Callable[[str], None] | None = None,
) -> Path:
    out_dir = bundle_root / repo_name
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    final_bundle = out_dir / f"{stamp}_{label}.bundle"
    tmp_bundle = out_dir / f"{stamp}_{label}.bundle.tmp"
    if tmp_bundle.exists():
        tmp_bundle.unlink()

    if log_fn:
        log_fn(f"  Creating full-history bundle: {final_bundle.name}")
    git_cmd(repo_dir, "bundle", "create", str(tmp_bundle), "--all", log_fn=log_fn)

    verify_heads = git_cmd(None, "bundle", "list-heads", str(tmp_bundle), check=True)
    if not verify_heads.stdout.strip():
        tmp_bundle.unlink(missing_ok=True)
        raise RuntimeError("Generated git bundle has zero heads")

    # Verify full standalone bundle integrity inside a clean temporary bare repo
    with tempfile.TemporaryDirectory(prefix="git-ark-verify-") as tmpdir:
        tmp_repo = Path(tmpdir)
        git_cmd(None, "init", "--bare", str(tmp_repo), check=True)
        vproc = git_cmd(tmp_repo, "bundle", "verify", str(tmp_bundle), check=False)
        if vproc.returncode != 0:
            tmp_bundle.unlink(missing_ok=True)
            raise RuntimeError(f"Bundle integrity check failed: {(vproc.stderr or vproc.stdout).strip()}")

    retry_fs_op(os.replace, tmp_bundle, final_bundle)
    size_mb = final_bundle.stat().st_size / (1024 * 1024)
    if log_fn:
        log_fn(f"  Bundle verified & saved: {final_bundle.name} ({size_mb:.2f} MB)")
    return final_bundle


def sync_single_repo(
    spec: RepoSpec,
    cfg: ArkConfig,
    opts: SyncOptions,
    log_fn: Callable[[str], None] | None = None,
    _visited: set[str] | None = None,
) -> SyncResult:
    if _visited is None:
        _visited = set()
    norm_key = spec.upstream.strip().rstrip("/").lower()
    _visited.add(norm_key)

    local_dir = cfg.source_root / spec.local_relpath
    if log_fn:
        log_fn(f"=== [{spec.name}] {spec.upstream} ===")

    result = SyncResult(
        name=spec.name,
        upstream=spec.upstream,
        local_dir=str(local_dir),
        status="unknown",
    )

    # Step 1: Probe upstream BEFORE touching local mirror (anti-deletion circuit breaker)
    try:
        remote_refs = ls_remote_refs(spec.upstream)
    except Exception as exc:
        result.status = "alert"
        result.detail = f"Upstream unreachable (possibly deleted or offline); local backup preserved untouched: {exc}"
        if log_fn:
            log_fn(f"  [ALERT] {result.detail}")
        return result

    if not remote_refs:
        result.status = "alert"
        result.detail = "Upstream returned 0 branches/tags (possibly wiped); aborting to protect local backup."
        if log_fn:
            log_fn(f"  [ALERT] {result.detail}")
        return result

    is_new_clone = not (local_dir / ".git").is_dir()

    if opts.dry_run:
        action = "fresh clone + bundle" if is_new_clone else "incremental fetch + conditional bundle"
        result.status = "dry-run"
        result.detail = f"{action} (upstream refs={len(remote_refs)})"
        if log_fn:
            log_fn(f"  [dry-run] {result.detail}")
        return result

    changed = False
    if is_new_clone:
        local_dir.parent.mkdir(parents=True, exist_ok=True)
        if log_fn:
            log_fn(f"  Cloning full history -> {local_dir}")
        for attempt in range(1, 4):
            if local_dir.exists():
                rmtree_force(local_dir)
            proc = git_cmd(
                None,
                "clone",
                "--no-recurse-submodules",
                spec.upstream,
                str(local_dir),
                check=False,
                retries=1,
            )
            if proc.returncode == 0:
                break
            err = (proc.stderr or proc.stdout).strip()
            if attempt == 3:
                raise RuntimeError(f"Clone failed after 3 attempts: {err}")
            if log_fn:
                log_fn(f"  [retry {attempt}/3] clone error, retrying: {err[:140]}")
            time.sleep(2)
        git_cmd(local_dir, "fetch", "--no-tags", "origin", "+refs/heads/*:refs/remotes/origin/*", log_fn=log_fn)
        git_cmd(local_dir, "fetch", "origin", "refs/tags/*:refs/tags/*", check=False, log_fn=log_fn)
        changed = True
    else:
        old_all_refs = get_local_refs(local_dir)
        old_origin_refs = {
            k: v
            for k, v in old_all_refs.items()
            if k.startswith("refs/remotes/origin/") and not k.endswith("/HEAD")
        }
        old_tag_refs = {k: v for k, v in old_all_refs.items() if k.startswith("refs/tags/")}
        old_remote_count = len(old_origin_refs) + len(old_tag_refs)

        # Ref-drop circuit breaker
        if (
            old_remote_count >= cfg.min_refs_for_drop_check
            and len(remote_refs) < old_remote_count * cfg.ref_drop_threshold
            and not opts.allow_ref_drop
        ):
            result.status = "alert"
            result.detail = (
                f"Upstream refs dropped abnormally ({old_remote_count} -> {len(remote_refs)}, "
                f"threshold={cfg.ref_drop_threshold}); refusing to sync. Pass --allow-ref-drop to override."
            )
            if log_fn:
                log_fn(f"  [ALERT] {result.detail}")
            return result

        before_fp = refs_fingerprint(old_all_refs)

        # Append-only fetch: NEVER --prune, NEVER force-overwrite existing tags
        git_cmd(local_dir, "fetch", "--no-tags", "origin", "+refs/heads/*:refs/remotes/origin/*", log_fn=log_fn)
        git_cmd(local_dir, "fetch", "origin", "refs/tags/*:refs/tags/*", check=False, log_fn=log_fn)

        # Detect any force-pushed branch and archive its previous tip under refs/preserved/
        new_origin_refs = get_local_refs(local_dir, "refs/remotes/origin/")
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        for ref, old_sha in old_origin_refs.items():
            new_sha = new_origin_refs.get(ref)
            if new_sha and new_sha != old_sha and not is_ancestor(local_dir, old_sha, new_sha):
                bname = ref.removeprefix("refs/remotes/origin/")
                pres_ref = f"refs/preserved/{stamp}/{bname}"
                git_cmd(local_dir, "update-ref", pres_ref, old_sha, check=False)
                result.preserved_refs.append(pres_ref)
                if log_fn:
                    log_fn(
                        f"  [preserved] Force-push detected on '{bname}'; old commit {old_sha[:8]} archived at {pres_ref}"
                    )

        after_fp = refs_fingerprint(get_local_refs(local_dir))
        changed = before_fp != after_fp

        # Fast-forward working tree ONLY if completely clean and on default branch
        default_branch = get_default_remote_branch(local_dir)
        status_proc = git_cmd(local_dir, "status", "--porcelain", check=False)
        cur_branch = git_cmd(local_dir, "branch", "--show-current", check=False).stdout.strip()
        if not status_proc.stdout.strip() and cur_branch == default_branch:
            ff = git_cmd(local_dir, "merge", "--ff-only", f"origin/{default_branch}", check=False)
            if ff.returncode != 0:
                result.worktree_protected = True
                if log_fn:
                    log_fn(
                        f"  [protected] Working branch '{cur_branch}' cannot fast-forward; kept untouched "
                        f"(latest upstream is in origin/{default_branch})."
                    )
        elif status_proc.stdout.strip():
            result.worktree_protected = True
            if log_fn:
                log_fn("  [protected] Dirty local working tree preserved untouched (git history & bundles synced).")

    default_branch = get_default_remote_branch(local_dir)
    bundle_dir = cfg.bundle_root / spec.name
    has_bundle = bundle_dir.is_dir() and any(bundle_dir.glob("*.bundle"))

    if changed or opts.force_bundle or not has_bundle:
        label = get_head_label(local_dir, default_branch)
        bpath = create_bundle_snapshot(local_dir, cfg.bundle_root, spec.name, label, log_fn=log_fn)
        result.bundle = str(bpath)
    elif log_fn:
        log_fn("  No new commits/tags; skipped duplicate bundle snapshot.")

    # Optional append-only remote push
    if not opts.no_push:
        target_remote_url: str | None = spec.backup_remote or None
        if not target_remote_url and cfg.push_to_private_github and cfg.github_owner:
            priv_name = spec.private_repo or f"backup-{spec.name}"
            target_remote_url = ensure_private_github_repo(
                cfg.github_owner, priv_name, spec.upstream, log_fn=log_fn
            )
        if target_remote_url:
            if log_fn:
                log_fn(f"  Pushing append-only mirror -> {target_remote_url}")
            rewritten = push_append_only(local_dir, target_remote_url, default_branch, log_fn=log_fn)
            result.remote_url = target_remote_url
            result.rewritten_remote_branches = rewritten

    result.status = "cloned" if is_new_clone else ("updated" if changed else "up-to-date")

    # Optional recursive submodule archiving
    if spec.submodules:
        sub_entries = parse_gitmodules(local_dir, spec.upstream)
        for sub_name, sub_url in sub_entries:
            sub_key = sub_url.strip().rstrip("/").lower()
            if sub_key in _visited:
                continue
            derived = derive_repo_name(sub_url)
            safe_sub = sanitize_filename(f"{spec.name}--{derived}")
            sub_spec = RepoSpec(
                name=safe_sub,
                upstream=sub_url,
                local_relpath=str(Path(spec.local_relpath).parent / "_submodules" / safe_sub),
                backup_remote=None,
                private_repo=f"backup-{safe_sub}",
                submodules=True,
            )
            try:
                sub_res = sync_single_repo(sub_spec, cfg, opts, log_fn=log_fn, _visited=_visited)
                result.submodules.append(sub_res)
            except Exception as exc:
                result.submodules.append(
                    SyncResult(
                        name=safe_sub,
                        upstream=sub_url,
                        local_dir=str(cfg.source_root / sub_spec.local_relpath),
                        status="error",
                        detail=str(exc),
                    )
                )

    return result


def restore_from_bundle(bundle_path: Path, dest_dir: Path, branch: str | None = None) -> Path:
    """Restore a full working Git repository directly from an offline .bundle file."""
    bundle_path = bundle_path.resolve()
    dest_dir = dest_dir.resolve()
    if not bundle_path.is_file():
        raise FileNotFoundError(f"Bundle file not found: {bundle_path}")
    if dest_dir.exists() and any(dest_dir.iterdir()):
        raise FileExistsError(f"Destination directory is not empty: {dest_dir}")

    dest_dir.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["clone"]
    if branch:
        cmd.extend(["-b", branch])
    cmd.extend([str(bundle_path), str(dest_dir)])
    git_cmd(None, *cmd, check=True)
    return dest_dir


def verify_target(target: Path) -> VerifyResult:
    """Verify integrity of either an offline .bundle file or a mirrored Git repository."""
    target = target.resolve()
    if not target.exists():
        return VerifyResult(target=str(target), kind="unknown", ok=False, detail="Path does not exist")

    if target.is_file():
        heads_proc = git_cmd(None, "bundle", "list-heads", str(target), check=False)
        if heads_proc.returncode != 0 or not heads_proc.stdout.strip():
            return VerifyResult(
                target=str(target),
                kind="bundle",
                ok=False,
                detail=f"Invalid or empty bundle: {(heads_proc.stderr or heads_proc.stdout).strip()}",
            )
        heads = 0
        tags = 0
        preserved: list[str] = []
        for line in heads_proc.stdout.splitlines():
            parts = line.strip().split()
            if len(parts) < 2:
                continue
            ref = parts[1]
            if ref.startswith("refs/heads/") or ref.startswith("refs/remotes/"):
                heads += 1
            elif ref.startswith("refs/tags/"):
                tags += 1
            elif ref.startswith("refs/preserved/"):
                preserved.append(ref)

        with tempfile.TemporaryDirectory(prefix="git-ark-verify-") as tmpdir:
            tmp_repo = Path(tmpdir)
            git_cmd(None, "init", "--bare", str(tmp_repo), check=True)
            vproc = git_cmd(tmp_repo, "bundle", "verify", str(target), check=False)
            if vproc.returncode != 0:
                return VerifyResult(
                    target=str(target),
                    kind="bundle",
                    ok=False,
                    detail=(vproc.stderr or vproc.stdout).strip(),
                    heads_count=heads,
                    tags_count=tags,
                    preserved_refs=preserved,
                )

        return VerifyResult(
            target=str(target),
            kind="bundle",
            ok=True,
            detail="Bundle integrity verified",
            heads_count=heads,
            tags_count=tags,
            preserved_refs=preserved,
        )

    # Repository directory verification
    if not (target / ".git").exists() and not (target / "HEAD").is_file():
        return VerifyResult(target=str(target), kind="repo", ok=False, detail="Not a Git repository")

    fsck = git_cmd(target, "fsck", "--no-dangling", check=False)
    refs = get_local_refs(target)
    heads = sum(1 for r in refs if r.startswith("refs/heads/") or (r.startswith("refs/remotes/") and not r.endswith("/HEAD")))
    tags = sum(1 for r in refs if r.startswith("refs/tags/"))
    preserved = sorted(r for r in refs if r.startswith("refs/preserved/"))

    if fsck.returncode != 0:
        return VerifyResult(
            target=str(target),
            kind="repo",
            ok=False,
            detail=(fsck.stderr or fsck.stdout).strip(),
            heads_count=heads,
            tags_count=tags,
            preserved_refs=preserved,
        )

    return VerifyResult(
        target=str(target),
        kind="repo",
        ok=True,
        detail="Repository git fsck passed",
        heads_count=heads,
        tags_count=tags,
        preserved_refs=preserved,
    )
