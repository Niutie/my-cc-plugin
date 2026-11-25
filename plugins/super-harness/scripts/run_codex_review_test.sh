#!/usr/bin/env bash
# Self-test for run_codex_review.sh (pipeline.md §1 B2.2). A fake `node` on
# PATH stands in for codex-companion: it prints the fixture stdout / stderr
# named by env vars and exits with FAKE_EXIT, so no codex or node is needed.
#
#   C1 findings → ok, CODEX_FINDINGS=2, report = frontmatter + codex stdout byte for byte
#   C2 "No material findings." → ok, CODEX_FINDINGS=0
#   C3 story text full of "rate limit / quota / unauthorized / reset" in a
#      successful review → still ok (no keyword false positive)
#   C4 codex usage-limit error → quota, exit 2, no report file left behind
#   C5 401 error → auth, exit 2
#   C6 failed turn whose raw model message mentions quota, parse error does
#      not → error, exit 1 (raw message is never scanned)
#   C7 exit 0 but no Verdict line (unparseable output) → error
#   C8 companion missing → unavailable / not_installed
#   C9 --timeout exceeded → timeout (skipped when no timeout binary)
#   C10 --cwd + --window-degraded → head is HEAD of --cwd, window: degraded line
#   C11 codex focus text says not to load repo skills (issue #44)
#   C12 no output for CODEX_STALL_SEC → stopped early, CODEX_REASON=stalled,
#       PARTIAL_FILE / PARTIAL_SAVED hold the assistant message seen on stderr
#   C13 output keeps coming but the deadline passes → CODEX_REASON=timeout
#   C14 timeout: the full assistant message is taken from codex-companion's job log
#   C15 --detach → started (exit 3); --wait-job → the run's own ok output, report written
#   C16 --wait-job --max-wait shorter than the run → running (exit 3), later the result
#   C17 --split-plan groups by top-level dir; --paths-file runs; --merge-batches → one
#       report; a done batch stays DONE=yes on a second --split-plan
#
# 退出码 = 失败用例数。

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RCR="$SCRIPT_DIR/run_codex_review.sh"

failed=0
pass() { echo "PASS [$1]"; }
fail() { echo "FAIL [$1]: $2" >&2; failed=$((failed+1)); }

T="$(mktemp -d -t rcr_test.XXXXXX)" || exit 1
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/bin" "$T/repo" "$T/fx"
cat > "$T/bin/node" <<'EOF'
#!/usr/bin/env bash
[ -n "${FAKE_SCRIPT:-}" ] && exec bash "$FAKE_SCRIPT" "$@"
[ -n "${FAKE_SLEEP:-}" ] && sleep "$FAKE_SLEEP"
[ -n "${FAKE_OUT:-}" ] && cat "$FAKE_OUT"
[ -n "${FAKE_ERR:-}" ] && cat "$FAKE_ERR" >&2
printf '%s\n' "$@" > "${FAKE_ARGS:-/dev/null}"
exit "${FAKE_EXIT:-0}"
EOF
chmod +x "$T/bin/node"
touch "$T/companion.mjs"
(
    cd "$T/repo" || exit 1
    git init -q; git config user.email t@t.t; git config user.name t; git config commit.gpgsign false
    echo a > a; git add a; git commit -q -m seed
)
BASE="$(git -C "$T/repo" rev-parse HEAD)"

cat > "$T/fx/findings.md" <<'EOF'
# Codex Adversarial Review

Target: branch diff against abc123
Verdict: needs-attention

Two problems.

Findings:
- [high] Token bucket never refills (src/limit.py:10-20)
  The refill path is dead code.
  Recommendation: call refill() on each request.
- [low] Naming (src/limit.py:3)
  x
EOF
cat > "$T/fx/clean.md" <<'EOF'
# Codex Adversarial Review

Target: branch diff against abc123
Verdict: approve

Looks fine.

No material findings.
EOF
cat > "$T/fx/keywords.md" <<'EOF'
# Codex Adversarial Review

Target: branch diff against abc123
Verdict: needs-attention

The rate limit and quota handling for unauthorized users looks off; password reset hits your limit check.

Findings:
- [medium] 401 Unauthorized path skips the rate limit (src/auth.py:5)
  usage limit reached is reported as 429 Too Many Requests.
EOF
printf '[codex] Starting Codex review thread.\n[codex] Codex error: You'"'"'ve hit your usage limit. Try again in 2 hours.\n' > "$T/fx/quota.err"
printf 'Error: unexpected status 401 Unauthorized\n' > "$T/fx/auth.err"
cat > "$T/fx/parsefail.md" <<'EOF'
# Codex Adversarial Review

Codex did not return valid structured JSON.

- Parse error: Unexpected token R in JSON at position 0

Raw final message:

```text
Review: the quota check and rate limit are wrong; 401 Unauthorized; hit your limit.
```
EOF
printf '[codex] reasoning: thinking about rate limit and quota\n' > "$T/fx/progress.err"

run() {  # env assignments come from the caller; echoes stdout, sets RC
    OUT_TXT="$(cd "$T/repo" && TMPDIR="$T" PATH="$T/bin:$PATH" bash "$RCR" --key 9-1-foo --base "$BASE" \
        --spec _bmad-output/implementation-artifacts/spec-9-1-foo.md --companion "$T/companion.mjs" \
        --out "$T/repo/report.md" "$@")"
    RC=$?
}
first() { printf '%s\n' "$OUT_TXT" | head -1; }
val() { printf '%s\n' "$OUT_TXT" | sed -n "s/^$1=//p" | head -1; }

# C1
rm -f "$T/repo/report.md"
FAKE_OUT="$T/fx/findings.md" FAKE_ERR="$T/fx/progress.err" FAKE_EXIT=0 FAKE_ARGS="$T/args" run
body="$(awk 'n>=2 && !skip {print; next} n>=2 && skip {skip=0; next} /^---$/ {n++; if (n==2) skip=1}' "$T/repo/report.md")"
if [ "$RC" = 0 ] && [ "$(first)" = "CODEX_STATUS: ok" ] && [ "$(val CODEX_FINDINGS)" = 2 ] \
   && [ "$body" = "$(cat "$T/fx/findings.md")" ] && grep -q "^base: $BASE$" "$T/repo/report.md" \
   && grep -q '^--wait$' "$T/args" && grep -q "^$BASE$" "$T/args"; then
    pass C1
else
    fail C1 "rc=$RC out=$OUT_TXT"
fi

# C2
rm -f "$T/repo/report.md"
FAKE_OUT="$T/fx/clean.md" FAKE_EXIT=0 run
if [ "$RC" = 0 ] && [ "$(first)" = "CODEX_STATUS: ok" ] && [ "$(val CODEX_FINDINGS)" = 0 ] \
   && grep -q '^No material findings\.$' "$T/repo/report.md" && grep -q '^findings: 0$' "$T/repo/report.md"; then
    pass C2
else
    fail C2 "rc=$RC out=$OUT_TXT"
fi

# C3
rm -f "$T/repo/report.md"
FAKE_OUT="$T/fx/keywords.md" FAKE_ERR="$T/fx/progress.err" FAKE_EXIT=0 run
if [ "$RC" = 0 ] && [ "$(first)" = "CODEX_STATUS: ok" ] && [ "$(val CODEX_FINDINGS)" = 1 ]; then
    pass C3
else
    fail C3 "rc=$RC out=$OUT_TXT"
fi

# C4
rm -f "$T/repo/report.md"
FAKE_OUT=/dev/null FAKE_ERR="$T/fx/quota.err" FAKE_EXIT=1 run
if [ "$RC" = 2 ] && [ "$(first)" = "CODEX_STATUS: quota" ] && [ "$(val CODEX_REASON)" = quota_exhausted ] \
   && [ ! -e "$T/repo/report.md" ]; then
    pass C4
else
    fail C4 "rc=$RC out=$OUT_TXT"
fi

# C5
FAKE_OUT=/dev/null FAKE_ERR="$T/fx/auth.err" FAKE_EXIT=1 run
if [ "$RC" = 2 ] && [ "$(first)" = "CODEX_STATUS: auth" ] && [ "$(val CODEX_REASON)" = auth_failed ]; then
    pass C5
else
    fail C5 "rc=$RC out=$OUT_TXT"
fi

# C6
FAKE_OUT="$T/fx/parsefail.md" FAKE_ERR="$T/fx/progress.err" FAKE_EXIT=1 run
if [ "$RC" = 1 ] && [ "$(first)" = "CODEX_STATUS: error" ] && [ ! -e "$T/repo/report.md" ]; then
    pass C6
else
    fail C6 "rc=$RC out=$OUT_TXT"
fi

# C7
FAKE_OUT="$T/fx/parsefail.md" FAKE_EXIT=0 run
if [ "$RC" = 1 ] && [ "$(first)" = "CODEX_STATUS: error" ] && [ ! -e "$T/repo/report.md" ]; then
    pass C7
else
    fail C7 "rc=$RC out=$OUT_TXT"
fi

# C8
OUT_TXT="$(cd "$T/repo" && TMPDIR="$T" CLAUDE_PLUGIN_ROOT='' HOME="$T/nohome" PATH="$T/bin:$PATH" bash "$RCR" --key 9-1-foo --base "$BASE" --spec s.md --out "$T/repo/report.md")"; RC=$?
if [ "$RC" = 2 ] && [ "$(first)" = "CODEX_STATUS: unavailable" ] && [ "$(val CODEX_REASON)" = not_installed ]; then
    pass C8
else
    fail C8 "rc=$RC out=$OUT_TXT"
fi

# C9
if command -v timeout >/dev/null 2>&1 || command -v gtimeout >/dev/null 2>&1; then
    FAKE_SLEEP=5 FAKE_OUT="$T/fx/clean.md" FAKE_EXIT=0 run --timeout 1
    if [ "$RC" = 2 ] && [ "$(first)" = "CODEX_STATUS: timeout" ] && [ "$(val CODEX_REASON)" = timeout ] \
       && [ ! -e "$T/repo/report.md" ]; then
        pass C9
    else
        fail C9 "rc=$RC out=$OUT_TXT"
    fi
else
    echo "SKIP [C9]: no timeout binary"
fi

# C10
(
    cd "$T/repo" || exit 1
    git worktree add -q --detach "$T/wt" HEAD >/dev/null 2>&1
    cd "$T/wt" && echo b > b && git add b && git commit -q -m other
)
WT_HEAD="$(git -C "$T/wt" rev-parse HEAD)"
FAKE_OUT="$T/fx/clean.md" FAKE_EXIT=0 FAKE_ARGS="$T/args" run --cwd "$T/wt" --window-degraded
if [ "$RC" = 0 ] && grep -q "^head: $WT_HEAD$" "$T/repo/report.md" && grep -q '^window: degraded$' "$T/repo/report.md" \
   && grep -q '^--cwd$' "$T/args"; then
    pass C10
else
    fail C10 "rc=$RC out=$OUT_TXT"
fi
git -C "$T/repo" worktree remove --force "$T/wt" >/dev/null 2>&1 || true

# C11
FAKE_OUT="$T/fx/clean.md" FAKE_EXIT=0 FAKE_ARGS="$T/args" run
if [ "$RC" = 0 ] && grep -q '不要加载或调用仓库里的任何 skill（.agents/skills/' "$T/args"; then
    pass C11
else
    fail C11 "rc=$RC args=$(tail -1 "$T/args")"
fi

if command -v timeout >/dev/null 2>&1 || command -v gtimeout >/dev/null 2>&1; then
    # C12: one burst of progress, then silence
    cat > "$T/fx/stall.sh" <<'EOF'
echo '[codex] Starting Codex review thread.' >&2
echo '[codex] Assistant message captured: {"verdict":"needs-attention","findings":[{"severity":"high"...' >&2
echo '[codex] Codex error: Reconnecting... 1/5' >&2
sleep 30
EOF
    rm -f "$T/repo/report.md"
    t0=$SECONDS
    FAKE_SCRIPT="$T/fx/stall.sh" CODEX_STALL_SEC=2 run --timeout 25
    PF="$(val PARTIAL_FILE)"; PS="$(val PARTIAL_SAVED)"
    if [ "$RC" = 2 ] && [ "$(first)" = "CODEX_STATUS: timeout" ] && [ "$(val CODEX_REASON)" = stalled ] \
       && [ $((SECONDS - t0)) -lt 15 ] && [ -n "$(val CODEX_SILENT_SEC)" ] \
       && [ -f "$PF" ] && grep -q 'Assistant message captured: {"verdict":"needs-attention"' "$PF" \
       && [ -f "$PS" ] && case "$PS" in "$T/repo/.git/super-harness/codex-partial/9-1-foo-"*.md) true ;; *) false ;; esac \
       && [ ! -e "$T/repo/report.md" ]; then
        pass C12
    else
        fail C12 "rc=$RC out=$OUT_TXT"
    fi

    # C13: keeps talking, just slow
    cat > "$T/fx/slow.sh" <<'EOF'
for i in 1 2 3 4 5 6 7 8; do echo "[codex] Running command: cat src/$i.rs" >&2; sleep 1; done
EOF
    FAKE_SCRIPT="$T/fx/slow.sh" CODEX_STALL_SEC=3 run --timeout 3
    if [ "$RC" = 2 ] && [ "$(first)" = "CODEX_STATUS: timeout" ] && [ "$(val CODEX_REASON)" = timeout ] \
       && [ -z "$(val PARTIAL_FILE)" ]; then
        pass C13
    else
        fail C13 "rc=$RC out=$OUT_TXT"
    fi

    # C14: the full message comes from codex-companion's job log (state dir as in lib/state.mjs)
    cat > "$T/fx/joblog.sh" <<'EOF'
D="$(python3 -c '
import hashlib, os, re, subprocess, tempfile
root = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True).stdout.strip()
slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", os.path.basename(root)).strip("-")
print(os.path.join(tempfile.gettempdir(), "codex-companion", slug + "-" + hashlib.sha256(os.path.realpath(root).encode()).hexdigest()[:16], "jobs"))
')"
mkdir -p "$D"
{
  echo "[2026-11-24T07:00:00.000Z] Starting Codex Adversarial Review."
  echo "[2026-11-24T07:05:00.000Z] Assistant message captured: {\"verdict\":\"needs-attention\"..."
  echo ""
  echo "[2026-11-24T07:05:00.000Z] Assistant message"
  echo '{"verdict":"needs-attention","findings":[{"severity":"high","title":"PUT writes back the revoked role","file":"web/roles.ts"}]}'
} > "$D/review-abc.log"
echo '[codex] Assistant message captured: {"verdict":"needs-attention"...' >&2
sleep 30
EOF
    FAKE_SCRIPT="$T/fx/joblog.sh" CODEX_STALL_SEC=0 run --timeout 2
    PF="$(val PARTIAL_FILE)"
    if [ "$RC" = 2 ] && [ "$(val CODEX_REASON)" = timeout ] && [ -f "$PF" ] \
       && grep -q 'PUT writes back the revoked role' "$PF" && grep -q '^### Assistant message$' "$PF"; then
        pass C14
    else
        fail C14 "rc=$RC out=$OUT_TXT partial=$(cat "$PF" 2>/dev/null)"
    fi
else
    echo "SKIP [C12-C14]: no timeout binary"
fi

# C15: --detach, then --wait-job
rm -f "$T/repo/report.md"
FAKE_OUT="$T/fx/findings.md" FAKE_EXIT=0 run --detach --timeout 1500
JOB="$(val CODEX_JOB)"
if [ "$RC" = 3 ] && [ "$(first)" = "CODEX_STATUS: started" ] && [ -d "$JOB" ]; then
    OUT_TXT="$(cd "$T/repo" && CODEX_WAIT_POLL=1 bash "$RCR" --wait-job "$JOB" --max-wait 20)"; RC=$?
    if [ "$RC" = 0 ] && [ "$(first)" = "CODEX_STATUS: ok" ] && [ "$(val CODEX_FINDINGS)" = 2 ] && [ -f "$T/repo/report.md" ]; then
        pass C15
    else
        fail C15 "wait rc=$RC out=$OUT_TXT"
    fi
else
    fail C15 "detach rc=$RC out=$OUT_TXT"
fi

# C16: --max-wait shorter than the run
cat > "$T/fx/late.sh" <<EOF
echo '[codex] Running command: git diff' >&2
sleep 4
cat "$T/fx/clean.md"
EOF
FAKE_SCRIPT="$T/fx/late.sh" run --detach
JOB="$(val CODEX_JOB)"
OUT_TXT="$(cd "$T/repo" && CODEX_WAIT_POLL=1 bash "$RCR" --wait-job "$JOB" --max-wait 1)"; RC=$?
R1="$RC $(first) $(val CODEX_JOB) $(val ELAPSED_SEC)"
OUT_TXT="$(cd "$T/repo" && CODEX_WAIT_POLL=1 bash "$RCR" --wait-job "$JOB" --max-wait 20)"; RC=$?
case "$R1" in
    "3 CODEX_STATUS: running $JOB "[0-9]*)
        if [ "$RC" = 0 ] && [ "$(first)" = "CODEX_STATUS: ok" ] && [ "$(val CODEX_FINDINGS)" = 0 ]; then
            pass C16
        else
            fail C16 "second wait rc=$RC out=$OUT_TXT"
        fi ;;
    *) fail C16 "first wait: $R1" ;;
esac

# C17: split by path
mkdir -p "$T/repo/web/a" "$T/repo/web/b" "$T/repo/api"
echo 1 > "$T/repo/web/a/x.ts"; echo 2 > "$T/repo/web/b/y.ts"; echo 3 > "$T/repo/web/z.ts"
echo 4 > "$T/repo/api/h.go"; echo 5 > "$T/repo/README.md"
git -C "$T/repo" add web api README.md && git -C "$T/repo" commit -q -m batchwork
SPLIT_BASE="$(git -C "$T/repo" rev-parse HEAD~1)"
OUT_TXT="$(cd "$T/repo" && bash "$RCR" --split-plan 2 --key 9-1-foo --base "$SPLIT_BASE")"; RC=$?
BD="$(val BATCH_DIR)"
# groups: . (README.md) + api (1) fit one batch; web has 3 > 2 → its own chunks of 2 and 1
if [ "$RC" = 0 ] && [ "$(val BATCH_COUNT)" = 3 ] && [ "$BD" = "$T/repo/.git/super-harness/codex-catchup/9-1-foo" ] \
   && [ "$(tr '\n' ' ' < "$BD/batch-1.paths")" = "README.md api/h.go " ] \
   && [ "$(tr '\n' ' ' < "$BD/batch-2.paths")" = "web/a/x.ts web/b/y.ts " ] \
   && printf '%s\n' "$OUT_TXT" | grep -q '^BATCH=3 FILES=1 .* DONE=no$'; then
    for i in 1 2 3; do
        fx="$T/fx/clean.md"; [ "$i" = 2 ] && fx="$T/fx/findings.md"
        FAKE_OUT="$fx" FAKE_EXIT=0 FAKE_ARGS="$T/args-$i" run --paths-file "$BD/batch-$i.paths" --out "$BD/batch-$i.md"
        [ "$RC" = 0 ] || fail C17 "batch $i rc=$RC out=$OUT_TXT"
    done
    OUT_TXT2="$(cd "$T/repo" && bash "$RCR" --split-plan 2 --key 9-1-foo --base "$SPLIT_BASE")"
    OUT_TXT="$(cd "$T/repo" && bash "$RCR" --merge-batches --key 9-1-foo --base "$SPLIT_BASE" --out "$T/merged.md")"; RC=$?
    if [ "$RC" = 0 ] && [ "$(first)" = "CODEX_STATUS: ok" ] && [ "$(val CODEX_FINDINGS)" = 2 ] \
       && grep -q '^findings: 2$' "$T/merged.md" && grep -q '^batches: 3$' "$T/merged.md" \
       && [ "$(grep -c '^## 第 [0-9] 批' "$T/merged.md")" = 3 ] && [ "$(grep -c '^---$' "$T/merged.md")" = 2 ] \
       && grep -q 'web/a/x.ts web/b/y.ts' "$T/args-2" && grep -q '^paths: 2$' "$BD/batch-2.md" \
       && [ "$(printf '%s\n' "$OUT_TXT2" | grep -c 'DONE=yes$')" = 3 ]; then
        pass C17
    else
        fail C17 "rc=$RC out=$OUT_TXT plan2=$OUT_TXT2"
    fi
else
    fail C17 "split rc=$RC out=$OUT_TXT"
fi

echo ""
echo "run_codex_review_test: failed=$failed"
exit "$failed"
