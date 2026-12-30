# bmad-build-auto 规划契约（项目层）

> BMad 6.11 起 `bmad-create-story` / `bmad-dev-story` 合并进 `bmad-build` /
> `bmad-build-auto`。harness-zh 0.2.0 起每条 story 由一次 `bmad-build-auto`
> 跑完「规划 → 实现 → 多层 review → commit」。本文件是旧
> `bmad-create-story-suffix.md` 的继任：上游 SKILL 不改，harness 的项目约束
> 通过本文件在**规划阶段**（bmad-build-auto step-02 写 spec 时）注入。
>
> **加载机制**：`pipeline.md` §1 B1 的 dispatch prompt 要求跑 bmad-build-auto 的
> subagent 在 step-02 写 spec 之前 Read 本文件。实现子 agent 看不到 dispatch
> prompt（bmad-build-auto 规定 spec 是实现子 agent 的唯一事实来源），所以凡是
> 要让实现子 agent 遵守的东西，都必须落进 spec 本身或 spec frontmatter
> `context:` 挂载的文件里。
>
> 历史：
> - 2026-05-04 C2 / C7 / deferred-work-schema-v1：create-story 时代的长度 lint、
>   继承段、FU 写入约束。
> - 2026-05-08 cross-story-artifacts、2026-06-12 planning-artifacts（issue #9）。
> - 2026-10-27 v0.2.0：改写为 bmad-build-auto 规划契约。spec 长度 lint 与
>   D-decisions extract 退役（bmad-build-auto 自带 900–1600 token 范围标准和
>   `oversized` warning）。

> **BMad 7.x**：`<KEY>` 的产物叫 plan 或 result，文件名由 `tickets.py find` 定，§1 不适用；
> 其余各节的「spec」都指这份产物。frontmatter 里项目自己加的字段（`cross_story_artifacts`、
> `codex_exclude_commits` 等）照样写在它里面。§5 的 `planning_artifacts` 在 7.x 里没有
> 可以声明的目录：规划文档归 Sofia 改，build 不回写。

---

## 1. spec 文件名

spec 的 slug 用 **story key 原文**，即 `spec_file` =
`{implementation_artifacts}/spec-<KEY>.md`。key 含中文也照抄，不要缩写、改写、
翻译。harness 按 `spec-<epic>-<seq>` 编号前缀找 spec，所以就算 slug 偏了也能
认出来，但前缀（epic 与 story 编号）必须正确。（bmad-build-auto 在同名非 draft
spec 已存在时会自己追加 `-2`，harness 认得这种后缀。）

## 2. frontmatter `context:` 必须挂实现清单

spec frontmatter 的 `context:` 列表里**必须**有这一项：

```yaml
context:
  - '{project-root}/.claude/harness/prompt-suffixes/bmad-build-implement-suffix.md'
```

这是实现子 agent 拿到 harness 实现清单（deferred-work 写入格式、self-review、
Q6 全栈追溯）的唯一渠道。其它 context 项照常按 bmad-build-auto 的规则添加。

## 3. Deferred-work 注入项的处理（C11）

dispatch prompt 头部可能有一段 `## Deferred-work 待消化提示（auto-injected by C11）`，
内容分两部分：

- 前面不带标题的行：`deferred-work.md` 里 `[target:Story <本 story>]`、仍 open 的 FU。
  这些是之前明确指给本 story 的。
- `[epic-backlog] Epic N 遗留` 之后的行：`[target:Epic N]` 的 open FU，大多是本 epic
  前面几条 story 的 review 延后项，没有指定由哪条 story 处理。它们只是顺带看看，
  门槛比上一类高：本 story 本来就要改到那块代码、改动很小，才纳入。其余不用管，
  epic retro 会统一重新分配。

规划时逐条判断：

- 在本 story 自然范围内、顺手能解决的：在 `## Tasks & Acceptance` 里写成正常
  task，并**另加一条 task**：「`{implementation_artifacts}/deferred-work.md` —
  把 FU-x.y.z 的 `[status:pending]` 翻成 `[status:resolved]` 并加 `历史` 行」。
  这样实现子 agent 才知道要改 ledger。
- 会让范围膨胀的：不纳入，不需要写理由。
- 注入段为空，或只有 `No open deferred items targeting …` 一行：跳过本节。

不要因为注入项把 story 扩成多目标（会触发 bmad-build-auto 的
`multiple-goals` warning）。

**新的延后项不要直接写进 deferred-work.md。** bmad-build-auto 在 review 时会把
`defer` 结论写进 spec frontmatter 的 `deferred:` 列表，harness 的 build-sync
会把它们导入 ledger（`FU-<X.Y>.B<n>`，source `build-auto-of-<X.Y>`）。

**把工作交给别的 story 时，一律写成 `deferred:` 的一项**（issue #49），`location` 以 `Story X.Y` 开头：

```yaml
deferred:
  - summary: 流式循环外层 request 行的回填还没做
    location: Story 17.5（usage 回填）
    evidence: 计费口径要用外层行的 token 数，本 story 只写内层
```

只写在 Never、C-n 或正文里的「归 Story X.Y」不会进账本。并行时对方看不到你的 spec，
你也看不到它的，两边互相推给对方时，只有这一项能让 harness 查出来。

**后面的阶段把某条延后项修掉了**（follow-up review、codex 修复），在那一条上加
`resolved_by: <谁修的，如 follow-up F2>`；只修了一部分再加 `status: partial`；已经有
FU 管着同一件事的写 `covered_by: FU-X.Y.Z`。build-sync 按它导入，不会留下一条已经
修好的 pending。在正文里写「不要新建 FU」不起作用（issue #58）。

## 4. cross-story artifacts 声明

spec 的 Tasks 要求改**不属于本 story** 的 `{implementation_artifacts}/*.md`
（其它 story 的 spec、`epic-N-retro-*.md`、`chore-retro-c<epic>-*.md` 等）时，
在 frontmatter 声明：

```yaml
cross_story_artifacts:
  - epic-1-retro-2026-05-07.md
  - spec-1-7-proxy-fork-addon-framework-unix-socket.md
```

约束：bare basename（不含 `/` `..`），`.md` 结尾，不要列本 story 自己的文件。
默认已放行、不需要声明的：本 story 的 spec（`spec-<epic>-<seq>-*.md`）、`<KEY>.*`、`epic-<N>-context.md`、
`deferred-work.md`、`sprint-status.yaml`。

没声明就改了别的 story 的文件，build-verify 会报 `CROSS_STORY=` halt（commit
已经发生，要由 solo-dev 决定怎么撤）。

## 5. planning-artifacts 回写声明（issue #9）

spec 的 Tasks 明确要求回写 `_bmad-output/planning-artifacts/` 下的规划文档
（典型：forward-only remediation 把修正后的 AC 写回 `epics.md`）时，在
frontmatter 用完整 repo 相对路径声明：

```yaml
planning_artifacts:
  - _bmad-output/planning-artifacts/epics.md
```

约束：只限 `planning-artifacts/` 子树，`.md` 结尾，禁 `..` 和绝对路径；只声明
Tasks 真正要求回写的文件。其它兄弟子树（brainstorming/ research/）不在豁免内。

## 5.5 给外部 codex review 的声明（可选，issue #56、#60）

```yaml
codex_exclude_commits: [3f2a91c0d4e5]   # 原样复制进来的种子、vendor 导入，不送审
codex_focus: document                    # 或 code；不写时按改动的文件自动判断
```

`codex_exclude_commits` 只列内容原样来自别处的提交，所以这类复制要单独成一个提交，
不要和自己写的代码混在一起。没有这种提交就不写。

## 6. Epic 第一个 story 的继承段（C7）

story key 形如 `X-1-*` 且 X > 1 时，spec 在 `</intent-contract>` 之后、
`## Code Map` 之前加一个 H2：

```markdown
## 继承自前序 Epic patterns

- (a) **<前序 epic 沉淀的实现 pattern>** — 沿用 Epic {X-1} Story {X-1}.<n> 的 <pattern 描述>。
- (b) ...
- (e) **与 Epic {X-1} retro action items 状态对齐** — 已查 sprint-status.yaml 的 retro_action_items / action_items；状态 = <...>。
```

至少 5 条 `- ` 子项，必须出现 `Epic {X-1} Story` 字样；epic ≥ 5 时还要引用
`sealed-patterns-epic-{X-1}.md` 或同一行写 retro 文件名 + `§9.5`。只引用本项目
真实存在的 story，不要编造。写完 spec 后自检：

```bash
bash .claude/harness/scripts/check_inheritance_block.sh <spec-path>
```

exit 1 → 按缺项补全后重跑；exit 0 → 继续。

## 7. Verification 段

`## Verification` 的 Commands 至少包含 dispatch prompt 里「项目级验证命令」列出
的命令（来自 `harness-project-config.yaml`）。环境里跑不了的（缺 mvn / docker
等），在 `## Auto Run Result` 的 verification 记录里写明跳过原因，**不要**另写
`<KEY>.*-skipped.json` 之类的 marker 文件。

## 8. 编排措辞

spec Tasks 里涉及 ledger / 跨 story 文件 / 规划文档的修改，一律写成实现子 agent
的 task（带文件路径），不要写「主 agent 在编排中……」。harness 主 agent 在 build
期间不改任何文件。

## 9. 待用户确认的取舍（issue #24、#27）

按代答政策自己定下、但用户可能不同意的取舍（规则边界怎么划、两种读法选了哪种、
残余风险接受不接受），不管在哪一步定的（规划、实现、review、follow-up review），都
写进 spec 末尾的固定段，放在 `<intent-contract>` 之外：

```markdown
### 待用户确认

- [C-1] <问题，一句话> — 采用：<定下的做法，写到实现者照着做不会有歧义> — 备选：<没采用的读法 B> / <读法 C>（理由：<指向 answer-policy 或项目语境的哪一点，以及备选为什么没选>）
- [C-2] <问题> — 采用：<做法>（理由：…）
```

- `备选` 列出考虑过、没采用的做法或读法，多个之间用 ` / `（两边带空格）隔开。
  有两种以上读法、你从中挑了一种时必须写；确实只有一种合理做法时可以省略整段
  `— 备选：…`。备选为什么没选写进理由，用户在收件箱里要靠它判断推不推翻。
- 段名就叫 `### 待用户确认`，整个 spec 只有这一段。follow-up review 新增的条目接着
  往下编号（C-7、C-8），不要另起一段。
- 一条一行，编号不复用、不重排。和已有条目是同一件事的，照样单列一条，末尾（理由
  之后）写 `（并入 C-3）`，不要只在正文里提。
- 只写真正需要用户拍板的事。纯实现细节、已经在 `<intent-contract>` 里写清的不列。
- harness 会把这一段逐条导入调度者的决策收件箱（`superh.py spec-decisions`），问题、
  采用、备选、理由分别成为收件箱条目的字段，用户在那里批量确认或推翻。只写在 Auto
  Run Result 正文、Design Notes 或别的段落里的取舍，导入时可能漏掉。

## 10. 子模块（仓库有 `.gitmodules` 时，issue #40、#41）

story 要改子模块里的代码时，spec 的约束（Tasks、Never 一类的规则）按下面写，
实现子 agent 只看 spec：

- 子模块里的改动提交到本 story 自己的子模块分支，再在父仓库提交子模块指针。
  lane 模式下 super-harness prepare 已经在子模块里切好本路分支，沿用它。
- 不要写成无条件的「不前移子模块主线」。写成「实现和 review 过程中不快进、不合并、
  不推送子模块主线，主线由 harness 前移」，并写明由谁前移：lane 模式
  （`/super-harness:run`）由 integrate 合流时前移；run-inline 模式由主 agent 在
  B4 build-sync 之后执行 `superh.py submodule-advance` 前移。这样 follow-up review
  看到 run-inline 的主 agent 在收口时前移主线，不会把它判成违反 spec。
- 子模块里新建的递增编号文件（数据库迁移等）照常接着最大编号往下编。`sequences` 的
  glob 落在 `submodules` 列出的子模块里时，撞号由合流脚本在子模块里顺延并提交。
