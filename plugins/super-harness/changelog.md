# super-harness changelog

新条目放最上面。harness-zh 从 super-harness 0.2.0 起并入本 plugin，它 0.1.0 到 0.2.1 的完整记录原样保留在本文件后半部分「harness-zh 历史」一节。`pipeline.md` §1.L 提到的旧流水线说明就在那里的 v0.1.39 及更早条目中。

---

## v0.6.0 — 2026-12-29 — 支持 BMad 7.x（#64 第 3 到 12 条）

6.x 和 7.x 都支持，按 `_bmad/method/scripts/tickets.py` 在不在判断，一个项目只走一条路。6.x 的行为不变。

**适配层**

- 新增 `scripts/harness_bmad.py`，两个版本的差异都收在这里。7.x 项目上，它把 `tickets.py status` 的结果写成 `sprint-status.yaml` 同样布局的文本，调度、依赖判断、看板照旧读。`tickets.toml` 的内容不解析，只在合流时逐行比对备注。
- story key 沿用 `<N>-<M>-<slug>`，N 是 epic 编号，M 是 ticket 编号。slug 优先取 build 产物的文件名，开工之后 ticket 改标题，key 和 git tag 不会对不上。

**排期（第 3 条）**

- 前置 story 要到 `done` 才放行。`tickets.py next` 在前置 `built` 时就放行，那时可能还没合流，所以不用它选 story。
- 没细化、`hitl`、有 `unknown`、带没满足的 checkpoint、前置被 dropped 的 ticket 不派发，`plan`、看板和 `next` 的 `waiting=` 写明原因。issue 没提到 checkpoint：7.3.0 的契约要求由编排器执行，bmad-build-auto 自己不看。`plan_checkpoint` 在 story 细化并确认之后放行，`done_checkpoint` 还不支持，一律不派。
- `ext-` 外部条件的写法定了：写在 `harness-ledger.yaml` 的 `story_dependencies` 里，和 ticket 的 `after` 合并。
- ticket 存在外部 tracker、树在仓库外面、active initiative 指向 program 时停下。

**build（第 4 到 8 条）**

- 产物路径只取 `tickets.py find` 的返回值。issue 和契约文档写的是 `*-plan.md`，7.3.0 的代码对新 ticket 返回的是 `*-result.md`，沿用旧文件时才是 `-plan.md`，两种都认。
- `built` 能通过 build-verify；空实现的 `built` 仍报 `NO_CODE_CHANGE`。B1、B3 中断后按 `built` 正确切入，不重做。`build-sync` 用 `tickets.py mark` 标 `done`。
- 只有挂在 `thorough_lenses` 的 codex 算内置。自定义文件里有 7.x 不认识的键（常见的是 `review_layers`）时，启动检查停下。
- B1、B3 的 intent 写明 `review: thorough`，build-verify 输出 `REVIEW=`，不是 thorough 时给 `WARN=`。
- `keep-patch` 排除 7.x 的产物。`reopen`、`resume` 通过 `mark` 改状态，`blocked_at`、`blocked_reason` 一起清掉。

**retro 和 init（第 9、10 条）**

- 新增 `prompt-suffixes/bmad-retrospective-v7-suffix.md`，要求在 7.x 的 retro 文档末尾追加 Action items，解析代码沿用。行动项写进 `harness-ledger.yaml`。
- 有 retrospective 文件就算 retro 做过。epic 由用户让 Sofia 关，harness 不标。
- pre-commit 的 retro 检查对 ticket 树里新增的 build 产物也触发。
- init 的必需项改成「active initiative 读得出来，里面有带编号的 story」。
- init 在 7.x 项目上自己建 `artifacts_root` 目录和 `deferred-work.md`。7.x 不建这个目录，缺了账本，每条 story 都停在 B0。
- 第一次 retro 之前没有 `harness-ledger.yaml`，`grep_pending_dev_retro_items.sh` 按 0 项处理，不再报错。
- `sprint-status.py` 新增 `epic-ref`（retro 的参数和文档路径）和 `import-v6`（迁移后跑一次，接回行动项和丢失的依赖）。

**并行（第 11、12 条）**

- `copy_paths` 默认加 `.agents/skills`。lane 里的 skill 是断链时 `prepare` 停下，`doctor` 会指出缺哪一项。
- 两路都给同一个 ticket 写了备注时，合流取 sprint 分支的版本，再用 `tickets.py note` 把本路的备注补回去。ticket 文件里还有别的改动的，仍按代码冲突处理。合流后重读一遍 ticket 树，读不出来就挂起。

**升级时注意**

- 跑一次 `/super-harness:update`。已有的 `parallel.yaml` 不会被覆盖：7.x 装给多个 agent 的项目，要自己在 `copy_paths` 里加一行 `.agents/skills`。
- 从 6.x 迁移的步骤见 README「BMad 7.x」。

测试：新增 `bmad7_test.sh`（47 项），`_bmad/` 由上游 7.3.0 的 `setup.py` 生成，ticket 树由上游的 `tickets.py` 读写，bmad-build-auto 和 retro 的产物按契约仿写。需要 `BMAD7_SRC` 指向 v7.3.0 源码，没给时跳过，CI 里必跑。#64 第 11 条的断链和第 12 条的备注冲突，在真的 7.3.0 上复现过。另外用官方安装器装的 7.3.0 新项目实跑了一遍 `/super-harness:init` 和 `/super-harness:run`：两路 worker 用真的 `bmad-build-auto` 各做一条 story，都按 `review: thorough` 跑完并合流，再用真的 `bmad-retrospective` 做 epic retro。没有做的：真的 `/bmad migrate`，以及在 6.12.4 项目上重新实跑。

---

## v0.5.7 — 2026-12-29 — 处理 #48～#63，和 #64 的前两条

**合流和 lane**

- **rebase 过的 lane，基线改对（#48）**。bmad-build-auto 写的 `baseline_revision` 一般是开 lane 时的 sprint 提交，不在 lane 自己的提交里，integrate 配不上新旧 hash，就没有输出 `BASELINE_REVISION_REBASED=`，codex-skipped marker 记成了 rebase 前的起点，补跑时会把别的 lane 算进来。现在这种基线改成 `onto`，spec frontmatter 一起改（`SPEC_BASELINE_MOVED=`）。`harness-state.py <KEY> --codex-base` 给 codex-catchup 取基线，以前写错的 marker 会改用 start tag 并输出 `WARN=`。
- **ff 之后的记录出错不再挂起（#52）**。快进加了 `-q`；`git()` 按 `errors="replace"` 解码，diffstat 把中文长路径截在字符中间也不会抛异常。ff 之后任何一步出错，脚本当场走 already-merged 分支补记，调用栈写进 `ERROR_LOG=`。补记时也会做子模块主线前移，以前这一步会漏。
- **合流记录写全（#52）**。spec 末尾的提交对应表和 `epic-verify/epic-<N>.md` 现在分得清四种情况，都带文件名：改动行变了、只有上下文变了（`REBASE_CONTEXT_COMMIT=`）、账本自动合并、解过冲突。epic 合流记录多三列：只有上下文变了的提交、脚本处理过的文件、合流冲突（和哪一路、交给了谁）。
- **launch 和 integrate 脱离调用方（#61 第 3 节）**。Claude Code 的后台 Bash 调用默认 30 分钟到时限，整个进程组被结束，worker 跟着没了。现在干活的进程在自己的会话里，输出写进 `logs/<KEY>.launch.out` / `.integrate.out`，被结束的只是转述的那个进程；tick 把这一路放进 `orphaned`，`watch` 接着等，它现在也能等 integrate。run.md 要求后台调用都写 `timeout: 7200000`。
- **合流验证失败可以交回 worker（#61 第 1 节）**。`superh.py resume <KEY> --note` 接受 `HOLD_KIND=verify` 和 `build-verify`：worker 的 prompt 带上失败输出、完整日志路径和要点，只修这一处，修完必跑 `verify_command`。每路最多 2 次；第一次由调度者自己发起，之后留给人。
- **`flaky` 拒收空摘录（#61 第 4 节）**。确实没有日志时用 `--no-excerpt "<原因>"`。
- **子模块主线快进到本机仓库（#55）**。`submodules` 每项可以写 `advance: {mode: local-ff, repo, branch}`，integrate 和 `submodule-advance` 都会做：确认仓库在目标分支上、是新提交的祖先，再 fetch 加 `merge --ff-only`。
- **后台命令有登记（#57）**。`superh.py bg <KEY> -- <命令>` 起后台命令，`leftovers <KEY> [--stop]` 列出和结束；worker 退出和 cleanup 时自动结束，run-inline 在 B4 做一次。`parallel.yaml` 的 `story_env_names` 配了命名规则时，会列出名字对得上、还在跑的容器，只列不停。

**codex review**

- **大 diff 直接在后台跑（#56）**。增删 4000 行以上（`CODEX_DETACH_LINES`）不再先等前台超时，脚本自己转到后台、时限 1500 秒，输出 `CODEX_STATUS: started`。4000 是按 issue 里「5000 到 12000 行，8 条里 4 条前台失败」取的，留了一点余量。
- **种子和 vendor 导入可以不送审（#56、#63）**。spec frontmatter 的 `codex_exclude_commits` 或 `--exclude-commit`。脚本造一个合成基底，在临时 worktree 里跑，报告写明基底怎么来的、排除了几个文件、有哪些文件没审。catchup 在 rebase 之后跑时，旧 hash 按 spec 的对应表换成新的。
- **纯文档 story 审文档内容（#60）**。改动只有文档时换一份提示，重点看安全边界、资源上限、失败和并发时的行为、和现有约定的冲突。`codex_focus` 可以覆盖自动判断。
- **内容过滤拒答单独处理（#61 第 2 节）**。`CODEX_STATUS: filtered`、`CODEX_REASON=content_filter`，重跑一次，再被拒按跳过处理，不再 halt。catchup 里用 `--split` 缩小被拒的范围，`--merge-batches --allow-missing` 在报告里写明哪几批没审。
- **补位 reviewer（#62）**。输入改成 `run_codex_review.sh --write-diff` 生成的完整 diff，只去掉逐字节相同的复制和纯改名；要求对运行时、数据库、并发类的怀疑实跑复现；这一轮的修复再审一遍；以「日常碰不到」为由 reject 要写出具体触发条件。
- **用完关掉 broker（#54）**。在 linked worktree 里跑的 review 结束时、lane worktree 删除之前，关掉登记在那个目录名下的 app-server broker。以前留下的用 `--stale-brokers` 查，加 `--close` 才结束。
- **发版 story 之前补跑（#63）**。`harness-project-config.yaml` 新增 `codex_gate_stories`，命中的 story 在 epic 还有没补跑的 marker 时，按 `codex_skip_gate` 提示或不派发。catchup 的修复提交会再过一次 codex。
- **内部 review 的定级（#53）**。build 后缀加了一段运行场景清单（并发首写、中途被杀、升级后的旧数据、同机的另一套部署、重定向带令牌、被拒请求的开销），triage 按后果定级，「要新增机制」不能当 reject 的理由。这一条只改了提示词，有没有效果要看之后几个 epic 的数据。

**账本、retro 和收口**

- **互相推给对方的延后项（#49）**。build-sync 导入时，交给的 story 已经收口的记成 `needs-review`，输出 `DEFERRED_TO_CLOSED_STORY=`。两路并行时，后合流的那一路比对双方的 spec（对方写在正文里的「归 Story X.Y」也认），输出 `MUTUAL_DEFER=`。看板和 epic 合流记录列到 retro 为止。
- **已经修掉的延后项（#58）**。spec `deferred:` 的条目可以写 `resolved_by`、`status: partial`、`covered_by`，按它导入。没标但处理记录提到过的，输出 `DEFERRED_MAYBE_CLOSED=`。
- **§1 总账（#51）**。build-sync、stage 6、retro-fulfill 提交前自动重算；`lint_deferred_work.sh` 多查一项，过期报 `f-stale-section1`；`harness-commit.py ledger-refresh -` 单独重算。
- **桶阈值（#59）**。`harness-project-config.yaml` 的 `deferred_bucket_thresholds`，`update` 不会覆盖。
- **同一天的 retro（#50）**。stage 6 和 ⑥.5 共用一个选择函数：先比文件名里的日期，同一天的取最后入库的，没入库的算最新，有多份时输出 `WARN=`。
- **没收口的 spec（#63）**。`followup_review_recommended: true` 而没跑过 follow-up、Tasks 有没勾的框时，`report ready` 拒收，`build-sync` 停下。`--accept-followup`、`--accept-unchecked` 带理由放行，理由写进提交说明。

**BMad 7.x（#64 第 1、2 条）**

- `check_bmad_runtime.sh` 输出 `BMAD_MAJOR=`，不是 6.x 就 `STATUS=fail`。先看 `_bmad/method/scripts/tickets.py`，再看 `manifest.yaml`。以前认不出版本时放行，现在也停下。
- 安装提示都写成 `npx bmad-method@6 install`。harness-zh 已经淘汰，不做这两条改动。
- 7.x 的排期、build 产物、完成状态、retro 和并行合流（#64 第 3 到 12 条）还没有适配。

**升级时注意**

- 跑一次 `/super-harness:update`。两份配置文件不会被覆盖，新增的 `codex_gate_stories`、`deferred_bucket_thresholds`、`story_env_names`、`advance` 要用时照模板抄过去。以前改过投递到项目里的 `grep_deferred_buckets.sh` 阈值的，先把数字搬进 `deferred_bucket_thresholds`。
- 升级后第一次 build-sync 的提交里，§1 总账的变化可能比较大，那是在补以前没重算的部分。
- 正在跑的 lane 的 worker 用的还是旧规则。它们回报 ready 时如果 Tasks 没勾完，会在这时被拒收一次。

测试：新增 `closeout_checks_test.sh`（11 项）；`run_codex_review_test.sh` 加 C18 到 C24；`superh_test.sh` 加 K48、K55、K57、K61、K63 五节。用例里的 codex 和 BMad 目录都是仿的。关 broker 另外用真的 openai-codex 1.0.6 broker 试过一次；真的 codex review 和 BMad 7.x 没有实跑。

---

## v0.5.6 — 2026-11-25 — retro gate 每次派发前检查（#39）、子模块合流补缺（#40、#41）、子 agent 完成信号（#42）、重型命令串行（#43）、codex 跳过后的补位和补跑（#44）、合流验证和收口（#45）、内部 review 查被调用方（#46）、中文路径（#47）

**retro_gate=block 只在 epic 第一次开 lane 前检查（#39）**

`retro_gate: block` 时，`/super-harness:run` 原来只在某个 epic 第一次有 story 开 lane 之前跑 P§0.A.0（tick 的 `epic_start` 按 `started_epics` 过滤）。uag-duo 在 Epic 3 已经开过 lane 之后才把 gate 改成 block，之后派出的 3-3 把 B1 整条跑完，到 bmad-build-auto Finalize 提交时才被 pre-commit 钩子拦下。调度者兑现了 14 条 retro 项，再手工把 lane stash、快进到 sprint 分支、pop、解冲突、挪 `harness/<KEY>/start` 和 spec 的 `baseline_revision`、重新提交，第 2 个 worker 才接着跑 B2、B3。

- tick 每次派发之前都检查（`retro_gate_plan`）：`retro_gate` 是 block 时，用 `grep_pending_dev_retro_items.sh` 查主 worktree 的 sprint-status。有未兑现的 dev 项时，要启动的 lane 不进 `launch`，放进新字段 `retro_gate_pending`，`next_action=retro-gate`，调度者先在主 worktree 跑 P§0.A.0。新 story、spec 还没提交的 queued lane、被 gate 拦在 Finalize 的 lane 都在检查范围内；spec 已经提交的 lane 不查，钩子只拦新 spec 的提交。`retro_gate` 字段给出条数和明细（`held`、`regate`、`blocked`）。warn 模式不查，`epic_start` 照旧，run.md §2 只在 warn 模式用它提示一行。
- 兑现之后，兑现之前开的 lane 里 sprint-status 还是旧的，钩子在 lane 里照样会拦。queued lane 自己那份 sprint-status 还有未兑现项的，和被拦在 Finalize 的 lane 一起放进 `regate`，`next_action=regate`。
- 新命令 `superh.py regate <KEY>`：在 lane worktree 里把没提交的改动存成一个 stash 式的提交（放在 `refs/superh/regate/<KEY>`，不进各 worktree 共用的 `refs/stash`），未跟踪的文件挪到状态目录；lane 分支 rebase 到 sprint 分支；`git stash apply --index` 放回改动，放不回 index 时退成不带 `--index`；然后挪 `harness/<KEY>/start` 和 spec frontmatter 的 `baseline_revision`（只改原来指向旧起点的），输出 `REBASED=`、`START_TAG_MOVED=`、`BASELINE_REVISION=`。被 gate 拦下的那一路接着重新排队（`REQUEUE=yes`），只 prepare 过的不动。rebase 冲突时退回原样、放回改动，halt 并列出 `CONFLICT_FILE=`；放回改动时冲突的，lane 已经 rebase 好，冲突标记留在文件里，用户解完 `git add` 后再跑一次 regate 做完剩下的步骤。主 worktree 还有未兑现项、lane 已过 B1（有 `built` tag）、lane 在跑时都拒绝。
- regate 之后的下一次 worker prompt 在「本次运行的额外约定」里写明情况。pipeline.md §3.3 新增 (c)：worker 被 gate 拦在 Finalize 时回报 `blocked`，`--halt` 第一行写 `retro_gate`，不自己兑现、不 `--no-verify`；续作时 harness-state 给出 `build-verify` 而工作区不干净，先补上 Finalize 的提交再验收。tick 按 halt 里的 `retro_gate` 认出这种 lane，看板的接手一行提示先兑现再 regate。
- pipeline.md §3.1 加一行，给 inline 模式遇到同样情况时的做法。run-inline 在 `retro_gate` 是 block 时每条新 story 之前都跑一次检测，不只跨 epic 时。

**子模块 url 是本机路径时合流后 update 失败（#40）**

一个项目的子模块 url 配成本机路径，git 是 2.47。git 2.38.1 起子模块命令默认拒绝 file 传输，合流后的 `git submodule update` 报 `transport 'file' not allowed`，主 worktree 的子模块停在旧提交上，`git status` 显示 ` M <子模块>`。integrate 照样返回 `STATUS=ok`，WARN 只打在输出里，tick 和看板都看不到；接下来 build-sync 和 retro 要求主 worktree 干净，是调度者手工 fetch、checkout 补上的。

- 脚本自己的子模块命令只对那一条命令加 `-c protocol.file.allow=always`：合流后的 submodule update、lane 初始化子模块、从别的克隆 fetch 提交、推送子模块主线、submodule-branches 的 fetch 和删远端分支。不改用户的 git 配置。
- update 之前先从 lane 的子模块借来它的提交（原来只有配了 `submodules` 的才借），主 worktree 里已经有这个提交就不用去 url 取。
- 合流后 update 失败、主线没能快进、推送失败，除了 `WARN=`，还记进 lane 的 `submodule_warn`（分 update、mainline、push 三种）。tick 新增 `submodule_warn` 字段，`attention` 里加一条阶段为 `submodule-warn` 的条目，`takeover` 给出修复命令；看板多一节「子模块合流后没做完的步骤」。之后同一步成功时自动清掉；update 类的告警在检出已经对上之后不再显示。
- `postmerge` 发现主 worktree 里子模块的检出和 index 里的指针对不上时，先给出 `NEXT=submodule-update`（harness-state 因为这处改动报 `blocked-dirty` 时也是它，不再是 `halt`），带 `SUBMODULE_STALE=<路径> <检出> <指针>`、`REASON=` 和 `FIX=`。新命令 `superh.py submodule-update` 先从还留着这个提交的 lane 借过来，再执行 update；修不好时 `STATUS=halt`、退出码 1。run.md §4 的表加了这一行，§8 加了它 halt 的处理。

**worker 在子模块里直接快进共享主线（#40）**

这个项目没配 `submodules`。一路 worker 在 B1 里把两个子模块提交直接快进到了 url 仓库的共享主线，这发生在合流之前。之后主 worktree 兑现 retro 项时改了子模块里同样几个文件，只能叠在那一路的提交上，否则子模块会分叉。Epic 2 也出过同样的事。worker prompt 和 build 后缀都没写这条约定。

- worker prompt 加了一条，`_runtime_notes` 按子模块列出本路分支名：配了 `submodules` 的写明 prepare 已经切好、主线由 integrate 前移（配了 `push` 时一并说明推到哪里）；没配的写明本路分支名，主线在合流之后由人处理。pipeline.md §−1 (c′) 的 lane 约束也加了这一条。
- `harness-prompt-suffix.py` 在仓库有 `.gitmodules` 时，给 build、implement、4、chore 四个阶段的后缀加一段子模块规则：只提交到本 story 自己的子模块分支，不快进、不合并、不推送共享主线，项目语境或 spec 写了直接快进的也一样。按模式写主线由谁前移：worker 环境里有 `SUPERH_WORKTREE`（launch 导出的）时写 lane 模式，由 integrate 前移；没有时写 run-inline 模式，由主 agent 在 B4 之后用 `submodule-advance` 前移，并写明 review 不要把这一步判成 finding。stage 4 的后缀还提醒先在子模块里提交。
- `bmad-build-auto-suffix.md` 加 §10：spec 里不要写无条件的「不前移子模块主线」，写明由谁前移。
- 仓库有 `.gitmodules` 但 `parallel.yaml` 没配 `submodules` 时，`start-run` 和 `doctor` 各输出一行 `WARN=`。run.md 开场把它转告用户，不 halt。

**`sequences` 进不了子模块（#41）**

数据库迁移文件在子模块里。`_sequence_files` 在父仓库跑 `git ls-tree -r`，不进 gitlink；比较本路新增和改号也只看父仓库。glob 写成子模块里的路径时永远是空的，项目只能不配 `sequences`，撞号时靠合流冲突兜底。

- glob 落在 `submodules` 列出的路径下时，`_sequence_files` 取该父提交上的 gitlink，在主 worktree 或 lane 里有这个提交的子模块仓库里列文件，路径仍然写成相对父仓库的。worker prompt 里的当前最大编号也按这个算。
- 本路新增的文件取 base 和 lane head 两个 gitlink 之间新增的；引用改写也包括本路在子模块里改过的文件。
- 改号在 lane 的子模块里 `git mv`，先在子模块的本路分支上提交（输出 `RENUMBER_SUBMODULE_COMMIT=<路径> <提交>`），再在父仓库提交新的 gitlink，和原来一样是一个父仓库提交。之后 rebase 里的 gitlink 冲突照 #36 的做法合并。lane 的子模块没检出在本路提交上或有没提交的改动时 held（`sequence`）；失败时父仓库和子模块都退回顺延之前。
- `sequences` 的 glob 在一个没列进 `submodules` 的子模块里时，`start-run` 和 `doctor` 输出 `WARN=`，这种情况不支持。

**lane 取不到合流生成的子模块提交（#41）**

integrate 用 `commit-tree` 生成的合并提交只在主 worktree 的子模块仓库里。lane 按 url 初始化子模块，sprint 分支一指向这种提交，`submodule update` 就失败。url 那边的主线也没人前移，和 sprint 分支的指针越差越远。

- prepare 在 `git worktree add` 之后、`prepare_command` 之前，对 `submodules` 列出、主 worktree 里检出了的子模块执行 `git -c submodule.<name>.url=<主 worktree 的子模块 git 目录> submodule update --init`。url 只对这条命令改写，共享配置里的 url 不变。lane 的子模块是独立克隆，`origin` 指向主 worktree 的子模块仓库；没有仓库级配置的，从父仓库抄 `user.name`、`user.email`、`commit.gpgsign`。然后检出本路分支 `<branch_prefix><KEY>`，记进 lane 的 `submodule_branches`，输出 `SUBMODULE_INIT=<路径> <提交> <分支>`。失败只告警，交给 `prepare_command`。
- 也试过 `--reference`：提交能取到，但 lane 要通过 alternates 依赖主 worktree 的对象库，那边 gc 之后 lane 可能坏掉，没有采用。
- `submodules` 每项可以写成 `{branch: <主线>, push: <remote>, branch_prefix: <前缀>}`，0.5.5 的「路径: 主线分支」照旧可用。配置解析认了流式映射 `{a: b}` 和多一层缩进的块写法。`push` 配了时，integrate 快进主线之后把它推到这个 remote（`<提交>:refs/heads/<主线>`，不 force），成功输出 `SUBMODULE_PUSHED=`，失败记成 `push` 类告警，不 halt。
- 这次改了 prepare 的行为：之前 lane 里的子模块由项目自己的 `prepare_command` 或 worker 初始化。`prepare_command` 里的 `git submodule update --init` 看到子模块已经在正确的提交上，不会再去 url 取。自己用 `git worktree add` 把子模块挂进 lane 的项目，需要把那一步去掉。

**`submodule-branches` 看不到 url 仓库上的分支（#41）**

lane 按项目约定把子模块提交推到 url 仓库的 `uag-duo/story-*` 分支，主 worktree 的子模块里只有 `origin/` 远程跟踪引用。`submodule-branches` 只找本地 `story/` 开头的分支，15 条已经并入主线的报 `MERGED_COUNT=0`，最后是手工核对后删的。

- 分支前缀按子模块的 `branch_prefix` 取，留空时用 lane 分支前缀。本地分支改成按前缀字符串匹配，前缀不以 `/` 结尾也认。cleanup 删分支时也把 `<branch_prefix><KEY>` 算进候选。
- 子模块各个 remote 上的分支（`refs/remotes/<remote>/<前缀>*`）也列出：`REMOTE_MERGED=`、`REMOTE_UNMERGED=`，计数 `REMOTE_MERGED_COUNT=`、`REMOTE_UNMERGED_COUNT=`。并入了本地主线、`<remote>/<主线>` 或 sprint 分支的 gitlink 的算已并入。`--fetch` 先刷新远程跟踪分支。
- `--prune` 只删本地分支；删远端分支要再加 `--remote`（先 fetch，再 `git push <remote> --delete`，输出 `SUBMODULE_REMOTE_BRANCH_DELETED=`）。只写 `--remote` 不写 `--prune` 报错。

**run-inline 没有子模块主线前移的步骤（#41 评论）**

run-inline 没有 integrate，`submodules` 配置不生效。一个 epic 8 条 story 全程用 run-inline，每条验收后都是主 agent 手工推子模块主线。B2.3 codex 修复要改子模块时，`harness-commit.py 4` 只 stage gitlink，修复 agent 只能先自己在子模块里提交。follow-up review 还两次把主 agent 的手工前移判成违反 spec 的「不前移主线」，再逐条判为误报。

- 新命令 `superh.py submodule-advance [--path <路径>] [--no-fetch]`：对 `submodules` 列出的子模块，取当前分支 HEAD 上的指针，fetch 主线所在的 remote（`push` 配的，否则主线的 upstream remote，再没有就用 origin），确认指针是 `<remote>/<主线>` 的后代，快进本地主线，配了 `push` 时推过去。输出 `SUBMODULE_MAINLINE=`、`SUBMODULE_MAINLINE_SAME=`、`SUBMODULE_PUSHED=`。不是后代、本地主线分叉时 `STATUS=halt`、退出码 1，什么都不动；推送失败是 `STATUS=warn`。lane 模式下推送失败之后，人修好原因也用它补推。放进 superh.py 而不是 harness-commit.py，因为配置在 parallel.yaml，run-inline 也已经在调 superh.py（spec-decisions）。
- pipeline.md B4 在打 done tag 之后加了这一步（inline 模式、配了 `submodules` 时），写明各个 STATUS 怎么处理；run-inline.md 加了一段说明。
- `harness-commit.py 4` 发现子模块里有已跟踪文件改了、没提交时，输出 `SUBMODULE_DIRTY=<路径>` 并 `STATUS=halt`，`REASON=` 提示先在子模块里提交再重跑。子模块里只有未跟踪文件的不算，和 0.3.1 起 `--ignore-submodules=untracked` 的处理一致。pipeline.md B2.3 写了这种 halt 怎么接着走。
- build 后缀里「不前移主线」那句按模式区分，见上面 #40 一节。

**子 agent 一律在后台运行，完成信号改看结束标记和产物（#42）**

pipeline.md §−1 (a) 原来假定：每次 Agent 调用传 `run_in_background: false`，子 agent 就同步运行，它返回的那条消息就是完成信号。当前的 Claude Code 里这个参数不起作用，调用立即返回 `Async agent launched`，结果要等完成通知。uag-duo Epic 6 的 11 条 story 里，build agent 在等自己派的子 agent 或全量测试时先结束了本轮，主会话收到 `status: completed`、正文却是「Waiting for the full test run」「Waiting.」的通知，一条 story 2 到 5 次，6.10 连着 6 次。6.5 的 build agent 发来「finished」时 spec 还是 `in-progress`，工作区有未提交的实现改动，随后实现子 agent 的完成通知送到了主会话（#20 的情形）。pipeline 没写这种通知该怎么认。

- 新的结束标记：子 agent 最终消息的最后一行写 `SUPERH_RESULT: <对象> <阶段> <ok|blocked|failed>`。对象是 story key（retro 和残余处理是 `epic-<N>`，retro 行动项兑现是行动项编号）；阶段取 `build`、`implement`、`codex-fix`、`retro`、`chore`、`merge-fix`，旧流水线的 `1`、`2`、`3`、`5` 照写 stage 号。
- pipeline.md §−1 (a) 重写。完成信号是两条同时满足：通知最后一行是结束标记，并且该阶段的验收通过（`build-verify`、各阶段的验收产物、`harness-state.py --json` 的 `spec_status` 和 `next_action_code`）。没有标记的通知是中途通知，不验收、不推进、不重派。状态是 failed / killed 或正文只有运行时错误的，按子 agent 已退出处理，去跑验收；正文第一行是额度报错的，走原来的配额判定。半小时以上没动静时用 SendMessage 问进度；问过仍然没有标记、而验收已经能过时，再让它核对一次，第二次还没有就按产物验收，回报里写一行。`run_in_background: false` 照传，不再作为前提。
- 送错对象的通知：description 不是自己派出的任何一个，就是孙 agent 的通知。用 SendMessage 原文转给派它的子 agent，description 以 story key 开头的转给这条 story 在跑的那个，认不出的转给正在等的那个（inline 和 lane 模式同一时间只有一条 story）。后缀要求子 agent 派子 agent 时 description 以 story key 开头。§0.A.0 的兑现 dispatch 补上 description `Retro fulfill <CODE> epic-<EPIC>`。
- `harness-prompt-suffix.py` 每个 stage 都多了「结束标记和后台子 agent」一节：结束时最后一行写标记，还在等时不写、不结束本轮；派出的子 agent 在后台运行，等的时候用前台 Bash 循环（每次两三分钟）查产物，不许前台 `sleep` 的环境在 `python3 -c` 里轮询，后台 Bash 和 Monitor 不算等；完成通知没有标记或产物没落地就是中途通知；#20 的按产物继续和转发规则也挪进这一节。build 后缀调度契约第 2 条原来要求「同步阻塞调用」，改成指向这一节；返回报告第 5 项是结束标记。
- `prompts/worker.md`「同步等待」一节改写：子 agent 一律后台运行，拿到带标记的完成通知（或产物到终态）之前不结束本轮；回报前用 `build-verify` 和 `harness-state.py` 核对，spec 还是 `in-progress`、工作区有未提交改动、子 agent 没给标记时接着等。
- `prompts/merge-fix.md` 要求最后一行写 `SUPERH_RESULT: <KEY> merge-fix ...`。run.md §3、run-inline.md 开头、codex-catchup.md §4.5 去掉「前台 Agent」「同步」的说法，改成按结束标记等。
- `superh.py launch`：worker 没回报就退出时，记下当时 spec 的 status 和未提交改动数（proc 记录的 `exit_state`），输出 `EXIT_STATE=spec_status=<status|-> dirty=<n>`。spec 在 draft 到 in-review 之间、工作区有未提交改动、又不是 #16 的后台启动时，`DETAIL=` 写「worker 退出时 spec 还是 in-progress、工作区有 N 个未提交的改动，多半是它派的子 agent 还没做完、它就结束了本轮」，并说明 retry 会按 harness-state 续作、不用 `--reset`。阶段仍是 `failed`，retry 规则不变。
- `release_check.sh` 没有检查这些字样，不用改。

**build 阶段自己叠起多套全量测试和镜像构建（#43）**

uag-duo Epic 4（4 核机器）留下 14 条负载抖动记录，1 分钟 load average 在 7.8 到 22.7 之间。spec 里记下的当时情况，一半左右的负载来自流水线自己：4.1 全量测试时同机在构建镜像、跑前端测试；4.3 `go test ./...` 时 web 全量测试在并行跑；4.7 `npm test` 时 `dev/up.sh` 在构建镜像；4.8 control-plane 全量测试时前端子 agent 在跑 vitest。

- `harness-prompt-suffix.py` 给 build、implement、`4`、`chore` 和旧流水线的 `2` 加一节「全量测试和镜像构建一次只跑一套」：`go test ./...`、vitest / jest 全量、`cargo test --workspace`、`docker build`、`dev/up.sh` 这类命令按 `verification_commands` 的顺序一条跑完再跑下一条，不用 `&`、后台 Bash 或几个子 agent 同时跑；派出的子 agent 也遵守；子 agent 跑全量测试时，派它的一方不同时跑另一套。单个用例的定向测试不受限制。配了 `build_slots` 时多一句：令牌只管几路 lane 之间，同一路里仍然一次一套。
- `superh.py flaky` 记录时扫 `/proc`，取工作目录在主 worktree、未收口的 lane worktree 或 `worktree_root` 下的进程，去掉 shell 包装（交互 shell、`bash -c`）、claude 进程和 superh.py 自己，同一命令的几个进程合并，按累计 CPU 时间取前 5 条，不到 1 秒的不记。编译令牌的占用者排在前面。结果存进 flaky 记录的 `concurrent` 字段，每条带位置（lane key 或 `main`）和命令，输出 `CONCURRENT=<位置>: <命令>（CPU <n>s）` 或 `（编译令牌）`，没有就是 `CONCURRENT=none`。读不到 `/proc`（macOS）而且没有令牌占用者时字段为 null，输出 `CONCURRENT=unavailable`。环境变量 `SUPERH_PROC_ROOT` 可以换掉 `/proc`，测试用。
- 合流写进 spec 的「负载抖动记录」表多一列「本流水线同时在跑」，字段为 null 时这一格留空，空列表写「无」。`flaky --list` 也列出来。
- pipeline.md「测试由谁负责」一节写明串行规则和 `concurrent` 字段，后缀的负载抖动一节提醒在 spec 验证记录里写上 `CONCURRENT=` 列出的命令。

**codex 超时被跳过，跳过之后没有补位（#44）**

uag-duo 的 Epic 5 里，5.4 到 5.7 四条 story 的 codex review 连续超时，570 秒的时限来自 `run_codex_review.sh` 的默认值，定这个数只是为了不超过前台 Bash 调用的 600 秒上限。三个 marker 的 remediation 都写着 codex 先去加载 `.agents/skills/` 下的 BMad review skill，再看 diff。同一天用 codex-catchup 补跑，四条都跑通了，找到 2 条 high、5 条 medium。跳过之后 follow-up review 照旧按 bmad-build-auto 首轮的判断决定做不做，5.4、5.5、5.7 只有一轮内部 review。另一个项目（3 路并行）的 14.5、15.5 也是超时跳过，那一路没做 follow-up，epic retro 在补跑之前就跑完了，补跑找出的 high 有一条是计费事件可能被丢掉。Epic 6 的 6.3 补跑了两次都没救回来：第二次放宽到 1800 秒、放后台，codex 重连 5 次之后再没有输出，被杀时已经抓到一条 assistant 中间消息，报告却是空的。

- codex 的提示里写明不要加载或调用仓库里的 skill（`.agents/skills/`、`.claude/skills/`、`_bmad/` 下的工作流），直接读 diff 和相关源码。
- `run_codex_review.sh` 区分两种超时。stdout 和 stderr 连续 `CODEX_STALL_MIN` 分钟（默认 5，0 关闭；测试用 `CODEX_STALL_SEC`）没有新输出时当场结束，报 `CODEX_STATUS: timeout`、`CODEX_REASON=stalled`，另给 `CODEX_SILENT_SEC=`；一直有输出、只是到了时限的仍是 `CODEX_REASON=timeout`。marker 的 reason 多了 `stalled` 这个值。
- 超时或卡住时，把 codex 已经给出的东西摘进 `RAW_DIR/partial.md`，输出 `PARTIAL_FILE=`：codex-companion job 日志里完整的 assistant 消息、review 输出和推理摘要（按 codex-companion `lib/state.mjs` 的规则找到这次运行的日志），stderr 的进度行（只有前 96 个字），stdout 里已有的 finding。同时复制一份到 `.git/super-harness/codex-partial/<KEY>-<时间>.md`，输出 `PARTIAL_SAVED=`，`RAW_DIR` 在 `$TMPDIR` 下，重启可能就没了。什么都没摘到时不输出这两行。
- 新参数 `--detach`：在自己的会话里（`setsid`，没有就 `nohup`）跑 review，立即返回 `CODEX_STATUS: started` 和 `CODEX_JOB=`，退出码 3。`--wait-job <CODEX_JOB> [--max-wait <秒>]` 等它，每次最多 540 秒，跑完时原样输出那次运行的结果和退出码，没跑完输出 `CODEX_STATUS: running`、`ELAPSED_SEC=`、`LAST_PROGRESS=`，退出码 3。没有依赖 Bash 的 `run_in_background`：lane 的 worker 是 headless 的 `claude -p`，一结束本轮，后台任务会被一起结束。
- pipeline.md B2.2：`timeout`（`timeout` 或 `stalled`），或者 Bash 调用被工具超时打断，先用 `--detach --timeout 1500` 重跑一次，再反复 `--wait-job` 拿结果；仍是超时才走 B2.1 写 marker。只重试一次，inline 和 lane 模式都这样做，quota、auth、unavailable 不重试。表格和 B2.1 的触发来源跟着改。B2.2 输出过 `PARTIAL_SAVED=` 的，inline 模式写 marker 时加一个 `partial_file` 字段。
- codex 被跳过时 B3 follow-up review 必跑，不看 `FOLLOWUP_RECOMMENDED`。B3 的 intent 接上新的一段「codex 补位」：读新文件 `prompts/codex-standin-review.md`，在 step-04 的各 review 层之外多起一路对抗 reviewer，和其它层一起进 triage。这路 reviewer 的提示参照 codex 的 adversarial-review 提示和 uag-duo epic-5 retro E9 的做法：攻击面清单里补了这几个 epic 实际漏掉的几类（按旧快照整包写回、范围字段、保护机制的信号被前面的检查挡掉、计费事件丢失、敏感字段明文），要求读被调用接口的实现，codex 留下的中间结果（`PARTIAL_SAVED=`）先逐条核实。
- `harness-state.py`：B1 验收 `CODEX_LAYER_SKIPPED=true` 的 story（从 spec 读得出来，续作时也知道）路由到 `followup`，`next_action` 写明要加补位 reviewer。新字段 `codex_skip_followup`。B2 跳过的 marker 要到 B4 第 0 步才写，路由不看 marker，由 pipeline.md 和下面 report 的检查管。
- `superh.py report`：带 `--codex-skip-reason` 回报 `ready`、却没有 `harness/<KEY>/followup` tag 时拒收，`STATUS=error`，退出码 1，提示先跑 B3。worker.md 的 `ready` 说明跟着改。
- 新查询 `harness-state.py --codex-skipped [--epic N]`：每条没补跑的 marker 一行 `CODEX_SKIPPED=<key> reason= skipped_at=`，然后 `CODEX_SKIPPED_COUNT=`；带 `--epic` 时再给 `CONSECUTIVE=<k1>,<k2>`（这个 epic 按 sprint-status 顺序相邻、都被跳过的两条，没做完的 story 不算在内）；最后 `GATE=warn|block`。
- 新配置 `harness-project-config.yaml` 的 `codex_skip_gate: warn | block`，放在 `retro_gate` 下面，默认 `warn`。pipeline.md 阶段 ⑥ 开头加「codex 补跑门」，在「两本账先对齐」之前做（codex-catchup 要求工作区干净）：这个 epic 还有没补跑的，`warn` 告诉用户一行并在 retro prompt 里注明这些 story 没有外部 review；`block` 先用 Skill 调 `super-harness:codex-catchup --epic <N>`，补不上就 halt，不跑 retro。§3 和 §3.1 加了对应的 halt 行，run.md §5 和 §8 也写明了。
- 同一 epic 相邻两条都被跳过时先补跑：inline 模式在 B4 之后查 `CONSECUTIVE=`，调度模式在 run.md §4 收口之后看 tick 的 `codex_skipped.consecutive`，等没有合流占着主 worktree 时跑 codex-catchup。补跑自己 halt 时只提示一行，接着往下走，留给 retro 前的补跑门。
- `superh.py` 的看板在「需要你处理」一栏列出没补跑的 marker（`[codex 未补跑] <KEY>  reason=  skipped_at=`），附补跑命令；相邻两条都跳过的另起一行。tick 新字段 `codex_skipped`：`items`（key、epic、reason、skipped_at）和 `consecutive`（epic 和相邻的两条）。
- codex-catchup 新参数 `--epic <N>` 只补一个 epic，`--split <n>` 按路径分批。分批由 `run_codex_review.sh --split-plan <n>` 算：改动的路径按顶层目录分组，几个小组拼成一批，一个目录超过 n 个文件就单独切。批次放在 `.git/super-harness/codex-catchup/<KEY>/`，每批用新参数 `--paths-file` 跑一次（codex 的提示里列出这批路径，frontmatter 多一行 `paths:`），`--merge-batches` 合成一份 `<KEY>.codex-review.md`（frontmatter 多一行 `batches:`，finding 数是各批之和）。catchup 中途 halt 后再跑，已经跑完的批次不重跑；窗口或 n 变了就清掉旧批次。catchup 的单次 review 也按 B2.2 先重试一次，halt 模板写出 `PARTIAL_SAVED=` 的路径，没分批而超时的建议加 `--split 20`。
- README 补了超时重试、补位 review、`--split` 和 `codex_skip_gate`；update.md 的升级提示加了 `codex_skip_gate`。
- 升级前已经合入的 lane，codex 层在 bmad-build-auto 里被跳过、当时没做 follow-up 的，harness-state 现在给 `followup`。合入之后已经补不了 B3，`postmerge` 对这种 lane 给 `NEXT=sync` 并输出 `WARN=… 没有做 follow-up review`，照常收口，提示之后跑 codex-catchup，不停成 halt。

**内部 review 判不出后端契约问题（#46）**

uag-duo 的 Epic 6 大多是 API 网关的前端页面。bmad-build-auto 的内部 review 一共报了 401 条，0 条 high，判 false 的 77 条；codex 审了其中 10 条 story，报了 43 条，high 22 条，逐条核实都成立。至少 8 条 codex 的 high 或 medium，内部 review 摸到过，却判成了 low reject 或 false。典型是 6.2 的 F-1：blind 层报了组织范围的请求不带 `org_id`，triage 以 `resolveCountScope` 只看 `PlatformScope` 为由判 `[false] [reject]`，intent 层还补了一条用例把这个错误的请求形状钉住；codex 的依据是同一调用链上 `resolveReadOrgScope` 对这种会话返回全平台。毛病出在前端调用的后端接口怎么实现，内部 review 只看 diff，diff 里没有后端代码。另外台账导入 codex finding 时两次把严重度调低了一级。

- build 后缀（B1、B3 共用）新加一段「review 里的跨模块调用」，给跑 bmad-build-auto 的 agent，step-04 的 review 和 triage 都由它执行：
  - 启动 edge-case-hunter、verification-gap 和项目自己加的 review 层时，在 prompt 末尾接上一段：diff 调用了别的模块的接口时，读被调用接口的实现，看请求形状、取数和判权限的范围、副作用、失败时的返回，引用被调用方的文件和行号。blind-hunter 按设计只看 diff，不加。triage 核实这类 finding 时，自己也要读被调用方。
  - triage 判 `false`，或者以「被调用方会处理」之类的理由 reject 时，证据要写出被调用方代码的文件和行号；写不出就判 `maybe-false`，按 step-04 的规则走 defer。
  - 被判 `false` 的 finding 不补测试用例去钉住当前的实现形状。
- codex 的提示里也加了一句：diff 调用别的模块的接口时，读被调用接口的实现再下结论。
- pipeline.md B2.3 修复 agent 的 prompt：`F-<n>` 按 finding 在报告里的顺序编号，`[F-<n> <严重度>]` 照抄 codex 报告里的严重度，不许调低，觉得判重了就在说明里写理由；立 FU 时一句话描述开头写 `codex <严重度>：`。判 wontfix 的理由落在别的模块上时要引用被调用方的文件和行号，引用不出来就不能判 wontfix。
- `harness-commit.py 4` 提交前多查一项：按严重度从高往低，处理记录里不低于某一级的条数少于 codex 报告里的条数，就是被调低了，输出 `HANDLING_SEVERITY_LOWERED=` 和按报告顺序列出的 `CODEX_SEVERITIES=`，`STATUS=halt`。比的是条数，不是逐条对编号，修复 agent 按处理顺序编号的旧 spec 也不会被误拦。台账的严重度映射没有脚本参与（FU schema 没有严重度字段，`build-sync` 导入的是 bmad-build-auto 的 `deferred:`，不经手 codex finding），所以只在这一步拦。

**没 rebase 的 lane 合流时不跑 verify_command（#45 第 1 节）**

`_run_verify` 在 lane 没被 rebase 时直接返回 `skipped-not-rebased`，理由是这一路的树 B1 已经验过。可 B1 的验证经常没跑完：磁盘不够、共用的编译目录在编译中途被挪走，worker 照样回报 ready，只在 spec 里写明哪些测试没跑。Epic 14 的 5 个 story 是一条依赖链，一路串行、都没 rebase，五次合流都是 `VERIFY=skipped-not-rebased`，网关 crate 的全量集成测试五路都没跑完，只能留给 retro。

- `parallel.yaml` 新增 `verify_when: rebased | always`，默认 `rebased`，和原来一样。`always` 时没 rebase 的 lane 合流也跑 `verify_command`。
- `superh.py report` 新增 `--verify incomplete` 和 `--note "<没跑的测试>"`（也可以写 `--verify-note`），记进 `lanes/<KEY>.result.json`。integrate 把它抄进 lane 的 `worker_verify`。带了的 lane 不论 rebase 与否都跑 `verify_command`，失败照常 held。worker.md 的回报一节写明了什么时候带：B1 到 B3 里有该跑的测试没跑完。
- `integrate_hook_command`（见第 5 节）改动了 lane 时也跑 `verify_command`。
- 跑了的输出 `VERIFY_REASON=rebased|always|worker-incomplete|hook-changed`。合流验证的结果记在 lane 的 `verify_result`。
- worker 说没跑完、又没配 `verify_command` 时，integrate 输出 `WARN=worker 回报 B1 的验证没跑完...`。
- 看板：ready 还没合流的这种 lane，在它那一行后面标「验证没跑完：<note>」。合入之后，新的一栏「合流时留下的问题」列出这一路和补跑的结果，直到这个 epic 的 retro done。
- `parallel.yaml` 新增 `epic_verify_command` 和 `epic_verify_timeout_sec`（默认 3600）。一个 epic 的最后一路收口之后、retro 之前，tick 先给出 `next_action=epic-verify`（tick 的 `epic_verify` 字段：`due` 和 `running`），调度者在后台执行新命令 `superh.py epic-verify <N>`。它在主 worktree 的 sprint 分支上跑一次，配了 `build_slots` 时也拿一个编译令牌，跑的时候 tick 不给出 integrate、收口和 retro。环境变量 `SUPERH_EPIC`、`SUPERH_EPIC_KEYS`、`SUPERH_SPRINT_HEAD`、`SUPERH_MAIN_ROOT`。
- 结果写进 `.git/super-harness/epic-verify/epic-<N>.md`：命令、结果、输出的末尾，以及这个 epic 各路的合流记录（合流验证结果、worker 说没跑完的验证、rebase 时内容变了的提交、钩子是否改过 lane）。输出 `EPIC_VERIFY=passed|failed|timeout|env-failed|interrupted` 和 `EPIC_VERIFY_FILE=`。没通过只输出 `WARN=`，看板列出，不停止运行。进行中的标记记在 `epic_verify.json`，被打断后重跑，超过 2 次记为 `interrupted`，不再挡 retro。同一个 epic 第二次执行只输出结果文件（`STATUS=skip`）。
- `epic-verify <N> --notes-only` 不跑命令，只写合流记录。run.md §5 规定 retro 之前执行它，把 `EPIC_VERIFY_FILE=` 附在 retro 的 prompt 里；`bmad-retrospective-suffix.md` 新增「并行运行的合流记录」一节，说明怎么读这个文件。

**冲突在 rebase 里解决，改动落进被改写的 story 提交（#45 第 2 节）**

合流冲突子 agent 在 rebase 停下的地方解冲突，`rebase --continue` 之后这些改动成了被改写的 story 提交的一部分，单独的 `fix(<KEY>): resolve merge ...` 只装 rebase 结束后的修补。Epic 13 留下了编不过的中间提交；Epic 15 有一处把 15.2 用的函数换成了 15.3 的实现，看 fix 提交发现不了，retro 拿 `git range-diff` 对比旧提交才找到。#25 的对应表能找到旧提交，但看不出哪些提交在 rebase 时变了。按 issue 的第 2 种建议做，冲突解决的方式不变。

- integrate 在 rebase 之后逐对比较新旧提交（#25 的配对）的改动行：取 `git diff-tree -p -U0`，去掉 `index` 行和 hunk 头的行号再比，干净重放到新基线的提交比较结果相同。integrate 自己消解的账本（`sprint-status.yaml`、`epic-<N>-context.md`、`deferred-work.md`）和 `submodules` 里的子模块指针不参加比较，否则几乎每一路都会被标出来。
- 内容变了的记进 lane 的 `rewritten_changed: [{old, new, subject}]`，输出 `REBASE_CHANGED=<n>` 和每个提交一行 `REBASE_CHANGED_COMMIT=<旧> → <新> <说明>`。没有 rebase 的 lane 不输出。
- spec 末尾的提交对应表在有这种提交时多一列「rebase 时内容」，标「变了」，表上方写明个数和对比命令 `git range-diff <旧>~1..<旧> <新>~1..<新>`。没有时表还是原来的三列。
- 看板的「合流时留下的问题」一栏列出「rebase 时改了 N 个提交」，直到这个 epic 的 retro done。epic-verify 的结果文件也列出这些提交。
- `parallel.yaml` 新增 `rebase_commit_check_command`：对每个内容变了的提交，用 `git worktree add --detach` 在 `worktree_root/.rebase-check-<KEY>` 检出它，在里面执行一次，跑完删掉。环境变量 `SUPERH_COMMIT`、`SUPERH_OLD_COMMIT`、`SUPERH_COMMIT_FILES`、`SUPERH_CHECK_WORKTREE` 和常用的三个。失败时这一路 held（新的 `hold_kind=rebase_check`），输出 `REBASE_CHECK_COMMIT=` 和 `REBASE_CHECK_OUTPUT<<` 段，sprint 分支不动。通过的输出 `REBASE_CHECK=<新> ok`，记在 lane 的 `rebase_checked`，重跑时不再检查。
- 人决定接受那个中间提交时，执行 `superh.py integrate <KEY> --accept-rebase-check`（新参数），输出 `REBASE_CHECK=<新> accepted`。看板的接手提示写了两条路：`git rebase -i` 修好那个提交，或者加这个参数。

**文档内容里的全局编号（#45 第 5 节）**

规格文档里有几类全局递增的编号（`IM-nnn`、`Qnnn`、`KD-nnn`），并行的 lane 各自找「下一个号」，看到的是同一个。Epic 13 里 Q123 被两路各用了一次，IM 撞了两次，合流时人工改号。#35 的 `sequences` 只管文件名里的编号，用不上。项目现在靠调度者记得在合流后、build-sync 前换成终号。

- `parallel.yaml` 新增 `integrate_hook_command`。每次合流都在 lane worktree 里执行：rebase 之后（没 rebase、直接 ff 的 lane 也执行），build-verify 和 `verify_command` 之前。环境变量 `SUPERH_SPRINT_HEAD`（sprint 分支 head）、`SUPERH_LANE_BASE`（本路提交在 sprint 分支上的起点）、`SUPERH_PREPARE_BASE`（开 lane 时的 sprint 提交）、`SUPERH_REBASED`、`SUPERH_SPRINT_BRANCH`、`SUPERH_BRANCH` 和常用的三个。超时用 `hook_timeout_sec`。
- 命令留下的改动作为 lane 上的一个提交 `chore(<KEY>): integrate hook`，命令自己提交也可以。输出 `INTEGRATE_HOOK=ok|changed|failed`，有提交时另有 `INTEGRATE_HOOK_COMMIT=`。改动了 lane 时 `verify_command` 一定会跑。
- 失败、超时、把 HEAD 挪到不是后代的提交、改动提交不了时，lane 退回执行前（`reset --hard` 加 `clean -fd`），held（新的 `hold_kind=hook`），输出 `HOOK_OUTPUT<<` 段，sprint 分支不动。重跑 integrate 时命令会再执行一次，模板里写明了它要能重复执行。

**sync 被打断后 done tag 照打（#45 第 3 节）**

run.md §4 原来让调度者在 build-sync 返回 ok 时 commit，然后打 done tag。Epic 14 收口 14.4 时 Bash 里的包装命令崩了，sync 的 commit 没成，done tag 却已经打在 follow-up 提交上，sync 提交是后来补的、排在 tag 后面。`cmd_postmerge` 只要 done tag 在就给 `NEXT=finish`，这一路被当成已经收口。

- `harness-commit.py build-sync <KEY>` 加 `--commit --tag`（只用于 build-sync，`--tag` 要和 `--commit` 一起用，不能和 `--dry-run` 一起用）。stage 之后脚本自己用 `SUGGEST_COMMIT_MSG` commit，成功才打 `harness/<KEY>/done`，输出 `COMMITTED=`、`TAGGED=`。commit 失败时 `STATUS=halt`，`COMMIT_OUTPUT=` 是 git 和钩子的输出，`TAG=not-created`，改动仍是 staged，退出码 1。没有要提交的（`STATUS=skip`）照样打 tag。
- done tag 已经存在、tag 所在提交里 sprint-status 的这条 story 不是 done 时，脚本把 tag 挪到 sync 提交上，输出 `TAG_MOVED=`；sync 已经在历史里、只是排在 tag 后面的（就是 D676 的情况），挪到第一个让这条 story 变成 done 的提交上。tag 指向的提交不在当前分支上时不动，halt。
- `postmerge` 看到 done tag 时核对 tag 所在提交里 sprint-status 的这条 story：不是 done 就给 `NEXT=sync`，并输出 `WARN=done tag 打早了`。调度者照常执行 sync 那一步，脚本补上 sync 并挪 tag。
- run.md §4 的 sync 一行、pipeline.md B4 改用这条命令，调度者和 inline 主 agent 不再自己 commit、打 tag。
- codex-catchup 取 `STAGE3_HEAD` 时先看 done tag。核对过：tag 打早了只会让窗口终点停在 follow-up 提交上，sync 提交只改 sprint-status 和 deferred-work，review 的代码 diff 一样，所以没改 codex-catchup。

**worker 因 API 限流退出，记成 failed（#45 第 4 节）**

Epic 13 有四次 worker 因为限流退出，stream 日志最后的 `result` 事件都是 `api_error_status: 429`，文字里带着恢复时间。四次都记成 failed，调度者每次都去日志里找原因和时间。13.4 撞上 weekly limit 后调度者先停了派发，一个多小时后发现另外两路照常在跑，又改回来。

- 新的 lane 阶段 `rate_limited`（看板上是「限流」）。worker 没有回报，并且最后的 `result` 事件是 `api_error_status: 429`，或文字里有 `hit your weekly limit`（以及 `hit your limit` 这类账号用量上限）、`temporarily limiting requests`；`is_error` 为真时 `API Error` 带 rate limit、429 的也算。只有 `rate limit` 字样、不是错误的不算，story 本身可能就在做限流。判定排在 `disk_full`、`reclaimed` 之前。launch 进程没了、只剩 stream 日志的，从日志末尾找 `result` 事件；旧版本 launch 记下的 `result_text` 也认。
- 恢复时间用 zoneinfo 解析两种写法：`resets Nov 19, 1am (Asia/Singapore)`（没写年份，取离现在最近的那一年；只写钟点的取下一个这个钟点）和 `Retry after 2026-11-18 11:00:02 (Asia/Singapore)`。时区名认不出时按本机时区。解析不出或时间已过，按一小时后。种类分 `weekly`（账号用量上限）和 `server`（服务端限流，以及只有 429 没有说明的）。launch 把它们写进 lane 的 `rate_limit_until`、`rate_limit_kind`、`rate_limited_at`，输出 `STAGE=rate_limited`、`RATE_LIMIT=`、`RATE_LIMIT_UNTIL=`。看板写「限流，<时间> 后可续跑」，接手一行写到点后怎么续。
- 到点后 tick 的 `rate_retry` 给出可以重排的，`next_action=rate-retry`，调度者执行新参数 `superh.py retry --rate-limited`。server 类到点的都重排。weekly 类先只重排最早撞上的一路（`rate_probe`，retry 输出 `RATE_PROBE=`），这一路启动后跑满 5 分钟没再撞上限（或者 5 分钟内退出了、但不是因为限流），其余的才放进 `rate_retry`；试跑期间在 `rate_probe_warmup` 里。后撞上 weekly limit 的一路的恢复时间，也算到更早撞上的几路头上。
- 一路限流不影响派发。30 分钟内有两路以上撞上 weekly limit 时 `rate_hold` 为真，tick 不派发新 lane，queued 里只放已经按限流重排的；试跑那一路通过、其余的放开之后恢复。
- 有限流的 lane 还没到点、又没别的事可做时，tick 给出 `next_action=rate-wait`。调度者在后台执行新命令 `superh.py rate-wait`，有 lane 可以重排时退出（`RATE_RETRY=`），最多等一小时（`STATUS=timeout`）；同时只跑一个，第二个输出 `STATUS=busy`。机制和 `mem-wait` 一样，状态记在 `rate.json`。
- tick 的新字段：`rate_limited`、`rate_limit`（每一路的种类、恢复时间、撞上的时间）、`rate_retry`、`rate_probe`、`rate_probe_warmup`、`rate_hold`、`rate_next_at`。run.md 新增 §6.8，worker.md 说明 worker 自己撞上限流时不用处理。

**中文 spec 路径被 git 转义，reopen 认不出 spec（#47）**

`2-8-about-页` 这一路 B1 停下后 worker 调 `superh.py reopen`，`git status --porcelain` 把 spec 显示成 `"_bmad-output/implementation-artifacts/spec-2-8-about-\351\241\265.md"`。`_porcelain_path` 只去掉引号、不还原八进制转义，spec 没被认出来，当成了别的未提交改动。

- `superh.py` 的 `git()` 统一加 `-c core.quotePath=false`，status、diff、ls-files 输出的中文路径都是原样 UTF-8。`_porcelain_path` 再加一层兜底：拿到带引号的路径时按 C 风格转义还原（八进制、`\t`、`\"` 等），改名行 `"a" -> "b"` 取后一个。
- 检查过其他解析 git 路径输出的地方：`harness-commit.py`、`harness-state.py` 的 `run()` 早就注入了 `core.quotepath=false`（`harness-commit.py` 的 status 还用 `-z`），pre-commit 钩子也一样；`sprint-status.py`、`harness_spec.py` 不调 git；`scripts/*.sh` 里只有 `collect_issue_context.sh` 数 `git status --porcelain` 的行数，不解析路径。这些都没改。
- issue 里建议 spec 文件名统一改用 ASCII slug，没有采纳。story key 照抄进 spec 文件名是 BMad 的约定（bmad-build-auto 按 key 推 slug，pipeline.md B1 也要求照抄、不转写），harness 别处按 key 找 spec、认跨 story 文件也依赖这一点；出问题的是路径解析，修了解析就够了。

**#45 第 1、2、5 节改到的文档**

- `commands/run.md`：§1 的 next_action 表加 `epic-verify`；§3 写明合流验证什么时候跑，新增的信息行和两种 `HOLD_KIND`；§5 加第 0 步 epic 验证，retro 前执行 `epic-verify <N> --notes-only` 并把结果文件附在 retro 的 prompt 里。
- `architecture-parallel.md`：状态文件表、held 的原因、tick 优先级、§7.5（合流验证门和 epic 验证）、§7.6（rebase 时内容变了的提交）、新 §7.10 合流钩子、§9 失败与恢复。
- `templates/parallel.yaml`、`prompts/worker.md`、`prompt-suffixes/bmad-retrospective-suffix.md`。

**升级时要注意**

- 升级之后在各项目里跑一次 `/super-harness:update`，重新投递 prompt 后缀、worker prompt 和新增的 `prompts/codex-standin-review.md`。子 agent 的结束标记（#42）、跨模块 review（#46）、子模块和重型命令的规则都在后缀里，不重新投递就不生效。
- 配了 `submodules` 的项目：prepare 现在自己在 lane 里初始化这些子模块，在 `prepare_command` 之前执行。`prepare_command` 里用 `git worktree add` 挂子模块的，要把这一步删掉；只写了 `git submodule update --init` 的不受影响。
- codex 层在 bmad-build-auto 里被跳过时，B3 follow-up review 变成必做。没有 `harness/<KEY>/followup` tag 时，`report --status ready --codex-skip-reason` 会被拒。升级前已经合入的这类 lane 见上面 #44 一节的最后一条。
- 配了 `epic_verify_command` 的项目，每个 epic 的 retro 之前多一步 `epic-verify`。没配的不变。
- `verify_when` 默认 `rebased`，`codex_skip_gate` 默认 `warn`，`retro_gate` 的语义不变，只是检查的时机从「epic 第一次开 lane」改成「每次派发」。

**测试**

- `superh_test.sh` 加 K39（K39a～K39m）：warn 模式不查；block 模式有未兑现项时新 lane 不派发、给出 `retro-gate`，看板写明原因；被拦在 Finalize 的 lane 认得出、接手一行提示 regate；兑现之前 regate 拒绝；兑现之后新 lane 派发、旧 lane 给出 `regate`；regate 后 lane 在 sprint 分支最新提交上、staged 改动和未跟踪文件都回来、start tag 和 `baseline_revision` 挪好、重新排队、下一次 worker prompt 带上续作说明；放回改动冲突时 halt、解完再跑一次做完；只 prepare 过的 lane 不重排；跑两次无害。
- `superh_test.sh` 加 K45s（K45s-a～K45s-e）：tag 打早了 `postmerge` 给 `sync` 和 WARN；`build-sync --commit --tag` 提交并把 tag 挪上去；钩子让 commit 失败时不打 tag、`postmerge` 仍给 `sync`；再跑一次提交并打 tag；sync 已经在历史里时 skip 并挪 tag。
- `superh_test.sh` 加 K45r（K45r-a～K45r-l）：两种报错写法和时区解析、解析不出按一小时、普通的 rate limit 字样不算；429 记成 `rate_limited` 并存下种类和时间；看板文字；一路限流不挡派发；到点给出 `rate-retry` 并重排；两路 weekly 停派新 lane、已重排的照常；`rate-wait` 超时和返回；weekly 先试一路、试跑期间其余的等、试跑通过后放开；launch 进程没了从 stream 日志认出限流。
- `superh_test.sh` 加 K47（K47a～K47c）：中文 key 的 lane 里 B1 停下后 `reopen` 认得出 spec 并提交；`_porcelain_path` 还原带引号的路径。
- `build_pipeline_test.sh` 加 S4：`--tag` 不带 `--commit` 报错；钩子让 commit 失败时不打 tag、改动仍 staged；成功时提交并挪走打早的 tag；再跑 skip 并给出 `TAGGED=`；sync 已在历史里时挪 tag；单行和块写法的 story 状态都读得出。
- `superh_test.sh` 加 K40（K40a～K40j）：有 `.gitmodules` 没配 `submodules` 时 start-run 和 doctor 告警；在 `GIT_CONFIG_GLOBAL=/dev/null` 下，合流后的 update 从本机路径 url 取到提交，仓库配置没变；提交不在 url 仓库时告警记进 lane，tick 的 `submodule_warn` 和 `attention`、看板列出，postmerge 给出 `NEXT=submodule-update`，`submodule-update` 先 halt，提交推上去之后修好并清掉告警；worker prompt 写明只提交到本路分支；build 后缀按 lane 和 run-inline 写法不同，stage 4 后缀提到 `SUBMODULE_DIRTY=`。加 K41（K41a～K41n）：`submodules` 的块写法、流式写法和旧写法；prepare 从主 worktree 的子模块仓库克隆、检出 `up/story-<KEY>`、共享配置里的 url 不变；integrate 推送主线；worker prompt 里子模块里的编号；子模块里撞号时在 lane 的子模块分支上改号提交、父仓库指针跟上、引用改掉；推送失败记成告警、下一路仍然拿到只在主 worktree 里的提交、`submodule-advance` 补推并清掉告警；`submodule-branches` 按前缀列本地和 remote 分支，`--prune` 不碰远端，`--prune --remote` 只删已并入的；run-inline 的 `submodule-advance` 快进并推送，指针不是 `origin/<主线>` 的后代时 halt；子模块里的 `sequences` 没列进 `submodules` 时 start-run 告警。
- K36 跟着改了：lane 的子模块现在是 prepare 克隆的，假 worker 在克隆里提交并推回主 worktree 的子模块仓库；K36e 看 lane 克隆里的分支，K36h 用一个手工建的子模块 worktree 测 `IN_USE=`。
- `harness_commit_rename_submodule_test.sh` 加 U4（子模块里有没提交的改动时 stage 4 halt、输出 `SUBMODULE_DIRTY=`、什么都没 stage）、U5（在子模块里提交之后 stage 4 照常 stage 指针）。
- `harness_prompt_suffix_test.sh` 加 Test 9：每个 stage 都有结束标记一节，标记里的阶段名对（`4` 是 `codex-fix`，`6` 是 `retro`），没有「同步阻塞」的说法，build 的返回报告要求最后一行写标记。加 Test 10：build、implement、`2`、`4`、`chore` 有串行一节，`1`、`3`、`5`、`6` 没有；编译令牌那句只在配了 `build_slots` 时出现；负载抖动一节提到 `CONCURRENT=`。原来几处 `python3 ... | grep -q` 改成先取输出再 grep：后缀变长后超过一次写缓冲，`grep -q` 提前关管道，pipefail 把写端的 SIGPIPE 算成失败。
- `superh_test.sh` 加 K42（K42a～K42d）：worker 留下 in-progress 的 spec 和未提交改动、没有回报就退出时，launch 输出 `EXIT_STATE=` 和新的 `DETAIL=`，看板一致，retry 保留半成品并重排；还没有 spec 的后台退出仍是 #16 的说法。加 K43（K43a～K43e）：lane 里一个吃了 1 秒以上 CPU 的进程和编译令牌占用者被记下，主 worktree 里空闲的进程和 superh.py 自己不记；flaky.json 的 `concurrent` 字段；合流写进 spec 的表多一列；`SUPERH_PROC_ROOT` 指向空目录时留空；`flaky --list` 显示。
- `run_codex_review_test.sh` 加 C11～C17：提示里写明不加载 skill；只输出一阵就不动，按 `CODEX_STALL_SEC` 提前结束、报 `stalled`，`PARTIAL_FILE` 和 `.git/super-harness/codex-partial/` 下的副本都有那条 assistant 消息；一直有输出到时限报 `timeout`；超时时从 codex-companion 的 job 日志摘出完整消息；`--detach` 加 `--wait-job` 拿到原样的结果；`--max-wait` 不够时报 `running`，再等一次拿到结果；`--split-plan` 的分组、`--paths-file` 进提示和 frontmatter、`--merge-batches` 合成报告、第二次 `--split-plan` 时跑完的批次是 `DONE=yes`。
- `build_pipeline_test.sh` 加 K44a、K44b、K46a、K46b：codex 层被跳过时 harness-state 给出 `followup` 并点名补位 reviewer、打了 followup tag 之后回到 `sync`；`--codex-skipped` 的列表、`CONSECUTIVE=`、`GATE=`，已归档的 marker 不列；处理记录把 high 记成 medium 时 stage 4 halt 并给出 `CODEX_SEVERITIES=`，照抄时通过；build 后缀带上 #46 的三条。
- `superh_test.sh` 加 K44（K44a～K44f）：tick 的 `codex_skipped` 列出 marker 和相邻两条；看板在「需要你处理」里列出、补跑之后消失；带 `--codex-skip-reason` 的 `ready` 没有 followup tag 被拒、有 tag 时通过；`blocked` 回报不受影响。
- `superh_test.sh` 加 K45（K45a～K45u）：`verify_when: always` 时没 rebase 也跑；worker 回报验证没跑完时看板标出、没 rebase 也跑 `verify_command`、失败 held、修好后合入；没配 `verify_command` 时输出 WARN、看板列到 retro 之前。rebase 里解冲突后 `REBASE_CHANGED=1`、检查命令在检出那个提交的临时 worktree 里执行、跑完删掉，失败时 held（`rebase_check`）、sprint 分支不动，接手提示写着 `--accept-rebase-check`，加上它之后合入、spec 对应表标「变了」，看板写「rebase 时改了 1 个提交」；只有账本冲突的 rebase 是 `REBASE_CHANGED=0`、表还是三列。钩子在没 rebase 的 lane 上执行、拿到 sprint head 和起点、改动成为 `chore(<KEY>): integrate hook` 提交、`verify_command` 跟着跑；钩子失败时 held（`hook`）、lane 和工作区退回原样，修好后合入。没配 `epic_verify_command` 时直接给 retro；配了先给 `epic-verify`，失败不停、结果文件里有输出和各路记录，之后给 retro、看板列出，再执行只输出文件；`--notes-only` 只写记录。
- 合并时补了 K44g：升级前合入、codex 层被跳过又没做 follow-up 的 lane，`postmerge` 给 `NEXT=sync` 和 WARN。
- `run_all_tests.sh` 35/35 通过，`superh_test.sh` 403 项。

## v0.5.5 — 2026-11-16 — story_dependencies 折行和再次合流冲突（#33）、内存吃紧时的派发和回收（#34）、递增编号撞号（#35）、子模块合流（#36）、负载抖动记录（#37）、run --epic（#38）

**story_dependencies 折成两行就丢前置（#33）**

一条 story 依赖 13 个前置，原来写在一行流式列表里。BMad 6.12.4 的 `bmad-retrospective/scripts/sprint_status.py` 用 ruamel 往返写文件、没设 `width`，超过 80 列的流式列表写回时折成两行。`retro-item-done` 经上游 `update --set-action-status` 调它，每翻一次 retro 行动项都会折一次。`harness_spec.parse_story_dependencies` 只认单行流式列表和 `- ` 续行，第二行被跳过，13 项只读出 10 项，也不报错。superh 排调度、`sprint-status.py next` 查依赖都用它，那条 story 会在三个前置没做完时被当成就绪。

- `parse_story_dependencies` 认跨行的流式列表：`[` 没闭合时把后面缩进更深的行拼进来，每行的注释照常去掉。`key:` 下一行才开始 `[...]` 的写法也认。用 ruamel 0.18 实际折出来的文件核对过，13 项都在。
- 认不出的行不再跳过，抛 `DependencyParseError`，报出行号和原文。没闭合的列表、缩进比条目浅的行、条目下面既不是 `- ` 也不是流式续行的行，都算认不出。没改用 YAML 库：`1.10` 这样的短号会被读成浮点数 1.1。
- superh 的 tick、plan、board 读到这种错误时 halt，`REASON=` 写明哪一行，`HINT=` 给出改法。`sprint-status.py` 的 `_unmet_deps` 原来吞掉所有异常、当成「没有依赖」，现在先单独解析一次，读不懂就退出码 1、stderr 写原因，run-inline 按 halt 处理。
- `development_status` 块写法里 `depends_on: [a, b,` 折行的，superh 也拼起来读，没闭合时 halt。
- 新函数 `harness_spec.unfold_story_dependencies` 把折行的列表合回一行，其余内容逐字节不变。`retro-item-done`（以及 `action-sync --fix`）走上游脚本之后调用它，合过的输出 `DEPS_UNFOLDED=<key>`。`flatten-deps` 也做这件事，计入改写条数，stderr 打 `DEPS_UNFOLDED=`，所以 run.md §0 第 2.6 步的启动检查会顺手合回已经折了的文件。ruamel 宽度的问题本身在 BMad 那边，没有改上游脚本。

**第二次合流冲突一律交给人（#33）**

run.md §3 原来规定：子 agent 解完冲突后重跑 integrate，再冲突就不派第二个子 agent。Epic 11 里 11.5、11.3 两路的第二次冲突，起因都是第一次解完之后、重跑 integrate 之前 sprint 分支又合入了别的一路，冲突落在同两个文件上。调度者两次都要自己翻 git log 判断，再破例派子 agent。

- lane 新增 `conflicts` 记录：每次冲突时 rebase 的目标（sprint 分支 head）、冲突文件、和哪几路冲突、是否允许再派子 agent。合入之后保留，作为记录。
- integrate 冲突时多输出几行：`CONFLICT_ATTEMPT=<n>`；`CONFLICT_WITH=<KEY>`，即上次冲突（第一次时是 lane 起点）以来合入 sprint 分支、改过冲突文件的那几路，按 lane 记录的 `onto..merged_head` 认；`CONFLICT_COMMIT=<短 hash> <标题>`，即这段区间里改过冲突文件的提交，最多 8 条；`MERGE_FIX=allowed|person` 和 `MERGE_FIX_REASON=`。
- 判定：同一次 rebase 还没解完（sprint 分支没动）是 `person`；第一次冲突是 `allowed`；再次冲突时，上次冲突以来新合入的提交改过这次的冲突文件、并且总次数不超过 3 次，是 `allowed`，否则 `person`。
- run.md §3 改成按 `MERGE_FIX=` 分支，不再写死「第二次交给人」。merge-fix.md 多了 `{{CONFLICT_ATTEMPT}}`、`{{CONFLICT_WITH}}` 两个占位符，不是第一次时提醒子 agent 只处理和新合入那几路的冲突，之前解好的部分不要重新取舍。
- 看板的冲突一行写成「合流冲突（第 2 次，和 11-2 冲突）」，交给人的再加「需要人处理」。

**内存吃紧时 worker 被宿主回收（#34）**

整机 19G 内存，3 路并行，每一路的验证都在容器里编 Rust。Epic 12 期间 worker 三次被杀：调度者的 Claude Code 会话在内存吃紧时回收了后台 shell，下面的 worker 跟着没了。这种退出记成 `crashed`，按 run.md 第一次会自动 retry，按原来的并发马上重派。

- `parallel.yaml` 新增 `mem_min_available_gb`，读 `/proc/meminfo` 的 MemAvailable，默认 `auto`：总内存的 10%，最多 4G；0 = 不检查；读不到 `/proc/meminfo`（不是 Linux）也不检查。低于阈值时 tick 不给出 launch 和 queued，在跑的 lane 不动；launch 自己也检查，输出 `STATUS=mem-low`、退出码 5，lane 不改。看板顶上写明可用内存和阈值。新命令 `superh.py mem` 打印当前余量。
- launch 运行 worker 时起一个采样线程，每 10 秒把 MemAvailable 写进 `lanes/<KEY>.mem.json`（留最近两分钟和最低值）。launch 自己被杀时文件还在。worker 退出时记下退出信号和当时的可用内存。
- 新的 lane 阶段 `reclaimed`（看板上是「内存回收」），不再并进 `crashed`：worker 没有回报就没了，并且 `mem.json` 里最后两分钟有低于阈值的采样（没有采样记录的看现在）。launch 还活着、拿得到退出信号时，还要是 SIGKILL；被 SIGTERM 等结束的不算。判定排在 `disk_full` 之后。
- 内存回到阈值以上后，tick 的 `mem_retry` 给出一路，`next_action=mem-retry`，调度者执行 `superh.py retry <KEY>`。重排之后的 10 分钟是观察期（`mem_retry_warmup`），期间不重排下一路。还有被回收的 lane 没用完自动重试次数时，新 story 先不派发。每路最多自动 2 次，之后留在看板上等人。
- 要等内存或观察期、又没别的事可做时，tick 给出 `next_action=mem-wait`。调度者在后台执行新命令 `superh.py mem-wait`，它在可以重排时退出，把调度者唤醒；最多等 30 分钟，超时也退出（`STATUS=timeout`）。同时只跑一个，第二个输出 `STATUS=busy`。

**编译令牌（#34）**

#22 的独占资源从 prepare 一直占到合入，拿它限编译等于把整个 lane 串行。项目自己加了 flock 包装脚本，但 worker 临时拼的 cargo 命令管不到，等锁的 lane 在看板上还显示在跑。

- `parallel.yaml` 新增 `build_slots`（整台机器同一时间最多几路在编译，默认 0 = 不限）和 `build_slot_wait_min`（默认 60）。
- 新命令 `superh.py build-slot -- <命令>`：拿到一个令牌（`.git/super-harness/build-slots/` 下的 flock）才运行命令，退出码是命令自己的，被信号结束的是 128+N；SIGTERM、SIGINT、SIGHUP 转给命令。只有一个带空格的参数时按 shell 命令运行。等令牌超过 `build_slot_wait_min` 分钟就不运行、退出码 75；0 = 一直等。`build_slots` 为 0 时直接运行命令，所以项目可以不论配没配都这样写。已经拿着令牌的进程里再调用（环境变量 `SUPERH_BUILD_SLOT`）直接放行，不会自己等自己。lane 从 `SUPERH_KEY` 或当前目录所在的 worktree 认；当前目录不在仓库里时按 `SUPERH_WORKTREE` / `SUPERH_MAIN_ROOT` 找，都找不到就直接运行命令，不让编译因此失败。
- 配了 `build_slots` 时：launch 把 `SUPERH_BUILD_SLOTS` 传给 worker；worker prompt 新的「本次运行的额外约定」一节要求编译、测试命令经过 build-slot；`harness-prompt-suffix.py` 在 build、implement 等后缀里加同样一段，项目验证命令也带上前缀，所以 bmad-build-auto 派的子 agent 也拿得到。integrate 跑 `verify_command` 时自己拿令牌，等待时输出 `BUILD_SLOT=waiting`，不计入 `verify_timeout_sec`。
- 看板在「进行中」里给等令牌的 lane 标「等编译令牌 N 分钟」，占着的标「正在编译」，顶上一行写令牌占用情况。tick 的 `build_slots` 字段列出谁在编译、谁在等。

**bad_spec 回环的 KEEP 补丁落在 /tmp（#34）**

12.9 在 B1 的 review 里判出 bad_spec，worker 回退代码前把第一次实现存成 `/tmp/spec-12-9-keep/attempt-1.patch`。那台机器的 `/tmp` 是内存盘，回退之后这个补丁是第一次实现的唯一副本。pipeline.md 只给 B3 的回环写了做法（#29），B1 的没有规定补丁放哪。

- 新命令 `superh.py keep-patch <KEY> [--base <rev>]`，在工作树里运行：把 `harness/<KEY>/start`（或 `--base`）以来除 spec 以外的全部改动，包括未跟踪的文件，存成 `.git/super-harness/lanes/<KEY>.keep-<n>.patch`，输出 `KEEP_PATCH=`。用临时 index 生成，不动真正的暂存区。inline 模式也能用。
- pipeline.md B1 的 dispatch prompt 接上新的一段「B1 的 bad_spec 回环」：回退代码之前先跑 keep-patch，Change Log 的 KEEP 写这个路径，不要另存、不要放 `/tmp`。
- retry 时最新的补丁还能干净地 apply（说明工作树里没有这些改动），输出 `KEEP_PATCH=`，下一个 worker 的 prompt 会让它在续跑 B1 时把补丁交给 bmad-build-auto 参考。cleanup 时删掉这一路的补丁。

**几路共用的递增编号（#35）**

数据库迁移目录 `migrations/NNNNNN_*`，4 路并行都建了 `000005_*`。文件名不同，git 不算冲突，合流时由冲突处理子 agent 依次改号，还要同步改引用这些编号的边界清单和测试，每次由调度者在 merge-fix prompt 后面追加说明。

- `parallel.yaml` 新增 `sequences`（名字 → glob）、`sequence_patterns`（名字 → 正则，第 1 组是编号，默认 `^(\d+)`）和 `sequence_renumber_command`。
- integrate 在 rebase 之前比较：本路新增的编号和 sprint 分支自 lane 起点以来新增的编号有重叠，或者排在它们前面，就把本路新增的编号按原顺序改成 sprint 分支最大编号 + 1、+ 2……，位数不变，同一编号的几个文件一起 `git mv`。本路改过的文件里对旧文件名（去掉扩展名的部分）的引用换成新的。接着执行 `sequence_renumber_command`（环境变量 `SUPERH_SEQUENCE`、`SUPERH_RENUMBER`、`SUPERH_RENUMBER_FILES`），改别的引用。结果作为 lane 上的一个提交 `chore(<KEY>): renumber ...`，然后照常 rebase、build-verify、`verify_command`。输出 `RENUMBERED=`、`RENUMBER_REF=`、`RENUMBER_COMMIT=`。
- 钩子失败、`git mv` 失败或目标文件已经存在时，lane 退回顺延之前，记为 held（`hold_kind=sequence`），sprint 分支不动。人手工改号并 commit 后重跑 integrate；重跑时编号已经排在后面，不会再顺延一次。
- worker prompt 的「本次运行的额外约定」写出每个序列在 sprint 分支上的当前最大编号，提醒引用时写完整文件名。
- 只在合流时顺延，没有做派发时预留号段：开 lane 时不知道这条 story 会不会建迁移、建几个。

**子模块项目的合流（#36）**

项目用 git submodule 引入上游仓库，lane 的改动也提交到子模块里。父仓库的子模块指针和一份记录子模块提交号的兼容清单每次合流都冲突，一条 story 合过三次；integrate ff 之后主 worktree 的子模块检出不会跟着动；cleanup 只删父仓库的 lane 分支，子模块里留了 16 条。

- `parallel.yaml` 新增 `submodules`（子模块路径 → 子模块主线分支）、`submodule_manifests`（子模块路径 → 清单文件）、`submodule_manifest_command`、`submodule_check_command`。
- rebase 停在 `submodules` 里列出的子模块的指针冲突上时，脚本自己处理：一边包含另一边就取较新的；否则在子模块仓库里用 `git merge-tree --write-tree` 加 `commit-tree` 合并两边（sprint 那边是第一个父提交），不检出、不动工作区。父仓库指针改成合并结果，清单文件里的旧提交号（全长或缩写）换成合并结果后三方合并，配了 `submodule_manifest_command` 时改为执行它。lane 在子模块里的分支只快进到合并结果，lane 里的子模块检出跟着切过去。输出 `SUBMODULE_MERGED=`。lane 的子模块仓库和主 worktree 的不是同一个时，缺的提交先从另一边 fetch 到临时 ref。
- 子模块里两边改了同一处代码时不自动合，输出 `SUBMODULE_CONFLICT=`，冲突照常交给合流冲突子 agent。merge-fix.md 加了一段子模块的做法。
- rebase 结束后，这次合并过子模块的，执行 `submodule_check_command`，失败记为 held（`hold_kind=submodule`）。
- ff 进 sprint 分支之后：子模块主线只快进到新的指针（不 force、不推远端），输出 `SUBMODULE_MAINLINE=`；主 worktree 里检出了的子模块，指针变了就 `git submodule update -- <路径>`，输出 `SUBMODULE_UPDATED=`。update 这一步不依赖 `submodules` 配置，否则主 worktree 会显示子模块有改动，下一次合流因为主 worktree 不干净而 halt。
- cleanup 删 lane worktree 之后，把这一路留在子模块里的分支（和 lane 分支同名的、lane 检出过的）删掉，前提是已经并入子模块主线或 sprint 分支上的子模块指针，输出 `SUBMODULE_BRANCH_DELETED=`；没并入的不删，看板列出来。新命令 `superh.py submodule-branches [--prune]` 列出、删除之前留下的，还检出在某个 worktree 里的跳过（`IN_USE=`）。
- 合流冲突子 agent 手工把 lane rebase 到更新的 sprint 提交上之后，integrate 还拿记下的旧 `onto` 做 ledger 检查，报了误报。现在收尾时发现 sprint 分支最新提交是 lane 的祖先、又比 `onto` 新，就改用它，输出 `NOTE=lane 被手工 rebase ...`，ledger 检查、start tag、hash 对应表都按新的起点算。merge-fix.md 也写明不要重新 rebase。
- 第 3 条（worker 退出的退出码和信号）在 #34 里已经做了：launch 记下退出信号和当时的可用内存。

**负载抖动要留下依据（#37）**

worker 跑全量测试失败、单独重跑通过时按「负载抖动」处理，判断依据没留在任何产物里。一个 epic 8 条 story 里 4 条遇到，其中一条两次全量失败都没留用例名，事后分不清抖动和真失败。

- 新命令 `superh.py flaky [<KEY>] --test <用例名> [--test ...] [--excerpt <几行> | --excerpt-file <文件>] [--load 9.8]`：记下用例名、失败输出最后 20 行以内、当时的 load average（1/5/15 分钟）和 CPU 数，存在 `.git/super-harness/flaky.json`。KEY 不写时从 `SUPERH_KEY` 或当前目录所在的 lane 认。没有 `--test` 时报错：说不出用例名的不能按抖动处理。
- `harness-prompt-suffix.py` 的 build、implement、2 到 5、chore 后缀加了这条规则；worker.md 和 pipeline.md「测试由谁负责」一节也写上了。
- integrate 在 ff 之前，把这一路的记录写成 spec 末尾的「负载抖动记录（super-harness）」表，作为 lane 上的一个提交，输出 `FLAKY_RECORDED=`。inline 模式由子 agent 自己在 spec 验证记录里写一行。
- 同一个用例在两路以上被判为抖动时，`flaky` 输出 `REPEATED=`，tick 的 `flaky_repeat` 和看板列出它。`superh.py flaky --known <用例> --note <原因>` 登记为已知抖动后不再提示，`flaky --list` 列出全部记录。
- 第 3 条建议（全量测试排队）用 #34 的 `build_slots`：把全量测试命令也经过 `superh.py build-slot`，几路就不会同时跑。parallel.yaml 模板里加了这句说明。

**run --epic（#38）**

`/super-harness:run --epic 1 ~ 3` 原来没有这个参数，范围只在调度者的上下文里，每轮 tick 手工跳过后面的 epic；范围内做完了 tick 还给 `launch`，看板的进度也按全部 story 算。

- `start-run --epic <范围>` 认 `3`、`1-3`、`1~3`、`1..3`、`1,2,5`、`epic-2`，带空格分开写的也拼起来认。范围写进 `run.json`，输出 `SCOPE_EPICS=`；`--all-epics` 清掉，run.md 在用户没带 `--epic` 时传它。sprint-status.yaml 里没有某个 epic 的 story 时输出 `WARN=`。写法不对时 halt。
- 范围外的 backlog story 在 plan 里显示为「范围外」，不进 `launch`；上次运行为范围外 story 准备好、还没启动的 lane 也不从 `queued` 派发。已经在跑的范围外 lane 照常跑完、合流。epic 屏障和 retro 屏障不变，`retro_due` 只列范围内的 epic。
- tick 的 `pending_count` 只算范围内的 story（范围外停住的 lane 也不算），范围内做完时给出 `finished`，只剩被挡住的给出 `stalled`。新字段 `scope`：范围、范围内完成数和总数、范围外还没做的条数。看板多一行「本次范围 epic 1-3：完成 a/b；范围外还有 c 条没做」。

**测试**

- `superh_test.sh` 加 K35（K35a～K35g）：worker prompt 写出当前最大编号；先合入的一路不动，后一路 up、down 一起顺延、本路文件里的引用跟着改、钩子拿到对应关系、顺延是一个提交；钩子失败时 held 并退回原样，修好后重跑合入。加 K36（K36a～K36j）：ff 之后子模块主线快进、主 worktree 干净；指针冲突在子模块里合并、清单改成合并结果、lane 的子模块分支和检出跟过去、校验命令执行；cleanup 删子模块分支；`submodule-branches` 列出和清理、跳过还检出的；手工 rebase 到更新的 sprint 提交后 onto 和 start tag 跟着走；子模块里真有代码冲突时交给子 agent。加 K37（K37a～K37g）：flaky 记录和认 lane、合流写进 spec、第二路 `REPEATED=`、看板和 tick 列出、登记已知抖动、没有用例名报错、后缀带规则。加 K38（K38a～K38g）：`--epic 1 ~ 2` 写进范围、范围外不派发、plan 和看板显示范围、范围内做完给 `finished`、`--epic 9` 派发、写法不对 halt、`--all-epics` 清掉。
- `superh_test.sh` 加 K33（K33a～K33j）：折行列表第二行的前置不丢、`flatten-deps` 报告并合回一行、认不出的行让 tick 和 `sprint-status.py next` 停下；第一次冲突 `allowed`、同一次 rebase 没解完 `person`、另一路改过同一文件后第二次冲突 `allowed` 并写出 `CONFLICT_WITH=`、看板写明第几次和哪一路。加 K34（K34a～K34x）：auto 阈值、内存低时不派发并给出 `mem-wait`、launch 拒绝、`reclaimed` 判定和一次一路重排、观察期、`mem-wait` 超时和返回、重试上限、SIGTERM 不算回收；`build_slots=0` 直接运行、`build_slots=1` 时第二个等待且 tick 和看板显示、嵌套放行、`verify_command` 也等令牌、worker prompt 和子 agent 后缀带上要求；keep-patch 的内容和不动 index、retry 和 worker prompt 指向补丁。整套测试用 `SUPERH_TEST_MEM_AVAIL_GB` 固定可用内存。
- `parked_deps_test.sh` 加 Y 一节：各种依赖写法、合回一行、三种认不出的情况。`retro_item_sync_test.sh` 加 R9：假的上游脚本折了行，`retro-item-done` 之后合回一行。

## v0.5.4 — 2026-11-14 — 磁盘余量和磁盘写满（#31）、retro-fulfill 认 chore spec 的 cross_story_artifacts、init 认 BMad 6.12 运行目录（#32）

**磁盘写满（#31）**

一个项目 3 路并行、共用一个 cargo target 目录，Epic 10 期间根分区被写满三次，10.3、10.5、10.6 的第一次 attempt 都中途失败。看板上它们是 `blocked` 和 `crashed`，分不出哪一路是磁盘满；10.3 的 spec 在 worker 工作树里被截成 0 字节；合流验证前的磁盘守卫退出 1，又被记成 `hold_kind=verify`。余量全靠调度者记得去看。

- `parallel.yaml` 新增三项。`disk_check_paths`：要看的路径，留空时看 `worktree_root` 和主 worktree 所在的分区，同一分区只算一次。`disk_min_free_gb`：最低余量（GB），默认 `auto`，即 10G、但不超过该分区容量的 10%；写数字就按数字算，0 表示不检查。`disk_cleanup_command`：清理命令，默认留空。一开始默认是固定的 10G，跑全量测试时发现本机 /tmp 是 9.8G 的 tmpfs，空着也低于 10G，放在这种分区上的项目会一直停着，所以改成按容量封顶。一路产物几十 G 的项目要按「一路大小 × 并行路数」写一个数字，模板注释里写了。
- 任何一个分区低于阈值，tick 不再给出 launch、queued 和 integrate，推迟的合流列在 `disk.deferred_integrate`，在跑的 lane 不动。prepare、launch、integrate 自己也检查，余量不够就输出 `STATUS=disk-low`、退出码 5，lane 不改。余量回来后自动恢复。
- 等到没有 lane 在跑（working、prepare、integrate 都没有），配了 `disk_cleanup_command` 的，tick 给出 `next_action=disk-cleanup`，调度者执行 `superh.py disk-cleanup`。同一次余量不足只执行一次；执行后仍不够，tick 给出 `disk-low`，调度者 halt 等人腾空间。余量回到阈值以上之后，下一次不足时可以再执行。时机按 #26 的 `post_epic_command` 处理，有 lane 在跑就推迟。
- 新的 lane 阶段 `disk_full`，不再并进 blocked、crashed、failed。判定依据有这几种：worker 回报 `--status disk_full`（worker prompt 和 pipeline.md 的 lane 约束都加了这个状态）；worker 退出或丢失时没有回报，而 stream 日志、stderr 日志末尾、result 文本里有 `No space left on device`、`os error 28`、`ENOSPC`、`[Errno 28]`；launch 自己写日志时报了磁盘写满；退出时（进程丢失的看现在）余量低于阈值；worker 回报 blocked / failed，summary 或 halt 里有这些报错。worker 自己回报的不看构建日志，因为 story 自己的测试可能就会打印 ENOSPC。
- 余量够了以后，tick 的 `disk_retry` 列出这些 lane，`next_action=disk-retry`，调度者执行新的 `superh.py retry --disk-full`，一次重排全部。每路最多自动重试 2 次，之后留在看板上等人。
- integrate 里 build-verify 或 `verify_command` 的输出有上面那些报错（或者失败时余量已经低于阈值），输出 `STATUS=disk-full`、退出码 5，lane 仍是 integrating，不记成 `hold_kind=verify`，余量回来后重新合流。连续 3 次才挂起，`hold_kind=disk`。
- 看板顶上写明哪个分区剩多少、阈值多少，清理命令是否已经执行过；磁盘写满的几路列在「需要你处理」，附批量 retry 命令。新命令 `superh.py disk` 打印各分区余量。
- launch 开始和结束、retry 时给这一路的 spec 留一份副本（`lanes/<KEY>.spec-backup.md`）。retry 或下一次 launch 前发现 spec 是 0 字节，或者不到备份的一半（备份至少 1KB），就从副本恢复，原来的短版本另存为 `lanes/<KEY>.spec-short-<时间>.md`，输出 `SPEC_RESTORED=`，看板也会列出。launch 结束时只告警，不恢复。
- superh 自己写的文件统一先写同目录临时文件再 rename：状态 JSON 本来就是，这次补上合流时写进 lane 的 `deferred-work.md`、spec 末尾的 hash 对应表、codex 报告的 `head_rebased:`、reopen 改写的 spec 和 worker prompt。写失败时临时文件会删掉。`git merge-file` 报错（不是冲突）时不再把它可能为空的输出当成合并结果。`harness-commit.py` 往 `.gitignore` 追加 Go 二进制时也改成整体替换。sprint-status.yaml 和账本原来就是这样写的。
- launch 写日志遇到磁盘写满时不再直接崩掉：停止写日志，继续读完 worker 的输出，把错误记进 proc 记录，作为判定 `disk_full` 的依据。

**retro-fulfill 不认 chore spec 的 `cross_story_artifacts:`（#31 附带）**

chore J1 的 spec 在 frontmatter 声明了要改 `spec-10-10-*.md`，`harness-commit.py retro-fulfill J1 --epic 10` 照样被 cross-story isolation 拦下。`read_cross_story_allowlist` 按 story key 找 spec，retro-fulfill 的 key 是行动项代码 J1，找的是不存在的 `spec-J1.md`。现在它和 `read_planning_artifacts_allowlist` 一样走 `_resolve_spec_md_path`：retro-fulfill 时先按 sprint-status.yaml 里这条行动项的 `chore_spec:` 找，找不到再按 `chore-retro-c<epic>-<code>-*.md` 兜底。三处调用都传了 epic 和 stage。`harness_commit_planning_artifacts_test.sh` 加 P8（声明了就放行）、P9（没声明仍然拦）。

**init 不认 BMad 6.12 的运行目录（#32）**

BMad 6.12.4 的 `bmad-prd`、`bmad-architecture`、`bmad-product-brief` 默认把产物写进带日期的运行目录，例如 `prds/prd-myproj-2026-11-07/prd.md`。`run_sprint_init_check_prereq.sh` 只认 `prd.md` / `prd/`，PRD 判为缺失，init 在 §A.5 提前结束；architecture 能过只是因为 `architecture/` 目录存在，被当成了 sharded 布局，§2 提取时找不到子文件，字段全走 fallback。

- 三项产物各按顺序认三种布局：单文件、运行目录、sharded。PRD 认 `<prd_output_path>/<运行目录>/prd.md`，architecture 认 `<spine_output_path>/<运行目录>/ARCHITECTURE-SPINE.md`，product-brief（可选）认 `<brief_output_path>/<运行目录>/brief.md`。
- 输出位置不写死：读各 skill 的 `<x>_output_path` 和 `run_folder_pattern`，覆盖顺序是 `_bmad/custom/<skill>.user.toml` > `_bmad/custom/<skill>.toml` > `.claude/skills/<skill>/customize.toml` > 内置默认值。`run_folder_pattern` 里的占位符换成通配。
- 有多个运行目录时，frontmatter `status: final` 的优先，再按目录名里的日期取最新的。
- sharded 判定收紧：`architecture/`、`prd/` 目录下要直接有 `.md` 文件才算，只有运行目录的不算。
- helper JSON 加了 `prd_path`、`architecture_path`、`product_brief_path` 和各自的 `*_form`（`single` / `run-folder` / `sharded`）。init.md §2 直接用这些路径，运行目录按单文件处理、按章节语义找。
- init.md §A.5、§A.7、§1、§2 和 architecture.md 的说明同步改了，早结束块里的 BMad 产物路径也换成 6.12 的写法。
- 测试：`run_sprint_init_test.sh` 加 F10～F14（默认运行目录、多个运行目录的选择、customize.toml 和 `_bmad/custom` 覆盖、只有运行目录的 `architecture/` 不算 sharded、单文件优先和 brief 运行目录）。F7 原来靠空的 `architecture/` 目录通过，现在补了一个子文件。用 issue 现场的项目（BMad 6.12.4）实跑过，PRD 和 architecture 都命中运行目录。

**测试**

- `superh_test.sh` 加 K31 一节（K0～K23）：auto 阈值按分区容量封顶、低于阈值不派发、看板说明、prepare 拒绝且不建 lane、disk-cleanup 只执行一次、有 lane 在跑时推迟、新一轮不足可以再清理、ENOSPC 退出判为 disk_full、余量回来后 `disk_retry` 和 `retry --disk-full`、重试上限、worker 回报 disk_full 和 blocked 里带 ENOSPC、retry 从备份恢复 0 字节的 spec、余量不足时推迟合流、`verify_command` 的 ENOSPC 不挂成 verify、连续 3 次挂成 `hold_kind=disk`、腾出空间后手工 integrate 合入。整套测试用 `SUPERH_TEST_DISK_FREE_GB` 固定余量，不受机器实际磁盘影响；K31 里需要「余量不足」的用例显式把阈值设成 10。

## v0.5.3 — 2026-11-13 — 合流时 deferred-work.md 按 FU 合并（#30）

一个项目里 Story 8.5 给台账最后一条 FU-8.4.B7 加了 resolved 历史行，Story 8.7 先合入、在文件末尾追加了 FU-8.7.B1～B3 一节。8.5 合流 rebase 之后，这条历史行落在了 FU-8.7.B3 下面：FU-8.4.B7 标着 resolved 却没有历史，FU-8.7.B3 标着 pending 却有一条「resolved by Story 8.5」。格式合规，`lint_deferred_work.sh` 查不出来。

用 issue 给的最小 fixture 回放过：两边都在文件末尾插入，git 是报冲突的，放错位置的是 integrate 自己的冲突消解。它对 `deferred-work.md` 做整份文件的行级 union，sprint 分支那一节在前、lane 的历史行在后，历史行就接到了 FU-8.7.B3 的块里。

- 冲突消解改成按 FU 合并。先照旧做行级 union，保留整体布局和 FU 以外的行；再把每条 FU 的块（头行和它下面缩进的行）换成这一块单独三方合并的结果。只有一边改了就取那一边；两边都改了就对这一块做三方合并，冲突时对这一块做 union。账本里有重复的 FU id 时没法按 id 对应，退回整份 union，NOTE 里会注明。
- rebase 结束后逐条比对 FU（issue 里的做法 1），git 无冲突地合错位置也能查出来。比对的三方是 rebase 前的 lane、sprint 分支和两者的 merge-base：lane 改过、sprint 分支没改的 FU 要和 lane 的版本一致；lane 没改的要和 sprint 分支一致；两边都改的要等于这一块的三方合并结果，合并有冲突时两边各自新增的行都要在，也不能有别处来的行。对不上就挂起，`HOLD_KIND=ledger`，每条对不上的 FU 输出一行 `LEDGER_FU=`，sprint 分支不动。
- 挂起后在 lane worktree 里改好账本并 commit，重跑 integrate。lane 有了新提交就以人改的为准，不再比对；如果期间 sprint 分支又动了、需要重新 rebase，新的 rebase 照常比对。
- lane 的写法不变（issue 里的做法 2 没有采用）。
- 测试：新增 `ledger_merge_test.sh`，用 8.5、8.7 的形状回放，覆盖按 FU 消解、比对查出旧的 union 结果、两边改同一条 FU、重复 id 退回、挂起和人工修复后重跑。`superh_test.sh` 的 I8 改成检查「按 FU 合并」。

**测试相关**

- `simulate_clone_test.sh` 在插件源码树里跑会失败，报 `.claude/harness/scripts/ 不存在`。它从脚本位置往上三级找项目根，在源码树里找到的是插件仓库根，那里没有部署产物。现在测试先看上一级有没有 `.claude-plugin/plugin.json`：有就用 `deploy_assets.sh` 部署到临时目录再检查，没有就照旧拷项目的 `.claude/`。两种位置都跑通过。它因此从 `run_all_tests.sh` 的 KNOWN_STALE 名单里移除，名单现在是空的。

## v0.5.2 — 2026-11-10 — 延后项和 codex FU 去重、follow-up 的 bad_spec 回环（#28、#29）

**同一问题在 deferred-work.md 记两条（#28）**

一个项目里出现过两次：B2.3 的 codex 修复 agent 先立了 FU-6.8.C1，「关联」里写明它就是 spec frontmatter `deferred:` 的第 3 条；B4 的 build-sync 照样把第 3 条导入成 FU-6.8.B3（pending）。两次都要等到 epic retro 手工标 superseded。build-sync 判重只看 `FU-<X.Y>.B<n>` 这个 id，不读别的条目写了什么。

- 定了一个固定标记：`covers: frontmatter deferred #N`，写在 codex FU 的「关联」里，同时覆盖几条就写 `#2 #3`。自然语言的写法（「第 3 条」「第四项」）不认。
- `harness_spec.deferred_covers()` 从账本里找本 story 的 FU（`[source:<阶段>-of-<short id>]`，build-sync 自己导入的 `build-auto-of-` 不算）里的这个标记。`import_spec_deferred` 导入第 N 条时，被覆盖的照常按位置编号成 `FU-<X.Y>.B<N>`，但直接写成 `[status:superseded]`，「关联」最前面是那条 codex FU，「历史」记一行 `pending → superseded by build-sync` 和原因。B 编号不出现空洞，按 id 判重的幂等逻辑不用改。
- `harness-commit.py build-sync` 的 `SPRINT_STATUS_AUTO_SYNC=import-deferred` 行，被覆盖的条目 value 是 `superseded(covered-by:FU-...)`。
- `pipeline.md` B2.3 的修复 prompt 要求立 deferred FU 前对一遍 spec 的 `deferred:` 列表，同一问题就写这个标记。schema 文档 §3.4 同步。
- 已经在账本里的重复条目不会被改，仍按以前的办法在 retro 里处理。
- 测试：build_pipeline_test.sh 加 S3。

**follow-up review 里的 bad_spec 回环（#29）**

bmad-build-auto 的 bad_spec 分支要求先回退代码、再按 KEEP 重做。B3 开始时代码已经提交，harness 的调度契约又不许 reset、checkout，worker 只能自己权衡。那次的 worker 推出来的做法是对的（不回退，`baseline_revision` 不动），换一个 worker 未必。

- `pipeline.md` §B3 的派发 prompt 在 Build intent 后面接一段「follow-up 的 bad_spec 回环」：不回退，KEEP 就是已提交的改动加上本轮未提交的改动；回到 step-03 时不重新记 `baseline_revision`；只按改过或新增的 Tasks 做增量实现；`review_loop_iteration` 每次回环前加 1，超过 5 就 HALT blocked。0.B 续作表里 `followup` 一行改写的 intent 也接这一段。
- 计数没有照 issue 的提议改成「接着 B1 的值加、不清零」。bmad-build-auto 的 step-01 对 done spec 明确要求先把 `review_loop_iteration` 清零（`followup_pass` 置 true），harness 再要求不清零，worker 又会碰上两条互相冲突的规则。所以上限仍按一轮 review 算，follow-up 这一轮单独数到 5。issue 现场的 spec 停在 1，也和「清零后回环一次加 1」对得上。

## v0.5.1 — 2026-11-08 — 收件箱显示备选方案（#27）

一个项目跑到 Epic 6 时，收件箱里 37 条从 spec 导入的决定都没有备选项，看板上也只有问题和采用两行，用户看不出 worker 当初还考虑过哪些读法。

- `bmad-build-auto-suffix.md` §9 的行格式加了备选字段：`- [C-n] <问题> — 采用：<做法> — 备选：<读法 B> / <读法 C>（理由：…）`。有两种以上读法、worker 从中挑了一种时必须写；只有一种合理做法时可以省略。没选的原因写进理由。`（并入 C-3）` 放在理由之后。
- `harness_spec.spec_confirm_items` 解析备选，结果放进 `options`。多个备选按 ` / `（两边带空格）、`／` 或 `｜` 切开，所以 `a/b` 这样的路径不会被拆开。也认「候选」「其他读法」这些写法，前面可以用 `；`、`，`、`—` 隔开。
- 顺手修了一处解析：行尾的 `（并入 C-1）` 以前会混进字段里。没写理由时它留在「采用」末尾，写了理由时理由变成 `y）（并入 C-1`。
- `spec-decisions` 和 launch / integrate 的自动导入把备选写进收件箱条目的 `options`。已经导入、当时没有备选的条目，spec 补上备选后再导入一次会补进去，不新增条目。已有 spec 里没写备选的，不会凭空多出备选。
- `superh.py board` 的「待你确认」栏：有 `options` 的条目多打一行，spec 来源的叫「备选」，调度者 `decide --option` 记的叫「选项」（后者包含采用项）。新开关 `board --full` 把问题、采用、备选、理由都显示全文，不截到 80 字。`/super-harness:board --full` 同样可用。
- `superh.py decisions` 对 spec 来源的条目同样标「备选」。
- 测试：superh_test.sh 加 S8a～S8e。

## v0.5.0 — 2026-11-07 — 后缀改成文件引用、待确认取舍进收件箱、合流 hash 对应表、两本账对齐、独占资源、清理钩子（#18～#26）

Epic 1～5 跑下来报的 9 个 issue 一起处理。#18 的大部分和 #21 的续跑命令 0.4.0 已经做了，这一版补齐剩下的部分。

**子 agent 拿不到代答政策（#21）**

- `harness-prompt-suffix.py <stage> --file`：完整后缀（调度契约、代答政策、项目语境）写进 `.git/super-harness/suffix/<stage>-<hash>.md`，stdout 只有两行：一句「先 Read 这个文件」和标记 `[harness-suffix <stage> <hash>]`。文件按内容 hash 命名，所有 worktree 共用，不会弄脏工作区。`pipeline.md`、worker prompt、codex-catchup 的每一处派发都改成接这两行。以前 worker 手贴约 5000 字的后缀，三次写成了占位符（`BUILD_SUFFIX_PLACEHOLDER`、`FILLER_SUFFIX`、`$(SUFFIX)`）。不带 `--file` 时输出和以前一样。
- `superh.py launch` 读 worker 自己的 Agent 调用：prompt 里提到 bmad-build-auto、Build intent 或 codex 处理，却既没有上面的标记（或标记指向的文件不存在），也没有内联的代答政策段，就输出 `PROMPT_SUFFIX_MISSING=<B1|B2.3|B3> <描述>（prompt N 字，结尾：…）`，并记一条 `kind: audit` 进收件箱（`DECISION_IDS=`）。这一路照常合流，不挂起；推翻这条只做记录（`NEXT=manual`）。

**嵌套子 agent 的完成通知送错对象（#20）**

- 这是 Claude Code 运行时的行为，插件只能兜底。`pipeline.md` §−1 (a) 和 worker prompt：收到不是自己直接派出的子 agent 的完成通知时，用 `SendMessage` 原文转给派它的 build agent，不要自己接着做。
- `harness-prompt-suffix.py build` 的调度契约第 2 条：子 agent 显式传 `run_in_background: false`；工具结果仍显示在后台时不结束本轮；通知迟迟不来而那个子 agent 的产物已经落地（spec status、Tasks 勾选、该写的文件）时按产物继续，并在返回报告里写一行。产物没落地时继续等，不按「没有输出」判它卡住（0.3.5 的规则不变）。
- issue 里提的「按产物轮询加超时」没有做成通用超时：一次构建本来就可能十几分钟没有输出，超时会重新引入 #16 的误判。

**spec 里的待确认取舍进收件箱（#24）**

- `bmad-build-auto-suffix.md` 新增 §9：自己定下、需要用户确认的取舍写进 spec 末尾唯一的 `### 待用户确认` 段，一条一行 `- [C-n] <问题> — 采用：<做法>（理由：…）`，follow-up review 接着编号，和已有条目同一件事的写 `（并入 C-3）`。
- `superh.py launch`（worker 退出后）和 `integrate`（build-verify 通过后）自动导入：`### 待用户确认` 段，以及旧写法（标题或加粗行里带「待用户确认」「待你确认」「待确认」的段落，例如「残余风险和待用户确认的事」）下的列表项。每项一条 `kind: spec`，带 `spec_ref`（`C-n`，没有编号的按文字 hash）和 `merged_into`（`并入 C-3` 换成 C-3 对应的 D 编号）。按 `spec_ref` 去重，重复导入不会多出条目。Clarifications 块（reopen 写的答复，已经在收件箱里）不导入。输出 `SPEC_DECISIONS_IMPORTED=` / `SPEC_DECISIONS=<条数>`。
- 新命令 `superh.py spec-decisions <KEY> [--spec <路径>]`：inline 模式在 B4 后跑一次；输出 `IMPORTED=`、`SPEC_ITEMS=`、`INBOX_ITEMS=`，两个数对不上时 `WARN=`。
- `decisions` 列表显示来源段落和「并入」。`override` 一条 `spec` 决定只做记录，输出 `NEXT=manual` 和 `SPEC=`：worker 是按这个取舍写的代码，没有可回退的提交，按新决定另开 chore 或 story。

**合流 rebase 后旧 hash 找不到（#25）**

- `integrate` 第一次 rebase 前记下 lane 的原始 HEAD（`orig_head`），rebase 后按作者、作者时间、提交说明把旧提交和新提交配对，记在 lane 的 `rewrites`，输出 `REWRITTEN=<旧> → <新> <说明>`。patch-id 在重放到新基线后经常对不上（issue 里 9 对只有 3 对一致），所以不用它。
- 合流验证通过后、ff 之前，在 lane 里追加一个提交（`docs(<KEY>): record commit hashes rewritten by the integrate rebase`）：spec 末尾加 `### 合流 rebase 后的提交对应（sprint 分支 <hash>）` 表，codex 报告 frontmatter 在 `head:` 后面加 `head_rebased:`。原文不改；同一个 onto 只写一次，sprint 分支又动过、再次 rebase 时换掉上一张表。这个提交被 hook 拒绝时只输出 `WARN=`，合流照常。
- spec 的 `baseline_revision` 指向被改写的 lane 提交时，`integrate` 另输出 `BASELINE_REVISION_REBASED=`。`run` §4 写 codex-skipped marker 时优先用它，以前写进去的是一个不在任何分支上的 hash。

**retro 行动项两本账（#23）**

- `sprint-status.py retro-item-done <EPIC> <CODE>`：先翻原生 `action_items` 的 `epic-<EPIC>-retro-<CODE>`（有 uv 和上游 `bmad-retrospective/scripts/sprint_status.py` 时走上游 `--set-action-status`，没有就只改那一行），再把 `retro_action_items` 那一条翻成 done。嵌套写法和旧标量写法都认。上游拒绝时 harness 账不动，退出码 1。
- `sprint-status.py action-sync [--fix]`：列出 harness 已 done、原生还没 done 的条目（`MISMATCH=`，退出码 3），`--fix` 按 epic 一次补齐。原生先 done 的只报 `NATIVE_AHEAD=`。
- `pipeline.md` §0.A.0 兑现循环改用 `retro-item-done`；手工兑现和 harness 类行动项（提 issue、升级 plugin）同样用它。阶段 ⑥ dispatch retro 之前先跑 `action-sync --fix`，改动随 commit row 6 提交，retro 的 follow-through 段不用再逐条手数。`bmad-retrospective-suffix.md` §7 同步。

**阶段顺序和产物格式（#19）**

- 第 1、3 条 0.4.0 已做（`AUTO_SPLIT=`、标题层级容错）。`pipeline.md` B2.3 补一句：dispatch 修复 agent 之前确认 `next_action_code` 是 `codex-fix`。
- 第 4 条：新增 `harness_spec.codex_handling_rows()`。`harness-state.py` 的 `codex_handling_rows` 改为按 F 编号去重计数，另有 `codex_handling_malformed`（段里提到 F 编号、但不是 `- [F-N ...]` 格式的行，例如 `- **F-1 high** … \`fixed\``、表格行），`--resume-prompt --stage 4` 列出行号。`harness-commit.py 4` 提交前核对，有格式不对的行（`HANDLING_ROW_MALFORMED=`）或处理记录少于 finding 数（`HANDLING_ROWS=n/N`）时 `STATUS=halt`。`pipeline.md` B2.3：用 SendMessage 让修复 agent 改格式，它已结束的由主 agent 只改这几行的格式，再重跑，不算 §3 halt。
- 第 2 条：bmad-build-auto 自己允许运行中的子 agent 提交（step-04「Keep commits already created during this run」），所以不当作违规。`build-verify` 现在输出 `COMMITS=` 和每个 `COMMIT=<sha> <说明>`；改了项目代码、却早于 spec `baseline_revision` 的提交另列 `PRE_BASELINE_COMMIT=` 并给一行 `WARN=`（这类提交不在这一轮 review 的 diff 里）。不 halt：spec 改回 `in-progress` 重跑时 baseline 会后移，上一轮已经 review 过的提交也会落在这里。

**独占资源（#22）**

- `parallel.yaml` 新增 `resources`（story key 或 glob → 资源名列表）。tick 保证同一资源同一时间只派给一路：一路从 prepare 起占着，直到合入或 abandon，停下等人的也继续占着；同一轮两条就绪 story 声明了同一资源时只派前一条。plan 写「等待资源 X（KEY 正在用）」。
- `resource_acquire` / `resource_release`（资源名 → 命令）：第一条要用它的 story 启动 worker 前执行 acquire（失败记为 held，`HOLD_KIND=resource`）；`mark done`、`abandon` 之后没有未完成的 story 还要用它时执行 release，`end-run --finished` 释放剩下的。输出 `RESOURCE_ACQUIRED=` / `RESOURCE_RELEASED=`。0.4.0 的 `env_*` 是全局单例，这里按 story 声明。

**共享构建缓存只增不减（#26）**

- `parallel.yaml` 新增 `lane_cleanup_command`（`cleanup` / `abandon` 删 worktree 之前执行，环境变量多 `SUPERH_BRANCH`）和 `post_epic_command`（新命令 `superh.py post-epic <N>`，`run` §5 在 retro 之后执行）。post-epic 遇到还有 lane 在跑时输出 `STATUS=deferred`，tick 停止派发新 worker，等它们停下给出 `next_action: post-epic`。两个命令默认留空，失败只告警。超时 `hook_timeout_sec`（默认 1800）。
- 插件不识别 cargo 的产物布局，按路径回收某一路的 crate 产物交给项目写在 `lane_cleanup_command` 里。模板注释说明了共用 target 目录的两个坑：`target/debug/` 顶层的可执行文件（集成测试 `CARGO_BIN_EXE_*` 指向的那份）文件名里没有 hash，几路会互相覆盖，这很可能就是 5.10 和 5.9 串产物的原因；同一个 target 目录上的 cargo 构建还会抢同一把文件锁。

**worker 模型（#18）**

- 0.4.0 已经做了 init / start-run 提示和 launch、看板显示实际模型。这一版补上：配了 `worker_model`（别名 opus / sonnet / haiku / fable，或完整 id），而 init 事件里的模型对不上时，launch 输出一行 `WARN=`。

**测试**

- `superh_test.sh` 新增 D18 一组 22 项（S1～S22），I 组加 I11b（rebase 对应表）。fake worker 支持模拟一次 Agent 派发和往 spec 追加内容。
- 新增 `retro_item_sync_test.sh`（8 项）：两本账一起翻、幂等、旧标量写法、`action-sync` 检查和 `--fix`、上游拒绝时 harness 账不动。

已经在跑的项目先 `/super-harness:update`。`parallel.yaml` 不会被覆盖，新键不写就是默认值（不声明资源、不跑钩子），想用的照模板加。

---

## v0.4.0 — 2026-11-07 — 托管模式少打断：决策收件箱、机械故障自愈、resume 续跑（#17）

`/super-harness:run` 3 路并行跑一个 6 条 story 的 epic，调度会话打断了用户十来次。其中 6 次是脚本能判断的机械故障，5 次是有推荐项的决定（用户每次都选了推荐项），真正要人拍板的只有 2 到 3 次。这一版按 issue 的四条建议改，外加 `worker_model` 的提示。

**决策收件箱（`decision_mode`，默认 `proceed`）**

- 新增 `pipeline.md` §3.3（lane 模式）。bmad-build-auto 停在 `intent gap`、`unclear intent`、`matrix ambiguity`，或在 Auto Run Result 里列出待回答的问题时，worker 按 answer-policy 从候选读法里挑一个，写成 JSON 交给新命令 `superh.py reopen <KEY> --decisions-file`。reopen 把答复写进 spec `<intent-contract>` 末尾的 `### Clarifications（…，按推荐项代答，待确认）`，B1 停的改回 `draft`，B3 停的改回 `in-review`，然后 commit。spec 在停下时还没入库的，先把停下时的样子单独 commit 一次，推翻决定时回到这里。B3 阶段的 reopen 会把 `followup-start` 挪到新提交上。bmad-build-auto 在 review 阶段停下时留在 artifacts 目录的 `.patch` / `.diff`（未入库）挪到 `.git/super-harness/patches/<KEY>/`，不删除。worker 随后按 §0.B 续跑，这次重新 dispatch 不计入 §3 的 4 次上限。每条 story 最多代答 2 次，第 3 次 reopen 返回 `STATUS=halt`，worker 回报 `blocked`。
- 决定记在 `.git/super-harness/decisions.json`（`pending`）。看板新增「待你确认（已按推荐项继续）」一栏，tick 新增 `decisions_pending`，`start-run` 和 `end-run` 输出 `DECISIONS_PENDING=`。新命令：`decisions [--all] [--json]`、`confirm <ID…> | --all [--key K]`、`override <ID> --answer "<新决定>" [--yes]`。
- `override`：这一路还没合入时，把 lane worktree 回退到决定之前的提交，`built` / `followup` 这类之后才打的 tag 删掉（B3 的决定保留 `followup-start`，挪到回退点），之后做的决定标成 `superseded`，同一批的其他答复保留，换上用户的答复后重新排队。不带 `--yes` 只列出要回退的提交和 tag。已经合入的只记为 `overridden` + `needs_followup`，输出 `NEXT=manual`。worker 正在跑时返回 `STATUS=busy`。合流时已经 rebase 过的 lane（回退点不在现在的分支上）、回退点上没有 spec 的，在动 worktree 之前就拒绝。还没有 spec 时做的决定，回退后答复改写进 notes.json，不经过 spec。
- `answer-policy.md` 新增「必须人工确认的事」：对外发布（push、发版、对外提 issue / PR）、破坏性操作、硬闸门口径、钱 / 凭据 / 许可。这几类不代答，仍然停下。
- 调度者自己遇到的拍板题（`run` §−1）：有推荐项就选推荐项，`superh.py decide <KEY|-> --question … --chosen …` 记进收件箱，继续，不用 AskUserQuestion。`run` §5 retro 之后、§7 停滞、§9 完成时把收件箱交给用户；新增 §6.5 说明 confirm / override 怎么执行（override 先不带 `--yes` 给用户看）。
- `decision_mode: ask` 关掉代答，reopen 的决定模式会拒绝。

**正式的续跑命令：`superh.py resume <KEY> --note "<决定>"`**

- 对受阻、失败、进程丢失、配额耗尽的 lane，把每条 `--note` 写进 spec 的 Clarifications，spec 是 `blocked` 时改回能续跑的状态（B1 → `draft`，B3 → `in-review`，可用 `--status` 指定），commit，挪 `followup-start`，lane 重新排队。调度者不用再进 lane 手工提交 spec、删 tag 重打。
- 还没有 spec 的（bmad-build-auto 在建 spec 前就停了）：删掉 `bmad-build-auto-result-*.md`，答复存进 `lanes/<KEY>.notes.json`，下一次 worker prompt 的「调度者转交的答复」一节带上，worker 把它加进 B1 首次 intent。
- `harness-state.py`：B3 阶段 spec 变成 `blocked` 时返回 `blocked`，以前会返回 `followup`，让 worker 对一个 blocked spec 再派一次 B3（bmad-build-auto 收到后只会再停一次）。`followup-start` 已打、spec 还没 done 的 B3 不再依赖 `followup_review_recommended` 判断，避免标志变了以后误判成 `sync`。
- `pipeline.md` §3.2 和 `run` §7：调度模式的续跑命令改为 `resume`。§3.1、§3.2 原来一律让 spec 改回 `draft`，B3 阶段停下的这样做会整条重新规划，改为 `in-review`（inline 模式同样适用）。

**机械故障自愈**

- `build-verify`：`## Auto Run Result` 写成了别的标题层级（`###` 等）时照样认，输出 `AUTO_FIXED=auto-run-result-heading level=hN`，不再报 `AUTO_RUN_RESULT_MISSING`。spec 不改。新增 `harness_spec.section_any_level()`。
- `harness-commit.py 3`：工作区里除了 codex 报告还有 B2.3 已经开始的修复时，只要这些路径 stage 4 都收（项目代码、spec、deferred-work.md），就只提交报告，其余留在工作区（已暂存的先 unstage），输出 `AUTO_SPLIT=left-for-stage-4 <路径>`。有 stage 4 也收不了的路径时照旧 halt。`pipeline.md` §0.B 对应那一行改了。
- 验证命令超时：lane 模式下 bmad-build-auto 停在 `implementation verification failed` / `patch verification failed`、原因是命令超时时，worker 用 `reopen --kind transient --status in-progress|in-review` 重跑一次（每条 story 一次）。合流时 `verify_command` 超时自动重跑 `verify_timeout_retries` 次（默认 1），输出 `SELF_HEAL=verify-timeout-retry`；命令失败（exit 非 0）不重跑。
- 前置环境：`parallel.yaml` 新增 `env_check_command` / `env_up_command` / `env_down_command` / `env_timeout_sec`。launch 启动 worker 前（检查期间这一路在看板上显示为准备中，不会被再派一次）、integrate 跑 `verify_command` 前先检查，没就绪就执行一次 `env_up_command` 再检查，输出 `SELF_HEAL=env-up`；还不行，launch 把这一路记为 held（`HOLD_KIND=env`，worker 不启动，环境好了 `retry`），integrate 记为 held（`verify-env`，环境好了重跑 integrate）。`end-run --finished`（`run` §9）执行 `env_down_command`。多路同时检查环境时串行执行。

**一路停住不拖垮整个 epic（`blocked_policy`，默认 `wait`）**

- `blocked_policy: continue` 时，处在受阻、失败、held、合流冲突的 lane 不再挡串行顺序（`no_deps_policy: serial`）、epic 屏障和 retro 屏障，tick 新增 `stuck_released` 列出它们。`depends_on` / `story_dependencies` 写明依赖它的 story 仍然等，它所在 epic 的 retro 也等它处理完。默认 `wait` 和 0.3.x 一样。

**worker 实际用的模型**

- launch 从 stream 的 init 事件读出模型，记进 proc.json，输出 `WORKER_MODEL=<模型>（配置：…）`，看板「执行中」一行带上模型。`worker_model` 留空时，`start-run` 输出一行 `WARN=`，说明它跟随全机共享的 `~/.claude/settings.json`，建议写死；init 收尾提示里也加了这一句。`parallel.yaml` 模板的注释同步。

**测试**

- `superh_test.sh` 新增 D17 一组 32 项和 D17b 一组 5 项（同一批两次 override、没有 spec 时的 override、B3 跑完后 resume 不挪 `followup-start`、CRLF spec 的 status 改写、检查环境期间不会重复 launch）。D17：reopen 的位置检查、保存的尝试 patch 被挪走、答复写在 `<intent-contract>` 内、停下时的 spec 单独 commit、harness-state 回到 B1、看板和 tick 列出待确认、`decision_mode: ask`、代答上限、confirm、override 的确认与回退、调度者决定的 override、B3 blocked 路由、resume 挪 `followup-start` 后 harness-state 回到 `followup`、没有 spec 时答复进 worker prompt、stage 3 拆分与不拆分、标题层级容错、环境自愈与 held、`blocked_policy` 两种取值、`worker_model` 提示、`end-run --finished`。M2 组加 1 项（verify 超时重跑一次）。fake worker 的 init 事件带上 model。

已经在跑的项目需要先 `/super-harness:update`，worker prompt、手册和 answer-policy 才会更新。`parallel.yaml` 不会被覆盖，新键不写就是默认值：代答默认打开，`blocked_policy` 默认 `wait`；想要这些新行为，照模板把 `worker_model`、`blocked_policy`、`env_*` 加进去。

---

## v0.3.5 — 2026-11-06 — 不按输出文件判断子 agent 卡住；提示孤儿容器（#16 补充）

#16 同一批次的另一路（2-6）也拿到了后台启动的结果。它没有退出，而是用 Monitor 盯着 build 子 agent 的输出文件。build 子 agent 当时在同步等它派出的实现子 agent，自己没有输出；实现子 agent 在调 aarch64 / musl 交叉编译，每次构建要十分钟左右。worker 盯了一个多小时，看到输出文件和 spec 都没变，就判断卡住、报了 `blocked` 并结束本轮。`claude -p` 退出，实现子 agent 被打断，它起的交叉编译容器没人管了，只能手工停。0.3.4 的 worker prompt 恰好写着「用 Monitor 或 Bash 盯着它的输出文件」，会引向同样的判断。

- `prompts/worker.md`：工具结果仍说启动到了后台时，用 Monitor 或 Bash 保持运行，只等完成通知。新增一条：不要根据输出文件没增长、spec 没变、看不到构建进程来判断子 agent 卡住，没收到完成通知之前不报 `blocked`、不结束本轮。
- `superh.py launch` 收尾和 `retry` 时，用 `docker ps` / `docker inspect` 找挂载点在这一路 worktree 里的运行中容器，每个输出一行 `ORPHAN_CONTAINER=<短 id> <名字>`，再加一行 `WARN=`。只提示，不停容器，也不挡 retry。没装 docker 或 docker 出错时不输出。
- `run` §2 和 §1：launch 或 retry 输出里有 `ORPHAN_CONTAINER=` 时，调度者转告用户，不自己停。
- 评论里提的「retry 按有没有 spec 分开提示」0.3.4 已经是这样：有 spec 只给 `WARN=` 照常续作，没有 spec 才拒绝并给出 `--reset`。
- 测试：B16 组加 2 项（launch 只列出挂载本 worktree 的容器、retry 也列出且不阻塞）。

---

## v0.3.4 — 2026-11-06 — worker 不再把子 agent 放到后台后退出（#16）

`/super-harness:run` 3 路并行时，一路 worker 在 B1 派 build 子 agent，调用里没有传 `run_in_background`。那个环境的 Agent 工具默认后台运行，worker 拿到 `Async agent launched` 后写了句「我在等它完成」就结束了本轮。worker 是 headless 的 `claude -p`，本轮结束进程就退出，build 子 agent 被一起结束。launch 记为 `failed`，worktree 里留着 build 做了一半的改动，没有 commit 也没有 spec，直接 retry 也会因为工作区不干净停下。同一批的另一路自己想到用 Monitor 等着，没出事，所以会不会出事全看模型这一次怎么做。手册原来写的是「同步等待，不要 `run_in_background`」，模型读成了「不传这个参数」，而不传恰好就是后台。

- `prompts/worker.md` 新增「子 agent 和命令都要同步等待」：说明进程退出会带走后台任务；每次 Agent 调用显式传 `run_in_background: false`；Bash 不用后台模式；工具结果仍说启动到了后台时，用 Monitor 或 Bash 等到完成通知，不准结束本轮。
- `pipeline.md`：§−1 (a) 写明每一次 Agent 调用都显式传 `run_in_background: false`。B1、B2.3、B3、⑥ 的代码块加上这一项，§0.A.0 和 ⑥.5 的文字描述也补上。`run` §3 合流冲突子 agent 同样处理。
- `superh.py launch` 解析 stream 时记下 worker 自己发起、被放到后台的 Agent 和 Bash 调用（嵌套子 agent 里的不算），写进 proc.json 的 `bg_launches`。worker 没回报就退出时，DETAIL 写明是后台任务被一起结束，并提示 worktree 里可能有半成品。
- `superh.py retry` 先看 lane worktree：不干净、没有 start tag（或 lane base）之后的 commit、也没有本 story 的 spec 时，拒绝重排，列出 `DIRTY=` 并给出 `retry <KEY> --reset`。加 `--reset` 会 `git reset --hard` 到起点并 `git clean -fd`（被 .gitignore 忽略的文件不动），输出 `DISCARDED=` 和 `RESET=`。有 commit 或有 spec 时只给一条 `WARN=`，照常重排，worker 按 harness-state 续作；这时传 `--reset` 会被拒绝。held 的 lane 不做这项检查。
- `run` §1：`crashed` 自动 retry 被这项检查拒绝时，调度者不自己加 `--reset`，留给用户。§7 的命令清单加一行 `retry <KEY> --reset`。
- 测试：`superh_test.sh` 加 B16 一组 5 项（后台退出的 DETAIL、retry 拒绝并给出 `--reset`、`--reset` 恢复到 start tag 并重新排队、嵌套子 agent 的后台调用不误报、干净 lane 上 `--reset` 不做事）。

已经在跑的项目需要先 `/super-harness:update`，worker prompt 和手册才会更新。issue 里提到的本地临时修复（直接改项目里的 `.claude/harness/prompts/worker.md`）会被 update 覆盖，内容已经包含在新版里。

---

## v0.3.3 — 2026-11-06 — epic 级延后项有了去处

build-sync 把 spec frontmatter `deferred:` 导入 deferred-work.md 时，target 一律写 `Epic N`，bucket 写 `other`。B0 的 C11 注入只认 `[target:Story X.Y]`，retro 也不会给这些条目改 target，所以 0.2.0 以来 bmad-build-auto review 延后的问题全部停在 `pending`，没有哪条 story 会被提示去处理，只能手工翻。

- `grep_pending_deferred_for_story.sh`：story 模式在原来的 `Story X.Y` 命中之后，加一段 `[epic-backlog]`，列同 epic 的 `[target:Epic N]` open 条目（最多 10 条）。产出它的 story 自己（`source` 以 `-of-X.Y` 结尾）不列，免得续跑时回灌。两段都为空时仍输出原来那一行 `No open deferred items targeting <key>`。
- 同一脚本新增 `--epic N` 模式：列 target 为 `Epic 1` 到 `Epic N` 的全部 open 条目，带 target 和 source，不截断。之前的 epic 留下没处理的条目，会在下一次 retro 时一起分诊。
- `bmad-build-auto-suffix.md` §3、`harness-prompt-suffix.py build`：说明注入段的两部分。`[epic-backlog]` 条目门槛更高，本 story 本来就要改到那块代码才纳入。
- `bmad-retrospective-suffix.md` 新增「deferred-work 分诊」一节；`pipeline.md` ⑥ 的 retro prompt 加第 5 条。retro 用 `--epic N` 列出条目，逐条改成 `resolved`、新 target（`Story X.Y` 或版本桶）、`skipped`/`superseded`，判断不了的改 `needs-review`，每条在 `历史` 留一行，retro 文档里写分诊小结。改动由 stage ⑥ 的提交一起带上（该 stage 本来就允许改 deferred-work.md）。
- schema 文档：`历史` 允许记录 target 变动（`target: Epic N → Story 5.2`）；§3.4 `build-auto-of-X.Y`、§6、§7 同步。
- `deferred_work_schema_lib.sh` 和 `lint_deferred_work.sh` 的 status 枚举写成了 `deferred`，漏了 schema §3.1 的 `skipped`：合法的 `skipped` 被 lint 报成 `e-bad-status`，不存在的 `deferred` 反而放行。改成和 schema 一致。pre-commit gate ② 不校验 status，提交不受影响。
- 测试：`grep_pending_deferred_for_story_test.sh` 加 5 组 fixture（同 epic 遗留段、只有遗留、遗留截断、`--epic` 模式、坏参数），`lint_deferred_work_test.sh` 加 7 个 status 全合规和 `deferred` 被拒两组。

已经在跑的项目：下一次 epic retro 会把 `Epic 1` 到当前 epic 积下的条目一起分诊。不想等的话，可以先跑 `bash .claude/harness/scripts/grep_pending_deferred_for_story.sh --epic <当前 epic>` 看有多少。部署到项目需要先 `/super-harness:update`。

---

## v0.3.2 — 2026-11-06 — halt 说明按原因给建议

以前每次 halt 都贴同一份 7 条选项（整条撤回、restore、看 git log、续跑命令、配额重启、report-issue），大多和这次停下的原因无关。intent gap 这种最常见的情况反而没说怎么继续：spec 是 `status: blocked`，bmad-build-auto 收到 blocked spec 会直接再停，`--continue` 走不通。

- `pipeline.md` §3：halt 说明改成四块，停在哪、原因（一句话）、现在的状态（commit 数和工作区用命令查）、1 到 3 条建议。去掉「任何场景都打印这段」。
- 新增 §3.1，按原因列出状态里要写的事实和对应建议，覆盖 bmad-build-auto 的 intent gap、验证失败、spec 不达标或修复循环不收敛、建 spec 前就停，以及中途退出、配额、`DIRTY_WORKTREE`、越界路径、`NO_CODE_CHANGE`、B3 脏改动、工作区不干净、连续发问、dispatch 超限、retro rejected、脚本内部错误。撤回、report-issue、配额重启只在对应原因下出现。
- 新增 §3.2：用户在对话里回答 intent gap 的问题后，主 agent 把问答写进 spec `<intent-contract>` 的 `### Clarifications`，`status` 改成 `draft`，commit，再按 §0.B 续跑。调度模式不适用。
- `run` §7：停滞时逐路读受阻 lane 的 `result.json`，按 §3.1 给建议；通用命令清单只列用得上的行。
- `run-inline`、`run`、`init`、`update`、`report-issue` 里引用「选项 4/5/6」「配额模板」的地方改成指向 §3.1。

---

## v0.3.1 — 2026-11-05 — 上线前的一轮修复；依赖写法和挂起状态（#14、#15）

用到真实项目之前做了一次全面检查，分接入、单路流水线、提交与 hook、并行调度四块，下面的问题都在临时仓库里复现过，修完都补了回归测试。另外处理了初始化项目时提的 issue #14、#15。

### 接入（init / update）

- init 第 5 步跑 `simulate_clone_test.sh`，这个脚本装 hook 时没进入自己建的临时仓库，在任何用户项目里都以退出码 7 失败，init 随即回滚。init 不再跑它（它只适用于本仓库的部署树），后面的小节顺延为 §5 到 §7。脚本本身的目录问题也修了。
- init §4.5 遇到任何 `WARN [harness_config]` 就回滚，而 `fullstack_review_steps: []`、`project_context: ''` 这类合法的空值也会产生 WARN。现在 `harness_config.py` 把单行 `[]`、`''`、`""` 当作「已设置、为空」，只有缺键才警告；新增 `harness_config.py check`，退出码非 0 才回滚。
- `path_classifiers`、`verification_commands` 留空时，原来会换成另一个项目写死的 `console-api` 规则和 `go vet` 命令。现在默认分别是空列表和一句中性提示。
- 定下 git 跟踪规则：部署进来的资产不进 git，`harness-project-config.yaml` 和 `parallel.yaml` 进 git。新增 `ensure_gitignore.sh`，init（§A.3.e）和 update 会往 `.gitignore` 补上缺的规则行，已有的不重复写。`superh.py doctor` 的提示和这套规则一致，配置还没提交时输出 `COMMIT=`。
- update 的备份改放 `.claude/harness/.backup/<时间戳>/`，不再在文件旁边留 `*.bak.*`。开 lane 时不复制这个目录。
- init 和 update 必须在仓库根目录执行，在子目录里直接停下。以前资产装在当前目录、hook 装在仓库根，两边对不上。
- `run_sprint_init_check_prereq.sh` 先读 `_bmad/bmm/config.yaml` 里的产物目录（支持 `{project-root}`、`{output_folder}`），再读 yaml 的 `artifacts_root`，最后才用默认值。
- 文档和提示里的 BMad 命令名按 6.12.4 的实际安装改正：`/bmad-prd`、`/bmad-architecture`、`/bmad-create-epics-and-stories`、`/bmad-sprint-planning`。

### 单路流水线（pipeline.md / run-inline）

- codex 审查返回 `No material findings.` 时，修复 agent 什么都不写，`harness-commit.py 4` 报「没有改动」，续跑又派一次修复 agent，再停一次。现在零 finding 时由主 agent 在 spec 里写一行 `- [none]` 处理记录，stage 4 照常提交，不触发 B3。`harness-state.py` 新增 `codex_findings`、`codex_no_findings` 等字段供验收使用。
- B2.2 改由主 agent 直接跑新脚本 `run_codex_review.sh`（Bash 超时 600000 ms），不再派子 agent。只有退出码 0、有 `Verdict:` 行、并且有 finding 或 `No material findings.` 才算成功，报告由脚本拼装。超过约 570 秒记为 `timeout`，写 skip marker，留给 `/super-harness:codex-catchup`。`harness-prompt-suffix.py 3` 保留但不再使用。
- 跳过 codex 时，未跟踪的 `<KEY>.codex-review.md` 会留在工作区，让 B4 停下。现在脚本失败时不写报告，B2.1 也明确允许删掉这一个未跟踪文件。
- 配额判定不再在子 agent 正文里搜 `quota`、`rate limit`、`unauthorized` 这类词，做限流、鉴权、密码重置的 story 不会再被误判。Claude 运行时额度耗尽要同时满足两条：结构化校验失败，且子 agent 返回的第一行是运行时额度报错。codex 的额度和登录问题看 `run_codex_review.sh` 输出的 `CODEX_STATUS:`。worker.md、init、update、codex-catchup、report-issue 都改成这套判定。
- `all` 模式从脏工作区续跑时，先把在跑的 story 跑完再进主循环；B0 先查 start tag 再查工作区是否干净。
- §0.C 跑完 retro 后直接退出，不再重复跑一遍。
- 新增 `sprint-status.py open-epics`。`all` 模式结束前检查每个 epic：有 story 卡在中间状态就按 single-epic 的措辞停下，不再打印「完成」；story 全部完成但 retro 没做的 epic 列在最终报告里。
- `run_retro_self_audit.sh` 原来写死了另一个项目的 26 项检查。现在检查项读项目侧的 `.claude/harness/retro-self-audit.tsv`（样例在 `templates/retro-self-audit.tsv.example`），没有这个文件就输出 `RETRO_SELF_AUDIT: no-config`，retro agent 不贴它。
- ⑥.5：`process_retro_residue.sh` 把渲染好的 prompt 写到临时文件，只输出 `PROMPT_FILE=` 等几行；子 agent 自己读 prompt、自己写 chore spec，只回一份 MANIFEST。主 agent 不再转抄 20 KB 以上的内容。
- 其他：`blocked-dirty` 按来源分开处理，B3 残留直接停下；`--continue` 遇到多条在跑的 story 一律询问；`--story` 指定的 story 已经 done 时报告后退出；codex-catchup 的停止条件写清楚；report-issue 和 pipeline.md 里几处过时引用改正。

### 提交与 hook

- pre-commit hook 里的 `命令 | grep -q` 在 pipefail 下，输出超过 64 KB 时会因 SIGPIPE 返回 141，检查被跳过。实测 3000 个文件的提交能绕过 gate ① 和 gate ②。现在先存进变量再用 here-string 交给 grep。
- gate ① 把「sprint-status 里还没有 `retro_action_items:` 块」当成有未兑现项，`retro_gate: block` 时第一次 retro 之前所有新 spec 都提交不了。现在块不存在直接放行；检查脚本的 250、251 和其他意外退出码各有单独的提示，block 模式下拒绝，warn 模式只警告。
- hook 里的产物路径不再写死 `_bmad-output/...`，改为通过 `read_harness_config.sh` 从 `artifacts_root` 推出。
- 凭据黑名单：`.env.example`、`.env.sample`、`.env.template`、`.env.dist` 放行；`secrets/` 目录下的源码、文档、样式文件放行，其他文件照样拦。新增拦截 `id_rsa`、`id_dsa`、`id_ecdsa`、`id_ed25519`、`*.pfx`、`*.p12`、`*.jks`、`*.keystore`、`*.tfstate`、`*.tfstate.backup`。`.npmrc`、`.pypirc` 常有只含仓库地址的正常版本，不按文件名拦。
- `git mv` 改名时只检查新路径，把 `_bmad/` 下的文件或别的 story 的 spec 改个名就能提交。现在 `git status` 带 `--no-renames`，新旧路径都检查。
- 子模块里有未跟踪文件时，`harness-commit.py` 会在部分文件已暂存之后停下。现在 `git status` 带 `--ignore-submodules=untracked`。
- `import_spec_deferred` 改为写临时文件再 `os.replace`。

### 并行调度（/super-harness:run）

- integrate 和 prepare 原来在前台执行，`verify_command` 或 `prepare_command` 跑得久就会被 Bash 工具的超时杀掉，lane 停在 `integrating` 或 `preparing`，下一轮 tick 再送回去，无限循环。现在 run.md 让它们在后台执行，命令末尾输出 `SUPERH_EXIT=`；lane 上记录进行中标记，被杀后下次执行先结束残留的进程组，被打断超过 2 次就记为 held（`hold_kind: interrupted` 或 `prepare`）。有 integrate 在跑时 tick 不再派别的 integrate、post-merge 或 retro。
- integrate 因 lane 自身原因失败（lane worktree 不干净、rebase 无法继续、分支或 worktree 不见了等）时以前直接退出，不记 held，tick 会一直把它送回 integrate。现在统一记为 held 并输出 `HOLD_KIND=`；sprint 分支在途中被移动这类可重试的失败输出 `RETRYABLE=yes`，连续 3 次才记为 held。build-verify 不通过的 lane 修好后也可以直接重跑 integrate。看板的接手提示按 `hold_kind` 给出。
- `parallel.yaml` 的引号值后面跟注释时，注释会被当成值的一部分，`verify_command: 'pnpm test'  # 全量` 会变成执行不了的命令，`worktree_root: ''  # 默认` 会让 worktree 建进主仓库。现在按引号正确解析，支持 `''` 转义和反斜杠转义。
- `prepare_command`、`verify_command` 超时以前只杀掉 `sh`，测试或安装进程还在跑。现在命令在独立进程组里运行，超时先 SIGTERM 整组，3 秒后 SIGKILL，stderr 也保留下来。
- 新增调度锁 `dispatcher.lock`：`start-run` 取锁，另一个仍然活着的会话持锁时，会改状态的子命令退出码 4、输出 `STATUS=locked`。持锁进程不在了就自动收回；`start-run --take-over` 接手，`end-run` 释放。进程还活着的 prepare 不会被当成中断现场清掉。
- `quota_hold` 时，之前 prepare 好的 lane 不再被 launch。
- worker 存活判断同时看 launch 进程和 claude 子进程，并核对进程启动时间，防止 pid 被复用后误判为在跑。launch 进程退出、claude 还在跑时不再判成 crashed（以前会自动 retry，在同一个 worktree 里起第二个 worker）；tick 把它列进 `orphaned`，调度者用新命令 `superh.py watch <KEY>` 等它结束。
- 分支或目录已存在但不是 superh 建的，lane 记为 held（`foreign`），abandon 不会删它们。

### 依赖写法和挂起状态（issue #14、#15）

- 依赖新增一个来源：sprint-status.yaml 顶层的 `story_dependencies`，写法和 `deps_overrides` 一样。优先级是 `deps_overrides` → `story_dependencies` → 多行块里的 `depends_on`。BMad 6.12.4 自己的 `sprint_plan.py` 读不了多行块，retrospective 的 `detect-epic` 会把块里已经 done 的 story 算成未完成，所以 6.12 的项目保持单行写法，依赖写在顶层；`sprint_plan.py generate` 刷新时会保留这个键。文档里「多行块是 BMad 默认格式」的说法已改正。
- 新增 `sprint-status.py flatten-deps [--check]`：把多行块改写成单行，`depends_on` 挪到 `story_dependencies`，已有条目不覆盖；块里有其他字段时不动文件，退出码 4。`run` 和 `run-inline` 启动时检查，工作区干净就自动改写，用新的 `harness-commit.py deps-migrate -` 提交；init 只提示。
- run-inline 的 `sprint-status.py next` / `next-in-epic` 按同一套依赖挑 story：按文件顺序取第一条依赖已满足的 backlog，没声明依赖的照旧。全部在等时退出码 1，stderr 打 `waiting=`，run-inline 据此 halt。
- 依赖里 `ext-` 开头的项是外部条件，永远不会自动满足，条件满足后由人删掉。tick 输出 `external`，board 单独列出，不再显示成「depends_on 无法解析」。
- `harness-project-config.yaml` 新增 `parked_statuses`。这些状态的 story 不派发，不算 epic 屏障里的未完成，不挡 retro；`epic-all-done` 退出码 0 并在 stderr 打 `parked=`，但一条 done 都没有的 epic 返回 1，不触发 retro。retro 时 `harness-commit.py` 输出 `EPIC_PARKED=`，verdict 门把它和 `EPIC_WONT_DO=` 分开对待，不 halt；有挂起 story 的 epic 在 stage 6 只把 retrospective 标 done，epic 保持 in-progress。`open-epics` 第三列多了 `parked`。只剩挂起 story 时 tick 给出 `finished`。issue 里建议放在 `parallel.yaml`，这里改放项目配置，因为单路模式的 retro 判定也要用。
- `parallel.yaml` 新增 `epic_barrier`（默认 true）。设成 false 时只按依赖调度，允许跨 epic 并行，retro 仍按 epic 跑，`retro_barrier` 不起作用。
- `parallel.yaml` 的 `worker_model` 补了注释：留空跟随 `~/.claude/settings.json` 的 model。
- 新增 `parked_deps_test.sh`（33 项）。另外用一个实际项目的 sprint-status（200 多条 story、24 条挂起、2 个外部条件、中文 key）核对过调度结果。

### harness-zh 0.2.2

在已经部署了 super-harness 的项目里，harness-zh 的 init、update 和 `deploy_assets.sh` 直接拒绝执行（退出码 3）。以前误敲 `/harness-zh:update` 会把 `superh.py`、`pipeline.md` 等文件当旧资产删掉。

### 升级注意

- 升级后跑一次 `/super-harness:update`，它会补 `.gitignore` 规则。之后把 `.gitignore` 和两份配置提交。≤ 0.3.0 留在文件旁边的 `*.bak.*` 可以删掉。
- 0.2.x 项目里如果还有测试阶段中断时留下的未跟踪文件（`<产物目录>/test_artifacts/` 下），stage 4 会报 `UNEXPECTED_ARTIFACT`，build-verify 会报 `DIRTY_WORKTREE`，删掉或 ignore 掉即可。
- 并行模式的进程启动时间在 macOS 上用 `ps -o lstart=` 读取，这条路径还没在 macOS 上实测。

### 测试

新增 `pre_commit_gate_test.sh`、`harness_commit_rename_submodule_test.sh`、`run_codex_review_test.sh`、`gitignore_policy_test.sh`；`superh_test.sh` 从 89 项增加到 147 项，`harness_commit_blacklist_test.sh`、`harness_config_test.sh`、`build_pipeline_test.sh`、`deploy_assets_purge_test.sh` 等补了对应用例。

---

## v0.3.0 — 2026-11-03 — 去掉 ⑤.5 测试阶段和 /super-harness:run-test；并行合流加验证门

### 为什么删

⑤.5 在实际项目里几乎没起过作用。unified_agent_gateway 配的是 `e2e_framework: 'none'`，48 条 story 跑下来没有一条测试 commit，每条 story 都起一个子 agent，进去走 clean skip 就退出。配了 Playwright 的项目也拦不住什么：T4 红了只往 deferred-work 写一条 `FU-Test-*-failing`，阶段 ⑥ 照常走；环境不全时走 sandbox skip，同样只记 FU。ATDD 红相脚本放在 story 已经 done 之后才写，顺序也是反的。

单元测试和集成测试其实一直在 B1 里跑：bmad-build-auto 的 spec 有 `## Verification` 段并实跑，step-03 的 Matrix Test Audit 要求 I/O 矩阵每一行都有跑通的测试，step-04 有 verification-gap 审查层。e2e 和验收测试交给下游测试团队。

### 删掉的东西

- `commands/run-test.md`、`test-stage-triggers.yaml`、`scripts/eval_test_stage_triggers.sh`、`scripts/check_test_harness_env.sh`、`scripts/bootstrap_test_harness.sh`，以及它们的测试和 `harness_commit_isolation_test.sh`。
- `harness-commit.py` 的 `5-5`、`T1`、`T3`、`T4` 四个 stage，以及 F1（test_artifacts 文件名白名单）和 F2（测试 stage 的工作区检查）。`test_artifacts/` 下的文件现在和其它嵌套路径一样按预期外 artifact 处理。
- `harness_config.py` 的 `get_frontend_dir()`、`get_e2e_test_subdir()`，已经没有调用方。
- `superh.py postmerge` 不再给出 `NEXT=test`，`superh.py mark --step tested` 删除。
- `harness-project-config.yaml` 的 `e2e_framework`、`extra.e2e_test_subdir` 退役。已有项目里留着不影响，没有代码再读它们。
- deferred-work 不再产生 `FU-Test-*`。schema 里的 `test-harness` bucket 保留，用来识别老账本里的历史条目。

升级的项目跑一次 `/super-harness:update` 即可：上面这些文件在旧 manifest 里、不在新的部署集里，manifest 对账会把它们备份后删除。

### 新增：合流验证门（仅 /super-harness:run）

并行模式下，两条 lane 各自是绿的，合到一起可能就红了。原来干净的 rebase 只重跑 `build-verify`，它只做提交审计，不跑测试；只有出现冲突时，merge-fix 子 agent 才会跑验证命令。

- `parallel.yaml` 新增 `verify_command`（`sh -c`，在 lane worktree 里执行，环境变量同 `prepare_command`）和 `verify_timeout_sec`（默认 1800）。
- `superh.py integrate` 在 rebase 完成、`build-verify` 通过之后、ff 合并之前跑它。这时 lane 的代码和合流后的 sprint 分支完全一样。没被 rebase 的 lane 跳过，代码没变，B1 已经验过。没配置也跳过。输出 `VERIFY=passed|failed|skipped-unset|skipped-not-rebased`。
- 失败时这一路记为 held（`hold_kind: verify`），sprint 分支不动，输出带 `VERIFY_OUTPUT<<` 段。看板的接手提示改成「在 lane worktree 里修好并 commit，再跑 integrate」。`integrate` 接受这种 held 的 lane，重跑会再验一次。
- inline 模式不加这一步：一次只跑一条 story，B1 就在同一棵树上验过。

### 测试

- `superh_test.sh` 新增 V1 到 V6：没 rebase 跳过、验证失败挂起且 sprint 分支不动、接手提示、修好后重跑合入。M3、M8 改为打完 done tag 直接 `finish`。
- `build_pipeline_test.sh` C2 改为 test_artifacts 一律 `UNEXPECTED_ARTIFACT`；新增 C2b，确认 `5-5`、`T1`、`T3`、`T4` 被 argparse 拒绝。
- `deploy_assets_purge_test.sh` 新增 T7b：旧项目里的 `test-stage-triggers.yaml` 和测试阶段脚本在升级时被清掉。
- `orchestration_observations_test.sh` 去掉 T2 组（stage 5.5 commit message）。它不再读源码树的 `commands/`，CI 部署版测试里对它的排除一并去掉。

---

## v0.2.2 — 2026-11-03 — macOS bash 3.2 下 pre-commit gate ① 不再误拦

### hook 在 warn 模式下也拒 commit

`git-hooks/pre-commit` 打 WARN 的那行写的是 `retro_gate=$RETRO_GATE_MODE，不阻`。macOS 自带的 bash 3.2 在 UTF-8 locale 下会把全角逗号的字节也读进变量名，hook 开着 `set -u`，于是报 unbound variable，退出码 1。结果是：只要 sprint-status 里还有待兑现的 dev 类 retro 项，新建 story spec 的 commit 在 macOS 上一律被拒，`retro_gate` 设成 warn 或者不设都没用。Linux 的 bash 5 不受影响。

- 改成 `${RETRO_GATE_MODE}`。`extract_d_decisions.sh` 第 54 行有同样的写法（`$sharded_path（`），一并改掉。
- `release_check.sh` 新增 Gate 6：`scripts/` 和 `git-hooks/` 下的 shell 文件里，`$VAR` 后面直接跟非 ASCII 字符就报错，退出码 7。整行注释不查。ubuntu CI 看不出这类问题，macOS CI 也只覆盖有测试走到的路径，所以单独做静态检查。

### build_pipeline_test.sh 在 macOS 上的另外两项失败

H1、N4 用了 `sed -i 's/…/' 文件`。BSD sed 把 `-i` 的下一个参数当备份后缀，文件没有被改，`followup_review_recommended` 一直是 false。改为写临时文件再 `mv`。这两项只是测试写法的问题，不影响插件行为。

---

## v0.2.1 — 2026-11-03 — git hook 不再覆盖项目自己的 pre-commit；e2e 按探测出的包管理器执行

两个问题都是 harness-zh 时期就有的，0.2.0 合并后的 Codex 对抗式 review 指出。

### git hook 覆盖项目原有检查

`install_git_hooks.sh` 遇到内容不同的同名 hook 时，以前一律备份后覆盖。git 不会执行 `.bak` 文件，项目原有的密钥扫描、格式检查因此静默失效。用 husky 的项目会设 `core.hooksPath`，安装脚本本来就会拒装，不受影响；直接写 `.git/hooks/pre-commit` 的工具（例如 Python 的 pre-commit 框架）会中招。

- 现在先看目标 hook 头 5 行有没有 `Harness pre-commit hook` 标记（harness 历代版本的 hook 都有）。有标记说明是旧版 harness hook，照旧备份后升级。
- 没有标记就保留原 hook，stderr 打 `REFUSED:`，给出两种处理办法：在原 hook 里加一行串接 harness 的检查（失败即拒绝 commit），或者确认不要原 hook 后用 `HARNESS_HOOK_FORCE=1` 覆盖（仍先备份）。
- 这种情况退出码是 3，和 `core.hooksPath` 拒装同一语义。init 和 update 原本就把 3 当作 WARN，不 halt；两边文档补上了这种情况。
- 新增 `install_git_hooks_test.sh`（7 项）：首次安装、重复运行、旧版 harness hook 升级、项目 hook 保留、强制覆盖、`core.hooksPath` 拒装，以及 REFUSED 里给出的串接写法确实能在 harness 检查失败时拦下 commit。

### e2e 写死 pnpm

`check_test_harness_env.sh` 从 harness-zh v0.1.20 起按 lockfile 识别 pnpm / yarn / npm / bun，并用对应工具检查 Playwright；`run-test.md` 的 T4 却一直执行 `pnpm e2e`。npm / yarn / bun 项目只要装了 Playwright，探测就会通过，进 T4 后撞上 `pnpm: command not found`，按 run-test §3 第 3 条整条 halt。

- run-test §0 从探测结果读 `package_manager`，存为 `PKG_MGR`。
- T4 按 `PKG_MGR` 拼命令：`npm run e2e -- --grep <KEY>`（npm 要 `--` 才会把参数转给脚本）、`yarn e2e --grep <KEY>`、`bun run e2e --grep <KEY>`、`pnpm e2e --grep <KEY>`。退出码仍从 `${PIPESTATUS[0]}` 取。
- 本机用真实 npm 验证了参数透传和退出码；pnpm / yarn / bun 只验证了命令拼接（本机没装）。

---

## v0.2.0 — 2026-11-02 — 并入 harness-zh，新增单路模式 run-inline

### 改动

super-harness 不再依赖项目里另装的 harness-zh。harness-zh 0.2.1 的流水线、脚本、git hook、约定文档和辅助命令都搬了进来，单条 story 的执行方式没有变。

- 命令统一放在 `/super-harness:` 下：`init`、`update`、`run`（多路并行）、`run-inline`（新）、`board`、`run-test`、`codex-catchup`、`report-issue`、`upgrade-deferred-work`。
- `/super-harness:run-inline`：单路，在当前会话里一条一条跑，每一步都看得见，适合调试和优化流水线。参数和 harness-zh 的 `/harness-zh:run` 相同（`--story` / `--epic` / `--continue` / `--dry-run`）。
- harness-zh 的 `commands/run.md` 拆成两份。单条 story 的步骤（行为契约、续作切入表、路径预期产出表、B0 到 B4、⑤.5、⑥、⑥.5、verdict 门、halt 规则）放进 `pipeline.md`，部署到 `.claude/harness/pipeline.md`，章节编号沿用旧版。启动和主循环留在 `commands/run-inline.md`。
- `pipeline.md` 里标明了 inline、lane、调度三种模式各自负责哪几步、做法有什么不同。worker prompt 不再写「只执行 run.md 第几节到第几节」的覆盖规则，改成按 lane 模式执行，以后调整章节不会让 worker 失效。
- 并行调度的 `/super-harness:run` 启动时也检查 retro_action_items 是否还是 harness-zh ≤ 0.1.39 的旧写法，和 run-inline 一致。之前只有单路会检查。
- `run-inline` 启动时，如果并行调度还有没收口的 lane，会提醒一行。

### 部署位置

- 全部资产放在 `.claude/harness/` 下：`superh.py` 进 `scripts/`，worker 和合流冲突的 prompt 进 `prompts/`。0.1.0 用的 `.claude/super-harness/` 不再使用。
- 并行配置从 `.claude/super-harness/config.yaml` 改为 `.claude/harness/parallel.yaml`。`deploy_assets.sh` 只在它不存在时投放，并且不把它写进 manifest，之后的部署既不会覆盖它，也不会 purge 它。项目里有 0.1.0 的旧配置时原样搬过来，不用模板，`deps_overrides`、`no_deps_policy` 这些设置不会丢。只有旧配置、还没迁移时，`superh.py` 拒绝运行，不回退到默认值（默认值会让本该串行的 story 被并行跑）。`superh.py doctor` 会提示旧目录 `.claude/super-harness/` 可以删除。
- 不再把命令文件复制到项目的 `.claude/commands/`。harness-zh 以前复制过去的副本记在旧 manifest 里，`init` 和 `update` 都带 `DEPLOY_PURGE=1`，会先备份再删除。用户自己写的命令从没进过 manifest，不受影响。
- `copy_paths` 默认值去掉了 `.claude/commands`。
- `harness-project-config.yaml`、`harness/<KEY>/*` tag、`.git/super-harness/` 下的运行状态都保持原样。

### 从 harness-zh 迁移

1. `/plugin install super-harness@my-cc-plugin`
2. 在项目根目录跑 `/super-harness:init`。已有的 `harness-project-config.yaml` 会保留，旧的命令副本会被清掉。
3. `/plugin uninstall harness-zh`。两个 plugin 都往 `.claude/harness/` 写资产，留着旧的，下次误跑 `/harness-zh:update` 会把资产刷回旧版。

做到一半的 story 用 `/super-harness:run-inline --continue` 接着跑。

### 测试

- `run_all_tests.sh` 现在也跑 `superh_test.sh`（85 项。新增 S5b：`parallel.yaml` 不进 manifest；S7 到 S10：从 0.1.0 布局升级时配置原样迁移、只有旧配置时拒绝运行、doctor 提示旧目录），全部改为从 super-harness 自己的源码树取脚本。
- `deploy_assets_purge_test.sh` 新增 T7：模拟 harness-zh 项目迁移，命令副本被备份后删除，用户命令保留，`parallel.yaml` 正常投放。
- `release_check.sh` 改为校验 super-harness 的版本号；Gate 3 同时检查 `pipeline.md`、`run-inline.md` 和 `run.md`。

---

## v0.1.0 — 2026-11-02 — 多路并行调度层（依赖 harness-zh）

首个版本。

- `/super-harness:init`：检查前置条件，投递 `superh.py` 和 prompt 到 `.claude/super-harness/`，分析 depends_on 覆盖情况。
- `/super-harness:run`：调度循环。按 depends_on、`deps_overrides` 和 epic 屏障挑出就绪的 story；每条开一个 worktree，用后台 `claude -p` 跑 harness-zh 的 B0-B3；按完成顺序 rebase + ff 合回 sprint 分支，再串行执行 build-sync、run-test 和 epic retro。
- `/super-harness:board`：看板，先列需要人处理的 lane。
- 合流自动消解 `sprint-status.yaml`、`epic-N-context.md`（取 sprint 分支版本）和 `deferred-work.md`（union）的冲突；用 `rebase --update-refs` 搬迁 `harness/<KEY>/*` tag；ff 之前在 lane 里重跑 build-verify。
- 代码冲突交给合流冲突子 agent（`prompts/merge-fix.md`），每路最多派一次；人工解决冲突并 `git add` 后，tick 会把这一路送回合流。
- 合流可中断重跑：起点 `onto` 在动 tag 和 ff 之前落盘，start tag 只在真的 rebase 过时移动，已经 ff 但没记下的 lane 只补记状态。
- prepare 和 launch 可中断：prepare 中途中断的 lane 由 tick 送回 prepare，先安全回滚再重做；launch 在启动 worker 前中断的 lane 可以直接重新 launch。
- 收口可中断：新增只读的 `superh.py postmerge <KEY>`，按 done tag、harness-state、测试产物和 `--step tested` 检查点给出下一步（sync / tag / test / finish），已完成的步骤不会重做，已有的 marker 不会重写。收口在 sync 步骤里被打断时，`start-run` 识别出脏文件都属于该 lane 的收口产物，报 `MAIN_CLEAN=resumable` 放行续作，其他脏文件仍然 halt。
- 不修改共享的 `.git/info/exclude`。补进 lane 的路径没被 `.gitignore` 忽略时，prepare 失败并给出要加的行；新增只读的 `superh.py doctor`，init 用它预检。
- `superh_test.sh`：80 项断言，用假 claude 跑通全链路，已接入 CI。

---

# harness-zh 历史（0.1.0 – 0.2.1）

以下内容原样保留自 harness-zh 的 changelog。其中的命令名（`/harness-zh:*`）、文件路径（`commands/run.md`）都是当时的写法。

每次对 harness-zh plugin 的改动在这里追加一条记录。**新条目放最上面**。每条包含：

- 版本号 + 日期 + commit hash 段
- 改动范围（plugin 文件 / 段）
- 改动动机
- 后续注意事项 / 待办

> **历史接续说明**：harness 在 plugin 化之前作为 `.claude/harness/` 资产维护在 Aegis AI Audit 项目内（commits before plugin extraction）；plugin 提取前的 runtime 演化历史完整保留在该项目的 git history。本 changelog 仅记录 plugin 化之后的改动。

---

## v0.2.1 — 2026-10-31 — `cancelled` 算 story 终态 (closes #13)

### 触发

issue #13：一个 epic 的 16 条 backlog 跑完后，`epic-all-done 98` 退出码 1，因为 98-2 / 98-3 / 98-5 在规划阶段作废，状态写的是 `cancelled`，而终态只认 `done` 和 `wont-do`。§2 主循环把它当成"有 story 停在中途"，halt 并建议 `--continue`。这三条从没开始过，`--continue` 找不到东西，retro 也进不去。同一份 sprint-status 里还有一条 `cancelled`，跑到那个 epic 时会再卡一次。

### 改动范围

- `harness_spec.py`：新增 `ACTIVE_STORY_STATUSES`（backlog / ready-for-dev / in-progress / review）、`DROPPED_STORY_STATUSES`（wont-do / cancelled / canceled）、`TERMINAL_STORY_STATUSES`（done + 放弃态）。三个脚本共用这一份清单，之前 `sprint-status.py` 和 `harness-state.py` 各写了一份。
- `sprint-status.py epic-all-done`：`cancelled` 计入终态。未全终态时 stderr 在原有清单后多打两行，`active=` 是 BMad 标准的进行中状态，`unrecognized=` 是两类都不属于的状态；只剩 `unrecognized=` 时再打一行 `hint:`，说明 `--continue` 续不了，给出改法。
- `harness-state.py --in-flight`：已提交状态为 `cancelled` 的 story 也排除。
- `harness-commit.py` stage 6 / 6-done：`EPIC_WONT_DO=` 同时列出 `wont-do` 和 `cancelled` 的 key。上游 retro 对两者一样强制 `rejected`，verdict 门据此不 halt。行名保持不变，run.md 里的判断不用改。
- `commands/run.md`：§2 新增"epic 未全终态 halt"一段，按 `active=` / `unrecognized=` 分别给建议，只有前者才建议 `--continue`；`--epic` 参数表、阶段 ⑥、verdict 门同步写上 `cancelled`。
- 测试：`build_pipeline_test.sh` 新增 N7（cancelled 终态、in-flight 排除、EPIC_WONT_DO 列出）和 N8（active / unrecognized 分行与 hint）；`sprint_status_format_test.sh` 夹具补拷 `harness_spec.py`。

### 后续注意

- 项目侧跑 `/harness-zh:update` 拿到新脚本后，直接重跑 `/harness-zh:run --epic <N>`，不用再手工把 `cancelled` 改成 `wont-do`。
- retro verdict 仍会是 `rejected`（上游行为），回报里会注明可能只是这些 key 触发。
- 终态清单没有做成配置项。遇到别的作废写法（如 `superseded`），halt 文案会提示改成 `cancelled` 或 `wont-do`。

## v0.2.0 — 2026-10-27 — 适配 BMad 6.11+：每条 story 改由 bmad-build-auto 跑完，harness 改做事后审计与收口

### 触发

unified_agent_gateway 升到 BMad 6.12.4（manifest `installShims: false`）后排查：

- `bmad-create-story` / `bmad-dev-story` 在 6.11 并入 `bmad-build` / `bmad-build-auto`，6.12 默认不装旧 ID。0.1.39 的 stage ①② 直接调这两个 skill，第一条 story 就会失败。gateway 里 harness 流水线最后一次跑是 2026-08-07（epic 75），之后改用手工 `bmad-build` + bmad-loop。
- 6.12 的 skill 启动走 `uv run _bmad/scripts/render_skill.py`，机器上没装 uv。`bmad-build(-auto)` 缺 uv 直接 HALT。
- `bmad-build-auto` 自带四层 review（blind-hunter / edge-case / verification-gap / intent-alignment），项目还能在 `_bmad/custom/bmad-build-auto.toml` 挂 codex 层（gateway 已挂），并且自己 commit、要求干净工作区。旧 stage ③④⑤ 与之重复，旧"子 agent 不许 commit"规则与之冲突。
- retro 重写为证据驱动 5 Phase，有 `-H <epic>` 无人值守接口和 frontmatter `verdict`，action items 写进 sprint-status 顶层 `action_items:`，与 harness `retro_action_items` 成了两本账。
- deferred 有三种写法并存：schema v1 FU、bmad-build 的 `source_spec/summary/evidence`、bmad-build-auto 写在 spec frontmatter 的 `deferred:`。最后一种 harness 完全看不见。
- 顺带发现：pre-commit gate ① 与 run.md §0.A.0 写死 `[4-6]-*.md`（模板项目遗留，epic ≥ 7 的项目从未触发）；文档多处引用的 `_bmad/customize/` 不是 BMad 的覆盖目录（应为 `_bmad/custom/`），相关 toml 从未存在；`release_check.sh` 在 README 拆分后一直 FAIL。

### 改动范围

**① 流水线（`commands/run.md` 重写）**

每条 story：B0 start tag + C11 注入 → B1 subagent 内跑 `bmad-build-auto`（嵌套子 agent，Claude Code 默认 3 层）→ `harness-commit.py build-verify` 审计 → `built` tag → B2 外部 codex review + fix（仅 codex 没挂进 build 时）→ B3 follow-up review（B2 有修复或 spec `followup_review_recommended: true` 时，最多一轮）→ B4 `build-sync` → `done` tag → ⑤.5 测试 → ⑥ retro → ⑥.5 residue。

- spec 由 bmad-build-auto 写成 `spec-<slug>.md`，状态在 frontmatter。prompt 要求 slug 等于 key，但它会把中文 key 转写成英文 slug（gateway 里 `124-1-测试环境基线…` → `spec-124-1-test-env-baseline-….md`），所以 harness 按 `spec-<epic>-<seq>-*` 编号前缀识别（与 bmad-build 自己的 story-key 解析同规则，`1-1` 不会撞 `1-10`）。
- `--continue` 改用 harness 自己的 tag 判断（`harness-state.py --in-flight`），不再用 sprint-status 的 `review`（6.11+ 里它也表示"交互式 build 完成待合并"）。
- §0.A 工作区必须干净（bmad-build-auto 的要求）；§0.A.0 retro dev 项前置 gate 对任意 epic 生效，`_NO_SPEC_` 残留时不 dispatch（避免 build 跑完才被 hook 拦）。
- 阶段 ⑥ 用 `bmad-retrospective -H <EPIC>`；stage 6 / 6-done 输出 `RETRO_VERDICT=` 与 `EPIC_WONT_DO=`。`rejected` 且没有 wont-do story 时 all 模式 halt；有 wont-do 时只醒目提示（上游把 wont-do 算未完成，会强制 rejected）。
- codex-skipped marker 推迟到 B4 才写，B3 的 bmad-build-auto 不会碰到脏工作区；每条 story 的 B0 都检查工作区干净；Build intent 说明当前分支承载整轮 sprint，避免 build-auto 的分支检查误判。
- 旧流水线启动、未完成的 story 走 §1.L：stage ③④⑤ 可续（codex / freelance fix / bmad-code-review 都还在），卡在 ②之前的只能重置后走新流水线。

**② `harness-commit.py`**

- 新 `build-verify` 模式：不 stage、不 commit，审计 `harness/<KEY>/start..HEAD`（凭据黑名单 / `_bmad-output` 越界，尊重 `planning_artifacts:` / 跨 story 隔离，尊重 `cross_story_artifacts:`）+ 工作区干净 + spec status done + `## Auto Run Result` 存在；输出 `SPEC_FILE` / `BASELINE_REVISION` / `FOLLOWUP_RECOMMENDED` / `DEFERRED_COUNT` / `CODEX_LAYER_SKIPPED`。
- 新 `build-sync` stage：`<KEY> → done`、epic `backlog → in-progress`，把 spec `deferred:` 导入为 schema v1 FU（`FU-<X.Y>.B<n>`，`[source:build-auto-of-X.Y]`，按位置编号，重跑幂等）。无变更时 STATUS=skip 仍给 `SUGGEST_TAG`。先 sync 再判空（干净工作区是常态）。
- 跨 story 隔离与预期产出认本 story 的 spec（编号前缀匹配，`-n` 后缀取最大）和 `epic-<N>-context.md`；story status 优先读 spec frontmatter。build-verify 还会把 bmad-build-auto 建 spec 之前 HALT 留下的 `bmad-build-auto-result-*.md` 报成 `BUILD_AUTO_RESULT=`，spec done 却只改了 artifacts 的报 `NO_CODE_CHANGE=`。
- stage 6 STATUS=ok 输出 `RETRO_VERDICT=`。

**③ 新文件**

- `scripts/harness_spec.py`：spec 解析、frontmatter 读取（PyYAML 可选，内置 fallback 与 PyYAML 在 gateway 40 个真实 spec 上结果一致）、codex review layer 探测、deferred 导入。
- `scripts/check_bmad_runtime.sh`：uv / bmad-build-auto / render_skill.py / `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH` 探测；run 硬检查、init advisory。
- `scripts/build_pipeline_test.sh`：build-verify / build-sync / 状态机 / action-status / runtime probe / gate ① 正则等 fixture。初稿经一轮独立 review（10 条 finding）后修订。

**④ 状态与账本**

- `harness-state.py`：build / legacy 双流水线 next_action_code（build / build-verify / codex / codex-fix / followup / followup-verify / sync / blocked / legacy-stage*），新增 `--story-md`、`--in-flight`（排除 sprint-status 已 done / wont-do 的）；B3 前打 `followup-start` tag，续作不会重复跑 follow-up；codex-in-build 探测用 git toplevel。
- `sprint-status.py`：新增 `action-status <id> [<status>]` 读写原生 `action_items`、`epic-stories <N>`；`epic-all-done` 把 `wont-do` 视为终态。retro-fulfill 翻原生条目优先用上游 `sprint_status.py update --set-action-status`。
- story 编号允许字母后缀（`124-4b-…`）：short id、gate ①、deferred grep、schema target 正则一并放宽。
- retro 两本账按 id `epic-<N>-retro-<CODE>` 对齐（retro suffix §7），retro-fulfill 两边一起翻。

**⑤ prompt 契约**

- `bmad-create-story-suffix.md` → `bmad-build-auto-suffix.md`（规划契约：slug、`context:` 挂实现清单、白名单声明、C7 继承段、注入项处理）。spec 长度 lint 与 D-decisions extract 退役。
- `bmad-dev-story-suffix.md` → `bmad-build-implement-suffix.md`（实现子 agent 清单，经 spec `context:` 送达，再拉取 `harness-prompt-suffix.py implement`）。
- `harness-prompt-suffix.py` 新增 `build` / `implement` / `chore` 三个 stage；stage 4 与 chore 不再提 dev-result.json。
- `bmad-retrospective-suffix.md`：按 6.12 的 Phase 名改写挂点，新增 §7 原生账对齐。

**⑥ 其它**

- pre-commit gate ①：触发改为任意 epic 的新 story spec（`(spec-)?<N>-<M>-*.md`，带第二个 `.` 的 sidecar 不触发）。
- `check_inheritance_block.sh` 认 `spec-` 前缀；`grep_prev_retro_action_items.sh` 改由 B1 实际调用。
- init / update / codex-catchup / run-test / architecture / README / deferred-work schema（新增 `build-of` / `build-auto-of` source）同步；BMad 命令名更新为 `bmad-prd` / `bmad-architecture`。
- `release_check.sh`：顶部表读根 README，Versioning 表读插件 README。

**⑦ codex 对抗式 review 修订（3 条）**

- **retro_action_items 改为合法 YAML**（high）：≤ 0.1.39 的 seeder 写 `A1: pending` + 过缩进的 `category:` / `chore_spec:`，不是合法 YAML。以前只有 harness 自己的 awk 解析它，0.2.0 开始调 BMad 6.12 原生 `sprint_status.py`（整文件 YAML 解析）后会直接失败。改为嵌套写法（`A1:` + `status: pending`），新增 `harness_spec.migrate_retro_items_text`、`sprint-status.py migrate-retro-items [--check]`、`harness-commit.py retro-migrate` stage；seeder / chore_spec 填充先迁移再写，chore_spec 插在条目最后一个子键之后；4 个 bash 读取器和 `_lookup_chore_spec_from_yaml` 两种写法都认。顺带发现旧 checker 完全看不见嵌套写法的条目（gateway epic-54 起的 48 条 harness 项和 20 条 dev 项从未进过 gate）。
- **retro_gate 开关**：读取器修好后 gateway 冒出 20 条未兑现 dev 项，加上 gate ① 扩到任意 epic，升级当天所有新 story spec 的 commit 都会被拒。新增 `harness-project-config.yaml` 顶层 `retro_gate: warn | block`，默认 `warn`（只提示）；`block` 才拦 commit、§0.A.0 才先跑兑现循环。
- **build-verify 检查嵌套 artifact**（medium）：区间里 `test_artifacts/` 下别的 story 的文件报 `CROSS_STORY=`，artifacts 目录下其它嵌套路径报 `UNEXPECTED_ARTIFACT=`，与 staging 流水线同规则。
- **build-sync 中断后仍可续作**（medium）：deferred 导入挪到 sprint-status 翻 done 之前；`--in-flight` 只在已提交的 sprint-status 为 done / wont-do **且**没有 harness 收口 commit 时才排除，未提交的 done 和已提交未打 tag 的 sync 都还能被 `--continue` 找到。
- 新增回归 C1-C4；orchestration_observations_test 的 seeder 断言改为嵌套写法。迁移结果用 PyYAML 校验（本机无 ruamel.yaml，未用 BMad 原生解析器实测）。

### 后续注意

- 升级后在项目里跑 `/harness-zh:update`，manifest purge 会删掉两个改名前的 suffix 文件。
- 第一次 `/harness-zh:run` 会在 §0.A 1.5 检测旧写法并迁移 retro_action_items（单独一个 `chore(sprint-status)` commit）。想手动先做：`python3 .claude/harness/scripts/sprint-status.py migrate-retro-items`。
- 想恢复 retro 行动项硬拦截：在 `harness-project-config.yaml` 加 `retro_gate: 'block'`（模板新字段，update 不会自动补）。
- 跑之前先装 uv，再跑 `bash .claude/harness/scripts/check_bmad_runtime.sh` 确认 `STATUS=ok`。
- 新流水线尚未在真实项目上整轮跑过；第一轮建议 `/harness-zh:run --story`，观察 B1 的 spec 命名与 build-verify 结果。
- BMad 原生 `deferred-work.md` 写法（bmad-build 交互版 / bmad-code-review）仍不进 C11 注入，只有 FU 格式的条目会被注入。

---

## v0.1.39 — 2026-06-12 — epic-6 实跑反馈四连修：planning_artifacts 白名单 + process-marker 自动剔除 + 子 agent task 工具禁令 + retro 瞬态重试 (closes #8, closes #9)

### 触发

issue #9（epic-6 全量 run 反馈，4 findings：1 high / 1 medium / 1 low / 1 info）+ issue #8
（feature：过程文件类额外产出自动剔除而非 halt——与 #9 finding 3 同源）。epic-6 run 全程
唯一一次需要 solo-dev 人工介入的 halt 是 #9 finding 1：retro chore spec（E11 forward-only
remediation）**显式要求**回写 `_bmad-output/planning-artifacts/epics.md`，但 retro-fulfill
commit 被 issue #5 的 OUT_OF_SCOPE_BMAD 守卫拦下，被迫手工 out-of-band `git add` + 独立
docs commit 再重跑——脚本自己的 GUIDANCE 教的正是 harness 本应消灭的人工步骤。

### 改动范围

**① `planning_artifacts:` frontmatter 白名单（#9 finding 1, high）— `scripts/harness-commit.py`**

- 新增 `read_planning_artifacts_allowlist(key, epic, stage)` + `_resolve_spec_md_path()`：
  spec md frontmatter 可声明 `planning_artifacts:` YAML list（完整 repo-relative 路径，与
  `cross_story_artifacts:` 的 bare-basename 约定不同——回写哪棵树必须无歧义）。约束：仅
  `<bmad-output-parent>/planning-artifacts/` 子树（前缀从 artifacts_root 推导，跟随自定义
  配置）、仅 `.md`、禁 `..` / 绝对路径；非法条目静默丢弃（best-effort，与 cross_story 同
  姿态）。brainstorming/ / research/ 等兄弟子树不在豁免范围。
- spec 解析：story stages 用 `<ARTIFACTS_DIR><key>.md`；retro-fulfill 的 key 是 retro item
  code（如 E11），**优先**读 sprint-status.yaml `retro_action_items` 块该 code 的
  `chore_spec:` 字段（stage 6-5 已写入；§0.A.0 只兑现有该字段的项——对 code 前缀互撞免疫，
  值经 `chore-retro-c<epic>-<code>-<slug>.md` 全匹配校验防陈旧/异 code 值），缺失时才
  code-first glob 兜底（slug 首字符 `[a-z0-9]` 只能挡大写续接；小写 kebab code 互为前缀时
  glob 多命中 → WARN + 忽略 frontmatter，fail-closed）。
- step 2.5 守卫：声明路径绕过 OUT_OF_SCOPE_BMAD halt，流入 project bucket 随 commit stage，
  STATUS=ok 时输出 `PLANNING_ARTIFACT=<path>` 信息行；未声明路径照旧 halt，GUIDANCE 行
  现在指向 `planning_artifacts:` 机制。白名单**仅在允许 project code 的 stage**
  （2/4/5/retro-fulfill）生效——project_code=False stage 上 gated off，保持清晰的
  OUT_OF_SCOPE_BMAD 诊断（而非放行后落入晦涩的 FORBIDDEN halt），GUIDANCE 注明本 stage
  不适用。
- 配套文档：run.md §−1.d 新增"Spec-driven planning-artifacts 回写"段 + §0.A.0 兑现 prompt
  补 scope 说明；bmad-create-story-suffix.md 新增 §"planning-artifacts 回写声明约束"；
  process_retro_residue_prompt.md frontmatter 模板 + 自检清单补该字段（残余处理器生成的
  chore spec 在 Tasks 要求回写时自动声明——E11 这类 spec 从源头就带白名单）。

**② process-marker 自动剔除（#8 + #9 finding 3, low）— `scripts/harness-commit.py` + `scripts/harness-prompt-suffix.py`**

- 新增 `PROCESS_MARKER_TAGS = ("maven-skipped", "sandbox-skipped")` + `detect_process_markers()`，
  挂在既有 step 1.6 auto-prune 通道（与 `AUTO_FIXED=unexpected-md` 同代码路径）：
  `<KEY>.<tag>.json` 且 untracked/newly-added → unstage + rm + `AUTO_FIXED=process-marker
  <path> action=unstaged+rm tag=<tag>`，不 halt。modified（已 tracked）永不自动删（与另两个
  auto-fixer 同不变量）。
- 白名单**显式枚举**，绝不泛化到 `*.json` / `*-skipped.json`——`<KEY>.codex-skipped.json` /
  `.resolved.json` 是 schema 内 artifact（STAGES story_json）不可吞；新 marker 变种保持
  halt，确认安全后人工进白名单。
- 源头收敛：`harness-prompt-suffix.py` stage 2/4 新增"禁止过程 marker 文件"段（sandbox 跳过
  只写 dev-result.json `checks_skip_reasons`）；run.md stage ② prompt 模板同步补一行；
  run.md §−1.d 新增"过程 marker .json 自动剔除"段。
- dry-run 一致性：`--dry-run` 只读检测 marker 并从分类中排除（输出
  `action=planned-unstage+rm-dry-run`），与实跑结果一致——不再出现"dry-run 报
  UNEXPECTED_ARTIFACT halt、实跑却 AUTO_FIXED ok"的预演失真（既有 unexpected-md 的
  dry-run 分歧是 Opt 2 旧行为，本次不动）。
- prune 后空 worktree 收口：worktree 只含被自动剔除的文件时，剔除后按 step 1b 同款分支
  skip（skip_if_empty stage）或 halt"nothing left to commit"——不再输出会诱导空 commit 的
  STATUS=ok。

**③ 子 agent 任务追踪工具禁令（#9 finding 2, medium）— `scripts/harness-prompt-suffix.py` + `commands/run-test.md`**

- `harness-prompt-suffix.py` 全 stage（1-6）新增"任务追踪工具禁令"段：禁止 TaskCreate /
  TaskUpdate / TaskList / TaskGet / TaskStop——sprint 任务清单归主 orchestrator 独占（epic-6
  run 实测：stage-2/5/5.5 子 agent 反复翻/建/删主任务，一度清空整个任务清单）。进度只走
  prompt 规定渠道（story md checkbox / progress JSON / 返回 message）。
- 不走 harness-prompt-suffix.py 的 spawn 点逐一补禁令：run-test.md T1 / T3 prompt 模板、
  run.md 阶段 ⑤.5 的 run-test subagent spawn prompt（issue #9 实测污染源之一——它执行
  run-test.md 时会被 §进度可视化 要求 TaskCreate）、process_retro_residue_prompt.md
  （⑥.5 residue fresh agent，严格禁止 #11）；T4 无子 agent 不涉及。
- run-test.md §进度可视化 改双模式：独立触发（会话主 agent）时照旧 TaskCreate；被
  run-sprint ⑤.5 作为 subagent 调起时禁用任务工具、只通过返回 message 汇报——消除
  "run-test 要求建任务、⑤.5 禁令禁止建任务"的自相矛盾。

**④ retro 瞬态错误重试注记（#9 finding 4, info）— `commands/run.md` stage ⑥ + §3**

- 等待返回处补充：retro subagent 死于瞬态 infra 错误（`API Error: Overloaded`，区别于配额
  信号——以 §−1.a / §3 第一行完整关键词列表为准）且 `git status --porcelain` 干净 → 直接
  重 dispatch 一次，不 halt；重试仍失败或 worktree 不干净 → 照旧 §3 halt 模板。
- §3 硬约束表同步镜像该例外（沿用 stage ③ 配额例外的"§1 例外必须镜像进 §3"惯例）：
  产物缺失行加 stage ⑥ 瞬态例外 carve-out；子 agent 预算行明确"配额中断重启或瞬态重试
  合计至多 1 次（单 epic ⑥ 总 dispatch 上限 = 2）"；"绝对禁止重新拉子 agent"条款加同款
  豁免——否则两处文本会让忠实读者得出相反行为（halt vs 重试）。

### 验证

- 新增 `scripts/harness_commit_planning_artifacts_test.sh`（7 fixture + 1 parser 探针：声明
  放行 + PLANNING_ARTIFACT 行 / 未声明仍 halt + GUIDANCE 提示 / 非法条目丢弃——非 .md 与
  错子树各有 load-bearing 的 OUT_OF_SCOPE_BMAD 断言（杀校验删除变异），`..` 穿越在
  porcelain 层不可钉（git 路径恒规范化）改由 P3b importlib parser 探针钉 / retro-fulfill
  glob 兜底放行（E11 场景复刻）/ retro-fulfill 未声明仍 halt / P6 project_code=False stage
  gated off 且诊断清晰（无 FORBIDDEN）/ P7 yaml `chore_spec:` 优先于歧义 glob）。
- 新增 `scripts/harness_commit_process_marker_test.sh`（7 fixture，真实 git repo 为主：
  maven-skipped / sandbox-skipped 自动剔除 + 文件实删 / 未知 tag `gradle-skipped` 仍 halt /
  codex-skipped schema artifact 照常 STAGED 不被吞 / tracked marker 永不自动删 / M6 dry-run
  预演一致且不动盘 / M7 marker-only worktree 剔除后清晰 halt）。
- `scripts/harness_prompt_suffix_test.sh` 扩 Test 7（全 stage 含任务工具禁令）+ Test 8
  （stage 2/4 含 process-marker 禁令、stage 5 不含）。
- `run_all_tests.sh` 全量：PASS=27 / FAIL=0 / SKIP=1（simulate_clone 既有 known-stale，CI
  bootstrap job 实跑）。

### 后续注意

- `PROCESS_MARKER_TAGS` 初始只收录已观测的 `maven-skipped` + 合理同义 `sandbox-skipped`；
  下游再冒新 marker 变种时按 UNEXPECTED_ARTIFACT halt 现场确认冗余后追加 tag（一行改动 +
  process_marker test 加 fixture）。
- `planning_artifacts:` 故意只开 planning-artifacts/ 子树；若未来出现 research/ 等其它子树
  的合法回写需求，扩 `_PLANNING_ARTIFACTS_SUBDIR` 前需重新评估威胁面（不要顺手泛化）。
- 下游项目需跑 `/harness-zh:update` 刷新 `.claude/harness/scripts/` + `.claude/commands/`
  后①-④才生效。
- 本版初稿经一轮多视角对抗式 review（4 lens + 逐 finding 反驳式复核）修了 9 处自身缺陷
  （含 P3 测试空断言、⑤.5/⑥.5 spawn 点禁令缺口、§3 镜像缺失、residue 模板活例子会被逐字
  照抄重开 issue #5 守卫等）——上面各小节描述的已是修正后的终态。

---

## v0.1.38 — 2026-06-10 — 全量对抗式 review 收口：96 findings 八主题修复 + 测试体系重建 + 发布门加固

### 触发

对 plugin 全资产（python / bash / md 编排协议 / prompt-suffixes / 测试 / CI / 文档）做了
一轮全量对抗式 review，产出 96 条 findings（1 critical / 11 high / 35 medium / 49 low，
每条带验证者复核记录；另 15 条候选被验证驳回留档）。完整清单见仓库根
`REVIEW-2026-06-10.md`——下文括号内 `#N` 即该报告 finding 编号。本版按八个主题块收口。

### 改动范围

**一、安全门双洞（#1 critical / #7 high / #79，`harness-commit.py`）**

- porcelain 扫描改 `git status --porcelain -uall -z`（#1）：旧 `--porcelain` 把整个
  untracked 新目录折叠成 `dir/` 一行，目录**内部**的 blacklist 文件（凭证/密钥）对扫描
  完全不可见——子 agent 新建 `config/` 塞一个 `aws-credentials.json` 整目录被静默
  `git add`。`-uall` 展开到每个文件；`-z` 走 NUL 分隔原始路径，顺带修 #79（C-quoted
  路径：文件名含双引号/换行不再对错误的字面路径操作）。
- `glob_match` 改 gitignore 语义（#7）：`**/` 此前至少吃一段目录 → **仓库根目录**的
  `.env` / `*.pem` / `credentials.json` 全部绕过安全门。现 `**/` 匹配零段起，根目录与
  深层路径同等被拦。
- BLACKLIST 拆两档（#1/#7 修复的衍生设计——洞补上后 junk 文件开始可见，不能全 halt）：
  凭证档（`.env*` / `*.pem` / `*.key` / credentials 族 / `**/secrets/**`）维持
  `STATUS=halt`；垃圾档（`.DS_Store` / `*.tmp` / `*.swp` / `__pycache__` / `*.pyc`）
  改自动跳过 + stderr `NOTE: skipped junk file: <path>` 一行，不 stage、不 halt——
  不再为一个 .DS_Store 卡死整条 story 流水线。垃圾档**只对不在 HEAD 的路径生效**
  （regression R1 收口：tracked 文件的修改 / `git rm` 删除照常走流水线入 commit；
  `*.log` 从垃圾档移除——.log 是常见合法项目文件，构建日志归项目 .gitignore 管）。
- 新增 `harness_commit_blacklist_test.sh`（21 断言）：根目录凭证被拦 / 新目录嵌套凭证
  被拦（pre-fix 两者全漏）/ junk 自动跳过 + NOTE / tracked .log 修改与 tracked
  .DS_Store 删除不被误剔（R1 回归）/ i18n 豁免（issue #2/#5 路径）回归。

**二、codex 降级链端到端闭环（#4 high / #6 high / #38 / #82）**

- `<KEY>.codex-skipped.json` 纳入 stage 2/4/5 expected-output 契约、
  `<KEY>.codex-skipped.resolved.json` 纳入 stage 3/4/5（#4）：此前 marker 在任何 stage
  都被判 `unexpected_artifact` → 走 graceful-skip 的 story 在 stage 5 commit 必 halt，
  `/harness-zh:codex-catchup` 又被同一个 marker 卡死——优雅降级机制实际从未端到端走通。
  现 stage 5 把 marker 随 commit 入库，catchup 的 stage 4 commit 把 `.resolved.json`
  归档结果一并带走。
- codex-catchup §4 重排（#6）：§4.6 归档 marker 挪到 stage 4 commit（§4.7）**之前**，
  归档结果随 commit 入库——旧顺序归档发生在 commit 后，`.resolved.json` 永远是 untracked
  残留，下一个 story 的 §4.2 dirty-worktree 检查撞上自己上一轮的产物自锁 halt。§4.2
  同步放宽：允许本命令已知的归档残留形态在场（其余 dirty 仍 halt）。
- catchup stage 3 review 窗口锚定（#38）：review diff 改锚 `harness/<KEY>/done` tag +
  detached worktree——旧口径复用 `--base stage2_base` 但 HEAD 已含后续 story 的全部
  提交，codex 看到的是污染窗口；锚定失败走显式降级口径（`CATCHUP_WT_ACTIVE=0`，
  §4.5 按"仅处理本 story finding"自决）。
- run.md §3 防护表的"配额关键词命中即 halt"标注 **stage 3 例外**（#82）：阶段 ③ codex
  subagent 的 quota/auth 命中不 halt，按 §③.1 skip+marker 处理（catchup-friendly），
  与 §−1.b 的 halt 总则交叉引用消歧。

**三、retro 契约真实接线（#5 high / #29 / #72 / #8 high / #16 / #17 / #28）**

- Form 1 格式契约送达通道（#5）：run.md 阶段 ①（create-story）与阶段 ⑥（retro，含
  §0.C retro-only 路径）的 subagent prompt 模板注入**强制 Read 契约**——"先 Read
  `.claude/harness/prompt-suffixes/bmad-create-story-suffix.md` / `bmad-retrospective-suffix.md`
  并全程遵守"。此前 suffix 写明 Form 1 / Category / Pre-retro self-audit 契约但没有任何
  机制把文件送到 subagent 眼前，stage 6 fail-loud halt 全靠碰运气（issue #6 secondary
  的三连 halt 根因）。
- `**Category**: dev|harness` 声明被真实消费（#29）：`_parse_retro_action_items` 改返回
  `(code, title, category)` 三元组（新增 `_extract_item_category`，仅 Form 1 H3 块有
  per-item 声明通道；Form 2/3 恒 None），seeder 给 yaml 写 `category: dev|harness` 子键；
  未声明/非法值 → 不写子键 + stderr WARN，gate 侧把无 category 项按 NOCAT 通道处理
  （WARN 不阻，等效 harness；dev 强约束在补分类前不生效）。
  retro suffix 的 Category 声明从死字段变成 `grep_pending_dev_retro_items.sh` /
  `check_retro_action_items.sh` 真实读取的数据。新增 `retro_category_round_trip_test.sh`
  双向回归。
- follow-through 过滤补整文件兜底路径（#72）：旧实现只在找到 canonical §Action items
  时过滤上期 recap，整文件兜底扫描会把上期 `AI-N.M` 表格 seed 进当前 epic——现兜底扫描
  前先切除 follow-through / carryover 段。
- EOF 换行全分支归一化（#8，issue #6 的剩余分支收口）：`_seed_retro_action_items` /
  `_fill_chore_spec_field` 所有写入路径先确保现有内容以 `\n` 收尾再追加，文件末行无
  换行符时不再产出粘连的损坏 YAML（0.1.36 只修了父键缺失分支）。
- 4 份 retro_action_items parser 的文法/枚举收敛进 `deferred_work_schema_lib.sh`
  （#16/#17）：`check_retro_action_items.sh` / `grep_pending_dev_retro_items.sh` /
  `process_retro_residue.sh` / `grep_prev_retro_action_items.sh` 统一吃 lib 常量
  （awk 经 `awk -v`、bash 经 `=~`），code 文法对齐多字母 epic letter、status 枚举补
  `migrated-upstream`——四处各自漂移的状态机收口为单一 SoT。
- create-story suffix 的 `chore-retro-c<epic>-*.md` 放行说明改为与 harness-commit.py
  实际 stage 范围一致（#28），照做不再必 halt。

**四、状态机与配置 SoT（#77 / #76 / #9 high / #33 / #80 / #60 / #24）**

- `_sync_sprint_status_for_stage` 改两阶段 read-then-set（#77）：先全部读出当前值
  算出需要翻转的集合，再统一写入——幂等（current == target 即 skip）、stage 6 双 key
  （`epic-N-retrospective` + `epic-N`）翻转不再有半途 halt 留半套状态的窗口。
  `sprint-status.py` `cmd_status` 支持 `epic-*` key（此前被 story-key 过滤恒 rc=1）、
  新增 `next-in-epic <num>` 子命令（#35 配套）。
- `read_story_status` 容多词 status（#76）：`in-progress` / `Ready for Review` 不再被
  误报为 Status 行缺失；与 harness-state.py 的副本同步。
- E2E 路径去硬编码（#9）：`harness_config.py` 新增 `get_frontend_dir()` /
  `get_e2e_test_subdir()` getter（quiet fallback），harness-commit.py 的 F2 E2E spec
  白名单前缀由两者派生；run-test.md T3/T4 改占位符渲染，不再写死 `console-web`。
- 三处原始项目硬编码改 config 派生（#33）：blacklist 豁免 / F2 白名单 / 分组排除跟随
  `harness-project-config.yaml`，自定义项目不再静默失效或误伤；`_ARTIFACTS_ALLOW_PREFIX`
  等同步走 config。
- `get_artifacts_root` 对绝对路径/越界相对路径降级不 raise（#80）：解析到 repo 内 →
  归一化为 repo-relative；解析到 repo 外 → WARN + 降级 default，三个 consumer 不再在
  import 期抛 ValueError traceback。harness-prompt-suffix.py 模块加载期 `relative_to`
  崩溃一并消除（#73）。
- upgrade-deferred-work §3.3.B 与 init §A.3 的 deferred-work 路径统一走
  `read_harness_config`（#60），archive 分支不再硬编码默认 artifacts_root 且 `mv` 失败
  显式检查（#24）。

**五、bash 基建（#2 high / #58 / #3 high / #55+#57+#87 / #21+#54 / #50）**

- pre-commit gate ②：纯删除 diff（清理/归档 FU 条目）不再触发 pipefail 无声 exit 1
  阻断 commit（#2，`|| true` + 空集语义显式化）。
- `install_git_hooks.sh` hooksPath 良性拒装改 `exit 3`（#58）：exit 1 收窄为真实安装
  失败，init/update 的退出码契约表同步——真实失败不再被当成 hooksPath WARN 吞掉。
- `check_test_harness_env.sh` Playwright chromium 缓存路径按 `uname -s` 分流（#3）：
  Darwin → `~/Library/Caches/ms-playwright`、其它 → `~/.cache/ms-playwright`，Linux 上
  e2e 不再被永远误判 sandbox-skip。
- `deploy_assets.sh` 健壮性三连（#55/#57/#87）：所有临时文件进 EXIT trap；manifest 写
  `mv -f` 原子替换；`find` 排除隐藏文件（`.DS_Store` 不再被投递进用户项目）；purge
  瞬态失败的 candidate 回写新 manifest——skip 不再是 forever-skip，下次 update 自动
  重试。新增 `deploy_assets_purge_test.sh`（22 断言，含 purge 失败回写 / manifest
  原子性 / 越界路径拒绝）。
- `run_all_tests.sh`：`for t in $(ls ...)` 改 glob 循环（含空格路径不碎裂，#21）；
  `--strict` 下 KNOWN_FAILS 恒 0 的死逻辑修复 + 死变量清理（#54）；FAIL 时 dump 测试
  输出 tail（不再 `>/dev/null 2>&1` 吞诊断，#44 附带项）；stale-listed 测试 PASS 时
  打 `remove from KNOWN_STALE` 提示防名单腐化。
- 新增 `scripts/prompt_template_lib.sh`（#50）：占位符渲染共享库，python 实现替代两处
  重复的 sed 单字符转义逻辑，`project_display_name` 含 `&` / `\` 不再损坏输出。

**六、md 编排协议收口（init / update / report-issue / run / run-test）**

- init.md：所有分支判据 bash 块改块尾 echo（§A.2 投递统计 / §A.3 族检测 / §A.4 等，
  #23——跨 Bash 调用 shell 变量不持久，不输出即不可观察）；§4.3.5 BACKUP_PATH 改
  确定性命名 + 块尾 echo 字面路径（#22，rollback 不再引用空变量）；§A.2 新增
  `DEPLOY_EXIT` 检查 + §7 防护清单条款 6（#64，与 update §7.2 对齐）；§A.3.c.i
  `v1_pct` 渲染 ×100（#61）；全流程单一 TaskCreate（#62 命名漂移消除）；§6.5 重复的
  `(c)` 分支重标号（#63）；字段计数全文统一 **16**（#90，frontmatter / §2 标题 /
  §异常 halt 判据原说 14、§2 表实际 16 行自相矛盾）。
- update.md：§5/§6 错号引用修正 + §6 报告模板补 purged 统计与清单行（#59，purge 二次
  确认安全网落实到模板）。
- report-issue.md：BODY_FILE（随机 mktemp 路径）与 TITLE 块尾 echo（#26）；title 截断
  改 python3 按字符语义（#68，BSD awk 按字节切 CJK 出 mojibake）；`halt-recovery`
  label 已在目标 repo 创建 + md 改述 gh 对缺失 label 的真实行为（#25，halt 类 issue
  不再必然提交失败）。
- run.md：删除 §−1.a / §1 commit 范围表残留的『主 agent 手工 `set` 兜底』指令（#70，
  与 2026-05-04 现协议冲突的最后两处；本版 release_check.sh Gate 3 机检防回流）；
  阶段 ⑤ deferred-work 趋势统计改 schema v1 口径（#81，旧 grep 的 inline 标记已被
  gate ② 拒收、新项目永远显示 0）；§0.C 显式定义 `$KEY` 取法（该 epic 最后一条 done
  story，#83）+ epic-of 验证；single-epic 取 key 改 `next-in-epic`（#35，目标 epic 前
  有其它 backlog 时不再一条不跑就退出）；`--epic` 无参 fallback 进 §0.C 前补
  `epic-all-done` 验证（#36）；§3 子 agent 预算重算（#37，⑤.5/⑥/⑥.5/§0.A.0 不计入
  主预算、各设独立上限，正常路径不再必然超额）。
- run-test.md：T4 `E2E_RC` 改 PIPESTATUS 取真实 e2e 退出码（#34，旧写法取到 tee 的
  退出码，verdict 分类失效）；部署后断裂的相对链接与失效 recipe 引用清理（#71/#84）。

**七、测试体系重建 + CI 收编（#10 high / #11 / #12 / #39+#45 / #40 / #41 / #44 / #46）**

- 8 个 KNOWN_STALE 测试全部修绿移出名单（#10/#44）：名单只剩 `simulate_clone_test.sh`
  （clone宿主部署树是其测试主体，源树本质跑不了——由 CI bootstrap-tests job 在 fixture
  内实跑收编）。`grep_pending_deferred_for_story_test.sh` 按 schema v1 全量重写（#11，
  旧版 11/16 断言失败、被测脚本实际零覆盖）。
- `orchestration_observations_test.sh`（最大测试）大修后首次全绿：26/26 PASS（#12——
  2>&1 合并流断言 / 不存在的部署 config 依赖 / 路径不一致全修）。
- 新增 `sprint_status_format_test.sh`（44 断言）：单行 / BMad 多行块 / 混合三格式覆盖
  `next` / `next-in-epic` / `status` / `epic-all-done` / `set`——issue #4 修复核心
  从零回归测试（#39/#45）到双格式全覆盖。
- 新增 `harness_commit_blacklist_test.sh`（15 断言，主题一）与
  `deploy_assets_purge_test.sh`（22 断言，主题五）。
- ci.yml 重构为 3 job（#40/#41）：`source-tests`（源树套件 + release gates）、
  `bootstrap-tests`（fixture 内 glob sweep 部署式测试——不再点名固定 4 个，新增测试
  自动入网）、`macos-bash32-tests`（macOS runner 系统 bash 3.2 跑源树套件，双环境
  兼容承诺首次有真覆盖）。源树套件现 24 PASS / 0 FAIL / 1 known-stale SKIP。

**八、资产与发布工程（#30 / #74+#92+#95 / #42 / #67 / #86 / #88 / #89 / #90 / #43）**

- 删除 `prompt-templates/` 目录（4 个文件）停止分发（#30）：部署的运行时死资产，内容
  停在 pre-schema-v1 且含下游项目专属引用，无任何脚本/命令消费。
- 3 个 prompt-suffix 与 `conventions/deferred-work-schema.md` 去项目专属内容（#74/#92/
  #95 配套）：Aegis / console-web / console-api 引用全部参数化或删除，
  `run_retro_self_audit.sh` 同步。
- `release_check.sh` 版本门扩到**四处一致**（#42）：plugin.json（SoT）/ marketplace.json
  / README 版本表（顶部 plugin 表 + Versioning 表首行）/ changelog.md 头条 `## vX.Y.Z`。
  changelog 头条是 `collect_issue_context.sh` 运行时上报版本号的事实来源，README 表
  历史上漂移过连续 9 个版本（0.1.17-0.1.25）。另加两道防漂移机检门：Gate 3 ——run.md
  同行出现独立词 `set` + 『兜底』且不含『不再』/『不要』即 exit 4（#70 防回流，否定句
  协议说明放行）；Gate 4 —— 提取 upgrade-deferred-work.md 的 `<<'TPL'` heredoc 与
  `templates/deferred-work.md.template` 逐字节 diff，不一致 exit 5（#67 的机检建议；
  heredoc 末段已先同步 template 的章节组织指引句）。退出码契约表同步（新增 4/5）。
- marketplace.json 删 `allowCrossMarketplaceDependenciesOn` 死配置（#86，v0.1.28 删
  codex 硬依赖后无消费方）。
- `.gitignore` `.bak.*` → `*.bak.*`（#88）：旧模式只匹配以 `.bak.` 开头的文件名，对
  deploy_assets / install_git_hooks 实际产出的 `<file>.bak.<TS>` 后缀式命名零命中
  （init 的 preinit 备份写 /tmp，无需 pattern）。
- README：`/harness-zh:run --help` 引导改为真实 flag 清单 + 指向 run.md §0.0/§5 参数表
  （#89，run.md 不存在 --help 分支，照跑会直接进主循环）；『14 字段』改 16（#90）；
  版本表加 0.1.38 行。
- architecture.md 0.1.28-0.1.38 收口（#43/#85）：`just process-retro-residue` 等不存在
  的 recipe 引用全部替换为真实 bash 入口；命令分工表 6→7 个 + codex-catchup 行补
  v0.1.38 闭环修正；树形图按 ls 实况重写（7 commands / 61 scripts 文件 /
  deferred-work.md.template）；§〇.5 改述 plugin.json 自 v0.1.28 起无硬依赖（#85）；
  补 §0.A.0 retro-fulfill gate / sprint-status 多行块双格式 / base-26 epic letter
  三段机制描述；字段计数对齐 16。

### 验证

`run_all_tests.sh` 24 PASS / 0 FAIL / 1 SKIP（simulate_clone，known-stale → CI
bootstrap-tests 实跑）。`release_check.sh` 4 gate 全绿（exit 0），且每道新门均做过
故意漂移红测：版本门对 README/changelog 任一处错版本 exit 2；Gate 3 对插入
『主 agent 调 `set` 兜底』行 exit 4、对现存否定句全放行；Gate 4 对 heredoc 改一字
exit 5 + 输出 unified diff。各主题块的逐 finding 验证记录见 `REVIEW-2026-06-10.md`
内嵌的验证者复核段。

### 后续注意

- 发布仍无 git tag（#91）：建议从本版起每次 bump 后打 `harness-zh/v0.1.x` 轻量 tag。
- harness-state.py 性能项（#78，compute_state 6 遍全量 git log）未动——正确性无虞，
  大仓库慢时再优化。
- architecture.md 全文（含 §12.1 树形图）已对齐 16 字段口径，无『14 字段』残留。

### 更正（0.1.36 条目）

0.1.36 验证段称 orchestration 测试 T2/T3/T4 组的 FAIL 项「该测试本就在
`run_all_tests.sh` 的 KNOWN_STALE，bootstrap CI 跑」——该表述与**当时事实不符**：
#40 查实，彼时 ci.yml 的 bootstrap-tests job 只点名跑另外 4 个测试，orchestration
测试在任何 CI job 都不执行（KNOWN_STALE 头注释的同款声明亦为假）。本版已让该测试
修绿入 `run_all_tests.sh` 源树直跑（26/26）+ CI source-tests / macos-bash32-tests
双收编，声明与现实重新一致。

---

## v0.1.37 — 2026-06-10 — `read_harness_config.sh` `_RHC_THIS` unset-after-source 修复，stage ⑥.5 复活（closes #7）

### 触发

GitHub issue #7：`read_harness_config.sh` source 末尾 `unset _RHC_THIS`（line 113），但
`read_harness_config_field` 函数体 line 63 在**调用期**才解引用它 → caller `set -u` +
config yaml 在场（不走 file-not-found early-return）时，任何 post-source 调用确定性命中
`unbound variable`。`process_retro_residue.sh`（`set -euo pipefail` line 28 + source line 32 +
line 240 调用）四条件全中 → stage ⑥.5（retro-residue → chore-spec 转换）对**任意 epic**
exit 1。同 pattern 的 `backfill_resolved_markers.sh`（line 141 调用）一并受害。
次生：`declare -a EXISTING_SPECS` 不赋值是 declared-but-unset，**bash >= 4.3**（含现场
Debian bash 5.2）set -u 下 `${#EXISTING_SPECS[@]}` 也报 unbound（≤ 4.2 / macOS 3.2 容忍 —
docker bash 3.2/4.2/4.3/4.4/5.0/5.2 矩阵实测，注意区间与直觉相反）。

既有测试为何没拦：从 plugin 源码树跑时 config yaml 不在场 → 函数 early-return，
崩溃行永远不执行。回归测试必须搭 deployed 式 fixture（config yaml 在场）。

### 改动范围

- `scripts/read_harness_config.sh`：
  - `_RHC_THIS` → `_RHC_SCRIPT_DIR`：source 期即绝对路径化，**不进末尾 unset 清单**
    （函数调用期仍需；caller source 后 cd 走也仍能定位 harness_config.py）。函数内
    `${_RHC_SCRIPT_DIR:-}` 双保险（空串 → `-f` 失败 → 安全退化 awk fallback）。
  - 函数入口硬化（同族 sweep 发现）：`local key="${1:-}"` 无 key 早退 default + WARN；
    `[ ! -f "${HARNESS_CONFIG_PATH:-}" ]` — 该公开 env var 被外部 unset 时不再以
    unbound variable 杀死 set -u caller，降级回 default。
- `scripts/process_retro_residue.sh`：6 个 `declare -a` 全部 `=()` 显式初始化。注释注明
  真实崩溃区间（bash >= 4.3）+ `=()` 不豁免空数组 `"${arr[@]}"` 整体展开（≤ 4.3 仍崩，
  靠既有长度守护在前，改动时务必保持）。
- 同族 sweep 顺带修（多 agent 对抗验证，各带 mktemp repro 实证）：
  - `scripts/eval_test_stage_triggers.sh`：line ~210 mid-script 无守护 source — lib 缺失
    （部分部署 skew）时 `set -uo pipefail`（无 -e）limp 过失败 source，下一行裸引
    `$HARNESS_ARTIFACTS_ROOT` exit 1，违反自身「任何路径 exit 0」fail-open 契约。改为
    存在性检查 + `${HARNESS_ARTIFACTS_ROOT:-}` 空 → `emit_defaults fail_open_default` + exit 0。
  - `scripts/lint_deferred_work.sh`：`[ -f lib ]` 在场 ≠ `DWSL_*` 常量齐全（截断 skew），
    裸引崩 rc=1 被本脚本「rc=违规数」契约误读成「1 violation」。对齐 git-hooks/pre-commit
    gate ② 的 `[ -n "${DWSL_*:-}" ]` 守护（显式 if，default 含 `{4}` 量词不能走 `${VAR:-}`）。
- 新增 `scripts/read_harness_config_issue7_test.sh`（4 fixture / 5 断言，deployed 式
  tmp fixture）：T1 issue 复现一行；T2 source 后 cd 走再调用（锁 `_RHC_SCRIPT_DIR`
  source 期绝对化）；T3 harness_config.py 缺席走 awk fallback；T4 process_retro_residue.sh
  端到端（config 在场）。变异校验：pre-fix 4/5 FAIL（git HEAD 版实测），post-fix 5/5 PASS。

### 验证

`run_all_tests.sh` 14 PASS / 0 FAIL（新测试入列）。变异校验 + docker 6 版本 bash 矩阵 +
三处守护各自 mktemp fixture 现场验证（fail_open JSON rc=0 / stub lib 走 inline fallback /
unset env + 无 key 调用 caller 存活）。已识别未修（低危 latent）：`bootstrap_test_harness.sh`
line 46 同 limp-past-source pattern（但首行 stderr 已点明真因、rc 契约不变，一次性手动入口）；
`run_all_tests.sh` `"${KNOWN_STALE[@]}"` 空数组在 macOS 3.2 崩（静态非空字面量，不可达）。

---

## v0.1.36 — 2026-06-03 — `_seed_retro_action_items` 顶层 `retro_action_items:` 父键缺失自动 bootstrap（closes #6）

### 触发

GitHub issue #6：v0.1.35（issue #5）放开 epic > 26 的 retro_action_items seeding 后，
项目里**首个真正 seed retro_action_items 的 epic（epic 54）**实跑暴露：顶层
`retro_action_items:` 父键此前从未被 bootstrap（epic 52/53 在 v0.1.35 前 epic>26
seeding 静默禁用，从没走到过 stage 6 的 `_seed_retro_action_items`）。v0.1.35 一放开，
stage 6 commit 首次实跑 `_seed_retro_action_items` → 父键不存在 → `raise` halt：

```
STATUS=halt
REASON=retro_action_items: parent block not found in sprint-status.yaml — schema violation; cannot seed (run /bmad-sprint-planning to bootstrap)
```

`/bmad-sprint-planning` 会重生成整个 sprint（该项目 236 story），为 bootstrap 一个空
父键付出的代价严重不成比例。用户手工补键绕开时还踩了二次坑：第一次补的 `retro_action_items:`
漏了尾随换行 → 脚本把 `  epic-54-retro:` 追加到同一物理行 → `retro_action_items:  epic-54-retro:`
（非法 YAML，`process_retro_residue.sh` 找不到块）。

### 改动范围

- `plugins/harness-zh/scripts/harness-commit.py::_seed_retro_action_items`：
  - 原 `block_idx is None` 分支拆成 `elif rai_idx is not None`（父键在、子块缺 —— 行为
    不变，子块插在 section 末尾）+ `else`（父键本身缺）两路。
  - 新 `else` 路：顶层 `retro_action_items:` 缺失时，在 EOF **自动 bootstrap** 该父键 +
    `  epic-N-retro:` 子块 + items，**不再 raise / 不建议 sprint-planning**。脚本自管换行：
    先确保现有内容以 `\n` 收尾（规避手工补键漏尾随换行的人工坑），再按文件块风格补一个
    空行分隔，最后落 `retro_action_items:\n` + `insert_lines`（已含 `  epic-N-retro:` 头）。
    与既有「子块缺则自动创建」对称。
  - docstring 同步：父键缺失改述为自动 bootstrap；`Raises RuntimeError` 收窄到仅 IO 失败
    （或 `_parse_retro_action_items` 提前抛出的 §Action items 在场但 0 解析项的 schema drift）。
- `plugins/harness-zh/scripts/orchestration_observations_test.sh`：
  - **修陈旧 T1.f9**：原断言 epic 27 → `letter=None` → WARN `1..26`，但 v0.1.35 起
    `_epic_letter(27)=="AA"`（非 None），唯一剩下的 `letter=None` 路是非整数 / 非正整数
    epic arg。retarget 到 epic `0`，断言 WARN `not a positive integer` + return `[]`。
  - **新增 T1.f14**：顶层 `retro_action_items:` 缺失（且输入文件 EOF 故意不带尾随换行 ——
    复现人工坑）→ 自动 bootstrap、不 halt、无 `retro_action_items:  epic-N-retro:` 并行行、
    结果 YAML 结构正确（PyYAML 在则校验、不在则 skip）、re-run idempotent。
  - 头部 fixture 清单 / group count 补 f10–f14。

### 验证

`orchestration_observations_test.sh` T1 组 14/14 PASS（含修后的 f9 + 新 f14）。
`harness_commit_issue5_test.sh` 5/5、`check_retro_action_items_test.sh` 8/8、
`process_retro_residue_test.sh` 4/4 全 PASS（refactor 未碰子块/父键既有路径）。T2/T3/T4
组的 FAIL 为既有「需 deployed `.claude/harness/` fixture」环境项（该测试本就在
`run_all_tests.sh` 的 KNOWN_STALE，bootstrap CI 跑），与本次无关。

### 后续注意

issue #6 secondary（lower priority）：BMad retrospective skill 本次输出 action items 为
markdown 数字表格（`| 1 | <action> | |`）而非 Form 1 `### <code> — title`，触发 stage 6
*另一个*（正确/预期的）fail-loud schema-drift halt，逼 orchestrator 手工 reformat。该
fail-loud 是 `prompt-suffixes/bmad-retrospective-suffix.md` Form 1 契约的有意行为；上游 skill
不可改（CLAUDE.md 约束），仅靠 prompt-suffix 覆盖纠偏。本次**不动** —— 与父键 bootstrap 正交，
单列后续若反复出现再考虑加强 suffix 的输出侧约束。

---

## v0.1.35 — 2026-05-31 — `harness-commit.py` 三连修：epic>26 letter / i18n 凭证误伤 / 非 artifacts 文件误 stage（closes #5）

### 触发

GitHub issue #5：用户仓库单次 `/harness-zh:run --epic`（epic 52 → 53）实跑暴露 3 个
`harness-commit.py` / retro-residue pipeline 问题（项目 epic 编号在 50s）。

1. **`_epic_letter()` epic > 26 封顶（HIGH）**：原实现 `1 <= n <= 26` 之外返回 `None`，
   导致 stage 6 `_seed_retro_action_items` 拿不到 letter → `retro_action_items.epic-N-retro`
   块永不 seed → `process_retro_residue.sh --epic 52/53` 永久 exit 1。50s 编号 epic 的
   stage ⑥.5 residue pipeline 实际死掉。
2. **凭证 BLACKLIST 误伤 i18n 语言包（MEDIUM）**：`**/*-credentials.json` 命中新建
   i18n locale 文件 `web/src/i18n/locales/{zh-CN,en-US}/personal-credentials.json`
   （纯 UI 翻译文本，零 secret 字段）→ stage 2 `STATUS=halt`。用户被迫把文件改名
   （连字符→下划线）绕开。
3. **非 impl-artifacts 文件误入 story commit（MEDIUM）**：`_bmad-output/` 下
   `implementation-artifacts/` 以外的文件（本次是并行 `/bmad-brainstorming` 产出的
   `brainstorming/brainstorming-session-*.md`，与当前 story 无关）被分类为 project code
   自动 `git add` 进 story 53-2 的 stage-4 commit，主 agent 靠人工 `git restore --staged`
   才发现。

### 改动范围

- `plugins/harness-zh/scripts/harness-commit.py`：
  - `_epic_letter(epic)`：改双射 base-26（"电子表格列号"）：1→A、26→Z、27→AA、
    52→AZ、53→BA、...；epic ≤ 26 字节级向后兼容；仅非正整数 / 非整数返回 `None`。
    `_seed_retro_action_items` 的 `letter is None` 分支注释同步更新（现仅兜非法 epic arg）。
  - 新增 `is_i18n_locale_json(path)` + `_I18N_LOCALE_DIR_SEGMENTS`（`i18n`/`locales`/
    `locale`）：路径含 i18n/locale 目录段的 `.json` 在 `matches_blacklist` 里整体豁免
    （与既有 BMad artifacts 豁免同手法）。真实凭证文件（`infra/aws-credentials.json`、
    `.env*`、`*.pem`、`**/secrets/**`）继续被拦。
  - 新增 `is_out_of_scope_bmad_output(path)` + `_BMAD_OUTPUT_PREFIX`/
    `_BMAD_OUTPUT_INSCOPE_PREFIX`（由 `ARTIFACTS_DIR` 派生，跟随项目 `artifacts_root`）：
    main() 新增 step 2.5 gate，`_bmad-output/` 下非 `implementation-artifacts/` 路径
    → `STATUS=halt` + `OUT_OF_SCOPE_BMAD=` + GUIDANCE（提示单独提交 / 移入
    implementation-artifacts）。跑在 blacklist gate 之后，故 `.harness-logs/**` 等仍报
    `BLACKLIST=`。docstring 的 emit 行清单补 `OUT_OF_SCOPE_BMAD=`。
- `plugins/harness-zh/prompt-suffixes/bmad-retrospective-suffix.md` §1：letter 命名规则
  补 epic > 26 多字母示例（27→AA、52→AZ），声明 `_epic_letter()` 为权威。
- `plugins/harness-zh/scripts/harness_commit_issue5_test.sh`（新增）：5 fixture，源树
  直跑（tmp git repo + `--dry-run`，无需 deployed `.claude/harness/`）。

### 验证

`harness_commit_issue5_test.sh` 5/5 PASS（I1 epic-letter >26 + 向后兼容；I2a i18n
locale 凭证放行 + I2b 真凭证仍拦；I3a 越界 `_bmad-output/` halt + I3b
`implementation-artifacts/` 不误伤）。`run_all_tests.sh` 全绿（13 PASS / 0 FAIL；
8 known-stale skip 均为需 deployed fixture 的既有项，与本次无关）。`process_retro_residue.sh`
的 code 正则 `[A-Z][A-Za-z0-9-]*` 本就兼容多字母 code，无需改 —— epic 52 失败的根因
就是块从未被 seed，`_epic_letter` 修复后即可正常 seed + 处理。

### 后续注意

issue #5 secondary 提到的「retro skill 输出 `| # | 行动项 |` 纯数字表格 → 三种 Form
均 0 命中」属 skill 输出与 parser 契约漂移，已在 bmad-retrospective-suffix.md §3
列为禁止形态；上游 skill 不可改（CLAUDE.md 约束），靠 prompt-suffix 覆盖纠偏，本次
不动。

---

## v0.1.34 — 2026-05-29 — `sprint-status.py` 兼容 BMad 多行块 `sprint-status.yaml`（closes #4）

### 触发

GitHub issue #4：用户仓库用 BMad v6.7.1 多行块格式的 `sprint-status.yaml`
（`key:` 换行接 `status:`/`depends_on:`），`harness-zh:run` 完全跑不起来。

根因：`STORY_KEY_RE` 只匹配单行 `key: status`，把多行块里 nested 的 `status:`
行误当成一个名叫 "status" 的 story → `next` 吐 "status"、`status` / `epic-all-done`
全失效。

### 改动范围

- `plugins/harness-zh/scripts/sprint-status.py`：
  - `_iter_dev_status`：改 base_indent 状态机 + `BLOCK_KEY_RE` / `NESTED_STATUS_RE`，
    多行块 entry 读 nested `status:` 子键；`line_index` 指向承载 status 值的行。
    单行格式向后兼容。
  - `cmd_set`：重写正则为通用 field 匹配（单行=key 行；多行块=status 行），保留
    行尾 inline 注释；`depends_on` 等块内其他子键不受影响。
  - `harness-commit.py` / `harness-state.py` 无需改（都 shell out 到本脚本）。

### 验证

单行 / 多行块 / 混合三格式 `_iter_dev_status` + `cmd_set` 回归全 PASS；真实
232-story 多行块 yaml 上 `next` / `status` / `epic-all-done` / `set` 均正确，
`set` 多行块结构无损。

---

## v0.1.33 — 2026-05-29 — `/harness-zh:run` 启动前置自动兑现 retro DEV items（fixes #3）

### 触发

GitHub issue #3（用户仓库 epic 5，story `5-1-安全事件-crud-启停-筛选`，stage 1 halt）：

```
pre-commit hook BLOCKING: epic-4-retro 10 条 dev 类 pending action items
(D7/D8/D9/D10/D11/D14/D15/D16/D18/D20) 未兑现
```

新 epic 4-6 story 的 stage ① 创建 `<KEY>.md` 命中 pre-commit gate ① 触发模式
`[4-6]-*.md`。若上个 epic retro 落地的 `category: dev` action items 还没兑现，
commit 被 hook 拦——但**此时 stage ① subagent 的 token 已经烧掉**。用户要求：
`/harness-zh:run` 启动时自动检测这些 dev 项并**先兑现**，避免「spawn stage-1 →
干活 → commit 被拦 → halt」的 token 浪费。

### 改动范围

- `plugins/harness-zh/scripts/grep_pending_dev_retro_items.sh`（NEW）：纯
  enumerator —— 扫 `retro_action_items` 块，机器可读列出所有 `category: dev` 且
  status ∈ {pending, in-progress} 的项（gate ① 同口径），每项附 epic/code/status/
  chore_spec。复用 `check_retro_action_items.sh` 的 awk 状态机 + 新增 chore_spec
  捕获。stdout 契约：`ITEM<TAB>epic<TAB>code<TAB>status<TAB>spec` 行 + `_PENDING_DEV_`
  / `_WITH_SPEC_` / `_NO_SPEC_` 三行汇总。恒 exit 0（除文件缺失 exit 2）；块缺失 /
  重复 header 走 WARN + 0 项（gate 自会拦，enumerator 不重复报错）。
- `plugins/harness-zh/scripts/harness-commit.py`：新增 `retro-fulfill` commit
  stage —— 把一条 dev retro item 的 chore_spec 实现成项目代码后收口 commit。允许
  路径 = 项目代码 + `sprint-status.yaml`（主 agent Edit 翻 status → done）+
  `deferred-work.md` + `chore-retro-c{epic}-*.md`（chore_retro 通道豁免，与 stage
  6-5 同）。位参 `key` = retro item 的 `<CODE>`（非 story key）；commit_msg =
  `chore(retro-c{epic}-{key}): fulfill retro dev item`。`_sync_sprint_status_for_stage`
  对本 stage no-op（retro_action_items 无 setter，由主 agent Edit 落地）。同步把
  `retro-fulfill` 加进「需 `--epic`」stage 列表。
- `plugins/harness-zh/commands/run.md`：
  - 新增 §0.A.0「retro DEV items 兑现前置 gate」——在 §0.A 末尾、进 §1 之前，先判
    本轮第一条 story key 是否命中 `^[4-6]-`；命中则跑 enumerator 检测 → 对每个有
    chore_spec 的 dev 项 spawn fresh subagent 实现 → Edit 翻 status → `retro-fulfill`
    收口 commit → 全清后进 §1。缺 spec 项不臆造，列给用户走 `process_retro_residue.sh`
    补 spec 或 `--no-verify` 留痕。
  - §0.5 路径预期产出表加 `retro-fulfill` 行；「项目代码」允许 stage 列表加
    `retro-fulfill`。
- `plugins/harness-zh/scripts/grep_pending_dev_retro_items_test.sh`（NEW）：9 用例
  覆盖 dev/harness/done/NOCAT 分流、with/no-spec 分桶、块缺失 / 重复 header /
  文件缺失边界、+ 与 `check_retro_action_items.sh` dev 计数一致性回归锚。
- `plugins/harness-zh/scripts/retro_fulfill_stage_test.sh`（NEW）：3 用例（源码树
  直跑 `--dry-run`）覆盖 happy path（3 路径 staged + commit_msg）、缺 `--epic` halt、
  cross-story 隔离 halt。

### 后续注意事项

- **范围**：本前置只覆盖**启动那一刻**的 gate ① 阻塞。`all` 模式跑到 epic 边界
  时上个 epic 的 stage ⑥ retro 会**新 seed** dev 项，下个 epic stage ① 仍可能被
  拦——属 mid-run epic 切换，沿用既有 stage 6.5 → 手工兑现路径，未纳入本前置（避免
  在主循环里插 dev-loop 的复杂度 + 失控风险）。后续如需可把 §0.A.0 抽成 §1 stage ①
  前可复用的子例程。
- gate ① 触发模式 `[4-6]-*.md` 是单字符 epic（4/5/6）；epic 7+ / epic 53 这类
  `^[4-6]-` 不命中的 epic，gate ① 本就不触发，§0.A.0 也据此跳过——与 hook 行为
  对齐。这是 harness 围绕 1-6 epic 项目设计的既有限制，本版未扩。
- `retro-fulfill` 一次只兑现一条（per-item commit），chore_retro 通道允许任意
  `chore-retro-c{epic}-*.md`（非严格限定当前 CODE），与 stage 6-5 批处理一致；真正
  的隔离靠 cross-story gate（foreign `<other-key>.md` 仍 halt）。

## v0.1.32 — 2026-05-28 — BLACKLIST `**/*credentials*` 收窄 + artifacts allow-list（fixes #2）

### 触发

GitHub issue #2（用户 caller 仓库 epic 53 跑 `/harness-zh:run` stage 1 halt）：

```
BLACKLIST=_bmad-output/implementation-artifacts/53-1-db-migration-credentials-表-agents-owner-user-id.md (**/*credentials*)
```

epic 53 主题就是「凭证管理」，4 条 backlog story 名字都含 `credentials` 子串
（`53-1-db-migration-credentials-表-...` / `53-3-agent-凭证迁移-...-credentials` /
`53-5-bff-credentials-crud-...`）→ stage 1 spec md / stage 2 源码改动 / stage 3
codex-review.md / stage 5 review-findings.json 每个阶段 commit 都被同一模式
误伤，epic 53 完全跑不通自动化。issue 由用户自己写得非常细致：root cause +
方案 A/B/C + reproduction + workaround 全列了，本版按其推荐的 A+B 组合修。

### 改动范围

- `plugins/harness-zh/scripts/harness-commit.py`：
  - **B（pattern 收窄）**: `BLACKLIST_PATTERNS` 删 `**/*credentials*`，替换为
    精确命名集合 12 条：`**/credentials`、`**/credentials.{json,yaml,yml,ini,txt}`、
    `**/*-credentials`、`**/*-credentials.{json,yaml,yml,ini}`、`**/*.credentials`。
    业务命名中段含 `credentials` 子串（如 `credentials_service.go` /
    `V53_create_credentials_table.sql` / `*-credentials-table.md`）不再误判。
  - **A（artifacts allow-list 防御层 2）**: `matches_blacklist()` 入口加守卫
    — `_bmad-output/implementation-artifacts/` 路径下后缀 md/json/yaml/yml 的
    文件直接 return None（豁免 blacklist 扫描）。未来新增宽松 pattern 也不会
    误伤 BMad 工程产物。allow-list 只覆盖 4 个 plugin 已识别的 artifact 后缀
    （与 `ARTIFACT_RE` 对齐），不过度豁免 — `.pem` / `.key` 等真凭证后缀即使
    放进 artifacts 目录也仍被原规则拦。
- `plugins/harness-zh/scripts/orchestration_observations_test.sh` 新增 T1.f13
  fixture：22 个用例覆盖 (a) issue 现场 spec/json/yaml PASS / (b) 业务源码命名
  PASS / (c) 真凭证文件 BLOCK / (d) allow-list 后缀过滤（.pem under artifacts/
  仍 BLOCK）。

### 后续注意事项

- `**/*secret*` 没列在原 BLACKLIST_PATTERNS，但同类风险存在（项目里出现 secret
  字串的合法业务命名）。本版只修了 issue 报的 credentials，secret 类未来如需
  添加 pattern，应直接走精确格式（不要再用 `*secret*` 宽 glob）。
- glob_match 的 `**` 实现存在一个**独立 bug**：fullmatch 模式下 `**/foo` 不
  匹配顶层 `foo`（顶层 `aws-credentials.json` / `.env` 当前不被拦）。本版没
  fix 它（scope creep），但留作 known limitation；用户的真凭证一般落在子目录
  （`~/.aws/credentials`、`config/credentials.yaml`），顶层文件被遗漏的实际
  风险低。后续如需修可考虑把 `**/` 前缀展开为 `(.*/)?` 而非 `.*`。
- T1.f13 覆盖 22 用例（8 PASS + 11 BLOCK + 3 边界）；retro parser fixture
  T1.f6-f12 + 本 fixture 合计 T1 共 13 条。

---

## v0.1.31 — 2026-05-28 — retro action items parser 兜底放宽 + follow-through 过滤（fixes #1）

### 触发

GitHub issue #1（用户用 `/harness-zh:report-issue` 自动提）：epic-3 retro stage 6
commit halt，第 3 个连续 epic 同样 root cause。诊断过程：

1. issue 描述说 `### 3.1`/`### 4.1`/`### 5.1` numeric headers 是禁止形态 —— 这是
   `/harness-zh:report-issue` 自动收集的**概述偏差**（取了 §三 What-went-well 的
   `### 3.1` 之类 H3 当成 Action Items 的 H3）。
2. 真实 retro `_bmad-output/.../epic-3-retro-2026-05-27.md` 实际格式：
   - §六 "Epic 2 retro Action items follow-through" —— prev-epic recap section
     （title 含 "Action items"，被旧 section detection 抢先命中，但其下表格行
     `AI-N.M (注释)` 带括号注释 → 旧 Form 2 正则 `AI-(\d+)\.(\d+)\s*\|` 不匹配）
   - §八 "Action items（行动项 — owner 统一为 solo-dev）" —— 真正的 epic 3 新增
     17 条 + §8.5 团队约定 4 条 bullets，被 section detection 跳过未 scan
3. 即使 section detection 命中 §八，§8.1-§8.4 表格用 `| AI-1.Y2 |`/`| **AI-1.X
   (二次升级)** |`/`| AI-4.X1 (升级) |` 字母后缀 sub-id + bold/paren wrap，
   旧 Form 2 正则全 0 命中 → fail-loud halt。

3 个连续 epic 都触发是因为 BMad retrospective skill 在 prompt-suffix 引导下
稳定输出这套"差不多但不全合规"的格式，老 fail-loud 哲学没让 skill 转向，每次
都靠用户手工救场。

### 改动范围

- `plugins/harness-zh/scripts/harness-commit.py` `_parse_retro_action_items`：
  - **section detection 改"取最后一个 canonical"**：增加 follow-through /
    follow up / carryover 关键字过滤，跳过 prev-epic recap section；剩余
    candidate 取 last（BMad retro 把新增 action items 放文末）。
  - **Form 2 正则放宽接受 4 种 col 1 变体**：原 `AI-(\d+)\.(\d+)` 改为
    `AI-(\d+)\.([A-Za-z]\w*|\d+)` 接受 letter+digits sub-id；前置 `\**\s*` +
    后置 `(?:\([^)\n]*\))?\s*\**` 兼容 bold wrap + 括号注释。
  - **Form 3 正则放宽接受 whole-bold 形态**：除原 `**A1** title` 外接受
    `**A1 — title**` / `**A1（title）**：rest` 4 种变体；inner/outer title 都
    剥分隔符 + 取非空者作为最终 title。
  - **Form 2/3 改为共存合并**：原"Form 2 命中即 return"改为"Form 2 + Form 3
    都跑、按 code 去重合并"。处理混合 retro 布局（§8.1-§8.4 表格 + §8.5
    bullets）的实际场景。
  - WARN 文案保留 `Form 2 (markdown table` / `Form 3 (bold inline` 老前缀
    （兼容老 fixture grep 断言）+ 追加新格式说明。
- `plugins/harness-zh/prompt-suffixes/bmad-retrospective-suffix.md` §"4. 兜底
  匹配（Form 2/3）"：补 4 种 col 1 变体 + 4 种 whole-bold 变体清单；标记
  v0.1.31 实测说明（"BMad skill 连续 3 轮稳定此格式 → 兜底已扩"）；记录
  follow-through filter + §"团队约定"跨 epic A 系列的 known limitation。
- `plugins/harness-zh/scripts/orchestration_observations_test.sh` 新增 3 条
  fixture（T1.f10 follow-through 过滤 / T1.f11 Form 2 4 变体接受 / T1.f12
  hybrid Form 2 + Form 3 合并 seed）。

### 后续注意事项

- BMad retrospective skill 的输出格式实际更接近"markdown 表格 + bullets 混合"
  而非 prompt-suffix §"Form 1 H3" canonical。retro skill 是否未来真按 Form 1
  写仍未知；v0.1.31 兜底已扩 + WARN 提示 + prompt-suffix 文档实测说明，先观察
  epic-4 / 5 retro 的实际输出。如 BMad skill 仍稳定用 Form 2/3 → 考虑把"H3
  canonical"哲学下调，把当前 Form 2 markdown 表格升为 canonical。
- §"团队约定"跨 epic A 系列（`A7`-`A10` 在 epic-3 retro，但 letter=C）当前
  作为 known limitation；如未来 retro skill 真切到 letter-strict 编码，可去
  WARN。
- T1.f10-f12 三新 fixture 增加 ~150 行测试代码，覆盖 issue #1 根因 + 兜底放宽
  + section detection 多场景；retro action items parser 现总测试覆盖度 7 条。

---

## v0.1.30 — 2026-05-27 — plugin-discovery pipeline 加 `command grep`（修复敌对 shell wrapper 环境）

### 触发

0.1.29 push 完后，用户在 Linux dev env 重跑 `/harness-zh:update`，cache 里明明有 0.1.29 plugin.json，inline bootstrap 还是 halt：

```
ERROR: 无法定位 harness-zh plugin 安装目录
```

诊断过程（另一台机器的 agent 用 `set -x` 拆出来的）：

1. `find ~/.claude/plugins/cache` 单独跑 → 4 个 manifest 全输出（codex + harness-zh 0.1.27/0.1.28/0.1.29）✓
2. 但 `find ... | while IFS= read -r manifest; do ...; done` 循环里 read 只跑了 **1 次** ✗
3. ground-truth `grep -c '"name":[[:space:]]*"harness-zh"' <manifest>` 单跑能命中 ✓ → grep 本身没坏
4. 把 `grep` trace 出来看到：`exec -a ugrep ${_cc_bin} -G ... "$@"` —— Claude Code 在那台机器上注入了 `grep` shell function wrapper

wrapper 内部逻辑（精简版）：

```bash
grep() {
    if [[ $BASHPID != $$ ]]; then
        # 已在 subshell → 省一次 fork，直接 exec 替换当前进程
        exec -a ugrep "$_cc_bin" -G ... "$@"
    else
        # 主 shell → 包一层 subshell 避免污染
        ( exec -a ugrep "$_cc_bin" -G ... "$@" )
    fi
}
```

`find | while read` 的右侧本身就是 subshell（`BASHPID != $$`），循环体里调 grep 命中第二条分支 → grep **把 while 循环所在的 subshell 进程整个 exec 替换掉了** → grep 跑完那个 subshell 就没了 → read 直接 EOF → 循环只迭代一次。

后续 `</dev/null` redirect、`< <(process-sub)` 等都救不回来，因为问题在**进程被替换**，不在数据流被偷。

### 改

**5 个 critical-path 位置 grep → command grep**（`command` 内建绕过 function lookup → 直接调真 grep 二进制）：

| 文件 | 行数 | 上下文 |
|---|---|---|
| `commands/init.md` | §A.0 2a + 2b | inline bootstrap cache + marketplaces 扫描 |
| `commands/update.md` | §1 2a + 2b | 同上 |
| `commands/upgrade-deferred-work.md` | 步骤 1 2a + 2b | 同上 |
| `scripts/discover_plugin_root.sh` | step 2 + step 3 | helper 单份 SoT |
| `scripts/collect_issue_context.sh` | line 87 + 88 | PLUGIN_VERSION 兜底扫描（issue 提单上下文收集） |

每处加注释解释 wrapper-exec 隐患 + 为什么 `command` 救场。

**未改的 `while` loops**（已扫一遍）：harness 其它 7 个 while-read 循环（`deploy_assets.sh` / `eval_test_stage_triggers.sh` / `process_retro_residue.sh` / `lint_deferred_work.sh` / `grep_prev_retro_action_items.sh` / `backfill_resolved_markers.sh` / `check_codex_availability.sh`）全部用 process-substitution `< <(...)` 喂数据，while 跑在主 shell 里，wrapper 走安全分支，**不**需要加 `command`。

### 注意事项 / 后续

- **未来新增 `find | while ... do ... grep ... done` 模式时**：必须用 `command grep`。如果改成 `while ... done < <(find ...)` process-substitution 形式也安全，但 critical-path 选择 `command grep` 不改循环结构，diff 最小。
- 没有 blanket 把所有 grep 都换 `command grep` —— 99% 的 grep 调用不在 hostile subshell 上下文里，加 `command` 是噪音。只针对 5 处真有 hazard 的关键路径。
- **wrapper 本身**：是 Claude Code 在某些 Linux dev env 上注入的（具体 trigger 条件未深查；可能是某个 shell init 钩子）。本插件不去碰它，只防御自己被坑。
- **v0.1.28 / v0.1.29 squash 考虑**：0.1.28 的硬依赖修 + 0.1.29 的 2-tier bootstrap 修 + 本版的 wrapper 修，三轮都是为了让 fresh dev env 能装上 plugin。三个 commit 都已 push，回头不 squash；版本号留作 history trail。

---

## v0.1.29 — 2026-05-27 — inline bootstrap 2-tier 化（修复 fresh dev env 上探测失败）

### 触发

用户在另一台 fresh dev env 上跑 `/harness-zh:update` 报错：

```
ERROR: 无法定位 harness-zh plugin 安装目录
```

诊断：fresh install 时 Claude Code 直接从 `~/.claude/plugins/marketplaces/<name>/plugins/<plugin>/` 路径服务 plugin，**不**复制到 `~/.claude/plugins/cache/`。但 init/update/upgrade-deferred-work 三处的 inline bootstrap 都硬卡 `[[ "$cand" == */cache/* ]] || continue`，把 marketplaces 命中给跳过 → 全 miss → halt。

`scripts/discover_plugin_root.sh` 自己 step 3 有 marketplaces fallback（注释里也写了"完整 fallback chain 由 helper 维护单份 SoT"），但 inline bootstrap 只是 helper 的简化版，丢了这层兜底。

### 改

**三处 inline bootstrap 全部改成 2-tier**（init.md §A.0 / update.md §1 / upgrade-deferred-work.md 步骤 1）：

```bash
# 2a) cache 扫描（首选 — 按 semver 降序选最高版）
find ~/.claude/plugins/cache -maxdepth 5 -name plugin.json ...
# 2b) marketplaces 兜底（fresh install / cache 未 populated）
find ~/.claude/plugins/marketplaces -maxdepth 6 -name plugin.json ...
```

关键改动：
- 移除 `[[ "$cand" == */cache/* ]] || continue` 硬过滤
- `find` 根路径从 `~/.claude/plugins` 改成具体的 `~/.claude/plugins/cache` 或 `~/.claude/plugins/marketplaces`（更明确，少一次 path filter）
- cache 仍优先（多版本时按 semver 选最新）；只有 cache 完全 miss 才走 marketplaces
- marketplaces 找到第一个命中即 `break`（fresh install 只有一份）

**`discover_plugin_root.sh` 不动** — 它的 step 3 已经有 marketplaces fallback。本次改动只对齐 inline bootstrap 与 helper 的语义。

**周边教学文本同步更新**：init.md §A.0 / update.md §1 注释从"最小 12 行 inline bootstrap"改成"2-tier inline bootstrap"。

### 注意事项 / 后续

- **用户升级路径**：先 `/plugin marketplace update my-cc-plugin` 拉新 commits，再 `/plugin update harness-zh@my-cc-plugin` 把 0.1.29 进 cache（这一步用 Claude Code 内置命令，不走我们的 bootstrap，所以 0.1.27/0.1.28 用户也能正常升级）。新版进入 cache 后 `/harness-zh:update` 就用新 bootstrap 跑。
- 0.1.28 等于本次 v0.1.29 改动**之前**的最后一版；marketplaces fallback 缺失导致 0.1.28 在 fresh env 上不可用，没人能用 /harness-zh:update 升上来 — 这是个 squash candidate，但 0.1.28 既已 push（commit `7b7ceee`），保留版本号防 cache/marketplace listing 漂移。
- 未来若 inline bootstrap 还要改：先想想是不是该把逻辑挪进 `discover_plugin_root.sh`，让 inline 部分只保留"能不能找到 helper 自己"的最小自举。

---

## v0.1.28 — 2026-05-27 — codex 改回可选依赖（解锁 codex 未装时的安装失败）

### 触发

用户反馈：`/plugin install harness-zh@my-cc-plugin` 报错 `Dependency "codex@openai-codex" is not installed`，要求用户先单独装 codex 才能装 harness。但 harness 自己已经有完整的 codex graceful-skip 通道（v0.1.27 引入 stage 3+4 pre-flight skip + `<KEY>.codex-skipped.json` marker + `/harness-zh:codex-catchup` 补跑），硬依赖与"codex 是可选增强"的设计意图直接冲突。

### 改

**`plugin.json` 摘掉硬依赖**

- 删除 `dependencies` 段（之前是 `[{ "name": "codex", "marketplace": "openai-codex", "version": "*" }]`）
- 影响：harness-zh 单独 `/plugin install` 不再报错；用户可以先用 harness，想要 stage 3+4 对抗式 review 再单独装 codex
- runtime 行为不变：`/harness-zh:run` stage 3 pre-flight 仍调 `check_codex_availability.sh`，不可用就走 skip + marker 路径

**`/harness-zh:init` 加 codex availability advisory（§A.4.d）**

- §A.4 之后、§A.5（BMad detection）之前插入一段 advisory 探测：调 `scripts/check_codex_availability.sh`，结果绑定到 `$CODEX_RESULT`
- §A.6 deployment summary 多一行 `codex (optional): <status>`：
  - `available — stage 3+4 will run normally`
  - `not installed — stage 3+4 will skip; install with /plugin marketplace add openai/codex-plugin-cc && /plugin install codex@openai-codex; then /harness-zh:codex-catchup`
- 探测**不阻 init**（codex 是 optional），只是首次装 harness 时让 solo-dev 一眼知道当前 codex 状态

**README + 顶层 versioning table 更新**

- README `### Prerequisites > #### 2. codex plugin` 标题加 `(optional — v0.1.28+)` + 改述（不再说"hard dependency blocks install"，改说"install works without it；skip+marker+catchup 路径处理 codex 缺席场景"）
- 顶层 versioning table 加 0.1.28 行；表格版本号 0.1.27 → 0.1.28

### 注意事项 / 后续

- marketplace.json + plugin.json 版本必须保持一致（v0.1.27 引入的 `release_check.sh` gate 会捕获 drift）
- 用户半路 init 现有项目 → §A.4.d advisory 也会跑（不止首次 install 场景）；想跳过可以未来加 `--skip-codex-probe` flag，但本版不实现
- `/harness-zh:codex-catchup` 命令、`check_codex_availability.sh` 脚本、`codex-skipped.json` marker 协议均**不变**

---

## v0.1.27 — 2026-05-09 — 工程化加固（codex 多轮 review 驱动）+ codex skip / catchup

### 触发

`/codex:adversarial-review` 在 v0.1.26 提交后跑了三轮，逐轮揭出工程化层面的问题：

- **Round 1 critical**：marketplace.json 版本（0.1.16）与 plugin.json（0.1.26）漂移；`/harness-zh:report-issue` 命令的 `argument-hint` frontmatter 是非法 YAML（两个相邻 flow sequence），命令可能根本装不上
- **Round 2 high**：`/harness-zh:update` 的 purge 实现是"对账整个 .claude/ 树"，会误删用户自定义 `.claude/commands/*.md` 与 personal helper 脚本（数据丢失风险）；CI 用 `KNOWN_STALE` 把多个测试静默 SKIP，新做的 schema 修改可能 silent 回归
- **新功能需求**：codex-in-cc 不可用（未装 / 配额耗尽 / 未登录）时，原协议是 halt + 等用户。改成显式跳过 stage 3+4 + 留 marker + `/harness-zh:codex-catchup` 后置补跑

### 改

**释放门禁**

- 新增 `scripts/release_check.sh`：两道闸门 — (1) marketplace.json 与 plugin.json 版本必须相等 (2) 6 个 `commands/*.md` frontmatter 必须能被 PyYAML 解析。任一失败 exit ≠ 0
- `commands/report-issue.md:3` 的 `argument-hint` 加单引号修复 YAML 解析失败
- `commands/init.md / run.md / run-test.md / update.md / upgrade-deferred-work.md / report-issue.md` 全部加 `allowed-tools` frontmatter；`update.md` / `upgrade-deferred-work.md` 补 `argument-hint`

**Manifest-based purge**（替换 v0.1.26 prototype 的 blanket diff 实现）

- `scripts/deploy_assets.sh` 每次部署后写 `.claude/harness/.deploy-manifest.txt`（本插件本次部署的文件清单）
- `DEPLOY_PURGE=1` 模式只 purge "出现在旧 manifest 但不在新 manifest" 的文件，每个删之前先备份到 `<file>.bak.<TS>`
- **从未进过 manifest 的文件永不动**：用户自定义命令 / 其他 plugin 文件 / personal helpers 都安全
- 安全网：deploy 有 FAILED → purge 整体跳过 + manifest 不被覆盖；新 manifest 为空 → 拒绝 purge；半路接入（旧项目无 manifest）→ 首次 PURGE 跳过 + 留 manifest 给以后用
- `deploy_assets.sh` 必需顶层文件（`architecture.md` / `answer-policy.md` / `changelog.md` / `test-stage-triggers.yaml`）missing 时不再静默跳过 — 通过 `deploy()` 内部的 FAILED++ 路径触发 exit 2

**Codex skip + catchup**（新功能）

- 新增 `scripts/check_codex_availability.sh`：cheap path probe，不调用 codex（不烧 quota），输出 JSON `{available, reason, binary_path, remediation}`
- 新增 `commands/codex-catchup.md`（`/harness-zh:codex-catchup`）：扫描 `_bmad-output/implementation-artifacts/*.codex-skipped.json` marker → 对每条 KEY 重跑 stage 3 + stage 4 → 归档为 `*.codex-skipped.resolved.json`
- `commands/run.md` 阶段 ③ 拆三段：
  - §③.0 pre-flight 探测（调 `check_codex_availability.sh`）
  - §③.1 skip 路径（不可用 → 写 `<KEY>.codex-skipped.json` + 显式 halt 模板风格通知 + 跳到 stage 5；触发条件 = pre-flight 命中 OR in-flight 关键词命中：`hit your limit` / `rate limit` / `usage limit` / `quota` / `not logged in` / `unauthorized` / `please log in` / `auth required`）
  - §③.2 主体（codex 可用时正常 spawn）
- `commands/run.md` 阶段 ④.0 pre-flight：检查 `<KEY>.codex-skipped.json` 是否存在；存在则 stage 4 整段跳过

**dedup + 工程清理**

- 抽 `scripts/discover_plugin_root.sh` + `scripts/deploy_assets.sh`：init / update / upgrade-deferred-work 三命令各自的 ~50 行复制粘贴块缩到 12 行 inline bootstrap + 调用共享脚本
- `scripts/harness_config.py` 加 `--get <field>` / `--config-path` CLI 模式；`read_harness_config.sh:read_harness_config_field` / `eval_test_stage_triggers.sh:read_project_field` / `check_test_harness_env.sh` 三处 inline awk parser shell-out 到 Python（保留 awk fallback 防 python3 缺失）
- 同时修 `_strip_yaml_scalar` 对 `'val' # comment` 形式的语义错误（v0.1.26 之前缺这一支处理）
- 抽 `scripts/deferred_work_schema_lib.sh`：`git-hooks/pre-commit` gate ② 与 `scripts/lint_deferred_work.sh` 共用同一份 schema regex SoT
- `harness-commit.py` + `harness-state.py` 全部 `open()` 加 `encoding="utf-8"`（CJK locale 安全）
- `harness-state.py:120` cwd 相对路径调用 → `Path(__file__).resolve().parent / "sprint-status.py"`

**测试 + CI**

- 新增 `scripts/retro_category_round_trip_test.sh`：5 fixture 集成测试，覆盖 retro_action_items category 字段的 writer→reader round-trip（防 writer 漏 `category:` 字段静默退化为 NOCAT WARN）
- 新增 `scripts/run_all_tests.sh`：中央 test runner，区分 PASS / FAIL / `KNOWN_STALE` SKIP
- 新增 `.github/workflows/ci.yml`：双 job
  - `source-tests` 跑 release_check + run_all_tests（10 个 source-tree 测试）
  - `bootstrap-tests` 用 mktemp + `deploy_assets.sh` + `install_git_hooks.sh` + 真 `_bmad-output/` seed 构造下游项目 fixture，跑 4 个 env-dependent 测试（`pre_commit_deferred_schema_test.sh` / `harness_commit_isolation_test.sh` / `simulate_clone_test.sh` / `run_retro_self_audit_test.sh`）
- bootstrap 这一道**当场抓到**了我自己 v0.1.27 改动里的一个 regression：pre-commit 的 `${VAR:-default}` fallback 因 default 含 `[0-9]{4}` 中的 `}` 被 bash 截断，regex 变成 `[0-9]{4--}` → legacy-inline-resolved fixture 静默 PASS（应 BLOCK）。不上 CI bootstrap 永远抓不到。改成显式 `if/else` 写法

**其它**

- 6 处 `bash` 脚本加 `set -o pipefail`；`read_harness_config.sh` 加 `set -o pipefail` 头
- 4 处 broken cross-reference（`run.md` / `run-test.md`）
- `plugin.json` 加 `"license": "UNLICENSED"`
- README 加 `(0.1.17–0.1.25 internal-only)` 跳号注解
- `pre_commit_deferred_schema_test.sh:16` worktree 兼容（`git rev-parse --git-path hooks/pre-commit`）

### 后续

- v0.2 候选：split harness-commit.py / harness-state.py god-object（1920 LOC / 870 LOC）
- 字段数三方对齐（architecture.md `16 字段` vs README `14 fields` vs template 注释头 `11 + 3 = 14`，实际数 19）
- README 加 troubleshooting / uninstall section

---

## v0.1.26 — 2026-05-09 — 新增 `/harness-zh:report-issue` 一键提 issue 通道；退役 `upstream-feedback.md`（Q4 第二次 supersession）

### 触发

solo-dev 反馈：v0.1.14 引入的 `upstream-feedback.md` 中转通道实际反馈到达率低 — 用户 review 文件 → 复制粘贴到 GitHub issue 创建页 → 手填 title / 标 label，5+ 步手工损耗，多数项目积累几条后就不提了。同时 plugin 缺乏"用户在使用过程中遇到 plugin 缺陷时一键反馈"的入口；halt 时只能在选项 1-5 里给出"撤回 / 续作 / 调查 / 重启 / 等修复"，没有"提 issue 让作者去修"这一档。

### 改

**新增直通管道：**

- `commands/report-issue.md` — 新 slash command `/harness-zh:report-issue`：
  - 解析 `--type bug|feature|halt|other` / `--story` / `--epic` / `--halt-stage` / `--halt-command` / `--halt-reason` 等 flag（缺什么用 `AskUserQuestion` 兜底）
  - 调 `collect_issue_context.sh` 拼好 issue body 给用户 review
  - `AskUserQuestion` 三档：Submit / Edit body first / Cancel
  - Submit 时 `gh auth status` preflight + `gh issue create --repo Niutie/my-cc-plugin --title "..." --body-file ... --label ...`
  - **halt 场景特殊行为**：提交成功后必须输出一段「临时绕过方案」（基于手里的 halt 现场给具体的 git / shell 指令），让用户不必等 plugin 修复就能继续推进项目
  - 失败兜底：gh 未装 / 未登录 / 提交失败时 emit 引导文字 + 手工 fallback（`pbcopy` + `open https://github.com/Niutie/my-cc-plugin/issues/new`）
- `scripts/collect_issue_context.sh` — best-effort 上下文采集器：
  - plugin 版本（先读 `.claude/harness/changelog.md` 顶部，缺则扫 `~/.claude/plugins/**/plugin.json` 取最高 semver）
  - 环境（OS / shell / `CLAUDE_PLUGIN_ROOT` 注入状态）
  - git 状态（branch / HEAD / dirty 行数 / 近 10 个 harness-asset commits / 近 5 个项目 commits）
  - sprint 状态（`sprint-status.py count` + `next`）
  - story 状态（如指定 `--story` 则 `harness-state.py $KEY`）
  - halt block（仅 `--halt-stage` 时拼）
  - `harness-project-config.yaml` fingerprint（仅 project_name / project_language / deferred_work_mode 三字段；privacy-conscious — 不抽路径或 org 字段）
  - 全程 best-effort，缺哪个采哪个；`yaml` / `git` / `python3` 任一缺失也能退化产出 markdown

**halt 模板植入：**

- `commands/run.md` §3 末尾的 canonical halt 模板新增**选项 6**："怀疑这是 plugin 缺陷？跑 /harness-zh:report-issue ..." — 与原有选项 0-5 并列
- `commands/run-test.md` / `commands/init.md` / `commands/update.md` / `commands/upgrade-deferred-work.md` 各自的短 halt 模板都加同一档新选项
- `commands/run.md` §2 主循环出口的"🎉 完成"报告后加一行 mild hint：跑下来如有不顺手 → 跑 `/harness-zh:report-issue`

**Q4 第二次 supersession — 退役 `upstream-feedback.md` 通道：**

- 删 `scripts/extract_harness_feedback.sh`（迁移工具，353 行）
- 删 `scripts/detect_harness_residue.sh`（残余检测器，155 行）
- 删 `templates/upstream-feedback.md.template`
- `prompt-suffixes/bmad-retrospective-suffix.md` 重写「retro action items 写入分流」段：
  - retro skill 不再分流；`category: dev` 与 `category: harness` 都写 `sprint-status.yaml.retro_action_items`
  - `category` 字段仅决定 pre-commit gate 行为：dev 阻 commit / harness 仅 stderr WARN + hint 跑 `/harness-zh:report-issue`
- `commands/init.md` §A.3.d 重写为**纯 advisory**：仅检测 sprint-status.yaml 内是否还有 v0.1.25 残余的 `category: harness` 条目；有则 emit hint 引导跑 `/harness-zh:report-issue`，**不**自动改 yaml、**不**调任何脚本。`HR_RESULT` 字段仍在 §A.6 报告中露出。
- `scripts/check_retro_action_items.sh` 对 `pending_harness > 0` 的 WARN 文本改为 hint `/harness-zh:report-issue`（不再 hint 已删的 `extract_harness_feedback.sh`）；`migrated-upstream` status enum 保留兼容（v0.1.14-0.1.25 残余视同 done，不阻不 WARN）
- `architecture.md` 〇.3 命令分工表加一行 `/harness-zh:report-issue`；§六 Q4 加 v0.1.26 supersession note；scripts 树状图 [Harness upstream-feedback 流] 一节改为 [Plugin issue 直通管道]

### 后续注意事项

- 用户首次跑 `/harness-zh:report-issue` 前需保证 `gh` CLI 已装 + `gh auth login` 完成；`gh-cli` 不像 BMad / codex 是硬依赖（plugin.json `dependencies` 不申明），保持轻量
- v0.1.14-0.1.25 期间项目侧落到磁盘的 `.claude/harness/upstream-feedback.md` 文件**不**主动删（用户私有数据；plugin 资产投递的 cmp/backup 路径里不包含此文件，`/harness-zh:update` 不会动）。用户可自行决定 archive / 删除 / 把里面剩余条目用 `/harness-zh:report-issue` 提为 issue 后再清理
- `migrated-upstream` 仍是合法 status enum 用于历史兼容；将来某个版本（v0.2+）可考虑硬移除 + 配套 migration 工具

---

## v0.1.17 – v0.1.25 — _未公开发布_

internal iteration only — squash-merged into v0.1.26 before marketplace publish；未单独打 marketplace tag、未单独投递 plugin store。版本号跳跃仅是内部迭代记账痕迹。

---

## v0.1.16 — 2026-05-07 — 修 codex adversarial review 在 v0.1.13 / v0.1.14 上发现的 3 处 control-flow / 一致性缺陷

### 触发

solo-dev 跑 `/codex:adversarial-review` 审 0.1.13 + 0.1.14 + 0.1.15 三个未 push commit。verdict = `needs-attention`，3 处缺陷可复现：

1. **[high] detector exit code 被吞** — `extract_harness_feedback.sh` 用 `$(... 2>/dev/null || true)` 包 detector 后再读 `$?`，`|| true` 让退出码恒为 0。`sprint-status.yaml` 缺失或 `retro_action_items` 块缺失时本应触发 `exit 2/3` 的路径被静默跳过，假报"已干净"。
2. **[high] upgrade-deferred-work B 档先 mv 后 cp 且 PLUGIN_ROOT 未定义** — `/harness-zh:upgrade-deferred-work` 选 B（archive+greenfield）时，文档先 `mv deferred-work.md` 到归档，再 `cp "$PLUGIN_ROOT/templates/..."` 回填新模板。但该文档未定义 `PLUGIN_ROOT` 探测逻辑（注释说"复用 update §1"但没原样列出），LLM 照搬时会因 `PLUGIN_ROOT` 空字符串导致 `cp` 失败 → 主账本 `deferred-work.md` 永久缺失。
3. **[medium] 迁移非事务化，部分失败会双追加** — `extract_harness_feedback.sh --apply` 先写 `upstream-feedback.md`，再改 `sprint-status.yaml`。若第二步失败，下次重跑 detector 仍认为同条目 unmigrated → 重复追加 UF。

### 修

**Fix #1**：`scripts/extract_harness_feedback.sh` detector 调用改用 `set +e` / `set -e` 块包，显式捕获真退出码。新增 `[ "$DETECT_EXIT" -ne 0 ]` 兜底分支处理意外退出码。fixture 测试覆盖 exit 0/2/3 三条路径。

**Fix #2**：`commands/upgrade-deferred-work.md` 选 B 改为安全六步：
1. 解析 `PLUGIN_ROOT`（同 update §1 探测：env var → cache/* → 任意 plugin.json）
2. 决定 `SOURCE_MODE`（plugin-template 优先；探测失败 → inline-fallback）
3. 算归档路径（防 collision；已存在则加时间戳后缀）
4. `mv deferred-work.md → archive`（不可逆动作）
5. 写新模板（cp 或 cat heredoc），**失败必 rollback** mv
6. 同步 `deferred_work_mode → strict`

inline fallback 模板内容直接写在步骤 5 heredoc 内（不再依赖文档别处的"参考"段；删除冗余尾注）。

**Fix #3**：`scripts/extract_harness_feedback.sh --apply` 重写为原子 + 幂等：
- 在 memory 里算好新 UF + 新 SS 内容，再走 `os.replace()` 原子写入（write `.tmp` + fsync + replace）
- 写入顺序：UF 先 / SS 后（SS-mutation 是 ack；crash 在中间不会 data loss，只可能 retry 后 dedup）
- 新增 `(epic, code)` dedup：扫现有 UF 文件中 `## From: <epic>` 段下的 `- **<code>**` bullet，已在的条目跳过 UF 追加（仍 mutate SS 翻状态）
- 异常路径清理 .tmp 残文件 + 提示用户 retry 安全

fixture 测试模拟 partial-failure（写完 UF 后回滚 SS）+ retry，验证：UF 不重复（grep -c 仍为 1）+ SS 重新翻 migrated-upstream。

### 后续注意事项

- Atomic write 在跨文件系统场景（如 `/tmp` 归档 vs 项目根 SS）会退化为 `EXDEV` — 当前实现 `.tmp` sibling 在同 fs 下，假设 SS / UF 同卷。如未来支持跨卷需改成"copy + rename"+"原 path unlink on success"。
- Fix #2 文档化的探测逻辑较长（~20 行 bash）— 后续如新增"投放空模板"路径（不止 deferred-work.md，可能 upstream-feedback.md 也需 greenfield 模式），考虑抽出 `scripts/locate_plugin_template.sh` 共享脚本。
- Codex review verdict `needs-attention` 已闭环；本 commit 后建议再跑一次 review 确认 fix 落地。

---

## v0.1.15 — 2026-05-07 — 命令 frontmatter `argument-hint` 字段：autocomplete 提示参数

### 触发

solo-dev 注意到其它 plugin（如 codex 的 `/codex:adversarial-review`）在 slash command autocomplete 菜单上显示参数提示（`[--wait|--background] [--base <ref>] ...`），harness-zh 的 5 条命令都没显示。Claude Code slash command frontmatter 支持 `argument-hint` 字段（man-page 风格 — 方括号可选 / 竖线互斥 / 尖括号占位符），加上即可。

### 修

| 命令 | argument-hint |
|---|---|
| `/harness-zh:run` | `[--story [<key>] \| --epic [<num>] \| --continue \| --dry-run]` |
| `/harness-zh:run-test` | `--story <key>` |
| `/harness-zh:init` | `[--dry-run \| --force \| --merge]` |
| `/harness-zh:update` | (无参数；省略 hint) |
| `/harness-zh:upgrade-deferred-work` | (无参数；省略 hint) |

仅改 frontmatter，不动命令正文 / 任何运行逻辑。

### 后续注意事项

无。后续新增命令记得带 `argument-hint`（无参数时省略字段，不写空字符串以免 autocomplete 显示空方框）。

---

## v0.1.14 — 2026-05-07 — retro action items category:harness 与 sprint-status 解耦 → upstream-feedback.md

### 触发

epic retro 产出的 action items 已经按 `category` 字段分流（`dev` / `harness`），`check_retro_action_items.sh` (pre-commit gate ①) 也按 category 做行为分流（dev 阻 commit，harness 仅 WARN）。但**物理位置**还都在 `_bmad-output/implementation-artifacts/sprint-status.yaml.retro_action_items`。从 plugin 用户视角：

- sprint-status.yaml 是**项目侧 artifact**（用户的项目 git 历史里），里面躺着 plugin 维护方的债（`category: harness` 那些）
- 用户感觉项目背着 plugin 自己的待办，污染 retro 视图
- harness 类条目对项目用户没有 actionable 意义（用户不可能也不该改 plugin 源码），但 `check_retro_action_items.sh` 还会反复 WARN 提示它们 pending

需要把 harness 类彻底搬出 sprint-status，落到一个独立的、专给 plugin 用户用来汇总后提 GitHub issue 的文件。

### 修

**新增 `templates/upstream-feedback.md.template`** — markdown 文件，header 含用户工作流（review → 复制提 issue → 翻 status 留 audit）+ schema 说明（每条目格式 + 5-值 status enum）。

**新增 `scripts/detect_harness_residue.sh`** — bash + python3 内联，扫 sprint-status.yaml.retro_action_items 块，找未迁移（即 status != `migrated-upstream`）的 `category: harness` 条目。stdout 单行 JSON `{count, items[]}`，含每条的 epic / code / status / inline comment（description）/ chore_spec。exit 0 健康 / 2 sprint-status 缺 / 3 retro 块缺。

**新增 `scripts/extract_harness_feedback.sh`** — 迁移工具，`--dry-run`（默认）print 预览，`--apply`：
1. bootstrap upstream-feedback.md（不存在时从 plugin templates/ 投放，fallback 内嵌 minimal header）
2. 备份 sprint-status.yaml → `.bak.<timestamp>`
3. 把 harness 条目按 epic 分组追加到 upstream-feedback.md
4. python state-machine 重写 sprint-status.yaml：把被迁条目的 `<CODE>: <status>` 行的 status 翻 `migrated-upstream`（**不**删行，保留 audit；用户可手工清掉 commented block）

**`scripts/check_retro_action_items.sh` enum 扩展** — `migrated-upstream` 加入合法 status enum；不再触发 unknown-status WARN。

**`prompt-suffixes/bmad-retrospective-suffix.md` 新增 §"retro action items 写入分流"** — 强制 retro skill 区分 `category: dev`（写 sprint-status，行为同前）vs `category: harness`（**禁止**写 sprint-status，**改写** upstream-feedback.md）。包含写入 schema、文件 bootstrap 路径、历史数据兼容指引。

**`commands/init.md` 扩展 §A.3.d** — sprint-status.yaml 存在时跑 detect_harness_residue.sh，按 count 分支：
- `count = 0` 或 sprint-status 缺 / retro 块缺 → silent / skip
- `count > 0` → emit 现状 + dry-run 预览 + AskUserQuestion 二选一：
  - **A) Migrate 现在**（推荐）— 跑 `extract_harness_feedback.sh --apply`
  - **B) 跳过** — 提示后续手工跑

§A.6 部署统计新增 `harness-residue: $HR_RESULT` 行。

### 后续注意事项

- 迁移行为是**保留式**（status 翻 `migrated-upstream`，不删行）。用户如果想完全清理 sprint-status，需手工删除 `migrated-upstream` 状态的整段（每段 4 行：CODE: status / category / chore_spec / 空行间隔）。后续可补一个 `--purge` 模式但目前不做（保留 = 安全）。
- 没改 `sprint-status.py` 渲染逻辑 — 不知道它是否会显式列 `migrated-upstream` 状态条目；如发现噪音再补 filter。
- 项目侧的"未迁残余"WARN 路径：`check_retro_action_items.sh` 看到 pending+harness 时仍 WARN（提示"快跑 extract"）；solo-dev 选择 init §A.3.d 跳过的话每次 commit 都会看到这条 WARN，是预期行为（提醒未完事）。
- 提 issue 路径目前是手工（用户 review upstream-feedback.md 后复制粘贴）。后续可补一个 `/harness-zh:export-feedback` 命令一键打包成可提 issue 的 markdown 段，但 MVP 不做。

---

## v0.1.13 — 2026-05-07 — 半路接入项目时 deferred-work.md schema 检测 + 三档迁移

### 触发

`/harness-zh:init` 假定 deferred-work.md 要么不存在（bootstrap 空模板）、要么 100% schema v1 conformant。半路接入既有项目（项目里已有大段 legacy deferred-work.md — 无 4-tag 头 / 含 inline `Resolved by Story X.Y` 后缀 / 含 `FU-RETRO-*` 命名空间）时这两个假设都不成立。具体伤害：

- pre-commit gate ② 只扫新增行，历史 legacy 条目本身**不**阻 commit — 但 dev / review / spec-author agent 在 deferred-work.md 上下文里 mimic 周围 legacy 格式写新条目时会被 gate 拒
- `grep_deferred_buckets.sh` / `grep_deferred_status.sh` / `grep_pending_deferred_for_story.sh` 三脚本只识 v1 4-tag 行，对 legacy 条目盲；§1 总账数据失真；dev agent 漏 cross-story trigger surface

不能强制要求半路接入用户先还历史债（违背"装插件就能用"的接入意图），也不能默默忽略（数据失真会复利累积）。

### 修

**新增 `scripts/detect_deferred_work_schema.sh`** — bash 入口 + python3 内联，扫 deferred-work.md 算四类计数（FU 总数 / v1 4-tag 已标 / legacy 4-tag 缺失 / legacy inline 后缀 / FU-RETRO-* 命名空间）+ v1_pct，分类成 4 档：`pristine`（无 FU）/ `v1_clean`（≥95% v1）/ `mixed`（部分 v1）/ `legacy`（0% v1）。stdout 单行 JSON，exit 0 健康路径 / 2 文件缺失。

**`templates/harness-project-config.yaml.template` 新增字段** — 顶层 `deferred_work_mode: 'strict'`（默认）；可切 `'advisory'` 表示与历史 legacy 条目共存，§1 总账按 v1-tagged 子集口径解读。pre-commit gate ② 行为不受 mode 影响（永远只校验新增行）。

**`commands/init.md` 扩展 §A.3.c** — 仅当 `DW_BOOTSTRAPPED=0`（文件 pre-existed）时进，跑 detector，按 classification 分支：
- `pristine` / `v1_clean` → silent OK，不询问
- `mixed` / `legacy` → emit 现状报告 + AskUserQuestion 三选一：
  - **A) Advisory 共存**（推荐）— 历史不动，sed yaml 设 `deferred_work_mode: 'advisory'`
  - **B) Archive + greenfield** — `mv deferred-work.md deferred-work.legacy-pre-schema-v1.md`，从 plugin 模板重新 bootstrap；mode 保持 strict
  - **C) Backfill 手工指南** — 不改文件，emit schema §5 backfill 路径；solo-dev 自己用 LLM 单批改写后重测
- `§A.6` 部署统计新增 `deferred_work_mode: ${DW_MODE_RESULT}` 行

**新增 `commands/upgrade-deferred-work.md`** — 事后入口，跑同款 detector + 三档交互。供 solo-dev 在 init 时选 advisory、后来想切回 strict、或事后手工 backfill 完想复测的场景；对 `pristine` / `v1_clean` + `mode=advisory` 自动提示切回 strict（mode 漂回路径）。

### 后续注意事项

- 本 commit **未**实现机器自动 Pass 1 backfill（schema §5 描述的 ~80% regex 抽取转换）。Backfill 仍是手工 LLM 单批 + 人工 Pass 2 兜底路径。后续 v0.2+ 可补一个 `scripts/backfill_deferred_pass1.py` 把 schema §5 Pass 1 逻辑落地，`/harness-zh:upgrade-deferred-work` 选项 C 升级为半自动。
- `grep_deferred_buckets.sh` / `grep_deferred_status.sh` / `grep_pending_deferred_for_story.sh` 当前**不**感知 mode；跑 advisory 模式时三脚本仍按 v1 子集输出，无 WARN 提示"还有 K 条 legacy 条目未计入"。这是 known gap；solo-dev 自己在脑里把"§1 总账"理解为子集就够，正式补 WARN 是 v0.2+ 的小品改。
- detector 的 `v1_pct >= 0.95` 阈值是经验值（容忍 5% 单条遗漏），如发现真实项目里 1-2 条 typo 反复触发交互可调到 0.9。

---

## v0.1.12 — 2026-05-07 — harness-commit.py / harness-state.py CJK 路径 quotepath + utf-8 decode-safe（i18n 续修）

### 触发

solo-dev 在 `~/HaiAn MCTS` 升级到 v0.1.11（CJK story key regex 修好）后跑 `/harness-zh:run`，stage 1 commit 仍 halt：

```
STATUS=halt
REASON=non-artifact path in stage 1 which forbids project code
FORBIDDEN="_bmad-output/implementation-artifacts/1-1-\345\220\216\347\253\257\345\267\245\347\250\213\350\204\232\346\211\213\346\236\266\344\270\216\345\205\254\345\205\261\345\237\272\347\241\200\350\256\276\346\226\275.md"
```

### 根因

两个独立 i18n bug，叠加发作：

1. **`git status --porcelain` / `git diff --stat` / `git ls-files` 默认 quotepath=true** — 输出对非 ASCII 路径做 C-style octal 转义并加双引号包裹（`"_bmad-output/.../1-1-\345\220..."`）。harness-commit.py 的 `classify()` 把这种带引号 + 转义的 path 拿去匹配 `<KEY>.md` artifact pattern，全数 miss，故 stage 1 把 story md 误判为"项目代码"（黑名单）→ halt。harness-state.py 三处 `git status --porcelain` + 一处 `git diff --stat` 同样路径数据全部受污染，影响 `compute_state` 的 worktree_clean / 落地清单分组 / resume prompt artifact 计数。

2. **`subprocess.run(..., text=True)` 默认 utf-8 strict 解码** — `git diff --cached --stat` 把长文件名按列宽截断展示（`...3-2-用户管理-rbac... | 12 +-`），可能在 CJK 多字节序列中段切断。strict 解码遇到孤立首字节抛 `UnicodeDecodeError`，stage 1 在 sanity-check 段崩。

CJK story key 项目（v0.1.11 修好后才暴露，因为之前 sprint-status.py 直接过滤掉看不到 story）必踩；ASCII 项目（如 Aegis）从未遇到。

### 修

集中到 `run()` helper（`harness-commit.py:1234` + `harness-state.py:79`），双 fix 一并注入：

```python
def run(cmd):
    if cmd and cmd[0] == "git" and (len(cmd) < 3 or cmd[1] != "-c" or not cmd[2].startswith("core.quotepath")):
        cmd = ["git", "-c", "core.quotepath=false"] + list(cmd[1:])
    return subprocess.run(cmd, capture_output=True, text=True, errors="replace", check=False)
```

- (a) 幂等检测后 `-c core.quotepath=false` 注入；所有 git 子调用统吃（status / diff / ls-files / log / rev-parse 全部）
- (b) `errors="replace"` 让 stat 截断的半个 UTF-8 字节降级成 U+FFFD 替换符，不阻流；stat 输出本就是人类摘要，replacement char 无害

`git-hooks/pre-commit` 同时加 `GIT="git -c core.quotepath=false"` 别名，gate ① / ② 防御性挂上（当前 trigger 都是 ASCII 不直接出问题，但任何未来 CJK 命名的 retro 文件 `4-X-中文复盘.md` 会立即踩坑——零成本补丁）。

附带 ship `templates/deferred-work.md.template` + init §A.3.b 投放——`_bmad-output/implementation-artifacts/` 父目录存在但 `deferred-work.md` 不存在时从 template cp 一份。消除 main agent 凭印象造非 schema-v1 placeholder 被 gate ② 拒的整类问题（典型症状：用 `[severity:medium]` 这种废弃 tag）。

### 验证

`run()` helper 单测：注入 git 子调用 + 不重复注入已设的 `-c core.quotepath=...` + 不动 non-git 命令；`errors='replace'` 实际下沉到 subprocess kwargs。

```
PASS: quotepath injection works for git, idempotent, skips non-git
PASS: run() now passes errors=replace + quotepath
```

CJK 路径 stage 1 实跑（在 HaiAn MCTS 项目 hotfix 版上验证过）：commit 通过、artifact 正确分类、stat 截断不再崩。

### 注意

- 这是 v0.1.11 i18n 修复的续集——sprint-status 解 CJK key 后，下游 git path I/O 是第二层雷。已审计 plugin 内全部 `subprocess.run(["git", ...])` 调用（harness-commit.py / harness-state.py 各一处 helper 集中托底；harness_config.py、sprint-status.py 等其他脚本不直接 shell out 到 git，无关）。短期内应该排完了。
- `git-hooks/pre-commit` 的 `GIT="git -c ..."` 是 bash 字符串展开模式，不是 array — 当前所有调用都是裸的 `$GIT diff ...` 形式，无 quoting 边界问题；如未来加更复杂 hook gate 用到含空格参数，记得切 array `GIT=(git -c core.quotepath=false)` + `"${GIT[@]}"`。
- 升级后请检查项目侧 `.claude/harness/scripts/` 是否有手工 hotfix（`.claude/` 通常 gitignored）；`/harness-zh:update` 会备份成 `.bak.<TS>` 再覆盖，diff 确认 plugin 新版语义覆盖了 hotfix 之后再清 .bak。

Bump 0.1.11 → 0.1.12。

---

## v0.1.11 — 2026-05-07 — sprint-status.py CJK story key 解析（i18n 真 bug 修复）

### 触发

solo-dev 在 `~/HaiAn MCTS` 跑 `/harness-zh:run --epic 1`，启动时 `python3 sprint-status.py count` 返回 `0/0`、`next` 退出 1，但 `_bmad-output/implementation-artifacts/sprint-status.yaml` 实际有 80+ 条 backlog story。

### 根因

`sprint-status.py:61` 的 `STORY_KEY_RE` 正则 `^\s+([A-Za-z0-9_\-]+):\s*(\S+)\s*(?:#.*)?$` 写死 ASCII 字符集，但 BMad 中文模式（用户配置 `communication_language: Chinese / document_output_language: Chinese`）产出的 story key 全是 CJK 短语：

```yaml
development_status:
  epic-1: backlog
  1-1-后端工程脚手架与公共基础设施: backlog        ← 不匹配 ASCII regex
  1-2-前端工程脚手架-主题-token-与全局布局: backlog ← 同上
  ...
```

整个 80+ 条 story 被静默过滤，count→0/0 / next→exit1 / epic-of/find-by-status 等所有 sprint-status.py 命令链路全失效。

`harness-state.py` 通过 `python3 sprint-status.py status <key>` shell out 读状态，连带受影响。`harness-commit.py` 等其他脚本用 `re.escape(key)` 处理 key，无 ASCII 假设，未受影响。

### 修

`scripts/sprint-status.py:61` 把 `[A-Za-z0-9_\-]+` 替换成 `[^\s:#]+`（接受任何非空白/非冒号/非注释起点字符 — yaml 语法本就禁止 unquoted mapping key 含这三类，CJK / accents / 任何 Unicode 自动通过）：

```python
STORY_KEY_RE = re.compile(r"^\s+([^\s:#]+):\s*(\S+)\s*(?:#.*)?$")
```

加注释解释为什么用否定字符类（yaml 语法约束 + i18n 友好）。整个 regex 仍只在 `development_status:` 块内匹配（`_iter_dev_status` 的 `in_block` 状态机不变），不会误吃 yaml 其他段（如 `retro_action_items.<code>.status`）。

### 验证

复制修过的脚本到 HaiAn MCTS 项目侧 `.claude/harness/scripts/sprint-status.py`，重跑：

| 命令 | 修前 | 修后 |
|---|---|---|
| `count` | `0/0`（全过滤） | `62/62` ✓ |
| `next` | exit 1 | `1-1-后端工程脚手架与公共基础设施` exit 0 ✓ |
| `epic-of <CJK key>` | `key 不是合法 story key` | `1` ✓ |

### 注意

这是 harness 第一个 i18n 真 bug。原 Aegis 项目用英文 story key（`5-9-forensic-evidence-destroy-workflow-dual-control` 这种），从未踩过这个坑。BMad 中文产出场景属于 plugin 化后扩大用户群带来的覆盖面变化，未来类似 ASCII 假设需逐个排雷（已审计 harness-commit.py / harness-state.py 无此问题；其他 .sh / .py 脚本的 regex 多数针对 chore filename / action item code 等 design-by-letter 场景，非 user-data，无需修）。

Bump 0.1.10 → 0.1.11。

---

## v0.1.10 — 2026-05-06 — Orphaned cache 过滤 + §A.5 单一权威源化（修 LLM hallucinate "需要 split form"）

### 触发

solo-dev 在 `~/HaiAn MCTS`（prd.md ✓ + architecture.md 单文件 ✓ + sprint-status.yaml ✓）跑 v0.1.9 `/harness-zh:init`，**直接跑 helper 脚本** `bash run_sprint_init_check_prereq.sh` 输出 `all_present: true exit 0`，但 LLM **没真跑 helper**，自己按 §A.5 inline bash 字面意义 + §A.7 文案历史模式 hallucinate "需要 split 成 architecture/tech-stack.md + repo-structure.md"，错误进 BMAD_READY=0 早结束。

同时报告中提到：§A.0 plugin 路径探测命中了 orphaned 0.1.2 缓存目录（带 `.orphaned_at` marker），LLM 从 stale 副本部署了 0.1.2 内容 — 需要手动切到 0.1.9 活跃路径。

### 根因

1. **§A.0 探测漏洞**：`find` + `plugin.json` 扫描没有过滤 Claude Code 在版本切换时留下的 `.orphaned_at` 标记目录，"命中即用"会拿到 stale 内容
2. **§A.5 双源结构**：表格 + inline bash 同时存在，LLM 倾向于按"自己理解"判断而不实际执行 bash → 字面读了"3 必需 + 1 可选"但 hallucinate 出"sharded form 是真正的 well-known"

### 修

#### §A.0 加 orphaned 过滤

`commands/init.md` §A.0 plugin 路径探测两处（cache 优先 + fallback）都加 `[ -f "$candidate/.orphaned_at" ] && continue`，跳过 stale 副本。Cache 目录可能同时存在多个版本（如 0.1.0 + 0.1.2 + 0.1.7 + 0.1.9），其中只有最新一个无 marker；探测器现在自动跳过历史版本。

#### §A.5 重构为"helper 是单一权威源"

之前 §A.5 既有"接受形式"表格又有 inline bash detection — LLM 容易"演奏"bash（按语义分析而不实际跑）。改成：

- §A.5 顶部明确 **"调 helper 脚本，按 exit code + JSON 决定流程"**
- 删 inline bash detection（不再是"参考实现"，避免 LLM 误用）
- 表格降级为"供理解的 reference"，明确 **"绝对不要用此表自己重写检测，调 helper 即可"**
- 加 HELPER_EXIT → BMAD_READY 映射表（0/2/3/其他）
- §A.7 早结束文案改成 `$HELPER_GUIDANCE`（直接贴 helper 的 stderr 引导段），不再重写

### 注意

- helper 脚本 `run_sprint_init_check_prereq.sh` 本身从 v0.1.8 起就 dual-form 正确；v0.1.10 是把 init.md §A.5 / §A.7 也对齐到"helper 唯一权威"模型，避免 LLM 绕过 helper 自己 hallucinate
- HaiAn MCTS 实测 helper 输出：`{"all_present": true, "missing_planning": [], "missing_sprint_status": false, "optional_missing": ["product-brief*.md (可选 — 缺则字段 1/15 从 prd.md 兜底)"]}` exit 0 — 应该进 §0+ 字段提取（product-brief 缺仅 WARN）

---

## v0.1.9 — 2026-05-06 — 跨整个 plugin tree 全量审计 dual-form (sharded / 单文件) 兼容性

### 触发

solo-dev 提醒"prd / ux-design / architecture 都存在分片和不分片，都兼容了吗"。v0.1.3-v0.1.8 已修 §A.5 detection + §2 字段表 + helper script，但全量审计发现还有几处遗漏。

### 全量审计结果

| 文件 | 引用 BMad sharded 路径？ | 修法 |
|---|---|---|
| `commands/init.md` §A.5 | ✓ 已 dual-form（v0.1.3-v0.1.8） | — |
| `commands/init.md` §2 字段表 | ✓ 已 dual-form（前 6 行；后续行 LLM 按表前置说明 fallback） | — |
| `scripts/run_sprint_init_check_prereq.sh` | ✓ 已 dual-form（v0.1.8） | — |
| `architecture.md` §十一 (plugin 设计文档) | ✗ MUST-EXIST 表 + 字段 mapping 表都写 sharded 形式为唯一 | **修：表格扩成 dual-form；加 ux-design / epics 未引用的说明段** |
| `scripts/run_retro_self_audit.sh` | ✗ 6 处 hardcode sharded 子文件路径（A5/A8/B4/B9/C2/C6） | **修：加 `find_bmad_doc` helper + 6 处替换** |
| `scripts/run_sprint_init_test.sh` | ✗ test fixture 用 sharded + assert product-brief MUST-EXIST | 暂留（脚本是 self-test，用户不跑；下版本统一更新） |
| `prompt-templates/data-visibility-review-template.md` | ⚠️ 引用 sharded 子文件 | 暂留（template 是项目特定，clone 时 solo-dev 自决） |

### ux-design 和 epics

`grep -r 'ux-design\|epics'` 在 plugin 任何运行时文件（commands/scripts/prompt-suffixes/templates）**均无命中**。harness-zh 当前不读 ux-design / epics 任何形式（信息从 sprint-status.yaml + prd.md + architecture.md 间接获取）。所以"兼容 vs 不兼容"对 ux-design / epics 无意义。

将来若加 hard ref（比如 story creation 注入 UX 上下文），需同步在 §A.5 加可选检测 + §2 加字段映射 + 用 `find_bmad_doc` 风格 helper。本版只在 architecture.md §十一 加说明段记录这个决策。

### 修

| 位置 | 改动 |
|---|---|
| `architecture.md` §十一 prereq gate 表 | 4 行 hardcoded MUST-EXIST → 4 行概念产物（必需/可选 + 单文件/sharded 接受形式） |
| `architecture.md` §十一 14 字段 mapping 表 | source 列加"或 architecture.md §section"形式作单文件 channel；加表头说明 |
| `architecture.md` §十一 加说明段 | ux-design / epics 当前未引用；如未来加引用需走同样的 dual-form pattern |
| `scripts/run_retro_self_audit.sh` | 加 `find_bmad_doc` helper（顶部，sharded → 单文件 fallback 的通用解析器）；6 处 check 函数（check_A5 / A8 / B4 / B9 / C2 / C6）替换 hardcode 路径为 helper 调用 |

### 注意

- `find_bmad_doc` 单文件回退是近似（grep 跨整个父文件而非仅章节），但 retro audit grep 模式都很特异（"NFR52 baseline" / "RBAC 业务层数据可见性收敛 pattern" 等），跨章节假阳性风险低
- `run_retro_self_audit.sh` 头部 banner 已标 PROJECT-SPECIFIC（A1..C12 是 Aegis 实际 retro action items），新项目本就要重写 check 函数体；本版只是把"如果你保留这套 scaffolding 但项目用单文件 BMad"场景从 silent 失效升级为正确兼容

---

## v0.1.8 — 2026-05-06 — product-brief 降级可选 + 单文件 architecture.md 表述清晰化

### 触发

solo-dev 在 `~/HaiAn MCTS`（已跑过 BMad，有 prd.md + architecture.md 单文件 + sprint-status.yaml）跑 `/harness-zh:init`，被错报"BMad 未齐"早结束：

1. **product-brief.md 误判**：项目没跑过 `/bmad-product-brief`（BMad 上游 product-brief 本就是可选环节），但我把它列为 MUST-EXIST hard fail，导致 BMAD_READY=0
2. **architecture.md 单文件 LLM 误读**：spec 里写"单文件或 sharded 都接受"，但 LLM 仍报告"需要 split form" —— spec 表述偏 sharded 形式作为"主选"，单文件作为"fallback"，措辞误导

### 修

#### product-brief 降级为可选

`commands/init.md` §A.5 + `scripts/run_sprint_init_check_prereq.sh`：

- product-brief 从 MUST-EXIST 移到 NICE-TO-HAVE 类别
- 缺失只进 `OPTIONAL_MISSING` 数组（WARN 不 fail），不影响 BMAD_READY
- helper JSON 输出加 `optional_missing` 字段
- §A.7 早结束文案分两段：【必需缺失】（阻流）+【可选缺失】（仅信息）
- §2 字段 1（project_display_name）已有"product-brief.md 或 prd.md"双源，缺 product-brief 自然 fallback 到 prd.md 提取项目名

#### 单文件 vs sharded 表述对等

`commands/init.md` §A.5 表 + §2 字段表前置说明：

- 明确写 "**单文件 / sharded 是 BMad 上游的两种合法布局**"（不是"主选/次选"）
- §2 表前置说明加粗 "**两种形式都是一等公民，没有'主选'和'次选'之分**"
- 单文件读取协议：用 Read 读全文按章节标题（"Tech Stack" / "Repo Structure" / "NFRs" / "i18n" / "Proxy" / "Testing Strategy"）grep 段落
- BMad 默认产单文件（不跑 `/bmad-shard-doc` 就一直是单文件） — 这是 majority case，要求 split 等于强迫用户额外动作

### 注意

升到 v0.1.8 后跑 init 在 `~/HaiAn MCTS` 应该能进 §0+ 字段提取（3 必需都齐：prd ✓ architecture ✓ sprint-status ✓；product-brief 缺会 WARN 但不阻）。

---

## v0.1.7 — 2026-05-06 — §A.4 git hook 安装加非 git 仓库自适应（AskUserQuestion 半自动 init）

### 触发

solo-dev 在 `~/plugin-test`（非 git 目录）跑 `/harness-zh:init`，§A.4 install_git_hooks.sh 退出 128 (fatal: not a git repository)，被 LLM 智能降级为 WARN 通过。但 solo-dev 反馈"是不是也需要自动帮忙 init 一下"。

### 设计权衡

`git init` 完全无脑自动有 4 类 case 需要处理：

| 场景 | 自动 init 是否安全 |
|---|---|
| 已在 git 仓库（含 parent 有 .git/ 的子目录） | N/A — 不该 init |
| 干净空目录 / 全新项目 | ✓ 合理 |
| solo-dev 错进了 scratch 目录 | ✗ 不该悄悄 init |
| 嵌套 — parent 已是 git 仓库 | ✗ 嵌套 repo 是 anti-pattern |

直接 silent auto-init blast radius 不为零（场景 3、4），不能这么做。

### 修

`commands/init.md` §A.4 重构成 3 个分支：

- **§A.4.a** `git rev-parse --is-inside-work-tree` 退出 0（已在 git 工作树）→ 直接装 hook（与 v0.1.6 行为相同）
- **§A.4.b** 退出非 0（不在任何 git 仓库内）→ 用 `AskUserQuestion` 询问 solo-dev：
  - 选 Yes → `git init` + 装 hook
  - 选 No → WARN 跳过，提示"手工 git init 后跑 install_git_hooks.sh"
- **§A.4.c** paranoia 防护：嵌套 repo 触发不该出现的状态时 halt

### 注意

- `git rev-parse --is-inside-work-tree` 检测同时覆盖 "当前目录是 repo 根" + "当前目录是 repo 子目录"；不需要单独 check parent
- AskUserQuestion 是 LLM 调用的 tool，markdown command 直接 instruct LLM 调用即可（不需要 interactive shell）
- 选 No 时退出码 0（成功），仅 WARN — 与现有"hook 装失败不阻断主流程"原则一致

---

## v0.1.6 — 2026-05-06 — BMad 安装文档基于实测更新（5 模块 + 66 skills + 4 输出目录）

### 触发

solo-dev 在 `~/HaiAn MCTS` 跑了一遍 `npx bmad-method install` 把实际交互流程贴回来。对照之前的 README + helper 文案，发现几处不准：

1. **模块数从 4 改 5** — agent 调研漏了 `BMad Core` 模块（v6.6.0），它跟 BMM 是分开的两个模块（`_bmad/core/config.yaml` + `_bmad/bmm/config.yaml`）。`--modules bmm,bmb,tea,cis` 漏 core，应该是 `core,bmm,bmb,cis,tea`。
2. **Skills 数从"~30"改"~66"** — 实测 `claude-code configured: 66 skills → .claude/skills`。
3. **输出目录有 4 个**（不是 2 个） — installer 实际创建：
   - `_bmad-output/planning-artifacts/`
   - `_bmad-output/implementation-artifacts/`
   - `_bmad-output/test-artifacts/`（TEA 模块产物落点 — 之前没提）
   - `docs/`（project knowledge）
4. **legacy 提醒** — installer 检测旧 `~/.codex/prompts/bmad-*.md` 并打印 `rm -rf` 清理命令；README 加一段说明。
5. **模块版本号** — README 里加版本快照（BMM v6.6.0 / BMB v1.7.0 / CIS v0.2.0（早期）/ TEA v1.15.1）。
6. **non-interactive 安装命令** — `--directory` + `--yes` flag 加上才能跑 CI 模式。

### 修

| 位置 | 改动 |
|---|---|
| `README.md` BMad 段模块表 | 4 → 5 模块；加 BMad Core 行（v6.6.0）；CIS 标早期版本 v0.2 |
| `README.md` install 段 | 重写：重点放在**交互式安装的提示与默认回答对照表**（用户实测的 8 个交互 prompt 逐条列出推荐回答）；非交互式版降级为附加的"一键脚本"（CI 用）|
| `README.md` 删 legacy 清理段 | 老版 BMad 残留是 BMad installer 自己提示用户清理的事，与 harness-zh 无关，删 |
| `commands/init.md` §A.7 早结束文案 | install 命令同步：`npx bmad-method install` 主推；非交互一键脚本作 alt |
| `scripts/run_sprint_init_check_prereq.sh` stderr footer | 同上 |

### 注意

- 交互安装时**必须选 Claude Code 作为 integration**，否则 skills 不会写到 `.claude/skills/`，harness-zh 后续 `/bmad-*` 命令调度会失败
- CIS v0.2.0 是 early 版本（README 标"early"），ABI 可能未稳定；harness-zh 当前不依赖 CIS 命令（主要 brainstorming / 设计思维类，非 sprint loop 必需），降级为 Recommended 而非 Required

---

## v0.1.5 — 2026-05-06 — 删除多余的 `/bmad:workflow-init` 引导

### 触发

solo-dev 质疑 v0.1.3 / v0.1.4 文案里 "首次装完 BMad 还要跑 `/bmad:workflow-init` 来初始化 `_bmad/` 配置目录"这句话的必要性。

### 根因

v0.1.3 调研时 agent 看到 `/bmad:workflow-init` 命令描述写"executing Workflow Init command to initialize BMAD Method in the current project"，**字面**理解为"装完后首次必跑"。但实际核实（Aegis 项目侧 `_bmad/bmm/config.yaml` 头部注释 "Generated by BMAD installer / Version: 6.6.0 / Date: ..."）：

- `_bmad/` 配置目录是 **`npx bmad-method install` 自己生成的**（installer 内部脚本写）
- Aegis 没单独跑过 `/bmad:workflow-init`，BMad 命令照常工作
- `/bmad:workflow-init` 这个命令大概是给"项目已有 BMad skills 但缺 `_bmad/` 配置"的特殊场景用（如 clone 了别人项目但没 install 过），**不是**标准流程必要步骤

### 修

| 位置 | 改动 |
|---|---|
| `commands/init.md` §A.7 早结束文案 | 删 `/bmad:workflow-init` 行；改成"installer 会自动建 _bmad/ 配置目录，无需额外 init 步骤" |
| `scripts/run_sprint_init_check_prereq.sh` stderr footer | 同上 |
| `README.md` BMad install 段 | 删 workflow-init 子节；明确 installer 自动建配置 |

### 注意

如果 solo-dev 实际遇到 "BMad not initialized" 类错误（罕见 — 通常只在 clone/copy 项目但没 install 时），手动跑 `/bmad:workflow-init` 仍是有效兜底；但**不是**标准首次流程。

---

## v0.1.4 — 2026-05-06 — BMad 命令名改回 hyphen 形式（修 v0.1.3 过激改动）

### 触发

solo-dev 反馈 v0.1.3 把所有 BMad 命令改成 colon 形式（`/bmad:prd` 等）"好像不对" —— 实际 hyphen 形式（`/bmad-create-prd`）和 colon 形式（`/bmad:prd`）在用户环境**都存在且都可用**，他**通常用 hyphen**。

### 根因

v0.1.3 调研时 agent 报告 "上游用纯冒号"，但只看了 BMad 上游 README 的 docs 描述，没核实**实际装到本地后的命令注册**。两形式同时存在的实情：

- **hyphen 形式**（`/bmad-<name>`）= 直接对应 `.claude/skills/bmad-<name>/` 的 skill 名（`npx bmad-method install --tools claude-code` 写的就是这种）
- **colon 形式**（`/bmad:<name>`）= BMad workflow 别名 / namespace 命令；多数 PM 命令同时注册两种
- 部分命令名形式不同（`/bmad-create-prd` vs `/bmad:prd`、`/bmad-create-architecture` vs `/bmad:architecture` —— hyphen 带 "create-" 前缀，colon 没有）
- 较新 / meta 命令（`/bmad:workflow-init`、`/bmad:research`、`/bmad:tech-spec`、`/bmad:brainstorm`、`/bmad:create-workflow` 等）**仅** colon 形式

### 修

| 位置 | 改动 |
|---|---|
| `commands/init.md` §A.5 表格"来源命令"列 | colon → hyphen + 加两形式等价说明段 |
| `commands/init.md` §A.5 detection 块的 MISSING_LABELS hint | colon → hyphen |
| `commands/init.md` §A.7 早结束文案 | 4 个 PM 命令改 hyphen + 加 "命令名也可写 /bmad:xxx" 说明；保留 `/bmad:workflow-init` 标注"只有冒号形式" |
| `commands/init.md` §1 描述 | 同步 |
| `scripts/run_sprint_init_check_prereq.sh` MISSING_GUIDANCE 数组 | colon → hyphen；末尾 stderr 加两形式等价注脚 |
| `README.md` BMad 段命令清单 | colon → hyphen + 一行说明 colon 别名也可 |

### 注意

§A.5 表格"来源命令"列示例（修后）：
- product-brief → `/bmad-product-brief`
- prd → `/bmad-create-prd`（注意 hyphen 形式带 "create-" 前缀）
- architecture → `/bmad-create-architecture`（同上）
- sprint-planning → `/bmad-sprint-planning`

未来若 solo-dev 改习惯 colon 形式，重跑一次本档全局 sed 即可。

---

## v0.1.3 — 2026-05-06 — 对齐 BMad-METHOD 上游（命令名 + 路径）

### 触发

`/harness-zh:init` 早结束文案里硬编码了：

- `/bmad-product-brief`（连字符 — 旧命令命名约定）
- `_bmad-output/planning-artifacts/architecture/tech-stack.md` + `repo-structure.md`（sharded 路径）
- 跑 BMad install 没指引

但 BMad-METHOD 上游（github.com/bmad-code-org/BMAD-METHOD）当前实际：

- 命令统一冒号形式：`/bmad:product-brief` / `/bmad:prd` / `/bmad:architecture` 等
- architecture 默认产**单文件** `architecture.md`（含 tech-stack / repo-structure / nfrs / i18n / proxy 等章节）；只有跑过 `/bmad:shard-doc` 才切片到 subdir
- product-brief 文件名带项目后缀（`product-brief-{project_name}.md`）
- 5 模块：BMM / BMB / TEA / CIS / BMGD，前 4 个 harness-zh 都用得上，BMGD（game dev）不需要
- 装法：`npx bmad-method install --modules bmm,bmb,tea,cis --tools claude-code` + `/bmad:workflow-init`

### 修

| 位置 | 改动 |
|---|---|
| `commands/init.md` §A.5 | 检测改"4 类概念产物，单文件或 sharded 任一形式接受"；MISSING 列表精简到产物级别（不逐文件） |
| `commands/init.md` §A.7 早结束文案 | `/bmad-` → `/bmad:`；产物路径用单文件名（默认形式）；加 `npx bmad-method install` + `/bmad:workflow-init` 引导 |
| `commands/init.md` §1 描述 + MUST-EXIST 文本清单 | 同步上述变化 |
| `commands/init.md` §2 字段提取表 | 加前置说明（"sharded 路径优先 → fallback 读单文件章节"）；前 6 行 source 列加"或 architecture.md §section"备选 |
| `scripts/run_sprint_init_check_prereq.sh` | PLANNING_CHECKS 数组 → 4 个内联 if-else 块（支持 glob / 单文件 OR sharded 目录）；GUIDANCE 命令名全冒号；末尾加"首次使用 BMad" install + workflow-init 提示 |
| `README.md` BMad prereq 段 | 增加 5 模块对照表（BMGD 标 "Skip"）；改 install 命令为 `npx bmad-method install --modules bmm,bmb,tea,cis --tools claude-code`；增加 `/bmad:workflow-init` 首次步骤 |

### 注意

§2 字段提取表只更新了前 6 行的 source 列（加 "或 architecture.md §section" 备选）；后 10 行（i18n / nfrs / proxy / project_context / fullstack_review_steps）仍按 sharded 路径写但 LLM 在 §2 跑提取时会按表前的"sharded 优先 → fallback 单文件章节"自适应，不阻流。

---

## v0.1.2 — 2026-05-06 — 跨 marketplace 依赖语法修复

### 触发场景

solo-dev 跑 `/plugin install harness-zh@my-cc-plugin` 报错：

> Plugin "harness-zh@my-cc-plugin" is already installed — 1 dependency still unresolved: codex@my-cc-plugin.

### 根因

`plugin.json` 的 `dependencies` 用了 `{name: "codex", version: "*"}` 简写。Claude Code 默认把 `{name: "codex"}` 解析为 `codex@<当前 marketplace>` —— 即 `codex@my-cc-plugin`。但 codex 实际在 `openai-codex` marketplace，my-cc-plugin 里没有 codex plugin，所以 dep 永远 unresolved。

### 修法

**plugin.json** 用对象格式显式指定 marketplace：

```json
"dependencies": [
  { "name": "codex", "marketplace": "openai-codex", "version": "*" }
]
```

**marketplace.json** 加白名单（跨 marketplace 依赖默认禁，必须根 marketplace 显式 opt-in）：

```json
"allowCrossMarketplaceDependenciesOn": ["openai-codex"]
```

### 注意

用户装 harness-zh 前必须已 `claude plugin marketplace add openai/codex-plugin-cc`（让 Claude Code 知道 openai-codex marketplace 存在）。README 已列为前置；此处用 plugin.json 硬声明做兜底（自动检查 / 报错引导）。

---

## v0.1.1 — 2026-05-06 — PLUGIN_ROOT 探测修复（首次装载暴露的 bug）

1 commit（`38c799b`）：

- **`38c799b`** — `/harness-zh:init` §A.0 + `/harness-zh:update` §1 的 fallback 探测改用 `plugin.json` 扫描，替代失效的 `find -name harness-zh`

### 触发场景

solo-dev 首次在 `~/plugin-test` 跑 `/plugin install harness-zh@my-cc-plugin` 后，未跑 `/harness-zh:init`（先误以为 install 会自动部署）。但更深一层 bug：即便跑 init，§A.0 的 `find ~/.claude -type d -name harness-zh` fallback 在 Claude Code **实际**的安装布局下找到的是版本子目录的**父级**（`~/.claude/plugins/cache/my-cc-plugin/harness-zh/`），里面没 commands/ scripts/ 等 — 实际文件在 `harness-zh/0.1.0/` 下。

### 修法

两遍扫 `plugin.json`：
1. 第一遍优先 `cache/<marketplace>/<plugin>/<version>/`（官方版本化安装路径）
2. 第二遍 fallback 到任意命中（含 `marketplaces/<...>/plugins/<plugin>/` git-clone 副本）

匹配条件：plugin.json 内含 `"name": "harness-zh"`。

### 验证

在 zhenhua 实际安装路径上跑通 — 解析到 `/Users/zhenhuazhu/.claude/plugins/cache/my-cc-plugin/harness-zh/0.1.0`，含 commands/ 和 41 个 scripts。

---

## v0.1.0 — 2026-05-06 — 初始 plugin 提取

5 commits（commit `65148b1` → `2f782ae`）：

- **`65148b1`** — 把 Aegis 项目的 `.claude/harness/` + `.claude/commands/` 全量 copy 到 `my-cc-plugin/plugins/harness/`，加 `marketplace.json` + `plugin.json`（v0.1.0 scaffolding）
- **`0d82f82`** — 重命名 plugin 命名空间 `harness` → `harness-zh`（避通用名冲突）；commands 文件 reshuffle：
  - `run-sprint.md` → `run.md` (`/harness-zh:run`)
  - `run-test-sprint.md` → `run-test.md` (`/harness-zh:run-test`)
  - `run-sprint-init.md` → `init.md` (`/harness-zh:init`)
- **`6fd3a4e`** — `/harness-zh:init` 头部加 §A Plugin Asset Deployment 段：
  - §A.0 探测 `${CLAUDE_PLUGIN_ROOT}` / `find ~/.claude` fallback
  - §A.1-§A.2 mkdir + cmp/backup/overwrite 资产部署
  - §A.3 仅当不存在时投放 `harness-project-config.yaml`
  - §A.4 跑 `install_git_hooks.sh`
  - §A.5 BMad artifacts 检测 → 决定是否进 §0+ 字段提取
  - 新增 `/harness-zh:update` 命令（仅刷资产，不动 yaml，不跑 BMad 提取）
- **`1662600`** — `harness-project-config.yaml.template` 全清空（让 init merge 模式能填）+ 修漏掉的 `.yaml.template` sed（前一次重命名 find 过滤只匹配 `.yaml`）
- **`2f782ae`** — `/init` §A.2 + `/update` §3 用 `find` + process substitution 替代 `shopt -s nullglob` + glob（兼容 zsh — 不会因空子目录在默认 NOMATCH 下中止脚本）

### 设计要点

- **Plugin 是 asset deployer，不是 runtime container**：runtime 仍用 `.claude/harness/` project-resident 路径，因为：
  - git pre-commit hooks 在 git 上下文跑（非 Claude Code），`${CLAUDE_PLUGIN_ROOT}` 不可用
  - markdown commands 的 bash 块（per Anthropic docs）不保证注入 `${CLAUDE_PLUGIN_ROOT}`
  - 强行用 plugin-internal 路径会撞这两道墙
- **Asset deployment 幂等**：cmp 比较内容；相同 unchanged，不同 backup → overwrite（沿用 `install_git_hooks.sh` 模式）
- **yaml 永不被资产投递覆盖**：保 solo-dev 已填的 14 字段配置；只在缺失时从 template 投放
- **BMad ready 分叉**：init §A.5 检测 `_bmad-output/planning-artifacts/{product-brief,prd,architecture/{tech-stack,repo-structure}}.md` + `_bmad-output/implementation-artifacts/sprint-status.yaml` 都齐 → 进 §0+ 字段提取；缺则早结束 + 引导用户跑 BMad workflow

### 已知约束 / 待验证

- **依赖 `codex` plugin**（plugin.json 已声明）；缺则 Claude Code 装 harness-zh 时 halt
- **依赖 BMad workflow toolset**（**未声明 plugin dep**，因为 BMad 在多数环境是项目 `.claude/skills/bmad-*` 形式而非 plugin）；README 列为前置要求
- **未做真实 Claude Code 装载测试**：`/plugin marketplace add` + `/plugin install` + `/harness-zh:init` 端到端验证待 solo-dev 在干净项目跑
- **smoke-tested**：§A 部署逻辑在 zsh 临时目录跑通三轮（fresh / 幂等 / drift 恢复），含空子目录边界场景
