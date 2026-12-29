#!/usr/bin/env bash
# superh_test.sh — super-harness 调度层回归测试（不调用真实 claude）。
#
# 在临时目录建一个伪下游项目：harness 脚本以「未入库 + gitignore」方式部署
# （覆盖 copy_paths 补齐路径），sprint-status 用 BMad 多行块格式带 depends_on。
# 用一个假的 claude 可执行文件扮演 worker：读 stdin、在 lane worktree 里模拟
# bmad-build-auto 的提交（含 sprint-status / deferred-work 改动）、打 tag、调用
# `superh.py report`，并输出 stream-json 事件。
#
# 覆盖：
#   P*  plan / tick 的就绪判定（depends_on、串行回退、epic 屏障）
#   L*  prepare + launch + report 全链路，lane 阶段推导
#   I*  两路并行合流：第一路 ff，第二路 rebase + 账本冲突自动消解 + tag 搬迁 +
#       worktree 内 build-verify
#   V*  合流验证门：没 rebase 的 lane 跳过；rebase 过的 lane 验证失败 → held、
#       sprint 分支不动；在 lane 里修好并 commit 后重跑 integrate 合入
#   C*  真代码冲突 → exit 3 → 人工解决后 integrate 续跑
#   X*  mark / cleanup / abandon
#   K31 磁盘余量（issue #31）：低于阈值停派发 / 暂缓合流、disk-cleanup 一次、
#       disk_full 阶段与自动重排上限、verify 的 ENOSPC 不记成 hold_kind=verify、spec 备份恢复
#   K33 story_dependencies 折行的流式列表、读不懂时 halt；第二次合流冲突（issue #33）
#   K34 内存（issue #34）：低于阈值停派发、reclaimed 阶段与一次一路重排、mem-wait；
#       build-slot 编译令牌；keep-patch
#   K35 几路共用的递增编号：合流前顺延、改引用、sequence_renumber_command（issue #35）
#   K36 子模块：指针冲突自动合并、兼容清单、主线快进 + submodule update、清理子模块里的
#       lane 分支；手工 rebase 到更新的 sprint 分支后 onto 跟着走（issue #36）
#   K37 负载抖动记录：flaky、合流写进 spec、两路以上提示、已知抖动（issue #37）
#   K38 start-run --epic 限定范围（issue #38）
#   K39 retro_gate=block 每次派发前检查、retro-gate / regate、被 gate 拦在 Finalize 的 lane 续作（issue #39）
#   K45s done tag 打早了：postmerge 给 sync，build-sync --commit --tag 补 sync 并挪 tag（issue #45 第 3 节）
#   K45r worker 撞上 API 限流：rate_limited 阶段、到点 rate-retry、weekly 先试一路、多路撞上限停派发、
#        rate-wait（issue #45 第 4 节）
#   K47 中文 story key：git 输出不转义，reopen 认得出 spec（issue #47）
#   K45 合流验证和合流钩子（issue #45）：verify_when: always、worker 回报验证没跑完时不论 rebase
#       都跑 verify_command（没配时 WARN + 看板）；rebase 时内容变了的提交（REBASE_CHANGED、spec 对应表
#       标「变了」、rebase_commit_check_command 失败 held、--accept-rebase-check）；integrate_hook_command
#       （没 rebase 的 lane 也执行、改动成提交、失败 held 并退回）；epic_verify_command 和 epic-verify 结果文件
#   K44 codex 被跳过、没补跑：tick 的 codex_skipped（含相邻两条都跳过）、看板「需要你处理」；
#       带 --codex-skip-reason 的 ready 没有 followup tag 时 report 拒收（issue #44）
#   K42 worker 在 spec 还是 in-progress、工作区有未提交改动时退出：launch 的 EXIT_STATE 和 DETAIL、
#       retry 保留半成品（issue #42）
#   K43 flaky 记下本流水线同时在跑的命令和编译令牌占用者，写进 spec 表格的新列；
#       读不到 /proc 时留空（issue #43）
#   K40 子模块 url 是本机路径时合流后的 submodule update、失败记进 lane 并在 tick / 看板 /
#       postmerge 露出、submodule-update 修复；worker prompt 和后缀按模式写主线规则；
#       有 .gitmodules 没配 submodules 时 start-run 告警（issue #40）
#   K41 submodules 的三种写法；lane 从主 worktree 的子模块仓库初始化、本路分支用 branch_prefix；
#       integrate 推送主线、推送失败记进 lane、submodule-advance 补推；子模块里的 sequences
#       顺延；submodule-branches 看 remote 分支和 --prune --remote；run-inline 的
#       submodule-advance 快进、不是后代时 halt（issue #41）
#   K48 没有自己提交的 baseline（开 lane 时的 sprint 提交）rebase 之后改成 onto：BASELINE_REVISION_REBASED、
#       spec frontmatter（issue #48）；两路把延后项互相交给对方（issue #49）；ff 之后记录出错不挂起、
#       截断在汉字中间的 diffstat、上下文变了的提交、冲突进合流记录（issue #52）
#   K55 子模块主线快进到本机的非裸仓库：advance: {mode: local-ff}（issue #55）
#   K57 bg / leftovers：登记、列出、结束后台命令；cleanup 时一并结束（issue #57）
#   K61 launch 脱离调用方：前台那个进程被杀，worker 照常跑完，tick 给 orphaned、watch 会醒；held(verify)
#       用 resume 交回 worker 修，修完必跑 verify_command，上限 2 次；flaky 拒收空摘录（issue #61）
#   K63 codex_gate_stories 的 story 在 epic 有没补跑的 marker 时不派发；spec 还没收口时 report ready
#       拒收（issue #63）
#
# 用法：bash superh_test.sh   （从 plugin 源码树运行，脚本取同目录的 harness 脚本）

# No pipefail: assertions are `echo "$OUT" | grep -q ...`, and grep -q exits on the
# first match — the writer may then take SIGPIPE, which pipefail would turn into a
# spurious failure (seen as an intermittent M6).
set -u

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_DIR="$(cd "$HERE/.." && pwd)"

PASS=0
FAIL=0
ok()  { PASS=$((PASS + 1)); echo "  ok   $*"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL $*"; }
sedi() { sed -i.sedbak "$@" && rm -f "${!#}.sedbak"; }   # GNU and BSD sed; the file is the last argument
check() { local name="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$name"; else bad "$name"; fi; }

# pwd -P: on macOS mktemp lives under /var -> /private/var; git reports the
# resolved path, so compare against the physical one.
TMP="$(cd "$(mktemp -d)" && pwd -P)"
# issue #31: disk_min_free_gb defaults to auto (up to 10G); pin the free space so the suite doesn't
# depend on the machine (the K31 section lowers it per command)
export SUPERH_TEST_DISK_FREE_GB=500
# issue #61: launch / integrate detach from the caller; most sections kill them on purpose and
# look at the pid they started, so they run in the foreground here (the K61 section doesn't)
export SUPERH_NO_DETACH=1
# issue #34: same for memory (mem_min_available_gb auto = 10% of MemTotal, at most 4G)
export SUPERH_TEST_MEM_AVAIL_GB=64 SUPERH_TEST_MEM_TOTAL_GB=128
trap 'rm -rf "$TMP"' EXIT
PROJ="$TMP/proj"
mkdir -p "$PROJ"
cd "$PROJ"

git init -q -b sprint .
git config user.email t@example.com
git config user.name Tester
git config commit.gpgsign false
git config tag.gpgsign false

ART=_bmad-output/implementation-artifacts
mkdir -p "$ART" src .claude/harness/scripts .claude/harness/prompts
cp "$PLUGIN_DIR"/scripts/*.py "$PLUGIN_DIR"/scripts/*.sh .claude/harness/scripts/
cat > .claude/harness/harness-project-config.yaml <<'EOF'
project_display_name: 'Fixture'
artifacts_root: '_bmad-output/implementation-artifacts'
EOF
cp "$PLUGIN_DIR/prompts/"*.md .claude/harness/prompts/

# fake claude: acts as the worker inside the lane worktree
FAKE="$TMP/fake-claude"
cat > "$FAKE" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
cat >/dev/null   # consume prompt
echo '{"type":"system","subtype":"init","model":"fake-model","session_id":"sess-'"$SUPERH_KEY"'"}'
KEY="$SUPERH_KEY"
ART=_bmad-output/implementation-artifacts
MODE="$(cat "$SUPERH_MAIN_ROOT/.fake-mode-$KEY" 2>/dev/null || echo ok)"
git tag "harness/$KEY/start"
case "$MODE" in
  blocked)
    python3 "$SUPERH_MAIN_ROOT/.claude/harness/scripts/superh.py" report "$KEY" --status blocked --summary "bmad-build-auto HALT: intent gap"
    echo '{"type":"result","result":"blocked","is_error":false}'
    exit 0 ;;
  silent)
    echo '{"type":"result","result":"forgot to report","is_error":false}'
    exit 0 ;;
  bgexit)   # issue #16: Agent went to the background, worker ended its turn
    printf 'half-built\n' > src/half.txt
    printf 'base, edited by a half-run build\n' > src/shared.txt
    echo '{"type":"assistant","message":{"content":[{"type":"tool_use","id":"tu1","name":"Agent","input":{}}]}}'
    echo '{"type":"user","parent_tool_use_id":null,"message":{"content":[{"type":"tool_result","tool_use_id":"tu1","content":[{"type":"text","text":"Async agent launched successfully. agentId: a1"}]}]}}'
    echo '{"type":"result","result":"waiting for the build agent to finish","is_error":false,"num_turns":8}'
    exit 0 ;;
  diskfull) # issue #31: cargo dies on a full disk, the worker never reports
    echo '{"type":"user","parent_tool_use_id":null,"message":{"content":[{"type":"tool_result","tool_use_id":"tu2","content":"error: could not write output: No space left on device (os error 28)"}]}}'
    exit 1 ;;
  ratelimit) # issue #45: the worker's own session hits the API rate limit; it never reports
    python3 - "$SUPERH_MAIN_ROOT/.fake-rate-$KEY" <<'PY3'
import json, sys
print(json.dumps({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 429,
                  "terminal_reason": "api_error", "result": open(sys.argv[1], encoding="utf-8").read().strip()}))
PY3
    exit 1 ;;
  gateblock) # issue #39: B1 finished, the Finalize commit refused by the retro gate
    printf 'code for %s\n' "$KEY" > "src/$KEY.txt"
    printf 'lane edit of %s\n' "$KEY" > src/rg-shared.txt
    cat > "$ART/spec-$KEY.md" <<SPEC
---
status: done
baseline_revision: $(git rev-parse HEAD)
followup_review_recommended: false
---
# spec $KEY

## Auto Run Result

Status: done
SPEC
    git add -A
    printf 'scratch\n' > "scratch-$KEY.txt"
    python3 "$SUPERH_MAIN_ROOT/.claude/harness/scripts/superh.py" report "$KEY" --status blocked \
      --summary "Finalize 提交被 pre-commit retro 闸门拦下，改动已 staged 未提交" \
      --halt "retro_gate: Finalize 提交被 retro 闸门拦下（retro_gate=block，1 条 dev retro 项未兑现）"
    echo '{"type":"result","result":"blocked","is_error":false}'
    exit 0 ;;
  nestedbg) # a nested sub-agent backgrounding a command is not the worker's own turn
    echo '{"type":"user","parent_tool_use_id":"tu9","message":{"content":[{"type":"tool_result","tool_use_id":"tu10","content":"Command running in background with ID: b1"}]}}'
    echo '{"type":"result","result":"forgot to report","is_error":false}'
    exit 0 ;;
esac
# "implementation"
case "$MODE" in
  conflict) printf 'shared line from %s\n' "$KEY" > src/shared.txt ;;
  migration)  # issue #35: takes the next migration number it sees on its own base
    mkdir -p db/migrations
    N="$(ls db/migrations | sed -n 's/^\([0-9]\{6\}\)_.*/\1/p' | sort | tail -1)"
    NN="$(printf '%06d' $((10#${N:-0} + 1)))"; STEM="${NN}_${KEY//-/_}"
    printf 'create table t;\n' > "db/migrations/$STEM.up.sql"
    printf 'drop table t;\n' > "db/migrations/$STEM.down.sql"
    printf 'code for %s, migration %s\n' "$KEY" "$STEM" > "src/$KEY.txt" ;;
  submod)  # issue #36: the change lives in a submodule too; the manifest records its commit
    SUB="$(git rev-parse HEAD:vendor/up)"
    if [ -e vendor/up/.git ]; then
      # issue #41: prepare cloned it from the main worktree's submodule repository and
      # checked out this lane's branch; publish the branch there (origin) like a worker would
      PUB=1
    else
      PUB=0; git -C "$SUPERH_MAIN_ROOT/vendor/up" worktree add -q -b "story/$KEY" "$PWD/vendor/up" "$SUB"
    fi
    printf 'upstream change for %s\n' "$KEY" > "vendor/up/$KEY.txt"
    git -C vendor/up add -A && git -C vendor/up commit -qm "upstream: $KEY"
    [ "$PUB" = 1 ] && git -C vendor/up push -q origin HEAD
    git add vendor/up
    printf 'upstream: %s\n' "$(git -C vendor/up rev-parse HEAD)" > compat.txt
    printf 'code for %s\n' "$KEY" > "src/$KEY.txt" ;;
  submig)  # issue #41: a migration numbered inside the submodule, referenced from the parent
    D=vendor/up/db; mkdir -p "$D"
    N="$(ls "$D" | sed -n 's/^\([0-9]\{6\}\)_.*/\1/p' | sort | tail -1)"
    STEM="$(printf '%06d' $((10#${N:-0} + 1)))_${KEY//-/_}"
    printf 'create table t;\n' > "$D/$STEM.sql"
    git -C vendor/up add -A && git -C vendor/up commit -qm "upstream: migration $STEM"
    git add vendor/up
    printf 'code for %s, migration %s\n' "$KEY" "$STEM" > "src/$KEY.txt" ;;
  subpush) # issue #40: the submodule commit goes to the url repository only; the lane has no checkout
    SUB="$(git rev-parse HEAD:vendor/up)"; UP="$(git config -f .gitmodules submodule.vendor/up.url)"
    C="$SUPERH_MAIN_ROOT/../upclone-$KEY"
    git clone -q "$SUPERH_MAIN_ROOT/vendor/up" "$C" && git -C "$C" checkout -q --detach "$SUB"
    printf 'upstream change for %s\n' "$KEY" > "$C/$KEY.txt"
    git -C "$C" add -A && git -C "$C" -c user.email=t@example.com -c user.name=T commit -qm "upstream: $KEY"
    [ -f "$SUPERH_MAIN_ROOT/.fake-nopush-$KEY" ] || git -C "$C" push -q "$UP" "HEAD:refs/heads/side-$KEY"
    git update-index --cacheinfo "160000,$(git -C "$C" rev-parse HEAD),vendor/up"
    printf 'code for %s\n' "$KEY" > "src/$KEY.txt" ;;
  *)        printf 'code for %s\n' "$KEY" > "src/$KEY.txt" ;;
esac
# bmad-build-auto touching the shared ledgers
python3 - "$ART/sprint-status.yaml" "$KEY" <<'PY'
import sys, re
p, key = sys.argv[1], sys.argv[2]
t = open(p, encoding="utf-8").read()
t = re.sub(r"(\n  %s:\n    status: )backlog" % re.escape(key), r"\1review", t)
t = re.sub(r"last_updated: .*", "last_updated: build-of-%s" % key, t)
open(p, "w", encoding="utf-8").write(t)
PY
printf -- '- FU-%s.A1 from build of %s\n' "$KEY" "$KEY" >> "$ART/deferred-work.md"
# issue #21: the worker's own dispatch, with the prompt the test put in .fake-agent-<KEY>
if [ -f "$SUPERH_MAIN_ROOT/.fake-agent-$KEY" ]; then
python3 - "$SUPERH_MAIN_ROOT/.fake-agent-$KEY" <<'PY2'
import json, sys
print(json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "tuA", "name": "Agent",
      "input": {"description": "Follow-up review X", "prompt": open(sys.argv[1], encoding="utf-8").read()}}]}}))
PY2
fi
printf 'epic context compiled while building %s\n' "$KEY" > "$ART/epic-${KEY%%-*}-context.md"
cat > "$ART/spec-$KEY.md" <<SPEC
---
status: done
baseline_revision: $(git rev-parse HEAD)
followup_review_recommended: false
---
# spec $KEY

## Auto Run Result

Status: done
SPEC
[ -f "$SUPERH_MAIN_ROOT/.fake-spec-extra-$KEY" ] && cat "$SUPERH_MAIN_ROOT/.fake-spec-extra-$KEY" >> "$ART/spec-$KEY.md"
git add -A
git commit -qm "feat($KEY): implement"
git tag "harness/$KEY/built"
python3 .claude/harness/scripts/harness-commit.py build-verify "$KEY" > "$SUPERH_MAIN_ROOT/.bv-$KEY.log" 2>&1 || true
python3 "$SUPERH_MAIN_ROOT/.claude/harness/scripts/superh.py" report "$KEY" --status ready --summary "built ok"
echo '{"type":"result","result":"done","is_error":false,"total_cost_usd":0.01,"num_turns":3}'
EOF
chmod +x "$FAKE"

cat > .claude/harness/parallel.yaml <<EOF
max_slots: 2
no_deps_policy: serial
worktree_root: '$TMP/wt'
claude_bin: '$FAKE'
copy_paths: [.claude/harness]
EOF

cat > "$ART/sprint-status.yaml" <<'EOF'
generated: 2026-11-01
last_updated: 2026-11-01
development_status:
  epic-1:
    status: backlog
  1-1-alpha:
    status: backlog
    depends_on: []
  1-2-beta:
    status: backlog
    depends_on: []
  1-3-gamma:
    status: backlog
    depends_on: [1-1-alpha]
  1-4-delta:
    status: backlog
  epic-1-retrospective:
    status: optional
  epic-2:
    status: backlog
  2-1-epsilon:
    status: backlog
    depends_on:
      - 1.2
EOF
printf '# deferred work\n' > "$ART/deferred-work.md"
mkdir -p _bmad/custom
cat > _bmad/custom/bmad-build-auto.toml <<'EOF'
[workflow]
[[workflow.review_layers]]
id = "codex-cross-model"
instruction = "run /codex:adversarial-review on the diff"
EOF
printf 'base\n' > src/shared.txt
printf '.claude/\n.fake-mode-*\n.fake-nopush-*\n.fake-agent-*\n.fake-spec-extra-*\n.fake-rate-*\n.bv-*\n' > .gitignore
git add -A
git commit -qm "init"

SH="python3 $PROJ/.claude/harness/scripts/superh.py"
result_edit() {  # result_edit <KEY> '<python statements on d>'
python3 - "$(git rev-parse --git-common-dir)/super-harness/lanes/$1.result.json" "$2" <<'PY'
import json, sys
p, code = sys.argv[1], sys.argv[2]
d = json.load(open(p)); exec(code); json.dump(d, open(p, "w"))
PY
}
PM() { $SH postmerge "$1" | sed -n 's/^NEXT=//p'; }
lane_edit() {  # lane_edit <KEY> '<python statements on d>' — simulate an interrupted dispatcher
python3 - "$(git rev-parse --git-common-dir)/super-harness/lanes/$1.json" "$2" <<'PY'
import json, sys
p, code = sys.argv[1], sys.argv[2]
d = json.load(open(p)); exec(code); json.dump(d, open(p, "w"))
PY
}
jget() { python3 -c 'import json,sys; d=json.load(sys.stdin); print(eval(sys.argv[1], {"d": d}))' "$1"; }

echo "== P: readiness"
$SH start-run >/dev/null
TICK="$($SH tick)"
LAUNCH="$(echo "$TICK" | jget 'd["launch"]')"
[ "$LAUNCH" = "['1-1-alpha', '1-2-beta']" ] && ok "P1 two independent stories ready, capped by slots" || bad "P1 launch=$LAUNCH"
PLAN="$($SH plan --json)"
echo "$PLAN" | jget '[s for s in d["stories"] if s["key"]=="1-3-gamma"][0]["reasons"]' | grep -q '等待依赖 1-1-alpha' \
    && ok "P2 explicit depends_on waits" || bad "P2 gamma reasons"
echo "$PLAN" | jget '[s for s in d["stories"] if s["key"]=="1-4-delta"][0]["reasons"]' | grep -q '串行' \
    && ok "P3 missing depends_on falls back to serial" || bad "P3 delta reasons"
echo "$PLAN" | jget '[s for s in d["stories"] if s["key"]=="2-1-epsilon"][0]["reasons"]' | grep -q 'epic 1' \
    && ok "P4 epic barrier" || bad "P4 epsilon reasons"
[ "$(echo "$TICK" | jget 'd["epic_start"]')" = "[1]" ] && ok "P5 epic_start flags first epic" || bad "P5 epic_start"

echo "== L: prepare + launch"
mkdir -p .claude/harness/.backup/20260101-000000 .claude/harness/scripts/__pycache__
touch .claude/harness/.backup/20260101-000000/old.md .claude/harness/scripts/__pycache__/x.pyc
for k in 1-1-alpha 1-2-beta; do
    OUT="$($SH prepare $k)"; echo "$OUT" | grep -q '^STATUS=ok' && ok "L1 prepare $k" || { bad "L1 prepare $k"; echo "$OUT"; }
done
check "L2 copied untracked .claude/harness into worktree" test -f "$TMP/wt/1-1-alpha/.claude/harness/scripts/harness-commit.py"
[ ! -e "$TMP/wt/1-1-alpha/.claude/harness/.backup" ] && [ ! -e "$TMP/wt/1-1-alpha/.claude/harness/scripts/__pycache__" ] \
    && ok "L3b deploy backups and __pycache__ not copied into lane" || bad "L3b lane got .backup or __pycache__"
[ -z "$(git -C "$TMP/wt/1-1-alpha" status --porcelain -uall)" ] && ok "L3 lane worktree clean" || bad "L3 lane worktree dirty"
[ "$(echo "$($SH tick)" | jget 'd["slots"]["free"]')" = "0" ] && ok "L4 prepared lanes hold slots" || bad "L4 slots"
$SH launch 1-1-alpha > "$TMP/l1.out" &
$SH launch 1-2-beta > "$TMP/l2.out" &
wait
grep -q '^STAGE=ready' "$TMP/l1.out" && ok "L5 lane alpha ready" || { bad "L5 alpha"; cat "$TMP/l1.out"; cat "$PROJ/.bv-1-1-alpha.log"; }
grep -q '^STAGE=ready' "$TMP/l2.out" && ok "L6 lane beta ready" || { bad "L6 beta"; cat "$TMP/l2.out"; }
grep -q '^SESSION=sess-1-1-alpha' "$TMP/l1.out" && ok "L7 session id captured from stream" || bad "L7 session"
grep -q '^STATUS=ok' "$PROJ/.bv-1-1-alpha.log" && ok "L8 build-verify passes inside lane worktree" || { bad "L8"; cat "$PROJ/.bv-1-1-alpha.log"; }
TICK="$($SH tick)"
[ "$(echo "$TICK" | jget 'd["next_action"]')" = "integrate" ] && ok "L9 next_action=integrate" || bad "L9 $(echo "$TICK" | jget 'd["next_action"]')"

echo "== I: integrate"
OLD_BUILT_BETA="$(git rev-parse harness/1-2-beta/built)"
# verify gate: passes only once beta's lane carries the "fixed" commit (see V*)
cat >> .claude/harness/parallel.yaml <<'EOF2'
verify_command: 'grep -q fixed "$SUPERH_WORKTREE/src/1-2-beta.txt"'
EOF2
OUT="$($SH integrate 1-1-alpha)"; RC=$?
[ $RC -eq 0 ] && ok "I1 alpha integrates (ff)" || { bad "I1 rc=$RC"; echo "$OUT"; }
echo "$OUT" | grep -qx 'VERIFY=skipped-not-rebased' && ok "V1 lane not rebased → verify skipped" || { bad "V1"; echo "$OUT"; }
[ "$(git rev-parse HEAD)" = "$(git rev-parse story/1-1-alpha)" ] && ok "I2 sprint branch fast-forwarded" || bad "I2"
# R: the dispatcher died after the ff but before recording `merged` (no-rebase path).
# Worst case: nothing about the merge was persisted. A re-run must not move start.
START_ALPHA="$(git rev-parse harness/1-1-alpha/start)"
lane_edit 1-1-alpha 'd["phase"]="launched"; [d.pop(k, None) for k in ("merged_head","merged_at","onto","rebased")]'
echo "$($SH tick)" | jget 'd["integrate"]' | grep -q '1-1-alpha' && ok "R1 un-recorded ff lane is routed to integrate" || bad "R1"
OUT="$($SH integrate 1-1-alpha)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -q '^RECOVERED=already-merged' && ok "R2 integrate recognises the completed ff" || { bad "R2 rc=$RC"; echo "$OUT"; }
[ "$(git rev-parse harness/1-1-alpha/start)" = "$START_ALPHA" ] && [ "$START_ALPHA" != "$(git rev-parse HEAD)" ] \
    && ok "R3 start tag untouched (audit range not collapsed)" || bad "R3 start moved to $(git rev-parse harness/1-1-alpha/start)"
echo "$OUT" | sed -n '/BUILD_VERIFY<</,/>>/p' | grep -q 'STATUS=ok' && ok "R4 build-verify still sees the story's commits" || { bad "R4"; echo "$OUT"; }
[ "$(echo "$($SH tick)" | jget 'd["next_action"]')" = "post-merge" ] && ok "I3 merged lane → post-merge first" || bad "I3"
# close-out (run.md §4), driven by postmerge; interrupted between commit and tag
[ "$(PM 1-1-alpha)" = "sync" ] && ok "M1 postmerge: fresh merge → sync" || bad "M1 $($SH postmerge 1-1-alpha)"
python3 .claude/harness/scripts/harness-commit.py build-sync 1-1-alpha > "$TMP/bs.out" 2>&1; BS=$?
if [ $BS -eq 0 ]; then git commit -qm "story(1-1-alpha): sync sprint status & deferred ledger"; fi
[ "$(PM 1-1-alpha)" = "tag" ] && ok "M2 committed but untagged → tag (no second build-sync)" || bad "M2 $($SH postmerge 1-1-alpha)"
git tag harness/1-1-alpha/done
[ "$(PM 1-1-alpha)" = "finish" ] && ok "M3 tagged → finish (no test step)" || bad "M3 $($SH postmerge 1-1-alpha)"
[ "$($SH mark 1-1-alpha --phase done | head -1)" = "STATUS=ok" ] && ok "I4 mark done after done tag" || bad "I4"
grep -A1 '1-1-alpha:' "$ART/sprint-status.yaml" | grep -q 'status: done' && ok "I5 build-sync set alpha done" || { bad "I5"; cat "$TMP/bs.out"; }

SPRINT_BEFORE="$(git rev-parse HEAD)"
OUT="$($SH integrate 1-2-beta)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -qx 'VERIFY=failed' && echo "$OUT" | grep -q '^REASON=合流后验证不通过' \
    && ok "V2 rebased lane fails verify_command → halt" || { bad "V2 rc=$RC"; echo "$OUT"; }
[ "$(git rev-parse HEAD)" = "$SPRINT_BEFORE" ] && ok "V3 sprint branch untouched on verify failure" || bad "V3"
[ "$($SH board --json | jget '[x["stage"] for x in d if x["key"]=="1-2-beta"][0]')" = "held" ] \
    && ok "V4 lane held" || bad "V4"
$SH tick | jget 'd["attention"]' | grep -q 'superh.py integrate 1-2-beta' \
    && ok "V5 takeover hint says fix, commit, re-run integrate" || { bad "V5"; $SH tick; }
WT_BETA="$TMP/wt/1-2-beta"
echo fixed >> "$WT_BETA/src/1-2-beta.txt" && git -C "$WT_BETA" commit -qam "fix(1-2-beta): make verify pass"
OUT="$($SH integrate 1-2-beta)"; RC=$?
[ $RC -eq 0 ] && ok "I6 beta integrates after rebase + fix" || { bad "I6 rc=$RC"; echo "$OUT"; }
echo "$OUT" | grep -qx 'VERIFY=passed' && ok "V6 verify passes after the fix" || { bad "V6"; echo "$OUT"; }
echo "$OUT" | grep -q 'NOTE=auto-resolved: .*sprint-status.yaml' && ok "I7 sprint-status conflict auto-resolved" || { bad "I7"; echo "$OUT"; }
echo "$OUT" | grep -q 'NOTE=auto-resolved: .*deferred-work.md (按 FU 合并)' && ok "I8 deferred-work merged per FU" || bad "I8"
grep -q 'FU-1-1-alpha.A1' "$ART/deferred-work.md" && grep -q 'FU-1-2-beta.A1' "$ART/deferred-work.md" \
    && ok "I9 both ledger entries kept" || bad "I9"
NEW_BUILT_BETA="$(git rev-parse harness/1-2-beta/built)"
[ "$NEW_BUILT_BETA" != "$OLD_BUILT_BETA" ] && git merge-base --is-ancestor "$NEW_BUILT_BETA" HEAD \
    && ok "I10 built tag carried onto rebased commit" || bad "I10"
# implement + fix + the rebase hash-map record (issue #25) on top of the new base
[ "$(git rev-parse harness/1-2-beta/start)" = "$(git rev-parse 'story/1-2-beta~3')" ] \
    && ok "I11 start tag moved to rebase base" || bad "I11"
echo "$OUT" | grep -q "^REWRITTEN=${OLD_BUILT_BETA:0:12} → ${NEW_BUILT_BETA:0:12} feat(1-2-beta): implement" \
    && grep -q "| ${OLD_BUILT_BETA:0:12} | ${NEW_BUILT_BETA:0:12} | feat(1-2-beta): implement |" "$ART/spec-1-2-beta.md" \
    && [ "$(git log --format=%s 'story/1-2-beta~3..story/1-2-beta' | grep -c '^docs(1-2-beta): record commit hashes rewritten')" = "1" ] \
    && ok "I11b rebase: old → new hash map printed, appended to the spec, committed (issue #25)" || { bad "I11b"; echo "$OUT"; tail -8 "$ART/spec-1-2-beta.md"; }
[ -z "$(git branch --list 'super-harness-tmp/*')" ] && ok "I12 temp branches removed" || bad "I12"
grep -A1 '1-1-alpha:' "$ART/sprint-status.yaml" | grep -q 'status: done' && ok "I13 sprint branch ledger kept alpha=done" || bad "I13"
echo "$OUT" | grep -q '^STATUS=ok' && echo "$OUT" | sed -n '/BUILD_VERIFY<</,/>>/p' | grep -q 'STATUS=ok' \
    && ok "I14 post-rebase build-verify ok" || bad "I14"
# R: same interruption on the rebase path (onto was persisted before the rebase).
START_BETA="$(git rev-parse harness/1-2-beta/start)"
lane_edit 1-2-beta 'd["phase"]="integrating"; d.pop("merged_head", None)'
OUT="$($SH integrate 1-2-beta)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -q '^RECOVERED=' && [ "$(git rev-parse harness/1-2-beta/start)" = "$START_BETA" ] \
    && ok "R5 rebased lane recovered without moving start" || { bad "R5 rc=$RC"; echo "$OUT"; }
result_edit 1-2-beta 'd["codex_skip_reason"] = "quota_exhausted"'
OUT="$($SH postmerge 1-2-beta)"
echo "$OUT" | grep -qx 'NEXT=sync' && echo "$OUT" | grep -qx 'MARKER=write' && ok "M5 codex skipped → marker to write" || { bad "M5"; echo "$OUT"; }
MK="$ART/1-2-beta.codex-skipped.json"
printf '{"key":"1-2-beta","reason":"quota_exhausted","skipped_at":"2026-11-02T00:00:00Z"}\n' > "$MK"
OUT="$($SH postmerge 1-2-beta)"
echo "$OUT" | grep -qx 'MARKER=present' && ok "M6 existing marker → present (never rewritten)" || { bad "M6"; echo "$OUT"; }
# W: the session dies inside the sync step — restart must resume, not halt on a dirty tree
OUT="$($SH start-run)"
echo "$OUT" | grep -qx 'MAIN_CLEAN=resumable' && echo "$OUT" | grep -qx 'RESUMABLE_LANES=1-2-beta' \
    && ok "W1 marker written, not committed → resumable" || { bad "W1"; echo "$OUT"; }
python3 .claude/harness/scripts/harness-commit.py build-sync 1-2-beta >/dev/null 2>&1   # staged, then "crash"
OUT="$($SH start-run)"
echo "$OUT" | grep -qx 'MAIN_CLEAN=resumable' && [ "$(PM 1-2-beta)" = "sync" ] \
    && ok "W2 build-sync staged, not committed → resumable, postmerge says sync" || { bad "W2"; echo "$OUT"; }
echo junk > src/unrelated.txt
OUT="$($SH start-run)"
echo "$OUT" | grep -qx 'MAIN_CLEAN=false' && ok "W3 any unrelated dirty file still halts" || { bad "W3"; echo "$OUT"; }
rm -f src/unrelated.txt
python3 .claude/harness/scripts/harness-commit.py build-sync 1-2-beta > "$TMP/bs2.out" 2>&1 && git commit -qm "story(1-2-beta): sync"
grep -q '^STATUS=ok' "$TMP/bs2.out" && [ -z "$(git status --porcelain)" ] \
    && ok "W4 re-running build-sync absorbs the leftovers and commits" || { bad "W4"; cat "$TMP/bs2.out"; }
git ls-files --error-unmatch "$MK" >/dev/null 2>&1 && ok "M7 build-sync commits the marker" || bad "M7"
git tag harness/1-2-beta/done
[ "$(PM 1-2-beta)" = "finish" ] && ok "M8 marker + tag done → finish" || bad "M8"
$SH mark 1-2-beta --phase done >/dev/null

echo "== C: code conflict"
TICK="$($SH tick)"
echo "$TICK" | jget 'd["launch"]' | grep -q '1-3-gamma' && ok "C0 gamma ready once alpha is done" || bad "C0 $(echo "$TICK" | jget 'd["launch"]')"
echo conflict > .fake-mode-1-3-gamma
$SH prepare 1-3-gamma >/dev/null
printf 'sprint edit\n' > src/shared.txt && git commit -qam "hotfix on sprint"
$SH launch 1-3-gamma >/dev/null
OUT="$($SH integrate 1-3-gamma)"; RC=$?
[ $RC -eq 3 ] && echo "$OUT" | grep -q 'CONFLICT_FILE=src/shared.txt' && ok "C1 code conflict → exit 3" || { bad "C1 rc=$RC"; echo "$OUT"; }
[ "$(echo "$($SH tick)" | jget 'd["attention"][0]["stage"]')" = "conflict" ] && ok "C2 board shows conflict" || bad "C2"
WT="$TMP/wt/1-3-gamma"
printf 'sprint edit\nshared line from 1-3-gamma\n' > "$WT/src/shared.txt"
git -C "$WT" add src/shared.txt   # resolved by hand; `rebase --continue` deliberately left to the dispatcher
TICK="$($SH tick)"
[ "$(echo "$TICK" | jget 'd["integrate"]')" = "['1-3-gamma']" ] && [ "$(echo "$TICK" | jget 'len(d["attention"])')" = "0" ] \
    && ok "C3 tick alone routes a hand-resolved conflict back to integrate" || { bad "C3"; echo "$TICK"; }
OUT="$($SH integrate 1-3-gamma)"; RC=$?
[ $RC -eq 0 ] && grep -q 'shared line from 1-3-gamma' src/shared.txt && grep -q 'sprint edit' src/shared.txt \
    && ok "C3b integrate finishes the rebase and merges" || { bad "C3b rc=$RC"; echo "$OUT"; }
START_GAMMA="$(git rev-parse harness/1-3-gamma/start)"

python3 - "$(git rev-parse --git-common-dir)/super-harness/lanes/1-3-gamma.json" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p)); d["phase"] = "integrating"; json.dump(d, open(p, "w"))
PY
[ "$($SH tick | jget 'd["integrate"]')" = "['1-3-gamma']" ] && ok "C4 lane stuck in integrating is routed back" || bad "C4"
OUT="$($SH integrate 1-3-gamma)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -q '^STATUS=ok' && [ "$(git rev-parse harness/1-3-gamma/start)" = "$START_GAMMA" ] \
    && ok "C5 re-running integrate on a merged-but-integrating lane is idempotent" || { bad "C5 rc=$RC"; echo "$OUT"; }

result_edit 1-3-gamma 'd["codex_skip_reason"] = "not_installed"'
git rm -q _bmad/custom/bmad-build-auto.toml && git commit -qm "project without a codex build layer"
OUT="$($SH postmerge 1-3-gamma)"
echo "$OUT" | grep -qx 'NEXT=sync' && echo "$OUT" | grep -qx 'HARNESS_STATE=codex' \
    && ok "M10 no codex layer + marker pending: harness-state 'codex' still routes to sync" || { bad "M10"; echo "$OUT"; }

echo "== X: lifecycle"
OUT="$($SH cleanup 1-3-gamma)"; echo "$OUT" | grep -q 'STATUS=halt' && ok "X1 cleanup refuses non-done lane" || bad "X1"
$SH cleanup 1-1-alpha >/dev/null
[ ! -d "$TMP/wt/1-1-alpha" ] && ! git rev-parse --verify --quiet story/1-1-alpha >/dev/null && ok "X2 cleanup removes worktree + branch" || bad "X2"
echo blocked > .fake-mode-1-4-delta
# delta is serial-gated behind gamma (not done yet); prepare manually to test the blocked path
$SH prepare 1-4-delta >/dev/null && $SH launch 1-4-delta >/dev/null
[ "$($SH board --json | jget '[x["stage"] for x in d if x["key"]=="1-4-delta"][0]')" = "blocked" ] && ok "X3 blocked report surfaces" || bad "X3"
$SH retry 1-4-delta >/dev/null && echo silent > .fake-mode-1-4-delta
git tag -d harness/1-4-delta/start >/dev/null
$SH launch 1-4-delta >/dev/null
[ "$($SH board --json | jget '[x["stage"] for x in d if x["key"]=="1-4-delta"][0]')" = "failed" ] && ok "X4 exit without report → failed" || bad "X4"
OUT="$($SH abandon 1-4-delta)"; echo "$OUT" | grep -q 'STATUS=halt' && ok "X5 abandon needs --yes" || bad "X5"
$SH abandon 1-4-delta --yes >/dev/null
! git rev-parse --verify --quiet harness/1-4-delta/start >/dev/null && [ ! -d "$TMP/wt/1-4-delta" ] \
    && ok "X6 abandon drops worktree + tags" || bad "X6"
$SH board >/dev/null && ok "X7 board renders" || bad "X7"

echo "== Q: interrupted prepare / launch"
$SH prepare 9-3-prep >/dev/null
lane_edit 9-3-prep 'd["phase"] = "preparing"'
echo "$($SH tick)" | jget 'd["launch"]' | grep -q '9-3-prep' && ok "Q1 interrupted prepare is routed back to prepare" || bad "Q1"
OUT="$($SH prepare 9-3-prep)"
echo "$OUT" | grep -q '^ROLLED_BACK=' && echo "$OUT" | grep -q '^STATUS=ok' && [ -d "$TMP/wt/9-3-prep" ] \
    && ok "Q2 prepare rolls back and redoes it" || { bad "Q2"; echo "$OUT"; }
$SH abandon 9-3-prep --yes >/dev/null
$SH prepare 9-4-prep >/dev/null
echo stray > "$TMP/wt/9-4-prep/src/stray.txt" && git -C "$TMP/wt/9-4-prep" add -A && git -C "$TMP/wt/9-4-prep" commit -qm stray
lane_edit 9-4-prep 'd["phase"] = "preparing"'
OUT="$($SH prepare 9-4-prep)"
echo "$OUT" | grep -q '^STATUS=halt' && [ -d "$TMP/wt/9-4-prep" ] \
    && [ "$($SH board --json | jget '[x["stage"] for x in d if x["key"]=="9-4-prep"][0]')" = "held" ] \
    && ok "Q3 rollback refuses when the branch has commits (held, nothing deleted)" || { bad "Q3"; echo "$OUT"; }
$SH abandon 9-4-prep --yes >/dev/null
$SH prepare 9-5-prep >/dev/null
lane_edit 9-5-prep 'd["phase"] = "launched"; d["attempts"] = 1'   # died between the two writes in launch
[ "$($SH board --json | jget '[x["stage"] for x in d if x["key"]=="9-5-prep"][0]')" = "queued" ] && ok "Q4 launched-without-proc shows queued" || bad "Q4"
OUT="$($SH launch 9-5-prep)"
echo "$OUT" | grep -q '^NOTE=上次 launch' && echo "$OUT" | grep -q '^EXIT_CODE=0' && ok "Q5 launch restarts a never-started worker" || { bad "Q5"; echo "$OUT"; }
$SH abandon 9-5-prep --yes >/dev/null

echo "== S: slots / overrides / deploy"
$SH start-run --slots 1 >/dev/null
[ "$($SH tick | jget 'd["slots"]["max"]')" = "1" ] && ok "S1 --slots overrides config for the run" || bad "S1"
$SH start-run --reset-slots >/dev/null
[ "$($SH tick | jget 'd["slots"]["max"]')" = "2" ] && ok "S2 --reset-slots restores config" || bad "S2"
cat >> .claude/harness/parallel.yaml <<'EOF'
deps_overrides:
  1-4-delta: []
  2-1-epsilon:
    - 1-4-delta
EOF
PLAN="$($SH plan --json)"
echo "$PLAN" | jget '[s for s in d["stories"] if s["key"]=="1-4-delta"][0]["deps"]' | grep -qx '\[\]' \
    && ok "S3 deps_overrides replaces missing depends_on" || bad "S3 $(echo "$PLAN" | jget '[s for s in d["stories"] if s["key"]=="1-4-delta"][0]')"
echo "$PLAN" | jget '[s for s in d["stories"] if s["key"]=="2-1-epsilon"][0]["reasons"]' | grep -q '等待依赖 1-4-delta' \
    && ok "S4 deps_overrides block list parsed" || bad "S4"
DEP="$TMP/deploy-target"; mkdir -p "$DEP"
OUT="$(DEPLOY_QUIET=1 bash "$PLUGIN_DIR/scripts/deploy_assets.sh" "$PLUGIN_DIR" "$DEP" 2>/dev/null)"
[ -f "$DEP/.claude/harness/parallel.yaml" ] && [ -f "$DEP/.claude/harness/prompts/worker.md" ] \
    && [ -f "$DEP/.claude/harness/scripts/superh.py" ] && [ -f "$DEP/.claude/harness/pipeline.md" ] \
    && [ ! -d "$DEP/.claude/commands" ] \
    && echo "$OUT" | grep -q 'installed=' && ok "S5 deploy installs assets + parallel.yaml template, no .claude/commands" || bad "S5 $OUT"
! grep -qx '.claude/harness/parallel.yaml' "$DEP/.claude/harness/.deploy-manifest.txt" \
    && ok "S5b parallel.yaml is not manifest-owned (never purged)" || bad "S5b"
echo "max_slots: 5" > "$DEP/.claude/harness/parallel.yaml"
DEPLOY_PURGE=1 DEPLOY_QUIET=1 bash "$PLUGIN_DIR/scripts/deploy_assets.sh" "$PLUGIN_DIR" "$DEP" >/dev/null 2>&1
grep -qx 'max_slots: 5' "$DEP/.claude/harness/parallel.yaml" && ok "S6 redeploy (with purge) keeps user parallel.yaml" || bad "S6"
# upgrade from super-harness 0.1.0 (config at .claude/super-harness/config.yaml)
DEP2="$TMP/deploy-legacy"; mkdir -p "$DEP2/.claude/super-harness"
git -C "$DEP2" init -q .
printf 'max_slots: 3\nno_deps_policy: epic-parallel\ndeps_overrides:\n  1-2-beta: [1-1-alpha]\n' > "$DEP2/.claude/super-harness/config.yaml"
OUT="$(cd "$DEP2" && python3 "$PLUGIN_DIR/scripts/superh.py" env 2>&1)"; RC=$?
[ "$RC" -ne 0 ] && echo "$OUT" | grep -q '0.1.0 的并行配置' \
    && ok "S7 superh refuses to fall back to defaults when only the 0.1.0 config exists" || bad "S7 rc=$RC $OUT"
ERR="$(DEPLOY_QUIET=1 bash "$PLUGIN_DIR/scripts/deploy_assets.sh" "$PLUGIN_DIR" "$DEP2" 2>&1 >/dev/null)"
cmp -s "$DEP2/.claude/super-harness/config.yaml" "$DEP2/.claude/harness/parallel.yaml" \
    && echo "$ERR" | grep -q '^migrated: .claude/harness/parallel.yaml' \
    && ok "S8 deploy carries the 0.1.0 config over verbatim (reported even when quiet)" || bad "S8 $ERR"
OUT="$(cd "$DEP2" && python3 .claude/harness/scripts/superh.py env 2>&1)"
echo "$OUT" | grep -q '"no_deps_policy": "epic-parallel"' && echo "$OUT" | grep -q '"1-2-beta"' \
    && ok "S9 migrated deps_overrides / no_deps_policy are in effect" || bad "S9 $OUT"
(cd "$DEP2" && python3 .claude/harness/scripts/superh.py doctor) | grep -q '^WARN=.claude/super-harness/' \
    && ok "S10 doctor flags the leftover 0.1.0 directory" || bad "S10"

echo "== D: lane cleanliness never edits the shared info/exclude"
EXCL="$(git rev-parse --git-common-dir)/info/exclude"
EXCL_BEFORE="$(cat "$EXCL" 2>/dev/null || true)"
mkdir -p tools nm && echo 'local' > tools/local.cfg && echo 'dep' > nm/index.js
printf 'nm/\n' >> .gitignore && git commit -qam "ignore nm/ (dir-style rule)"
cat >> .claude/harness/parallel.yaml <<'EOF2'
copy_paths:
  - .claude/harness
  - tools
link_paths:
  - nm
EOF2
OUT="$($SH doctor)"
echo "$OUT" | grep -q '^PROBLEM=tools' && echo "$OUT" | grep -q '^PROBLEM=nm' && echo "$OUT" | grep -q '^STATUS=attention' \
    && ok "D1 doctor flags untracked copy path + dir-style rule for a symlink" || { bad "D1"; echo "$OUT"; }
OUT="$($SH prepare 9-1-doc)"
echo "$OUT" | grep -q '^STATUS=halt' && echo "$OUT" | grep -q '^GITIGNORE=/tools' && echo "$OUT" | grep -q '^GITIGNORE=/nm' \
    && ok "D2 prepare fails with explicit .gitignore lines" || { bad "D2"; echo "$OUT"; }
[ "$(cat "$EXCL" 2>/dev/null || true)" = "$EXCL_BEFORE" ] && ok "D3 shared info/exclude untouched" || bad "D3"
git status --porcelain -uall | grep -q '^?? tools/local.cfg' && ok "D4 user's untracked file still visible in main worktree" || bad "D4"
[ "$($SH board --json | jget '[x["stage"] for x in d if x["key"]=="9-1-doc"][0]')" = "held" ] && ok "D5 failed prepare shows as held" || bad "D5"
$SH abandon 9-1-doc --yes >/dev/null
printf '/tools\n/nm\n' >> .gitignore && git commit -qam "ignore tools + nm for lanes"
echo "$($SH doctor)" | grep -q '^STATUS=ok' && ok "D6 doctor ok after .gitignore fix" || bad "D6"
OUT="$($SH prepare 9-2-doc)"
echo "$OUT" | grep -q '^STATUS=ok' && [ -L "$TMP/wt/9-2-doc/nm" ] && [ -f "$TMP/wt/9-2-doc/tools/local.cfg" ] \
    && [ -z "$(git -C "$TMP/wt/9-2-doc" status --porcelain -uall)" ] && ok "D7 lane clean with copied dir + symlink" || { bad "D7"; echo "$OUT"; }
$SH abandon 9-2-doc --yes >/dev/null

# ---------------------------------------------------------------- hardening
SCRIPTS="$PROJ/.claude/harness/scripts"
LANES="$(git rev-parse --git-common-dir)/super-harness/lanes"
cfg_set() {  # cfg_set <key> <raw yaml value> — replace a top-level scalar in parallel.yaml
python3 - .claude/harness/parallel.yaml "$1" "$2" <<'PY'
import sys
p, k, v = sys.argv[1:4]
lines = [l for l in open(p, encoding="utf-8").read().splitlines() if not l.startswith(k + ":")]
lines.append(f"{k}: {v}")
open(p, "w", encoding="utf-8").write("\n".join(lines) + "\n")
PY
}
lane_get() { python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(eval(sys.argv[2], {"d": d}))' "$LANES/$1.json" "$2" 2>/dev/null; }
pstart() { python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import superh; print(superh.proc_start_time(int(sys.argv[2])))' "$SCRIPTS" "$1"; }
wait_for() {  # wait_for <seconds> <command...>
    local n=$(( $1 * 10 )); shift
    while [ "$n" -gt 0 ]; do "$@" && return 0; sleep 0.1; n=$((n - 1)); done
    return 1
}
op_pgid_is() {  # op_pgid_is <KEY> [<pgid>] — the lane's in-progress marker has a child group (that one)
    local g; g="$(lane_get "$1" 'd.get("op", {}).get("pgid") or ""')"
    if [ $# -ge 2 ]; then [ "$g" = "$2" ]; else [ -n "$g" ]; fi
}
group_gone() { ! kill -0 -- "-$1" 2>/dev/null; }
lines_ge() { [ -f "$1" ] && [ "$(wc -l < "$1")" -ge "$2" ]; }
stage_of() { $SH board --json | jget "[x['stage'] for x in d if x['key']=='$1'][0]"; }
ready_lane() {  # prepare + run the fake worker to `ready`
    $SH prepare "$1" >/dev/null && $SH launch "$1" >/dev/null && [ "$(stage_of "$1")" = "ready" ]
}
# park the merged gamma lane so tick only reflects the lanes below
lane_edit 1-3-gamma 'd["phase"] = "done"'

echo "== M1: config scalars"
python3 - "$SCRIPTS" > "$TMP/m1.out" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import superh
y = r"""
verify_command: 'pnpm test'   # full suite
worktree_root: ''  # default
q1: 'it''s # not a comment'   # real comment
q2: "say \"hi\" # x"  # real
q3: "a\\b\tc\x41"
q4: plain value # comment
q5: url#frag
q6: ['a, b', "c#d", e]  # list
q7: 'unterminated # comment
q8: "x" trailing
"""
d = superh.parse_simple_yaml(y)
want = {"verify_command": "pnpm test", "worktree_root": "", "q1": "it's # not a comment",
        "q2": 'say "hi" # x', "q3": "a\\b\tcA", "q4": "plain value", "q5": "url#frag",
        "q6": ["a, b", "c#d", "e"], "q7": "'unterminated", "q8": '"x" trailing'}
for k, v in want.items():
    print(("OK" if d.get(k) == v else "BAD"), k, repr(d.get(k)))
PY
while read -r st k rest; do
    [ "$st" = OK ] && ok "M1 quoted scalar $k" || bad "M1 $k got $rest"
done < "$TMP/m1.out"
printf "worktree_root: ''   # default\n" >> "$DEP2/.claude/harness/parallel.yaml"
[ "$(cd "$DEP2" && python3 .claude/harness/scripts/superh.py env | jget 'd["worktree_root"]')" = "$TMP/deploy-legacy.worktrees" ] \
    && ok "M1b worktree_root: '' with a comment means the default location" || bad "M1b"

echo "== M2: timeouts kill the whole process group"
cfg_set prepare_timeout_sec 1
cfg_set prepare_command "'echo \$\$ > $TMP/m2.pgid; sleep 30 & echo \$! > $TMP/m2.bg; echo m2-to-stderr >&2; sleep 30'"
T0=$(date +%s)
OUT="$($SH prepare 9-8-m2)"; RC=$?
T1=$(date +%s)
[ $RC -eq 1 ] && echo "$OUT" | grep -q '^REASON=prepare 失败：prepare_command 超时' && echo "$OUT" | grep -qx 'HOLD_KIND=prepare' \
    && [ $((T1 - T0)) -lt 15 ] && ok "M2a prepare_command timeout → held quickly" || { bad "M2a rc=$RC $((T1 - T0))s"; echo "$OUT"; }
echo "$OUT" | grep -q 'm2-to-stderr' && ok "M2b stderr kept on timeout" || bad "M2b"
BG="$(cat "$TMP/m2.bg" 2>/dev/null)"; PG="$(cat "$TMP/m2.pgid" 2>/dev/null)"
[ -n "$BG" ] && ! kill -0 "$BG" 2>/dev/null && group_gone "$PG" \
    && ok "M2c no surviving sleep (background child and group gone)" || bad "M2c bg=$BG pg=$PG"
$SH abandon 9-8-m2 --yes >/dev/null
cfg_set prepare_timeout_sec 600

echo "== M3: dispatcher lock, live prepare"
sleep 300 & OTHER=$!
OUT="$(CLAUDE_PID=$OTHER $SH start-run --take-over)"
echo "$OUT" | grep -q '^STATUS=ok' && echo "$OUT" | grep -q '^LOCK_RECLAIMED=taken-over' \
    && ok "M3a --take-over hands the lock to another live session" || { bad "M3a"; echo "$OUT"; }
OUT="$($SH prepare 9-9-lock)"; RC=$?
[ $RC -eq 4 ] && echo "$OUT" | grep -q '^STATUS=locked' && [ ! -f "$LANES/9-9-lock.json" ] \
    && ok "M3b mutating command refused while another live session holds the lock" || { bad "M3b rc=$RC"; echo "$OUT"; }
OUT="$($SH start-run)"; RC=$?
[ $RC -eq 4 ] && echo "$OUT" | grep -q "^LOCK_PID=$OTHER" && ok "M3c second start-run refused, names the holder" || { bad "M3c rc=$RC"; echo "$OUT"; }
$SH tick >/dev/null && ok "M3d read-only tick still works" || bad "M3d"
kill "$OTHER"; wait "$OTHER" 2>/dev/null
OUT="$($SH start-run)"
echo "$OUT" | grep -q '^STATUS=ok' && echo "$OUT" | grep -q '^LOCK_RECLAIMED=stale' \
    && ok "M3e stale lock (holder gone) is reclaimed" || { bad "M3e"; echo "$OUT"; }
rm -f "$TMP/go"
cfg_set prepare_command "'while [ ! -f $TMP/go ]; do sleep 0.2; done'"
$SH prepare 9-10-live > "$TMP/live.out" 2>&1 &
PP=$!
wait_for 30 op_pgid_is 9-10-live || bad "M3 prepare never started"
TICK="$($SH tick)"
[ "$(echo "$TICK" | jget 'd["preparing"]')" = "['9-10-live']" ] && ! echo "$TICK" | jget 'd["launch"]' | grep -q 9-10-live \
    && ok "M3f live prepare is not routed back to prepare" || { bad "M3f"; echo "$TICK"; }
[ "$(stage_of 9-10-live)" = "preparing" ] && ok "M3g board shows it preparing" || bad "M3g $(stage_of 9-10-live)"
OUT="$($SH prepare 9-10-live)"; RC=$?
[ $RC -eq 4 ] && echo "$OUT" | grep -q '^STATUS=busy' && [ -d "$TMP/wt/9-10-live" ] \
    && ok "M3h second prepare refuses, worktree untouched" || { bad "M3h rc=$RC"; echo "$OUT"; }
touch "$TMP/go"; wait "$PP"
grep -q '^STATUS=ok' "$TMP/live.out" && [ "$(lane_get 9-10-live 'd.get("op")')" = "None" ] \
    && ok "M3i the original prepare finishes, marker cleared" || { bad "M3i"; cat "$TMP/live.out"; }
$SH abandon 9-10-live --yes >/dev/null

echo "== H1: killed prepare / integrate don't loop"
rm -f "$TMP/go" "$TMP/pk.pgids"
cfg_set prepare_command "'echo \$\$ >> $TMP/pk.pgids; while [ ! -f $TMP/go ]; do sleep 0.2; done'"
OLDPG=""
for i in 1 2 3; do
    $SH prepare 9-11-pk > "$TMP/pk$i.out" 2>&1 &
    BGP=$!
    wait_for 30 lines_ge "$TMP/pk.pgids" "$i" || bad "H1 prepare $i never started"
    [ $i -gt 1 ] && { grep -q '^ROLLED_BACK=' "$TMP/pk$i.out" && group_gone "$OLDPG" \
        && ok "H1a prepare #$i rolled back the killed one and ended its leftover group" || { bad "H1a #$i"; cat "$TMP/pk$i.out"; }; }
    OLDPG="$(tail -1 "$TMP/pk.pgids")"
    wait_for 10 op_pgid_is 9-11-pk "$OLDPG"
    kill -9 "$(lane_get 9-11-pk 'd["op"]["pid"]')"; wait "$BGP" 2>/dev/null
done
echo "$($SH tick)" | jget 'd["launch"]' | grep -q 9-11-pk && ok "H1b killed prepare routed back while under the limit" || bad "H1b"
OUT="$($SH prepare 9-11-pk)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -qx 'HOLD_KIND=prepare' && echo "$OUT" | grep -q '连续 3 次' && [ -d "$TMP/wt/9-11-pk" ] \
    && group_gone "$OLDPG" && ok "H1c third kill → held (kind=prepare), leftover group ended" || { bad "H1c rc=$RC"; echo "$OUT"; }
! echo "$($SH tick)" | jget 'd["launch"]' | grep -q 9-11-pk && ok "H1d held prepare leaves the launch list" || bad "H1d"
$SH abandon 9-11-pk --yes >/dev/null
cfg_set prepare_command "''"

ready_lane 9-12-ik && ok "H1e lane 9-12-ik ready" || bad "H1e"
echo h1 > src/h1.txt && git add src/h1.txt && git commit -qm "sprint moves: 9-12-ik must rebase"
rm -f "$TMP/ik.pgids"
cfg_set verify_command "'echo \$\$ >> $TMP/ik.pgids; sleep 30'"
OLDPG=""
for i in 1 2 3; do
    $SH integrate 9-12-ik > "$TMP/ik$i.out" 2>&1 &
    BGP=$!
    wait_for 60 lines_ge "$TMP/ik.pgids" "$i" || bad "H1 integrate $i never reached verify"
    [ $i -gt 1 ] && { grep -q '^NOTE=上次 integrate 在运行中被打断' "$TMP/ik$i.out" && group_gone "$OLDPG" \
        && ok "H1f integrate #$i resumes after a kill, leftover verify group ended" || { bad "H1f #$i"; cat "$TMP/ik$i.out"; }; }
    OLDPG="$(tail -1 "$TMP/ik.pgids")"
    [ "$(echo "$($SH tick)" | jget 'd["next_action"]')" != "integrate" ] && ok "H1g no second integrate handed out while one is live (#$i)" || bad "H1g #$i"
    if [ $i -eq 2 ]; then
        kill -TERM "$(lane_get 9-12-ik 'd["op"]["pid"]')"; wait "$BGP"; RC=$?
        [ $RC -eq 143 ] && group_gone "$OLDPG" && ok "H1h SIGTERM ends the verify group before exiting" || { bad "H1h rc=$RC"; cat "$TMP/ik$i.out"; }
    else
        kill -9 "$(lane_get 9-12-ik 'd["op"]["pid"]')"; wait "$BGP" 2>/dev/null
    fi
    if [ $i -lt 3 ]; then
        echo "$($SH tick)" | jget 'd["integrate"]' | grep -q 9-12-ik && ok "H1i killed integrate routed back (#$i)" || bad "H1i #$i"
    fi
done
OUT="$($SH integrate 9-12-ik)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -qx 'HOLD_KIND=interrupted' && group_gone "$OLDPG" \
    && ok "H1j third kill → held (kind=interrupted), leftover group ended" || { bad "H1j rc=$RC"; echo "$OUT"; }
TICK="$($SH tick)"
[ "$(echo "$TICK" | jget 'd["next_action"]')" != "integrate" ] && echo "$TICK" | jget 'd["attention"]' | grep -q 'superh.py integrate 9-12-ik' \
    && ok "H1k held lane leaves the integrate loop, takeover says re-run integrate" || { bad "H1k"; echo "$TICK"; }
cfg_set verify_timeout_sec 1
cfg_set verify_command "'echo verify-out; echo verify-err >&2; sleep 30'"
T0=$(date +%s)
OUT="$($SH integrate 9-12-ik)"; RC=$?
T1=$(date +%s)
[ $RC -eq 1 ] && echo "$OUT" | grep -qx 'HOLD_KIND=verify' && echo "$OUT" | grep -q '超时' && [ $((T1 - T0)) -lt 15 ] \
    && ok "M2d manual re-run accepted; verify timeout → held verify, quickly" || { bad "M2d rc=$RC $((T1 - T0))s"; echo "$OUT"; }
echo "$OUT" | sed -n '/VERIFY_OUTPUT<</,/>>/p' | grep -q verify-err && ok "M2e verify timeout keeps stderr" || { bad "M2e"; echo "$OUT"; }
echo "$OUT" | grep -q '^SELF_HEAL=verify-timeout-retry' && echo "$OUT" | grep -q '跑了 2 次' \
    && ok "M2f a verify timeout is re-run once before the lane is held" || { bad "M2f"; echo "$OUT"; }
cfg_set verify_command "''"
cfg_set verify_timeout_sec 1800
OUT="$($SH integrate 9-12-ik)"; RC=$?
[ $RC -eq 0 ] && [ "$(lane_get 9-12-ik 'd["phase"]')" = "merged" ] && ok "H1l after the fix integrate merges" || { bad "H1l rc=$RC"; echo "$OUT"; }
lane_edit 9-12-ik 'd["phase"] = "done"'

echo "== H2: integrate failures hold the lane"
ready_lane 9-13-dirty && ok "H2a lane 9-13-dirty ready" || bad "H2a"
echo 'coverage' > "$TMP/wt/9-13-dirty/coverage.out"
OUT="$($SH integrate 9-13-dirty)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -qx 'HOLD_KIND=lane-dirty' && echo "$OUT" | grep -q 'DIRTY=?? coverage.out' \
    && ok "H2b untracked coverage file → held lane-dirty" || { bad "H2b rc=$RC"; echo "$OUT"; }
TICK="$($SH tick)"
! echo "$TICK" | jget 'd["integrate"]' | grep -q 9-13-dirty && [ "$(echo "$TICK" | jget 'd["next_action"]')" != "integrate" ] \
    && echo "$TICK" | jget '[a["takeover"] for a in d["attention"] if a["key"]=="9-13-dirty"][0]' | grep -q 'git status' \
    && ok "H2c tick routes it to attention, not back to integrate" || { bad "H2c"; echo "$TICK"; }
rm -f "$TMP/wt/9-13-dirty/coverage.out"
OUT="$($SH integrate 9-13-dirty)"; RC=$?
[ $RC -eq 0 ] && ok "H2d integrate accepts it again once cleaned" || { bad "H2d rc=$RC"; echo "$OUT"; }
lane_edit 9-13-dirty 'd["phase"] = "done"'
ready_lane 9-14-gone && ok "H2e lane 9-14-gone ready" || bad "H2e"
git worktree remove --force "$TMP/wt/9-14-gone" && git branch -qD story/9-14-gone
OUT="$($SH integrate 9-14-gone)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -qx 'HOLD_KIND=branch-missing' && ! echo "$($SH tick)" | jget 'd["integrate"]' | grep -q 9-14-gone \
    && ok "H2f missing lane branch → held, not an endless loop" || { bad "H2f rc=$RC"; echo "$OUT"; }
$SH abandon 9-14-gone --yes >/dev/null
git branch story/9-15-left
OUT="$($SH prepare 9-15-left)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -qx 'HOLD_KIND=foreign' && ! echo "$($SH tick)" | jget 'd["launch"]' | grep -q 9-15-left \
    && ok "H2g leftover branch → held foreign (no prepare loop)" || { bad "H2g rc=$RC"; echo "$OUT"; }
$SH abandon 9-15-left --yes >/dev/null
git rev-parse --verify --quiet story/9-15-left >/dev/null && ok "H2h abandon leaves a foreign branch alone" || bad "H2h"
git branch -qD story/9-15-left

echo "== L1: quota hold stops queued lanes too"
echo blocked > .fake-mode-9-16-q
$SH prepare 9-16-q >/dev/null && $SH launch 9-16-q >/dev/null
result_edit 9-16-q 'd["status"] = "quota"'
$SH prepare 9-17-q2 >/dev/null
TICK="$($SH tick)"
[ "$(echo "$TICK" | jget 'd["quota_hold"]')" = "True" ] && [ "$(echo "$TICK" | jget 'd["queued"]')" = "[]" ] \
    && [ "$(echo "$TICK" | jget 'd["next_action"]')" != "launch" ] \
    && ok "L1 quota_hold: queued lane is not launched" || { bad "L1"; echo "$TICK"; }
$SH abandon 9-16-q --yes >/dev/null; $SH abandon 9-17-q2 --yes >/dev/null

echo "== L2: liveness checks launcher and claude child, with identity"
$SH prepare 9-18-orph >/dev/null
lane_edit 9-18-orph 'd["phase"] = "launched"; d["attempts"] = 1'
DEAD="$(sh -c 'echo $$')"
sleep 300 & CH=$!
write_proc() {  # write_proc <child_pid> <child_start>
python3 - "$LANES/9-18-orph.proc.json" "$DEAD" "$1" "$2" <<'PY'
import json, sys
p, dead, ch, cs = sys.argv[1:5]
json.dump({"key": "9-18-orph", "attempt": 1, "pid": int(dead), "pid_start": "gone", "child_pid": int(ch),
           "child_start": cs, "exit_code": None, "session_id": None}, open(p, "w"))
PY
}
write_proc "$CH" "$(pstart "$CH")"
TICK="$($SH tick)"
[ "$(stage_of 9-18-orph)" = "working" ] && echo "$TICK" | jget 'd["orphaned"]' | grep -q 9-18-orph \
    && ok "L2a launcher dead, claude child alive → working (orphaned), not crashed" || { bad "L2a $(stage_of 9-18-orph)"; echo "$TICK"; }
$SH watch 9-18-orph --interval 0.2 > "$TMP/watch.out" &
WP=$!
wait_for 20 test -f "$LANES/9-18-orph.watch.json"
[ "$(echo "$($SH tick)" | jget 'd["orphaned"]')" = "[]" ] && ok "L2b a live watcher takes it off the orphaned list" || bad "L2b"
kill "$CH"; wait "$CH" 2>/dev/null
wait_for 20 grep -q '^STAGE=' "$TMP/watch.out"; wait "$WP"
grep -qx 'STAGE=crashed' "$TMP/watch.out" && ok "L2c watch returns when the child exits; no report → crashed" || { bad "L2c"; cat "$TMP/watch.out"; }
sleep 300 & CH=$!
write_proc "$CH" "linux:1"
[ "$(stage_of 9-18-orph)" = "crashed" ] && ok "L2d live pid with a different start time is not our worker" || bad "L2d $(stage_of 9-18-orph)"
kill "$CH"; wait "$CH" 2>/dev/null
$SH report 9-18-orph --status ready --summary "reported, then the launcher died" >/dev/null
[ "$(stage_of 9-18-orph)" = "ready" ] && ok "L2e worker reported before dying → its report stands" || bad "L2e $(stage_of 9-18-orph)"
$SH abandon 9-18-orph --yes >/dev/null

echo "== B16: worker exits with a background agent still running (issue #16)"
echo bgexit > .fake-mode-9-19-bg
$SH prepare 9-19-bg >/dev/null && $SH launch 9-19-bg > "$TMP/bg.out"
grep -q '^STAGE=failed' "$TMP/bg.out" && grep -q '^DETAIL=worker 启动了后台子 agent，' "$TMP/bg.out" \
    && ok "B16a launch names the background exit" || { bad "B16a"; cat "$TMP/bg.out"; }
OUT="$($SH retry 9-19-bg)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -q 'retry 9-19-bg --reset' && echo "$OUT" | grep -q '^DIRTY=.*src/half.txt' \
    && [ "$(stage_of 9-19-bg)" = "failed" ] \
    && ok "B16b retry refuses a half-built lane and points at --reset" || { bad "B16b rc=$RC"; echo "$OUT"; }
OUT="$($SH retry 9-19-bg --reset)"; RC=$?
WT="$TMP/wt/9-19-bg"
[ $RC -eq 0 ] && echo "$OUT" | grep -q '^RESET=' && [ -z "$(git -C "$WT" status --porcelain)" ] \
    && [ "$(git -C "$WT" rev-parse HEAD)" = "$(git rev-parse 'harness/9-19-bg/start^{commit}')" ] \
    && [ "$(stage_of 9-19-bg)" = "queued" ] \
    && ok "B16c retry --reset restores the start point and requeues" || { bad "B16c rc=$RC"; echo "$OUT"; }
$SH abandon 9-19-bg --yes >/dev/null
echo nestedbg > .fake-mode-9-20-nb
mkdir -p "$TMP/bin"
cat > "$TMP/bin/docker" <<'DK'
#!/usr/bin/env bash
case "$1" in
  ps) printf 'aaaaaaaaaaaaaaaa\nbbbbbbbbbbbbbbbb\n' ;;
  inspect) cat "$FAKE_DOCKER_JSON" ;;
esac
DK
chmod +x "$TMP/bin/docker"
cat > "$TMP/docker.json" <<DJ
[{"Id": "aaaaaaaaaaaaaaaa", "Name": "/xbuild", "Mounts": [{"Source": "$TMP/wt/9-20-nb"}]},
 {"Id": "bbbbbbbbbbbbbbbb", "Name": "/other", "Mounts": [{"Source": "$TMP/wt/9-20-nb-other"}]}]
DJ
$SH prepare 9-20-nb >/dev/null && PATH="$TMP/bin:$PATH" FAKE_DOCKER_JSON="$TMP/docker.json" $SH launch 9-20-nb > "$TMP/nb.out"
grep -qx 'ORPHAN_CONTAINER=aaaaaaaaaaaa xbuild' "$TMP/nb.out" && [ "$(grep -c '^ORPHAN_CONTAINER=' "$TMP/nb.out")" = 1 ] \
    && grep -q '^WARN=还有 1 个容器' "$TMP/nb.out" \
    && ok "B16f launch reports containers still mounting the lane worktree" || { bad "B16f"; cat "$TMP/nb.out"; }
OUT="$(PATH="$TMP/bin:$PATH" FAKE_DOCKER_JSON="$TMP/docker.json" $SH retry 9-20-nb)"
echo "$OUT" | grep -qx 'ORPHAN_CONTAINER=aaaaaaaaaaaa xbuild' && echo "$OUT" | grep -q '^STATUS=ok' \
    && ok "B16g retry reports them too, without blocking" || { bad "B16g"; echo "$OUT"; }
lane_edit 9-20-nb 'd["phase"] = "launched"'   # back to failed for B16e
grep -q '^DETAIL=worker 退出' "$TMP/nb.out" && ! grep -q '启动了后台' "$TMP/nb.out" \
    && ok "B16d background calls inside nested sub-agents are not blamed" || { bad "B16d"; cat "$TMP/nb.out"; }
OUT="$($SH retry 9-20-nb --reset)"
echo "$OUT" | grep -q '^NOTE=worktree 是干净的' && echo "$OUT" | grep -q '^STATUS=ok' \
    && ok "B16e --reset on a clean lane is a no-op" || { bad "B16e"; echo "$OUT"; }
$SH abandon 9-20-nb --yes >/dev/null

echo "== D17: decision inbox, reopen / resume / override, self-heal (issue #17)"
blocked_spec() {  # blocked_spec <worktree> <key>
cat > "$1/$ART/spec-$2.md" <<SPEC
---
title: 'fixture'
status: 'blocked' # draft | ready-for-dev | in-progress | in-review | done | blocked
---

<intent-contract>

## Intent

**Problem:** list order unspecified

</intent-contract>

## Code Map

- src/

## Auto Run Result

Status: blocked
Blocking condition: intent gap
- Q1: 列表按什么排序？候选：按时间 / 按名称
SPEC
}
fake_exit() {  # fake_exit <KEY> <status> — the worker ran (attempt 1) and reported
python3 - "$LANES/$1.proc.json" "$1" <<'PY'
import json, sys
json.dump({"key": sys.argv[2], "attempt": 1, "pid": 1, "pid_start": "gone", "exit_code": 0}, open(sys.argv[1], "w"))
PY
lane_edit "$1" 'd["phase"] = "launched"; d["attempts"] = 1'
SUPERH_ATTEMPT=1 $SH report "$1" --status "$2" --summary "fixture" >/dev/null
}
hs_code() { (cd "$1" && python3 .claude/harness/scripts/harness-state.py "$2" --json | jget 'd["next_action_code"]'); }

K=9-30-gap; WT="$TMP/wt/$K"
$SH prepare $K >/dev/null
lane_edit $K 'd["phase"] = "launched"; d["attempts"] = 1'
git -C "$WT" tag "harness/$K/start"
blocked_spec "$WT" $K
cat > "$TMP/dec.json" <<'J'
[{"question": "列表按什么排序？", "options": ["按时间", "按名称"], "chosen": "按时间", "why": "和上一条 story 的列表一致"}]
J
OUT="$($SH reopen $K --why "intent gap" --decisions-file "$TMP/dec.json")"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -q '要在这一路的 worktree' && ok "D1 reopen refuses to run outside the lane worktree" || { bad "D1 rc=$RC"; echo "$OUT"; }
printf 'diff --git a/src/x b/src/x\n' > "$WT/$ART/spec-$K-intent-gap-attempt.patch"   # step-04 intent-gap leftover
OUT="$(cd "$WT" && $SH reopen $K --why "intent gap" --decisions-file "$TMP/dec.json")"; RC=$?
SPEC="$WT/$ART/spec-$K.md"
echo "$OUT" | grep -q "^MOVED_PATCH=.*patches/$K/spec-$K-intent-gap-attempt.patch" \
    && ok "D2b the saved attempt patch is moved out of the worktree, not deleted" || { bad "D2b"; echo "$OUT"; }
[ $RC -eq 0 ] && echo "$OUT" | grep -qx 'DECISION_IDS=D1' && echo "$OUT" | grep -qx 'SPEC_STATUS=draft' \
    && grep -q "^status: 'draft'" "$SPEC" && [ -z "$(git -C "$WT" status --porcelain)" ] \
    && ok "D2 reopen: spec back to draft, committed, worktree clean" || { bad "D2 rc=$RC"; echo "$OUT"; }
python3 - "$SPEC" <<'PY' && ok "D3 the answer sits inside <intent-contract>, tagged with its decision id" || bad "D3"
import sys
t = open(sys.argv[1], encoding="utf-8").read()
i, j = t.find("### Clarifications"), t.find("</intent-contract>")
assert 0 <= i < j and "A: 按时间（D1，按推荐项代答，待确认）" in t[i:j], t
PY
[ "$(git -C "$WT" log -2 --format=%s | tail -1)" = "docs($K): record bmad-build-auto halt" ] \
    && git -C "$WT" log -1 --format=%s | grep -q 'D1' \
    && ok "D4 the halted spec is its own commit (override resets to it), then the answer" || { bad "D4"; git -C "$WT" log -3 --format=%s; }
[ "$(hs_code "$WT" $K)" = "build" ] && ok "D5 harness-state routes the reopened spec back to B1" || bad "D5 $(hs_code "$WT" $K)"
[ "$($SH tick | jget 'd["decisions_pending"]')" = "['D1']" ] && $SH board | grep -q '待你确认（已按推荐项继续，1 条）' \
    && $SH board | grep -q 'D1 \[9-30-gap B1\]' && ok "D6 tick and board list the pending decision" || { bad "D6"; $SH board; }
cfg_set decision_mode ask
OUT="$(cd "$WT" && $SH reopen $K --why x --decisions-file "$TMP/dec.json")"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -q 'decision_mode 是 ask' && ok "D7 decision_mode=ask: no auto-answer" || { bad "D7 rc=$RC"; echo "$OUT"; }
cfg_set decision_mode proceed
blocked_spec "$WT" $K
OUT="$(cd "$WT" && $SH reopen $K --why "intent gap again" --decisions-file "$TMP/dec.json")"
echo "$OUT" | grep -qx 'DECISION_IDS=D2' && echo "$OUT" | grep -qx 'REOPEN_LEFT=0' && ok "D8 second reopen allowed" || { bad "D8"; echo "$OUT"; }
blocked_spec "$WT" $K
OUT="$(cd "$WT" && $SH reopen $K --why x --decisions-file "$TMP/dec.json")"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -q '到上限了' && ok "D9 third reopen refused (limit 2)" || { bad "D9 rc=$RC"; echo "$OUT"; }
git -C "$WT" checkout -q -- "$ART/spec-$K.md"
OUT="$($SH confirm D1)"
echo "$OUT" | grep -qx 'CONFIRMED=D1' && [ "$($SH tick | jget 'd["decisions_pending"]')" = "['D2']" ] \
    && ok "D10 confirm moves D1 out of the inbox" || { bad "D10"; echo "$OUT"; }
fake_exit $K blocked
BASE2="$($SH decisions --json | jget '[r for r in d if r["id"]=="D2"][0]["base"]')"
OUT="$($SH override D2 --answer "按名称")"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -qx 'STATUS=confirm' && [ "$(git -C "$WT" rev-parse HEAD)" != "$BASE2" ] \
    && ok "D11 override without --yes only explains what it would reset" || { bad "D11 rc=$RC"; echo "$OUT"; }
OUT="$($SH override D2 --answer "按名称" --yes)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx "RESET=$BASE2" && grep -q 'A: 按名称（D2，用户改判）' "$SPEC" \
    && ! grep -q 'D2，按推荐项代答' "$SPEC" && [ "$(git -C "$WT" rev-parse HEAD~1)" = "$BASE2" ] \
    && [ "$(stage_of $K)" = "queued" ] \
    && ok "D12 override --yes resets to the halt commit, writes the new answer, requeues" || { bad "D12 rc=$RC"; echo "$OUT"; }
[ "$($SH decisions --all --json | jget '[r["status"] for r in d if r["id"]=="D2"][0]')" = "overridden" ] \
    && ok "D13 D2 recorded as overridden" || bad "D13"
OUT="$($SH decide - --question "要不要 push 到远端？" --chosen "先不 push" --why "answer-policy：对外发布要人确认")"
DID="$(echo "$OUT" | sed -n 's/^DECISION_ID=//p')"
OUT="$($SH override "$DID" --answer "push")"
echo "$OUT" | grep -qx 'NEXT=dispatcher' && ok "D14 dispatcher decisions are recorded and overridable without touching a lane" || { bad "D14"; echo "$OUT"; }
$SH abandon $K --yes >/dev/null

K=9-31-b3; WT="$TMP/wt/$K"; SPEC="$WT/$ART/spec-$K.md"
$SH prepare $K >/dev/null
git -C "$WT" tag "harness/$K/start"
echo b3 > "$WT/src/$K.txt"; blocked_spec "$WT" $K
printf '{"key":"%s","reason":"quota_exhausted"}\n' "$K" > "$WT/$ART/$K.codex-skipped.json"   # B2 skipped
sedi "s/^status: 'blocked'/status: 'done'/" "$SPEC"
git -C "$WT" add -A && git -C "$WT" commit -qm "feat($K): implement" && git -C "$WT" tag "harness/$K/built" && git -C "$WT" tag "harness/$K/followup-start"
sedi "s/^status: 'done'/status: 'blocked'/" "$SPEC"
fake_exit $K blocked
[ "$(hs_code "$WT" $K)" = "blocked" ] && ok "D15 harness-state: spec blocked during B3 → blocked, not another B3 dispatch" || bad "D15 $(hs_code "$WT" $K)"
OUT="$($SH resume $K --note "按方案 A：只在列表页加排序")"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx 'SPEC_STATUS=in-review' && echo "$OUT" | grep -qx "MOVED_TAG=harness/$K/followup-start" \
    && [ "$(git rev-parse "harness/$K/followup-start^{commit}")" = "$(git -C "$WT" rev-parse HEAD)" ] \
    && grep -q '按方案 A' "$SPEC" && [ "$(stage_of $K)" = "queued" ] && [ -z "$(git -C "$WT" status --porcelain)" ] \
    && ok "D16 resume: answer in spec, status in-review, followup-start on the new commit, requeued" || { bad "D16 rc=$RC"; echo "$OUT"; }
[ "$(hs_code "$WT" $K)" = "followup" ] && ok "D17 harness-state resumes B3 (not followup-verify)" || bad "D17 $(hs_code "$WT" $K)"
OUT="$($SH resume $K --note again)"; RC=$?
[ $RC -eq 1 ] && ok "D18 resume refuses a lane that is not stopped" || { bad "D18 rc=$RC"; echo "$OUT"; }
$SH abandon $K --yes >/dev/null

K=9-32-ns; WT="$TMP/wt/$K"
$SH prepare $K >/dev/null
git -C "$WT" tag "harness/$K/start"
printf -- '---\nstatus: blocked\n---\n\n# BMad Build Auto Result\n\nStatus: blocked\nBlocking condition: unclear intent\n' \
    > "$WT/$ART/bmad-build-auto-result-x.md"
fake_exit $K blocked
OUT="$($SH resume $K --note "数据库用 PostgreSQL")"; RC=$?
PROMPT="$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import superh; c = superh.Ctx(); print(superh.render_worker_prompt(c, c.lane(sys.argv[2]), 2))' "$SCRIPTS" $K)"
[ $RC -eq 0 ] && [ ! -e "$WT/$ART/bmad-build-auto-result-x.md" ] && echo "$OUT" | grep -q '数据库用 PostgreSQL' \
    && echo "$PROMPT" | grep -q -- '- 数据库用 PostgreSQL' && ! echo "$PROMPT" | grep -q '{{' \
    && ok "D19 no spec yet: result file removed, the answer goes into the next worker prompt" || { bad "D19 rc=$RC"; echo "$OUT"; }
$SH abandon $K --yes >/dev/null

K=9-33-split; WT="$TMP/wt/$K"
$SH prepare $K >/dev/null
git -C "$WT" tag "harness/$K/start"
printf -- '---\nstatus: done\n---\n<intent-contract>\n</intent-contract>\n\n## Auto Run Result\n\nStatus: done\n' > "$WT/$ART/spec-$K.md"
echo v1 > "$WT/src/$K.txt"; git -C "$WT" add -A; git -C "$WT" commit -qm "feat($K): implement"
printf -- '---\nstory: %s\nfindings: 1\n---\n- [high] something\n' "$K" > "$WT/$ART/$K.codex-review.md"
echo v2 > "$WT/src/$K.txt"
printf '\n### Codex Review Handling (Stage 3)\n\n- [F-1 high] x — fixed: src\n' >> "$WT/$ART/spec-$K.md"
OUT="$(cd "$WT" && python3 .claude/harness/scripts/harness-commit.py 3 $K)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx "AUTO_SPLIT=left-for-stage-4 src/$K.txt" \
    && [ "$(git -C "$WT" diff --cached --name-only)" = "$ART/$K.codex-review.md" ] \
    && ok "D20 stage 3 with B2.3 edits in the tree: commits the report alone" || { bad "D20 rc=$RC"; echo "$OUT"; }
git -C "$WT" commit -qm "story($K): codex adversarial review report"
OUT="$(cd "$WT" && python3 .claude/harness/scripts/harness-commit.py 4 $K)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx "STAGED=src/$K.txt" && ok "D21 stage 4 then takes the fixes" || { bad "D21 rc=$RC"; echo "$OUT"; }
git -C "$WT" commit -qm "story($K): apply codex review fixes"
git -C "$WT" rm -q --cached "$ART/$K.codex-review.md" >/dev/null; git -C "$WT" commit -qm "drop report for D22"
echo v3 > "$WT/src/$K.txt"; printf 'x\n' > "$WT/$ART/9-99-other.md"
OUT="$(cd "$WT" && python3 .claude/harness/scripts/harness-commit.py 3 $K)"; RC=$?
[ $RC -eq 1 ] && ! echo "$OUT" | grep -q '^AUTO_SPLIT=' && ok "D22 no split when an extra path is one stage 4 would refuse" || { bad "D22 rc=$RC"; echo "$OUT"; }
rm -f "${WT:?}/${ART:?}/9-99-other.md" "${WT:?}/${ART:?}/$K.codex-review.md"; git -C "$WT" checkout -q -- src
sedi 's/^## Auto Run Result/### Auto Run Result/' "$WT/$ART/spec-$K.md"; git -C "$WT" commit -qam "h3 result heading"
OUT="$(cd "$WT" && python3 .claude/harness/scripts/harness-commit.py build-verify $K)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -q '^AUTO_FIXED=auto-run-result-heading level=h3' && ! echo "$OUT" | grep -q AUTO_RUN_RESULT_MISSING \
    && ok "D23 build-verify accepts an Auto Run Result written at the wrong heading level" || { bad "D23 rc=$RC"; echo "$OUT"; }
$SH abandon $K --yes >/dev/null

cfg_set env_check_command "'test -f $TMP/env.up'"
cfg_set env_up_command "'touch $TMP/env.up'"
K=9-34-env
$SH prepare $K >/dev/null
OUT="$($SH launch $K)"
echo "$OUT" | grep -q '^SELF_HEAL=env-up' && [ -f "$TMP/env.up" ] && echo "$OUT" | grep -q '^STAGE=ready' \
    && ok "D24 environment not up → env_up_command, then the worker starts" || { bad "D24"; echo "$OUT"; }
echo "$OUT" | grep -q '^WORKER_MODEL=fake-model' && ok "D25 launch reports the model the worker really used" || { bad "D25"; echo "$OUT"; }
$SH abandon $K --yes >/dev/null
rm -f "${TMP:?}/env.up"; cfg_set env_up_command "'exit 3'"
K=9-35-noenv
$SH prepare $K >/dev/null
OUT="$($SH launch $K)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -qx 'HOLD_KIND=env' && [ "$(stage_of $K)" = "held" ] && [ ! -f "$LANES/$K.proc.json" ] \
    && $SH tick | jget 'd["attention"]' | grep -q "retry $K" \
    && ok "D26 environment can't be brought up → lane held before any worker starts" || { bad "D26 rc=$RC"; echo "$OUT"; }
cfg_set env_up_command "'touch $TMP/env.up'"
OUT="$($SH retry $K)"
echo "$OUT" | grep -q '^STATUS=ok' && [ "$(stage_of $K)" = "queued" ] && ok "D27 retry after fixing the environment" || { bad "D27"; echo "$OUT"; }
$SH abandon $K --yes >/dev/null
cfg_set env_check_command "''"; cfg_set env_up_command "''"

cp "$ART/sprint-status.yaml" "$TMP/sprint-status.bak"
cat > "$ART/sprint-status.yaml" <<'EOF'
development_status:
  epic-8: in-progress
  8-1-a: backlog
  8-2-b: backlog
  8-3-c: backlog
  epic-8-retrospective: optional
story_dependencies:
  8-3-c: [8-1-a]
EOF
$SH prepare 8-1-a >/dev/null; fake_exit 8-1-a blocked
reasons() { $SH plan --json | jget "[s for s in d['stories'] if s['key']=='$1'][0]['reasons']"; }
reasons 8-2-b | grep -q '按串行等待 8-1-a' && ok "D28 blocked_policy=wait: a blocked lane holds the serial order" || bad "D28 $(reasons 8-2-b)"
cfg_set blocked_policy continue
TICK="$($SH tick)"
[ "$(reasons 8-2-b)" = "[]" ] && reasons 8-3-c | grep -q '等待依赖 8-1-a' && echo "$TICK" | jget 'd["stuck_released"]' | grep -q 8-1-a \
    && echo "$TICK" | jget 'd["launch"]' | grep -q 8-2-b \
    && ok "D29 blocked_policy=continue: serial order released, explicit deps still wait" || { bad "D29"; $SH plan; }
cfg_set blocked_policy wait
$SH abandon 8-1-a --yes >/dev/null
cp "$TMP/sprint-status.bak" "$ART/sprint-status.yaml"

echo "== D17b: review follow-ups"
K=9-36-batch; WT="$TMP/wt/$K"; SPEC="$WT/$ART/spec-$K.md"
$SH prepare $K >/dev/null
lane_edit $K 'd["phase"] = "launched"; d["attempts"] = 1'
git -C "$WT" tag "harness/$K/start"
blocked_spec "$WT" $K
cat > "$TMP/dec2.json" <<'J'
[{"question": "排序？", "chosen": "按时间"}, {"question": "分页？", "chosen": "每页 20 条"}]
J
OUT="$(cd "$WT" && $SH reopen $K --why "intent gap" --decisions-file "$TMP/dec2.json")"
IDS="$(echo "$OUT" | sed -n 's/^DECISION_IDS=//p')"; X="${IDS%,*}"; Y="${IDS#*,}"
fake_exit $K blocked
$SH override "$X" --answer "按名称" --yes >/dev/null
fake_exit $K blocked
OUT="$($SH override "$Y" --answer "每页 50 条" --yes)"; RC=$?
[ $RC -eq 0 ] && grep -q "A: 按名称（${X}，用户改判）" "$SPEC" && grep -q "A: 每页 50 条（${Y}，用户改判）" "$SPEC" \
    && ok "D32 a second override in the same batch keeps the first one's answer" || { bad "D32 rc=$RC"; echo "$OUT"; cat "$SPEC"; }
$SH abandon $K --yes >/dev/null

K=9-37-nsov; WT="$TMP/wt/$K"
$SH prepare $K >/dev/null
lane_edit $K 'd["phase"] = "launched"; d["attempts"] = 1'
git -C "$WT" tag "harness/$K/start"
printf -- '---\nstatus: blocked\n---\n\nStatus: blocked\nBlocking condition: unclear intent\n' > "$WT/$ART/bmad-build-auto-result-y.md"
cat > "$TMP/dec3.json" <<'J'
[{"question": "用哪个数据库？", "chosen": "PostgreSQL"}]
J
OUT="$(cd "$WT" && $SH reopen $K --why "unclear intent" --decisions-file "$TMP/dec3.json")"
DID="$(echo "$OUT" | sed -n 's/^DECISION_IDS=//p')"; BASE="$(git -C "$WT" rev-parse HEAD)"
echo built > "$WT/src/$K.txt"; git -C "$WT" add -A; git -C "$WT" commit -qm "feat($K): built on the old answer"; git -C "$WT" tag "harness/$K/built"
fake_exit $K blocked
OUT="$($SH override "$DID" --answer "MySQL" --yes)"; RC=$?
[ $RC -eq 0 ] && [ "$(git -C "$WT" rev-parse HEAD)" = "$BASE" ] && ! git rev-parse -q --verify "refs/tags/harness/$K/built" >/dev/null \
    && grep -q 'MySQL' "$LANES/$K.notes.json" && ! grep -q 'PostgreSQL' "$LANES/$K.notes.json" \
    && [ "$($SH decisions --all --json | jget "[r['status'] for r in d if r['id']=='$DID'][0]")" = "overridden" ] \
    && [ "$(stage_of $K)" = "queued" ] \
    && ok "D33 override of a no-spec decision: reset, built dropped, notes carry the new answer" || { bad "D33 rc=$RC"; echo "$OUT"; }
$SH abandon $K --yes >/dev/null

K=9-38-done; WT="$TMP/wt/$K"; SPEC="$WT/$ART/spec-$K.md"
$SH prepare $K >/dev/null
git -C "$WT" tag "harness/$K/start"
blocked_spec "$WT" $K; sedi "s/^status: 'blocked'/status: 'done'\\
followup_review_recommended: true/" "$SPEC"
printf '{"key":"%s","reason":"quota_exhausted"}\n' "$K" > "$WT/$ART/$K.codex-skipped.json"
echo v1 > "$WT/src/$K.txt"; git -C "$WT" add -A; git -C "$WT" commit -qm "feat($K)"
git -C "$WT" tag "harness/$K/built"; git -C "$WT" tag "harness/$K/followup-start"
echo v2 > "$WT/src/$K.txt"; git -C "$WT" commit -qam "review($K): follow-up pass"
FS="$(git rev-parse "harness/$K/followup-start^{commit}")"
fake_exit $K failed
OUT="$($SH resume $K --note "看过了，没问题")"; RC=$?
[ $RC -eq 0 ] && ! echo "$OUT" | grep -q '^MOVED_TAG=' && [ "$(git rev-parse "harness/$K/followup-start^{commit}")" = "$FS" ] \
    && [ "$(hs_code "$WT" $K)" = "followup-verify" ] \
    && ok "D34 resume after B3 already ran (spec done) leaves followup-start alone" || { bad "D34 rc=$RC $(hs_code "$WT" $K)"; echo "$OUT"; }
$SH abandon $K --yes >/dev/null

python3 - "$SCRIPTS" <<'PY' && ok "D35 status rewrite keeps a single key on CRLF specs" || bad "D35"
import sys
sys.path.insert(0, sys.argv[1])
import superh
t = "---\r\ntitle: x\r\nstatus: 'blocked' # note\r\n---\r\nbody\r\n"
out = superh._with_status(t, "draft")
assert out.count("status:") == 1 and "status: 'draft' # note\r\n" in out, repr(out)
PY

K=9-39-busy
$SH prepare $K >/dev/null
sleep 300 & SP=$!
lane_edit $K "d['op'] = {'name': 'launch', 'pid': $SP, 'pid_start': '$(pstart $SP)', 'started_at': 'now'}"
OUT="$($SH launch $K)"; RC=$?
[ $RC -eq 4 ] && echo "$OUT" | grep -qx 'STATUS=busy' && [ "$(stage_of $K)" = "preparing" ] \
    && ! $SH tick | jget 'd["launch"] + d["queued"]' | grep -q $K \
    && ok "D36 a launch still checking the environment is not handed out or started twice" || { bad "D36 rc=$RC"; echo "$OUT"; }
kill $SP; wait $SP 2>/dev/null
$SH abandon $K --yes >/dev/null

OUT="$($SH start-run)"
echo "$OUT" | grep -q '^WARN=parallel.yaml 的 worker_model 留空' && echo "$OUT" | grep -qx 'DECISION_MODE=proceed' \
    && ok "D30 start-run warns about an empty worker_model" || { bad "D30"; echo "$OUT"; }
cfg_set env_down_command "'touch $TMP/env.down'"
OUT="$($SH end-run --finished)"
echo "$OUT" | grep -qx 'ENV_DOWN=ok' && [ -f "$TMP/env.down" ] && ok "D31 end-run --finished runs env_down_command" || { bad "D31"; echo "$OUT"; }
cfg_set env_down_command "''"
$SH start-run >/dev/null

OUT="$($SH end-run)"
echo "$OUT" | grep -q '^STATUS=ok' && [ ! -f "$(git rev-parse --git-common-dir)/super-harness/dispatcher.lock" ] \
    && ok "E1 end-run releases the lock" || { bad "E1"; echo "$OUT"; }

echo "== D18: 0.5.0 — suffix audit, spec decisions, resources, hooks, handling rows (issues #18-#26)"
# --- #21: a worker dispatch without the harness suffix → PROMPT_SUFFIX_MISSING + inbox
K=9-50-nosuffix
printf '## Build intent\n\nfollow-up review of spec X via bmad-build-auto\n\n---\n\nBUILD_SUFFIX_PLACEHOLDER\n' > ".fake-agent-$K"
$SH prepare $K >/dev/null
OUT="$($SH launch $K)"
echo "$OUT" | grep -q '^PROMPT_SUFFIX_MISSING=B3 Follow-up review X（prompt .* 字，结尾：.*BUILD_SUFFIX_PLACEHOLDER）' \
    && echo "$OUT" | grep -q '^DECISION_IDS=D' \
    && $SH decisions --json | jget "[r['kind'] for r in d if r['key']=='$K']" | grep -qx "\['audit'\]" \
    && [ "$(stage_of $K)" = "ready" ] \
    && ok "S1 dispatch without the suffix: reported, sent to the inbox, the lane still goes on (issue #21)" || { bad "S1"; echo "$OUT"; }
AID="$($SH decisions --json | jget "[r['id'] for r in d if r['key']=='$K'][0]")"
OUT="$($SH override $AID --answer "补跑 B3")"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx 'NEXT=manual' && ok "S2 overriding an audit entry is record-only (NEXT=manual)" || { bad "S2 rc=$RC"; echo "$OUT"; }
$SH abandon $K --yes >/dev/null
K=9-51-suffix
REF="$(cd "$TMP/wt/1-1-alpha" 2>/dev/null || cd "$PROJ"; python3 "$SCRIPTS/harness-prompt-suffix.py" build --file 2>/dev/null)"
printf '## Build intent\n\nrun bmad-build-auto on spec X\n\n---\n\n%s\n' "$REF" > ".fake-agent-$K"
F="$(echo "$REF" | sed -n 's/.*在 `\(.*\)`。.*/\1/p')"
echo "$REF" | tail -1 | grep -Eq '^\[harness-suffix build [0-9a-f]{8}\]$' && [ -f "$F" ] && grep -q '代答政策' "$F" \
    && [ "$(dirname "$F")" = "$(git rev-parse --path-format=absolute --git-common-dir)/super-harness/suffix" ] \
    && ok "S3 harness-prompt-suffix --file: suffix in the common git dir, two-line reference with marker" || { bad "S3"; echo "$REF"; }
$SH prepare $K >/dev/null
OUT="$($SH launch $K)"
! echo "$OUT" | grep -q '^PROMPT_SUFFIX_MISSING=' && ok "S4 a dispatch carrying the reference passes the audit" || { bad "S4"; echo "$OUT"; }
$SH abandon $K --yes >/dev/null
rm -f .fake-agent-9-5*

# --- #18: worker_model set, the worker runs on another model
cfg_set worker_model opus
K=9-52-model
$SH prepare $K >/dev/null
OUT="$($SH launch $K)"
echo "$OUT" | grep -q '^WARN=worker 实际用的模型 fake-model 和 parallel.yaml 的 worker_model opus 对不上' \
    && ok "S5 configured worker_model vs the init event's model: WARN on mismatch (issue #18)" || { bad "S5"; echo "$OUT"; }
cfg_set worker_model "''"
$SH abandon $K --yes >/dev/null
python3 - "$SCRIPTS" <<'PY2' && ok "S6 model check: alias match, full id match, mismatch" || bad "S6"
import sys
sys.path.insert(0, sys.argv[1])
import superh
m = superh._model_mismatch
assert not m("opus", "claude-opus-5-5") and not m("opus[1m]", "claude-opus-5-5")
assert m("opus", "claude-haiku-5-5") and not m("claude-sonnet-5-5", "claude-sonnet-5-5") and not m("", "x")
PY2

# --- #24: spec items listed for the user to confirm → inbox, idempotent
K=9-53-confirm
cat > ".fake-spec-extra-$K" <<'SPEC'

**残余风险和待用户确认的事**

1. fixture 的 id 没和控制面的实际输出交叉核对
2. 组合挂载时标记落在 route 上

### 待用户确认

- [C-1] 停用 service 怎么标 — 采用：标 disabled — 备选：标 removed / 不标（理由：和控制面一致（见 PRD §3））
- [C-2] 两个残余差异 — 采用：记录不修（并入 C-1）
- [C-3] 超长的一条：LONGQ_0123456789_0123456789_0123456789_0123456789_0123456789_0123456789_0123456789_END — 采用：照做 — 备选：LONGALT_0123456789_0123456789_0123456789_0123456789_0123456789_0123456789_END / 不做（理由：LONGWHY）
SPEC
$SH prepare $K >/dev/null
OUT="$($SH launch $K)"
IDS="$(echo "$OUT" | sed -n 's/^SPEC_DECISIONS_IMPORTED=//p')"
J="$($SH decisions --json)"
[ "$(echo "$IDS" | tr ',' '\n' | grep -c .)" = "5" ] && echo "$OUT" | grep -qx 'SPEC_DECISIONS=5' \
    && echo "$J" | jget "[r['chosen'] for r in d if r['key']=='$K' and r.get('spec_ref')=='C-1'][0]" | grep -qx '标 disabled' \
    && echo "$J" | jget "[r['why'] for r in d if r['key']=='$K' and r.get('spec_ref')=='C-1'][0]" | grep -qx '和控制面一致（见 PRD §3）' \
    && echo "$J" | jget "[r['why'] for r in d if r['key']=='$K' and r.get('spec_ref')=='C-2'][0]" | grep -qx '' \
    && C1="$(echo "$J" | jget "[r['id'] for r in d if r['key']=='$K' and r.get('spec_ref')=='C-1'][0]")" \
    && echo "$J" | jget "[r.get('merged_into') for r in d if r['key']=='$K' and r.get('spec_ref')=='C-2'][0]" | grep -qx "$C1" \
    && ok "S7 launch imports the spec's 待确认 items (both formats), C-2 merged into C-1's id (issue #24)" || { bad "S7"; echo "$OUT"; echo "$J"; }
OUT="$(cd "$TMP/wt/$K" && $SH spec-decisions $K)"
echo "$OUT" | grep -qx 'IMPORTED=' && echo "$OUT" | grep -qx 'SPEC_ITEMS=5' && echo "$OUT" | grep -qx 'INBOX_ITEMS=5' \
    && ok "S8 spec-decisions is idempotent and the counts match" || { bad "S8"; echo "$OUT"; }
# issue #27: 备选 → options; board shows them, --full shows everything uncut
J="$($SH decisions --json)"
[ "$(echo "$J" | jget "' | '.join([r['options'] for r in d if r['key']=='$K' and r.get('spec_ref')=='C-1'][0])")" = "标 removed | 不标" ] \
    && [ "$(echo "$J" | jget "len([r['options'] for r in d if r['key']=='$K' and r.get('spec_ref')=='C-2'][0])")" = "0" ] \
    && ok "S8a a row's 备选 is imported as the record's options (issue #27)" || { bad "S8a"; echo "$J"; }
OUT="$($SH board)"
echo "$OUT" | grep -qx '      备选：标 removed / 不标' && echo "$OUT" | grep -q '      备选：LONGALT_.*…$' \
    && ! echo "$OUT" | grep -q 'LONGQ_.*_END' && ! echo "$OUT" | grep -q 'LONGWHY' \
    && ok "S8b board prints a 备选 line for rows that have options, cut at 80 chars" || { bad "S8b"; echo "$OUT"; }
OUT="$($SH board --full)"
echo "$OUT" | grep -q 'LONGQ_.*_END$' && echo "$OUT" | grep -qx '      备选：LONGALT_0123456789_0123456789_0123456789_0123456789_0123456789_0123456789_END / 不做' \
    && echo "$OUT" | grep -qx '      理由：LONGWHY' && echo "$OUT" | grep -qx '      理由：和控制面一致（见 PRD §3）' \
    && ok "S8c board --full prints question, chosen, 备选 and 理由 uncut" || { bad "S8c"; echo "$OUT"; }
OUT="$($SH decisions)"
echo "$OUT" | grep -qx '    备选：标 removed / 不标' && ! echo "$OUT" | grep -q '    选项：标 removed' \
    && ok "S8d decisions labels a spec row's options 备选" || { bad "S8d"; echo "$OUT"; }
SPECF="$(ls "$TMP/wt/$K/$ART"/spec-$K.md)"
sedi 's/^- \[C-2\] 两个残余差异 — 采用：记录不修（并入 C-1）$/- [C-2] 两个残余差异 — 采用：记录不修 — 备选：现在修（并入 C-1）/' "$SPECF"
OUT="$(cd "$TMP/wt/$K" && $SH spec-decisions $K)"
J="$($SH decisions --json)"
echo "$OUT" | grep -qx 'IMPORTED=' && echo "$OUT" | grep -qx 'INBOX_ITEMS=5' \
    && [ "$(echo "$J" | jget "' | '.join([r['options'] for r in d if r['key']=='$K' and r.get('spec_ref')=='C-2'][0])")" = "现在修" ] \
    && ok "S8e re-import fills in 备选 on a row imported without them, adds no row" || { bad "S8e"; echo "$OUT"; echo "$J"; }
git -C "$TMP/wt/$K" checkout -q -- "$SPECF" 2>/dev/null || true
OUT="$($SH override "$C1" --answer "标 removed")"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx 'NEXT=manual' && echo "$OUT" | grep -q "^SPEC=.*spec-$K.md" \
    && ok "S9 overriding a spec item: no reset point, NEXT=manual with the spec path" || { bad "S9 rc=$RC"; echo "$OUT"; }
$SH abandon $K --yes >/dev/null
rm -f ".fake-spec-extra-$K"
python3 - "$SCRIPTS" <<'PY2' && ok "S10 Clarifications blocks (already in the inbox) are not re-imported" || bad "S10"
import sys, tempfile, os
sys.path.insert(0, sys.argv[1])
import harness_spec
p = os.path.join(tempfile.mkdtemp(), "s.md")
open(p, "w", encoding="utf-8").write("<intent-contract>\n### Clarifications（2026-11-07，按推荐项代答，待确认）\n\n- Q: a\n  A: b（D1）\n</intent-contract>\n")
assert harness_spec.spec_confirm_items(p) == []
PY2

# --- #19: codex handling rows in another format
K=9-54-rows; WT="$TMP/wt/$K"
$SH prepare $K >/dev/null
git -C "$WT" tag "harness/$K/start"
printf -- '---\nstatus: done\n---\n\n## Auto Run Result\n\nStatus: done\n' > "$WT/$ART/spec-$K.md"
echo v1 > "$WT/src/$K.txt"; git -C "$WT" add -A; git -C "$WT" commit -qm "feat($K): implement"
printf -- '---\nstory: %s\nfindings: 2\n---\n- [high] a\n- [medium] b\n' "$K" > "$WT/$ART/$K.codex-review.md"
git -C "$WT" add -A; git -C "$WT" commit -qm "story($K): codex adversarial review report"
echo v2 > "$WT/src/$K.txt"
printf '\n### Codex Review Handling (Stage 3)\n\n- [F-1 high] a — fixed: src\n- **F-2 medium** b — `fixed`\n' >> "$WT/$ART/spec-$K.md"
OUT="$(cd "$WT" && python3 .claude/harness/scripts/harness-commit.py 4 $K)"; RC=$?
ST="$(cd "$WT" && python3 .claude/harness/scripts/harness-state.py $K --json)"
[ $RC -eq 1 ] && echo "$OUT" | grep -q 'HANDLING_ROW_MALFORMED=.*\*\*F-2 medium\*\*' && echo "$OUT" | grep -qx 'HANDLING_ROWS=1/2 (well-formed rows / codex findings)' \
    && [ "$(echo "$ST" | jget 'd["codex_handling_rows"]')" = "1" ] && [ "$(echo "$ST" | jget 'd["codex_handling_malformed"]')" = "1" ] \
    && ok "S11 stage 4 stops on a malformed handling row; harness-state counts it apart (issue #19)" || { bad "S11 rc=$RC"; echo "$OUT"; }
sedi 's/^- \*\*F-2 medium\*\* b — `fixed`$/- [F-2 medium] b — fixed: src/' "$WT/$ART/spec-$K.md"
OUT="$(cd "$WT" && python3 .claude/harness/scripts/harness-commit.py 4 $K)"; RC=$?
[ $RC -eq 0 ] && ok "S12 rewritten rows pass" || { bad "S12 rc=$RC"; echo "$OUT"; }
git -C "$WT" reset -q --hard HEAD
# a code commit before baseline_revision is outside the reviewed diff
echo pre > "$WT/src/$K.pre"; git -C "$WT" add -A; git -C "$WT" commit -qm "feat($K): sneaked in"
BL="$(git -C "$WT" rev-parse HEAD)"
printf -- '---\nstatus: done\nbaseline_revision: %s\n---\n\n## Auto Run Result\n\nStatus: done\n' "$BL" > "$WT/$ART/spec-$K.md"
echo v3 > "$WT/src/$K.txt"; git -C "$WT" commit -qam "feat($K): reviewed part"
OUT="$(cd "$WT" && python3 .claude/harness/scripts/harness-commit.py build-verify $K)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx 'COMMITS=4' && echo "$OUT" | grep -q "^PRE_BASELINE_COMMIT=.* feat($K): sneaked in" \
    && ! echo "$OUT" | grep -q "^PRE_BASELINE_COMMIT=.*reviewed part" && echo "$OUT" | grep -q '^WARN=有 2 个改了项目代码的提交早于' \
    && ok "S13 build-verify lists the range's commits and warns on code commits before baseline_revision" || { bad "S13 rc=$RC"; echo "$OUT"; }
$SH abandon $K --yes >/dev/null

# --- #22: resources — never two lanes on one resource; acquire before launch, release when nobody needs it
python3 - "$ART/sprint-status.yaml" <<'PY2'
import sys, re
p = sys.argv[1]
t = open(p, encoding="utf-8").read()
t = t.replace("development_status:\n", "development_status:\n  9-60-res-a: backlog\n  9-61-res-b: backlog\n  9-62-res-c: backlog\n", 1)
t += "\nstory_dependencies:\n  9-60-res-a: []\n  9-61-res-b: []\n  9-62-res-c: []\n"
open(p, "w", encoding="utf-8").write(t)
PY2
git add -A >/dev/null; git commit -qm "fixture: resource stories"
cfg_set epic_barrier false
cfg_set max_slots 3
cat >> .claude/harness/parallel.yaml <<EOF2
resources:
  9-60-*: [itenv]
  '9-61-*': [itenv, cores]
resource_acquire:
  itenv: 'echo up >> $TMP/itenv.log'
resource_release:
  itenv: 'echo down >> $TMP/itenv.log'
EOF2
L="$($SH tick | jget 'd["launch"]')"
echo "$L" | grep -q '9-60-res-a' && ! echo "$L" | grep -q '9-61-res-b' && echo "$L" | grep -q '9-62-res-c' \
    && ok "S14 two ready stories on one resource: only the first is handed out (issue #22)" || bad "S14 launch=$L"
$SH prepare 9-60-res-a >/dev/null
$SH plan --json | jget '[s for s in d["stories"] if s["key"]=="9-61-res-b"][0]["reasons"]' | grep -q '等待资源 itenv（9-60-res-a 正在用）' \
    && ok "S15 plan says which lane holds the resource" || { bad "S15"; $SH plan; }
OUT="$($SH launch 9-60-res-a)"
echo "$OUT" | grep -qx 'RESOURCE_ACQUIRED=itenv' && [ "$(cat "$TMP/itenv.log")" = "up" ] \
    && ok "S16 resource_acquire runs before the first worker that needs it" || { bad "S16"; echo "$OUT"; }
lane_edit 9-60-res-a 'd["phase"] = "merged"'
$SH tick | jget 'd["launch"]' | grep -q '9-61-res-b' && ok "S17 a merged lane frees its resources" || bad "S17"
lane_edit 9-60-res-a 'd["phase"] = "abandoned"'
# the story-done path (mark done / abandon) releases only what no unfinished story needs
OUT="$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import superh; superh._release_resources(superh.Ctx())' "$SCRIPTS")"
[ -z "$OUT" ] && [ "$(cat "$TMP/itenv.log")" = "up" ] && ok "S18 not released while an unfinished story (9-61) still needs it" || bad "S18 $OUT"
OUT="$($SH end-run --finished)"
echo "$OUT" | grep -qx 'RESOURCE_RELEASED=itenv' && [ "$(tail -1 "$TMP/itenv.log")" = "down" ] \
    && ok "S19 end-run --finished releases what is still acquired" || { bad "S19"; echo "$OUT"; }

# --- #26: lane cleanup hook and post-epic
cfg_set lane_cleanup_command "'echo \"\$SUPERH_KEY \$SUPERH_WORKTREE\" >> $TMP/cleanup.log'"
K=9-63-hook
$SH prepare $K >/dev/null
OUT="$($SH abandon $K --yes)"
echo "$OUT" | grep -qx 'HOOK=lane_cleanup_command ok' && grep -qx "$K $TMP/wt/$K" "$TMP/cleanup.log" \
    && ok "S20 lane_cleanup_command runs before the worktree is removed, with key and path (issue #26)" || { bad "S20"; echo "$OUT"; }
cfg_set post_epic_command "'echo \"\$SUPERH_EPIC\" >> $TMP/post.log'"
K=9-64-busy
$SH prepare $K >/dev/null
sleep 300 & SP=$!
python3 - "$LANES/$K.proc.json" "$SP" "$(pstart $SP)" <<'PY2'
import json, sys
json.dump({"key": "9-64-busy", "attempt": 1, "pid": int(sys.argv[2]), "pid_start": sys.argv[3], "exit_code": None}, open(sys.argv[1], "w"))
PY2
lane_edit $K 'd["phase"] = "launched"; d["attempts"] = 1'
OUT="$($SH post-epic 7)"
T="$($SH tick)"
echo "$OUT" | grep -qx 'STATUS=deferred' && [ ! -f "$TMP/post.log" ] && [ "$(echo "$T" | jget 'd["launch"]')" = "[]" ] \
    && [ "$(echo "$T" | jget 'd["post_epic"]')" = "['7']" ] && [ "$(echo "$T" | jget 'd["next_action"]')" = "wait" ] \
    && ok "S21 post-epic waits for running lanes; no new workers meanwhile" || { bad "S21"; echo "$OUT"; echo "$T" | head -5; }
kill $SP; wait $SP 2>/dev/null
lane_edit $K 'd["phase"] = "abandoned"'
[ "$($SH tick | jget 'd["next_action"]')" = "post-epic" ] && OUT="$($SH post-epic 7)" \
    && echo "$OUT" | grep -qx 'POST_EPIC=ok' && [ "$(cat "$TMP/post.log")" = "7" ] \
    && [ "$($SH tick | jget 'd["post_epic"]')" = "[]" ] && echo "$($SH post-epic 7)" | grep -qx 'STATUS=skip' \
    && ok "S22 then tick says post-epic, it runs once, launches resume" || { bad "S22"; echo "$OUT"; }
cfg_set lane_cleanup_command "''"; cfg_set post_epic_command "''"

echo "== K31: disk space (issue #31)"
python3 - "$ART/sprint-status.yaml" <<'PY2'
import sys
p = sys.argv[1]
t = open(p, encoding="utf-8").read()
t = t.replace("development_status:\n", "development_status:\n  9-80-dk-a: backlog\n  9-81-dk-b: backlog\n  9-82-dk-c: backlog\n  9-83-dk-d: backlog\n", 1)
t = t.replace("story_dependencies:\n", "story_dependencies:\n  9-80-dk-a: []\n  9-81-dk-b: []\n  9-82-dk-c: []\n  9-83-dk-d: []\n", 1)
open(p, "w", encoding="utf-8").write(t)
PY2
git add -A >/dev/null; git commit -qm "fixture: disk stories"
cfg_set max_slots 4
# auto (default): 10G, capped at 10% of the partition (a small tmpfs must not read as low forever)
EXP="$(python3 -c 'import os,sys; st=os.statvfs(sys.argv[1]); print(round(min(10.0, st.f_blocks*st.f_frsize/1024**3*0.1), 1))' "$TMP/wt")"
GOT="$($SH disk --json | jget 'd["paths"][0]["min_free_gb"]')"
[ "$($SH disk --json | jget 'd["min_free_gb"]')" = "auto" ] && [ "$GOT" = "$EXP" ] \
    && ok "K0 disk_min_free_gb auto = min(10G, 10% of the partition) ($GOT)" || bad "K0 got=$GOT want=$EXP"
cfg_set disk_min_free_gb 10
LOW() { SUPERH_TEST_DISK_FREE_GB=3 "$@"; }
T="$($SH tick)"
echo "$T" | jget 'd["launch"]' | grep -q 9-80-dk-a && [ "$(echo "$T" | jget 'd["disk"]["ok"]')" = "True" ] \
    && ok "K1 enough space: stories are handed out" || { bad "K1"; echo "$T" | head -20; }
T="$(LOW $SH tick)"
[ "$(echo "$T" | jget 'd["launch"]')" = "[]" ] && [ "$(echo "$T" | jget 'd["next_action"]')" = "disk-low" ] \
    && [ "$(echo "$T" | jget 'd["disk"]["ok"]')" = "False" ] \
    && ok "K2 below disk_min_free_gb: nothing launched, next_action=disk-low" || { bad "K2"; echo "$T" | head -30; }
LOW $SH board | grep -q '磁盘余量不足' && ok "K3 board says why" || bad "K3"
OUT="$(LOW $SH prepare 9-80-dk-a)"; RC=$?
[ $RC -eq 5 ] && echo "$OUT" | grep -qx 'STATUS=disk-low' && [ ! -f "$LANES/9-80-dk-a.json" ] \
    && ok "K4 prepare refuses on low disk (exit 5), no lane created" || { bad "K4 rc=$RC"; echo "$OUT"; }
cfg_set disk_cleanup_command "'echo cleaned >> $TMP/diskclean.log'"
[ "$(LOW $SH tick | jget 'd["next_action"]')" = "disk-cleanup" ] && ok "K5 cleanup configured, nothing running → disk-cleanup" || bad "K5"
OUT="$(LOW $SH disk-cleanup)"
echo "$OUT" | grep -qx 'DISK_CLEANUP=ok' && echo "$OUT" | grep -qx 'DISK=low' && [ "$(cat "$TMP/diskclean.log")" = "cleaned" ] \
    && ok "K6 disk-cleanup runs the command once" || { bad "K6"; echo "$OUT"; }
OUT="$(LOW $SH disk-cleanup)"
echo "$OUT" | grep -qx 'STATUS=skip' && [ "$(wc -l < "$TMP/diskclean.log")" -eq 1 ] \
    && [ "$(LOW $SH tick | jget 'd["next_action"]')" = "disk-low" ] \
    && ok "K7 still low after cleanup: not run again, next_action=disk-low" || { bad "K7"; echo "$OUT"; }
$SH tick >/dev/null   # space is back: the episode ends
[ "$(LOW $SH tick | jget 'd["next_action"]')" = "disk-cleanup" ] && ok "K8 a new low-space episode may clean again" || bad "K8"
# a working lane blocks the cleanup and holds back new lanes
$SH prepare 9-80-dk-a >/dev/null
sleep 300 & SP=$!
python3 - "$LANES/9-80-dk-a.proc.json" "$SP" "$(pstart $SP)" <<'PY2'
import json, sys
json.dump({"key": "9-80-dk-a", "attempt": 1, "pid": int(sys.argv[2]), "pid_start": sys.argv[3], "exit_code": None}, open(sys.argv[1], "w"))
PY2
lane_edit 9-80-dk-a 'd["phase"] = "launched"; d["attempts"] = 1'
T="$(LOW $SH tick)"; OUT="$(LOW $SH disk-cleanup)"
[ "$(echo "$T" | jget 'd["next_action"]')" = "wait" ] && echo "$OUT" | grep -qx 'STATUS=deferred' \
    && [ "$(wc -l < "$TMP/diskclean.log")" -eq 1 ] \
    && ok "K9 a working lane: wait, cleanup deferred" || { bad "K9"; echo "$OUT"; echo "$T" | head -5; }
kill $SP; wait $SP 2>/dev/null
$SH abandon 9-80-dk-a --yes >/dev/null
cfg_set disk_cleanup_command "''"
# a worker that dies on ENOSPC without reporting → disk_full, retried when space is back
echo diskfull > .fake-mode-9-81-dk-b
$SH prepare 9-81-dk-b >/dev/null; OUT="$($SH launch 9-81-dk-b)"
echo "$OUT" | grep -qx 'STAGE=disk_full' && ok "K10 ENOSPC in the worker's output → stage disk_full, not failed" || { bad "K10"; echo "$OUT"; }
T="$($SH tick)"
[ "$(echo "$T" | jget 'd["disk_retry"]')" = "['9-81-dk-b']" ] && [ "$(echo "$T" | jget 'd["next_action"]')" = "disk-retry" ] \
    && ok "K11 space is back: tick offers the lane for retry" || { bad "K11"; echo "$T" | head -40; }
[ "$(LOW $SH tick | jget 'd["disk_retry"]')" = "[]" ] && ok "K12 not while space is still low" || bad "K12"
OUT="$($SH retry --disk-full)"
echo "$OUT" | grep -qx 'LANE=9-81-dk-b' && [ "$(lane_get 9-81-dk-b 'd["phase"]')" = "prepared" ] \
    && [ "$(lane_get 9-81-dk-b 'd["disk_retries"]')" = "1" ] \
    && ok "K13 retry --disk-full requeues it and counts the retry" || { bad "K13"; echo "$OUT"; }
lane_edit 9-81-dk-b 'd["phase"] = "launched"; d["disk_retries"] = 2'
[ "$($SH tick | jget 'd["disk_retry"]')" = "[]" ] && [ "$(stage_of 9-81-dk-b)" = "disk_full" ] \
    && ok "K14 after MAX_DISK_RETRIES it is left to a person" || bad "K14"
$SH abandon 9-81-dk-b --yes >/dev/null; rm -f .fake-mode-9-81-dk-b
# the worker's own words: report --status disk_full, or ENOSPC in a blocked report
echo blocked > .fake-mode-9-82-dk-c
$SH prepare 9-82-dk-c >/dev/null
# a spec in the lane before launch: launch backs it up
SPEC_C="$TMP/wt/9-82-dk-c/$ART/spec-9-82-dk-c.md"
python3 -c 'import sys; open(sys.argv[1], "w").write("---\nstatus: in-progress\n---\n# spec\n" + "line of spec text\n" * 200)' "$SPEC_C"
SIZE_C="$(wc -c < "$SPEC_C")"
$SH launch 9-82-dk-c >/dev/null
[ "$(stage_of 9-82-dk-c)" = "blocked" ] && [ -f "$LANES/9-82-dk-c.spec-backup.md" ] \
    && ok "K15 plain blocked report stays blocked; launch backed the spec up" || bad "K15 $(stage_of 9-82-dk-c)"
result_edit 9-82-dk-c 'd["summary"] = "cargo test: No space left on device (os error 28)"'
[ "$(stage_of 9-82-dk-c)" = "disk_full" ] && ok "K16 blocked with ENOSPC in the summary → disk_full" || bad "K16"
result_edit 9-82-dk-c 'd["summary"] = "intent gap"; d["status"] = "disk_full"'
[ "$(stage_of 9-82-dk-c)" = "disk_full" ] && ok "K17 report --status disk_full" || bad "K17"
: > "$SPEC_C"
OUT="$($SH retry 9-82-dk-c)"
echo "$OUT" | grep -q '^SPEC_RESTORED=' && [ "$(wc -c < "$SPEC_C")" = "$SIZE_C" ] \
    && ls "$LANES"/9-82-dk-c.spec-short-*.md >/dev/null 2>&1 \
    && $SH board | grep -q 'spec 从备份恢复过' \
    && ok "K18 retry puts a 0-byte spec back from the backup, keeps the short one, board says so" || { bad "K18"; echo "$OUT"; }
$SH abandon 9-82-dk-c --yes >/dev/null; rm -f .fake-mode-9-82-dk-c
# integrate: deferred on low disk; ENOSPC in verify_command is not a code failure
ready_lane 9-80-dk-a && ready_lane 9-83-dk-d || bad "K19 setup"
OUT="$(LOW $SH integrate 9-80-dk-a)"; RC=$?
[ $RC -eq 5 ] && echo "$OUT" | grep -qx 'STATUS=disk-low' && [ "$(stage_of 9-80-dk-a)" = "ready" ] \
    && ok "K19 integrate waits on low disk, lane untouched" || { bad "K19 rc=$RC"; echo "$OUT"; }
T="$(LOW $SH tick)"
[ "$(echo "$T" | jget 'd["integrate"]')" = "[]" ] && echo "$T" | jget 'd["disk"]["deferred_integrate"]' | grep -q 9-80-dk-a \
    && ok "K20 tick defers integrate while low" || { bad "K20"; echo "$T" | head -30; }
$SH integrate 9-80-dk-a >/dev/null || bad "K21 setup integrate a"
cfg_set verify_command "'echo \"error: failed to write: No space left on device (os error 28)\" >&2; exit 101'"
OUT="$($SH integrate 9-83-dk-d)"; RC=$?
[ $RC -eq 5 ] && echo "$OUT" | grep -qx 'STATUS=disk-full' && [ "$(lane_get 9-83-dk-d 'd["phase"]')" = "integrating" ] \
    && [ "$(lane_get 9-83-dk-d 'd.get("hold_kind")')" = "None" ] \
    && echo "$($SH tick)" | jget 'd["integrate"]' | grep -q 9-83-dk-d \
    && ok "K21 ENOSPC in verify_command: not held as verify, back to integrate" || { bad "K21 rc=$RC"; echo "$OUT"; }
$SH integrate 9-83-dk-d >/dev/null; OUT="$($SH integrate 9-83-dk-d)"
echo "$OUT" | grep -qx 'HOLD_KIND=disk' && [ "$(stage_of 9-83-dk-d)" = "held" ] \
    && ok "K22 after MAX_DISK_RETRIES it is held with hold_kind=disk" || { bad "K22"; echo "$OUT"; }
cfg_set verify_command "''"
OUT="$($SH integrate 9-83-dk-d)"; RC=$?
[ $RC -eq 0 ] && ok "K23 room again: a manual integrate merges the held lane" || { bad "K23 rc=$RC"; echo "$OUT"; }
cfg_set max_slots 2

echo "== K33: folded story_dependencies, repeated merge conflicts (issue #33)"
lane_edit 9-80-dk-a 'd["phase"] = "done"'; lane_edit 9-83-dk-d 'd["phase"] = "done"'
python3 - "$ART/sprint-status.yaml" <<'PY2'
import sys
p = sys.argv[1]
t = open(p, encoding="utf-8").read()
t = t.replace("development_status:\n", "development_status:\n  9-90-cf-a: backlog\n  9-92-dep-x: backlog\n", 1)
# what BMad's retrospective sprint_status.py writes back (ruamel, width 80): the tail of the list on a second line
t = t.replace("story_dependencies:\n", "story_dependencies:\n  9-90-cf-a: []\n"
              "  9-92-dep-x: [9-80-dk-a, 9-83-dk-d, 9-80-dk-a, 9-83-dk-d, 9-80-dk-a, 9-83-dk-d, \n"
              "        9-90-cf-a]\n", 1)
open(p, "w", encoding="utf-8").write(t)
PY2
git add -A >/dev/null; git commit -qm "fixture: folded deps, conflict story"
$SH plan --json | jget '[s for s in d["stories"] if s["key"]=="9-92-dep-x"][0]["reasons"]' | grep -q '等待依赖 9-90-cf-a' \
    && ok "K33a a prerequisite on the folded second line is not dropped" || { bad "K33a"; $SH plan; }
SSP="python3 .claude/harness/scripts/sprint-status.py"
OUT="$($SSP flatten-deps --check 2>&1)"; RC=$?
[ $RC -eq 3 ] && echo "$OUT" | grep -qx 'DEPS_UNFOLDED=9-92-dep-x' && ok "K33b flatten-deps --check reports the folded list" || { bad "K33b rc=$RC"; echo "$OUT"; }
$SSP flatten-deps >/dev/null 2>&1
grep -qx '  9-92-dep-x: \[9-80-dk-a, 9-83-dk-d, 9-80-dk-a, 9-83-dk-d, 9-80-dk-a, 9-83-dk-d, 9-90-cf-a\]' "$ART/sprint-status.yaml" \
    && ok "K33c flatten-deps joins it back onto one line" || { bad "K33c"; grep -A2 9-92-dep-x "$ART/sprint-status.yaml"; }
git checkout -q -- "$ART/sprint-status.yaml"
cp "$ART/sprint-status.yaml" "$TMP/ss.bak"
python3 - "$ART/sprint-status.yaml" <<'PY2'
import sys
p = sys.argv[1]
t = open(p, encoding="utf-8").read()
t = t.replace("  9-90-cf-a: []\n", "  9-90-cf-a: []\n      stray continuation\n", 1)
open(p, "w", encoding="utf-8").write(t)
PY2
OUT="$($SH tick)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -q '^REASON=sprint-status.yaml 的 story_dependencies 读不懂：.*stray continuation' \
    && ok "K33d a line the parser can't place halts tick instead of dropping a dependency" || { bad "K33d rc=$RC"; echo "$OUT"; }
OUT="$($SSP next 2>&1)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -q 'story_dependencies 读不懂' \
    && ok "K33e sprint-status.py next stops too (it used to read it as 'no dependencies')" || { bad "K33e rc=$RC"; echo "$OUT"; }
cp "$TMP/ss.bak" "$ART/sprint-status.yaml"
# conflict #1 on src/shared.txt
echo conflict > .fake-mode-9-90-cf-a
$SH prepare 9-90-cf-a >/dev/null
printf 'sprint edit 2\n' > src/shared.txt && git commit -qam "hotfix 2 on sprint"
$SH launch 9-90-cf-a >/dev/null
OUT="$($SH integrate 9-90-cf-a)"; RC=$?
[ $RC -eq 3 ] && echo "$OUT" | grep -qx 'CONFLICT_ATTEMPT=1' && echo "$OUT" | grep -qx 'MERGE_FIX=allowed' \
    && echo "$OUT" | grep -q '^CONFLICT_COMMIT=.* hotfix 2 on sprint' \
    && ok "K33f first conflict: attempt 1, merge-fix allowed, the sprint commit that touched the file listed" || { bad "K33f rc=$RC"; echo "$OUT"; }
OUT="$($SH integrate 9-90-cf-a)"; RC=$?
[ $RC -eq 3 ] && echo "$OUT" | grep -qx 'CONFLICT_ATTEMPT=1' && echo "$OUT" | grep -qx 'MERGE_FIX=person' \
    && ok "K33g same rebase still unresolved → person, not a second merge-fix" || { bad "K33g rc=$RC"; echo "$OUT"; }
WT="$TMP/wt/9-90-cf-a"
printf 'sprint edit 2\nshared line from 9-90-cf-a\n' > "$WT/src/shared.txt"
git -C "$WT" add src/shared.txt && GIT_EDITOR=true git -C "$WT" -c core.hooksPath=/dev/null rebase --continue >/dev/null 2>&1
# meanwhile another lane is merged and appends to the same file
BEFORE_B="$(git rev-parse HEAD)"
printf 'sprint edit 2\nline from 9-91-cf-b\n' > src/shared.txt && git commit -qam "feat(9-91-cf-b): implement"
python3 - "$LANES/9-91-cf-b.json" "$BEFORE_B" "$(git rev-parse HEAD)" "$TMP/wt/9-91-cf-b" <<'PY2'
import json, sys
json.dump({"key": "9-91-cf-b", "phase": "done", "onto": sys.argv[2], "merged_head": sys.argv[3],
           "worktree": sys.argv[4], "branch": "story/9-91-cf-b", "sprint_branch": "sprint"}, open(sys.argv[1], "w"))
PY2
OUT="$($SH integrate 9-90-cf-a)"; RC=$?
[ $RC -eq 3 ] && echo "$OUT" | grep -qx 'CONFLICT_ATTEMPT=2' && echo "$OUT" | grep -qx 'CONFLICT_WITH=9-91-cf-b' \
    && echo "$OUT" | grep -qx 'MERGE_FIX=allowed' \
    && ok "K33h conflict again after another lane touched the file: attempt 2, with 9-91-cf-b, merge-fix allowed" || { bad "K33h rc=$RC"; echo "$OUT"; }
$SH board | grep -q '合流冲突（第 2 次，和 9-91-cf-b 冲突）' && ok "K33i board says which attempt and with whom" || { bad "K33i"; $SH board; }
OUT="$($SH integrate 9-90-cf-a)"
echo "$OUT" | grep -qx 'MERGE_FIX=person' && $SH board | grep -q '第 2 次，和 9-91-cf-b 冲突；需要人处理' \
    && ok "K33j unresolved again → person" || { bad "K33j"; echo "$OUT"; }
$SH abandon 9-90-cf-a --yes >/dev/null
rm -f .fake-mode-9-90-cf-a "${LANES:?}/9-91-cf-b.json"

echo "== K34: memory, build slots, keep patches (issue #34)"
python3 - "$ART/sprint-status.yaml" <<'PY2'
import sys
p = sys.argv[1]
t = open(p, encoding="utf-8").read()
t = t.replace("development_status:\n", "development_status:\n  9-93-mm-a: backlog\n  9-94-mm-b: backlog\n  9-95-mm-c: backlog\n", 1)
t = t.replace("story_dependencies:\n", "story_dependencies:\n  9-93-mm-a: []\n  9-94-mm-b: []\n  9-95-mm-c: []\n", 1)
open(p, "w", encoding="utf-8").write(t)
PY2
git add -A >/dev/null; git commit -qm "fixture: memory stories"
cfg_set max_slots 4
[ "$($SH mem --json | jget 'd["min_available_gb"]')" = "4.0" ] && SUPERH_TEST_MEM_TOTAL_GB=19 $SH mem | grep -qx 'MIN_AVAILABLE=1.9G' \
    && ok "K34a mem_min_available_gb auto = 10% of MemTotal, at most 4G" || { bad "K34a"; $SH mem; }
MLOW() { SUPERH_TEST_MEM_AVAIL_GB=1 "$@"; }
T="$(MLOW $SH tick)"
[ "$(echo "$T" | jget 'd["launch"]')" = "[]" ] && [ "$(echo "$T" | jget 'd["memory"]["ok"]')" = "False" ] \
    && [ "$(echo "$T" | jget 'd["next_action"]')" = "mem-wait" ] \
    && ok "K34b low memory: nothing launched, next_action=mem-wait" || { bad "K34b"; echo "$T" | head -30; }
MLOW $SH board | grep -q '内存吃紧' && ok "K34c board says why" || bad "K34c"
$SH prepare 9-93-mm-a >/dev/null
OUT="$(MLOW $SH launch 9-93-mm-a)"; RC=$?
[ $RC -eq 5 ] && echo "$OUT" | grep -qx 'STATUS=mem-low' && [ "$(stage_of 9-93-mm-a)" = "queued" ] \
    && ok "K34d launch refuses on low memory, lane stays queued" || { bad "K34d rc=$RC"; echo "$OUT"; }
# two workers vanish without a report while memory was low (the launcher went with them)
for K in 9-93-mm-a 9-94-mm-b; do
  [ "$K" = 9-94-mm-b ] && $SH prepare $K >/dev/null
  lane_edit $K 'd["phase"] = "launched"; d["attempts"] = 1'
  python3 - "$LANES/$K.proc.json" "$LANES/$K.mem.json" "$K" <<'PY2'
import json, sys, time
proc, mem, key = sys.argv[1:4]
json.dump({"key": key, "attempt": 1, "pid": 999999, "pid_start": "x", "exit_code": None}, open(proc, "w"))
now = time.time()
json.dump({"key": key, "attempt": 1, "samples": [[now - 30, 6.0], [now - 20, 2.5], [now - 10, 0.4]], "total_gb": 19}, open(mem, "w"))
PY2
done
[ "$(stage_of 9-93-mm-a)" = "reclaimed" ] && [ "$(stage_of 9-94-mm-b)" = "reclaimed" ] \
    && ok "K34e lost worker + low memory in its last samples → reclaimed, not crashed" || bad "K34e $(stage_of 9-93-mm-a)"
T="$($SH tick)"
[ "$(echo "$T" | jget 'd["mem_retry"]')" = "['9-93-mm-a']" ] && [ "$(echo "$T" | jget 'd["next_action"]')" = "mem-retry" ] \
    && [ "$(echo "$T" | jget 'd["launch"]')" = "[]" ] \
    && ok "K34f memory back: one reclaimed lane at a time, ahead of new stories" || { bad "K34f"; echo "$T" | head -40; }
[ "$(MLOW $SH tick | jget 'd["mem_retry"]')" = "[]" ] && ok "K34g not while memory is still low" || bad "K34g"
OUT="$($SH retry 9-93-mm-a)"
[ "$(lane_get 9-93-mm-a 'd["mem_retries"]')" = "1" ] && [ "$(stage_of 9-93-mm-a)" = "queued" ] \
    && ok "K34h retry requeues it and counts the retry" || { bad "K34h"; echo "$OUT"; }
T="$($SH tick)"
[ "$(echo "$T" | jget 'd["mem_retry"]')" = "[]" ] && [ "$(echo "$T" | jget 'd["mem_retry_warmup"]')" = "['9-93-mm-a']" ] \
    && [ "$(echo "$T" | jget 'd["next_action"]')" = "launch" ] && [ "$(echo "$T" | jget 'd["queued"]')" = "['9-93-mm-a']" ] \
    && ok "K34i the next one waits while the first is warming up; the requeued one launches" || { bad "K34i"; echo "$T" | head -40; }
OUT="$($SH mem-wait --timeout 0.5 --interval 0.1)"
echo "$OUT" | grep -qx 'STATUS=timeout' && echo "$OUT" | grep -q '还在启动观察期' && ok "K34j mem-wait times out during the warm-up" || { bad "K34j"; echo "$OUT"; }
lane_edit 9-93-mm-a 'd["mem_retry_at"] = "2020-01-01T00:00:00Z"'
OUT="$($SH mem-wait --timeout 5 --interval 0.1)"
echo "$OUT" | grep -qx 'STATUS=ok' && [ "$($SH tick | jget 'd["mem_retry"]')" = "['9-94-mm-b']" ] \
    && ok "K34k after the warm-up mem-wait returns and the next lane is offered" || { bad "K34k"; echo "$OUT"; }
lane_edit 9-94-mm-b 'd["mem_retries"] = 2'
[ "$($SH tick | jget 'd["mem_retry"]')" = "[]" ] && $SH tick | jget '[a["stage"] for a in d["attention"] if a["key"]=="9-94-mm-b"]' | grep -q reclaimed \
    && ok "K34l after MAX_MEM_RETRIES it is left to a person" || bad "K34l"
# a worker that exits with a signal other than SIGKILL is not a reclaim
python3 - "$LANES/9-94-mm-b.proc.json" <<'PY2'
import json, sys
p = sys.argv[1]; d = json.load(open(p)); d["exit_code"] = -15; json.dump(d, open(p, "w"))
PY2
[ "$(stage_of 9-94-mm-b)" = "failed" ] && ok "K34m SIGTERM, not SIGKILL → not reclaimed" || bad "K34m $(stage_of 9-94-mm-b)"
python3 - "$LANES/9-94-mm-b.proc.json" <<'PY2'
import json, sys
p = sys.argv[1]; d = json.load(open(p)); d["exit_code"] = -9; json.dump(d, open(p, "w"))
PY2
[ "$(stage_of 9-94-mm-b)" = "reclaimed" ] && ok "K34n SIGKILL with low memory → reclaimed" || bad "K34n $(stage_of 9-94-mm-b)"
$SH abandon 9-93-mm-a --yes >/dev/null; $SH abandon 9-94-mm-b --yes >/dev/null
# build slots
OUT="$($SH build-slot -- sh -c 'echo "slot=${SUPERH_BUILD_SLOT:-none}"; exit 7')"; RC=$?
[ $RC -eq 7 ] && [ "$OUT" = "slot=none" ] && ok "K34o build_slots=0: build-slot just runs the command, exit code passed on" || { bad "K34o rc=$RC"; echo "$OUT"; }
cfg_set build_slots 1
$SH prepare 9-95-mm-c >/dev/null
( cd "$TMP/wt/9-95-mm-c" && exec $SH build-slot -- sh -c "echo held > $TMP/bs1; while [ ! -f $TMP/bs-go ]; do sleep 0.1; done" ) &
BS1=$!
wait_for 20 test -f "$TMP/bs1" || bad "K34p setup: first build-slot never ran"
( cd "$TMP/wt/9-95-mm-c" && exec $SH build-slot -- sh -c "echo second > $TMP/bs2" ) 2>"$TMP/bs2.err" &
BS2=$!
wait_for 20 grep -q '等编译令牌' "$TMP/bs2.err"
[ ! -f "$TMP/bs2" ] && grep -q '等编译令牌' "$TMP/bs2.err" && $SH tick | jget 'd["build_slots"]["waiting"][0]["key"]' | grep -qx 9-95-mm-c \
    && $SH tick | jget 'd["build_slots"]["holders"][0]["key"]' | grep -qx 9-95-mm-c \
    && $SH board | grep -q '编译令牌 1/1' \
    && ok "K34p build_slots=1: the second build waits; tick and board show holder and waiter by lane" || { bad "K34p"; cat "$TMP/bs2.err"; $SH tick | jget 'd["build_slots"]'; }
OUT="$(cd "$TMP/wt/9-95-mm-c" && SUPERH_BUILD_SLOT=0 $SH build-slot -- echo nested)"
[ "$OUT" = "nested" ] && ok "K34q a nested build-slot (slot already held) passes straight through" || bad "K34q $OUT"
touch "$TMP/bs-go"; wait $BS1; wait $BS2
[ -f "$TMP/bs2" ] && ok "K34r the waiter runs once the slot is free" || bad "K34r"
( exec $SH build-slot -- sh -c "echo held > $TMP/bs3; while [ ! -f $TMP/bs-go2 ]; do sleep 0.1; done" ) & BS3=$!
wait_for 20 test -f "$TMP/bs3" || bad "K34s setup: holder never ran"
cfg_set verify_command "'echo verify-ran'"
python3 -u - "$SCRIPTS" "$TMP/wt/9-95-mm-c" > "$TMP/bsv.out" 2>&1 <<'PY2' &
import sys
sys.path.insert(0, sys.argv[1])
import superh
from pathlib import Path
ctx = superh.Ctx()
lane = ctx.lane("9-95-mm-c"); lane["rebased"] = True
print(superh._run_verify(ctx, lane, Path(sys.argv[2])), flush=True)
PY2
BSV=$!
wait_for 20 grep -q '^BUILD_SLOT=waiting' "$TMP/bsv.out"
grep -q '^BUILD_SLOT=waiting' "$TMP/bsv.out" && ! grep -q passed "$TMP/bsv.out" \
    && ok "K34s integrate's verify_command waits for a build slot too" || { bad "K34s"; cat "$TMP/bsv.out"; }
touch "$TMP/bs-go2"; wait $BS3; wait $BSV
grep -q "'status': 'passed'" "$TMP/bsv.out" && ok "K34t ...and runs once it has one" || { bad "K34t"; cat "$TMP/bsv.out"; }
cfg_set verify_command "''"
P="$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import superh; c=superh.Ctx(); print(superh.render_worker_prompt(c, c.lane("9-95-mm-c"), 1))' "$SCRIPTS")"
echo "$P" | grep -q 'build-slot -- <命令>' && ! echo "$P" | grep -q '{{RUNTIME_NOTES}}' \
    && ok "K34u worker prompt carries the build-slot rule when build_slots is set" || { bad "K34u"; echo "$P" | grep -n -A3 '额外约定'; }
OUT="$(cd "$TMP/wt/9-95-mm-c" && SUPERH_BUILD_SLOTS=1 python3 .claude/harness/scripts/harness-prompt-suffix.py build)"
echo "$OUT" | grep -q '编译令牌（super-harness build_slots: 1）' && ok "K34v sub-agent suffix carries it too" || { bad "K34v"; echo "$OUT" | head; }
cfg_set build_slots 0
# keep-patch
KWT="$TMP/wt/9-95-mm-c"
git -C "$KWT" tag harness/9-95-mm-c/start
printf 'first implementation\n' > "$KWT/src/9-95-mm-c.txt"
printf 'spec\n' > "$KWT/$ART/spec-9-95-mm-c.md"
OUT="$(cd "$KWT" && $SH keep-patch 9-95-mm-c)"
KP="$LANES/9-95-mm-c.keep-1.patch"
echo "$OUT" | grep -qx "KEEP_PATCH=$(cd "$LANES" && pwd -P)/9-95-mm-c.keep-1.patch" && grep -q 'first implementation' "$KP" && ! grep -q 'spec-9-95-mm-c' "$KP" \
    && [ -z "$(git -C "$KWT" diff --cached --name-only)" ] \
    && ok "K34w keep-patch saves the tree (untracked too, spec left out) next to the lane records, index untouched" || { bad "K34w"; echo "$OUT"; }
git -C "$KWT" clean -qfd -- src "$ART"
lane_edit 9-95-mm-c 'd["phase"] = "launched"; d["attempts"] = 1'
python3 - "$LANES/9-95-mm-c.result.json" "$LANES/9-95-mm-c.proc.json" <<'PY2'
import json, sys
json.dump({"key": "9-95-mm-c", "attempt": 1, "status": "blocked", "summary": "x"}, open(sys.argv[1], "w"))
json.dump({"key": "9-95-mm-c", "attempt": 1, "pid": 999999, "pid_start": "x", "exit_code": 0}, open(sys.argv[2], "w"))
PY2
OUT="$($SH retry 9-95-mm-c)"
P="$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import superh; c=superh.Ctx(); print(superh.render_worker_prompt(c, c.lane("9-95-mm-c"), 2))' "$SCRIPTS")"
echo "$OUT" | grep -q "^KEEP_PATCH=.*/9-95-mm-c.keep-1.patch（工作树里没有" && echo "$P" | grep -q "bad_spec 回环的 KEEP 补丁" \
    && ok "K34x retry and the next worker prompt point at a keep patch whose changes are gone" || { bad "K34x"; echo "$OUT"; }
$SH abandon 9-95-mm-c --yes >/dev/null
cfg_set max_slots 2

add_stories() {  # add_stories <key>... — backlog, no dependencies
python3 - "$ART/sprint-status.yaml" "$@" <<'PY2'
import sys
p, keys = sys.argv[1], sys.argv[2:]
t = open(p, encoding="utf-8").read()
t = t.replace("development_status:\n", "development_status:\n" + "".join(f"  {k}: backlog\n" for k in keys), 1)
t = t.replace("story_dependencies:\n", "story_dependencies:\n" + "".join(f"  {k}: []\n" for k in keys), 1)
open(p, "w", encoding="utf-8").write(t)
PY2
}
cfg_drop() {  # cfg_drop <key>... — remove top-level keys (and their nested blocks) from parallel.yaml
python3 - .claude/harness/parallel.yaml "$@" <<'PY2'
import sys
p, keys = sys.argv[1], sys.argv[2:]
out, skip = [], False
for l in open(p, encoding="utf-8").read().splitlines():
    if l and not l.startswith((" ", "\t")):
        skip = any(l.startswith(k + ":") for k in keys)
    if not skip:
        out.append(l)
open(p, "w", encoding="utf-8").write("\n".join(out) + "\n")
PY2
}

echo "== K35: shared sequence numbers (issue #35)"
add_stories 9-71-sq-a 9-72-sq-b
mkdir -p db/migrations && printf 'init\n' > db/migrations/000004_init.up.sql
git add -A >/dev/null; git commit -qm "fixture: sequence stories"
cat >> .claude/harness/parallel.yaml <<'EOF2'
sequences:
  migrations: 'db/migrations/*.sql'
EOF2
cfg_set sequence_renumber_command "'echo \"\$SUPERH_RENUMBER\" > $TMP/renum.log; echo \"\$SUPERH_RENUMBER_FILES\" >> $TMP/renum.log'"
echo migration > .fake-mode-9-71-sq-a; echo migration > .fake-mode-9-72-sq-b
for K in 9-71-sq-a 9-72-sq-b; do ready_lane $K || bad "K35 setup $K"; done
P="$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import superh; c=superh.Ctx(); print(superh.render_worker_prompt(c, c.lane("9-72-sq-b"), 1))' "$SCRIPTS")"
echo "$P" | grep -q 'migrations（`db/migrations/\*.sql`）现在最大是 4' && ok "K35a worker prompt names the shared sequence and its current top" || { bad "K35a"; echo "$P" | grep -n -A2 '递增编号'; }
OUT="$($SH integrate 9-71-sq-a)"; RC=$?
[ $RC -eq 0 ] && ! echo "$OUT" | grep -q RENUMBERED && git cat-file -e HEAD:db/migrations/000005_9_71_sq_a.up.sql \
    && ok "K35b the first lane keeps its number" || { bad "K35b rc=$RC"; echo "$OUT"; }
OUT="$($SH integrate 9-72-sq-b)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx 'RENUMBERED=migrations db/migrations/000005_9_72_sq_b.up.sql → db/migrations/000006_9_72_sq_b.up.sql' \
    && git cat-file -e HEAD:db/migrations/000006_9_72_sq_b.down.sql && ! git cat-file -e HEAD:db/migrations/000005_9_72_sq_b.up.sql 2>/dev/null \
    && ok "K35c the second lane's files move behind the first (up and down together)" || { bad "K35c rc=$RC"; echo "$OUT"; }
git show HEAD:src/9-72-sq-b.txt | grep -q 'migration 000006_9_72_sq_b' && echo "$OUT" | grep -qx 'RENUMBER_REF=src/9-72-sq-b.txt' \
    && ok "K35d references to the old file name in the lane's own files follow" || { bad "K35d"; git show HEAD:src/9-72-sq-b.txt; }
head -1 "$TMP/renum.log" | grep -qx '000005 000006' && [ "$(grep -c '^000005 000006$' "$TMP/renum.log")" = 1 ] \
    && grep -q 'db/migrations/000005_9_72_sq_b.up.sql db/migrations/000006_9_72_sq_b.up.sql' "$TMP/renum.log" \
    && git log --format=%s -4 | grep -qx 'chore(9-72-sq-b): renumber migrations 000005→000006 after lanes merged first' \
    && ok "K35e sequence_renumber_command gets the mapping; the renumber is a commit on the lane" || { bad "K35e"; cat "$TMP/renum.log"; git log --oneline -4; }
# the renumber hook fails: the lane goes back to how the worker left it and is held
add_stories 9-79-sq-c 9-70-sq-d
git add -A >/dev/null; git commit -qm "fixture: two more sequence stories"
echo migration > .fake-mode-9-79-sq-c; echo migration > .fake-mode-9-70-sq-d
for K in 9-79-sq-c 9-70-sq-d; do ready_lane $K || bad "K35 setup $K"; done
$SH integrate 9-79-sq-c >/dev/null || bad "K35 setup integrate 9-79-sq-c"
BEFORE="$(git rev-parse story/9-70-sq-d)"
cfg_set sequence_renumber_command "'echo boundary list not updated >&2; exit 3'"
OUT="$($SH integrate 9-70-sq-d)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -qx 'HOLD_KIND=sequence' && echo "$OUT" | grep -q 'boundary list not updated' \
    && [ "$(git rev-parse story/9-70-sq-d)" = "$BEFORE" ] && [ -z "$(git -C "$TMP/wt/9-70-sq-d" status --porcelain)" ] \
    && ok "K35f renumber hook fails → held (sequence), lane back where the worker left it" || { bad "K35f rc=$RC"; echo "$OUT"; }
cfg_set sequence_renumber_command "''"
OUT="$($SH integrate 9-70-sq-d)"; RC=$?
[ $RC -eq 0 ] && git cat-file -e HEAD:db/migrations/000008_9_70_sq_d.up.sql \
    && ok "K35g after the fix a manual integrate renumbers and merges (000007 taken → 000008)" || { bad "K35g rc=$RC"; echo "$OUT"; git ls-tree --name-only HEAD db/migrations/; }
for K in 9-71-sq-a 9-72-sq-b 9-79-sq-c 9-70-sq-d; do lane_edit $K 'd["phase"] = "done"'; rm -f .fake-mode-$K; done
cfg_drop sequences sequence_renumber_command

echo "== K36: submodules (issue #36)"
git init -q -b main "$TMP/upstream"
git -C "$TMP/upstream" -c user.email=t@example.com -c user.name=T commit -q --allow-empty -m "upstream init"
git -c protocol.file.allow=always submodule add -q "$TMP/upstream" vendor/up
for c in "user.email t@example.com" "user.name Tester" "commit.gpgsign false"; do git -C vendor/up config $c; done
printf 'upstream: %s\n' "$(git -C vendor/up rev-parse HEAD)" > compat.txt
add_stories 9-73-sm-a 9-74-sm-b 9-75-mr-c
git add -A >/dev/null; git commit -qm "fixture: submodule"
cat >> .claude/harness/parallel.yaml <<'EOF2'
submodules:
  vendor/up: main
submodule_manifests:
  vendor/up: [compat.txt]
EOF2
cfg_set submodule_check_command "'grep -qx \"upstream: \$(git -C vendor/up rev-parse HEAD)\" compat.txt'"
echo submod > .fake-mode-9-73-sm-a; echo submod > .fake-mode-9-74-sm-b
for K in 9-73-sm-a 9-74-sm-b; do ready_lane $K || { bad "K36 setup $K"; cat "$TMP/wt/$K"/.git 2>/dev/null; }; done
OUT="$($SH integrate 9-73-sm-a)"; RC=$?
LA="$(git rev-parse HEAD:vendor/up)"
[ $RC -eq 0 ] && echo "$OUT" | grep -qx "SUBMODULE_MAINLINE=vendor/up main → ${LA:0:12}" && echo "$OUT" | grep -q '^SUBMODULE_UPDATED=vendor/up' \
    && [ -z "$(git status --porcelain)" ] \
    && ok "K36a after the ff the submodule mainline moves forward and the main checkout follows (main worktree clean)" || { bad "K36a rc=$RC"; echo "$OUT"; git status --short; }
OUT="$($SH integrate 9-74-sm-b)"; RC=$?
M="$(git rev-parse HEAD:vendor/up)"
[ $RC -eq 0 ] && echo "$OUT" | grep -q '^SUBMODULE_MERGED=vendor/up ' && [ "$(git -C vendor/up rev-list --parents -n1 "$M" | wc -w)" -eq 3 ] \
    && git -C vendor/up merge-base --is-ancestor "$LA" "$M" \
    && ok "K36b gitlink conflict resolved by a merge in the submodule, no merge-fix agent" || { bad "K36b rc=$RC"; echo "$OUT"; }
git show HEAD:compat.txt | grep -qx "upstream: $M" && ok "K36c the manifest points at the merge" || { bad "K36c"; git show HEAD:compat.txt; }
[ "$(git -C vendor/up rev-parse main)" = "$M" ] && [ -z "$(git status --porcelain)" ] \
    && ok "K36d submodule mainline fast-forwarded to the merge, main worktree clean" || { bad "K36d"; git status --short; }
# the lane's submodule is a clone made by prepare (issue #41): its own branch lives there
[ "$(git -C "$TMP/wt/9-74-sm-b/vendor/up" rev-parse story/9-74-sm-b)" = "$M" ] && [ "$(git -C "$TMP/wt/9-74-sm-b/vendor/up" rev-parse HEAD)" = "$M" ] \
    && ok "K36e the lane's own submodule branch and checkout moved to the merge" || bad "K36e"
echo "$OUT" | grep -qx 'SUBMODULE_CHECK=ok' && ok "K36f submodule_check_command ran after the auto-merge" || { bad "K36f"; echo "$OUT"; }
lane_edit 9-73-sm-a 'd["phase"] = "done"'; lane_edit 9-74-sm-b 'd["phase"] = "done"'
OUT="$($SH cleanup 9-73-sm-a)"
echo "$OUT" | grep -qx 'SUBMODULE_BRANCH_DELETED=vendor/up story/9-73-sm-a' && ! git -C vendor/up rev-parse -q --verify story/9-73-sm-a >/dev/null \
    && ok "K36g cleanup deletes the lane's submodule branch once it is in the mainline" || { bad "K36g"; echo "$OUT"; }
git -C vendor/up branch story/9-70-old "$LA"   # left behind by an earlier round
git -C vendor/up worktree add -q -b story/9-66-wt "$TMP/subwt-9-66" "$LA"   # still checked out somewhere
OUT="$($SH submodule-branches)"
PRUNED="$($SH submodule-branches --prune)"
echo "$OUT" | grep -qx 'MERGED=vendor/up story/9-70-old' && echo "$OUT" | grep -q '^IN_USE=vendor/up story/9-66-wt' \
    && echo "$PRUNED" | grep -qx 'SUBMODULE_BRANCH_DELETED=vendor/up story/9-70-old' \
    && ! git -C vendor/up rev-parse -q --verify story/9-70-old >/dev/null \
    && ok "K36h submodule-branches lists and prunes merged lane branches left behind, skips ones still checked out" || { bad "K36h"; echo "$OUT"; }
git -C vendor/up worktree remove --force "$TMP/subwt-9-66"; git -C vendor/up branch -q -D story/9-66-wt
# a real code conflict inside the submodule is left for the merge-fix agent
add_stories 9-68-sx-a 9-69-sx-b
git add -A >/dev/null; git commit -qm "fixture: submodule code conflict stories"
echo submod > .fake-mode-9-68-sx-a; echo submod > .fake-mode-9-69-sx-b
for K in 9-68-sx-a 9-69-sx-b; do ready_lane $K || bad "K36 setup $K"; done
$SH integrate 9-68-sx-a >/dev/null || bad "K36 setup integrate 9-68-sx-a"
SXA="$(git rev-parse HEAD:vendor/up)"
# give both submodule commits the same file with different content: amend lane b's submodule commit
WB="$TMP/wt/9-69-sx-b"
git -C vendor/up show "$SXA:9-68-sx-a.txt" >/dev/null 2>&1 || bad "K36 setup: lane a's submodule file"
printf 'other content\n' > "$WB/vendor/up/9-68-sx-a.txt"
git -C "$WB/vendor/up" add -A && git -C "$WB/vendor/up" commit -qm "upstream: clash" && git -C "$WB" add vendor/up \
    && printf 'upstream: %s\n' "$(git -C "$WB/vendor/up" rev-parse HEAD)" > "$WB/compat.txt" && git -C "$WB" add compat.txt \
    && git -C "$WB" commit -qm "feat(9-69-sx-b): clash in the submodule"
OUT="$($SH integrate 9-69-sx-b)"; RC=$?
[ $RC -eq 3 ] && echo "$OUT" | grep -q '^SUBMODULE_CONFLICT=vendor/up 子模块里两边改了同一处代码：9-68-sx-a.txt' \
    && echo "$OUT" | grep -qx 'CONFLICT_FILE=vendor/up' && echo "$OUT" | grep -qx 'MERGE_FIX=allowed' \
    && ok "K36j a code conflict inside the submodule goes to the merge-fix agent" || { bad "K36j rc=$RC"; echo "$OUT"; }
$SH abandon 9-69-sx-b --yes >/dev/null
lane_edit 9-68-sx-a 'd["phase"] = "done"'
cfg_drop submodules submodule_manifests submodule_check_command
rm -f .fake-mode-9-73-sm-a .fake-mode-9-74-sm-b .fake-mode-9-68-sx-a .fake-mode-9-69-sx-b
# the merge-fix agent rebased the lane by hand onto a newer sprint head: integrate uses that base
echo conflict > .fake-mode-9-75-mr-c
ready_lane 9-75-mr-c || bad "K36 setup 9-75-mr-c"
printf 'sprint edit 3\n' > src/shared.txt && git commit -qam "hotfix 3 on sprint"
$SH integrate 9-75-mr-c >/dev/null
printf 'x\n' > src/unrelated-k36.txt && git add src/unrelated-k36.txt && git commit -qm "another lane merged meanwhile"
S2="$(git rev-parse HEAD)"
WT="$TMP/wt/9-75-mr-c"
git -C "$WT" rebase --abort
git -C "$WT" -c core.hooksPath=/dev/null rebase sprint >/dev/null 2>&1
printf 'sprint edit 3\nshared line from 9-75-mr-c\n' > "$WT/src/shared.txt"
for f in $(git -C "$WT" diff --name-only --diff-filter=U); do
  case "$f" in src/shared.txt) ;; *) git -C "$WT" checkout -q --ours -- "$f";; esac
  git -C "$WT" add -- "$f"
done
GIT_EDITOR=true git -C "$WT" -c core.hooksPath=/dev/null rebase --continue >/dev/null 2>&1
while git -C "$WT" status | grep -q 'rebase in progress'; do
  for f in $(git -C "$WT" diff --name-only --diff-filter=U); do git -C "$WT" checkout -q --ours -- "$f"; git -C "$WT" add -- "$f"; done
  GIT_EDITOR=true git -C "$WT" -c core.hooksPath=/dev/null rebase --continue >/dev/null 2>&1 || break
done
OUT="$($SH integrate 9-75-mr-c)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -q "^NOTE=lane 被手工 rebase 到了更新的 sprint 分支提交上" && [ "$(lane_get 9-75-mr-c 'd["onto"]')" = "$S2" ] \
    && [ "$(git rev-parse harness/9-75-mr-c/start)" = "$S2" ] \
    && ok "K36i a lane rebased by hand onto a newer sprint head: onto and start follow it, no ledger hold" || { bad "K36i rc=$RC"; echo "$OUT"; }
lane_edit 9-75-mr-c 'd["phase"] = "done"'
rm -f .fake-mode-9-75-mr-c

echo "== K37: load flakes (issue #37)"
add_stories 9-76-fl-a
git add -A >/dev/null; git commit -qm "fixture: flaky story"
ready_lane 9-76-fl-a || bad "K37 setup"
OUT="$(cd "$TMP/wt/9-76-fl-a" && $SH flaky --test 'events::tests::waits_for_event' --excerpt $'thread panicked\ntimed out after 2s waiting for event')"
echo "$OUT" | grep -qx 'KEY=9-76-fl-a' && echo "$OUT" | grep -qx 'FLAKY=events::tests::waits_for_event' && echo "$OUT" | grep -q '^LOADAVG=[0-9]' \
    && ok "K37a flaky records the test, finds the story from the worktree, takes the load average" || { bad "K37a"; echo "$OUT"; }
OUT="$($SH integrate 9-76-fl-a)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -q '^FLAKY_RECORDED=1 ' && git show "HEAD:$ART/spec-9-76-fl-a.md" | grep -q '负载抖动记录' \
    && git show "HEAD:$ART/spec-9-76-fl-a.md" | grep -q 'events::tests::waits_for_event.*timed out after 2s' \
    && ok "K37b integrate writes the table into the spec before the ff" || { bad "K37b rc=$RC"; echo "$OUT"; }
lane_edit 9-76-fl-a 'd["phase"] = "done"'
OUT="$($SH flaky 9-77-other --test 'events::tests::waits_for_event' --load 9.8)"
echo "$OUT" | grep -q '^REPEATED=events::tests::waits_for_event 在 2 路里' && echo "$OUT" | grep -qx 'LOADAVG=9.8' \
    && ok "K37c the same test called flaky in a second story → REPEATED" || { bad "K37c"; echo "$OUT"; }
$SH board | grep -q '反复被判为负载抖动的用例' && [ "$($SH tick | jget 'd["flaky_repeat"][0]["lanes"]')" = "['9-76-fl-a', '9-77-other']" ] \
    && ok "K37d board and tick list it" || { bad "K37d"; $SH board | tail -5; }
$SH flaky --known 'events::tests::waits_for_event' --note 'waits on a 2s timer' >/dev/null
! $SH board | grep -q '反复被判为负载抖动' && $SH flaky --list | grep -q '已知抖动：events::tests::waits_for_event' \
    && ok "K37e recorded as a known flake, the board stops asking" || bad "K37e"
OUT="$($SH flaky 9-76-fl-a 2>&1)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -q '说不出是哪个用例失败的' && ok "K37f no test name, no flake" || { bad "K37f rc=$RC"; echo "$OUT"; }
python3 .claude/harness/scripts/harness-prompt-suffix.py build 2>/dev/null | grep -q 'superh.py flaky <story key>' \
    && python3 .claude/harness/scripts/harness-prompt-suffix.py 4 2>/dev/null | grep -q 'superh.py flaky' \
    && ok "K37g the sub-agent suffix carries the rule" || bad "K37g"

echo "== K38: --epic limits the run (issue #38)"
add_stories 9-78-sc-a
git add -A >/dev/null; git commit -qm "fixture: scope story"
OUT="$($SH start-run --epic 1 '~' 2)"
echo "$OUT" | grep -qx 'SCOPE_EPICS=1-2' && ok "K38a start-run --epic 1 ~ 2 pins the scope" || { bad "K38a"; echo "$OUT"; }
T="$($SH tick)"
[ "$(echo "$T" | jget 'd["launch"]')" = "['1-4-delta']" ] && [ "$(echo "$T" | jget 'd["scope"]["text"]')" = "1-2" ] \
    && ok "K38b only stories of epics 1-2 are launched (1-4-delta yes, 9-78-sc-a no)" || { bad "K38b"; echo "$T" | head -30; }
$SH plan > "$TMP/plan.out"; $SH board > "$TMP/board.out"
grep -q '范围外 9-78-sc-a' "$TMP/plan.out" && grep -q '本次范围 epic 1-2：完成 .*范围外还有 [0-9]* 条没做' "$TMP/board.out" \
    && ok "K38d plan and board show the scope" || { bad "K38d"; tail -4 "$TMP/board.out"; }
OUT="$($SH start-run --epic 3)"
T="$($SH tick)"
NA="$(echo "$T" | jget 'd["next_action"]')"
echo "$OUT" | grep -qx 'WARN=sprint-status.yaml 里没有 epic 3 的 story' && [ "$NA" = "finished" ] && [ "$(echo "$T" | jget 'd["pending_count"]')" = "0" ] \
    && ok "K38c nothing left in scope (stuck lanes elsewhere don't count) → next_action=finished" || { bad "K38c next_action=$NA"; echo "$OUT"; }
$SH start-run --epic 9 >/dev/null
[ "$($SH tick | jget '"9-78-sc-a" in d["launch"]')" = "True" ] && ok "K38e --epic 9 launches it" || bad "K38e"
OUT="$($SH start-run --epic x 2>&1)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -q -- '--epic 写法不对' && ok "K38f a bad --epic halts" || { bad "K38f rc=$RC"; echo "$OUT"; }
$SH start-run --all-epics | grep -qx 'SCOPE_EPICS=all' && [ "$($SH tick | jget 'd["scope"]')" = "None" ] \
    && ok "K38g --all-epics clears it" || bad "K38g"

echo "== K39: retro_gate=block is checked before every launch; regate (issue #39)"
HCFG=.claude/harness/harness-project-config.yaml
cfg_set max_slots 8
add_stories 9-50-rg-a 9-51-rg-b 9-52-rg-c 9-53-rg-d
python3 - "$ART/sprint-status.yaml" <<'PY2'
import sys
p = sys.argv[1]
t = open(p, encoding="utf-8").read().rstrip("\n") + "\n"
t += "retro_action_items:\n  epic-8-retro:\n    G1: pending\n      category: dev\n      chore_spec: 'chore-retro-c8-G1-fix.md'\n"
open(p, "w", encoding="utf-8").write(t)
PY2
git add -A >/dev/null; git commit -qm "fixture: retro gate stories, an open dev retro item"
[ "$($SH tick | jget 'd["retro_gate"]')" = "None" ] && ok "K39a retro_gate warn (default): tick does not check" || bad "K39a"
printf 'retro_gate: block\n' >> "$HCFG"
T="$($SH tick)"
[ "$(echo "$T" | jget '"9-50-rg-a" in d["retro_gate_pending"] and "9-50-rg-a" not in d["launch"]')" = "True" ] \
    && [ "$(echo "$T" | jget 'd["retro_gate"]["pending"]')" = "1" ] && [ "$(echo "$T" | jget 'd["next_action"]')" = "retro-gate" ] \
    && ok "K39b an open dev item holds every new lane back, next_action=retro-gate (not only at epic start)" \
    || { bad "K39b"; echo "$T" | head -60; }
$SH board | grep -q 'retro_gate=block：主 worktree 还有 1 条 dev retro 项没兑现' && ok "K39c board says why" || bad "K39c"
# lanes cut before the fulfilment: one prepared only, two stopped in Finalize by the gate
$SH prepare 9-51-rg-b >/dev/null
for K in 9-52-rg-c 9-53-rg-d; do
  printf gateblock > ".fake-mode-$K"
  $SH prepare $K >/dev/null && $SH launch $K >/dev/null
done
START_C="$(git rev-parse harness/9-52-rg-c/start)"
T="$($SH tick)"
[ "$(echo "$T" | jget 'd["retro_gate"]["blocked"]')" = "['9-52-rg-c', '9-53-rg-d']" ] \
    && [ "$(echo "$T" | jget 'all(k in d["retro_gate_pending"] for k in ("9-51-rg-b", "9-52-rg-c"))')" = "True" ] \
    && echo "$T" | jget '[a["takeover"] for a in d["attention"] if a["key"] == "9-52-rg-c"][0]' | grep -q 'regate 9-52-rg-c' \
    && ok "K39d a lane stopped in Finalize (halt names retro_gate) waits for the fulfilment, takeover says regate" \
    || { bad "K39d"; echo "$T" | jget 'd["retro_gate"]'; }
OUT="$($SH regate 9-52-rg-c 2>&1)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -q '还有 1 条 dev retro 项没兑现' && ok "K39e regate refuses before the fulfilment" || { bad "K39e rc=$RC"; echo "$OUT"; }
sedi 's/^    G1: pending$/    G1: done/' "$ART/sprint-status.yaml"
git add -A >/dev/null; git commit -qm "chore(retro-c8-G1): fulfill retro dev item"
SPRINT_HEAD="$(git rev-parse HEAD)"
T="$($SH tick)"
[ "$(echo "$T" | jget 'd["retro_gate_pending"]')" = "[]" ] && [ "$(echo "$T" | jget '"9-50-rg-a" in d["launch"]')" = "True" ] \
    && [ "$(echo "$T" | jget 'sorted(d["regate"])')" = "['9-51-rg-b', '9-52-rg-c', '9-53-rg-d']" ] \
    && [ "$(echo "$T" | jget 'd["next_action"]')" = "regate" ] \
    && ok "K39f fulfilled: new lanes go, lanes cut before it need regate first" || { bad "K39f"; echo "$T" | jget 'd["retro_gate"]'; }
WT="$TMP/wt/9-52-rg-c"
OUT="$($SH regate 9-52-rg-c)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx 'REBASED=yes' && echo "$OUT" | grep -qx "START_TAG_MOVED=harness/9-52-rg-c/start $START_C → $SPRINT_HEAD" \
    && echo "$OUT" | grep -qx "BASELINE_REVISION=$START_C → $SPRINT_HEAD" && echo "$OUT" | grep -q '^REQUEUE=yes' \
    && [ "$(echo "$OUT" | tail -1)" = "STATUS=ok" ] \
    && ok "K39g regate: rebased onto the sprint branch, start tag and baseline_revision moved, requeued" || { bad "K39g rc=$RC"; echo "$OUT"; }
[ "$(git -C "$WT" rev-parse HEAD)" = "$SPRINT_HEAD" ] \
    && git -C "$WT" diff --cached --name-only | grep -qx 'src/9-52-rg-c.txt' \
    && git -C "$WT" diff --cached --name-only | grep -qx "$ART/spec-9-52-rg-c.md" \
    && [ -f "$WT/scratch-9-52-rg-c.txt" ] && grep -q '^    G1: done' "$WT/$ART/sprint-status.yaml" \
    && [ "$(git rev-parse harness/9-52-rg-c/start)" = "$SPRINT_HEAD" ] && [ "$(stage_of 9-52-rg-c)" = "queued" ] \
    && ! git rev-parse --verify --quiet refs/superh/regate/9-52-rg-c >/dev/null \
    && ok "K39h the staged Finalize changes and the untracked file are back, the lane sees the fulfilled item" \
    || { bad "K39h"; git -C "$WT" status --porcelain; }
P="$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import superh; c=superh.Ctx(); print(superh.render_worker_prompt(c, c.lane("9-52-rg-c"), 2))' "$SCRIPTS")"
echo "$P" | grep -q 'retro gate 之后续作' && ok "K39i the next worker prompt says to finish the Finalize commit" || bad "K39i"
# the fulfilment touched a file the lane also added: putting the changes back conflicts
printf 'main version\n' > src/rg-shared.txt
git add -A >/dev/null; git commit -qm "chore(retro-c8-G2): touch rg-shared"
WT="$TMP/wt/9-53-rg-d"
OUT="$($SH regate 9-53-rg-d 2>&1)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -qx 'CONFLICT_FILE=src/rg-shared.txt' && [ "$(git -C "$WT" rev-parse HEAD)" = "$(git rev-parse HEAD)" ] \
    && ok "K39j putting the changes back conflicts → halt with the files, the lane is already rebased" || { bad "K39j rc=$RC"; echo "$OUT"; }
printf 'lane edit of 9-53-rg-d\nmain version\n' > "$WT/src/rg-shared.txt"; git -C "$WT" add src/rg-shared.txt
OUT="$($SH regate 9-53-rg-d)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -q '^REBASED=no' && echo "$OUT" | grep -q '^REQUEUE=yes' && [ "$(stage_of 9-53-rg-d)" = "queued" ] \
    && [ "$(git rev-parse harness/9-53-rg-d/start)" = "$(git rev-parse HEAD)" ] \
    && ok "K39k resolved and git add-ed: regate again finishes (tag moved, requeued)" || { bad "K39k rc=$RC"; echo "$OUT"; }
OUT="$($SH regate 9-51-rg-b)"; RC=$?
[ $RC -eq 0 ] && ! echo "$OUT" | grep -q '^REQUEUE' && [ "$(stage_of 9-51-rg-b)" = "queued" ] \
    && [ "$($SH tick | jget 'd["regate"]')" = "[]" ] \
    && ok "K39l a lane only prepared is rebased and stays queued; nothing left to regate" || { bad "K39l rc=$RC"; echo "$OUT"; }
OUT="$($SH regate 9-51-rg-b 2>&1)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -q '^REBASED=no' && ok "K39m regate twice is harmless" || { bad "K39m rc=$RC"; echo "$OUT"; }
for K in 9-51-rg-b 9-52-rg-c 9-53-rg-d; do $SH abandon $K --yes >/dev/null; rm -f ".fake-mode-$K"; done
sedi '/^retro_gate:/d' "$HCFG"

echo "== K45s: the done tag only after the sync commit (issue #45 §3)"
add_stories 9-45-sy-a 9-46-sy-b
git add -A >/dev/null; git commit -qm "fixture: sync stories"
HC="python3 .claude/harness/scripts/harness-commit.py"
ready_lane 9-45-sy-a && $SH integrate 9-45-sy-a >/dev/null || bad "K45s setup a"
git tag harness/9-45-sy-a/done HEAD     # tagged, then the sync commit was interrupted (D676)
EARLY="$(git rev-parse HEAD)"
OUT="$($SH postmerge 9-45-sy-a)"
echo "$OUT" | grep -qx 'NEXT=sync' && echo "$OUT" | grep -q '^WARN=done tag 打早了' \
    && ok "K45s-a done tag on a commit where the story is not done → NEXT=sync + WARN" || { bad "K45s-a"; echo "$OUT"; }
OUT="$($HC build-sync 9-45-sy-a --commit --tag)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx "COMMITTED=$(git rev-parse HEAD)" \
    && echo "$OUT" | grep -qx "TAG_MOVED=harness/9-45-sy-a/done $EARLY → $(git rev-parse HEAD)" \
    && [ "$(git rev-parse harness/9-45-sy-a/done)" = "$(git rev-parse HEAD)" ] && [ "$(PM 9-45-sy-a)" = "finish" ] \
    && ok "K45s-b build-sync --commit --tag commits the sync and moves the tag onto it → finish" || { bad "K45s-b rc=$RC"; echo "$OUT"; }
ready_lane 9-46-sy-b && $SH integrate 9-46-sy-b >/dev/null || bad "K45s setup b"
mkdir -p "$TMP/hooks-fail"; printf '#!/bin/sh\necho "wrapper crashed" >&2\nexit 1\n' > "$TMP/hooks-fail/pre-commit"; chmod +x "$TMP/hooks-fail/pre-commit"
git config core.hooksPath "$TMP/hooks-fail"
OUT="$($HC build-sync 9-46-sy-b --commit --tag)"; RC=$?
git config --unset core.hooksPath
[ $RC -eq 1 ] && echo "$OUT" | grep -qx 'STATUS=halt' && echo "$OUT" | grep -qx 'TAG=not-created' && echo "$OUT" | grep -q '^COMMIT_OUTPUT=wrapper crashed' \
    && ! git rev-parse --verify --quiet harness/9-46-sy-b/done >/dev/null && $SH postmerge 9-46-sy-b | grep -qx 'DONE_TAG=none' \
    && [ "$(PM 9-46-sy-b)" != "finish" ] \
    && ok "K45s-c the commit fails → no done tag, postmerge does not say finish" || { bad "K45s-c rc=$RC"; echo "$OUT"; $SH postmerge 9-46-sy-b; }
OUT="$($HC build-sync 9-46-sy-b --commit --tag)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx "TAGGED=harness/9-46-sy-b/done $(git rev-parse HEAD)" && [ "$(PM 9-46-sy-b)" = "finish" ] \
    && [ -z "$(git status --porcelain)" ] \
    && ok "K45s-d run again: the staged sync is committed and tagged" || { bad "K45s-d rc=$RC"; echo "$OUT"; }
git tag -f harness/9-46-sy-b/done HEAD~1 >/dev/null   # the sync came after the tag
OUT="$($HC build-sync 9-46-sy-b --commit --tag)"; RC=$?
[ $RC -eq 2 ] && echo "$OUT" | grep -qx 'STATUS=skip' && [ "$(git rev-parse harness/9-46-sy-b/done)" = "$(git rev-parse HEAD)" ] \
    && echo "$OUT" | grep -q '^TAG_MOVED=harness/9-46-sy-b/done ' \
    && ok "K45s-e nothing left to sync: the early tag is moved onto the sync already in history" || { bad "K45s-e rc=$RC"; echo "$OUT"; }
for K in 9-45-sy-a 9-46-sy-b; do $SH mark $K --phase done >/dev/null; done

echo "== K45r: API rate limits (issue #45 §4)"
OUT="$(python3 - "$SCRIPTS" <<'PY2'
import datetime, sys
sys.path.insert(0, sys.argv[1])
import superh
at = datetime.datetime(2026, 11, 18, 2, 0, tzinfo=datetime.timezone.utc)
for t in ("You've hit your weekly limit · resets Nov 19, 1am (Asia/Singapore)",
          "API Error: Server is temporarily limiting requests (not your usage limit) · Rate limited. "
          "Retry after 2026-11-18 11:00:02 (Asia/Singapore)."):
    r = superh.rate_limit_info({"result": t, "is_error": True, "api_error_status": 429}, at)
    print(r["kind"], r["until"], r["parsed"])
print(superh.rate_limit_info({"result": "added rate limit middleware", "is_error": False}, at))
r = superh.rate_limit_info({"result": "API Error: something", "is_error": True, "api_error_status": 429}, at)
print(r["kind"], r["until"], r["parsed"])
PY2
)"
[ "$OUT" = "weekly 2026-11-18T17:00:00Z True
server 2026-11-18T03:00:02Z True
None
server 2026-11-18T03:00:00Z False" ] && ok "K45r-a both message formats parse (zoneinfo); no time → 1 hour; a story about rate limits is not one" \
    || { bad "K45r-a"; echo "$OUT"; }
add_stories 9-40-rl-a 9-41-rl-b 9-42-rl-c 9-43-rl-d 9-44-rl-e
git add -A >/dev/null; git commit -qm "fixture: rate limit stories"
FUT="$(python3 -c 'import datetime as d; print((d.datetime.now(d.timezone.utc) + d.timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S"))')"
WK="$(python3 -c 'import datetime as d; t = d.datetime.now(d.timezone.utc) + d.timedelta(days=2); print(t.strftime("%b %d, ") + str(int(t.strftime("%I"))) + t.strftime("%p").lower())')"
printf 'API Error: Server is temporarily limiting requests (not your usage limit) · Retry after %s (UTC).' "$FUT" > .fake-rate-9-40-rl-a
printf ratelimit > .fake-mode-9-40-rl-a
$SH prepare 9-40-rl-a >/dev/null
OUT="$($SH launch 9-40-rl-a)"
[ "$(echo "$OUT" | sed -n 's/^STAGE=//p')" = "rate_limited" ] && echo "$OUT" | grep -qx 'RATE_LIMIT=server' \
    && [ "$(lane_get 9-40-rl-a 'd["rate_limit_kind"]')" = "server" ] \
    && [ "$(lane_get 9-40-rl-a 'd["rate_limit_until"]')" = "$(echo "$FUT" | tr ' ' T)Z" ] \
    && ok "K45r-b a 429 result event → rate_limited (not failed), kind and reset time stored on the lane" || { bad "K45r-b"; echo "$OUT"; }
$SH board | grep -q '\[限流\] 9-40-rl-a  限流，.* 后可续跑' && ok "K45r-c board: 限流，<时间> 后可续跑" || { bad "K45r-c"; $SH board | head -20; }
T="$($SH tick)"
[ "$(echo "$T" | jget '"9-40-rl-a" in d["rate_limited"] and d["rate_retry"] == [] and not d["rate_hold"]')" = "True" ] \
    && [ "$(echo "$T" | jget '"9-41-rl-b" in d["launch"]')" = "True" ] \
    && ok "K45r-d one lane rate-limited holds nothing else back" || { bad "K45r-d"; echo "$T" | head -40; }
lane_edit 9-40-rl-a 'd["rate_limit_until"] = "2020-01-01T00:00:00Z"'
T="$($SH tick)"
[ "$(echo "$T" | jget 'd["rate_retry"]')" = "['9-40-rl-a']" ] && [ "$(echo "$T" | jget 'd["next_action"]')" = "rate-retry" ] \
    && ok "K45r-e its time has come → rate_retry, next_action=rate-retry" || { bad "K45r-e"; echo "$T" | jget 'd["next_action"]'; }
OUT="$($SH retry --rate-limited)"
echo "$OUT" | grep -qx 'LANE=9-40-rl-a' && [ "$(stage_of 9-40-rl-a)" = "queued" ] && [ "$(lane_get 9-40-rl-a 'd["rate_retries"]')" = "1" ] \
    && ok "K45r-f retry --rate-limited requeues it" || { bad "K45r-f"; echo "$OUT"; }
for K in 9-41-rl-b 9-42-rl-c; do
  printf "You've hit your weekly limit · resets %s (UTC)" "$WK" > ".fake-rate-$K"
  printf ratelimit > ".fake-mode-$K"
  $SH prepare $K >/dev/null && $SH launch $K >/dev/null
  sleep 1
done
T="$($SH tick)"
[ "$(echo "$T" | jget 'd["rate_hold"] and d["launch"] == [] and d["rate_limit"]["9-41-rl-b"]["kind"] == "weekly"')" = "True" ] \
    && [ "$(echo "$T" | jget '"9-40-rl-a" in d["queued"] and "9-44-rl-e" not in d["launch"]')" = "True" ] \
    && $SH board | grep -q '几路先后撞上账号用量上限' \
    && ok "K45r-g two weekly limits close together stop new lanes (a requeued lane still goes)" || { bad "K45r-g"; echo "$T" | head -50; }
OUT="$($SH rate-wait --timeout 0.5 --interval 0.1)"
echo "$OUT" | grep -qx 'STATUS=timeout' && echo "$OUT" | grep -q '最早 .* 可续跑' && ok "K45r-h rate-wait waits for the earliest reset time" || { bad "K45r-h"; echo "$OUT"; }
for K in 9-41-rl-b 9-42-rl-c; do lane_edit $K 'd["rate_limit_until"] = "2020-01-01T00:00:00Z"'; done
T="$($SH tick)"
[ "$(echo "$T" | jget 'd["rate_retry"]')" = "['9-41-rl-b']" ] && [ "$(echo "$T" | jget 'd["rate_probe"]')" = "['9-41-rl-b']" ] \
    && $SH rate-wait --timeout 5 --interval 0.1 | grep -qx 'RATE_RETRY=9-41-rl-b' \
    && ok "K45r-i weekly: only the first lane is tried, rate-wait returns for it" || { bad "K45r-i"; echo "$T" | jget 'd["rate_limit"]'; }
OUT="$($SH retry --rate-limited)"
T="$($SH tick)"
echo "$OUT" | grep -q '^RATE_PROBE=9-41-rl-b' && [ "$(echo "$T" | jget 'd["rate_retry"]')" = "[]" ] \
    && [ "$(echo "$T" | jget 'd["rate_probe_warmup"]')" = "['9-41-rl-b']" ] && [ "$(echo "$T" | jget 'd["rate_hold"]')" = "True" ] \
    && ok "K45r-j while the probe warms up the others and new lanes wait" || { bad "K45r-j"; echo "$OUT"; echo "$T" | head -30; }
rm -f .fake-mode-9-41-rl-b
$SH launch 9-41-rl-b >/dev/null
T="$($SH tick)"
[ "$(echo "$T" | jget 'd["rate_retry"]')" = "['9-42-rl-c']" ] && [ "$(echo "$T" | jget 'd["rate_hold"]')" = "False" ] \
    && ok "K45r-k the probe got through → the rest are released, new lanes go again" || { bad "K45r-k"; echo "$T" | head -40; }
# the launcher died: the limit is read from the stream log
$SH prepare 9-43-rl-d >/dev/null
lane_edit 9-43-rl-d 'd["phase"] = "launched"; d["attempts"] = 1'
python3 - "$LANES/9-43-rl-d.proc.json" "$TMP/rl.stream.jsonl" <<'PY2'
import json, sys
proc, log = sys.argv[1:3]
with open(log, "w") as f:
    f.write(json.dumps({"type": "system", "subtype": "init"}) + "\n")
    f.write(json.dumps({"type": "result", "is_error": True, "api_error_status": 429,
                        "result": "You've hit your weekly limit · resets Nov 19, 1am (Asia/Singapore)"}) + "\n")
json.dump({"key": "9-43-rl-d", "attempt": 1, "pid": 999999, "pid_start": "x", "exit_code": None, "log": log}, open(proc, "w"))
PY2
[ "$(stage_of 9-43-rl-d)" = "rate_limited" ] && ok "K45r-l launcher gone: the 429 in the stream log still reads as rate_limited" || bad "K45r-l $(stage_of 9-43-rl-d)"
for K in 9-40-rl-a 9-41-rl-b 9-42-rl-c 9-43-rl-d; do $SH abandon $K --yes >/dev/null; rm -f ".fake-mode-$K" ".fake-rate-$K"; done

echo "== K47: Chinese story keys (issue #47)"
K=9-38-关于页; WT="$TMP/wt/$K"
add_stories "$K"
git add -A >/dev/null; git commit -qm "fixture: a story key in Chinese"
$SH prepare "$K" >/dev/null || bad "K47 prepare"
lane_edit "$K" 'd["phase"] = "launched"; d["attempts"] = 1'
git -C "$WT" tag "harness/$K/start"
blocked_spec "$WT" "$K"
git -C "$WT" status --porcelain | grep -q '\\345' && ok "K47a plain git status quotes the spec path (what reopen used to see)" || bad "K47a"
OUT="$(cd "$WT" && $SH reopen "$K" --kind transient --why "验证命令超时，重跑一次" --status in-progress)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx "SPEC=$ART/spec-$K.md" && echo "$OUT" | grep -qx 'SPEC_STATUS=in-progress' \
    && git -C "$WT" log --format=%s | grep -qx "docs($K): record bmad-build-auto halt" \
    && ok "K47b reopen recognises the spec of a Chinese key and commits it" || { bad "K47b rc=$RC"; echo "$OUT"; }
OUT="$(python3 - "$SCRIPTS" <<'PY2'
import sys
sys.path.insert(0, sys.argv[1])
import superh
print(superh._porcelain_path('?? "_bmad-output/spec-2-8-about-\\351\\241\\265.md"'))
print(superh._porcelain_path('R  "a\\tb.md" -> "\\351\\241\\265.md"'))
print(superh._porcelain_path(' M src/plain.txt'))
PY2
)"
[ "$OUT" = "_bmad-output/spec-2-8-about-页.md
页.md
src/plain.txt" ] && ok "K47c _porcelain_path still undoes C quoting it is handed" || { bad "K47c"; echo "$OUT"; }
$SH abandon "$K" --yes >/dev/null
cfg_set max_slots 2
echo "== K45: merge verification, commits the rebase changed, integrate hook (issue #45)"
add_stories 45-1-vw-a 45-2-vw-b 45-3-vw-c 45-4-rc-a 45-5-rc-b 45-6-hk-a 45-7-hk-b
python3 - "$ART/sprint-status.yaml" <<'PY2'
import sys
p = sys.argv[1]
t = open(p, encoding="utf-8").read()
t = t.replace("development_status:\n", "development_status:\n  epic-45-retrospective: optional\n", 1)
open(p, "w", encoding="utf-8").write(t)
PY2
git add -A >/dev/null; git commit -qm "fixture: issue 45 stories"
cfg_set verify_command "'echo \"verify ran in \$SUPERH_KEY\" >> $TMP/k45-verify.log'"
# 1: verify_when=always runs verify_command for a lane that was not rebased
cfg_set verify_when always
ready_lane 45-1-vw-a || bad "K45 setup 45-1-vw-a"
OUT="$($SH integrate 45-1-vw-a)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx 'VERIFY_REASON=always' && echo "$OUT" | grep -qx 'VERIFY=passed' \
    && grep -qx 'verify ran in 45-1-vw-a' "$TMP/k45-verify.log" \
    && ok "K45a verify_when: always runs verify_command on a lane that was not rebased" || { bad "K45a rc=$RC"; echo "$OUT"; }
cfg_set verify_when rebased
# 1: the worker says B1's verification did not finish
ready_lane 45-2-vw-b || bad "K45 setup 45-2-vw-b"
(cd "$TMP/wt/45-2-vw-b" && $SH report 45-2-vw-b --status ready --summary "built ok" --verify incomplete \
    --note "gateway integration tests not run (disk)") >/dev/null
$SH board > "$TMP/board.out"
grep -q '45-2-vw-b  built ok（验证没跑完：gateway integration tests not run (disk)）' "$TMP/board.out" \
    && ok "K45b board marks a ready lane whose worker did not finish verification" || { bad "K45b"; cat "$TMP/board.out"; }
SPRINT_BEFORE="$(git rev-parse HEAD)"
cfg_set verify_command "'echo gateway test failed >&2; exit 1'"
OUT="$($SH integrate 45-2-vw-b)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -qx 'VERIFY_REASON=worker-incomplete' && echo "$OUT" | grep -qx 'HOLD_KIND=verify' \
    && [ "$(git rev-parse HEAD)" = "$SPRINT_BEFORE" ] && [ "$(lane_get 45-2-vw-b 'd.get("rebased")')" = "False" ] \
    && ok "K45c verification incomplete: verify_command runs without a rebase, a failure holds the lane" || { bad "K45c rc=$RC"; echo "$OUT"; }
cfg_set verify_command "'echo \"verify ran in \$SUPERH_KEY\" >> $TMP/k45-verify.log'"
OUT="$($SH integrate 45-2-vw-b)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx 'VERIFY=passed' && grep -qx 'verify ran in 45-2-vw-b' "$TMP/k45-verify.log" \
    && ok "K45d once verify_command passes the lane merges" || { bad "K45d rc=$RC"; echo "$OUT"; }
# ...and without a verify_command: a WARN line and the board until the epic retro
cfg_set verify_command "''"
ready_lane 45-3-vw-c || bad "K45 setup 45-3-vw-c"
(cd "$TMP/wt/45-3-vw-c" && $SH report 45-3-vw-c --status ready --summary "built ok" --verify incomplete --note "e2e skipped") >/dev/null
OUT="$($SH integrate 45-3-vw-c)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx 'VERIFY=skipped-unset' && echo "$OUT" | grep -q '^WARN=worker 回报 B1 的验证没跑完（e2e skipped），parallel.yaml 没配 verify_command' \
    && $SH board > "$TMP/board.out" && grep -q '45-3-vw-c  worker 说 B1 的验证没跑完（e2e skipped）；没配 verify_command，合流时没有补跑' "$TMP/board.out" \
    && ok "K45e no verify_command: WARN, and the board keeps the lane listed until the retro" || { bad "K45e rc=$RC"; echo "$OUT"; $SH board; }
# 2: a conflict resolved inside the rebase changes the rewritten story commit
echo conflict > .fake-mode-45-4-rc-a
$SH prepare 45-4-rc-a >/dev/null; $SH prepare 45-5-rc-b >/dev/null
printf 'sprint edit 45\n' > src/shared.txt && git commit -qam "hotfix 45 on sprint"
$SH launch 45-4-rc-a >/dev/null; $SH launch 45-5-rc-b >/dev/null
OLD_FEAT="$(git rev-parse story/45-4-rc-a)"
OUT="$($SH integrate 45-4-rc-a)"; RC=$?
[ $RC -eq 3 ] || { bad "K45 setup conflict rc=$RC"; echo "$OUT"; }
WT="$TMP/wt/45-4-rc-a"
printf 'sprint edit 45\nshared line from 45-4-rc-a, resolved\n' > "$WT/src/shared.txt"
git -C "$WT" add src/shared.txt
cfg_set rebase_commit_check_command "'echo \"\$SUPERH_COMMIT \$PWD \$SUPERH_COMMIT_FILES\" > $TMP/k45-rc.log; grep -q resolved src/shared.txt && exit 4'"
SPRINT_BEFORE="$(git rev-parse HEAD)"
OUT="$($SH integrate 45-4-rc-a)"; RC=$?
NEW_FEAT="$(git rev-parse story/45-4-rc-a)"
[ $RC -eq 1 ] && echo "$OUT" | grep -qx 'REBASE_CHANGED=1' \
    && echo "$OUT" | grep -qx "REBASE_CHANGED_COMMIT=${OLD_FEAT:0:12} → ${NEW_FEAT:0:12} feat(45-4-rc-a): implement" \
    && echo "$OUT" | grep -qx 'HOLD_KIND=rebase_check' && echo "$OUT" | grep -qx "REBASE_CHECK_COMMIT=$NEW_FEAT" \
    && [ "$(git rev-parse HEAD)" = "$SPRINT_BEFORE" ] \
    && ok "K45f the rebase changed the story commit: REBASE_CHANGED=1, rebase_commit_check_command fails → held, sprint untouched" || { bad "K45f rc=$RC"; echo "$OUT"; }
read -r C_SHA C_DIR _ < "$TMP/k45-rc.log"
[ "$C_SHA" = "$NEW_FEAT" ] && [ "$C_DIR" = "$TMP/wt/.rebase-check-45-4-rc-a" ] && [ ! -e "$C_DIR" ] && grep -qx 'src/shared.txt' "$TMP/k45-rc.log" \
    && ! git worktree list | grep -q rebase-check \
    && ok "K45g the check runs in a detached temporary worktree at that commit, removed afterwards" || { bad "K45g"; cat "$TMP/k45-rc.log"; git worktree list; }
$SH tick | jget 'd["attention"]' | grep -q 'accept-rebase-check' && ok "K45h takeover hint names --accept-rebase-check" || { bad "K45h"; $SH tick | jget 'd["attention"]'; }
OUT="$($SH integrate 45-4-rc-a --accept-rebase-check)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx "REBASE_CHECK=${NEW_FEAT:0:12} accepted" \
    && grep -q "| ${OLD_FEAT:0:12} | ${NEW_FEAT:0:12} | feat(45-4-rc-a): implement | 变了：src/shared.txt.*；解过冲突 |" "$ART/spec-45-4-rc-a.md" \
    && grep -q '其中 1 个提交在 rebase 时内容变了' "$ART/spec-45-4-rc-a.md" \
    && ok "K45i --accept-rebase-check merges; the spec's hash table marks the changed commit" || { bad "K45i rc=$RC"; echo "$OUT"; tail -8 "$ART/spec-45-4-rc-a.md"; }
$SH board > "$TMP/board.out"; grep -q '45-4-rc-a  rebase 时改了 1 个提交' "$TMP/board.out" && ok "K45j board: 'rebase changed 1 commit' until the retro" || { bad "K45j"; $SH board; }
# a clean rebase (only the ledgers integrate resolves itself conflict) changes nothing
OUT="$($SH integrate 45-5-rc-b)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx 'REBASE_CHANGED=0' && echo "$OUT" | grep -q '^NOTE=auto-resolved' \
    && ! grep -q '其中 .* 个提交在 rebase 时内容变了' "$ART/spec-45-5-rc-b.md" \
    && grep -q 'feat(45-5-rc-b): implement | 账本自动合并：_bmad-output/' "$ART/spec-45-5-rc-b.md" \
    && ok "K45k rebased with only ledger conflicts: REBASE_CHANGED=0, the table names the ledger files (issue #52)" || { bad "K45k rc=$RC"; echo "$OUT"; }
cfg_drop rebase_commit_check_command
rm -f .fake-mode-45-4-rc-a
# 5: integrate_hook_command, also for a lane that is not rebased
ready_lane 45-6-hk-a || bad "K45 setup 45-6-hk-a"
cfg_set verify_command "'echo \"verify ran in \$SUPERH_KEY\" >> $TMP/k45-verify.log'"
cfg_set integrate_hook_command "'printf \"%s %s %s %s\\n\" \"\$SUPERH_KEY\" \"\$SUPERH_SPRINT_HEAD\" \"\$SUPERH_LANE_BASE\" \"\$SUPERH_REBASED\" > $TMP/k45-hook.log; mkdir -p docs; echo \"IM-001 from \$SUPERH_KEY\" >> docs/ids.txt'"
SPRINT_BEFORE="$(git rev-parse HEAD)"
OUT="$($SH integrate 45-6-hk-a)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx 'INTEGRATE_HOOK=changed' && echo "$OUT" | grep -qx 'VERIFY_REASON=hook-changed' \
    && [ "$(git log -1 --format=%s HEAD)" = "chore(45-6-hk-a): integrate hook" ] && grep -qx 'IM-001 from 45-6-hk-a' docs/ids.txt \
    && [ "$(cat "$TMP/k45-hook.log")" = "45-6-hk-a $SPRINT_BEFORE $SPRINT_BEFORE 0" ] \
    && ok "K45l integrate_hook_command runs on a lane that was not rebased; its change is a commit; verify_command runs" || { bad "K45l rc=$RC"; echo "$OUT"; cat "$TMP/k45-hook.log"; }
ready_lane 45-7-hk-b || bad "K45 setup 45-7-hk-b"
BEFORE="$(git rev-parse story/45-7-hk-b)"
cfg_set integrate_hook_command "'echo half > half.txt; echo IM numbers clash >&2; exit 2'"
SPRINT_BEFORE="$(git rev-parse HEAD)"
OUT="$($SH integrate 45-7-hk-b)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -qx 'INTEGRATE_HOOK=failed' && echo "$OUT" | grep -qx 'HOLD_KIND=hook' && echo "$OUT" | grep -q 'IM numbers clash' \
    && [ "$(git rev-parse story/45-7-hk-b)" = "$BEFORE" ] && [ -z "$(git -C "$TMP/wt/45-7-hk-b" status --porcelain -uall)" ] \
    && [ "$(git rev-parse HEAD)" = "$SPRINT_BEFORE" ] \
    && ok "K45m the hook fails → held (hook), lane back to before the hook, sprint untouched" || { bad "K45m rc=$RC"; echo "$OUT"; }
cfg_set integrate_hook_command "'true'"
OUT="$($SH integrate 45-7-hk-b)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx 'INTEGRATE_HOOK=ok' \
    && ok "K45n after the fix a manual integrate merges (hook changed nothing → ok)" || { bad "K45n rc=$RC"; echo "$OUT"; }
cfg_drop integrate_hook_command
cfg_set verify_command "''"
# 1: epic_verify_command, once per epic between the last close-out and the retro
cp "$ART/sprint-status.yaml" "$TMP/sprint-status.k45"
cat > "$ART/sprint-status.yaml" <<'EOF'
development_status:
  epic-45: in-progress
  45-1-vw-a: done
  45-2-vw-b: done
  45-3-vw-c: done
  45-4-rc-a: done
  45-5-rc-b: done
  45-6-hk-a: done
  45-7-hk-b: done
  epic-45-retrospective: optional
EOF
for K in 45-1-vw-a 45-2-vw-b 45-3-vw-c 45-4-rc-a 45-5-rc-b 45-6-hk-a 45-7-hk-b; do lane_edit $K 'd["phase"] = "done"'; done
[ "$($SH tick | jget 'd["next_action"]')" = "retro" ] && ok "K45o without epic_verify_command the retro comes straight away" || { bad "K45o"; $SH tick; }
cfg_set epic_verify_command "'echo \"epic \$SUPERH_EPIC: \$SUPERH_EPIC_KEYS\" | tr \"\\n\" \" \"; echo; echo 3 tests failed; exit 1'"
T="$($SH tick)"
[ "$(echo "$T" | jget 'd["next_action"]')" = "epic-verify" ] && [ "$(echo "$T" | jget 'd["epic_verify"]["due"]')" = "[45]" ] \
    && ok "K45p with epic_verify_command tick hands out epic-verify before the retro" || { bad "K45p"; echo "$T" | head -20; }
OUT="$($SH epic-verify 45)"; RC=$?
EVF="$(echo "$OUT" | sed -n 's/^EPIC_VERIFY_FILE=//p')"
[ $RC -eq 0 ] && echo "$OUT" | grep -qx 'EPIC_VERIFY=failed' && echo "$OUT" | grep -q '^WARN=epic 45 的 epic_verify_command 没通过' \
    && grep -q '3 tests failed' "$EVF" && grep -q 'epic 45: 45-1-vw-a' "$EVF" \
    && grep -q '| 45-3-vw-c | skipped-unset | 没跑完：e2e skipped |' "$EVF" && grep -q "| 45-4-rc-a | .* | ${NEW_FEAT:0:12} |" "$EVF" \
    && grep -q '| 45-6-hk-a | passed | 跑完 | 无 | 改了 lane |' "$EVF" \
    && ok "K45q epic-verify: a failure doesn't halt; the file has the output and each lane's merge record" || { bad "K45q rc=$RC"; echo "$OUT"; cat "$EVF"; }
$SH board > "$TMP/board.out"
[ "$($SH tick | jget 'd["next_action"]')" = "retro" ] && grep -q "epic 45  epic_verify_command failed（exit=1），结果在 $EVF" "$TMP/board.out" \
    && ok "K45r then tick gives the retro; the board shows the failed epic verification" || { bad "K45r"; $SH board; }
OUT="$($SH epic-verify 45)"
echo "$OUT" | grep -qx 'STATUS=skip' && echo "$OUT" | grep -qx "EPIC_VERIFY_FILE=$EVF" \
    && ok "K45s a second epic-verify only prints the result file" || { bad "K45s"; echo "$OUT"; }
cfg_drop epic_verify_command
OUT="$($SH epic-verify 46 --notes-only)"
echo "$OUT" | grep -qx 'EPIC_VERIFY=skipped-unset' && grep -q '没配 epic_verify_command' "$(echo "$OUT" | sed -n 's/^EPIC_VERIFY_FILE=//p')" \
    && ok "K45t --notes-only / no command: the file only has the lanes' merge records" || { bad "K45t"; echo "$OUT"; }
{ [ ! -f "$PLUGIN_DIR/commands/run.md" ] || grep -q 'SH epic-verify <N> --notes-only' "$PLUGIN_DIR/commands/run.md"; } && grep -q 'epic-verify/epic-' "$PLUGIN_DIR/prompt-suffixes/bmad-retrospective-suffix.md" \
    && grep -q -- '--verify incomplete' "$PLUGIN_DIR/prompts/worker.md" \
    && ok "K45u run.md, the retro suffix and the worker prompt describe it" || bad "K45u"
cp "$TMP/sprint-status.k45" "$ART/sprint-status.yaml"
echo "== K44: codex skipped and not caught up (issue #44)"
add_stories 9-81-cx-a 9-82-cx-b 9-83-cx-r
python3 .claude/harness/scripts/sprint-status.py set 9-81-cx-a done >/dev/null
python3 .claude/harness/scripts/sprint-status.py set 9-82-cx-b done >/dev/null
git add -A >/dev/null; git commit -qm "fixture: codex-skipped stories"
printf '{"key":"9-81-cx-a","reason":"timeout","skipped_at":"2026-11-20T10:10:00Z"}\n' > "$ART/9-81-cx-a.codex-skipped.json"
printf '{"key":"9-82-cx-b","reason":"stalled","skipped_at":"2026-11-20T16:17:00Z"}\n' > "$ART/9-82-cx-b.codex-skipped.json"
T="$($SH tick)"
[ "$(echo "$T" | jget '[i["reason"] for i in d["codex_skipped"]["items"] if i["key"].startswith("9-8")]')" = "['timeout', 'stalled']" ] \
    && [ "$(echo "$T" | jget '[c["pairs"] for c in d["codex_skipped"]["consecutive"] if c["epic"] == 9]')" = "[[['9-81-cx-a', '9-82-cx-b']]]" ] \
    && ok "K44a tick lists the unresolved markers and the two neighbours both skipped" || { bad "K44a"; echo "$T" | jget 'd["codex_skipped"]'; }
$SH board > "$TMP/board44.out"
sed -n '/^需要你处理：/,/^[^ ]/p' "$TMP/board44.out" | grep -q '\[codex 未补跑\] 9-81-cx-a  reason=timeout  skipped_at=2026-11-20T10:10:00Z' \
    && grep -q '补跑：/super-harness:codex-catchup' "$TMP/board44.out" && grep -q 'epic 9 连续两条被跳过（9-81-cx-a+9-82-cx-b）' "$TMP/board44.out" \
    && ok "K44b board lists them under 需要你处理" || { bad "K44b"; cat "$TMP/board44.out"; }
rm -f "$ART/9-81-cx-a.codex-skipped.json" "$ART/9-82-cx-b.codex-skipped.json"
! $SH board | grep -q '9-81-cx-a' && ok "K44c caught up → gone from the board" || bad "K44c"
K=9-83-cx-r
$SH prepare $K >/dev/null
lane_edit $K 'd["phase"] = "launched"; d["attempts"] = 1'
OUT="$(SUPERH_ATTEMPT=1 $SH report $K --status ready --summary "built" --codex-skip-reason timeout)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -qx 'STATUS=error' && echo "$OUT" | grep -q "B3 follow-up review 必跑" \
    && [ ! -f "$LANES/$K.result.json" ] && ok "K44d ready with a codex skip but no followup tag is refused" || { bad "K44d rc=$RC"; echo "$OUT"; }
git tag "harness/$K/followup"
OUT="$(SUPERH_ATTEMPT=1 $SH report $K --status ready --summary "built" --codex-skip-reason timeout)"; RC=$?
[ $RC -eq 0 ] && [ "$(jget 'd["codex_skip_reason"]' < "$LANES/$K.result.json")" = timeout ] \
    && ok "K44e with the followup tag the report goes through" || { bad "K44e rc=$RC"; echo "$OUT"; }
OUT="$(SUPERH_ATTEMPT=1 $SH report $K --status blocked --summary "halt" --codex-skip-reason timeout)"; RC=$?
[ $RC -eq 0 ] && ok "K44f blocked reports are not gated" || bad "K44f rc=$RC"
$SH abandon $K --yes >/dev/null
K=9-84-cx-old
add_stories $K
git add -A >/dev/null; git commit -qm "fixture: lane merged by a pre-0.5.6 worker"
ready_lane $K && $SH integrate $K >/dev/null || bad "K44g setup"
SPEC44="$(ls "$ART"/spec-$K*.md 2>/dev/null | head -1)"
printf '\n## Review Triage Log\n\n### 2026-11-20 Review pass\n\n- codex-cross-model: SKIPPED — timed out after 580s\n' >> "$SPEC44"
mkdir -p _bmad/custom
printf '[[workflow.review_layers]]\nid = "codex-cross-model"\nname = "Codex"\ninstruction = "run codex"\n' > _bmad/custom/bmad-build-auto.toml
git add -A >/dev/null; git commit -qm "fixture: codex inside bmad-build-auto, layer skipped, no follow-up"
OUT="$($SH postmerge $K)"
echo "$OUT" | grep -qx 'NEXT=sync' && echo "$OUT" | grep -qx 'HARNESS_STATE=followup' && echo "$OUT" | grep -q '^WARN=.*没有做 follow-up review' \
    && ok "K44g a lane merged without the now-mandatory follow-up is closed out with a WARN, not halted" || { bad "K44g"; echo "$OUT"; }
$SH mark $K --phase done >/dev/null 2>&1
git rm -rq _bmad/custom && git commit -qm "fixture: drop the codex layer" >/dev/null
echo "== K42: a worker that exits with the spec mid-way and work left uncommitted (issue #42)"
add_stories 9-56-mid
git add -A >/dev/null; git commit -qm "fixture: mid-spec story"
echo silent > .fake-mode-9-56-mid
$SH prepare 9-56-mid >/dev/null || bad "K42 setup"
WT="$TMP/wt/9-56-mid"
# what a worker leaves when it ends its turn while its build agent is still implementing
printf -- '---\nstatus: in-progress\n---\n# spec 9-56-mid\n' > "$WT/$ART/spec-9-56-mid.md"
printf 'half\n' > "$WT/src/9-56-mid.txt"
$SH launch 9-56-mid > "$TMP/k42.out"
grep -qx 'STAGE=failed' "$TMP/k42.out" && grep -qx 'EXIT_STATE=spec_status=in-progress dirty=2' "$TMP/k42.out" \
    && grep -q '^DETAIL=worker 退出时 spec 还是 in-progress、工作区有 2 个未提交的改动.*issue #42.*retry 会按 harness-state 续作' "$TMP/k42.out" \
    && [ "$(lane_get 9-56-mid 'd["phase"]')" = "launched" ] \
    && ok "K42a launch says the worker left with the spec in-progress and a dirty tree" || { bad "K42a"; cat "$TMP/k42.out"; }
B="$($SH board)"
echo "$B" | grep -q '9-56-mid.*spec 还是 in-progress' && ok "K42b the board shows the same detail" || { bad "K42b"; echo "$B" | grep 9-56-mid; }
OUT="$($SH retry 9-56-mid)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -q '^WARN=worktree 有未提交的改动，这一路已有 spec' && [ -f "$WT/src/9-56-mid.txt" ] \
    && ok "K42c retry keeps the half-done work (a spec exists) and requeues" || { bad "K42c rc=$RC"; echo "$OUT"; }
$SH abandon 9-56-mid --yes >/dev/null
rm -f .fake-mode-9-56-mid
grep -qx 'EXIT_STATE=spec_status=- dirty=2' "$TMP/bg.out" && grep -q '^DETAIL=worker 启动了后台子 agent，' "$TMP/bg.out" \
    && ok "K42d no spec yet → EXIT_STATE says so, the issue #16 wording stays" || { bad "K42d"; cat "$TMP/bg.out"; }

echo "== K43: flaky notes the pipeline's own concurrent commands (issue #43)"
noproc() { [ ! -d "${SUPERH_PROC_ROOT:-/proc}/self" ]; }   # macOS: only build-slot holders are recorded, not other commands
add_stories 9-57-cc
git add -A >/dev/null; git commit -qm "fixture: concurrent story"
ready_lane 9-57-cc || bad "K43 setup"
WT="$TMP/wt/9-57-cc"
# a heavy command in the lane worktree (burns > 1s of CPU, then idles) and a light one in the main worktree
( cd "$WT" && exec python3 -c '# fake-go-test-all
import sys, time
t = time.process_time()
while time.process_time() - t < 1.3: pass
open(sys.argv[1], "w").close(); time.sleep(120)' "$TMP/k43-burned" ) & HP=$!
( exec python3 -c 'import time; time.sleep(120)' fake-light-main ) & LP=$!
wait_for 30 test -f "$TMP/k43-burned" || bad "K43 setup: the heavy process never burned its CPU"
cfg_set build_slots 1
( cd "$WT" && exec $SH build-slot --key 9-57-cc -- sh -c "echo held > $TMP/k43-slot; while [ ! -f $TMP/k43-go ]; do sleep 0.1; done" ) & SP=$!
wait_for 20 test -f "$TMP/k43-slot" || bad "K43 setup: build-slot holder never ran"
OUT="$(cd "$WT" && $SH flaky --test 'TestBodyCapTruncates' --excerpt 'context deadline exceeded')"
{ noproc || echo "$OUT" | grep -q '^CONCURRENT=9-57-cc: python3 -c # fake-go-test-all import sys, time .*（CPU [0-9.]*s）$'; } \
    && echo "$OUT" | grep -q '^CONCURRENT=9-57-cc: sh -c .echo held.*（编译令牌）$' \
    && ! echo "$OUT" | grep -q 'fake-light-main' && ! echo "$OUT" | grep -q '^CONCURRENT=.*superh.py' \
    && ok "K43a flaky lists the heavy command in the lane and the build-slot holder, not idle or own processes" \
    || { bad "K43a"; echo "$OUT"; }
touch "$TMP/k43-go"; wait $SP
cfg_set build_slots 0
python3 - "$LANES/../flaky.json" "$(noproc && echo no)" <<'PY' && ok "K43b flaky.json keeps them in the record's concurrent field" || bad "K43b"
import json, sys
it = [i for i in json.load(open(sys.argv[1]))["items"] if i["key"] == "9-57-cc"][-1]
c = it["concurrent"]
assert sys.argv[2] or any("fake-go-test-all" in x["cmd"] and x["where"] == "9-57-cc" and x["cpu_s"] >= 1 for x in c), c
assert any(x.get("build_slot") == 0 for x in c), c
PY
OUT="$($SH integrate 9-57-cc)"; RC=$?
SPEC_TXT="$(git show "HEAD:$ART/spec-9-57-cc.md")"
[ $RC -eq 0 ] && echo "$SPEC_TXT" | grep -q '| 时间 | 用例 | load average（1/5/15 分钟） | CPU | 本流水线同时在跑 | 失败输出摘录 |' \
    && { noproc && F='' || F='; .*9-57-cc: python3 -c # fake-go-test-all .*（CPU [0-9.]*s）'; echo "$SPEC_TXT" | grep -q "TestBodyCapTruncates.*（编译令牌）$F | context deadline exceeded |$"; } \
    && ok "K43c the spec's load-flake table gets a column for them" || { bad "K43c rc=$RC"; echo "$OUT"; echo "$SPEC_TXT" | tail -5; }
lane_edit 9-57-cc 'd["phase"] = "done"'
kill $HP $LP 2>/dev/null; wait $HP $LP 2>/dev/null
mkdir -p "$TMP/noproc"
OUT="$(SUPERH_PROC_ROOT="$TMP/noproc" $SH flaky 9-57-cc --test 'TestNoProc')"
echo "$OUT" | grep -q '^CONCURRENT=unavailable' \
    && [ "$(python3 -c 'import json,sys; print([i for i in json.load(open(sys.argv[1]))["items"] if i["test"]=="TestNoProc"][0]["concurrent"])' "$LANES/../flaky.json")" = "None" ] \
    && ok "K43d no /proc (macOS) → concurrent left empty" || { bad "K43d"; echo "$OUT"; }
$SH flaky --list | grep -q 'TestBodyCapTruncates.*同时在跑：9-57-cc: ' && ok "K43e flaky --list shows them" || { bad "K43e"; $SH flaky --list | tail -3; }
echo "== K40: submodule update over a local-path url, failures on the lane, workers keep off the mainline (issue #40)"
add_stories 9-50-up-a 9-51-up-b
git add -A >/dev/null; git commit -qm "fixture: submodule url stories"
OUT="$($SH start-run)"
DOC="$($SH doctor)"
echo "$OUT" | grep -q '^WARN=仓库有子模块（vendor/up），parallel.yaml 没配 submodules' && echo "$DOC" | grep -q '^WARN=仓库有子模块（vendor/up）' \
    && ok "K40a .gitmodules without a submodules config → start-run and doctor warn" || { bad "K40a"; echo "$OUT"; }
# the lane's submodule commit is only in the url repository (a local path); the lane has no checkout to borrow from
echo subpush > .fake-mode-9-50-up-a
ready_lane 9-50-up-a || bad "K40 setup 9-50-up-a"
OUT="$(GIT_CONFIG_GLOBAL=/dev/null $SH integrate 9-50-up-a)"; RC=$?
G="$(git rev-parse HEAD:vendor/up)"
[ $RC -eq 0 ] && echo "$OUT" | grep -qx "SUBMODULE_UPDATED=vendor/up ${G:0:12}" && [ "$(git -C vendor/up rev-parse HEAD)" = "$G" ] \
    && [ -z "$(git status --porcelain)" ] && ! echo "$OUT" | grep -q "transport 'file' not allowed" \
    && ok "K40b submodule update fetches from a local-path url (file transport allowed for that command only)" || { bad "K40b rc=$RC"; echo "$OUT"; git status --short; }
[ -z "$(git config --get protocol.file.allow)" ] && ok "K40c the repository's git config is not changed" || bad "K40c"
# the commit never reaches the url repository: update fails, the failure stays on the lane
echo subpush > .fake-mode-9-51-up-b; touch .fake-nopush-9-51-up-b
ready_lane 9-51-up-b || bad "K40 setup 9-51-up-b"
OUT="$($SH integrate 9-51-up-b)"; RC=$?
G2="$(git rev-parse HEAD:vendor/up)"
[ $RC -eq 0 ] && echo "$OUT" | grep -q '^WARN=git submodule update -- vendor/up 失败' && [ "$(lane_get 9-51-up-b 'd["submodule_warn"][0]["kind"]')" = update ] \
    && ok "K40d a failed submodule update is a WARN kept on the lane" || { bad "K40d rc=$RC"; echo "$OUT"; }
T="$($SH tick)"
[ "$(echo "$T" | jget 'd["submodule_warn"][0]["key"]')" = 9-51-up-b ] \
    && [ "$(echo "$T" | jget '[a["takeover"] for a in d["attention"] if a["stage"] == "submodule-warn"][0].endswith("submodule-update")')" = True ] \
    && $SH board | grep -q '子模块合流后没做完的步骤' \
    && ok "K40e tick (submodule_warn, attention) and the board show it" || { bad "K40e"; echo "$T" | grep -A8 submodule_warn; }
OUT="$($SH postmerge 9-51-up-b)"
echo "$OUT" | grep -qx 'NEXT=submodule-update' && echo "$OUT" | grep -q "^SUBMODULE_STALE=vendor/up ${G:0:12} ${G2:0:12}$" \
    && echo "$OUT" | grep -q '^FIX=.*submodule-update$' && echo "$OUT" | grep -q '^REASON=主 worktree 里子模块的检出' \
    && ok "K40f postmerge: checkout behind the gitlink → NEXT=submodule-update with REASON and FIX" || { bad "K40f"; echo "$OUT"; }
OUT="$($SH submodule-update)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -qx 'STATUS=halt' && ok "K40g submodule-update halts while the commit is nowhere to be found" || { bad "K40g rc=$RC"; echo "$OUT"; }
git -C "$TMP/upclone-9-51-up-b" push -q "$TMP/upstream" "HEAD:refs/heads/side-9-51-up-b"
OUT="$($SH submodule-update)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -q "^SUBMODULE_UPDATED=vendor/up .* → ${G2:0:12}$" && [ -z "$(git status --porcelain)" ] \
    && [ "$(PM 9-51-up-b)" != submodule-update ] && [ "$($SH tick | jget 'd["submodule_warn"]')" = "[]" ] \
    && [ "$(lane_get 9-51-up-b '"submodule_warn" in d')" = False ] \
    && ok "K40h once the commit is reachable, submodule-update fixes the checkout and clears the warning" || { bad "K40h rc=$RC"; echo "$OUT"; }
P="$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import superh; c=superh.Ctx(); print(superh.render_worker_prompt(c, c.lane("9-51-up-b"), 1))' "$SCRIPTS")"
echo "$P" | grep -q '不要快进、合并或推送子模块的共享主线' && echo "$P" | grep -q 'parallel.yaml 没有列出，本路分支用 `story/9-51-up-b`' \
    && ok "K40i worker prompt: commit only to the lane's own submodule branch, never the mainline" || { bad "K40i"; echo "$P" | grep -n -A3 '子模块'; }
S_LANE="$(SUPERH_WORKTREE=/x python3 .claude/harness/scripts/harness-prompt-suffix.py build 2>/dev/null)"
S_INL="$(env -u SUPERH_WORKTREE python3 .claude/harness/scripts/harness-prompt-suffix.py build 2>/dev/null)"
S4="$(env -u SUPERH_WORKTREE python3 .claude/harness/scripts/harness-prompt-suffix.py 4 2>/dev/null)"
echo "$S_LANE" | grep -q '子模块主线由 super-harness integrate 合流时前移' && ! echo "$S_LANE" | grep -q 'submodule-advance' \
    && echo "$S_INL" | grep -q 'B4 build-sync 之后用 `superh.py submodule-advance` 前移' && echo "$S_INL" | grep -q '不要判成 finding' \
    && echo "$S4" | grep -q 'SUBMODULE_DIRTY=' \
    && ok "K40j build suffix states the rule per mode (lane: integrate; run-inline: main agent after B4), stage 4 names SUBMODULE_DIRTY" \
    || { bad "K40j"; echo "$S_INL" | grep -n '子模块'; }
for K in 9-50-up-a 9-51-up-b; do lane_edit $K 'd["phase"] = "done"'; rm -f .fake-mode-$K .fake-nopush-$K; done

echo "== K41: submodules — lane source, push, sequences inside, branch prefix, run-inline advance (issue #41)"
git -C "$TMP/upstream" checkout -q --detach   # a non-bare url repository that accepts pushes to main
cat >> .claude/harness/parallel.yaml <<'EOF2'
submodules:
  vendor/up:
    branch: main
    push: origin
    branch_prefix: 'up/story-'
sequences:
  upmig: 'vendor/up/db/*.sql'
EOF2
OUT="$(python3 - "$SCRIPTS" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import superh
c = superh.Ctx()
print(c.config["submodules"], c.config["submodule_opts"]["vendor/up"])
import tempfile, os
f = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False); f.write("submodules:\n  a/b: {branch: dev, push: up}\n  c: main\n"); f.close()
cfg = superh.load_config(superh.Path(f.name)); os.unlink(f.name)
print(cfg["submodules"], cfg["submodule_opts"]["a/b"]["push"], cfg["submodule_opts"]["c"]["branch_prefix"] or "-")
PY
)"
[ "$OUT" = "{'vendor/up': 'main'} {'branch': 'main', 'push': 'origin', 'branch_prefix': 'up/story-'}
{'a/b': 'dev', 'c': 'main'} up -" ] && ok "K41a submodules: block map, flow map and the 0.5.5 string form" || { bad "K41a"; echo "$OUT"; }
add_stories 9-52-sg-a 9-53-sg-b
git add -A >/dev/null; git commit -qm "fixture: sequences in the submodule"
echo submig > .fake-mode-9-52-sg-a; echo submig > .fake-mode-9-53-sg-b
GL="$(git rev-parse HEAD:vendor/up)"
OUT="$($SH prepare 9-52-sg-a)"
WS="$TMP/wt/9-52-sg-a/vendor/up"
echo "$OUT" | grep -qx "SUBMODULE_INIT=vendor/up ${GL:0:12} up/story-9-52-sg-a" \
    && [ "$(git -C "$WS" remote get-url origin)" = "$(git -C vendor/up rev-parse --absolute-git-dir)" ] \
    && [ "$(git config --get submodule.vendor/up.url)" = "$TMP/upstream" ] && [ "$(git -C "$WS" symbolic-ref --short HEAD)" = up/story-9-52-sg-a ] \
    && ok "K41b prepare clones the lane's submodule from the main worktree's submodule repo, on up/story-<KEY>; the url in config stays" \
    || { bad "K41b"; echo "$OUT"; git -C "$WS" remote -v; }
$SH launch 9-52-sg-a >/dev/null; ready_lane 9-53-sg-b || bad "K41 setup 9-53-sg-b"
[ "$(stage_of 9-52-sg-a)" = ready ] || bad "K41 setup 9-52-sg-a"
OUT="$($SH integrate 9-52-sg-a)"; RC=$?
X="$(git rev-parse HEAD:vendor/up)"
[ $RC -eq 0 ] && echo "$OUT" | grep -qx "SUBMODULE_MAINLINE=vendor/up main → ${X:0:12}" && echo "$OUT" | grep -qx "SUBMODULE_PUSHED=vendor/up origin/main → ${X:0:12}" \
    && [ "$(git -C "$TMP/upstream" rev-parse main)" = "$X" ] \
    && ok "K41c integrate pushes the fast-forwarded mainline to the submodule's push remote" || { bad "K41c rc=$RC"; echo "$OUT"; }
P="$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import superh; c=superh.Ctx(); print(superh.render_worker_prompt(c, c.lane("9-53-sg-b"), 1))' "$SCRIPTS")"
echo "$P" | grep -q 'upmig（`vendor/up/db/\*.sql`）现在最大是 1' && ok "K41d worker prompt reads the sequence inside the submodule" || { bad "K41d"; echo "$P" | grep -n '递增编号'; }
OUT="$($SH integrate 9-53-sg-b)"; RC=$?
WB="$TMP/wt/9-53-sg-b/vendor/up"
[ $RC -eq 0 ] && echo "$OUT" | grep -qx 'RENUMBERED=upmig vendor/up/db/000001_9_53_sg_b.sql → vendor/up/db/000002_9_53_sg_b.sql' \
    && echo "$OUT" | grep -q '^RENUMBER_SUBMODULE_COMMIT=vendor/up ' && echo "$OUT" | grep -qx 'RENUMBER_REF=src/9-53-sg-b.txt' \
    && git -C vendor/up ls-tree --name-only HEAD db/ | grep -qx 'db/000001_9_52_sg_a.sql' \
    && git -C vendor/up ls-tree --name-only HEAD db/ | grep -qx 'db/000002_9_53_sg_b.sql' \
    && ! git -C vendor/up ls-tree --name-only HEAD db/ | grep -q '000001_9_53' \
    && git show HEAD:src/9-53-sg-b.txt | grep -q 'migration 000002_9_53_sg_b' \
    && git -C "$WB" log --format=%s up/story-9-53-sg-b | grep -qx 'chore(9-53-sg-b): renumber upmig 000001→000002 after lanes merged first' \
    && [ -z "$(git status --porcelain)" ] \
    && ok "K41e a sequence inside the submodule: renamed and committed on the lane's submodule branch, gitlink follows" \
    || { bad "K41e rc=$RC"; echo "$OUT"; git -C vendor/up ls-tree --name-only HEAD db/; }
for K in 9-52-sg-a 9-53-sg-b; do lane_edit $K 'd["phase"] = "done"'; rm -f .fake-mode-$K; done
# push fails: a WARN on the lane, never a halt; the next lane still gets the commit from the main worktree
git -C vendor/up remote add nowhere "$TMP/no-such-repo"
cfg_drop submodules sequences
cat >> .claude/harness/parallel.yaml <<'EOF2'
submodules:
  vendor/up: {branch: main, push: nowhere, branch_prefix: 'up/story-'}
EOF2
add_stories 9-54-sp-a 9-55-sp-b
git add -A >/dev/null; git commit -qm "fixture: push stories"
echo submod > .fake-mode-9-54-sp-a
ready_lane 9-54-sp-a || bad "K41 setup 9-54-sp-a"
OUT="$($SH integrate 9-54-sp-a)"; RC=$?
X3="$(git rev-parse HEAD:vendor/up)"
T="$($SH tick)"
[ $RC -eq 0 ] && echo "$OUT" | grep -q '^WARN=子模块 vendor/up 的 main 没能推到 nowhere（只快进、不 force）' \
    && [ "$(lane_get 9-54-sp-a 'd["submodule_warn"][0]["kind"]')" = push ] \
    && [ "$(echo "$T" | jget '[a["takeover"] for a in d["attention"] if a["stage"] == "submodule-warn"][0].endswith("submodule-advance --path vendor/up")')" = True ] \
    && ok "K41f a failed push is a WARN on the lane; tick points at submodule-advance" || { bad "K41f rc=$RC"; echo "$OUT"; echo "$T" | grep -B2 -A4 submodule-warn; }
OUT="$($SH prepare 9-55-sp-b)"
! git -C "$TMP/upstream" cat-file -e "$X3^{commit}" 2>/dev/null && echo "$OUT" | grep -qx "SUBMODULE_INIT=vendor/up ${X3:0:12} up/story-9-55-sp-b" \
    && [ "$(git -C "$TMP/wt/9-55-sp-b/vendor/up" rev-parse HEAD)" = "$X3" ] \
    && ok "K41g a commit only the main worktree's submodule has still reaches the next lane" || { bad "K41g"; echo "$OUT"; }
$SH abandon 9-55-sp-b --yes >/dev/null
cfg_drop submodules
cat >> .claude/harness/parallel.yaml <<'EOF2'
submodules:
  vendor/up: {branch: main, push: origin, branch_prefix: 'up/story-'}
EOF2
OUT="$($SH submodule-advance)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx "SUBMODULE_MAINLINE_SAME=vendor/up main ${X3:0:12}" \
    && echo "$OUT" | grep -qx "SUBMODULE_PUSHED=vendor/up origin/main → ${X3:0:12}" && echo "$OUT" | grep -qx STATUS=ok \
    && [ "$(git -C "$TMP/upstream" rev-parse main)" = "$X3" ] && [ "$($SH tick | jget 'd["submodule_warn"]')" = "[]" ] \
    && ok "K41h submodule-advance pushes what the failed push left behind and clears the warning" || { bad "K41h rc=$RC"; echo "$OUT"; }
lane_edit 9-54-sp-a 'd["phase"] = "done"'; rm -f .fake-mode-9-54-sp-a
# submodule-branches: per-submodule prefix, branches on the remote, --remote needed to delete those
git -C "$TMP/upstream" config user.email t@example.com; git -C "$TMP/upstream" config user.name T   # commit-tree below; CI has no global identity
git -C "$TMP/upstream" branch up/story-9-40-old "$G2"
U="$(git -C "$TMP/upstream" commit-tree -p "$G2" -m 'side work' "$(git -C "$TMP/upstream" rev-parse "$G2^{tree}")")"
git -C "$TMP/upstream" branch up/story-9-41-new "$U"
OUT="$($SH submodule-branches --fetch)"
echo "$OUT" | grep -qx 'REMOTE_MERGED=vendor/up origin/up/story-9-40-old' && echo "$OUT" | grep -q '^REMOTE_UNMERGED=vendor/up origin/up/story-9-41-new ' \
    && echo "$OUT" | grep -qx 'MERGED=vendor/up up/story-9-54-sp-a' && echo "$OUT" | grep -q '^HINT=.*--prune --remote' \
    && ok "K41i submodule-branches uses the submodule's branch_prefix and lists the remote's lane branches" || { bad "K41i"; echo "$OUT"; }
$SH submodule-branches --remote >/dev/null 2>&1; RC=$?
OUT="$($SH submodule-branches --prune)"
[ $RC -eq 1 ] && git -C "$TMP/upstream" rev-parse -q --verify up/story-9-40-old >/dev/null \
    && echo "$OUT" | grep -qx 'SUBMODULE_BRANCH_DELETED=vendor/up up/story-9-54-sp-a' \
    && ok "K41j --prune alone leaves the remote alone (--remote without --prune is refused)" || { bad "K41j rc=$RC"; echo "$OUT"; }
OUT="$($SH submodule-branches --prune --remote)"
echo "$OUT" | grep -qx 'SUBMODULE_REMOTE_BRANCH_DELETED=vendor/up origin/up/story-9-40-old' \
    && ! git -C "$TMP/upstream" rev-parse -q --verify up/story-9-40-old >/dev/null \
    && git -C "$TMP/upstream" rev-parse -q --verify up/story-9-41-new >/dev/null \
    && ok "K41k --prune --remote deletes merged remote branches, keeps unmerged ones" || { bad "K41k"; echo "$OUT"; }
# run-inline: the story committed straight on the sprint branch; after B4 the main agent advances the mainline
printf 'inline work\n' > vendor/up/inline.txt
git -C vendor/up add -A && git -C vendor/up commit -qm "upstream: inline story"
I1="$(git -C vendor/up rev-parse HEAD)"
git add vendor/up && git commit -qm "story(inline): sync"
OUT="$($SH submodule-advance)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx "SUBMODULE_MAINLINE=vendor/up main → ${I1:0:12}" && echo "$OUT" | grep -qx "SUBMODULE_PUSHED=vendor/up origin/main → ${I1:0:12}" \
    && [ "$(git -C "$TMP/upstream" rev-parse main)" = "$I1" ] \
    && ok "K41l run-inline: submodule-advance fast-forwards the mainline to the gitlink and pushes it" || { bad "K41l rc=$RC"; echo "$OUT"; }
U2="$(git -C "$TMP/upstream" commit-tree -p "$I1" -m 'pushed elsewhere' "$(git -C "$TMP/upstream" rev-parse "$I1^{tree}")")"
git -C "$TMP/upstream" update-ref refs/heads/main "$U2"
printf 'inline work 2\n' > vendor/up/inline.txt
git -C vendor/up commit -qam "upstream: inline story 2"
git add vendor/up && git commit -qm "story(inline 2): sync"
OUT="$($SH submodule-advance)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -qx STATUS=halt && echo "$OUT" | grep -q '^REASON=子模块 vendor/up 的指针 .* 不是 origin/main（' \
    && [ "$(git -C vendor/up rev-parse main)" = "$I1" ] && [ "$(git -C "$TMP/upstream" rev-parse main)" = "$U2" ] \
    && ok "K41m the gitlink not descending from origin/main → halt, nothing moved" || { bad "K41m rc=$RC"; echo "$OUT"; }
git -C "$TMP/upstream" update-ref refs/heads/main "$I1"
cfg_drop submodules
cat >> .claude/harness/parallel.yaml <<'EOF2'
sequences:
  upmig: 'vendor/up/db/*.sql'
EOF2
OUT="$($SH start-run)"
echo "$OUT" | grep -q '^WARN=sequences.upmig（vendor/up/db/\*.sql）在子模块 vendor/up 里，submodules 没有列出 vendor/up' \
    && ok "K41n a sequence inside a submodule that submodules doesn't list → start-run warns" || { bad "K41n"; echo "$OUT"; }
cfg_drop sequences

echo "== K48: baseline after a rebase, mutual defers, bookkeeping after the ff (issues #48, #49, #52)"
grep -q '^story_dependencies:' "$ART/sprint-status.yaml" || printf 'story_dependencies:\n' >> "$ART/sprint-status.yaml"
grep -q '^epic_barrier:' .claude/harness/parallel.yaml || echo 'epic_barrier: false' >> .claude/harness/parallel.yaml
cfg_set verify_command "''"
add_stories 48-1-a 48-2-b
printf 'l1\nl2\nl3\nl4\nl5\nl6\n' > src/k48.txt
git add -A >/dev/null; git commit -qm "fixture: issue 48 stories"
CUT="$(git rev-parse HEAD)"
printf '\nNever: 外层回填归 Story 48.2。\n' > .fake-spec-extra-48-1-a
$SH prepare 48-1-a >/dev/null; $SH prepare 48-2-b >/dev/null
$SH launch 48-1-a >/dev/null; $SH launch 48-2-b >/dev/null
# 48-1 edits line 5, 48-2 line 2: the hunks do not touch, their context does; 48-2 defers to 48.1
W1="$TMP/wt/48-1-a"; W2="$TMP/wt/48-2-b"
sedi 's/^l5$/l5 from a/' "$W1/src/k48.txt"; git -C "$W1" commit -qam "feat(48-1-a): line five"
sedi 's/^l2$/l2 from b/' "$W2/src/k48.txt"
python3 - "$W2/$ART/spec-48-2-b.md" <<'PY2'
import sys
p = sys.argv[1]
t = open(p, encoding="utf-8").read()
k = "followup_review_recommended: false\n"
open(p, "w", encoding="utf-8").write(t.replace(k, k + "deferred:\n  - summary: 外层 request 行回填\n    location: Story 48.1\n", 1))
PY2
git -C "$W2" commit -qam "feat(48-2-b): line two"
OLD2="$(git -C "$W2" rev-parse HEAD)"
OUT1="$($SH integrate 48-1-a)"; R1=$?
ONTO="$(git rev-parse HEAD)"
OUT="$($SH integrate 48-2-b)"; RC=$?
[ $R1 -eq 0 ] && [ $RC -eq 0 ] && echo "$OUT" | grep -qx "BASELINE_REVISION_REBASED=$ONTO" \
    && ! echo "$OUT1" | grep -q '^BASELINE_REVISION_REBASED=' && [ "$(git rev-parse harness/48-2-b/start)" = "$ONTO" ] \
    && git show "HEAD:$ART/spec-48-2-b.md" | grep -qx "baseline_revision: $ONTO" \
    && ok "K48a a baseline that is the sprint commit the lane was cut from becomes the new base (output and spec)" || { bad "K48a rc=$R1/$RC cut=$CUT onto=$ONTO"; echo "$OUT"; }
echo "$OUT" | grep -q '^MUTUAL_DEFER=48-1-a：本路「外层 request 行回填」，对方「Never: 外层回填归 Story 48.2。」' \
    && ! echo "$OUT1" | grep -q '^MUTUAL_DEFER=' && ok "K48b two lanes handing the same work to each other are named at the second merge" || { bad "K48b"; echo "$OUT"; }
NEW2="$(git log --format=%H --grep='line two' -1)"
echo "$OUT" | grep -qx 'REBASE_CHANGED=0' && echo "$OUT" | grep -qx "REBASE_CONTEXT_COMMIT=${OLD2:0:12} → ${NEW2:0:12} src/k48.txt" \
    && git show "HEAD:$ART/spec-48-2-b.md" | grep -q 'feat(48-2-b): line two | 上下文变了：src/k48.txt |' \
    && ok "K48c only the context changed: not counted as changed, but named with its file" || { bad "K48c"; echo "$OUT"; git show "HEAD:$ART/spec-48-2-b.md" | tail -8; }
EVF="$($SH epic-verify 48 --notes-only | sed -n 's/^EPIC_VERIFY_FILE=//p')"
grep -q "^| 48-2-b | .* | ${NEW2:0:12}（src/k48.txt） | .*deferred-work.md (按 FU 合并).* | 无 |$" "$EVF" && grep -q '^- 48-2-b：和 48-1-a 把延后项互相交给对方' "$EVF" \
    && ok "K48d the epic record has the context, the files the script merged and the open defer" || { bad "K48d"; cat "$EVF"; }
for K in 48-1-a 48-2-b; do lane_edit $K 'd["phase"] = "done"'; done
rm -f .fake-spec-extra-48-1-a
# #52 §1: bookkeeping that raises after the ff — the lane is recorded as merged, not held
add_stories 48-3-向量凭据热加载-版本上报与消息队列模式的一个很长的名字-再加长一点让路径被截断
K3=48-3-向量凭据热加载-版本上报与消息队列模式的一个很长的名字-再加长一点让路径被截断
git add -A >/dev/null; git commit -qm "fixture: long chinese key"
ready_lane $K3 || bad "K48 setup 48-3"
OUT="$(python3 - "$SCRIPTS" "$K3" <<'PY2'
import sys
sys.path.insert(0, sys.argv[1]); sys.dont_write_bytecode = True
import superh
real, n = superh._print_merged, []
def flaky(*a, **k):
    n.append(1)
    if len(n) == 1:
        raise UnicodeDecodeError("utf-8", b"\x87", 0, 1, "invalid start byte")
    return real(*a, **k)
superh._print_merged = flaky
sys.exit(superh.main(["integrate", sys.argv[2]]))
PY2
)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -q '^NOTE=已经 ff 进 sprint 分支，之后的记录步骤出错' && echo "$OUT" | grep -q '^RECOVERED=already-merged' \
    && [ "$(lane_get $K3 'd["phase"]')" = merged ] && grep -q 'UnicodeDecodeError' "$(echo "$OUT" | sed -n 's/^ERROR_LOG=//p')" \
    && ok "K48e an error after the ff is recorded on the spot, with the traceback in a log" || { bad "K48e rc=$RC"; echo "$OUT"; }
python3 -B -c "
import sys; sys.path.insert(0, sys.argv[1]); import superh
for w in range(20, 60):
    superh.git(['diff', '--stat=%d' % w, 'HEAD~3', 'HEAD'])" "$SCRIPTS" && ok "K48f a diffstat cut inside a Chinese character decodes" || bad "K48f"
lane_edit $K3 'd["phase"] = "done"'

echo "== K55: a submodule mainline that lives in a local checkout (issue #55)"
rm -rf "$TMP/up55" "$TMP/p55"; git init -q -b feat "$TMP/up55"
git -C "$TMP/up55" config user.email t@example.com; git -C "$TMP/up55" config user.name T
echo 1 > "$TMP/up55/f"; git -C "$TMP/up55" add f; git -C "$TMP/up55" commit -qm one
mkdir "$TMP/p55"; ( cd "$TMP/p55" && git init -q -b sprint && git config user.email t@example.com && git config user.name T \
    && mkdir -p .claude/harness && cp -r "$SCRIPTS" .claude/harness/ && printf '.claude/\n' > .gitignore \
    && git -c protocol.file.allow=always submodule --quiet add "$TMP/up55" up && git -C up switch -q -c dev/main \
    && git -C up config user.email t@example.com && git -C up config user.name T \
    && echo 2 > up/f && git -C up commit -qam two && git add -A && git commit -qm "sub" )
printf "submodules:\n  up: {branch: dev/main, advance: {mode: local-ff, repo: '%s', branch: feat}}\n" "$TMP/up55" > "$TMP/p55/.claude/harness/parallel.yaml"
X="$(git -C "$TMP/p55/up" rev-parse HEAD)"
SH55="python3 $TMP/p55/.claude/harness/scripts/superh.py"
OUT="$(cd "$TMP/p55" && $SH55 submodule-advance)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -q '^SUBMODULE_LOCAL_FF=up .* feat .* → '"${X:0:12}" && [ "$(git -C "$TMP/up55" rev-parse feat)" = "$X" ] && [ "$(cat "$TMP/up55/f")" = 2 ] \
    && ok "K55a the checked-out branch of the local repository is fast-forwarded, working tree included" || { bad "K55a rc=$RC"; echo "$OUT"; }
( cd "$TMP/p55" && echo 3 > up/f && git -C up commit -qam three && git add up && git commit -qm "sub 3" )
git -C "$TMP/up55" switch -q -c other
OUT="$(cd "$TMP/p55" && $SH55 submodule-advance)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -q '^REASON=.*当前分支是 other，不是 feat' && ok "K55b another branch checked out there → halt names the check" || { bad "K55b rc=$RC"; echo "$OUT"; }
git -C "$TMP/up55" switch -q feat; echo x > "$TMP/up55/f"; git -C "$TMP/up55" commit -qam diverged
OUT="$(cd "$TMP/p55" && $SH55 submodule-advance)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -q '^REASON=.*不是 .* 的祖先，不能快进' && [ "$(cat "$TMP/up55/f")" = x ] && ok "K55c diverged → halt, nothing forced" || { bad "K55c rc=$RC"; echo "$OUT"; }

echo "== K57: background commands of a story (issue #57)"
OUT="$($SH bg 57-1-bg -- sh -c 'echo up; sleep 300 & wait')"
BPID="$(echo "$OUT" | sed -n 's/^PID=//p')"; BLOG="$(echo "$OUT" | sed -n 's/^LOG=//p')"
wait_for 10 grep -q up "$BLOG"
L1="$($SH leftovers 57-1-bg)"; L2="$($SH leftovers 57-1-bg --stop)"
echo "$L1" | grep -q "^LEFTOVER_PROCESS=$BPID 还在跑：sh -c" && echo "$L1" | grep -qx 'LEFTOVERS=1' && echo "$L2" | grep -q "^LEFTOVER_PROCESS=$BPID 已结束" \
    && wait_for 10 group_gone "$BPID" && $SH leftovers 57-1-bg | grep -qx 'LEFTOVERS=0' \
    && ok "K57a bg records the command, leftovers lists it, --stop ends the whole group" || { bad "K57a"; echo "$L1"; echo "$L2"; }
mkdir -p "$TMP/dockbin"; cat > "$TMP/dockbin/docker" <<'EOF'
#!/bin/sh
case "$*" in *--format*) printf 'duo-e2e-571w-db-1\tduo-e2e-571w\nother-db\tother\n' ;; esac
EOF
chmod +x "$TMP/dockbin/docker"
printf "story_env_names: ['duo-e2e-{epic}{seq}*']\n" >> .claude/harness/parallel.yaml
OUT="$(PATH="$TMP/dockbin:$PATH" $SH leftovers 57-1-bg --stop)"
echo "$OUT" | grep -qx 'LEFTOVER_CONTAINER=duo-e2e-571w-db-1（compose 项目 duo-e2e-571w）' && echo "$OUT" | grep -q 'docker compose -p duo-e2e-571w down' \
    && ! echo "$OUT" | grep -q other-db && ok "K57b containers named after the story are listed with the command to stop them, not stopped" || { bad "K57b"; echo "$OUT"; }
cfg_drop story_env_names

echo "== K61: detached launch, worker repairs a failed merge verification, empty flaky excerpts (issue #61)"
grep -q '^story_dependencies:' "$ART/sprint-status.yaml" || printf 'story_dependencies:\n' >> "$ART/sprint-status.yaml"
grep -q '^epic_barrier:' .claude/harness/parallel.yaml || echo 'epic_barrier: false' >> .claude/harness/parallel.yaml
add_stories 61-1-det 61-2-rep
git add -A >/dev/null; git commit -qm "fixture: issue 61 stories"
SLOWFAKE="$TMP/slow-claude"
printf '#!/usr/bin/env bash\necho $$ > "%s/k61.pid"\nwhile [ ! -f "%s/k61.go" ]; do sleep 0.1; done\nexec "%s"\n' "$TMP" "$TMP" "$FAKE" > "$SLOWFAKE"; chmod +x "$SLOWFAKE"
cfg_set claude_bin "'$SLOWFAKE'"
$SH prepare 61-1-det >/dev/null
( unset SUPERH_NO_DETACH; exec python3 -c 'import os,sys; os.setpgid(0, 0); os.execvp(sys.argv[1], sys.argv[1:])' $SH launch 61-1-det > "$TMP/k61.out" ) &
wait_for 20 test -s "$TMP/k61.pid" || bad "K61 setup: worker never started"
FP="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["follower"]["pid"])' "$LANES/61-1-det.proc.json")"
T1="$($SH tick | jget '"61-1-det" in d["orphaned"]')"
kill -KILL -- "-$FP" 2>/dev/null || kill -KILL "$FP"     # what ending the Bash call does: the caller's whole group
wait_for 5 group_gone "$FP"
T2="$($SH tick | jget '"61-1-det" in d["orphaned"] and "61-1-det" in d["running"]')"
$SH watch 61-1-det --interval 0.2 > "$TMP/k61.watch" & WP=$!
wait_for 10 test -s "$LANES/61-1-det.watch.json"
T3="$($SH tick | jget '"61-1-det" in d["orphaned"]')"
touch "$TMP/k61.go"; wait $WP
grep -qx 'STAGE=ready' "$TMP/k61.watch" && LO="$(sed -n 's/^LAUNCH_OUTPUT=\([^（]*\).*/\1/p' "$TMP/k61.watch")" && grep -qx 'STAGE=ready' "$LO" \
    && [ "$T1 $T2 $T3" = "False True False" ] \
    && ok "K61a the launching call is killed: the worker finishes, tick lists the lane as orphaned, watch wakes up with the output file" \
    || { bad "K61a orphaned=$T1/$T2/$T3"; cat "$TMP/k61.watch"; cat "$TMP/k61.out"; }
cfg_set claude_bin "'$FAKE'"
OUT="$(unset SUPERH_NO_DETACH; $SH integrate 61-1-det)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx 'STATUS=ok' && [ "$(lane_get 61-1-det 'd["phase"], "op" in d')" = "('merged', False)" ] \
    && ! OUT="$(unset SUPERH_NO_DETACH; $SH integrate 61-9-none)" && echo "$OUT" | grep -q '^STATUS=halt' \
    && ok "K61b a detached integrate passes output and exit code through" || { bad "K61b rc=$RC"; echo "$OUT"; }
lane_edit 61-1-det 'd["phase"] = "done"'
cfg_set verify_when always
cfg_set verify_command "'echo checking; test -f src/fixed-61.txt || { echo tracing callsite cached as never; exit 101; }'"
ready_lane 61-2-rep || bad "K61 setup 61-2-rep"
OUT="$($SH integrate 61-2-rep)"; RC=$?
VLOG="$(echo "$OUT" | sed -n 's/^VERIFY_LOG=//p')"
[ $RC -eq 1 ] && echo "$OUT" | grep -qx 'HOLD_KIND=verify' && echo "$OUT" | grep -qx 'REPAIR_LEFT=2' && grep -q 'cached as never' "$VLOG" \
    && $SH tick | jget '[a["takeover"] for a in d["attention"] if a["key"]=="61-2-rep"][0]' | grep -q 'resume 61-2-rep --note' \
    && ok "K61c a failed merge verification keeps its whole output, the takeover names resume" || { bad "K61c rc=$RC"; echo "$OUT"; }
cfg_set verify_when rebased
OUT="$($SH resume 61-2-rep --note '只改测试')"; RC=$?
$SH launch 61-2-rep >/dev/null
PR="$(cat "$LANES/../logs/61-2-rep.attempt-2.prompt.md")"
[ $RC -eq 0 ] && echo "$OUT" | grep -qx 'REPAIR=verify 1/2' && [ "$(git show "story/61-2-rep:$ART/spec-61-2-rep.md" | sed -n 's/^status: //p')" = done ] \
    && echo "$PR" | grep -q '合流验证失败，先修它' && echo "$PR" | grep -q 'tracing callsite cached as never' && echo "$PR" | grep -q '调度者给的要点：只改测试' \
    && ok "K61d resume hands it back to a worker with the failure, the log and the note; the spec stays done" || { bad "K61d rc=$RC"; echo "$OUT"; echo "$PR" | tail -20; }
echo ok > "$TMP/wt/61-2-rep/src/fixed-61.txt"; git -C "$TMP/wt/61-2-rep" add -A; git -C "$TMP/wt/61-2-rep" commit -qm "fix(61-2-rep): test"
(cd "$TMP/wt/61-2-rep" && SUPERH_ATTEMPT=2 $SH report 61-2-rep --status ready --summary fixed >/dev/null)
OUT="$($SH integrate 61-2-rep)"; RC=$?
[ $RC -eq 0 ] && echo "$OUT" | grep -qx 'VERIFY_REASON=repair' && echo "$OUT" | grep -qx 'VERIFY=passed' && [ "$(lane_get 61-2-rep '"repair" in d')" = False ] \
    && ok "K61e after the repair verify_command runs whatever verify_when says" || { bad "K61e rc=$RC"; echo "$OUT"; }
lane_edit 61-2-rep 'd["phase"] = "held"; d["hold_kind"] = "verify"; d["repairs"] = 2'
OUT="$($SH resume 61-2-rep --note again)"; RC=$?
[ $RC -eq 1 ] && echo "$OUT" | grep -q '已经让 worker 修过 2 次' && ok "K61f two repairs per lane, then a person" || { bad "K61f rc=$RC"; echo "$OUT"; }
lane_edit 61-2-rep 'd["phase"] = "done"; d.pop("hold_kind")'
cfg_set verify_command "''"
: > "$TMP/empty.txt"
OUT="$($SH flaky 61-2-rep --test T1 --excerpt-file "$TMP/empty.txt")"; RC=$?
N0="$($SH flaky --list --json | jget 'len([i for i in d["items"] if i["key"]=="61-2-rep"])')"
OUT2="$($SH flaky 61-2-rep --test T1 --no-excerpt '日志已删')"
[ $RC -eq 1 ] && [ "$N0" = 0 ] && echo "$OUT" | grep -q '摘录是空的' && echo "$OUT2" | grep -qx 'STATUS=ok' \
    && $SH flaky --list --json | jget '[i["excerpt"] for i in d["items"] if i["key"]=="61-2-rep"][0]' | grep -q '没有摘录：日志已删' \
    && $SH flaky 61-2-rep --test T2 | grep -q '^WARN=没有给失败输出摘录' \
    && ok "K61g an empty excerpt is refused; --no-excerpt says why there is none" || { bad "K61g rc=$RC n=$N0"; echo "$OUT"; echo "$OUT2"; }

echo "== K63: release stories wait for the codex catch-up, ready means closed out (issue #63)"
grep -q '^story_dependencies:' "$ART/sprint-status.yaml" || printf 'story_dependencies:\n' >> "$ART/sprint-status.yaml"
grep -q '^epic_barrier:' .claude/harness/parallel.yaml || echo 'epic_barrier: false' >> .claude/harness/parallel.yaml
cfg_set max_slots 9
add_stories 63-2-release 63-1-work
printf '{"reason": "stalled"}' > "$ART/63-0-old.codex-skipped.json"
git add -A >/dev/null; git commit -qm "fixture: issue 63"
HCFG=.claude/harness/harness-project-config.yaml; cp "$HCFG" "$TMP/hcfg.k63"
printf "codex_gate_stories: ['*-release']\n" >> "$HCFG"
T="$($SH tick)"
[ "$(echo "$T" | jget 'd["codex_story_gate"]["mode"], "63-2-release" in d["launch"], d["codex_story_gate"]["missing"]')" = "('warn', True, ['63-0-old'])" ] \
    && ok "K63a warn: the release story still launches, tick names the missing codex reviews" || { bad "K63a"; echo "$T" | jget 'd["codex_story_gate"], d["launch"]'; }
printf "codex_skip_gate: 'block'\n" >> "$HCFG"
T="$($SH tick)"
[ "$(echo "$T" | jget '"63-1-work" in d["launch"], "63-2-release" in d["launch"], d["codex_story_gate"]["stories"]')" = "(True, False, ['63-2-release'])" ] \
    && cfg_set max_slots "$(($(echo "$T" | jget 'd["slots"]["busy"]') + 1))" && [ "$($SH tick | jget 'd["launch"]')" = "['63-1-work']" ] \
    && cfg_set max_slots 9 \
    && ok "K63b block: it is held back and takes no slot, other stories are launched" || { bad "K63b"; echo "$T" | jget 'd["codex_story_gate"], d["launch"]'; }
git rm -q "$ART/63-0-old.codex-skipped.json"; git commit -qm "caught up"
[ "$($SH tick | jget '"63-2-release" in d["launch"], d["codex_story_gate"]')" = "(True, None)" ] && ok "K63c caught up → released" || bad "K63c"
cp "$TMP/hcfg.k63" "$HCFG"
ready_lane 63-1-work || bad "K63 setup 63-1-work"
W="$TMP/wt/63-1-work"
sedi 's/^followup_review_recommended: false$/followup_review_recommended: true/' "$W/$ART/spec-63-1-work.md"
printf '\n## Tasks & Acceptance\n\n- [ ] one\n- [x] two\n' >> "$W/$ART/spec-63-1-work.md"
git -C "$W" commit -qam "spec"
rep() { (cd "$W" && $SH report 63-1-work --status ready --summary done "$@"); }
A="$(rep)"; git tag harness/63-1-work/followup "$(git -C "$W" rev-parse HEAD)"; B="$(rep)"; C="$(rep --unchecked-note '第一条挪走了')"
echo "$A" | grep -q '^REASON=.*没有 harness/63-1-work/followup tag' && echo "$B" | grep -q '^REASON=.*还有 1/2 个勾选框没勾' && echo "$C" | grep -qx 'STATUS=ok' \
    && $SH integrate 63-1-work >/dev/null && $SH postmerge 63-1-work | grep -qx "BUILD_SYNC_ARGS=--accept-unchecked '第一条挪走了'" \
    && ok "K63d ready is refused while the follow-up or tasks are open; the note reaches build-sync" || { bad "K63d"; echo "$A"; echo "$B"; echo "$C"; $SH postmerge 63-1-work; }
lane_edit 63-1-work 'd["phase"] = "done"'

echo
echo "superh_test: PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
