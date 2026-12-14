# git-ark

[English](README.md)

**防删库、防强推的 Git 源码镜像、可验证离线 `.bundle` 快照与只追加（Append-Only）备份 CLI 工具。**

零第三方 Python 依赖（纯 Python 3.10+ 标准库），仅依赖本机 `git`（推私有 GitHub 备份时可选 `gh` CLI）。

---

## 为什么需要 `git-ark`？

普通的 `git clone --mirror` / `git fetch --prune` 在最关键的时候会失效：
- 上游作者**删库、清空分支/标签**，或用 **`git push --force` 重写历史**时，常规镜像任务会在下一次定时同步时直接把你的本地备份冲掉；
- 仓库历史超过 GitHub **2.00 GiB 单次推送上限**时，普通 `git push` 会直接失败；
- 你在本地工作区做过二次开发修改时，普通同步脚本可能报错或破坏工作区。

`git-ark` 将每次备份视为**严格只追加（Append-Only）**：
- **拉取前防删库熔断**：先通过 `git ls-remote` 探测上游，若上游 404 / 不可达 / 0 refs / refs 数量骤减超 50%（可配置），**立刻熔断报错并完整保留本地备份**；
- **防强推历史永久留存**：通过 `git merge-base --is-ancestor` 检测非快进重写，将旧提交永久归档至 `refs/preserved/<时间戳>/<分支名>`（同步打进 `.bundle` 并推至备份远端）；
- **禁用 `--prune` 与 `--force`**：上游删除的分支、旧标签在本地与备份远端均永久保留；
- **原子生成并校验离线 `.bundle` 快照**：每次检测到新提交/标签时生成独立全历史 `.bundle` 并运行 `git bundle verify`，上游彻底 404 后仍可离线一键还原；
- **递归 Submodule 自动归档**：解析 `.gitmodules`（含相对路径 URL）并递归应用同等防删库保护；
- **本地二开工作区保护**：仅当工作区干净且位于默认分支时才执行 `--ff-only`，绝不覆盖你的未提交改动；
- **大仓库（>2 GiB）自动分批推送**：推送到 GitHub 私有备份库时自动拒绝公开仓库，遇到 2 GiB 限制自动按提交顺序分片推送。

---

## 10 秒快速上手

### 安装

```bash
# 免安装直接运行（需 uv）
uvx --from git+https://github.com/Ztqdn/git-ark.git git-ark backup https://github.com/octocat/Hello-World.git

# 或全局安装
pipx install git+https://github.com/Ztqdn/git-ark.git
# 也可使用: uv tool install git+https://github.com/Ztqdn/git-ark.git
```

### 常用命令

```bash
# 1. 零配置备份单个仓库（含递归 submodule）
git-ark backup https://github.com/octocat/Hello-World.git --dir ./ark --recursive-submodules

# 2. 生成多仓库配置并批量同步
git-ark init
git-ark sync --dry-run
git-ark sync --config git-ark.json --json

# 3. 校验 .bundle 快照或镜像仓库完整性
git-ark verify ./ark/bundles/Hello-World/<snapshot>.bundle
git-ark verify ./ark/repos/Hello-World

# 4. 上游删库后离线还原完整可编译仓库
git-ark restore ./ark/bundles/Hello-World/<snapshot>.bundle ./restored-repo
```

### 推送到私有备份远端（可选）

```bash
# 任意 Git 远端（Gitea / GitLab / 自建 SSH / 本地 bare 仓）
git-ark backup https://github.com/org/repo.git --backup-remote ssh://git@nas/backups/repo.git

# 自动在 GitHub 创建私有库并只追加推送（需已登录 gh；若目标库为公开库则强制拦截）
git-ark backup https://github.com/org/repo.git --github-owner 你的GitHub用户名
```

---

## 本地测试

全部测试均基于真实临时 Git bare 仓库端到端验证（零 Mock）：

```bash
pip install -e ".[dev]"
pytest -v
```

## 开源协议

[MIT](LICENSE)
