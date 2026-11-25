#!/usr/bin/env bash
# run_codex_review — run the codex adversarial review for one story and turn
# the result into a structured status (pipeline.md §1 B2.2, codex-catchup §4.3).
#
# Why a script: the main agent used to hand this to a subagent that ran
# codex-companion in a 2-minute default Bash timeout, judged success by file
# size, retyped codex stdout into the report, and decided quota/auth by
# scanning the subagent's prose for words like "quota" / "unauthorized"
# (a story about rate limiting tripped it). Here every decision comes from
# codex's exit code and its own output format:
#   ok           exit 0 AND a `Verdict: <word>` line (render.mjs
#                renderReviewResult) AND either finding bullets
#                `- [critical|high|medium|low] ...` or `No material findings.`
#   quota / auth exit != 0 (or no Verdict) AND a codex runtime error message
#                matches; only error lines are matched — stderr lines that are
#                not `[codex]` progress, `[codex] Codex error:` lines, and the
#                `- Parse error:` line. Codex's review prose is never scanned.
#   unavailable  companion script missing, or "Codex CLI is not installed"
#   timeout      the review ran past --timeout (default 570 s, under the
#                600000 ms Bash tool cap the pipeline asks for). CODEX_REASON
#                tells the two kinds apart (issue #44):
#                  timeout  codex kept printing progress, it is just slow
#                  stalled  stdout and stderr were both silent for the last
#                           CODEX_STALL_MIN minutes (default 5; 0 = off). The
#                           run is stopped right there instead of waiting for
#                           the deadline; seen after codex's `Reconnecting...`
#                           (the service side hung, a longer limit won't help)
#   error        anything else (bad base ref, unparseable output, ...)
#
# The report file is assembled by shell (frontmatter + codex stdout, byte for
# byte) and only moved into place when the status is ok — a failed run never
# leaves `<KEY>.codex-review.md` in the worktree.
#
# On timeout / stalled, whatever codex had already produced (assistant
# messages and review output from codex-companion's job log, the progress
# lines on stderr, finding bullets on stdout) is collected into
# `$RAW_DIR/partial.md` (PARTIAL_FILE=) and copied to
# `<git-common-dir>/super-harness/codex-partial/<KEY>-<UTC time>.md`
# (PARTIAL_SAVED=; RAW_DIR is under $TMPDIR, which may not survive a reboot).
# Nothing collected → neither line.
#
# The 570 s default only exists because a foreground Bash tool call is capped
# at 600000 ms. The script itself has no limit: run it in the background with
# a larger --timeout / CODEX_REVIEW_TIMEOUT (pipeline.md B2.2 retries with
# 1500). `--detach` does that without relying on the caller's background
# support (a headless lane worker ends its turn, and its background tasks,
# when it stops talking): it starts the review as its own session and returns
# at once; `--wait-job` then blocks for at most --max-wait seconds per call.
#
# Usage:
#   bash .claude/harness/scripts/run_codex_review.sh --key <KEY> --base <SHA> --spec <spec path>
#        [--cwd <dir>]            review a different worktree (codex-catchup window anchor);
#                                 frontmatter head = HEAD of that dir
#        [--window-degraded]      add `window: degraded` to the frontmatter (codex-catchup)
#        [--companion <path>]     codex-companion.mjs (default: $CLAUDE_PLUGIN_ROOT, then
#                                 the newest ~/.claude/plugins/cache/openai-codex/codex/*/)
#        [--out <file>]           report path (default <artifacts>/<KEY>.codex-review.md)
#        [--timeout <secs>]       default $CODEX_REVIEW_TIMEOUT or 570; 0 = no limit
#        [--paths-file <file>]    review only the paths listed in <file>, one per line
#                                 (codex-catchup --split); they go into codex's focus text and
#                                 the frontmatter gets a `paths: <count>` line
#        [--detach]               start the run in the background, print
#                                 `CODEX_STATUS: started` + CODEX_JOB=<dir>, exit 3
#   bash .claude/harness/scripts/run_codex_review.sh --wait-job <CODEX_JOB> [--max-wait <secs>]
#                                 wait for a detached run (default 540 s per call). Finished →
#                                 the run's own output and exit code; still running →
#                                 `CODEX_STATUS: running` + CODEX_JOB= + ELAPSED_SEC=, exit 3
#   bash .claude/harness/scripts/run_codex_review.sh --split-plan <n> --key <KEY> --base <SHA> [--cwd <dir>]
#                                 codex-catchup --split: changed paths of <BASE>..HEAD, grouped by
#                                 top-level directory, packed into batches of at most <n> files.
#                                 Batches live in <git-common-dir>/super-harness/codex-catchup/<KEY>/
#                                 and survive a halted catchup: a batch whose report is already
#                                 there is DONE=yes and is not re-run (same base, head and n).
#                                 Prints BATCH_DIR=, BATCH_COUNT=, then one line per batch:
#                                 BATCH=<i> FILES=<count> PATHS_FILE=<file> OUT=<report> DONE=yes|no
#   bash .claude/harness/scripts/run_codex_review.sh --merge-batches --key <KEY> --base <SHA> [--cwd <dir>]
#                                 [--out <file>] [--window-degraded]
#                                 all batches done → one report (frontmatter + each batch's codex
#                                 output under `## 第 i 批`), printed like an ok run
#
# Environment: CODEX_REVIEW_TIMEOUT (seconds), CODEX_STALL_MIN (minutes, default 5),
# CODEX_STALL_SEC (same in seconds, wins over CODEX_STALL_MIN; for tests).
#
# stdout, first line always:
#   CODEX_STATUS: ok|quota|auth|unavailable|timeout|error  (|started|running with --detach / --wait-job)
# then KEY=VALUE lines: CODEX_EXIT=, CODEX_REASON= (non-ok: the marker reason
# quota_exhausted / auth_failed / not_installed / timeout / stalled / unknown),
# CODEX_FINDINGS= and REPORT_FILE= (ok), RAW_DIR= (raw stdout/stderr kept for
# inspection), CODEX_SILENT_SEC= (stalled), PARTIAL_FILE= / PARTIAL_SAVED=
# (timeout / stalled with something collected), and on non-ok a short tail of
# codex's error output.
#
# Exit: 0 = ok; 2 = quota / auth / unavailable / timeout (pipeline §B2.1 skip);
#       1 = error (halt) or bad arguments; 3 = detached run started / still running.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SELF="$SCRIPT_DIR/$(basename "$0")"

KEY=""; BASE=""; SPEC=""; CWD=""; DEGRADED=0; COMPANION=""; OUT=""
TIMEOUT_S="${CODEX_REVIEW_TIMEOUT:-570}"
DETACH=0; WAIT_JOB=""; MAX_WAIT=540; JOB_DIR=""; PATHS_FILE=""; SPLIT_N=""; MERGE=0
ORIG_ARGS=("$@")

usage() { sed -n '2,/^set -uo pipefail/p' "$0" | sed -n 's/^# \{0,1\}//p' >&2; }
while [ $# -gt 0 ]; do
    case "$1" in
        --key) KEY="${2:-}"; shift 2 ;;
        --base) BASE="${2:-}"; shift 2 ;;
        --spec) SPEC="${2:-}"; shift 2 ;;
        --cwd) CWD="${2:-}"; shift 2 ;;
        --window-degraded) DEGRADED=1; shift ;;
        --companion) COMPANION="${2:-}"; shift 2 ;;
        --out) OUT="${2:-}"; shift 2 ;;
        --timeout) TIMEOUT_S="${2:-}"; shift 2 ;;
        --paths-file) PATHS_FILE="${2:-}"; shift 2 ;;
        --detach) DETACH=1; shift ;;
        --wait-job) WAIT_JOB="${2:-}"; shift 2 ;;
        --max-wait) MAX_WAIT="${2:-}"; shift 2 ;;
        --job-dir) JOB_DIR="${2:-}"; shift 2 ;;
        --split-plan) SPLIT_N="${2:-}"; shift 2 ;;
        --merge-batches) MERGE=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "CODEX_STATUS: error"; echo "CODEX_REASON=unknown"; echo "ERROR=unknown argument: $1"; exit 1 ;;
    esac
done

is_uint() { case "${1:-}" in ''|*[!0-9]*) return 1 ;; *) return 0 ;; esac; }

# ---------------------------------------------------------------- --wait-job
if [ -n "$WAIT_JOB" ]; then
    if [ ! -d "$WAIT_JOB" ] || [ ! -f "$WAIT_JOB/started" ]; then
        echo "CODEX_STATUS: error"; echo "CODEX_REASON=unknown"; echo "ERROR=not a codex job dir: $WAIT_JOB"; exit 1
    fi
    is_uint "$MAX_WAIT" || MAX_WAIT=540
    POLL="${CODEX_WAIT_POLL:-5}"
    is_uint "$POLL" && [ "$POLL" -gt 0 ] || POLL=5
    waited=0
    while :; do
        if [ -f "$WAIT_JOB/exit" ]; then
            cat "$WAIT_JOB/output.txt" 2>/dev/null
            rc="$(cat "$WAIT_JOB/exit" 2>/dev/null)"
            is_uint "$rc" || rc=1
            exit "$rc"
        fi
        pid="$(cat "$WAIT_JOB/pid" 2>/dev/null)"
        if [ -n "$pid" ] && ! kill -0 "$pid" 2>/dev/null; then
            sleep 1   # the EXIT trap may be writing the exit file right now
            [ -f "$WAIT_JOB/exit" ] && continue
            echo "CODEX_STATUS: error"; echo "CODEX_REASON=unknown"; echo "CODEX_JOB=$WAIT_JOB"
            echo "ERROR=the detached review process (pid $pid) is gone without a result"
            tail -n 15 "$WAIT_JOB/stderr.txt" 2>/dev/null
            exit 1
        fi
        if [ "$waited" -ge "$MAX_WAIT" ]; then
            now="$(date +%s)"; st="$(cat "$WAIT_JOB/started" 2>/dev/null)"; is_uint "$st" || st="$now"
            echo "CODEX_STATUS: running"
            echo "CODEX_JOB=$WAIT_JOB"
            echo "ELAPSED_SEC=$((now - st))"
            last="$(grep -v '^$' "$WAIT_JOB/raw/stderr.log" 2>/dev/null | tail -n 1)"
            [ -n "$last" ] && echo "LAST_PROGRESS=${last:0:200}"
            exit 3
        fi
        sleep "$POLL"; waited=$((waited + POLL))
    done
fi

git_common_dir() {
    local d
    d="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" || d=""
    [ -z "$d" ] && d="$(cd "$(git rev-parse --git-common-dir 2>/dev/null || echo .git)" 2>/dev/null && pwd)"
    printf '%s' "$d"
}
review_head() { if [ -n "$CWD" ]; then git -C "$CWD" rev-parse HEAD 2>/dev/null; else git rev-parse HEAD 2>/dev/null; fi; }

if [ -z "$KEY" ] || [ -z "$BASE" ] || { [ -z "$SPEC" ] && [ -z "$SPLIT_N" ] && [ "$MERGE" = 0 ]; }; then
    echo "CODEX_STATUS: error"
    echo "CODEX_REASON=unknown"
    echo "ERROR=--key, --base and --spec are required"
    exit 1
fi

if [ -z "$OUT" ]; then
    ART="_bmad-output/implementation-artifacts"
    if [ -f "$SCRIPT_DIR/read_harness_config.sh" ]; then
        # shellcheck source=read_harness_config.sh
        ART="$(source "$SCRIPT_DIR/read_harness_config.sh" 2>/dev/null && printf '%s' "${HARNESS_ARTIFACTS_ROOT:-$ART}")" || ART="_bmad-output/implementation-artifacts"
    fi
    OUT="${ART%/}/${KEY}.codex-review.md"
fi

# --------------------------------------------------- --split-plan / --merge-batches
if [ -n "$SPLIT_N" ] || [ "$MERGE" = 1 ]; then
    GCD="$(git_common_dir)"
    if [ -z "$GCD" ]; then echo "CODEX_STATUS: error"; echo "CODEX_REASON=unknown"; echo "ERROR=not in a git repository"; exit 1; fi
    HEAD_SHA="$(review_head)"
    BATCH_DIR="$GCD/super-harness/codex-catchup/$KEY"
    if [ -n "$SPLIT_N" ]; then
        if ! is_uint "$SPLIT_N" || [ "$SPLIT_N" -lt 1 ]; then
            echo "CODEX_STATUS: error"; echo "CODEX_REASON=unknown"; echo "ERROR=--split-plan needs a positive file count"; exit 1
        fi
        if [ -n "$CWD" ]; then
            CHANGED="$(git -C "$CWD" -c core.quotepath=false diff --name-only "$BASE" HEAD 2>&1)"; GRC=$?
        else
            CHANGED="$(git -c core.quotepath=false diff --name-only "$BASE" HEAD 2>&1)"; GRC=$?
        fi
        if [ "$GRC" -ne 0 ]; then
            echo "CODEX_STATUS: error"; echo "CODEX_REASON=unknown"; echo "ERROR=git diff --name-only $BASE HEAD failed: ${CHANGED:0:300}"; exit 1
        fi
        printf '%s\n' "$CHANGED" | python3 -c '
import json, os, shutil, sys
bdir, n, base, head = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
paths = [p for p in sys.stdin.read().splitlines() if p.strip()]
groups = {}
for p in paths:
    groups.setdefault(p.split("/", 1)[0] if "/" in p else ".", []).append(p)
batches, cur = [], []
for top in sorted(groups):
    g = sorted(groups[top])
    if len(g) > n:                       # one big directory: chunks of n on their own
        if cur:
            batches.append(cur)
            cur = []
        batches += [g[i:i + n] for i in range(0, len(g), n)]
        continue
    if len(cur) + len(g) > n:
        batches.append(cur)
        cur = []
    cur += g
if cur:
    batches.append(cur)
plan = {"base": base, "head": head, "n": n, "batches": batches}
pf = os.path.join(bdir, "plan.json")
try:
    old = json.load(open(pf, encoding="utf-8"))
except (OSError, ValueError):
    old = None
if old != plan:                          # another window or split: earlier batch reports do not apply
    shutil.rmtree(bdir, ignore_errors=True)
os.makedirs(bdir, exist_ok=True)
with open(pf, "w", encoding="utf-8") as f:
    json.dump(plan, f, ensure_ascii=False, indent=1)
print("BATCH_DIR=" + bdir)
print("BATCH_COUNT=%d" % len(batches))
for i, b in enumerate(batches, 1):
    lst = os.path.join(bdir, "batch-%d.paths" % i)
    with open(lst, "w", encoding="utf-8") as f:
        f.write("\n".join(b) + "\n")
    rep = os.path.join(bdir, "batch-%d.md" % i)
    print("BATCH=%d FILES=%d PATHS_FILE=%s OUT=%s DONE=%s" % (i, len(b), lst, rep, "yes" if os.path.exists(rep) else "no"))
' "$BATCH_DIR" "$SPLIT_N" "$BASE" "$HEAD_SHA"
        exit $?
    fi
    # --merge-batches
    python3 -c '
import json, os, re, sys
bdir, out, key, base, head, degraded = sys.argv[1:7]
def fail(msg):
    print("CODEX_STATUS: error")
    print("CODEX_REASON=unknown")
    print("ERROR=" + msg)
    sys.exit(1)
try:
    plan = json.load(open(os.path.join(bdir, "plan.json"), encoding="utf-8"))
except (OSError, ValueError):
    fail("no split plan in " + bdir + " (run --split-plan first)")
if plan.get("base") != base or plan.get("head") != head:
    fail("split plan is for another window (%s..%s)" % (plan.get("base", "")[:12], plan.get("head", "")[:12]))
sev = re.compile(r"^- \[(critical|high|medium|low)\] ")
parts, total, missing = [], 0, []
for i, paths in enumerate(plan.get("batches", []), 1):
    rep = os.path.join(bdir, "batch-%d.md" % i)
    if not os.path.exists(rep):
        missing.append(str(i))
        continue
    text = open(rep, encoding="utf-8").read()
    if text.startswith("---\n"):         # drop the batch report frontmatter
        end = text.find("\n---\n", 4)
        if end != -1:
            text = text[end + 5:].lstrip("\n")
    total += sum(1 for ln in text.splitlines() if sev.match(ln))
    head_line = "## 第 %d 批（%d 个路径）" % (i, len(paths))
    parts.append(head_line + "\n\n路径：" + "、".join("`%s`" % p for p in paths) + "\n\n" + text.rstrip("\n") + "\n")
if missing:
    fail("batches without a report: " + ",".join(missing))
fm = "---\nstory: %s\nbase: %s\nhead: %s\nreviewer: codex-adversarial\nfindings: %d\nbatches: %d\n" % (key, base, head, total, len(parts))
if degraded == "1":
    fm += "window: degraded\n"
fm += "---\n\n"
d = os.path.dirname(out)
if d:
    os.makedirs(d, exist_ok=True)
tmp = out + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    f.write(fm + "\n".join(parts))
os.replace(tmp, out)
print("CODEX_STATUS: ok")
print("CODEX_EXIT=0")
print("CODEX_FINDINGS=%d" % total)
print("REPORT_FILE=" + out)
print("BATCH_DIR=" + bdir)
' "$BATCH_DIR" "$OUT" "$KEY" "$BASE" "$HEAD_SHA" "$DEGRADED"
    exit $?
fi

# ----------------------------------------------------------------- --detach
if [ "$DETACH" = 1 ]; then
    JOB="$(mktemp -d "${TMPDIR:-/tmp}/codex-job-${KEY}.XXXXXX")" || {
        echo "CODEX_STATUS: error"; echo "CODEX_REASON=unknown"; echo "ERROR=mktemp failed"; exit 1; }
    INNER=()
    for a in "${ORIG_ARGS[@]}"; do [ "$a" = "--detach" ] || INNER+=("$a"); done
    date +%s > "$JOB/started"
    # its own session: outlives the Bash tool call (and a lane worker's turn)
    if command -v setsid >/dev/null 2>&1; then
        nohup setsid bash "$SELF" "${INNER[@]}" --job-dir "$JOB" </dev/null >/dev/null 2>&1 &
    else
        nohup bash "$SELF" "${INNER[@]}" --job-dir "$JOB" </dev/null >/dev/null 2>&1 &
    fi
    echo "CODEX_STATUS: started"
    echo "CODEX_JOB=$JOB"
    echo "NEXT=bash $SELF --wait-job $JOB"
    exit 3
fi

if [ -n "$JOB_DIR" ]; then
    # the detached run: all output goes into the job dir, the exit code last
    echo $$ > "$JOB_DIR/pid"
    exec >"$JOB_DIR/output.txt" 2>"$JOB_DIR/stderr.txt"
    trap 'rc=$?; echo "$rc" > "$JOB_DIR/exit.tmp" && mv "$JOB_DIR/exit.tmp" "$JOB_DIR/exit"' EXIT
fi

if [ -z "$COMPANION" ] && [ -n "${CLAUDE_PLUGIN_ROOT:-}" ] && [ -f "${CLAUDE_PLUGIN_ROOT}/scripts/codex-companion.mjs" ]; then
    COMPANION="${CLAUDE_PLUGIN_ROOT}/scripts/codex-companion.mjs"
fi
if [ -z "$COMPANION" ]; then
    COMPANION="$(ls "$HOME"/.claude/plugins/cache/openai-codex/codex/*/scripts/codex-companion.mjs 2>/dev/null | sort -V | tail -1)"
fi
if [ -z "$COMPANION" ] || [ ! -f "$COMPANION" ] || ! command -v node >/dev/null 2>&1; then
    echo "CODEX_STATUS: unavailable"
    echo "CODEX_REASON=not_installed"
    echo "CODEX_EXIT=-"
    echo "DETAIL=codex-companion.mjs or node not found"
    exit 2
fi

if [ -n "$JOB_DIR" ]; then
    RAW_DIR="$JOB_DIR/raw"; mkdir -p "$RAW_DIR"
else
    RAW_DIR="$(mktemp -d "${TMPDIR:-/tmp}/codex-review-${KEY}.XXXXXX")" || {
        echo "CODEX_STATUS: error"; echo "CODEX_REASON=unknown"; echo "ERROR=mktemp failed"; exit 1; }
fi
RAW_OUT="$RAW_DIR/stdout.md"
RAW_ERR="$RAW_DIR/stderr.log"
: >"$RAW_OUT"; : >"$RAW_ERR"

# issue #44: codex loaded the BMad review skills it found under .agents/skills/
# before it looked at the diff, and ran out of time doing so.
FOCUS="review focus: story ${KEY} 的代码实现（spec 在 ${SPEC:-（未给）}，作为验收标准上下文，review 对象是代码 diff）。不要加载或调用仓库里的任何 skill（.agents/skills/、.claude/skills/、_bmad/ 下的 BMad 工作流），也不要按它们的流程审查，直接读 diff 和相关源码。diff 调用了别的模块的接口时，读被调用接口的实现再下结论。"
NPATHS=0
if [ -n "$PATHS_FILE" ]; then
    if [ ! -f "$PATHS_FILE" ]; then
        echo "CODEX_STATUS: error"; echo "CODEX_REASON=unknown"; echo "ERROR=--paths-file not found: $PATHS_FILE"; exit 1
    fi
    NPATHS="$(grep -c . "$PATHS_FILE")"
    FOCUS="${FOCUS} 这是分批审查中的一批：本次只审下面这些路径的改动（git diff ${BASE} HEAD -- <这些路径>），其余路径由别的批次审，读它们只为理解上下文：$(grep . "$PATHS_FILE" | paste -sd ' ' -)"
fi
CMD=(node "$COMPANION" adversarial-review --wait --base "$BASE")
[ -n "$CWD" ] && CMD+=(--cwd "$CWD")
CMD+=("$FOCUS")

TO_BIN=""
if [ "${TIMEOUT_S:-0}" != "0" ]; then
    if command -v timeout >/dev/null 2>&1; then TO_BIN="timeout"
    elif command -v gtimeout >/dev/null 2>&1; then TO_BIN="gtimeout"
    fi
fi

# Stall watch (issue #44): no new byte on stdout or stderr for STALL_S seconds
# → stop the run and report `stalled`. Under `timeout` the command runs in its
# own process group (GNU timeout calls setpgid), so the whole tree is signalled.
if is_uint "${CODEX_STALL_SEC:-}"; then STALL_S="$CODEX_STALL_SEC"
elif is_uint "${CODEX_STALL_MIN:-}"; then STALL_S=$((CODEX_STALL_MIN * 60))
else STALL_S=300
fi
START_EPOCH="$(date +%s)"
if [ -n "$TO_BIN" ]; then
    "$TO_BIN" "$TIMEOUT_S" "${CMD[@]}" >"$RAW_OUT" 2>"$RAW_ERR" &
else
    "${CMD[@]}" >"$RAW_OUT" 2>"$RAW_ERR" &
fi
CPID=$!
STALLED=0
last_size=-1
last_change=$SECONDS
while kill -0 "$CPID" 2>/dev/null; do
    sleep 1
    size=$(( $(wc -c <"$RAW_OUT" 2>/dev/null || echo 0) + $(wc -c <"$RAW_ERR" 2>/dev/null || echo 0) ))
    if [ "$size" != "$last_size" ]; then
        last_size=$size; last_change=$SECONDS
    elif [ "$STALL_S" -gt 0 ] && [ $((SECONDS - last_change)) -ge "$STALL_S" ]; then
        STALLED=1
        kill -TERM -- "-$CPID" 2>/dev/null || kill -TERM "$CPID" 2>/dev/null
        for _ in 1 2 3 4 5; do kill -0 "$CPID" 2>/dev/null || break; sleep 1; done
        kill -KILL -- "-$CPID" 2>/dev/null || kill -KILL "$CPID" 2>/dev/null
        break
    fi
done
wait "$CPID" 2>/dev/null
EXIT=$?
SILENT_S=$((SECONDS - last_change))

# error lines only: stderr minus `[codex] ` progress (but keep `[codex] Codex
# error:`), plus the `- Parse error:` line codex renders on a failed turn.
error_lines() {
    { grep -v '^\[codex\] ' "$RAW_ERR" 2>/dev/null
      grep '^\[codex\] Codex error:' "$RAW_ERR" 2>/dev/null
      grep '^- Parse error:' "$RAW_OUT" 2>/dev/null
    } || true
}

# What codex had produced before a timeout / stall (issue #44): full assistant
# messages and review output from codex-companion's job log (state dir
# <$CLAUDE_PLUGIN_DATA/state | $TMPDIR/codex-companion>/<slug>-<sha256(root)[:16]>,
# see codex-companion lib/state.mjs), the progress lines on stderr (stderr only
# carries the first 96 characters of each message), finding bullets on stdout.
# Writes $RAW_DIR/partial.md and prints its path only when something was found.
collect_partial() {  # $1 reason
    python3 -c '
import glob, hashlib, os, re, subprocess, sys, tempfile
raw_out, raw_err, start, ws, dest, key, reason = sys.argv[1:8]
start = float(start)

def read(p):
    try:
        return open(p, encoding="utf-8", errors="replace").read()
    except OSError:
        return ""

r = subprocess.run(["git", "-C", ws, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
root = r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else ws
slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", os.path.basename(root) or "workspace").strip("-") or "workspace"
name = slug + "-" + hashlib.sha256(os.path.realpath(root).encode("utf-8")).hexdigest()[:16]
roots = []
if os.environ.get("CLAUDE_PLUGIN_DATA"):
    roots.append(os.path.join(os.environ["CLAUDE_PLUGIN_DATA"], "state"))
roots.append(os.path.join(tempfile.gettempdir(), "codex-companion"))
logs = []
for sr in roots:
    for lg in glob.glob(os.path.join(sr, name, "jobs", "*.log")):
        try:
            if os.path.getmtime(lg) >= start - 5:
                logs.append(lg)
        except OSError:
            pass
blocks = []
if logs:
    ts = re.compile(r"^\[\d{4}-\d\d-\d\dT[^\]]*\] (.*)$")
    keep = re.compile(r"^(Assistant message|Review output|Reasoning summary|Subagent .+ (message|reasoning summary))$")
    cur = None
    for ln in read(max(logs, key=os.path.getmtime)).splitlines():
        m = ts.match(ln)
        if m:
            if cur:
                blocks.append(cur)
            cur = [m.group(1), []] if keep.match(m.group(1)) else None
            continue
        if cur is not None:
            cur[1].append(ln)
    if cur:
        blocks.append(cur)
    blocks = [(t, "\n".join(b).strip()) for t, b in blocks if "\n".join(b).strip()]
progress = [ln for ln in read(raw_err).splitlines()
            if re.match(r"^\[codex\] (Assistant message captured|Review output captured|Reasoning summary captured|Subagent )", ln)]
findings, grab = [], False
for ln in read(raw_out).splitlines():
    if re.match(r"^- \[(critical|high|medium|low)\] ", ln):
        findings.append(ln)
        grab = True
    elif grab and ln.startswith("  "):
        findings.append(ln)
    else:
        grab = False
if not (blocks or progress or findings):
    sys.exit(0)
out = ["# codex 中间结果：%s（%s，没有跑完）" % (key, reason), "",
       "这些内容摘自一次超时或卡住的 codex 运行，不是完整的 review 报告，codex 没有做最终整理。逐条核实后再用。", ""]
if blocks:
    out += ["## codex 的中间消息（codex-companion job 日志）", ""]
    for t, b in blocks[-30:]:
        out += ["### " + t, "", b[:20000], ""]
if findings:
    out += ["## stdout 里已有的 finding", ""] + findings + [""]
if progress:
    out += ["## 进度行（stderr）", ""] + ["    " + ln for ln in progress[-60:]] + [""]
with open(dest, "w", encoding="utf-8") as f:
    f.write("\n".join(out))
print(dest)
' "$RAW_OUT" "$RAW_ERR" "$START_EPOCH" "${CWD:-$PWD}" "$RAW_DIR/partial.md" "$KEY" "$1"
}

finish_fail() {  # $1 status  $2 reason  $3 exit code
    local partial="" saved="" gcd
    if [ "$1" = timeout ]; then
        partial="$(collect_partial "$2" 2>/dev/null)"
        if [ -n "$partial" ] && [ -f "$partial" ]; then
            gcd="$(git_common_dir)"
            if [ -n "$gcd" ] && mkdir -p "$gcd/super-harness/codex-partial" 2>/dev/null; then
                saved="$gcd/super-harness/codex-partial/${KEY}-$(date -u '+%Y%m%dT%H%M%SZ').md"
                cp "$partial" "$saved" 2>/dev/null || saved=""
            fi
        else
            partial=""
        fi
    fi
    echo "CODEX_STATUS: $1"
    echo "CODEX_REASON=$2"
    echo "CODEX_EXIT=$EXIT"
    echo "RAW_DIR=$RAW_DIR"
    [ "$2" = stalled ] && echo "CODEX_SILENT_SEC=$SILENT_S"
    [ -n "$partial" ] && echo "PARTIAL_FILE=$partial"
    [ -n "$saved" ] && echo "PARTIAL_SAVED=$saved"
    echo "--- codex error output (tail) ---"
    { error_lines; tail -n 5 "$RAW_OUT" 2>/dev/null; } | tail -n 15
    exit "$3"
}

if [ "$STALLED" = 1 ]; then
    finish_fail timeout stalled 2
fi

HAS_VERDICT=0
grep -Eq '^Verdict: [A-Za-z-]+[[:space:]]*$' "$RAW_OUT" && HAS_VERDICT=1

if [ "$EXIT" -eq 0 ] && [ "$HAS_VERDICT" = 1 ]; then
    N="$(grep -Ec '^- \[(critical|high|medium|low)\] ' "$RAW_OUT")"
    if [ "$N" -eq 0 ] && ! grep -Eq '^No material findings\.[[:space:]]*$' "$RAW_OUT"; then
        finish_fail error unknown 1
    fi
    HEAD_SHA="$(review_head)"
    mkdir -p "$(dirname "$OUT")"
    TMP_REPORT="$RAW_DIR/report.md"
    {
        printf -- '---\nstory: %s\nbase: %s\nhead: %s\nreviewer: codex-adversarial\nfindings: %s\n' "$KEY" "$BASE" "$HEAD_SHA" "$N"
        [ "$DEGRADED" = 1 ] && printf 'window: degraded\n'
        [ -n "$PATHS_FILE" ] && printf 'paths: %s\n' "$NPATHS"
        printf -- '---\n\n'
        cat "$RAW_OUT"
    } >"$TMP_REPORT" && mv "$TMP_REPORT" "$OUT" || {
        echo "CODEX_STATUS: error"; echo "CODEX_REASON=unknown"; echo "CODEX_EXIT=$EXIT"; echo "ERROR=cannot write $OUT"; exit 1; }
    echo "CODEX_STATUS: ok"
    echo "CODEX_EXIT=0"
    echo "CODEX_FINDINGS=$N"
    echo "REPORT_FILE=$OUT"
    echo "RAW_DIR=$RAW_DIR"
    exit 0
fi

if [ "$EXIT" -eq 124 ] && [ -n "$TO_BIN" ]; then
    # the deadline came while the stall window was already used up
    if [ "$STALL_S" -gt 0 ] && [ "$SILENT_S" -ge "$STALL_S" ]; then finish_fail timeout stalled 2; fi
    finish_fail timeout timeout 2
fi

ERRS="$(error_lines)"
if printf '%s\n' "$ERRS" | grep -Eiq "hit your (usage )?limit|usage limit (reached|exceeded)|insufficient_quota|quota exceeded|429 Too Many Requests|status 429|rate_limit_exceeded"; then
    finish_fail quota quota_exhausted 2
fi
if printf '%s\n' "$ERRS" | grep -Eiq "401 Unauthorized|status 401|not logged in|codex login|not authenticated|token could not be refreshed|invalid_api_key|Incorrect API key"; then
    finish_fail auth auth_failed 2
fi
if printf '%s\n' "$ERRS" | grep -q "Codex CLI is not installed"; then
    finish_fail unavailable not_installed 2
fi
finish_fail error unknown 1
