# bmad-retrospective prompt suffix（BMad 7.x）

> 只在 BMad 7.x 项目里用（`_bmad/method/scripts/tickets.py` 存在）。6.x 用 `bmad-retrospective-suffix.md`。
>
> 7.x 的 bmad-retrospective 没有 6.x 的五个 Phase，也没有 `sprint_status.py` 和 Action items 段。
> 它写一份 `<epic 目录>/epic-<slug>-retrospective.md`，内容是 epic 小结、环境改进、verdict。
> harness 还需要一段能解析的行动项和一次 deferred-work 分诊，都由本文件补上。

## 1. 调用和写文件的范围

- 用 `-H <EPIC_REF>` 调用，`EPIC_REF=` 和文档路径 `RETRO_FILE=` 取自 `python3 .claude/harness/scripts/sprint-status.py epic-ref <N>`。
- skill 规定 headless 时除了 retro 文档不改别的文件。这里放宽一处：第 4 节的分诊要改 `deferred-work.md`。其余照 skill 的规定，epic 文件、story 文件、build 产物、ticket 状态都不改，也不跑 `tickets.py mark`。
- 不做 git 操作。文档由 stage ⑥ 的 `harness-commit.py 6` 提交。
- 同一个 epic 重跑 retro 时直接改写这份文档，不另起文件名。

## 2. 写文档之前先收集

- `bash .claude/harness/scripts/run_retro_self_audit.sh <N-1>`：首行是 `RETRO_SELF_AUDIT: no-config` 时忽略输出；脚本失败也不阻断。输出是表格时，核对每一行的 evidence，写进文档的 epic 小结。
- 上一个 epic 的行动项在 `harness-ledger.yaml` 的 `retro_action_items.epic-<N-1>-retro`，逐条写清做没做。
- 并行跑的 epic 有一份合流记录：`$(git rev-parse --git-common-dir)/super-harness/epic-verify/epic-<N>.md`。文件存在就读，处理办法见 `bmad-retrospective-suffix.md` 的「并行运行的合流记录」一节。
- 本 epic 的 `*.codex-review.md`、各 build 产物的 Review Triage Log 和 `deferred:`，在 `_bmad-output/implementation-artifacts/` 和 epic 的 `tickets/` 目录。

## 3. 文档末尾追加 Action items（强制）

在 skill 自己的内容之后加一个 H2，标题含 `Action items`。Environment improvements 里建议做、还没做的每一条，加上本 epic 暴露的其他待办，各写成一个 H3：

```markdown
## Action items

### A1 — 给支付回调补超时测试

**Owner**: solo-dev
**Category**: dev
**Success criteria**: 回调超时的用例在 CI 里跑过
```

- code 的字母由 epic 编号定：1 → A，2 → B，26 → Z，27 → AA。数字从 1 起连续递增。
- `**Category**` 只有两个取值。`dev` 是改项目代码、测试、检查命令、AGENTS.md 之类；`harness` 是给 super-harness 或 BMad 的意见。
- 不用编号列表或表格，解析不到时 stage ⑥ 会停下。
- 没有行动项就不写这个 H2。

行动项由 `harness-commit.py 6` 读进 `harness-ledger.yaml`，你不要改那个文件。

## 4. deferred-work 分诊

跑 `bash .claude/harness/scripts/grep_pending_deferred_for_story.sh --epic <N>`，按 `bmad-retrospective-suffix.md`「deferred-work 分诊」一节逐条处理，结果写进文档的 `## Deferred-work 分诊`。那一节说的「epics 文件和 sprint-status 里还没 done 的 story」，在 7.x 里用 `uv run _bmad/method/scripts/tickets.py status` 查。

## 5. verdict

frontmatter 必须有 `verdict: accepted | accepted-with-open-items | rejected`。此时 epic 里的 story 应该都是 `done` 或 `dropped`。`dropped` 的不算没做完。

epic 的 `status` 不由你改。retro 之后由用户让 Sofia（`/bmad-agent-po`）关 epic。
