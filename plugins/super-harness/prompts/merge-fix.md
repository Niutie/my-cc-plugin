# 合流冲突处理：story `{{KEY}}`

super-harness 正在把 story `{{KEY}}` 的分支 rebase 到 sprint 分支最新提交上，遇到了代码冲突。账本类文件（`sprint-status.yaml`、`harness-ledger.yaml`、`deferred-work.md`、`epic-N-context.md`，BMad 7.x 的 ticket 备注）脚本已经自动处理过，剩下的需要你解决。

| 项 | 值 |
|---|---|
| lane worktree（rebase 进行中） | `{{WORKTREE}}` |
| 冲突文件 | {{CONFLICT_FILES}} |
| 这一路第几次合流冲突 | {{CONFLICT_ATTEMPT}} |
| 和哪几路冲突（上次冲突之后新合入、改过这些文件的） | {{CONFLICT_WITH}} |
| 本 story spec | `{{SPEC}}`（可能为空，在 lane worktree 里用 `python3 .claude/harness/scripts/harness-state.py {{KEY}} --story-md` 找；ticket 树正冲突时读不出来，先解掉那几个文件） |

你的 Bash 工作目录不是 lane worktree。每条命令都写成 `cd {{WORKTREE}} && ...`，或者用 `git -C {{WORKTREE}}`。不要改主 worktree 里的任何文件。

`parallel.yaml` 配了 `submodules` 的子模块，指针和兼容清单的冲突脚本已经处理过（在子模块里合并两边、改指针、改清单）。冲突文件里还有子模块路径，说明子模块里两边改了同一处代码：进子模块解决，在子模块里提交合并结果，再回父仓库 `git add <子模块路径>` 和兼容清单。不要动子模块的主线分支，合流成功后脚本会快进它。

不是第 1 次时，之前的冲突已经解过一次，留在了本 story 的提交里。这次 rebase 只是又撞上了后来合入的那几路，只处理和它们的冲突。之前解好的部分不要重新取舍，除非新合入的改动让它不成立。

## 步骤

1. 弄清两边各自想做什么：
   - `git -C {{WORKTREE}} status`、`git -C {{WORKTREE}} diff`：冲突现场。
   - `git -C {{WORKTREE}} show REBASE_HEAD`：本 story 正在重放的这个提交。
   - `git -C {{WORKTREE}} log --oneline -5 HEAD -- <文件>`：sprint 分支上最近改过这个文件的提交，提交信息里通常带着另一条 story 的 key；需要时读那条 story 的 spec。
2. 逐个文件解决冲突，保留两边的意图。两边都在加东西时一般都要保留；两边改同一段逻辑时，以 sprint 分支（已经合入、已经测过的代码）为基础，把本 story 的改动重新叠上去。
3. 每解决一个文件：`git -C {{WORKTREE}} add -- <文件>`。全部解决后：
   ```bash
   cd {{WORKTREE}} && GIT_EDITOR=true git -c core.hooksPath=/dev/null rebase --continue
   ```
   如果后面的提交又冲突，重复 1 到 3，直到 rebase 结束（`git -C {{WORKTREE}} status` 不再显示 rebase in progress）。
4. rebase 结束后在 lane worktree 里跑项目的验证命令：
   ```bash
   cd {{WORKTREE}} && python3 -c 'import sys; sys.path.insert(0, ".claude/harness/scripts"); import harness_config as h; print(h.get_verification_commands())'
   ```
   按输出执行。验证失败而且原因出在你的合并上，就修好，用一个新提交记录（`fix({{KEY}}): resolve merge with <另一条 story key>`），提交前确认只改了合并相关的文件。

## 禁止

- `git rebase --abort`、`git rebase --skip`、`git reset`、`git checkout <分支>`、删除或移动 tag。不要把 lane 重新 rebase 到别的提交上，只在现在这次 rebase 里解冲突、`rebase --continue`。
- 为了让冲突消失而直接整份取某一边（`--ours` / `--theirs`），除非你确认另一边的改动已经被这一边完整包含。
- 改动与冲突无关的文件。

## 遇到这些情况就停下

- 两边的需求本身互相矛盾，需要产品层面的取舍。
- 冲突牵涉的范围大到需要重新设计。

停下时不要继续 rebase，保持现场。

## 返回

用中文列出：每个冲突文件怎么解决的（各一行），验证命令的结果，最后附上 `git -C {{WORKTREE}} status` 的完整输出。如果停下了，第一行写 `NEEDS_PERSON: <原因>`。

最后一行写结束标记，单独一行：解决完写 `SUPERH_RESULT: {{KEY}} merge-fix ok`，停下了写 `SUPERH_RESULT: {{KEY}} merge-fix blocked`，出了别的意外写 `SUPERH_RESULT: {{KEY}} merge-fix failed`。调度者把没有这一行的消息当作中途消息。

你派的子 agent 一律在后台运行（传了 `run_in_background: false` 也一样）。等它出结果之前不要结束本轮，也不要写结束标记。验证命令一条跑完再跑下一条，不要同时跑两套全量测试或镜像构建。
