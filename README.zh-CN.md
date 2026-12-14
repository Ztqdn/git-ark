<div align="center">

# git-ark

**防删库、防强推的 Git 源码镜像、可验证离线 `.bundle` 快照与只追加（Append-Only）备份 CLI 工具。**

[![CI](https://github.com/Ztqdn/git-ark/actions/workflows/ci.yml/badge.svg)](https://github.com/Ztqdn/git-ark/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Ztqdn/git-ark?display_name=tag)](https://github.com/Ztqdn/git-ark/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0%20third--party-2ea44f.svg)](pyproject.toml)

[English](README.md) | 简体中文

</div>

---

## 为什么需要 `git-ark`？

当你长期依赖某个上游开源仓库进行二次开发或自托管时，普通镜像往往在最关键的时刻失效：

- 上游作者**删库或清空分支/标签** -> 下一次 `git fetch --prune` 直接冲毁你的本地备份；
- 上游用 **`git push --force` 重写历史** -> 原提交静默丢失，无法追溯；
- 仓库体积超过 GitHub **2.00 GiB 单次推送上限** -> 普通 `git push` 直接报错失败；
- 你在本地保留了**未提交的二开改动** -> 简单同步脚本报错或覆盖你的代码。

`git-ark` 坚持**严格只追加（Append-Only）**原则，纯 Python 3.10+ 标准库实现（**0 第三方依赖**），跨 Windows / macOS / Linux 开箱即用。

| 核心能力 | `git clone --mirror` | 普通账号备份工具 | **`git-ark`** |
| :--- | :---: | :---: | :---: |
| 拉取前 404 / refs 骤减（>50%）熔断保护 | 无 | 少见 | **支持** |
| 上游强推重写自动留存原提交（`refs/preserved/`） | 无 | 无 | **支持** |
| 严禁 `--prune` 删分支与强覆旧标签 | 需手工 | 不统一 | **强制内置** |
| 原子生成离线 `.bundle` 并跑 `git bundle verify` | 无 | 少见 | **支持** |
| 递归解析 `.gitmodules`（含相对 URL）自动归档 | 无 | 无 | **支持** |
| 保护本地工作区未提交修改不被覆盖 | 不适用 | 不适用 | **支持** |
| >2 GiB 大仓库自动分批推送至私有 GitHub 库 | 无 | 无 | **支持** |
| 零第三方 Python 运行时依赖 | 不适用 | 否 | **是（纯标准库）** |

---

## 10 秒快速上手

仅需本机已有 **Python 3.10+** 与 **`git`**（使用 `--github-owner` 自动建私有库时可选 `gh`）。

### 安装

```bash
# 免安装一行直跑（需 uv）
uvx --from git+https://github.com/Ztqdn/git-ark.git git-ark backup https://github.com/octocat/Hello-World.git

# 或全局安装
pipx install git+https://github.com/Ztqdn/git-ark.git
# uv tool install git+https://github.com/Ztqdn/git-ark.git
# pip install git+https://github.com/Ztqdn/git-ark.git
```

### 常用命令

```bash
# 1. 零配置备份单个仓库（含递归 Submodule）
git-ark backup https://github.com/octocat/Hello-World.git --dir ./ark --recursive-submodules

# 2. 生成多仓清单并批量同步（支持 --json 便于接入 cron / 告警）
git-ark init
git-ark sync --dry-run
git-ark sync --config git-ark.json --json

# 3. 校验 .bundle 快照或镜像仓库完整性
git-ark verify ./ark/bundles/Hello-World/<snapshot>.bundle
git-ark verify ./ark/repos/Hello-World

# 4. 上游删库 404 后，100% 离线从 .bundle 还原完整仓库
git-ark restore ./ark/bundles/Hello-World/<snapshot>.bundle ./restored-repo
```

### 可选：只追加推送至任意远端或私有 GitHub 库

```bash
# 任意 Git 远端（Gitea / GitLab / 自建 SSH / 本地 bare 仓）
git-ark backup https://github.com/org/repo.git --backup-remote ssh://git@nas/backups/repo.git

# 自动在 GitHub 创建私有备份库并只追加推送（若目标库为公开库会强制拦截）
git-ark backup https://github.com/org/repo.git --github-owner 你的用户名
```

---

## 相关文档

- [更新日志 (CHANGELOG)](CHANGELOG.md)
- [贡献指南 (CONTRIBUTING)](CONTRIBUTING.md)
- [安全策略 (SECURITY)](SECURITY.md)
- [MIT 开源协议](LICENSE)

## 本地端到端测试

全部测试均基于真实临时 Git bare 仓库运行（零 Mock）：

```bash
pip install -e ".[dev]"
pytest -v
```
