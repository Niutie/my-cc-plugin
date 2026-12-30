#!/usr/bin/env bash
# check_bmad_runtime — pipeline.md §0 前置：BMad 6.11+ build pipeline 运行条件探测
#
# harness-zh 0.2.0 起每条 story 由 bmad-build-auto 跑完。它有三个硬依赖，缺任何一个
# 都会在 subagent 已经开跑之后才 HALT（token 白烧），所以在 dispatch 前先探：
#   1. uv 在 PATH 上 —— 6.12 所有 skill 启动都走 `uv run _bmad/scripts/render_skill.py`
#      （bmad-build / bmad-build-auto 明确写了 uv 不可用就 HALT，不兜底）
#   2. bmad-build-auto skill 已安装 + `_bmad/scripts/render_skill.py` 存在
#   3. 嵌套子 agent 没被关掉 —— harness dispatch 的 subagent 里再由 bmad-build-auto
#      起 reviewer / 实现子 agent，需要 ≥ 2 层（CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH）
# 另外报告（不判失败）：BMad 版本、bmad-build-auto 是否挂了 codex review layer。
#
# 用法：
#   bash .claude/harness/scripts/check_bmad_runtime.sh [--project-root <dir>]
#
# stdout（key=value，逐行）：
#   BMAD_VERSION=<x.y.z|unknown>        (7.x 不读 manifest.yaml，它可能是升级时留下的旧文件)
#   BMAD_MAJOR=<6|7|…|unknown>          (issue #64：不是 6 或 7 就 STATUS=fail)
#   UV=ok|missing
#   BUILD_AUTO_SKILL=<path>|missing
#   RENDER_SCRIPT=ok|missing
#   SUBAGENT_DEPTH=<n|default>
#   CODEX_IN_BUILD=<layer ids,…|none>
#   LEGACY_SKILLS=present|absent        (bmad-create-story / bmad-dev-story shim)
#   TICKETS=ok|fail                     (只有 7.x：tickets.py status 能读出 ticket 树)
#   TICKETS_SKIPPED=<ticket>（<原因>）   (只有 7.x：没有编号、harness 排不进去的 ticket，每个一行)
#   STATUS=ok|fail
#   REMEDIATION=<一行修复指引>           (每个失败项一行)
#
# 退出码：0 全部满足；1 至少一项硬依赖缺失；2 参数错误。

set -uo pipefail

ROOT="$PWD"
while [ $# -gt 0 ]; do
    case "$1" in
        --project-root) ROOT="${2:-}"; shift 2 ;;
        -h|--help) sed -n '2,30p' "$0"; exit 0 ;;
        *) echo "unknown arg: $1" >&2; exit 2 ;;
    esac
done
[ -d "$ROOT" ] || { echo "project root not a directory: $ROOT" >&2; exit 2; }

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FAIL=0
REMEDIATIONS=()

# --- BMad version (issue #64) --------------------------------------------------
# 7.x keeps uv, bmad-build-auto and render_skill.py, so the checks below all pass on
# it and the run only stopped at the first build-verify. tickets.py is looked at
# first: a project upgraded from 6.x may still have the 6.x manifest.yaml.
BMAD_VERSION="unknown"
BMAD_MAJOR="unknown"
INSTALL_HINT="npx bmad-method@6 install（不带 @6 会装到 7.x）"
MANIFEST="$ROOT/_bmad/_config/manifest.yaml"
if [ -f "$ROOT/_bmad/method/scripts/tickets.py" ]; then
    BMAD_MAJOR=7
    BMAD_VERSION="7.x"
    INSTALL_HINT="npx bmad-method install，再在会话里跑 /bmad setup"
elif [ -f "$MANIFEST" ]; then
    v="$(awk '/^installation:/{f=1;next} f&&/^[^ ]/{f=0} f&&/^[ ]+version:/{print $2; exit}' "$MANIFEST" | tr -d '"'"'")"
    [ -n "$v" ] && BMAD_VERSION="$v"
    case "$v" in [0-9]*.*) BMAD_MAJOR="${v%%.*}" ;; *) BMAD_MAJOR=6 ;; esac
fi
echo "BMAD_VERSION=$BMAD_VERSION"
echo "BMAD_MAJOR=$BMAD_MAJOR"
case "$BMAD_MAJOR" in
    6|7) ;;
    unknown)
        FAIL=1
        REMEDIATIONS+=("认不出 BMad 的版本：_bmad/_config/manifest.yaml 和 _bmad/method/scripts/tickets.py 都没有。在项目根跑 npx bmad-method@6 install 装 6.x（不带 @6 会装到 7.x）")
        ;;
    [0-5])
        FAIL=1
        REMEDIATIONS+=("BMad ${BMAD_VERSION} 太旧（需要 6.11 以上的 6.x）：在项目根跑 npx bmad-method@6 install 升级")
        ;;
    *)
        FAIL=1
        REMEDIATIONS+=("这个项目装的是 BMad ${BMAD_VERSION}，super-harness 只支持 6.11 以上的 6.x 和 7.x")
        ;;
esac

# --- uv ------------------------------------------------------------------------
if command -v uv >/dev/null 2>&1; then
    echo "UV=ok"
else
    echo "UV=missing"
    FAIL=1
    REMEDIATIONS+=("安装 uv（BMad 6.12 skill 启动依赖）：curl -LsSf https://astral.sh/uv/install.sh | sh  或  pipx install uv，然后确认新 shell 里 command -v uv 有输出")
fi

# --- bmad-build-auto skill + render script ---------------------------------
SKILL=""
for cand in "$ROOT/.claude/skills/bmad-build-auto/SKILL.md" "$HOME/.claude/skills/bmad-build-auto/SKILL.md"; do
    if [ -f "$cand" ]; then SKILL="$cand"; break; fi
done
if [ -n "$SKILL" ]; then
    echo "BUILD_AUTO_SKILL=$SKILL"
else
    echo "BUILD_AUTO_SKILL=missing"
    FAIL=1
    REMEDIATIONS+=("bmad-build-auto 未安装（需要 BMad ≥ 6.11）：在项目根跑 ${INSTALL_HINT}")
fi
if [ -f "$ROOT/_bmad/scripts/render_skill.py" ]; then
    echo "RENDER_SCRIPT=ok"
else
    echo "RENDER_SCRIPT=missing"
    FAIL=1
    REMEDIATIONS+=("_bmad/scripts/render_skill.py 缺失：BMad 安装不完整或低于 6.11，重跑 ${INSTALL_HINT}")
fi

# --- nested subagent depth ---------------------------------------------------
DEPTH="${CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH:-}"
if [ -z "$DEPTH" ]; then
    for f in "$ROOT/.claude/settings.local.json" "$ROOT/.claude/settings.json" "$HOME/.claude/settings.json"; do
        [ -f "$f" ] || continue
        d="$(python3 -c 'import json,sys
try:
    print((json.load(open(sys.argv[1])).get("env") or {}).get("CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH",""))
except Exception:
    print("")' "$f" 2>/dev/null)"
        if [ -n "$d" ]; then DEPTH="$d"; break; fi
    done
fi
if [ -z "$DEPTH" ]; then
    echo "SUBAGENT_DEPTH=default"
else
    echo "SUBAGENT_DEPTH=$DEPTH"
    case "$DEPTH" in
        ''|*[!0-9]*) ;;
        *)
            if [ "$DEPTH" -lt 2 ]; then
                FAIL=1
                REMEDIATIONS+=("CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=$DEPTH 关掉了嵌套子 agent；harness dispatch 的 subagent 里 bmad-build-auto 还要再起子 agent，至少需要 2（删掉该设置即用默认 3）")
            fi
            ;;
    esac
fi

# --- codex layer mounted in bmad-build-auto (informational) -----------------
CODEX_IDS="$(PYTHONDONTWRITEBYTECODE=1 python3 - "$ROOT" "$SCRIPT_DIR" <<'PYEOF' 2>/dev/null
import sys
sys.path.insert(0, sys.argv[2])
try:
    import harness_spec
    ids = harness_spec.build_auto_codex_layer_ids(sys.argv[1])
    print(",".join(ids) if ids else "none")
except Exception:
    print("none")
PYEOF
)"
echo "CODEX_IN_BUILD=${CODEX_IDS:-none}"

# --- BMad 7.x: ticket tree + customization keys (issue #64) ------------------
if [ "$BMAD_MAJOR" = 7 ] && command -v uv >/dev/null 2>&1; then
    V7_OUT="$(PYTHONDONTWRITEBYTECODE=1 python3 - "$ROOT" "$SCRIPT_DIR" <<'PYEOF' 2>&1
import sys
sys.path.insert(0, sys.argv[2])
import harness_bmad
import harness_spec
for k in harness_spec.stale_build_auto_keys(sys.argv[1]):
    hint = "，7.x 里改成 quick_lenses / thorough_lenses，codex 挂在 thorough_lenses 下" if k.endswith("review_layers") else ""
    print(f"FIX=bmad-build-auto 不认识自定义配置 {k}{hint}；留着的话 B1 一启动就 HALT")
for n in harness_bmad.broken_skill_links(sys.argv[1])[:1]:
    print(f"FIX=.claude/skills/{n} 是断链（文件应在 .agents/skills），重装 BMad 或检查 .agents/skills 有没有被删")
try:
    b = harness_bmad.board(sys.argv[1])
    print("TICKETS=ok")
    for name, why in b["skipped"]:
        print(f"TICKETS_SKIPPED={name}（{why}）")
except harness_bmad.BmadError as e:
    print("TICKETS=fail")
    print(f"FIX=ticket 树读不出来：{e}。没有 initiative 的先让 Sofia（/bmad-agent-po）建；有几个的用 /bmad 设 active initiative")
PYEOF
)"
    while IFS= read -r ln; do
        case "$ln" in
            FIX=*) FAIL=1; REMEDIATIONS+=("${ln#FIX=}") ;;
            TICKETS*) echo "$ln" ;;
            '') ;;
            *) FAIL=1; REMEDIATIONS+=("BMad 7.x 检查出错：$ln") ;;
        esac
    done <<< "$V7_OUT"
fi

# --- legacy skills (informational) ------------------------------------------
if [ -f "$ROOT/.claude/skills/bmad-dev-story/SKILL.md" ] || [ -f "$ROOT/.claude/skills/bmad-create-story/SKILL.md" ]; then
    echo "LEGACY_SKILLS=present"
else
    echo "LEGACY_SKILLS=absent"
fi

if [ "$FAIL" -eq 0 ]; then
    echo "STATUS=ok"
    exit 0
fi
echo "STATUS=fail"
for r in "${REMEDIATIONS[@]}"; do
    echo "REMEDIATION=$r"
done
exit 1
