# super-harness 并行调度架构

本文讲 `/super-harness:run` 的多路并行调度。单条 story 的流水线写在 [pipeline.md](pipeline.md)，harness 整体设计（部署模型、状态机、retro 闭环、config 提取）在 [architecture.md](architecture.md)。

`/super-harness:run-inline` 一次推进一条 story；`/super-harness:run` 让几条互不依赖的 story 同时推进，每条 story 内部走的是同一份 pipeline.md。0.1.0 时调度层单独成一个 plugin、依赖项目里装好的 harness-zh；0.2.0 起 harness-zh 并入，本文按合并后的结构写。

带图的版本见 [docs/architecture.html](docs/architecture.html)（单文件，浏览器直接打开）。

设计思路来自 [deepseek-ai/dsh-superagent-prototype](https://github.com/deepseek-ai/dsh-superagent-prototype)，主要参考它的 `docs/001-domain.md` 和 `docs/003-execution.md`。

## 1. 借鉴了什么

| superagent | super-harness |
|---|---|
| Ticket：一份已授权的工作 | lane：一条 story 的一次并行执行 |
| 每个 Ticket 一个 Executor Session、一个目录，目录通常由 prepare 命令用 `git worktree` 准备 | 每条 story 一个 worktree（分支 `story/<KEY>`）加一个 headless `claude -p` 进程 |
| 主 Session 只评估和派工，自己不干活 | `/super-harness:run` 的主 agent 只做调度、合流和收口 |
| worker slot 数量固定，满了就排队 | `max_slots`，prepared 和 running 的 lane 都占 slot |
| Engine 是领域状态的唯一写入者 | 共享账本（sprint-status、deferred-work、`done` tag）只在主 worktree 里串行写 |
| Ticket 的阶段由存储的事实推导，按表从上到下取第一条匹配 | lane 阶段由 `lane.json`、`proc.json`、`result.json` 推导（§4.2） |
| 面板只显示需要人处理的事 | `/super-harness:board` 先列需要人处理的 lane，健康的 lane 只占一行 |
| 一个 Ticket 受阻不影响其他 Ticket | 单路 blocked / failed / conflict 只停这一路 |
| 人可以直接在 Executor Session 里接着做 | `cd <worktree> && claude --resume <session>` |
| 重启后从存储恢复，进程丢失的 Assignment 带恢复说明重启 | 状态落在 `.git/super-harness/`；进程丢失的 lane 自动 retry 一次，worker 按 harness-state 续作 |

本文件写的 sprint-status，在 BMad 7.x 项目里指 ticket 树加 `harness-ledger.yaml`，由 `scripts/harness_bmad.py` 换算成同样的布局（issue #64）。

没有照搬的部分：Source、Eval、Mandate、Subscription 这套事件和授权模型。super-harness 的工作来源只有 sprint-status.yaml，授权就是用户执行了 `/super-harness:run`。

## 2. 三个角色

```
                 调度者（主 worktree，/super-harness:run 的主 agent）
   tick → 有空 slot 就 prepare + 后台 launch → 无事可做就结束本轮，等 worker 退出通知
        │                         │
        ▼                         ▼
  worker（wt/3-2，claude -p）  worker（wt/3-4，claude -p）
  按 pipeline.md lane 模式      B0 start tag → B1 bmad-build-auto → build-verify
  B0-B3，最后 superh report      → B2 codex（按需）→ B3 follow-up（按需）
        │                         │
        └────────────┬────────────┘
                     ▼
            合流（调度者，串行）
   superh integrate：rebase 到 sprint 分支 → 账本冲突自动消解 → 搬 tag
                     → 比对 rebase 改了内容的提交 → integrate_hook_command（按配置）
                     → lane 内 build-verify → verify_command（按需）→ ff 合并
   代码冲突 → 合流冲突子 agent（prompts/merge-fix.md）→ 修不了就留给人
                     ▼
            收口（调度者，串行，主 worktree）
   B4 build-sync → done tag → cleanup
   epic 全部 done → epic_verify_command（按配置）→ ⑥ retro / ⑥.5
```

- 调度者：主 agent。所有确定性的判断都交给 `scripts/superh.py`，主 agent 只读 `tick` 的 JSON 做分派。
- worker：一个独立的 Claude Code 进程，工作目录是自己的 worktree。它读 `.claude/harness/pipeline.md`，按其中的 lane 模式执行 B0-B3。`prompts/worker.md` 只给出 key、分支、回报命令这些运行参数。
- 合流冲突子 agent：只在 rebase 遇到代码冲突时由调度者派出，在 lane worktree 里解决冲突并跑验证命令。

## 3. 为什么 worker 用独立进程

做过两种方案的对比：

| | Agent 工具后台运行 + `isolation: worktree` | 独立 `claude -p` 进程 |
|---|---|---|
| 工作目录 | 分支名、清理时机不受控 | 进程 cwd 就是 lane worktree，bmad-build-auto 的相对路径、`uv run`、`.claude/skills` 都能原样工作 |
| 嵌套深度 | 在调度者之下再嵌套，bmad-build-auto 自己还要起两层子 agent | 每个 worker 的嵌套深度从 0 算起 |
| 人工接手 | 不行 | `claude --resume <session>` |
| 上下文 | worker 的输出回流到调度者 | 调度者只读 `result.json` |

launch 时会清掉从调度者会话继承来的 `CLAUDECODE`、`CLAUDE_CODE_SESSION*`、`CLAUDE_CODE_MESSAGING*` 等环境变量，让 worker 成为一个全新的会话。输出用 `stream-json`，session id 从第一条 init 事件里取（实测 `--session-id` 传进去的值和实际 session 不一致，所以不预先指定）。

调度者用 Bash 的 `run_in_background` 启动 `superh.py launch`，这个包装进程一直等到 claude 退出才落盘退出码并结束。Claude Code 在后台命令退出时会唤醒调度者，所以调度者不需要轮询。代价是调度者的会话结束时，后台进程也会一起结束；下次运行时这些 lane 显示为 `crashed`，自动 retry 一次。

## 4. 状态

### 4.1 存放位置和写入者

全部放在 `$(git rev-parse --git-common-dir)/super-harness/`，不进 git，所有 worktree 看到的是同一份。除了 `decisions.json`，每个文件只有一个写入者，避免并发写坏：

| 文件 | 写入者 | 内容 |
|---|---|---|
| `run.json` | 调度者（`start-run`） | 本次运行固定的 sprint 分支、`--slots` 覆盖值、`--epic` 限定的 epic（`epics`，issue #38） |
| `dispatcher.lock` | 调度者（`start-run` 取得，`end-run` 释放） | 持有调度权的会话：pid 和进程启动时间。见 §4.3 |
| `lanes/<KEY>.json` | 调度者（prepare / integrate / mark / retry / cleanup / abandon） | phase、分支、worktree、rebase 的 onto、要搬的 tag、自动消解记录；prepare / integrate 进行中的标记（pid、启动时间、子进程组）和被打断的次数；held 时的 `hold_kind` / `hold_reason`；合流时的记录：worker 说没跑完的验证（`worker_verify`）、合流验证的结果（`verify_result`）、rebase 时内容变了、只有上下文变了、账本自动合并过、解过冲突的提交（`rewritten_changed`、`rewritten_context`、`rewritten_ledger`、`rewritten_conflict`，issue #52）和它们的检查结果（`rebase_checked`）、`integrate_hook_command` 改过 lane（`hook_changed`） |
| `lanes/<KEY>.proc.json` | `launch` 包装进程 | pid、session id、attempt、退出码、最后的 result 文本、花费、worker 实际用的模型（stream 的 init 事件）、没带 harness 后缀的派发（`suffix_missing`） |
| `lanes/<KEY>.result.json` | worker（`superh report`） | status、summary、codex 跳过原因、follow-up 提示、halt 原文；B1 的验证没跑完时 `verify: incomplete` 和 `verify_note`（issue #45） |
| `logs/<KEY>.attempt-N.*` | `launch` | 渲染后的 prompt、stream-json 全量日志、stderr |
| `logs/<KEY>.launch.out`、`<KEY>.integrate.out` | `launch`、`integrate` | 脱离调用方运行时的完整输出（issue #61），见下 |
| `logs/<KEY>.verify-<时间>.log`、`<KEY>.integrate-error-<时间>.log` | `integrate` | 合流验证失败时的完整输出；脚本内部错误的调用栈（issue #52、#61） |
| `bg/<KEY>.json`、`bg/<KEY>.*.log` | `bg` | 子 agent 用 `superh.py bg` 起的后台命令和它们的输出，`leftovers` 按它列出和结束（issue #57） |
| `lanes/<KEY>.reopen.json` | worker（`superh reopen`） | 本 story 自己重开 spec 的次数（按推荐项代答最多 2 次，验证超时重跑 1 次） |
| `lanes/<KEY>.notes.json` | `reopen` / `resume` / `override` | 还没有 spec 时的答复，下一次渲染 worker prompt 时带进 B1 intent |
| `decisions.json` | worker（`reopen`）、调度者（`decide`、`resume`）、`launch` / `integrate`（漏后缀的派发、spec 里的待确认项）、用户（`confirm`、`override`） | 决策收件箱。这是唯一一个多写入者的文件，所有写入都在同一把 flock 下做完整的读改写。`kind`：`decision`（reopen 代答）、`dispatcher`、`audit`（漏后缀）、`spec`（worker 写在 spec `### 待用户确认` 段的取舍，带 `spec_ref` 和可选的 `merged_into`；`options` 只放没采用的备选，其他 kind 的 `options` 含采用项） |
| `resources.json` | `launch`（acquire）、`mark done` / `abandon` / `end-run --finished`（release），经 flock | 已经执行过 `resource_acquire`、还没 release 的资源 |
| `post_epic.json` | `post-epic` | 等 lane 停下再执行的 epic（`pending`）和已执行过的 epic（`done`） |
| `epic_verify.json`、`epic-verify/epic-<N>.md` | `epic-verify` | 进行中的标记（pid、启动时间、子进程组，`op`）、被打断的次数、各 epic 的结果（`results`）；`.md` 是交给 retro 的结果文件：命令输出的末尾和这个 epic 各路的合流记录（issue #45） |
| `disk.json` | `disk-cleanup`、`tick` | 这次余量不足时已经执行过的 `disk_cleanup_command`（`cleanup_ran`）；余量回到阈值以上时 tick 把它清掉 |
| `lanes/<KEY>.mem.json` | `launch` 的采样线程 | worker 运行期间每 10 秒记一次 MemAvailable（留最近两分钟）和最低值。launch 自己被杀时文件还在，用来判断 `reclaimed`（issue #34） |
| `mem.json` | `mem-wait` | 正在等内存的 mem-wait 进程（`wait`），tick 看到它活着就不再给出 `mem-wait` |
| `rate.json` | `rate-wait` | 正在等限流恢复的 rate-wait 进程（`wait`），tick 看到它活着就不再给出 `rate-wait`（issue #45） |
| `build-slots/slot-<i>.lock`、`slot-<i>.json`、`wait-<pid>.json` | `build-slot`、integrate 的 `verify_command` | 编译令牌。`.lock` 用 flock 占用，`.json` 记着谁（lane、pid、命令）从什么时候占着、谁在等，进程不在了的记录不算 |
| `flaky.json` | worker 和子 agent（`flaky`，经 flock）、用户（`flaky --known`） | 按负载抖动处理过的测试用例：story、用例名、失败输出摘录、当时的 load average 和 CPU 数（`items`），以及登记为已知抖动的用例（`known`）。issue #37 |
| `lanes/<KEY>.keep-<n>.patch` | `keep-patch` | B1 bad_spec 回环回退代码之前存下的实现（issue #34）。retry 时工作树里没有这些改动的，worker prompt 会指向它；cleanup 时删掉 |
| `lanes/<KEY>.spec-backup.md` | `launch`（开始和结束时）、`retry` | 这一路 spec 的上一份正常副本，`lane.spec_backup` 记着路径和大小；从它恢复时原来的短版本另存为 `lanes/<KEY>.spec-short-<时间>.md` |
| `suffix/<stage>-<hash>.md` | `harness-prompt-suffix.py --file` | 子 agent prompt 后缀全文，按内容 hash 命名，所有 worktree 共用 |

`launch` 和 `integrate` 由调度者放在后台 Bash 调用里执行，而 Claude Code 会在时限到了之后结束整个进程组（默认 30 分钟），以前 worker 跟着没了（issue #61）。现在命令行进程只是一个转述者：它用 `start_new_session` 起真正干活的进程，输出写进 `logs/<KEY>.<命令>.out`，自己把文件内容拷到 stdout 并传回退出码。proc 记录和 `op` 标记里存着转述者的 pid（`follower`），它没了而干活的进程还在时，tick 就认为没人会收到结束通知，把 lane 放进 `orphaned`。设 `SUPERH_NO_DETACH=1` 时照旧在前台运行。

superh 写的文件（上表的状态文件，以及合流时写进 lane worktree 的 `deferred-work.md`、spec 末尾的 hash 对应表、codex 报告的 `head_rebased:`、reopen 改写的 spec）都先写同目录的临时文件再 rename，磁盘写满或进程被杀时旧文件保持原样，不会留下截断的文件（issue #31）。`harness-commit.py`、`sprint-status.py` 写 sprint-status.yaml 和账本时本来就是这样。

流水线自己的状态源（`harness/<KEY>/*` tag、spec frontmatter、sprint-status.yaml）保持不变。tag 是仓库级的，任何 worktree 里打的 tag 主 worktree 都能看到。

### 4.2 lane 阶段

按下表从上到下，取第一条匹配：

| 阶段 | 条件 | 需要人 |
|---|---|---|
| done / abandoned | phase 为 done / abandoned | |
| conflict | phase = conflict（rebase 停在代码冲突上）。lane 的 `conflicts` 记着每次冲突时 sprint 分支的 head、冲突文件、和哪几路冲突、是否允许再派子 agent（issue #33） | 是 |
| preparing / integrating（进行中） | lane 上有 prepare 或 integrate 的进行中标记，且记录的进程还活着（pid 和启动时间都对得上） | |
| held | phase = held。`hold_kind` 说明原因：`prepare`、`env`（worker 启动前环境没起来）、`resource`（`resource_acquire` 失败）、`verify-env`、`build-verify`、`verify`、`lane-dirty`、`rebase`、`ledger`（rebase 后 deferred-work.md 有 FU 对不上）、`branch-missing`、`worktree-missing`、`foreign`（分支或目录不是 superh 建的）、`interrupted`（prepare / integrate 被杀超过 2 次）、`retry-limit`、`git-error`、`error`、`disk`（合流验证连续 3 次因磁盘写满失败）、`sequence`（合流前顺延递增编号失败，issue #35）、`submodule`（子模块自动合并后 `submodule_check_command` 没通过，issue #36）、`rebase_check`（rebase 时内容变了的提交没通过 `rebase_commit_check_command`）、`hook`（`integrate_hook_command` 失败；这两个见 issue #45） | 是 |
| integrating | phase 为 integrating / merged | |
| queued | phase 为 prepared，或 preparing 但进程已不在（prepare 被打断，待重做），或这一次 attempt 还没有 proc 记录 | |
| working | proc 没有退出码，launch 进程或 claude 子进程有一个还活着（pid 和启动时间都对得上，防止 pid 被复用后误判） | |
| rate_limited | 进程丢失或退出时没有回报，stream 日志最后的 `result` 事件是 `api_error_status: 429`，或者文字里有 `hit your weekly limit`、`temporarily limiting requests`（`is_error` 时 `API Error ... rate limit` 也算）。恢复时间和种类（`weekly` / `server`）存在 lane 的 `rate_limit_until`、`rate_limit_kind`（issue #45） | 到点后自动 retry；weekly 先试一路 |
| disk_full | 进程丢失或退出时没有回报，并且 stream / stderr 日志末尾、result 文本、日志写入错误里有 `No space left on device`、`os error 28`、`ENOSPC`、`[Errno 28]`，或者退出时（进程丢失的看现在）磁盘余量低于阈值；或者 worker 回报 `disk_full`；或者回报 blocked / failed 而 summary、halt 里有这些报错（这时不看构建日志，story 自己的测试可能就会打印 ENOSPC） | 余量回来后自动 retry，每路最多 2 次 |
| reclaimed | 进程丢失或被结束、没有回报，`<KEY>.mem.json` 里最后两分钟有低于 `mem_min_available_gb` 的采样（没有采样记录的看现在）；拿得到退出信号时还要是 SIGKILL | 内存回来后自动 retry，一次一路，每路最多 2 次 |
| crashed | proc 没有退出码，两个进程都已不在，worker 也没有回报 | 是（第一次自动 retry） |
| failed | 退出了，但没有本次 attempt 的 result | 是 |
| ready / blocked / failed / quota | 按 result.status | blocked / failed / quota 需要人 |

`tick` 的 `next_action` 优先级：post-merge（已合入未收口）> integrate > epic-verify / retro（配了 `epic_verify_command`、这个 epic 还没有结果时先给 epic-verify）> retro-gate > post-epic > disk-cleanup / disk-low > disk-retry > mem-retry > rate-retry > regate > launch > mem-wait > rate-wait > wait > finished / stalled。`retro_gate` 是 block 时（issue #39），每次派发之前用 `grep_pending_dev_retro_items.sh` 查主 worktree 的 sprint-status：有未兑现的 dev 项，要启动的 lane（新 story、spec 还没提交的 queued lane、被 gate 拦在 Finalize 的 lane）都不派发，给出 `retro-gate`，调度者先跑 pipeline.md §0.A.0；兑现之后，兑现之前开的 lane 里 sprint-status 还是旧的，给出 `regate`，`superh.py regate` 把它们 rebase 到 sprint 分支再派发。API 限流停下的 lane（issue #45）到点后给出 `rate-retry`：server 类到点的都重排，weekly 类先重排一路，跑满 5 分钟没再撞上限才放开其余的；30 分钟内两路以上撞上 weekly limit 时不派发新 lane，还没到点时给出 `rate-wait`。磁盘余量低于 `disk_min_free_gb` 时（issue #31）不再派发新 lane，也不给出 integrate（推迟的在 `disk.deferred_integrate`），在跑的 lane 不受影响；等没有 lane 在跑时，配了 `disk_cleanup_command` 且这次还没执行过就给出 `disk-cleanup`，否则给出 `disk-low`（调度者 halt，等人腾空间）。余量够用时，`disk_retry` 里有磁盘写满停下、自动重试还没到上限的 lane 就给出 `disk-retry`。可用内存低于 `mem_min_available_gb` 时（issue #34）不再给出 launch 和 queued；有 `reclaimed` 的 lane 还没用完自动重试次数时，新 story 也不派发。内存够用、上一路重排后已过 10 分钟观察期时给出 `mem-retry`（`mem_retry` 里只有一路）；还要等内存或观察期、又没有 mem-wait 在跑时给出 `mem-wait`，调度者在后台执行 `superh.py mem-wait`，它在可以重排时退出、把调度者唤醒。有 epic 在等 `post_epic_command`（`post_epic` 非空）时不再派发新 worker，等在跑的 lane 都停下才给出 `post-epic`。合流排在启动前面，是为了让依赖它的 story 尽早变成就绪。有 integrate 或 epic-verify 正在进行时，tick 不再给出别的 integrate、post-merge、epic-verify 或 retro。`quota_hold` 时 launch 和 queued 都不再派发。tick 的 JSON 另有 `preparing`、`integrating`（进行中的 key）和 `orphaned`（launch 进程已退出、claude 子进程还在跑的 key；调度者对它们执行 `superh.py watch <KEY>`，子进程退出时会被唤醒）。

### 4.3 调度锁

同一个仓库同一时间只能有一个会话调度。两个会话同时调度会互相把对方正在 prepare 的 lane 当成中断现场清掉，也会同时对同一路执行 integrate。`start-run` 在状态目录里取 `dispatcher.lock`，记下持锁会话的 pid 和启动时间；prepare、integrate、launch、retry 等会改状态的子命令在锁属于另一个仍然活着的会话时退出码 4，输出 `STATUS=locked`。持锁进程已经不在时，下一次 `start-run` 直接收回（`LOCK_RECLAIMED=stale`）。用户确认原会话不再调度后，可以用 `start-run --take-over` 接手。正常结束、halt、stalled 时调度者执行 `end-run` 释放。

## 5. 就绪判定

一条 story 能启动，需要同时满足：

1. sprint-status 里是 `backlog`，没有活着的 lane，也没有「有 start tag、没有 done tag」的残留（那是 run-inline 跑到一半的 story，并行调度不接手，用 `/super-harness:run-inline --continue` 收尾）。
2. epic 屏障（`epic_barrier: true`，默认）：编号更小的 epic 里所有 story 都已终态（done / wont-do / cancelled）或挂起（`parked_statuses`）；`retro_barrier: true` 时，这些 epic 的 retrospective 也要是 done。`epic_barrier: false` 时这一条整个跳过，只按依赖调度。
3. 依赖，按优先级取第一处有声明的：
   - `parallel.yaml` 的 `deps_overrides`；
   - sprint-status 顶层的 `story_dependencies`（值的写法和 `deps_overrides` 一样）；
   - `development_status` 多行块里的 `depends_on`。super-harness 读得懂这种写法，但 BMad 6.12.4 自己的 `sprint_plan.py` 和 retrospective 的 `detect-epic` 都处理不了（issue #14），所以 6.12 的项目把依赖写在 `story_dependencies`；
   - 依赖项可以写 story key、短号（`3.2` / `3-2`）或 `epic-N`。`ext-` 开头的是外部条件，永远不满足，story 一直等待，tick 的 `external` 和 board 单独列出，条件满足后由人从依赖里删掉。依赖一个挂起的 story 时照样等待，挂起不算完成；
   - 三处都没有：`no_deps_policy: serial` 时依赖它前面所有未终态、未挂起的 story，效果和 run-inline 一样一次一条；`epic-parallel` 时同 epic 内视为独立。
   - 依赖只有在**已经合入并 build-sync 为 done** 之后才算满足，所以下游 story 开 worktree 时一定能看到上游的代码。

`[]` 表示明确声明为独立，在 serial 策略下也能并行。

4. 独占资源（`parallel.yaml` 的 `resources`，0.5.0，issue #22）：story 声明的资源正被另一路占着时等待（plan 写「等待资源 X（KEY 正在用）」）。一路从 prepare 起占着它声明的资源，直到合入 sprint 分支或 abandon，停下等人的也继续占着，免得 retry 之后和别的 lane 撞上。同一轮 tick 里两条就绪 story 声明了同一资源时，只派前一条。`deps_overrides` 只能定死先后顺序，资源互斥不规定谁先谁后。

状态在 `parked_statuses` 里的 story 在 plan 里显示为「挂起」，不派发；tick 的 `parked` 列出它们，`pending_count` 不算它们，只剩挂起 story 时 tick 给出 `finished`。retro 在一个 epic 的 story 全部终态或挂起、并且至少有一条 done 时触发；全是挂起的 epic 不触发。

`start-run --epic 1-3`（也认 `3`、`1~3`、`1,2,5`）把本次运行限定在这几个 epic（issue #38），范围写进 `run.json`，会话被压缩或换会话后照样生效，下一次 `start-run` 不带 `--epic` 时由调度者传 `--all-epics` 清掉。范围外的 backlog story 在 plan 里显示为「范围外」，不进 `launch`；上次运行为范围外 story 准备好、还没启动的 lane 也不从 `queued` 派发。已经在跑的范围外 lane 照常跑完、合流。epic 屏障和 retro 屏障不变，`retro_due` 只列范围内的 epic。tick 的 `pending_count` 只算范围内的 story，范围内都做完（或只剩挂起的）时给出 `finished`，只剩被挡住的给出 `stalled`；`scope` 字段给出范围和范围内的进度，看板另起一行显示。

run-inline 的 `sprint-status.py next` 用同一套依赖来源（复用 `superh.py` 的解析），按文件顺序取第一条依赖已满足的 backlog，没有声明依赖的 story 不受影响。

## 6. lane worktree 的准备

1. `git worktree add -b story/<KEY> <worktree_root>/<KEY> <sprint 分支 HEAD>`。worktree 默认放在仓库外面（`<仓库名>.worktrees/`），避免出现在主 worktree 的 `git status` 里。
2. 主 worktree 里存在、但没进 git 的基建路径（`copy_paths`）复制进去，已经在 worktree 里的不动。`.claude/harness` 必须复制不能软链：其中的脚本用 `Path(__file__).resolve().parents[3]` 推算仓库根目录，软链会被解析回主 worktree，导致 worker 读写主 worktree 的文件。
3. 体积大的只读目录可以放进 `link_paths` 软链。
4. 复制或软链进来的路径必须被项目 `.gitignore` 忽略，否则 worktree 一开始就是脏的，bmad-build-auto 会拒绝启动。没被忽略时 prepare 直接失败，输出应该加进 `.gitignore` 的行（`GITIGNORE=/<路径>`），lane 记为 held。super-harness 不自己改 `.git/info/exclude`：这个文件所有 worktree 共用，为 lane 加的规则会让主 worktree 里同一路径下用户自己的文件也从 `git status` 里消失。软链要用不带结尾斜杠的规则（`/node_modules`），`node_modules/` 匹配不到软链。`superh.py doctor` 可以在开 lane 之前做这项检查，init 会调用它。
5. 执行 `prepare_command`（例如安装依赖），最后确认 worktree 干净。命令在独立的进程组里运行，超过 `prepare_timeout_sec` 时整个进程组先收到 SIGTERM，3 秒后 SIGKILL，不会留下还在跑的安装进程。

`.claude/harness/.backup/`（update 的备份）和 `__pycache__` 不会复制进 lane。

调度者用 Bash 的后台模式执行 prepare 和 integrate，这两步跑多久都不会被 Bash 工具的超时杀掉。万一还是被杀（例如会话被关），lane 上留着进行中标记：下次执行时先结束上次留下的进程组，再重做，被打断的次数加一；超过 2 次就把这一路记为 held（`hold_kind: interrupted`，prepare 阶段为 `prepare`），不再无限重试。进程还活着的 prepare 不会被当成中断现场清掉。

## 7. 合流

### 7.1 为什么用 rebase + ff

流水线的很多地方假定每条 story 的提交在一段连续区间里：`build-verify` 审计 `start..HEAD`，`codex-catchup` 用 `start..done` 作为 review 窗口，`git log start..done` 是 story 的完整提交序列。如果用 merge commit 合流，几条 story 交替合入后，这些区间里会混进别的 story 的提交。

所以合流时把 lane 分支 rebase 到 sprint 分支最新提交上，再 ff 合并。sprint 分支保持线性，每条 story 的提交仍然连成一段，流水线的所有区间语义不变。

### 7.2 tag 搬迁

rebase 会改写提交，lane 里已经打好的 `built`、`followup-start`、`followup` tag 会指向旧提交。integrate 在 rebase 之前给这些 tag 各建一个临时分支，用 `git rebase --update-refs` 让 git 在改写时同步移动这些分支，rebase 结束后把 tag 改指到新位置，删掉临时分支。`start` tag 改指到 rebase 的 onto 提交。这一步需要 git ≥ 2.38。

### 7.3 账本冲突

`build-verify` 允许 bmad-build-auto 在自己的提交里改 `sprint-status.yaml`、`deferred-work.md` 和 `epic-<N>-context.md`，所以几路并行时这三个文件几乎一定会冲突。规则如下（rebase 期间 ours 是 sprint 分支，theirs 是 story 的提交）：

| 文件（仅限 artifacts 目录下一层） | 处理 | 理由 |
|---|---|---|
| `tickets.toml`、story 文件（BMad 7.x） | 本路只加了 `tickets.py note` 的备注时，取 sprint 分支版本，再用同一条命令补回备注；有别的改动时按代码冲突处理 | build 可以给同 epic 还没开工的 ticket 留备注，两路都留就会冲突 |
| `sprint-status.yaml` | 取 sprint 分支版本 | 本 story 的状态由紧接着的 build-sync 写成 done；sprint 分支上别的 story 的 done 不能丢 |
| `epic-<N>-context.md` | 取 sprint 分支版本 | bmad-build 编译出的缓存，下次 build 会重新生成 |
| `deferred-work.md` | 按 FU 三方合并 | 追加型账本，两边新增的条目都要留，历史行要留在原来的 FU 下面 |

`deferred-work.md` 不能只做行级 union。lane 给账本最后一条 FU 加历史行，sprint 分支在文件末尾追加了新的一节，两边都是在文件末尾插入，union 会把 lane 的历史行接在 sprint 分支新节的最后一条 FU 后面（issue #30）。所以先做行级 union 保留整体布局和 FU 以外的行，再把每条 FU 的块（头行加上它下面缩进的行）换成这一条单独三方合并的结果：只有一边改了就取那一边，两边都改了就对这一块做三方合并，冲突时对这一块做 union。账本里有重复的 FU id 时没法按 id 对应，退回整份文件的 union。

rebase 结束后还要逐条比对 FU，git 自己无冲突地合错位置的情况也能查出来。比对用 rebase 前的 lane（`rebase_from`）、sprint 分支（`onto`）和两者的 merge-base：lane 改过、sprint 分支没改的 FU 要和 lane 的版本一致；lane 没改的 FU 要和 sprint 分支一致；两边都改的要等于这一块的三方合并结果，合并有冲突时两边各自新增的行都要在、也不能有别处来的行。对不上就挂起（`hold_kind=ledger`），输出 `LEDGER_FU=` 列出这些 FU，sprint 分支不动。人在 lane 里改好并 commit 后重跑 integrate；lane 有了新提交就以人改的为准，不再比对。

`parallel.yaml` 的 `submodules` 里列出的子模块，指针冲突也由脚本处理，见 §7.8。其他文件的冲突一律交给合流冲突子 agent，修不了就留在 conflict 状态等人。rebase 期间禁用 hooks（`core.hooksPath=/dev/null`）：被重放的提交在 lane 里提交时已经过了一遍 pre-commit。

### 7.4 中断后重跑

integrate 的每一步都能重跑，后面步骤依赖的信息都在可能被打断的步骤之前落盘：

- 新的起点 `onto` 和 `integrating` 状态在移动任何 tag、执行 ff 之前写入 lane。没有发生 rebase 时，`onto` 取 lane 分支和 sprint 分支的 merge-base，只记一次，重跑不会重新计算。
- `harness/<KEY>/start` 只在真的 rebase 过时才移动。
- lane 的 HEAD 已经包含在 sprint 分支里，说明上一次已经 ff 成功、只是没来得及记录。这时只补记 `merged`，不动任何 tag。

如果用当前的 sprint HEAD 现算起点，ff 之后它就是这条 story 自己的最后一个提交，start tag 一旦被移过去，`start..HEAD` 就成了空区间。

例外是有人在 lane 里手工把它 rebase 到了更新的 sprint 提交上（例如合流冲突子 agent 没有 `rebase --continue`，而是重新 rebase 了一次）。这时记下的 `onto` 已经过时，ledger 检查拿它比对会报误报（issue #36）。integrate 收尾时发现 sprint 分支最新提交是 lane 的祖先、又比 `onto` 新，就把 `onto` 改成它，输出 `NOTE=lane 被手工 rebase ...`，ledger 检查、start tag 和 hash 对应表都按新的起点算。

### 7.5 合并前再验一次

rebase 完成后、ff 之前，在 lane worktree 里重跑一次 `harness-commit.py build-verify`。冲突解决可能引入越界改动，这一步把它挡在 sprint 分支外面。不通过时 lane 记为 held，sprint 分支不动。

build-verify 只审计提交区间，不跑测试。两条 lane 各自在 B1 里测试通过，合在一起仍可能出问题，所以 build-verify 通过后还有一道合流验证门：`parallel.yaml` 配了 `verify_command` 时，integrate 在 lane worktree 里用 `sh -c` 跑它（超时取 `verify_timeout_sec`，默认 1800 秒；环境变量 `SUPERH_KEY`、`SUPERH_WORKTREE`、`SUPERH_MAIN_ROOT`）。这时 lane 的树就是 ff 之后 sprint 分支的树。

- 默认（`verify_when: rebased`）只在这一路确实被 rebase 到更新的 sprint 提交上时才跑，没 rebase 的 lane 树没变，按 B1 测过算。`verify_when: always` 每一路都跑。
- B1 的验证并不总能跑完：磁盘不够、共用的编译目录在编译中途被挪走，worker 照样回报 ready，只在 spec 里写明哪些测试没跑（issue #45）。worker 回报时带 `--verify incomplete --note "<没跑的测试>"` 的，不论 rebase 与否都跑；`integrate_hook_command` 改动了 lane 的也跑。没配 `verify_command` 时没法补跑，integrate 输出 `WARN=`，看板列着这一路，直到这个 epic 的 retro done；ready 还没合流的这种 lane，看板在它那一行后面标「验证没跑完」。
- 输出 `VERIFY_REASON=rebased|always|worker-incomplete|hook-changed|repair`（跑了才有）和 `VERIFY=passed|failed|skipped-unset|skipped-not-rebased`。
- 超过 `verify_timeout_sec` 时结束整个进程组（SIGTERM，3 秒后 SIGKILL），算作验证失败，测试进程不会在 lane worktree 里继续跑。
- 失败时 lane 记为 held，sprint 分支不动。在 lane worktree 里修好并 commit，再跑 `superh.py integrate <KEY>`。integrate 接受因验证失败而 held 的 lane，重新走 build-verify 和验证。
- 没人进 lane 修的项目，用 `superh.py resume <KEY> --note "<要点>"` 交回 worker（issue #61）。spec 仍是 done，新 worker 的 prompt 带着失败输出、日志路径和要点，只修这一处；修完再合流时不论 `verify_when` 都跑 `verify_command`。每路最多 2 次，之后留给人。

inline 模式没有这道门：B1 就在 sprint 分支那棵树上跑，测试已经覆盖。

每一路的 `verify_command` 只覆盖它自己配的范围。`parallel.yaml` 配了 `epic_verify_command`（例如全量测试）时，一个 epic 的最后一路收口之后、retro 之前，tick 给出 `epic-verify`，调度者在后台执行 `superh.py epic-verify <N>`：在主 worktree（sprint 分支）上跑一次，超时取 `epic_verify_timeout_sec`，配了 `build_slots` 时也拿一个编译令牌。它跑的时候 tick 不给出 integrate 和收口，免得 ff 改动正在测试的树。结果连同这个 epic 各路的合流记录（合流验证的结果、worker 说没跑完的验证、rebase 时内容变了的提交、钩子改过 lane）写进 `epic-verify/epic-<N>.md`，retro 读它（retro 后缀「并行运行的合流记录」一节）。没通过只输出 `WARN=`，看板列出，不停止运行。被打断时下次重跑，超过 2 次记为 `interrupted`，不再挡 retro。没配这个命令时，调度者在 retro 前执行 `epic-verify <N> --notes-only`，只写合流记录。

### 7.6 rebase 之后的 hash 对应

rebase 改写了 lane 的每个提交，spec 里 follow-up、codex 处理记录引用的 hash，以及 codex 报告 frontmatter 的 `head:`，指向的都是 lane 里的旧提交，合流后不在任何分支上（issue #25）。integrate 在第一次 rebase 前记下 lane 的原始 HEAD（`orig_head`），rebase 后按作者、作者时间和提交说明把 `base..orig_head` 的旧提交和 `onto..HEAD` 的新提交配对。rebase 不改这三项；patch-id 在重放到新基线后经常对不上（上下文变了、解过冲突），所以不用它。

合流冲突在 rebase 停下的地方解决，改动并进了被改写的 story 提交，单独的 `fix(<KEY>): resolve merge` 提交只装 rebase 结束后的修补，看对应表也看不出 rebase 改了什么（issue #45）。所以 rebase 结束后，integrate 逐对比较新旧提交的改动行：取 `git diff-tree -p -U0`，去掉 `index` 行和 hunk 头里的行号再比，干净重放到新基线的提交比较结果相同。integrate 自己消解的账本（`sprint-status.yaml`、`epic-<N>-context.md`、`deferred-work.md`）和 `submodules` 里的子模块指针不参加比较，否则几乎每一路都会被标出来。内容变了的记进 lane 的 `rewritten_changed`，输出 `REBASE_CHANGED=<n>` 和每个提交一行 `REBASE_CHANGED_COMMIT=`，对应表多一列，标「变了」，表上方给出对比命令 `git range-diff <旧>~1..<旧> <新>~1..<新>`。看板在 epic retro 之前列出「rebase 时改了 N 个提交」。

配了 `rebase_commit_check_command` 时，对每个内容变了的提交，用 `git worktree add --detach` 在 `worktree_root/.rebase-check-<KEY>` 检出它，在里面执行一次命令（例如只做语法检查，中间提交编不过会让以后的 bisect 停在那里），跑完删掉临时 worktree。失败时这一路记为 held（`rebase_check`），sprint 分支不动。人可以在 lane 里用 `git rebase -i` 把修补并进那个提交再重跑 integrate；决定接受这个中间提交时用 `integrate <KEY> --accept-rebase-check`。通过和接受过的提交记在 `rebase_checked` 里，重跑时不再检查。

配对结果记在 lane 的 `rewrites`，输出 `REWRITTEN=<旧> → <新>`；对应表的最后一列写明每个提交在 rebase 时变了什么、涉及哪些文件：改动行变了、账本自动合并、只有上下文变了、解过冲突（issue #52）。在合流验证通过后、ff 之前往 lane 里追加一个提交：spec 末尾加一张对应表（`### 合流 rebase 后的提交对应`），codex 报告 frontmatter 在 `head:` 后面加 `head_rebased:`。原文不改。这个提交被 hook 拒绝时只留 `WARN=`，不挡合流。spec 的 `baseline_revision` 是 lane 内提交时改成它的新 hash，是开 lane 时的 sprint 提交时改成 `onto`（issue #48），integrate 输出 `BASELINE_REVISION_REBASED=`，B4 写 codex-skipped marker 时用它。

### 7.7 几路共用的递增编号

数据库迁移这类文件按递增编号命名（`000005_add_x.up.sql`），每一路开 lane 时都从 sprint 分支上的最大编号往下编，几路并行时会取到同一个号（issue #35）。文件名不同，git 不认为是冲突，合流后两个 `000005` 都在。

`parallel.yaml` 的 `sequences` 声明这类文件（名字 → glob），编号默认取文件名开头的数字，别的写法用 `sequence_patterns` 给正则（第 1 组是编号）。integrate 在 rebase 之前比较两边：

1. 本路新增的、匹配 glob 的文件，和 sprint 分支自 lane 起点以来新增的编号。两者有重叠，或者本路的编号排在别人的前面（迁移会乱序执行），就要顺延；否则不动。
2. 本路新增的编号按原来的顺序改成 sprint 分支最大编号 + 1、+ 2……，位数不变，同一个编号的几个文件（up / down）一起改。输出 `RENUMBERED=<名字> <旧路径> → <新路径>`。
3. 本路改过的文件里，对旧文件名（去掉扩展名的部分）的引用换成新的，输出 `RENUMBER_REF=`。配了 `sequence_renumber_command` 时，接着在 lane worktree 里执行它，环境变量 `SUPERH_SEQUENCE`、`SUPERH_RENUMBER`（每行「旧编号 新编号」）、`SUPERH_RENUMBER_FILES`（每行「旧路径 新路径」），用来改项目里别的引用（边界清单、测试）。
4. 结果作为 lane 上的一个提交（`chore(<KEY>): renumber ...`），然后照常 rebase、build-verify、`verify_command`。

钩子失败、`git mv` 失败或目标文件已存在时，lane 退回顺延之前的提交，记为 held（`hold_kind=sequence`），sprint 分支不动。worker prompt 的「额外约定」里会写明每个序列在 sprint 分支上的当前最大编号，并提醒引用时写完整文件名。

只按合流顺序顺延，不在派发时预留号段：一条 story 会不会建迁移、建几个，开 lane 时不知道。两路改同一个清单文件的相邻行仍可能有文本冲突，这类清单可以在 `.gitattributes` 里设 `merge=union`。

### 7.8 子模块

项目用 git submodule 引入上游仓库、每条 story 还要在子模块里提交时，每一路都会移动父仓库的子模块指针（gitlink）和一份记录子模块提交号的兼容清单，几乎每次合流都冲突（issue #36）。`parallel.yaml` 的 `submodules`（子模块路径 → 子模块里汇总各路改动的主线分支）列出的子模块，integrate 自己处理指针冲突：

1. rebase 停在 gitlink 冲突上时，取两边的子模块提交（ours 是 sprint 分支的，theirs 是 lane 的）。一边包含另一边就直接取较新的；否则在子模块仓库里用 `git merge-tree --write-tree` 和 `commit-tree` 做一次合并（sprint 一侧是第一个父提交，相当于在它上面 `merge --no-ff` lane 的分支），不检出、不动任何工作区。子模块里两边改了同一处代码时不自动合，输出 `SUBMODULE_CONFLICT=`，照常交给合流冲突子 agent。
2. 父仓库的 gitlink 改指到合并结果。`submodule_manifests` 里列的清单文件：没配 `submodule_manifest_command` 时，把文件里的旧提交号（全长或缩写）换成合并结果再三方合并；配了就执行它（环境变量 `SUPERH_SUBMODULE_PATH`、`SUPERH_SUBMODULE_COMMIT`、`SUPERH_SUBMODULE_OLD`、`SUPERH_MANIFEST`）。清单合不干净时留给子 agent。
3. lane 自己在子模块里的分支只快进到合并结果，lane 里的子模块检出跟着切过去，build-verify 和 `verify_command` 用的就是合并后的代码。
4. rebase 结束后执行 `submodule_check_command`（例如清单校验），失败时记为 held（`hold_kind=submodule`），sprint 分支不动。
5. ff 进 sprint 分支之后，子模块主线分支只快进到新的 gitlink（不 force）。`submodules` 那一项配了 `push: <remote>` 时，再把主线推到这个 remote，同样只快进（issue #41）。然后在主 worktree 执行 `git submodule update -- <路径>`。这一步不依赖 `submodules` 配置：任何在主 worktree 里检出了的子模块，指针变了都会 update，否则主 worktree 会显示子模块有改动，下一次合流因为主 worktree 不干净而 halt。update 之前先从 lane 的子模块借来它的提交，主 worktree 里已经有的就不用去 url 取。

`submodules` 的值可以是主线分支名（0.5.5 的写法），也可以是 `{branch: <主线>, push: <remote>, branch_prefix: <lane 分支前缀>}`。`branch_prefix` 留空时用 lane 分支的前缀。

**本机路径的 url（issue #40）**。git 2.38.1 起，子模块命令默认拒绝 file 传输（`protocol.file.allow=user`）。子模块 url 是本机路径的项目，合流后的 `git submodule update` 会报 `transport 'file' not allowed`，主 worktree 的子模块停在旧提交上。脚本只给自己的子模块命令（submodule update、lane 初始化、从别的克隆 fetch、推送主线）加 `-c protocol.file.allow=always`，不改用户的 git 配置。update、快进、推送失败时只告警，sprint 分支已经合入了，不回退。告警记在 lane 的 `submodule_warn` 里，tick 的 `submodule_warn` 和 `attention`（阶段 `submodule-warn`）、看板都会列出。主 worktree 的子模块检出和指针对不上时，`postmerge` 先给出 `NEXT=submodule-update`，调度者执行 `superh.py submodule-update` 修好再继续收口；修不好就 halt。主线没能快进或推送失败的，人修好原因后执行 `superh.py submodule-advance`。

**lane 从哪里取子模块（issue #41）**。integrate 用 `commit-tree` 生成的合并提交只在主 worktree 的子模块仓库里（`.git/modules/<路径>`），url 那边没有。lane 按 url 初始化子模块时，sprint 分支指向这种提交就取不到。所以 prepare 对 `submodules` 列出的子模块，在 lane 里执行 `git -c submodule.<name>.url=<主 worktree 的子模块 git 目录> submodule update --init`：url 只对这一条命令改写，共享配置里还是原来的 url。lane 的子模块是一个独立克隆，`origin` 指向主 worktree 的子模块仓库，检出在本路分支 `<branch_prefix><KEY>`。用 `--reference` 也能取到提交，但 lane 会通过 alternates 依赖主 worktree 的对象库，那边 gc 之后 lane 可能坏掉，所以没用它。prepare 先做这一步，再执行 `prepare_command`；项目自己的 `git submodule update --init` 看到子模块已经在正确的提交上，不会再去 url 取。

**worker 不动主线（issue #40）**。worker prompt、lane 模式的约束（pipeline.md §−1 (c′)）和子 agent 的后缀都写明：子模块里只提交到本路分支，不快进、不合并、不推送子模块主线，项目惯例写了直接快进的也一样。后缀按模式区分：lane 模式写「主线由 integrate 前移」；run-inline 模式写「主线由主 agent 在 B4 之后用 `submodule-advance` 前移」，并说明 review 不要把这一步判成违规。仓库有 `.gitmodules` 但没配 `submodules` 时，`start-run` 和 `doctor` 输出一行 `WARN=`。

**run-inline 的主线前移（issue #41）**。run-inline 没有 integrate。pipeline.md B4 在打 done tag 之后执行 `superh.py submodule-advance`：取当前分支 HEAD 上的指针，fetch 主线所在的 remote，确认指针是 `<remote>/<主线>` 的后代，快进本地主线，按 `push` 推送。不是后代、或者本地主线和指针分叉时 halt，不 force。codex 修复（B2.3）改了子模块里的文件、没在子模块里提交时，`harness-commit.py 4` 输出 `SUBMODULE_DIRTY=<路径>` 并 halt：它只 stage 父仓库的指针，收不了子模块里的文件。

**子模块里的递增编号（issue #41）**。`sequences` 的 glob 落在 `submodules` 列出的路径下时，§7.7 的顺延进子模块做：按各个父提交上的 gitlink 在子模块里列出编号文件，本路新增的是 base 和 lane 两个 gitlink 之间新增的文件；改号在 lane 的子模块里 `git mv`，本路在子模块和父仓库里改过的文件里对旧文件名的引用一起换，先在子模块的本路分支上提交（`RENUMBER_SUBMODULE_COMMIT=`），再在父仓库提交新的 gitlink。之后 rebase 里的 gitlink 冲突照上面的第 1 步合并。没列在 `submodules` 里的子模块不支持，`start-run` 给出 `WARN=`。

合流在主 worktree 里串行执行，两路不会同时快进子模块主线。`cleanup` 删 lane worktree 之后，把这一路留在子模块里的分支（lane 分支同名的、`<branch_prefix><KEY>`、lane 检出过的）删掉，前提是已经并入主线或 sprint 分支的 gitlink；没并入的不删，看板列出来。之前留下的可以用 `superh.py submodule-branches` 列出、`--prune` 删除，还检出在某个 worktree 里的跳过。它按每个子模块的 `branch_prefix` 找分支，也列出子模块各个 remote 上的（`refs/remotes/<remote>/<前缀>*`，`--fetch` 先刷新），并入了主线（本地主线、`<remote>/<主线>` 或 sprint 分支的 gitlink）的算已并入。远端分支只在 `--prune --remote` 时删除。

### 7.9 负载抖动的记录

worker 跑全量测试失败、单独重跑通过时，常按「负载抖动」处理继续往下走，判断依据没有留下来（issue #37）。子 agent 的 prompt 后缀要求这时先执行 `superh.py flaky <KEY> --test <用例> --excerpt-file <失败输出>`，说不出用例名的不能按抖动处理。命令把用例名、输出摘录、当时的 load average 和 CPU 数记进 `flaky.json`。integrate 在 ff 之前把这一路的记录写成 spec 末尾的一张表（`### 负载抖动记录（super-harness）`），作为 lane 上的一个提交，输出 `FLAKY_RECORDED=`。同一个用例在两路以上被判为抖动时，tick 的 `flaky_repeat` 和看板列出它，由人决定修用例还是用 `flaky --known` 登记为已知抖动。负载高时让全量测试排队用 `build_slots`（§4.1 的编译令牌）。

### 7.10 合流钩子

有些编号写在文档内容里（改进登记 `IM-nnn`、拍板题 `Qnnn`），几路各自找「下一个号」会撞号，`sequences` 只看文件名，管不到（issue #45）。`parallel.yaml` 的 `integrate_hook_command` 在每次合流时执行：在 lane worktree 里，rebase 之后（没 rebase、直接 ff 的 lane 也执行），build-verify 和 `verify_command` 之前。环境变量给出 sprint 分支 head（`SUPERH_SPRINT_HEAD`）、本路提交在 sprint 分支上的起点（`SUPERH_LANE_BASE`）、开 lane 时的 sprint 提交（`SUPERH_PREPARE_BASE`）、是否 rebase 过（`SUPERH_REBASED`）和 `SUPERH_KEY`。

命令留下的改动作为 lane 上的一个提交 `chore(<KEY>): integrate hook`（命令自己提交也可以，但不能把 HEAD 挪到别处），输出 `INTEGRATE_HOOK=changed` 和 `INTEGRATE_HOOK_COMMIT=`；没改动时 `INTEGRATE_HOOK=ok`。改动了 lane 时 `verify_command` 一定会跑。失败、超时、提交不了时，lane 退回执行前（`reset --hard` 加 `clean -fd`），记为 held（`hook`），输出 `INTEGRATE_HOOK=failed` 和 `HOOK_OUTPUT<<` 段，sprint 分支不动。合流被挂起后重跑 integrate，命令会再执行一次，所以它要能重复执行。

## 8. 收口

ff 之后，调度者在主 worktree 里按 pipeline.md 的调度模式执行 B4 第 0 步（codex-skipped marker）、B4 build-sync，然后 `mark done` 和 `cleanup`。epic 的最后一条 story 收口后，下一轮 tick 给出 `retro`，按 pipeline.md 的阶段 ⑥ / ⑥.5 / verdict 门执行。

这几步都要写共享账本，所以全部串行。`parallel.yaml` 配了 `lane_cleanup_command` 时，`cleanup` 和 `abandon` 在删 worktree 之前执行它（环境变量带 `SUPERH_KEY`、`SUPERH_WORKTREE`、`SUPERH_BRANCH`），用来回收这一路在共享缓存里的产物；`post_epic_command` 由调度者在 epic retro 之后用 `superh.py post-epic <N>` 执行，有 lane 在跑时推迟到它们都停下（issue #26）。两者失败都只告警。0.3.0 之前这里还有 ⑤.5 测试阶段（已移除），基本测试改由 B1 和 §7.5 的合流验证门负责。

收口的任何一步都可能被打断，所以调度者不按固定顺序执行，而是每步之前跑一次只读的 `superh.py postmerge <KEY>`，由它根据磁盘上的事实给出下一步：

| 事实 | NEXT |
|---|---|
| done tag 不存在，harness-state 为 `sync`（或为 `codex` 且 marker 还没写） | `sync`：按需写 marker，build-sync，commit，打 done tag |
| done tag 不存在，harness-state 为 `tag-only`（build-sync 已 commit） | `tag` |
| done tag 存在，tag 所在提交里 sprint-status 的这条 story 不是 done（tag 打在了 sync 之前，issue #45） | `sync`，另输出 `WARN=done tag 打早了` |
| done tag 存在 | `finish` |
| 其他 | `halt` |

marker 只在文件不存在时写，避免重跑时 `skipped_at` 变化把文件弄脏、再被 build-sync 当成新改动提交。sync 一步用 `harness-commit.py build-sync <KEY> --commit --tag`：脚本自己 commit，commit 成功才打 done tag，commit 失败输出原因、不打 tag；返回 skip 时照样打 done tag，否则会一直停在 `sync`。done tag 已经存在、却打在 sync 之前的提交上时，它把 tag 挪到 sync 提交上。

## 9. 失败与恢复

| 情况 | 结果 | 恢复 |
|---|---|---|
| bmad-build-auto 停在 intent gap 这类有推荐读法的问题上 | 不停。worker 按 answer-policy 选推荐项，`superh reopen` 写进 spec、commit、续跑，决定进收件箱（`decision_mode: proceed`，默认） | 用户批量 `confirm`；不同意就 `override <ID> --answer`：没合入的 lane 回退到决定之前的提交（`reopen` 会把停下时的 spec 单独 commit 一次，回退点就是它），换上新答复重新排队；已合入的只记录 |
| worker 报 blocked / failed | 只停这一路。`blocked_policy: continue` 时它不再挡串行顺序、epic 屏障和 retro 屏障 | 要回答问题的用 `superh resume <KEY> --note`（写进 spec、改 status、commit、挪 `followup-start`、重新排队）；其他的接手 session 修好后 `superh retry <KEY>`，worker 按 harness-state 续作 |
| `resource_acquire` 失败 | 记为 held（`resource`），worker 不启动 | 把资源准备好后 `superh retry <KEY>` |
| worker 派 B1 / B2.3 / B3 时没带 harness 后缀 | launch 输出 `PROMPT_SUFFIX_MISSING=`，记一条 `audit` 进收件箱，这一路照常合流 | 用户看 spec 里那一步的记录，需要时开复审 chore |
| 环境没起（配了 `env_check_command`） | launch 前、verify_command 前先执行 `env_up_command`；还不行记为 held（`env` / `verify-env`），worker 不启动、sprint 分支不动 | 把环境起好后 `superh retry <KEY>`（`env`）或 `superh integrate <KEY>`（`verify-env`） |
| worker 退出但没有回报 | failed | 看 `logs/<KEY>.attempt-N.stream.jsonl`，然后同上 |
| worker 把子 agent 或命令放到后台后结束了本轮 | failed，DETAIL 写明是后台任务被一起结束；worktree 可能留有没提交的半成品 | `superh retry <KEY>`。lane 没有 commit 也没有 spec、工作区却不干净时，retry 会拒绝并列出 `DIRTY=`，确认不要后用 `retry <KEY> --reset` 恢复到 start tag |
| worker 退出后还有容器挂载着 lane worktree | launch 和 retry 输出 `ORPHAN_CONTAINER=` | 确认是子 agent 留下的后 `docker stop <id>` |
| 调度者会话结束 | 在跑的 worker 随之结束，显示为 crashed | 下次 `/super-harness:run` 自动 retry 一次 |
| worker 自己的会话撞上 API 限流（issue #45） | rate_limited，不并进 failed；恢复时间从报错文字解析，解析不出按一小时后。一路限流不影响派发，30 分钟内两路以上撞上 weekly limit 时停派新 lane | 到点后 tick 给出 `rate-retry`，调度者执行 `superh retry --rate-limited`；weekly 先试一路，跑满 5 分钟没再撞上限再放开其余的；没到点时调度者在后台跑 `superh rate-wait` |
| retro_gate=block 时 worker 的 Finalize 提交被钩子拦下（issue #39） | worker 回报 blocked，halt 里写 `retro_gate`；tick 认出来，不当普通 blocked 留给人 | tick 先给出 `retro-gate`（调度者跑 pipeline.md §0.A.0），兑现后给出 `regate`：`superh regate <KEY>` 存起没提交的改动、rebase 到 sprint 分支、放回改动、挪 start tag 和 baseline_revision、重新排队，worker 补上 Finalize 的提交。冲突时 halt 并列出文件 |
| 内存吃紧，worker 被宿主回收（issue #34） | reclaimed，不并进 crashed；可用内存低于 `mem_min_available_gb` 时不再派发新 lane，launch 自己也检查（`STATUS=mem-low`、退出码 5） | 内存回来后 tick 给出 `mem-retry`，一次一路，每路最多自动 2 次。编译多的项目配 `build_slots`，让编译经过 `superh.py build-slot` |
| 配额耗尽 | 不再派发新 lane，等在跑的结束后 halt | 额度恢复后 retry |
| 磁盘余量低于 `disk_min_free_gb`（issue #31） | 不再派发新 lane，合流推迟；prepare / launch / integrate 自己也会检查，输出 `STATUS=disk-low`、退出码 5，lane 不动。没有 lane 在跑时执行一次 `disk_cleanup_command`（配了的话），仍不够就 halt | 腾出空间后重新执行 `/super-harness:run`，派发和合流自动恢复 |
| worker 因磁盘写满失败 | disk_full，不并进 blocked / crashed / failed | 余量回来后 tick 给出 `disk-retry`，调度者执行 `superh retry --disk-full`；每路最多自动 2 次，之后留给人 |
| build-verify 或 `verify_command` 因磁盘写满失败 | 输出 `STATUS=disk-full`、退出码 5，lane 仍是 integrating，不记成 `hold_kind=verify`；余量回来后重新合流。连续 3 次记为 held（`disk`） | 腾出空间后重跑 `superh integrate <KEY>` |
| spec 被截断（磁盘写满时只剩 0 字节或不到备份的一半） | launch 结束时输出 `WARN=`；下一次 retry 或 launch 前从 `lanes/<KEY>.spec-backup.md` 恢复，输出 `SPEC_RESTORED=`，看板也会列出 | 核对恢复后的 spec；短版本留在 `lanes/<KEY>.spec-short-*.md` |
| 合流代码冲突 | conflict，rebase 现场保留在 lane worktree；输出 `CONFLICT_ATTEMPT=`、`CONFLICT_WITH=`、`MERGE_FIX=allowed|person` | 第一次冲突派子 agent。再次冲突时，只有上次冲突之后 sprint 分支又合入了改过这些文件的提交、总次数不超过 3 次，才再派一次；同一次 rebase 没解完的交给人（issue #33）。人工解决冲突并 `git add` 后再跑 `/super-harness:run`，tick 发现冲突文件都已解决，会把这一路送回 integrate，由它完成 `rebase --continue` |
| 递增编号撞号（issue #35） | rebase 之前自动顺延，`RENUMBERED=`；顺延或 `sequence_renumber_command` 失败时 held（`sequence`），lane 退回顺延之前 | 手工改号（或修好命令）并 commit，重跑 `superh integrate <KEY>` |
| rebase 时内容变了的提交没通过 `rebase_commit_check_command`（issue #45） | held（`rebase_check`），sprint 分支不动 | 在 lane 里 `git rebase -i` 修好那个提交后重跑 `superh integrate <KEY>`；接受它就加 `--accept-rebase-check` |
| launch / integrate 的后台调用到时限被结束（issue #61） | 干活的进程在自己的会话里，不受影响；tick 把这一路放进 `orphaned` | 调度者起一个 `superh watch <KEY>` 接着等，结束后读 `LAUNCH_OUTPUT=` / `INTEGRATE_OUTPUT=` |
| 合流验证失败（`verify_command` 或 build-verify） | held（`verify` / `build-verify`），sprint 分支不动，完整输出在 `VERIFY_LOG=` | 第一次由调度者 `superh resume <KEY> --note` 交回 worker 修（issue #61）；之后或环境问题由人处理 |
| ff 成功之后的记录步骤出错（issue #52） | 不挂起：当场走 already-merged 分支补记，调用栈写进 `ERROR_LOG=` | 不用处理 |
| 两路把延后项互相交给对方（issue #49） | 后合流的那一路输出 `MUTUAL_DEFER=` 和 `WARN=`；交给的 story 已经收口的，build-sync 导入成 `needs-review` | 看板和 `epic-verify/epic-<N>.md` 列着，指定一方做，或在 retro 里分诊 |
| `integrate_hook_command` 失败（issue #45） | held（`hook`），lane 退回执行前，sprint 分支不动 | 修好命令或 lane 里的内容并 commit，重跑 `superh integrate <KEY>` |
| `epic_verify_command` 没通过（issue #45） | 输出 `WARN=`，看板列出，结果写进 `epic-verify/epic-<N>.md` 交给 retro；不停止运行 | retro 的发现里处理 |
| 子模块指针冲突（issue #36） | 配了 `submodules` 的自动合并，`SUBMODULE_MERGED=`；子模块里真有代码冲突时 `SUBMODULE_CONFLICT=`，交给子 agent；`submodule_check_command` 失败时 held（`submodule`） | 修好指针或清单并 commit，重跑 `superh integrate <KEY>` |
| 合流后子模块 update、主线快进或推送失败（issue #40、#41） | 只告警，记进 lane 的 `submodule_warn`，tick 的 `attention` 和看板列出；检出没跟上时 `postmerge` 给出 `NEXT=submodule-update` | `superh submodule-update`；主线和推送修好原因后 `superh submodule-advance` |
| 合流过程中调度者被打断 | lane 停在 integrating，或 ff 已完成但状态没记下 | 下次 tick 把它送回 integrate：先结束上次留下的进程组，按 §7.4 续上。被打断超过 2 次记为 held（`interrupted`） |
| prepare 中途被打断（例如 `prepare_command` 运行时会话被关） | lane 停在 preparing | 进程还活着就显示为进行中，不动它。进程已不在时 tick 把它放回 launch 列表；prepare 先结束残留进程组，确认分支没有新提交、没有 harness tag，再清理现场重做；确认不了，或被打断超过 2 次，就记为 held |
| integrate 因 lane 自身的问题失败（lane worktree 不干净、rebase 无法继续、lane 分支或 worktree 不见了等） | held，`hold_kind` 说明原因，sprint 分支不动 | 按看板上的接手提示处理后重跑 `superh integrate <KEY>`。sprint 分支在合流途中被移动这类可重试的失败输出 `RETRYABLE=yes`，连续 3 次才记为 held |
| 另一个会话正在调度 | `STATUS=locked`，退出码 4 | 等那个会话结束；确认它不再调度后 `start-run --take-over`（§4.3） |
| launch 在两次落盘之间被打断 | phase=launched 但没有本次 attempt 的 proc 记录，显示为 queued | proc 记录写在启动 claude 之前，没有它就说明 worker 从没启动过；launch 直接重新启动 |
| 收口中途被打断 | lane 停在 merged | 下次 tick 进入 post-merge，`postmerge` 从第一个没完成的步骤继续（§8） |
| 收口在 sync 步骤里被打断（marker 已写或 build-sync 已暂存，未 commit） | 主 worktree 是脏的 | `start-run` 核对脏文件是否全部属于某个 merged、无 done tag 的 lane 的收口产物（sprint-status、deferred-work、该 lane 的 marker）。是则报 `MAIN_CLEAN=resumable` 放行，重跑 build-sync 时一并提交；混进任何其他文件仍然 halt |
| 补进 lane 的文件没被 .gitignore 忽略 | prepare 失败，lane 记为 held | 按输出的 `GITIGNORE=` 行补 `.gitignore` 并提交，`abandon --yes` 后重新排队 |
| rebase 后 build-verify 不通过 | held，sprint 分支不动 | 在 lane 里修好并 commit，重跑 `superh integrate <KEY>`（0.3.1 起 integrate 接受这种 held 的 lane） |
| rebase 后 `verify_command` 不通过 | 超时先自动重跑 `verify_timeout_retries` 次；仍不通过 held，sprint 分支不动 | 在 lane worktree 里修好并 commit，重跑 `superh integrate <KEY>`（retry 会重启 worker，而 worker 看到状态已是 sync 会直接回报 ready，修不了测试） |
| build-sync halt | 全局 halt | 按 pipeline.md §3 halt 模板 |
| 放弃某一路 | `superh abandon <KEY> --yes`：删 worktree、分支，以及这条 story 没有 done 的 `harness/<KEY>/*` tag | story 回到 backlog，可以重新排队 |

## 10. 调度层依赖的流水线契约

`superh.py` 和调度手册依赖下面这些东西。它们现在和调度层在同一个 plugin 里，改动时一起改、一起跑 `superh_test.sh`：

- `pipeline.md`：worker 按 lane 模式、调度者按调度模式执行，两种模式的差异写在对应步骤上；
- `harness-commit.py build-verify` / `build-sync` 的 `STATUS=` 输出和退出码契约；
- `harness-state.py` 的续作路由（`next_action_code`）；
- `harness_config.get_artifacts_root()`、`harness_spec.TERMINAL_STORY_STATUSES`；
- `harness/<KEY>/{start,built,followup-start,followup,done}` tag 的语义。

配置在 `.claude/harness/parallel.yaml`，由 `deploy_assets.sh` 在缺失时投放（有 0.1.0 的 `.claude/super-harness/config.yaml` 就原样搬过来，否则用模板），之后不覆盖。只有旧配置时 `superh.py` 拒绝运行，避免静默用默认值。

## 11. 已知限制

- 依赖信息要靠 `deps_overrides`、`story_dependencies` 或 `depends_on`。都没有时默认串行，不会自动推断。
- 不预测文件级的冲突。两条声明为独立的 story 改到同一段代码时，要到合流时才发现。
- epic retro 串行执行；跨 epic 的并行受 retro 屏障限制，可以关掉 `retro_barrier`，但 pre-commit gate ① 仍会按 `retro_gate` 设置拦截。
- worker 默认用 `bypassPermissions` 无人值守运行。
- 调度者会话结束会带走在跑的 worker。
- 进程启动时间在 macOS 上用 `ps -o lstart=` 读取，这条路径只在 Linux 上实测过。
- `verify_command` 在合流队列里串行执行，跑多久合流就卡多久。全量测试很慢的项目，建议只放合流最容易打破的那部分（编译、类型检查、核心包的单测）。
- 合流验证门只看 `verify_command` 的退出码，不区分不稳定的测试和真失败。偶发失败时直接重跑 `superh.py integrate <KEY>` 即可。worker 那一侧的抖动判断有记录（§7.9），合流验证这一侧没有。
- 子模块自动合并只处理 `submodules` 里列出的、主 worktree 或 lane 里检出了的子模块，并且需要 git ≥ 2.38（`merge-tree --write-tree`）。嵌套的子模块不处理。
- 递增编号只在合流时顺延，引用编号的地方如果既不在本路改过的文件里、也没有 `sequence_renumber_command` 处理，要靠 `verify_command` 发现。
