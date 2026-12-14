# Security Policy

## Supported Versions

| Version | Supported |
| ------- | --------- |
| `0.1.x` | Yes       |

## Security Design Guarantees

- `git-ark` disables interactive credential prompts (`GIT_TERMINAL_PROMPT=0`, `GCM_INTERACTIVE=never`) and never stores tokens or credentials inside repository backups or manifests.
- When pushing via `--github-owner`, `git-ark` checks `isPrivate` before pushing and refuses to push to any public GitHub repository.
- Submodule URLs discovered from `.gitmodules` are cloned with `--no-recurse-submodules` per step to avoid untrusted nested Git hook execution; hooks inside mirrored repositories are never executed by `git-ark`.

## Reporting a Vulnerability

Please report security issues privately via GitHub Security Advisories on this repository instead of opening a public issue:

- Navigate to **Security -> Advisories -> Report a vulnerability** on `https://github.com/Ztqdn/git-ark`.
- Include reproduction steps, affected version, and potential impact.

We aim to acknowledge reports within 72 hours and provide a coordinated fix and release.
