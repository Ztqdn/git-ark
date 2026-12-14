"""End-to-end tests using real temporary local Git bare repositories (no mocks)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from git_ark.cli import main as cli_main
from git_ark.config import ArkConfig, RepoSpec, load_config
from git_ark.engine import SyncOptions, restore_from_bundle, sync_single_repo, verify_target
from git_ark.git_ops import get_local_refs, resolve_submodule_url, rmtree_force


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_upstream_with_work(tmp_path: Path, name: str = "upstream") -> tuple[Path, Path]:
    bare = tmp_path / f"{name}.git"
    work = tmp_path / f"{name}_work"
    bare.mkdir()
    work.mkdir()
    _git(bare, "init", "--bare", "-b", "main")
    _git(work, "init", "-b", "main")
    _git(work, "config", "user.email", "tester@example.com")
    _git(work, "config", "user.name", "Tester")
    _git(work, "remote", "add", "origin", str(bare))
    (work / "README.md").write_text("v1\n", encoding="utf-8")
    _git(work, "add", ".")
    _git(work, "commit", "-m", "initial")
    _git(work, "tag", "v1.0.0")
    _git(work, "push", "-u", "origin", "main", "--tags")
    return bare, work


def _make_cfg(tmp_path: Path, **kwargs) -> ArkConfig:
    return ArkConfig(
        source_root=tmp_path / "ark" / "repos",
        bundle_root=tmp_path / "ark" / "bundles",
        **kwargs,
    )


def test_clone_bundle_verify_and_offline_restore_after_upstream_deletion(tmp_path: Path) -> None:
    bare, _ = _init_upstream_with_work(tmp_path)
    cfg = _make_cfg(tmp_path)
    spec = RepoSpec(name="demo", upstream=str(bare))

    res = sync_single_repo(spec, cfg, SyncOptions())
    assert res.status == "cloned"
    assert res.bundle is not None
    bundle_path = Path(res.bundle)
    assert bundle_path.is_file()

    # Verify both the bundle and the mirrored repository
    vb = verify_target(bundle_path)
    assert vb.ok is True
    assert vb.heads_count >= 1
    assert vb.tags_count >= 1

    vr = verify_target(Path(res.local_dir))
    assert vr.ok is True

    # Simulate upstream author deleting the entire repository!
    rmtree_force(bare)

    # Next sync MUST alert without touching local mirror
    res2 = sync_single_repo(spec, cfg, SyncOptions())
    assert res2.status == "alert"
    assert Path(res.local_dir, "README.md").read_text(encoding="utf-8") == "v1\n"

    # Full offline restore directly from .bundle succeeds even after upstream deletion
    restored = restore_from_bundle(bundle_path, tmp_path / "restored")
    assert (restored / "README.md").read_text(encoding="utf-8") == "v1\n"


def test_incremental_noop_skips_duplicate_bundle(tmp_path: Path) -> None:
    bare, _ = _init_upstream_with_work(tmp_path)
    cfg = _make_cfg(tmp_path)
    spec = RepoSpec(name="demo", upstream=str(bare))

    res1 = sync_single_repo(spec, cfg, SyncOptions())
    assert res1.status == "cloned"
    assert res1.bundle is not None

    res2 = sync_single_repo(spec, cfg, SyncOptions())
    assert res2.status == "up-to-date"
    assert res2.bundle is None


def test_deleted_upstream_branch_is_kept_locally(tmp_path: Path) -> None:
    bare, work = _init_upstream_with_work(tmp_path)
    _git(work, "checkout", "-b", "feature-x")
    (work / "feat.txt").write_text("secret sauce\n", encoding="utf-8")
    _git(work, "add", ".")
    _git(work, "commit", "-m", "add feature-x")
    _git(work, "push", "-u", "origin", "feature-x")

    cfg = _make_cfg(tmp_path)
    spec = RepoSpec(name="demo", upstream=str(bare))
    res1 = sync_single_repo(spec, cfg, SyncOptions())
    assert "refs/remotes/origin/feature-x" in get_local_refs(Path(res1.local_dir))

    # Upstream deletes feature-x
    _git(work, "push", "origin", "--delete", "feature-x")
    sync_single_repo(spec, cfg, SyncOptions())

    # Local mirror MUST retain origin/feature-x (no --prune)
    assert "refs/remotes/origin/feature-x" in get_local_refs(Path(res1.local_dir))


def test_force_push_preserves_old_history_under_refs_preserved(tmp_path: Path) -> None:
    bare, work = _init_upstream_with_work(tmp_path)
    (work / "README.md").write_text("original commit 2\n", encoding="utf-8")
    _git(work, "add", ".")
    _git(work, "commit", "-m", "commit 2")
    _git(work, "push", "origin", "main")
    old_tip = _git(work, "rev-parse", "HEAD")

    cfg = _make_cfg(tmp_path)
    spec = RepoSpec(name="demo", upstream=str(bare))
    res1 = sync_single_repo(spec, cfg, SyncOptions())
    assert res1.status == "cloned"

    # Upstream rewrites history via force push
    _git(work, "reset", "--hard", "HEAD~1")
    (work / "README.md").write_text("rewritten history\n", encoding="utf-8")
    _git(work, "add", ".")
    _git(work, "commit", "-m", "rewritten")
    _git(work, "push", "--force", "origin", "main")

    res2 = sync_single_repo(spec, cfg, SyncOptions())
    assert res2.status == "updated"
    assert len(res2.preserved_refs) == 1
    pres_ref = res2.preserved_refs[0]
    assert pres_ref.startswith("refs/preserved/")
    local_refs = get_local_refs(Path(res2.local_dir))
    assert local_refs[pres_ref] == old_tip

    # Preserved ref must also be inside the verified bundle
    assert res2.bundle is not None
    vb = verify_target(Path(res2.bundle))
    assert vb.ok is True
    assert pres_ref in vb.preserved_refs


def test_ref_drop_circuit_breaker_blocks_wiped_upstream(tmp_path: Path) -> None:
    bare, work = _init_upstream_with_work(tmp_path)
    for i in range(10):
        _git(work, "tag", f"v0.0.{i}")
    _git(work, "push", "origin", "--tags")

    cfg = _make_cfg(tmp_path, ref_drop_threshold=0.5, min_refs_for_drop_check=10)
    spec = RepoSpec(name="demo", upstream=str(bare))
    res1 = sync_single_repo(spec, cfg, SyncOptions())
    assert res1.status == "cloned"

    # Upstream deletes 9 of 11 tags (>50% drop)
    for i in range(9):
        _git(work, "push", "origin", "--delete", f"v0.0.{i}")

    res_blocked = sync_single_repo(spec, cfg, SyncOptions())
    assert res_blocked.status == "alert"
    assert "dropped abnormally" in res_blocked.detail

    # Explicit override succeeds
    res_override = sync_single_repo(spec, cfg, SyncOptions(allow_ref_drop=True))
    assert res_override.status in ("updated", "up-to-date")


def test_dirty_local_worktree_is_never_clobbered(tmp_path: Path) -> None:
    bare, work = _init_upstream_with_work(tmp_path)
    cfg = _make_cfg(tmp_path)
    spec = RepoSpec(name="demo", upstream=str(bare))
    res1 = sync_single_repo(spec, cfg, SyncOptions())

    # User makes local modifications in mirror worktree
    local_readme = Path(res1.local_dir) / "README.md"
    local_readme.write_text("my local patch\n", encoding="utf-8")

    # Upstream advances
    (work / "README.md").write_text("upstream v2\n", encoding="utf-8")
    _git(work, "add", ".")
    _git(work, "commit", "-m", "v2")
    _git(work, "push", "origin", "main")

    res2 = sync_single_repo(spec, cfg, SyncOptions())
    assert res2.status == "updated"
    assert res2.worktree_protected is True
    assert local_readme.read_text(encoding="utf-8") == "my local patch\n"


def test_recursive_submodule_discovery_and_backup(tmp_path: Path) -> None:
    sub_bare, _ = _init_upstream_with_work(tmp_path, name="sublib")
    parent_bare, parent_work = _init_upstream_with_work(tmp_path, name="parent")

    # Write a .gitmodules pointing to sub_bare (relative URL test)
    (parent_work / ".gitmodules").write_text(
        '[submodule "libs/sublib"]\n\tpath = libs/sublib\n\turl = ../sublib.git\n',
        encoding="utf-8",
    )
    _git(parent_work, "add", ".gitmodules")
    _git(parent_work, "commit", "-m", "add gitmodules")
    _git(parent_work, "push", "origin", "main")

    cfg = _make_cfg(tmp_path)
    spec = RepoSpec(name="parent", upstream=str(parent_bare), submodules=True)
    res = sync_single_repo(spec, cfg, SyncOptions())
    assert res.status == "cloned"
    assert len(res.submodules) == 1
    assert res.submodules[0].status == "cloned"
    assert res.submodules[0].bundle is not None
    assert Path(res.submodules[0].bundle).is_file()


def test_append_only_push_to_backup_remote_preserves_rewritten_branch(tmp_path: Path) -> None:
    bare, work = _init_upstream_with_work(tmp_path)
    backup_bare = tmp_path / "backup_remote.git"
    backup_bare.mkdir()
    _git(backup_bare, "init", "--bare", "-b", "main")

    cfg = _make_cfg(tmp_path)
    spec = RepoSpec(name="demo", upstream=str(bare), backup_remote=str(backup_bare))
    res1 = sync_single_repo(spec, cfg, SyncOptions())
    assert res1.status == "cloned"
    assert res1.remote_url == str(backup_bare)
    orig_main = _git(backup_bare, "rev-parse", "refs/heads/main")

    # Force-push rewrite on upstream
    _git(work, "commit", "--amend", "-m", "amended initial")
    _git(work, "push", "--force", "origin", "main")

    res2 = sync_single_repo(spec, cfg, SyncOptions())
    assert res2.status == "updated"
    assert len(res2.preserved_refs) == 1
    assert len(res2.rewritten_remote_branches) == 1
    # Original main on backup remote MUST stay untouched!
    assert _git(backup_bare, "rev-parse", "refs/heads/main") == orig_main
    backup_refs = get_local_refs(backup_bare)
    assert any(r.startswith("refs/heads/upstream-rewritten/") for r in backup_refs)
    assert any(r.startswith("refs/preserved/") for r in backup_refs)


def test_cli_init_sync_backup_and_json_output(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bare, _ = _init_upstream_with_work(tmp_path)
    ark_dir = tmp_path / "cli_ark"

    rc = cli_main(["backup", str(bare), "--dir", str(ark_dir), "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "cloned"
    assert Path(payload["bundle"]).is_file()

    manifest = tmp_path / "git-ark.json"
    assert cli_main(["init", "-o", str(manifest)]) == 0
    capsys.readouterr()
    loaded = load_config(manifest)
    assert len(loaded.repos) == 1


def test_resolve_submodule_url_variants() -> None:
    assert resolve_submodule_url("https://github.com/org/repo.git", "../sub.git") == "https://github.com/org/sub.git"
    assert resolve_submodule_url("git@github.com:org/repo.git", "../sub.git") == "git@github.com:org/sub.git"
    assert resolve_submodule_url("https://github.com/org/repo.git", "https://gitlab.com/a/b.git") == "https://gitlab.com/a/b.git"
