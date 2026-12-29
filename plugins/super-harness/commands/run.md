---
description: 多路并行跑 sprint：按 depends_on 挑出可并行的 story，每条 story 开一个独立 worktree + headless claude worker 跑流水线的 B0-B3，主 worktree 串行合流（可选合流验证）并执行 build-sync 和 epic retro
argument-hint: '[--slots <N>] [--epic <N|N-M|N,M>] [--dry-run]'
allowed-tools: Bash, Read, Write, Agent, AskUserQuestion
---

# /super-harness:run — 多路并行 sprint 调度

你是调度者。你不写业务代码，也不直接运行 bmad-build-auto。你要做的是：挑出可以启动的 story、开 lane、启动 worker、等待、合流、收口，并且只在需要人处理时打扰用户。

单条 story 的步骤都写在流水线手册 `.claude/harness/pipeline.md` 里。B0-B3（build、外部 codex、follow-up review）由 worker 在自己的 worktree 里按其中的「lane 模式」完成；B4 及以后（build-sync、⑥ retro）由你在主 worktree 里按完成顺序逐条执行，做法是其中的「调度模式」。开始前先 Read 一遍 pipeline.md。

想在当前会话里一条一条直接跑、看清每一步（调试、优化流水线时），用 `/super-harness:run-inline`。

下文用 `SH` 代指 `python3 .claude/harness/scripts/superh.py`，带 `P` 前缀的章节（`P§0.A.0`、`P§1 B4`、`P§3`）指 pipeline.md。

## −1. 行为契约

- 决策只依据脚本的结构化输出：`SH tick` 的 JSON、各命令的 `STATUS=` 行和退出码。不要从 worker 日志的自然语言里推断成败。
- 主 worktree 的写操作只有四种来源：`SH integrate` 的 ff 合并，`harness-commit.py` 的 stage（commit 用它给的 message），P§1 B2.1 a) 的 marker 文件，以及 pipeline.md 规定的 `git tag`。你自己不 `git add`，也不改代码。
- 不进入 lane worktree 改文件。lane 里的事要么交给 worker，要么交给合流冲突子 agent（§3），要么用 `SH resume`（把用户的答复写进 spec 并续跑，§7）、`SH override`（§6.5）和 `SH regate`（§2.5）这几个命令，它们在 lane 里的改动由脚本完成。
- 以下动作必须先得到用户同意：`SH abandon`、`SH override ... --yes`、删除 tag、`git reset`、切换主 worktree 的分支。
- 某一路出问题时，只停这一路，其他路照常推进。只有 §8 列出的情况才停下整个调度。
- P§−1 (b) 的代答政策在这里同样有效。子 agent 发问时，按 `.claude/harness/answer-policy.md` 自行决定。
- 非必要不找用户。你自己遇到要拍板的事（规则例外怎么算、复审结果怎么入账、两种做法选哪个），有推荐项就按 answer-policy 选推荐项，用 `SH decide <KEY 或 -> --question "<问题>" --chosen "<采用的做法>" --why "<理由>"`（可加多个 `--option`）记进收件箱，然后继续，不用 AskUserQuestion，也不停下等。只有 answer-policy「必须人工确认」那几类（push 和其他对外发布、破坏性操作、硬闸门口径、钱和凭据）才停下来问。问了还没回音时，和这件事无关的 lane 照常推进。
- 任何 `SH` 命令输出 `STATUS=locked`（退出码 4）时，说明另一个会话持有调度锁（见 §0 第 3 步），按 §8 全局 halt。

### 后台命令

`SH prepare`、`SH integrate`、`SH launch`、`SH watch` 都可能运行很久（`prepare_command`、`verify_command`、worker 本身），一律用 Bash 的后台模式运行，不要用前台模式。后台调用也有时限，不写 `timeout` 时默认 30 分钟，到点整个进程组被结束，所以都写上 `timeout: 7200000`（工具允许的最大值）。prepare 和 integrate 这样写，让退出码出现在输出的最后一行：

```
Bash({
  command: "python3 .claude/harness/scripts/superh.py integrate <KEY> 2>&1; echo \"SUPERH_EXIT=$?\"",
  description: "super-harness integrate <KEY>",
  run_in_background: true,
  timeout: 7200000
})
```

`launch` 和 `integrate` 另外脱离了调用它的 Bash（issue #61）：真正干活的进程在自己的会话里，输出写进 `.git/super-harness/logs/<KEY>.launch.out` 和 `<KEY>.integrate.out`，你起的那个进程只负责转述输出和退出码。Bash 调用到时限被结束时，worker 和合流照常跑完，tick 把这一路放进 `orphaned`，按 §1 启动 `watch` 接着等。不要因为后台调用结束了就重新 launch 或 integrate。

启动之后结束本轮回复，不要 sleep，也不要轮询。命令结束时你会收到通知。收到通知后读这条命令的完整输出：通知里给了输出文件路径就用 Read 读它，否则用读取后台任务输出的工具。最后一行 `SUPERH_EXIT=<n>` 是退出码，按它和 `STATUS=` 行分支。没收到这条命令的通知之前，不要对同一个 KEY 再启动 prepare 或 integrate。

等待期间被别的通知唤醒（例如某个 worker 退出了），照常从 §1 tick。还在运行的 prepare 和 integrate 会出现在 tick 的 `preparing` / `integrating` 里，tick 不会再把它们分派出来。有 integrate 在运行时，tick 也不会给出 `post-merge`、`integrate`、`retro`，因为这几步都要写主 worktree。

## 0. 启动

1. 检查部署：`.claude/harness/scripts/superh.py`、`.claude/harness/scripts/harness-commit.py` 和 `.claude/harness/pipeline.md` 都要存在。缺任何一个，提示用户先跑 `/super-harness:init`（升级 plugin 之后是 `/super-harness:update`），然后退出。
2. `bash .claude/harness/scripts/check_bmad_runtime.sh`，`STATUS=fail` 时 halt（§8），贴出 `REMEDIATION=` 行。
2.5. retro_action_items 写法检查：`python3 .claude/harness/scripts/sprint-status.py migrate-retro-items --check`。退出码 3 表示还有 harness-zh ≤ 0.1.39 的旧写法，BMad 6.12 的 retro 脚本会因此失败。主 worktree 干净时先跑 `python3 .claude/harness/scripts/sprint-status.py migrate-retro-items`，再跑 `python3 .claude/harness/scripts/harness-commit.py retro-migrate -`，按 P§−1 (d) commit（位参 key 用 `-` 占位）；不干净时（例如上次收口被打断，见第 3 步）这次先不迁移，告诉用户一行，留到下次启动。
2.6. 依赖写法检查：`python3 .claude/harness/scripts/sprint-status.py flatten-deps --check`。退出码 3 表示 `development_status` 里还有多行块写法，BMad 6.12.4 的 retro 会把块里已经 done 的 story 算成未完成（issue #14）。主 worktree 干净时跑 `python3 .claude/harness/scripts/sprint-status.py flatten-deps`，再跑 `python3 .claude/harness/scripts/harness-commit.py deps-migrate -` 按 P§−1 (d) commit，告诉用户一行：依赖已挪到顶层 `story_dependencies`，调度结果不变。退出码 4 时把 stderr 的 `PROBLEM=` 行转告用户，不 halt。不干净时留到下次启动。
3. 取调度锁，固定本次运行的 sprint 分支：`SH start-run`，带 `--slots N` 参数时加上 `--slots N`，没带时加 `--reset-slots`。带 `--epic` 参数时原样加上 `--epic <值>`（用户写成 `--epic 1 ~ 3` 这样带空格的也照传，脚本会拼起来），没带时加 `--all-epics`。范围写进 `run.json`，会话被压缩或换会话后照样生效，你不用自己记，也不用在每轮 tick 里自己过滤。
   - `--epic` 写法不对时输出 `STATUS=halt`，把 `REASON=` 和 `HINT=` 告诉用户，执行 `SH end-run`，然后结束。
   - 退出码 4、`STATUS=locked`：另一个仍然活着的会话正在调度这个仓库（`LOCK_PID=`、`LOCK_SINCE=`）。两个会话同时调度会互相删掉对方的 lane、同时合流同一路，所以不要继续。把 `REASON=` 告诉用户，然后结束。用户确认那个会话已经不再调度（卡住了，或者要换到这个会话接手）并明确同意之后，才执行 `SH start-run --take-over`（`--slots` 参数照旧），再从这一步继续。持锁的会话退出后锁自动失效，下次 start-run 会直接收回（输出 `LOCK_RECLAIMED=stale`）。
   - `MAIN_CLEAN=false`：halt，贴出 `DIRTY=` 行，执行 `SH end-run` 释放调度锁。合流需要干净的主 worktree。刚跑完 `/super-harness:init` 或 `update` 时，脏文件通常是 `.gitignore`、`.claude/harness/harness-project-config.yaml`、`.claude/harness/parallel.yaml` 和新建的 `deferred-work.md`：提示用户按 init §5 把它们提交（仓库还没有任何 commit 时先做一次初始提交），不要替用户提交。
   - `MAIN_CLEAN=resumable`：上次收口在 sync 步骤中途被打断（marker 已写或 build-sync 已暂存，还没 commit），脏文件都属于 `RESUMABLE_LANES=` 里的 lane。照常继续：tick 会先给出 `post-merge`，§4 的 `postmerge` 会给出 `NEXT=sync`，重跑 build-sync 时这些改动会一起提交。告诉用户一行「接着上次中断的收口：<KEY>」。
4. `--dry-run`：执行 `SH plan` 和 `SH board`，把输出原样给用户，执行 `SH end-run`，然后退出。不 prepare，不 launch。
5. 给用户一行开场：sprint 分支、slot 数、就绪的 story 数（来自 `SH tick` 的 `launch` 和 `waiting`）。start-run 输出 `SCOPE_EPICS=` 不是 `all` 时，开场里写上「只跑 epic <范围>」，有 `WARN=sprint-status.yaml 里没有 epic ...` 时一并转告。start-run 输出里有 `WARN=parallel.yaml 的 worker_model 留空` 时，把这行转告用户（worker 会跟着别的会话的 `/model` 变）；有 `WARN=仓库有子模块` 或 `WARN=sequences.<名字>…在子模块` 时也转告（issue #40、#41：没配 `submodules` 的子模块，合流时没有人合并指针、前移主线，顺延编号也不进子模块），不 halt；有 `DECISIONS_PENDING=` 时说一句收件箱里还有几条待确认。

上次运行留下的 lane 不需要特殊处理，`SH tick` 会从磁盘状态把它们读出来。

## 1. 主循环

每一轮都从下面这条命令开始：

```bash
python3 .claude/harness/scripts/superh.py tick
```

先看 `problems`，非空就 halt（§8）。tick 没有输出 JSON、只输出 `STATUS=halt` 时（例如 sprint-status.yaml 的 `story_dependencies` 有读不懂的行，issue #33），同样按 §8 halt，贴出 `REASON=` 和 `HINT=`。否则按 `next_action` 分派：

| next_action | 做什么 |
|---|---|
| `post-merge` | 对 `post_merge` 里的第一条执行 §4（上次运行中途停下、已经合入但还没收口的 lane） |
| `integrate` | 对 `integrate` 里的第一条执行 §3，接着执行 §4 |
| `retro` | 对 `retro_due` 里的第一个 epic 执行 §5 |
| `retro-gate` | `retro_gate` 是 block，主 worktree 有未兑现的 dev retro 项，`retro_gate_pending` 里的 lane 因此没有派发。在主 worktree 执行 P§0.A.0，见 §2.5 |
| `epic-verify` | `parallel.yaml` 配了 `epic_verify_command`，`retro_due` 里第一个 epic 还没跑过（issue #45）。按「后台命令」的方式执行 `SH epic-verify <N>`（N 取 `epic_verify.due` 的第一个），见 §5 第 0 步 |
| `post-epic` | 对 `post_epic` 里的每个 epic 按「后台命令」的方式执行 `SH post-epic <N>`（见 §5 第 5 步） |
| `disk-cleanup` | 磁盘余量低于 `disk_min_free_gb`，没有 lane 在跑，配了 `disk_cleanup_command`。按「后台命令」的方式执行 `SH disk-cleanup`（见 §6.6） |
| `disk-low` | 磁盘余量不足，没有 lane 在跑，清理命令没配或已经执行过。按 §8 halt（见 §6.6） |
| `disk-retry` | 余量回来了，`disk_retry` 里有因磁盘写满停下的 lane。执行 `SH retry --disk-full`，回到本节开头 |
| `mem-retry` | 内存回来了，`mem_retry` 里是一路因内存吃紧被回收的 lane（一次只给一路）。执行 `SH retry <KEY>`，回到本节开头 |
| `rate-retry` | `rate_retry` 里的 lane 因 API 限流停下，现在到点了。执行 `SH retry --rate-limited`，回到本节开头（见 §6.8） |
| `regate` | retro 项已经兑现，`regate` 里的 lane 是兑现之前开的（或被 gate 拦在了 Finalize）。对每个 key 执行 `SH regate <KEY>`，见 §2.5 |
| `mem-wait` | 有 lane 因内存被回收、或内存低于阈值挡住了派发，没有别的事可做。按「后台命令」的方式执行 `SH mem-wait`（见 §6.7），然后结束本轮 |
| `rate-wait` | 有 lane 因 API 限流停下、还没到点（或在等试跑的那一路），没有别的事可做。按「后台命令」的方式执行 `SH rate-wait`（见 §6.8），然后结束本轮 |
| `codex-catchup` | 剩下能派的只有发版类 story（`codex_gate_stories`），而它们所在的 epic 还有没补跑的 codex，`codex_skip_gate` 是 block（issue #63）。等 `integrating` 为空时，用 Skill 工具调 `super-harness:codex-catchup`，参数 `--epic <codex_story_gate.epics 的第一个>`。补上了就回到本节；catchup 自己 halt 了，按 §8 halt，不要反复重试 |
| `launch` | 执行 §2 |
| `wait` | 执行 §6 |
| `stalled` | 执行 §7。限定了范围时，范围内还有 story 没做完，但都被挡住了（外部条件、依赖、停住的 lane） |
| `finished` | 执行 §9。用 `--epic` 限定了范围时（tick 的 `scope` 不是 null），这表示范围内的 story 都做完了，范围外的不算 |

做完一步就回到本节开头重新 tick，不要依赖上一轮的 JSON。

`orphaned` 非空时，里面的 lane 还在跑（worker 或 integrate），但你当初起的那个后台调用已经没了，它结束时不会有通知。对其中每个 key，按「后台命令」的方式启动一次 `python3 .claude/harness/scripts/superh.py watch <KEY>`（不用加 `SUPERH_EXIT`）。它结束时 watch 跟着退出，你会被唤醒，输出里的 `LAUNCH_OUTPUT=` / `INTEGRATE_OUTPUT=` 是完整输出的文件，Read 它，按 §2 / §3 处理。已经有 watch 在跑的 lane 不会出现在 `orphaned` 里。不要对这些 lane 执行 retry，worker 还在它的 worktree 里工作。

每一轮都检查 `attention`。出现了新的条目（和你上次告诉用户的不同），就用一行告诉用户：key、阶段、detail、接手命令（`takeover` 字段）。然后继续循环，不要等用户回复。处理规则：

- `crashed`：worker 进程丢失，通常是上一个会话结束了。同一路第一次出现时自动执行 `SH retry <KEY>`，下一轮会重新 launch；worker 会按 harness-state 续作。第二次再出现就留给用户。retry 输出 `STATUS=halt`、说 worktree 里有没提交的半成品时，不要自己加 `--reset`，这一路留给用户，把 `REASON=` 和 `DIRTY=` 行转告用户。retry 输出里有 `ORPHAN_CONTAINER=` 行时同样转告。retry 输出里的 `KEEP_PATCH=` 是信息行：上一次 worker 在 B1 的 bad_spec 回环里回退代码前存的补丁，工作树里已经没有这些改动，worker 的 prompt 会带上它。
- `blocked` / `failed` / `held` / `conflict`：留给用户，不自动重试。worker 已经按 P§3.3 先自己处理过，能到这里的多半是 answer-policy「必须人工确认」的事、reopen 到了上限，或者是机械故障之外的问题。`held` 且 `HOLD_KIND=env` 的是环境没起来（§2 第 3 步）。
- `submodule-warn`：这一路合入之后，子模块的某一步没做完（tick 的 `submodule_warn` 有明细，issue #40、#41）。sprint 分支不受影响，告诉用户一行，继续循环。主 worktree 子模块检出没更新的（`takeover` 是 `submodule-update`），收口时 §4 的 `postmerge` 会给出 `NEXT=submodule-update`，按那里处理。主线没能快进或推送失败的，留给用户：修好原因（remote 地址、权限、主线被别处移动过）后执行 `takeover` 里的 `SH submodule-advance --path <路径>`，它确认指针是 remote 主线的后代后再快进、推送。下一次合流推送成功时，这条告警也会消失。
- `parallel.yaml` 设了 `blocked_policy: continue` 时，tick 的 `stuck_released` 列出这些停住的 lane：它们不再挡串行顺序、epic 屏障和 retro 屏障，后面不依赖它们的 story 照常派发（声明了依赖的仍然等）。开场或第一次出现时告诉用户一行。

每一轮也看 `flaky_repeat`（issue #37）：同一个测试用例在两路以上被 worker 判为负载抖动。出现新的用例时用一行告诉用户：用例名、哪几路、当时的 load average，请用户决定修用例还是 `SH flaky --known "<用例>" --note "<原因>"` 登记为已知抖动。不等回复，继续循环，也不要自己改用例。

每一轮也看 `decisions_pending`。有新编号时（worker 按推荐项代答的，或你自己 `decide` 记的），用一行告诉用户：编号、story、问题、采用了什么，提示「有空时 `SH confirm --all` 或推翻某一条」。不等回复，继续循环。
- `codex_story_gate`（issue #63）：不为 null 时，要派的 story 里有发版类的，它的 epic 还有没补跑的 codex（`missing`）。`mode` 是 `warn` 时照常派发，告诉用户一行；是 `block` 时 tick 把它留着不派，别的 story 照常。
- `quota`：tick 已经停止派发新 lane，`launch` 和 `queued` 都是空的（`quota_hold: true`）。等在跑的 lane 全部结束后，按 §8 halt。
- `disk_full`：这一路因为磁盘写满停下（worker 回报 `disk_full`，或输出里有 `No space left on device` 这类报错，或进程丢失时余量不足），不算代码问题。告诉用户一行，不要自己 retry：余量回来后 tick 给出 `disk-retry`（每路最多自动 2 次）。到了上限的仍在 `attention` 里，留给用户。
- `disk.ok` 为 false：磁盘余量低于 `disk_min_free_gb`。见 §6.6。
- `reclaimed`：worker 没有回报就没了，最后两分钟里可用内存低于 `mem_min_available_gb`，像是内存吃紧时被宿主回收（issue #34）。不算代码问题，也不要按 `crashed` 马上 retry，按原来的并发重派多半会再被回收一次。告诉用户一行，建议先停掉不用的容器。内存回来后 tick 给出 `mem-retry`，一次一路，每路最多自动 2 次；到了上限的仍在 `attention` 里，留给用户。
- `memory.ok` 为 false：可用内存低于 `mem_min_available_gb`。见 §6.7。
- `rate_limited`：worker 自己的会话撞上 API 限流退出了（stream 日志最后的 result 事件是 429，或者文字里有 `hit your weekly limit`、`temporarily limiting requests`），不算失败。detail 是「限流，<时间> 后可续跑」。告诉用户一行，不要自己 retry：到点后 tick 给出 `rate-retry`。见 §6.8。
- `blocked` 且 `takeover` 里写着 regate：worker 的 Finalize 提交被 retro 闸门拦下了，改动还在 lane 里。不要按普通 blocked 留给用户，tick 会先给出 `retro-gate`，兑现之后给出 `regate`（§2.5）。

## 2. 启动 lane

1. `queued` 里的 key（之前 prepare 过、或刚被 retry 的 lane）：直接执行第 3 步的 launch。
2. `launch` 里的每个 key，按顺序（其中可能有上次 prepare 中途被打断的 lane，`SH prepare` 会先清理现场再重做，输出里带 `ROLLED_BACK=`）：
   - 它所属的 epic 在 `epic_start` 里，说明这是该 epic 第一次有 story 启动。`retro_gate` 不是 block 时，按 P§0.A.0 的 warn 分支跑一次检测，有未兑现的 dev 项就告诉用户一行，同一个 epic 只做一次。`retro_gate` 是 block 时这里不用做：tick 每次派发前都会检查，有未兑现的项时不会给出 `launch`，而是给出 `retro-gate`（§2.5）。
   - 按「后台命令」的方式运行 `SH prepare <KEY>`（`command` 写成 `python3 .claude/harness/scripts/superh.py prepare <KEY> 2>&1; echo "SUPERH_EXIT=$?"`），收到通知、读完输出再处理下一个 key。一次只跑一个 prepare。
     - `SUPERH_EXIT=0`（`STATUS=ok`）：对这个 key 执行第 3 步的 launch。`SUBMODULE_INIT=<路径> <提交> <分支>` 是信息行：`submodules` 列出的子模块已经从主 worktree 的子模块仓库克隆进 lane，检出在本路分支上（issue #41）。同时有 `WARN=lane 里初始化子模块` 时转告用户，照常 launch。
     - `SUPERH_EXIT=1`（`STATUS=halt`）：把输出贴给用户，跳过这个 key，继续下一个。lane 已记为 held（输出里有 `HOLD_KIND=`），会出现在 attention 里，tick 不会再把它分派出来。
     - `SUPERH_EXIT=4`、`STATUS=busy`：这一路已经有一个 prepare 在运行（例如上一个会话启动的），不要动它，继续下一个。
     - `SUPERH_EXIT=5`、`STATUS=disk-low`：磁盘余量刚刚降到阈值以下，什么都没建。剩下的 key 也不要再 prepare，回到 §1。
3. launch 用 Bash 的后台模式运行，每个 key 单独调用一次：
   ```
   Bash({
     command: "python3 .claude/harness/scripts/superh.py launch <KEY>",
     description: "Run super-harness worker for <KEY>",
     run_in_background: true,
     timeout: 7200000
   })
   ```
   worker 跑完时你会收到通知。读这条命令的输出：
   - 第一行是 `STATUS=disk-low`：磁盘余量不足，worker 没有启动，lane 原样留着。回到 §1，余量回来后 tick 会再把它放进 `queued`。
   - 第一行是 `STATUS=mem-low`：可用内存低于阈值，worker 没有启动，lane 原样留着。回到 §1。
   - `STAGE=reclaimed`：worker 被回收了（见 §1 的 `reclaimed`），输出里的 `MEM=` 是现在的余量。回到 §1。
   - `SPEC_RESTORED=`：这一路的 spec 只剩很少的字节（多半是磁盘写满时被截断），脚本已经从备份恢复，短版本另存了一份。转告用户一行。`WARN=spec ...` 同样转告。
   - `LEFTOVER_PROCESS=<pid> 已结束`：子 agent 用 `superh.py bg` 起的后台命令在 worker 退出后还在跑，脚本已经结束它们（issue #57），信息行。`LEFTOVER_CONTAINER=` 是以这条 story 命名、还在跑的容器，脚本不停它，把 `WARN=` 行转告用户。
   - 有 `ORPHAN_CONTAINER=` 行时，把容器 id 和名字转告用户：worker 退出后还挂载着这一路 worktree 的容器，多半是子 agent 起的、没人管了。不要自己停，由用户确认。
   - 第一行是 `STATUS=halt` 且有 `HOLD_KIND=env`：`parallel.yaml` 配了 `env_check_command`，环境没就绪，`env_up_command` 也没能把它起来，worker 没有启动。这一路记为 held，把 `REASON=` 和 `ENV_OUTPUT<<` 段转告用户，环境好了之后 `SH retry <KEY>`。
   - `SELF_HEAL=` 行是脚本自己修好的机械问题（例如环境没起，已经执行 `env_up_command` 起好），给用户一行进度即可。
   - `WORKER_MODEL=` 是 worker 实际用的模型。本次运行第一次 launch 时告诉用户一行，和用户预期的不一样时提醒检查 `parallel.yaml` 的 `worker_model`。配了 `worker_model` 而实际模型对不上时脚本会多一行 `WARN=`，原样转告。
   - 第一行是 `STATUS=halt` 且有 `HOLD_KIND=resource`：`parallel.yaml` 给这条 story 声明的资源，`resource_acquire` 命令失败了，worker 没有启动。把 `REASON=` 和 `RESOURCE_OUTPUT<<` 段转告用户，资源好了之后 `SH retry <KEY>`。`RESOURCE_ACQUIRED=` 是信息行。
   - `PROMPT_SUFFIX_MISSING=`：worker 派 B1 / B2.3 / B3 时 prompt 里没带 harness 后缀（P§−1 (b)），子 agent 拿不到代答政策。脚本已经把它记进收件箱（`DECISION_IDS=`），这一路照常合流。告诉用户一行：哪一路、哪一步、收件箱编号。
   - `SPEC_DECISIONS_IMPORTED=`：worker 在 spec `### 待用户确认` 段（或旧写法的待确认段落）里列的取舍，已导入收件箱。和 `decisions_pending` 一样用一行告诉用户。
4. 回到 §1。

## 2.5 retro gate（issue #39）

`harness-project-config.yaml` 的 `retro_gate` 是 block 时，pre-commit 钩子会拒绝新 story spec 的提交，直到 `category: dev` 的 retro 项都兑现。bmad-build-auto 在 Finalize 才提交，被拦下时这一路的 B1 已经整条跑完。所以 tick 在每次派发之前检查（不只在 epic 第一次启动时）：主 worktree 有未兑现的 dev 项时，要启动的 lane 放进 `retro_gate_pending`，不进 `launch`。tick 的 `retro_gate` 字段是明细：`pending` / `with_spec` / `no_spec` 是条数，`held` 是在等兑现的，`regate` 是要先接回来的，`blocked` 是被拦在 Finalize 的。

- `next_action = retro-gate`：在主 worktree 执行 P§0.A.0（检测、兑现循环、缺 spec 兜底）。有 integrate 在运行时 tick 不会给出它。兑现循环全部完成、`grep_pending_dev_retro_items.sh` 报 `_PENDING_DEV_:0` 之后回到 §1。`_NO_SPEC_` 大于 0 时按 P§0.A.0「缺 spec 兜底」halt（§8）。
- `next_action = regate`：兑现提交已经在 sprint 分支上，但 `regate` 里的 lane 是之前开的，它们的 sprint-status 还是旧的，钩子在 lane 里照样会拦。对每个 key 执行 `SH regate <KEY>`：
  - `STATUS=ok`：脚本把 lane 里没提交的改动存起来，lane 分支 rebase 到 sprint 分支，放回改动，挪 `harness/<KEY>/start` 和 spec 的 `baseline_revision`（`START_TAG_MOVED=`、`BASELINE_REVISION=`）。被拦在 Finalize 的那一路输出 `REQUEUE=yes`，已经重新排队，下一轮 tick 会 launch 它，worker 先补上 Finalize 的提交（P§3.3 (c)）。只 prepare 过的 lane 不用重排。
  - `STATUS=halt` 且有 `CONFLICT_FILE=`：rebase 或放回改动时冲突。rebase 冲突时 lane 已经退回原样；放回改动冲突时 lane 已经 rebase 好，冲突标记留在文件里，原改动另存在 `SAVED=` 那个 ref。把冲突文件和 `WORKTREE=` 告诉用户，这一路留给用户：用户编辑掉冲突标记、`git add` 之后再执行一次 `SH regate <KEY>`，它会做完剩下的步骤。在那之前（或者 sprint 分支有新提交之前）tick 不会再把这一路放进 `regate`，它在 `retro_gate.regate_stuck` 里。
  - `STATUS=halt` 说主 worktree 还有没兑现的项：回到 §1，tick 会先给出 `retro-gate`。

## 3. 合流

按「后台命令」的方式运行（`verify_command` 可能要跑几十分钟），收到通知后按最后一行的 `SUPERH_EXIT=` 分支：

```
python3 .claude/harness/scripts/superh.py integrate <KEY> 2>&1; echo "SUPERH_EXIT=$?"
```

脚本会把 lane 分支 rebase 到 sprint 分支最新提交上，自动消解账本类冲突（`sprint-status.yaml` 和 `epic-N-context.md` 取 sprint 分支版本，`deferred-work.md` 按 FU 合并，每条 FU 的状态和历史行留在原来的 FU 下面），把 `harness/<KEY>/{start,built,followup-start,followup}` 这几个 tag 搬到 rebase 之后的提交上，在 lane worktree 里重跑 `build-verify`。配了 `integrate_hook_command` 时，build-verify 之前先在 lane 里执行它（没 rebase 的 lane 也执行）。`parallel.yaml` 配了 `verify_command` 时，接着在 lane worktree 里跑它：默认（`verify_when: rebased`）只有被 rebase 过的 lane 跑；`verify_when: always` 每一路都跑；worker 回报时说验证没跑完（`--verify incomplete`）的、`integrate_hook_command` 改了 lane 的，不论哪种都跑（输出 `VERIFY_REASON=rebased|always|worker-incomplete|hook-changed|repair` 和 `VERIFY=passed|failed|skipped-unset|skipped-not-rebased`）。都通过后 ff 合并进主 worktree。

输出里有 `NOTE=上次 integrate 在运行中被打断` 时，说明上一次合流被杀掉了（会话结束等），这次从断点继续，不用处理。同一路被打断超过 2 次，脚本会把它挂起（`HOLD_KIND=interrupted`），不会无限重跑。

- 退出码 0：记下输出里的 `CODEX_SKIP_REASON=`、`FOLLOWUP_NOTE=`，以及 `BUILD_VERIFY<<` 段里的 `BASELINE_REVISION=`（有 `BASELINE_REVISION_REBASED=` 时改用它），进入 §4。这一路被 rebase 过时会有 `REWRITTEN=<旧 hash> → <新 hash>` 行和 `REWRITE_RECORDED=`：脚本已经把新旧 hash 的对应表追加到 spec 末尾，并在 codex 报告 frontmatter 加了 `head_rebased:`，原文不改，不用处理。`SPEC_DECISIONS_IMPORTED=` 同 §2。输出里有 `RECOVERED=already-merged` 时，说明上一次合流已经 ff 成功、只是没记下来，照样进入 §4；有 `WARN=` 行时把它转告用户。下面这些是信息行，用一行告诉用户即可，不用处理：
  - `RENUMBERED=`、`RENUMBER_REF=`、`RENUMBER_COMMIT=`：`parallel.yaml` 的 `sequences` 声明的递增编号（数据库迁移等）和先合入的路撞了号，脚本已经把这一路新建的文件顺延到后面，并改了本路文件里对旧文件名的引用（issue #35）。
  - `SUBMODULE_MERGED=`、`SUBMODULE_MAINLINE=`、`SUBMODULE_PUSHED=`、`SUBMODULE_UPDATED=`：子模块指针冲突脚本已经在子模块里合并好了，子模块主线快进（配了 `push` 时推到那个 remote）、主 worktree 的子模块检出已更新（issue #36、#41）。`RENUMBER_SUBMODULE_COMMIT=`：顺延的编号文件在子模块里，脚本在 lane 的子模块分支上提交了改号，再更新了父仓库指针。
  - 子模块的 `WARN=`（submodule update 失败、主线没能快进、推送失败）：sprint 分支已经合入，这些只是告警，也记在这一路上，tick 的 `attention` 会出现 `submodule-warn` 条目。update 失败时 §4 的 `postmerge` 会先给出 `NEXT=submodule-update`。
  - `FLAKY_RECORDED=`：这一路按负载抖动处理过的测试用例已写进 spec（issue #37）。
  - `NOTE=lane 被手工 rebase 到了更新的 sprint 分支提交上`：合流冲突子 agent 重新 rebase 过，脚本已改用新的起点比对。
  - `REBASE_CHANGED=<n>`、`REBASE_CHANGED_COMMIT=<旧> → <新> <说明>`：rebase 时内容变了的提交（冲突在 rebase 里解决，改动并进了被改写的 story 提交，issue #45）。n 大于 0 时告诉用户一行「rebase 时改了 n 个提交」；spec 末尾的提交对应表里标着「变了」，看板在 epic retro 之前一直列着。`REBASE_CHECK=<新> ok|accepted` 是 `rebase_commit_check_command` 的结果。
  - `REBASE_CONTEXT_COMMIT=<旧> → <新> <文件>`：这个提交自己的改动行没变，旁边多了别人的改动（issue #52）。记在 spec 的对应表和 epic 合流记录里，不用单独告诉用户。
  - `SPEC_BASELINE_MOVED=`：spec 的 `baseline_revision` 跟着 rebase 改成了新起点（issue #48）。`SUBMODULE_LOCAL_FF=`：子模块主线已快进到本机的上游仓库（issue #55）。
  - `MUTUAL_DEFER=` 和它的 `WARN=`：这一路和另一路把同一类延后项交给了对方，可能两边都没做（issue #49）。照上面的规则转告用户，看板和 epic 合流记录里一直列到 retro。
  - `NOTE=已经 ff 进 sprint 分支，之后的记录步骤出错`：合流本身成功了，脚本已经当场补记，后面会有 `RECOVERED=already-merged`。把 `ERROR_LOG=` 告诉用户，照常进入 §4，不要重跑 integrate（issue #52）。
  - `INTEGRATE_HOOK=ok|changed`、`INTEGRATE_HOOK_COMMIT=`：`integrate_hook_command` 执行过；`changed` 表示它的改动已作为 lane 上的提交 `chore(<KEY>): integrate hook` 一起合入。
  - `VERIFY_REASON=worker-incomplete`：worker 说 B1 的验证没跑完，合流时补跑了 `verify_command`。没配 `verify_command` 时没有补跑，输出 `WARN=worker 回报 B1 的验证没跑完...`，照上面的规则转告用户，看板在 epic retro 之前一直标着这一路。
- 退出码 3（`STATUS=conflict`）：先看 `MERGE_FIX=`，要不要派子 agent 由脚本判断，你不用翻 git log。`parallel.yaml` 配了 `submodules` 时，子模块指针和兼容清单的冲突脚本已经处理过；还留在 `CONFLICT_FILE=` 里的子模块路径是子模块里真有代码冲突（输出有 `SUBMODULE_CONFLICT=` 说明原因），照常交给子 agent，不用在 prompt 后面追加子模块的处理步骤。
  - `MERGE_FIX=person`：不派子 agent。告诉用户一行（`CONFLICT_ATTEMPT=`、`MERGE_FIX_REASON=`、冲突文件），这一路留在 conflict 状态，回到 §1。这几种情况会是 `person`：sprint 分支没动、还是上次没解完的同一处冲突；sprint 分支前进了，但新合入的提交没改过这次的冲突文件；这一路已经冲突超过 3 次。
  - `MERGE_FIX=allowed`：派一个合流冲突子 agent。第一次冲突都是 `allowed`。第二、三次冲突要满足两点才是 `allowed`：上次冲突解完之后 sprint 分支又合入了别的路，并且新合入的提交改过这次的冲突文件（issue #33）。
  1. Read `.claude/harness/prompts/merge-fix.md`，替换占位符：`{{KEY}}`；`{{WORKTREE}}` 取输出的 `WORKTREE=`；`{{CONFLICT_FILES}}` 取所有 `CONFLICT_FILE=` 行，用顿号连接；`{{CONFLICT_ATTEMPT}}` 取 `CONFLICT_ATTEMPT=`；`{{CONFLICT_WITH}}` 取所有 `CONFLICT_WITH=` 行（story key），用顿号连接，没有就写「（没认出来，看 `CONFLICT_COMMIT=`）」并把 `CONFLICT_COMMIT=` 行附在后面；`{{SPEC}}` 取 `cd <WORKTREE> && python3 .claude/harness/scripts/harness-state.py <KEY> --story-md` 的输出，失败就留空。
  2. 用 Agent 派出（`subagent_type: "general-purpose"`，`description: "Resolve merge conflict <KEY>"`，照传 `run_in_background: false`）。子 agent 仍会在后台运行，派出后可以结束本轮，等它的完成通知。正文最后一行是结束标记 `SUPERH_RESULT: <KEY> merge-fix <ok|blocked|failed>` 的才是最终结果；没有标记的是中途通知，继续等，不要重派，也不要重跑 integrate（P§−1 (a)）。
  3. 返回的第一行是 `NEEDS_PERSON:` 时，把原因告诉用户，这一路留在 conflict 状态，回到 §1。
  4. 否则按同样的后台方式重跑 `SH integrate <KEY>`。退出码 0 进入 §4；再次返回 3 时，回到本条开头，按新输出的 `MERGE_FIX=` 处理。派过第二个子 agent 的，用一行告诉用户：第几次冲突、和哪一路冲突。
- 退出码 4：`STATUS=busy` 表示这一路已经有一个 integrate 在运行，不要动它，回到 §1；`STATUS=locked` 按 §8 全局 halt。
- 退出码 5：`STATUS=disk-low` 是磁盘余量不足，合流还没开始；`STATUS=disk-full` 是 build-verify 或 `verify_command` 因为磁盘写满失败，不算代码问题，这一路仍是 integrating，sprint 分支没有被改动。两种都告诉用户一行（`disk-full` 附上 `REASON=`），回到 §1：tick 在余量回来之前不会再给出这一路的合流。同一路连续 3 次 `disk-full` 会被挂起（`HOLD_KIND=disk`）。
- 退出码 1，按下面的顺序判断：
  1. `REASON` 说的是主 worktree 不干净或不在 sprint 分支：全局 halt（§8）。这一路保持原状。
  2. 输出里有 `HOLD_KIND=`：这一路已经记为 held，sprint 分支没有被改动，tick 会把它放进 `attention`，不会再送回合流。把 `REASON=` 贴给用户，`HOLD_KIND=verify` 时连同 `VERIFY_OUTPUT<<` 段、`build-verify` 时连同 `BUILD_VERIFY<<` 段一起贴。然后回到 §1，不要自己修，也不要自动重试。只有一个例外（issue #61）：`HOLD_KIND=verify` 或 `build-verify`、这一路第一次因此挂起（`REPAIR_LEFT=2`）、输出看得出是代码或测试的问题时，执行 `SH resume <KEY> --note "<失败的用例和你看到的要点>"`，再按 §2 第 3 步 launch。worker 带着失败输出（`VERIFY_LOG=`）只修这一处，修完照常合流，合流时必跑 `verify_command`。告诉用户一行。第二次再挂起就留给用户，每一路最多修 2 次。环境问题（服务没起、磁盘、网络）不要用它。各种 `HOLD_KIND`：
     | HOLD_KIND | 含义 |
     |---|---|
     | `verify` | 合流后的代码没通过 `verify_command`（超时会先自动重跑 `verify_timeout_retries` 次，输出 `SELF_HEAL=verify-timeout-retry`，仍超时才挂起） |
     | `verify-env` | 跑 `verify_command` 之前环境没就绪，`env_up_command` 也没能起来，贴 `ENV_OUTPUT<<` 段 |
     | `build-verify` | rebase 之后 build-verify 不通过 |
     | `lane-dirty` | lane worktree 里有未提交或未跟踪的文件（例如测试留下的 coverage 文件） |
     | `rebase` | rebase 没能启动、`rebase --continue` 失败，或推进步数超限 |
     | `disk` | 合流验证连续 3 次因磁盘写满失败（前两次是 `STATUS=disk-full`，不挂起） |
     | `ledger` | rebase 之后 `deferred-work.md` 里有 FU 的内容和 lane、sprint 分支各自写的对不上（例如历史行挂到了别的 FU 下面），`LEDGER_FU=` 列出这些 FU |
     | `sequence` | 合流前顺延递增编号没成功（`sequence_renumber_command` 失败、目标文件已存在），贴 `RENUMBER_OUTPUT<<` 段。lane 已退回顺延之前 |
     | `submodule` | 子模块自动合并之后 `submodule_check_command` 没通过，贴 `SUBMODULE_CHECK<<` 段 |
     | `rebase_check` | rebase 时内容变了的提交没通过 `rebase_commit_check_command`，贴 `REBASE_CHECK_COMMIT=` 和 `REBASE_CHECK_OUTPUT<<` 段。用户决定接受这个中间提交时重跑 `SH integrate <KEY> --accept-rebase-check` |
     | `hook` | `integrate_hook_command` 失败，贴 `HOOK_OUTPUT<<` 段。lane 已退回执行前 |
     | `branch-missing` / `worktree-missing` | lane 分支或 worktree 不在了 |
     | `interrupted` | integrate 连续被打断超过 2 次 |
     | `retry-limit` | sprint 分支在合流期间被改动，连续 3 次重试都没成功 |
     | `git-error` / `error` | git 命令或脚本本身出错 |

     用户按 `attention` 里的 `takeover` 处理好之后，重跑 `SH integrate <KEY>` 即可，integrate 接受这些原因挂起的 lane。
  3. 输出里有 `RETRYABLE=yes`：sprint 分支在合流期间被改动了，这一路仍是 integrating，sprint 分支没有被改动。回到 §1，下一轮 tick 会把它送回合流，重新 rebase。
  4. 以上都不是（`lane ... 不存在`、`当前阶段 ... 只有 worker 回报 ready 的 lane 能合流`）：KEY 写错了或这一路不该合流，把输出贴给用户，回到 §1。
- 退出码 128 以上（`REASON=被信号 N 中断`）：integrate 被杀掉了，回到 §1，tick 会把它送回合流。

## 4. 收口（主 worktree 串行执行）

收口的每一步都可能被打断（会话被关、配额耗尽），所以不要按固定顺序从头执行。每一步开始前先问脚本还差什么：

```bash
python3 .claude/harness/scripts/superh.py postmerge <KEY>
```

它只读，按磁盘上的事实（done tag、harness-state）给出 `NEXT=`。按 `NEXT` 做对应的一步，做完再执行一次 `postmerge`，直到 `NEXT=finish`：

| NEXT | 做什么 |
|---|---|
| `sync` | 1. `MARKER=write` 时，按 P§1 B2.1 a) 的格式写 `<KEY>.codex-skipped.json`：reason 取 `CODEX_SKIP_REASON=`，`BASE` 取 integrate 输出的 `BASELINE_REVISION_REBASED`，没有就取 `BASELINE_REVISION`，都没有就取 `git rev-parse harness/<KEY>/start`。`MARKER=present` 或 `none` 时不要写，也不要重写已有的 marker。<br>2. 按 P§1 B4 执行 `python3 .claude/harness/scripts/harness-commit.py build-sync <KEY> --commit --tag`。`postmerge` 输出了 `BUILD_SYNC_ARGS=` 时把它接在命令后面。脚本自己 commit，commit 成功才打 `harness/<KEY>/done`；STATUS=ok 和 STATUS=skip 都已经打好 tag（`TAGGED=`），你不再 `git commit`、`git tag`。然后输出 deferred-work 趋势。`STATUS=halt` 时全局 halt（§8）：有 `TAG=not-created` 的是 commit 失败（`COMMIT_OUTPUT=` 是原因），改动仍是 staged、没有 tag；有 `FOLLOWUP_PENDING=` 或 `TASKS_UNCHECKED=` 的是 spec 没收口（issue #63），脚本什么都没改，这一路多半是升级到 0.5.7 之前回报的，问用户是补做还是带理由放行（`--accept-followup` / `--accept-unchecked`）；其他的是 build-sync 本身停下。`DEFERRED_TO_CLOSED_STORY=`、`DEFERRED_MAYBE_CLOSED=` 行转告用户，不 halt。这时主 worktree 可能有已 stage 的改动，继续合流只会把问题叠上去。<br>`postmerge` 输出 `WARN=done tag 打早了` 时，说明 done tag 落在了 sync 之前的提交上（以前 sync 的 commit 被打断、tag 照打）。照样执行上面第 2 步，脚本会补上 sync 并把 tag 挪到 sync 提交上（`TAG_MOVED=`），把这行 WARN 转告用户。<br>`postmerge` 输出 `WARN=… 没有做 follow-up review` 时，是升级到 0.5.6 之前合入的 lane：codex 层在 bmad-build-auto 里被跳过，当时不要求补做 B3。照常执行第 2 步收口，把 WARN 转告用户，codex 恢复后跑 codex-catchup。 |
| `submodule-update` | 主 worktree 里子模块的检出和 sprint 分支上的指针对不上（`SUBMODULE_STALE=<路径> <检出> <指针>`），通常是合流后的 `git submodule update` 失败了（issue #40）。执行 `FIX=` 给出的 `SH submodule-update`：它先从还留着这个提交的 lane 借过来，再只对这一条命令放开本机路径的 file 传输。`STATUS=ok` 后重新 `postmerge`；`STATUS=halt` 时全局 halt（§8），贴出 `REASON=` 和 `HINT=`，不要自己改 git 配置 |
| `tag` | build-sync 已经 commit，只差 tag：`git tag harness/<KEY>/done` |
| `finish` | `SH mark <KEY> --phase done`，然后 `SH cleanup <KEY>`（配了 `lane_cleanup_command` 时它在删 worktree 前执行，可能要跑一会儿，用后台方式运行）。输出里的 `RESOURCE_RELEASED=`、`HOOK=... ok`、`SUBMODULE_BRANCH_DELETED=` 是信息行；`WARN=`（资源没释放掉、清理命令失败）转告用户，不 halt。给用户一行进度：`<KEY> 已完成（M/N），在跑 <running 数> 路`；`FOLLOWUP_NOTE=` 非空时作为第二行附上 |
| `halt` | 全局 halt（§8），贴出 `REASON=` 和 `HARNESS_STATE_RAW=` |

不要在 `postmerge` 之外自己判断「这一步做过了没有」，也不要对已经存在的 tag 再执行 `git tag`。

**连续两条 codex 被跳过**（issue #44）：`sync` 这一步写了 marker 的，`finish` 之后看下一轮 tick 的 `codex_skipped.consecutive`。不为空说明同一 epic 里相邻两条 story 的 codex 都被跳过了，codex 多半还没恢复。等 tick 的 `integrating` 为空（没有合流占着主 worktree）时，用 Skill 工具调 `super-harness:codex-catchup`，参数 `--epic <那个 epic>`，跑完再回到 §1。catchup 自己 halt（codex 仍然超时或不可用）时，告诉用户一行，不 halt 调度，也不反复重试：同一 epic 的补跑留给 §5 retro 之前的补跑门。`codex_skipped.items` 列出所有还没补跑的 story，看板的「需要你处理」一栏也会列出来。

epic retro 不在这里执行。epic 的最后一条 story 收口之后，下一轮 tick 会给出 `retro`。

## 5. Epic retro

对 `retro_due` 里的 epic `<N>`：

0. epic 验证（issue #45）。`parallel.yaml` 配了 `epic_verify_command` 时，tick 在 `retro` 之前先给出 `epic-verify`。按「后台命令」的方式执行 `SH epic-verify <N>`，它在主 worktree（sprint 分支）上跑一次这个命令，有 integrate 在跑时 tick 不会给出它。`EPIC_VERIFY=passed` 用一行告诉用户；其他结果（`failed`、`timeout`、`env-failed`、`interrupted`）把 `WARN=` 转告用户，不 halt，也不要自己修。`STATUS=busy` 表示已经有一个在跑，回到 §1。跑完回到 §1，下一轮 tick 给出 `retro`。
1. 先在主 worktree 跑 `git status --porcelain`，确认干净。然后执行 `SH epic-verify <N> --notes-only`（很快，不跑命令；已经验证过时只输出结果文件），记下 `EPIC_VERIFY_FILE=`。
2. 按 P§1 阶段 ⑥ 的「retro 用的 `KEY`」规则取 `KEY`（该 epic 按 yaml 顺序最后一条 status=done 的 story），然后执行 P§1 阶段 ⑥、⑥.5 和 verdict 门。dispatch retro 时，在 prompt 核心末尾（`harness-prompt-suffix.py` 的输出之前）加一行：「本 epic 的合流记录和 epic 验证结果在 `<EPIC_VERIFY_FILE>`，按 retro 后缀『并行运行的合流记录』一节处理。」⑥ 开头的「codex 补跑门」照做（issue #44）：tick 的 `codex_skipped.items` 里有这个 epic 的 story 时，`codex_skip_gate: block` 先跑 codex-catchup 再 retro，补不上就按 §8 halt；`warn` 只提示，retro 照跑。
3. verdict 是 `rejected` 并且 `EPIC_WONT_DO=none`、`EPIC_PARKED=none`：停止派发新 lane，等在跑的 lane 结束、合流、收口之后，按 P§1「verdict 门」的文案 halt。
4. retro commit 之后，执行 `SH decisions`，把这个 epic 的 story 上还没确认的决定和这个 epic 里仍然停住的 lane 一起交给用户（每条一行），提示用户有空时批量确认。不等回复。
5. 按「后台命令」的方式执行 `SH post-epic <N>`（`parallel.yaml` 的 `post_epic_command`，例如清理共享构建缓存）。`STATUS=skip`（没配，或已执行过）直接回到 §1。`STATUS=ok` 时 `POST_EPIC=failed` 要转告用户，不 halt。`STATUS=deferred`：还有别的 lane 在跑，脚本记下了这一项，在它执行之前 tick 不再派发新 worker；等那些 lane 结束，tick 会给出 `post-epic`，那时再执行一次。回到 §1。

retro 期间其他 lane 照常在各自的 worktree 里运行，不受影响。

## 6. 等待

没有可做的事时（`next_action = wait`），执行一次 `SH board`，把「进行中」那几行原样给用户，然后结束这一轮回复。

不要 sleep，不要轮询日志。任何一个后台命令（worker、prepare、integrate、watch）退出，你都会被唤醒；醒来后从 §1 继续。等待期间调度锁仍由本会话持有，不要执行 `end-run`。

## 6.5 收件箱

worker 按推荐项代答的决定、你用 `SH decide` 记下的决定，都在 `.git/super-harness/decisions.json`。用户随时可以处理：

| 用户想做的 | 命令 |
|---|---|
| 看全部待确认的 | `SH decisions`（`--all` 连已处理的一起列） |
| 全部确认 / 确认几条 | `SH confirm --all`（`--key <KEY>` 只确认一条 story 的）/ `SH confirm D3 D4` |
| 推翻一条 | `SH override D3 --answer "<新决定>"` |

`confirm` 只改收件箱，调度锁在谁手里都能执行。`override` 会动 lane，用户在别的终端执行会得到 `STATUS=locked`，这时由你在本会话里执行：

1. 先不带 `--yes` 执行一次。输出 `STATUS=confirm` 时，把 `REASON=`、`DROP_TAG=`、`SUPERSEDE=`、`DISCARD=` 原样给用户，等用户明确同意。
2. 同意后加 `--yes` 再执行。没合入的 lane 会退回到这个决定之前的提交，答复换成用户的，重新排队，下一轮 tick 会把它 launch 出来。
3. `STATUS=halt` 说这一路合流时 rebase 过、或回退点上没有 spec：worktree 没有被动过，把 `REASON=` 转告用户，按看板「接手」处理。`NEXT=manual`：这一路已经合入 sprint 分支回退不了，或者这条决定本来就没有回退点（worker 写在 spec `### 待用户确认` 段的取舍、漏了 harness 后缀的记录）。把 `REASON=` 转告用户，需要按新决定开一条修正 chore / story 或手工改。`NEXT=dispatcher`：这是你自己记的决定，按新答复调整你接下来的做法。
4. `STATUS=busy`：这一路还在跑，等它停下（看板上变成待合流、受阻或失败）再执行。

## 6.6 磁盘余量（issue #31）

tick 的 `disk` 字段是各分区的可用空间和各自的阈值（`parallel.yaml` 的 `disk_min_free_gb`；默认 auto，10G、但不超过分区容量的 10%）。`disk.ok` 为 false 时，tick 不再给出 `launch`、`queued` 和 `integrate`（被推迟的合流在 `disk.deferred_integrate`），在跑的 lane 照常跑。余量回来后 tick 自动恢复派发，不需要你做什么。

- 第一次看到 `disk.ok` 为 false 时，告诉用户一行：哪个分区剩多少、阈值多少，新 lane 和合流都先停下。
- `next_action = disk-cleanup`：按「后台命令」的方式执行 `SH disk-cleanup`（`command` 写成 `python3 .claude/harness/scripts/superh.py disk-cleanup 2>&1; echo "SUPERH_EXIT=$?"`）。它只在没有 lane 在跑时执行 `disk_cleanup_command`，同一次余量不足只执行一次。`DISK=ok` 表示清理后余量够了；`DISK_CLEANUP=failed` 或 `DISK=low` 时把 `DISK_FREE=` 行转告用户。`STATUS=deferred`（有 lane 又跑起来了）、`STATUS=skip` 都直接回到 §1。
- `next_action = disk-low`：没有 lane 在跑，余量还是不够，也没有能自动执行的清理了。按 §8 halt，把 `disk` 字段里低于阈值的分区和余量告诉用户，请用户腾出空间（或调低 `disk_min_free_gb`）后重新执行本命令。
- 不要自己删文件腾空间，也不要改 `parallel.yaml`。

## 6.7 内存和编译令牌（issue #34）

tick 的 `memory` 字段是可用内存和阈值（`parallel.yaml` 的 `mem_min_available_gb`；默认 auto，总内存的 10%，最多 4G）。`memory.ok` 为 false 时，tick 不再给出 `launch` 和 `queued`，在跑的 lane 照常跑。有 lane 因内存被回收（`reclaimed` 非空）时，新 story 也先不派发，被回收的几路排在前面。

- 第一次看到 `memory.ok` 为 false 时，告诉用户一行：可用内存多少、阈值多少，新 lane 先停下。
- `next_action = mem-retry`：执行 `SH retry <mem_retry 里那一个 KEY>`。重排之后的 10 分钟里（`mem_retry_warmup`）不重排下一路，先看这一路跑起来之后内存够不够。
- `next_action = mem-wait`：按「后台命令」的方式执行 `SH mem-wait`（`command` 写成 `python3 .claude/harness/scripts/superh.py mem-wait 2>&1; echo "SUPERH_EXIT=$?"`），然后结束本轮。内存回到阈值以上、并且过了观察期时它会退出（最多等 30 分钟，`STATUS=timeout` 也退出），你被唤醒后从 §1 继续。`STATUS=busy` 说明已经有一个在等，回到 §1。
- 不要自己停容器、杀进程腾内存，也不要改 `parallel.yaml`。内存一直不回来时，告诉用户哪几路在等，请用户腾出内存。

`parallel.yaml` 配了 `build_slots` 时，整台机器同一时间最多这么多路在编译。worker 和子 agent 的编译、测试命令经过 `SH build-slot -- <命令>`，integrate 跑 `verify_command` 时自己拿令牌（输出 `BUILD_SLOT=waiting` 说明在等）。等令牌的 lane 在 `SH board` 的「进行中」里标着「等编译令牌 N 分钟」，tick 的 `build_slots` 字段列出谁在编译、谁在等。这些都不用你处理。

## 6.8 API 限流（issue #45）

worker 自己的会话撞上 API 限流时会直接退出，来不及回报。launch 从 stream 日志最后的 `result` 事件认出来（`api_error_status: 429`，或者文字里有 `hit your weekly limit`、`temporarily limiting requests`），这一路记成 `rate_limited`，不是 `failed`。恢复时间从报错文字里解析（`resets Nov 19, 1am (Asia/Singapore)`、`Retry after 2026-11-18 11:00:02 (Asia/Singapore)`），解析不出来按一小时后算。launch 输出 `STAGE=rate_limited`、`RATE_LIMIT=weekly|server`、`RATE_LIMIT_UNTIL=`，tick 的 `rate_limit` 字段是每一路的种类和恢复时间。

- 一路限流不影响别的 lane，也不影响派发。看板写「限流，<时间> 后可续跑」。
- 到点后 tick 给出 `rate-retry`，执行 `SH retry --rate-limited`。服务端限流（`server`）到点的都重排；账号用量上限（`weekly`）先只重排一路（输出 `RATE_PROBE=`），这一路跑满 5 分钟没再撞上限，tick 才把其余的放进 `rate_retry`。试跑那一路又撞上限的，它的新恢复时间也算到更早撞上限的几路头上。
- 30 分钟内有两路以上撞上 weekly limit 时（`rate_hold: true`），tick 不再派发新 lane，等最早的恢复时间，再按上一条一路一路试。已经重排、等着 launch 的限流 lane 不受影响。
- `next_action = rate-wait`：按「后台命令」的方式执行 `SH rate-wait`（`command` 写成 `python3 .claude/harness/scripts/superh.py rate-wait 2>&1; echo "SUPERH_EXIT=$?"`），然后结束本轮。有 lane 可以重排时它退出（`STATUS=ok`、`RATE_RETRY=`），最多等一小时（`STATUS=timeout`），你被唤醒后从 §1 继续。`STATUS=busy` 说明已经有一个在等，回到 §1。
- 不要为了绕开限流改 `parallel.yaml` 的模型或并发数。用户想马上续跑某一路，可以 `SH retry <KEY>`。

## 7. 停滞

`next_action = stalled` 表示没有在跑的 lane，也没有可启动的 story，但 sprint 还没完成。执行 `SH board` 和 `SH plan`，把「需要你处理」的部分和等待原因原样给用户，执行 `SH end-run` 释放调度锁（否则用户在别的终端里执行下面这些命令会得到 `STATUS=locked`）。

接着对看板上每一路「受阻」「失败」「配额耗尽」的 lane，读 `.git/super-harness/lanes/<KEY>.result.json` 的 `halt` 字段，按 P§3 的写法给这一路写一段：原因一句话、需要的事实、P§3.1 对应那一行的 1 到 3 条建议，续跑命令写 `SH retry <KEY>` 再 `/super-harness:run`。spec 和改动在这一路的 worktree 里，要抄问题、列文件就去那里读，但不要在里面改东西。需要用户回答问题的（intent gap、要改 spec status 的那几种），续跑命令写成 `SH resume <KEY> --note "<答复>"`：用户在对话里给了答复，你就直接执行它，它会把答复写进 spec、改 status、commit、挪 `followup-start`，再重新排队，然后重新执行 `/super-harness:run`。收件箱里还有待确认的决定时，最后附上 `SH decisions` 的输出。合流冲突、已挂起、进程丢失的 lane 不用读 result，从下面的命令里挑对应那一行附上，用不到的行不要列。写完就结束：

```
处理完之后重新执行 /super-harness:run。
  接手某一路：        cd <worktree> && claude --resume <session>
  修完让 worker 续作：python3 .claude/harness/scripts/superh.py retry <KEY>
  回答问题后续跑：    python3 .claude/harness/scripts/superh.py resume <KEY> --note "<答复>"
  worker 留下半成品：  python3 .claude/harness/scripts/superh.py retry <KEY> --reset（retry 提示时才用，会丢掉没提交的改动）
  合流冲突手工解决后：git add 解决好的文件，重新执行 /super-harness:run（会从 rebase 现场继续）
  合流验证没过，让 worker 修：python3 .claude/harness/scripts/superh.py resume <KEY> --note "<要点>"
  合流挂起（held）的：按看板「接手」一行处理后，python3 .claude/harness/scripts/superh.py integrate <KEY>
  磁盘写满停下的：    腾出空间后 python3 .claude/harness/scripts/superh.py retry --disk-full
  内存回收停下的：    腾出内存后 python3 .claude/harness/scripts/superh.py retry <KEY>（一次一路）
  限流停下的：        到点后 python3 .claude/harness/scripts/superh.py retry --rate-limited
  被 retro 闸门拦下的：兑现 retro 项后 python3 .claude/harness/scripts/superh.py regate <KEY>
  放弃某一路：        python3 .claude/harness/scripts/superh.py abandon <KEY> --yes
```

## 8. 全局 halt

以下情况停止整个调度：

| 情况 | 处理 |
|---|---|
| `check_bmad_runtime.sh` 失败 | 贴 `REMEDIATION=` 行 |
| tick 的 `problems` 非空，或 integrate 报主 worktree 不干净、不在 sprint 分支 | 贴原文 |
| §4 的 build-sync 等 `harness-commit.py` 退出码 1 | 按 P§3 的 halt 模板 |
| §4 的 `postmerge` 给出 `NEXT=halt`，或报 done tag 不在 sprint 分支上 | 贴脚本输出 |
| §4 的 `SH submodule-update` 输出 `STATUS=halt` | 贴 `REASON=` 和 `HINT=`。不要改 git 的全局配置 |
| 配额耗尽（`quota_hold` 且没有在跑的 lane） | 按 P§3.1「配额耗尽」那一行写；恢复后执行 `SH retry <KEY>`，再重新执行本命令 |
| `next_action = disk-low` | 贴 `SH disk` 的输出；腾出空间后重新执行本命令，磁盘写满停下的 lane 会自动重排 |
| retro verdict 为 rejected | 按 P§1「verdict 门」 |
| `codex_skip_gate: block`，retro 之前补跑 codex 没补上 | 按 P§3.1 对应那一行；在跑的 lane 不用停 |
| 任何 `SH` 命令输出 `STATUS=locked` | 贴 `REASON=` 和 `HINT=`。锁属于另一个会话，不要执行 `end-run`，也不要自行 `--take-over` |

halt 时先执行一次 `SH board`，把输出贴在 halt 说明前面，让用户看到每一路停在哪里（看板里也有「待你确认」一栏）。接着执行 `SH end-run` 释放调度锁，但 `STATUS=locked` 和 §0 第 3 步之前就 halt 的情况除外（那时锁不属于本会话）。在跑的 worker 不用停，它们结束后状态会落盘，下次执行 `/super-harness:run` 时会接着处理。

## 9. 完成

1. 执行 `SH board`，贴出结果。
2. 执行 P§2 收尾提醒（codex-skipped 通知框 + report-issue 提示）。
3. 执行 `SH end-run --finished` 释放调度锁。`parallel.yaml` 配了 `env_down_command` 时它会接着把环境停掉，输出 `ENV_DOWN=failed` 时转告用户。还占着的资源也在这时执行 `resource_release`，`RESOURCE_RELEASE_FAILED=` 同样转告。
4. 一行总结：完成的 story 数、跑过 retro 的 epic、收件箱里还有几条待确认。限定了范围时说明是「epic <范围> 已完成」，再附上范围外还有几条没做（tick 的 `scope.out_of_scope_pending`）（`DECISIONS_PENDING=`，有的话附上 `SH decisions` 的输出）。

## 参数

| 参数 | 含义 |
|---|---|
| 无 | 按 `.claude/harness/parallel.yaml` 的 `max_slots` 跑完所有能跑的 story |
| `--slots <N>` | 本次运行改用 N 路并发（写进 `.git/super-harness/run.json`，下次不带参数时恢复成 `parallel.yaml` 的值） |
| `--epic <范围>` | 只派发这些 epic 的 story：`3`、`1-3`、`1~3`、`1,2,5`。范围外的不派发，已经在跑的照常跑完合流；范围内做完时 tick 给出 `finished`。写进 `run.json`，下次不带参数时清掉 |
| `--dry-run` | 只打印就绪分析和看板 |
