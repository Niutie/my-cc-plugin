"""harness_spec — story spec resolution + frontmatter helpers (BMad 6.11+ build pipeline).

BMad 6.11 merged create-story / dev-story into `bmad-build` / `bmad-build-auto`.
The build skills write the story spec as `spec-<slug>.md` (slug leads with the
story key) with the status in YAML frontmatter, instead of the legacy
`<KEY>.md` + `Status:` body line. Every harness script that used to hardcode
`f"{ARTIFACTS_DIR}{key}.md"` resolves the story file through this module, so
both layouts keep working side by side (legacy stories from plugin ≤ 0.1.39
stay readable).

Importable (sourceable lib, never executed directly). No third-party
dependency is required: PyYAML is used when present, otherwise a small
fallback parser handles the frontmatter shapes bmad-build-auto writes
(top-level scalars + the `deferred:` list of maps with block scalars).
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness_bmad  # noqa: E402  (BMad 6.x / 7.x differences — issue #64)
from harness_bmad import is_build_record, is_built  # noqa: E402,F401  (re-exported for callers)

try:  # optional — harness scripts must run without it
    import yaml as _yaml  # type: ignore
except Exception:  # pragma: no cover - environment dependent
    _yaml = None

try:
    import tomllib as _tomllib  # py3.11+
except Exception:  # pragma: no cover
    _tomllib = None


# bmad-build-auto spec-template.md frontmatter `status` vocabulary.
# BMad 7 adds `built` (finished; `done` is left to the orchestrator) and `dropped`.
SPEC_STATUSES = ("draft", "ready-for-dev", "in-progress", "in-review", "built", "done", "blocked", "dropped")

# sprint-status.yaml story statuses.
# BMad template vocabulary for a story still on its way to `done`.
ACTIVE_STORY_STATUSES = ("backlog", "ready-for-dev", "in-progress", "review")
# Closed without delivery. Not in the BMad template, but real projects use
# `wont-do` for stories dropped mid-sprint and `cancelled` for stories voided at
# planning time (superseded / merged elsewhere, key kept for traceability —
# issue #13). Upstream bmad-retrospective still counts them as pending and
# forces verdict `rejected`; harness reports them as EPIC_WONT_DO=.
DROPPED_STORY_STATUSES = ("wont-do", "cancelled", "canceled")
TERMINAL_STORY_STATUSES = ("done",) + DROPPED_STORY_STATUSES

# Dependency tokens with this prefix name a condition outside the sprint (a sign-off,
# another team's contract). They never resolve to a story; the story waits until the
# token is removed from its dependency list (issue #15).
EXTERNAL_DEP_PREFIX = "ext-"


def is_external_dep(token) -> bool:
    return str(token).startswith(EXTERNAL_DEP_PREFIX)


def _dep_tokens(raw: str) -> list[str]:
    raw = raw.strip()
    if raw.startswith("["):
        inner = raw[1:raw.rfind("]")] if "]" in raw else raw[1:]
        items = inner.split(",")
    else:
        items = [raw]
    out = []
    for x in items:
        x = _strip_comment(x).strip().strip("'\"")
        if x:
            out.append(x)
    return out


class DependencyParseError(ValueError):
    """story_dependencies has a line the parser can't place. Raised instead of
    dropping it: a lost prerequisite lets a story start too early (issue #33)."""


def parse_story_dependencies(text: str) -> dict:
    """Top-level `story_dependencies:` of sprint-status.yaml → {story_key: [tokens]}.

    BMad 6.12.4's sprint_plan.py / retrospective sprint_status.py only understand the
    single-line `key: status` layout under development_status, so dependencies live in
    their own top-level map (sprint_plan.py generate keeps unknown top-level keys —
    issue #14). Same value syntax as parallel.yaml deps_overrides:

        story_dependencies:
          1-2-b: [1-1]            # inline list; [] = explicitly independent
          1-3-c:
            - 1-1
            - ext-contract-signoff
          1-4-d: [1-1, 1-2,
                1-3]              # a flow list may run over several lines

    The last form is what BMad's retrospective sprint_status.py writes back: it
    round-trips the file with ruamel at the default width of 80 and folds a long
    flow list (issue #33). A line that fits none of these raises
    DependencyParseError. No YAML library: `1.10` would load as the float 1.1.
    """
    out: dict = {}
    in_map = False
    child = None
    cur = None
    flow = None      # text of a flow list whose `]` hasn't come yet
    flow_line = 0
    for n, line in enumerate(text.splitlines(), 1):
        if flow is not None:
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if not line[0].isspace():
                raise DependencyParseError(
                    f"story_dependencies 第 {flow_line} 行 {cur} 的列表没有闭合（缺 `]`），第 {n} 行已是下一个顶层键")
            flow += " " + _strip_comment(line.strip())
            if "]" in flow:
                out[cur].extend(_dep_tokens(flow))
                flow = None
            continue
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[0].isspace():
            if in_map:
                break
            in_map = re.match(r"^story_dependencies:\s*(#.*)?$", line) is not None
            continue
        if not in_map:
            continue
        ind = len(line) - len(line.lstrip())
        st = line.strip()
        if child is None:
            child = ind
        if ind < child:
            raise DependencyParseError(f"story_dependencies 第 {n} 行缩进比上面的条目浅，认不出：{st}")
        if ind == child:
            m = re.match(r"^([^\s:#]+):\s*(.*)$", st)
            if not m:
                raise DependencyParseError(f"story_dependencies 第 {n} 行认不出（应为 `<story key>: [...]`）：{st}")
            cur = m.group(1).strip("'\"")
            val = _strip_comment(m.group(2)).strip()
            out[cur] = []
            if val.startswith("[") and "]" not in val:
                flow, flow_line = val, n
            elif val:
                out[cur] = _dep_tokens(val)
            continue
        if cur is None:
            raise DependencyParseError(f"story_dependencies 第 {n} 行认不出：{st}")
        if st.startswith("- ") or st == "-":
            out[cur].extend(_dep_tokens(st[2:]))
        elif st.startswith("[") and not out[cur]:
            # `key:` with the flow list on the next line
            if "]" in _strip_comment(st):
                out[cur] = _dep_tokens(_strip_comment(st))
            else:
                flow, flow_line = _strip_comment(st), n
        else:
            raise DependencyParseError(f"story_dependencies 第 {n} 行认不出（{cur} 下面的续行）：{st}")
    if flow is not None:
        raise DependencyParseError(f"story_dependencies 第 {flow_line} 行 {cur} 的列表没有闭合（缺 `]`）")
    return out


def unfold_story_dependencies(text: str) -> tuple[str, list]:
    """Join flow lists under `story_dependencies:` that run over several lines back
    onto one line each (issue #33: BMad's retrospective sprint_status.py folds them
    at ruamel's default width of 80). Returns (new text, keys joined). Comments on
    the continuation lines are dropped; everything else is left byte for byte."""
    lines = text.splitlines(keepends=True)
    out, joined = [], []
    in_map = False
    i = 0
    while i < len(lines):
        line = lines[i]
        s = line.rstrip("\r\n")
        if s.strip() and not s[0].isspace() and not s.lstrip().startswith("#"):
            in_map = re.match(r"^story_dependencies:\s*(#.*)?$", s) is not None
            out.append(line)
            i += 1
            continue
        m = re.match(r"^(\s+)([^\s:#]+):(\s*)(\[.*)$", s) if in_map else None
        if not m or "]" in _strip_comment(m.group(4)):
            out.append(line)
            i += 1
            continue
        body = _strip_comment(m.group(4)).rstrip()
        j = i + 1
        while j < len(lines) and "]" not in body:
            nxt = lines[j].rstrip("\r\n")
            if nxt.strip() and not nxt[0].isspace():
                break
            if nxt.strip() and not nxt.lstrip().startswith("#"):
                body += " " + _strip_comment(nxt.strip()).strip()
            j += 1
        if "]" not in body:
            out.append(line)   # unclosed: leave it for the parser to report
            i += 1
            continue
        body = re.sub(r"\s*,\s*", ", ", body)
        body = re.sub(r"\[\s+", "[", body)
        body = re.sub(r"\s+\]", "]", body)
        eol = "\r\n" if line.endswith("\r\n") else "\n"
        out.append(f"{m.group(1)}{m.group(2)}: {body}{eol}")
        joined.append(m.group(2).strip("'\""))
        i = j
    return "".join(out), joined


def epic_of_key(key: str) -> str | None:
    """`3-2-digest-delivery` → `3`. None when the key has no numeric epic segment."""
    m = re.match(r"^(\d+)-", key or "")
    return m.group(1) if m else None


# Story number may carry a letter suffix (`124-4b-…`); BMad's sprint planner
# accepts `\d+[a-z]?` there.
_EPIC_STORY_RE = re.compile(r"^(\d+)-(\d+[a-z]?)(?:-|$)")


def short_id(key: str) -> str | None:
    """`3-2-digest-delivery` → `3.2` (schema v1 `Story X.Y` short form)."""
    m = _EPIC_STORY_RE.match(key or "")
    return f"{m.group(1)}.{m.group(2)}" if m else None


def _epic_story_prefix(key: str) -> str | None:
    """`124-1-测试环境基线` → `124-1`. bmad-build-auto derives its own kebab slug
    (CJK keys come out transliterated: `spec-124-1-test-env-baseline-….md`),
    so the only stable part of the spec name is the epic/story number pair —
    the same "exact equality on the first two segments" rule bmad-build uses
    for its own story-key resolution (so `1-1` never collides with `1-10`)."""
    m = _EPIC_STORY_RE.match(key or "")
    return f"{m.group(1)}-{m.group(2)}" if m else None


def is_story_spec_name(fname: str, key: str) -> bool:
    """True when `fname` is a bmad-build(-auto) spec for story `key`:
    `spec-<key>[-n].md`, or `spec-<N>-<M>.md` / `spec-<N>-<M>-<any slug>.md`."""
    if _spec_variant_re(key).match(fname):
        return True
    pre = _epic_story_prefix(key)
    if not pre or not fname.startswith(f"spec-{pre}") or not fname.endswith(".md"):
        return False
    rest = fname[len(f"spec-{pre}"):]
    return rest == ".md" or rest.startswith("-")


def _spec_variant_re(key: str) -> re.Pattern:
    # spec-<key>.md, or spec-<key>-<n>.md (build-auto suffixes -2/-3 when a
    # non-draft spec with the same slug already exists).
    return re.compile(rf"^spec-{re.escape(key)}(?:-(\d+))?\.md$")


def resolve_story_md(key: str, artifacts_dir: str) -> str | None:
    """Return the basename of the story file for `key`, or None.

    Order:
      1. exact-slug specs `spec-<key>.md` / `spec-<key>-<n>.md` — the highest
         `-n` wins (build-auto only suffixes when the earlier one is non-draft,
         so the numbered file is always the newer run);
      2. any `spec-<N>-<M>[-slug].md` (build-auto picked its own slug); when
         several exist, prefer the ones not yet `done`, then the newest mtime;
      3. legacy `<key>.md` (plugin ≤ 0.1.39 create-story layout).
    """
    d = artifacts_dir.rstrip("/") or "."
    try:
        listing = sorted(os.listdir(d))
    except OSError:
        listing = []
    rx = _spec_variant_re(key)
    exact = []
    for fname in listing:
        m = rx.match(fname)
        if m:
            exact.append((int(m.group(1) or 0), fname))
    if exact:
        return max(exact)[1]
    loose = [f for f in listing if is_story_spec_name(f, key)]
    if len(loose) == 1:
        return loose[0]
    if loose:
        def rank(fname):
            path = os.path.join(d, fname)
            active = spec_status(path) not in ("done", None)
            try:
                mtime = os.path.getmtime(path)
            except OSError:
                mtime = 0
            return (active, mtime, fname)
        return max(loose, key=rank)
    if os.path.isfile(os.path.join(d, f"{key}.md")):
        return f"{key}.md"
    return None


def story_md_path(key: str, artifacts_dir: str) -> str:
    """Repo-relative path of the story file. When nothing exists yet, returns the
    path the build pipeline will create (6.x `spec-<key>.md`; 7.x what
    `tickets.py find` answers)."""
    root = harness_bmad.root_of(artifacts_dir or ".")
    if harness_bmad.is_v7(root):
        rel = harness_bmad.record_path(root, key)
        if rel:
            return rel
    name = resolve_story_md(key, artifacts_dir) or f"spec-{key}.md"
    return f"{artifacts_dir}{name}"


def find_story_md(key: str, root, artifacts_rel: str) -> str | None:
    """Repo-relative path of the existing story file of `key` in the working tree
    `root`, or None."""
    root = Path(root)
    if harness_bmad.is_v7(root):
        rel = harness_bmad.record_path(root, key)
        return rel if rel and (root / rel).is_file() else None
    art = artifacts_rel.rstrip("/")
    name = resolve_story_md(key, str(root / art))
    return f"{art}/{name}" if name else None


def is_story_owned_artifact(fname: str, key: str) -> bool:
    """True when an implementation-artifacts basename belongs to story `key`:
    `<key>.md` / `<key>.*` (legacy + harness sidecars), `spec-<key>[-n].md`,
    or the epic context cache `epic-<N>-context.md` bmad-build compiles for
    the story's epic."""
    if fname == f"{key}.md" or fname.startswith(f"{key}."):
        return True
    if is_story_spec_name(fname, key):
        return True
    epic = epic_of_key(key)
    if epic and fname == f"epic-{epic}-context.md":
        return True
    return False


# ---------------------------------------------------------------------------
# Frontmatter
# ---------------------------------------------------------------------------

def read_frontmatter_text(path: str) -> str | None:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return _frontmatter_block(f.read())
    except OSError:
        return None


def _frontmatter_block(text: str) -> str | None:
    if not text.startswith("---"):
        return None
    lines = text.splitlines()
    if lines[0].strip() != "---":
        return None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return "\n".join(lines[1:i])
    return None


def parse_frontmatter(path: str) -> dict:
    """Parse YAML frontmatter → dict ({} when absent / unparsable)."""
    return _parse_fm(read_frontmatter_text(path))


def frontmatter_of(text: str) -> dict:
    """Same, for a file already read (a git blob)."""
    return _parse_fm(_frontmatter_block(text))


def _parse_fm(fm: str | None) -> dict:
    if fm is None:
        return {}
    if _yaml is not None:
        try:
            data = _yaml.safe_load(fm)
            return data if isinstance(data, dict) else {}
        except Exception:
            pass  # fall through to the mini parser — better partial than nothing
    try:
        return _mini_yaml(fm)
    except Exception:
        return {}


def _strip_comment(v: str) -> str:
    # Drop ` # comment` outside quotes (good enough for frontmatter scalars).
    if v[:1] in ("'", '"'):
        q = v[0]
        end = v.find(q, 1)
        if end != -1:
            return v[: end + 1]
        return v
    m = re.search(r"\s+#", v)
    return v[: m.start()] if m else v


def _scalar(v: str):
    v = _strip_comment(v.strip()).strip()
    if v[:1] in ("'", '"') and v[-1:] == v[:1] and len(v) >= 2:
        return v[1:-1]
    low = v.lower()
    if low in ("true", "yes"):
        return True
    if low in ("false", "no"):
        return False
    if low in ("null", "~", ""):
        return None
    if v == "[]":
        return []
    if v == "{}":
        return {}
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    return v


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _block_scalar(lines, start, parent_indent, style):
    """Collect a `>-` / `|-` / `>` / `|` block scalar body."""
    body = []
    i = start
    while i < len(lines):
        ln = lines[i]
        if ln.strip() and _indent(ln) <= parent_indent:
            break
        body.append(ln)
        i += 1
    nonblank = [b for b in body if b.strip()]
    base = min((_indent(b) for b in nonblank), default=0)
    stripped = [b[base:] if b.strip() else "" for b in body]
    while stripped and not stripped[-1]:
        stripped.pop()
    if style.startswith(">"):
        text = " ".join(s for s in stripped if s)
    else:
        text = "\n".join(stripped)
    return text, i


def _parse_map(lines, start, indent):
    """Parse `key: value` lines at exactly `indent` columns."""
    out = {}
    i = start
    while i < len(lines):
        ln = lines[i]
        if not ln.strip() or ln.lstrip().startswith("#"):
            i += 1
            continue
        ind = _indent(ln)
        if ind < indent:
            break
        if ind > indent:
            i += 1
            continue
        m = re.match(r"^\s*([A-Za-z_][\w-]*):(?:\s+(.*))?$", ln)
        if not m:
            break
        k, v = m.group(1), (m.group(2) or "")
        v_clean = _strip_comment(v).strip()
        if v_clean in (">-", "|-", ">", "|", ">+", "|+"):
            text, i = _block_scalar(lines, i + 1, ind, v_clean)
            out[k] = text
            continue
        if v_clean == "":
            # nested list or map
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines) and lines[j].lstrip().startswith("- ") and _indent(lines[j]) >= ind:
                out[k], i = _parse_list(lines, j, _indent(lines[j]))
                continue
            if j < len(lines) and _indent(lines[j]) > ind:
                out[k], i = _parse_map(lines, j, _indent(lines[j]))
                continue
            out[k] = None
            i += 1
            continue
        out[k] = _scalar(v_clean)
        i += 1
    return out, i


def _parse_list(lines, start, indent):
    items = []
    i = start
    while i < len(lines):
        ln = lines[i]
        if not ln.strip():
            i += 1
            continue
        if _indent(ln) != indent or not ln.lstrip().startswith("- "):
            break
        rest = ln.lstrip()[2:]
        item_indent = indent + 2
        if re.match(r"^[A-Za-z_][\w-]*:(\s|$)", rest):
            # map item: re-feed the first key at item_indent
            synthetic = " " * item_indent + rest
            sub_lines = [synthetic]
            j = i + 1
            while j < len(lines):
                nxt = lines[j]
                if nxt.strip() and _indent(nxt) <= indent:
                    break
                sub_lines.append(nxt)
                j += 1
            m, _ = _parse_map(sub_lines, 0, item_indent)
            items.append(m)
            i = j
        else:
            items.append(_scalar(rest))
            i += 1
    return items, i


def _mini_yaml(text: str) -> dict:
    out, _ = _parse_map(text.splitlines(), 0, 0)
    return out


def spec_status(path: str) -> str | None:
    """Frontmatter `status` of a build spec (lowercased), or None."""
    v = parse_frontmatter(path).get("status")
    return str(v).strip().lower() if v is not None else None


def section_text(path: str, title: str) -> str | None:
    """Body of the first `## <title>` H2 section (case-insensitive substring
    match), up to the next H2. None when the section is absent."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return None
    out = None
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            if out is not None:
                break
            if title.lower() in m.group(1).lower():
                out = []
            continue
        if out is not None:
            out.append(line)
    return None if out is None else "\n".join(out)


def section_any_level(path: str, title: str) -> tuple[int, str] | None:
    """First `#…# <title>` heading at ANY level (case-insensitive substring match):
    (level, body up to the next heading of the same or a higher level). For
    sections a sub-agent sometimes writes at the wrong level — bmad-build-auto's
    `## Auto Run Result` turning up as `### Auto Run Result` (issue #17) is a
    formatting slip, not a missing result. Fenced code blocks are skipped."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return None
    level, out, fence = None, [], False
    for line in text.splitlines():
        if re.match(r"^\s*(```|~~~)", line):
            fence = not fence
        m = None if fence else re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if m:
            n = len(m.group(1))
            if level is not None:
                if n <= level:
                    break
            elif title.lower() in m.group(2).lower():
                level = n
                continue
        if level is not None:
            out.append(line)
    return None if level is None else (level, "\n".join(out))


# --- `### Codex Review Handling (Stage 3)` rows (pipeline.md §1 B2.3) -------
#
# One row per codex finding: `- [F-1 high] <短描述> — fixed: 改了 <files>`. The
# rows are the resume progress of the fix round and the B2.3 acceptance count
# (rows = findings). A fix agent that wrote `- **F-1 high** ... \`fixed\`` or a
# table instead was counted as 0 rows and the main agent had to rewrite them by
# hand (issue #19). The strict pattern stays what it was; anything else in the
# section that names an F-number at the start of a list item, table row or
# heading is reported as malformed so harness-commit.py 4 can stop on it.

_HANDLING_STRICT_RE = re.compile(r"^\s*-\s*\[F-(\d+)\b")
_HANDLING_LEAD_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)]|\||#{1,6})\s*(?:\*\*|__|`|\[)*\s*\[?F-(\d+)\b")
_HANDLING_NONE_RE = re.compile(r"^\s*-\s*\[none\]")


def codex_handling_rows(path: str) -> dict:
    """{"ids": sorted F-numbers on well-formed rows, "rows": well-formed row count,
    "malformed": [(line_no, text)], "none": has a `- [none]` row,
    "section": the section exists}. Fenced code blocks are skipped."""
    out = {"ids": [], "rows": 0, "malformed": [], "none": False, "section": False}
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return out
    in_sec, fence, ids, loose = False, False, set(), []
    for no, line in enumerate(lines, 1):
        if re.match(r"^\s*(```|~~~)", line):
            fence = not fence
            continue
        if fence:
            continue
        m = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if m and "codex review handling" in m.group(2).lower():
            in_sec = True
            out["section"] = True
            continue
        if m and in_sec and not re.search(r"\bF-\d+\b", m.group(2)):
            in_sec = False
            continue
        if not in_sec:
            continue
        if _HANDLING_NONE_RE.match(line):
            out["none"] = True
            continue
        sm = _HANDLING_STRICT_RE.match(line)
        if sm:
            out["rows"] += 1
            ids.add(int(sm.group(1)))
            continue
        lm = _HANDLING_LEAD_RE.match(line)
        if lm and not re.match(r"^\s*\|\s*:?-{3,}", line):
            loose.append((no, line.strip(), int(lm.group(1))))
    out["ids"] = sorted(ids)
    out["malformed"] = [(no, text) for no, text, n in loose if n not in ids]
    return out


# --- 待用户确认 items in a spec (issue #24) -----------------------------------
#
# A lane worker that settles a trade-off itself (answer-policy) and lists it in
# the spec "for the user to confirm" never stopped, so nothing sent it to the
# decision inbox. bmad-build-auto-suffix.md §9 fixes the section name
# (`### 待用户确认`) and the row format
# (`- [C-1] <问题> — 采用：<做法> — 备选：<读法 B> / <读法 C>（理由：…）`, 备选 optional,
# issue #27);
# older specs used free-form headings («残余风险和待用户确认的事», «新增的待用户确认
# 项»), which are picked up too: any heading or bold-only line that says 待用户确认
# / 待你确认 / 待确认 / needs user confirmation. Clarifications blocks (answers
# already in the inbox, their titles say 待确认 too) are skipped.

_CONFIRM_TITLE_RE = re.compile(r"待用户确认|待你确认|待确认|需要用户确认|needs? (?:user )?confirmation|pending confirmation", re.I)
_CONFIRM_ITEM_RE = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+(.*)$")
_CONFIRM_ID_RE = re.compile(r"^\[(C-\d+)\]\s*")
_CONFIRM_MERGE_RE = re.compile(r"(?:并入|同|合并到|merged[_ ]into:?)\s*(C-\d+|D\d+)", re.I)
_CONFIRM_SPLIT_RE = re.compile(r"\s*(?:—|--|-)?\s*采用[:：]\s*")
# 备选 runs up to the 理由 parens (or a trailing 并入 note, or the end of the row)
_CONFIRM_ALT_RE = re.compile(
    r"\s*[；;，,]?\s*(?:—|--)?\s*(?:备选(?:方案|读法)?|候选(?:方案|读法)?|其他读法|没选的读法)[:：]\s*"
    r"(.+?)(?=\s*[（(]\s*(?:理由[:：]|(?:并入|同|合并到)\s*(?:C-\d+|D\d+)\s*[)）])|\s*$)")
_CONFIRM_ALT_SPLIT_RE = re.compile(r"\s+/\s+|\s*[／｜|]\s*")
_CONFIRM_TAIL_MERGE_RE = re.compile(r"\s*[（(]\s*(?:并入|同|合并到)\s*(?:C-\d+|D\d+)\s*[)）]\s*$")


def spec_confirm_items(path: str) -> list[dict]:
    """Items listed for the user to confirm, in spec order:
    [{"ref": "C-3" | None, "text": full item text, "question": str, "chosen": str,
      "options": [alternatives not chosen], "why": str,
      "merged_into": "C-1" | "D3" | None, "section": heading text}]."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    items, fence, sec, sec_level, base_indent, cur = [], False, None, 0, None, None

    def flush():
        nonlocal cur
        if cur is not None:
            items.append(cur)
        cur = None

    for line in lines:
        if re.match(r"^\s*(```|~~~)", line):
            fence = not fence
            continue
        if fence:
            continue
        h = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        bold = re.match(r"^\s*(?:\*\*|__)(.+?)(?:\*\*|__)\s*[:：]?\s*$", line)
        title = h.group(2) if h else (bold.group(1) if bold else None)
        if title is not None:
            level = len(h.group(1)) if h else 7
            if sec is not None and (bold or level <= sec_level or _CONFIRM_TITLE_RE.search(title)):
                flush()
                sec = None
            if sec is None and _CONFIRM_TITLE_RE.search(title) and "clarification" not in title.lower():
                sec, sec_level, base_indent = title.strip(), level, None
            continue
        if sec is None:
            continue
        if re.match(r"^\s*</?intent-contract>", line):
            flush()
            sec = None
            continue
        m = _CONFIRM_ITEM_RE.match(line)
        if m and (base_indent is None or len(m.group(1)) <= base_indent):
            flush()
            base_indent = len(m.group(1)) if base_indent is None else base_indent
            cur = {"text": m.group(2).strip(), "section": sec}
            continue
        if cur is not None and line.strip() and (line.startswith((" ", "\t")) or m):
            cur["text"] += " " + line.strip()
            continue
        if cur is not None and not line.strip():
            continue
        if line.strip():
            # prose after the list ends the section
            flush()
            sec = None
    flush()
    for it in items:
        t = it["text"]
        mid = _CONFIRM_ID_RE.match(t)
        it["ref"] = mid.group(1) if mid else None
        body = t[mid.end():] if mid else t
        mm = _CONFIRM_MERGE_RE.search(body)
        it["merged_into"] = mm.group(1) if mm else None
        it["options"] = []
        parts = _CONFIRM_SPLIT_RE.split(body, maxsplit=1)
        if len(parts) == 2 and parts[0].strip() and parts[1].strip():
            q, rest = parts[0].strip(), parts[1].strip()
            rest = _CONFIRM_TAIL_MERGE_RE.sub("", rest)
            alt = _CONFIRM_ALT_RE.search(rest)
            if alt:
                it["options"] = [o.strip() for o in _CONFIRM_ALT_SPLIT_RE.split(alt.group(1).strip()) if o.strip()]
                rest = (rest[:alt.start()] + rest[alt.end():]).strip()
            w = re.search(r"[（(]\s*理由[:：]\s*(.+)[)）]\s*$", rest)
            it["question"], it["chosen"], it["why"] = q, (rest[:w.start()].strip() if w else rest), (w.group(1).strip() if w else "")
        else:
            it["question"], it["chosen"], it["why"] = body.strip(), "", ""
    return items


def latest_review_pass(path: str) -> str | None:
    """Last `### ... Review pass` entry inside `## Review Triage Log`."""
    body = section_text(path, "Review Triage Log")
    if body is None:
        return None
    entries = re.split(r"(?m)^###\s+", body)
    entries = [e for e in entries if e.strip()]
    return entries[-1] if entries else None


def codex_layer_skipped(path: str) -> bool:
    """True when the latest review pass logged the codex cross-model layer as
    skipped (the project-side layer convention writes
    `- codex-cross-model: SKIPPED — <reason>`)."""
    entry = latest_review_pass(path)
    if not entry:
        return False
    for line in entry.splitlines():
        # Canonical: `codex-cross-model: SKIPPED — …` (also `：` and `**SKIPPED**`).
        if re.search(r"codex-cross-model\s*[:：]\s*\**\s*SKIPPED", line):
            return True
        # Free-form variants seen in real logs (`codex-cross-model 层 SKIPPED`,
        # `…层未运行（SKIPPED…`), but not negations (`…无 SKIPPED`, `no SKIPPED`).
        m = re.search(r"codex-cross-model(.{0,16}?)SKIPPED", line)
        if m and not re.search(r"无|没有|\bno\b|\bnot\b|未\s*skip", m.group(1), re.IGNORECASE):
            return True
    return False


def build_auto_result_files(artifacts_dir: str) -> list[str]:
    """`bmad-build-auto-result-*.md` files — what build-auto writes when it
    HALTs before a spec path is known (dirty tree, branch mismatch, unclear
    intent, missing continuity decision, uv failure…). 7.x writes them into the
    initiative's folder or the output folder, not into artifacts_dir."""
    root = harness_bmad.root_of(artifacts_dir or ".")
    if harness_bmad.is_v7(root):
        found = {p.resolve().relative_to(root.resolve()).as_posix()
                 for d7 in harness_bmad.output_dirs(root) for p in d7.glob("bmad-build-auto-result-*.md")}
        return sorted(found)
    d = artifacts_dir.rstrip("/") or "."
    try:
        return sorted(f"{artifacts_dir}{f}" for f in os.listdir(d)
                      if f.startswith("bmad-build-auto-result-") and f.endswith(".md"))
    except OSError:
        return []


# ---------------------------------------------------------------------------
# BMad customization probes
# ---------------------------------------------------------------------------

def _custom_build_auto(repo_root) -> list:
    """[(file, raw text, parsed table or None)] of `_bmad/custom/bmad-build-auto[.user].toml`."""
    out = []
    for name in ("bmad-build-auto.toml", "bmad-build-auto.user.toml"):
        p = Path(repo_root) / "_bmad" / "custom" / name
        if not p.is_file():
            continue
        raw = p.read_text(encoding="utf-8", errors="replace")
        data = None
        if _tomllib is not None:
            try:
                data = _tomllib.loads(raw)
            except Exception:
                data = None
        out.append((p, raw, data))
    return out


def build_auto_codex_layer_ids(repo_root: str | Path) -> list[str]:
    """Review-layer ids mentioning codex in `_bmad/custom/bmad-build-auto[.user].toml`.

    Non-empty means codex already runs INSIDE bmad-build-auto's review step,
    so the harness must not run its own external codex stage on top (that
    would bill codex twice per story).

    6.x mounts it in `review_layers`. 7.x has two sets and runs only one; the harness
    always asks for `thorough` (pipeline.md §0.7), so only `thorough_lenses` counts: a
    codex lens in `quick_lenses` never runs and B2 still has to."""
    table = "thorough_lenses" if harness_bmad.is_v7(repo_root) else "review_layers"
    ids: list[str] = []
    for _p, raw, data in _custom_build_auto(repo_root):
        if data is not None:
            for layer in (data.get("workflow") or {}).get(table) or []:
                if not isinstance(layer, dict):
                    continue
                lid = str(layer.get("id", ""))
                instr = str(layer.get("instruction", ""))
                if "codex" in lid.lower() and instr.strip():
                    ids.append(lid)
            continue
        cur = None      # no tomllib: which [[table]] each `id =` line belongs to
        for ln in raw.splitlines():
            m = re.match(r"^\s*\[\[?\s*([\w.\-]+)\s*\]\]?", ln)
            if m:
                cur = m.group(1)
            m = re.match(r'^\s*id\s*=\s*"([^"]*codex[^"]*)"', ln, re.IGNORECASE)
            if m and (table == "review_layers" or cur == f"workflow.{table}"):
                ids.append(m.group(1))
    return ids


def stale_build_auto_keys(repo_root: str | Path) -> list[str]:
    """7.x: `<file>: <key>` for every `[workflow]` key a custom file sets and the skill
    does not declare. render_skill.py halts on those, so B1 would not start. The usual
    one is `review_layers`, now `quick_lenses` / `thorough_lenses`."""
    if not harness_bmad.is_v7(repo_root):
        return []
    root = Path(repo_root)
    declared = None
    f = root / ".claude" / "skills" / "bmad-build-auto" / "customize.toml"
    if _tomllib is not None and f.is_file():
        try:
            declared = set((_tomllib.loads(f.read_text(encoding="utf-8")).get("workflow") or {}))
        except Exception:
            declared = None
    out = []
    for p, raw, data in _custom_build_auto(root):
        if data is not None:
            keys = set(data.get("workflow") or {})
        else:
            keys = {"review_layers"} if re.search(r"(?m)^\s*\[\[workflow\.review_layers\]\]", raw) else set()
        bad = keys - declared if declared is not None else keys & {"review_layers"}
        out += [f"{p.relative_to(root).as_posix()}: {k}" for k in sorted(bad)]
    return out


# ---------------------------------------------------------------------------
# deferred ledger bridge: spec frontmatter `deferred:` → deferred-work.md FU
# ---------------------------------------------------------------------------
#
# bmad-build-auto never writes deferred-work.md — its step-04 records every
# `defer` triage entry in the spec frontmatter `deferred:` list
# ({summary, evidence, location?, severity?}). Left there, those items are
# invisible to the harness ledger tooling (grep_pending_deferred_for_story.sh
# C11 injection, grep_deferred_buckets.sh, lint). build-sync imports them as
# schema v1 FU bullets. Ids are positional (`FU-<X.Y>.B<n>`, n = 1-based index
# in the append-only list), so re-running is idempotent and a later follow-up
# pass that appends more items only imports the new tail.
#
# Issue #28: the B2.3 codex fix agent may already have filed the same problem
# as a codex FU before build-sync runs. It declares that with a fixed marker in
# the FU body (normally in 关联): `covers: frontmatter deferred #3` (several
# numbers allowed: `#3 #4`, `#3, #4`). The covered item is still imported under
# its positional id — so ids stay gap-free and the id-based idempotency check is
# unchanged — but as `[status:superseded]`, pointing at the covering FU.

def _one_line(text, limit):
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    return t if len(t) <= limit else t[: limit - 1].rstrip() + "…"


_FU_HEAD_RE = re.compile(r"^- \*\*(FU-[^*\s]+)\*\*")
_COVERS_RE = re.compile(r"covers:\s*frontmatter\s+deferred\s+((?:#\d+(?:\s*[,，、/]\s*|\s+)?)+)", re.I)


def deferred_covers(key: str, ledger_text: str) -> dict[int, str]:
    """Map frontmatter `deferred:` position (1-based) → id of the FU in the
    ledger that declares `covers: frontmatter deferred #<n>` for this story.

    Only bullets whose source tag is `[source:<stage>-of-<short id>]` for this
    story count, and build-sync's own `build-auto-of-` imports never do. The
    first declaring bullet wins."""
    sid = short_id(key) or key
    src_re = re.compile(r"`\[source:([A-Za-z0-9_-]+)-of-" + re.escape(sid) + r"\]`")
    covers: dict[int, str] = {}
    cur_id, cur_lines = None, []

    def flush():
        if not cur_id:
            return
        m = src_re.search(cur_lines[0])
        if not m or m.group(1) == "build-auto":
            return
        for cm in _COVERS_RE.finditer("\n".join(cur_lines)):
            for n in re.findall(r"#(\d+)", cm.group(1)):
                covers.setdefault(int(n), cur_id)

    for line in ledger_text.splitlines():
        m = _FU_HEAD_RE.match(line)
        if m:
            flush()
            cur_id, cur_lines = m.group(1), [line]
        elif cur_id and (not line.strip() or line[:1] in (" ", "\t")):
            cur_lines.append(line)
        else:
            flush()
            cur_id, cur_lines = None, []
    flush()
    return covers


# Issue #49: two parallel lanes each deferred the same work to the other. A story an
# item is handed to is read from `location` when it starts with one, and from any
# field when a hand-off word stands right before it ("归 Story 17.5", "deferred to
# Story 17.5"); a plain mention ("Story 17.2 已经引入") is not a hand-off.
_LOC_STORY_RE = re.compile(r"^\s*[`'\"(（]*(?:(?:Story|故事)\s*)?(\d+)[.-](\d+[a-z]?)(?=$|[\s,，、;；)）(`'\"]|-\D)", re.I)
_LOC_STORY_WORD_RE = re.compile(r"(?:Story|故事)\s*(\d+)[.-](\d+[a-z]?)", re.I)
_HANDOFF_RE = re.compile(
    r"(?:归|交给|交由|交|留给|留到|转给|转到|推给|推到|属于|放到|deferred\s+to|left\s+(?:to|for)|belongs\s+to|"
    r"owned\s+by|handled\s+(?:by|in)|moved\s+to|goes\s+to)\s*[`'\"「]?\s*(?:(?:Story|故事)\s*)?(\d+)[.-](\d+[a-z]?)(?!\d|\.\d)", re.I)


def deferred_handoffs(item, own: str = "") -> list[str]:
    """Short ids (`17.5`) of the stories this `deferred:` item is handed to."""
    if not isinstance(item, dict):
        item = {"summary": item}
    out = []
    loc = str(item.get("location") or "")
    # `src/foo.rs:17-5` never starts with a story; `Story 17.5（…）` does
    if re.match(r"^\s*[`'\"(（]*(?:Story|故事)\s*\d", loc, re.I):
        out += [f"{a}.{b}" for a, b in _LOC_STORY_WORD_RE.findall(loc)]
    else:
        m = _LOC_STORY_RE.match(loc)
        if m and re.match(r"^\s*[`'\"(（]*\d+-\d+[a-z]?-", loc):   # a full story key
            out.append(f"{m.group(1)}.{m.group(2)}")
    for f in ("location", "summary", "evidence"):
        out += [f"{a}.{b}" for a, b in _HANDOFF_RE.findall(str(item.get(f) or ""))]
    seen = []
    for s in out:
        if s != own and s not in seen:
            seen.append(s)
    return seen


def sprint_story_statuses(text: str) -> dict[str, tuple[str, str]]:
    """sprint-status.yaml text → {short id: (story key, status)}; single-line and
    block entries of development_status."""
    out, cur, in_dev = {}, None, False
    for line in text.splitlines():
        if line and not line[0].isspace():
            in_dev, cur = line.startswith("development_status:"), None
            continue
        if not in_dev:
            continue
        m = re.match(r"^\s+['\"]?((\d+)-(\d+[a-z]?)-[^\s:'\"]+)['\"]?:\s*['\"]?([A-Za-z][\w-]*)?", line)
        if m:
            cur = (f"{m.group(2)}.{m.group(3)}", m.group(1))
            if m.group(4):
                out[cur[0]] = (cur[1], m.group(4))
                cur = None
            continue
        m = re.match(r"^\s+status:\s*['\"]?([A-Za-z][\w-]*)", line)
        if m and cur:
            out[cur[0]] = (cur[1], m.group(1))
            cur = None
        elif re.match(r"^\s+['\"]?epic-", line):
            cur = None
    return out


# Issue #58: an item the codex fix round or the follow-up review already closed. The
# spec says so on the item itself: `resolved_by: codex F-1` (plus `status: partial`
# when only part of it is done), or `covered_by: FU-11.3.A2` when another FU carries it.
_FU_ID_RE = re.compile(r"\bFU-[A-Za-z0-9][A-Za-z0-9._-]*")
_DEFERRED_REF_RE = re.compile(r"deferred[`'\":：\s]*(?:的\s*)?(?:第\s*(\d+)\s*[条项]|#\s*(\d+))", re.I)


def _deferred_state(item: dict) -> tuple[str, str]:
    """(status, by) an item declares for itself: resolved / partial / superseded / ''."""
    st = str(item.get("status") or "").strip().lower()
    cov = _FU_ID_RE.search(str(item.get("covered_by") or ""))
    if cov:
        return "superseded", cov.group(0).rstrip(".")
    by = _one_line(item.get("resolved_by"), 80)
    if st == "partial":
        return "partial", by
    if by or st == "resolved":
        return "resolved", by
    return "", ""


def deferred_items(key: str, spec_path: str) -> list[dict]:
    items = parse_frontmatter(spec_path).get("deferred") or []
    if not isinstance(items, list):
        return []
    return [i if isinstance(i, dict) else {"summary": i} for i in items]


def deferred_closed_elsewhere(key: str, spec_path: str) -> dict[int, str]:
    """Positions (1-based) of items the spec's later records mention without the item
    itself saying so: {n: where}. Only a hint for a person, never applied."""
    items = deferred_items(key, spec_path)
    out: dict[int, str] = {}
    for title in ("Codex Review Handling", "Review Triage Log", "Auto Run Result"):
        sec = section_any_level(spec_path, title)
        for line in (sec[1].splitlines() if sec else []):
            for a, b in _DEFERRED_REF_RE.findall(line):
                n = int(a or b)
                if 1 <= n <= len(items) and not _deferred_state(items[n - 1])[0]:
                    out.setdefault(n, title)
    for n, it in enumerate(items, 1):
        text = " ".join(str(it.get(f) or "") for f in ("summary", "evidence", "location"))
        if not _deferred_state(it)[0] and re.search(r"不要(?:再)?新(?:建|立)\s*FU", text):
            out.setdefault(n, "这一条自己写着不要新建 FU")
    return out


def build_deferred_fu_entries(key: str, spec_path: str, covers: dict[int, str] | None = None,
                              today: str | None = None,
                              statuses: dict[str, tuple[str, str]] | None = None) -> list[tuple[str, str]]:
    """Return [(fu_id, markdown_bullet)] for every spec `deferred:` item.

    `covers` (from deferred_covers) turns the matching positions into
    `[status:superseded]` bullets that reference the covering FU. An item that
    declares its own state (issue #58) is imported with it. `statuses` (from
    sprint_story_statuses) turns an open item handed to a story that is already
    closed into `needs-review` (issue #49)."""
    return [(d["id"], d["md"]) for d in _deferred_entries(key, spec_path, covers, today, statuses)]


def _deferred_entries(key, spec_path, covers=None, today=None, statuses=None) -> list[dict]:
    covers = covers or {}
    items = parse_frontmatter(spec_path).get("deferred") or []
    if not isinstance(items, list):
        return []
    sid = short_id(key) or key
    epic = epic_of_key(key)
    target = f"Epic {epic}" if epic else "N/A"
    spec_name = os.path.basename(spec_path)
    out = []
    for n, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            item = {"summary": item}
        summary = _one_line(item.get("summary"), 120) or "(no summary)"
        # `evidence` explains why the finding is real, not what to do — it has
        # no schema v1 field of its own (修复方向 means "fix direction"), so it
        # stays in the spec and the bullet points there via 关联.
        refs = [spec_name]
        if item.get("location"):
            refs.append(_one_line(item.get("location"), 80))
        if item.get("severity"):
            refs.append("severity:" + _one_line(item.get("severity"), 30).replace(" ", ""))
        fu_id = f"FU-{sid}.B{n}"
        by = covers.get(n)
        own_status, own_by = _deferred_state(item)
        dead = []
        if by:
            status, why = "superseded", f"{by} 声明 `covers: frontmatter deferred #{n}`，同一问题以那条为准"
        elif own_status == "superseded":
            by, status = own_by, "superseded"
            why = f"spec 这一条写着 `covered_by: {own_by}`，同一问题以那条为准"
        elif own_status:
            status = own_status
            why = f"spec 这一条写着已由 {own_by or '本 story 后面的阶段'} {'处理了一部分' if own_status == 'partial' else '处理'}"
        else:
            dead = [(s, *statuses[s]) for s in deferred_handoffs(item, sid)
                    if statuses and s in statuses and statuses[s][1] in TERMINAL_STORY_STATUSES]
            status, why = "pending", ""
            if dead:
                status = "needs-review"
                why = (f"交给的 Story {'、'.join(d[0] for d in dead)} 在导入时已经 "
                       f"{'、'.join(sorted({d[2] for d in dead}))}，可能两边都没做，要确认由谁处理")
        if by:
            refs.insert(0, by)
        lines = [f"- **{fu_id}** `[status:{status}]` `[bucket:other]` `[target:{target}]` `[source:build-auto-of-{sid}]` — {summary}"]
        lines.append(f"  - **关联**：{' / '.join(refs)}")
        if why:
            lines.append("  - **历史**：")
            lines.append(f"    - {today or '????-??-??'} `pending → {status}` by build-sync — {why}")
        out.append({"id": fu_id, "n": n, "status": status, "by": by, "md": "\n".join(lines),
                    "closed_targets": dead, "summary": summary})
    return out


def import_spec_deferred(key: str, spec_path: str, deferred_work_path: str, today: str,
                         dry_run: bool = False) -> list[str]:
    """Append not-yet-imported spec deferred items to deferred-work.md.

    Returns the FU ids appended (empty when nothing new). Never rewrites
    existing content. Raises RuntimeError when the ledger file is missing
    (the harness-owned ledger is created by /super-harness:init)."""
    return [fid for fid, _st, _by in import_spec_deferred_detail(
        key, spec_path, deferred_work_path, today, dry_run=dry_run)]


def import_spec_deferred_detail(key: str, spec_path: str, deferred_work_path: str, today: str,
                                dry_run: bool = False, statuses: dict[str, tuple[str, str]] | None = None,
                                notes: list[str] | None = None) -> list[tuple[str, str, str | None]]:
    """Same as import_spec_deferred, returning [(fu_id, status, covered_by)]
    where status is `pending`, `superseded` (issue #28), `resolved` / `partial`
    (issue #58) or `needs-review` (issue #49). Lines for a person to look at are
    appended to `notes`."""
    if not build_deferred_fu_entries(key, spec_path):
        return []
    if not os.path.isfile(deferred_work_path):
        raise RuntimeError(f"deferred ledger not found: {deferred_work_path} (run /super-harness:init)")
    with open(deferred_work_path, "r", encoding="utf-8") as f:
        ledger = f.read()
    covers = deferred_covers(key, ledger)
    entries = _deferred_entries(key, spec_path, covers, today, statuses)
    fresh = [d for d in entries if f"**{d['id']}**" not in ledger]
    new = [(d["id"], d["md"]) for d in fresh]
    if not new:
        return []
    if notes is not None:
        for d in fresh:
            for s, k, st in d["closed_targets"]:
                notes.append(f"DEFERRED_TO_CLOSED_STORY={d['id']} → {k}（{st}）：{d['summary']}")
        hints = deferred_closed_elsewhere(key, spec_path)
        for d in fresh:
            if d["status"] in ("pending", "needs-review") and d["n"] in hints:
                notes.append(f"DEFERRED_MAYBE_CLOSED={d['id']}（frontmatter deferred #{d['n']}，出处：{hints[d['n']]}）："
                             f"{d['summary']}")
    block = [f"## Deferred from: build-auto of {key} ({today})", ""]
    for _fid, md in new:
        block.append(md)
        block.append("")
    sep = "" if ledger.endswith("\n\n") else ("\n" if ledger.endswith("\n") else "\n\n")
    addition = sep + "---\n\n" + "\n".join(block)
    if not dry_run:
        # 0.3.1：temp 文件 + os.replace 整体替换，中途被杀不会留下半截追加。
        # 原有内容按字节原样拷贝（与之前的 append 语义一致，不动 CRLF 等）。
        import tempfile
        target = os.path.realpath(deferred_work_path)  # 软链接时替换其指向的文件
        with open(target, "rb") as f:
            raw = f.read()
        fd, tmp = tempfile.mkstemp(prefix=".deferred-work.", suffix=".tmp",
                                   dir=os.path.dirname(target))
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(raw + addition.encode("utf-8"))
            os.chmod(tmp, os.stat(target).st_mode & 0o7777)
            os.replace(tmp, target)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    return [(d["id"], d["status"], d["by"]) for d in fresh]


# ---------------------------------------------------------------------------
# spec task checkboxes (issue #63) and the latest retro document (issue #50)
# ---------------------------------------------------------------------------

def unchecked_tasks(path: str) -> tuple[int, int]:
    """(unchecked, total) checkboxes in the spec's `## Tasks…` section."""
    sec = section_text(path, "Tasks")
    fence, open_n, total = False, 0, 0
    for line in (sec or "").splitlines():
        if re.match(r"^\s*(```|~~~)", line):
            fence = not fence
            continue
        m = None if fence else re.match(r"^\s*[-*+]\s+\[([ xX])\]", line)
        if m:
            total += 1
            open_n += m.group(1) == " "
    return open_n, total


def latest_retro_md(epic, artifacts_dir: str) -> tuple[str | None, list[str]]:
    """(newest epic-<N>-retro-*.md, the other documents of the same day).

    The date in the file name decides. A retro run again on the same day gets a
    suffix (`…-2026-11-27-recheck.md`), and `-` sorts before `.`, so the name alone
    picked the older one. Within one day the document committed last is the newest;
    one not committed yet is newer than any committed one."""
    import subprocess
    root = harness_bmad.root_of(artifacts_dir or ".")
    if harness_bmad.is_v7(root):
        # one document per epic, in the epic's own folder
        rel = harness_bmad.retro_path(root, epic)
        return (rel, []) if rel and (root / rel).is_file() else (None, [])
    d = Path(artifacts_dir or ".")
    rows = []
    for p in d.glob(f"epic-{epic}-retro-*.md"):
        m = re.search(r"-retro-(\d{4}-\d\d-\d\d)(.*)\.md$", p.name)
        rows.append((m.group(1) if m else "", m.group(2) if m else p.name, p))
    if not rows:
        return None, []
    day = max(r[0] for r in rows)
    same = [r for r in rows if r[0] == day]
    if len(same) == 1:
        return str(same[0][2]), []

    def order(r):
        try:
            g = subprocess.run(["git", "log", "--diff-filter=A", "--format=%ct", "--", r[2].name], cwd=str(d),
                               capture_output=True, text=True)
            times = [int(x) for x in g.stdout.split()] if g.returncode == 0 else []
        except (OSError, ValueError):
            times = []
        if times:
            return (0, min(times), r[1])
        return (1, r[2].stat().st_mtime, r[1])

    same.sort(key=order)
    return str(same[-1][2]), [str(r[2]) for r in same[:-1]]


# ---------------------------------------------------------------------------
# retro_action_items shape migration (v0.2.0)
# ---------------------------------------------------------------------------
#
# ≤ 0.1.39 wrote items as a scalar with over-indented children:
#
#     retro_action_items:
#       epic-9-retro:
#         I1: pending      # title
#           category: dev          ← not valid YAML once a child exists
#
# Harness's own awk/regex readers tolerated it, but BMad 6.12's native
# scripts (bmad-retrospective sprint_status.py, bmad-sprint-planning
# sprint_plan.py) load the whole sprint-status.yaml with a real YAML parser
# and fail on it. The valid nested form keeps every child where it was and
# moves the status into its own key:
#
#         I1:
#           status: pending      # title
#           category: dev
#
# Readers accept both forms; writers emit only the nested one.

_RAI_EPIC_BLOCK_RE = re.compile(r"^(\s+)[a-z0-9-]+-retro:\s*(#.*)?$")
_RAI_SCALAR_ITEM_RE = re.compile(r"^(\s+)([A-Z][A-Za-z0-9-]*):[ \t]+(['\"]?[A-Za-z-]+['\"]?)([ \t]*#.*)?$")


def migrate_retro_items_text(text: str) -> tuple[str, int]:
    """Rewrite scalar-form retro items to nested mappings. Returns
    (new_text, converted_count); text is returned unchanged when count is 0."""
    lines = text.splitlines(keepends=True)
    out = []
    in_rai = False
    epic_indent = None
    converted = 0
    for line in lines:
        body = line.rstrip("\r\n")
        eol = line[len(body):]
        if not in_rai:
            out.append(line)
            if body == "retro_action_items:" or body.startswith("retro_action_items: ") \
                    or body.startswith("retro_action_items:#"):
                in_rai = True
            continue
        if body and not body[0].isspace() and not body.lstrip().startswith("#"):
            in_rai = False
            epic_indent = None
            out.append(line)
            continue
        m = _RAI_EPIC_BLOCK_RE.match(body)
        if m:
            epic_indent = len(m.group(1))
            out.append(line)
            continue
        m = _RAI_SCALAR_ITEM_RE.match(body)
        if m and epic_indent is not None and len(m.group(1)) > epic_indent:
            ind, code, status, comment = m.group(1), m.group(2), m.group(3), m.group(4) or ""
            nl = eol or "\n"
            out.append(f"{ind}{code}:{nl}")
            out.append(f"{ind}  status: {status}{comment}{eol}")
            converted += 1
            continue
        out.append(line)
    return ("".join(out), converted) if converted else (text, 0)
