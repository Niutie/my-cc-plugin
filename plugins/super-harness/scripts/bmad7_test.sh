#!/usr/bin/env bash
# bmad7_test.sh — BMad 7.x 适配（issue #64）的端到端回归，跑在上游真的 7.3.0 脚本上。
#
# 需要 BMAD-METHOD v7.3.0 的源码和 uv：
#   git clone --depth 1 --branch v7.3.0 https://github.com/bmad-code-org/BMAD-METHOD.git /tmp/b7
#   BMAD7_SRC=/tmp/b7 bash bmad7_test.sh
# 没给 BMAD7_SRC 时打印 SKIP、退出码 0；BMAD7_REQUIRED=1（CI）时算失败。
#
# _bmad/ 由上游 setup.py 生成，ticket 树由上游 tickets.py 读写；bmad-build-auto 本身是
# 模型跑的，这里按 7.3.0 契约（autonomous-loop-contract.md）写出它该留下的产物。
#
#   R  check_bmad_runtime：7.x 放行；旧的 review_layers 键、断链、读不出的树都停下
#   T  ticket 树 → story / 依赖 / 不可派的原因；next 只等 done，不等 built
#   B  run-inline 一条 story：build-verify（built、空实现、quick review、note）、续作切入、
#      build-sync 标 done、额外依赖（harness-ledger.yaml）
#   X  codex 挂在 quick_lenses / thorough_lenses / 不挂
#   E  retro：stage 6 收 epic 目录里的文档、行动项进账本、retro_gate=block 拦新 story
#   M  迁移辅助 import-v6、init 的产物检查、按 7.x 措辞的 prompt 后缀
#   P  并行：前置只到 built 不派、两路都写 note 的合流、reopen 清 blocked_reason、断链的 skill

set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_DIR="$(cd "$HERE/.." && pwd)"
SRC="${BMAD7_SRC:-}"
if [ -z "$SRC" ] || [ ! -f "$SRC/skills/method/bmod-method/scripts/tickets.py" ] || ! command -v uv >/dev/null 2>&1; then
    echo "SKIP bmad7_test: 需要 uv 和 BMAD7_SRC=<BMAD-METHOD v7.3.0 源码目录>（见文件头）"
    [ "${BMAD7_REQUIRED:-0}" = 1 ] && exit 1
    exit 0
fi
PASS=0; FAIL=0
ok()  { PASS=$((PASS + 1)); echo "  ok   $*"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL $*"; [ -n "${OUT:-}" ] && printf '%s\n' "$OUT" | head -40 | sed 's/^/       | /'; }
has() { grep -qE -- "$1" <<<"$OUT"; }
jget() { python3 -c 'import json,sys; d=json.load(sys.stdin); print(eval(sys.argv[1], {"d": d}))' "$1"; }

TMP="$(cd "$(mktemp -d)" && pwd -P)"
trap 'rm -rf "$TMP"' EXIT
export SUPERH_TEST_DISK_FREE_GB=500 SUPERH_NO_DETACH=1 SUPERH_TEST_MEM_AVAIL_GB=64 SUPERH_TEST_MEM_TOTAL_GB=128
export UV_CACHE_DIR="${UV_CACHE_DIR:-$(uv cache dir)}"
export PYTHONDONTWRITEBYTECODE=1
P="$TMP/proj"; [ -n "${BMAD7_AT:-}" ] && P="$BMAD7_AT"
mkdir -p "$P"; cd "$P" || exit 1
TREE=_bmad-output/initiative-shop; WT="$P.wt"
CART=$TREE/tickets/epic-cart/tickets
ART=_bmad-output/implementation-artifacts
S=.claude/harness/scripts
T1=$CART/tickets.toml; T2=$TREE/tickets/epic-pay/tickets/tickets.toml

entry() {  # entry <file> <id> <title> <after> [extra toml line]
    printf '[[entry]]\nid = %s\ntype = "story"\ntitle = "%s"\ndescription = "d"\nverify = "v"\ncovers = ["REQ-01"]\nafter = %s\n%s\n\n' "$2" "$3" "$4" "${5:-}" >> "$1"
}

if [ -z "${BMAD7_HALF:-}" ]; then
git init -q -b sprint .
git config user.email t@example.com; git config user.name T; git config commit.gpgsign false; git config tag.gpgsign false
# --- _bmad/ and skills, the way the installer leaves them for two agents
mkdir -p .agents/skills .claude/skills "$TMP/home"
for d in "$SRC"/skills/core-tools/* "$SRC"/skills/method/*; do
    [ -f "$d/SKILL.md" ] || continue
    n="$(basename "$d")"; cp -R "$d" ".agents/skills/$n"; ln -s "../../.agents/skills/$n" ".claude/skills/$n"
done
printf '[modules.core-tools]\ndesign_system = "none"\n[modules.method]\nrepo_topology = "monorepo"\n' > "$TMP/ans.toml"
if ! HOME="$TMP/home" uv run -q .agents/skills/bmad/scripts/setup.py --project-root "$P" --skill "$P/.agents/skills/bmad" \
        --root "$P/.agents/skills" --module-answers "$TMP/ans.toml" > "$TMP/setup.log" 2>&1; then
    echo "FAIL 上游 setup.py 没跑通"; tail -20 "$TMP/setup.log"; exit 1
fi

# --- harness
mkdir -p $S .claude/harness/prompts "$ART" src
cp "$PLUGIN_DIR"/scripts/*.py "$PLUGIN_DIR"/scripts/*.sh $S/
cp "$PLUGIN_DIR"/prompts/*.md .claude/harness/prompts/
printf "project_display_name: 'F'\nartifacts_root: '_bmad-output/implementation-artifacts'\nretro_gate: warn\n" > .claude/harness/harness-project-config.yaml
printf "max_slots: 3\nworktree_root: '%s'\nclaude_bin: 'false'\ncopy_paths: [.claude/harness, .claude/skills, .agents/skills, _bmad]\n" "$TMP/lanes.wt" > .claude/harness/parallel.yaml
printf '# deferred work\n' > "$ART/deferred-work.md"; echo base > src/base.txt
printf '.claude/\n.agents/\n_bmad/\n' > .gitignore

# --- ticket tree
mkdir -p "$CART" $TREE/tickets/epic-pay/tickets
printf -- '---\ntype: initiative\ntitle: Shop\n---\n# Shop\n\n## Capabilities\n\n- CAP-1 — Shop: a shopper buys.\n' > $TREE/initiative-shop.md
cat > $TREE/tickets/tickets.toml <<'T'
[[epic]]
id = 1
slug = "epic-cart"
title = "Cart"
description = "d"
covers = ["CAP-1"]

[[epic]]
id = 2
slug = "epic-pay"
title = "Pay"
description = "d"
covers = ["CAP-1"]
T
for e in cart pay; do
    printf -- '---\ntype: epic\ntitle: %s\ncovers: [CAP-1]\n---\n# %s\n\n## Requirements\n\n- REQ-01 — r: the system shall work.\n' $e $e > $TREE/tickets/epic-$e/epic-$e.md
done
entry $T1 1 "Build a cart" '[]'
entry $T1 2 "修复登录" '[1]'
entry $T1 3 "Thin entry" '[]' 'refine = true'
entry $T1 4 "Later story" '[]'
entry $T2 1 "Pay by card" '["1.1"]'
entry $T2 2 "Refund" '[]' 'hitl = true'
git add -A; git commit -qm init
fi

SS() { python3 $S/sprint-status.py "$@"; }
HC() { python3 $S/harness-commit.py "$@"; }
HS() { python3 $S/harness-state.py "$@"; }
TK() { uv run -q _bmad/method/scripts/tickets.py --project-root "$PWD" "$@"; }
SH="python3 $P/$S/superh.py"
record() {  # record <key> <status> [review] — what bmad-build-auto leaves, by the 7.3.0 plan template
    local path; path="$(HS "$1" --story-md)"
    local id="${1#*-}"; id="${id%%-*}"
    cat > "$path" <<R
---
title: 't'
type: feature
ticket: $id
status: $2
baseline_revision: '$(git rev-parse HEAD)'
route: full
review: ${3:-thorough}
lenses_ran: [blind-hunter, edge-case-hunter, verification-gap, intent-alignment]
review_loop_iteration: 0
followup_review_recommended: ${4:-false}
deferred: []
---

<intent-contract>

## Intent

**Problem:** p

</intent-contract>

## Tasks & Acceptance

- [x] \`src/a\` -- do it

## Review Triage Log

## Auto Run Result

Status: $2
R
}

# The fixture is built once; the inline half and the lane half run side by side on copies.
if [ -z "${BMAD7_HALF:-}" ]; then
    cp -R "$P" "$TMP/inline"; cp -R "$P" "$TMP/lanes"
    for h in inline lanes; do
        BMAD7_HALF=$h BMAD7_AT="$TMP/$h" bash "$HERE/bmad7_test.sh" > "$TMP/$h.log" 2>&1 &
    done
    wait
    cat "$TMP/inline.log" "$TMP/lanes.log"
    PASS=$(cat "$TMP"/inline.log "$TMP"/lanes.log | grep -c '^  ok')
    FAIL=$(cat "$TMP"/inline.log "$TMP"/lanes.log | grep -c '^  FAIL')
    grep -q '^HALF_DONE$' "$TMP/inline.log" && grep -q '^HALF_DONE$' "$TMP/lanes.log" || { FAIL=$((FAIL + 1)); echo "  FAIL 有一半没跑完"; }
    echo ""; echo "bmad7_test: PASS=$PASS FAIL=$FAIL"
    [ "$FAIL" = 0 ]; exit
fi
if [ "$BMAD7_HALF" = inline ]; then
echo "== R: runtime check"
OUT="$(bash $S/check_bmad_runtime.sh)"; RC=$?
[ $RC = 0 ] && has '^BMAD_MAJOR=7$' && has '^TICKETS=ok$' && has '^CODEX_IN_BUILD=none$' && ok "R1 a 7.x project passes" || bad "R1 rc=$RC"
printf '[workflow]\n[[workflow.review_layers]]\nid = "codex-cross-model"\ninstruction = "x"\n' > _bmad/custom/bmad-build-auto.toml
OUT="$(bash $S/check_bmad_runtime.sh)"; RC=$?
[ $RC = 1 ] && has '^REMEDIATION=.*review_layers.*thorough_lenses' && ok "R2 a stale review_layers key is reported before B1" || bad "R2 rc=$RC"
OUT="$(HOME="$TMP/home" uv run --no-cache -q _bmad/scripts/render_skill.py --project-root "$P" --skill "$P/.agents/skills/bmad-build-auto" --require-version 2 2>&1)"
has 'review_layers' && ok "R3 upstream really halts on that key" || bad "R3"

echo "== X: codex lenses"
layers() { python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import harness_spec; print(",".join(harness_spec.build_auto_codex_layer_ids(".")) or "none")' $S; }
A="$(printf '[[workflow.quick_lenses]]\nid = "codex-cross-model"\ninstruction = "x"\n' > _bmad/custom/bmad-build-auto.toml; layers)"
B="$(printf '[[workflow.thorough_lenses]]\nid = "codex-cross-model"\ninstruction = "x"\n' > _bmad/custom/bmad-build-auto.toml; layers)"
OUT="$(HOME="$TMP/home" uv run --no-cache -q _bmad/scripts/render_skill.py --project-root "$P" --skill "$P/.agents/skills/bmad-build-auto" --require-version 2 --set workflow.review=thorough 2>&1)"; RC=$?
[ $RC = 0 ] && ! has '^HALT' && ok "X0 upstream renders with a codex thorough lens" || bad "X0 rc=$RC"
rm _bmad/custom/bmad-build-auto.toml; C="$(layers)"; OUT="$A/$B/$C"
[ "$OUT" = "none/codex-cross-model/none" ] && ok "X1 only a lens in thorough_lenses counts as built in" || bad "X1"

echo "== T: tickets as stories"
OUT="$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import harness_bmad as h; print(h.sprint_text(sys.argv[2]))' $S $ART/harness-ledger.yaml)"
has '^  1-1-build-a-cart: backlog$' && has '^  1-2-修复登录: \[1-1\]$' && has '^  2-1-pay-by-card: \[1-1\]$' && has '^  1-4-later-story: \[\]$' \
    && ok "T1 keys, statuses and dependencies" || bad "T1"
OUT="$(SS next)"; [ "$OUT" = "1-1-build-a-cart" ] && ok "T2 next" || bad "T2"
$SH start-run >/dev/null 2>&1
OUT="$($SH plan --json 2>/dev/null || $SH plan)"
python3 - "$OUT" <<'PY' && ok "T3 not refined / hitl stories are listed with the reason and never ready" || bad "T3"
import json, sys
s = {x["key"]: x for x in json.loads(sys.argv[1])["stories"]}
a, b = s["1-3-thin-entry"], s["2-2-refund"]
assert a["state"] == b["state"] == "waiting"
assert any("细化" in r for r in a["reasons"]) and any("hitl" in r for r in b["reasons"])
assert s["1-1-build-a-cart"]["state"] == "ready" and s["1-4-later-story"]["state"] == "ready"
PY

echo "== B: one story, inline"
K=1-1-build-a-cart
OUT="$(HS $K --json)"
[ "$(jget 'd["next_action_code"], d["ticket_ref"], d["bmad_major"]' <<<"$OUT")" = "('not-started', '1.1', 7)" ] && ok "B1 not started, dispatched as ticket 1.1" || bad "B1"
git tag harness/$K/start
[ "$(HS $K --json | jget 'd["next_action_code"]')" = build ] && ok "B2 build" || bad "B2"
record $K built; git add -A; git commit -qm "docs only"
OUT="$(HC build-verify $K)"; RC=$?
[ $RC = 1 ] && has '^NO_CODE_CHANGE=' && ! has 'OUT_OF_SCOPE|SPEC_MISSING|SPEC_STATUS_NOT' && ok "B3 a built record without code is NO_CODE_CHANGE" || bad "B3 rc=$RC"
git reset -q --hard harness/$K/start
record $K in-progress
[ "$(HS $K --json | jget 'd["next_action_code"]')" = build ] && ok "B4 stopped half-way → resume the same record" || bad "B4"
echo code > src/cart.txt; record $K built quick; TK note 1.4 "cart total is in cents" >/dev/null; git add -A; git commit -qm "feat: cart"
[ "$(HS $K --json | jget 'd["next_action_code"]')" = build-verify ] && ok "B5 built, not verified yet → build-verify, no second build" || bad "B5"
OUT="$(HC build-verify $K)"; RC=$?
[ $RC = 0 ] && has '^SPEC_STATUS=built$' && has '^TICKET_NOTE=.*tickets.toml$' && has '^REVIEW=quick' && has '^WARN=.*thorough' \
    && ok "B6 built passes, the note is allowed, a quick review is reported" || bad "B6 rc=$RC"
sed -i.b 's/title = "Later story"/title = "Later storyx"/' $T1 && rm -f $T1.b; git commit -qam "touch another ticket"
OUT="$(HC build-verify $K)"; has "^OUT_OF_SCOPE_BMAD=$T1" && ok "B7 any other edit of tickets.toml is out of scope" || bad "B7"
git reset -q --hard HEAD~1
git tag harness/$K/built
sed -i.b 's/^followup_review_recommended: false/followup_review_recommended: true/' "$(HS $K --story-md)"; rm -f $CART/*.b; git commit -qam "flag"
printf '{"key":"%s","reason":"timeout"}\n' $K > $ART/$K.codex-skipped.json; git add -A; git commit -qm marker
[ "$(HS $K --json | jget 'd["next_action_code"]')" = followup ] && ok "B8 follow-up due" || bad "B8"
git tag harness/$K/followup-start
echo more >> src/cart.txt; git commit -qam "follow-up fix"
OUT="$(HS $K --json)"; [ "$(jget 'd["next_action_code"]' <<<"$OUT")" = followup-verify ] && ok "B9 the follow-up ran and left it built → verify, not another B3" || bad "B9"
git tag harness/$K/followup
[ "$(SS next)" = "1-4-later-story" ] && ok "B10 a prerequisite that is only built does not release 1-2" || { OUT="$(SS next 2>&1)"; bad "B10"; }
OUT="$(HC build-sync $K --commit --tag)"; RC=$?
[ $RC = 0 ] && has "^TAGGED=harness/$K/done" && [ -z "$(git status --porcelain)" ] && [ "$(TK find 1.1 | jget 'd["status"]')" = done ] \
    && ok "B11 build-sync marks the ticket done, commits and tags" || bad "B11 rc=$RC"
[ "$(SS next)" = "1-2-修复登录" ] && ok "B12 done releases the next story" || { OUT="$(SS next 2>&1)"; bad "B12"; }
[ "$(HS $K --json | jget 'd["next_action_code"]')" = done ] && [ -z "$(HS --in-flight)" ] && ok "B13 closed" || bad "B13"
printf 'story_dependencies:\n  1-2: [ext-contract-signoff]\n  1.4: [1-2]\n' > $ART/harness-ledger.yaml
OUT="$(SS next-in-epic 1 2>&1)"; has 'ext-contract-signoff' && has '1-4-later-story\(1-2-修复登录\)' && ok "B14 the ledger adds ext- conditions and dependencies" || bad "B14"
rm $ART/harness-ledger.yaml

echo "== E: retro"
SS set 1-2-修复登录 done; SS set 1-3-thin-entry wont-do; SS set 1-4-later-story done; git add -A; git commit -qm "close epic 1"
SS epic-all-done 1 2>/dev/null && [ "$(SS epic-retro-status 1)" = optional ] && ok "E1 epic 1 is due for its retro" || bad "E1"
OUT="$(bash $S/grep_pending_dev_retro_items.sh 2>&1)"; RC=$?
[ $RC = 0 ] && [ ! -e $ART/harness-ledger.yaml ] && has '^_PENDING_DEV_:0$' && ok "E1b no ledger before the first retro: zero items, not an error" || bad "E1b rc=$RC"
R=$TREE/tickets/epic-cart/epic-cart-retrospective.md
printf -- '---\nepic: epic-cart\ndate: 2026-12-29\nverdict: accepted\n---\n# Retro\n\n## Environment improvements\n\n- x\n\n## Action items\n\n### A1 — 补超时测试\n\n**Owner**: solo-dev\n**Category**: dev\n' > $R
OUT="$(HC 6 $K --epic 1)"; RC=$?
[ $RC = 0 ] && has "^STAGED=$R$" && has '^STAGED=.*harness-ledger.yaml$' && has '^RETRO_VERDICT=accepted$' && ok "E2 stage 6 takes the retro and seeds the ledger" || bad "E2 rc=$RC"
git commit -qm retro
[ "$(SS epic-retro-status 1)" = done ] && OUT="$(bash $S/grep_pending_dev_retro_items.sh)" && has '^_PENDING_DEV_:1$' && ok "E3 retro done, one dev item pending" || bad "E3"
cp "$PLUGIN_DIR/git-hooks/pre-commit" .git/hooks/pre-commit; chmod +x .git/hooks/pre-commit
sed -i.b 's/^retro_gate: warn/retro_gate: block/' .claude/harness/harness-project-config.yaml
K2=2-1-pay-by-card; git tag harness/$K2/start; record $K2 built; echo p > src/pay.txt; git add -A
OUT="$(git commit -m "feat: pay" 2>&1)"; RC=$?
[ $RC != 0 ] && has '未兑现 dev' && ok "E4 retro_gate=block refuses the commit of a new build record" || bad "E4 rc=$RC"
SS retro-item-done 1 A1 >/dev/null; git add -A
OUT="$(git commit -m "feat: pay" 2>&1)"; RC=$?
[ $RC = 0 ] && ok "E5 and lets it through once the item is done" || bad "E5 rc=$RC"
HC build-verify $K2 >/dev/null && git tag harness/$K2/built && printf '{}' > $ART/$K2.codex-skipped.json && HC build-sync $K2 --commit --tag >/dev/null
rm .git/hooks/pre-commit

echo "== M: migration helper, init check, prompt suffix"
rm $ART/harness-ledger.yaml
cat > "$TMP/$BMAD7_HALF.old.yaml" <<'Y'
development_status:
  2-2-refund: backlog
story_dependencies:
  1-1-build-a-cart: [ext-old]
  2-1-pay: [1-1]
  2-2-refund: [1-1, 2-1, ext-legal]
  9-9-gone: [1-1]

retro_action_items:
  epic-1-retro:
    A1:
      status: pending   # t
      category: dev

action_items:
  - id: x
    status: open
Y
git mv $ART/deferred-work.md $TREE/deferred-work.md
OUT="$(SS import-v6 "$TMP/$BMAD7_HALF.old.yaml" 2>&1)"; RC=$?
[ $RC = 0 ] && has '^DEPS_KEPT=2-2-refund \[1-1, 2-1, ext-legal\]$' && has '^UNKNOWN=9-9-gone' && has '^RETRO_ITEMS=1$' && has '^HINT=.*deferred-work.md' \
    && ! has '1-1-build-a-cart' && ! grep -q '^action_items' $ART/harness-ledger.yaml && ok "M1 lost dependencies and retro items land in the ledger" || bad "M1 rc=$RC"
OUT="$(SS import-v6 "$TMP/$BMAD7_HALF.old.yaml" 2>&1)"; RC=$?; [ $RC != 0 ] && has '已经存在' && ok "M2 never overwrites a ledger" || bad "M2"
OUT="$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import harness_bmad as h; print(h.sprint_text(sys.argv[2]))' $S $ART/harness-ledger.yaml)"
has '^  2-2-refund: \[1-1, 2-1, ext-legal\]$' && has '^retro_action_items:$' && ok "M3 and count as dependencies" || bad "M3"
OUT="$(SS epic-ref 1)"; has '^EPIC_REF=epic-cart$' && has "^RETRO_FILE=$R$" && ok "M4 epic-ref" || bad "M4"
OUT="$(bash $S/run_sprint_init_check_prereq.sh --root "$P" 2>&1)"; RC=$?
[ $RC = 0 ] && has '"all_present": true' && has '"prd_form": "initiative"' && ok "M5 init accepts an initiative with stories" || bad "M5 rc=$RC"
mv "$ART" "$ART.keep"      # a project that never had this folder: init has to make it, B0 reads the file
{ printf 'PLUGIN_ROOT="%s"\n' "$PLUGIN_DIR"; awk '/^### A\.3\.b /{f=1} f&&/^```$/{exit} f&&c{print} f&&/^```bash$/{c=1}' "$PLUGIN_DIR/commands/init.md"; } > "$TMP/$BMAD7_HALF.a3b.sh"
OUT="$(bash "$TMP/$BMAD7_HALF.a3b.sh" 2>&1 && bash $S/grep_pending_deferred_for_story.sh 1-1-build-a-cart 2>&1)"; RC=$?
[ $RC = 0 ] && has '^DW_BOOTSTRAPPED=1 ' && [ -f $ART/deferred-work.md ] && ok "M5b init creates the deferred-work ledger, B0 can read it" || bad "M5b rc=$RC"
rm -rf "$ART"; mv "$ART.keep" "$ART"
OUT="$(python3 $S/harness-prompt-suffix.py build)"; has 'BMad 7.x' && has 'workflow.review=thorough' && has 'bad_plan' && ok "M6 build suffix speaks 7.x" || bad "M6"
fi

if [ "$BMAD7_HALF" = lanes ]; then
echo "== P: two lanes"
$SH start-run >/dev/null 2>&1
SS set 1-1-build-a-cart done; git add -A; git commit -qm "epic 1 story 1 closed"
for n in 3 4 5 6; do entry $T2 $n "Lane $n" "$([ $n = 6 ] && echo '[3]' || echo '[]')"; done
git add -A; git commit -qm "more tickets"
printf 'epic_barrier: false\n' >> .claude/harness/parallel.yaml
A=2-3-lane-3; B=2-4-lane-4
OUT="$($SH prepare $A 2>&1)"; RC=$?
[ $RC = 0 ] && [ -f "$WT/$A/.claude/skills/bmad-build-auto/SKILL.md" ] && ok "P1 the lane finds the skill behind the .agents/skills link" || bad "P1 rc=$RC"
$SH prepare $B >/dev/null 2>&1
launched() {  # the worker (attempt 1) ran in this lane and exited
    python3 - "$(git rev-parse --path-format=absolute --git-common-dir)/super-harness/lanes/$1" <<'PY'
import json, sys
p = sys.argv[1]
d = json.load(open(p + ".json")); d["phase"] = "launched"; d["attempts"] = 1; json.dump(d, open(p + ".json", "w"))
json.dump({"key": d["key"], "attempt": 1, "exit_code": 0}, open(p + ".proc.json", "w"))
PY
}
lane() {  # lane <key> <n>: the build in its worktree, with a note for ticket 2.5
    ( cd "$WT/$1" && git tag harness/$1/start && record $1 built && echo $1 > src/$1.txt \
      && TK note 2.5 "from $1" >/dev/null && git add -A && git commit -qm "feat($1)" && git tag harness/$1/built )
    launched $1
    ( cd "$WT/$1" && SUPERH_ATTEMPT=1 $SH report $1 --status ready --summary s --codex-skip-reason "" 2>&1 )
}
OUT="$(lane $A; lane $B)"
[ "$(git -C "$P" status --porcelain)" = "" ] && [ "$(TK find 2.3 | jget 'd["status"]')" = "" ] && ok "P2 a lane's ticket writes stay in its worktree" || bad "P2"
OUT="$($SH integrate $A 2>&1)"; RC=$?; [ $RC = 0 ] && ok "P3 first lane merges" || bad "P3 rc=$RC"
OUT="$($SH plan --json 2>/dev/null || $SH plan)"
[ "$(jget '[(x["state"], [r for r in x["reasons"] if "2-3" in r] != []) for x in d["stories"] if x["key"]=="2-6-lane-6"]' <<<"$OUT")" = "[('waiting', True)]" ] \
    && ok "P4 merged but not closed (still built): the dependent story waits" || bad "P4"
OUT="$($SH integrate $B 2>&1)"; RC=$?
[ $RC = 0 ] && has 'tickets.toml \(取 sprint 分支版本，补回 1 条备注\)' && [ "$(TK find 2.5 | jget 'sorted(d["notes"])')" = "['from $A', 'from $B']" ] \
    && ok "P5 both lanes left a note on 2.5: merged, none lost" || bad "P5 rc=$RC"
printf '{}' > $ART/$A.codex-skipped.json; HC build-sync $A --commit --tag > /dev/null
OUT="$($SH postmerge $A)"; has '^NEXT=finish$' && ok "P6 postmerge sees the close-out" || bad "P6"
OUT="$($SH plan --json 2>/dev/null || $SH plan)"
[ "$(jget '[x["state"] for x in d["stories"] if x["key"]=="2-6-lane-6"]' <<<"$OUT")" = "['ready']" ] && ok "P7 done releases the dependent story" || bad "P7"

C=2-5-lane-5; $SH prepare $C >/dev/null 2>&1
( cd "$WT/$C" && git tag harness/$C/start && TK mark 2.5 blocked --blocked "intent gap" >/dev/null \
  && printf '\n## Auto Run Result\n\nStatus: blocked\nBlocking condition: intent gap\n' >> "$(HS $C --story-md)" )
launched $C
[ "$(cd "$WT/$C" && HS $C --json | jget 'd["next_action_code"]')" = blocked ] && ok "P8 blocked" || bad "P8"
echo '[{"question":"q","chosen":"c"}]' > "$TMP/dec.json"
OUT="$(cd "$WT/$C" && $SH reopen $C --why "intent gap" --decisions-file "$TMP/dec.json" 2>&1)"; RC=$?
ST="$(cd "$WT/$C" && TK find 2.5 | jget 'd["status"], d["blocked_at"], d["blocked_reason"]')"
[ $RC = 0 ] && [ "$ST" = "('draft', '', '')" ] && [ -z "$(git -C "$WT/$C" status --porcelain)" ] && ok "P9 reopen writes the answer and clears the block" || { OUT="$OUT
$ST"; bad "P9 rc=$RC"; }
[ "$(cd "$WT/$C" && HS $C --json | jget 'd["next_action_code"]')" = build ] && ok "P10 and the build resumes" || bad "P10"

sed -i.b 's/, .agents\/skills//' .claude/harness/parallel.yaml
OUT="$($SH doctor)"; has '^PROBLEM=.agents/skills' && has '^STATUS=attention$' && ok "P11 doctor names the missing copy_paths entry" || bad "P11"
OUT="$($SH prepare 2-6-lane-6 2>&1)"; RC=$?; [ $RC = 1 ] && has '断链' && ok "P12 prepare refuses a lane with dangling skills" || bad "P12 rc=$RC"

fi
echo HALF_DONE
