"""Configuration models and JSON/TOML manifest loading."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from git_ark.git_ops import sanitize_filename


def derive_repo_name(url: str) -> str:
    """Derive a safe local directory name from any Git URL or local path."""
    cleaned = url.strip().rstrip("/\\")
    scp_match = re.match(r"^[^/\s]+@[^:\s]+:(.+)$", cleaned)
    if scp_match:
        tail = scp_match.group(1).rstrip("/").split("/")[-1]
    elif re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", cleaned):
        tail = urlsplit(cleaned).path.rstrip("/").split("/")[-1]
    else:
        tail = Path(cleaned).name
    if tail.endswith(".git"):
        tail = tail[:-4]
    return sanitize_filename(tail or "repo")


@dataclass
class RepoSpec:
    name: str
    upstream: str
    local_relpath: str = ""
    backup_remote: str | None = None
    private_repo: str | None = None
    submodules: bool = False

    def __post_init__(self) -> None:
        if not self.local_relpath:
            self.local_relpath = self.name
        if not self.private_repo:
            self.private_repo = f"backup-{self.name}"


@dataclass
class ArkConfig:
    source_root: Path
    bundle_root: Path
    repos: list[RepoSpec] = field(default_factory=list)
    github_owner: str | None = None
    push_to_private_github: bool = False
    ref_drop_threshold: float = 0.5
    min_refs_for_drop_check: int = 10


def _load_raw_manifest(path: Path) -> dict[str, Any]:
    suffix = path.suffix.lower()
    raw_text = path.read_text(encoding="utf-8-sig")
    if suffix == ".toml":
        try:
            import tomllib  # type: ignore[import-not-found]
        except ModuleNotFoundError as exc:
            raise RuntimeError(
                "TOML manifests require Python 3.11+ (stdlib tomllib). "
                "On Python 3.10, please use a JSON manifest (git-ark.json)."
            ) from exc
        return tomllib.loads(raw_text)
    return json.loads(raw_text)


def load_config(path: Path) -> ArkConfig:
    data = _load_raw_manifest(path)
    # Support both top-level keys and nested {"source_backup": {...}} layout
    root = data.get("source_backup", data)
    base_dir = path.parent.resolve()

    def _resolve_dir(val: str | None, default_name: str) -> Path:
        if not val:
            return base_dir / default_name
        p = Path(val).expanduser()
        return p if p.is_absolute() else (base_dir / p)

    source_root = _resolve_dir(root.get("source_root"), "repos")
    bundle_root = _resolve_dir(root.get("bundle_root"), "bundles")

    repos: list[RepoSpec] = []
    for item in root.get("repos", []):
        upstream = item["upstream"]
        name = item.get("name") or derive_repo_name(upstream)
        repos.append(
            RepoSpec(
                name=name,
                upstream=upstream,
                local_relpath=item.get("local_relpath") or name,
                backup_remote=item.get("backup_remote"),
                private_repo=item.get("private_repo") or f"backup-{name}",
                submodules=bool(item.get("submodules", False)),
            )
        )

    github_owner = root.get("github_owner") or None
    push_to_private_github = bool(root.get("push_to_private_github", bool(github_owner)))

    return ArkConfig(
        source_root=source_root,
        bundle_root=bundle_root,
        repos=repos,
        github_owner=github_owner,
        push_to_private_github=push_to_private_github,
        ref_drop_threshold=float(root.get("ref_drop_threshold", 0.5)),
        min_refs_for_drop_check=int(root.get("min_refs_for_drop_check", 10)),
    )


def sample_manifest() -> dict[str, Any]:
    return {
        "source_root": "./ark/repos",
        "bundle_root": "./ark/bundles",
        "github_owner": "",
        "push_to_private_github": False,
        "ref_drop_threshold": 0.5,
        "min_refs_for_drop_check": 10,
        "repos": [
            {
                "name": "example-repo",
                "upstream": "https://github.com/octocat/Hello-World.git",
                "submodules": True,
                "backup_remote": "",
                "private_repo": "backup-example-repo",
            }
        ],
    }
