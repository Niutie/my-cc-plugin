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
#   filtered     the service refused the content ("This content was flagged for
#                possible cybersecurity risk"), CODEX_REASON=content_filter
#                (issue #61); the same diff often passes on a second try
#   error        anything else (bad base ref, unparseable output, ...)
#
# A diff of CODEX_DETACH_LINES changed lines or more (default 4000, 0 = off)
# does not fit a foreground call (issue #56: 4 of 8 such runs failed there): a
# run started without --timeout / --detach then detaches itself with a 1500 s
# limit and answers `CODEX_STATUS: started`, exit 3; go on with --wait-job.
#
# Commits whose content is not the story's own work (a seed copied verbatim, a
# vendor import) can be left out (issue #56): --exclude-commit <sha>, or
# `codex_exclude_commits: [<sha>, ...]` in the spec frontmatter. codex is then given
# base' = BASE plus those files as the commit left them, and a head' with HEAD's
# tree on top of it, in a temporary worktree. `base:` / `head:` in the report stay
# the real ones; how the scope was built is in the frontmatter (synthetic_base,
# excluded_commits, excluded_files, reviewed_files) and in the closing section.
#
# When every changed file outside the artifacts directory is a document, codex is asked
# to review the documents themselves (issue #60), frontmatter `focus: document`.
# `codex_focus: document|code` in the spec frontmatter overrides the detection.
#
# codex-companion leaves its app-server broker running, registered under the
# directory it ran in. For a linked worktree nobody would ever stop it, so the
# run closes it at the end (issue #54). The main worktree's broker belongs to the
# Claude session and is left alone.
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
#        [--exclude-commit <sha>] leave out what this commit brought in (repeatable)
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
#        [--allow-missing]        batches without a report (codex kept refusing them) are named
#                                 in the report and in `batches_missing:` instead of an error
#   bash .claude/harness/scripts/run_codex_review.sh --write-diff <file> --key <KEY> --base <SHA> [--cwd <dir>]
#                                 the whole BASE..HEAD diff for the stand-in reviewer (issue #62):
#                                 every file, unfiltered, minus byte-for-byte copies and pure renames.
#                                 Prints DIFF_FILE=, DIFF_FILES=, DIFF_LINES=, IDENTICAL_FILES=
#   bash .claude/harness/scripts/run_codex_review.sh --close-broker --cwd <dir>
#                                 stop the broker registered for <dir> (which may be gone already)
#   bash .claude/harness/scripts/run_codex_review.sh --stale-brokers [--close]
#                                 list brokers whose --cwd no longer exists; --close stops them
#
# Environment: CODEX_REVIEW_TIMEOUT (seconds), CODEX_STALL_MIN (minutes, default 5),
# CODEX_STALL_SEC (same in seconds, wins over CODEX_STALL_MIN; for tests),
# CODEX_DETACH_LINES (default 4000).
#
# stdout, first line always:
#   CODEX_STATUS: ok|quota|auth|unavailable|timeout|filtered|error  (|started|running, see --wait-job)
# then KEY=VALUE lines: CODEX_EXIT=, CODEX_REASON= (non-ok: the marker reason
# quota_exhausted / auth_failed / not_installed / timeout / stalled / content_filter /
# unknown),
# CODEX_FINDINGS= and REPORT_FILE= (ok), RAW_DIR= (raw stdout/stderr kept for
# inspection), CODEX_SILENT_SEC= (stalled), PARTIAL_FILE= / PARTIAL_SAVED=
# (timeout / stalled with something collected), and on non-ok a short tail of
# codex's error output.
#
# Exit: 0 = ok; 2 = quota / auth / unavailable / timeout / filtered (pipeline §B2.1 skip);
#       1 = error (halt) or bad arguments; 3 = detached run started / still running.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SELF="$SCRIPT_DIR/$(basename "$0")"

KEY=""; BASE=""; SPEC=""; CWD=""; DEGRADED=0; COMPANION=""; OUT=""
TIMEOUT_S="${CODEX_REVIEW_TIMEOUT:-570}"
DETACH=0; WAIT_JOB=""; MAX_WAIT=540; JOB_DIR=""; PATHS_FILE=""; SPLIT_N=""; MERGE=0
TIMEOUT_GIVEN="${CODEX_REVIEW_TIMEOUT:+1}"; EXCLUDES=(); ALLOW_MISSING=0; WRITE_DIFF=""
CLOSE_BROKER=0; STALE_BROKERS=0; CLOSE_STALE=0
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
        --timeout) TIMEOUT_S="${2:-}"; TIMEOUT_GIVEN=1; shift 2 ;;
        --exclude-commit) EXCLUDES+=("${2:-}"); shift 2 ;;
        --allow-missing) ALLOW_MISSING=1; shift ;;
        --write-diff) WRITE_DIFF="${2:-}"; shift 2 ;;
        --close-broker) CLOSE_BROKER=1; shift ;;
        --stale-brokers) STALE_BROKERS=1; shift ;;
        --close) CLOSE_STALE=1; shift ;;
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

# ------------------------------------------------------------------- brokers
#
# codex-companion keeps <state root>/<slug>-<hash>/broker.json per workspace
# (lib/state.mjs, lib/broker-lifecycle.mjs): {endpoint, pidFile, logFile, sessionDir,
# pid}. The shutdown request is the one its SessionEnd hook sends; a broker that does
# not answer gets SIGTERM, but only when the pid still is a broker for that directory.
broker_py() {  # close <dir> | stale [close]
    PYTHONDONTWRITEBYTECODE=1 python3 - "$@" <<'PYEOF'
import glob, hashlib, json, os, re, signal, socket, subprocess, sys, tempfile, time

def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    r = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return not r.stdout.strip().startswith("Z")

def brokers():
    """[(pid, --cwd, --endpoint)] of the running app-server brokers of this user."""
    out = []
    r = subprocess.run(["ps", "-ww", "-U", str(os.getuid()), "-o", "pid=", "-o", "args="], capture_output=True, text=True, errors="replace")
    for ln in r.stdout.splitlines():
        m = re.match(r"\s*(\d+)\s+(.*)$", ln)
        if m and re.search(r"app-server-broker\.mjs\s+serve\b", m.group(2)):
            c = re.search(r"--cwd\s+(.*?)(?=\s+--(?:pid-file|endpoint)\b|$)", m.group(2))
            e = re.search(r"--endpoint\s+(\S+)", m.group(2))
            out.append((int(m.group(1)), c.group(1) if c else "", e.group(1) if e else ""))
    return out

def shutdown(endpoint, pid):
    if endpoint.startswith("unix:"):
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(3)
            s.connect(endpoint[5:])
            s.sendall(b'{"id":1,"method":"broker/shutdown","params":{}}\n')
            s.recv(4096)
            s.close()
        except OSError:
            pass
    for _ in range(30):
        if not alive(pid):
            return True
        time.sleep(0.1)
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass
    for _ in range(30):
        if not alive(pid):
            return True
        time.sleep(0.1)
    return False

def state_dirs(ws):
    r = subprocess.run(["git", "-C", ws, "rev-parse", "--show-toplevel"], capture_output=True, text=True) if os.path.isdir(ws) else None
    root = r.stdout.strip() if r and r.returncode == 0 and r.stdout.strip() else ws
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", os.path.basename(root) or "workspace").strip("-") or "workspace"
    name = slug + "-" + hashlib.sha256(os.path.realpath(root).encode("utf-8")).hexdigest()[:16]
    roots = [os.path.join(tempfile.gettempdir(), "codex-companion")]
    if os.environ.get("CLAUDE_PLUGIN_DATA"):
        roots.append(os.path.join(os.environ["CLAUDE_PLUGIN_DATA"], "state"))
    roots += glob.glob(os.path.expanduser("~/.claude/plugins/data/*codex*/state"))
    return root, [os.path.join(x, name) for x in dict.fromkeys(roots)]

if sys.argv[1] == "close":
    root, dirs = state_dirs(os.path.abspath(sys.argv[2]))
    same = {root, os.path.realpath(root)}
    closed, left = [], []
    for pid, cwd, ep in brokers():
        if cwd in same or os.path.realpath(cwd) in same:
            (closed if shutdown(ep, pid) else left).append(str(pid))
    for d in dirs:
        f = os.path.join(d, "broker.json")
        try:
            rec = json.load(open(f, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if left:
            continue
        for p in (rec.get("pidFile"), rec.get("logFile"), f):
            try:
                os.unlink(p or "")
            except OSError:
                pass
        try:
            os.rmdir(rec.get("sessionDir") or "")
        except OSError:
            pass
    print("BROKER_CLOSED=" + (",".join(closed) or "none"))
    if left:
        print("WARN=codex broker 没有退出：pid " + ",".join(left))
    sys.exit(0)

gone = [b for b in brokers() if b[1] and not os.path.isdir(b[1])]
for pid, cwd, ep in gone:
    line = "BROKER_STALE=%d %s" % (pid, cwd)
    if len(sys.argv) > 2:
        line += " closed" if shutdown(ep, pid) else " still-running"
    print(line)
print("BROKER_STALE_COUNT=%d" % len(gone))
PYEOF
}
if [ "$STALE_BROKERS" = 1 ]; then
    if [ "$CLOSE_STALE" = 1 ]; then broker_py stale close; else broker_py stale; fi
    exit $?
fi
if [ "$CLOSE_BROKER" = 1 ]; then
    if [ -z "$CWD" ]; then echo "ERROR=--close-broker needs --cwd <dir>"; exit 1; fi
    broker_py close "$CWD"
    exit $?
fi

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

if [ -z "$KEY" ] || [ -z "$BASE" ] || { [ -z "$SPEC" ] && [ -z "$SPLIT_N" ] && [ "$MERGE" = 0 ] && [ -z "$WRITE_DIFF" ]; }; then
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

# --------------------------------------------------------------------- scope
#
# What codex gets to see: BASE..HEAD, or base'..head' when commits are left out.
# base' and head' are plain commit objects (no branch, fixed dates, so the same input
# gives the same ids and a split plan stays valid between calls).
GIT_AT=(git); [ -n "$CWD" ] && GIT_AT=(git -C "$CWD")
scope_py() {
    PYTHONDONTWRITEBYTECODE=1 python3 - "$SCRIPT_DIR" "${CWD:-.}" "$BASE" "$SPEC" "$OUT" "$PATHS_FILE" ${EXCLUDES[@]+"${EXCLUDES[@]}"} <<'PYEOF'
import os, re, shlex, subprocess, sys, tempfile
here, cwd, base, spec, out, paths_file, *excl = sys.argv[1:]
sys.path.insert(0, here)

def emit(d):
    for k, v in d.items():
        print("SC_%s=%s" % (k, shlex.quote("\n".join(map(str, v)) if isinstance(v, list) else str(v))))

def git(*a, env=None, inp=None):
    r = subprocess.run(["git", "-c", "core.quotePath=false", *a], cwd=cwd, capture_output=True, input=inp,
                       env=dict(os.environ, **env) if env else None)
    return r.returncode, r.stdout, r.stderr.decode("utf-8", "replace").strip()

def sha(rev):
    rc, o, _ = git("rev-parse", "--verify", "--quiet", rev + "^{commit}")
    return o.decode().strip() if rc == 0 else ""

def anc(a, b):
    return git("merge-base", "--is-ancestor", a, b)[0] == 0

info = {"warn": []}
fm, text = {}, ""
if spec and os.path.isfile(spec):
    text = open(spec, encoding="utf-8", errors="replace").read()
    try:
        import harness_spec
        fm = harness_spec.parse_frontmatter(spec)
    except ImportError:
        fm = {}
v = fm.get("codex_exclude_commits")
if isinstance(v, str):
    v = [x for x in re.split(r"[\s,\[\]'\"]+", v) if x]
excl += [str(x) for x in (v or [])]
head, b = sha("HEAD"), sha(base)
if not b or not head:
    emit({"error": "bad base or head: " + base})
    sys.exit(0)
take = []
for e in dict.fromkeys(excl):
    c = sha(e)
    if not c or not anc(c, head):
        # integrate rebased the lane: the spec's table maps old to new hashes
        for old, new in re.findall(r"(?m)^\|\s*([0-9a-f]{12})\s*\|\s*([0-9a-f]{12})\s*\|", text):
            if len(e) >= 7 and (old.startswith(e.lower()) or e.lower().startswith(old)):
                c = sha(new)
    if not c or not anc(c, head) or anc(c, b):
        info["warn"].append("不送审的提交 %s 不在 %s..HEAD 里，没有排除" % (e, base[:12]))
        continue
    if c not in take:
        take.append(c)
diff_base, diff_head, excluded = b, head, []
if take:
    order = git("rev-list", "--reverse", "--topo-order", "%s..%s" % (b, head))[1].decode().split()
    take.sort(key=lambda c: order.index(c) if c in order else -1)
    with tempfile.TemporaryDirectory() as td:
        env = {"GIT_INDEX_FILE": os.path.join(td, "index")}
        git("read-tree", b, env=env)
        for c in take:
            raw = git("diff-tree", "--root", "--no-commit-id", "-r", "-z", "--no-renames", "--raw", "--no-abbrev", c)[1].split(b"\0")
            rows = b""
            for meta, path in zip(raw[0::2], raw[1::2]):
                f = meta.decode().lstrip(":").split()
                excluded.append(path.decode("utf-8", "replace"))
                rows += (b"0 " + b"0" * 40 if f[1] == "000000" else (f[1] + " " + f[3]).encode()) + b"\t" + path + b"\0"
            rc, _, err = git("update-index", "-z", "--index-info", env=env, inp=rows)
            if rc != 0:
                emit({"error": "building the reduced base failed: " + err})
                sys.exit(0)
        tree = git("write-tree", env=env)[1].decode().strip()
    date = git("show", "-s", "--format=%ct", b)[1].decode().strip() + " +0000"
    who = {"GIT_%s_%s" % (r, k): x for r in ("AUTHOR", "COMMITTER")
           for k, x in (("NAME", "super-harness"), ("EMAIL", "super-harness@localhost"), ("DATE", date))}
    diff_base = git("commit-tree", tree, "-p", b, "-m", "codex scope: base plus " + " ".join(c[:12] for c in take), env=who)[1].decode().strip()
    diff_head = git("commit-tree", head + "^{tree}", "-p", diff_base, "-m", "codex scope: head", env=who)[1].decode().strip()
    if not diff_base or not diff_head:
        emit({"error": "git commit-tree failed"})
        sys.exit(0)
only = []
if paths_file and os.path.isfile(paths_file):
    only = [":(top,literal)" + p for p in open(paths_file, encoding="utf-8").read().splitlines() if p.strip()]
num = git("diff", "--numstat", "-z", "--no-renames", diff_base, diff_head, *(["--"] + only if only else []))[1].split(b"\0")
files, lines = [], 0
for row in num:
    p = row.split(b"\t", 2)
    if len(p) == 3:
        files.append(p[2].decode("utf-8", "replace"))
        lines += sum(int(x) for x in p[:2] if x.isdigit())
art = "_bmad-output/"
other = [f for f in files if not f.startswith(art) or "/planning-artifacts/" in f]
docs = [f for f in other if re.search(r"\.(md|mdx|markdown|rst|adoc|txt)$", f, re.I)]
if not other:   # documents delivered next to the spec: everything but the harness's own files
    own = re.compile(r"(/spec-[^/]*|/sprint-status\.yaml|/deferred-work\.md|/epic-[^/]*-(context|retro-[^/]*)\.md|"
                     r"\.codex-(review\.md|skipped[^/]*)|/chore-retro-[^/]*|"
                     r"/harness-ledger\.yaml|/tickets/(?:.*/)?(?:story|spike|bug)-[^/]*\.md|-retrospective\.md)$|/spec-[^/]*\.md$")
    docs = other = [f for f in files if f.endswith(".md") and not own.search(f)]
focus = str(fm.get("codex_focus") or "").strip().lower()
if focus not in ("document", "code"):
    focus = "document" if docs and len(docs) == len(other) else "code"
info.update(base=diff_base, head=diff_head, real_base=b, real_head=head, files=len(files), lines=lines, focus=focus,
            docs=docs, commits=take, excluded=sorted(set(excluded)))
emit(info)
PYEOF
}
SCOPE_VARS="$(scope_py)"
eval "$SCOPE_VARS"      # SC_<name>=<shell-quoted value>, lists one item per line
sc() { local v="SC_$1"; printf '%s\n' "${!v:-}"; }
SCOPE_ERR="$(sc error)"
if [ -z "$SCOPE_VARS" ] || [ -n "$SCOPE_ERR" ]; then
    echo "CODEX_STATUS: error"; echo "CODEX_REASON=unknown"; echo "ERROR=${SCOPE_ERR:-cannot read the diff of $BASE..HEAD}"; exit 1
fi
DIFF_BASE="$(sc base)"; DIFF_HEAD="$(sc head)"; DIFF_LINES="$(sc lines)"; DIFF_FILES="$(sc files)"; FOCUS_KIND="$(sc focus)"
SYNTH=0; [ -n "$(sc commits)" ] && SYNTH=1
scope_warn() { sc warn | sed '/^$/d; s/^/WARN=/'; }
scope_lines() {  # frontmatter lines for a reduced scope
    [ "$SYNTH" = 1 ] || return 0
    printf 'synthetic_base: %s\nexcluded_commits: [%s]\nexcluded_files: %s\nreviewed_files: %s\n' "$DIFF_BASE" \
        "$(sc commits | cut -c1-12 | paste -sd, - | sed 's/,/, /g')" "$(sc excluded | grep -c .)" "$DIFF_FILES"
}
scope_note() {  # closing section of the report: what codex did not see
    [ "$SYNTH" = 1 ] || return 0
    printf '\n## 没有送审的部分\n\n'
    printf '这些提交引入的内容没有送审：%s。送审的起点是 `%s`：在 `%s` 上放入这些提交里各文件当时的版本，终点的文件树和 `%s` 相同。' \
        "$(sc commits | cut -c1-12 | sed 's/.*/`&`/' | paste -sd' ' -)" "${DIFF_BASE:0:12}" "$(sc real_base | cut -c1-12)" "$(sc real_head | cut -c1-12)"
    printf '这些文件后来又被改过的行照常送审。没有送审的文件 %s 个' "$(sc excluded | grep -c .)"
    [ "$(sc excluded | grep -c .)" -gt 50 ] && printf '（列前 50 个）'
    printf '：\n\n'
    sc excluded | head -50 | sed 's/.*/- `&`/'
}

# --------------------------------------------------------------- --write-diff
if [ -n "$WRITE_DIFF" ]; then
    mkdir -p "$(dirname "$WRITE_DIFF")"
    "${GIT_AT[@]}" -c core.quotePath=false diff --name-status -z -M100% -C100% --find-copies-harder "$DIFF_BASE" "$DIFF_HEAD" \
        | python3 -c '
import subprocess, sys
cwd, base, head, dest = sys.argv[1:5]
f = sys.stdin.buffer.read().split(b"\0")
same, i = [], 0
while i < len(f) and f[i]:
    if f[i][:1] in (b"R", b"C"):          # 100% similarity: byte-for-byte the same content
        same.append(f[i + 2])
        if f[i][:1] == b"R":
            same.append(f[i + 1])
        i += 3
    else:
        i += 2
spec = [b"--", b"."] + [b":(exclude,top,literal)" + p for p in same]
top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd, capture_output=True, text=True).stdout.strip() or cwd
d = subprocess.run(["git", "-c", "core.quotePath=false", "diff", "--no-ext-diff", "--no-renames", base, head] + spec, cwd=top, capture_output=True)
if d.returncode != 0:
    print("ERROR=" + d.stderr.decode("utf-8", "replace").strip())
    sys.exit(1)
open(dest, "wb").write(d.stdout)
print("DIFF_FILE=" + dest)
print("DIFF_FILES=%d" % sum(1 for ln in d.stdout.split(b"\n") if ln.startswith(b"diff --git ")))
print("DIFF_LINES=%d" % d.stdout.count(b"\n"))
print("IDENTICAL_FILES=%d" % len(same))
' "${CWD:-.}" "$DIFF_BASE" "$DIFF_HEAD" "$WRITE_DIFF"
    WRC=$?
    scope_warn
    exit "$WRC"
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
        CHANGED="$("${GIT_AT[@]}" -c core.quotepath=false diff --name-only "$DIFF_BASE" "$DIFF_HEAD" 2>&1)"; GRC=$?
        if [ "$GRC" -ne 0 ]; then
            echo "CODEX_STATUS: error"; echo "CODEX_REASON=unknown"; echo "ERROR=git diff --name-only $BASE HEAD failed: ${CHANGED:0:300}"; exit 1
        fi
        printf '%s\n' "$CHANGED" | python3 -c '
import json, os, shutil, sys
bdir, n, base, head, scope = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5]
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
if scope != base:                        # commits left out (--exclude-commit)
    plan["scope"] = scope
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
' "$BATCH_DIR" "$SPLIT_N" "$BASE" "$HEAD_SHA" "$([ "$SYNTH" = 1 ] && printf '%s' "$DIFF_BASE" || printf '%s' "$BASE")"
        SRC=$?
        scope_warn
        exit "$SRC"
    fi
    # --merge-batches
    python3 -c '
import json, os, re, sys
bdir, out, key, base, head, degraded, allow, scope_fm, scope_note = sys.argv[1:10]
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
parts, total, missing, done = [], 0, [], 0
for i, paths in enumerate(plan.get("batches", []), 1):
    rep = os.path.join(bdir, "batch-%d.md" % i)
    if not os.path.exists(rep):
        missing.append(str(i))
        parts.append("## 第 %d 批（%d 个路径，没有审成）\n\n路径：%s\n\ncodex 没有给出这一批的结果，这些路径没有外部 review。\n"
                     % (i, len(paths), "、".join("`%s`" % p for p in paths)))
        continue
    done += 1
    text = open(rep, encoding="utf-8").read()
    if text.startswith("---\n"):         # drop the batch report frontmatter
        end = text.find("\n---\n", 4)
        if end != -1:
            text = text[end + 5:].lstrip("\n")
    total += sum(1 for ln in text.splitlines() if sev.match(ln))
    head_line = "## 第 %d 批（%d 个路径）" % (i, len(paths))
    parts.append(head_line + "\n\n路径：" + "、".join("`%s`" % p for p in paths) + "\n\n" + text.rstrip("\n") + "\n")
if missing and (allow != "1" or not done):
    fail("batches without a report: " + ",".join(missing))
fm = "---\nstory: %s\nbase: %s\nhead: %s\nreviewer: codex-adversarial\nfindings: %d\nbatches: %d\n" % (key, base, head, total, len(parts))
if missing:
    fm += "batches_missing: [%s]\n" % ", ".join(missing)
if degraded == "1":
    fm += "window: degraded\n"
fm += scope_fm + ("\n" if scope_fm else "") + "---\n\n"
d = os.path.dirname(out)
if d:
    os.makedirs(d, exist_ok=True)
tmp = out + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    f.write(fm + "\n".join(parts) + (scope_note + "\n" if scope_note else ""))
os.replace(tmp, out)
print("CODEX_STATUS: ok")
print("CODEX_EXIT=0")
print("CODEX_FINDINGS=%d" % total)
print("REPORT_FILE=" + out)
print("BATCH_DIR=" + bdir)
if missing:
    print("BATCHES_MISSING=" + ",".join(missing))
' "$BATCH_DIR" "$OUT" "$KEY" "$BASE" "$HEAD_SHA" "$DEGRADED" "$ALLOW_MISSING" "$(scope_lines)" "$(scope_note)"
    exit $?
fi

# ----------------------------------------------------------------- --detach
AUTO_DETACH=0
DETACH_LINES="${CODEX_DETACH_LINES:-4000}"; is_uint "$DETACH_LINES" || DETACH_LINES=4000
if [ "$DETACH" = 0 ] && [ -z "$JOB_DIR" ] && [ -z "$TIMEOUT_GIVEN" ] && [ "$DETACH_LINES" -gt 0 ] \
        && [ "${DIFF_LINES:-0}" -ge "$DETACH_LINES" ]; then
    DETACH=1; AUTO_DETACH=1
fi
if [ "$DETACH" = 1 ]; then
    JOB="$(mktemp -d "${TMPDIR:-/tmp}/codex-job-${KEY}.XXXXXX")" || {
        echo "CODEX_STATUS: error"; echo "CODEX_REASON=unknown"; echo "ERROR=mktemp failed"; exit 1; }
    INNER=()
    for a in "${ORIG_ARGS[@]}"; do [ "$a" = "--detach" ] || INNER+=("$a"); done
    [ "$AUTO_DETACH" = 1 ] && INNER+=(--timeout 1500)
    date +%s > "$JOB/started"
    # its own session: outlives the Bash tool call (and a lane worker's turn)
    if command -v setsid >/dev/null 2>&1; then
        nohup setsid bash "$SELF" "${INNER[@]}" --job-dir "$JOB" </dev/null >/dev/null 2>&1 &
    else
        nohup bash "$SELF" "${INNER[@]}" --job-dir "$JOB" </dev/null >/dev/null 2>&1 &
    fi
    echo "CODEX_STATUS: started"
    echo "CODEX_JOB=$JOB"
    echo "CODEX_DIFF_LINES=$DIFF_LINES"
    [ "$AUTO_DETACH" = 1 ] && echo "CODEX_AUTO_DETACH=diff 有 ${DIFF_LINES} 行（阈值 ${DETACH_LINES}），直接在后台跑，时限 1500 秒"
    echo "NEXT=bash $SELF --wait-job $JOB"
    exit 3
fi

if [ -n "$JOB_DIR" ]; then
    # the detached run: all output goes into the job dir, the exit code last
    echo $$ > "$JOB_DIR/pid"
    exec >"$JOB_DIR/output.txt" 2>"$JOB_DIR/stderr.txt"
fi

# End of a run, however it ends: the broker of a linked worktree, the scope worktree,
# then (last: --wait-job reads it as "finished") the detached run's exit code.
SCOPE_WT=""
finish_run() {
    local rc=$? dir="${CWD:-$PWD}" gd cd_
    if [ -n "$SCOPE_WT" ]; then
        broker_py close "$SCOPE_WT" | grep -v '=none$'
        git worktree remove --force "$SCOPE_WT" >/dev/null 2>&1 || { rm -rf "$SCOPE_WT"; git worktree prune >/dev/null 2>&1; }
    fi
    gd="$(git -C "$dir" rev-parse --path-format=absolute --git-dir 2>/dev/null)"
    cd_="$(git -C "$dir" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)"
    [ -n "$gd" ] && [ "$gd" != "$cd_" ] && broker_py close "$dir" | grep -v '=none$'
    if [ -n "$JOB_DIR" ]; then echo "$rc" > "$JOB_DIR/exit.tmp" && mv "$JOB_DIR/exit.tmp" "$JOB_DIR/exit"; fi
    exit "$rc"
}
trap finish_run EXIT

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
if [ "$FOCUS_KIND" = document ]; then
    # issue #60: a design story changed documents only; "review the code diff" left codex nothing to review
    FOCUS="review focus: story ${KEY} 只交付文档（spec 在 ${SPEC:-（未给）}，作为验收标准上下文），后面的 story 会照这些文档实现。review 对象是文档内容本身，不是「有没有代码改动」：$(sc docs | head -40 | paste -sd ' ' -)。把文档当成马上要实现的设计做对抗审查，重点找：（1）安全边界：明文、凭据、内部令牌、权限会流到哪些地方，谁能触发，重定向、代理、日志、导出会不会把它们带出去；（2）资源上限：每次调用带来的写库、起协程或线程、占连接、发消息，在突发流量下有没有上限，被拒绝的请求是不是同样消耗资源；（3）并发、失败和重试时的行为有没有写清楚，数据会不会丢、会不会重复；（4）和仓库里现有代码、架构约定、其它设计文档有没有冲突，照它实现会撞上什么。需要时读相关源码核实。finding 引用文档的文件和行号。不要加载或调用仓库里的任何 skill（.agents/skills/、.claude/skills/、_bmad/ 下的 BMad 工作流），也不要按它们的流程审查。"
fi
NPATHS=0
if [ -n "$PATHS_FILE" ]; then
    if [ ! -f "$PATHS_FILE" ]; then
        echo "CODEX_STATUS: error"; echo "CODEX_REASON=unknown"; echo "ERROR=--paths-file not found: $PATHS_FILE"; exit 1
    fi
    NPATHS="$(grep -c . "$PATHS_FILE")"
    FOCUS="${FOCUS} 这是分批审查中的一批：本次只审下面这些路径的改动（git diff ${DIFF_BASE} ${DIFF_HEAD} -- <这些路径>），其余路径由别的批次审，读它们只为理解上下文：$(grep . "$PATHS_FILE" | paste -sd ' ' -)"
fi
RUN_CWD="$CWD"
if [ "$SYNTH" = 1 ]; then
    # codex-companion takes the diff's end from the HEAD of the directory it runs in
    SCOPE_WT="$(mktemp -d "${TMPDIR:-/tmp}/codex-scope-wt.XXXXXX")" && rmdir "$SCOPE_WT"
    if ! WERR="$(git worktree add -q --detach "$SCOPE_WT" "$DIFF_HEAD" 2>&1)"; then
        echo "CODEX_STATUS: error"; echo "CODEX_REASON=unknown"; echo "ERROR=git worktree add for the reduced scope failed: ${WERR:0:300}"; exit 1
    fi
    RUN_CWD="$SCOPE_WT"
    FOCUS="${FOCUS} 有几个提交是原样复制进来的内容，已经并进对比的起点，不在这次的 diff 里，不用审。"
    CMD=(node "$COMPANION" adversarial-review --wait --base "$DIFF_BASE")
else
    CMD=(node "$COMPANION" adversarial-review --wait --base "$BASE")
fi
[ -n "$RUN_CWD" ] && CMD+=(--cwd "$RUN_CWD")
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
' "$RAW_OUT" "$RAW_ERR" "$START_EPOCH" "${RUN_CWD:-$PWD}" "$RAW_DIR/partial.md" "$KEY" "$1"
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
    echo "CODEX_DIFF_LINES=$DIFF_LINES"
    scope_warn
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
        [ "$FOCUS_KIND" = document ] && printf 'focus: document\n'
        scope_lines
        printf -- '---\n\n'
        cat "$RAW_OUT"
        scope_note
    } >"$TMP_REPORT" && mv "$TMP_REPORT" "$OUT" || {
        echo "CODEX_STATUS: error"; echo "CODEX_REASON=unknown"; echo "CODEX_EXIT=$EXIT"; echo "ERROR=cannot write $OUT"; exit 1; }
    echo "CODEX_STATUS: ok"
    echo "CODEX_EXIT=0"
    echo "CODEX_FINDINGS=$N"
    echo "REPORT_FILE=$OUT"
    echo "RAW_DIR=$RAW_DIR"
    echo "CODEX_DIFF_LINES=$DIFF_LINES"
    [ "$FOCUS_KIND" = document ] && echo "CODEX_FOCUS=document"
    [ "$SYNTH" = 1 ] && echo "CODEX_EXCLUDED_FILES=$(sc excluded | grep -c .)"
    scope_warn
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
# issue #61: the service refused this content. Its own sentence, on codex's error lines only.
if printf '%s\n' "$ERRS" | grep -Eiq "content was flagged|flagged for possible|violat(es|ed|ing) (our|the) (usage|content) polic|content_policy_violation"; then
    finish_fail filtered content_filter 2
fi
if printf '%s\n' "$ERRS" | grep -q "Codex CLI is not installed"; then
    finish_fail unavailable not_installed 2
fi
finish_fail error unknown 1
