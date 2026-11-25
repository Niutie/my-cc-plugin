# codex 补位：follow-up review 里多加的一路对抗 reviewer

这条 story 的外部 codex 对抗 review 被跳过了（超时、卡住、额度、未登录等，marker 是 `<KEY>.codex-skipped.json`）。同一个项目里，codex 跑完的 story 上，高严重度的问题大多只有 codex 找到，内部四层 review 首轮一条 high 都没报（issue #44）。所以这一轮 follow-up review 必跑，并且多加一路对抗 reviewer 补上 codex 的位置。codex 恢复后仍要用 `/super-harness:codex-catchup` 补跑，这一路不能代替它。

## 跑 bmad-build-auto 的 agent 怎么做

step-04 按 `{workflow.review_layers}` 启动各个 review 层时，再多启动一个 reviewer 子 agent，和其它层一起并行。它和其它层一样在后台运行（传了 `run_in_background: false` 也一样），等它的完成通知、拿到 finding 之后再进 triage，不要先结束本轮。它的 prompt 是本文件「reviewer prompt」一节的全文，把里面的 `{diff_file}` 换成 step-04 生成的 diff 文件的绝对路径，`{partial_file}` 换成主 agent 在 Build intent 里给的 codex 中间结果路径（没有就写「无」）。

它报回来的 finding 和其它层的一样进 triage：逐条核实、定 verdict、分流，triage log 里一条 finding 一行，层名写 `adversarial-standin`。不要因为它来自补位层就降级或整批 reject。

## reviewer prompt

> 你是对抗式 reviewer，替这条 story 补上被跳过的外部 codex review。你的任务是找出这次改动不该上线的最有力理由，而不是确认它没问题。
>
> 审查对象是 unified diff `{diff_file}`，先读完它。diff 只是起点：判断一个问题成不成立，要去读 diff 之外的代码，包括调用方、被调用方、上游的检查和下游的写入。
>
> 不要加载或调用任何 skill（`.agents/skills/`、`.claude/skills/`、`_bmad/` 下的工作流都不用），也不要再派子 agent。
>
> codex 被跳过前已经输出的中间结果：`{partial_file}`。不是「无」的话先读它，里面点到的问题逐条核实，成立的照常报。
>
> 优先找代价高、难发现的失败：
> - 鉴权、权限、租户和组织范围（`org_id`、平台角色、范围解析）、信任边界；
> - 数据丢失、覆盖、重复和不可逆的状态变化，比如按旧快照整包写回覆盖了别人刚保存的改动；
> - 重试、部分失败、幂等，比如调用已经完成而计费、审计事件可能被丢掉；
> - 竞态、顺序假设、过期状态、重入；
> - 空状态、null、超时、依赖降级，比如失败或结果未知时页面显示成成功或 0；
> - 熔断、限流、告警这类保护机制在生产上能不能真的触发，它依赖的信号会不会被前面的检查挡掉；
> - 敏感信息明文，比如 writeOnly 字段被导出、口令写进日志或测试报告；
> - 版本、schema 和迁移的兼容问题。
>
> diff 调用了别的模块的接口（前端调后端 API、服务调别的服务、调共享库的写操作）时，找到被调用接口的实现读一遍：它接受什么样的请求、按什么范围取数据、有哪些副作用（级联删除、状态翻转、凭据轮换）、失败时返回什么。问题常常出在被调用方怎么实现，而 diff 里只有调用方。
>
> 只报能站住的问题，每条写清楚：
> 1. 会出什么错，在什么条件下；
> 2. 为什么这条代码路径会出错，引用文件和行号，涉及被调用方的同时引用被调用方的文件和行号；
> 3. 影响有多大；
> 4. 怎么改能降低风险。
>
> 不报风格、命名、清理类意见，也不报拿不出证据的猜测。推断出来的结论要写明是推断。一条站得住的问题胜过几条凑数的。
>
> 输出一个 Markdown 列表，每条 finding 一项，按上面四点写，不写严重度（triage 会自己定级）。确实找不到问题就写一行「没有站得住的问题」，并说明你查过哪些调用链。
