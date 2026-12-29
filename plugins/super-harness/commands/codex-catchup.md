---
description: 补跑 /super-harness:run-inline 或 /super-harness:run 时因 codex-in-cc 不可用（未装 / 配额耗尽 / 未登录 / build 内 codex 层超时）被跳过的 codex review + fix。扫描 *.codex-skipped.json marker → 重跑 codex 对抗式 review + dev fix → 归档 marker。
argument-hint: '[--story <KEY> | --epic <N> | --all] [--split <n>] [--dry-run]'
allowed-tools: Bash, Read, Edit, Write, Task, AskUserQuestion
---

# /super-harness:codex-catchup — 补跑被跳过的 codex review + fix

你是这个 catchup 的**主 orchestrator**。当用户触发 `/super-harness:codex-catchup`，扫描所有
被 `/super-harness:run-inline` / `/super-harness:run` 标记为"codex-skipped"的 story，对每条重跑 codex review（stage 3）+ 修复（stage 4），即 pipeline.md §1 B2.2 / B2.3。

**触发场景**：

1. 之前跑 `/super-harness:run-inline` / `/super-harness:run` 时 codex 配额耗尽 / plugin 没装 / 未登录 → B2 被自动跳过；或 codex
   作为 review layer 挂在 bmad-build-auto 里、但那一轮被跳过（`reason: in_build_layer_skipped`，
   常见原因是超时）。两种情况都留下 `<KEY>.codex-skipped.json` marker，codex 恢复后用本命令补上
2. 用户事后想给某条 story 单独跑一次 codex 对抗审查（即使原跑没跳过）—— `--story <KEY>` + `--force`
   （v0.2 留扩展，本版只支持已 skip 的 story）

**与主流水线（run-inline / run）的关系**：

- catchup 只补 codex review + fix，不重跑 bmad-build-auto、不动 retro。已经 done 的 story 也能
  catchup——fix commit 直接落在 done 之后，作为后期 QA。修复提交会再过一次 codex（§4.8），
  不重跑 bmad-build-auto 的 follow-up review。
- **codex 仍不可用时拒绝运行**：本命令开头会跑 `check_codex_availability.sh` 探测；不可用直接
  halt，告诉用户什么时候可以再试。绝不静默重跳过。

**共享行为契约**（与 init / update / run 一致）：

- 代答政策：stage 4 修复 subagent 的 prompt 末尾原样接上 `harness-prompt-suffix.py 4 --file` 输出的两行文件引用。stage 3 codex review 由主 agent 直接跑 `run_codex_review.sh`，不起子 agent
- TaskCreate 任务 `Codex Catchup: <count> stories`（§1 启动 in_progress；§5 完成 completed）
- Commit：每条 story 跑 `harness-commit.py 3 <KEY>` 与 `4 <KEY>`，与主流水线同 stage 命名空间
- 不允许 `git add -A`；不动 sprint-status 的 dev_status 字段（catchup 不改 review/done state）

---

## 1. 解析输入

参数从 `$ARGUMENTS` 解析：

| flag | 说明 |
|---|---|
| `--story <KEY>` | 仅 catchup 一条 story（必须有对应 marker；否则告知 + halt） |
| `--epic <N>` | 只 catchup epic N 的 marker（key 以 `<N>-` 开头）。pipeline.md 阶段 ⑥ 的「codex 补跑门」和「连续两条被跳过」用的就是它；没有这个 epic 的 marker → 告知「没有需要补跑的」后结束，不 halt |
| `--all` | catchup 所有 marker（默认；与 `--story`、`--epic` 互斥） |
| `--split <n>` | 按路径分批审：本 story 的改动按顶层目录分组，每批最多 n 个文件，每批单独跑一次 codex，最后合成一份 `<KEY>.codex-review.md`（§4.3 (c)）。单次跑不完的大 diff 用它，每批时间短，碰上 codex 重连卡住时只丢一批 |
| `--dry-run` | 仅扫描 + 列清单，不真跑 catchup |

无参时默认 `--all`。

## 2. 前置探测：codex 必须可用

```bash
CODEX_PROBE_JSON="$(bash .claude/harness/scripts/check_codex_availability.sh)"
CODEX_AVAILABLE="$(printf '%s' "$CODEX_PROBE_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["available"])')"
```

若 `CODEX_AVAILABLE != True` → 打印下面的通知框，然后**结束本命令**（halt：不扫描、不归档 marker、不写 commit）：

```
┌──────────────────────────────────────────────────────────────────┐
│ ⚠️  codex-in-cc 仍不可用 — catchup 无法继续                       │
│                                                                  │
│   reason       : <从 JSON.reason 读>                             │
│   remediation  : <从 JSON.remediation 读>                        │
│                                                                  │
│ 待 codex 恢复后再跑 /super-harness:codex-catchup                    │
│ marker 文件保持原样，不会丢失。                                  │
└──────────────────────────────────────────────────────────────────┘
```

只有 `CODEX_AVAILABLE == True` 时才进入 §3。

## 3. 扫描 marker

```bash
shopt -s nullglob 2>/dev/null || true
markers=( _bmad-output/implementation-artifacts/*.codex-skipped.json )
```

如果 0 个 marker：友好告知 + 退出（无事可做）。

```
✓ 没有 codex-skipped marker — 当前没有需要补跑的 story。
```

否则按 marker 文件名提取 KEY（即 basename 去掉 `.codex-skipped.json`），构造 catchup 任务清单。

`--story <KEY>` 模式：仅保留 KEY 匹配的 marker；找不到 → halt 告知。

`--epic <N>` 模式：仅保留 KEY 以 `<N>-` 开头的 marker（`python3 .claude/harness/scripts/harness-state.py --codex-skipped --epic <N>` 列出的就是这些）；一个都没有 → 告知后结束。

`--dry-run` 模式：列清单 + 退出，不真跑：

```
将 catchup 以下 story（dry-run，未执行）：
  - <KEY-1>  reason=quota_exhausted  skipped_at=2026-05-09T12:34:56
  - <KEY-2>  reason=not_installed    skipped_at=2026-05-09T13:00:00
共 N 条。去掉 --dry-run 真跑。
```

## 4. 主循环：对每条 KEY 跑 stage 3 → stage 4

用 `TaskCreate` 建一个总任务 `Codex Catchup: N stories`。每条 story 内部循环：

### 4.1 读 marker
读 `<KEY>.codex-skipped.json` 拿 reason / skipped_at / stage2_base_sha 等上下文。marker 有 `partial_file`，或 `.git/super-harness/codex-partial/` 下有 `<KEY>-*.md`，是之前超时或卡住的 codex 留下的中间结果，在 §5 的完成报告里列出路径，不用另做处理。

### 4.2 验证前置
- story spec 存在：`python3 .claude/harness/scripts/harness-state.py <KEY> --story-md` 指向的文件
  （新流水线 `spec-<KEY>.md`，旧流水线 `<KEY>.md`）
- worktree 残留检查（跑 `git status --porcelain`）：
  - 输出为空 → 通过。
  - 输出**仅含**本命令已知的归档残留——路径形如 `_bmad-output/implementation-artifacts/*.codex-skipped.json`
    / `*.codex-skipped.resolved.json`（untracked `??` 或删除态 `D`）→ **不 halt**，stderr 打一行
    WARN 说明后继续：
    - 残留属于**当前** `<KEY>`：
      - marker 是 untracked `??` 态（旧版本 plugin 遗留——新协议下 marker 应已随原 run 的
        B4 build-sync commit（旧流水线：stage 5 commit）入库）→ **先预收口**：跑 `python3 .claude/harness/scripts/harness-commit.py 4 <KEY>`
        （stage 4 expected 含 marker 本体；此时 commit 只含 marker），stderr WARN 一行说明。
        这一步不可省——stage 3 的 expected 只放行 `.codex-skipped.resolved.json` 不放行
        marker 本体，untracked marker 留到 §4.4 会被判 unexpected_artifact。
      - 其余残留形态（如上一轮中断留下的 `.resolved.json`）→ 不需处理，§4.6 归档 +
        §4.7 commit 会一并收口。
    - 残留属于**其它** story `<K0>`（典型：上一轮 catchup 在 §4.6 归档之后、§4.7 commit 之前被
      打断）→ 先自动收口：跑 `python3 .claude/harness/scripts/harness-commit.py 4 <K0>`（stage 4
      的 expected 已含两类归档文件；此时 commit 只含 `<K0>` 的归档结果），按 §−1.d 同款退出码
      处理，然后继续当前 story。
  - 含任何**其它**路径 → halt 告知用户先 commit/stash（既有规则不变）。

### 4.3 跑 stage 3 codex review
**完全复用 `pipeline.md §1 B2.2` 的做法**（主 agent 直接跑 `run_codex_review.sh`，Bash 显式
`timeout: 600000`，按输出第一行 `CODEX_STATUS:` 分支），但 catchup 比正常流水线多一步
**(a) review 窗口锚定**：

**(a) review 窗口锚定（catchup 专属，跑 review 之前先做）**：正常流水线里 B2.2 紧跟 B1，
`--base <STAGE2_BASE>` 的隐式 diff 终点（当前 HEAD）恰好就是本 story 的实现；但 catchup 的
典型场景是 sprint 跑完后补跑——HEAD 已包含之后所有 story 的代码与 retro/chore commit，直接
复用会让 review 窗口被大量无关 diff 污染。先锚定本 story 自己的提交窗口终点 `<STAGE3_HEAD>`：

```bash
# 优先级：per-story done tag → build-sync commit（新流水线）→ stage 5 commit（旧流水线）→ 当前 HEAD
STAGE3_HEAD=""
if git rev-parse --verify --quiet "refs/tags/harness/${KEY}/done" >/dev/null; then
    STAGE3_HEAD="$(git rev-parse "refs/tags/harness/${KEY}/done")"
else
    # subject 与 harness-state.py STAGE_SUBJECTS 同源，精确等值匹配
    STAGE3_HEAD="$(git log --format='%H::%s' \
        | awk -F'::' -v a="story(${KEY}): sync sprint status & deferred ledger" \
                     -v b="story(${KEY}): final review fixes & done" '$2 == a || $2 == b {print $1; exit}')"
fi
[ -z "${STAGE3_HEAD:-}" ] && STAGE3_HEAD="$(git rev-parse HEAD)"   # story 尚未收口 → 窗口本来就精确
HEAD_NOW="$(git rev-parse HEAD)"
echo "STAGE3_HEAD=$STAGE3_HEAD"
echo "HEAD_NOW=$HEAD_NOW"
```

- `STAGE3_HEAD == HEAD_NOW`（本 story 之后没有新提交——如 skip 后立刻 catchup）→ 不需要
  临时 worktree，设 `CATCHUP_WT_ACTIVE=0`，直接进 (b)。
- `STAGE3_HEAD != HEAD_NOW` → 用 detached 临时 worktree 把 diff 终点钉在 `<STAGE3_HEAD>`
  （codex-companion CLI 只接受 `--base`，diff 终点隐式取所在 worktree 的 HEAD；`--cwd` 指到
  临时 worktree 即得 `<STAGE2_BASE>..<STAGE3_HEAD>` 闭区间）：

  ```bash
  CATCHUP_WT="$(mktemp -d "${TMPDIR:-/tmp}/harness-catchup-wt.XXXXXX")"
  if git worktree add --detach "$CATCHUP_WT" "$STAGE3_HEAD" >/dev/null 2>&1; then
      CATCHUP_WT_ACTIVE=1
  else
      # 自动降级（不 halt）：退回 <STAGE2_BASE>..HEAD 旧口径 + WARN —— codex 会看到
      # 少量无关 diff，§4.5 dev fix 按"仅处理属于本 story 的 finding"自决
      echo "WARN: git worktree add failed — codex review window degraded to <STAGE2_BASE>..HEAD（可能混入后续 story 的 diff）" >&2
      CATCHUP_WT_ACTIVE=0
      rmdir "$CATCHUP_WT" 2>/dev/null || true
  fi
  echo "CATCHUP_WT=$CATCHUP_WT"
  echo "CATCHUP_WT_ACTIVE=$CATCHUP_WT_ACTIVE"
  ```

**(b) 跑 review**：

- `<STAGE2_BASE>` ← `python3 .claude/harness/scripts/harness-state.py <KEY> --codex-base` 输出的
  `STAGE2_BASE=`，不要自己从 marker 里取。它依次看 marker 的 `stage2_base_sha`、spec 的
  `baseline_revision`、`harness/<KEY>/stage2-base`、`harness/<KEY>/start`；前几个记的是合流 rebase 之前的
  起点时改用 start tag，输出 `WARN=`（issue #48，否则别的 story 的提交会算进这次 review）。`WARN=` 转告用户
- 在**主仓库**根目录跑（报告必须写进主仓库的
  `_bmad-output/implementation-artifacts/<KEY>.codex-review.md`，绝不写进临时 worktree）：

  ```bash
  bash .claude/harness/scripts/run_codex_review.sh --key "<KEY>" --base "<STAGE2_BASE>" --spec "<spec 路径>" \
      [--cwd "<CATCHUP_WT>"] [--window-degraded]
  ```

  - `CATCHUP_WT_ACTIVE=1` → 加 `--cwd "<CATCHUP_WT>"`：review diff 钉在 `<STAGE2_BASE>..<STAGE3_HEAD>`，
    脚本写的 frontmatter `head:` 取临时 worktree 的 HEAD，即 `<STAGE3_HEAD>`；
  - `CATCHUP_WT_ACTIVE=0` 且 `STAGE3_HEAD == HEAD_NOW`（窗口本就精确）→ 两个参数都不加，`head:` 是 `<HEAD_NOW>`；
  - `CATCHUP_WT_ACTIVE=0` 且 `STAGE3_HEAD != HEAD_NOW`（worktree add 失败的降级口径，diff 实际终点是
    当前 HEAD）→ 加 `--window-degraded`：`head:` 是 `<HEAD_NOW>`，frontmatter 多一行 `window: degraded`，
    如实标记窗口可能混入后续 story 的 diff。
- **收尾（无论结果如何都先做）**：`CATCHUP_WT_ACTIVE=1` 时跑
  `git worktree remove --force "$CATCHUP_WT"`；失败仅 stderr WARN（泄漏一个临时目录，不影响
  主仓库），不 halt。
- 按输出第一行分支（只看这一行和退出码，不在输出里搜关键词）：
  - `CODEX_STATUS: ok`（退出码 0）→ 记下 `CODEX_FINDINGS=`，进 §4.4。验收：`REPORT_FILE=` 存在、含
    `base: <STAGE2_BASE>` 行、`head:` 等于实际 diff 终点（锚定成功 = `<STAGE3_HEAD>`；降级 = `<HEAD_NOW>`
    且有 `window: degraded` 行）。
  - `CODEX_STATUS: timeout`（`CODEX_REASON=timeout` 或 `stalled`），或 Bash 被工具超时打断、没有
    `CODEX_STATUS:` 行 → 先按 `pipeline.md §1 B2.2`「超时先重试一次」重跑一次：同样的参数（包括 `--cwd` /
    `--window-degraded`）加 `--timeout 1500 --detach`，再反复 `--wait-job <CODEX_JOB>` 直到不是 `running`。
    重试后仍是 `timeout` → halt + §6 模板。
  - `CODEX_STATUS: started`（退出码 3）→ diff 太大，脚本自己转到了后台，反复 `--wait-job <CODEX_JOB>` 等结果
    （`pipeline.md §1 B2.2`「大 diff」）。临时 worktree 等它结束之后再 remove。
  - `CODEX_STATUS: filtered`（`CODEX_REASON=content_filter`，退出码 2）→ 原样重跑一次。再被拒时，没带 `--split` 的改用
    `--split 20` 重来一遍，把被拒的范围缩到一批；带着 `--split` 的，那一批跳过，接着跑剩下的批次，最后合成报告时
    加 `--allow-missing`（见 (c)）。所有批次都被拒 → halt + §6 模板。
  - `CODEX_STATUS: quota` / `auth` / `unavailable`（退出码 2）→ halt + §6 模板，不重试。
  - halt 时故障 reason 填 `CODEX_REASON=`（超时打断填 `timeout`），输出里有 `PARTIAL_SAVED=` 的把路径写进
    §6 模板：codex 已经看到的东西存在 `.git/super-harness/codex-partial/` 下，下次补跑或人工核对时用。
    保留原 marker，不归档。脚本失败时不写 `<KEY>.codex-review.md`；万一工作区里有一个未入库的，按
    `pipeline.md §1 B2.1 c)` 的命令删掉。没带 `--split` 而超时的，§6 模板的建议里写上 `--split 20`。
  - `CODEX_STATUS: error`（退出码 1）→ halt，贴脚本完整输出，marker 同样保留。

**(c) 分批审（`--split <n>`）**：不跑 (b) 的整窗 review，改成按路径分批。(a) 的窗口锚定照做，
临时 worktree 的收尾也照做（所有批次跑完、合成报告之后再 remove）。

```bash
bash .claude/harness/scripts/run_codex_review.sh --split-plan <n> --key "<KEY>" --base "<STAGE2_BASE>" [--cwd "<CATCHUP_WT>"]
```

输出 `BATCH_DIR=`（在 `.git/super-harness/codex-catchup/<KEY>/`，不在工作区里）、`BATCH_COUNT=`，然后每批一行
`BATCH=<i> FILES=<数> PATHS_FILE=<文件> OUT=<报告> DONE=yes|no`。分组规则：按顶层目录分组，几个小组拼成一批，
一个目录超过 n 个文件就单独切成几批。`DONE=yes` 的批次是上一次 catchup 中断前已经跑完的，不重跑（窗口和 n 都
没变才算；变了脚本会清掉旧批次）。

对每个 `DONE=no` 的批次，按 (b) 的方式跑，多两个参数：

```bash
bash .claude/harness/scripts/run_codex_review.sh --key "<KEY>" --base "<STAGE2_BASE>" --spec "<spec 路径>" \
    --paths-file "<PATHS_FILE>" --out "<OUT>" [--cwd "<CATCHUP_WT>"]
```

codex 的提示里会写明只审这批路径。每批的结果按 (b) 的规则分支（`timeout` 同样先重试一次）。某一批最终失败 → halt +
§6 模板，故障 stage 写「3（第 i 批 / 共 N 批）」，已经跑完的批次留在 `BATCH_DIR` 里，下次 catchup 从没跑完的那批
接着跑。全部批次都 ok 之后合成报告：

```bash
bash .claude/harness/scripts/run_codex_review.sh --merge-batches --key "<KEY>" --base "<STAGE2_BASE>" \
    [--cwd "<CATCHUP_WT>"] [--window-degraded]
```

有批次一直被内容过滤拒答时加 `--allow-missing`：报告里写明哪几批、哪些路径没有外部 review，frontmatter 有
`batches_missing:`。完成报告里把这些路径告诉用户，建议人工看一遍，marker 照常归档。超时、额度这类原因缺的批次
不用它，照旧 halt。

它把各批的 codex 输出按批次拼成 `_bmad-output/implementation-artifacts/<KEY>.codex-review.md`（frontmatter 多一行
`batches: <N>`，`findings:` 是各批之和），输出和一次成功的 review 一样（`CODEX_STATUS: ok`、`CODEX_FINDINGS=`、
`REPORT_FILE=`），按 (b) 的 `ok` 分支验收后进 §4.4。合成的报告里同一个问题可能在两批里各报一次，§4.5 的修复
agent 按「同一个问题」处理：一条写 fixed，另一条写 `wontfix: 与 F-<n> 是同一个问题`。

### 4.4 commit stage 3
`python3 .claude/harness/scripts/harness-commit.py 3 <KEY>`，按 §−1.d 退出码处理。

> 新协议下 marker 已随原 run 的 B4 build-sync commit（旧流水线：stage 5 commit）入库（tracked 且 clean，porcelain 不可见），
> 本步通常只会看到 `<KEY>.codex-review.md`；旧版本遗留的 untracked marker 已在 §4.2 预收口。
> `<KEY>.codex-skipped.resolved.json`（上一轮中断残留）在 stage 3 expected 内，不会被判
> unexpected_artifact。

### 4.5 调度 stage 4 dev fix subagent
同 `pipeline.md §1 B2.3`：

- `CODEX_FINDINGS=0`（codex 报告 `No material findings.`）→ 不 spawn，按 `pipeline.md §1 B2.3` 的 0 条分支
  在 spec 末尾写那条 `- [none]` 处理记录，直接验收
- 否则 spawn fresh general-purpose subagent，prompt = `harness-state.py <KEY> --resume-prompt --stage 4`
  输出 + pipeline.md §1 B2.3 同款指令 + `harness-prompt-suffix.py 4 --file` 的输出（`description: "Dev fix codex findings <KEY>"`）。
  子 agent 在后台运行，等它的完成通知：正文最后一行是 `SUPERH_RESULT: <KEY> codex-fix ...` 才算结束，
  没有这一行的是中途通知，继续等，不要重派（`pipeline.md` §−1 (a)）
- 按 `pipeline.md §1 B2.3` 的"验收"核对（`harness-state.py <KEY>` 的 `codex_handling_rows` /
  `codex_handling_none` 对 `codex_findings`）
- 注意：若 §4.3 走了降级口径（`CATCHUP_WT_ACTIVE=0` 且窗口未锚定成功），review 报告可能混入
  后续 story 的 finding——dev fix prompt 里追加一句"只处理属于 `<KEY>` 实现范围内的 finding，
  明显属于其它 story 代码的 finding 标 `wontfix: out of catchup window` 即可"。

### 4.6 归档 marker（在 stage 4 commit **之前**——归档结果随 §4.7 commit 一并入库）
catchup 成功后**不删** marker（保留审计轨迹），重命名：

```bash
mv "_bmad-output/implementation-artifacts/<KEY>.codex-skipped.json" \
   "_bmad-output/implementation-artifacts/<KEY>.codex-skipped.resolved.json"
```

并在 resolved 文件里追加（用 jq 或 Python）：
```json
{
  "resolved_at": "<ISO 8601 timestamp>",
  "resolved_by": "/super-harness:codex-catchup"
}
```

### 4.7 commit stage 4（一并带走归档结果）
`python3 .claude/harness/scripts/harness-commit.py 4 <KEY>`，按 §−1.d 退出码处理。

stage 4 的 expected 产物清单已含 `<KEY>.codex-skipped.json`（删除态）与
`<KEY>.codex-skipped.resolved.json`（新增）——归档结果与 dev fix 改动在同一个
`story(<KEY>): apply codex review fixes` commit 里收口，不留未提交残留（下一条 story 的
§4.2 检查、下一次 run-inline / run 启动时的 porcelain 扫描都不会再撞上）。

### 4.8 复核这次的修复（issue #63）

`CODEX_FINDINGS` ≥ 1 时做。补跑的修复直接落在 done 之后，没有 follow-up review，以前只跑过定向测试。把这一次的
修复提交单独交给 codex 再审一遍：

```bash
FIX_HEAD="$(git rev-parse HEAD)"                       # §4.7 的提交
bash .claude/harness/scripts/run_codex_review.sh --key "<KEY>" --base "${FIX_HEAD}~1" --spec "<spec 路径>" \
    --out "$(git rev-parse --path-format=absolute --git-common-dir)/super-harness/codex-catchup/<KEY>.recheck.md"
```

HEAD 就是修复提交，不用临时 worktree。按 §4.3 (b) 的规则分支，区别是失败时不 halt：写进完成报告「修复没有复核」。

- 0 条 → 记一行「修复已复核，无 finding」。
- 有 finding → spawn 一个 fresh general-purpose subagent 处理（prompt 同 §4.5，report 换成上面这个文件，处理记录写进 spec
  的 `### Codex Catchup Recheck` 段，每条一行 `- [R-<n> <严重度>] <短描述> — fixed|wontfix|deferred: <说明>`），然后再跑一次
  `harness-commit.py 4 <KEY>`。这一轮的修复不再复核，只做一轮。
- 修复改到运行时路径（不只是测试、文档）的，subagent 的 prompt 里要求实跑：定向测试，或者在能起的环境里走一遍受影响的
  流程，把命令和结果写进处理记录。环境起不来的，写明没有实跑。

把"已 catchup 完成 <KEY>"通报用户，附上复核结果。

## 5. 完成报告

主 agent 用一条简短消息告诉用户：

```
✓ Codex catchup 完成
   resolved : <count> 条
   skipped  : <count> 条（如有 halt 中途退出）
   修复复核 : <每条 story 一行：无 finding / 处理了 N 条 / 没有复核（原因）>
   没审到的 : <内容过滤拒答的批次和路径，没有就省略这一行>
   resolved 标记文件已归档为 *.codex-skipped.resolved.json（已随各 story 的 stage 4 commit 入库 — 留作审计）。
```

把 TaskCreate 任务标 completed。

## 6. Halt 模板（中途配额/auth 再次耗尽）

如果 catchup 跑到第 K 条时 codex 又耗尽（已成功 K-1 条），那 K-1 条已归档。第 K 条 halt：

```
┌──────────────────────────────────────────────────────────────────┐
│ ⚠️  Catchup 中途 codex 再次失败 — 已完成前 N 条                  │
│                                                                  │
│   故障 story  : <KEY>                                            │
│   故障 stage  : 3 / 4                                            │
│   故障 reason : quota_exhausted / auth_failed / timeout / stalled / content_filter │
│   中间结果    : <PARTIAL_SAVED 路径，没有就省略这一行>          │
│                                                                  │
│ 已 resolve 的 N 条 marker 已归档（不会重跑）。                   │
│ 失败的 <KEY> marker 保持原样。                                   │
│                                                                  │
│ 待 codex 恢复后再跑：                                            │
│   /super-harness:codex-catchup                                      │
│ 仅未归档的 marker 会被重新处理。                                 │
└──────────────────────────────────────────────────────────────────┘
```

## 7. 设计动机

**为什么 catchup 走单独命令而不是主流水线的子分支**？

- 主流水线（`pipeline.md`）状态机只负责"主线流水线"——遇到 codex 缺失就显式跳过 + 留 marker。
  分担"补跑"职责到独立命令避免主循环逻辑膨胀。
- catchup 触发时机不可预测（codex 何时恢复用户决定），强行把它绑到 run 上反而约束用户。
- catchup 失败不影响主线进度（marker 保留即可下次重试），主流程的 halt 模板更聚焦在主线问题。

**为什么 marker 用文件而不是 sprint-status.yaml 字段**？

- 简单 — 单文件 = 单 story 状态，glob 即可发现，归档时只挪一个文件
- 不污染 sprint-status 状态机（dev_status 仍是 review / done 等正常值；codex-skip 是
  正交关注点）
- audit trail 直接落在 _bmad-output/implementation-artifacts/，与 story spec 在同一目录，git
  历史里好检索

**为什么 resolved marker 不删**？

- 保留审计轨迹 → 未来回顾"哪些 story 是 catchup 后才补的 codex review"有据可查
- `*.resolved.json` 不会被本命令再次扫描（§3 glob 只匹配 `.codex-skipped.json`）
- 用户可以手工 git rm 清理，但**不强制**
