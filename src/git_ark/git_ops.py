"""Low-level Git subprocess helpers, transient retry handling, and URL resolution."""

from __future__ import annotations

import hashlib
import os
import posixpath
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, TypeVar
from urllib.parse import urlsplit, urlunsplit

T = TypeVar("T")

_TRANSIENT_ERRORS = (
    "permission denied",
    "unable to rename",
    "unlink of file",
    "index-pack",
    "connection reset",
    "timed out",
    "could not resolve host",
)


def sanitize_filename(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("_") or "head"


def retry_fs_op(fn: Callable[..., T], *args, attempts: int = 12, delay: float = 0.5, **kwargs) -> T:
    last_exc: Exception | None = None
    for idx in range(attempts):
        try:
            return fn(*args, **kwargs)
        except PermissionError as exc:
            last_exc = exc
            if idx == attempts - 1:
                raise
            time.sleep(delay)
    assert last_exc is not None
    raise last_exc


def rmtree_force(path: Path) -> None:
    """Remove a directory tree including read-only .git object files on Windows."""
    if not path.exists():
        return

    def _clear_readonly(func, target_path, _exc):
        os.chmod(target_path, stat.S_IWRITE | stat.S_IREAD)
        func(target_path)

    if sys.version_info >= (3, 12):
        retry_fs_op(shutil.rmtree, path, onexc=_clear_readonly)
    else:
        retry_fs_op(shutil.rmtree, path, onerror=_clear_readonly)


def run_cmd(
    cmd: list[str],
    cwd: Path | None = None,
    check: bool = True,
    timeout: int | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "never"
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=timeout,
    )
    if check and proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()
        raise RuntimeError(f"Command failed ({' '.join(cmd)}): {err}")
    return proc


def git_cmd(
    repo_dir: Path | None,
    *args: str,
    check: bool = True,
    timeout: int | None = None,
    retries: int = 3,
    log_fn: Callable[[str], None] | None = None,
) -> subprocess.CompletedProcess[str]:
    cmd = ["git", "-c", "core.longpaths=true"]
    if repo_dir is not None:
        cmd.extend(["-C", str(repo_dir)])
    cmd.extend(args)

    last_proc: subprocess.CompletedProcess[str] | None = None
    for attempt in range(1, max(1, retries) + 1):
        proc = run_cmd(cmd, check=False, timeout=timeout)
        last_proc = proc
        if proc.returncode == 0:
            return proc
        err = (proc.stderr or proc.stdout).strip()
        is_transient = any(token in err.lower() for token in _TRANSIENT_ERRORS)
        if attempt < retries and is_transient:
            if log_fn:
                log_fn(f"  [retry {attempt}/{retries}] transient git error, retrying in 2s...")
            time.sleep(2)
            continue
        if check:
            raise RuntimeError(f"Git command failed ({' '.join(cmd)}): {err}")
        return proc
    assert last_proc is not None
    return last_proc


def ls_remote_refs(url: str, timeout: int = 60) -> dict[str, str]:
    proc = git_cmd(None, "ls-remote", "--heads", "--tags", url, check=False, timeout=timeout)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise RuntimeError(f"Unable to reach upstream {url}: {detail}")
    refs: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        parts = line.strip().split("\t")
        if len(parts) == 2 and not parts[1].endswith("^{}"):
            refs[parts[1]] = parts[0]
    return refs


def get_local_refs(repo_dir: Path, prefix: str = "") -> dict[str, str]:
    proc = git_cmd(repo_dir, "show-ref", check=False)
    refs: dict[str, str] = {}
    if proc.returncode != 0:
        return refs
    for line in proc.stdout.splitlines():
        parts = line.strip().split()
        if len(parts) == 2:
            sha, ref = parts
            if not prefix or ref.startswith(prefix):
                refs[ref] = sha
    return refs


def refs_fingerprint(refs: dict[str, str]) -> str:
    digest = hashlib.sha256()
    for key in sorted(refs.keys()):
        digest.update(f"{key}={refs[key]}\n".encode("utf-8"))
    return digest.hexdigest()


def get_default_remote_branch(repo_dir: Path) -> str:
    proc = git_cmd(repo_dir, "symbolic-ref", "--short", "refs/remotes/origin/HEAD", check=False)
    if proc.returncode == 0 and proc.stdout.strip():
        return proc.stdout.strip().removeprefix("origin/")
    for candidate in ("main", "master", "develop", "trunk"):
        if git_cmd(repo_dir, "show-ref", "--verify", f"refs/remotes/origin/{candidate}", check=False).returncode == 0:
            return candidate
    origin_refs = sorted(
        k.removeprefix("refs/remotes/origin/")
        for k in get_local_refs(repo_dir, "refs/remotes/origin/")
        if not k.endswith("/HEAD")
    )
    if origin_refs:
        return origin_refs[0]
    cur = git_cmd(repo_dir, "branch", "--show-current", check=False)
    return cur.stdout.strip() or "main"


def get_head_label(repo_dir: Path, default_branch: str) -> str:
    ref = f"refs/remotes/origin/{default_branch}"
    tag_proc = git_cmd(repo_dir, "describe", "--tags", "--abbrev=0", ref, check=False)
    sha_proc = git_cmd(repo_dir, "rev-parse", "--short", ref, check=False)
    sha = sha_proc.stdout.strip() if sha_proc.returncode == 0 else "head"
    if tag_proc.returncode == 0 and tag_proc.stdout.strip():
        tag = tag_proc.stdout.strip().removeprefix("refs/tags/")
        tag = re.sub(r"-0-g[0-9a-f]+$", "", tag)
        return f"{sanitize_filename(tag)}_{sha}"
    return sha


def is_ancestor(repo_dir: Path, old_sha: str, new_sha: str) -> bool:
    proc = git_cmd(repo_dir, "merge-base", "--is-ancestor", old_sha, new_sha, check=False)
    return proc.returncode == 0


def resolve_submodule_url(parent_url: str, raw_sub_url: str) -> str:
    """Resolve relative .gitmodules URLs against HTTP(S), SCP-style SSH, or local paths."""
    sub = raw_sub_url.strip()
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", sub) or re.match(r"^[^/\s]+@[^:\s]+:", sub):
        return sub
    if not sub.startswith(("./", "../")):
        return sub

    # SCP-style SSH: git@github.com:owner/repo.git
    scp_match = re.match(r"^([^/\s]+@[^:\s]+):(.+)$", parent_url.strip())
    if scp_match:
        prefix, path_part = scp_match.group(1), scp_match.group(2).rstrip("/")
        joined = posixpath.normpath(posixpath.join(path_part, sub))
        return f"{prefix}:{joined}"

    parsed = urlsplit(parent_url.strip())
    if parsed.scheme in ("http", "https", "ssh", "git", "file"):
        base_path = parsed.path.rstrip("/")
        if not base_path.startswith("/"):
            base_path = "/" + base_path
        joined = posixpath.normpath(posixpath.join(base_path, sub))
        return urlunsplit((parsed.scheme, parsed.netloc, joined, "", ""))

    # Local filesystem path
    parent_path = Path(parent_url).resolve()
    return str((parent_path / sub).resolve())


def parse_gitmodules(repo_dir: Path, parent_url: str) -> list[tuple[str, str]]:
    """Return list of (submodule_name, resolved_url) discovered from .gitmodules."""
    gm_path = repo_dir / ".gitmodules"
    if not gm_path.is_file():
        return []
    proc = git_cmd(
        None,
        "config",
        "--file",
        str(gm_path),
        "--get-regexp",
        r"^submodule\..*\.url$",
        check=False,
    )
    if proc.returncode != 0:
        return []
    discovered: list[tuple[str, str]] = []
    for line in proc.stdout.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2:
            continue
        key, raw_url = parts
        name = key.removeprefix("submodule.").removesuffix(".url")
        resolved = resolve_submodule_url(parent_url, raw_url)
        discovered.append((name, resolved))
    return discovered
