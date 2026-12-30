#!/usr/bin/env python3
"""
harness-state.py — single-source-of-truth state query for the super-harness pipeline (run-inline / run / worker).

Usage:
    # JSON state query (default mode):
    python3 .claude/harness/scripts/harness-state.py <story_key> [--json | --plain]

    # Story spec path (spec-<key>.md for the build pipeline, <key>.md legacy):
    python3 .claude/harness/scripts/harness-state.py <story_key> --story-md

    # Stories started by the harness but not finished (start tag, no done tag):
    python3 .claude/harness/scripts/harness-state.py --in-flight

    # Resume-prompt mode (post-quota-halt continuation):
    python3 .claude/harness/scripts/harness-state.py <story_key> --resume-prompt --stage <N>

Outputs JSON (default) or human-readable text describing where the story
sits in the 5-stage pipeline. The main agent uses this in `--continue` mode
(or any restart scenario) to decide which stage to dispatch next, without
having to grep git log + parse sprint-status.yaml + check tags by hand.

When called with `--resume-prompt --stage <N>`, the script outputs a
ready-to-paste prompt段 describing stage-internal micro-progress (which
tasks are checked off, which JSON gates exist, which path groups have
worktree changes), so fresh-spawn subagents can reconstruct context
without the main agent having to assemble the description by hand.

Fields (JSON output):
    key                       — story key (echoed)
    story_status              — value from sprint-status.yaml ("backlog" / "review" / "done" / ...)
    worktree_clean            — bool, `git status --porcelain` empty
    start_tag_exists          — bool, `harness/<key>/start` exists
    stage2_base_tag_exists    — bool, `harness/<key>/stage2-base` exists
    done_tag_exists           — bool, `harness/<key>/done` exists
    stage2_base_sha           — string|null. SHA at which stage ② review base sits.
                                Source priority:
                                1) `harness/<key>/stage2-base` tag (preferred)
                                2) the SHA of the stage-1 commit (fallback for legacy stories)
                                Use `git diff <stage2_base_sha>..HEAD` for stage 3 / stage 5 review.
    stage1_committed..5       — bool, has the canonical commit message for that stage landed?
    next_action               — human-readable suggestion, e.g. "dispatch stage 3: codex review"
    next_action_code          — machine code.
                                Build pipeline (v0.2.0+, BMad 6.11+ bmad-build-auto):
                                  "build" / "build-verify" / "codex" / "codex-fix" /
                                  "followup" / "followup-verify" / "sync" / "blocked"
                                  ("blocked" also covers a bmad-build-auto-result-*.md
                                  left by a HALT before any spec existed)
                                Legacy pipeline (story started by plugin ≤ 0.1.39):
                                  "legacy-stage1".."legacy-stage5"
                                Shared: "done" / "tag-only" / "blocked-dirty" / "not-started"
    pipeline                  — "build" | "legacy"
    story_md_path             — resolved story spec path (see harness_spec.py)
    spec_status               — build spec frontmatter status (null for legacy / missing)
    codex_in_build            — bool, _bmad/custom/bmad-build-auto*.toml mounts a codex review layer
    codex_findings            — int|null. Finding bullets (`- [critical|high|medium|low] ...`,
                                codex-companion render.mjs format) in <KEY>.codex-review.md;
                                null when the report does not exist
    codex_no_findings         — bool, the report exists, has 0 finding bullets and the
                                `No material findings.` line (a clean review)
    codex_handling_rows       — int, distinct F-N on `- [F-N ...]` rows under `### Codex Review Handling` in the spec
    codex_handling_malformed  — int, rows there that name a finding in another format (issue #19)
    codex_handling_none       — bool, that section holds the `- [none] ...` row written for a
                                clean review (pipeline.md §1 B2.3 zero-finding branch)
    built_tag_exists / followup_tag_exists — build pipeline progress tags
    codex_skip_followup       — bool, codex was skipped for this story (in-build layer skipped, or an
                                unresolved <KEY>.codex-skipped.json): B3 is mandatory and gets the
                                adversarial stand-in reviewer (issue #44). The in-build skip alone
                                also routes next_action_code to "followup".

Codex-skipped mode (issue #44; retro gate, pipeline.md ⑥ / run.md §5):
    python3 .claude/harness/scripts/harness-state.py --codex-skipped [--epic N]
    One `CODEX_SKIPPED=<key> reason=<r> skipped_at=<t>` line per unresolved
    <KEY>.codex-skipped.json (of epic N), then CODEX_SKIPPED_COUNT=,
    CONSECUTIVE=<k1>,<k2>[;...] (two stories next to each other in the epic's
    sprint-status order, both skipped; `none` otherwise; only with --epic) and
    GATE=warn|block (harness-project-config.yaml `codex_skip_gate`, default warn).

Exit code:
    0 — state read successfully (regardless of where in pipeline)
    1 — git / IO error
    2 — usage error
"""

import argparse
import json
import os
import subprocess
import sys
# Never drop __pycache__/ next to the deployed scripts: an untracked dir there
# makes the worktree dirty, and bmad-build-auto refuses to start on a dirty tree.
sys.dont_write_bytecode = True
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness_config import (  # noqa: E402
    get_artifacts_root,
    get_path_classifiers,
    get_verification_commands,
)
import harness_bmad  # noqa: E402
import harness_spec  # noqa: E402

# Repo-relative artifacts dir as string (terminating slash for legacy regex prefix
# checks; absolute path via get_artifacts_root() if needed).
def _compute_artifacts_dir_str() -> str:
    repo_root = Path(__file__).resolve().parents[3]
    rel = get_artifacts_root().relative_to(repo_root)
    return str(rel) + "/"

ARTIFACTS_DIR = _compute_artifacts_dir_str()
_REPO_ROOT = Path(__file__).resolve().parents[3]


def _story_md(key):
    return harness_spec.story_md_path(key, ARTIFACTS_DIR)

# Canonical stage commit subjects (must stay in sync with STAGES.commit_msg in harness-commit.py).
STAGE_SUBJECTS = {
    "stage1_committed": "story({key}): create story spec",
    "stage2_committed": "story({key}): initial implementation",
    "stage3_committed": "story({key}): codex adversarial review report",
    "stage4_committed": "story({key}): apply codex review fixes",
    "stage5_committed": "story({key}): final review fixes & done",
    # build pipeline: the one harness-owned commit per story (harness-commit.py build-sync)
    "sync_committed":   "story({key}): sync sprint status & deferred ledger",
}


def run(cmd):
    # Two CJK-safety fixes baked in for every subcommand:
    #
    # (a) Inject `-c core.quotepath=false` for git so CJK paths come back as
    #     raw UTF-8 instead of C-style octal escapes — required for `git status
    #     --porcelain` / `git diff --stat` to match downstream regexes against
    #     CJK story keys (e.g. `1-1-后端工程脚手架与公共基础设施.md`).
    #
    # (b) `errors="replace"` on text decode — `git diff --stat` truncates long
    #     filenames at column width and can chop a multi-byte UTF-8 sequence
    #     mid-codepoint; default strict decode would raise UnicodeDecodeError
    #     and crash status reporting.
    if cmd and cmd[0] == "git" and (len(cmd) < 3 or cmd[1] != "-c" or not cmd[2].startswith("core.quotepath")):
        cmd = ["git", "-c", "core.quotepath=false"] + list(cmd[1:])
    return subprocess.run(cmd, capture_output=True, text=True, errors="replace", check=False)


def tag_exists(tag):
    return run(["git", "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}"]).returncode == 0


def tag_sha(tag):
    r = run(["git", "rev-parse", tag])
    if r.returncode == 0:
        return r.stdout.strip()
    return None


def _load_commit_subjects():
    """Run `git log --format=%H %s` once; return {subject: sha_of_most_recent}
    or None on git error.

    Review 2026-06-10 finding #78: compute_state used to call
    find_commit_subject up to 6 times (5 STAGE_SUBJECTS + the stage2-base
    fallback), each running a full-history `git log` — a 6× full traversal
    per state query on large repos. One pass into a dict is
    behavior-identical: git log lists newest-first and find_commit_subject
    returned the first match, so keeping the first occurrence per subject
    preserves "most recent SHA wins".
    """
    r = run(["git", "log", "--format=%H %s"])
    if r.returncode != 0:
        return None
    subjects = {}
    for line in r.stdout.splitlines():
        sha, _, subj = line.partition(" ")
        if subj and subj not in subjects:
            subjects[subj] = sha
    return subjects


def find_commit_subject(subject):
    """Return SHA of the most recent commit whose subject equals `subject`, or None."""
    subjects = _load_commit_subjects()
    if subjects is None:
        return None
    return subjects.get(subject)


def read_sprint_status(key):
    sprint_status_script = str(Path(__file__).resolve().parent / "sprint-status.py")
    r = run([sys.executable, sprint_status_script, "status", key])
    if r.returncode == 0:
        return r.stdout.strip()
    return None


def compute_state(key, porcelain_result=None):
    """Compute pipeline state for `key`.

    porcelain_result: optional pre-fetched `run(["git", "status",
    "--porcelain"])` result — emit_resume_prompt passes its own copy so the
    porcelain scan runs once per invocation (finding #78). Default None keeps
    the standalone JSON/plain query path self-contained.
    """
    state = {
        "key": key,
        "story_status": read_sprint_status(key),
        "start_tag_exists": tag_exists(f"harness/{key}/start"),
        "stage2_base_tag_exists": tag_exists(f"harness/{key}/stage2-base"),
        "done_tag_exists": tag_exists(f"harness/{key}/done"),
    }

    # One full git log fetch shared by the 6 subject lookups below (finding #78).
    commit_subjects = _load_commit_subjects()

    def _subject_sha(subject):
        if commit_subjects is None:
            return None
        return commit_subjects.get(subject)

    # stage2_base_sha source priority: tag → stage 1 commit (legacy fallback)
    stage2_base = None
    if state["stage2_base_tag_exists"]:
        stage2_base = tag_sha(f"harness/{key}/stage2-base")
    if not stage2_base:
        stage2_base = _subject_sha(STAGE_SUBJECTS["stage1_committed"].format(key=key))
    state["stage2_base_sha"] = stage2_base

    # Stage commit detection
    for k, subj_tpl in STAGE_SUBJECTS.items():
        state[k] = _subject_sha(subj_tpl.format(key=key)) is not None

    # Worktree clean check
    r = porcelain_result if porcelain_result is not None else run(["git", "status", "--porcelain"])
    state["worktree_clean"] = (r.returncode == 0) and (r.stdout.strip() == "")

    md_path = _story_md(key)
    md_name = os.path.basename(md_path)
    state["story_md_path"] = md_path
    is_build_spec = harness_spec.is_build_record(md_name)
    state["spec_status"] = harness_spec.spec_status(md_path) if (is_build_spec and os.path.exists(md_path)) else None
    state["pipeline"] = "legacy" if (state["stage1_committed"] and not is_build_spec) else "build"
    state["built_tag_exists"] = tag_exists(f"harness/{key}/built")
    state["followup_tag_exists"] = tag_exists(f"harness/{key}/followup")
    # set right before B3 is dispatched (a tag, so it never dirties the tree):
    # lets a resume tell "follow-up never started" from "follow-up ran, verify
    # pending" — without it a crash between B3 and its verify re-ran B3.
    state["followup_start_sha"] = tag_sha(f"harness/{key}/followup-start") if tag_exists(f"harness/{key}/followup-start") else None
    state["head_sha"] = (run(["git", "rev-parse", "HEAD"]).stdout or "").strip() or None
    state["build_auto_result_files"] = harness_spec.build_auto_result_files(ARTIFACTS_DIR)
    state["codex_layer_skipped"] = bool(is_build_spec and os.path.exists(md_path) and harness_spec.codex_layer_skipped(md_path))
    top = run(["git", "rev-parse", "--show-toplevel"])
    project_root = top.stdout.strip() if top.returncode == 0 and top.stdout.strip() else str(_REPO_ROOT)
    state["codex_in_build"] = bool(harness_spec.build_auto_codex_layer_ids(project_root))
    marker = f"{ARTIFACTS_DIR}{key}.codex-skipped.json"
    resolved_marker = f"{ARTIFACTS_DIR}{key}.codex-skipped.resolved.json"
    state["codex_skipped_marker"] = os.path.exists(marker) or os.path.exists(resolved_marker)
    # issue #44: a skipped codex review makes B3 mandatory, with an adversarial
    # stand-in reviewer (pipeline.md §1 B3). Only the in-build layer skip changes
    # the routing below: it is read from the spec, so it is known when B3 is
    # decided and on a resume. A B2 skip's marker is only written at B4 step 0
    # (after B3) — the pipeline text and `superh.py report` cover that case.
    state["codex_skip_followup"] = bool(state["codex_layer_skipped"] or os.path.exists(marker))
    state["codex_findings"], state["codex_no_findings"] = codex_review_findings(key)
    state["codex_handling_rows"] = count_codex_handling_rows(key)
    state["codex_handling_malformed"] = len(codex_handling_malformed(key))
    state["codex_handling_none"] = codex_handling_has_none_row(key)

    if state["done_tag_exists"]:
        next_action_code = "done"
        next_action = f"story {key} already complete; harness/{key}/done tag set"
    elif state["pipeline"] == "legacy":
        next_action_code, next_action = _legacy_next_action(state, key, stage2_base)
    else:
        next_action_code, next_action = _build_next_action(state, key, md_path)
    state["next_action_code"] = next_action_code
    state["next_action"] = next_action
    return state


def _build_next_action(state, key, md_path):
    """Next step for the BMad 6.11+ build pipeline (pipeline.md §1 B1-B4)."""
    st = state["spec_status"]
    if state["sync_committed"]:
        return "tag-only", f"build-sync committed but harness/{key}/done tag missing — run `git tag harness/{key}/done`"
    if not state["start_tag_exists"]:
        return "not-started", (f"story {key} not started — verify it is backlog in sprint-status.yaml, "
                               f"then `git tag harness/{key}/start` and dispatch B1 build")
    if not state["built_tag_exists"]:
        if st is None and state["build_auto_result_files"]:
            return "blocked", ("bmad-build-auto HALTed before it created a spec — read "
                               + ", ".join(state["build_auto_result_files"]) + " (Status / Blocking condition); solo-dev decides")
        if st == "blocked":
            return "blocked", f"bmad-build-auto HALTed blocked — read `## Auto Run Result` in {md_path}; solo-dev decides"
        if st == "dropped":
            return "blocked", f"the ticket was dropped ({md_path}) — solo-dev decides (abandon the story, or have it reopened in the ticket tree)"
        if harness_spec.is_built(st):
            return "build-verify", f"build finished (spec status {st}) — run `harness-commit.py build-verify {key}`, then tag harness/{key}/built"
        if st in ("draft", "ready-for-dev", "in-progress", "in-review"):
            return "build", f"resume B1: dispatch bmad-build-auto on the existing spec {md_path} (status {st} — it resumes from its own step)"
        return "build", "dispatch B1: bmad-build-auto for this story (fresh run)"
    codex_needed = not state["codex_in_build"] and not state["codex_skipped_marker"]
    if codex_needed and not state["stage3_committed"]:
        if not state["worktree_clean"]:
            return "blocked-dirty", ("B2 codex review report in progress (worktree not clean): an untracked codex-review.md with a "
                                     "`findings:` frontmatter line is a finished run_codex_review.sh report → harness-commit.py 3 "
                                     "(B2.3 edits already in the tree are left unstaged for stage 4: AUTO_SPLIT=); "
                                     "without that line it is a partial leftover → remove it (pipeline.md §B2.1 c)")
        return "codex", "dispatch B2: external codex adversarial review (codex is not mounted inside bmad-build-auto)"
    if state["stage3_committed"] and not state["stage4_committed"]:
        if not state["worktree_clean"]:
            return "blocked-dirty", "B2 codex fix round in progress (worktree not clean); commit via harness-commit.py 4 once handling rows are written"
        if state["codex_no_findings"]:
            return "codex-fix", ("codex review has no findings (`No material findings.`) — B2.3 zero-finding branch: "
                                 "append the `- [none]` row to `### Codex Review Handling (Stage 3)` in the spec, "
                                 f"then `harness-commit.py 4 {key}`; no fix agent, no B3 from this")
        return "codex-fix", "dispatch B2 fix: fresh dev agent handles codex findings"
    followup_recommended = False
    if os.path.exists(md_path):
        followup_recommended = harness_spec.parse_frontmatter(md_path).get("followup_review_recommended") is True
    # a stage-4 commit for a clean codex review (zero findings, `- [none]`
    # row only) fixed nothing, so it is not a B3 trigger (pipeline.md §1 B3)
    codex_fixed = state["stage4_committed"] and not state["codex_no_findings"]
    fs = state["followup_start_sha"]
    # B3 halted (issue #17): bmad-build-auto marks the spec blocked during the
    # follow-up review. Re-dispatching it on a blocked spec only HALTs again
    # (`blocked spec supplied`), so this is a stop, not a resume.
    if fs and not state["followup_tag_exists"] and st == "blocked":
        return "blocked", (f"bmad-build-auto HALTed blocked during the B3 follow-up review — read `## Auto Run Result` "
                           f"in {md_path}; answer it, set status back (in-review), commit, then resume B3")
    # A B3 that has started and whose spec is not done yet is still in flight,
    # even if the trigger flag (followup_review_recommended) changed meanwhile.
    b3_in_flight = bool(fs) and st is not None and not harness_spec.is_built(st)
    codex_layer_skipped = state["codex_layer_skipped"]
    if (codex_fixed or followup_recommended or b3_in_flight or codex_layer_skipped) and not state["followup_tag_exists"]:
        if fs and harness_spec.is_built(st) and state["head_sha"] and state["head_sha"] != fs:
            return "followup-verify", (f"B3 follow-up pass already ran (HEAD moved past harness/{key}/followup-start) — "
                                       f"run `harness-commit.py build-verify {key}`, then tag harness/{key}/followup; do NOT dispatch B3 again")
        if fs and harness_spec.is_built(st) and not state["worktree_clean"]:
            return "blocked-dirty", "follow-up review left a dirty worktree — inspect before re-running build-verify"
        if fs:
            return "followup", (f"resume B3: harness/{key}/followup-start exists, spec status {state['spec_status']} — "
                                "dispatch bmad-build-auto on the spec again (it resumes from its own status); do not re-tag followup-start")
        standin = (" — mandatory: the codex review layer was skipped, add the adversarial stand-in reviewer "
                   "(.claude/harness/prompts/codex-standin-review.md, pipeline.md §1 B3)") if codex_layer_skipped else ""
        return "followup", (f"dispatch B3: `git tag harness/{key}/followup-start`, then bmad-build-auto follow-up review pass "
                            f"on the done spec, then build-verify + tag harness/{key}/followup{standin}")
    return "sync", f"run `harness-commit.py build-sync {key}`, commit, then tag harness/{key}/done"


def _legacy_next_action(state, key, stage2_base):
    """Story started by the legacy create-story/dev-story pipeline (plugin ≤ 0.1.39).

    bmad-create-story / bmad-dev-story are gone in BMad 6.11+ (shims only with
    installShims), so stages 1/2 cannot be resumed; stages 3/4/5 still can
    (codex + freelance fix + bmad-code-review are all still installed)."""
    if state["stage5_committed"]:
        return "tag-only", f"stage 5 committed but harness/{key}/done tag missing — run `git tag harness/{key}/done`"
    if state["stage4_committed"]:
        return ("legacy-stage5", "legacy story: dispatch bmad-code-review final review (see pipeline.md §1.L)") if state["worktree_clean"] \
            else ("blocked-dirty", "legacy stage 5 review in progress (worktree not clean); verify review-findings.json + commit via harness-commit.py 5")
    if state["stage3_committed"]:
        return ("legacy-stage4", "legacy story: dispatch codex fix round (pipeline.md §1 B2 fix prompt applies unchanged)") if state["worktree_clean"] \
            else ("blocked-dirty", "legacy stage 4 dev fix in progress (worktree not clean); commit via harness-commit.py 4 once handling rows are written")
    if state["stage2_committed"]:
        return ("legacy-stage3", f"legacy story: dispatch codex adversarial review (--base {stage2_base or '<stage2_base_sha missing>'})") if state["worktree_clean"] \
            else ("blocked-dirty", "legacy stage 3 codex review in progress (worktree not clean); commit via harness-commit.py 3")
    return ("legacy-stage2", "legacy story stuck before dev: bmad-dev-story no longer exists in BMad 6.11+ — "
                             "reset to harness/{key}/start and re-run the story through the build pipeline".replace("{key}", key))


def format_plain(state):
    lines = [
        f"story_key:               {state['key']}",
        f"codex_layer_skipped:     {state.get('codex_layer_skipped')}",
        f"story_status:            {state['story_status']}",
        f"bmad_major / ticket_ref: {state.get('bmad_major')} / {state.get('ticket_ref')}",
        f"worktree_clean:          {state['worktree_clean']}",
        "",
        f"tag harness/.../start:        {state['start_tag_exists']}",
        f"tag harness/.../stage2-base:  {state['stage2_base_tag_exists']}",
        f"tag harness/.../done:         {state['done_tag_exists']}",
        f"stage2_base_sha:         {state['stage2_base_sha']}",
        "",
        f"stage 1 committed:       {state['stage1_committed']}",
        f"stage 2 committed:       {state['stage2_committed']}",
        f"stage 3 committed:       {state['stage3_committed']}",
        f"stage 4 committed:       {state['stage4_committed']}",
        f"stage 5 committed:       {state['stage5_committed']}",
        "",
        f"pipeline:                {state.get('pipeline')}",
        f"story_md_path:           {state.get('story_md_path')}",
        f"spec_status:             {state.get('spec_status')}",
        f"codex_in_build:          {state.get('codex_in_build')}",
        f"codex_findings:          {state.get('codex_findings')} (no_findings={state.get('codex_no_findings')})",
        f"codex handling rows:     {state.get('codex_handling_rows')} (none_row={state.get('codex_handling_none')}, malformed={state.get('codex_handling_malformed')})",
        f"tag harness/.../built:        {state.get('built_tag_exists')}",
        f"tag harness/.../followup:     {state.get('followup_tag_exists')}",
        f"build-sync committed:    {state.get('sync_committed')}",
        "",
        f"next_action_code:        {state['next_action_code']}",
        f"next_action:             {state['next_action']}",
    ]
    return "\n".join(lines)


# --- Resume-prompt mode (Tier 1, harness-changelog 2026-05-03 §C) ---
#
# When a stage-2 / 4 / 5 subagent gets quota-killed mid-flight, the main
# agent needs to spawn a fresh subagent that picks up where the old one
# left off. Prior to this mode, the main agent had to hand-assemble the
# resume prompt by running git status + grep story md + check JSON files
# — every restart re-did the same recon, with subtle drift each time.
#
# This mode emits a deterministic prompt fragment describing stage-internal
# micro-progress, ready to paste at the head of a fresh-spawn subagent's
# task prompt:
#   - stage 2: tasks `[x]/[ ]` count, dev-result.json existence, worktree
#     change groups by directory (backend / frontend / locales / tests)
#   - stage 4: codex-review.md finding count vs Story md `### Codex Review
#     Handling (Stage 3)` row count
#   - stage 5: review-progress.json findings status distribution,
#     review-findings.json existence, story md `### Review Findings`
#     section presence
#
# Output is plain text (no JSON wrapping). Just paste it into the subagent
# Agent({ prompt: ... }) call.

import re

# Path-group regexes for grouping worktree changes by purpose.
# Order matters — first match wins. Catch-all `other` at the end.
# Sourced from harness-project-config.yaml `extra.path_classifiers`. Falls
# back to hardcoded defaults if missing (see harness_config.get_path_classifiers).
PATH_GROUPS = get_path_classifiers()


def _artifacts_exclude_prefix():
    """Repo-relative prefix excluded from code grouping (with trailing slash).

    Review 2026-06-10 finding #33: this used to be a hardcoded '_bmad-output/'
    while count_artifact_changes() already followed the configured
    artifacts_root — a custom artifacts_root mixed artifacts into the
    project-code group counts. Widen to the parent dir ONLY when that parent
    segment is named '_bmad-output' (the BMad output root also holds planning
    artifacts that should stay out of code grouping — preserves the historical
    '_bmad-output/' behavior for the default layout). Any other layout (e.g.
    artifacts_root under docs/) keeps the exclusion at ARTIFACTS_DIR itself,
    so real sibling files (docs/README.md next to docs/stories/) still show
    up in the resume-prompt code grouping instead of silently vanishing.
    """
    parent = Path(ARTIFACTS_DIR.rstrip("/")).parent
    if parent.name == "_bmad-output":
        return str(parent) + "/"
    return ARTIFACTS_DIR


_ARTIFACTS_EXCLUDE_PREFIX = _artifacts_exclude_prefix()


def group_worktree_changes(porcelain_output):
    """Parse `git status --porcelain` output. Returns dict of {group_name: count}.
    Excludes artifacts-root paths (those are artifacts, tracked separately —
    see _artifacts_exclude_prefix).
    """
    counts = {}
    for line in porcelain_output.splitlines():
        if len(line) < 4:
            continue
        rest = line[3:]
        if " -> " in rest:
            rest = rest.split(" -> ", 1)[1]
        if rest.startswith(_ARTIFACTS_EXCLUDE_PREFIX):
            continue  # artifacts handled separately by stage spec
        matched = None
        for name, pat in PATH_GROUPS:
            if pat.match(rest):
                matched = name
                break
        key = matched or "other"
        counts[key] = counts.get(key, 0) + 1
    return counts


def count_artifact_changes(porcelain_output):
    """Count _bmad-output/implementation-artifacts/ changes by suffix. Returns dict."""
    counts = {}
    for line in porcelain_output.splitlines():
        if len(line) < 4:
            continue
        rest = line[3:]
        if " -> " in rest:
            rest = rest.split(" -> ", 1)[1]
        if not rest.startswith(ARTIFACTS_DIR):
            continue
        fname = rest[len(ARTIFACTS_DIR):]
        if fname.endswith(".md"):
            counts["md"] = counts.get("md", 0) + 1
        elif fname.endswith(".json"):
            counts["json"] = counts.get("json", 0) + 1
        elif fname.endswith(".yaml") or fname.endswith(".yml"):
            counts["yaml"] = counts.get("yaml", 0) + 1
    return counts


def count_story_tasks(key):
    """Read story md, count `- [ ]` and `- [x]` Tasks checkboxes (case-insensitive
    on x). Returns (done, todo, total) — only counts under the top-level
    `## Tasks` (or `## Tasks / Subtasks`) heading and its `### Phase N` subheadings;
    exits the Tasks block when a non-Phase `## ` heading or `# ` heading appears.
    """
    path = _story_md(key)
    if not os.path.exists(path):
        return (0, 0, 0)
    done = 0
    todo = 0
    in_tasks_block = False  # True between `## Tasks` and the next `## ` / `# ` heading
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                m = re.match(r"^(#+)\s+(.+?)\s*$", line)
                if m:
                    level = len(m.group(1))
                    title = m.group(2).lower()
                    if level <= 2:
                        # `## ` / `# ` headings can switch the Tasks block on/off
                        if level <= 2 and ("task" in title) and ("notes" not in title) and ("findings" not in title):
                            in_tasks_block = True
                        else:
                            in_tasks_block = False
                    # `### ` and deeper preserve in_tasks_block (they're sub-phases)
                    continue
                if not in_tasks_block:
                    continue
                m = re.match(r"^\s*-\s*\[([ xX])\]\s", line)
                if m:
                    if m.group(1).lower() == "x":
                        done += 1
                    else:
                        todo += 1
    except OSError:
        pass
    return (done, todo, done + todo)


def count_codex_findings(key):
    """Read <KEY>.codex-review.md, count `[critical]` / `[high]` / `[medium]` /
    `[low]` markers. Returns (sev_counts, total_estimated)."""
    path = f"{ARTIFACTS_DIR}{key}.codex-review.md"
    if not os.path.exists(path):
        return ({}, 0)
    sev = {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()
    except OSError:
        return ({}, 0)
    for label in ("critical", "high", "medium", "low", "info"):
        sev[label] = len(re.findall(rf"\[{label}\]", content, re.IGNORECASE))
    total = sum(sev.values())
    return (sev, total)


_CODEX_FINDING_BULLET = re.compile(r"^- \[(critical|high|medium|low)\] ")
_CODEX_NO_FINDINGS = re.compile(r"^No material findings\.\s*$")


def codex_review_findings(key):
    """(count, no_findings) for <KEY>.codex-review.md in codex-companion's
    rendered format (render.mjs renderReviewResult): one `- [<severity>] title`
    bullet per finding, or the literal `No material findings.` line.
    count is None when the report does not exist."""
    path = f"{ARTIFACTS_DIR}{key}.codex-review.md"
    if not os.path.exists(path):
        return (None, False)
    n = 0
    clean = False
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                if _CODEX_FINDING_BULLET.match(line):
                    n += 1
                elif _CODEX_NO_FINDINGS.match(line):
                    clean = True
    except OSError:
        return (None, False)
    return (n, n == 0 and clean)


def codex_handling_has_none_row(key):
    """True when `### Codex Review Handling` in the spec holds a `- [none]` row
    (the record written for a clean codex review, pipeline.md §1 B2.3)."""
    path = _story_md(key)
    if not os.path.exists(path):
        return False
    in_section = False
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                m = re.match(r"^(#+)\s+(.+?)\s*$", line)
                if m:
                    in_section = "codex review handling" in m.group(2).lower()
                    continue
                if in_section and re.match(r"^\s*-\s*\[none\]", line):
                    return True
    except OSError:
        pass
    return False


def count_codex_handling_rows(key):
    """Distinct F-numbers on well-formed `- [F-N ...]` rows under `### Codex Review
    Handling` in the story md (harness_spec.codex_handling_rows; a finding handled
    twice counts once)."""
    path = _story_md(key)
    if not os.path.exists(path):
        return 0
    return len(harness_spec.codex_handling_rows(path)["ids"])


def codex_handling_malformed(key):
    """Rows in the handling section that name a finding but not in the
    `- [F-N <sev>] ...` form (issue #19): [(line_no, text)]."""
    path = _story_md(key)
    if not os.path.exists(path):
        return []
    return harness_spec.codex_handling_rows(path)["malformed"]


def parse_review_progress(key):
    """Read <KEY>.review-progress.json. Returns dict with phase + findings status counts.
    Tolerates both list-of-objects and dict-of-objects shapes."""
    path = f"{ARTIFACTS_DIR}{key}.review-progress.json"
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
    except (json.JSONDecodeError, OSError):
        return {"phase": "unparseable", "findings_total": 0, "findings_by_status": {}}
    findings = d.get("findings", {})
    items = []
    if isinstance(findings, dict):
        items = list(findings.values())
    elif isinstance(findings, list):
        items = findings
    by_status = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        st = item.get("status", "unknown")
        by_status[st] = by_status.get(st, 0) + 1
    return {
        "phase": d.get("phase", "unknown"),
        "findings_total": len(items),
        "findings_by_status": by_status,
    }


def has_section(key, section_title_substring):
    path = _story_md(key)
    if not os.path.exists(path):
        return False
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                m = re.match(r"^(#+)\s+(.+?)\s*$", line)
                if m and section_title_substring.lower() in m.group(2).lower():
                    return True
    except OSError:
        pass
    return False


# --- Stage 2 enhanced summaries (chore-harness-epic-4-orchestration-observations T3) ---
#
# Three helpers cross-validate the Tasks-checkbox count (which dev-story
# skill maintains async with worktree state) against ground-truth signals:
#   T3.1: directory-grouped worktree landing summary
#   T3.2: git diff --stat summary
#   T3.3: dev-result.json field summary
#
# Goal: fresh subagent reading the resume prompt sees "checkbox 0/104 BUT
# worktree has 18 files landed + 2300 LOC delta + dev-result.json checks
# all pass" cross-comparison instead of mistakenly assuming nothing's done.


def _format_worktree_landing_summary(porcelain_result=None):
    """Group git status --porcelain by first-level directory; expand
    second-level when count > 5 (Q4 RESOLVED). Top 10 desc by count.

    porcelain_result: optional pre-fetched porcelain run() result
    (emit_resume_prompt passes its copy — finding #78); default None keeps
    the helper standalone-callable (orchestration_observations_test.sh T3.f1).
    """
    r = porcelain_result if porcelain_result is not None else run(["git", "status", "--porcelain"])
    if r.returncode != 0:
        return "**worktree 落地清单**：（无法读 git status — fallback 到 no-op）"
    paths = []
    for line in r.stdout.splitlines():
        if len(line) < 4:
            continue
        rest = line[3:]
        if " -> " in rest:
            rest = rest.split(" -> ", 1)[1]
        paths.append(rest)
    if not paths:
        return "**worktree 落地清单**：（空）"

    # Group by first-level dir
    first_level = {}  # dir → list of paths
    for p in paths:
        if "/" in p:
            first = p.split("/", 1)[0] + "/"
        else:
            first = "(root)"
        first_level.setdefault(first, []).append(p)

    # Expand 2nd-level when > 5
    rows = []  # list of (dir_label, count, total_size_bytes)
    for d, group_paths in first_level.items():
        if len(group_paths) > 5 and d != "(root)":
            second = {}
            for p in group_paths:
                parts = p.split("/", 2)
                if len(parts) >= 3:
                    sub = parts[0] + "/" + parts[1] + "/"
                else:
                    sub = parts[0] + "/" + (parts[1] if len(parts) > 1 else "")
                second.setdefault(sub, []).append(p)
            for sd, sg in second.items():
                rows.append((sd, len(sg), _sum_file_size(sg)))
        else:
            rows.append((d, len(group_paths), _sum_file_size(group_paths)))

    rows.sort(key=lambda x: -x[1])
    out = ["**worktree 落地清单**（按目录分组，前 10 desc by file count）："]
    for d, cnt, size in rows[:10]:
        out.append(f"- `{d}`: {cnt} 文件 ({_humanize_size(size)})")
    if len(rows) > 10:
        out.append(f"- ... and {len(rows) - 10} more directories")
    return "\n".join(out)


def _sum_file_size(paths):
    total = 0
    for p in paths:
        try:
            total += os.path.getsize(p)
        except OSError:
            pass
    return total


def _humanize_size(b):
    if b < 1024:
        return f"{b}B"
    if b < 1024 ** 2:
        return f"{b / 1024:.1f}KB"
    if b < 1024 ** 3:
        return f"{b / 1024 ** 2:.1f}MB"
    return f"{b / 1024 ** 3:.2f}GB"


def _format_git_diff_stat_summary():
    """git diff --stat HEAD output, top 20 lines, "... and N more files" overflow."""
    r = run(["git", "diff", "--stat", "HEAD"])
    if r.returncode != 0:
        return "**git diff --stat 摘要**：（无法读 git diff — fallback 到 no-op）"
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    if not lines:
        return "**git diff --stat 摘要**：（空 — HEAD 与 worktree 一致）"
    out = ["**git diff --stat 摘要**（前 20 行）：", "```"]
    for ln in lines[:20]:
        out.append(ln)
    if len(lines) > 20:
        out.append(f"... and {len(lines) - 20} more files")
    out.append("```")
    return "\n".join(out)


def _format_dev_result_summary(key):
    """dev-result.json existence + key field overview, or "**未写**" notice."""
    path = f"{ARTIFACTS_DIR}{key}.dev-result.json"
    if not os.path.exists(path):
        return "**dev-result.json**: **未写**（机器可读完成门必交付）"
    try:
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        return f"**dev-result.json**: 已写但解析失败：{e}"
    out = ["**dev-result.json**（已写，字段一览）："]
    checks = d.get("checks", {})
    if isinstance(checks, dict) and checks:
        # Show tri-state values inline
        items = ", ".join(f"{k}={v!r}" for k, v in checks.items())
        out.append(f"- checks: {items}")
    files_changed = d.get("files_changed_count")
    if files_changed is not None:
        out.append(f"- files_changed_count: {files_changed}")
    code_count = d.get("files_changed_count_code")  # D2 chore field; harmless if absent
    if code_count is not None:
        out.append(f"- files_changed_count_code: {code_count}")
    final_status = d.get("final_story_status")
    if final_status:
        out.append(f"- final_story_status: `{final_status}`")
    return "\n".join(out)


def emit_resume_prompt(key, stage):
    """Print a ready-to-paste fresh-spawn prompt fragment for the given stage."""
    # One porcelain fetch shared by compute_state / grouping / landing summary
    # (finding #78 — these used to each run their own `git status --porcelain`).
    porcelain_r = run(["git", "status", "--porcelain"])
    state = compute_state(key, porcelain_result=porcelain_r)
    porcelain = porcelain_r.stdout
    worktree_total = sum(1 for line in porcelain.splitlines() if line.strip())
    path_groups = group_worktree_changes(porcelain)
    artifact_counts = count_artifact_changes(porcelain)

    out = []
    out.append(f"**前情提要（由 harness-state.py --resume-prompt 自动生成）**：前一个 subagent 跑这个 stage 时被中断（典型：runtime quota 耗尽）。worktree 已有部分进度落地，**先读现场再决定动作**——不要从零重做。")
    out.append("")
    out.append(f"**当前状态**（从 sprint-status / git tags / worktree 探测）：")
    out.append(f"- story_key: `{key}`")
    out.append(f"- story md Status 段: `{read_story_status_for_resume(key)}`")
    out.append(f"- sprint-status.yaml 状态: `{state['story_status']}`")
    out.append(f"- worktree 干净: `{state['worktree_clean']}`（{worktree_total} 个文件改动）")
    out.append(f"- harness/<key>/start tag: `{state['start_tag_exists']}`")
    out.append(f"- stage2_base_sha: `{state['stage2_base_sha']}`")
    out.append("")

    if path_groups:
        out.append("**worktree 改动分组**（按目录 prefix 推断）：")
        for name, count in sorted(path_groups.items(), key=lambda kv: -kv[1]):
            out.append(f"- {name}: {count} 文件")
        out.append("")
    if artifact_counts:
        out.append(f"**implementation-artifacts/ 改动**: {artifact_counts}")
        out.append("")

    if stage == 2:
        done, todo, total = count_story_tasks(key)
        out.append(f"**Stage 2 micro-progress**：")
        out.append(f"- Tasks checkbox: `{done}/{total}` 已 [x]（剩余 [ ] {todo} 项）")
        out.append("")
        # T3.1 + T3.2 + T3.3 (chore-harness-epic-4-orchestration-observations)
        # — checkbox 与 worktree 落地异步，三段交叉对比让 fresh subagent 不被
        # "0/104" 误导。互补不替代：checkbox 仍然显示。
        out.append(_format_worktree_landing_summary(porcelain_r))
        out.append("")
        out.append(_format_git_diff_stat_summary())
        out.append("")
        out.append(_format_dev_result_summary(key))
        out.append("")
        out.append("**fresh agent 续作动作**（按顺序）：")
        out.append("1. 先 Read story md 看哪些 task 实际完成（worktree 文件落地 ≠ task checkbox 推进，dev-story skill 经常漏同步）。")
        out.append("2. 交叉对比上面 3 段：worktree 已落地 N 文件 + git diff 显示 +X/-Y + dev-result.json 是否齐 → 三个信号都看，不要只信 checkbox。")
        verification_lines = get_verification_commands().splitlines()
        out.append(f"3. 跑 verification ({' + '.join(f'`{ln}`' for ln in verification_lines)})；任何 fail 就修。")
        out.append("4. 把实际已完成的 task checkbox 从 `[ ]` 翻成 `[x]`。")
        out.append("5. 完成剩余未做的 task（若有）。")
        out.append("6. 把 story md Status 推进到 `review`。")
        out.append("7. 用 Write 工具产出 `<KEY>.dev-result.json`（tri-state schema）。")
        out.append("")
        out.append("**禁止**：不要从零重写 worktree 已落地的代码；不要做任何 git 操作；不要扩 scope。")

    elif stage == 4:
        sev, total_findings = count_codex_findings(key)
        bullets, no_findings = codex_review_findings(key)
        if bullets:
            # rendered `- [<sev>] ...` bullets are exact; the tag scan above is
            # only an estimate for hand-pasted (pre-0.3.1) reports
            total_findings = bullets
        handling_rows = count_codex_handling_rows(key)
        out.append(f"**Stage 4 micro-progress**：")
        sev_str = ", ".join(f"{k}={v}" for k, v in sev.items() if v > 0)
        out.append(f"- codex-review.md 中 finding 计数（按严重度标签估算）: {sev_str or 'n/a'}（合计约 {total_findings}）")
        if no_findings:
            out.append("- codex 报告是 `No material findings.`：没有要处理的 finding。只需在 spec 末尾 "
                       "`### Codex Review Handling (Stage 3)` 段写一行 `- [none] codex 报告 No material findings.，无需处理`（已有就不重复写），然后停止")
        out.append(f"- story md `### Codex Review Handling (Stage 3)` 段已记录: `{handling_rows}` 条")
        bad = codex_handling_malformed(key)
        if bad:
            out.append(f"- 其中 `{len(bad)}` 行格式不对（不算进上面的条数），先把它们改写成 "
                       "`- [F-<n> <严重度>] <短描述> — fixed|wontfix|deferred: <说明>`，只改格式不改内容：")
            for no, text in bad[:10]:
                out.append(f"  - 第 {no} 行：{text[:160]}")
        out.append(f"- 缺口: 约 `{max(0, total_findings - handling_rows)}` 条 finding 待处理")
        out.append("")
        out.append("**fresh agent 续作动作**（按顺序）：")
        out.append("1. Read codex-review.md + story md `### Codex Review Handling (Stage 3)` 段，确认已处理 finding（按 F-N 编号 dedupe）")
        out.append("2. **从中断处接着处理**剩余 finding（按 critical → high → medium → low 顺序）")
        out.append("3. 每条 finding 处理后立即在 Codex Review Handling 段追加一行（fixed/wontfix/deferred）")
        out.append("4. 任务结束条件：所有 codex finding 各有一条处理记录")
        out.append("")
        out.append("**禁止**：不要重新发现已经处理的 finding；不要做任何 git 操作。")

    elif stage == 5:
        rp = parse_review_progress(key)
        rf_exists = os.path.exists(f"{ARTIFACTS_DIR}{key}.review-findings.json")
        rf_section = has_section(key, "review findings")
        out.append(f"**Stage 5 micro-progress**：")
        if rp is None:
            out.append(f"- review-progress.json: **不存在**（fresh agent 从零开始 review）")
        else:
            out.append(f"- review-progress.json phase: `{rp['phase']}`，findings 总数: `{rp['findings_total']}`")
            for st, n in sorted(rp['findings_by_status'].items()):
                out.append(f"  - `{st}`: {n}")
        out.append(f"- review-findings.json (机器完成门): {'已写' if rf_exists else '**未写**（必交付）'}")
        out.append(f"- story md `### Review Findings` 段: {'已加' if rf_section else '未加'}")
        out.append("")
        out.append("**fresh agent 续作动作**（按顺序）：")
        if rp and rp.get("findings_total", 0) > 0:
            out.append("1. Read review-progress.json + story md，**信任 status != pending 的条目**（已 finalize），仅处理 pending 项")
            out.append("2. 跑 verification 确认 worktree 已 patch 的代码不破坏既有测试")
            out.append("3. 把所有 pending finding 推进到 patched/deferred/dismissed 之一")
        else:
            out.append("1. 跑完整 review（按 prompt 模板）")
        out.append("4. 必须用 Write 工具产出 review-findings.json（unresolved 计数 + final_story_status）")
        out.append("5. 若 unresolved.{critical+high+medium} == 0 → 把 story md Status 推到 `done`，progress JSON phase 设为 `done`")
        out.append("")
        out.append("**review-progress.json schema 强制约束**：findings 字段必须用 dict 结构 `{F1: {...}, F2: {...}}`（不要用 list）。")
        out.append("**禁止额外 artifact**：在 implementation-artifacts/ 下**只允许** `<KEY>.md` / `<KEY>.review-progress.json` / `<KEY>.review-findings.json` / `sprint-status.yaml` / `deferred-work.md`。**不要写** `<KEY>.bmad-code-review.md` 等额外 .md（harness 会自动剔除但增加 commit 噪音）。")
        out.append("**禁止**：不要重新 review 已 finalize 的 finding；不要做任何 git 操作；不要扩 scope。")

    else:
        out.append(f"**Stage {stage} 暂未支持 resume-prompt 模式**。")
        out.append("当前支持的 stage: 2 / 4 / 5（产生大量 worktree 中间状态的阶段）。")
        out.append("Stage 1 / 3 / 6 因为产物边界小，配额耗尽后通常重跑成本可接受。")

    print("\n".join(out))


# --- Halt-recovery check (chore-harness-epic-4-orchestration-observations T4) ---
#
# Three-state verdict for the "work-done-but-message-lost" path identified
# in epic-4 retro: stage 5 quota halt fired AFTER the subagent had already
# written all expected products + advanced story md Status — but before the
# return message reached the main agent. Previously the only continuation
# pattern was "spawn fresh subagent and re-do"; this command lets the main
# agent (or solo-dev) check ground truth instead and choose a faster path.
#
# Outputs (Q5 + Q6 RESOLVED — 仅诊断，不副作用，建议命令但不自动跑):
#   READY_TO_COMMIT — all expected products present + Status consistent
#   NEED_RESUME      — expected products absent → fresh subagent path
#   INCONSISTENT     — partial: some products present, others missing →
#                      manual intervention required (typical: progress.json
#                      exists but findings.json was never written → patching
#                      was interrupted mid-flight)
#
# Stage product specs are hard-coded — they mirror harness-commit.py STAGES
# expected-output table. The main agent can run this check from the §3 halt
# template (option 0) before deciding spawn-vs-commit.

# Stage product specs:
#   stage_marker — products that uniquely indicate this-stage work landed
#                  (their absence implies stage hasn't started). When present,
#                  Status check applies. When all absent, verdict = NEED_RESUME.
#   partial      — incremental progress products (review-progress.json etc.).
#                  Their presence with stage_marker missing → INCONSISTENT.
#   expect_status — story md Status value implied by stage being complete.
#                   Mismatch only matters when stage_marker products exist
#                   (otherwise stage hasn't finished — Status diff is normal).
HALT_RECOVERY_SPECS = {
    "1": {
        "stage_marker": [("{STORY_MD}", "story md")],
        "partial":  [],
        "expect_status": None,
    },
    "2": {
        "stage_marker": [
            ("{ARTIFACTS_DIR}{key}.dev-result.json", "dev-result.json"),
        ],
        "partial": [],
        "expect_status": "review",
    },
    "3": {
        "stage_marker": [("{ARTIFACTS_DIR}{key}.codex-review.md", "codex-review.md")],
        "partial":  [],
        "expect_status": None,
    },
    "4": {
        # Stage 4 has no machine-readable marker file beyond story md edits.
        # Use story md presence + Status=review (still review at end of stage 4).
        "stage_marker": [("{STORY_MD}", "story md (Codex Review Handling 段)")],
        "partial":  [],
        "expect_status": "review",
    },
    "5": {
        "stage_marker": [
            ("{ARTIFACTS_DIR}{key}.review-findings.json", "review-findings.json"),
        ],
        "partial": [
            ("{ARTIFACTS_DIR}{key}.review-progress.json", "review-progress.json (incremental)"),
        ],
        "expect_status": "done",
    },
}


def emit_halt_recovery_check(key, stage):
    """Print 3-state verdict + suggested next command. Always exit 0 (the
    diagnostic itself succeeds — caller interprets the verdict line)."""
    stage_str = str(stage)
    spec = HALT_RECOVERY_SPECS.get(stage_str)
    if spec is None:
        sys.stderr.write(
            f"unknown stage: {stage} — supported stages: {sorted(HALT_RECOVERY_SPECS.keys())}\n"
        )
        sys.exit(1)

    present_marker = []
    missing_marker = []
    for tpl, label in spec["stage_marker"]:
        path = tpl.format(ARTIFACTS_DIR=ARTIFACTS_DIR, key=key, STORY_MD=_story_md(key))
        if os.path.exists(path):
            present_marker.append((path, label))
        else:
            missing_marker.append((path, label))

    present_partial = []
    for tpl, label in spec["partial"]:
        path = tpl.format(ARTIFACTS_DIR=ARTIFACTS_DIR, key=key, STORY_MD=_story_md(key))
        if os.path.exists(path):
            present_partial.append((path, label))

    consistency_issues = []
    actual_status = read_story_status_for_resume(key)
    # Only enforce Status when stage_marker is fully present (otherwise stage
    # hasn't completed and a "wrong" Status is normal — e.g., Status=review
    # while stage 5 hasn't started yet is the expected baseline).
    if spec["expect_status"] and not missing_marker:
        if actual_status is None:
            consistency_issues.append(f"story md Status 行缺失（无法读 `{_story_md(key)}` Status 段）")
        elif actual_status != spec["expect_status"]:
            consistency_issues.append(
                f"story md Status='{actual_status}' 但 stage {stage_str} 期望 '{spec['expect_status']}'"
            )

    # Verdict logic:
    #   stage_marker all present + Status matches  → READY_TO_COMMIT
    #   stage_marker all present + Status mismatch → INCONSISTENT
    #   stage_marker partially present             → INCONSISTENT
    #   stage_marker all missing + partial exists  → INCONSISTENT
    #   stage_marker all missing + no partial      → NEED_RESUME
    if not missing_marker:
        verdict = "INCONSISTENT" if consistency_issues else "READY_TO_COMMIT"
    elif present_marker or present_partial:
        verdict = "INCONSISTENT"
    else:
        verdict = "NEED_RESUME"

    print(verdict)
    print(f"# halt-recovery-check stage={stage_str} key={key}")
    print(f"# verdict: {verdict}")
    if present_marker:
        print("# present stage_marker products:")
        for p, label in present_marker:
            print(f"#   - {p} ({label})")
    if present_partial:
        print("# present partial products:")
        for p, label in present_partial:
            print(f"#   - {p} ({label})")
    if missing_marker:
        print("# MISSING stage_marker products:")
        for p, label in missing_marker:
            print(f"#   - {p} ({label})")
    if consistency_issues:
        print("# CONSISTENCY issues:")
        for issue in consistency_issues:
            print(f"#   - {issue}")

    if verdict == "READY_TO_COMMIT":
        print(f"# suggested next: python3 .claude/harness/scripts/harness-commit.py {stage_str} {key}")
    elif verdict == "NEED_RESUME":
        print(
            f"# suggested next: spawn fresh general-purpose subagent for stage {stage_str};"
            f" use `python3 .claude/harness/scripts/harness-state.py {key} --resume-prompt --stage {stage_str}`"
            " for the resume prompt fragment"
        )
    else:  # INCONSISTENT
        print(
            "# suggested next: manual intervention — read the partial products"
            " above + decide whether to (a) backfill missing products from"
            " present partial state, or (b) revert + spawn fresh subagent."
            " halt-recovery-check 不自动跑 commit / reset / stash（Q5+Q6 RESOLVED — 仅诊断）。"
        )

    sys.exit(0)


# KEEP IN SYNC with harness-commit.py `_STATUS_LINE_RE` + `_normalize_status_value`
# (hand-copied to avoid the import dance on a hyphenated module name).
# Review 2026-06-10 finding #76: the two copies had drifted — this one lacked
# the `- Status:` list variant and its `(\w+)` capture only accepted
# single-word values, so `Status: in-progress` / `Status: Ready for Review` /
# `Status: done ✅` all read as None and the resume-prompt / halt-recovery
# diagnostics mis-reported "Status 行缺失" for lines that exist.
_STATUS_LINE_RE = re.compile(
    r"^\s*(?:[-*]\s+)?\*{0,2}Status\*{0,2}\s*[:：]\s*(.*?)\s*$",
    re.IGNORECASE,
)


def _normalize_status_value(raw):
    """Strip markdown decoration / trailing emoji from a Status value and
    lowercase it: `*review*` → `review`, `done ✅` → `done`,
    `Ready for Review` → `ready for review`. Returns "" when nothing
    survives the strip. (Mirror of harness-commit.py — keep in sync.)"""
    v = raw.strip().strip("`").strip()
    v = v.strip("*_").strip()
    v = re.sub(r"[^\w-]+$", "", v)  # trailing emoji / punctuation decoration
    return v.lower()


def read_story_status_for_resume(key):
    """Lightweight Status reader (mirrors harness-commit.read_story_status without the import dance)."""
    path = _story_md(key)
    if not os.path.exists(path):
        return None
    if harness_spec.is_build_record(path):
        fm_status = harness_spec.spec_status(path)
        if fm_status:
            return fm_status
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                m = _STATUS_LINE_RE.match(line)
                if not m:
                    continue
                v = _normalize_status_value(m.group(1))
                if v:
                    return v
    except OSError:
        pass
    return None


def list_in_flight():
    """Story keys the harness started but did not finish, by start-tag creation
    order. Replaces the old `find-by-status review` heuristic for --continue:
    in BMad 6.11+ projects `review` also means "interactive bmad-build done,
    awaiting merge", which has nothing to do with an interrupted harness run."""
    r = run(["git", "for-each-ref", "--sort=creatordate", "--format=%(refname:strip=2)",
             "refs/tags/harness/"])
    if r.returncode != 0:
        return []
    refs = r.stdout.split()
    subjects = _load_commit_subjects()
    done = {ref[len("harness/"):-len("/done")] for ref in refs if ref.endswith("/done")}
    out = []
    for ref in refs:
        if ref.endswith("/start"):
            k = ref[len("harness/"):-len("/start")]
            if k in done or k in out:
                continue
            # Finished or dropped OUTSIDE the harness (manual close, wont-do,
            # cancelled):
            # an abandoned start tag must not keep the story "in flight"
            # forever. Judge by the COMMITTED sprint-status and require that
            # no harness close-out commit exists — build-sync flips the
            # worktree copy to done before it commits, and after its commit
            # the done tag may still be missing; both are unfinished harness
            # runs that --continue must still find (codex review 2026-10-27).
            if committed_story_status(k) in harness_spec.TERMINAL_STORY_STATUSES and not _harness_closed(k, subjects):
                continue
            out.append(k)
    return out


def committed_story_status(key):
    """Status of `key` in HEAD's sprint-status.yaml (single-line or block
    form), or None. Ignores uncommitted worktree edits on purpose. BMad 7.x: the
    status in HEAD's build record."""
    if harness_bmad.is_v7(_REPO_ROOT):
        return harness_bmad.status_at(_REPO_ROOT, "HEAD", key)
    rel = f"{ARTIFACTS_DIR}sprint-status.yaml"
    r = run(["git", "show", f"HEAD:{rel}"])
    if r.returncode != 0:
        return None
    in_block = False
    pending = False
    for line in r.stdout.splitlines():
        if line.startswith("development_status:"):
            in_block = True
            continue
        if not in_block:
            continue
        if line and not line[0].isspace() and not line.lstrip().startswith("#"):
            break
        if pending:
            m = re.match(r"^\s+status:\s*['\"]?([^\s#'\"]+)", line)
            if m:
                return m.group(1)
            if re.match(r"^\s+\S", line) and not line.startswith("    "):
                return None
            continue
        m = re.match(rf"^\s+{re.escape(key)}:\s*(.*)$", line)
        if m:
            val = m.group(1).split("#", 1)[0].strip().strip("'\"")
            if val:
                return val
            pending = True
    return None


def _harness_closed(key, subjects):
    """True when a harness close-out commit for `key` exists (new build-sync
    or legacy stage 5)."""
    if subjects is None:
        return False
    return (STAGE_SUBJECTS["sync_committed"].format(key=key) in subjects
            or STAGE_SUBJECTS["stage5_committed"].format(key=key) in subjects)


def codex_skipped_markers(epic=None):
    """Unresolved <KEY>.codex-skipped.json markers (issue #44): [(key, data)],
    sorted by key; only epic `epic` when given."""
    out = []
    try:
        names = sorted(os.listdir(ARTIFACTS_DIR))
    except OSError:
        return out
    for name in names:
        if not name.endswith(".codex-skipped.json"):
            continue
        key = name[:-len(".codex-skipped.json")]
        if epic is not None and not key.startswith(f"{epic}-"):
            continue
        try:
            with open(os.path.join(ARTIFACTS_DIR, name), "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        out.append((key, data if isinstance(data, dict) else {}))
    return out


def emit_codex_base(key):
    """`<KEY> --codex-base`: the review base codex-catchup uses (issue #48).

    A marker written for a lane that integrate rebased recorded the commit the lane
    was cut from, so `base..head` also covered the stories merged in between. The
    start tag was moved onto the sprint commit the lane really sits on; when it
    descends from the recorded base, it is the right one."""
    def sha(rev):
        r = run(["git", "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"])
        return r.stdout.strip() if r.returncode == 0 else ""

    def older(a, b):
        return a != b and run(["git", "merge-base", "--is-ancestor", a, b]).returncode == 0
    cands = []
    for suffix in (".codex-skipped.json", ".codex-skipped.resolved.json"):
        try:
            with open(f"{ARTIFACTS_DIR}{key}{suffix}", "r", encoding="utf-8") as f:
                cands.append(("marker", str((json.load(f) or {}).get("stage2_base_sha") or "")))
        except (OSError, ValueError, AttributeError):
            pass
    md = _story_md(key)
    if os.path.exists(md):
        cands.append(("spec", str(harness_spec.parse_frontmatter(md).get("baseline_revision") or "")))
    cands.append(("stage2-base", f"refs/tags/harness/{key}/stage2-base"))
    start = sha(f"refs/tags/harness/{key}/start")
    base, src, warn = "", "", []
    for name, rev in cands:
        got = sha(rev) if rev else ""
        if got:
            base, src = got, name
            break
        if rev and name != "stage2-base":
            warn.append(f"{name} 里记的 base {rev[:12]} 在仓库里找不到，改用下一个来源")
    if not base:
        base, src = start, "start-tag"
    elif start and older(base, start):
        warn.append(f"{src} 里记的 base {base[:12]} 是合流 rebase 之前的起点，改用 harness/{key}/start（{start[:12]}），"
                    "否则别的 story 的提交会算进这次 review")
        base, src = start, "start-tag"
    if not base:
        print("STATUS=halt")
        print(f"REASON=找不到 {key} 的 review 起点（marker、spec、harness/{key}/start 都没有）")
        sys.exit(1)
    print(f"STAGE2_BASE={base}")
    print(f"STAGE2_BASE_SOURCE={src}")
    for w in warn:
        print(f"WARN={w}")


def emit_codex_skipped(epic=None, before=None):
    """`--codex-skipped [--epic N | --before KEY]`: what the retro gate, the release
    story gate (issue #63) and the board need."""
    import harness_config
    if before:
        import fnmatch
        globs = harness_config.get_codex_gate_stories()
        epic = harness_spec.epic_of_key(before)
        print("GATE_STORY=" + ("yes" if any(fnmatch.fnmatchcase(before, g) for g in globs) else "no"))
    marks = codex_skipped_markers(epic)
    for key, d in marks:
        print(f"CODEX_SKIPPED={key} reason={d.get('reason') or '?'} skipped_at={d.get('skipped_at') or '?'}")
    print(f"CODEX_SKIPPED_COUNT={len(marks)}")
    if epic is not None:
        skipped = {k for k, _ in marks}
        r = run([sys.executable, str(Path(__file__).resolve().parent / "sprint-status.py"), "epic-stories", str(epic)])
        rows = [(ln.split("\t") + [""])[:2] for ln in r.stdout.splitlines() if ln.strip()] if r.returncode == 0 else []
        # stories that are not done yet have no marker yet and don't break a run of skips
        order = [k for k, st in rows if k in skipped or st.strip() == "done"]
        pairs = [f"{a},{b}" for a, b in zip(order, order[1:]) if a in skipped and b in skipped]
        print("CONSECUTIVE=" + (";".join(pairs) if pairs else "none"))
    gate = (harness_config._cli_get("codex_skip_gate", "warn")[0] or "warn").strip().strip("'\"").lower()
    print("GATE=" + (gate if gate in ("warn", "block") else "warn"))


def main():
    parser = argparse.ArgumentParser(description="Single-source-of-truth state query for the super-harness pipeline")
    parser.add_argument("key", nargs="?", help="story key, e.g. 1-3-postgresql-baseline-schema")
    fmt = parser.add_mutually_exclusive_group()
    fmt.add_argument("--json", action="store_const", dest="format", const="json", default="json")
    fmt.add_argument("--plain", action="store_const", dest="format", const="plain")
    parser.add_argument("--resume-prompt", action="store_true",
                        help="emit a ready-to-paste fresh-spawn prompt fragment for stage continuation")
    parser.add_argument("--halt-recovery-check", action="store_true",
                        help="(chore-harness-epic-4-orchestration-observations T4) emit halt-recovery verdict (READY_TO_COMMIT / NEED_RESUME / INCONSISTENT)")
    parser.add_argument("--story-md", action="store_true",
                        help="print the resolved story spec path (spec-<key>.md, legacy <key>.md) and exit")
    parser.add_argument("--in-flight", action="store_true",
                        help="list story keys with harness/<key>/start but no harness/<key>/done tag (oldest first)")
    parser.add_argument("--codex-skipped", action="store_true",
                        help="list unresolved <KEY>.codex-skipped.json markers + CONSECUTIVE= + GATE= (issue #44)")
    parser.add_argument("--epic", default=None, help="(with --codex-skipped) only this epic")
    parser.add_argument("--before", default=None, metavar="KEY",
                        help="(with --codex-skipped) this story is next: its epic's markers + GATE_STORY= (codex_gate_stories)")
    parser.add_argument("--codex-base", action="store_true",
                        help="print the codex review base of <key> (STAGE2_BASE=, issue #48)")
    parser.add_argument("--stage", type=int, choices=[1, 2, 3, 4, 5, 6],
                        help="(with --resume-prompt or --halt-recovery-check) which stage to inspect")
    args = parser.parse_args()

    if args.in_flight:
        for k in list_in_flight():
            print(k)
        return
    if args.codex_skipped:
        emit_codex_skipped(args.epic, args.before)
        return
    if not args.key:
        parser.error("story key is required (except with --in-flight)")
    if args.codex_base:
        emit_codex_base(args.key)
        return
    if args.story_md:
        print(_story_md(args.key))
        return

    if args.resume_prompt:
        if args.stage is None:
            sys.stderr.write("error: --resume-prompt requires --stage <N>\n")
            sys.exit(2)
        emit_resume_prompt(args.key, args.stage)
        return

    if args.halt_recovery_check:
        if args.stage is None:
            sys.stderr.write("error: --halt-recovery-check requires --stage <N>\n")
            sys.exit(2)
        emit_halt_recovery_check(args.key, args.stage)
        return

    state = compute_state(args.key)
    s7 = harness_bmad.story(_REPO_ROOT, args.key) if harness_bmad.is_v7(_REPO_ROOT) else None
    # what pipeline.md §0.7 dispatches with: `ticket <TICKET_REF>`
    state["bmad_major"] = 7 if harness_bmad.is_v7(_REPO_ROOT) else 6
    state["ticket_ref"] = s7["ref"] if s7 else None
    state["ticket_gates"] = {g: harness_bmad.gate_text(g) for g in s7["gates"]} if s7 else {}
    if args.format == "json":
        print(json.dumps(state, indent=2))
    else:
        print(format_plain(state))


if __name__ == "__main__":
    try:
        main()
    except harness_bmad.BmadError as err:
        sys.exit(f"REASON=读不了 ticket 树：{err}")
