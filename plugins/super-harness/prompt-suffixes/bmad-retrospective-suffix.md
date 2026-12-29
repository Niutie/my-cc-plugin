# bmad-retrospective prompt suffix（项目层）

> 由 epic-3 retro C9 (2026-05-04) 立。CLAUDE.md 严禁动 `.claude/skills/bmad-*/`
> 上游 SKILL —— 本文件作为项目层 prompt 拼接路径。
>
> **加载机制**：`pipeline.md` 阶段 ⑥ 的 retro dispatch prompt **显式要求** retro
> subagent 先 Read 本文件，Action items 段按 §"Action items markdown 格式契约"
> Form 1 书写、每条声明 `**Category**`，并先跑 §Pre-retro self-audit 脚本。
> 本文件不靠 skill 自动加载——注入指令固化在 pipeline.md 阶段 ⑥ 的 dispatch
> prompt 模板里（§0.C retro-only 路径复用同一模板）。
>
> **BMad 6.12 起**（harness-zh 0.2.0）：bmad-retrospective 重写为证据驱动的
> 5 个 Phase（Gather → Analyze → Team Discussion(opt-in) → Decide → Finalize），
> 无人值守接口是 `-H <epic>`。它自带：retro 文档 frontmatter 的 `verdict`
> （accepted / accepted-with-open-items / rejected）、Phase 5 用
> `sprint_status.py update --add-action` 把 action items 写进 sprint-status 顶层
> `action_items:` 列表。本文件的约定叠加在它之上，见下面 §7 原生账对齐。

---

## Pre-retro: 跑 self-audit 脚本

retro skill 完成 Phase 1 Gather、进入 Phase 2 Analyze 之前先运行：

```bash
bash .claude/harness/scripts/run_retro_self_audit.sh <prev_epic_num>
```

参数 `<prev_epic_num>` = 上一 epic 编号（如 Epic 4 retro 启动时跑 `... 3`）。

检查项由项目自己在 `.claude/harness/retro-self-audit.tsv` 里配置（格式见脚本头注释和
`.claude/harness/templates/retro-self-audit.tsv.example`），plugin 不内置任何检查。按输出分两种情况：

- **首行是 `RETRO_SELF_AUDIT: no-config`**（末行 `_CHECKS_:0`）：项目没配检查项。**不要**把这段输出
  贴进 retro 文档，也不要照着示例文件自己编表格行。§2 cross-reference 按 `sprint-status.yaml` 的
  `retro_action_items` / `action_items` 和上一份 retro 文档手工填。
- **输出是 markdown 表格**（4 列 id / 描述 / 自动判定 status / evidence，末行 `_CHECKS_:<N>`）：
  把表格行（不含 `_CHECKS_` 行）贴到 retro 文档 §2 cross-reference 作草稿，再按下一节逐行复核。
  表里只有项目配置过的检查项；sprint-status 里有、表里没有的 action item 照常手工补行。

**hint 不阻断**：脚本失败（非 0 退出）不阻 retro 继续：stderr WARN 一行后照常手工填 §2 表格，
不要 halt，也不要等人确认。想让后续 retro 自动核对某个新 action item，就在
`.claude/harness/retro-self-audit.tsv` 加一行（这个文件归项目所有，init / update 不会覆盖）。

---

## 并行运行的合流记录（super-harness:run）

用 `/super-harness:run` 并行跑的 epic，调度者在 retro 之前生成一份合流记录：
`$(git rev-parse --git-common-dir)/super-harness/epic-verify/epic-<EPIC>.md`。调度者也会把路径附在 retro 的 prompt 里。文件存在时，Phase 1 Gather 时读它：

- 「结果」不是通过（`epic_verify_command` 没通过、超时、没跑完）：失败的测试和可能相关的 story 写进 retro 的发现。
- 表里「worker 回报的验证」是「没跑完」、合流验证又不是 `passed` 的 story：这些测试从没在合并后的代码上跑过，写进发现。
- 表里有「rebase 时内容变了的提交」的 story：冲突解决并进了这些提交，在 spec 末尾的提交对应表里标着「变了」。retro 用 `git range-diff <旧>~1..<旧> <新>~1..<新>` 看改了什么，改了行为的写进发现。
- 「无」不等于 rebase 什么都没动。「只有上下文变了的提交」「rebase 时脚本处理过的文件」「合流冲突」三列（issue #52）：冲突解过的、代码文件上下文变了的，同样用 range-diff 看一眼；只有账本自动合并的不用细看。
- 「可能没人做的延后项」一节（issue #49）：读两边的 spec 和代码，确认这件事有没有人做，没做的写进发现，按「deferred-work 分诊」给它找去处。

文件不存在（inline 模式，或者调度者没有生成）时跳过这一节。

---

## §2 cross-reference 表格使用约定

脚本输出的 status 自动判定取 `done / pending / unknown`，复核后可改成 `partial`：
- `done`：配置的检查通过（文件存在 / grep 命中 / 命令退出 0 等）
- `partial`：脚本不产出，retro agent 复核后手工改成这个值
- `pending`：检查没通过（文件缺失 / 无命中 / 命令非 0）
- `unknown`：无法机械判定（`manual` 类检查，或要 grep 的文件不存在）

retro agent 在 paste 后必须为每行：
1. 复核 evidence 真实性（脚本是 grep 兜底，不替代判断）
2. 增补 commit hash / 实施日期 / 跨 epic 影响评估
3. 必要时调整 status（如脚本判 done 但实际 partial）

---

## Action items markdown 格式契约（**覆盖上游默认的自由写法**）

> **背景**：上游 BMad retro skill 的 retro 文档 Action items 段（6.12 起见
> `references/retro-document.md`；更早版本是 SKILL §8 的编号列表范式）不规定
> 条目形态，常见输出是 bold label + 编号列表，**不出 H3 heading**。harness
> `_parse_retro_action_items` 与 stage ⑥.5 `process_retro_residue.sh` 都依赖
> H3 + letter-prefix code 才能 seed `retro_action_items.epic-N-retro` 块。
> 若 retro markdown 不按本契约写，stage 6 commit 会 **fail-loud halt**
> （REASON 含 "schema drift"），不再静默推迟到 ⑥.5 才暴露。

### 1. code 命名规则

- **letter** = epic 编号映射，由 `_epic_letter()` 给定（**权威**，本表只是示例）：
  - epic 1..26 → 单字母 `A..Z`（1→A、2→B、...、26→Z）
  - epic > 26 → 双射 base-26（"电子表格列号"）多字母前缀：27→`AA`、52→`AZ`、
    53→`BA`、...（v0.1.35 起，issue #5；此前 epic > 26 静默禁用 seeding）
- **code** 形式 2 选 1：
  - `<letter><digits>` — 如 `A1`、`A2`、`A23`；epic 52 则 `AZ1`、`AZ2`（推荐，简单）
  - `<letter>-<kebab>` — 如 `A-route-authz`、`A-test-coverage`（kebab **必小写**起头）

### 2. 合规 markdown 格式（**仅这一种是 Form 1 / 一等公民**）

```markdown
## 五、Action items（行动项）

### A1 — 流程改进：xxx 必须 yyy
<可选 evidence / rationale 段落>

### A2 — 技术债：补 zzz 单测
<...>

### A-route-authz — 路由鉴权重构
<...>
```

格式细节：`### ` + 一个空格 + code + 可选 ` — title`（em-dash `—` / en-dash `–` /
hyphen `-` 任一；title 可省）。section heading 必须 `## ` 且 title 含
"action item"（英）或"行动项"（中）。

### 3. 禁止形态（会被 fail-loud halt）

下述形态**全部**会让 Form 1 0 命中、走兜底（Form 2/3 命中 → stderr WARN；
全部 0 命中 → halt）：

- ❌ 数字 sub-heading：`### 5.1 流程改进类 action items`
- ❌ markdown 表格行：`| AI-1.1 | <action> | solo-dev | <when> | <criteria> |`
- ❌ bold inline bullet：`- **A1** 不再 X / **A2** 必须 Y`
- ❌ 编号列表：`1. action item 1\n   Owner: ...`（BMad SKILL §8 默认范式）

### 4. 兜底匹配（Form 2/3）— 仅 backward-compat，**不应**依赖

为兼容旧 retro md 与 BMad 默认衍生形态，harness 对下面两种形态做兜底匹配，
但兜底命中后会在 stderr 打 WARN，提示**后续 retro 必须按 Form 1 写**：

- **Form 2 — markdown 表格行**（v0.1.31 起接受 4 种 col 1 变体）：
  - `| AI-N.M | title | ... |` —— canonical 纯数字 sub-id
  - `| AI-N.X1 | title | ... |` —— letter+digits sub-id（如 `Y2`/`X3`/`Z2`）
  - `| AI-N.X (注释) | title | ... |` —— 带括号注释
  - `| **AI-N.X (注释)** | title | ... |` —— bold 包裹 col 1
  - normalize 成 code `<letter>-N-M`（如 epic 1 / `AI-2.Y3` → `A-2-Y3`）

- **Form 3 — bold inline**（v0.1.31 起接受 4 种变体）：
  - `**A1** title` —— code 在 bold 内、title 在 bold 外
  - `**A1/A2/A3** shared` —— `/` 分裂多 code 共享 title
  - `**A1 — title**` —— whole-bold，em/en/hyphen 分隔符
  - `**A1（title）**：rest` —— whole-bold，CJK 全角括号 + 后置内容

- **v0.1.31 实测**：BMad retrospective skill 在 epic-1/2/3 连续 3 轮稳定使用
  Form 2 markdown 表格（letter+digits sub-id + bold/paren wrap）+ Form 3
  whole-bold CJK 括号形态。兜底已扩展至接住这些 empirical patterns；同时
  Form 2/3 改为**共存合并**（之前 Form 2 命中即 return → 漏吃 §"团队约定" bullets；
  v0.1.31 起两 form 都跑、按 code 去重合并 seed）。仍**强烈建议**未来 retro
  按 Form 1 H3 写 — fallback 路径可能在 v0.2+ 收紧。

- **follow-through section 过滤**（v0.1.31 引入）：retro md 含
  `## Epic N retro Action items follow-through`（BMad SKILL Step 3
  prev-retro recap section）时，parser 跳过标题含 "follow-through" /
  "follow up" / "carryover" 任一关键字的 `## ` section——**两条解析路径
  都过滤**：① 找到 canonical §Action items section（标题含 "action item" /
  "行动项"）时，候选筛选阶段排除 follow-through section、优先取最后一个
  canonical section；② 找不到 canonical section、回落整文件兜底扫描时，
  同样先切除 follow-through section 再做 3 form 匹配。目的：避免把
  prev-epic AI 项错误 seed 进 current epic retro_action_items 块。
  **retro 作者侧仍要守约**：新 action items section 标题必须含
  "action item" 或 "行动项"（Form 1 契约本身的要求）——标题措辞漂移
  （如『改进计划』）会让 parser 落到兜底扫描路径，丧失 canonical
  section 定位，依赖的是过滤兜底而非一等公民路径。

不要依赖兜底：
- 兜底 normalize 后的 code（`A-1-Y2`）与 retro md 内显式引用（`AI-1.Y2`）对不齐，
  cross-reference 会断
- 兜底匹配范围窄（如 Form 2 仅认第一列 `AI-N.M` 系列前缀，不认 `Action 1.1`
  / `P-C1` 等其他列模式）
- §"团队约定"跨 epic A 系列（`A7`-`A10` 在 epic-3 retro，但 letter=C）会被
  letter-strict 检查吃掉，需按当前 epic letter 重新编码（`C7`-`C10`）才会被
  当 retro_action_items seed；目前作为 known limitation

### 5. retro skill 起草 action items 时的写作流程

retro skill 在 Phase 4 Decide 编 action items 时，按本契约 Form 1 直接生成
H3 heading（不要用编号列表 / 表格）。对应 §五（中文）/ §6 Action Items（英文）section 内：

1. 先按主题分组排序（process / tech-debt / test / doc / 自我约束 ...）——
   **仅用于组织条目顺序与措辞，不写进 `**Category**` 行**（机器只认
   dev|harness 两值，见 §6）
2. 每条 action 起一个 `### A<N> — <一句话>` H3 heading
3. heading 下面写：
   - `**Owner**: solo-dev`
   - `**Category**: dev` 或 `**Category**: harness`（仅此两值；机器解析，详 §6）
   - `**Success criteria**: <how we'll know it's done>`
   - 可选 evidence / rationale 段落
4. 编号 N 全 epic 内连续递增（不要按 sub-section 重置编号；`A1..A23` 而非
   `A1.1..A1.4 / A2.1..A2.3`）

### 6. category 字段（与 §"retro action items 写入约定"配合）

每条 action item 必须在 H3 heading 块内显式声明 `**Category**: dev` 或
`**Category**: harness`（取值**仅此两个**；§5 的 process/tech-debt/... 是
主题分组维度，不要写进 `**Category**` 行）。**v0.1.26 起两类都写
sprint-status.yaml**（不再分流到外部文件）。

**声明如何被机器消费**：stage ⑥ commit 时 `harness-commit.py` 的 seeder
解析每个 H3 块内的 `**Category**: dev|harness` 行，把 `category` 子键随条目
一并写入 sprint-status.yaml 的 `retro_action_items.epic-N-retro` 块。
**缺省 / 取值非法时不写 category 子键**——gate 端按 NOCAT 保守处理
（stderr WARN + 默认 harness，不阻 commit，无 halt）。stage ⑥.5 residue
流程的 MANIFEST 判定可为它处理的条目补 / 校正 category。所以：漏写
`**Category**` 不会断流水线，但 dev 类强约束（见下）在被补分类前**不生效**
——想让 gate 真拦，就把声明写对。

`category` 子键决定 pre-commit gate 行为：

- `category: dev` — `retro_gate: block` 时阻后续 story spec 创建（pre-commit gate ①）；默认 `warn` 只提示
- `category: harness` — stderr WARN，不阻 commit；hint 用户用 `/super-harness:report-issue` 提 issue
- 缺 category（NOCAT）— 视同 harness：stderr WARN，不阻 commit

---

## retro action items 写入约定（v0.1.26+ — 两类同表，category 决定 gate 行为）

> **v0.1.14-0.1.25 历史**：旧版把 `category: harness` 项分流到 `.claude/harness/upstream-feedback.md`，
> 用户自己复制粘贴提 GitHub issue。v0.1.26 起退役该通道：所有 plugin 反馈走新命令
> `/super-harness:report-issue` 自动收集上下文 + gh CLI 直提，比手工复制粘贴损耗低。
> retro skill 不再分流；两类 action items 都写 sprint-status.yaml。

retro 阶段产出 action items 时两类**写入路径相同**（都进
`_bmad-output/implementation-artifacts/sprint-status.yaml.retro_action_items.epic-N-retro` 块）。
**分工**：retro agent 只写 retro md（Form 1 + `**Category**` 声明）；yaml 块由
stage ⑥ commit 时 `harness-commit.py` seeder 按 md 解析结果自动写入（含
`category` 子键），`chore_spec` 子键由 stage ⑥.5 residue 流程补——retro
agent **不要手工编辑** sprint-status.yaml 的该块。落盘形态：

```yaml
retro_action_items:
  epic-N-retro:
    <CODE>:
      status: <status>           # 一句话描述（inline comment，seeder 写）
      category: dev | harness    # seeder 从 md **Category** 声明解析；缺省不写此键
      chore_spec: '<filename>'   # optional；stage ⑥.5 residue 流程补（仅 dev 类一般用）
```

（v0.2.0 起是合法 YAML 的嵌套写法；≤ 0.1.39 写的 `<CODE>: <status>` + 过缩进子键会让
BMad 6.12 的 `sprint_status.py` 解析失败，`sprint-status.py migrate-retro-items` 可一次性转换。）

### category: dev — 项目自身改动

`pending` / `in-progress` 项被 pre-commit gate ① 阻 epic spec 创建（强约束）。

### category: harness — plugin 维护方的优化建议

`pending` / `in-progress` 项触发 stderr WARN，**不**阻 commit。WARN 文本提示用户用
`/super-harness:report-issue` 把要反馈的条目提为 GitHub issue（命令会自动收集 plugin 版本 +
当前 sprint/story 上下文 + 近期 commits + 用户对该条目的描述，gh CLI 直提到
https://github.com/Niutie/my-cc-plugin/issues）。

提完 issue 后，用户**可选**操作：把对应条目 status 翻 `done`（视为已反馈）+ 在 inline
comment 里附 issue URL，或直接保持 `pending` 让下个 retro 复盘时再考虑要不要提（多人
review / 合并多条共提 / 撤回都灵活）。

### check_retro_action_items.sh 契约（参考）

- `category: dev` + status pending/in-progress → 阻 commit（exit code N）
- `category: harness` + status pending/in-progress → stderr WARN，不阻 commit；WARN
  文本含 "用 /super-harness:report-issue 把要反馈的项目提为 issue"
- 缺 category 字段 → stderr WARN（schema drift），按"不阻"保守处理（默认 harness）
- 状态枚举仍兼容旧 `migrated-upstream`（v0.1.14-0.1.25 残余；视同 done，不阻不 WARN）

---

## §7 原生 action_items 对齐（BMad 6.12）

BMad 6.12 的 retro 在 Phase 5 自己往 sprint-status 顶层 `action_items:` 追加条目；
harness 的 `retro_action_items.epic-N-retro` 块由 stage ⑥ commit 从 retro md 解析
生成。两本账靠 **id 对齐**，别让它们各说各话：

1. Phase 5 调 `sprint_status.py update --add-action` 时，JSON 里**每个 Form 1 H3
   条目一项**，并显式给 `id`：

   ```json
   [{"id": "epic-<EPIC>-retro-<CODE>", "action": "<H3 标题那句话>", "owner": "solo-dev"}]
   ```

   `<CODE>` 与 H3 heading 的 code 完全一致（如 `epic-12-retro-L3`）。不要让脚本
   自动派生 id（派生的 `epic-N-retro-item-<n>-<slug>` 对不上 harness code）。
   上游追加时**不去重**：调用前先用
   `python3 .claude/harness/scripts/sprint-status.py action-status <id>` 逐个查，
   退出码 0（已存在，典型是 retro 重跑）的那些从 JSON 里去掉，只追加缺的。
2. 无人值守（`-H`）下**不要**传 `--set-action-status`（上游规则：前序 epic 条目的
   状态迁移只记进文档的 Previous-retro follow-through 段）。harness 那边每次把
   `retro_action_items` 翻成 done 都走 `sprint-status.py retro-item-done`，两本账一起翻；
   dispatch 你之前，主 agent 还跑过一次 `sprint-status.py action-sync --fix`，把以前只翻了
   一本账的条目补齐（issue #23）。所以 follow-through 段直接按原生账写，不用逐条手数；
   想核对就跑 `python3 .claude/harness/scripts/sprint-status.py action-sync`（只读，
   `MISMATCH_COUNT=0` 即两边一致）。
3. `uv` 不可用导致 `sprint_status.py` 跑不起来时：照上游规则**不要手改**
   sprint-status.yaml，在返回报告里写明；harness stage ⑥ commit 会把
   `epic-N-retrospective` 翻 done 并 seed `retro_action_items`，原生 `action_items`
   这一次缺席。
4. retro 文档 frontmatter 的 `verdict` 必须写（上游契约），harness stage ⑥ commit
   会读出来（`RETRO_VERDICT=`），`rejected` 时主循环不进入下一个 epic。

---

## deferred-work schema v1 写入约束

retro skill 在做 superseded / 大群合并 / status 翻动时**必须**按 schema v1
格式（权威：`.claude/harness/conventions/deferred-work-schema.md`）：

- 翻 `status` 字段不再用 inline `— Resolved by Story X.Y` 后缀；状态变迁记入
  `历史` audit log 子段
- 大群合并（多个 FU 合并为大群锚）：被合并 FU 翻 `[status:superseded]`，
  历史子段记 `superseded by FU-X.Y.Z` + `关联` 字段交叉指
- **retro action items 严禁写入 `_bmad-output/implementation-artifacts/deferred-work.md`** —— retro action items（FU-RETRO-* 命名空间）100% 归
  `sprint-status.yaml.retro_action_items` 块；retro 段如发现 deferred-work.md 含
  `FU-RETRO-*` 条目应在 retro action items 中立 chore 移除

跑 §1 总账 freshness check：

```bash
bash .claude/harness/scripts/grep_deferred_buckets.sh --emit-section1
```

build-sync、retro-fulfill 和 stage ⑥ 提交前都会重算 §1（issue #51），retro 引用总账数字时
以这条命令的输出为准，不用自己改 §1。

---

## deferred-work 分诊（epic 收尾，0.3.3 起）

build-sync 把每条 story 的 review 延后项（spec frontmatter `deferred:`）导入
ledger 时，target 一律写 `Epic N`，bucket 写 `other`。这类条目没有指定 story，
同 epic 后面的 story 起跑时能在注入段里看到它们，epic 结束后就再也不会被注入。
retro 负责给它们找到具体去处。

```bash
bash .claude/harness/scripts/grep_pending_deferred_for_story.sh --epic <EPIC>
```

输出是 target 为 `Epic 1` 到 `Epic <EPIC>` 的全部 open 条目，早期 epic 留下没处理的
也在里面。只有一行 `No open deferred items …` 时跳过本节。

逐条处理。先读 deferred-work.md 里的完整 bullet，再读 `关联` 指向的 spec（spec
`deferred:` 里的 `evidence` 说明了问题依据），然后选一个去处：

| 情况 | 改法 |
|---|---|
| 本 epic 某条 story 实际已经修掉，代码里找得到 | status 改 `resolved` |
| 后续某条 story 会自然改到这块代码（看 epics 文件和 sprint-status 里还没 done 的 story） | target 改 `Story X.Y`，bucket 改 `cross-story`，status 不变 |
| 值得做，但没有合适的 story，属于后续版本或收尾加固 | 按 schema §3.2 / §3.3 改 bucket 和 target，例如 bucket `v0.2+` + target `v0.2+ first-sprint`；加固类归 `epic-6` 桶 |
| 不值得做、已经过时，或者被别的 FU 覆盖 | status 改 `skipped`；被覆盖的改 `superseded`，`关联` 写上覆盖它的 FU |
| 判断不了（要做产品取舍，或证据不够） | status 改 `needs-review`，target 不动，留给 solo-dev |

每改一条，在 bullet 的 `历史` 子段追加一行（没有就新建）：

```markdown
  - **历史**：
    - YYYY-MM-DD `pending → resolved` by epic-N-retro — 证据，引 1-2 个文件路径
    - YYYY-MM-DD `target: Epic N → Story 5.2` by epic-N-retro — 理由（≤120 字）
```

约束：

- 处理完以后，列表里的条目要么已关闭，要么有了新 target，要么是 `needs-review`。
  不要留下仍是 `pending` 的 `[target:Epic M]`。
- 已经是 `needs-review`、这次也没有新证据的条目，不用再动。例外：历史里写着「交给的 Story X.Y
  在导入时已经 done」的，是 build-sync 标出来的无主延后项（issue #49）。读两边的 spec 和代码，
  确认有没有人做过，做了的改 `resolved`，没做的按上表给它找去处，并在 retro 里写成一条发现。
- 没改代码就不要写 `resolved`。拿不准就写 `needs-review`。
- 不新增 FU，不改 FU id 和一句话描述。改 target 时，新值必须是 schema §3.3 里的合法写法
  （`Story X.Y` 用短格式，不写 story key 全名）。
- §1 总账不用手工更新，stage ⑥ 的 `harness-commit.py 6` 提交前会重算（issue #51）。
- 在 retro 文档里加一小节 `## Deferred-work 分诊`：先写总数和各去处的条数，再每条一行
  `FU-id：Epic N → 去处（理由）`。
- 不做 git 操作，ledger 的改动由 stage ⑥ `harness-commit.py 6` 一起提交。
