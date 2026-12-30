"""harness_bmad — the one place that knows BMad 6.x from 7.x (issue #64).

BMad 7 replaced sprint-status.yaml with a ticket tree, renamed the build record and
its finished status, and moved the retrospective. The rest of the harness keeps
working on what it had before: story keys `<N>-<M>-<slug>`, a sprint-status text, a
story file path. On a 7.x project this module produces those from
`_bmad/method/scripts/tickets.py`; on 6.x every function falls through to the old
files, so nothing changes there.

Mapping, 7.x → harness:

  epic id / entry id        `<epic id>-<entry id>-<slug>`; `tickets.py` calls the same
                            ticket `<epic id>.<entry id>`, which is also the harness
                            short id. The slug comes from the build record once there
                            is one, else the story file, else the title, so it stays
                            put after a build started (git tags carry the key).
  state done / dropped      done / wont-do
  no status, draft, ready-for-dev      backlog
  in-progress, blocked      in-progress
  in-review, built          review
  after, an epic's after    story_dependencies. `tickets.py next` lets a story start
                            once its prerequisite is `built`; the harness waits for
                            `done` (= merged), so `next` is not used.
  refine, hitl, unknown, checkpoints   gates: the story is listed but not dispatched
  epic-<slug>-retrospective.md exists  epic-<N>-retrospective: done

tickets.toml is never parsed here. What the tree has no place for (retro action items,
`ext-` conditions, dependencies lost in the 6 → 7 migration) lives in the harness's own
`harness-ledger.yaml` in artifacts_root, same layout as sprint-status.yaml.

Importable library, not a command. No third-party dependency.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

SPRINT_NAME = "sprint-status.yaml"
LEDGER_NAME = "harness-ledger.yaml"
TICKETS_REL = "_bmad/method/scripts/tickets.py"
RECORD_SUFFIXES = ("-result.md", "-plan.md")

# Why a listed story is not dispatched. The tokens start with `ext-` so that every
# reader of dependencies already treats them as conditions outside the sprint.
GATE_TEXT = {
    "ext-refine": "story 还没细化（refine = true，没有 refined: true 的 story 文件），先让 Sofia（bmad-agent-po）细化",
    "ext-hitl": "hitl = true，有一部分要人来做，harness 不派发",
    "ext-unknown": "ticket 里有没回答的 unknown，回答之后让 Sofia 删掉它",
    "ext-plan-checkpoint": "plan_checkpoint = true 而 story 还没细化，动手前要人看过计划；细化并确认后就能派发",
    "ext-done-checkpoint": "done_checkpoint = true，做完要人点头才能往下走，harness 还不支持；去掉它，或者在 harness 之外跑这条",
    "ext-dropped-prereq": "after 里有已经 dropped 的 ticket，让 Sofia 改掉 after",
}

_TTL = 3.0
_cache: dict = {}


class BmadError(RuntimeError):
    """tickets.py refused, or the tree has a shape the harness does not support."""


# ------------------------------------------------------------------ version / paths

def root_of(path) -> Path | None:
    """The working tree holding `path`: the nearest folder with `.git` (a lane worktree
    has a `.git` file), else the nearest with `_bmad/`."""
    p = Path(os.path.abspath(str(path)))
    chain = [p, *p.parents]
    for mark in (".git", "_bmad"):
        for d in chain:
            if (d / mark).exists():
                return d
    return None


def is_v7(root) -> bool:
    return root is not None and (Path(root) / TICKETS_REL).is_file()


def ledger_name(root) -> str:
    return LEDGER_NAME if is_v7(root) else SPRINT_NAME


def is_ledger_name(name: str) -> bool:
    return name in (SPRINT_NAME, LEDGER_NAME)


def is_build_record(path) -> bool:
    """A story file written by a bmad-build skill: 6.x `spec-*.md`, 7.x `*-plan.md` /
    `*-result.md`. The other kind is the `<KEY>.md` of plugin ≤ 0.1.39."""
    name = os.path.basename(str(path))
    return name.startswith("spec-") or name.endswith(RECORD_SUFFIXES)


def is_built(status) -> bool:
    """The build finished: 6.x says `done`; 7.x says `built` and leaves `done` to the
    orchestrator."""
    return status in ("done", "built")


# ----------------------------------------------------------------------- tickets.py

def _run_tickets(root: Path, args) -> dict:
    script = str(root / TICKETS_REL)
    uv = shutil.which("uv")
    if uv:
        cmd = [uv, "run", "-q", script]
    elif sys.version_info >= (3, 11):
        cmd = [sys.executable, script]      # works when PyYAML is importable
    else:
        raise BmadError("BMad 7.x 的 tickets.py 要用 uv 运行，PATH 上没有 uv")
    cmd += ["--project-root", str(root), *[str(a) for a in args]]
    try:
        r = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, timeout=180,
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    except (OSError, subprocess.SubprocessError) as e:
        raise BmadError(f"tickets.py {args[0]} 没跑起来：{e}") from e
    if r.returncode != 0:
        msg = (r.stderr or r.stdout).strip()
        try:
            msg = json.loads(msg.splitlines()[-1])["error"]
        except (ValueError, KeyError, IndexError, TypeError):
            pass
        raise BmadError(f"tickets.py {' '.join(str(a) for a in args[:2])} 退出码 {r.returncode}：{msg[-600:]}")
    try:
        return json.loads(r.stdout)
    except ValueError as e:
        raise BmadError(f"tickets.py {args[0]} 的输出不是 JSON：{r.stdout[:200]!r}") from e


def tickets(root, *args) -> dict:
    """A read command (`status`, `find`), kept for a few seconds per process."""
    root = Path(root)
    k = (str(root), args)
    hit = _cache.get(k)
    if hit and time.monotonic() - hit[0] < _TTL:
        return hit[1]
    out = _run_tickets(root, args)
    _cache[k] = (time.monotonic(), out)
    return out


def tickets_write(root, *args) -> dict:
    try:
        return _run_tickets(Path(root), args)
    finally:
        _cache.clear()


def title_slug(title: str) -> str:
    """Same rule as tickets.py title_slug: it names the build record of an entry that
    has no story file yet."""
    folded = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", folded.lower()).strip("-")
    if not slug:
        text = unicodedata.normalize("NFKC", title).lower()
        slug = "".join(c if c != "_" and f"a{c}".isidentifier() else "-" for c in text)
        slug = re.sub(r"-+", "-", unicodedata.normalize("NFKC", slug)).strip("-")
    slug = slug[:60]
    while len(slug.encode("utf-8")) > 180:
        slug = slug[:-1]
    return slug.rstrip("-") or "untitled"


def _stem_slug(name: str) -> str:
    """`story-build-a-cart-result.md` / `story-build-a-cart.md` → `build-a-cart`."""
    for suf in (*RECORD_SUFFIXES, ".md"):
        if name.endswith(suf):
            name = name[: -len(suf)]
            break
    return re.sub(r"^(story|spike|bug)-", "", name)


# ---------------------------------------------------------------------------- board

def _record_names(folder: Path) -> dict:
    """{entry id as text: build record file name} from the records' `ticket:` field.
    Only names the key; the record's path is always asked from `tickets.py find`."""
    import harness_spec
    out: dict = {}
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return out
    for n in names:
        if n.endswith(RECORD_SUFFIXES):
            t = harness_spec.parse_frontmatter(str(folder / n)).get("ticket")
            if t not in (None, ""):
                out[str(t)] = n
    return out


def board(root) -> dict:
    """The active initiative (or standalone epic) as the harness sees it:
      container  absolute path of its folder (None while it has no ticket)
      stories    [{key, ref, epic, epic_slug, title, status, raw_status, deps, gates}]
      epics      {N: {slug, status, path}}
      skipped    [(name, why)] tickets that cannot get a story key
      problems   what tickets.py listed under `problems`"""
    root = Path(root)
    d = tickets(root, "status")
    if d.get("store", "repo") != "repo":
        raise BmadError(f"ticket 存在外部 tracker（store = {d['store']}），harness 只支持存在仓库里的 ticket 树")
    if "tickets" not in d:
        raise BmadError(f"active initiative 指到了 {d.get('folder')}，它下面是几个 initiative，不是 story；"
                        "用 /bmad 把 active initiative 切到其中一个")
    rows = d["tickets"]
    scoped = "epics" not in d
    nums: dict = {}
    if scoped:
        nums[d["folder"]] = 1       # a standalone epic: refs are bare entry ids
        listed = [{"slug": d["folder"], "id": 1, "status": ""}]
    else:
        listed = d["epics"]
        for e in listed:
            if str(e.get("id") or "").isdigit():
                nums[e["slug"]] = int(e["id"])
    skipped, usable = [], []
    for t in rows:
        name = t.get("file") or t.get("ref") or t.get("title")
        if t["epic"] not in nums:
            skipped.append((f"{t['epic']}/{name}", "所在的 epic 不在 tickets.toml 里，没有编号"))
        elif t.get("id") is None:
            skipped.append((f"{t['epic']}/{name}", "不在 tickets.toml 里，没有编号"))
        elif not re.fullmatch(r"\d+[a-z]?", str(t["id"])):
            skipped.append((f"{t['epic']}/{name}", f"编号 {t['id']} 不是「数字」或「数字加一个小写字母」"))
        else:
            usable.append(t)
    container = None
    if usable:
        first = usable[0]
        plan = Path(tickets(root, "find", str(first["ref"]))["plan"])
        epic_dir = plan.parent.parent
        container = epic_dir if scoped else epic_dir.parent.parent
        try:
            container.resolve().relative_to(root.resolve())
        except ValueError:
            raise BmadError(f"ticket 树在仓库外面（{container}），harness 的提交和合流都管不到它，目前不支持") from None

    def epic_path(slug):
        return None if container is None else (container if scoped else container / "tickets" / slug)

    state = {(t["epic"], str(t["id"])): t["state"] for t in usable}
    slug_of = {n: s for s, n in nums.items()}
    records: dict = {}
    stories = []
    for t in usable:
        slug, n, tid = t["epic"], nums[t["epic"]], str(t["id"])
        if t["status"] and slug not in records:
            records[slug] = _record_names(epic_path(slug) / "tickets")
        by_title = title_slug(t["title"])
        rec = records.get(slug, {}).get(tid) if t["status"] else None
        s = _stem_slug(rec or t.get("file") or "") or by_title
        if s == f"{by_title}-{tid}":
            s = by_title            # `-<id>` was only added to keep two files apart
        deps, gates = [], []

        def dep(ref, own=n):
            ref = str(ref)
            m = re.fullmatch(r"(?:(\d+)\.)?(\d+[a-z]?)", ref)
            if m:
                en = int(m.group(1)) if m.group(1) else own
                if state.get((slug_of.get(en), m.group(2))) == "dropped" and "ext-dropped-prereq" not in gates:
                    gates.append("ext-dropped-prereq")
                return f"{en}-{m.group(2)}"
            return f"epic-{nums[ref]}" if ref in nums else ref

        for ref in [*(t.get("after") or []), *(t.get("gated_by") or [])]:
            tok = dep(ref)
            if tok not in deps:
                deps.append(tok)
        st = t["status"]
        if t["state"] == "done":
            status = "done"
        elif t["state"] == "dropped":
            status = "wont-do"
        elif st in ("in-progress", "blocked"):
            status = "in-progress"
        elif st in ("in-review", "built"):
            status = "review"
        else:
            status = "backlog"
        if t.get("refine") and not t.get("refined"):
            gates.append("ext-refine")
        if t.get("hitl"):
            gates.append("ext-hitl")
        if t.get("unknown"):
            gates.append("ext-unknown")
        if t.get("plan_checkpoint") and not t.get("refined"):
            gates.append("ext-plan-checkpoint")
        if t.get("done_checkpoint"):
            gates.append("ext-done-checkpoint")
        stories.append({"key": f"{n}-{tid}-{s}", "ref": str(t["ref"]), "epic": n, "epic_slug": slug,
                        "title": t["title"], "status": status, "raw_status": st, "deps": deps,
                        "gates": gates if status == "backlog" else []})
    epics = {}
    for e in listed:
        if e["slug"] not in nums:
            continue
        n = nums[e["slug"]]
        started = any(s["epic"] == n and (s["raw_status"] or s["status"] != "backlog") for s in stories)
        st = e.get("status") or ""
        p = epic_path(e["slug"])
        epics[n] = {"slug": e["slug"], "path": p,
                    "status": "done" if st in ("done", "dropped") else ("in-progress" if st or started else "backlog"),
                    "retro": bool(p) and (p / f"{e['slug']}-retrospective.md").is_file()}
    return {"container": container, "stories": stories, "epics": epics, "skipped": skipped,
            "problems": [str(p) for p in d.get("problems") or []]}


def _prefix(key: str) -> str | None:
    m = re.match(r"^(\d+-\d+[a-z]?)(?:-|$)", key or "")
    return m.group(1) if m else None


def story(root, key: str) -> dict | None:
    """The board row of `key`, matched on `<N>-<M>`: a slug may differ, the ids cannot."""
    pre = _prefix(key)
    if not pre:
        return None
    return next((s for s in board(root)["stories"] if _prefix(s["key"]) == pre), None)


def record_path(root, key: str) -> str | None:
    """Repo-relative path of the story's build record as `tickets.py find` gives it
    (the file may not exist yet). None when `key` names no ticket."""
    s = story(root, key)
    if s is None:
        return None
    plan = Path(tickets(root, "find", s["ref"])["plan"])
    return plan.resolve().relative_to(Path(root).resolve()).as_posix()


def container_rel(root) -> str | None:
    """Repo-relative folder of the active initiative, with a trailing slash."""
    c = board(root)["container"]
    return None if c is None else c.resolve().relative_to(Path(root).resolve()).as_posix() + "/"


def output_dirs(root) -> list:
    """Where build-auto leaves `bmad-build-auto-result-*.md`: the initiative's folder, or
    the output folder when none is set active."""
    c = board(root)["container"]
    if c is None:
        return []
    top = c
    while top.parent.name == "tickets":
        top = top.parent.parent
    return [c, top.parent]


def mark(root, key: str, status: str) -> dict:
    s = story(root, key)
    if s is None:
        raise BmadError(f"ticket 树里没有 {key}")
    return tickets_write(root, "mark", s["ref"], status)


def retro_path(root, epic) -> str | None:
    """Repo-relative path bmad-retrospective writes for epic N."""
    e = board(root)["epics"].get(int(epic))
    if not e or not e["path"]:
        return None
    return (e["path"] / f"{e['slug']}-retrospective.md").resolve().relative_to(Path(root).resolve()).as_posix()


# --------------------------------------------------------------------- sprint text

def _without_blocks(text: str, names) -> str:
    out, skip = [], False
    for ln in text.splitlines(keepends=True):
        if ln.strip() and not ln[0].isspace() and not ln.startswith("#"):
            skip = any(ln.startswith(f"{n}:") for n in names)
        if not skip:
            out.append(ln)
    return "".join(out)


def sprint_text(path) -> str:
    """What sprint-status.yaml holds. 6.x: the file. 7.x: the ticket tree rendered in the
    same layout, plus the ledger's own blocks. A `story_dependencies:` in the ledger adds
    to the tree's `after` (an `ext-` condition, a dependency the migration lost)."""
    path = Path(path)
    root = root_of(path)
    if not is_v7(root):
        return path.read_text(encoding="utf-8")
    import harness_spec
    own = path.read_text(encoding="utf-8") if path.is_file() else ""
    b = board(root)
    deps = {s["key"]: list(s["deps"]) for s in b["stories"]}
    for k, extra in harness_spec.parse_story_dependencies(own).items():
        pre = _prefix(k.replace(".", "-", 1))
        for key in deps:
            if key == k or (pre and _prefix(key) == pre):
                deps[key] += [x for x in extra if x not in deps[key]]
    lines = ["development_status:"]
    for n, e in b["epics"].items():
        lines.append(f"  epic-{n}: {e['status']}")
        lines += [f"  {s['key']}: {s['status']}" for s in b["stories"] if s["epic"] == n]
        lines.append(f"  epic-{n}-retrospective: {'done' if e['retro'] else 'optional'}")
    lines += ["", "story_dependencies:"] + [f"  {k}: [{', '.join(v)}]" for k, v in deps.items()]
    return "\n".join(lines) + "\n\n" + _without_blocks(own, ("development_status", "story_dependencies"))


def gates(path) -> dict:
    """{story key: [gate tokens]}; empty on 6.x."""
    root = root_of(path)
    if not is_v7(root):
        return {}
    return {s["key"]: s["gates"] for s in board(root)["stories"] if s["gates"]}


def gate_text(token) -> str | None:
    return GATE_TEXT.get(str(token))


def ensure_ledger(path) -> bool:
    """Create an empty ledger on a 7.x project. True when it was created."""
    path = Path(path)
    if path.exists() or not is_v7(root_of(path)):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# super-harness 自己的账本（BMad 7.x）。story 和状态在 ticket 树里，这里只放树里没有的：\n"
                    "# retro_action_items（retro 行动项），story_dependencies（额外依赖和 ext- 外部条件）。\n",
                    encoding="utf-8")
    return True


def status_at(root, rev: str, key: str) -> str | None:
    """The story's harness status in commit `rev` (7.x), None when it has no record there."""
    import harness_spec
    rel = record_path(root, key)
    if not rel:
        return None
    r = subprocess.run(["git", "-c", "core.quotePath=false", "show", f"{rev}:{rel}"], cwd=str(root),
                       capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        return None
    st = harness_spec.frontmatter_of(r.stdout).get("status")
    return {"done": "done", "dropped": "wont-do", "built": "review", "in-review": "review",
            "in-progress": "in-progress", "blocked": "in-progress"}.get(str(st or "").strip().lower(), "backlog")


# ----------------------------------------------------------------- what a lane may touch

def note_only_change(root, base: str, head: str, rel: str) -> bool:
    """`rel` changed in base..head only by what `tickets.py note` writes: the one-line
    `notes = [...]` of a tickets.toml entry, or bullets under a story file's `## Notes`."""
    r = subprocess.run(["git", "diff", "-U0", "--no-color", "--no-ext-diff", f"{base}..{head}", "--", rel],
                       cwd=str(root), capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        return False
    changed = [ln for ln in r.stdout.splitlines()
               if ln[:1] in "+-" and not ln.startswith(("+++ ", "--- "))]
    if not changed:
        return False
    if rel.endswith("/tickets.toml"):
        return all(re.fullmatch(r"[+-]\s*notes = \[.*\]\s*", ln) for ln in changed)
    return all(ln.startswith("+") and (not ln[1:].strip() or ln[1:].strip() == "## Notes" or ln[1:].startswith("- "))
               for ln in changed)


def _entry_notes(text: str) -> tuple[str, dict] | None:
    """tickets.toml → (the text without its `notes = [...]` lines, {entry id: [notes]}).
    None when a notes line is not the one-line JSON-style list tickets.py writes."""
    rest, notes, cur = [], {}, None
    for ln in text.splitlines():
        if re.match(r"^\s*\[\[", ln):
            cur = None
        m = re.match(r"^\s*id\s*=\s*[\"']?([0-9A-Za-z]+)", ln)
        if m and cur is None:
            cur = m.group(1)
        m = re.match(r"^\s*notes\s*=\s*(.*?)\s*$", ln)
        if m:
            try:
                val = json.loads(m.group(1))
            except ValueError:
                return None
            if cur is None or not isinstance(val, list):
                return None
            notes[cur] = [str(v) for v in val]
        else:
            rest.append(ln)
    return "\n".join(rest).rstrip(), notes


def _leaf_notes(text: str) -> tuple[str, list]:
    """Story file → (the text without the bullets of `## Notes`, those bullets)."""
    rest, notes, inside = [], [], False
    for ln in text.splitlines():
        if ln.startswith("## "):
            inside = ln.strip() == "## Notes"
            if inside:
                continue
        if inside and ln.startswith("- "):
            notes.append(ln[2:].strip())
        elif ln.strip():
            rest.append(ln)
    return "\n".join(rest), notes


def added_notes(name: str, base: str, theirs: str) -> list | None:
    """What a lane's `tickets.py note` calls added to a ticket file: [(entry id or None,
    note)]. None when the lane changed anything else in it, which is a real conflict."""
    if name == "tickets.toml":
        a, b = _entry_notes(base), _entry_notes(theirs)
        if a is None or b is None or a[0] != b[0]:
            return None
        return [(i, n) for i, ns in b[1].items() for n in ns if n not in a[1].get(i, [])]
    a, b = _leaf_notes(base), _leaf_notes(theirs)
    return None if a[0] != b[0] else [(None, n) for n in b[1] if n not in a[1]]


def is_ticket_file(tree: str, rel: str) -> bool:
    """tickets.toml or a story file of the tree `tree` (container_rel), not a build record."""
    if not tree or not rel.startswith(tree) or "/tickets/" not in "/" + rel[len(tree):]:
        return False
    name = os.path.basename(rel)
    return name == "tickets.toml" or (re.match(r"^(story|spike|bug)-.+\.md$", name) is not None
                                      and not is_build_record(name))


def broken_skill_links(root) -> list:
    """Dangling links in `.claude/skills`. The 7.x installer puts the files in
    `.agents/skills` when it installs for several agents and links to them."""
    d = Path(root) / ".claude" / "skills"
    try:
        return sorted(n for n in os.listdir(d) if (d / n).is_symlink() and not (d / n).exists())
    except OSError:
        return []
