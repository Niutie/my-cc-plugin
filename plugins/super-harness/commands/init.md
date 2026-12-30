---
description: super-harness 项目 bootstrap — 投递 plugin 资产到 .claude/harness/ + 装 git hooks + 检查并行调度前置条件；若 BMad planning artifacts 已齐则继续从中提取字段填 harness-project-config.yaml（merge 模式；--dry-run 预览；--force 覆盖二次确认）。从 harness-zh 迁移过来的项目也跑这个
argument-hint: '[--dry-run | --force | --merge]'
allowed-tools: Bash, Read, Edit, Write, AskUserQuestion
---

# /super-harness:init — 项目 bootstrap + config 初始化

你是这个 init 的**主 orchestrator**。当用户触发 `/super-harness:init`，按 **§A → §0 → §5** 顺序执行：先把 plugin 资产投递到用户项目（§A），再按 BMad artifacts 是否齐全（§A.5 检测）决定是否进 §0+ 跑 yaml 字段提取流程。

**触发场景**：
1. 新项目装 plugin 后**首次** init（资产未部署 + 可能无 BMad）
2. clone 到全新项目 + 已跑完 BMad（资产未部署 + 完整 BMad）
3. mid-project 启用 harness（资产部分部署 + 部分 yaml 已填 + 完整 BMad）
4. plugin 升级后（**建议改用** `/super-harness:update` —— 只刷资产不动 yaml）
5. 从 harness-zh 迁移过来（项目里已有 `.claude/harness/` 和 `harness-project-config.yaml`）：yaml、tag、sprint 状态都原样沿用；§A.2 的 purge 会清掉 harness-zh 以前复制进 `.claude/commands/` 的命令副本（先备份）。跑完提示用户 `/plugin uninstall harness-zh`，两个 plugin 都往 `.claude/harness/` 写资产，留着旧的会在下次 `/harness-zh:update` 时把资产刷回旧版（harness-zh 0.2.2 起会检测到 super-harness 并拒绝执行，更早的版本不会）

**与流水线（`pipeline.md`）共享的行为契约**：

- **代答政策**：本命令不调度 BMad/codex 子 agent，直接由主 agent 操作文件系统 + 读 BMad markdown + 写 yaml；无 prompt 后缀注入步骤。决策若不显然 → 按 `.claude/harness/answer-policy.md` 自决，不发问。
- **进度可视化**：**全流程只建一个任务**：TaskCreate `Harness Init: <项目根目录名>`（§A.0 启动时建 + in_progress；§0.1 不再新建，只 TaskUpdate 追加 MODE；§5 完成或 §A.7 早结束时 completed）。任务名用项目根目录名（§A.0 时点 `project_display_name` 尚未提取，不可用）。
- **不自动 commit（Q6）**：init 会改 `.gitignore`（§A.3.e）和 yaml，但**不**调 `git add` / `git commit`；§5 报告列出要提交的文件，由 solo-dev review 后自己提交。
- **资产部署幂等**：§A 用 cmp 比较内容；相同则 unchanged，不同则备份后覆盖（沿用 `install_git_hooks.sh` 模式 — 不丢用户本地修改）。
- **yaml 永不被资产投递覆盖**：`harness-project-config.yaml` 若已存在，§A.3 不动它；只在文件缺失时从 template 投放。

---

## A. Plugin Asset Deployment（首部 — 项目资产投递）

### A.0 仓库根检查 + 探测 plugin 安装路径

**第一步：确认当前目录是 git 仓库的根目录。** 后面的脚本对"项目根"的认定并不一致：`deploy_assets.sh`、`read_harness_config.sh` 认当前目录，`install_git_hooks.sh` 认 `git rev-parse --show-toplevel`。在子目录里跑 init，资产会落进子目录，hook 却装在仓库根，之后每条命令都找不到配置。所以在写任何文件之前先检查：

```bash
TOP="$(git rev-parse --show-toplevel 2>/dev/null || true)"
if [ -z "$TOP" ]; then
    echo "REPO_CHECK=not-a-repo PWD=$(pwd -P)"
elif [ "$(cd "$TOP" && pwd -P)" != "$(pwd -P)" ]; then
    echo "REPO_CHECK=subdir TOP=$TOP PWD=$(pwd -P)"
else
    echo "REPO_CHECK=ok TOP=$TOP"
    git rev-parse --verify --quiet HEAD >/dev/null && echo "HAS_COMMITS=yes" || echo "HAS_COMMITS=no"
fi
```

- `REPO_CHECK=ok` → 继续。`HAS_COMMITS` 绑定到上下文，§5 报告要用
- `REPO_CHECK=subdir` → **halt**，什么都不写。告诉用户：「当前目录 `<PWD>` 是仓库 `<TOP>` 的子目录。请在仓库根目录启动 Claude Code 后重跑 `/super-harness:init`」
- `REPO_CHECK=not-a-repo` → **用 `AskUserQuestion` 询问**（不要悄悄 `git init`，用户可能在 scratch 目录）：「当前目录 `<PWD>` 不是 git 仓库。super-harness 依赖 git（pre-commit hook、干净工作树检查、story tag、并行 lane 的 worktree）。是否在这里 `git init`？」
  - **Yes** → 跑 `git init`，记 `HAS_COMMITS=no`，继续
  - **No** → **halt**，什么都不写

**第二步：探测 plugin 安装路径。** 完整发现逻辑（env var → cache scan with semver sort → marketplaces fallback → halt）已抽到
`scripts/discover_plugin_root.sh`，由 init/update/upgrade-deferred-work 共用，避免
三处复制粘贴漂移（v0.1.23 sort -V 修复就是 drift 实证）。但 init 首跑时项目侧还没
部署 helper，所以保留 **2-tier inline bootstrap** 自举（cache 优先 + marketplaces 兜底；
v0.1.29 修复：单 tier 在 fresh install 场景 cache 未 populated 时会 halt）：

```bash
# 1) env var 优先（Claude Code 注入；hooks 必有，commands 不保证 — 试一下）
PLUGIN_ROOT="${CLAUDE_PLUGIN_ROOT:-}"
[ -n "$PLUGIN_ROOT" ] && [ -d "$PLUGIN_ROOT" ] || PLUGIN_ROOT=""

# 2a) cache 扫描（首选 — 按 semver 降序选最高版）
# 注：循环里**必须**用 `command grep`（绕开函数 wrapper）—— v0.1.30 修复：
# 某些 dev env 上 grep 是个 shell function wrapper，pipe 右侧的 while 本身是
# subshell，wrapper 命中"已在子进程→直接 exec"分支会把 while 所在的 subshell
# 整个替换成 grep 进程 → 循环只跑一次就死。`command` 绕过 function lookup。
if [ -z "$PLUGIN_ROOT" ]; then
    PLUGIN_ROOT="$(
        find ~/.claude/plugins/cache -maxdepth 5 -name plugin.json 2>/dev/null | while IFS= read -r manifest; do
            command grep -q '"name":[[:space:]]*"super-harness"' "$manifest" 2>/dev/null || continue
            cand="$(dirname "$(dirname "$manifest")")"
            [ -f "$cand/.orphaned_at" ] && continue
            printf '%s\t%s\n' "$(basename "$cand")" "$cand"
        done | sort -V -r -k1,1 | head -n 1 | cut -f2-
    )"
fi

# 2b) marketplaces 兜底（fresh install / cache 未 populated — Claude Code 可能直接从 marketplaces 跑 plugin）
if [ -z "$PLUGIN_ROOT" ]; then
    PLUGIN_ROOT="$(
        find ~/.claude/plugins/marketplaces -maxdepth 6 -name plugin.json 2>/dev/null | while IFS= read -r manifest; do
            command grep -q '"name":[[:space:]]*"super-harness"' "$manifest" 2>/dev/null || continue
            cand="$(dirname "$(dirname "$manifest")")"
            [ -f "$cand/.orphaned_at" ] && continue
            echo "$cand"
            break
        done
    )"
fi

# 3) 全部 miss → halt（plugin 未装）
if [ -z "$PLUGIN_ROOT" ] || [ ! -d "$PLUGIN_ROOT" ]; then
    cat >&2 <<EOF
ERROR: 无法定位 super-harness plugin 安装目录
       请先：/plugin marketplace add https://github.com/Niutie/my-cc-plugin.git
             /plugin install super-harness@my-cc-plugin
EOF
    exit 1
fi
echo "PLUGIN_ROOT=$PLUGIN_ROOT"
```

**说明**：本节是必要的"最小自举"——helper 脚本本身住在 plugin 内，自己定位自己存在
chicken-and-egg。**2-tier 设计**：cache 命中优先（多版本时按 semver 选最新），cache miss
时回退到 marketplaces/<name>/plugins/<plugin>/（fresh install 或 Claude Code 直接服务
marketplaces 路径的场景）。未来想扩 detection 逻辑只改 `discover_plugin_root.sh` 一份；
init.md / update.md / upgrade-deferred-work.md 三处 bootstrap 维持本同款 2-tier 短版即可。

把 `$PLUGIN_ROOT` 绑定到对话上下文，§A.2 之后所有 cp 用它做源路径。

### A.1 创建项目侧目标目录

```bash
mkdir -p .claude/harness/{scripts,prompts,conventions,prompt-suffixes,git-hooks}
```

### A.2 资产投递（cmp + backup + overwrite 幂等）

**Source → Dest 配对表**：

| Plugin source | Project dest |
|---|---|
| `$PLUGIN_ROOT/pipeline.md` | `.claude/harness/pipeline.md`（单条 story 流水线手册，run-inline / run / worker 都读它） |
| `$PLUGIN_ROOT/architecture.md` | `.claude/harness/architecture.md` |
| `$PLUGIN_ROOT/architecture-parallel.md` | `.claude/harness/architecture-parallel.md` |
| `$PLUGIN_ROOT/answer-policy.md` | `.claude/harness/answer-policy.md` |
| `$PLUGIN_ROOT/changelog.md` | `.claude/harness/changelog.md` |
| `$PLUGIN_ROOT/scripts/*` | `.claude/harness/scripts/`（含并行调度 CLI `superh.py`） |
| `$PLUGIN_ROOT/prompts/*` | `.claude/harness/prompts/`（worker / 合流冲突子 agent 的 prompt 模板） |
| `$PLUGIN_ROOT/conventions/*` | `.claude/harness/conventions/` |
| `$PLUGIN_ROOT/prompt-suffixes/*` | `.claude/harness/prompt-suffixes/` |
| `$PLUGIN_ROOT/git-hooks/*` | `.claude/harness/git-hooks/` |
| `$PLUGIN_ROOT/templates/*` | `.claude/harness/templates/` |
| `$PLUGIN_ROOT/templates/parallel.yaml` | `.claude/harness/parallel.yaml`（**仅当不存在**；项目里有 super-harness 0.1.0 的 `.claude/super-harness/config.yaml` 时改为原样搬过来，stderr 打一行 `migrated:`；不进 manifest，之后任何部署都不覆盖、不 purge） |

slash 命令**不**复制进项目的 `.claude/commands/`：它们由 plugin 直接提供（`/super-harness:*`）。harness-zh 以前会复制，项目里因此多出 `/run`、`/init`、`/update` 这类不带命名空间的项目级命令，容易和 Claude Code 内置命令或其他 plugin 撞名。

（`prompt-templates/` 已停止分发 — 4 个模板停留在 pre-schema-v1 语义且无任何运行时引用；
老项目残留副本由 update 的 manifest purge 清理。）

**单文件投递逻辑**：完整 cmp+backup+overwrite 实现住在 `scripts/deploy_assets.sh`，
init/update 共用。init 首跑时项目侧还没部署副本，所以从 plugin 源直接调：

```bash
# init 也开 DEPLOY_PURGE=1：全新项目没有旧 manifest，purge 自动跳过；从 harness-zh
# 迁移过来的项目有旧 manifest，其中的 .claude/commands/*.md 副本会被备份后删除。
# manifest 之外的文件（用户自己的命令、其他 plugin 的文件）永远不碰。
SUMMARY="$(DEPLOY_PURGE=1 bash "$PLUGIN_ROOT/scripts/deploy_assets.sh" "$PLUGIN_ROOT" "$PWD")"
DEPLOY_EXIT=$?
echo "DEPLOY_EXIT=$DEPLOY_EXIT"
echo "$SUMMARY"
# 例：deploy: installed=69 unchanged=0 updated=0 purged=0
```

**退出码硬规则**：`DEPLOY_EXIT ≠ 0` **或** summary 含 `FAILED=` → **halt**（§6 条款 5；与
update.md §7.2 同款）：报告已部署计数 + deploy stderr verbatim，**不**进 §A.3 ——
资产部分缺失时继续走，后续对 `.claude/harness/scripts/*.sh` 的调用会在离根因很远的
地方接连失败（deploy_assets.sh 契约：任一失败 exit 2 + manifest 不写入）。

deploy_assets.sh 自身的状态语义：
- `installed=N` — 新增到项目侧（dst 之前不存在）
- `unchanged=M` — 内容相同，跳过（cmp -s 命中）
- `updated=K` — dst 已有但与 src 不同；先备份到 `.claude/harness/.backup/<TS>/<原路径>` 再覆盖
- `purged=P` — 删除项目侧的"plugin 已不存在"孤儿（全新项目恒为 0；从 harness-zh 迁移时通常是旧的 `.claude/commands/*.md` 副本），同样先备份到 `.claude/harness/.backup/<TS>/<原路径>`

备份统一放在 `.claude/harness/.backup/<TS>/` 下（0.3.1 起；更早版本写在文件旁边的 `<file>.bak.<TS>`），这个目录被 §A.3.e 写入的 `.gitignore` 规则覆盖，不会弄脏工作树。

把 summary 绑定上下文，§A.6 报告时引用。**solo-dev 看到 `updated=K > 0` 时**应该
在 §A.6 后对比 `.claude/harness/.backup/<TS>/` 里的旧文件，确认没丢自己的本地改动。

### A.3 投放 yaml（仅当不存在 — 永不覆盖既有 yaml）

```bash
YAML_DST=".claude/harness/harness-project-config.yaml"
if [ ! -f "$YAML_DST" ]; then
    cp "$PLUGIN_ROOT/templates/harness-project-config.yaml.template" "$YAML_DST"
    YAML_BOOTSTRAPPED=1
else
    YAML_BOOTSTRAPPED=0
fi
echo "YAML_BOOTSTRAPPED=$YAML_BOOTSTRAPPED"
```

**绝对不能**覆盖既有 yaml — 含 solo-dev 已填的项目字段（mid-project / 升级场景必须 preserve）。

### A.3.a artifacts_root 对齐 BMad 配置（仅当 yaml 未填）

运行时所有脚本（sprint-status、deferred-work、提交、并行调度）都按 yaml 的 `artifacts_root` 找文件；BMad 自己按 `_bmad/bmm/config.yaml` 的 `implementation_artifacts` 写文件。两者不一致时，harness 会去错误的目录找 sprint-status.yaml。项目改过 BMad 输出目录、yaml 又还没填 `artifacts_root` 时，在这里先补上，后面 §A.3.b 等步骤才能用对路径：

```bash
PRE_JSON="$(bash .claude/harness/scripts/run_sprint_init_check_prereq.sh --root "$PWD" 2>/dev/null | head -1)"
printf '%s' "$PRE_JSON" | python3 -c '
import json, sys
d = json.loads(sys.stdin.read() or "{}")
print("BMAD_IMPL_DIR=" + (d.get("implementation_dir", "") if d.get("implementation_source") == "bmad-config" else ""))'
echo "CUR_ARTIFACTS_ROOT=$(python3 .claude/harness/scripts/harness_config.py --get artifacts_root --quiet)"
```

- `BMAD_IMPL_DIR` 非空、不以 `/` 开头、`CUR_ARTIFACTS_ROOT` 为空 → 用 Edit 工具把 yaml 的 `artifacts_root: ''` 改成 `artifacts_root: '<BMAD_IMPL_DIR>'`（这是 §4 之前唯一提前写的字段，因为后面每一步都从它推导路径），§A.6 报告里注明
- `BMAD_IMPL_DIR` 和 `CUR_ARTIFACTS_ROOT` 都非空且不同 → 不改，§A.6 报告里出一行 WARN，请用户确认哪个才对
- 其他情况 → 不动

### A.3.b 投放 deferred-work.md 骨架（仅当文件不存在；6.x 还要求父目录存在）

```bash
# DW_DST 与运行时工具链（grep_deferred_buckets / lint / 无参 detector）同源：
# read_harness_config.sh 从 yaml artifacts_root 派生路径；yaml 缺失 / artifacts_root
# 未填时脚本自带 fallback 回落默认 _bmad-output/implementation-artifacts（stderr
# WARN，行为内建），不必自己写 if。§A.2 已投递脚本，此处可直接 source。
source .claude/harness/scripts/read_harness_config.sh
DW_DST="$HARNESS_DEFERRED_WORK_PATH"
DW_DIR="$(dirname "$DW_DST")"
DW_BOOTSTRAPPED=0
# BMad 7.x 不建这个目录（产物在 ticket 树里），由 init 建；缺了它每条 story 都会停在 B0
[ -f _bmad/method/scripts/tickets.py ] && mkdir -p "$DW_DIR"
if [ -d "$DW_DIR" ] && [ ! -f "$DW_DST" ]; then
    cp "$PLUGIN_ROOT/templates/deferred-work.md.template" "$DW_DST"
    DW_BOOTSTRAPPED=1
fi
echo "DW_BOOTSTRAPPED=$DW_BOOTSTRAPPED DW_DST=$DW_DST"
```

`deferred-work.md` 是 schema v1 强约束文件（pre-commit gate ② 拒绝任何 4-tag
头不规范的 FU bullet）。给 dev / review agent 一个 known-good 起点，避免
它们凭印象造一份违规 placeholder（典型症状：bullet 用 `[severity:medium]`
这种非 schema v1 tag，被 gate ② 整批拒）。

**前提（6.x）**：artifacts 目录（即上块的 `$DW_DIR` — yaml `artifacts_root` 派生，
缺省时为 `_bmad-output/implementation-artifacts/`）必须已存在（一般由 BMad
planning 阶段产 `sprint-status.yaml` 时建出）。父目录缺失时跳过——本 init
不主动创建 BMad 输出目录。7.x 没有这一步产物，目录由上块建。

**绝对不能**覆盖既有 `deferred-work.md`（可能含已写入的 FU）。

### A.3.c deferred-work schema 检测 → 三档分支（仅当文件 pre-existed）

半路接入项目场景：用户在已有 `deferred-work.md` 的项目上首次跑 `/super-harness:init`。
历史 FU 条目可能不符合 schema v1（无 4-tag 头 / 含 inline `Resolved by Story` 后缀
/ 含 `FU-RETRO-*` 命名空间）。这些条目本身**不**触发 pre-commit gate ②（gate 只
扫新增行），但会让：
  - dev / review / spec-author agent 周围 mimic legacy 格式 → 写新条目时触发 gate ②
  - `grep_deferred_buckets.sh` 等工具看不见 legacy 条目 → §1 总账失真 → cross-story
    trigger 漏 surface

**仅当 §A.3.b 块尾输出 `DW_BOOTSTRAPPED=0`**（即文件 pre-existed）才执行下面代码块。
新 bootstrap 出来的模板天然 v1，跳过本节（进节与否由主 agent 按 §A.3.b 的 echo 输出
判断 — Bash 调用间 shell 变量不持久，不要依赖块内 if 守卫）。

```bash
# DW_DST：用 §A.3.b 块尾 echo 出的字面路径代入 —— 与运行时工具链同源
# （yaml artifacts_root 派生，yaml 缺省时即默认路径）。显式传参给 detector
# 确保与 §A.3.b 锚定同一文件；detector 无参时也走同一 yaml 派生路径，
# 传参只为消除跨 Bash 调用的字面歧义。
DW_DST="<§A.3.b 块尾 echo 的 DW_DST 字面值>"
DETECT_JSON="$(bash .claude/harness/scripts/detect_deferred_work_schema.sh "$DW_DST")"
DETECT_EXIT=$?
echo "DETECT_EXIT=$DETECT_EXIT"
printf '%s\n' "$DETECT_JSON"
```

按 detector JSON `classification` 字段分支：

| classification | 含义 | 行为 |
|---|---|---|
| `pristine` | 文件存在但无 FU bullet（多为 plugin 之前手工建的占位） | emit OK 一行（"deferred-work.md schema v1 ready (0 FUs)"），不询问，不改 mode |
| `v1_clean` | `fu_total > 0` 且 ≥95% 条目带 4-tag 头 | emit OK 一行（"deferred-work.md schema v1 conformant (M/N FUs tagged)"），不询问，不改 mode |
| `mixed` / `legacy` | 含 legacy 条目 | **走交互三档** ↓ |

#### A.3.c.i `mixed` / `legacy` 交互三档

先 emit 现状报告（数据来自 detector JSON；注意 `v1_pct` 是 **0-1 小数**，渲染时
**×100 保留 1 位小数**再拼 `%` — 与 upgrade-deferred-work.md §2 的
`round(v1_pct*100,1)` 同口径）：

```
⚠️ deferred-work.md 检测到 schema v1 不一致：
   - 总条目：${fu_total}
   - schema v1 4-tag 已标：${fu_v1}（${v1_pct×100}%）
   - legacy 4-tag 缺失：${fu_legacy_head}
   - legacy inline `Resolved by Story` 后缀：${fu_legacy_inline_resolved}
   - FU-RETRO-* 命名空间（schema v1 §3.2 禁止）：${fu_retro_namespace}

历史条目本身不阻 commit（pre-commit gate ② 只扫新增行），但会让 §1 总账数据失真 +
agent 周围 mimic legacy 格式时触发 gate。需要 solo-dev 决定如何处理。
```

然后用 `AskUserQuestion`（**单选**，header `DW migration`）：

> **A) Advisory 共存（推荐）** — 历史条目原样保留；将
> `harness-project-config.yaml: deferred_work_mode` 设 `advisory`；§1 总账数据按"v1
> 子集"解读；新增 FU 仍按 schema v1 写（gate ② 强制）。零迁移成本，半路接入最少打断。
>
> **B) Archive + greenfield** — `mv deferred-work.md` 到同目录
> `deferred-work.legacy-pre-schema-v1.md`，从
> plugin 模板重新 bootstrap 一份空白 schema v1 deferred-work.md；legacy 文件留作 grep
> / 人工反查兜底。新 §1 总账从 0 起，cross-story trigger 完全靠新 FU。
>
> **C) Backfill 升级（手工兜底）** — 维持现状；emit 一份手工 backfill 指南（按 schema
> §5 Pass 1 + Pass 2）；solo-dev 自己用 LLM 单批改写后 commit。Plugin v0.1.13 暂未
> shipped 全自动 backfill 工具，本档仅给指南。

按用户选择执行：

##### 选 A）Advisory 共存

```bash
YAML_DST=".claude/harness/harness-project-config.yaml"
# 替换 deferred_work_mode 字段（仅当模板字段已存在；新部署 yaml 必含此字段）
if grep -qE "^deferred_work_mode:" "$YAML_DST"; then
    sed -i.bak -E "s/^deferred_work_mode:.*$/deferred_work_mode: 'advisory'/" "$YAML_DST"
    rm -f "$YAML_DST.bak"
else
    # 旧 yaml（plugin 升级前装的）缺字段，append 之
    printf '\n# %s\ndeferred_work_mode: %s\n' \
        "Added by /super-harness:init §A.3.c on $(date +%Y-%m-%d)" \
        "'advisory'" >> "$YAML_DST"
fi
DW_MODE_RESULT="advisory（半路接入共存模式）"
echo "DW_MODE_RESULT=$DW_MODE_RESULT"
```

emit OK：

```
✅ deferred_work_mode = advisory
   - §1 总账 / grep 工具按 v1-tagged 子集口径输出
   - 新增 FU 仍受 pre-commit gate ② 强制（gate 行为不变）
   - 想升级到 strict：/super-harness:upgrade-deferred-work
```

##### 选 B）Archive + greenfield

```bash
# DW_DIR / DW_DST 与 §A.3.b 同源派生（跨 Bash 调用变量不持久，块内重新 source —
# yaml artifacts_root 派生，yaml 缺省时即默认路径，与运行时工具链同源）；
# PLUGIN_ROOT 用 §A.0 块尾 echo 出的字面路径代入
source .claude/harness/scripts/read_harness_config.sh
DW_DST="$HARNESS_DEFERRED_WORK_PATH"
DW_DIR="$(dirname "$DW_DST")"
ARCHIVE_PATH="$DW_DIR/deferred-work.legacy-pre-schema-v1.md"
if [ -f "$ARCHIVE_PATH" ]; then
    # 防覆盖：上次也跑过本流程？追加时间戳后缀
    ARCHIVE_PATH="$DW_DIR/deferred-work.legacy-pre-schema-v1.$(date +%Y%m%d-%H%M%S).md"
fi
mv "$DW_DST" "$ARCHIVE_PATH" || { echo "ERROR: 归档 mv 失败（${DW_DST} → ${ARCHIVE_PATH}）— 未做任何修改，终止本分支" >&2; exit 1; }
cp "$PLUGIN_ROOT/templates/deferred-work.md.template" "$DW_DST"
DW_MODE_RESULT="strict（archive + greenfield；legacy 移至 $(basename "$ARCHIVE_PATH")）"
echo "ARCHIVE_PATH=$ARCHIVE_PATH"
echo "DW_MODE_RESULT=$DW_MODE_RESULT"
```

`deferred_work_mode` **保持** `strict`（greenfield 后新文件 100% v1 conformant）。
emit OK：

```
✅ deferred-work.md 已 greenfield（schema v1 空白模板）
   - 历史已归档：${ARCHIVE_PATH}
   - 后续可 grep 兼容文件做 cross-story 反查；不进 §1 总账
   - deferred_work_mode 保持 strict
```

##### 选 C）Backfill 手工指南

不改文件。emit 指南块：

```
ℹ️ 维持现状。Backfill 路径（手工）：
   1. 阅读 .claude/harness/conventions/deferred-work-schema.md §5（回填策略）
   2. Pass 1（机器辅助 ~80%）：用 LLM 单批改写历史段，按 §2.1 4-tag 头格式标
      - inline `Resolved by Story X.Y` → status:resolved + 历史 audit log 子项
      - inline `Partial resolution by Story X.Y` → status:partial
      - 无 inline 标记 → status:pending（trigger story 未 done）/ needs-review（done 但无证据）
      - bucket / target / source 按 §3 推断
   3. Pass 2（人工兜底 ~20%）：FU-RETRO-* 移至 sprint-status.yaml.retro_action_items；
      bucket 歧义 / 跨 epic 联动手工拍板
   4. Pass 3（验证）：bash .claude/harness/scripts/grep_deferred_buckets.sh 看新 §1 总账

   完成 backfill 后：跑 /super-harness:upgrade-deferred-work 复测；通过则
   deferred_work_mode 自动从 advisory 升回 strict。

   现阶段 mode 暂保持 strict（用户未选择切 advisory）；如想暂时降级避免 §1 总账噪音，
   后续可手编 yaml 或重跑本命令选 A。
```

`DW_MODE_RESULT="strict（用户选 C — 待手工 backfill）"`

#### A.3.c.ii pristine / v1_clean / detection 失败

- `pristine` / `v1_clean` → `DW_MODE_RESULT="strict（${classification}）"`，不询问
- `DETECT_EXIT=2`（detector 报文件丢失）→ 不可能进本节（§A.3.b 已 bootstrap 或 skip）；
  如真的发生 emit WARN + 跳过，不 halt
- detector 进程崩溃（exit 非 0/2）→ emit WARN + 设 `DW_MODE_RESULT="unknown — detector failed"`

把 `$DW_MODE_RESULT` 绑定到上下文，§A.6 报告时引用。

### A.3.d harness residue 检测（advisory only — v0.1.26+ 已退役自动迁移）

> **历史背景**：v0.1.14 - 0.1.25 期间 plugin 维护方反馈走 `.claude/harness/upstream-feedback.md`
> 通道：retro skill 把 `category: harness` 类 action items 分流到该文件，半路接入的
> 项目用 `extract_harness_feedback.sh` 把历史残余从 sprint-status.yaml 批迁过去。
> v0.1.26 起该通道**整体退役**：所有 plugin 反馈一律走新命令 `/super-harness:report-issue`
> 自动收集上下文 + gh CLI 直提到 https://github.com/Niutie/my-cc-plugin/issues。
> `extract_harness_feedback.sh` / `detect_harness_residue.sh` / `templates/upstream-feedback.md.template`
> 已删；retro skill 不再分流（详 `.claude/harness/prompt-suffixes/bmad-retrospective-suffix.md`）。

本节因此简化为**纯 advisory**：仅检测 sprint-status.yaml 内是否还有遗留的 `category: harness`
条目（v0.1.25 及更早版本写入；v0.1.26 起新 retro 不再产出此类条目），有则提示用户用
`/super-harness:report-issue` 把还想反馈的项目逐条提为 issue。**不**自动改 yaml、**不**调任何脚本。

```bash
# 路径按 yaml artifacts_root 派生（§A.3.a 已和 BMad 配置对齐），不写死 _bmad-output/
source .claude/harness/scripts/read_harness_config.sh
SS_PATH="$HARNESS_SPRINT_STATUS_PATH"
HR_RESULT="skipped — no sprint-status.yaml"
if [ -f "$SS_PATH" ]; then
    # 用 grep 简单计数：retro_action_items 块内 "category: harness" 行数
    HR_LEGACY_COUNT="$(awk '
      /^retro_action_items:/ { in_block=1; next }
      in_block && /^[^[:space:]#]/ { in_block=0 }
      in_block && /^[[:space:]]+category:[[:space:]]*['\''"]?harness['\''"]?[[:space:]]*$/ { c++ }
      END { print c+0 }
    ' "$SS_PATH")"
    HR_RESULT="clean (0 legacy harness entries)"
    if [ "${HR_LEGACY_COUNT:-0}" -gt 0 ]; then
        echo "ℹ️  sprint-status.yaml.retro_action_items 内发现 ${HR_LEGACY_COUNT} 条 legacy"
        echo "    category:harness 条目（v0.1.25 及更早 retro 产出；v0.1.26 已退役自动迁移）。"
        echo
        echo "    如想给 plugin 作者反馈，跑：/super-harness:report-issue"
        echo "    （会自动收集 plugin 版本 / 当前 sprint+story 状态 / 近期 commits 等上下文 +"
        echo "     用 gh CLI 直提到 https://github.com/Niutie/my-cc-plugin/issues）"
        echo
        echo "    这些 legacy 条目可留在 yaml 不动 — check_retro_action_items.sh 对"
        echo "    category:harness pending 仅 stderr WARN，不阻 commit。"
        HR_RESULT="advisory — ${HR_LEGACY_COUNT} legacy harness entries (use /super-harness:report-issue to file)"
    fi
fi
echo "HR_RESULT=$HR_RESULT"
```

把 `$HR_RESULT` 绑定到上下文，§A.6 报告时引用。**本节绝不交互、绝不改文件**。

### A.3.e git 跟踪策略：写 .gitignore

super-harness 的约定（0.3.1 起）：`.claude/harness/` 下部署进来的资产**不入库**（它们是 plugin 的副本，每次 `/super-harness:update` 都会刷新），用户自己编辑的两份配置**入库**。对应三行 `.gitignore`：

```
/.claude/harness/*
!/.claude/harness/harness-project-config.yaml
!/.claude/harness/parallel.yaml
```

super-harness 不往 `.claude/harness/` 以外放任何文件（slash 命令由 plugin 直接提供，不复制进 `.claude/commands/`），所以这三行覆盖了全部部署文件、`.deploy-manifest.txt` 和 `.backup/`。

```bash
bash .claude/harness/scripts/ensure_gitignore.sh "$PWD"
echo "GITIGNORE_EXIT=$?"
```

脚本是幂等的：只追加缺的行，`.gitignore` 不存在就新建；≤ 0.3.0 的 `superh.py doctor` 曾建议加的 `/.claude/harness` 那一行会被删掉并输出 `GITIGNORE_REPLACED=`（它忽略的是整个目录，git 无法再把目录里的两份配置加回来）。按输出处理：

- `GITIGNORE_STATUS=added` / `unchanged` → §A.6 报告里写一行，`added` 时列出 `GITIGNORE_ADDED=` 的内容
- `GITIGNORE_CONFLICT=<配置> <- <来源>` → 另有更宽的规则（例如 `.claude/`、全局 excludes）把配置也忽略了。原样告诉用户，请用户自己改那条规则；你不要改
- `GITIGNORE_TRACKED_ASSETS=<N>` + `GITIGNORE_UNTRACK_HINT=<命令>` → 项目以前把部署文件整个提交过，忽略规则对已跟踪文件不生效，以后每次 update 都会改动它们。把命令原样转告用户，由用户决定是否执行；你不要执行
- `GITIGNORE_EXIT ≠ 0` → WARN（贴 stderr），不 halt；§5 报告里请用户手工加上面三行

本节只改 `.gitignore`，不 `git add`、不提交（提交由 §5 引导用户做）。

### A.4 装 git hooks

§A.0 已经保证当前目录是 git 仓库根目录，直接跑 installer：

```bash
bash .claude/harness/scripts/install_git_hooks.sh
HOOKS_EXIT=$?
echo "HOOKS_EXIT=$HOOKS_EXIT"
```

按退出码处理（installer 退出码语义：`0` 成功；`3` = 良性拒装（`core.hooksPath` 已自定义，或目标位置已有项目自己的 hook）；其他非 0 = 真实安装失败）：
- `HOOKS_EXIT=0` → 继续
- `HOOKS_EXIT=3`（用户已设 `core.hooksPath`，installer 拒装避免 silent no-op；或 `.git/hooks/` 里已有项目自己的同名 hook，例如 pre-commit 框架写的，installer 不覆盖，免得原有检查失效 — 都是良性）→ 把 installer 的 stderr verbatim 贴给用户作 **WARN**（`REFUSED:` 段里有串接办法和 `HARNESS_HOOK_FORCE=1` 覆盖办法，由用户选），**不 halt**（资产已部署，hook 拒装不阻断主流程；solo-dev 看 WARN 自决）
- 其他非 0（含 `1` — hook 源目录缺失 / cp、chmod 权限失败等真实安装失败）→ **WARN**（贴 stderr verbatim）+ 引导 solo-dev 自查：`.claude/harness/git-hooks/` 是否完整、目标 hooks 目录权限、磁盘空间；修好后手工重跑 `bash .claude/harness/scripts/install_git_hooks.sh`。**init 对 hook 安装保持 advisory，不 halt**（与 update §7.3 的 halt 规则不同 — init 首跑资产已落地，hook 可事后补装）

### A.4.a codex 可用性探测（advisory — v0.1.28+；不阻 init）

v0.1.28 起 codex 是**可选**依赖（plugin.json 不再声明硬 dep）。在 init 当下跑一次 cheap probe（不调 codex，不烧 quota），让 solo-dev 第一时间知道：

- 流水线的外部 codex review（B2）现在能不能跑（codex 已装 → 正常对抗式 review；codex 缺 → 自动 skip 留 marker，之后 `/super-harness:codex-catchup` 补跑）。项目已在 `_bmad/custom/bmad-build-auto.toml` 把 codex 挂成 review layer 时，B2 不跑，codex 在 bmad-build-auto 内部执行，本探测仍然有用（那一层同样依赖 codex-in-cc）
- 不可用时 surfacing 具体的安装命令（避免用户跑了几条 story 才发现 codex review 全 skip）

```bash
CODEX_JSON="$(bash .claude/harness/scripts/check_codex_availability.sh)"
CODEX_AVAILABLE="$(printf '%s' "$CODEX_JSON" | python3 -c 'import sys,json; print(json.loads(sys.stdin.read()).get("available", False))')"
CODEX_REASON="$(printf '%s' "$CODEX_JSON" | python3 -c 'import sys,json; print(json.loads(sys.stdin.read()).get("reason", "unknown"))')"
echo "CODEX_AVAILABLE=$CODEX_AVAILABLE CODEX_REASON=$CODEX_REASON"
printf 'CODEX_JSON=%s\n' "$CODEX_JSON"
```

按结果绑定 `$CODEX_RESULT`（§A.6 报告引用）：

| `CODEX_AVAILABLE` | `CODEX_REASON` | `$CODEX_RESULT` |
|---|---|---|
| `True` | `ok` | `available — codex review will run normally` |
| `False` | `not_installed` | `not installed — codex review will auto-skip + leave marker; install: /plugin marketplace add openai/codex-plugin-cc && /plugin install codex@openai-codex; then /super-harness:codex-catchup to replay markers` |
| 其它 | — | `unknown — codex probe returned unexpected JSON; see ${CODEX_JSON} verbatim` |

**绝不 halt**：codex 是 optional dependency，缺席是合法状态。本节只填 `$CODEX_RESULT` 供 §A.6 引用，不做任何修复动作、不交互、不改文件。

### A.4.b BMad 运行条件探测（advisory — v0.2.0+；不阻 init）

harness-zh 0.2.0 起每条 story 由 `bmad-build-auto`（BMad ≥ 6.11）跑完，它依赖 `uv`、`_bmad/scripts/render_skill.py` 和嵌套子 agent。`/super-harness:run-inline` 和 `/super-harness:run` 启动时都会硬检查同一组条件；init 这里先跑一次，让 solo-dev 在开跑前就知道缺什么：

```bash
BMAD_RT_OUT="$(bash .claude/harness/scripts/check_bmad_runtime.sh 2>&1)"
echo "$BMAD_RT_OUT"
```

按 `STATUS=` 绑定 `$BMAD_RUNTIME_RESULT`（§A.6 引用）：`ok` → `ready (BMad <BMAD_VERSION>, codex in build: <CODEX_IN_BUILD>)`；`fail` → `NOT ready — <每行 REMEDIATION= 原文>`。项目还没装 BMad 时这里必然 fail，属正常，§A.7 会引导安装。**不 halt、不修复、不改文件。**

### A.4.c 并行调度前置检查（advisory；不阻 init）

`/super-harness:run`（多路并行）比 `/super-harness:run-inline` 多三项要求。这里只检查、报告，缺了也不影响 init，也不影响 run-inline：

| 项 | 检查方式 | 不满足时 |
|---|---|---|
| git ≥ 2.38 | `git --version`（合流用到 `rebase --update-refs`） | 报告：升级 git 之前只能用 run-inline |
| claude CLI | `command -v claude`（worker 是 headless `claude -p` 进程） | 报告：装好之前只能用 run-inline |
| lane 基建 | `python3 .claude/harness/scripts/superh.py doctor`（只读） | 有 `WARN=` 行（0.1.0 的旧目录 `.claude/super-harness/` 还在）时原样转告用户，由用户确认新配置后自己删。`STATUS=attention` 时按行处理：`COMMIT=` 行是两份配置还没提交，init 刚跑完时必然出现，§5 的提交步骤会解决，只需在报告里说明；`.claude/harness` 相关的 `GITIGNORE=` 行 §A.3.e 已经写好（还出现说明 §A.3.e 失败或有冲突，按 §A.3.e 的输出转告）；其余 `PROBLEM=` / `GITIGNORE=`（例如 `_bmad`、`.claude/skills`）原样告诉用户：这些路径复制或软链进 lane 后会让 lane 变脏，worker 无法启动，请用户自己决定是提交它们还是把给出的行加进 `.gitignore`。这些行你不要自己加，也不要改 `.git/info/exclude` |

sprint-status.yaml 已存在时，先跑 `python3 .claude/harness/scripts/sprint-status.py flatten-deps --check`：退出码 3 说明 `development_status` 里有多行块写法，BMad 6.12.4 自己的 `sprint_plan.py` 和 retrospective 脚本处理不了（issue #14）。告诉用户一行，`run` / `run-inline` 启动时工作区干净就会自动改写并提交（依赖挪到顶层 `story_dependencies`），也可以现在手动跑 `sprint-status.py flatten-deps`。init 不改这个文件。

再跑 `python3 .claude/harness/scripts/superh.py plan --json`，统计未完成的 story 里有多少条声明了依赖（`deps` 不为 null）：

- 一条都没有：在默认的 `no_deps_policy: serial` 下，`/super-harness:run` 一次只跑一路。给用户三个办法：在 sprint-status.yaml 顶层的 `story_dependencies` 里补（推荐，写法见 README「让 story 能并行」）；在 `.claude/harness/parallel.yaml` 的 `deps_overrides` 里补；或者把 `no_deps_policy` 改成 `epic-parallel`（同一 epic 内全部视为独立，冲突交给合流阶段处理）。
- 有一部分：列出有多少条现在就能并行（`state = ready`）。

结果汇成一行 `$PARALLEL_RESULT` 供 §A.6 引用，例如 `ready (git 2.43, claude CLI ok, doctor ok, 3/12 stories declare depends_on)` 或 `run-inline only — git 2.34 < 2.38`。

### A.5 BMad artifacts 检测 → 流程分叉

**单一权威源：调 `run_sprint_init_check_prereq.sh` helper 脚本**，根据 exit code + JSON stdout 决定流程。**不要**自己 inline 重写检测逻辑或按文件名直觉判断。单文件、BMad 6.12+ 运行目录、sharded 三种布局都由 helper 识别。

```bash
HELPER_OUT="$(bash .claude/harness/scripts/run_sprint_init_check_prereq.sh --root "$PWD" 2>&1)"
HELPER_EXIT=$?

# Helper stdout 第一行是 JSON：{"all_present": bool, "missing_planning": [...], "missing_sprint_status": bool, "optional_missing": [...],
#   "planning_dir": "<相对路径>", "implementation_dir": "<相对路径>", "planning_source": ..., "implementation_source": ...,
#   "prd_path": ..., "prd_form": ..., "architecture_path": ..., "architecture_form": ...,
#   "product_brief_path": ..., "product_brief_form": ...}
HELPER_JSON="$(printf '%s\n' "$HELPER_OUT" | grep -m1 '^{')"
# Helper stderr 含人类可读引导（命令名 + 路径建议）
HELPER_GUIDANCE="$(printf '%s\n' "$HELPER_OUT" | grep -vE '^{' | grep -vE '^$')"

# 块尾输出全部后续消费的状态（分支表 / §A.7 引用 — 跨 Bash 调用不可依赖 shell 变量）
echo "HELPER_EXIT=$HELPER_EXIT"
printf '%s\n' "$HELPER_JSON"
printf '%s\n' "$HELPER_GUIDANCE"
```

**按 HELPER_EXIT 分支**（与 helper 脚本退出码契约一致）：

| HELPER_EXIT | 含义 | 行为 |
|---|---|---|
| `0` | 3 必需产物都齐（product-brief 可能缺 → optional_missing 字段） | `BMAD_READY=1` → 走 §A.7 "BMAD ready" 分支进 §0+ |
| `2` | prd / architecture **必需** planning 缺失 | `BMAD_READY=0` → 走 §A.7 "early-exit" 分支 |
| `3` | sprint-status.yaml 缺失 | `BMAD_READY=0` → 走 §A.7 "early-exit" 分支 |
| 其他 | helper 异常（参数错误 / 内部 bug） | **halt** + 报告 exit code + HELPER_OUT verbatim |

**BMad 7.x**（helper JSON 有 `"bmad_major": 7`）：必需项只有一条，active initiative 读得出来并且里面有带编号的 story，不满足时退出码是 3。规划文档在 initiative 目录里找，`prd_path` 没有 PRD 时退回 initiative 文件（`prd_form` 是 `initiative`，§2 照它提取），architecture 和 brief 缺了进 `optional_missing`，对应字段按「没有来源」处理。下表和「产物目录」一段只讲 6.x。

**3 类必需产物 + 1 类可选产物的接受形式**（与 helper 脚本内逻辑一致；本表仅供 LLM 理解，**不要**用于绕过 helper 自己判断）。每项按表里从左到右的顺序认，先命中的算数：

| # | 概念产物 | 必需性 | single（单文件） | run-folder（BMad 6.12+ 运行目录） | sharded（旧版 `bmad-shard-doc`） |
|---|---|---|---|---|---|
| 1 | prd | **必需** | `prd.md` | `prds/prd-<项目>-<日期>/prd.md` | `prd/` |
| 2 | architecture | **必需** | `architecture.md` | `architecture/architecture-<项目>-<日期>/ARCHITECTURE-SPINE.md` | `architecture/`，目录下要直接有 `.md` 文件 |
| 3 | sprint-status | **必需** | `<implementation_dir>/sprint-status.yaml` | — | — |
| 4 | product-brief | **可选**（缺则 §2 字段 1/15 用 PRD 兜底；进 optional_missing 数组） | `product-brief*.md`（glob，上游会带项目名后缀） | `briefs/brief-<项目>-<日期>/brief.md` | — |

运行目录的位置不写死：helper 读 `bmad-prd`、`bmad-architecture`、`bmad-product-brief` 三个 skill 的 `<x>_output_path` 和 `run_folder_pattern`，覆盖顺序是 `_bmad/custom/<skill>.user.toml` > `_bmad/custom/<skill>.toml` > `.claude/skills/<skill>/customize.toml`，都没有时用上表的默认值。同一产物有多个运行目录时，frontmatter `status: final` 的优先，再按目录名里的日期取最新的。

helper JSON 的 `prd_path` / `architecture_path` / `product_brief_path` 是实际命中的路径（sharded 时是目录），`*_form` 是 `single`、`run-folder`、`sharded` 之一，没找到时两者都是空串。§2 提取字段时直接用这几个路径，不要再自己猜布局。

**产物目录**（0.3.1 起不再写死）：`planning_dir` 取 `_bmad/bmm/config.yaml` 的 `planning_artifacts`，没有则 `_bmad-output/planning-artifacts`；`implementation_dir` 取 `_bmad/bmm/config.yaml` 的 `implementation_artifacts`，没有则 yaml `artifacts_root`，再没有则 `_bmad-output/implementation-artifacts`。BMad 配置里的 `{project-root}`、`{output_folder}` 占位符由 helper 解析。把 helper JSON 里的 `planning_dir` / `implementation_dir` 绑定到上下文：下文出现 `_bmad-output/planning-artifacts/`、`_bmad-output/implementation-artifacts/` 的地方，一律指这两个目录。

> **三种布局都认**。BMad 6.12 起 `/bmad-prd`、`/bmad-architecture`、`/bmad-product-brief` 默认把产物写进带日期的运行目录；更早的 BMad 产单文件 `prd.md` / `architecture.md`；旧版 BMad 的 `bmad-shard-doc` 会切成 sharded 目录（6.11+ 已移除该 skill，但已切好的项目照常识别）。super-harness 对三者无偏好。
>
> **绝对不要**自己用 `[ -f architecture/tech-stack.md ]` 这种针对单一形式的检查，helper 已经处理了所有布局，调它即可。

> **BMad 命令名（6.11+）**：skill 安装在 `.claude/skills/bmad-<name>/`，用 `/bmad-<name>` 调用。6.11 起一批旧 ID 改名：`bmad-create-prd` → `bmad-prd`，`bmad-create-architecture` → `bmad-architecture`，`bmad-create-story` / `bmad-dev-story` / `bmad-quick-dev` → `bmad-build`（交互）/ `bmad-build-auto`（无人值守）。旧 ID 只有在安装时勾选 v6 shims（manifest `installShims: true`）才存在。

### A.6 资产部署统计（不论 BMad ready 与否都打印）

```
【资产部署】
  - $INSTALLED installed / $UNCHANGED unchanged / $UPDATED updated（含 backup）
  - yaml: <bootstrapped from template | preserved existing>
  - deferred-work.md: <bootstrapped from template | preserved existing | skipped — parent dir absent>
  - deferred_work_mode: $DW_MODE_RESULT  （仅 deferred-work.md preserved 时有意义；bootstrapped / skipped 时省此行）
  - harness-residue: $HR_RESULT  （sprint-status.yaml 不存在时省此行）
  - artifacts_root: <未改 | 按 BMad 配置补为 '<BMAD_IMPL_DIR>' | WARN: yaml '<CUR>' 与 BMad 配置 '<BMAD_IMPL_DIR>' 不一致，请确认>（§A.3.a）
  - .gitignore: <已有策略行，未改 | 追加 N 行：... | 删掉旧的 /.claude/harness 行 | WARN: 冲突 / 已跟踪资产，见 §A.3.e>
  - 备份: <无 | 被覆盖或清理的旧文件在 .claude/harness/.backup/<TS>/>
  - git hooks: <installed / unchanged | WARN: core.hooksPath ... 或 REFUSED: 项目自有 hook（exit 3 良性拒装）| WARN: 安装失败 exit <N>（见 §A.4 自查引导）>
  - codex (optional): $CODEX_RESULT
  - BMad runtime: $BMAD_RUNTIME_RESULT
  - 并行调度: $PARALLEL_RESULT
  - 迁移: <仅当从 harness-zh 迁移过来时：purged 了哪些 .claude/commands/ 副本；提醒 /plugin uninstall harness-zh。deploy stderr 有 `migrated:` 行时：并行配置已从 0.1.0 的位置搬到 .claude/harness/parallel.yaml>
```

### A.7 BMad ready 分叉（按 §A.5 的 HELPER_EXIT）

- **`HELPER_EXIT=0` (BMAD_READY=1)** → emit "BMad artifacts 齐（product-brief 可能可选缺失）→ 进入 §0 字段提取流程"。如果 helper JSON 的 `optional_missing` 非空，emit WARN 行：

  ```
  💭 可选缺失（不阻流）：
    - product-brief*.md 或 briefs/<运行目录>/brief.md（缺则 §2 字段 1/15 用 PRD 兜底）
  ```

  然后进 §0。

- **`HELPER_EXIT=2` 或 `3` (BMAD_READY=0)** → emit 早结束块（下方），TaskCreate 标 `completed`，退出 0：

  ```
  ⚠️ BMad 必需 planning artifacts 未齐 — 跳过 yaml 字段提取

  【必需缺失】（来自 helper stderr 引导）
  $HELPER_GUIDANCE   ← 直接贴 helper 的引导段，不要自己重写

  【下一步】
    首次使用 BMad（项目根没 _bmad/ 目录）先装：
      npx bmad-method@6 install                                # 交互式：全选 5 模块（core/bmm/bmb/cis/tea）+ 选 Claude Code 集成
      # 或 npx bmad-method@6 install --modules core,bmm,bmb,cis,tea --tools claude-code --yes
    （installer 会自动建 _bmad/ 配置 + 写 .claude/skills/bmad-*/，无需额外 init 步骤）
    想用 BMad 7.x：npx bmad-method install -m method -t claude-code，在会话里跑 /bmad setup，再让 Sofia
    （/bmad-agent-po）建 initiative、拆 epic 和 story。下面的 planning 顺序只适用于 6.x。

    BMad 6.12 的 skill 启动依赖 uv（没有就先装：curl -LsSf https://astral.sh/uv/install.sh | sh）。

    然后按下列顺序跑 BMad planning workflow：
      /bmad-product-brief             → briefs/brief-<项目>-<日期>/brief.md（**可选**；不跑也能进 yaml 提取）
      /bmad-prd                       → prds/prd-<项目>-<日期>/prd.md（必需）
      /bmad-architecture              → architecture/architecture-<项目>-<日期>/ARCHITECTURE-SPINE.md（必需）
      /bmad-create-epics-and-stories  → epics.md（sprint-planning 的输入）
      /bmad-sprint-planning           → sprint-status.yaml（必需）

    完成后**重跑** /super-harness:init —— 检测到 3 个必需产物齐后即进入 yaml 字段提取（product-brief 不必有）。

  yaml 当前状态：<bootstrapped from template；尚未填字段 | preserved existing；上次填的字段保留>

  【提交】（内容同 §5「提交」段，按实际状态填）
  ```

  早结束时同样要给出 §5 的「提交」段：`.gitignore` 和两份配置此时已经在工作树里，不提交的话 `/super-harness:run-inline` 会因为工作树不干净而拒绝启动。

---

## 0. 启动前置

### 0.0 参数解析

| 参数 | 行为 | 互斥 |
|---|---|---|
| `--dry-run` | 仅 stdout 打印 diff（will-write fields），yaml 文件 0 修改 | 与 `--force` 互斥 |
| `--force` | 覆盖 yaml 既有值（含手改字段）；先列 "field: old → new" + 二次确认 prompt | 与 `--dry-run` 互斥 |
| 无参数 | 默认 merge 模式：已存在字段保留，缺失字段补全 | — |

绑定到对话上下文：
- `MODE` = `dry-run` / `force` / `merge`（默认）
- 同时给 `--dry-run` 与 `--force` → 立即 halt + stderr "互斥 flag 不能同时传"

### 0.1 TaskUpdate 标注模式（复用 §A.0 任务 — 不新建）

对 §A.0 已建的 `Harness Init: <项目根目录名>` 任务跑 `TaskUpdate`：description 追加 `MODE=<mode>; BMad 字段 → yaml 同步`（任务保持 `in_progress`）。**不要**再 TaskCreate 第二个任务 — 全流程单任务，§5 / §A.7 / halt 收尾都只标这一个。

---

## 1. Prerequisite 检查（MUST-EXIST gate）

调 helper：

```bash
bash .claude/harness/scripts/run_sprint_init_check_prereq.sh
```

**按退出码处理**：
- **0**：进 §2
- **2**：BMad **必需** planning artifacts 缺失。**halt**：把 helper 的 stderr verbatim 贴给用户，TaskCreate 标 `cancelled`，退出。**不**继续读 BMad / 不写 yaml。引导文本（helper 内硬编码）给出 BMad 6.11+ 的 skill 名 `/bmad-prd`、`/bmad-architecture`（6.10 及更早叫 `/bmad-create-prd`、`/bmad-create-architecture`）。
- **3**：sprint-status.yaml 缺失。**halt**：引导先跑 `/bmad-create-epics-and-stories`，再跑 `/bmad-sprint-planning`（BMad 6.12 默认安装的就是这两个 skill；没有 `/bmad:` 冒号形式的命令），TaskCreate 标 `cancelled`，退出。
- **其它**：halt + 报告 helper exit code（参数错误 / 内部错误 — 不应发生）。

**MUST-EXIST 清单**（helper 内，三种布局见 §A.5 的表；目录按 §A.5 的 `planning_dir` / `implementation_dir` 解析）：
1. PRD：`<planning_dir>/prd.md`、`prds/<运行目录>/prd.md` 或 `prd/` 目录
2. architecture：`<planning_dir>/architecture.md`、`architecture/<运行目录>/ARCHITECTURE-SPINE.md` 或带 `.md` 子文件的 `architecture/` 目录
3. `<implementation_dir>/sprint-status.yaml`

**NICE-TO-HAVE**（缺则 WARN 不阻流；相关字段用 fallback）：
- product-brief：`<planning_dir>/product-brief*.md` 或 `briefs/<运行目录>/brief.md`（缺则 §2 字段 1/15 用 PRD 兜底）
- 若 architecture sharded：`architecture/i18n.md` / `architecture/nfrs.md` / `architecture/proxy*.md`
- 若 architecture 是单文件或运行目录：上述内容作为章节嵌入 `architecture_path` 指向的文件，§2 提取时按章节标题找即可

---

## 2. BMad artifacts 字段提取（字段映射表）

编号沿用 1-16。0.3.0 起 5 号 `e2e_framework`、7 号 `extra.e2e_test_subdir` 随测试阶段一起退役，不再提取也不再写入，实际提取 14 个字段。已有项目 yaml 里的这两个字段留着不会被读，可以手动删掉。

按下表逐字段读 BMad markdown + 用**语义检索**（Q1）提取值。**不**依赖固定锚点（如 `## Frontend`）—— BMad-generated markdown 段标题 / 段位置不严格固定（中英文 / 编号前缀 / 同义词都可能漂移）。LLM 用 Read 工具读对应文件全文 + 按"提取语义提示"找信息。

> **Source 列读法**：先看 §A.5 helper JSON 的 `prd_path` / `architecture_path` / `product_brief_path` 和对应的 `*_form`，按布局读：
>
> - **`single`（单文件）**：`architecture.md` 含 tech-stack / repo-structure / i18n / nfrs / proxy / testing-strategy 等章节；用 Read 读全文，按章节标题（"Tech Stack" / "Repo Structure" 等）找对应段落
> - **`run-folder`（BMad 6.12+ 运行目录）**：按单文件处理，读 `architecture_path` 指向的 `ARCHITECTURE-SPINE.md` 全文按章节找。spine 的章节名和旧版不同（技术栈、目录结构可能在 conventions、paradigm 一类章节里），按语义找，不按标题字面。同一运行目录里如果有 `addendum.md`，PRD 也读一下，有时 NFR 写在那里
> - **`sharded`（旧版 BMad `bmad-shard-doc` 切片的项目）**：`architecture/tech-stack.md` 等独立子文件；`architecture_path` 是目录，用 Read 直读对应子文件，子文件不存在就看同目录的 `index.md`
>
> 下表"BMad source"列写法 `architecture/tech-stack.md` 或 `architecture.md §tech-stack` 表达同一信息的不同存储形式：sharded 时读子文件，其他两种布局读 `architecture_path` 的对应章节。`prd.md`、`product-brief*.md` 同理，一律指 `prd_path`、`product_brief_path`。
>
> 三种布局没有主次之分，super-harness 对它们无偏好。

| # | yaml field | BMad source | 提取语义提示 | 失败 fallback |
|---|---|---|---|---|
| 1 | `project_display_name` | `product-brief*.md` 或 `prd.md` | 找产品名 / 项目代号 / 产品定位段第一句 | `'TODO: project name'` + WARN |
| 2 | `container_orchestrator` | `architecture/tech-stack.md` 或 `architecture.md §tech-stack` | 找容器编排技术（docker-compose / k8s / podman / nerdctl-compose） | `'docker-compose'` + WARN |
| 3 | `frontend_framework` | `architecture/tech-stack.md` 或 `architecture.md §tech-stack` | 找前端框架（Next.js / SvelteKit / Remix / Astro 含版本） | `'TODO: frontend framework'` + WARN |
| 4 | `backend_languages` (list) | `architecture/tech-stack.md` 或 `architecture.md §tech-stack` | 找后端语言列表（Go / Python / TypeScript / Rust 含版本） | `['TypeScript']` + WARN |
| 5 | ~~`e2e_framework`~~ | — | 0.3.0 起退役，不再提取 | — |
| 6 | `extra.frontend_dir` | `architecture/repo-structure.md` 或 `architecture.md §repo-structure` | 找前端代码顶层目录名 | `'frontend'` + WARN |
| 7 | ~~`extra.e2e_test_subdir`~~ | — | 0.3.0 起退役，不再提取 | — |
| 8 | `extra.container_count` | `architecture/tech-stack.md` 或 `deploy/` 段 | 找服务容器数量（整数） | `0` + WARN |
| 9 | `extra.i18n_locales` (list) | `architecture/i18n.md`（NICE-TO-HAVE） | 找前端国际化语种代码列表（zh-CN / en-US 等） | `['en-US']` + WARN |
| 10 | `extra.routing_pattern` | `architecture/i18n.md` 或 `architecture/tech-stack.md`（NICE-TO-HAVE） | 找路由模式描述（"Next.js i18n routing" 等） | `''` + WARN |
| 11 | `extra.proxy_addon` | `architecture/proxy*.md`（NICE-TO-HAVE） | 找代理 / 中间人插件名 | `''` + WARN |
| 12 | `extra.sandbox_constraint` | `architecture/nfrs.md` 或 PRD NFR 段（NICE-TO-HAVE） | 找资源约束 / 沙箱尺寸（"4C/8GB" 等） | `''` + WARN |
| 13 | `extra.resource_baseline` | `architecture/nfrs.md` 或 PRD NFR 段（NICE-TO-HAVE） | 找最低资源 baseline | `''` + WARN |
| 14 | `extra.backend_modules` (list) | `architecture/repo-structure.md` | 找后端服务 / 模块顶层目录列表 | `[]` + WARN |
| 15 | `extra.project_context` (multiline \| block) | `product-brief.md` 或 `prd.md` | 提取产品定位 + 关键决策原则段（开发模型 / 目标客户 / 交付形态 / 技术准则等）。每条原文一行 `- <key>：<value>` 形式，6-10 条；保留中英文。subagent 在按 answer-policy.md 自决时把这段当项目语境用 | `'项目语境未配置：clone 后请填 extra.project_context'` 多行块 + WARN |
| 16 | `extra.fullstack_review_steps` (list of {label, file_path}) | `architecture/data-model.md` 或 `architecture/component-architecture.md` 或 `architecture/repo-structure.md` | 找核心数据写入 / 序列化 / 渲染 / i18n 路径列表（按数据流"字段定义→写入→序列化→存储 mapping→hash chain canonical 验证→i18n→前端渲染"7 段；每条 `{label: 短描述, file_path: 具体文件路径或 module::symbol}`）。dev-story Q6 端到端追溯每项；新审计字段引入时按本表逐项打勾 | `[]` + WARN（list 为空时 dev-story Q6 整段降级跳过；不阻流） |

**提取协议**：
- 用 Read 工具读 BMad source 文件全文（每条 source 至多读一次，缓存到工作记忆）
- 对每个字段：在文件内容中按"提取语义提示"找信息；找到 → 记入 `EXTRACTED[<key>] = <value>`；找不到 → 记入 `WARN[<key>] = "BMad source <path> 未发现 <语义>; using fallback"`
- 提取完所有字段（5、7 号已退役，跳过）后进 §3
- **禁止**：不写 grep/awk/sed 解析 BMad markdown（脆弱；spec Boundaries "Never"）

**字段 15-16 特殊语义**（2026-05-05 加 — L1+L2 yaml-driven 注入）：
- 字段 15（project_context）由 `harness-prompt-suffix.py` 在 prompt 注入时内联到代答政策块；缺失会导致 subagent 决策时缺项目语境（fallback 为通用决策原则）
- 字段 16（fullstack_review_steps）由 `harness-prompt-suffix.py` stage 2 渲染为 dev-story Q6 sub-bullet 注入到 dev subagent；list 为空时 Q6 整段降级跳过（不阻流）
- 这两字段 fallback 不阻 init / sprint，但实际跑 dev / review 时建议补全（subagent 决策质量与字段完整度强相关）

---

## 3. 派生字段计算（artifacts_root / path_classifiers / verification_commands）

### 3.1 artifacts_root

- yaml 已设 → 不动（merge 语义；§A.3.a 可能已按 BMad 配置补过）
- yaml 未设 → 写 §A.5 helper JSON 的 `implementation_dir`（已按 BMad 配置 → 默认 `_bmad-output/implementation-artifacts` 解析过）

### 3.2 path_classifiers（基于 §2 提取的 frontend_dir + backend_modules）

按下面模板生成 list of {label, regex}。`<frontend_dir>` 等占位符按 §2 字段值代入；上游字段缺失的分支直接跳过（只剩通用兜底两条也合法）。不要沿用别的项目的目录名：`path_classifiers: []` 也是合法值，运行时全部归 `other` 桶。

**模板（条件分支按 §2 值挑选）**：

- 当 `Go` ∈ `backend_languages` 且 `backend_modules` 非空：
  - `{label: 'backend Go source', regex: '^<backend_modules[0]>/(?!.*_test\\.go$)'}`
  - `{label: 'backend Go tests',  regex: '^<backend_modules[0]>/.*_test\\.go$|^tests/integration/'}`
  - `{label: 'backend SQL/migrations', regex: '^<backend_modules[0]>/.*\\.sql$|^<backend_modules[0]>/internal/migrations/'}`
- 当 `Python` ∈ `backend_languages` 且 `backend_modules` 非空：
  - `{label: 'backend Python source', regex: '^<backend_modules[?]>/(?!.*test_.*\\.py$)'}`
  - `{label: 'backend Python tests',  regex: '^<backend_modules[?]>/.*test_.*\\.py$'}`
- 当 `Rust` ∈ `backend_languages` 且 `backend_modules` 非空：
  - `{label: 'backend Rust source', regex: '^<backend_modules[?]>/src/'}`
  - `{label: 'backend Rust tests',  regex: '^<backend_modules[?]>/tests/'}`
- 当 `frontend_dir` 非空：
  - `{label: 'frontend TS source', regex: '^<frontend_dir>/src/(?!.*\\.test\\.)'}`
  - `{label: 'frontend TS tests',  regex: '^<frontend_dir>/(tests|e2e)/'}`
  - `{label: 'frontend i18n',      regex: '^<frontend_dir>/locales/'}`
  - `{label: 'frontend config',    regex: '^<frontend_dir>/(eslint|vitest|next|package|pnpm|tsconfig)'}`
- 通用兜底：
  - `{label: 'infra/deploy', regex: '^(deploy|docker-compose|Justfile|scripts/)'}`
  - `{label: 'docs/spec',    regex: '^docs/'}`

### 3.3 verification_commands（Q5 三组合 — 多行 `|` 块）

按 `backend_languages` + `frontend_framework` 拼模板：

| backend 主语言 | frontend | verification_commands 模板 |
|---|---|---|
| Go (含版本) | TypeScript / Next.js 等 | `go vet/build/test ./<backend_modules[0]>/...\npnpm --filter <frontend_dir> typecheck/test/lint --max-warnings=0/build` |
| Python (含版本) | TypeScript / Next.js 等 | `cd <backend_modules[0]> && pytest && ruff check\npnpm --filter <frontend_dir> typecheck/test/lint --max-warnings=0/build` |
| Rust (含版本) | TypeScript / Next.js 等 | `cd <backend_modules[0]> && cargo check && cargo test\npnpm --filter <frontend_dir> typecheck/test/lint --max-warnings=0/build` |
| Java (含版本) | TypeScript / Next.js 等 | `cd <backend_modules[0]> && mvn -B test  # Gradle: ./gradlew test\npnpm --filter <frontend_dir> typecheck/test/lint --max-warnings=0/build` |
| 其它栈 | 任意 | 不写，保持 `verification_commands: ''` + WARN。运行时会提示 agent 按项目自己的文档找 test / lint 命令 |

**Java 行特殊点**：默认输出 Maven 命令 `mvn -B test`（`-B` = batch / non-interactive），inline comment 提示 Gradle 用户改成 `./gradlew test`。模板**不**自动检测 `pom.xml` vs `build.gradle`（避免误判多模块项目；solo-dev 跑完 init 后按需手工调一次即可）。

`backend_modules` 为空 → 把 `<backend_modules[0]>` 替换为 `.` （仓库根）。`frontend_dir` 为空，或者 §2 没在 BMad 里找到前端目录（字段 6 用的是 fallback `'frontend'`）→ 把整行 `pnpm --filter <frontend_dir> ...` **删除**（保留单一后端 line；混入 pnpm 命令会让纯后端项目 dev subagent 报 cmd not found）。

---

## 4. yaml merge 写入

### 4.1 读当前 yaml + 解析既有字段

用 Read 读 `.claude/harness/harness-project-config.yaml` 全文，解析每个字段的当前值（保留原始行号 + 注释行）。

### 4.2 计算 diff

对 §2 + §3 算出的 17 个字段（14 BMad-sourced + 3 派生），对比 yaml 既有值：
- **既有 = 提取值** → no-op
- **既有 = 空 / 未设** → mark "to-fill"（merge 模式 + force 模式都写）
- **既有 = 非空 + 提取值 != 既有**：
  - merge 模式 → 保留既有（不动），加 stderr 提示 "field <key> 既有 '<old>' != BMad '<new>' — merge 模式保留既有"
  - force 模式 → mark "to-overwrite"
- **派生字段**：merge 同上；force 同上

### 4.3 模式分支

- **`--dry-run`**：stdout 列出 diff（"to-fill" / "to-overwrite" / "no-op"）+ 退出。**0 写入 yaml 文件**。退出码 0。
- **`--force` + 有 to-overwrite**：stdout 列出每条 "field: old → new"，**用 AskUserQuestion** 二次确认（"--force 会覆盖 yaml 既有 N 字段，确认吗？"）；用户选"是"→ 写；选"否"→ TaskCreate 标 `cancelled`，退出码 1。
- **`merge` 模式**：直接写 to-fill 字段（既有不动）。

### 4.3.5 备份 yaml（rollback 用 — F4 codex review fix 2026-05-05）

进 §4.4 写入之前，先把当前 yaml 的完整内容备份到 /tmp，以便 §4.5 失败时
**不依赖 git HEAD** 的 rollback。这避开了"用 `git checkout --` rollback 会丢
solo-dev 未提交本地编辑"的爆炸半径（用户 CLAUDE.md feedback memory：halt 时
先评估爆炸半径，别动不动整条撤回）。

```bash
BACKUP_PATH="/tmp/harness-project-config.yaml.preinit-$(date +%Y%m%d-%H%M%S)"
cp .claude/harness/harness-project-config.yaml "$BACKUP_PATH"
echo "BACKUP_PATH=$BACKUP_PATH"
```

把块尾 echo 出的 `BACKUP_PATH=...` **字面路径**绑定到对话上下文（§4.5 rollback /
清理时引用）。Bash 调用间 shell 变量不持久 — 后续片段里的 `$BACKUP_PATH` 一律用该
字面路径替换，**不要**在新 shell 里裸引用变量（会展开为空串，cp 直接报错）。备份是
当前 worktree 内容（含 solo-dev 任何未提交编辑），与 git HEAD 解耦。

### 4.4 写入（Edit 工具，逐字段）

用 Edit 工具**逐字段替换**（保留注释 — Q2）：

```
old_string: "project_display_name: '<old>'"
new_string: "project_display_name: '<new>'"
```

对 list 字段（`backend_languages` / `i18n_locales` / `backend_modules` / `path_classifiers`）：把整个 list 块作为 `old_string` 替换为新 list 块。**保留**原 yaml 缩进 + 引号风格。

对多行 `|` 块（`verification_commands`）：替换块内行；不动 `verification_commands: |` 这行本身。

**禁止**：
- 不用 `Write` 工具整文件覆盖 — 会丢顶部 schema 文档注释（Q2 硬约束）
- 不用 sed 整文件 mutate — 多字段替换易错 + 注释脆弱

### 4.5 写入后结构校验

```bash
python3 .claude/harness/scripts/harness_config.py check
CHECK_EXIT=$?
echo "CHECK_EXIT=$CHECK_EXIT"
python3 .claude/harness/scripts/harness_config.py smoke
```

`check` 的契约（0.3.1 起）：结构可用 → stdout `CONFIG_OK`，exit 0；有问题 → 每个问题一行 `ERROR [harness_config]: ...`（stderr），exit 3。它报的是读取时会被悄悄丢掉的东西：yaml 读不了、list 或 `|` 块写坏、list 条目缺 `label` / `regex` / `file_path`、regex 编译不过。显式空值（`[]`、`''`）合法；字段整个缺失也不算错（读取时打 WARN 并用中性默认）。

- `CHECK_EXIT=0` → 用 `smoke` 的输出核对本次写入的字段值都读得出来（例如写了 3 条 path_classifiers，smoke 里应是 `3 entries`）。核对通过 → 清理备份（`rm -f "$BACKUP_PATH"`，用 §4.3.5 echo 出的字面路径替换）→ 进 §5。`smoke` 打出的 `WARN [harness_config]:` 行**不是** rollback 的依据，原样列进 §5 报告的【WARN】段
- `CHECK_EXIT≠0`，或核对发现写进去的值读不出来 → **rollback yaml from backup**（用 §4.3.5 块尾 echo 出的**字面路径**替换 `$BACKUP_PATH`，**不**用 `git checkout --`）：
  ```bash
  # $BACKUP_PATH 用 §4.3.5 echo 出的字面路径替换（新 shell 中该变量为空）
  cp "$BACKUP_PATH" .claude/harness/harness-project-config.yaml
  rm -f "$BACKUP_PATH"
  ```
  → halt + 贴 `ERROR [harness_config]:` 行（或读不出的字段）（exit code 4 per spec I/O Matrix）。**为什么不用 `git checkout --`**：会把 yaml 翻成 git HEAD 状态，丢 solo-dev 未提交的本地编辑（mid-project 启用场景常见）。备份-恢复路径与 HEAD 解耦，安全。

---

## 5. 报告 + 引导（不自动 commit — Q6）

stdout 报告（按下表结构）：

```
✅ /super-harness:init 完成

【写入字段】<N>/14 BMad 字段 + <M>/3 派生字段
  - project_display_name: '<value>'
  - container_orchestrator: '<value>'
  - ...

【保留字段（merge 模式不动）】<K>
  - field: '<existing>' (BMad 提议: '<bmad>')

【WARN】<W> 项
  - <key>: BMad source <path> 未发现 <语义>; using fallback '<default>'

【提交】（init 不替你提交；review 后自己提交）
  super-harness 的约定：.claude/harness/ 下的部署资产不入库（.gitignore 已写好），
  两份配置入库。需要提交的是：
    git add .gitignore .claude/harness/harness-project-config.yaml .claude/harness/parallel.yaml
    git add <DW_DST>            ← 仅当 §A.3.b DW_BOOTSTRAPPED=1（新建了 deferred-work.md）
    git commit -m "chore: set up super-harness"
  <HAS_COMMITS=no 时加一句：这个仓库还没有任何提交。/super-harness:run-inline 和
   /super-harness:run 都要求先有一次提交（story tag、sprint 分支、lane worktree
   都基于 HEAD），请先完成上面的提交，再开跑。>
  <§A.3.e 有 GITIGNORE_TRACKED_ASSETS / GITIGNORE_CONFLICT 时原样附在这里>

【下一步】
  开跑：
    /super-harness:run-inline --dry-run   预览单路计划；去掉 --dry-run 在当前会话里一条一条跑
    /super-harness:run --dry-run          预览哪些 story 会并行；并行配置在 .claude/harness/parallel.yaml（先看 max_slots 和 no_deps_policy）
    /super-harness:board                  并行跑起来之后看各路状态

  并行模式建议在 .claude/harness/parallel.yaml 配 verify_command（例如 go test ./... && pnpm test），
  lane 合入 sprint 分支前会先在合流后的代码上跑一遍；不配就跳过这道检查。
  <parallel.yaml 的 worker_model 为空时加这两行：>
  worker_model 还是空的：worker 会跟随 ~/.claude/settings.json 的 model，别的仓库的会话执行一次
  /model 就会改掉它。建议在 parallel.yaml 里写死，例如 worker_model: opus。
  <story 需要数据库或集成环境才能验证时加：>
  需要的服务可以配 env_check_command / env_up_command，worker 启动前会自动检查并拉起。
```

**`--dry-run` 模式报告**（无写入）：

```
🔍 /super-harness:init --dry-run（0 写入）

【will-write】<N> 字段
  - field: <empty> → '<bmad-value>'

【will-overwrite (force-only)】<K> 字段（当前模式不会动；如需覆盖请加 --force）
  - field: '<existing>' → '<bmad-value>'

【no-op】<S> 字段（既有 = BMad 一致）

【WARN】<W> 项

提示：去掉 --dry-run 跑可写入 will-write 字段；加 --force 可覆盖 will-overwrite 字段（需二次确认）
```

完成后把 TaskCreate 任务标 `completed`，退出码 0。

---

## 6. 死循环 / 失控防护

下列**任一**命中立即 halt + 用户介入（与 `pipeline.md` §3 同款模板）：

1. helper `run_sprint_init_check_prereq.sh` 退出码非 0/2/3（参数错误 / 内部异常）
2. BMad markdown 提取语义后 `EXTRACTED[<key>]` 仍为空对**所有字段** → 怀疑 BMad 产物为空文件 / 损坏 → halt + 提示用户检查 `<planning_dir>/`
3. §4.5 `harness_config.py check` exit ≠ 0（`ERROR [harness_config]:` 行），或写入的字段值读不出来 → rollback + halt。只有 `WARN [harness_config]:` 行不算
4. Claude 运行时额度耗尽（按 `pipeline.md` §−1 (a)「配额耗尽的判定」：子 agent 返回的第一行是运行时额度报错，不在正文里搜关键词）→ 按 `pipeline.md` §3.1「配额耗尽」那一行给选项
5. §A.2 `deploy_assets.sh` `DEPLOY_EXIT ≠ 0` 或 summary 含 `FAILED=`（资产部署失败 — manifest 未写入；packaging bug / 权限问题）→ halt + 报告已部署计数 + deploy stderr verbatim（与 `/super-harness:update` §7.2 对齐）

**Halt 模板**（与 `pipeline.md` §3 一致）：

> stage 失败：§<N> in /super-harness:init
> 现场：[一两句话讲发生了什么]
> 违反规则：[贴 helper / harness_config / deploy_assets 的 stderr verbatim]
> yaml 当前状态：[`git diff --stat .claude/harness/harness-project-config.yaml`]
> 已采取动作：[rollback / 无变更 / 部分写入 N 字段]
> 待用户决断：是否 [选项 1] 撤回 yaml 改动 / [选项 2] 修复 BMad 产物后重跑 / [选项 3] 跳过本次 init / [选项 4] 怀疑 plugin 缺陷 → /super-harness:report-issue（自动收集 halt 现场 + gh CLI 直提 + 附临时绕过方案）

---

## 7. 参数（汇总）

| 参数 | 行为 |
|---|---|
| 无参数 | 默认 merge 模式 — 已存在字段不动 + 缺失字段补全；写 yaml + commit 由 solo-dev 自决 |
| `--dry-run` | 仅 stdout 列 diff，0 写入；与 `--force` 互斥 |
| `--force` | 覆盖 yaml 既有值（含手改字段）；先列 "field: old → new" + 二次确认（AskUserQuestion）；与 `--dry-run` 互斥 |

**v0.2+ 留口**（本版**不**实现）：
- `--reset-changelog`：清空 `_bmad-output/implementation-artifacts/changelog.md` 重启历史（A=a 决策当前不动）
- `--bmad-source <path>`：override `planning_dir`（默认已按 `_bmad/bmm/config.yaml` 解析；多项目共仓场景）

---

## 引用

- 关联 chore spec：`_bmad-output/implementation-artifacts/chore-harness-run-sprint-init.md`
- prereq helper：[`/scripts/run_sprint_init_check_prereq.sh`](../harness/scripts/run_sprint_init_check_prereq.sh)
- self-test：[`/scripts/run_sprint_init_test.sh`](../harness/scripts/run_sprint_init_test.sh)
- .gitignore 策略：[`/scripts/ensure_gitignore.sh`](../harness/scripts/ensure_gitignore.sh)
- 写入目标：[`harness-project-config.yaml`](../harness/harness-project-config.yaml)
- yaml 解析 helper（写后 `check` 校验）：[`/scripts/harness_config.py`](../harness/scripts/harness_config.py)
- 代答政策：[`../harness/answer-policy.md`](../harness/answer-policy.md)
- harness 通用化设计：[`../harness/architecture.md`](../harness/architecture.md) §十一
