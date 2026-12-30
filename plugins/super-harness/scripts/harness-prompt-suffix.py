#!/usr/bin/env python3
"""
harness-prompt-suffix.py — emit standardized subagent prompt suffix.

Usage:
    python3 .claude/harness/scripts/harness-prompt-suffix.py <stage> [--file]

stage ∈ {build, implement, chore, 3, 4, 6}   (build pipeline, v0.2.0+;
                                             chore = §0.A.0 retro-fulfill)
      ∪ {1, 2, 5}                           (legacy create-story / dev-story /
                                             bmad-code-review pipeline, ≤ 0.1.39)

  - build: appended to the pipeline.md §1 B1/B3 dispatch prompt of the subagent
    that runs bmad-build-auto (planning contract pointer, C11 notice,
    project verification commands, git rules, self-report, answer policy).
  - implement: fetched by bmad-build-auto's implementation subagent itself
    (bmad-build-implement-suffix.md tells it to run this) — it never sees
    the dispatch prompt, so its project checklists (Q6, ledger format,
    marker ban) are delivered through this pull channel.

Output (stdout): text block to append to a subagent prompt. Currently:

  - All stages: §−1.b answer-policy attachment (points subagent at .claude/harness/answer-policy.md
    and tells it to self-decide rather than ask).
  - All stages: task-tools ban (issue #9 finding 2, v0.1.39) — subagents must
    not call TaskCreate/TaskUpdate/TaskList; the orchestrator's task list is
    not theirs to touch.
  - All stages: completion marker + background sub-agents (issue #42) — the
    final message ends with `SUPERH_RESULT: <object> <stage> <ok|blocked|failed>`;
    a notification without it is interim. Sub-agents always run in the
    background, so the agent keeps its turn until their results are in.
  - build / implement / 2 / 4 / chore: one full test suite or image build at a
    time, in verification_commands order, sub-agents included (issue #43).
  - Stages 2 / 4: process-marker ban (issue #8, v0.1.39) — sandbox skips go
    into dev-result.json checks_skip_reasons, never a `<KEY>.*-skipped.json`
    marker file.
  - Stages 2 / 4 / 5: §1.x resume-from-checkpoint convention. Only the **current
    stage's** progress-source line is emitted (not all three) so the subagent
    isn't distracted by other stages' progress conventions.
  - Stage 2: deferred-work scan convention (§L; harness-changelog 2026-05-01;
    schema v1 升级 2026-05-04; 文本契约修正 2026-05-05).
    Tells dev agent to scan deferred-work.md for items targeting this story
    (matched via schema v1 [target:Story X.Y] tag), resolve relevant ones by
    flipping [status:pending] → [status:resolved] + appending a 历史 sub-entry.
    Soft prompt — no structural enforcement of resolve/skip decision (avoids
    scope creep risk), but pre-commit hook gate ② will reject any legacy
    `Resolved by Story X.Y (date)` inline-suffix writes.

The main agent uses this to avoid hand-pasting these blocks into every
Agent({prompt: ...}) call. A miss in any one prompt causes the subagent to
ask for confirmation, which violates the non-interactive contract.

`--file` (issue #21, 0.5.0; what pipeline.md uses): write the suffix to
`<git-common-dir>/super-harness/suffix/<stage>-<sha8>.md` and print only a
two-line reference that tells the subagent to Read that file first. Workers
pasting ~5000 characters of suffix by hand replaced it with a placeholder
three times (`BUILD_SUFFIX_PLACEHOLDER`, `FILLER_SUFFIX`, `$(SUFFIX)`); a
short reference survives copying. The reference ends in the marker
`[harness-suffix <stage> <sha8>]`, which `superh.py launch` looks for in the
worker's dispatch prompts (a dispatch without it, and without the inline
answer-policy block, is reported as PROMPT_SUFFIX_MISSING=). The file name is
the content hash, so lanes sharing one common dir never overwrite each
other's suffix with different content.

Exit code:
    0 — printed; caller appends to its prompt
    2 — usage / unknown stage
"""

import argparse
import hashlib
import os
import subprocess
import sys
# Never drop __pycache__/ next to the deployed scripts: an untracked dir there
# makes the worktree dirty, and bmad-build-auto refuses to start on a dirty tree.
sys.dont_write_bytecode = True
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness_config import (  # noqa: E402
    get_artifacts_root,
    get_deferred_work_path,
    get_fullstack_review_steps,
    get_project_context,
    get_verification_commands,
)

# Resolve once at module load (relative-to-repo paths used in prompt strings)
_REPO_ROOT = Path(__file__).resolve().parents[3]


def _rel_to_repo(p):
    """Repo-relative str for prompt text; degrades to the absolute path + WARN.

    Belt for review 2026-06-10 findings #73/#80: harness_config.get_artifacts_root()
    already normalizes absolute / repo-escaping artifacts_root values, but this
    script runs before every subagent spawn (pipeline.md §−1.b) — a module-load
    ValueError here would stall the whole pipeline with a bare traceback. If a
    future regression lets an out-of-repo path through, the absolute string is
    still perfectly usable inside prompt text, so never raise.
    """
    try:
        return str(p.relative_to(_REPO_ROOT))
    except ValueError:
        print(
            f"WARN [harness-prompt-suffix]: path '{p}' is not under repo root "
            f"'{_REPO_ROOT}'; using the absolute path in prompt text",
            file=sys.stderr,
        )
        return str(p)


_ARTIFACTS_REL = _rel_to_repo(get_artifacts_root())
_DEFERRED_WORK_REL = _rel_to_repo(get_deferred_work_path())
_PROJECT_CONTEXT = get_project_context()
_FULLSTACK_REVIEW_STEPS = get_fullstack_review_steps()


# 代答政策 — answer-policy.md (跨项目通用决策原则) + 项目特定语境（从
# harness-project-config.yaml extra.project_context 读，inline 到 prompt 后缀）。
# 这样 subagent 在 prompt 中直接拿到完整决策上下文 — 无需 Read 第二个文件。
ANSWER_POLICY_BLOCK = f"""**代答政策**：本次任务以非交互模式运行。请先 Read `.claude/harness/answer-policy.md`（跨项目通用流程决策原则），按其中的决策原则 + 下面的项目语境自决，不要发问。每个非显然的选择都要把理由写进你最终交付的产物里。

**项目语境（按字面意思应用，不要二次解读）**：

{_PROJECT_CONTEXT}"""


# Issue #9 finding 2 (v0.1.39) — subagents polluting the orchestrator's task
# list. Observed in an epic-6 run: stage-2 dev / stage-5 bmad-review /
# stage-5.5 run-test subagents (stage removed in 0.3.0) flipped/created/deleted the MAIN agent's
# sprint tasks (at one point wiping the entire task list). Task tracking is
# the orchestrator's exclusive responsibility (pipeline.md §−1 (c)); subagents
# report progress only through the artifact channels their prompt defines.
TASK_TOOLS_BAN_BLOCK = """**任务追踪工具禁令（主 orchestrator 独占）**：禁止调用 TaskCreate / TaskUpdate / TaskList / TaskGet / TaskStop 等任务管理工具。sprint 任务清单由主 orchestrator 独占维护——子 agent 建任务 / 翻任务状态 / 删任务会直接污染主 agent 的调度清单（已发生过子 agent 清空整个任务清单的事故）。你的进度只通过本 prompt 规定的渠道汇报：story md checkbox / progress JSON / 最终返回 message。"""


# Issue #8 / issue #9 finding 3 (v0.1.39) — dev subagents spilling redundant
# process-marker files. Observed: `<KEY>.maven-skipped.json` recording
# "backend tests skipped, sandbox has no mvn" — information already fully
# captured by dev-result.json checks/checks_skip_reasons. harness-commit.py
# auto-prunes the known tags (AUTO_FIXED=process-marker) as a backstop; this
# block is the source-side convergence so the marker never gets written.
NO_PROCESS_MARKER_BLOCK = f"""**禁止过程 marker 文件**：sandbox / 环境受限导致的检查跳过（mvn / java / docker 不可用等）**只**记录到 `{_ARTIFACTS_REL}/$KEY.dev-result.json` 的 `checks.<name>: "skip"` + `checks_skip_reasons.<name>`（必要时再加 deferred-work.md 的 FU 条目）。**不要**另写 `$KEY.maven-skipped.json` / `$KEY.sandbox-skipped.json` 之类的过程 marker 文件——信息完全冗余，harness-commit.py 会自动剔除它们（`AUTO_FIXED=process-marker`），徒增 commit 噪音。"""


# §M (harness-changelog 2026-05-03) — subagent self-report git status block.
# Without this, subagents that BMad-workflow-internally trigger sub-tools
# can modify files outside their own awareness (the 2-7 main.go incident
# during a /bmad-create-story call). Forcing a final `git status --porcelain`
# self-report into the return message lets the main agent verify worktree
# state structurally instead of trusting subagent self-narration.
GIT_STATUS_SELF_REPORT_BLOCK = """**Worktree 自报（强制，stop 前最后一步）**：在你最终返回 message **之前**，必须用 Bash 工具跑一次 `git status --porcelain` 并把完整输出**逐字粘贴**进返回 message 中（用代码块包裹）。这是为了让主 agent 验证 worktree 实际状态，而不是依赖你自报"我没改过 X 文件"——BMad workflow 内部子工作流可能在你不知情的情况下改文件（typical 症状：你以为只用 Edit 工具改了 a.go，但 workflow 触发的 subworkflow 偷偷改了 b.go）。

**禁止跳过此步**：哪怕你确信只动了 prompt 显式列出的文件，也必须跑 `git status --porcelain`——这是结构化校验，不是冗余动作。"""

# §N (harness-changelog 2026-05-03) — stage 5 review-progress.json strict schema.
# Promotes the dict-not-list convention out of ad-hoc main-agent prompt edits
# and into the standardized stage 5 suffix.
STAGE5_PROGRESS_SCHEMA_BLOCK = f"""**review-progress.json schema 强制约束**：

- `findings` 字段**必须**是 dict 结构 `{{"F1": {{...}}, "F2": {{...}}}}`，**不要**用 list `[{{"id": "F1", ...}}, ...]`。主 agent 后续会按 dict key 索引读取该文件做 micro-progress 探测；list 结构会破坏续作探测。
- 每个 finding 对象至少含字段：`status`（"patched" / "deferred" / "dismissed" / "decision_needed_resolved" / "pending"）、`severity`（"critical" / "high" / "medium" / "low" / "info"）。
- 顶层 `phase` 字段：`"reviewing"` / `"triage-complete"` / `"patching"` / `"done"`。完成所有 finding 决议后必须设为 `"done"`。
- 每完成一条 finding 处理就立即增量写入这个 JSON（不要积攒到最后一次 Write）——这样配额耗尽时仍有 partial progress 留下。

**禁止额外 artifact**：在 `{_ARTIFACTS_REL}/` 下**只允许**的本 stage 产物路径：`<KEY>.md` / `<KEY>.review-progress.json` / `<KEY>.review-findings.json` / `sprint-status.yaml` / `deferred-work.md`。**不要写** `<KEY>.bmad-code-review.md` / `<KEY>.review-summary.md` / 任何其它独立 .md 报告——所有 review 内容必须落进 Story md 的 `### Review Findings` 段。harness-commit.py 会自动剔除这些额外 .md 文件，但增加无意义的 commit 噪音。"""

RESUME_PROGRESS_LINES = {
    "2": "- **本阶段**: progress = story md 的 Tasks checkbox（dev-story skill 原生维护，逐 task 推进时即时更新）。dev-result.json 用三态 `checks: {x: \"pass\" | \"fail\" | \"skip\"}` schema（见 .claude/harness/changelog.md 2026-05-01 §C），写完 dev 工作时一次性产出。",
    "4": "- **本阶段**: progress = story md 的 `### Codex Review Handling` 段（每条 finding 一行 `fixed/wontfix/deferred` 标记，处理一条写一行）。",
    "5": f"- **本阶段**: progress = `{_ARTIFACTS_REL}/$KEY.review-progress.json`（每完成一条 finding 决议 / patch 时增量更新；结构：`{{\"findings\": {{\"F1\": {{\"status\": \"patched\", \"files\": [...], \"ts\": \"...\"}}, ...}}, \"phase\": \"patching|done\"}}`）。",
}


# §O (harness-changelog 2026-05-03) — stage 1 deferred-work injection notice.
# Tells the create-story subagent that the prompt header carries an
# auto-injected `## Deferred-work 待消化提示` section (produced by
# `.claude/harness/scripts/grep_pending_deferred_for_story.sh`, prepended by the main
# agent in run-sprint stage 1). The grep itself runs in the main agent's
# shell; harness-prompt-suffix.py only emits the static notice that points the
# subagent at it. Soft prompt: dev agent must evaluate each candidate, but is
# NOT required to merge them all (avoids scope creep).
STAGE1_DEFERRED_INJECTION_NOTICE_BLOCK = """**Deferred-work 注入提示（§O — auto-injected 静态说明）**：本 prompt 头部紧接 `harness-prompt-suffix.py 1` 输出之前还有一段 `## Deferred-work 待消化提示（auto-injected by C11）` 段，由主 agent 用 `.claude/harness/scripts/grep_pending_deferred_for_story.sh <KEY>` 生成。那段列出了 deferred-work.md 里命中本 story key 且仍 pending（未 Resolved）的 FU-* 条目（≤15 条）。

**你（spec 作者 subagent）需要做的事**：
1. 在写 spec 时显式评估每条候选项：是否应当并入本 story 的 acceptance criteria / Tasks / Code Map（自然 scope 内）。
2. 决定 merge 的 → 在 spec 的 ## Tasks & Acceptance 段相应位置写明（带 FU-id 引用）。
3. 决定不 merge 的 → 不需要写理由（按 .claude/harness/answer-policy.md 自决；scope creep 风险高的就放过，stage 2 dev 仍会扫一次）。
4. 注入段为空（"No pending deferred items targeting <key>"）→ 跳过本约定。

**禁止**：① 因注入项把 scope 扩大到原 spec 自然边界以外（违反 single-story 原则）；② 假装"已并入"但实际 spec 没体现（stage 2 dev 会发现不一致）；③ 修改 deferred-work.md 本身（resolve 是 stage 2 dev 的事）。"""


# Q6 全栈贯通 review (forward-looking from Epic 4 — stage 2 only).
# 渲染 fullstack_review_steps yaml list → 项目特定 (a)-(z) sub-bullet 行；
# clone 到新项目时改 yaml 即可，suffix.py 不需动。空 list 时整段降级为
# 标注语句（dev agent 跳过 Q6）。
def _q6_block() -> str:
    if not _FULLSTACK_REVIEW_STEPS:
        return """**Q6 — 全栈贯通 review（项目未配置）**：harness-project-config.yaml 的 `extra.fullstack_review_steps:` list 为空 — 跳过本 Q6 段。新项目按 architecture markdown 核心数据写入路径填该 list 后会自动渲染。"""
    letter = lambda i: chr(ord('a') + i) if i < 26 else f"item-{i+1}"
    bullets = "\n".join(
        f"- ({letter(i)}) `{step['file_path']}`（{step['label']}）：✓ / N/A / deferred-to-FU-X.Y.Z"
        for i, step in enumerate(_FULLSTACK_REVIEW_STEPS)
    )
    return f"""**Q6 — 全栈贯通 review (forward-looking)**：本 story 引入新审计字段 / 新 enum / 新 i18n key 时，dev agent 必须按下面 {len(_FULLSTACK_REVIEW_STEPS)} sub-bullet 端到端追溯每条写入面，每行答 `✓` / `N/A` / `deferred-to-FU-X.Y.Z`：

{bullets}

纯重构 / 无新字段 story 整体答 `(a)-({letter(len(_FULLSTACK_REVIEW_STEPS)-1)}) 全部不适用 — 本 story 无新字段`（仍显式 {len(_FULLSTACK_REVIEW_STEPS)} 行）。

参考本项目已落地 story spec `## Dev Agent Record` 段的 Q6 答复模式建立答复体例（答复结构契约详 `.claude/harness/prompt-suffixes/bmad-build-implement-suffix.md` Q6 段；尚无已落地 story 时按上面 sub-bullet 格式直接作答）。"""


Q6_FULLSTACK_REVIEW_BLOCK = _q6_block()


# §L (harness-changelog 2026-05-01 / schema v1 升级 2026-05-04 / 文本契约修正
# 2026-05-05) — stage 2 deferred-work scan.
# Soft prompt; no structural validator. Goal: opportunistically close items
# targeting this story without forcing scope creep. **schema v1 后**用 status
# tag 翻 + 历史子段，**禁止**老 inline 后缀模式（pre-commit hook gate ② 拒收）。
DEFERRED_SCAN_BLOCK = f"""**Deferred-work 扫描约定**（schema v1 — 2026-05-04 起强制）：启动后先 Read `{_DEFERRED_WORK_REL}` 和 `.claude/harness/conventions/deferred-work-schema.md`（schema 权威）。schema v1 用 4-tag 头 `[status:...] [bucket:...] [target:...] [source:...]` + 字段（修复方向 / 触发条件 / 关联 / 历史）。

**短格式约定**：本 story 的 key 形如 `<epic>-<seq>-<slug>`，对应短格式 `<epic>.<seq>`。例：key `1-7-proxy-fork-...` → short `1.7`。下面写"短格式"即指此。

**识别命中条目**（按 schema v1 — 不再用文本 grep）：

- 看 FU bullet 头的 `[target:Story <短格式>]` tag（精确匹配；如 `[target:Story 1.7]`）
- `[status:resolved]` / `[status:partial]` 的条目**跳过**——已处理
- 仅 `[status:pending]` 项进入下面决策

对**每条 pending 命中条目**自决：

- **resolve**（自然 scope 内能顺手解决，不扩 acceptance criteria）：
  1. 改对应代码
  2. 把 FU bullet 头的 `[status:pending]` 改为 `[status:resolved]`
  3. 在 bullet body 末尾加 / 扩展 `历史` 子段：
     ```
     - **历史**：
       - YYYY-MM-DD `pending → resolved` by Story <短格式> — <短证据 ≤120 字，引 1-2 个文件路径>
     ```
- **partial**（本 Story 只能 close 一部分，典型：跨 component 项的本端）：
  1. 翻 `[status:partial]`
  2. 历史子段加一行 `pending → partial` by Story <短格式>
  3. 残余路径**新立** FU（不嵌套），用本 FU 的 `关联` 字段交叉指 `FU-X.Y.Z-residual`
- **跳过**（判断"与本 Story scope 不直接相关"或"resolve 会让 scope creep"）：不动条目，按 answer-policy.md 自决

**严格禁止**（pre-commit hook gate ② 会真拒，不是建议）：
- ❌ **老 inline 后缀模式** —— 不要写 `— **Resolved by Story X.Y** (date): ...` 或 `— **Partial resolution by Story X.Y** (date): ...` 拼接到 bullet 末尾。schema v1 §3.1 已废弃此模式，pre-commit hook gate ② 检测到新增此类行直接拒 commit。**status 字段 + 历史子段才是真值**。
- ❌ 因 deferred 项把 scope 扩大到 acceptance criteria 之外（违反 single-story 原则）
- ❌ 写"假性 resolved"（没真改代码就翻 status）；不确定就跳过
- ❌ 写 `FU-RETRO-*` 命名空间到 deferred-work.md（归 sprint-status retro_action_items；schema v1 §3.2）
- ❌ 直接编辑 `<!-- AUTO-GENERATED-BUCKETS-* -->` 块（用 `bash .claude/harness/scripts/grep_deferred_buckets.sh --emit-section1` 重新生成）

详细 schema 写入约束 + reference example 见 `.claude/harness/prompt-suffixes/bmad-build-implement-suffix.md` 的 `deferred-work schema v1 写入约束` 段。"""


# --- build pipeline blocks (v0.2.0+) ----------------------------------------

BUILD_CONTRACT_BLOCK = f"""**bmad-build-auto 调度契约（harness 强制）**：

1. 用 Skill 工具调用 `bmad-build-auto`，把上面的「Build intent」作为它的调用意图。一直跑到它按自身 HALT 协议给出终态（`done` / `blocked` / `ready-for-dev`）为止，中途不要停下来汇报，等子 agent 或全量测试的时候也不要结束本轮。
2. 它要求的子 agent 会在后台运行，传了 `run_in_background: false` 也一样。bmad-build-auto 无人值守，每个子 agent 都要等到它的结果（完成通知或落地的产物）再往下走，怎么等、怎么认中途通知见下面「结束标记和后台子 agent」一节。
3. 进入 step-02 写 spec **之前**，先 Read `.claude/harness/prompt-suffixes/bmad-build-auto-suffix.md`，按其中要求写 spec：slug = story key 原文、frontmatter `context:` 挂实现清单、cross_story_artifacts / planning_artifacts 声明、epic 第一个 story 的继承段、deferred 注入项处理。
4. git：只允许 bmad-build-auto Finalize 步骤自己创建的本地 commit。禁止 push、建 / 切分支、打 tag、amend、rebase、reset、stash、checkout 别的文件。harness 会在你返回后审计 `harness/<KEY>/start..HEAD` 区间。
5. 不要改 `{_ARTIFACTS_REL}/sprint-status.yaml`（harness build-sync 统一推进）；新的延后项走 spec frontmatter `deferred:`，不要直接写 `{_DEFERRED_WORK_REL}`（spec Tasks 要求翻转既有 FU 状态的除外）。
6. 若 bmad-build-auto 因 `uv` 不可用、`no subagents` 等环境原因 HALT，原样报告它的输出，不要绕过它直接实现代码。"""

# Issue #53: after #46 the internal review still found almost no high (uag-duo epic 7: 481
# findings, 0 high; codex on the same stories 28, 5 high). #46 covers calls into other
# modules; what was left were problems inside one module that only show when one thinks
# about the running system, and findings rejected because the fix would be "a new mechanism".
BUILD_SEVERITY_BLOCK = """**review 的运行场景和定级（issue #53）**：同样在 step-04 和 B3 生效。

1. 启动 edge-case-hunter、verification-gap 和项目自己加的层时，prompt 末尾再接一段：「把这次改动放到真实运行环境里想一遍，diff 涉及哪几项就查哪几项：两个请求同时第一次写（先查后写有没有锁或唯一约束，数量上限会不会被并发突破）；多步流程做到一半进程被杀、超时或重试；重启、升级、回滚之后旧数据和旧配置还在；同一台机器或同一个库上有另一套部署（清理、恢复、按名字查找会不会碰到别人的）；请求被重定向或走代理时，令牌和内部头会不会带到别的主机；被拒绝的请求量很大时，写库、起协程、占连接有没有上限。每条写出具体的触发步骤。」
2. triage 按后果定级，和修起来多大无关：能越权、泄漏凭据、丢数据或写坏数据、让计费出错、拖垮服务的是 high；要特定条件才触发的不因此降级，把条件写出来即可。
3. 「要新增机制」「超出本 story 范围」「改动太大」说的是修复成本，不能当 reject 的理由。finding 成立就保留原来的严重度：范围内能修的修掉，修不了的 defer 进 `deferred:` 并写上 `severity`。reject 只用于 finding 本身不成立。
4. 以「实际不会发生」为由 reject 时，写出触发它需要的具体条件，以及代码里哪一处排除了这个条件（文件和行号）。写不出来就按成立处理。"""

# Issue #64: BMad 7.x renamed what the rest of this suffix (and pipeline.md) calls the
# spec, its finished status and the review loop. One table instead of a second suffix.
BMAD7 = (_REPO_ROOT / "_bmad/method/scripts/tickets.py").is_file()
BMAD7_WORDS = """- 「spec」「spec 文件」指 ticket 的 build 产物，路径由 `tickets.py find <ref>` 的 `plan` 给出（`<type>-<slug>-result.md`，沿用旧文件时是 `-plan.md`），也可以用 `python3 .claude/harness/scripts/harness-state.py <story key> --story-md` 取。文件名不由你定。
- 「spec 是 done」指 `status: built`。`done` 由 harness 合流或收口之后标，你不要写 `done`，也不要跑 `tickets.py mark <ref> done`。
- `bad_spec` 指 `bad_plan`，`Spec Change Log` 指 `## Plan Change Log`。
- `sprint-status.yaml` 指 ticket 树（story 和状态）加 `harness-ledger.yaml`（retro 行动项），两样都不要改。`tickets.toml` 和 story 文件也不要改，唯一的例外是 bmad-build-auto 自己规定的 `tickets.py note`。"""
BUILD_BMAD7_BLOCK = f"""**这个项目用 BMad 7.x**：本后缀和 harness 文档沿用 6.x 的叫法，按下面的对应关系读：

{BMAD7_WORDS}

另外三条只在 7.x 生效：

1. intent 写着 `review: thorough`。调用 render_skill.py 时要带 `--set workflow.review=thorough`，收尾后产物的 frontmatter 应该是 `review: thorough`，`lenses_ran` 里有全部 thorough 组的 lens。漏了这个参数只会跑一个 lens。
2. 走 oneshot 路线时没有实现子 agent，`context:` 里挂的实现清单（bmad-build-implement-suffix.md）由你自己先读再动手。
3. 停在 `blocked` 时照 HALT 协议跑 `tickets.py mark`，让 `blocked_reason` 落进产物，harness 靠它判断怎么续。"""
OTHER_BMAD7_BLOCK = f"""**这个项目用 BMad 7.x**：harness 文档沿用 6.x 的叫法，按下面的对应关系读：

{BMAD7_WORDS}"""

# Issue #46: on frontend-only diffs the internal review judged backend-contract
# bugs false (the callee is not in the diff): 401 findings, 0 high; codex found
# 22 high on the same stories. The triage runs in the agent that runs
# bmad-build-auto (step-04), so the rules go into the build suffix; the reviewer
# layers are context-free sub-agents, so the agent appends one paragraph to them.
BUILD_REVIEW_CONTRACT_BLOCK = """**review 里的跨模块调用（issue #46）**：bmad-build-auto 的 step-04 review 和 triage 由你执行，下面三条在这一步生效，B3 的 follow-up review 同样适用。

1. diff 调用了别的模块的接口（前端调后端 API、服务调别的服务、调共享库里的写操作）时，问题常出在被调用方怎么实现，而 diff 里只有调用方。启动各 review 层子 agent 时，在 edge-case-hunter、verification-gap 和项目自己加的层（blind-hunter 按设计只看 diff，不加）的 prompt 末尾接上这一段：「diff 调用了别的模块的接口时，找到被调用接口的实现读一遍：它接受什么样的请求（参数、必填项、范围字段如 org_id）、按什么范围取数据或判权限、有哪些副作用（级联删除、状态翻转、凭据轮换、整包覆盖）、失败或结果未知时返回什么。按被调用方的真实行为判断这次调用对不对，引用被调用方的文件和行号。」triage 核实这类 finding 时，你自己也要读被调用接口的实现，不能只看 diff 里的调用方。
2. triage 把一条 finding 判成 `false`、或因为「被调用方会处理」「后端只看某个字段」之类的理由 reject 时，证据里要写出被调用方代码的文件和行号（如 `services/org/scope.go:88-104`），说明那段代码为什么让 finding 不成立。写不出被调用方的位置，就判 `maybe-false`，按 step-04 的规则写清楚要查什么才能定论（如果成立会是 medium 或 high 的，照常走 defer 记进 spec 的 `deferred:`），不要判 `false`。
3. 被判 `false` 的 finding，不要为它补测试用例去钉住当前的实现形状（例如断言「请求不带 org_id」）。这样的用例会把一个可能错误的请求形状固定下来，以后谁修它谁就得先改测试。需要补测试的，只补 finding 和代码都认可的行为。"""

# Issue #49, #58: what build-sync can read is the frontmatter, not the prose.
DEFERRED_STATE_BLOCK = """**延后项写在 frontmatter 里（issue #49、#58）**：把工作交给别的 story 时，一律写成 spec frontmatter `deferred:` 的一项，`location` 以 `Story X.Y` 开头，不要只写在 Never、C-n 或正文里。这一轮把以前某条 `deferred:` 修掉了（follow-up review 常见），在那一条上加 `resolved_by: <哪一轮、哪条 finding>`，只修了一部分的再加 `status: partial`；已经有 FU 管着同一件事的加 `covered_by: FU-X.Y.Z`。不要删条目，导入按位置编号。"""

# Issue #57: a command left behind by a sub-agent brought a throw-away environment
# back up after the story was closed out.
BACKGROUND_BLOCK = """**后台命令和一次性环境（issue #57）**：要在后台跑的命令（开发服务器、`dev/up.sh` 之类起环境的脚本）用 `python3 .claude/harness/scripts/superh.py bg <story key> -- <命令>` 起，不要用 `&`、`nohup` 或后台 Bash；它登记进程、把输出写进文件（`LOG=`），收尾时能一起结束。返回之前跑 `python3 .claude/harness/scripts/superh.py leftovers <story key> --stop`，自己起的容器和 compose 项目自己停掉，在返回报告里写一行「没有留下后台进程」或者留下了什么、为什么。你派的子 agent 也遵守这一条，派它时把这一段带上。"""

BUILD_DEFERRED_NOTICE_BLOCK = """**Deferred-work 注入提示（C11）**：「Build intent」里可能带一段 `## Deferred-work 待消化提示（auto-injected by C11）`，由主 agent 用 `grep_pending_deferred_for_story.sh <KEY>` 生成，列出 target 指向本 story、仍 open 的 FU 条目；`[epic-backlog]` 之后是本 epic 没指定 story 的遗留项（`[target:Epic N]`），门槛更高，本 story 本来就要改到那块代码才纳入。它是规划阶段的参考上下文，不是额外目标：按 `bmad-build-auto-suffix.md` §3 处理（自然范围内的写成 task + ledger 翻转 task，会膨胀范围的放过）。为空时跳过。"""


BUILD_SLOT_CMD = "python3 .claude/harness/scripts/superh.py build-slot --"


def _build_slots() -> int:
    """super-harness launch exports SUPERH_BUILD_SLOTS (parallel.yaml build_slots) to
    the worker; > 0 means compiles go through `superh.py build-slot` (issue #34)."""
    try:
        return max(0, int(os.environ.get("SUPERH_BUILD_SLOTS") or 0))
    except ValueError:
        return 0


def _slotted(cmd: str) -> str:
    return cmd if not _build_slots() or "build-slot" in cmd else f"{BUILD_SLOT_CMD} {cmd}"


def _build_slot_block() -> str:
    n = _build_slots()
    return (f"**编译令牌（super-harness build_slots: {n}）**：整台机器同一时间最多 {n} 路在编译，多了会把内存吃光，"
            f"worker 会被宿主回收。编译、测试命令（项目验证命令，cargo / npm / mvn / go / gradle 的 build、test、check、"
            f"clippy 之类）一律写成 `{BUILD_SLOT_CMD} <命令>`，复合命令整条加引号："
            f"`{BUILD_SLOT_CMD} 'cd crates/x && cargo test'`。拿不到令牌时它会等，没有输出，这是正常的，"
            f"不要因此中断、重试或改成不经过它的写法。你再派子 agent 时把这一段原样带上。")


FLAKY_STAGES = {"2", "3", "4", "5", "chore"}

FLAKY_BLOCK = """**全量测试按负载抖动处理时要留下依据（issue #37）**：全量测试失败、把失败的用例单独重跑又通过，想按「负载抖动」处理继续往下走时，先执行

```
python3 .claude/harness/scripts/superh.py flaky <story key> --test '<失败的用例名>' --excerpt-file <存着失败输出的文件>
```

- 每个失败的用例一个 `--test`，名字写成测试框架报出来的全名（如 `crate::mod::tests::waits_for_event`、`TestFoo/sub_case`）。`--excerpt-file` 放失败输出里关键的那几行（断言、超时、panic 信息），没有文件就用 `--excerpt '<几行原文>'`。摘录是空的会被拒收（`STATUS=halt`，issue #61）：回日志里重新摘；日志确实没留下来才用 `--no-excerpt '<为什么>'`。命令会自己记下当时的 load average、CPU 数，以及本流水线同时在跑的命令（输出里的 `CONCURRENT=` 行）。
- 说不出是哪个用例失败的（输出被截断、没留下来），不能按抖动处理：重跑一次全量测试拿到用例名；还是拿不到就按失败处理。
- 命令输出 `REPEATED=` 时，这个用例已经在别的 story 里被判为抖动过，在返回报告里写一句，不要自己改用例或跳过它。
- 在 spec 的验证记录（`## Auto Run Result` 或 Verification）里写一行：哪些用例按负载抖动处理、单独重跑通过、当时的 load average，`CONCURRENT=` 列出了流水线自己的命令时也写上。"""


# issue #43: build agents ran Go's full suite while the web suite, a sub-agent's
# vitest run or `dev/up.sh` image builds were going on the same machine; the load
# they made (up to 22 on 4 cores) then failed timing-sensitive tests that were
# written off as load jitter. One heavy command at a time, in the order of
# verification_commands, for the agent and everything it dispatches.
HEAVY_SERIAL_STAGES = {"build", "implement", "2", "4", "chore"}


def _heavy_serial_block() -> str:
    text = """**全量测试和镜像构建一次只跑一套（issue #43）**：同一台机器上，全量测试、镜像构建这类重命令不要同时跑，例如 `go test ./...`、vitest / jest 全量、`cargo test --workspace`、`mvn verify`、`docker build`、`dev/up.sh`。几套叠在一起，负载会到 CPU 数的几倍，测试里的超时和等待因此失败，事后又被当成负载抖动。
- 按项目级验证命令（`verification_commands`）列出的顺序跑，一条跑完再跑下一条。不要用 `&`、后台 Bash 或几个子 agent 同时跑。
- 你派出的子 agent 也遵守这一条，派它时把这一段原样带上。子 agent 在跑全量测试或构建时，你不要同时跑另一套，等它结束再跑。
- 单个用例、单个包的定向测试不受限制。"""
    if _build_slots():
        text += "\n- 编译令牌（build-slot）管的是几路 lane 之间，同一路里的重命令仍然一次一套。"
    return text


# issue #42: Claude Code runs every sub-agent in the background — passing
# `run_in_background: false` changes nothing, the call returns "Async agent
# launched" and a completion notification arrives later. An agent that ends its
# turn while waiting sends its dispatcher a notification that looks final but
# isn't ("Waiting for the full test run"), and nested notifications sometimes land
# one level too high (#20). So every dispatched agent ends its final message with
# a fixed marker line; the dispatcher treats a notification without it as interim
# and accepts only marker + artifacts (pipeline.md §−1 (a)).
RESULT_MARKER = "SUPERH_RESULT:"
RESULT_STAGE_NAMES = {"4": "codex-fix", "6": "retro"}


def result_stage_name(stage: str) -> str:
    return RESULT_STAGE_NAMES.get(stage, stage)


def _completion_block(stage: str) -> str:
    name = result_stage_name(stage)
    return f"""**结束标记和后台子 agent（issue #42）**：
1. 任务真正结束时（做完了、按规则停下了、或者出了意外），最终返回 message 的最后一行写结束标记，单独一行，前后不加别的字：

   ```
   {RESULT_MARKER} <对象> {name} <ok|blocked|failed>
   ```

   `<对象>` 写 story key；没有 story key 的任务写 prompt 里给的对象（epic retro 和 retro 残余处理写 `epic-<N>`，retro 行动项兑现写行动项编号）。`ok` 是按 prompt 做完了；`blocked` 是按规则停下、要人处理（bmad-build-auto HALT blocked 也写这个）；`failed` 是其他意外。派你的一方把没有这一行的消息一律当作中途消息，不验收，也不往下走。所以还在等子 agent 或命令时不要写这一行，也不要结束本轮。
2. 你派的子 agent 一律在后台运行：传了 `run_in_background: false` 也一样，工具结果是 `Async agent launched`，它做完时你会收到一条完成通知。派出之后、拿到结果之前不要结束本轮：你一结束，派你的一方收到的就是一条中途消息；lane 模式下 headless 进程还会直接退出，子 agent 被一起结束。等的时候用前台 Bash 循环检查它负责的产物有没有落地（spec 的 status、Tasks 勾选、它该写的文件），每次两三分钟（太长的前台命令可能被自动转到后台，转过去就不算在等了）；环境不许前台 `sleep` 时，在 `python3 -c` 里用 `time.sleep` 轮询。一轮结束，看有没有新的完成通知，没有就再开一轮。后台 Bash 和 Monitor 不能代替这一步：它们在跑的时候你的本轮照样会结束。
3. 派子 agent 时，description 以 story key 开头，再写它做什么（如 `<KEY> implement`、`<KEY> review`）。完成通知送错了地方时，别人靠 description 认出它是谁派的。
4. 完成通知只是一个信号，往下走之前核对它负责的产物。它的 prompt 带着本节时，最后一行应当是结束标记；没有这一行，或者产物还没落地，就是中途通知：继续等，不要重派，可以用 SendMessage 问它进度。bmad-build-auto 自己的 review 子 agent 不带本节，按它的返回格式和产物判断。
5. 嵌套子 agent 的完成通知有时送不到你这里（issue #20）。通知迟迟不来、而那个子 agent 负责的产物已经落地时，按产物继续，在返回报告里写一行「<子 agent 描述> 的完成通知没有送到，按产物继续」；产物没落地就继续等，不要因为没有输出就判它卡住。反过来，收到不是你直接派出的子 agent 的完成通知时，不要自己接着做那一步，用 SendMessage 把原文转给派它的那个子 agent，开头写「这是你派的 <描述> 的完成通知，按它继续」。"""


# issue #40 / #41: a lane worker fast-forwarded the shared submodule mainline
# before its lane merged; in run-inline the main agent advancing it after B4 was
# twice flagged by the follow-up review as breaking the spec's "never advance
# the mainline" rule. One rule, worded per mode. super-harness launch exports
# SUPERH_WORKTREE to the worker, so its presence means lane mode.
SUBMODULE_STAGES = {"build", "implement", "4", "chore"}


def _submodule_block(stage: str) -> str:
    if not (_REPO_ROOT / ".gitmodules").is_file():
        return ""
    lane = bool(os.environ.get("SUPERH_WORKTREE"))
    head = ("**子模块（本仓库有 .gitmodules）**：子模块里的改动只提交到本 story 自己的子模块分支，"
            + ("lane 模式下 super-harness prepare 已经在子模块里切到本路分支（`<分支前缀><story key>`），沿用当前分支，"
               if lane else "没有现成的就在子模块里 `git switch -c story/<story key>`，")
            + "然后在父仓库提交子模块指针。不要快进、合并或推送子模块的共享主线（parallel.yaml `submodules` 配的主线分支、"
            "上游 remote 的主线分支），项目语境或 spec 写了直接快进的也一样。")
    if lane:
        mode = ("本次是 lane 模式（/super-harness:run）：子模块主线由 super-harness integrate 合流时前移。"
                "review 时不要因为主线没有前移判 finding。")
    else:
        mode = ("本次是 run-inline 模式：子模块主线由主 agent 在 B4 build-sync 之后用 `superh.py submodule-advance` 前移，"
                "这是 harness 的流程步骤。review 看到 story 收口时主线被前移，不算违反「不前移主线」一类的规则，不要判成 finding；"
                "子 agent 自己仍然不前移。")
    fix = ("\n\n改了子模块里的文件，先进子模块提交，再交回：`harness-commit.py 4` 只 stage 父仓库里的子模块指针，"
           "子模块里还有没提交的改动时它会 halt 并输出 `SUBMODULE_DIRTY=<路径>`。") if stage == "4" else ""
    return head + mode + fix


def _verification_block() -> str:
    cmds = [_slotted(ln.strip()) for ln in get_verification_commands().splitlines() if ln.strip()]
    if not cmds:
        return "**项目级验证命令**：harness-project-config.yaml 未配置 verification 命令；spec `## Verification` 按 bmad-build-auto 默认规则填写。"
    bullets = "\n".join(f"- `{c}`" for c in cmds)
    return f"""**项目级验证命令**（来自 harness-project-config.yaml；spec `## Verification` 的 Commands 至少包含这些，环境跑不了的在 `## Auto Run Result` 写明跳过原因）：

{bullets}"""


BUILD_SELF_REPORT_BLOCK = """**返回报告（强制，stop 前最后一步）**：最终返回 message 必须包含：
1. bmad-build-auto 的终态 status 与 blocking condition（如有）；
2. spec 文件路径；
3. 用 Bash 实跑的 `git status --porcelain` 完整输出（代码块）；
4. 用 Bash 实跑的 `git log --oneline harness/<KEY>/start..HEAD` 输出（代码块）；
5. 最后一行是结束标记 `SUPERH_RESULT: <KEY> build <ok|blocked|failed>`（见「结束标记和后台子 agent」一节），只在 bmad-build-auto 给出终态之后写。

不要凭记忆复述——主 agent 会拿这些输出和 build-verify 的审计结果交叉核对。"""

BUILD_ANSWER_POLICY_NOTE = """**intent 不清时**：bmad-build-auto 遇到 intent gap 会 HALT blocked，不会提问。下面的代答政策 + 项目语境若能把多种读法收敛到唯一一种，就按那种读法规划（把依据写进 spec Design Notes）；收敛不了，就让它照常 HALT blocked，harness 会把问题交给 solo-dev。"""

FIX_MARKER_BLOCK = """**禁止过程 marker 文件**：环境受限导致没跑成的检查（mvn / java / docker 不可用等），写进你那条处理记录的说明里（或最终返回 message），**不要**另写 `<KEY>.maven-skipped.json` / `<KEY>.sandbox-skipped.json` 之类的 marker 文件——harness-commit.py 会自动剔除它们（`AUTO_FIXED=process-marker`），徒增 commit 噪音。"""

IMPLEMENT_MARKER_BLOCK = """**禁止过程 marker 文件**：sandbox / 环境受限导致的检查跳过（mvn / java / docker 不可用等），在你的返回报告里写明「哪条命令没跑、为什么」，由 bmad-build-auto 记进 `## Auto Run Result`。**不要**另写 `<KEY>.maven-skipped.json` / `<KEY>.sandbox-skipped.json` 之类的 marker 文件。"""


def resume_block(stage):
    """Emit per-stage resume convention. Only the current stage's progress source is included."""
    return f"""**断点续作约定**：如果你启动时发现 worktree 已有变更（说明上一次本任务被中断、未由主 agent 清理）或本 story 文件 / progress JSON 里已有部分进度记录，**先读已有产物，跳过已完成项，从中断点续作**。每完成一项原子工作（例如修复一条 finding），立即把进度写入相应 progress 来源——这样下次中断也能续接：
{RESUME_PROGRESS_LINES[stage]}

中断恢复 ≠ 重新发现已经发现的问题——已进度文件里出现的 finding 都视为"已处理"，不要重新 review / 重新决议。"""


# Which stages get the resume block.
RESUME_STAGES = {"2", "4", "5"}

# Which stages get the deferred-scan block (only stage 2 — see §L rationale).
DEFERRED_SCAN_STAGES = {"2"}

# Q6 全栈贯通 review block — only stage 2 (dev implementation).
Q6_STAGES = {"2"}

# §N — only stage 5 emits the strict review-progress schema + extra-artifact ban.
STAGE5_SCHEMA_STAGES = {"5"}

# §O — only stage 1 emits the deferred-work injection notice (paired with the
# main-agent-prepended `## Deferred-work 待消化提示` section).
STAGE1_DEFERRED_INJECTION_NOTICE_STAGES = {"1"}

# Issue #8 — process-marker ban. Stage 2 (legacy dev) records skips in
# dev-result.json; stage 4 (codex fix round, both pipelines) and `chore`
# (retro-fulfill) have no dev-result.json, so they get the generic wording.
NO_PROCESS_MARKER_STAGES = {"2"}
FIX_MARKER_STAGES = {"4", "chore"}

# Issue #9 finding 2 — task-tools ban on every stage. The observed polluters
# were stages 2/4/5 (+run-test, removed in 0.3.0), but any subagent with tool access can trash
# the orchestrator's task list — same all-stages posture as GIT_STATUS_STAGES.
TASK_TOOLS_BAN_STAGES = {"1", "2", "3", "4", "5", "6", "chore"}

# §M — git status self-report goes on every stage (1/2/3/4/5/6). The 2-7
# main.go incident showed even stage 1 (/bmad-create-story) can spill changes.
GIT_STATUS_STAGES = {"1", "2", "3", "4", "5", "6", "chore"}

VALID_STAGES = {"build", "implement", "chore", "1", "2", "3", "4", "5", "6"}


SUFFIX_MARKER_PREFIX = "[harness-suffix "


def _suffix_dir() -> Path:
    """`<git-common-dir>/super-harness/suffix`: outside every worktree (writing
    there never dirties the tree bmad-build-auto needs clean), shared by the
    main worktree and all lanes, and where superh.py looks for it."""
    try:
        r = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                           capture_output=True, text=True, timeout=30)
        common = r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        common = ""
    if common:
        return Path(common) / "super-harness" / "suffix"
    import tempfile
    return Path(tempfile.gettempdir()) / "harness-suffix"


def write_suffix_file(stage: str, text: str) -> str:
    """Write the suffix under its content hash; return the two-line reference."""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
    d = _suffix_dir()
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{stage}-{digest}.md"
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        tmp = d / f".{stage}-{digest}.{os.getpid()}.tmp"
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    return (f"**调度契约、代答政策和项目语境**：在 `{path}`。开始任何工作之前，先用 Read 读完这个文件，"
            f"按其中的要求执行，它和本 prompt 正文同样有效。\n"
            f"{SUFFIX_MARKER_PREFIX}{stage} {digest}]")


def build_suffix(stage: str) -> str:
    slot = [_build_slot_block()] if _build_slots() else []
    sub = [b for b in [_submodule_block(stage)] if b and stage in SUBMODULE_STAGES]
    blocks = []
    heavy = [_heavy_serial_block()] if stage in HEAVY_SERIAL_STAGES else []
    done = _completion_block(stage)
    if stage == "build":
        blocks = [BUILD_CONTRACT_BLOCK, BUILD_DEFERRED_NOTICE_BLOCK, _verification_block(), *slot, *heavy, *sub,
                  FLAKY_BLOCK, TASK_TOOLS_BAN_BLOCK, BUILD_SELF_REPORT_BLOCK, done, BUILD_ANSWER_POLICY_NOTE,
                  ANSWER_POLICY_BLOCK]
        if BMAD7:
            blocks.insert(1, BUILD_BMAD7_BLOCK)
        blocks.insert(1, BUILD_REVIEW_CONTRACT_BLOCK)
        blocks.insert(2, BUILD_SEVERITY_BLOCK)
        blocks.insert(3, DEFERRED_STATE_BLOCK)
        blocks.insert(-3, BACKGROUND_BLOCK)
        return "\n\n---\n\n".join(blocks)
    if stage == "implement":
        blocks = [Q6_FULLSTACK_REVIEW_BLOCK, IMPLEMENT_MARKER_BLOCK, *slot, *heavy, *sub, BACKGROUND_BLOCK, FLAKY_BLOCK, TASK_TOOLS_BAN_BLOCK,
                  done, ANSWER_POLICY_BLOCK]
        return "\n\n---\n\n".join(blocks)
    if BMAD7:
        blocks.append(OTHER_BMAD7_BLOCK)
    blocks += slot + heavy + sub
    if stage in ("4", "chore"):
        blocks.append(BACKGROUND_BLOCK)
    if stage in RESUME_STAGES:
        blocks.append(resume_block(stage))
    if stage in DEFERRED_SCAN_STAGES:
        blocks.append(DEFERRED_SCAN_BLOCK)
    if stage in Q6_STAGES:
        blocks.append(Q6_FULLSTACK_REVIEW_BLOCK)
    if stage in STAGE1_DEFERRED_INJECTION_NOTICE_STAGES:
        blocks.append(STAGE1_DEFERRED_INJECTION_NOTICE_BLOCK)
    if stage in STAGE5_SCHEMA_STAGES:
        blocks.append(STAGE5_PROGRESS_SCHEMA_BLOCK)
    if stage in NO_PROCESS_MARKER_STAGES:
        blocks.append(NO_PROCESS_MARKER_BLOCK)
    if stage in FIX_MARKER_STAGES:
        blocks.append(FIX_MARKER_BLOCK)
    if stage in FLAKY_STAGES:
        blocks.append(FLAKY_BLOCK)
    if stage in TASK_TOOLS_BAN_STAGES:
        blocks.append(TASK_TOOLS_BAN_BLOCK)
    if stage in GIT_STATUS_STAGES:
        blocks.append(GIT_STATUS_SELF_REPORT_BLOCK)
    blocks.append(done)
    blocks.append(ANSWER_POLICY_BLOCK)

    # Two newlines + horizontal rule between blocks for clean rendering when pasted into a prompt.
    return "\n\n---\n\n".join(blocks)


def main():
    parser = argparse.ArgumentParser(description="Emit standardized subagent prompt suffix")
    parser.add_argument("stage", help="build / implement / chore / 3 / 4 / 6 (legacy: 1 / 2 / 5)")
    parser.add_argument("--file", action="store_true",
                        help="write the suffix to <git-common-dir>/super-harness/suffix/ and print a short "
                             "reference to append instead (issue #21)")
    args = parser.parse_args()
    stage = args.stage.strip()

    if stage not in VALID_STAGES:
        print(f"unknown stage: {stage!r}; expected one of {sorted(VALID_STAGES)}", file=sys.stderr)
        sys.exit(2)

    text = build_suffix(stage)
    print(write_suffix_file(stage, text) if args.file else text)


if __name__ == "__main__":
    main()
