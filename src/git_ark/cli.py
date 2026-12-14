"""Command-line interface for git-ark."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from git_ark import __version__
from git_ark.config import ArkConfig, RepoSpec, derive_repo_name, load_config, sample_manifest
from git_ark.engine import SyncOptions, SyncResult, restore_from_bundle, sync_single_repo, verify_target


def _stderr_log(msg: str) -> None:
    ts = dt.datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", file=sys.stderr, flush=True)


def _stdout_log(msg: str) -> None:
    ts = dt.datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def _print_summary(results: list[SyncResult]) -> None:
    print("\n================ git-ark summary ================")
    for r in results:
        line = f"- {r.name}: {r.status}"
        if r.detail:
            line += f" ({r.detail})"
        print(line)
        if r.bundle:
            print(f"    bundle: {r.bundle}")
        if r.preserved_refs:
            print(f"    preserved: {', '.join(r.preserved_refs)}")
        if r.remote_url:
            print(f"    remote: {r.remote_url}")
        for sub in r.submodules:
            print(f"    [submodule] {sub.name}: {sub.status}" + (f" ({sub.detail})" if sub.detail else ""))
    print("=================================================")


def _cmd_backup(args: argparse.Namespace) -> int:
    log_fn = _stderr_log if args.json else _stdout_log
    ark_dir = Path(args.dir).expanduser().resolve()
    name = args.name or derive_repo_name(args.url)
    spec = RepoSpec(
        name=name,
        upstream=args.url,
        local_relpath=name,
        backup_remote=args.backup_remote or None,
        private_repo=args.private_repo or f"backup-{name}",
        submodules=args.recursive_submodules,
    )
    cfg = ArkConfig(
        source_root=ark_dir / "repos",
        bundle_root=ark_dir / "bundles",
        repos=[spec],
        github_owner=args.github_owner or None,
        push_to_private_github=bool(args.github_owner),
        ref_drop_threshold=args.ref_drop_threshold,
        min_refs_for_drop_check=args.min_refs_for_drop_check,
    )
    opts = SyncOptions(
        dry_run=args.dry_run,
        no_push=args.no_push,
        force_bundle=args.force_bundle,
        allow_ref_drop=args.allow_ref_drop,
    )
    try:
        res = sync_single_repo(spec, cfg, opts, log_fn=log_fn)
    except Exception as exc:
        res = SyncResult(
            name=name,
            upstream=args.url,
            local_dir=str(cfg.source_root / spec.local_relpath),
            status="error",
            detail=str(exc),
        )

    if args.json:
        print(json.dumps(res.to_dict(), ensure_ascii=False, indent=2))
    else:
        _print_summary([res])
    return 1 if res.is_alert_or_error else 0


def _cmd_sync(args: argparse.Namespace) -> int:
    log_fn = _stderr_log if args.json else _stdout_log
    cfg_path = Path(args.config).expanduser().resolve()
    cfg = load_config(cfg_path)
    opts = SyncOptions(
        dry_run=args.dry_run,
        no_push=args.no_push,
        force_bundle=args.force_bundle,
        allow_ref_drop=args.allow_ref_drop,
    )
    selected = {r.lower() for r in args.repo} if args.repo else None
    results: list[SyncResult] = []
    has_failure = False

    for spec in cfg.repos:
        if selected and spec.name.lower() not in selected:
            continue
        try:
            res = sync_single_repo(spec, cfg, opts, log_fn=log_fn)
        except Exception as exc:
            res = SyncResult(
                name=spec.name,
                upstream=spec.upstream,
                local_dir=str(cfg.source_root / spec.local_relpath),
                status="error",
                detail=str(exc),
            )
        results.append(res)
        if res.is_alert_or_error:
            has_failure = True

    if args.json:
        print(json.dumps([r.to_dict() for r in results], ensure_ascii=False, indent=2))
    else:
        _print_summary(results)
    return 1 if has_failure else 0


def _cmd_init(args: argparse.Namespace) -> int:
    out = Path(args.output).expanduser().resolve()
    if out.exists() and not args.force:
        print(f"Refusing to overwrite existing manifest: {out} (pass --force to overwrite)", file=sys.stderr)
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(sample_manifest(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Created sample manifest: {out}")
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    res = verify_target(Path(args.target))
    if args.json:
        print(json.dumps(res.to_dict(), ensure_ascii=False, indent=2))
    else:
        badge = "OK" if res.ok else "FAIL"
        print(f"[{badge}] ({res.kind}) {res.target}")
        print(f"  detail: {res.detail}")
        print(f"  refs: heads={res.heads_count}, tags={res.tags_count}, preserved={len(res.preserved_refs)}")
        if res.preserved_refs:
            print(f"  preserved_refs: {', '.join(res.preserved_refs)}")
    return 0 if res.ok else 1


def _cmd_restore(args: argparse.Namespace) -> int:
    dest = restore_from_bundle(Path(args.bundle), Path(args.dest), branch=args.branch)
    print(f"Restored repository cleanly -> {dest}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="git-ark",
        description="Anti-deletion, force-push-proof Git mirror, offline .bundle archiver, and append-only backup CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # backup (zero-config one-liner)
    p_backup = sub.add_parser("backup", help="Back up a single Git repository URL with zero config.")
    p_backup.add_argument("url", help="Upstream Git repository URL or local path.")
    p_backup.add_argument("--dir", default="./ark", help="Base directory for repos/ and bundles/ (default: ./ark).")
    p_backup.add_argument("--name", help="Custom local repository name (default: derived from URL).")
    p_backup.add_argument("--recursive-submodules", action="store_true", help="Discover and archive .gitmodules recursively.")
    p_backup.add_argument("--backup-remote", help="Optional generic Git remote URL for append-only mirroring.")
    p_backup.add_argument("--github-owner", help="Optional GitHub username/org to auto-create & push a private backup repo (requires gh CLI).")
    p_backup.add_argument("--private-repo", help="Custom private GitHub repo name (default: backup-<name>).")
    p_backup.add_argument("--ref-drop-threshold", type=float, default=0.5, help="Circuit breaker ratio for upstream ref drops (default: 0.5).")
    p_backup.add_argument("--min-refs-for-drop-check", type=int, default=10, help="Minimum existing refs before ref-drop breaker activates (default: 10).")
    p_backup.add_argument("--dry-run", action="store_true", help="Probe upstream without cloning or writing.")
    p_backup.add_argument("--no-push", action="store_true", help="Skip remote backup push.")
    p_backup.add_argument("--force-bundle", action="store_true", help="Create a new .bundle snapshot even if unchanged.")
    p_backup.add_argument("--allow-ref-drop", action="store_true", help="Override the ref-drop circuit breaker.")
    p_backup.add_argument("--json", action="store_true", help="Print machine-readable JSON result to stdout.")
    p_backup.set_defaults(func=_cmd_backup)

    # sync (manifest batch mode)
    p_sync = sub.add_parser("sync", help="Batch-sync repositories defined in a JSON or TOML manifest.")
    p_sync.add_argument("--config", default="git-ark.json", help="Manifest path (default: git-ark.json).")
    p_sync.add_argument("--repo", action="append", help="Filter by repo name (repeatable).")
    p_sync.add_argument("--dry-run", action="store_true", help="Probe upstreams without writing.")
    p_sync.add_argument("--no-push", action="store_true", help="Skip remote backup pushes.")
    p_sync.add_argument("--force-bundle", action="store_true", help="Force creating fresh .bundle snapshots.")
    p_sync.add_argument("--allow-ref-drop", action="store_true", help="Override the ref-drop circuit breaker.")
    p_sync.add_argument("--json", action="store_true", help="Print machine-readable JSON results to stdout.")
    p_sync.set_defaults(func=_cmd_sync)

    # init
    p_init = sub.add_parser("init", help="Generate a starter git-ark.json manifest.")
    p_init.add_argument("-o", "--output", default="git-ark.json", help="Output path (default: git-ark.json).")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing manifest.")
    p_init.set_defaults(func=_cmd_init)

    # verify
    p_verify = sub.add_parser("verify", help="Verify integrity of a .bundle file or mirrored repository.")
    p_verify.add_argument("target", help="Path to a .bundle file or mirrored repository directory.")
    p_verify.add_argument("--json", action="store_true", help="Print machine-readable JSON result.")
    p_verify.set_defaults(func=_cmd_verify)

    # restore
    p_restore = sub.add_parser("restore", help="Restore a full working repository directly from an offline .bundle.")
    p_restore.add_argument("bundle", help="Path to .bundle file.")
    p_restore.add_argument("dest", help="Destination directory (must not exist or be empty).")
    p_restore.add_argument("--branch", help="Optional branch to check out after restore.")
    p_restore.set_defaults(func=_cmd_restore)

    # version
    p_ver = sub.add_parser("version", help="Print git-ark version.")
    p_ver.set_defaults(func=lambda _a: (print(f"git-ark {__version__}"), 0)[1])

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))
